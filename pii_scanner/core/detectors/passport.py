import re
from collections.abc import Iterator

from pii_scanner.core.detectors.base import Detector
from pii_scanner.core.masking import count_digits, count_masks
from pii_scanner.core.models import (
    Confidence,
    PiiHit,
    PiiType,
    RiskLevel,
    Status,
)

# masking.MASK_CHARS 와 같은 셋이어야 count_masks 판정과 어긋나지 않는다.
_MASK = r"\*●■○xX＊"
# 여권 종류 글자(공식): M복수 S단수 R거주 O관용 D외교 T여행증명서. 이 화이트리스트로 접수·관리 코드
# 오탐을 막는다(D-034 실측: 여권 노출 hit 의 대부분이 그런 코드였다). 체크섬이 없어 항상 추정 등급.
_TYPE = "MSRODT"

_PAT = re.compile(
    rf"(?<![A-Za-z0-9{_MASK}])"
    rf"(?:"
    rf"[{_TYPE}][0-9{_MASK}]{{3}}[A-Z{_MASK}][0-9{_MASK}]{{4}}"  # 차세대(2020~) M123A4567
    rf"|"
    rf"[{_TYPE}][0-9{_MASK}]{{8}}"                               # 구형 M12345678
    rf")"
    rf"(?![A-Za-z0-9{_MASK}])"
)


class PassportDetector(Detector):
    pii_type = PiiType.PASSPORT
    risk = RiskLevel.CRITICAL

    def find(self, text: str) -> Iterator[PiiHit]:
        for m in _PAT.finditer(text):
            letter, body = m.group(0)[0], m.group(0)[1:]
            if count_digits(body) == 0:
                continue
            status = Status.MASKED if count_masks(body) >= 4 else Status.EXPOSED
            yield self._hit(m, status, f"{letter}{body[:3]}{'*' * 5}", Confidence.PRESUMED)
