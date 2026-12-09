# 跨模块 P5 dynattr：实例 dict 优先、__getattr__ 兜底、方法调用点派发。
import defmod

p = defmod.make(7)
print(p.base)
# 定义模块自己的 dict 命中（dict 优先于 __getattr__）
print(p.fromdef)
# dict 未命中 → __getattr__
print(p.nope)
# 导入方 setattr（定义模块已开 dict 槽）后再读：dict 优先
setattr(p, "extra", 99)
print(p.extra)
print(p.nope)

c = defmod.make_call(1)
# 方法调用点：静态缺方法 → 取属性（__getattr__ 返回绑定方法）→ 调用
print(c.compute(41))
# --- expect ---
# 7
# 10
# 42
# 99
# 42
# 42
