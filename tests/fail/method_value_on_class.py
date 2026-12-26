# expect: unsupported: attribute .get is not a field
# Taking an instance method value on a class object yields one diagnostic (local class
# name, class alias, cross-module mod.K.m all share it). Previously the local case
# reported at lowering, the alias said "method value ... requires a class instance",
# and cross-module failed at the call site: three messages for one error.
class C:
    def get(self) -> int:
        return 1


c = C()
g = C.get
print(g(c))
