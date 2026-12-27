# set update methods and subset comparison : previously 'not supported' and an ordering error.
s = {1, 2, 3}
s.difference_update({2})
print(sorted(s))
t = {1, 2, 3, 4}
t.intersection_update({2, 4, 9})
print(sorted(t))
u = {1, 2}
u.symmetric_difference_update({2, 3})
print(sorted(u))

a = {1, 2}
b = {1, 2, 3}
print(a <= b, a < b, b >= a, b > a)
print(b <= a, b < a, a >= b, a > b)
print({1, 2} <= {1, 2}, {1, 2} < {1, 2})
print({1, 3} <= {1, 2})

# --- expect ---
# [1, 3]
# [2, 4]
# [1, 3]
# True True True True
# False False False False
# True False
# False
