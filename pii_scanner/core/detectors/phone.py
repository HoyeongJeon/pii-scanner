import re
from collections.abc import Iterator

from pii_scanner.core.detectors.base import Detector
from pii_scanner.core.masking import DASHES, count_masks
from pii_scanner.core.models import (
    Confidence,
    PiiHit,
    PiiType,
    RiskLevel,
    Status,
)

_SEP = rf"[{re.escape(DASHES)}\s]?"
_MOBILE = re.compile(
    rf"(?<![0-9])(01[016789]){_SEP}([0-9*●■○xX＊]{{3,4}}){_SEP}(\d{{4}})(?![0-9])"
)
_LANDLINE = re.compile(
    rf"(?<![0-9])(0\d{{1,2}}){_SEP}(\d{{3,4}}){_SEP}(\d{{4}})(?![0-9])"
)


class MobileDetector(Detector):
    pii_type = PiiType.PHONE
    risk = RiskLevel.HIGH

    def find(self, text: str) -> Iterator[PiiHit]:
        for m in _MOBILE.finditer(text):
            head, mid, tail = m.groups()
            status = Status.MASKED if count_masks(mid) >= 3 else Status.EXPOSED
            yield self._hit(m, status, f"{head}-****-{tail}", Confidence.CONFIRMED)


class LandlineDetector(Detector):
    pii_type = PiiType.LANDLINE
    risk = RiskLevel.LOW

    def find(self, text: str) -> Iterator[PiiHit]:
        for m in _LANDLINE.finditer(text):
            head, _, tail = m.groups()
            if head.startswith("01") and len(head) == 3:
                continue  # 휴대폰은 MobileDetector 소관
            yield self._hit(m, Status.EXPOSED, f"{head}-***-{tail}", Confidence.PRESUMED)
