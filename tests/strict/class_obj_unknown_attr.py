# expect: unsupported: attribute on type[K]
# P2: unresolvable attribute on a class-object receiver is a compile error (used to yield 0).
# Cross-module form is mod.K.__members__; here a class name used as a value reproduces
# the same path in one file (Alias = K makes the receiver a ClassObj).
class K:
    X = 1


Alias = K
print(Alias.__members__)
