# borrow × B2 原地后缀收缩：队列前进形态的借用槽回归钉子。
#
# `pending` 是本地新分配列表（borrow 根 FRESHLOCAL），`pending.append` 只增；
# `rest = []; for k in range(head, n): rest.append(pending[k]); pending = rest`
# 被 B2 改写成 pa_list_self_suffix（原地收缩，释放前缀元素）。每轮从 pending
# 读出的 item 只作 tuple[i] 只读访问 → 借用槽免每轮 inc/dec。安全性依赖
# shrink liveness：收缩之后、重新赋值之前不得再读 item。
#
# pyadamas: borrow
N = 3000

def simulate(steps: int) -> int:
    pending = []
    done = 0
    for t in range(steps):
        if t % 3 == 0:
            pending.append((t, t % 7 + 1))
        head = 0
        n = len(pending)
        while head < n:
            item = pending[head]
            if item[0] + item[1] <= t:
                done += 1
                head += 1
            else:
                break
        if head > 0:
            rest = []
            for k in range(head, n):
                rest.append(pending[k])
            pending = rest
    return done + len(pending)

total = 0
for r in range(N):
    total += simulate(120)
print(total)
# --- expect ---
# 120000
