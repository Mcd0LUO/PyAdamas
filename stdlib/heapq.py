"""Binary heap operations on list[int], including the CPython 3.14 max-heap variants.

Supports heappush / heappop / heapify / heappushpop / heapreplace / nlargest /
nsmallest (with key=) and merge (with key=/reverse=), plus the max-heap variants
heappush_max / heappop_max / heapify_max / heappushpop_max / heapreplace_max.
Elements are ordered by `<`; heappop / heapreplace on an empty heap (and the max
variants) raise IndexError.

Semantic boundaries:
- nlargest / nsmallest take the key function as an object parameter, so a single
  program that passes an int list first and a float list later is pinned to the
  first type (a type system limit); mixing numeric element types needs separate
  programs.
- merge(*iterables) takes a variable number of lists (CPython accepts any
  iterable) and returns a list (CPython returns a generator); the inputs must be
  sorted and the merge is stable.
- The core heap operations type the heap parameter as list[int] (the same rule as
  bisect), which lets the compiler emit inline integer comparisons instead of the
  generic tagged path; list[float] is now rejected at compile time, where before
  it compiled but heappop returned an 8-byte bit pattern as an int rather than a
  real float.
"""

def _siftdown(heap: list[int], start: int, pos: int) -> None:
    newitem = heap[pos]
    while pos > start:
        parent = (pos - 1) >> 1
        if newitem < heap[parent]:
            heap[pos] = heap[parent]
            pos = parent
        else:
            break
    heap[pos] = newitem


def _siftup(heap: list[int], pos: int) -> None:
    n = len(heap)
    newitem = heap[pos]
    child = 2 * pos + 1
    while child < n:
        right = child + 1
        if right < n and heap[right] < heap[child]:
            child = right
        if heap[child] < newitem:
            heap[pos] = heap[child]
            pos = child
            child = 2 * pos + 1
        else:
            break
    heap[pos] = newitem


def heappush(heap: list[int], item: int) -> None:
    heap.append(item)
    _siftdown(heap, 0, len(heap) - 1)


def heappop(heap: list[int]) -> int:
    n = len(heap)
    if n == 0:
        raise IndexError("index out of range")
    last = heap.pop()
    if n == 1:
        return last
    top = heap[0]
    heap[0] = last
    _siftup(heap, 0)
    return top


def heapify(heap: list[int]) -> None:
    n = len(heap)
    i = (n - 1) // 2
    while i >= 0:
        _siftup(heap, i)
        i -= 1


def heappushpop(heap: list[int], item: int) -> int:
    if not heap:
        return item
    if heap[0] < item:
        top = heap[0]
        heap[0] = item
        _siftup(heap, 0)
        return top
    return item


def heapreplace(heap: list[int], item: int) -> int:
    if not heap:
        raise IndexError("index out of range")
    top = heap[0]
    heap[0] = item
    _siftup(heap, 0)
    return top


def heappush_max(heap: list[int], item: int) -> None:
    heap.append(item)
    pos = len(heap) - 1
    while pos > 0:
        parent = (pos - 1) >> 1
        if item > heap[parent]:
            heap[pos] = heap[parent]
            pos = parent
        else:
            break
    heap[pos] = item


def heappop_max(heap: list[int]) -> int:
    n = len(heap)
    if n == 0:
        raise IndexError("index out of range")
    last = heap.pop()
    if n == 1:
        return last
    top = heap[0]
    pos = 0
    child = 1
    while child < n - 1:
        right = child + 1
        if right < n - 1 and heap[right] > heap[child]:
            child = right
        if heap[child] > last:
            heap[pos] = heap[child]
            pos = child
            child = 2 * pos + 1
        else:
            break
    heap[pos] = last
    return top


def heapreplace_max(heap: list[int], item: int) -> int:
    if not heap:
        raise IndexError("index out of range")
    top = heap[0]
    n = len(heap)
    pos = 0
    child = 1
    while child < n:
        right = child + 1
        if right < n and heap[right] > heap[child]:
            child = right
        if heap[child] > item:
            heap[pos] = heap[child]
            pos = child
            child = 2 * pos + 1
        else:
            break
    heap[pos] = item
    return top


def heappushpop_max(heap: list[int], item: int) -> int:
    if not heap:
        return item
    if heap[0] > item:
        top = heap[0]
        n = len(heap)
        pos = 0
        child = 1
        while child < n:
            right = child + 1
            if right < n and heap[right] > heap[child]:
                child = right
            if heap[child] > item:
                heap[pos] = heap[child]
                pos = child
                child = 2 * pos + 1
            else:
                break
        heap[pos] = item
        return top
    return item


