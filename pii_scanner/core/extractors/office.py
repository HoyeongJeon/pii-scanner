from __future__ import annotations

import html
import io
import os
import re

import docx
import openpyxl
import xlrd

from pii_scanner.core.extractors.base import EncryptedFileError, Extractor
from pii_scanner.core.locate import CellLocationIndex, LineLocator, Locator

# 비밀번호 걸린 OOXML 은 OLE 복합문서로 저장된다 — 이 매직으로 시작하면 암호화로 판정.
_OLE_MAGIC = b"\xD0\xCF\x11\xE0\xA1\xB1\x1A\xE1"


def _raise_if_encrypted(path: str) -> None:
    with open(path, "rb") as f:
        head = f.read(8)
    if head == _OLE_MAGIC:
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


def _read_openpyxl(src) -> tuple[str, Locator]:
    wb = openpyxl.load_workbook(src, read_only=True, data_only=True)
    # 셀 조각을 리스트에, 라벨을 문자열로 쌓으면 대형 시트에서 메모리가 터진다(T-018:
    # 수천만 셀이면 라벨만 수 GB). 텍스트는 버퍼에 이어 쓰고 위치는 정수 배열로만 담는다.
    buf = io.StringIO()
    idx = CellLocationIndex()
    pos = 0
    try:
        for ws in wb.worksheets:
            idx.sheet(ws.title)
            for row in ws.iter_rows():
                for cell in row:
                    if cell.value is not None:     # EmptyCell(value=None)은 좌표 접근 전에 걸러짐
                        s = str(cell.value)
                        if pos:
                            buf.write("\n")        # 첫 셀 앞에는 안 붙임 → "\n".join 과 동일
                        idx.add(pos, cell.row, cell.column)
                        buf.write(s)
                        pos += len(s) + 1
    finally:
        wb.close()
    return buf.getvalue(), idx.build()


_ZIP_MAGIC = b"PK\x03\x04"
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
    """구 엑셀 .xls(BIFF) — xlrd 로 읽기 전용 텍스트 추출.

    .xls 는 정상도 OLE(D0CF11E0)라 _raise_if_encrypted(OOXML 용 매직 검사)를 쓰지 않는다.
    암호화는 xlrd 가 던지는 XLRDError('...encrypted...') 신호로만 판정한다(보수적).
    확장자만 .xls 인 파일(실제로는 xlsx 이거나 HTML 표인 경우가 많다)은
    내용으로 갈라 xlsx 는 openpyxl 로, 텍스트·HTML 은 글자로 읽는다. 진짜 OLE 의 실패는 그대로 던진다.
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
        buf = io.StringIO()
        idx = CellLocationIndex()                  # xlsx 와 같은 이유(T-018)
        pos = 0
        for sheet in book.sheets():
            idx.sheet(sheet.name)
            for r in range(sheet.nrows):
                for c in range(sheet.ncols):
                    v = sheet.cell_value(r, c)
                    if v != "":
                        s = str(v)
                        if pos:
                            buf.write("\n")
                        idx.add(pos, r + 1, c + 1)   # xlrd 는 0-기준 → 1-기준으로
                        buf.write(s)
                        pos += len(s) + 1
        return buf.getvalue(), idx.build()
