# expect: unsupported: dataclass field y option 'repr' is not supported
from dataclasses import dataclass, field

@dataclass
class C:
    x: int
    y: int = field(repr=False)

print(C(1, 2))
