from abc import ABC, abstractmethod
from collections.abc import Iterator
from typing import TYPE_CHECKING

from pii_scanner.config import ScanConfig

if TYPE_CHECKING:                      # models ↔ connectors 순환 import 회피
    from pii_scanner.core.models import FileResult


class SourceFile(ABC):
    """진입하면 읽을 수 있는 로컬 경로를 내고(필요시 다운로드), 나오면 정리(temp 삭제)한다."""

    logical_path: str

    @abstractmethod
    def __enter__(self) -> str:
        ...

    @abstractmethod
    def __exit__(self, *exc) -> None:
        ...


class Connector(ABC):
    @abstractmethod
    def iter_files(self, config: ScanConfig) -> Iterator[SourceFile]:
        ...

    def iter_batches(self, config: ScanConfig) -> Iterator[list[SourceFile]]:
        """병렬 스캔의 동시 처리 단위. 페이지·커서가 있는 커넥터는 한 페이지를 한 배치로 묶는다."""
        for sf in self.iter_files(config):
            yield [sf]

    def iter_access_errors(self) -> Iterator["FileResult"]:
        """순회 실패로 '스캔조차 못 한' 경로(unreadable=True). 순회를 끝까지 소비한 뒤에야 완전하다.

        폴더를 못 읽었는데 '탐지 0건'으로 보고되면 감사 결과가 거짓 안심이 되므로 조용히 삼키지 않는다.
        """
        return iter(())
