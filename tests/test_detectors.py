import pytest

from pii_scanner.core.checksum import rrn_checksum_valid
from pii_scanner.core.detectors.driver import DriverDetector
from pii_scanner.core.detectors.email import EmailDetector
from pii_scanner.core.detectors.foreign import ForeignDetector
from pii_scanner.core.detectors.passport import PassportDetector
from pii_scanner.core.detectors.phone import LandlineDetector, MobileDetector
from pii_scanner.core.detectors.rrn import RrnDetector
from pii_scanner.core.masking import DASHES
from pii_scanner.core.models import Confidence, PiiType, RiskLevel, Status

EXPOSED, MASKED = Status.EXPOSED, Status.MASKED
CONFIRMED, PRESUMED = Confidence.CONFIRMED, Confidence.PRESUMED
RRN, FOREIGN = RrnDetector(), ForeignDetector()
PASSPORT, DRIVER = PassportDetector(), DriverDetector()
MOBILE, LANDLINE, EMAIL = MobileDetector(), LandlineDetector(), EmailDetector()

HITS = [
    (EMAIL, "문의 hong.gildong@example.com 으로",
     dict(pii_type=PiiType.EMAIL, risk=RiskLevel.MEDIUM, status=EXPOSED,
          snippet="ho*****@example.com")),
    (EMAIL, "a@b.com", dict(snippet="a*@b.com")),
    (MOBILE, "연락처 010-1234-5678 입니다",
     dict(pii_type=PiiType.PHONE, risk=RiskLevel.HIGH, status=EXPOSED, snippet="010-****-5678")),
    (MOBILE, "010-****-5678", dict(status=MASKED)),
    (LANDLINE, "대표번호 02-123-4567", dict(pii_type=PiiType.LANDLINE, risk=RiskLevel.LOW)),
    # 외국인번호는 체크섬을 믿을 수 없어 통과 여부와 무관히 드롭하지 않는다
    (FOREIGN, "등록번호 900101-5234561 입니다",
     dict(pii_type=PiiType.FOREIGN, status=EXPOSED, snippet="900101-5******")),
    (FOREIGN, "900101-5******", dict(status=MASKED)),
    (PASSPORT, "여권 M12345678 발급",
     dict(pii_type=PiiType.PASSPORT, confidence=PRESUMED, risk=RiskLevel.CRITICAL,
          status=EXPOSED, snippet="M123*****")),
    (PASSPORT, "M123*****", dict(status=MASKED)),
    *[(PASSPORT, f"여권 {c}12345678 사본", dict(status=EXPOSED)) for c in "MSRODT"],
    # 차세대 여권(2020~): 종류1 + 숫자3 + 로마자1 + 숫자4. 뒷자리 원문 미기록
    (PASSPORT, "여권번호 M123A4567 확인", dict(status=EXPOSED, confidence=PRESUMED, snippet="M123*****")),
    (PASSPORT, "M123A****", dict(status=MASKED)),
    (DRIVER, "면허 11-12-345678-90 발급",
     dict(pii_type=PiiType.DRIVER, confidence=PRESUMED, status=EXPOSED)),
    (DRIVER, "11-12-34****-**", dict(status=MASKED)),
    (RRN, "성명 홍길동 900101-1234568 끝",
     dict(pii_type=PiiType.RRN, status=EXPOSED, confidence=CONFIRMED, risk=RiskLevel.CRITICAL,
          snippet="900101-1******")),
    (RRN, "900101-1******", dict(status=MASKED, snippet="900101-1******", corp_suspect=False)),
    (RRN, "900101-*******", dict(status=MASKED)),
    (RRN, "900101-123****", dict(status=EXPOSED, confidence=PRESUMED)),
    # 앞자리가 가려지면 날짜 검증 불가 → 드롭하지 않는다
    (RRN, "******-1234567", dict(status=EXPOSED)),
    (RRN, "2001013000004", dict(status=EXPOSED)),
    (RrnDetector(reference_year=2100), "9901013000007", dict(pii_type=PiiType.RRN)),
    # 성별코드가 가려지면 세기를 몰라 미래 판정 불가 → 드롭 금지 (gender-게이트 회귀 가드)
    (RRN, "990101-*123456", dict(status=EXPOSED)),
    # RRN·법인 체크섬 둘 다 통과 → 법인번호 의심, 추정 강등
    (RRN, "9001011000006",
     dict(status=EXPOSED, confidence=PRESUMED, snippet="900101-1******", corp_suspect=True)),
    (RRN, "9001011000011", dict(status=EXPOSED, confidence=CONFIRMED, corp_suspect=False)),
    # 2020-10 부여체계 개편: 2020-09-01 이후 생일은 체크섬 불일치를 드롭 근거로 쓰지 않는다
    (RRN, "2103153000000", dict(status=EXPOSED, confidence=PRESUMED, snippet="210315-3******")),
    (RRN, "2103153000006", dict(corp_suspect=True, confidence=PRESUMED)),
    (RRN, "2103153000001", dict(status=EXPOSED, confidence=CONFIRMED)),
    (RRN, "2009013000000", dict(confidence=PRESUMED)),
]


