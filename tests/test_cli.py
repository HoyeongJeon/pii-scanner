import openpyxl
import pytest

from pii_scanner import cli
from pii_scanner.cli import main
from tests.conftest import sheet_rows


def _findings(out):
    wb = openpyxl.load_workbook(str(out / "report.xlsx"))
    return " ".join(str(r) for r in sheet_rows(wb, "findings"))


def test_cli_scans_and_writes_reports(tmp_path):
    src = tmp_path / "src"; src.mkdir()
    (src / "a.txt").write_text("홍길동 900101-1234568 ho@example.com", encoding="utf-8")
    out = tmp_path / "out"
    assert main([str(src), "--out", str(out), "--disable", "email"]) == 0
    assert (out / "report.html").exists()
    assert "주민등록번호" in _findings(out) and "이메일" not in _findings(out)


@pytest.mark.parametrize("flag", ["--disable", "--enable"])
def test_cli_unknown_detector_key_errors(tmp_path, flag):
    # 오타("emial")는 조용히 무시되지 않고 에러로 종료해야 함
    with pytest.raises(SystemExit):
        main([str(tmp_path), "--out", str(tmp_path / "out"), flag, "emial"])


@pytest.mark.parametrize("extra,found", [([], False), (["--enable", "foreign"], True)])
def test_cli_foreign_off_unless_enabled(tmp_path, extra, found):
    src = tmp_path / "src"; src.mkdir()
    (src / "a.txt").write_text("외국인등록 900101-5234561 끝", encoding="utf-8")
    out = tmp_path / "out"
    assert main([str(src), "--out", str(out), *extra]) == 0
    assert ("외국인등록번호" in _findings(out)) is found


def test_cli_exits_nonzero_and_reports_when_root_is_unreadable(tmp_path, capsys):
    """경로 오타·권한 차단이 '깨끗함 + exit 0' 으로 보고되면 감사가 무효가 된다."""
    out = tmp_path / "out"
    rc = main([str(tmp_path / "없는부서폴더"), "--out", str(out)])
    assert rc == cli.EXIT_ACCESS_ERROR == 3
    assert rc != 2, "2는 argparse 사용법 오류용 — 자동화가 구분할 수 있어야 한다"
    assert "읽지 못해" in capsys.readouterr().err
    rows = sheet_rows(openpyxl.load_workbook(str(out / "report.xlsx")), "errors")[1:]
    assert [(r[0], r[2]) for r in rows] == [(str(tmp_path / "없는부서폴더"), "접근 실패")]
