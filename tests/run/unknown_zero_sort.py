# unknown 域排序里的整数 0：宽松 vs 严格两档口径。
#
# 背景（docs/unknown-convergence.md §10.8）：unknown 域里整数 0 与 None 是**同一个机器字**
# （docs/compatibility.md 的「None 与 0 同一个表示」），运行期无法区分。于是排序的族判定
# 需要一个编译期开关：
#   - kind 3（宽松）：静态元素类型真推不出（含跨模块签名退化）→ 0 记数值族，
#     否则 `list[int]` 退化成 `list[unknown]` 后含 0 就永远排不了；
#   - kind 6（严格）：静态元素类型是 Optional[...]/None（存在真实的 None 可能）
#     → 0 记 OTHER，与 CPython 的「None 与 int 不可比」一致。
#
# 对拍：python3 tests/run/unknown_zero_sort.py 逐字节一致。


def sort_any(xs: list) -> list:      # 裸 list -> 元素是洞，退化后走 kind 3
    return sorted(xs)


print(sort_any([0, 3, 1, 2]))


import heapq


# 跨模块：heapq.nlargest 的形参是裸 list，洞在 stdlib 侧冻结，走 kind 3。
b: list[int] = []
for i in range(6):
    b.append(i)
print(heapq.nlargest(3, b))
print(heapq.nsmallest(2, b))


# typed 路径一直是对的，这里钉住不许退步。
d: list[int] = [0, 3, 1, 2]
print(sorted(d))
d.sort()
print(d)


def neg(x: int) -> int:
    return 0 - x


print(sorted(d, key=neg))

# --- expect ---
# [0, 1, 2, 3]
# [5, 4, 3]
# [0, 1]
# [0, 1, 2, 3]
# [0, 1, 2, 3]
# [3, 2, 1, 0]
