from lib import apply, lam

print(apply(lambda x, y: float(x) + float(y), 1.0, 2.0))


def addf(a: float, b: float) -> float:
    return a + b


print(apply(addf, 1.5, 2.5))
print(lam(1.5, 2.5))

# --- expect ---
# 3.0
# 4.0
# 4.0
