# pyadamas: vdevirt
# Cross-module inheritance guard (PYADAMAS_DEVIRT_VCALL requires entry + no imports):
# if base's Shape.area vcall devirtualized to base.Shape.area, Square's override
# would be bypassed (prints 5 instead of 25 -- silent wrong value).
import base
import derived

print(base.area_of(base.Shape(5)))
print(base.area_of(derived.Square(5)))


# --- expect ---
# 5
# 25
