def combine(a: int, /, **kw: int) -> int:
    return a + kw["a"]

print(combine(3, a=5))
print(combine(10, a=1, b=2) + combine(2, a=4))

# --- expect ---
# 8
# 17
