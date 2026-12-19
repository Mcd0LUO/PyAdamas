# math.log(x, base) / math.isclose(abs_tol=)（0.952）。
#
# 原来这两个签名只有 1 / 2 个参数：`math.log(8, 2)` 报「takes 1 positional
# argument」，`isclose(..., abs_tol=)` 报 unknown keyword。
#
# 根因不在 pysig 的默认值（那是好的），而在**后端的 RtFn 参数编组表**：
# `cpp-final:src/backend/call_rt.cpp` 按 RtFn 手工分组决定走哪几个 xmm 寄存器，
# MathLog 原来在 `f1` 组（只传 1 个 double），第二个实参拿到的是上一次调用
# 残留的垃圾。把它移到 `f2` 组、并新增 `gen_rt_f4` 给 isclose 的 4 参形态。
#
# math.log 的第二参用 0 作「自然对数」哨兵（CPython 的默认值是 e，但
# log(x)/log(e) 有舍入误差），所以 `math.log(x)` 的输出逐位不变。
import math

print(math.log(8, 2))
print(math.log(1000, 10))
print(math.log(256, 2))

# 单参形态仍是自然对数（与修前逐位一致）
print(round(math.log(100), 6))

# isclose 的 rel_tol / abs_tol
print(math.isclose(1.0, 1.05, abs_tol=0.1))
print(math.isclose(1.0, 1.05))
print(math.isclose(1.0, 1.0 + 1e-12))
print(math.isclose(1.0, 1.05, rel_tol=0.1))

# --- expect ---
# 3.0
# 2.9999999999999996
# 8.0
# 4.60517
# True
# False
# True
# True
