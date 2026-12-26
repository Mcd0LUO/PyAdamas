# Cross-module setattr: once the defining module opens the dict, importer setattr/direct write/dynamic read work.
import setmod
from setmod import Store

s = setmod.make(1)
print(s.tag)
s.put("n", 5)
print(getattr(s, "n"))
setattr(s, "x", 7)
print(s.x)
s.y = 9
print(s.y)
print(hasattr(s, "n"), hasattr(s, "zzz"))
print(getattr(s, "zzz", -1))
d = vars(s)
print(len(d), d["tag"], d["n"], d["x"], d["y"])
# Instance isolation: the dynamic dict lives on the instance, no leakage
t: Store = Store(2)
print(t.tag, hasattr(t, "x"))
t.x = 10
print(t.x, s.x)
print(s.get("n", 0), s.get("none", 3))

# --- expect ---
# 1
# 5
# 7
# 9
# True False
# -1
# 4 1 5 7 9
# 2 False
# 10 7
# 5 3
