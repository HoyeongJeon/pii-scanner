import os
import tempfile

import pytest

pytest.importorskip("dropbox")
from unittest.mock import MagicMock

import dropbox
import requests

from pii_scanner.config import ScanConfig
from pii_scanner.connectors.dropbox_conn import (
    DropboxConnector,
    DropboxSourceFile,
    _retry,
)
from pii_scanner.connectors.state import ScanState
from pii_scanner.core.scanner import scan_parallel


def _dbx_download(fail=False):
    dbx = MagicMock()
    seen = {}

    def dl(local, path):
        seen["local"], seen["path"] = local, path
        open(local, "wb").close()
        if fail:
            raise RuntimeError("download failed")
    dbx.files_download_to_file.side_effect = dl
    return dbx, seen


def test_sourcefile_downloads_to_systemp_and_deletes():
    dbx, seen = _dbx_download()
    sf = DropboxSourceFile(dbx, "/팀/a.xlsx", "/팀/A.xlsx")
    with sf as local:
        assert os.path.exists(local)
        assert local.startswith(tempfile.gettempdir())     # 동기화 폴더 밖(시스템 temp)
        assert seen["path"] == "/팀/a.xlsx"                 # path_lower 로 다운로드
    assert not os.path.exists(local)                         # __exit__ 에서 삭제
    assert sf.logical_path == "/팀/A.xlsx"

    with pytest.raises(RuntimeError):
        with sf as local:
            raise RuntimeError("boom")
    assert not os.path.exists(local)                         # with 블록 예외에도 정리


def test_sourcefile_cleans_temp_when_download_fails():
    # 다운로드(__enter__) 자체가 실패하면 with 는 __exit__ 를 안 부른다 →
    # __enter__ 가 스스로 temp 를 정리하고 예외를 전파해야 한다.
    dbx, seen = _dbx_download(fail=True)
    with pytest.raises(RuntimeError):
        DropboxSourceFile(dbx, "/팀/gone.txt", "/팀/gone.txt").__enter__()
    assert not os.path.exists(seen["local"])


def _raise_then_ok(*errors):
    it = iter(errors)

    def fn():
        e = next(it, None)
        if e is not None:
            raise e
        return "ok"
    return fn


@pytest.mark.parametrize("errors,slept", [
    # 429: Retry-After(backoff) 만큼 정확히 대기. backoff=0 을 1초로 바꾸지 않는다(I2 회귀 방지)
    ([dropbox.exceptions.RateLimitError("rid", None, backoff=7.0)], [7.0]),
    ([dropbox.exceptions.RateLimitError("rid", None, backoff=0)], [0]),
    # 5xx·일시적 네트워크 끊김: 지수 백오프(지터 0 → 1, 2초)
    ([dropbox.exceptions.InternalServerError("rid", 500, "boom")] * 2, [1.0, 2.0]),
    ([requests.exceptions.ConnectionError("RemoteDisconnected")] * 2, [1.0, 2.0]),
    ([requests.exceptions.Timeout("read timed out")], [1.0]),
])
def test_retry_waits_then_succeeds(errors, slept):
    waits = []
    assert _retry(_raise_then_ok(*errors), sleep=waits.append, rand=lambda: 0.0) == "ok"
    assert waits == slept


def test_retry_gives_up():
    # 409 등 ApiError 는 재시도 없이 즉시 전파(스킵+기록은 호출부 몫)
    with pytest.raises(dropbox.exceptions.ApiError):
        _retry(_raise_then_ok(dropbox.exceptions.ApiError("rid", "err", "msg", None)),
               sleep=lambda *_: None)
    # 영속적 네트워크 오류는 max_tries 후 그대로 전파(무한 재시도 금지)
    with pytest.raises(requests.exceptions.ConnectionError):
        _retry(_raise_then_ok(*[requests.exceptions.ConnectionError("down")] * 3),
               max_tries=3, sleep=lambda *_: None, rand=lambda: 0.0)
    # max_tries<1 이면 raise None(TypeError) 대신 명확한 ValueError(I1 회귀 방지)
    with pytest.raises(ValueError):
        _retry(lambda: 1, max_tries=0)


