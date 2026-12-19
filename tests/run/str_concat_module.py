# 模块级 `s = s + t`：-O2 走 pa_str_iadd_slot（唯一持有者原地追加）。
# 输出必须与 CPython 逐字节一致；别名场景走慢路径（rc>1 时重新分配）。

s = ""
for i in range(2000):
    s = s + "x"
print(len(s), s[-1])

t = "a"
u = "b"
for i in range(3):
    t = t + u
print(t)

# 别名：x 与 y 指向同一个串，x 再拼接时 y 不能变。
x = "hi"
y = x
x = x + "!"
print(x)
print(y)

# 与 int 交替，确认没被误改。
n = 0
acc = ""
for i in range(5):
    n = n + i
    acc = acc + str(i)
print(n, acc)

# --- expect ---
# 2000 x
# abbb
# hi!
# hi
# 10 01234
