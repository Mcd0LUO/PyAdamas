# isinstance on object/unknown values must check the runtime type tag (historical design notes section 4.4).
#
# Historical shape: `o: object = 1; print(isinstance(o, int))` was always False in the selfhost frontend
# (contract mode disabled type tags; production enables them on demand when isinstance appears).
# Coverage: object variables, dynamic param values, statically known float/list/bool, negated branches.
# Output matches CPython 3.14 byte for byte (bool is an int subclass, same as CPython).

def h(o: object) -> int:
    return 1 if isinstance(o, int) else 0


o: object = 1
print(isinstance(o, int))
print(h(1), h("x"), h(None), h(0))
print(isinstance(1.5, float), isinstance([1], list), isinstance(True, int))
print(isinstance(o, str), isinstance(o, object), isinstance(o, bool))

# --- expect ---
# True
# 1 0 0 1
# True True True
# False True False
