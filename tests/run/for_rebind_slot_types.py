# for_rebind_slot_types.py -- the same loop target is bound repeatedly by for loops over different element types
#
# Historical bug: the symbol table has only one slot type per name, so the second for joined to
# tuple[float, ...]; the store converted the int tuple element-wise to float by slot type, but reads
# interpreted it by the originally recorded element type, printing a double bit pattern
# (4607182418800017408). After the fix: the loop body is checked against the current element type, and the slot
# degrades to unknown on binding type conflict instead of converting element-wise.

a = [(1, 2, 3), (4, 5, 6)]
for t in a:
    print(t[0], t[1], t[2])

d = [(1.5, 4), (2.5, 5)]
for t in d:
    print(t[0], t[1])

for t in [(7, 8, 9)]:
    print(t[0])
for t in [("x", 4)]:
    print(t[0], t[1])

# Unannotated variables must not change int->float representation. Here the first round is int and the second is
# float, so the variable is explicitly annotated as float (annotated for targets convert by element type).
p: float = 0.0
q: int = 0
for p, q in [(1, 2), (3, 4)]:
    print(p, q)
for p, q in [(1.5, 2), (2.5, 4)]:
    print(p, q)

for v in [[1, 2], [3, 4]]:
    print(v[0])
for v in [[1.5, 2], [2.5, 4]]:
    print(v[0])

# Same as above: for target is int then float, explicitly annotated as float.
x: float = 0.0
for x in [1, 2]:
    print(x)
for x in [1.5, 2.5]:
    print(x)

for u in [1, 2]:
    pass
print(u)
for u in ["p", "q"]:
    pass
print(u)

# --- expect ---
# 1 2 3
# 4 5 6
# 1.5 4
# 2.5 5
# 7
# x 4
# 1.0 2
# 3.0 4
# 1.5 2
# 2.5 4
# 1
# 3
# 1.5
# 2.5
# 1.0
# 2.0
# 1.5
# 2.5
# 2
# q
