from __future__ import annotations

import os

from pii_scanner.core.extractors.base import EncryptedFileError
from pii_scanner.core.extractors.hwp import HwpExtractor
from pii_scanner.core.extractors.hwpx import HwpxExtractor
from pii_scanner.core.extractors.ocr import ImageOcrExtractor
from pii_scanner.core.extractors.office import (
    DocxExtractor,
    XlsExtractor,
    XlsxExtractor,
)
from pii_scanner.core.extractors.pdf import PdfExtractor
from pii_scanner.core.extractors.plaintext import PlaintextExtractor


class UnsupportedFormat(Exception):
    pass


_MAP = {
    ".txt": PlaintextExtractor,
    ".csv": PlaintextExtractor,
    ".hwpx": HwpxExtractor,
    ".docx": DocxExtractor,
    ".xlsx": XlsxExtractor,
    ".xls": XlsExtractor,
    ".pdf": PdfExtractor,
    ".hwp": HwpExtractor,
    ".png": ImageOcrExtractor,
    ".jpg": ImageOcrExtractor,
    ".jpeg": ImageOcrExtractor,
}


def get_extractor(path: str):
    ext = os.path.splitext(path)[1].lower()
    cls = _MAP.get(ext)
    if cls is None:
        raise UnsupportedFormat(ext)
    return cls()
