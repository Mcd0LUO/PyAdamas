# pyadamas: type-tags
# repr of unknown/object values dispatches on runtime type code.
#
# Historical shape: under contract rules (TYPE_TAGS=0) repr(unknown) relied on heap probes: None/bool
# printed 0/1, tuple as list, set as internal dict, bytes as 'xy'. Production enables
# tags on demand; this case explicitly declares type-tags to pin tag rules. Output matches CPython 3.14
# byte for byte.

def show(x: object) -> None:
    print(repr(x))


show(None)
show(True)
show(False)
show(0)
show(2.5)
show((1, 2))
show(())
show({1, 2})
show(b"xy")
show([1, "a", 2.5])
show({"k": [1, 2]})

# --- expect ---
# None
# True
# False
# 0
# 2.5
# (1, 2)
# ()
# {1, 2}
# b'xy'
# [1, 'a', 2.5]
# {'k': [1, 2]}
