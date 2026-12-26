# Cross-module __getattr__: defining class has __getattr__, importer reads missing attrs.
# Expect CPython semantics (__getattr__ returns 42; skipped when a static field hits).
import defmod

p = defmod.make(7)
# Existing field: normal lookup wins, __getattr__ not involved (both agree)
print(p.base)
# Missing attr: CPython calls __getattr__ -> 42
print(p.nope)
# Missing attr in expressions / repeated reads: every read uses the same dispatch path
print(p.nope + 5)
print(p.other * 2)

# --- expect ---
# 7
# 42
# 47
# 84
