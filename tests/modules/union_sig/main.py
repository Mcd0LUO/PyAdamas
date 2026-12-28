# Cross-module union params and class objects (P0-B): interface encoding keeps union members and ClassObj.
# Before: a.add(2.0) degraded to unknown backfill, then a.add(Value(...)) failed with
# "used with both float and non-float values"; class alias P = Value had no constructor either.
from value import Value

a: Value = Value(3.0)
print(a.add(2.0).get(), a.add(Value(1.0)).get())

P = Value
b: Value = P(7.0)
print(b.get())

c: Value = Value(9.0)
print(c.get())

# --- expect ---
# 5.0 4.0
# 7.0
# 9.0
