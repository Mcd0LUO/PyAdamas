# expect: unsupported: from-import dataclasses member dataclass
# pyadamas: lang-gaps
from dataclasses import dataclass, field

@dataclass(kw_only=True)
class F:
    x: int

f = F(1)
print(f)
