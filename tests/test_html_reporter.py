import datetime

from pii_scanner.config import ScanConfig
from pii_scanner.core.models import FileResult, PiiType, Status
from pii_scanner.reporters.summary import stamp_scan_meta, summarize_iter
from tests.conftest import hit, write_html


def test_html_kpi_location_and_no_raw(tmp_path):
    fr = FileResult(path="/x/a.pdf", hits=[hit(location="p.2 L5"), hit(status=Status.MASKED)])
    html = write_html([fr], tmp_path / "r.html")
    assert "마스킹률" in html
    assert "50.0" in html            # 1 masked / 2 total
    assert "위치" in html and "p.2 L5" in html
    assert "900101-1******" in html
    assert "1234568" not in html     # 원문 미기록


def test_html_escapes_path_metacharacters(tmp_path):
    """파일 경로/이름의 HTML 메타문자가 이스케이프되어야 함 (XSS/레이아웃 깨짐 방지)."""
    fr = FileResult(path='/data/<b>weird</b> & "name".txt',
                    hits=[hit(PiiType.EMAIL, snippet="ho****@x.com")])
    html = write_html([fr], tmp_path / "r.html")
    assert "<b>weird</b>" not in html
    assert "&lt;b&gt;" in html
    assert "&amp;" in html


def test_html_states_skipped_and_unreadable_sources(tmp_path):
    """읽지 못한 폴더·암호화로 건너뛴 파일은 '개인정보 없음'이 아니라는 것을 리포트가 직접 말해야 한다."""
    files = [FileResult(path="/d/locked.docx", encrypted=True),
             FileResult(path="/x/a.xlsx", corp_filtered=7),
             FileResult(path="/인사팀/급여", error="접근 실패: 권한 없음", unreadable=True)]
    html = write_html(files, tmp_path / "r.html")
    assert "암호화" in html and "/d/locked.docx" in html
    assert "법인번호 오탐 제거" in html and ">7<" in html
    assert "읽지 못한 폴더" in html
    assert "/인사팀/급여" in html
    assert "접근 실패: 권한 없음" in html
    assert "개인정보 없음" in html            # 오독 방지 문구


def test_html_omits_unreadable_section_when_none(tmp_path):
    assert "읽지 못한 폴더" not in write_html([FileResult(path="/a.txt")], tmp_path / "r.html")


def test_html_stream_caps_hits_table_and_notes_skipped(tmp_path):
    # T-014: 탐지 목록이 상한을 넘으면 생략 안내를 남기고 KPI 집계는 전체 기준 유지
    hits = [hit(PiiType.PHONE, snippet=f"010-****-{i:04d}") for i in range(5)]
    html = write_html([FileResult(path="/x/many.txt", hits=hits)], tmp_path / "r.html", max_hits=3)
    assert "010-****-0002" in html
    assert "010-****-0003" not in html
    assert "2건 생략" in html
    assert ">5<" in html                    # 노출 건수 KPI 는 전체(5)


def test_html_stream_keeps_key_pii_rows_when_cap_reached(tmp_path):
    """HTML 탐지 목록도 상한이 차면 고유식별정보부터 지켜야 한다 — 엑셀과 같은 이유(T-017 후속)."""
    noisy = FileResult(path="/x/contacts.csv",
                       hits=[hit(PiiType.EMAIL, snippet=f"a{i}@ex***.com") for i in range(10)])
    late = FileResult(path="/x/late.xlsx", hits=[hit()])
    assert "900101-1******" in write_html([noisy, late], tmp_path / "r.html", max_hits=3)


def test_html_stream_prefers_exposed_key_pii_over_masked(tmp_path):
    """고유식별정보 안에서도 '노출'이 '마스킹'보다 먼저다 — 마스킹이 노출을 밀어내면 안 된다.

    실측: 마스킹 건수가 노출보다 훨씬 많은 스캔에서, 상한이 전부 고유식별정보로 차더라도
    마스킹이 앞자리를 먹어 노출이 절반 넘게 잘려나갔다(T-017 후속2).
    """
    bulk = FileResult(path="/x/masked.xlsx",
                      hits=[hit(status=Status.MASKED, snippet=f"9001{i:02d}-*******")
                            for i in range(10)])
    late = FileResult(path="/x/late.xlsx", hits=[hit(snippet="800215-1******")])
    assert "800215-1******" in write_html([bulk, late], tmp_path / "r.html", max_hits=3)


def test_html_states_uncovered_types(tmp_path):
    files = [FileResult(path="/a.txt")]
    s = stamp_scan_meta(summarize_iter(files), ScanConfig(),
                        now=datetime.datetime(2026, 8, 28, 9, 30))
    html = write_html(files, tmp_path / "r.html", summary=s)
    assert "2026-08-28T09:30:00" in html
    assert "검사하지" in html and "외국인등록번호" in html
    assert "확인하지 않음" in html          # "없음"으로 오독되지 않게
