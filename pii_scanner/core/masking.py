import re

# 공백은 마스킹문자로 보지 않는다 — 서식 공백이 마스킹으로 오판된다.
MASK_CHARS = set("*●■○xX＊")

# 하이픈 대신 쓰이는 유니코드 문자들(소프트 하이픈, en dash, 전각 하이픈 등). 하나라도 빠지면 그 문자로
# 적힌 번호가 통째로 미탐된다.
DASHES = "-\u00ad\u2010\u2011\u2012\u2013\u2014\u2015\u2212\uff0d"

# 탭·NBSP 도 지운다. 탐지기 정규식은 이들을 구분자로 매치하므로, 여기서 못 지우면 길이 검사(len != 13)에
# 걸려 탭 구분 주민번호가 통째로 미탐이었다.
_SEPARATORS = set(DASHES + " .\t\xa0")

# 탐지기 정규식이 구분자로 인정하는 줄 안쪽 서식 문자(_SEPARATORS 의 부분집합). 개행·CR·폼피드를 빼는
# 이유: 추출기가 엑셀 셀과 hwpx 문단을 "\n" 으로 이어, 경계를 구분자로 인정하면 무관한 두 셀의 숫자가
# 붙어 없는 주민번호가 생긴다. 탭·NBSP 도 공백만큼 오탐을 내지만, 보이지 않는 미탐보다 과탐을 택했다.
# '.' 은 탐지기 문자클래스가 매치하지 못해 넣지 않는다.
_DETECTOR_SEPARATORS = frozenset(DASHES + " \t\xa0")

# re.escape 필수 — 없으면 '[\t -\xa0]' 범위가 열려 숫자·영문·마스킹문자까지 구분자가 된다.
SEPARATOR_CLASS = "[" + "".join(re.escape(c) for c in sorted(_DETECTOR_SEPARATORS)) + "]"


def strip_separators(s: str) -> str:
    return "".join(c for c in s if c not in _SEPARATORS)


def count_masks(s: str) -> int:
    return sum(c in MASK_CHARS for c in s)


def count_digits(s: str) -> int:
    return sum(c.isdigit() for c in s)
