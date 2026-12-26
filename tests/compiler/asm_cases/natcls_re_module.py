# re module-level functions (search/match/fullmatch/findall/sub/subn/split/escape).
import re

m = re.search("b+", "abbbc")
if m is not None:
    print(m.group(0), m.start(), m.end())
print(re.findall("[0-9]+", "a1b22c"))
print(re.match("ab", "abc") is not None)
print(re.fullmatch("a+", "aaa") is not None)
print(re.sub("a", "X", "banana"))
print(re.subn("a", "X", "banana"))
print(re.split(",", "a,b,c"))
print(re.escape("a.b"))
print(re.findall("ALPHA", "alpha ALPHA", re.I))
