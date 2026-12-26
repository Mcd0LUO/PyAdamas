# kind-0 small tuple inline allocation pool reuse regression pin.
#
# codegen's gen_tuple_inline pops blocks directly from pa_list_inline_pool and hand-writes the RC header;
# on release, pa_rc_dec_slow's "untracked small tuple fast path" checks whether h->size equals
# sizeof(PyAdamasList)+PYADAMAS_LIST_INLINE_BYTES to decide pool return vs malloc/free.
# Both sizes must match (the inline side once wrote the old block size 176, so it never hit and every tuple did malloc+free).
# This case repeatedly creates/drops 2-tuples, 3-tuples and empty tuples, covering both field initialization after pool reuse
# (len/elem_kind/data do not retain the previous life) and upgrade/release paths; runs in the ASan suite.

N = 30000

def churn(n: int) -> int:
    total = 0
    pending = []
    for i in range(n):
        if i % 3 == 0:
            pending.append((i, i % 7 + 1))
        if len(pending) > 2:
            t = pending.pop(0)
            total += t[0] * 3 + t[1]
        if i % 5 == 0:
            q = (i + 1, i + 2, i + 3)
            total += q[0] - q[1] + q[2]
            e = ()
            total += len(e)
            q = (0, 0, 0)
            total += q[0] + q[1] + q[2]
    for t in pending:
        total += t[0] + t[1]
    return total

print(churn(N))
# --- expect ---
# 539872017
