# min/max(key=len): key table materialized by compiler, linear scan at runtime.
print(min(["bb", "a", "ccc"], key=len))
print(max(["bb", "a", "ccc"], key=len))
print(min([], key=len) if False else min(["zz", "y"], key=len))

# --- expect ---
# a
# ccc
# y
