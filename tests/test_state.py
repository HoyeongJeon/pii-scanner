import json

import pytest

from pii_scanner.connectors.state import ScanState
from pii_scanner.core.models import (
    KEY_PII_TYPES,
    Confidence,
    FileResult,
    PiiType,
    RiskLevel,
    Status,
)
from tests.conftest import hit


def test_scan_id_rejects_path_traversal(tmp_path):
    for bad in ["../evil", "a/b", "..", "x/../y", ""]:
        with pytest.raises(ValueError):
            ScanState(bad, base_dir=str(tmp_path))


def test_record_roundtrips_on_reopen(tmp_path):
    st = ScanState("scan1", base_dir=str(tmp_path))
    assert not st.is_done("/d/a.txt")
    st.record(FileResult(path="/d/a.txt", hits=[hit(location="Sheet1!C5")]))
    assert st.is_done("/d/a.txt")
    st.record(FileResult(path="/d/locked.docx", encrypted=True))
    st.record(FileResult(path="/d/b.xlsx", corp_filtered=4))
    st.record(FileResult(path="/d/bad.pdf", error="추출 실패: X"))

    st2 = ScanState("scan1", base_dir=str(tmp_path))      # 재개 시뮬레이션
    assert all(st2.is_done(p) for p in ["/d/a.txt", "/d/locked.docx", "/d/b.xlsx", "/d/bad.pdf"])
    a, locked, b, bad = st2.iter_results()
    assert a.hits[0].pii_type is PiiType.RRN
    assert a.hits[0].snippet == "900101-1******"
    assert a.hits[0].location == "Sheet1!C5"   # D-030: 없으면 재개 스캔 리포트에서 위치가 유실된다
    assert locked.encrypted is True
    assert b.corp_filtered == 4
    assert bad.error == "추출 실패: X"
    with open(st.jsonl_path, encoding="utf-8") as f:
        assert all(line.startswith('{"path": "') for line in f)


def test_truncated_last_line_is_tolerated(tmp_path):
    # 크래시로 마지막 줄이 잘려도 앞선 유효 레코드는 읽혀야 한다(재개 가능).
    st = ScanState("scan1", base_dir=str(tmp_path))
    st.record(FileResult(path="/d/a.txt", hits=[hit()]))
    with open(st.jsonl_path, "a", encoding="utf-8") as f:
        f.write('{"path": "/d/partial.txt", "hi')   # 잘린 줄(개행 없음)
    st2 = ScanState("scan1", base_dir=str(tmp_path))
    assert st2.is_done("/d/a.txt")
    assert not st2.is_done("/d/partial.txt")
    assert len(list(st2.iter_results())) == 1


def test_old_state_without_location_or_corp_filtered_loads(tmp_path):
    # 구형 state 파일(location·corp_filtered 키 없음) 호환
    st = ScanState("loc2", base_dir=str(tmp_path))
    with open(st.jsonl_path, "w", encoding="utf-8") as f:
        f.write(json.dumps({
            "path": "/d/old.txt", "error": None, "encrypted": False,
            "hits": [{"pii_type": "주민등록번호", "status": "노출",
                      "snippet": "900101-1******", "start": 0, "end": 14,
                      "confidence": "confirmed", "risk": "최상"}],
        }, ensure_ascii=False) + "\n")
    (fr,) = ScanState("loc2", base_dir=str(tmp_path)).iter_results()
    assert fr.hits[0].location is None
    assert fr.corp_filtered == 0


def test_state_and_report_vocabulary_is_stable():
    # state JSONL·리포트에 enum 값이 그대로 실린다 — 바꾸면 기존 state 를 못 읽고 리포트 문구가 바뀐다
    assert [t.value for t in PiiType] == [
        "주민등록번호", "외국인등록번호", "여권번호", "운전면허번호", "휴대폰", "유선전화", "이메일"]
    assert [s.value for s in Status] == ["노출", "마스킹"]
    assert [c.value for c in Confidence] == ["confirmed", "추정"]
    assert [r.value for r in RiskLevel] == ["최상", "높음", "중간", "낮음"]
    # 고유식별정보(D-001, PIPA 시행령 제19조) — 리포트 상한이 차도 먼저 수록
    assert KEY_PII_TYPES == (PiiType.RRN, PiiType.FOREIGN, PiiType.PASSPORT, PiiType.DRIVER)


def test_cursor_persist(tmp_path):
    st = ScanState("scan1", base_dir=str(tmp_path))
    assert st.load_cursor() is None
    st.save_cursor("CUR123")
    assert ScanState("scan1", base_dir=str(tmp_path)).load_cursor() == "CUR123"
