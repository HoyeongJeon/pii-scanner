"""process_file 의 breadcrumb(현재 처리 파일 흔적) 동작 검증 (T-016 교착 복구용).

PII_BREADCRUMB_DIR 설정 시에만 동작하고, 추출 도중 흔적이 존재하다 종료 후 사라져야 한다.
"""
import pytest

from pii_scanner.core import scanner
from tests.conftest import FakeSF


def _install(monkeypatch, bcdir, seen, fail=False):
    class _Ext:
        def extract_located(self, path):
            seen.extend(p.read_text(encoding="utf-8") for p in bcdir.iterdir())
            if fail:
                raise RuntimeError("추출 폭발")
            return "", None
    monkeypatch.setattr(scanner, "get_extractor", lambda p: _Ext())


@pytest.mark.parametrize("fail", [False, True])
def test_breadcrumb_exists_only_during_extraction(monkeypatch, tmp_path, fail):
    monkeypatch.setenv("PII_BREADCRUMB_DIR", str(tmp_path))
    seen = []
    _install(monkeypatch, tmp_path, seen, fail)
    fr = scanner.process_file(FakeSF("/dept/doc.pdf"), [])
    assert seen == ["/dept/doc.pdf"]
    assert list(tmp_path.iterdir()) == []                     # 예외에도 흔적 정리(finally)
    assert (fr.error == "추출 실패: RuntimeError") is fail      # 에러 격리는 그대로


def test_no_breadcrumb_when_env_unset(monkeypatch, tmp_path):
    monkeypatch.delenv("PII_BREADCRUMB_DIR", raising=False)
    seen = []
    _install(monkeypatch, tmp_path, seen)
    scanner.process_file(FakeSF("/dept/doc.pdf"), [])
    assert seen == [] and list(tmp_path.iterdir()) == []
