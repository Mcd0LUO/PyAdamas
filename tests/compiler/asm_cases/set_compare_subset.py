# set comparison/subset predicates/truthiness (pa_set_eq / pa_set_cmp /
# issubset|issuperset|isdisjoint desugared to union+eq).
a = {1, 2}
b = {1, 2, 3}
print(a <= b, a < b, b >= a, b > a)
print(b <= a, b < a, a >= b, a > b)
print(a == b, a != b)
print(a.issubset(b), a.issuperset(b), a.isdisjoint(b))
e = set()
print(a.issuperset(e), a.isdisjoint(e), a.union(e) == a)
print(bool(a), bool(e), not a, not e)

# --- expect ---
# True True True True
# False False False False
# False True
# True False False
# True True True
# True False False True
