# pyadamas: lang-gaps
# dataclass __post_init__ runs after field initialization; aliased field import works.
from dataclasses import dataclass, field as f


@dataclass
class Box:
    x: int
    y: int = f(default=3)

    def __post_init__(self):
        if self.x < 0:
            self.x = -self.x
        self.y = self.y + self.x
        print("post", self.x, self.y)


b = Box(-2)
print(b)
print(b.x, b.y)
c = Box(4, 5)
print(c)
print(c.x + c.y)

# --- expect ---
# post 2 5
# Box(x=2, y=5)
# 2 5
# post 4 9
# Box(x=4, y=9)
# 13
