# expect: unsupported: subscript base type NoGet
# Class without __getitem__: used to emit IndexLoad, dereferencing the object as a list -> segfault.
class NoGet:
    pass

n = NoGet()
print(n[0])
