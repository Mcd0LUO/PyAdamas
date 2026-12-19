# pyadamas: loop-opt
# pyadamas: bce
# R2b 边界消除扩展（PYADAMAS_BCE）语义回归：任意正系数仿射下标 + list[float]
# kind4 守卫合并 + 非零 IV 初值（range(i+1, n) 形态）的循环版本化。
#
# 每个用例都同时覆盖「守卫通过（走 unchecked 克隆）」与「守卫失败（回退原
# 检查循环）」两侧：越界/负下标/变长修改必须仍按 CPython 语义抛 IndexError
# 或回绕，不能因为克隆循环算错。输出与 CPython 逐字节比对。


def nbody_like() -> int:
    # nbody 形状：list[float]（kind4）+ coeff=7；内层 j 循环 IV 初值 = i+1
    # （非零循环不变量），体内 24 个下标访问（18 读 + 6 写）。
    b = []
    for i in range(35):
        b.append(float(i))
    acc = 0.0
    for _ in range(3):
        for i in range(5):
            for j in range(i + 1, 5):
                dx = b[i * 7] - b[j * 7]
                dy = b[i * 7 + 1] - b[j * 7 + 1]
                dz = b[i * 7 + 2] - b[j * 7 + 2]
                d2 = dx * dx + dy * dy + dz * dz
                mag = 1.0 / (d2 + 1.0)
                b[i * 7 + 3] += dx * b[j * 7 + 6] * mag
                b[i * 7 + 4] += dy * b[j * 7 + 6] * mag
                b[i * 7 + 5] += dz * b[j * 7 + 6] * mag
                b[j * 7 + 3] -= dx * b[i * 7 + 6] * mag
                b[j * 7 + 4] -= dy * b[i * 7 + 6] * mag
                b[j * 7 + 5] -= dz * b[i * 7 + 6] * mag
                acc += dx + dy + dz
    # 形状 2：coeff=7，常量 bound=5、常量初值 0 的单层循环（9 个访问）。
    for i in range(5):
        b[i * 7 + 3] = b[i * 7 + 3] + 0.25
        b[i * 7 + 6] = b[i * 7 + 6] - 0.5
    total = 0
    for i in range(5):
        total += int(b[i * 7 + 3] * 4.0) + int(b[i * 7 + 6] * 2.0)
    return total + int(acc)


def affine_int() -> int:
    # list[int]（kind0）+ coeff=7 + 常量 bound：守卫应通过。
    a = []
    for i in range(40):
        a.append(i)
    s = 0
    for i in range(5):
        a[i * 7 + 3] = a[i * 7 + 3] + 1
        s += (a[i * 7] + a[i * 7 + 1] + a[i * 7 + 2] +
              a[i * 7 + 3] + a[i * 7 + 4] + a[i * 7 + 5])
    return s


def dyn_bound(n: int) -> int:
    # 运行期 bound + coeff=1：守卫证 (n-1) < len。
    a = []
    for i in range(n):
        a.append(i * 2)
    s = 0
    for i in range(n):
        s += a[i * 1] + a[i * 1 + 0]
    return s


def oob_upper() -> str:
    # 上界反例：coeff=7 的区间最大下标越过 len，守卫必须失败并回退检查循环。
    a = [10] * 20
    try:
        for i in range(6):
            a[i * 7 + 3] = i
    except IndexError:
        return "IndexError"
    return "no"


def oob_small_len() -> str:
    # 常量 bound=5 但 len 只有 3：守卫的「最大下标 < len」失败。
    a = [1, 2, 3]
    try:
        for i in range(5):
            a[i * 2] = i
    except IndexError:
        return "IndexError"
    return "no"


def neg_offset_wrap() -> int:
    # 负常量偏移（cst<0）：扩展路径保守拒绝，回退检查循环后按 CPython
    # 负下标回绕语义执行（-2 → len-2）。
    a = []
    for i in range(35):
        a.append(i)
    s = 0
    for i in range(5):
        s += a[i * 7 - 2]
    return s


def oob_dense() -> str:
    # 稠密循环（24 个访问）但 len 小于守卫上界：守卫失败回退检查循环，
    # 越界那一轮仍按 CPython 语义抛 IndexError。
    b = []
    for i in range(30):
        b.append(float(i))
    try:
        for i in range(5):
            for j in range(i + 1, 5):
                dx = b[i * 7] - b[j * 7]
                dy = b[i * 7 + 1] - b[j * 7 + 1]
                dz = b[i * 7 + 2] - b[j * 7 + 2]
                d2 = dx * dx + dy * dy + dz * dz
                mag = 1.0 / (d2 + 1.0)
                b[i * 7 + 3] += dx * b[j * 7 + 6] * mag
                b[i * 7 + 4] += dy * b[j * 7 + 6] * mag
                b[i * 7 + 5] += dz * b[j * 7 + 6] * mag
                b[j * 7 + 3] -= dx * b[i * 7 + 6] * mag
                b[j * 7 + 4] -= dy * b[i * 7 + 6] * mag
                b[j * 7 + 5] -= dz * b[i * 7 + 6] * mag
    except IndexError:
        return "IndexError"
    return "no"


def neg_oob() -> str:
    # 负下标越界（-100 < -len）：仍必须抛 IndexError。
    a = []
    for i in range(10):
        a.append(i)
    try:
        for i in range(3):
            a[i * 7 - 100] = 0
    except IndexError:
        return "IndexError"
    return "no"


def kind_mixed() -> int:
    # 同一循环里两个基址槽写入种类不同（kind0 int / kind4 float）：按槽
    # 分别守卫，两条内联存储快路径都要正确。
    a = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16]
    b = [0.5, 1.5, 2.5, 3.5, 4.5, 5.5, 6.5, 7.5,
         8.5, 9.5, 10.5, 11.5, 12.5, 13.5, 14.5, 15.5]
    total = 0
    for i in range(8):
        a[i * 2] = a[i * 2] + 1
        b[i * 2 + 1] = b[i * 2 + 1] + 0.5
        total += a[i * 2] + int(b[i * 2 + 1] * 2.0)
    return total


def grows(a: list, n: int) -> int:
    # 循环体内 append：len 不是循环不变量 ⇒ shape 分析拒绝版本化。
    for i in range(n):
        a.append(i)
        a[i] = a[i] + 1
    return len(a)


def push(a: list, v: int) -> None:
    a.append(v)


def grows_call(a: list, n: int) -> int:
    # 循环体内调用会改变形状的函数 ⇒ 不能版本化。
    for i in range(n):
        push(a, i)
        a[i] = a[i] + 1
    return len(a)


def len_change() -> int:
    a = []
    r = grows(a, 10)
    b = []
    r2 = grows_call(b, 7)
    return r + r2 + a[9] + b[6]


print(nbody_like())
print(affine_int())
print(dyn_bound(12))
print(dyn_bound(0))
print(oob_upper())
print(oob_small_len())
print(oob_dense())
print(neg_offset_wrap())
print(neg_oob())
print(kind_mixed())
print(len_change())

# --- expect ---
# -762
# 500
# 264
# 0
# IndexError
# IndexError
# IndexError
# 95
# IndexError
# 216
# 34
