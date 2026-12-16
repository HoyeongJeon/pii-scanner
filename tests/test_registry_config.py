from pii_scanner.config import ScanConfig
from pii_scanner.core.detectors import (
    ALL_DETECTOR_KEYS,
    build_detectors,
    describe_detectors,
)
from pii_scanner.core.models import PiiType


def _types(cfg):
    return {d.pii_type for d in build_detectors(cfg)}


def test_build_detectors_defaults_and_toggles():
    core = {PiiType.RRN, PiiType.PASSPORT, PiiType.DRIVER, PiiType.PHONE, PiiType.EMAIL}
    assert core <= _types(ScanConfig())
    assert PiiType.FOREIGN not in _types(ScanConfig())   # 외국인등록번호는 검증 미구현 → 기본 비활성
    assert PiiType.FOREIGN in _types(ScanConfig(enabled={"foreign"}))
    assert PiiType.EMAIL not in _types(ScanConfig(disabled={"email"}))
    assert {"foreign", "rrn", "landline"} <= set(ALL_DETECTOR_KEYS)   # --enable/--disable 검증 통과


# 리포트가 "무엇을 검사하지 않았는지"를 진술하게 하는 단일 출처 — 없으면 100% 미탐인 종류를 검사됐다고 믿는다.
def test_describe_detectors_states_what_was_not_checked():
    active, inactive = describe_detectors(ScanConfig())
    assert "외국인등록번호" not in " ".join(active)
    assert "주민등록번호" in active
    assert inactive == ["외국인등록번호(기본 비활성 — --enable foreign 로 활성화)"]

    active, inactive = describe_detectors(ScanConfig(enabled={"foreign"}))
    assert "외국인등록번호" in active
    assert inactive == []

    # --disable 로 끈 것에 '--enable 로 켜세요'라고 안내하면 실행해도 듣지 않는 처방이다
    _, inactive = describe_detectors(ScanConfig(disabled={"foreign"}, enabled={"foreign"}))
    assert inactive == ["외국인등록번호(--disable foreign 로 끔)"]
    _, inactive = describe_detectors(ScanConfig(disabled={"email"}))
    assert "이메일(--disable email 로 끔)" in inactive


def test_describe_matches_build_detectors():
    for cfg in [ScanConfig(), ScanConfig(enabled={"foreign"}), ScanConfig(disabled={"email"}),
                ScanConfig(disabled={"foreign"}, enabled={"foreign"}),
                ScanConfig(disabled={"rrn", "email"})]:
        active, _ = describe_detectors(cfg)
        assert active == [d.pii_type.value for d in build_detectors(cfg)]
