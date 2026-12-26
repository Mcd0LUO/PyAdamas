# Cross-module P5 dynattr: instance dict first, __getattr__ fallback, method call dispatch.
import defmod

p = defmod.make(7)
print(p.base)
# Hit in the defining module's dict (dict takes precedence over __getattr__)
print(p.fromdef)
# Dict miss -> __getattr__
print(p.nope)
# Importer setattr (defining module opened dict slot) then read: dict first
setattr(p, "extra", 99)
print(p.extra)
print(p.nope)

c = defmod.make_call(1)
# Method call site: static miss -> get attr (__getattr__ returns bound method) -> call
print(c.compute(41))
# --- expect ---
# 7
# 10
# 42
# 99
# 42
# 42
