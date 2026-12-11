def g(n: int) -> int:
    t = f"q={n}"
    u: str = f"r={n}"
    return len(t) + len(u)

def h(n: int) -> str:
    return f"h={n}"

def plain() -> str:
    return f"abc"

print(g(4))
print(h(5))
print(plain())
