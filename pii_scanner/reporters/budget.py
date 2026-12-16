from pii_scanner.core.models import KEY_PII_TYPES, Status
from pii_scanner.reporters.summary import Summary


class RowBudget:
    """리포트 행 상한을 우선순위로 나눠 쓴다(T-017 후속).

    상한을 파일 순서대로 채우면 압도적으로 많은 연락처류가 자리를 차지해 고유식별정보가 잘려 나갔다
    (실측: 주민번호 노출 행 대부분이 생략). 순위는 ① 고유식별정보·노출 ② 고유식별정보·마스킹 ③ 나머지 —
    앞 순위가 못 쓴 자리는 뒤가 이어받는다. 몫은 summarize_iter 집계로 정하므로 스트리밍 1회 순회를 유지한다.
    """

    def __init__(self, summary: Summary, cap: int):
        key = [b for t, b in summary.by_type.items() if t in KEY_PII_TYPES]
        exposed = min(sum(b["exposed"] for b in key), cap)
        masked = min(sum(b["masked"] for b in key), cap - exposed)
        self._quota = [exposed, masked, cap - exposed - masked]
        self._used = [0, 0, 0]
        self.skipped = 0

    @staticmethod
    def _tier(hit) -> int:
        if hit.pii_type not in KEY_PII_TYPES:
            return 2
        return 0 if hit.status is Status.EXPOSED else 1

    def allow(self, hit) -> bool:
        t = self._tier(hit)
        if self._used[t] >= self._quota[t]:
            self.skipped += 1
            return False
        self._used[t] += 1
        return True
