import os
import random
import tempfile
import time
from collections.abc import Iterator

import dropbox
import requests

from pii_scanner.config import ScanConfig
from pii_scanner.connectors.base import Connector, SourceFile

_TRANSIENT = (
    dropbox.exceptions.InternalServerError,
    requests.exceptions.ConnectionError,
    requests.exceptions.Timeout,
    requests.exceptions.ChunkedEncodingError,
)


def _retry(fn, max_tries: int = 5, sleep=time.sleep, rand=random.random):
    """429 는 Retry-After 대로, 5xx·일시적 네트워크 오류는 지수 백오프로 재시도. 그 외(409 등)는 즉시 전파."""
    delay = 1.0
    last: BaseException | None = None
    for _ in range(max_tries):
        try:
            return fn()
        except dropbox.exceptions.RateLimitError as e:
            last = e
            wait = getattr(e, "backoff", None)
            sleep(wait if wait is not None else 1.0)        # Retry-After 준수(0 도 그대로)
        except _TRANSIENT as e:
            last = e
            sleep(delay + rand())
            delay *= 2
    if last is None:
        raise ValueError("_retry: max_tries 는 1 이상이어야 합니다")
    raise last


class DropboxSourceFile(SourceFile):
    """진입 시 시스템 temp(동기화 폴더 밖)로 내려받고, 나올 때 지운다."""

    def __init__(self, dbx, dbx_path: str, logical_path: str, temp_dir: str | None = None,
                 content_hash: str | None = None):
        self.dbx = dbx
        self.content_hash = content_hash
        self.dbx_path = dbx_path            # path_lower — 다운로드용
        self.logical_path = logical_path    # path_display — 리포트용
        self._temp_dir = temp_dir
        self._temp_path: str | None = None

    def __enter__(self) -> str:
        fd, self._temp_path = tempfile.mkstemp(
            suffix=os.path.splitext(self.logical_path)[1], dir=self._temp_dir)
        os.close(fd)
        try:
            _retry(lambda: self.dbx.files_download_to_file(self._temp_path, self.dbx_path))
        except BaseException:
            self.__exit__(None, None, None)
            raise
        return self._temp_path

    def __exit__(self, *exc) -> None:
        if self._temp_path:
            try:
                if os.path.exists(self._temp_path):
                    os.remove(self._temp_path)
            except OSError:
                pass  # 정리 실패가 원래 예외를 가리지 않게
        self._temp_path = None


class DropboxConnector(Connector):
    """재귀 나열해 한 API 페이지를 한 배치로 흘려보낸다.

    커서는 페이지를 '완전히 소진한 뒤'에만 저장한다 — 제너레이터는 소비자가 그 배치를 다 기록하고 다음을
    요청할 때 재개되므로, 페이지 중간 크래시면 커서가 이전 위치에 머물러 재나열되고 done-set 이 중복을 막는다.
    """

    def __init__(self, dbx, root: str, state=None, temp_dir: str | None = None):
        self.dbx = dbx
        self.root = root
        self.state = state
        self.temp_dir = temp_dir

    def iter_files(self, config: ScanConfig) -> Iterator[SourceFile]:
        for batch in self.iter_batches(config):
            yield from batch

    def iter_batches(self, config: ScanConfig) -> Iterator[list[SourceFile]]:
        cursor = self.state.load_cursor() if self.state else None
        if cursor is None:
            res = _retry(lambda: self.dbx.files_list_folder(self.root, recursive=True))
        else:
            res = _retry(lambda: self.dbx.files_list_folder_continue(cursor))
        while True:
            batch = [
                DropboxSourceFile(self.dbx, entry.path_lower, entry.path_display, self.temp_dir,
                                  getattr(entry, "content_hash", None))
                for entry in res.entries
                if isinstance(entry, dropbox.files.FileMetadata)
                and os.path.splitext(entry.name)[1].lower() in config.extensions
            ]
            if batch:
                yield batch
            nxt = res.cursor                                  # 람다 늦은 바인딩 방지
            if self.state is not None:
                self.state.save_cursor(nxt)
            if not res.has_more:
                break
            res = _retry(lambda: self.dbx.files_list_folder_continue(nxt))
