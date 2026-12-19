"""queue —— FIFO/LIFO/优先级队列（纯 pyadamas 源码，stdlib3）。

覆盖 Queue / LifoQueue / PriorityQueue / SimpleQueue 与 Empty / Full /
ShutDown。接口同 CPython：put / put_nowait / get / get_nowait / qsize /
empty / full / task_done / join / shutdown(immediate=)，maxsize=0 表示不限。

语义边界（轻量标尺，见 docs/stdlib-batch3.md）：
- **线程安全**：pa 运行时是 M=1 协作式（vthread 单 OS 线程、全局态无锁），
  所以这里不加锁；跨 vthread 访问是协作切换、不会真并发。阻塞口径用
  time.sleep 轮询（sleep 是 vthread 的让出点），功能上等价于 CPython 的
  Condition 等待，但**不是** OS 线程安全的实现。
- 阻塞 put/get 在单线程里会一直等（同 CPython 会死锁的用法）；测试只钉
  put_nowait/get_nowait 与带 timeout 的路径。
- timeout 默认 None 表示无限等待（CPython 3.14 口径）；非负数按秒超时，
  负数抛 ValueError("'timeout' must be a non-negative number")。动态域
  timeout: Any 的 None/0 已由 0.953 规范单例盒区分，显式 timeout=0 按 0 秒
  立即超时。
- 3.14 的 shutdown(immediate=False)：之后 put 抛 ShutDown；get 先排空队列
  再抛 ShutDown；immediate=True 立即清空并按排空数量减少 unfinished，
  从而唤醒 join。
- PriorityQueue 用 heapq，元素按 `<` 比较（与 CPython 的堆一致）。
"""

import heapq
import time

_POLL = 0.001


class Empty(Exception):
    """队列为空（get_nowait / get(timeout=...)）。"""


class Full(Exception):
    """队列已满（put_nowait / put(timeout=...)，仅 maxsize>0）。"""


class ShutDown(Exception):
    """队列已 shutdown（3.14 新增）。"""


class Queue:
    """FIFO 队列。"""

    maxsize: int
    _items: list[unknown]
    _head: int
    _unfinished: int
    _shutdown: bool

    def __init__(self, maxsize: int = 0) -> None:
        self.maxsize = maxsize
        self._items = []
        self._head = 0
        self._unfinished = 0
        self._shutdown = False

    def qsize(self) -> int:
        return len(self._items) - self._head

    def empty(self) -> bool:
        return self.qsize() == 0

    def full(self) -> bool:
        if self.maxsize <= 0:
            return False
        return self.qsize() >= self.maxsize

    def _enqueue(self, item: unknown) -> None:
        self._items.append(item)

    def _dequeue(self) -> unknown:
        item = self._items[self._head]
        self._head = self._head + 1
        if self._head > 64 and self._head * 2 > len(self._items):
            keep: list[unknown] = []
            i = self._head
            while i < len(self._items):
                keep.append(self._items[i])
                i += 1
            self._items = keep
            self._head = 0
        return item

    def put(self, item: unknown, block: bool = True,
            timeout: Any = None) -> None:
        if self._shutdown:
            raise ShutDown
        if not block:
            if self.maxsize > 0 and self.qsize() >= self.maxsize:
                raise Full
            self._enqueue(item)
            self._unfinished = self._unfinished + 1
            return
        if self.maxsize > 0:
            if timeout is None:
                while self.full():
                    if self._shutdown:
                        raise ShutDown
                    time.sleep(_POLL)
            else:
                t = float(timeout)
                if t < 0.0:
                    raise ValueError("'timeout' must be a non-negative number")
                end = time.monotonic() + t
                while self.full():
                    if self._shutdown:
                        raise ShutDown
                    if time.monotonic() >= end:
                        raise Full
                    time.sleep(_POLL)
        self._enqueue(item)
        self._unfinished = self._unfinished + 1

    def put_nowait(self, item: unknown) -> None:
        self.put(item, False, None)

    def get(self, block: bool = True, timeout: Any = None) -> unknown:
        if self._shutdown and self.qsize() == 0:
            raise ShutDown
        if not block:
            if self.qsize() == 0:
                raise Empty
            return self._dequeue()
        if timeout is None:
            while self.qsize() == 0:
                if self._shutdown:
                    raise ShutDown
                time.sleep(_POLL)
        else:
            t = float(timeout)
            if t < 0.0:
                raise ValueError("'timeout' must be a non-negative number")
            end = time.monotonic() + t
            while self.qsize() == 0:
                if self._shutdown:
                    raise ShutDown
                if time.monotonic() >= end:
                    raise Empty
                time.sleep(_POLL)
        return self._dequeue()

    def get_nowait(self) -> unknown:
        return self.get(False, None)

    def task_done(self) -> None:
        if self._unfinished <= 0:
            raise ValueError("task_done() called too many times")
        self._unfinished = self._unfinished - 1

    def join(self) -> None:
        while self._unfinished > 0:
            time.sleep(_POLL)

    def shutdown(self, immediate: bool = False) -> None:
        self._shutdown = True
        if immediate:
            drained = self.qsize()
            while self.qsize() > 0:
                self._dequeue()
            if self._unfinished > 0:
                if drained >= self._unfinished:
                    self._unfinished = 0
                else:
                    self._unfinished = self._unfinished - drained
            if self.qsize() == 0:
                self._items = []
                self._head = 0


