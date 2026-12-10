# pyadamas: loop-opt
# R33 双 IV 对消循环的检查型下标版本化（PYADAMAS_DUAL_IV_BCE，默认开）语义钉子。
#
# 形态：`while i < m: t = a[i]; a[i] = a[m]; a[m] = t; i += 1; m -= 1`
#       （i 初值 0 每轮 +1、m 从入口值 m0 每轮 -1，进入体块时 i<m）。
# 版本化守卫：m0 < len(a)（+ 存储基址 elem_kind==0）。必须同时覆盖：
#   1. 守卫通过（unchecked 克隆循环）：正常长度、m0 == len-1 的边界、
#      多轮迭代、同一函数被多次调用；
#   2. 守卫失败（回退原检查循环）：m0 >= len 时 IndexError 的类型/时机/
#      部分状态与 CPython 一致；kind!=0（list[float] 的 kind4）也走回退；
#   3. 零次迭代：m0 == 0 / m0 < 0；
#   4. 非规范形态（i 初值非 0、元素是堆类型 str）不被识别、语义不变。
#
# 每个函数外面套一层 `while r < 1:`：保证内层 swap 循环的头块被外层回边
# 再次可达（rotate 遍判定「没有循环外前驱」就不旋转），pass 的 2 块循环
# 形状才稳定成立；否则一般 while 会被旋转成 3 块形态、本 pass 不进入。


def flip(a: list[int]) -> list[int]:
    guard = 0
    while guard == 0:
        m = a[0]
        i = 0
        while i < m:
            t = a[i]
            a[i] = a[m]
            a[m] = t
            i += 1
            m -= 1
        guard = 1
    return a


def flip_order(a: list[int]) -> list[int]:
    # 两条 IV store 顺序反过来（m -= 1 在 i += 1 前）：候选访问仍在 store 前。
    guard = 0
    while guard == 0:
        m = a[0]
        i = 0
        while i < m:
            t = a[i]
            a[i] = a[m]
            a[m] = t
            m -= 1
            i += 1
        guard = 1
    return a


def flipf(a: list[float]) -> list[float]:
    # 元素 float（list[float] 的 elem_kind==4）→ kind 守卫失败，回退原检查循环。
    guard = 0
    while guard == 0:
        m = 3
        i = 0
        while i < m:
            t = a[i]
            a[i] = a[m]
            a[m] = t
            i += 1
            m -= 1
        guard = 1
    return a


def flip_nonzero_start(a: list[int]) -> list[int]:
    # i 初值 1 ≠ 0 → 本 pass 不识别（形状不符），走原循环。
    guard = 0
    while guard == 0:
        m = a[0]
        i = 1
        while i < m:
            t = a[i]
            a[i] = a[m]
            a[m] = t
            i += 1
            m -= 1
        guard = 1
    return a


def flip_str(a: list[str]) -> list[str]:
    # 元素是堆类型（str）→ unchecked 读的负载语义未证明，pass 不识别。
    guard = 0
    while guard == 0:
        m = 2
        i = 0
        while i < m:
            t = a[i]
            a[i] = a[m]
            a[m] = t
            i += 1
            m -= 1
        guard = 1
    return a


# 1) 守卫通过：正常迭代（外层跑两轮，第二轮 m0 用翻转后的 a[0]）
print(flip([1, 2, 3, 4, 5]))
print(flip([4, 8, 6, 2, 7, 1, 3, 5]))
print(flip([2, 9, 4]))
# 2) 同函数多次调用（每次新 list）
print(flip([1, 2]), flip([3, 4, 5, 6]), flip([5, 1, 2, 3, 4, 6]))
# 3) m0 == len-1 的边界（最大合法下标）
print(flip([4, 0, 1, 2, 3]))
# 4) 零次迭代：m0 == 0 / m0 负
print(flip([0, 7, 8]))
print(flip([-3, 7, 8]))
print(flip([-1]))
# 5) store 顺序相反
print(flip_order([3, 1, 2, 4, 5]))
# 6) 守卫失败：m0 >= len → 第一轮 a[m0] 越界，IndexError；部分状态不变
b = [7, 1, 2]
try:
    flip(b)
except IndexError:
    print('idxerr', b)
b = [4, 9, 8, 7]
try:
    flip(b)
except IndexError:
    print('idxerr4', b)
# 7) m0 == len 也是越界（守卫必须挡住）
b = [3, 1, 2]
try:
    flip(b)
except IndexError:
    print('idxerr_eq', b)
# 8) 空 list：m = a[0] 在循环前就 IndexError
b = []
try:
    flip(b)
except IndexError:
    print('idxerr_empty', b)
# 9) float 元素（kind4）：kind 守卫失败 → 回退，结果仍正确
print(flipf([0.5, 1.5, 2.5, 3.5]))
print(flipf([3.5, 0.5, 2.5, 1.5]))
# 10) 非规范形态：i 初值非 0 / str 元素，语义与 CPython 一致
print(flip_nonzero_start([3, 1, 2, 4]))
print(flip_str(['a', 'b', 'c']))

# --- expect ---
# [2, 1, 3, 4, 5]
# [7, 2, 6, 8, 4, 1, 3, 5]
# [4, 9, 2]
# [2, 1] [6, 5, 4, 3] [6, 4, 3, 2, 1, 5]
# [3, 2, 1, 0, 4]
# [0, 7, 8]
# [-3, 7, 8]
# [-1]
# [4, 2, 1, 3, 5]
# idxerr [7, 1, 2]
# idxerr4 [4, 9, 8, 7]
# idxerr_eq [3, 1, 2]
# idxerr_empty []
# [3.5, 2.5, 1.5, 0.5]
# [1.5, 2.5, 0.5, 3.5]
# [3, 4, 2, 1]
# ['c', 'b', 'a']
