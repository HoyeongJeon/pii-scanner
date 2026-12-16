import threading

import openpyxl
import pytest

from pii_scanner.config import ScanConfig
from pii_scanner.connectors.base import Connector
from pii_scanner.connectors.state import ScanState
from pii_scanner.core.detectors import build_detectors
from pii_scanner.core.extractors import EncryptedFileError, UnsupportedFormat
from pii_scanner.core.models import PiiType, Status
from pii_scanner.core.scanner import process_file, scan, scan_parallel, scan_paths
from tests.conftest import FakeConn, FakeSF

RRN_TEXT, PHONE_TEXT = "주민 900101-1234568", "폰 010-1234-5678"
RUNNERS = {"scan": scan,
           "parallel": lambda conn, cfg, **kw: scan_parallel(conn, cfg, max_workers=4, **kw)}


def test_scan_paths_real_files(tmp_path):
    (tmp_path / "a.txt").write_text("홍길동 900101-1234568", encoding="utf-8")
    (tmp_path / "b.txt").write_text("메일 ho@example.com", encoding="utf-8")
    (tmp_path / "m.txt").write_text("900101-1******", encoding="utf-8")
    (tmp_path / "bad.docx").write_text("not a real docx", encoding="utf-8")
    by = {fr.path.split("/")[-1]: fr for fr in scan_paths([str(tmp_path)], ScanConfig()).files}
    assert [(h.pii_type, h.status) for h in by["a.txt"].hits] == [(PiiType.RRN, Status.EXPOSED)]
    assert [h.pii_type for h in by["b.txt"].hits] == [PiiType.EMAIL]
    assert [h.status for h in by["m.txt"].hits] == [Status.MASKED]
    assert by["bad.docx"].error is not None


@pytest.mark.parametrize("run", RUNNERS.values(), ids=RUNNERS)
def test_scan_isolates_classifies_and_cleans(fake_extract, run):
    fake_extract({"/d/good.txt": RRN_TEXT, "/d/broken.txt": ValueError("boom"),
                  "/d/locked.docx": EncryptedFileError("locked"),
                  "/d/x.bin": UnsupportedFormat("nope")})
    sfs = [FakeSF(p) for p in ["/d/good.txt", "/d/broken.txt", "/d/locked.docx", "/d/x.bin"]]
    by = {fr.path: fr for fr in run(FakeConn(sfs), ScanConfig()).files}
    assert set(by) == {"/d/good.txt", "/d/broken.txt", "/d/locked.docx"}   # 미지원 형식은 결과에서 빠진다
    assert by["/d/good.txt"].hits and by["/d/good.txt"].error is None
    assert by["/d/broken.txt"].error == "추출 실패: ValueError" and by["/d/broken.txt"].hits == []
    assert by["/d/broken.txt"].encrypted is False
    assert by["/d/locked.docx"].encrypted and by["/d/locked.docx"].error is None
    assert all(sf.exited for sf in sfs)                                        # with 가 __exit__ 보장


@pytest.mark.parametrize("run", RUNNERS.values(), ids=RUNNERS)
def test_resume_skips_done_and_keeps_results_out_of_ram(tmp_path, fake_extract, run):
    fake_extract({"/d/a.txt": RRN_TEXT, "/d/b.txt": PHONE_TEXT})
    st = ScanState("s1", base_dir=str(tmp_path))
    # state 가 있으면 결과는 state 에만 — 반환용 누적이 장기 실행에서 OOM 을 냈다(T-012)
    assert run(FakeConn(["/d/a.txt"]), ScanConfig(), state=st).files == []
    assert st.is_done("/d/a.txt")

    st2 = ScanState("s1", base_dir=str(tmp_path))
    a2, b2 = FakeSF("/d/a.txt"), FakeSF("/d/b.txt")
    run(FakeConn([a2, b2]), ScanConfig(), state=st2)
    assert a2.exited is False                                # 완료 파일은 진입조차 안 한다
    assert b2.exited is True
    assert [fr.path for fr in st2.iter_results()] == ["/d/a.txt", "/d/b.txt"]


