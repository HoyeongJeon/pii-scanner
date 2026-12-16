import pytest

from pii_scanner.core.models import Confidence, PiiHit, PiiType, RiskLevel, Status
from pii_scanner.core.postfilter import filter_corp_columns


def _hit(loc, corp):
    return PiiHit(PiiType.RRN, Status.EXPOSED, "110111-1******", 0, 13,
                  Confidence.PRESUMED, RiskLevel.CRITICAL,
                  location=loc, corp_suspect=corp)


@pytest.mark.parametrize("specs,kept_idx,dropped", [
    ([(f"편집 2!AZ{r}", True) for r in (314, 315, 334)], [], 3),
    # 진짜 주민번호 열: 10건 중 1건만 우연히 법인 체크섬 통과 → 비율 미달, 전부 생존
    ([(f"Sheet1!C{r}", r == 5) for r in range(1, 11)], list(range(10)), 0),
    # 표본 3 미만 → 판별 보류
    ([(f"Sheet1!B{r}", True) for r in (1, 2)], [0, 1], 0),
    ([("L5", True), ("p.3 L12", True), (None, True)], [0, 1, 2], 0),
    # 법인 열(4/5 = 80% ≥ 70%)에 섞인 법인 체크섬 불통과 hit 만 순서대로 생존
    ([(f"S!AZ{r}", r != 2) for r in range(1, 6)], [1], 4),
    # D-031 실측: 실제 법인번호 열의 corp_suspect 비율은 ~88%. 13/15 = 86.7% 에서 발동해야 한다
    ([(f"편집 2!AZ{r}", r > 2) for r in range(1, 16)], [0, 1], 13),
    # 소표본 안전장치: n=3 이면 3/3 만 발동(2/3 < 70%)
    ([(f"S!C{r}", r != 3) for r in (1, 2, 3)], [0, 1, 2], 0),
])
def test_filter_corp_columns(specs, kept_idx, dropped):
    hits = [_hit(loc, corp) for loc, corp in specs]
    kept, n = filter_corp_columns(hits)
    assert n == dropped
    assert [id(h) for h in kept] == [id(hits[i]) for i in kept_idx]
