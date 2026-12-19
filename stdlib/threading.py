"""threading 协作式切片（纯 pyadamas 源码，无运行期改动）。

PA 是 M=1 协作式 vthread 模型（time.sleep 是让出点）。本模块提供：
Lock / RLock / Event / Condition / Semaphore / BoundedSemaphore。
阻塞等待用 time.sleep 轮询实现（与 queue.py 同口径），因此跨 vthread
的竞争/唤醒可以工作；但**不是** OS 线程安全的实现。

语义边界：
- Lock.acquire 支持 blocking= 与 timeout=（-1 表示无限等待）；等待已持有
  的锁会一直让出（同 vthread 重入会死锁，和 CPython 的 Lock 语义一致），
  不再像旧版那样抛 RuntimeError。
- RLock 是可重入计数锁；没有线程身份接口，owner 检查按「当前是否有持有者」
  近似（同一进程内协作调度下可用）。
- Condition.wait 释放锁后轮询等待 notify 令牌，再重新取锁；notify/notify_all
  发放令牌；不检查调用者是否持有锁（CPython 会 RuntimeError）。
- Event.wait / Condition.wait / Semaphore.acquire 的 timeout 沿用 -1.0 表示
  无限等待的旧接口口径（0.953 起动态域 None 已有单例盒，但本模块数值形参
  仍按 CPython 的 -1/负值约定；显式传 None 不走无限等待）。
- 不做 Thread / Timer / Barrier / current_thread / get_ident / local；
  运行期没有 OS 线程或 vthread id 原语。
"""

import time

_POLL = 0.001


class Lock:
    _locked: bool

    def __init__(self) -> None:
        self._locked = False

    def acquire(self, blocking: bool = True, timeout: float = -1.0) -> bool:
        if not blocking:
            if timeout != -1.0:
                raise ValueError("can't specify a timeout for a non-blocking call")
            if not self._locked:
                self._locked = True
                return True
            return False
        if timeout < 0.0 and timeout != -1.0:
            raise ValueError("timeout value must be a non-negative number")
        if timeout == -1.0:
            while self._locked:
                time.sleep(_POLL)
            self._locked = True
            return True
        end = time.monotonic() + timeout
        while self._locked:
            if time.monotonic() >= end:
                return False
            time.sleep(_POLL)
        self._locked = True
        return True

    def release(self) -> None:
        if not self._locked:
            raise RuntimeError("release unlocked lock")
        self._locked = False

    def locked(self) -> bool:
        return self._locked

    def __enter__(self) -> "Lock":
        self.acquire()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        self.release()
        return False


class RLock:
    _lock: Lock
    _count: int

    def __init__(self) -> None:
        self._lock = Lock()
        self._count = 0

    def acquire(self, blocking: bool = True, timeout: float = -1.0) -> bool:
        if self._count > 0:
            self._count = self._count + 1
            return True
        if self._lock.acquire(blocking, timeout):
            self._count = 1
            return True
        return False

    def release(self) -> None:
        if self._count <= 0:
            raise RuntimeError("cannot release un-acquired lock")
        self._count = self._count - 1
        if self._count == 0:
            self._lock.release()

    def _is_owned(self) -> bool:
        return self._count > 0

    def __enter__(self) -> "RLock":
        self.acquire()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        self.release()
        return False


class Event:
    _flag: bool

    def __init__(self) -> None:
        self._flag = False

    def is_set(self) -> bool:
        return self._flag

    def isSet(self) -> bool:
        return self._flag

    def set(self) -> None:
        self._flag = True

    def clear(self) -> None:
        self._flag = False

    def wait(self, timeout: float = -1.0) -> bool:
        if self._flag:
            return True
        if timeout < 0.0:
            while not self._flag:
                time.sleep(_POLL)
            return True
        end = time.monotonic() + timeout
        while not self._flag:
            if time.monotonic() >= end:
                return False
            time.sleep(_POLL)
        return True


class Condition:
    _lock: Any
    _tokens: int
    _waiting: int

    def __init__(self, lock: Any = None) -> None:
        if lock is None:
            self._lock = RLock()
        else:
            self._lock = lock
        self._tokens = 0
        self._waiting = 0

    def acquire(self, blocking: bool = True, timeout: float = -1.0) -> bool:
        l = self._lock
        return l.acquire(blocking, timeout)

    def release(self) -> None:
        l = self._lock
        l.release()

    def __enter__(self) -> "Condition":
        self.acquire()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        self.release()
        return False

    def wait(self, timeout: float = -1.0) -> bool:
        self.release()
        self._waiting = self._waiting + 1
        got = False
        if timeout < 0.0:
            while self._tokens <= 0:
                time.sleep(_POLL)
            self._tokens = self._tokens - 1
            got = True
        else:
            end = time.monotonic() + timeout
            while self._tokens <= 0:
                if time.monotonic() >= end:
                    break
                time.sleep(_POLL)
            if self._tokens > 0:
                self._tokens = self._tokens - 1
                got = True
        self._waiting = self._waiting - 1
        self.acquire()
        return got

    def wait_for(self, predicate: Any, timeout: float = -1.0) -> bool:
        end = -1.0
        if timeout >= 0.0:
            end = time.monotonic() + timeout
        while True:
            p = predicate
            if p():
                return True
            if end >= 0.0:
                rem = end - time.monotonic()
                if rem <= 0.0:
                    return False
                self.wait(rem)
            else:
                self.wait(-1.0)

    def notify(self, n: int = 1) -> None:
        k = n
        if k > self._waiting:
            k = self._waiting
        if k > 0:
            self._tokens = self._tokens + k

    def notify_all(self) -> None:
        if self._waiting > 0:
            self._tokens = self._tokens + self._waiting

    def notifyAll(self) -> None:
        self.notify_all()


class Semaphore:
    _value: int
    _initial: int

    def __init__(self, value: int = 1) -> None:
        if value < 0:
            raise ValueError("semaphore initial value must be >= 0")
        self._value = value
        self._initial = value

    def acquire(self, blocking: bool = True, timeout: float = -1.0) -> bool:
        if not blocking:
            if self._value > 0:
                self._value = self._value - 1
                return True
            return False
        if timeout < 0.0 and timeout != -1.0:
            raise ValueError("timeout value must be a non-negative number")
        if timeout == -1.0:
            while self._value <= 0:
                time.sleep(_POLL)
            self._value = self._value - 1
            return True
        end = time.monotonic() + timeout
        while self._value <= 0:
            if time.monotonic() >= end:
                return False
            time.sleep(_POLL)
        self._value = self._value - 1
        return True

    def release(self, n: int = 1) -> None:
        if n < 1:
            raise ValueError("n must be one or more")
        self._value = self._value + n

    def __enter__(self) -> "Semaphore":
        self.acquire()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        self.release()
        return False


class BoundedSemaphore(Semaphore):
    def __init__(self, value: int = 1) -> None:
        if value < 0:
            raise ValueError("semaphore initial value must be >= 0")
        self._value = value
        self._initial = value

    def release(self, n: int = 1) -> None:
        if n < 1:
            raise ValueError("n must be one or more")
        if self._value + n > self._initial:
            raise ValueError("Semaphore released too many times")
        self._value = self._value + n
