# re.Pattern.findall: 0/1 group -> list[str], >=2 groups -> list[tuple[str, ...]].
import re

p = re.compile(r"(a)(b)")
print(p.findall("ab ab"))
q = re.compile(r"a(b+)")
print(q.findall("ab abbb"))
z = re.compile(r"[0-9]+")
print(z.findall("a1b22"))
n = re.compile(r"(?P<first>\d+)-(?P<second>[a-z]+)")
print(n.findall("12-ab 34-cd"))
nested = re.compile(r"((a)(b))")
print(nested.findall("ab"))
for a, b in p.findall("ab cd ab"):
    print(a, b)


def local_pair(s: str) -> None:
    r = re.compile(r"(\d+)-(\w+)")
    print(r.findall(s))
    for a, b in r.findall(s):
        print(a, b)


local_pair("1-x 2-y")

# --- expect ---
# [('a', 'b'), ('a', 'b')]
# ['b', 'bbb']
# ['1', '22']
# [('12', 'ab'), ('34', 'cd')]
# [('ab', 'a', 'b')]
# a b
# a b
# [('1', 'x'), ('2', 'y')]
# 1 x
# 2 y
