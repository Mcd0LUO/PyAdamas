# 跨模块 __getattr__：定义模块的类有 __getattr__，导入方读缺失属性。
# 期望 = CPython 语义（__getattr__ 返回 42；静态字段命中时它不参与）。
import defmod

p = defmod.make(7)
# 已有字段：正常查找优先，__getattr__ 不参与（两个实现一致）
print(p.base)
# 缺失属性：CPython 调 __getattr__ -> 42
print(p.nope)
# 缺失属性参与运算 / 多次读：每次读都走同一派发路径
print(p.nope + 5)
print(p.other * 2)

# --- expect ---
# 7
# 42
# 47
# 84
