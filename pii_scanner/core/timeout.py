# 워커 스레드는 밖에서 죽일 수 없어, 한 파일 처리가 순수 파이썬으로 무한 스핀(병리적 PDF 의 pdfminer
# 파싱 폭탄, T-016)하면 스레드풀이 교착된다. CPython 비동기 예외 주입(PyThreadState_SetAsyncExc)으로
# 바이트코드 사이에서 끊는다. C 레벨 블로킹(서브프로세스 대기 등)은 못 끊으므로 각자 timeout 을 건다.
import ctypes
import threading
from collections.abc import Callable
from typing import Any


class CallTimeout(Exception):
    pass


def _async_raise(tid: int, exctype: type) -> None:
    n = ctypes.pythonapi.PyThreadState_SetAsyncExc(ctypes.c_long(tid), ctypes.py_object(exctype))
    if n > 1:                                   # 여러 스레드에 걸림 → 되돌림
        ctypes.pythonapi.PyThreadState_SetAsyncExc(ctypes.c_long(tid), None)


def run_with_timeout(fn: Callable[[], Any], timeout: float,
                     poll: float = 5.0, tries: int = 6) -> Any:
    box: dict[str, Any] = {}

    def run() -> None:
        try:
            box["value"] = fn()
        except BaseException as exc:
            box["error"] = exc

    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(timeout)
    if not t.is_alive():
        if "error" in box:
            raise box["error"]
        return box.get("value")
    # 중간 except 가 주입 예외를 삼킬 수 있어 여러 번 시도한다. 끝내 안 죽으면 daemon 이라 종료 시 정리된다.
    for _ in range(tries):
        if t.ident is not None:
            _async_raise(t.ident, CallTimeout)
        t.join(poll)
        if not t.is_alive():
            break
    raise CallTimeout(f"호출이 제한시간 {timeout}s 를 초과했습니다")
