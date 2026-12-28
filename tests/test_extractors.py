import docx
import openpyxl
import pytest

import pii_scanner.core.extractors.pdf as pdfmod
from pii_scanner.config import ScanConfig
from pii_scanner.core.extractors import (
    EncryptedFileError,
    UnsupportedFormat,
    get_extractor,
)
from pii_scanner.core.extractors.hwpx import HwpxExtractor
from pii_scanner.core.extractors.office import (
    DocxExtractor,
    XlsExtractor,
    XlsxExtractor,
)
from pii_scanner.core.extractors.plaintext import PlaintextExtractor


@pytest.mark.parametrize("path,cls", [
    ("/x/a.txt", PlaintextExtractor),
    ("/x/a.HWPX", HwpxExtractor),           # 대소문자 무시
    ("x.xls", XlsExtractor),
])
def test_extension_maps_to_extractor(path, cls):
    assert isinstance(get_extractor(path), cls)


def test_unsupported_extension_raises_and_xls_is_scanned():
    with pytest.raises(UnsupportedFormat):
        get_extractor("/x/a.zip")
    assert ".xls" in ScanConfig().extensions


def test_plaintext_utf8_and_cp949_fallback(tmp_path):
    (tmp_path / "a.txt").write_text("홍길동 900101-1234568", encoding="utf-8")
    (tmp_path / "b.txt").write_bytes("한글본문".encode("cp949"))
    assert "900101-1234568" in PlaintextExtractor().extract(str(tmp_path / "a.txt"))
    assert "한글본문" in PlaintextExtractor().extract(str(tmp_path / "b.txt"))


def test_docx_extract(tmp_path):
    p = tmp_path / "a.docx"
    d = docx.Document()
    d.add_paragraph("홍길동 900101-1234568")
    d.save(str(p))
    assert "900101-1234568" in DocxExtractor().extract(str(p))


def test_xlsx_extract_located_labels_cells(tmp_path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Sheet1"
    ws["A1"] = "이름"
    ws["C5"] = "kim@example.com"
    f = tmp_path / "m.xlsx"
    wb.save(str(f))

    text, locator = XlsxExtractor().extract_located(str(f))
    assert locator.label(text.index("이름")) == "Sheet1!A1"
    assert locator.label(text.index("kim@example.com")) == "Sheet1!C5"
    # extract()와 텍스트 동등 — 탐지 결과가 달라지지 않아야 한다
    assert XlsxExtractor().extract(str(f)) == text


_OLE = b"\xD0\xCF\x11\xE0\xA1\xB1\x1A\xE1" + b"\x00" * 16


@pytest.mark.parametrize("ext,cls", [("docx", DocxExtractor), ("xlsx", XlsxExtractor)])
def test_office_ole_magic_raises_encrypted(tmp_path, ext, cls):
    f = tmp_path / f"locked.{ext}"
    f.write_bytes(_OLE)
    with pytest.raises(EncryptedFileError):
        cls().extract(str(f))


def test_office_non_ole_does_not_raise_encrypted(tmp_path):
    # zip 헤더(PK)로 시작하는 가짜 파일 — 암호화로 오판하면 안 됨(파싱은 다른 에러로 실패 가능)
    f = tmp_path / "plain.docx"
    f.write_bytes(b"PK\x03\x04rest")
    with pytest.raises(Exception) as ei:
        DocxExtractor().extract(str(f))
    assert not isinstance(ei.value, EncryptedFileError)


def test_pdf_encryption_error_maps_to_encrypted(tmp_path, monkeypatch):
    from pdfminer.pdfdocument import PDFEncryptionError

    def boom(path):
        raise PDFEncryptionError("password required")
    monkeypatch.setattr(pdfmod, "extract_text", boom)

    f = tmp_path / "locked.pdf"; f.write_bytes(b"%PDF-1.4")
    with pytest.raises(EncryptedFileError):
        pdfmod.PdfExtractor().extract(str(f))
