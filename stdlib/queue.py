"""FIFO, LIFO and priority queues.

Covers Queue / LifoQueue / PriorityQueue / SimpleQueue with Empty / Full /
ShutDown. The interface matches CPython: put / put_nowait / get / get_nowait /
qsize / empty / full / task_done / join / shutdown(immediate=); maxsize=0 means
unbounded.

Semantic boundaries:
- No locking: the runtime is cooperative on a single OS thread (vthreads, global
  state without locks), so cross-vthread access switches cooperatively instead of
  running concurrently. Blocking polls with time.sleep, which is the vthread yield
  point; that is functionally equivalent to CPython's Condition wait but is not
  OS-thread safe.
- A blocking put/get in a single thread waits forever (the same usage would
  deadlock in CPython); tests only pin put_nowait/get_nowait and the timeout
  paths.
- timeout defaults to None, meaning wait forever (CPython 3.14 rule); a
  non-negative value is a second-based deadline and a negative one raises
  ValueError("'timeout' must be a non-negative number"). An explicit timeout=0
  expires immediately.
- shutdown(immediate=False) as in 3.14: later put calls raise ShutDown and get
  drains the queue before raising ShutDown; immediate=True clears the queue at
  once and reduces unfinished by the drained count so join wakes up.
- PriorityQueue uses heapq, so elements are ordered by `<` (as in CPython's heap).
"""

import heapq
import time

_POLL = 0.001


class Empty(Exception):
    """Raised when the queue is empty (get_nowait / get(timeout=...))."""


class Full(Exception):
    """Raised when the queue is full (put_nowait / put(timeout=...), maxsize>0 only)."""


class ShutDown(Exception):
    """Raised when the queue has been shut down (new in 3.14)."""


class Queue:
    """FIFO queue."""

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
    """Last-in first-out queue (stack)."""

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
    """Priority queue backed by a heapq min-heap."""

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
    """Unbounded FIFO without task_done (same surface as CPython's queue.SimpleQueue)."""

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
