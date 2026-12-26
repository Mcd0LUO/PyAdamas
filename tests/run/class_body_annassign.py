# Class-body evaluation table: annotated class-body assignments are visible to later class-body statements
class C:
    x: int = 5
    y = x + 1
    z = x * 2

c = C()
print(c.x, c.y, c.z)

# Nested classes with the same name do not share frames (regression guard)
def outer() -> int:
    c: int = 3
    class K:
        c: str = "y"
    return c + len(K().c)

print(outer())

# --- expect ---
# 5 6 10
# 4
