import html
import io
import os
import re

import docx
import openpyxl
import xlrd

from pii_scanner.core.extractors.base import EncryptedFileError, Extractor
from pii_scanner.core.locate import CellLocationIndex, LineLocator, Locator

# 비밀번호 걸린 OOXML 은 OLE 복합문서로 저장된다.
_OLE_MAGIC = b"\xD0\xCF\x11\xE0\xA1\xB1\x1A\xE1"
_ZIP_MAGIC = b"PK\x03\x04"


def _raise_if_encrypted(path: str) -> None:
    with open(path, "rb") as f:
        if f.read(8) == _OLE_MAGIC:
            raise EncryptedFileError(f"암호화된 OOXML 추정(OLE 컨테이너): {os.path.basename(path)}")


class DocxExtractor(Extractor):
    def extract(self, path: str) -> str:
        _raise_if_encrypted(path)
        d = docx.Document(path)
        parts = [p.text for p in d.paragraphs]
        for table in d.tables:
            for row in table.rows:
                parts.extend(cell.text for cell in row.cells)
        return "\n".join(parts)


def _cells_to_text(sheets) -> tuple[str, Locator]:
    # 셀 조각·라벨 문자열을 쌓으면 수천만 셀 시트에서 라벨만 수 GB 였다(T-018).
    # 텍스트는 버퍼에 이어 쓰고 위치는 정수 배열로만 담는다. 셀 사이는 "\n" — "\n".join 과 같다.
    buf = io.StringIO()
    idx = CellLocationIndex()
    pos = 0
    for title, cells in sheets:
        idx.sheet(title)
        for row, col, s in cells:
            if pos:
                buf.write("\n")
            idx.add(pos, row, col)
            buf.write(s)
            pos += len(s) + 1
    return buf.getvalue(), idx.build()


def _read_openpyxl(src) -> tuple[str, Locator]:
    wb = openpyxl.load_workbook(src, read_only=True, data_only=True)
    try:
        # value 검사가 좌표 접근보다 먼저여야 한다 — EmptyCell 에는 좌표가 없다.
        return _cells_to_text(
            (ws.title, ((c.row, c.column, str(c.value))
                        for row in ws.iter_rows() for c in row if c.value is not None))
            for ws in wb.worksheets
        )
    finally:
        wb.close()


def _xls_cells(sheet):
    for r in range(sheet.nrows):
        for c in range(sheet.ncols):
            v = sheet.cell_value(r, c)
            if v != "":
                yield r + 1, c + 1, str(v)


_KOREAN_CHARSETS = {"ks_c_5601-1987", "ks_c_5601", "euc-kr", "euckr", "korean", "cp949",
                    "windows-949", "x-windows-949", "uhc"}
_CHARSET = re.compile(rb"""(?:charset|encoding)\s*=\s*["']?([A-Za-z0-9_.:-]+)""", re.I)
_DROP_BLOCKS = re.compile(r"<!--.*?-->|<(script|style)\b.*?</\1\s*>", re.I | re.S)
_CELL_END = re.compile(r"</(?:td|th|tr|p|div|li|cell|row|data)\s*>|<br\s*/?>", re.I)
_TAG = re.compile(r"<[^>]*>")
_MARKUP = re.compile(r"<\s*(?:!doctype|html|head|body|table|tr|td|meta|\?xml|workbook)\b", re.I)
_BLANKS = re.compile(r"[ \t\r\f\v\xa0]*\n[\s\xa0]*")


def _decode_text(raw: bytes) -> str:
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw[3:].decode("utf-8", errors="replace")
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16", errors="replace")
    encs = ["utf-8", "cp949"]
    m = _CHARSET.search(raw[:4096])
    if m:
        declared = m.group(1).decode("ascii").lower()
        encs.insert(0, "cp949" if declared in _KOREAN_CHARSETS else declared)
    for enc in encs:
        try:
            return raw.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode("utf-8", errors="replace")


def _markup_to_text(text: str) -> str:
    text = _DROP_BLOCKS.sub(" ", text)
    text = _CELL_END.sub("\n", text)
    text = html.unescape(_TAG.sub(" ", text))
    return _BLANKS.sub("\n", text).strip()


def _looks_like_text(raw: bytes) -> bool:
    head = raw[:4096]
    return head[:2] in (b"\xff\xfe", b"\xfe\xff") or b"\x00" not in head


class XlsxExtractor(Extractor):
    def extract(self, path: str) -> str:
        return self.extract_located(path)[0]

    def extract_located(self, path: str) -> tuple[str, Locator]:
        _raise_if_encrypted(path)
        return _read_openpyxl(path)


class XlsExtractor(Extractor):
    """구 엑셀 .xls(BIFF).

    정상 .xls 도 OLE 라 _raise_if_encrypted 를 쓰지 않고, xlrd 의 'encrypted' 오류로만 암호화를 판정한다.
    확장자만 .xls 인 파일(실제로는 xlsx·HTML 표가 많다)은 내용으로 갈라 xlsx 는 openpyxl 로,
    텍스트·HTML 은 글자로 읽는다. 진짜 OLE 의 실패는 그대로 던진다.
    """

    def extract(self, path: str) -> str:
        return self.extract_located(path)[0]

    def extract_located(self, path: str) -> tuple[str, Locator]:
        with open(path, "rb") as f:
            head = f.read(8)
            if head.startswith(_ZIP_MAGIC):
                return _read_openpyxl(f)           # 파일 객체로 넘겨야 openpyxl 의 확장자 검사를 피한다
        try:
            book = xlrd.open_workbook(path)
        except xlrd.XLRDError as exc:
            if "encrypt" in str(exc).lower():
                raise EncryptedFileError(f"암호화된 xls: {path}") from exc
            if head[:4] == _OLE_MAGIC[:4]:
                raise
            with open(path, "rb") as f:
                raw = f.read()
            if not _looks_like_text(raw):
                raise
            text = _decode_text(raw)
            if _MARKUP.search(text):
                text = _markup_to_text(text)
            return text, LineLocator(text)
        return _cells_to_text((sheet.name, _xls_cells(sheet)) for sheet in book.sheets())
