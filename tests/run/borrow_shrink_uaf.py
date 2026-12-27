# Borrow x B2 in-place suffix-shrink counterexample (liveness): the tuple freed by shrinking is still read after the loop,
# so the borrow must be rejected -- otherwise item holds no reference, shrinking drops its count to zero and frees it -> UAF.
# This case covers that rejection path in the ASan suite (borrow analysis must fail closed).
#
# pyadamas: borrow
N = 3000

def simulate(steps: int) -> int:
    pending = []
    for t in range(steps):
        pending.append((t, t * 2 + 1))
        item = pending[0]          # Borrow candidate
        head = 1
        m = len(pending)
        rest = []
        for k in range(head, m):
            rest.append(pending[k])
        pending = rest             # B2 in-place shrink frees the tuple item points at
    return item[0] + item[1] + len(pending)  # Read item after the shrink: the borrow must be rejected

print(simulate(N))
# --- expect ---
# 8998
