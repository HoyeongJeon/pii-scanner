import io
from contextlib import closing

from pii_scanner.core.extractors.base import Extractor


class HwpExtractor(Extractor):
    def extract(self, path: str) -> str:
        # pyhwp 는 선택 의존성([hwp] extra)이라 지연 import 하고, six 등 전이 의존성 누락을 안내로 바꾼다.
        try:
            from hwp5.hwp5txt import TextTransform
            from hwp5.xmlmodel import Hwp5File
        except ImportError as exc:
            raise ImportError(
                ".hwp 추출을 위해 pyhwp 와 전이 의존성(six 등)이 필요합니다. "
                "'pip install pyhwp six' 로 설치하거나 "
                "'pip install pii-scanner[hwp]' 를 사용하세요. "
                f"(원인: {exc})"
            ) from exc
        # pyhwp 0.1b15 의 XSLT 백엔드는 bytes 를 write 하므로 StringIO 가 아니라 BytesIO 여야 한다.
        buf = io.BytesIO()
        with closing(Hwp5File(path)) as hwp5file:
            TextTransform().transform_hwp5_to_text(hwp5file, buf)
        return buf.getvalue().decode("utf-8")
