import re
from collections import defaultdict

from pii_scanner.core.models import PiiHit

# 법인등록번호 열 오탐 제거(D-031) — (시트, 열, PII종류) 그룹의 corp_suspect 비율로 판정.
# 실측: 법인번호 열은 오타 등으로 hit 의 ~88%만 법인 체크섬을 통과하고, 진짜 주민번호 열은 ~10%가
# 우연히 통과한다. 0.7 은 오염 30%까지 허용하면서 소표본(n=3)엔 3/3을 요구(2/3<0.7)해 주민번호 열
# 오폭을 막는다. 셀 좌표가 없는 hit(텍스트/PDF)은 판별 대상이 아니라 무조건 생존한다.
CORP_COL_MIN_HITS = 3
CORP_COL_RATIO = 0.7

_CELL = re.compile(r"^(?P<sheet>.+)!(?P<col>[A-Z]+)\d+$")


def filter_corp_columns(hits: list[PiiHit]) -> tuple[list[PiiHit], int]:
    groups: dict[tuple, list[PiiHit]] = defaultdict(list)
    for h in hits:
        m = _CELL.match(h.location or "")
        if m:
            groups[(m["sheet"], m["col"], h.pii_type)].append(h)
    drop: set[int] = set()
    for group in groups.values():
        suspects = [h for h in group if h.corp_suspect]
        if len(group) >= CORP_COL_MIN_HITS and len(suspects) / len(group) >= CORP_COL_RATIO:
            drop.update(id(h) for h in suspects)
    if not drop:
        return hits, 0
    kept = [h for h in hits if id(h) not in drop]
    return kept, len(hits) - len(kept)