class LifoQueue(Queue):
    """后进先出队列（栈）。"""

    def _enqueue(self, item: unknown) -> None:
        self._items.append(item)

    def _dequeue(self) -> unknown:
        item = self._items.pop()
        self._head = 0
        return item

    def qsize(self) -> int:
        return len(self._items)

    def empty(self) -> bool:
        return len(self._items) == 0


class PriorityQueue(Queue):
    """优先级队列（heapq 最小堆）。"""

    def _enqueue(self, item: unknown) -> None:
        heapq.heappush(self._items, item)

    def _dequeue(self) -> unknown:
        item = heapq.heappop(self._items)
        self._head = 0
        return item

    def qsize(self) -> int:
        return len(self._items)

    def empty(self) -> bool:
        return len(self._items) == 0


class SimpleQueue:
    """无上限、无 task_done 的简单 FIFO（同 CPython queue.SimpleQueue 面）。"""

    _items: list[unknown]
    _head: int

    def __init__(self) -> None:
        self._items = []
        self._head = 0

    def _compact(self) -> None:
        if self._head > 64 and self._head * 2 > len(self._items):
            keep: list[unknown] = []
            i = self._head
            while i < len(self._items):
                keep.append(self._items[i])
                i += 1
            self._items = keep
            self._head = 0

    def qsize(self) -> int:
        return len(self._items) - self._head

    def empty(self) -> bool:
        return self.qsize() == 0

    def put(self, item: unknown, block: bool = True,
            timeout: Any = None) -> None:
        self._items.append(item)

    def put_nowait(self, item: unknown) -> None:
        self._items.append(item)

    def get(self, block: bool = True, timeout: Any = None) -> unknown:
        if not block:
            if self.empty():
                raise Empty
            item = self._items[self._head]
            self._head = self._head + 1
            self._compact()
            return item
        if timeout is None:
            while self.empty():
                time.sleep(_POLL)
        else:
            t = float(timeout)
            if t < 0.0:
                raise ValueError("'timeout' must be a non-negative number")
            end = time.monotonic() + t
            while self.empty():
                if time.monotonic() >= end:
                    raise Empty
                time.sleep(_POLL)
        item = self._items[self._head]
        self._head = self._head + 1
        self._compact()
        return item

    def get_nowait(self) -> unknown:
        return self.get(False, None)
