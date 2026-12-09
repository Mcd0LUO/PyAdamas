# 跨模块 __getattribute__：CPython 语义是拦截所有实例属性读（含已有字段）。
import defmod

p = defmod.make(7)
# 已有字段也被拦截 -> 42（不是 7）
print(p.base)
print(p.nope)
print(p.other + 3)

# --- expect ---
# 42
# 42
# 45
