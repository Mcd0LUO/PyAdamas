import re


def never(m):
    raise ValueError("must not call")
    return m.group(0)


p = re.compile("a")
print(re.sub("a", "X", "a", count=-1))
print(re.subn("a", "X", "a", count=-1))
print(re.split("a", "a", maxsplit=-1))
print(p.sub("X", "aa", count=-2), p.subn("X", "aa", -1))
print(p.sub(never, "abc", -1))
print(p.split("aa", maxsplit=-3))
print(p.subn("X", "aa", count=0), p.split("aa", maxsplit=0))
print(re.subn("a", "X", "aaa", count=1), re.split("a", "aaa", maxsplit=1))

# --- expect ---
# a
# ('a', 0)
# ['a']
# aa ('aa', 0)
# abc
# ['aa']
# ('XX', 2) ['', '', '']
# ('Xaa', 1) ['', 'aa']
