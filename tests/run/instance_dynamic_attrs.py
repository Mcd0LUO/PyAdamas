# Instance dynamic attributes: members not in static layout work via setattr, then getattr / direct read / hasattr.
# A lazily allocated dict[str, unknown] can be attached at the end of class instances.
class Counter:
    def __init__(self):
        self.n = 0


c = Counter()
setattr(c, "label", "L1")
setattr(c, "label", "L2")
print(c.label)
print(getattr(c, "label", "no"))
print(getattr(c, "missing", "no"))
print(hasattr(c, "label"), hasattr(c, "missing"))
key = "extra"
setattr(c, key, 7)
print(c.extra, hasattr(c, key))
b = Counter()
print(hasattr(b, "label"))

# --- expect ---
# L2
# L2
# no
# True False
# 7 True
# False