def heapify_max(heap: list[int]) -> None:
    n = len(heap)
    i = (n - 2) // 2
    while i >= 0:
        item = heap[i]
        pos = i
        child = 2 * pos + 1
        while child < n:
            right = child + 1
            if right < n and heap[right] > heap[child]:
                child = right
            if heap[child] > item:
                heap[pos] = heap[child]
                pos = child
                child = 2 * pos + 1
            else:
                break
        heap[pos] = item
        i -= 1


def _keyed(values: list, key: object) -> list:
    """Return the key of every value as a parallel list (avoids sorting tuples)."""
    ks: list = []
    xs: list = []
    if key is None:
        return values
    for x in values:
        ks.append(key(x))
        xs.append(x)
    return ks


def _keyed_sort(ks: list, items: list, desc: bool) -> None:
    """Stable O(n log n) merge sort on parallel key/element lists."""
    n = len(ks)
    if n < 2:
        return
    tmpk: list = []
    tmpi: list = []
    i = 0
    while i < n:
        tmpk.append(ks[i])
        tmpi.append(items[i])
        i += 1
    width = 1
    while width < n:
        left = 0
        while left < n:
            mid = left + width
            if mid > n:
                mid = n
            right = left + width + width
            if right > n:
                right = n
            a = left
            b = mid
            k = left
            while a < mid and b < right:
                take_left = True
                if desc:
                    if ks[a] < ks[b]:
                        take_left = False
                else:
                    if ks[a] > ks[b]:
                        take_left = False
                if take_left:
                    tmpk[k] = ks[a]
                    tmpi[k] = items[a]
                    a += 1
                else:
                    tmpk[k] = ks[b]
                    tmpi[k] = items[b]
                    b += 1
                k += 1
            while a < mid:
                tmpk[k] = ks[a]
                tmpi[k] = items[a]
                a += 1
                k += 1
            while b < right:
                tmpk[k] = ks[b]
                tmpi[k] = items[b]
                b += 1
                k += 1
            left = right
        i = 0
        while i < n:
            ks[i] = tmpk[i]
            items[i] = tmpi[i]
            i += 1
        width = width * 2


def nlargest(n: int, iterable: list, key: object = None) -> list:
    if n <= 0:
        return []
    if key is None:
        xs = sorted(iterable)
        if n >= len(xs):
            xs.reverse()
            return xs
        out = xs[len(xs) - n:]
        out.reverse()
        return out
    # key= path: stable descending sort by key value, returning the original
    # elements (ties keep input order).
    ks: list = []
    items: list = []
    for x in iterable:
        ks.append(key(x))
        items.append(x)
    _keyed_sort(ks, items, True)
    cnt = n
    if cnt > len(items):
        cnt = len(items)
    return items[:cnt]


def nsmallest(n: int, iterable: list, key: object = None) -> list:
    if n <= 0:
        return []
    if key is None:
        xs = sorted(iterable)
        if n >= len(xs):
            return xs
        return xs[:n]
    # key= path: stable ascending sort by key value (ties keep input order).
    ks: list = []
    items: list = []
    for x in iterable:
        ks.append(key(x))
        items.append(x)
    _keyed_sort(ks, items, False)
    cnt = n
    if cnt > len(items):
        cnt = len(items)
    return items[:cnt]


def merge(*iterables: list, key: object = None,
          reverse: bool = False) -> list:
    """Merge several sorted lists and return the merged list (CPython returns a generator).

    key= compares by key value; reverse=True merges descending input, also stably.
    """
    out: list = []
    # Keep active streams in input order so ties favor the earlier stream.
    streams: list[int] = []
    idx: list[int] = []
    keys: list = []
    for i in range(len(iterables)):
        if len(iterables[i]) > 0:
            streams.append(i)
            idx.append(0)
            x = iterables[i][0]
            if key is None:
                keys.append(x)
            else:
                keys.append(key(x))
    while len(streams) > 1:
        best = 0
        for i in range(1, len(streams)):
            if reverse:
                if keys[i] > keys[best]:
                    best = i
            elif keys[i] < keys[best]:
                best = i
        stream = streams[best]
        out.append(iterables[stream][idx[best]])
        idx[best] += 1
        if idx[best] == len(iterables[stream]):
            streams.pop(best)
            idx.pop(best)
            keys.pop(best)
        else:
            x = iterables[stream][idx[best]]
            if key is None:
                keys[best] = x
            else:
                keys[best] = key(x)
    # CPython drains the last stream without evaluating any more keys.
    if len(streams) == 1:
        for i in range(idx[0], len(iterables[streams[0]])):
            out.append(iterables[streams[0]][i])
    return out
