import re
from collections.abc import Iterator

from pii_scanner.core.detectors.base import Detector
from pii_scanner.core.masking import SEPARATOR_CLASS, count_masks, strip_separators
from pii_scanner.core.models import (
    Confidence,
    PiiHit,
    PiiType,
    RiskLevel,
    Status,
)

# 2-2-6-2 (지역 연도 일련 검증). 구분자를 필수로 둬서 평범한 12자리 숫자열(주문번호·계좌·타임스탬프)을
# 운전면허로 오탐하지 않는다. 구분자에 개행이 없어야 줄을 넘긴 매치가 뒤의 진짜 번호를 삼키지 않는다.
_PAT = re.compile(
    rf"(?<![0-9A-Za-z])([0-9*●■○xX＊]{{2}}){SEPARATOR_CLASS}([0-9*●■○xX＊]{{2}}){SEPARATOR_CLASS}"
    rf"([0-9*●■○xX＊]{{6}}){SEPARATOR_CLASS}([0-9*●■○xX＊]{{2}})(?![0-9])"
)


class DriverDetector(Detector):
    pii_type = PiiType.DRIVER
    risk = RiskLevel.CRITICAL

    def find(self, text: str) -> Iterator[PiiHit]:
        for m in _PAT.finditer(text):
            norm = strip_separators(m.group(0))
            if len(norm) != 12:
                continue
            status = Status.MASKED if count_masks(norm) >= 6 else Status.EXPOSED
            yield self._hit(m, status, f"{norm[:4]}-{'*' * 6}-**", Confidence.PRESUMED)
