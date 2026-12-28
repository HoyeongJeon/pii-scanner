from abc import ABC, abstractmethod
from collections.abc import Iterator

from pii_scanner.core.models import (
    Confidence,
    PiiHit,
    PiiType,
    RiskLevel,
    Status,
)


class Detector(ABC):
    pii_type: PiiType
    risk: RiskLevel

    @abstractmethod
    def find(self, text: str) -> Iterator[PiiHit]:
        ...

    def _hit(self, m, status: Status, snippet: str, confidence: Confidence, **kw) -> PiiHit:
        return PiiHit(self.pii_type, status, snippet, m.start(), m.end(),
                      confidence, self.risk, **kw)
