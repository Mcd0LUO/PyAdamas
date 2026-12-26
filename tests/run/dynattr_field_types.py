# dynattr wrap-up: type conversion when static fields enter the unknown domain via dynamic paths
# (runtime attribute name in builtin getattr / attribute read on an unknown receiver).
#
# Old behavior: field table had only name -> offset, no type info. Raw double bits of a float field
# were treated as an int (2.5 printed as 4612811918334230528), and bool 0/1
# were plain ints. Now, when a module has dynamic attribute paths, field entries carry type bits in the high 8 bits:
#   float -> box to CPYFLOAT in the unknown domain on read; unbox to raw double on write;
#   int/bool -> machine int on read and write (bool 0/1 matches static read).
from typing import Any


class Sample:
    def __init__(self) -> None:
        self.ratio: float = 2.5
        self.flag: bool = True
        self.count: int = 7


s = Sample()
k_ratio = "ratio"
k_flag = "flag"
k_count = "count"
# float: old implementation printed the raw bit pattern
print(getattr(s, k_ratio))
print(getattr(s, k_ratio) * 2.0)
print(getattr(s, k_ratio) + 0.25)
# int / bool fields
print(getattr(s, k_count))
if getattr(s, k_flag):
    print("flag-true")
else:
    print("flag-false")
# Attribute read on unknown receiver goes through the same chain
x: Any = s
print(x.ratio)
print(x.count)
# Dynamic write to float field: static read must see the correct double
x.ratio = 4.25
print(s.ratio)
print(getattr(s, k_ratio))
# Dynamic write to bool: 0 -> false
x.flag = 0
if s.flag:
    print("still-true")
else:
    print("now-false")
# Dynamic write to int
x.count = 40
print(s.count)
# --- expect ---
# 2.5
# 5.0
# 2.75
# 7
# flag-true
# 2.5
# 7
# 4.25
# 4.25
# now-false
# 40
