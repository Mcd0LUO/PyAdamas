# 264_p3_dict_field_tag -- P3-1b step 2: dict value/field load derives a tag with one probe
#
# dict values and class fields have no parallel tag source (container/object layout unchanged, still 8B slots). Inside the gate,
# loading an unknown value emits one pa_any_load_tag (probe + kind); subsequent RC entries/
# dynamic operators use the tag to avoid probing -- fewer than "probe on every use" (design 3.3 load side).
# Coverage: DictGet/DictGetOr (including miss default)/DictPop, field load + old value after overwrite
# keeps tag, DictTryGet fusion (if k in d: v=d[k], miss branch), dict value via direct call
# parameter/return (chained with step 1), module-level dict accumulation loop.
# Note: nested list[unknown] print repr and "function object slot upgraded to int then stored
# as unknown" are independent pre-existing bugs (identical output before and after);
# out of scope here; the latter was fixed separately, the former recorded for handoff.
# Everything is checked against CPython before pinning expect; O0/O1/O2 outputs match.
class Box:
    def __init__(self, v: object):
        self.v: object = v
d: dict[str, object] = {"a": 1.5, "b": 2, "c": "s", "d": 3.5}
acc: object = 0
i: int = 0
keys: list[str] = ["a", "b", "c", "d"]
while i < 8:
    k: str = keys[i % 4]
    v: object = d[k]
    if k != "c":
        acc = acc + v
    i = i + 1
print(acc)
print(d["a"] + d["d"])
print(d.get("b", 0))
print(d.get("zz", 9.5))
print(d.pop("d"))
print(len(d))
b: Box = Box(2.5)
print(b.v + 1)
w: object = b.v
b.v = 10
print(w + 0.5)
print(b.v)
b.v = "t"
print(b.v + "!")
if "a" in d:
    fv: object = d["a"]
    print(fv * 2)
if "zz" in d:
    print(d["zz"])
else:
    print("miss")
tot: object = 0
j: int = 0
while j < 4:
    tot = tot + d.get("a", 0)
    j = j + 1
print(tot)
def getv(dd: dict[str, object], kk: str) -> object:
    return dd[kk]
print(getv(d, "a") + 1)
print(getv(d, "b") * 3)
sv: object = getv(d, "a")
print(sv)
# --- expect ---
# 14.0
# 5.0
# 2
# 9.5
# 3.5
# 3
# 3.5
# 3.0
# 10
# t!
# 3.0
# miss
# 6.0
# 2.5
# 6
# 1.5
