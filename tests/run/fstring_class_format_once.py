# 418: f-strings format a class instance only once (0.360).
# Previously after __format__ the result went through FmtStr again: specifiers with precision/grouping/sign
# errored, and width-only specifiers padded twice.
from decimal import Decimal


class Money:
    cents: int

    def __init__(self, cents: int) -> None:
        self.cents = cents

    def __format__(self, spec: str) -> str:
        return "M" + spec + str(self.cents)

    def __str__(self) -> str:
        return "money"


m = Money(7)
print(f"{m}")
print(f"{m:.0f}")
print(f"{m:+.0f}")
print(f"{m:,}")
print(format(m, ".0f"))

d = Decimal("1.25")
print(f"{d:.1f}")
print(f"[{d:<10}]".replace(" ", "."))
print(f"[{d:^10}]".replace(" ", "."))
print(f"{d}")

n = 42
print(f"{n:>6}")
s = "ab"
print(f"{s:>5}")
obj: str = f"{n}-{s}"
print(obj)
# --- expect ---
# M7
# M.0f7
# M+.0f7
# M,7
# M.0f7
# 1.2
# [1.25......]
# [...1.25...]
# 1.25
#     42
#    ab
# 42-ab
