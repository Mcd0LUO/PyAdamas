# expect: unsupported: dataclass field x default is not a literal constant
# pyadamas: lang-gaps
from dataclasses import dataclass, field

@dataclass
class F:
    x: list[int] = []

f = F(1)
print(f)
