# pyadamas: list-suffix
# B2：`rest = []; for k in range(head, n): rest.append(pending[k]); pending = rest`
# 的唯一持有者 list 后缀原地收缩（R14 起 -O2 默认开；PYADAMAS_LIST_SUFFIX=0 关）。
# 覆盖：部分出队、全部出队、空区间、后续继续 append、嵌套/重复重建。

def drain(n: int) -> int:
    pending = []
    done = 0
    for t in range(n):
        if t % 3 == 0:
            pending.append((t, t % 7 + 1))
        head = 0
        m = len(pending)
        while head < m:
            item = pending[head]
            if item[0] + item[1] <= t:
                done += 1
                head += 1
            else:
                break
        if head > 0:
            rest = []
            for k in range(head, m):
                rest.append(pending[k])
            pending = rest
    return done + len(pending)

def rebuild(n: int) -> list[int]:
    xs = []
    for r in range(n):
        for i in range(r % 5):
            xs.append(r * 10 + i)
        cut = len(xs) // 2
        tail = []
        for k in range(cut, len(xs)):
            tail.append(xs[k])
        xs = tail
    return xs

print(drain(200))
print(drain(0), drain(1), drain(6))
print(rebuild(9))
print(rebuild(0), rebuild(3))

# 重建后继续 append，确认容量/长度状态正确。
def reuse_after(n: int) -> list[int]:
    xs = []
    for r in range(n):
        xs.append(r)
        if len(xs) > 2:
            rest = []
            for k in range(1, len(xs)):
                rest.append(xs[k])
            xs = rest
    return xs

print(reuse_after(10))

# --- expect ---
# 67
# 0 1 2
# [80, 81, 82]
# [] [20, 21]
# [8, 9]
