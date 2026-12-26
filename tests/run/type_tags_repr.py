# 329_type_tags_repr -- P2: repr of unknown values dispatches by runtime type code
# pyadamas: type-tags
#
# Previously repr(unknown) could only rely on heap probing: None/bool printed as 0/1, tuple as a pointer,
# set as the internal dict, bytes as 'xy'. With type tags it dispatches by type code.
# Container elements have no per-element tag (documented boundary): nested values still follow probe rules (int/float/
# str/list/dict correct; nested bool/None/tuple/set/bytes out of scope here).
def show(x: object) -> None:
    print(repr(x))
show(None)
show(True)
show(False)
show(0)
show(-3)
show(2.5)
show("a'b")
show(b"a\x00b\t'\\")
show(b"xy")
show(())
show((1,))
show((1, 2))
show(set())
show({1, 2})
show({"a"})
show([1, "a", 2.5])
show({"k": [1, 2]})
show(("a", 1))
show({1: "x", 2: "y"})
# --- expect ---
# None
# True
# False
# 0
# -3
# 2.5
# "a'b"
# b"a\x00b\t'\\"
# b'xy'
# ()
# (1,)
# (1, 2)
# set()
# {1, 2}
# {'a'}
# [1, 'a', 2.5]
# {'k': [1, 2]}
# ('a', 1)
# {1: 'x', 2: 'y'}
