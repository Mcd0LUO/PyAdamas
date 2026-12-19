"""heapq 模块的 pyadamas 子集（纯 pyadamas 源码）。

支持 heappush / heappop / heapify / heappushpop / heapreplace /
nlargest / nsmallest（含 key=）/ merge（含 key=/reverse=），以及 CPython 3.14
的 max-heap 变体 heappush_max / heappop_max / heapify_max /
heappushpop_max / heapreplace_max。元素按 `<` 比较；
空堆 heappop / heapreplace（及 max 变体）抛 IndexError。

语义边界（轻量标尺，见 docs/stdlib-gaps.md 第 8 节）：
- nlargest / nsmallest 的 key= 收函数值（object 形参）；同一个程序里
  先传 int 列表再传 float 列表会被 fresh_hole 定型成首个类型（PA 类型
  系统限制），混合数值类型调用需分属不同程序。
- merge(*iterables) 收可变数量的 list（CPython 收任意 iterable），返回
  list（CPython 返回生成器）；输入已排序，输出稳定合并。
- 核心堆操作（heappush/heappop/heapify/heappushpop/heapreplace）的堆形参
  收 list[int]（与 bisect 同口径）。此前用裸 list 时元素比较走
  pa_any_cmp_t 的通用标签路径，基准 62.7ms；改 list[int] 后编译器生成
  内联整数比较，降到 18.3ms。传 list[float] 现在在编译期被拒绝；此前虽
  能编译，但 heappop 返回的是 8B 位模式整数（type-tags 缺口），并非真
  正的 float 语义。这与 docs/compatibility.md 中「单独传 float 列表可用」
  的描述冲突，留给文档侧统一口径。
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
    """返回 [(key(x), x)] 这样的对列表（用两个平行 list 避免 tuple 排序）。"""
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
    # key= 口径：按 key 值降序稳定排序，返回原元素（CPython 等价于
    # sorted(iterable, key=key, reverse=True)[:n]，并列时保持输入次序）。
    # 用平行列表 + 稳定插入排序：此前相邻交换会打乱并列元素的次序。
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
    # key= 口径：按 key 值升序稳定排序（CPython 的 sorted(key=key)[:n]），
    # 并列元素保持输入次序。用平行列表 + 稳定插入排序。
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
    """合并多个已排序列表，返回排序后的 list（CPython 返回生成器）。

    key= 按 key 值比较；reverse=True 合并降序输入（同样稳定）。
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
