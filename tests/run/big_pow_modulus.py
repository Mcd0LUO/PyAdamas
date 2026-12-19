# 三参 pow 的结果类型（0.495）：任一参数为 big 时结果是 big。
# 曾经只看前两参，pow(2, 3, m_big) 被标成 int，降级返回的 big 指针被当成机器整数。
# expect 来自 CPython 3.14.4。
m: big = 7
print(pow(2, 3, m))
print(pow(2, 3, m) == 1)

n: big = -5
print(pow(2, 3, n), pow(-2, 3, m))
print(pow(0, 0, m), pow(0, 5, m), pow(5, 0, m))

one: big = 1
print(pow(123456789, 987654321, one))

bigmod: big = 1000000007
print(pow(2, 100, bigmod))

huge: big = 123456789012345678901234567890
print(pow(2, 10, huge))
print(pow(huge, 2, 97))

b: big = 1180591620717411303424
e: big = 3
mm: big = 1000000007
print(pow(b, e, mm))

r: big = pow(2, 10, m)
print(r, r * 2, r + 1)

z: big = 0
try:
    pow(2, 3, z)
except ValueError:
    print("ValueError")
# --- expect ---
# 1
# True
# -2 6
# 1 0 1
# 0
# 976371285
# 1024
# 85
# 431750151
# 2 4 3
# ValueError
