# borrow x B2 in-place suffix shrink: regression anchor for the borrow slot in a queue-advance pattern.
#
# `pending` is a freshly allocated local list (borrow root FRESLOCAL); `pending.append` only grows;
# `rest = []; for k in range(head, n): rest.append(pending[k]); pending = rest`
# is rewritten by B2 into pa_list_self_suffix (in-place shrink, releasing prefix elements). Each round
# reads item from pending only for read-only tuple[i] access -> borrow slot avoids per-round inc/dec. Safety relies on
# shrink liveness: after shrinking and before reassignment, item must not be read again.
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
