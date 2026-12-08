"""threading 最小切片（0.953）：Lock（纯 Python，无运行期改动）。

⚠️ 限制（必须知悉）：PA 是协作式 vthread 模型。
  - 非竞争路径的 acquire/release/locked 与 CPython 一致；
  - `acquire(blocking=False)` 在已持有时返回 False（与 CPython 一致）；
  - **阻塞式 acquire 在已持有时抛 RuntimeError**（CPython 会阻塞/死锁）；
    运行期没有同步条件变量，阻塞等待需等后续调度器支持。

支持：Lock(acquire/release/locked/__enter__/__exit__)。不做 Thread/RLock/Event/Condition。
"""


class Lock:
    def __init__(self):
        self._locked = False

    def acquire(self, blocking=True):
        if not self._locked:
            self._locked = True
            return True
        if not blocking:
            return False
        raise RuntimeError(
            "threading.Lock: blocking acquire on a held lock is not supported "
            "(cooperative vthread model)")

    def release(self):
        if not self._locked:
            raise RuntimeError("release unlocked lock")
        self._locked = False

    def locked(self):
        return self._locked

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, exc_type, exc, tb):
        self.release()
