# str 累加（B1，PYADAMAS_STR_IADD=1 时走原地追加）：语义必须与普通拼接逐字节一致。
# 覆盖：ASCII/非 ASCII、跨 SSO 边界（>7 字节）、空串、多槽、拼接结果再消费（len/索引/比较/字典键）。

def ascii_acc(n: int) -> str:
    s = "x"
    for i in range(n):
        s = s + "ab"
    return s

def unicode_acc(n: int) -> str:
    s = "中"
    for i in range(n):
        s = s + "文中"
    return s

def slot_acc(n: int) -> str:
    a = ""
    t = "z"
    for i in range(n):
        a = a + t
    return a

print(len(ascii_acc(0)), len(ascii_acc(1)), len(ascii_acc(9)))
print(ascii_acc(5))
print(len(unicode_acc(0)), len(unicode_acc(4)), unicode_acc(3))
print(len(slot_acc(7)), slot_acc(4))

big = ascii_acc(100)
print(len(big), big[:3], big[-3:], big == "x" + "ab" * 100)
d = {}
d[big] = 1
print(d.get("x" + "ab" * 100, 0))
mix = unicode_acc(2) + "!"
print(len(mix), mix[0], mix[-1], mix)

# --- expect ---
# 1 3 19
# xababababab
# 1 9 中文中文中文中
# 7 zzzz
# 201 xab bab True
# 1
# 6 中 ! 中文中文中!
