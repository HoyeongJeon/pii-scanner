from __future__ import annotations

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

# 6자리(생년월일) + 구분자 + 7자리(성별1 + 일련6) — 숫자 또는 마스킹문자.
# 구분자는 masking.SEPARATOR_CLASS 단일 출처 — 정규식이 매치하는 구분자를 strip_separators 가
# 반드시 지우게 묶어 둔다(어긋나면 길이 검사에서 진짜 번호가 조용히 드롭된다).
_PAT = re.compile(
    rf"(?<![0-9A-Za-z])([0-9*●■○xX＊]{{6}}){SEPARATOR_CLASS}?([0-9*●■○xX＊]{{7}})(?![0-9])"
)
# 이 탐지기가 인정하는 성별코드(숫자일 때)
_GENDER_OK = set("1234")

# 성별코드 → 출생 세기 (윤년 2/29 까지 정확히 보려면 연도가 필요)
_CENTURY = {
    "1": 1900, "2": 1900, "5": 1900, "6": 1900,
    "3": 2000, "4": 2000, "7": 2000, "8": 2000,
    "9": 1800, "0": 1800,
}

# 2020-10 부여체계 개편: 이후 신규 부여·변경분은 성별 제외 뒷 6자리가 임의번호
# (검증번호 공식 폐지 — 행안부, 지역번호 폐지와 함께 시행). 경계는 시행(2020-10)에서
# 출생신고 기한(1개월)만큼 앞당긴 생일 — 2020-09 출생아가 10월 신고로 신체계를 받을 수 있다.
_NEW_ERA_MIN_BIRTH = datetime.date(2020, 9, 1)


def _new_era_birth_possible(norm: str) -> bool:
    """생일이 신체계(2020-10 개편) 번호를 받았을 수 있는 범위인지.

    신체계 번호에는 검증번호 공식이 적용되지 않으므로, 이 범위의 생일은 체크섬 불일치를
    드롭 근거로 쓸 수 없다. 전부 숫자인 후보에서만 호출된다(날짜 유효성은 이미 검증됨).
    번호 '변경'자는 생일이 과거 그대로라 여기서 판별할 수 없다 — 알려진 미탐 한계.
    """
    century = _CENTURY.get(norm[6], 2000)
    birth = datetime.date(century + int(norm[:2]), int(norm[2:4]), int(norm[4:6]))
    return birth >= _NEW_ERA_MIN_BIRTH


def _birthdate_valid(norm: str, reference_year: int) -> bool:
    """앞 6자리(YYMMDD)가 실제 달력 날짜인지, 그리고 미래 출생이 아닌지 검증한다.

    체크섬만으로는 13자리 난수의 약 1/10 이 우연히 통과하므로 불가능한 날짜·미래연도를 거른다.
    앞자리가 가려져(숫자 아님) 검증 불가하면 통과시킨다(과잉 드롭 방지).
    성별코드(7번째)가 숫자일 때만 세기를 신뢰해 미래연도를 판정한다.
    """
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
    if gender and century + yy > reference_year:   # 미래 출생 → 주민/외국인번호 아님
        return False
    return True


def _snippet(norm: str) -> str:
    """생년월일-성별 + 뒤 6자리 강제 마스킹. 원문 노출 안 함."""
    return f"{norm[:6]}-{norm[6]}{'*' * 6}"


class RrnDetector(Detector):
    pii_type = PiiType.RRN
    risk = RiskLevel.CRITICAL
    _gender_ok = _GENDER_OK
    _confirmable = True   # 체크섬으로 confirm 가능

    def __init__(self, reference_year: int | None = None):
        # reference_year 는 테스트 결정론용 seam — 프로덕션(build_detectors의 무인자 cls())은 실행시점 연도 사용
        self._reference_year = reference_year or datetime.date.today().year

    def find(self, text: str) -> Iterator[PiiHit]:
        for m in _PAT.finditer(text):
            norm = strip_separators(m.group(0))
            if len(norm) != 13:
                continue
            gender = norm[6]
            # 성별코드가 숫자인데 이 타입 소관이 아니면 스킵
            if gender.isdigit() and gender not in self._gender_ok:
                continue
            # 앞 6자리가 실제 날짜가 아니면 주민/외국인등록번호 아님(오탐 제거)
            if not _birthdate_valid(norm, self._reference_year):
                continue
            hit = self._judge(norm, m.start(), m.end())
            if hit is not None:
                yield hit

    def _judge(self, norm: str, start: int, end: int) -> PiiHit | None:
        back = norm[6:]  # 7자리
        corp_suspect = False
        if count_masks(back) >= 6:
            status, conf = Status.MASKED, Confidence.CONFIRMED
        elif count_digits(norm) == 13:
            # 전부 숫자 → 체크섬으로 진위 판정
            status = Status.EXPOSED
            if self._confirmable and not rrn_checksum_valid(norm):
                # 신체계 가능 생일이면 검증번호가 임의라 체크섬 불일치로 배제 불가 —
                # 확정도 못 하므로 추정으로 살리고, 법인 체크섬 통과 시 열 필터 방어는 유지한다.
                if not _new_era_birth_possible(norm):
                    return None  # 구체계 → 주민번호 아님 → 드롭 (오탐 제거)
                corp_suspect = corp_reg_checksum_valid(norm)
                conf = Confidence.PRESUMED
            elif self._confirmable:
                # RRN 체크섬은 통과했지만 법인 체크섬도 통과하면 법인번호 의심 → 추정 강등 + 마킹
                corp_suspect = corp_reg_checksum_valid(norm)
                conf = Confidence.PRESUMED if corp_suspect else Confidence.CONFIRMED
            else:
                conf = Confidence.PRESUMED
        else:
            # 부분 마스킹이지만 충분히 안 가려짐 → 노출(추정)
            status, conf = Status.EXPOSED, Confidence.PRESUMED
        return PiiHit(
            self.pii_type, status, _snippet(norm), start, end, conf, self.risk,
            corp_suspect=corp_suspect,
        )
