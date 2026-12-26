# BUG-3: heterogeneous class instances with no common base in a container printed raw pointers (element type
# degraded to unknown, runtime repr probe did not recognize instances). Fixed to call __repr__/__str__ by real class.
class A:
    def __repr__(self) -> str:
        return 'A()'

class B:
    def __repr__(self) -> str:
        return 'B()'

class StrOnly:
    def __str__(self) -> str:
        return 'StrOnly-str'

class Plain:
    pass

print([A(), A()])
print([A(), B()])
print((A(), B()))

d = {'x': A(), 'y': B()}
print(d)

nested = [[A(), B()], [B(), A()]]
print(nested)

# Plain print uses str semantics (__str__ first, then __repr__)
print(StrOnly())

# Mixed scalars in the same container dispatch per element
print([1, A()])
print([A(), 'x'])

# Class without __str__/__repr__: prints <X object> (same shape as class_default_str
# in class_vtable_polymorphism.py; CPython prints <X object at 0x...>, a documented default
# repr shape difference here). At least no longer a raw pointer.
print([A(), Plain()])

# --- expect ---
# [A(), A()]
# [A(), B()]
# (A(), B())
# {'x': A(), 'y': B()}
# [[A(), B()], [B(), A()]]
# StrOnly-str
# [1, A()]
# [A(), 'x']
# [A(), <Plain object>]
