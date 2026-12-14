# R57 T-COV B04：re.Pattern / re.Match 原生类（compile/search/group/span/findall）。
from re import compile

p = compile("a(b+)")
print(p.pattern)
m = p.search("xabby")
if m is not None:
    print(m.group(), m.group(1), m.span())
    print(m.start(1), m.end(1))
    print(len(m.groups()), m.expand("Z"))
print(p.findall("ab abbb"))
print(p.split("xabbyabb"))
