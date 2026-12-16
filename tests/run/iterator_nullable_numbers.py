it = iter([0, 1])
a = next(it, None)
b = next(it, None)
c = next(it, None)
print(a is None, b is None, c is None)
print(a,b,c)


print(bool(a),bool(b),bool(c))


print(a + 2, a == 0, int(a), a is not None)


xs = [a,b,c]
for x in xs:
    print(x is None, x)


d = {"a":next(iter([0]),None)}
print(d["a"] is None, d["a"])

# --- expect ---
# False False True
# 0 1 None
# False True False
# 2 True 0 True
# False 0
# False 1
# True None
# False 0
