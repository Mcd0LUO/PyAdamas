def f(s: str, x: float) -> float:
    if s == "abc":
        return x + 2.0
    return x - 1.0

def g(s: str, x: float) -> float:
    if s == "":
        return x * 2.0
    return x + 0.5

def h(s: str, x: float) -> float:
    if s != "abcdefgh":
        return x + 10.0
    return x - 10.0

for s in ["abc", "zz", "", "abcdefgh", "a"]:
    print(f(s, 6.5), g(s, 6.5), h(s, 6.5))

# --- expect ---
# 8.5 7.0 16.5
# 5.5 7.0 16.5
# 5.5 13.0 16.5
# 5.5 7.0 -3.5
# 5.5 7.0 16.5
