from abc import ABC, abstractmethod

from pii_scanner.core.locate import LineLocator, Locator


class Extractor(ABC):
    @abstractmethod
    def extract(self, path: str) -> str:
        ...

    def extract_located(self, path: str) -> tuple[str, Locator]:
        text = self.extract(path)
        return text, LineLocator(text)


class EncryptedFileError(Exception):
    """비밀번호로 암호화돼 추출할 수 없는 파일 — 실패가 아니라 '건너뜀'으로 분류한다."""
