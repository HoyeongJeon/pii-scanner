import os
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed

from pii_scanner.config import ScanConfig
from pii_scanner.connectors.base import Connector
from pii_scanner.connectors.local_fs import LocalFsConnector
from pii_scanner.core.detectors import build_detectors
from pii_scanner.core.extractors import (
    EncryptedFileError,
    UnsupportedFormat,
    get_extractor,
)
from pii_scanner.core.models import FileResult, ScanResult
from pii_scanner.core.postfilter import filter_corp_columns


def process_file(sf, detectors) -> FileResult | None:
    # PII_BREADCRUMB_DIR 가 있으면 처리 중인 파일을 스레드별 파일로 남긴다 — 외부 감시견이 어느 파일에서
    # 교착됐는지 알아내 스킵리스트에 넣는 관찰 지점(T-016).
    bcdir = os.environ.get("PII_BREADCRUMB_DIR")
    crumb = os.path.join(bcdir, str(threading.get_ident())) if bcdir else None
    if crumb:
        try:
            with open(crumb, "w", encoding="utf-8") as f:
                f.write(sf.logical_path)
        except OSError:
            crumb = None
    try:
        return _process_file_body(sf, detectors)
    finally:
        if crumb:
            try:
                os.remove(crumb)
            except OSError:
                pass


def _process_file_body(sf, detectors) -> FileResult | None:
    # 예외를 밖으로 던지지 않는다 — 워커에서 한 파일 실패가 배치를 막지 않게.
    # 에러 문구에는 예외 '타입'만 싣는다(D-005). 서드파티 파서는 파일 내용을 메시지에 박는다 — 예: xlrd 는
    # "Expected BOF record; found b'900101-1'" 처럼 앞 8바이트를 넣는다(주민번호 CSV 를 .xls 로 저장한
    # 흔한 경우 실제 재현). 그게 errors 시트·state 로 흘러가면 리포트가 또 하나의 유출본이 된다.
    fr = FileResult(path=sf.logical_path)
    text = None
    try:
        with sf as local_path:
            text, locator = get_extractor(sf.logical_path).extract_located(local_path)
    except UnsupportedFormat:
        return None
    except EncryptedFileError:
        fr.encrypted = True
    except Exception as exc:
        fr.error = f"추출 실패: {type(exc).__name__}"
    if text is None:
        return fr
    hits = []
    failed: list[str] = []
    for det in detectors:
        # 탐지기 단위로 격리 — 하나가 던져도 다른 탐지기의 hit 은 살린다.
        try:
            for hit in det.find(text):
                hit.location = locator.label(hit.start)
                hits.append(hit)
        except Exception as exc:
            failed.append(f"{type(det).__name__}({type(exc).__name__})")
    try:
        fr.hits, fr.corp_filtered = filter_corp_columns(hits)
    except Exception as exc:
        fr.hits = hits
        failed.append(f"filter_corp_columns({type(exc).__name__})")
    if failed:
        # 일부 종류만 못 본 파일이 조용히 '깨끗함'으로 보이면 안 된다.
        fr.partial_detection = failed
        fr.error = f"탐지 일부 실패: {', '.join(failed)}"
    return fr


def _scan(connector: Connector, config: ScanConfig, state, batches, run_batch) -> ScanResult:
    # state 가 있으면 결과는 state 에만 쌓는다 — 수만 파일 장기 실행에서 반환용 누적이 OOM 을 냈다(T-012).
    detectors = build_detectors(config)
    result = ScanResult()
    for batch in batches:
        todo = [sf for sf in batch if not (state is not None and state.is_done(sf.logical_path))]
        if not todo:
            continue
        for fr in run_batch(todo, detectors):
            if fr is None:
                continue
            if state is not None:
                state.record(fr)
            else:
                result.files.append(fr)
    # 접근 실패는 순회가 끝나야 완전하다. state 를 쓰는 커넥터(Dropbox)는 이 통로를 구현하지 않는다.
    result.files.extend(connector.iter_access_errors())
    return result


def scan(connector: Connector, config: ScanConfig, state=None) -> ScanResult:
    return _scan(connector, config, state, ([sf] for sf in connector.iter_files(config)),
                 lambda todo, detectors: (process_file(sf, detectors) for sf in todo))


def scan_parallel(connector: Connector, config: ScanConfig, state=None,
                  max_workers: int = 8) -> ScanResult:
    # 워커는 process_file 만 하고 기록은 메인 스레드가 한다 → state 에 락이 필요 없다. 한 배치를 전부
    # 기록한 뒤에야 다음 배치를 요청하므로(그때 커넥터가 커서 저장) 페이지 경계가 보존된다(재개·무누락).
    def run_batch(todo, detectors):
        with ThreadPoolExecutor(max_workers=max_workers) as ex:
            futures = [ex.submit(process_file, sf, detectors) for sf in todo]
            for fut in as_completed(futures):
                yield fut.result()

    return _scan(connector, config, state, connector.iter_batches(config), run_batch)


def scan_paths(roots: list[str], config: ScanConfig) -> ScanResult:
    return scan(LocalFsConnector(roots), config)
