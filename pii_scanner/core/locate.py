from array import array
from bisect import bisect_right
from typing import Protocol


class Locator(Protocol):
    def label(self, offset: int) -> str | None: ...


def _starts(text: str, sep: str) -> list[int]:
    out = [0]
    i = text.find(sep)
    while i != -1:
        out.append(i + 1)
        i = text.find(sep, i + 1)
    return out


# 줄·페이지 시작 오프셋을 한 번 만들어 bisect 로 조회한다 — hit 마다 텍스트를 처음부터 세면
# O(hit수 × 파일크기)라 행마다 연락처가 있는 대형 CSV 에서 30분+ 교착이 났다(T-017).
class LineLocator:
    def __init__(self, text: str):
        self._line_starts = _starts(text, "\n")

    def label(self, offset: int) -> str | None:
        return f"L{bisect_right(self._line_starts, offset)}"


class PageLineLocator:
    """`p.{page} L{line}` — 페이지 경계는 pdfminer 가 넣는 \\x0c(form feed)."""

    def __init__(self, text: str):
        self._page_starts = _starts(text, "\x0c")
        self._line_starts = _starts(text, "\n")

    def label(self, offset: int) -> str | None:
        page = bisect_right(self._page_starts, offset)
        page_start = self._page_starts[page - 1]
        line = (bisect_right(self._line_starts, offset)
                - bisect_right(self._line_starts, page_start) + 1)
        return f"p.{page} L{line}"


def _col_letters(col: int) -> str:
    out = ""
    while col > 0:
        col, rem = divmod(col - 1, 26)
        out = chr(65 + rem) + out
    return out


class CellLocationIndex:
    """셀 위치를 정수 배열로만 담고 라벨은 조회할 때 조립한다(T-018).

    셀마다 `(오프셋, "Sheet1!AB71762")` 를 미리 만들면 셀당 ~200B — 2,300만 셀 시트에서 그것만
    4.5GB 라 5GB 상한에 걸렸다. 배열이면 셀당 16B. 라벨 형식 `시트!열행` 은 법인번호 열 오탐
    필터(D-031)가 파싱하므로 바꾸면 안 된다.
    """

    def __init__(self):
        self._starts = array("q")
        self._rows = array("i")
        self._cols = array("i")
        self._sheet_at: list[int] = []
        self._titles: list[str] = []

    def sheet(self, title: str) -> None:
        self._sheet_at.append(len(self._starts))
        self._titles.append(title)

    def add(self, pos: int, row: int, col: int) -> None:
        self._starts.append(pos)
        self._rows.append(row)
        self._cols.append(col)

    def build(self) -> Locator:
        return self

    def label(self, offset: int) -> str | None:
        i = bisect_right(self._starts, offset) - 1
        if i < 0:
            return None
        s = bisect_right(self._sheet_at, i) - 1
        title = self._titles[s] if s >= 0 else ""
        return f"{title}!{_col_letters(self._cols[i])}{self._rows[i]}"
