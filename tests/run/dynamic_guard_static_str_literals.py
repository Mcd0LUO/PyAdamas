# Container parameter entry guard: immortal string literals inside static list[str]/list[list[str]]
# must be recognized as heap strings even with the liveness heap index disabled; mismatched dynamic lists are still rejected at entry.
def f(xs: list[str]) -> int:
    return len(xs[0])


def h(xss: list[list[str]]) -> int:
    return len(xss[0][0]) + len(xss[1][0])


xs = ["alpha", "beta"]
print("flat", f(xs), f(["gamma"]))
xss = [["alpha"], ["beta"]]
print("nested", h(xss))
ys: list[object] = [123]
try:
    f(ys)
    print("bad unexpected")
except TypeError:
    print("bad blocked")

# --- expect ---
# flat 5 5
# nested 9
# bad blocked
