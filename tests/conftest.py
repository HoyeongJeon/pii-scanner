import openpyxl
import pytest

import pii_scanner.core.scanner as scanner
from pii_scanner.connectors.base import Connector, SourceFile
from pii_scanner.core.extractors.base import Extractor
from pii_scanner.core.models import Confidence, PiiHit, PiiType, RiskLevel, Status
from pii_scanner.reporters.excel import write_excel_stream
from pii_scanner.reporters.html import write_html_stream
from pii_scanner.reporters.summary import summarize_iter

_RISK = {PiiType.RRN: RiskLevel.CRITICAL, PiiType.PHONE: RiskLevel.HIGH,
         PiiType.EMAIL: RiskLevel.MEDIUM}


def hit(pii_type=PiiType.RRN, status=Status.EXPOSED, snippet="900101-1******", **kw):
    return PiiHit(pii_type, status, snippet, 0, 13, Confidence.CONFIRMED, _RISK[pii_type], **kw)


def write_xlsx(files, out, summary=None, **kw):
    files = list(files)
    write_excel_stream(iter(files), str(out), summary or summarize_iter(files), **kw)
    return openpyxl.load_workbook(str(out))


def write_html(files, out, summary=None, **kw):
    files = list(files)
    write_html_stream(iter(files), str(out), summary or summarize_iter(files), **kw)
    return out.read_text(encoding="utf-8")


def sheet_rows(wb, name):
    return list(wb[name].iter_rows(values_only=True))


def sheet_kv(wb, name="summary"):
    return {str(r[0]): r[1] for r in wb[name].iter_rows(values_only=True) if r[0]}


def workbook_text(wb):
    return " ".join(str(v) for ws in wb.worksheets for row in ws.iter_rows(values_only=True)
                    for v in row if v is not None)


class FakeSF(SourceFile):
    def __init__(self, path):
        self.logical_path = path
        self.exited = False

    def __enter__(self):
        return self.logical_path

    def __exit__(self, *exc):
        self.exited = True


class FakeConn(Connector):
    """batches 하나가 한 페이지. 원소는 SourceFile 또는 경로 문자열."""

    def __init__(self, *batches):
        self.batches = [[FakeSF(x) if isinstance(x, str) else x for x in b] for b in batches]

    def iter_files(self, config):
        for b in self.batches:
            yield from b

    def iter_batches(self, config):
        yield from self.batches


@pytest.fixture
def fake_extract(monkeypatch):
    """경로별로 추출 텍스트를 돌려주거나 예외를 던지는 추출기를 scanner 에 주입한다."""
    def install(behavior):
        class _Ext(Extractor):
            def __init__(self, path):
                self.path = path

            def extract(self, local):
                v = behavior[self.path]
                if isinstance(v, Exception):
                    raise v
                return v
        monkeypatch.setattr(scanner, "get_extractor", _Ext)
    return install
