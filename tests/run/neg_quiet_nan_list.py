# 负 quiet NaN（-float("nan") / 0.0 / 0.0 -> 0xFFF8000000000000，与 PA_NANBOX_PTR_TAG 高 16 位重合）
# 在默认非 nanbox 模式下经 list / unknown 传递不得被误判为堆指针（compiler-issues #23）。
import math
import struct


def inspect_dyn(xs) -> None:
    v = xs[0]
    print(len(xs), math.isnan(v), v == v)


def inspect_f64(xs: list[float]) -> None:
    print(len(xs), math.isnan(xs[0]), str(xs[0]))


n = -float("nan")
p = float("nan")
inspect_f64([n, 1.0])
inspect_dyn([n])
raw = [-float("nan")]
print(math.isnan(raw[0]), raw[0] == raw[0])
print(struct.pack("<d", n).hex(), struct.pack("<d", p).hex())

# --- expect ---
# 2 True nan
# 1 True False
# True False
# 000000000000f8ff 000000000000f87f
