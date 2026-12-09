# 跨模块 __getattribute__：导入方读定义模块类的缺失属性。
# CPython：__getattribute__ 返回 0；pya：lower 动态读缺省 -> 0（同一数值）。
import defmod

p = defmod.make(7)
print(p.nope)
print(p.other + 3)

# --- expect ---
# 0
# 3
