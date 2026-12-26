# User-class __getitem__ / __setitem__ must dispatch via the dunder.
# Previously lowering fell through to IndexLoad/IndexStore and dereferenced the object as PyAdamasList,
# causing a runtime segfault (neither TypeError nor a normal result).
class Box:
    def __init__(self):
        self.d = {}

    def __getitem__(self, k):
        return self.d[k]

    def __setitem__(self, k, v):
        self.d[k] = v


b = Box()
b["a"] = 1
b["b"] = 2
print(b["a"], b["b"])


# Computed __getitem__ (lookup classes like _QByteMap)
class Doubler:
    def __getitem__(self, k):
        return k * 2


d = Doubler()
print(d[5])


# Inherited __setitem__ must work too
class Sub(Box):
    pass


s = Sub()
s["x"] = 9
print(s["x"])

# --- expect ---
# 1 2
# 10
# 9
