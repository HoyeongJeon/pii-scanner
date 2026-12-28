import re
import zipfile

from pii_scanner.core.extractors.base import Extractor

# <t> 본문과 문단 경계를 문서 순서대로 훑는다(네임스페이스 무시). 문단마다 개행을 넣지 않으면 무관한 두
# 문단의 숫자가 이어 붙어 체크섬까지 통과하는 '없는 주민번호'가 생기고("기준일자 900101" + "1123459 호"),
# 문서 전체가 1줄이 되어 모든 위치가 L1 로 찍혔다. </p> 경계라 표 안의 중첩 문단도 각각 한 줄이 된다.
# 같은 문단 안의 <t> 는 그대로 잇는다 — 서식 때문에 여러 run 으로 쪼개진 한 번호를 살려야 한다.
_TOKEN = re.compile(
    r"<(?:\w+:)?t\b[^>]*>(.*?)</(?:\w+:)?t>"     # 그룹1: 텍스트 런 본문
    r"|</(?:\w+:)?p>"                             # 문단 끝 → 개행
    r"|<(?:\w+:)?p\b[^>]*/>",                     # 빈 문단(자기닫힘) → 개행
    re.DOTALL,
)
_TAG = re.compile(r"<[^>]+>")


def _unescape(s: str) -> str:
    return (
        s.replace("&lt;", "<").replace("&gt;", ">")
        .replace("&amp;", "&").replace("&quot;", '"').replace("&apos;", "'")
    )


class HwpxExtractor(Extractor):
    def extract(self, path: str) -> str:
        parts: list[str] = []
        with zipfile.ZipFile(path) as z:
            names = sorted(
                n for n in z.namelist() if n.startswith("Contents/section") and n.endswith(".xml")
            )
            for name in names:
                xml = z.read(name).decode("utf-8", errors="replace")
                for m in _TOKEN.finditer(xml):
                    inner = m.group(1)
                    parts.append("\n" if inner is None else _unescape(_TAG.sub("", inner)))
                # 문단 태그가 없는 비표준 섹션도 섹션끼리 붙지 않게 한다.
                if parts and not parts[-1].endswith("\n"):
                    parts.append("\n")
        return "".join(parts)
