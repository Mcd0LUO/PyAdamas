# pyadamas: list-suffix
# B2：`rest = []; for k in range(head, n): rest.append(pending[k]); pending = rest`
# of the sole owner list shrinks in place (on by default at -O2 since; PYADAMAS_LIST_SUFFIX=0 disables).
# Covers: partial dequeue, full dequeue, empty range, continued appends after, nested/repeated rebuilds.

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

# Continue appending after rebuild; confirm capacity/length state is correct.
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
