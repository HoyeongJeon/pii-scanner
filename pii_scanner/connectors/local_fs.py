import errno
import os
from collections.abc import Callable, Iterator

from pii_scanner.config import ScanConfig
from pii_scanner.connectors.base import Connector, SourceFile
from pii_scanner.core.models import FileResult

# os.walk 은 onerror 없이는 listdir 실패를 삼켜, "개인정보 없음"과 "열지도 못했음"이 같은 출력(0건·종료코드 0)
# 이 된다 — 감사 결과가 거짓 안심이 되는 최악의 실패라 반드시 결과로 드러낸다.
# 사유는 strerror 대신 errno 로 고른 고정 문구다: strerror 는 로캘마다 달라 리포트가 재현되지 않고, 리포트에
# 싣는 문자열은 전부 우리가 통제한다. 항목마다 회귀 테스트가 있어야 해서 표를 좁게 유지한다.
_ACCESS_REASONS = {
    errno.ENOENT: "접근 실패: 경로 없음",
    errno.EACCES: "접근 실패: 권한 없음",
    errno.ENOTDIR: "접근 실패: 디렉터리가 아님",
}


def access_reason(err: OSError) -> str:
    return _ACCESS_REASONS.get(err.errno, f"접근 실패: {type(err).__name__}")


def walk_files(roots: list[str], config: ScanConfig,
               on_error: Callable[[OSError], None] | None = None) -> Iterator[str]:
    # 한계: followlinks=False 라 심볼릭 링크된 하위 디렉터리는 내려가지도, onerror 로 보고되지도 않는다.
    for root in roots:
        for dirpath, dirnames, filenames in os.walk(root, onerror=on_error):
            dirnames[:] = [
                d for d in dirnames
                if not any(ex.lower() in d.lower() for ex in config.exclude_dirs)
            ]
            for name in filenames:
                if os.path.splitext(name)[1].lower() in config.extensions:
                    yield os.path.join(dirpath, name)


class LocalSourceFile(SourceFile):
    def __init__(self, path: str):
        self.logical_path = path

    def __enter__(self) -> str:
        return self.logical_path

    def __exit__(self, *exc) -> None:
        return None


class LocalFsConnector(Connector):
    def __init__(self, roots: list[str]):
        self.roots = roots
        self._access_errors: list[FileResult] = []

    def iter_files(self, config: ScanConfig) -> Iterator[SourceFile]:
        self._access_errors.clear()     # 같은 커넥터를 두 번 순회해도 중복 누적되지 않게
        for path in walk_files(self.roots, config, on_error=self._on_walk_error):
            yield LocalSourceFile(path)

    def _on_walk_error(self, err: OSError) -> None:
        self._access_errors.append(FileResult(
            path=err.filename or "(경로 미상)", error=access_reason(err), unreadable=True))

    def iter_access_errors(self) -> Iterator[FileResult]:
        return iter(self._access_errors)
