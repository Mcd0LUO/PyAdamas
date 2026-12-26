
import layoutchild
import layoutbase
a = layoutchild.Child(10)
a.extra = 6
b = layoutbase.Root(20)
print(a.count, a.alpha, a.zeta, a.extra)
print(a.total(), a.factor(), a.plus(), a.plus(1))
print(b.total(1), b.factor())

# --- expect ---
# 10 2 4 6
# 19 9 13 7
# 27 5
