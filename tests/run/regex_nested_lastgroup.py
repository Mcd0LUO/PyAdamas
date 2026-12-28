import re


def check(pattern: str, text: str) -> None:
    m = re.fullmatch(pattern, text)
    if m is not None:
        print(m.lastindex, m.lastgroup)


check(r"(?P<outer>(?P<inner>a))", "a")
check(r"(?P<first>a)(?P<later>b)?", "a")
check(r"(?P<ok>a)(?:(?P<lost>b)c|b)", "ab")
check(r"(?P<ok>a)(?:(?=(?P<lost>b))c|b)", "ab")
check(r"(?P<ok>a)(?:(?>(?P<lost>b))c|b)", "ab")
check(r"(?P<ok>a)(?=(?P<look>b))b", "ab")
check(r"(?P<ok>a)(?<=(?P<behind>a))b", "ab")
check(r"(?:(?P<left>a)|(?P<right>b))+", "ba")
p = re.compile(r"(?P<top>(?P<nested>a))|(?P<other>b)")
for m in p.finditer("aba"):
    print(m.lastindex, m.lastgroup, m.group(0))

check(r"a", "a")
check(r"(a)", "a")
check(r"(?P<optional>a)?b", "b")
empty = re.match(r"(a)?b", "b")
if empty is not None:
    print(empty.lastindex is None, empty.lastgroup is None)

wide = re.fullmatch(r"(?P<first>a)" + "(b)" * 35 + r"(?P<end>c)", "a" + "b" * 35 + "c")
if wide is not None:
    print(wide.lastindex, wide.lastgroup, wide.group(36))

# --- expect ---
# 1 outer
# 1 first
# 1 ok
# 1 ok
# 1 ok
# 2 look
# 2 behind
# 1 left
# 1 top a
# 3 other b
# 1 top a
# None None
# 1 None
# None None
# True True
# 37 end b
