import pytest

from pii_scanner.core.checksum import corp_reg_checksum_valid, rrn_checksum_valid


@pytest.mark.parametrize("fn,value,expected", [
    (rrn_checksum_valid, "9001011234568", True),
    (rrn_checksum_valid, "9001011234567", False),
    (rrn_checksum_valid, "12345", False),
    (rrn_checksum_valid, "90010112345*8", False),
    # 합성 법인등록번호 — 실존 기업 번호 사용 금지
    (corp_reg_checksum_valid, "1101110006240", True),
    (corp_reg_checksum_valid, "1101110006241", False),
    (corp_reg_checksum_valid, "12345", False),
    (corp_reg_checksum_valid, "11011100062400", False),
    (corp_reg_checksum_valid, "110111000624X", False),
])
def test_checksum(fn, value, expected):
    assert fn(value) is expected
