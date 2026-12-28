from pii_scanner.core.detectors.driver import DriverDetector
from pii_scanner.core.detectors.email import EmailDetector
from pii_scanner.core.detectors.foreign import ForeignDetector
from pii_scanner.core.detectors.passport import PassportDetector
from pii_scanner.core.detectors.phone import LandlineDetector, MobileDetector
from pii_scanner.core.detectors.rrn import RrnDetector

_REGISTRY = {
    "rrn": RrnDetector,
    "foreign": ForeignDetector,
    "passport": PassportDetector,
    "driver": DriverDetector,
    "phone": MobileDetector,
    "landline": LandlineDetector,
    "email": EmailDetector,
}

ALL_DETECTOR_KEYS = frozenset(_REGISTRY)

# 검증 미구현으로 오탐이 많아 기본 비활성 — config.enabled 로만 켜진다.
# 외국인등록번호: 신뢰할 체크섬이 없어 추정 처리 → 과탐. 검증 붙이면 풀 것.
_DEFAULT_OFF = frozenset({"foreign"})


def _off_reason(key: str, config) -> str | None:
    # --disable 이 기본 비활성보다 앞선다. --disable 로 끈 것에 "--enable 로 켜세요"라고 안내하면
    # 실행해도 듣지 않는 처방이 된다.
    if key in config.disabled:
        return f"--disable {key} 로 끔"
    if key in _DEFAULT_OFF and key not in (getattr(config, "enabled", None) or frozenset()):
        return f"기본 비활성 — --enable {key} 로 활성화"
    return None


def describe_detectors(config) -> tuple[list[str], list[str]]:
    # 리포트가 "이 종류는 검사하지 않았다"를 진술하게 하는 단일 출처. 외국인등록번호는 고유식별정보인데
    # 기본 비활성이라 100% 미탐이었고 그 사실이 리포트 어디에도 없었다 — 감사 무결성 문제였다.
    active: list[str] = []
    inactive: list[str] = []
    for key, cls in _REGISTRY.items():
        reason = _off_reason(key, config)
        name = cls.pii_type.value
        if reason:
            inactive.append(f"{name}({reason})")
        else:
            active.append(name)
    return active, inactive


def build_detectors(config) -> list:
    return [cls() for key, cls in _REGISTRY.items() if _off_reason(key, config) is None]
