import re
from collections.abc import Iterator

from pii_scanner.core.detectors.base import Detector
from pii_scanner.core.models import (
    Confidence,
    PiiHit,
    PiiType,
    RiskLevel,
    Status,
)

_PAT = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")


def _snippet(addr: str) -> str:
    local, _, domain = addr.partition("@")
    keep = min(2, max(1, len(local) - 1))
    return f"{local[:keep]}{'*' * min(5, max(1, len(local) - keep))}@{domain}"


class EmailDetector(Detector):
    pii_type = PiiType.EMAIL
    risk = RiskLevel.MEDIUM

    def find(self, text: str) -> Iterator[PiiHit]:
        for m in _PAT.finditer(text):
            yield self._hit(m, Status.EXPOSED, _snippet(m.group(0)), Confidence.CONFIRMED)
