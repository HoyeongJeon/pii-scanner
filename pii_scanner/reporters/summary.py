import datetime
from dataclasses import dataclass, field

from pii_scanner import __version__
from pii_scanner.core.detectors import describe_detectors
from pii_scanner.core.models import PiiType, Status


@dataclass
class Summary:
    total_files: int = 0
    error_files: int = 0
    encrypted_files: int = 0
    exposed: int = 0
    masked: int = 0
    masking_rate: float = 100.0
    corp_filtered: int = 0
    unreadable_paths: int = 0
    # 감사 증적 — 비어 있으면 리포트에 안 실린다.
    scanned_at: str = ""
    tool_version: str = ""
    active_types: tuple = ()
    inactive_types: tuple = ()
    by_type: dict = field(default_factory=dict)


def summarize_iter(files) -> Summary:
    s = Summary()
    by_type: dict[PiiType, dict[str, int]] = {}
    for fr in files:
        if fr.unreadable:
            # 읽지 못한 '폴더'는 스캔한 파일이 아니다 — 섞으면 커버리지 숫자가 실제보다 좋아 보인다.
            s.unreadable_paths += 1
            continue
        s.total_files += 1
        if fr.encrypted:
            s.encrypted_files += 1
            continue
        if fr.error:
            s.error_files += 1
        s.corp_filtered += fr.corp_filtered
        for h in fr.hits:
            key = "exposed" if h.status is Status.EXPOSED else "masked"
            by_type.setdefault(h.pii_type, {"exposed": 0, "masked": 0})[key] += 1
    s.exposed = sum(b["exposed"] for b in by_type.values())
    s.masked = sum(b["masked"] for b in by_type.values())
    total = s.exposed + s.masked
    s.masking_rate = 100.0 if total == 0 else s.masked / total * 100.0
    s.by_type = by_type
    return s


def stamp_scan_meta(s: Summary, config, *, now=None) -> Summary:
    s.scanned_at = (now or datetime.datetime.now()).replace(microsecond=0).isoformat()
    s.tool_version = __version__
    active, inactive = describe_detectors(config)
    s.active_types, s.inactive_types = tuple(active), tuple(inactive)
    return s
