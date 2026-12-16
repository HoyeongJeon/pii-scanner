import argparse
import os
import sys

from pii_scanner import __version__
from pii_scanner.config import ScanConfig
from pii_scanner.core.detectors import ALL_DETECTOR_KEYS
from pii_scanner.core.scanner import scan_parallel, scan_paths
from pii_scanner.reporters.excel import write_excel_stream
from pii_scanner.reporters.html import write_html_stream
from pii_scanner.reporters.summary import stamp_scan_meta, summarize_iter

# 종료코드: 0 정상 / 1 실행 불가(자격증명·경로 오류) / 2 argparse 사용법 오류 / 3 읽지 못한 폴더가 있음
# / 130 사용자 중단(SIGINT). 2는 argparse 가 이미 써서, 자동화가 "인자 오류"와 "커버리지 구멍"을 가르도록 3을 쓴다.
EXIT_ACCESS_ERROR = 3

# dropbox SDK 에 의존하는 모듈은 각 핸들러 안에서 지연 import 한다 — [dropbox] extra 미설치 환경에서
# 로컬 스캔까지 ImportError 로 깨지지 않게.


def _add_detector_args(parser, disable_help=None):
    parser.add_argument("--disable", action="append", default=[], help=disable_help)
    parser.add_argument("--enable", action="append", default=[],
                        help="기본 비활성 탐지기 켜기 (예: foreign)")


def _detector_config(parser, args) -> ScanConfig:
    for keys in (args.disable, args.enable):
        unknown = set(keys) - ALL_DETECTOR_KEYS
        if unknown:
            parser.error(
                f"알 수 없는 탐지기 키: {', '.join(sorted(unknown))}. "
                f"사용 가능: {', '.join(sorted(ALL_DETECTOR_KEYS))}"
            )
    return ScanConfig(disabled=set(args.disable), enabled=set(args.enable))


def _write_reports_iter(results, out_dir, config):
    # 리포트 3종이 같은 Summary 를 쓴다 — 출처·커버리지 진술이 엇갈리면 안 된다.
    os.makedirs(out_dir, exist_ok=True)
    s = stamp_scan_meta(summarize_iter(results()), config)
    write_excel_stream(results(), os.path.join(out_dir, "report.xlsx"), s)
    write_html_stream(results(), os.path.join(out_dir, "report.html"), s)
    print(f"스캔 완료: 파일 {s.total_files}건, 노출 {s.exposed}건, "
          f"암호화 건너뜀 {s.encrypted_files}건, 추출실패 {s.error_files}건")
    print(f"리포트: {out_dir}/report.xlsx, report.html")
    if s.unreadable_paths:
        # 폴더를 못 읽은 것을 조용히 넘기면 "그 폴더엔 개인정보 없음"으로 오독된다.
        print(f"⛔ 경고: 폴더 {s.unreadable_paths}건을 읽지 못해 스캔 범위에서 빠졌습니다 "
              f"— report.xlsx 의 errors 시트에서 '접근 실패' 행을 확인하세요.",
              file=sys.stderr)
    return s


def _write_reports(result, out_dir, config):
    return _write_reports_iter(lambda: result.files, out_dir, config)


def _write_reports_from_state(state, out_dir, config):
    # state 를 세 번 스트리밍(집계·excel·html)한다 — 통째로 올리면 대형 스캔에서 MemoryError(T-014).
    return _write_reports_iter(state.iter_results, out_dir, config)


def _cmd_local(argv):
    parser = argparse.ArgumentParser(
        prog="pii-scan", description="개인정보(PII) 노출 스캐너 (읽기 전용)")
    parser.add_argument("--version", action="version", version=f"pii-scan {__version__}")
    parser.add_argument("roots", nargs="+", help="스캔할 폴더 경로(1개 이상)")
    parser.add_argument("--out", required=True, help="리포트 출력 폴더")
    _add_detector_args(parser, disable_help="비활성화할 탐지기 키")
    args = parser.parse_args(argv)
    config = _detector_config(parser, args)
    s = _write_reports(scan_paths(args.roots, config), args.out, config)
    return EXIT_ACCESS_ERROR if s.unreadable_paths else 0


def _cmd_auth(argv):
    from pii_scanner.connectors import credentials, dropbox_client
    parser = argparse.ArgumentParser(prog="pii-scan auth", description="Dropbox 인증(1회)")
    parser.add_argument("--app-key", required=True, help="Dropbox 앱 키(본인 앱)")
    parser.add_argument("--profile", default=None,
                        help="자격증명 프로필 이름(부서별 계정을 분리 저장)")
    args = parser.parse_args(argv)
    token = dropbox_client.run_oauth_flow(args.app_key)
    path = credentials.save_credentials(args.app_key, token, profile=args.profile)
    print(f"인증 완료 — 자격증명 저장: {path}")
    return 0


def _cmd_dropbox(argv):
    import dropbox

    from pii_scanner.connectors import credentials, dropbox_client
    from pii_scanner.connectors.dropbox_conn import DropboxConnector
    from pii_scanner.connectors.state import ScanState
    parser = argparse.ArgumentParser(prog="pii-scan dropbox", description="Dropbox 스캔")
    parser.add_argument("--root", required=True, help="스캔 시작 경로(네임스페이스 기준)")
    parser.add_argument("--out", required=True, help="리포트 출력 폴더")
    parser.add_argument("--profile", default=None, help="자격증명 프로필(인증 때 쓴 이름)")
    parser.add_argument("--namespace", choices=["home", "team"], default="home",
                        help="스캔 네임스페이스 (home=계정 홈[기본], team=팀 공유공간)")
    parser.add_argument("--scan-id", default=None,
                        help="재개 식별자(기본: 프로필명 또는 'dropbox')")
    _add_detector_args(parser)
    parser.add_argument("--workers", type=int, default=8,
                        help="동시 다운로드·추출 워커 수(기본 8)")
    args = parser.parse_args(argv)
    config = _detector_config(parser, args)
    if args.workers < 1:
        parser.error("--workers 는 1 이상이어야 합니다")

    try:
        creds = credentials.load_credentials(profile=args.profile)
        dbx = dropbox_client.make_client(creds, namespace=args.namespace)
    except FileNotFoundError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except dropbox.exceptions.AuthError as exc:
        print(f"인증 오류 — 토큰이 무효/폐기됨. 'pii-scan auth --app-key <KEY>' 로 재인증하세요. ({exc})",
              file=sys.stderr)
        return 1

    state = ScanState(args.scan_id or args.profile or "dropbox")
    connector = DropboxConnector(dbx, args.root, state=state)
    rc = 0
    try:
        scan_parallel(connector, config, state=state, max_workers=args.workers)
    except KeyboardInterrupt:
        print("\n중단됨 — 진행상황 저장됨. 같은 --scan-id 로 다시 실행하면 이어서 진행합니다.")
        rc = 130
    except dropbox.exceptions.ApiError as exc:
        print(f"Dropbox 경로/네임스페이스 확인 필요 — --root '{args.root}' "
              f"(--namespace {args.namespace})를 찾을 수 없거나 접근 불가합니다.\n  ({exc})",
              file=sys.stderr)
        rc = 1
    # 리포트는 state 기준 — 재개 시 scan_parallel 반환값엔 이번 실행분만 있지만 리포트는 누적 전체여야 한다.
    _write_reports_from_state(state, args.out, config)
    return rc


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "auth":
        return _cmd_auth(argv[1:])
    if argv and argv[0] == "dropbox":
        return _cmd_dropbox(argv[1:])
    return _cmd_local(argv)


if __name__ == "__main__":
    raise SystemExit(main())
