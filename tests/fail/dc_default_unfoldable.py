# expect: non-literal default for field
# pyadamas: lang-gaps
# R14 dataclass v3：默认值放宽到编译期可折叠的常量表达式；依赖运行期的
# 形态仍然拒绝（2 ** 100 溢出 int64，折叠不出字面量）。
from dataclasses import dataclass


@dataclass
class F:
    x: int = 2 ** 100


print(F())