def _file(name, path):
    m = MagicMock(spec=dropbox.files.FileMetadata)
    m.name = name; m.path_lower = path.lower(); m.path_display = path
    return m


def _two_pages(*page1):
    dbx = MagicMock()
    dbx.files_list_folder.return_value = MagicMock(entries=list(page1), cursor="C1", has_more=True)
    dbx.files_list_folder_continue.return_value = MagicMock(
        entries=[_file("b.pdf", "/팀/b.pdf")], cursor="C2", has_more=False)
    return dbx


def test_listing_paginates_filters_and_saves_cursor_per_page(tmp_path):
    page1 = [_file("a.xlsx", "/팀/a.xlsx"), MagicMock(spec=dropbox.files.FolderMetadata),
             _file("c.docx", "/팀/c.docx"), _file("skip.bin", "/팀/skip.bin")]
    st = ScanState("b1", base_dir=str(tmp_path))
    dbx = _two_pages(*page1)
    batches = [[sf.logical_path for sf in b]
               for b in DropboxConnector(dbx, "/팀", state=st).iter_batches(ScanConfig())]
    assert batches == [["/팀/a.xlsx", "/팀/c.docx"], ["/팀/b.pdf"]]   # 폴더·비대상 확장자 제외
    dbx.files_list_folder.assert_called_once_with("/팀", recursive=True)
    dbx.files_list_folder_continue.assert_called_once_with("C1")
    assert st.load_cursor() == "C2"

    conn = DropboxConnector(_two_pages(*page1), "/팀")
    flat = [sf.logical_path for sf in conn.iter_files(ScanConfig())]
    assert flat == ["/팀/a.xlsx", "/팀/c.docx", "/팀/b.pdf"]


def test_listing_resumes_from_saved_cursor(tmp_path):
    dbx = MagicMock()
    dbx.files_list_folder_continue.return_value = MagicMock(
        entries=[_file("c.txt", "/팀/c.txt")], cursor="C9", has_more=False)
    st = ScanState("b2", base_dir=str(tmp_path)); st.save_cursor("SAVED")

    batches = [[sf.logical_path for sf in b]
               for b in DropboxConnector(dbx, "/팀", state=st).iter_batches(ScanConfig())]
    assert batches == [["/팀/c.txt"]]
    dbx.files_list_folder.assert_not_called()                # 처음부터 안 훑음
    dbx.files_list_folder_continue.assert_called_once_with("SAVED")
    assert st.load_cursor() == "C9"


def test_iter_batches_drives_scan_parallel_end_to_end(tmp_path, fake_extract):
    # 실제 DropboxConnector.iter_batches → scan_parallel 종단 경로: 2페이지를 병렬 기록하고
    # 페이지마다 커서가 진행돼 최종 커서까지 저장되는지(통합 seam) 검증.
    dbx = _two_pages(_file("a.txt", "/팀/a.txt"), _file("c.txt", "/팀/c.txt"))
    fake_extract(dict.fromkeys(["/팀/a.txt", "/팀/c.txt", "/팀/b.pdf"], "주민 900101-1234568"))
    st = ScanState("e2e", base_dir=str(tmp_path / "state"))
    conn = DropboxConnector(dbx, "/팀", state=st)
    result = scan_parallel(conn, ScanConfig(), state=st, max_workers=4)
    assert result.files == []
    reopened = ScanState("e2e", base_dir=str(tmp_path / "state"))
    recorded = sorted(fr.path for fr in reopened.iter_results())
    assert recorded == ["/팀/a.txt", "/팀/b.pdf", "/팀/c.txt"]   # 재기록 없이 각 1회
    assert st.load_cursor() == "C2"


def test_source_file_carries_content_hash_from_listing():
    entry = dropbox.files.FileMetadata(
        name="a.txt", path_lower="/a.txt", path_display="/A.txt", content_hash="h" * 64)
    dbx = MagicMock()
    dbx.files_list_folder.return_value = MagicMock(entries=[entry], cursor="c", has_more=False)
    conn = DropboxConnector(dbx, "")
    assert [sf.content_hash for sf in conn.iter_files(ScanConfig())] == ["h" * 64]
