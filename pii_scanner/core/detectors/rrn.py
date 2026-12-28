import datetime
import re
from collections.abc import Iterator

from pii_scanner.core.checksum import corp_reg_checksum_valid, rrn_checksum_valid
from pii_scanner.core.detectors.base import Detector
from pii_scanner.core.masking import (
    SEPARATOR_CLASS,
    count_digits,
    count_masks,
    strip_separators,
)
from pii_scanner.core.models import (
    Confidence,
    PiiHit,
    PiiType,
    RiskLevel,
    Status,
)

# 6자리(생년월일) + 구분자 + 7자리(성별1 + 일련6). 구분자는 masking.SEPARATOR_CLASS 단일 출처 —
# 정규식이 매치하는 구분자를 strip_separators 가 반드시 지워야 길이 검사에서 진짜 번호가 안 빠진다.
_PAT = re.compile(
    rf"(?<![0-9A-Za-z])([0-9*●■○xX＊]{{6}}){SEPARATOR_CLASS}?([0-9*●■○xX＊]{{7}})(?![0-9])"
)
_GENDER_OK = set("1234")

# 성별코드 → 출생 세기 (윤년 2/29 까지 정확히 보려면 연도가 필요)
_CENTURY = {
    "1": 1900, "2": 1900, "5": 1900, "6": 1900,
    "3": 2000, "4": 2000, "7": 2000, "8": 2000,
    "9": 1800, "0": 1800,
}

# 2020-10 부여체계 개편 이후 신규 부여분은 성별 뒤 6자리가 임의번호(검증번호 폐지, 행안부).
# 경계는 시행일에서 출생신고 기한(1개월)만큼 앞당긴 생일 — 2020-09 출생아가 10월 신고로 신체계를 받는다.
# 번호 '변경'자는 생일이 과거 그대로라 판별할 수 없다 — 알려진 미탐 한계.
_NEW_ERA_MIN_BIRTH = datetime.date(2020, 9, 1)


def _new_era_birth_possible(norm: str) -> bool:
    # 전부 숫자인 후보에서만 호출된다(날짜 유효성은 이미 검증됨).
    century = _CENTURY.get(norm[6], 2000)
    birth = datetime.date(century + int(norm[:2]), int(norm[2:4]), int(norm[4:6]))
    return birth >= _NEW_ERA_MIN_BIRTH


def _birthdate_valid(norm: str, reference_year: int) -> bool:
    # 체크섬만으로는 13자리 난수의 ~1/10 이 통과하므로 불가능한 날짜·미래 출생을 거른다.
    # 앞자리가 가려져 검증할 수 없으면 통과(과잉 드롭 방지), 세기는 성별코드가 숫자일 때만 믿는다.
    front = norm[:6]
    if not front.isdigit():
        return True
    gender = norm[6] if len(norm) > 6 and norm[6].isdigit() else ""
    century = _CENTURY.get(gender, 2000)
    yy, mm, dd = int(front[:2]), int(front[2:4]), int(front[4:6])
    try:
        datetime.date(century + yy, mm, dd)
    except ValueError:
        return False
    return not (gender and century + yy > reference_year)


class RrnDetector(Detector):
    pii_type = PiiType.RRN
    risk = RiskLevel.CRITICAL
    _gender_ok = _GENDER_OK
    _confirmable = True

    def __init__(self, reference_year: int | None = None):
        self._reference_year = reference_year or datetime.date.today().year

    def find(self, text: str) -> Iterator[PiiHit]:
        for m in _PAT.finditer(text):
            norm = strip_separators(m.group(0))
            if len(norm) != 13:
                continue
            if norm[6].isdigit() and norm[6] not in self._gender_ok:
                continue
            if not _birthdate_valid(norm, self._reference_year):
                continue
            hit = self._judge(norm, m)
            if hit is not None:
                yield hit

    def _judge(self, norm: str, m) -> PiiHit | None:
        corp_suspect = False
        if count_masks(norm[6:]) >= 6:
            status, conf = Status.MASKED, Confidence.CONFIRMED
        elif count_digits(norm) == 13:
            status = Status.EXPOSED
            if self._confirmable and not rrn_checksum_valid(norm):
                # 신체계 가능 생일이면 검증번호가 임의라 체크섬 불일치로 배제할 수 없다 — 추정으로 살리고
                # 법인 체크섬 통과 시 열 필터 방어는 유지한다.
                if not _new_era_birth_possible(norm):
                    return None
                corp_suspect = corp_reg_checksum_valid(norm)
                conf = Confidence.PRESUMED
            elif self._confirmable:
                # 법인 체크섬도 통과하면 법인번호 의심 → 추정 강등 + 마킹
                corp_suspect = corp_reg_checksum_valid(norm)
                conf = Confidence.PRESUMED if corp_suspect else Confidence.CONFIRMED
            else:
                conf = Confidence.PRESUMED
        else:
            status, conf = Status.EXPOSED, Confidence.PRESUMED
        snippet = f"{norm[:6]}-{norm[6]}{'*' * 6}"
        return self._hit(m, status, snippet, conf, corp_suspect=corp_suspect)
