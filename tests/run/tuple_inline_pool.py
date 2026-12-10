# kind-0 小元组 inline 分配池复用回归钉子。
#
# codegen 的 gen_tuple_inline 直接从 pa_list_inline_pool 弹块并手写 RC 头；
# 释放侧 pa_rc_dec_slow 的「untracked 小元组快路径」按 h->size 是否等于
# sizeof(PyAdamasList)+PYADAMAS_LIST_INLINE_BYTES 决定挂回池还是 malloc/free。
# 两侧 size 必须一致（曾因内联侧写旧块总长 176 而永不命中，元组每次 malloc+free）。
# 本用例反复创建/丢弃 2 元组、3 元组与空元组，既覆盖池复用后字段初始化
# （len/elem_kind/data 不残留上一世），也覆盖升级/释放路径；ASan 套件里跑。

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
