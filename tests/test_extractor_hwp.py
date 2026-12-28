import os
import sys
from unittest.mock import MagicMock

import pytest

from pii_scanner.core.extractors.hwp import HwpExtractor

FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures", "synthetic.hwp")

try:
    import hwp5.dataio  # noqa: F401  — six 를 가장 먼저 끌어당기는 모듈
    _hwp5_importable = True
except Exception:
    _hwp5_importable = False


@pytest.mark.skipif(_hwp5_importable, reason="pyhwp(six 포함)가 정상 설치된 환경 — 의존성 누락 경로 테스트 불필요")
def test_hwp_extract_missing_dep_raises_import_error(tmp_path):
    """six 등 전이 의존성 누락 시 extract() 가 ModuleNotFoundError 가 아닌
    ImportError 를 발생시키고 'pyhwp' 와 설치 힌트를 메시지에 포함해야 한다."""
    dummy = tmp_path / "dummy.hwp"
    dummy.write_bytes(b"not a real hwp")
    with pytest.raises(ImportError, match="pyhwp"):
        HwpExtractor().extract(str(dummy))


@pytest.mark.skipif(not os.path.exists(FIXTURE),
                    reason="합성 .hwp 픽스처 필요 (Windows+한글에서 가짜 데이터로 생성 후 커밋)")
def test_hwp_extract_returns_text():
    assert HwpExtractor().extract(FIXTURE)


def test_hwp_extract_uses_bytesio_and_decodes(tmp_path, monkeypatch):
    """pyhwp 0.1b15 의 XSLT 백엔드(_lxml.py:_transform)는 binary stream 계약을 가지며
    ``output.write(bytes(result))`` 를 수행한다. 따라서 dest 는 BytesIO 여야 하고 결과는 str 로 디코딩한다."""
    dummy = tmp_path / "dummy.hwp"
    dummy.write_bytes(b"fake")

    def fake_transform(hwp5file, dest):
        dest.write("합성텍스트\n".encode("utf-8"))

    hwp5txt = MagicMock()
    hwp5txt.TextTransform.return_value.transform_hwp5_to_text = fake_transform
    monkeypatch.setitem(sys.modules, "hwp5", MagicMock())
    monkeypatch.setitem(sys.modules, "hwp5.hwp5txt", hwp5txt)
    monkeypatch.setitem(sys.modules, "hwp5.xmlmodel", MagicMock())

    assert HwpExtractor().extract(str(dummy)) == "합성텍스트\n"
