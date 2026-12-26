# list/tuple elements are released forward in storage order (runtime/rt_list.c
# list_destroy iterates from i=0; tuple likewise), dict releases "key then value" per entry.
# CPython 3.13 destroys list/tuple in reverse (last element first); dict key/value
# order depends on the version (measured here and on CPython 3.13: key, value). Element destruction order
# is not a language promise; this test pins the current deterministic implementation.
class D:
    def __init__(self, tag: str) -> None:
        self.tag = tag

    def __del__(self) -> None:
        print("del", self.tag)


xs = [D("la"), D("lb"), D("lc")]
print("list-body")
xs = None

ts = (D("ta"), D("tb"))
print("tuple-body")
ts = None

d: dict[D, D] = {}
d[D("ka")] = D("va")
d[D("kb")] = D("vb")
print("dict-body")
d = None
print("end")

# --- expect ---
# list-body
# del la
# del lb
# del lc
# tuple-body
# del ta
# del tb
# dict-body
# del ka
# del va
# del kb
# del vb
# end
