import datetime

import pii_scanner
from pii_scanner.config import ScanConfig
from pii_scanner.core.models import FileResult, PiiType, Status
from pii_scanner.reporters.summary import Summary, stamp_scan_meta, summarize_iter
from tests.conftest import hit


def test_masking_rate_and_counts():
    s = summarize_iter([
        FileResult(path="/x/a.txt", hits=[hit(), hit(), hit(status=Status.MASKED)],
                   corp_filtered=3),
        FileResult(path="/x/bad.txt", error="추출 실패: X", corp_filtered=2),
    ])
    assert s.total_files == 2
    assert s.error_files == 1
    assert s.exposed == 2
    assert s.masked == 1
    assert round(s.masking_rate, 1) == 33.3   # 1 / (2+1) * 100
    assert s.by_type[PiiType.RRN]["exposed"] == 2
    assert s.corp_filtered == 5
    assert summarize_iter([]).masking_rate == 100.0


def test_encrypted_and_unreadable_are_counted_apart_from_hits():
    """읽지 못한 폴더는 '스캔한 파일'도 '추출 실패'도 아니다 — 섞으면 커버리지가 좋아 보인다."""
    s = summarize_iter([
        FileResult(path="/a.txt"),
        FileResult(path="/d/locked.docx", encrypted=True, hits=[hit()]),
        FileResult(path="/hr", error="접근 실패: 권한 없음", unreadable=True),
    ])
    assert s.unreadable_paths == 1
    assert s.encrypted_files == 1
    assert s.total_files == 2
    assert s.error_files == 0
    assert s.exposed == s.masked == 0   # 암호화 파일이 hits 집계로 새지 않는다


def test_stamp_scan_meta_records_provenance_deterministically():
    s = stamp_scan_meta(Summary(), ScanConfig(),
                        now=datetime.datetime(2026, 8, 28, 9, 30, 0, 123456))
    assert s.scanned_at == "2026-08-28T09:30:00"      # ISO8601, 마이크로초 제거
    assert s.tool_version == pii_scanner.__version__
    assert "주민등록번호" in s.active_types
    assert any("외국인등록번호" in t for t in s.inactive_types)
