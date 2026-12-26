import kattr

# Class attributes: read on the class object
print(kattr.C.LIMIT)
print(kattr.C.NAME)

# Read on an instance (walks MRO to the declaring copy)
c = kattr.C()
print(c.LIMIT, c.NAME, c.get_limit())

# Classes imported via from-import work too
from kattr import C
print(C.LIMIT)

# Inherited class attributes
print(kattr.Base.X, kattr.Sub.X)
print(kattr.Sub().X)

# After mutation in the defining module, the importer sees the same storage (shared)
c.bump()
print(kattr.C.LIMIT)

# Annotated attributes are not class attributes (A8-1 rule); this tests class attributes only
# --- expect ---
# 42
# hi
# 42 hi 42
# 42
# 7 7
# 7
# 43
