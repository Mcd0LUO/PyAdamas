# 跨模块 setattr：定义模块自己开 dict 后，导入方 setattr / 直写 / 动态读全通。
import setmod
from setmod import Store

s = setmod.make(1)
print(s.tag)
s.put("n", 5)
print(getattr(s, "n"))
setattr(s, "x", 7)
print(s.x)
s.y = 9
print(s.y)
print(hasattr(s, "n"), hasattr(s, "zzz"))
print(getattr(s, "zzz", -1))
d = vars(s)
print(len(d), d["tag"], d["n"], d["x"], d["y"])
# 多实例隔离：动态字典挂在实例上，不串
t: Store = Store(2)
print(t.tag, hasattr(t, "x"))
t.x = 10
print(t.x, s.x)
print(s.get("n", 0), s.get("none", 3))

# --- expect ---
# 1
# 5
# 7
# 9
# True False
# -1
# 4 1 5 7 9
# 2 False
# 10 7
# 5 3
