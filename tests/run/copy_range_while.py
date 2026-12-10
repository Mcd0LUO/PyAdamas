# while 形态切片拷贝惯用法（R32：while i < N: dst.append(src[i]); i += 1
# → pa_list_copy_range）的语义钉子。
#
# 与 for k in range(lo,hi): dst.append(src[k]) 形态共用同一运行时入口，
# 这里只钉 while 形态特有的部分：
#   1. 正常拷贝 int/str/float/tuple，跨内联容量（8/9/20）与 float kind4；
#   2. 循环变量终值：正常结束 i == N；i0 >= N 零迭代保持 i0；i0 < 0 时负索引
#      逐元素归一化（批量版慢路径与逐元素循环同口径）；
#   3. 越界 hi > len(src)：慢路径在同一个下标处抛 IndexError（类型/消息与 CPython
#      一致）；源与目标别名（dst is src）时边追加边读，迭代次数按 i<N 而非 len；
#   4. 非空 dst 追加、str 元素引用计数（批量 retain）、增量语句两种写法；
#   5. 先自增后 append 的形态**不能**被识别（值引用 i 时顺序有语义）：逐元素
#      fallback 必须与 CPython 一致；
#   6. try 内的循环不识别（异常时 i 的中间进度可观测，fail-closed）。

DATA = [10, 20, 30, 40, 50, 60, 70, 80, 90, 100]


def copy_basic(n: int) -> list[int]:
    out: list[int] = []
    i = 0
    while i < n:
        out.append(DATA[i])
        i += 1
    print("i=", i)
    return out


r = copy_basic(8)
print("basic8", len(r), r[7])
r = copy_basic(10)
print("basic10", len(r), r[0], r[9])
r = copy_basic(0)
print("basic0", len(r))
r = copy_basic(-3)
print("basicneg", len(r))

# 起点非 0 / 负起点：循环变量初值不是 0 时批量版的 lo 就是它
def copy_from(start: int, stop: int) -> list[int]:
    out: list[int] = []
    i = start
    while i < stop:
        out.append(DATA[i])
        i += 1
    print("from_i=", i)
    return out


r = copy_from(3, 7)
print("from3_7", len(r), r[0], r[3])
r = copy_from(-2, 2)
print("fromneg", len(r), r[0], r[3])
r = copy_from(8, 8)
print("fromempty", len(r))

# 非空 dst 追加
def append_to(dst: list[int], n: int) -> list[int]:
    i = 0
    while i < n:
        dst.append(DATA[i])
        i += 1
    print("append_i=", i)
    return dst


pre: list[int] = [1, 2, 3]
r = append_to(pre, 4)
print("nonempty", r)

# 元素类型：str（heap kind1，批量 retain）/ float（kind4）/ tuple
STRS = ["a", "b", "c", "d", "e", "f", "g", "h", "i", "j"]


def copy_str(n: int) -> list[str]:
    out: list[str] = []
    i = 0
    while i < n:
        out.append(STRS[i])
        i += 1
    return out


s = copy_str(9)
print("str", len(s), s[0], s[8])
FLOATS = [1.5, 2.5, 3.5, 4.5]


def copy_float(n: int) -> list[float]:
    out: list[float] = []
    i = 0
    while i < n:
        out.append(FLOATS[i])
        i += 1
    return out


print("float", copy_float(4))
TUPS = [(1, 2), (3, 4), (5, 6)]


def copy_tup(n: int) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    i = 0
    while i < n:
        out.append(TUPS[i])
        i += 1
    return out


t = copy_tup(3)
print("tuple", len(t), t[0], t[2])

# 越界：批量慢路径与逐元素在同一位置抛 IndexError
def copy_oob(src: list[int], hi: int) -> list[int]:
    out: list[int] = []
    i = 0
    while i < hi:
        out.append(src[i])
        i += 1
    return out


try:
    copy_oob([7, 8, 9], 5)
except IndexError:
    print("oob IndexError")

# 源与目标别名：迭代次数按 i < N（不是 len(src)），边追加边读
def copy_alias(n: int) -> list[int]:
    xs: list[int] = [1, 2, 3]
    i = 0
    while i < n:
        xs.append(xs[i])
        i += 1
    print("alias_i=", i)
    return xs


xs2 = copy_alias(5)
print("alias", xs2)

# 自增写法：i = i + 1 / i = 1 + i / i += 1 都识别
def copy_inc_forms(n: int) -> list[int]:
    a: list[int] = []
    i = 0
    while i < n:
        a.append(DATA[i])
        i = i + 1
    b: list[int] = []
    j = 0
    while j < n:
        b.append(DATA[j])
        j += 1
    c: list[int] = []
    k = 0
    while k < n:
        c.append(DATA[k])
        k = 1 + k
    return a + b + c


print("incforms", len(copy_inc_forms(4)))

# 先自增后 append：值引用 i，顺序决定语义，不能被惯用法吞掉
def incr_first(src: list[int], hi: int) -> list[int]:
    out: list[int] = []
    i = 0
    while i < hi:
        i += 1
        out.append(src[i])
    return out


print("incrfirst", incr_first([10, 11, 12, 13, 14], 3))

# try 内的循环 fail-closed（批量版异常时 i 的中间进度与原循环不同）
def in_try(src: list[int], hi: int) -> list[int]:
    out: list[int] = []
    i = 0
    try:
        while i < hi:
            out.append(src[i])
            i += 1
    except IndexError:
        print("in_try caught i=", i)
    return out


out = in_try([1, 2], 4)
print("in_try out=", out)

# --- expect ---
# i= 8
# basic8 8 80
# i= 10
# basic10 10 10 100
# i= 0
# basic0 0
# i= 0
# basicneg 0
# from_i= 7
# from3_7 4 40 70
# from_i= 2
# fromneg 4 90 20
# from_i= 8
# fromempty 0
# append_i= 4
# nonempty [1, 2, 3, 10, 20, 30, 40]
# str 9 a i
# float [1.5, 2.5, 3.5, 4.5]
# tuple 3 (1, 2) (5, 6)
# oob IndexError
# alias_i= 5
# alias [1, 2, 3, 1, 2, 3, 1, 2]
# incforms 12
# incrfirst [11, 12, 13]
# in_try caught i= 2
# in_try out= [1, 2]
