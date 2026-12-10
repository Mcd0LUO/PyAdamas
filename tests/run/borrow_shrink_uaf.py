# borrow × B2 原地后缀收缩的反例（liveness）：收缩释放的元组在循环结束后仍被读，
# 借用必须被拒绝 —— 否则 item 不持引用，收缩把它的计数归零释放 → UAF。
# 本用例在 ASan 套件里覆盖该拒绝路径（借用分析必须 fail-closed）。
#
# pyadamas: borrow
N = 3000

def simulate(steps: int) -> int:
    pending = []
    for t in range(steps):
        pending.append((t, t * 2 + 1))
        item = pending[0]          # 借用候选
        head = 1
        m = len(pending)
        rest = []
        for k in range(head, m):
            rest.append(pending[k])
        pending = rest             # B2 原地收缩，释放 item 指向的元组
    return item[0] + item[1] + len(pending)  # 收缩之后读 item：借用必须被拒绝

print(simulate(N))
# --- expect ---
# 8998
