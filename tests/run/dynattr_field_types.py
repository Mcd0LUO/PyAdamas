# P6 ③（dynattr 收尾）：静态字段经动态路径（内建 getattr 的运行期属性名 /
# unknown 接收者属性读）进入 unknown 域时的类型转换。
#
# 旧行为：字段表只有 name → offset，没有类型信息。float 字段的裸 double
# 位模式被当成整数（2.5 会打印成 4612811918334230528），bool 字段的 0/1
# 也只是裸整数。现在定义模块出现动态属性路径时，字段条目高 8 位带上类型位：
#   float → 读时装箱成 unknown 域的 CPYFLOAT；写时解盒成裸 double；
#   int/bool → 读写都按机器整数（bool 的 0/1 与静态读同口径）。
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
# float：旧实现打印裸位模式
print(getattr(s, k_ratio))
print(getattr(s, k_ratio) * 2.0)
print(getattr(s, k_ratio) + 0.25)
# int / bool 字段
print(getattr(s, k_count))
if getattr(s, k_flag):
    print("flag-true")
else:
    print("flag-false")
# unknown 接收者的属性读走同一条链
x: Any = s
print(x.ratio)
print(x.count)
# 动态写 float 字段：静态读必须得到正确的 double
x.ratio = 4.25
print(s.ratio)
print(getattr(s, k_ratio))
# 动态写 bool：0 → 假
x.flag = 0
if s.flag:
    print("still-true")
else:
    print("now-false")
# 动态写 int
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
