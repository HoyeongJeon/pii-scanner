import json
import os
import re

from pii_scanner.core.models import (
    Confidence,
    FileResult,
    PiiHit,
    PiiType,
    RiskLevel,
    Status,
)

# scan_id 는 파일명 구성요소(CLI --scan-id 사용자 입력)라 경로 순회를 차단한다.
_SCAN_ID_RE = re.compile(r"[\w\-]+")


def _hit_to_dict(h: PiiHit) -> dict:
    return {
        "pii_type": h.pii_type.value, "status": h.status.value, "snippet": h.snippet,
        "start": h.start, "end": h.end,
        "confidence": h.confidence.value, "risk": h.risk.value,
        "location": h.location,
    }


def _hit_from_dict(d: dict) -> PiiHit:
    return PiiHit(
        PiiType(d["pii_type"]), Status(d["status"]), d["snippet"],
        d["start"], d["end"], Confidence(d["confidence"]), RiskLevel(d["risk"]),
        location=d.get("location"),               # 구형 state 호환
    )


# "path" 가 첫 키여야 한다 — 롤아웃 스크립트가 줄 앞머리 '{"path": "' 만 잘라 done-set 을 만든다.
def _fr_to_dict(fr: FileResult) -> dict:
    return {
        "path": fr.path, "error": fr.error, "encrypted": fr.encrypted,
        "corp_filtered": fr.corp_filtered,
        "hits": [_hit_to_dict(h) for h in fr.hits],
    }


def _fr_from_dict(d: dict) -> FileResult:
    return FileResult(
        path=d["path"],
        error=d.get("error"),
        encrypted=d.get("encrypted", False),
        corp_filtered=d.get("corp_filtered", 0),   # 구형 state 호환
        hits=[_hit_from_dict(h) for h in d.get("hits", [])],
    )


def default_state_dir() -> str:
    return os.path.join(os.path.expanduser("~"), ".config", "pii-scanner", "state")


class ScanState:
    """재개용 체크포인트: 완료 결과 JSONL(마스킹 스니펫만, D-005) + 목록 커서 사이드카.

    동기화 폴더 밖(~/.config)에 둔다. 메서드는 jsonl_path·cursor_path·done 만 쓴다 — 롤아웃 스크립트의
    FastDoneState 가 __init__ 을 건너뛰고 이 셋만 세운다.
    """

    def __init__(self, scan_id: str, base_dir: str | None = None):
        if not _SCAN_ID_RE.fullmatch(scan_id):
            raise ValueError(f"scan_id 는 영문/숫자/_/- 만 허용됩니다(경로 순회 차단): {scan_id!r}")
        base = base_dir or default_state_dir()
        os.makedirs(base, exist_ok=True)
        self.jsonl_path = os.path.join(base, f"{scan_id}.jsonl")
        self.cursor_path = os.path.join(base, f"{scan_id}.cursor")
        self.done: set[str] = {fr.path for fr in self._iter_existing()}

    def _iter_existing(self):
        if not os.path.exists(self.jsonl_path):
            return
        with open(self.jsonl_path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    yield _fr_from_dict(json.loads(line))
                except (json.JSONDecodeError, KeyError, ValueError):
                    continue        # 크래시로 잘린 줄 — 나머지 레코드로 재개한다

    def is_done(self, path: str) -> bool:
        return path in self.done

    def record(self, fr: FileResult) -> None:
        with open(self.jsonl_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(_fr_to_dict(fr), ensure_ascii=False) + "\n")
        self.done.add(fr.path)

    def iter_results(self):
        """대형 state 를 RAM 에 올리지 않고 순회한다(T-014) — 리포트·집계는 이것을 쓴다."""
        yield from self._iter_existing()

    def save_cursor(self, cursor: str | None) -> None:
        with open(self.cursor_path, "w", encoding="utf-8") as f:
            f.write(cursor or "")

    def load_cursor(self) -> str | None:
        if not os.path.exists(self.cursor_path):
            return None
        with open(self.cursor_path, encoding="utf-8") as f:
            return f.read().strip() or None
