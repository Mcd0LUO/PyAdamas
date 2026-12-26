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
    # elements (CPython's sorted(iterable, key=key, reverse=True)[:n], with ties in
    # input order). Parallel lists plus a stable insertion sort: adjacent swaps
    # used to reorder tied elements.
    ks: list = []
    items: list = []
    for x in iterable:
        k = key(x)
        pos = len(items)
        while pos > 0 and k > ks[pos - 1]:
            pos -= 1
        ks.insert(pos, k)
        items.insert(pos, x)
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
    # key= path: stable ascending sort by key value (CPython's
    # sorted(key=key)[:n]), with tied elements in input order. Parallel lists plus
    # a stable insertion sort.
    ks: list = []
    items: list = []
    for x in iterable:
        k = key(x)
        pos = len(items)
        while pos > 0 and k < ks[pos - 1]:
            pos -= 1
        ks.insert(pos, k)
        items.insert(pos, x)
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
    n = len(iterables)
    idx: list[int] = []
    i = 0
    while i < n:
        idx.append(0)
        i += 1
    while True:
        best = -1
        best_k: object = None
        i = 0
        while i < n:
            if idx[i] < len(iterables[i]):
                x = iterables[i][idx[i]]
                k = x
                if not (key is None):
                    k = key(x)
                if best < 0:
                    best = i
                    best_k = k
                else:
                    if reverse:
                        if k > best_k:
                            best = i
                            best_k = k
                    else:
                        if k < best_k:
                            best = i
                            best_k = k
            i += 1
        if best < 0:
            break
        out.append(iterables[best][idx[best]])
        idx[best] = idx[best] + 1
    return out
