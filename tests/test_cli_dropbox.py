from contextlib import ExitStack, contextmanager
from types import SimpleNamespace

import pytest

pytest.importorskip("dropbox")
from unittest.mock import ANY, MagicMock, patch

import dropbox
import openpyxl

from pii_scanner.cli import main
from pii_scanner.connectors.state import ScanState
from pii_scanner.core.models import FileResult, ScanResult
from tests.conftest import hit, workbook_text


def test_cli_module_imports_without_touching_dropbox_at_top_level():
    # cli 진입점은 dropbox 를 최상단에서 import 하면 안 된다(로컬 스캔 base 설치 보호).
    import ast
    import pathlib
    src = pathlib.Path("pii_scanner/cli.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    top_imports = [
        n for node in tree.body if isinstance(node, (ast.Import, ast.ImportFrom))
        for n in [getattr(node, "module", None) or ""]
    ]
    for mod in top_imports:
        assert "dropbox" not in mod, f"cli 최상단에서 dropbox 의존 모듈 import 금지: {mod}"


@contextmanager
def _dropbox_env(tmp_path, **scan_kw):
    """자격증명·클라이언트·state 위치·커넥터·scan_parallel 을 가짜로 바꾼다."""
    with ExitStack() as st:
        def p(target, **kw):
            return st.enter_context(patch(target, **kw))
        env = SimpleNamespace(
            load=p("pii_scanner.connectors.credentials.load_credentials",
                   return_value={"app_key": "K", "refresh_token": "R"}),
            mk=p("pii_scanner.connectors.dropbox_client.make_client", return_value=MagicMock()),
            state_dir=p("pii_scanner.connectors.state.default_state_dir",
                        return_value=str(tmp_path / "state")),
            Conn=p("pii_scanner.connectors.dropbox_conn.DropboxConnector"),
            scan=p("pii_scanner.cli.scan_parallel", **(scan_kw or {"return_value": ScanResult()})),
        )
        yield env


@pytest.mark.parametrize("profile,cred_name",
                         [(None, "credentials.json"), ("hr", "credentials-hr.json")])
def test_auth_subcommand_saves_token(tmp_path, profile, cred_name):
    with patch("pii_scanner.connectors.dropbox_client.run_oauth_flow",
               return_value="REFRESH") as flow, \
         patch("pii_scanner.connectors.credentials.default_path",
               side_effect=lambda profile=None: str(tmp_path / (
                   f"credentials-{profile}.json" if profile else "credentials.json"))):
        rc = main(["auth", "--app-key", "APPKEY"] + (["--profile", profile] if profile else []))
    assert rc == 0
    flow.assert_called_once_with("APPKEY")
    assert (tmp_path / cred_name).exists()


def test_dropbox_subcommand_runs_scan(tmp_path):
    out = tmp_path / "out"
    with _dropbox_env(tmp_path) as env:
        rc = main(["dropbox", "--root", "/팀/인사", "--out", str(out), "--scan-id", "t1"])
    assert rc == 0
    assert (out / "report.html").exists()
    env.Conn.assert_called_once_with(env.mk.return_value, "/팀/인사", state=ANY)   # dbx·root·state 배선
    assert env.scan.call_args.kwargs.get("max_workers") == 8


def test_dropbox_passes_profile_namespace_and_workers(tmp_path):
    with _dropbox_env(tmp_path) as env:
        rc = main(["dropbox", "--root", "/x", "--out", str(tmp_path / "out"),
                   "--profile", "hr", "--namespace", "team", "--workers", "12"])
    assert rc == 0
    env.load.assert_called_once_with(profile="hr")
    assert env.mk.call_args.kwargs.get("namespace") == "team"
    assert env.scan.call_args.kwargs.get("max_workers") == 12


def test_dropbox_report_includes_resumed_files(tmp_path):
    # 재개 완료 후 리포트는 이번 실행분뿐 아니라 이전 실행 누적분까지 포함해야 한다(I1 회귀 방지).
    def fake_scan(connector, config, state=None, max_workers=8):
        # 실제 scan 처럼 이번 실행분(B)만 상태에 기록하고, 반환값에도 B 만 담는다.
        state.record(FileResult(path="/팀/B.txt", hits=[hit()]))
        return ScanResult(files=[FileResult(path="/팀/B.txt", hits=[hit()])])

    out = tmp_path / "out"
    with _dropbox_env(tmp_path, side_effect=fake_scan):
        ScanState("rid", base_dir=str(tmp_path / "state")).record(   # 이전 실행에서 A 가 이미 기록됨
            FileResult(path="/팀/A.txt", hits=[hit()]))
        rc = main(["dropbox", "--root", "/팀", "--out", str(out), "--scan-id", "rid"])
    assert rc == 0
    blob = workbook_text(openpyxl.load_workbook(str(out / "report.xlsx")))
    assert "/팀/A.txt" in blob and "/팀/B.txt" in blob


def test_dropbox_missing_credentials_clean_error(tmp_path, capsys):
    # 자격증명 부재 시 트레이스백 대신 안내 + 종료코드 1.
    with patch("pii_scanner.connectors.credentials.load_credentials",
               side_effect=FileNotFoundError("Dropbox 자격증명이 없습니다. 'pii-scan auth' ...")):
        rc = main(["dropbox", "--root", "/팀", "--out", str(tmp_path / "out")])
    assert rc == 1
    assert "pii-scan auth" in capsys.readouterr().err


def test_dropbox_bad_root_friendly_error(tmp_path, capsys):
    err = dropbox.exceptions.ApiError("rid", "ListFolderError", "msg", None)
    with _dropbox_env(tmp_path, side_effect=err):
        rc = main(["dropbox", "--root", "/nope", "--out", str(tmp_path / "out")])
    assert rc == 1
    assert "경로/네임스페이스" in capsys.readouterr().err


def test_dropbox_rejects_nonpositive_workers(capsys):
    # parser.error 로 즉시 종료(SystemExit) + 친절한 메시지. 자격증명/네트워크 이전에 차단.
    with pytest.raises(SystemExit):
        main(["dropbox", "--root", "/x", "--out", "/tmp/o", "--workers", "0"])
    assert "--workers" in capsys.readouterr().err
