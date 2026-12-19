# pyadamas: vdevirt
# 跨模块继承护栏（PYADAMAS_DEVIRT_VCALL 的「入口 + 无 import」判据）：base 模块内部
# 对 Shape.area 的 vcall 若被去虚拟化成直调 base.Shape.area，这里 Square 的
# 覆盖实现会被绕过（输出 5 而不是 25 —— 静默错值）。
import base
import derived

print(base.area_of(base.Shape(5)))
print(base.area_of(derived.Square(5)))


# --- expect ---
# 5
# 25
