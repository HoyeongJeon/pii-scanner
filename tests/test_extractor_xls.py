import pytest
import xlrd
import xlwt

import pii_scanner.core.extractors.office as off
from pii_scanner.core.extractors import EncryptedFileError
from pii_scanner.core.extractors.office import XlsExtractor


def _make_xls(path, rows):
    """xlwt 로 합성 .xls 작성(테스트 전용 — 실제 문서는 절대 건드리지 않음)."""
    wb = xlwt.Workbook()
    ws = wb.add_sheet("Sheet1")
    for r, row in enumerate(rows):
        for c, val in enumerate(row):
            ws.write(r, c, val)
    wb.save(str(path))


def test_xls_roundtrip_extracts_cell_text(tmp_path):
    f = tmp_path / "a.xls"
    _make_xls(f, [["홍길동", "900101-1234568"], ["연락처", "010-1234-5678"]])
    text = XlsExtractor().extract(str(f))
    assert "홍길동" in text
    assert "900101-1234568" in text          # 탐지기가 잡을 수 있게 셀 값이 텍스트로 나와야
    assert "010-1234-5678" in text


def test_xls_encrypted_maps_to_encrypted(tmp_path, monkeypatch):
    def boom(path):
        raise xlrd.XLRDError("Workbook is encrypted")
    monkeypatch.setattr(off.xlrd, "open_workbook", boom)
    f = tmp_path / "locked.xls"; f.write_bytes(b"\xD0\xCF\x11\xE0")
    with pytest.raises(EncryptedFileError):
        XlsExtractor().extract(str(f))


def test_xls_non_encryption_xlrderror_propagates(tmp_path, monkeypatch):
    # 손상 등 비암호화 XLRDError 는 암호화로 오분류하지 않고 그대로 전파(보수적).
    def boom(path):
        raise xlrd.XLRDError("corrupt or unsupported file")
    monkeypatch.setattr(off.xlrd, "open_workbook", boom)
    f = tmp_path / "bad.xls"; f.write_bytes(b"\xD0\xCF\x11\xE0")
    with pytest.raises(xlrd.XLRDError) as ei:
        XlsExtractor().extract(str(f))
    assert not isinstance(ei.value, EncryptedFileError)


def test_xls_registered_in_map_and_config():
    from pii_scanner.config import ScanConfig
    from pii_scanner.core.extractors import get_extractor
    assert ".xls" in ScanConfig().extensions
    assert isinstance(get_extractor("x.xls"), XlsExtractor)


def test_xls_end_to_end_scan_detects_rrn(tmp_path):
    from pii_scanner.config import ScanConfig
    from pii_scanner.core.scanner import scan_paths
    _make_xls(tmp_path / "members.xls", [["주민", "900101-1234568"]])
    result = scan_paths([str(tmp_path)], ScanConfig())
    assert len(result.files) == 1
    assert result.files[0].hits          # 주민번호가 탐지돼야(스캐너가 .xls 를 집어 추출·탐지)


def test_xls_extract_located_labels_cells(tmp_path):
    f = tmp_path / "a.xls"
    _make_xls(f, [["이름", "연락처"], ["홍길동", "010-1234-5678"]])
    text, locator = XlsExtractor().extract_located(str(f))
    assert locator.label(text.index("이름")) == "Sheet1!A1"
    assert locator.label(text.index("010-1234-5678")) == "Sheet1!B2"
    assert XlsExtractor().extract(str(f)) == text


def test_xls_that_is_really_xlsx_is_read_as_xlsx(tmp_path):
    # 실제 스캔에서 .xls 로 읽기 실패한 파일 대부분이 ZIP(xlsx) 내용이었다.
    import openpyxl
    wb = openpyxl.Workbook()
    wb.active.title = "통계"
    wb.active.append(["홍길동", "900101-1234568"])
    src = tmp_path / "real.xlsx"
    wb.save(str(src))
    f = tmp_path / "disguised.xls"
    f.write_bytes(src.read_bytes())
    text, locator = XlsExtractor().extract_located(str(f))
    assert "900101-1234568" in text
    assert locator.label(text.index("900101-1234568")) == "통계!B1"


def test_xls_that_is_really_html_table_is_read_as_text(tmp_path):
    html = ('<html><head><meta http-equiv="Content-Type" content="text/html; charset=ks_c_5601-1987">'
            '<style>td{color:red}</style></head><body><table>'
            '<tr><th>성명</th><th>주민번호</th></tr>'
            '<tr><td>홍길동</td><td>900101-1234568</td></tr>'
            '<tr><td>A&amp;B</td><td>010-1234-5678</td></tr></table></body></html>')
    f = tmp_path / "export.xls"
    f.write_bytes(html.encode("cp949"))
    text = XlsExtractor().extract(str(f))
    assert "홍길동" in text and "900101-1234568" in text and "010-1234-5678" in text
    assert "A&B" in text
    assert "<td>" not in text and "color:red" not in text
    assert "홍길동900101" not in text            # 셀 경계가 붙지 않아야 탐지 경계가 산다


def test_xls_that_is_really_csv_text_is_read_as_text(tmp_path):
    f = tmp_path / "list.xls"
    f.write_bytes("성명,주민번호\n홍길동,900101-1234568\n".encode("cp949"))
    text = XlsExtractor().extract(str(f))
    assert "900101-1234568" in text and "홍길동" in text


def test_xls_disguised_xlsx_end_to_end_detects_rrn(tmp_path):
    import openpyxl

    from pii_scanner.config import ScanConfig
    from pii_scanner.core.scanner import scan_paths
    wb = openpyxl.Workbook()
    wb.active.append(["주민", "900101-1234568"])
    src = tmp_path / "x.xlsx"
    wb.save(str(src))
    (tmp_path / "x.xlsx").rename(tmp_path / "members.xls")
    result = scan_paths([str(tmp_path)], ScanConfig())
    assert len(result.files) == 1
    assert result.files[0].error is None
    assert result.files[0].hits


def test_xls_real_ole_that_xlrd_cannot_read_still_fails(tmp_path):
    f = tmp_path / "broken.xls"
    f.write_bytes(b"\xD0\xCF\x11\xE0\xA1\xB1\x1A\xE1" + b"\x00" * 600)
    with pytest.raises(Exception) as ei:
        XlsExtractor().extract(str(f))
    assert not isinstance(ei.value, EncryptedFileError)


def test_xls_text_with_angle_brackets_is_not_treated_as_markup(tmp_path):
    f = tmp_path / "memo.xls"
    f.write_bytes("비고\t<900101-1234568>\n".encode("cp949"))
    assert "<900101-1234568>" in XlsExtractor().extract(str(f))
