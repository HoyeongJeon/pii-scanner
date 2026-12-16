import re

from pii_scanner.core.masking import (
    _DETECTOR_SEPARATORS,
    _SEPARATORS,
    SEPARATOR_CLASS,
    count_digits,
    count_masks,
    strip_separators,
)


def test_masks_digits_and_separators():
    assert count_masks("*●■○xX＊") == 7
    assert count_masks("5 ") == 0
    assert count_masks("1******") == 6
    assert count_digits("1******") == 1
    assert strip_separators("900101-1******") == "9001011******"
    assert strip_separators("010 1234 5678") == "01012345678"


def test_every_regex_separator_is_stripped():
    # 어긋나면 매치는 되는데 길이 검사(len != 13)에서 조용히 드롭된다 — 탭·NBSP 구분 주민번호가 그렇게 미탐이었다.
    for ch in _DETECTOR_SEPARATORS:
        assert re.fullmatch(SEPARATOR_CLASS, ch), f"클래스가 {ch!r} 를 매치하지 못함"
        assert strip_separators(f"1{ch}2") == "12", f"strip 이 {ch!r} 를 안 지움"
    assert _DETECTOR_SEPARATORS <= _SEPARATORS


def test_separator_class_is_escaped_not_a_character_range():
    for ch in "05Az*●,+":
        assert not re.fullmatch(SEPARATOR_CLASS, ch), f"{ch!r} 가 구분자로 매치됨 — 범위가 열렸다"


def test_boundary_chars_are_not_separators():
    # 추출기가 엑셀 셀·hwpx 문단을 "\n" 으로 잇는다 — 경계를 구분자로 인정하면 인접 셀이 융합된다.
    for ch in "\n\r\x0c\v  ":
        assert not re.fullmatch(SEPARATOR_CLASS, ch), f"경계문자 {ch!r} 가 구분자로 인정됨"
        assert strip_separators(f"1{ch}2") == f"1{ch}2"
