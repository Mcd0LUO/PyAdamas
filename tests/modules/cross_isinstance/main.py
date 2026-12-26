# Cross-module isinstance: class id is FNV-1a 64 of the qualified name, computed
# identically by defining and importing modules, so imported classes use integer MRO checks.
from value import Value

x: Value = Value(2.0)
print(isinstance(x, Value))
print(x.get())

# --- expect ---
# True
# 2.0
