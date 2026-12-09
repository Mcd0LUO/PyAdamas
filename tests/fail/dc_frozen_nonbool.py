# expect: decorator option 'frozen' must be a bool literal
# pyadamas: lang-gaps
# R14 dataclass v3：frozen 只接受 bool 字面量（1/非字面量给出明确诊断）。
from dataclasses import dataclass


@dataclass(frozen=1)
class F:
    x: int


print(F(1))

