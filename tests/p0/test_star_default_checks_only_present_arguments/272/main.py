
def f(x: str, y: int = 7) -> int:
    return y
xs: list[str] = ["ok"]
print(f(*xs))
xs.append("bad")
try:
    print(f(*xs))
except TypeError:
    print("rejected")
def same(x: str, y: str = "default") -> str:
    return y
print(same(*xs))

# --- expect ---
# 7
# rejected
# bad
