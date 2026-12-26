# Cross-module __getattribute__: CPython intercepts all instance attribute reads (including fields).
import defmod

p = defmod.make(7)
# Existing field is intercepted too -> 42 (not 7)
print(p.base)
print(p.nope)
print(p.other + 3)

# --- expect ---
# 42
# 42
# 45