@pytest.mark.parametrize("det,text,expected", HITS)
def test_single_hit(det, text, expected):
    hits = list(det.find(text))
    assert len(hits) == 1, hits
    for attr, value in expected.items():
        assert getattr(hits[0], attr) == value, attr


NO_HITS = [
    (EMAIL, "그냥 텍스트 example.com"),
    (MOBILE, "01012345678999"),
    (FOREIGN, "900101-1234568"),
    (FOREIGN, "9901017000008"),
    (PASSPORT, "토큰 a12345678 입니다"),
    # 여권 종류 글자(M/S/R/O/D/T)가 아닌 대문자는 접수·관리 코드로 보고 잡지 않는다
    (PASSPORT, "접수 A12300123 처리"),
    (PASSPORT, "코드 K98712345 발번"),
    (PASSPORT, "W20012345"),
    (PASSPORT, "AM12345678"),
    (PASSPORT, "M12345678A"),
    (PASSPORT, "M123456789"),
    (DRIVER, "주문번호 202401150001"),
    (DRIVER, "계좌 110234567890"),
    (RRN, "9001011234567"),
    (RRN, "900101-5234561"),
    (RRN, "9901013000007"),
    (RrnDetector(reference_year=2098), "9901013000007"),
    (RRN, "2008313000000"),
    (RRN, "9013011234565"),
    (RRN, "9001321234565"),
]


@pytest.mark.parametrize("det,text", NO_HITS)
def test_no_hit(det, text):
    assert list(det.find(text)) == []


def test_impossible_date_cases_pass_checksum():
    assert rrn_checksum_valid("9013011234565")
    assert rrn_checksum_valid("9001321234565")


# 줄 안쪽 서식 문자는 잡고, 줄/셀 경계는 안 잡는다. ForeignDetector 는 RrnDetector 의 _PAT 를 상속한다.
_SEP_CASES = [
    ("soft_hyphen", "\u00ad", 1), ("u2010", "\u2010", 1), ("nb_hyphen", "\u2011", 1),
    ("figure_dash", "\u2012", 1), ("en_dash", "\u2013", 1), ("em_dash", "\u2014", 1),
    ("horizontal_bar", "\u2015", 1), ("minus", "\u2212", 1), ("fullwidth_hyphen", "\uff0d", 1),
    ("hyphen", "-", 1), ("space", " ", 1), ("tab", "\t", 1), ("nbsp", "\xa0", 1),
    ("newline", "\n", 0), ("cr", "\r", 0), ("formfeed", "\x0c", 0), ("vtab", "\v", 0),
    ("line_sep", " ", 0), ("para_sep", " ", 0),
]
_SEP_TARGETS = {
    "rrn": (RrnDetector(reference_year=2026), "900101{}1123459"),
    "foreign": (ForeignDetector(reference_year=2026), "900101{}5123456"),
    "driver": (DRIVER, "11{0}22{0}334455{0}66"),
}


@pytest.mark.parametrize("target", _SEP_TARGETS)
@pytest.mark.parametrize("name,sep,expected", _SEP_CASES)
def test_separator_matrix(target, name, sep, expected):
    det, template = _SEP_TARGETS[target]
    assert len(list(det.find(template.format(sep)))) == expected


@pytest.mark.parametrize("dash", DASHES)
def test_dash_variants_are_found_and_masked(dash):
    assert [h.snippet for h in RRN.find(f"900101{dash}1234568")] == ["900101-1******"]
    assert [h.snippet for h in DRIVER.find(f"11{dash}12{dash}345678{dash}90")] == ["1112-******-**"]
    assert [h.snippet for h in MOBILE.find(f"010{dash}1234{dash}5678")] == ["010-****-5678"]
    assert [h.snippet for h in LANDLINE.find(f"02{dash}123{dash}4567")] == ["02-***-4567"]


def test_crossline_match_does_not_swallow_the_real_number_after_it():
    hits = list(RrnDetector(reference_year=2026).find(".111111\n9001011******"))
    assert [h.snippet for h in hits] == ["900101-1******"]
    assert len(list(DRIVER.find("34\n56\n789012\n11-12-345678-90"))) == 1
