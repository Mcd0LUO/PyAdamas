import re


def mark(m):
    return "[" + m.group(0) + "]"


p = re.compile(r".*?")
print(re.subn(r".*?", "X", "a"))
print(re.split(r".*?", "a"))
print(re.sub(r".*?", "X", "ab", count=2))
print(re.split(r".*?", "ab", maxsplit=2))
print(re.subn(r"|a", "-", "ba"))
print(re.split(r"(|a)", "ba"))
print(p.sub(mark, "a中"))
print(p.subn("X", "a中", count=3))
print(p.split("a中", maxsplit=4))
print(p.sub("X", ""), p.split(""))
print(re.subn(r"", ".", "a中b"))
print(re.split(r"", "a中b"))
print(re.findall(r".*?", "a中"))
for hit in p.finditer("a中"):
    print(hit.start(), hit.end())

# --- expect ---
# ('XXX', 3)
# ['', '', '', '']
# XXb
# ['', '', 'b']
# ('-b---', 4)
# ['', '', 'b', '', '', 'a', '', '', '']
# [][a][][中][]
# ('XXX中', 3)
# ['', '', '', '', '']
# X ['', '']
# ('.a.中.b.', 4)
# ['', 'a', '中', 'b', '']
# ['', 'a', '', '中', '']
# 0 0
# 0 1
# 1 1
# 1 2
# 2 2
