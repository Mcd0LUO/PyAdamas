# expect: unsupported: dataclass field y option 'compare' is not supported
from dataclasses import dataclass, field

@dataclass
class C:
    x: int
    y: int = field(compare=False)

a = C(1, 1)
b = C(1, 2)
print(a == b, a)
