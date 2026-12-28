import re


def nested(m):
    re.purge()
    print(re.subn(r".*?", "-", "x"))
    return m.group(0).upper()


def fail(m):
    re.purge()
    if m.group(0) == "b":
        raise ValueError("stop")
    return "-" * 300


pat = re.compile(r"(?P<outer>(?P<inner>[a-z]))")
hit = re.search(r"(?P<outer>(?P<inner>a))", "a")
print(pat.sub(nested, "a b"))
try:
    print(pat.sub(fail, "ab"))
except ValueError:
    print("raised")
re.purge()
if hit is not None:
    print(hit.lastindex, hit.lastgroup, hit.group(1))
print(pat.subn("x", "a b"))
print(len(re.sub("a", "abc", "a" * 300)))

# --- expect ---
# ('---', 3)
# ('---', 3)
# A B
# raised
# 1 outer a
# ('x x', 2)
# 900
