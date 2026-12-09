# str_const_cmp —— R15：字符串与字面量比较 / str(int) 内联快路径的语义钉子
#
# 覆盖三处默认开启的代码生成改动（通用路径，非基准特判）：
#   1) PYADAMAS_CMP_STRCONST：`x ==/!= "字面量"`（<=8 字节）展开成「长度 +
#      逐字节立即数」比较，顺序比较（< <= > >=）不得走相等特化；
#   2) PYADAMAS_STR_INT_INLINE：str(int) 的 0..9 直接取 pa_char_tab 驻留串，
#      与运行时 pa_str_from_i64 返回同一对象（含负数/多位数回退）；
#   3) PYADAMAS_IDX_STR_MIN / PYADAMAS_INLINE_NONNEG：str 下标守卫与内联非负
#      标记只改指令选择，不改结果。
# 字符串都经参数/拼接/切片走运行期路径，避免常量折叠把比较整体吃掉。
# 输出与 CPython 3.14 逐字节一致。


def keep(s: str) -> str:
    return s


def eq_mix(x: str) -> int:
    n = 0
    if x == "":
        n = n + 1
    if x != "a":
        n = n + 2
    if x == "ab":
        n = n + 4
    if x == "abcdefgh":
        n = n + 8
    if x == "中":
        n = n + 16
    if x == "a中b":
        n = n + 32
    if x != "":
        n = n + 64
    return n


def ord_mix(x: str) -> int:
    # 顺序比较：内容序不是指针序，必须走 pa_str_cmp 语义。
    n = 0
    if x < "b":
        n = n + 1
    if x <= "b":
        n = n + 2
    if x > "0":
        n = n + 4
    if x >= "0":
        n = n + 8
    if x < "":
        n = n + 16
    if x >= "中":
        n = n + 32
    return n


def digits(n: int) -> str:
    out = []
    i = 0
    while i < n:
        out.append(str(i))
        i = i + 1
    return ",".join(out)


total = 0
cases = ["", "a", "ab", "abc", "abcdefgh", "中", "a中b", "b", "0", "zz", "-1", "abcdefghi"]
for s in cases:
    x = keep(s)
    total = total + eq_mix(x) + ord_mix(x)
    print(eq_mix(x), ord_mix(x), len(x))
print("total", total)
print("digits", digits(13))
print("ints", str(0), str(7), str(10), str(-7), str(12345))
k = 0
while k < 12:
    v = k * 3 - 4
    print(v, str(v), str(v)[0])
    k = k + 1
# 动态拼接/切片结果与字面量比较（非驻留对象）
parts = []
parts.append("a")
parts.append("b")
j = "".join(parts)
print(j == "ab", j != "ab", j == "a", j < "abc", j >= "ab")
print("abcdefg" + "h" == "abcdefgh", ("ab" + "cd") != "abcd")
print("x" * 3 == "xxx", "x" * 3 != "xx")
# --- expect ---
# 3 3 0
# 64 15 1
# 70 15 2
# 66 15 3
# 74 15 8
# 82 44 1
# 98 15 3
# 66 14 1
# 66 11 1
# 66 12 2
# 66 3 2
# 66 15 9
# total 964
# digits 0,1,2,3,4,5,6,7,8,9,10,11,12
# ints 0 7 10 -7 12345
# -4 -4 -
# -1 -1 -
# 2 2 2
# 5 5 5
# 8 8 8
# 11 11 1
# 14 14 1
# 17 17 1
# 20 20 2
# 23 23 2
# 26 26 2
# 29 29 2
# True False False True True
# True False
# True True