def test_scan_parallel_records_each_file_once(tmp_path, fake_extract):
    paths = [f"/d/f{i}.txt" for i in range(50)]
    fake_extract(dict.fromkeys(paths, PHONE_TEXT))
    st = ScanState("p1", base_dir=str(tmp_path))
    scan_parallel(FakeConn(paths), ScanConfig(), state=st, max_workers=8)
    recorded = [fr.path for fr in ScanState("p1", base_dir=str(tmp_path)).iter_results()]
    assert sorted(recorded) == sorted(paths)


def test_scan_parallel_records_whole_batch_before_advancing_page(fake_extract):
    fake_extract(dict.fromkeys(["/d/a", "/d/b", "/d/c", "/d/d"], PHONE_TEXT))
    log = []
    lock = threading.Lock()

    class _SpyConn(Connector):
        def iter_files(self, config):
            raise NotImplementedError

        def iter_batches(self, config):
            for i, batch in enumerate([[FakeSF("/d/a"), FakeSF("/d/b")],
                                       [FakeSF("/d/c"), FakeSF("/d/d")]]):
                yield batch
                with lock:
                    log.append(("advance", i))

    class _SpyState:
        def is_done(self, path):
            return False

        def record(self, fr):
            with lock:
                log.append(("record", fr.path))

    scan_parallel(_SpyConn(), ScanConfig(), state=_SpyState(), max_workers=2)
    adv0 = log.index(("advance", 0))
    assert {e[1] for e in log[:adv0] if e[0] == "record"} == {"/d/a", "/d/b"}
    assert {e[1] for e in log[adv0 + 1:] if e[0] == "record"} == {"/d/c", "/d/d"}


def test_connector_defaults():
    conn = FakeConn(["/a", "/b", "/c"])
    batches = Connector.iter_batches(conn, ScanConfig())
    assert [[sf.logical_path for sf in b] for b in batches] == [["/a"], ["/b"], ["/c"]]
    # 순회 실패를 모르는 커넥터(Dropbox 등)는 빈 목록 — 없는 걸 0으로 단정하지 않기 위한 계약
    assert list(conn.iter_access_errors()) == []


class _Boom:
    def find(self, text):
        raise RuntimeError("detector boom")


def test_throwing_detector_is_isolated_and_reported(fake_extract):
    """try 가 탐지기 루프 '밖'에 있으면 하나가 던졌을 때 그 파일이 통째로 0건이 된다 —
    실제로 3건 나오던 파일이 hits=[] 로 바뀌었다. 워커 스레드에서 호출되므로 밖으로 던지면
    scan_parallel 의 fut.result() 가 죽는다."""
    fake_extract({"/d/a.txt": "주민 900101-1234568 / 폰 010-1234-5678 / 메일 a@example.com"})
    good = build_detectors(ScanConfig())
    assert len(process_file(FakeSF("/d/a.txt"), good).hits) == 3      # 대조군

    fr = process_file(FakeSF("/d/a.txt"), good[:1] + [_Boom()] + good[1:])
    assert len(fr.hits) == 3
    assert fr.partial_detection == ["_Boom(RuntimeError)"]
    assert fr.error == "탐지 일부 실패: _Boom(RuntimeError)"   # 그래도 '깨끗함'으로 보이면 안 된다


def test_process_file_locates_cells_and_filters_corp_column(tmp_path):
    # 실제 XlsxExtractor 경유 — 법인번호(양쪽 체크섬 통과) 4건이 B열에 몰림 → RRN 드롭, 이메일 생존
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Sheet1"
    for i, num in enumerate(["110111-1000481", "110111-1000572",
                             "110111-1000621", "110111-1000663"], start=1):
        ws[f"B{i}"] = num
    ws["C5"] = "kim@example.com"
    f = tmp_path / "corp.xlsx"
    wb.save(str(f))

    fr = process_file(FakeSF(str(f)), build_detectors(ScanConfig()))
    assert fr.error is None
    assert [(h.pii_type, h.location) for h in fr.hits] == [(PiiType.EMAIL, "Sheet1!C5")]
    assert fr.corp_filtered == 4


def test_process_file_locates_text_lines(tmp_path):
    f = tmp_path / "a.txt"
    f.write_text("첫줄\n주민 900101-1234568\n", encoding="utf-8")
    fr = process_file(FakeSF(str(f)), build_detectors(ScanConfig()))
    assert [h.location for h in fr.hits] == ["L2"]
