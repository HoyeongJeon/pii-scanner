import datetime

from pii_scanner.config import ScanConfig
from pii_scanner.core.models import FileResult, PiiType
from pii_scanner.reporters.summary import stamp_scan_meta, summarize_iter
from tests.conftest import hit, sheet_kv, sheet_rows, workbook_text, write_xlsx


def test_excel_sheets_location_and_no_raw(tmp_path):
    files = [FileResult(path="/x/a.txt", hits=[hit(location="Sheet1!C5")], corp_filtered=7),
             FileResult(path="/x/bad.txt", error="추출 실패: X"),
             FileResult(path="/x/locked.docx", encrypted=True)]
    wb = write_xlsx(files, tmp_path / "r.xlsx")
    assert set(wb.sheetnames) == {"findings", "errors", "summary", "encrypted"}
    header, row = sheet_rows(wb, "findings")
    assert row[header.index("위치")] == "Sheet1!C5"
    assert [r[0] for r in sheet_rows(wb, "encrypted")][1:] == ["/x/locked.docx"]
    assert [r[0] for r in sheet_rows(wb, "errors")][1:] == ["/x/bad.txt"]
    assert sheet_kv(wb)["법인등록번호 오탐 제거"] == 7
    text = workbook_text(wb)
    assert "암호화" in text
    assert "900101-1******" in text
    assert "1234568" not in text   # 원문 절대 미기록


def test_excel_stream_caps_findings_and_notes_skipped(tmp_path):
    # T-014: findings 가 상한(Excel 행 한도)을 넘으면 생략 + summary 에 생략 건수 기록
    hits = [hit(PiiType.PHONE, snippet=f"010-****-{i:04d}") for i in range(5)]
    wb = write_xlsx([FileResult(path="/x/many.txt", hits=hits)], tmp_path / "r.xlsx",
                    max_findings=3)
    assert len(sheet_rows(wb, "findings")) == 1 + 3
    summary = sheet_kv(wb)
    assert summary["노출(EXPOSED)"] == 5            # 집계는 생략과 무관하게 전체
    assert [v for k, v in summary.items() if "생략" in k] == [2]


def test_excel_stream_keeps_key_pii_rows_when_cap_reached(tmp_path):
    """상한이 차도 고유식별정보 행은 남아야 한다 — 연락처류가 앞자리를 다 차지해도(T-017 후속).

    실측: 어느 대형 스캔에서 hit 대부분이 이메일·유선전화였고, 파일 순서대로 채우자
    주민등록번호 노출 행 대부분이 엑셀에서 생략됐다.
    """
    noisy = FileResult(path="/x/contacts.csv",
                       hits=[hit(PiiType.EMAIL, snippet=f"a{i}@ex***.com") for i in range(10)])
    late = FileResult(path="/x/late.xlsx", hits=[hit()])
    wb = write_xlsx([noisy, late], tmp_path / "r.xlsx", max_findings=3)
    rows = sheet_rows(wb, "findings")[1:]
    assert "주민등록번호" in [r[2] for r in rows]
    assert len(rows) == 3


def test_errors_sheet_separates_access_failure_from_extraction_failure(tmp_path):
    """감사에서 '폴더를 못 열었다'와 '파일 추출이 실패했다'는 의미가 다르다 — 열로 갈라야 한다."""
    files = [FileResult(path="/x.xls", error="추출 실패: XLRDError"),
             FileResult(path="/hr", error="접근 실패: 권한 없음", unreadable=True)]
    wb = write_xlsx(files, tmp_path / "r.xlsx")
    rows = sheet_rows(wb, "errors")
    assert rows[0] == ("파일경로", "사유", "구분")
    assert {r[0]: r[2] for r in rows[1:]} == {"/x.xls": "파일 처리 실패", "/hr": "접근 실패"}
    assert any("접근 실패" in k for k in sheet_kv(wb)), "summary 에 접근 실패 건수 행이 있어야 한다"


def test_summary_omits_access_failure_row_when_none(tmp_path):
    """0을 찍으면 순회 실패를 보고하지 않는 커넥터(Dropbox)에서 거짓 커버리지 보증이 된다."""
    wb = write_xlsx([FileResult(path="/a.txt")], tmp_path / "r.xlsx")
    assert not any("접근 실패" in k for k in sheet_kv(wb))


def test_illegal_control_chars_in_path_do_not_kill_the_report(tmp_path):
    """제어문자·surrogate 가 섞인 경로 때문에 리포트가 통째로 안 나오면 안 된다."""
    files = [FileResult(path="/bad\x01name\udcff", error="접근 실패: 권한 없음", unreadable=True)]
    assert write_xlsx(files, tmp_path / "r.xlsx")["errors"].max_row == 2


def test_summary_sheet_states_provenance_and_uncovered_types(tmp_path):
    """감사 산출물은 '언제·어느 버전으로·무엇을 검사했나'를 스스로 진술해야 한다."""
    files = [FileResult(path="/a.txt")]
    s = stamp_scan_meta(summarize_iter(files), ScanConfig(),
                        now=datetime.datetime(2026, 8, 28, 9, 30))
    rows = sheet_kv(write_xlsx(files, tmp_path / "r.xlsx", summary=s))
    assert rows["스캔 일시"] == "2026-08-28T09:30:00"
    assert rows["도구 버전"]
    assert "주민등록번호" in rows["검사한 종류(이번 실행)"]
    assert "외국인등록번호" in rows["⚠ 검사하지 않은 종류(이번 실행)"]
    assert "--enable foreign" in rows["⚠ 검사하지 않은 종류(이번 실행)"]
