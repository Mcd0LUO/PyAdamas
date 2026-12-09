# expect: dataclasses.field() option 'kw_only' is not supported
# pyadamas: lang-gaps
from dataclasses import dataclass, field


@dataclass
class F:
    x: int = field(default=1, kw_only=True)


f = F()
print(f)