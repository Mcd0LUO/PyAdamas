# re.Match | None truthiness (if m / if not m / while m) -- stage0
# truth_bool Optional branch -> pa_truth_unknown, print(Match|None) goes through any.
import re

def f(s: str) -> None:
    m: re.Match | None = re.fullmatch("a+", s)
    if m:
        print("hit", m.start(), m.end())
    else:
        print("miss")
    if not m:
        print(0)
    else:
        print(1)

f("aaa")
f("bbb")

# --- expect ---
# hit 0 3
# 1
# miss
# 0
