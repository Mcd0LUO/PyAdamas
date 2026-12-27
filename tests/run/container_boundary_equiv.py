# Container boundary equivalence matrix: the same list/dict through direct parameters, methods, callbacks and bulk writes.
# Legal dynamic values are validated element/key-value by key against the target type before sharing; mismatches raise TypeError
# before writing and the original object stays unchanged.
# WARNING: deliberate difference from CPython: CPython does not check container element annotations and this case asserts
# PyAdamas' fail-closed boundary contract (TypeError), with no byte-for-byte CPython comparison.

def list_int_write(xs: list[int]) -> int:
    xs.append(9)
    return len(xs)

def list_str_write(xs: list[str]) -> int:
    xs.append("z")
    return len(xs)

def dict_int_write(d: dict[str, int]) -> int:
    d["x"] = 5
    return len(d)

def dict_str_write(d: dict[str, str]) -> int:
    d["x"] = "y"
    return len(d)

def dict_float_write(d: dict[str, float]) -> int:
    d["f"] = 1.5
    return len(d)

class Box:
    def list_int(self, xs: list[int]) -> int:
        return list_int_write(xs)

    def list_str(self, xs: list[str]) -> int:
        return list_str_write(xs)

    def dict_int(self, d: dict[str, int]) -> int:
        return dict_int_write(d)

    def dict_str(self, d: dict[str, str]) -> int:
        return dict_str_write(d)

    def nested_list(self, xs: list[list[int]]) -> int:
        xs[0].append(7)
        return len(xs)

    def nested_dict(self, d: dict[str, list[str]]) -> int:
        d["k"].append("m")
        return len(d)

def via(f, x):
    return f(x)

# Legal: list[int] / list[str] directly, via method, via callback
a: list[object] = [1, 2]
print("li-direct", list_int_write(a), a)
b: list[object] = [1, 2]
print("li-method", Box().list_int(b), b)
c: list[object] = [1, 2]
print("li-cb", via(list_int_write, c), c)
d: list[object] = ["a"]
print("ls-direct", list_str_write(d), d)
e: list[object] = ["a"]
print("ls-method", Box().list_str(e), e)
f: list[object] = ["a"]
print("ls-cb", via(list_str_write, f), f)

# Mismatch: wrong list element type; the original list is unchanged after failure
g: list[object] = [1, 2]
try:
    list_str_write(g)
    print("ls-direct-bad unexpected")
except TypeError:
    print("ls-direct-bad blocked")
print("ls-direct-state", g)
h: list[object] = [1, 2]
try:
    Box().list_str(h)
    print("ls-method-bad unexpected")
except TypeError:
    print("ls-method-bad blocked")
print("ls-method-state", h)
i: list[object] = [1, 2]
try:
    via(list_str_write, i)
    print("ls-cb-bad unexpected")
except TypeError:
    print("ls-cb-bad blocked")
print("ls-cb-state", i)
j: list[object] = [1, "x"]
try:
    via(list_int_write, j)
    print("li-cb-bad unexpected")
except TypeError:
    print("li-cb-bad blocked")
print("li-cb-state", j)

# Legal: dict[str, int] / dict[str, str] directly, via method, via callback
k: dict[str, object] = {"k": 1}
print("di-direct", dict_int_write(k), k)
l: dict[str, object] = {"k": 1}
print("di-method", Box().dict_int(l), l)
m: dict[str, object] = {"k": 1}
print("di-cb", via(dict_int_write, m), m)
n: dict[str, object] = {"k": "s"}
print("ds-direct", dict_str_write(n), n)
o: dict[str, object] = {"k": "s"}
print("ds-method", Box().dict_str(o), o)
p: dict[str, object] = {"k": "s"}
print("ds-cb", via(dict_str_write, p), p)

# Mismatch: wrong dict value type or float target cannot share a dynamic value directly; original dict unchanged
q: dict[str, object] = {"k": "s"}
try:
    dict_int_write(q)
    print("di-direct-bad unexpected")
except TypeError:
    print("di-direct-bad blocked")
print("di-direct-state", q)
r: dict[str, object] = {"k": "s"}
try:
    Box().dict_int(r)
    print("di-method-bad unexpected")
except TypeError:
    print("di-method-bad blocked")
print("di-method-state", r)
s: dict[str, object] = {"k": 1}
try:
    via(dict_float_write, s)
    print("df-cb-bad unexpected")
except TypeError:
    print("df-cb-bad blocked")
print("df-cb-state", s)

# Bulk writes: extend / slice / dict unpack mismatches are rejected before writing too
t: list[int] = [1]
u: list[object] = [2, "x"]
try:
    t.extend(u)
    print("extend-bad unexpected")
except TypeError:
    print("extend-bad blocked")
print("extend-state", t)
v: list[int] = [1, 2, 3]
w: list[object] = [9, "z"]
try:
    v[0:2] = w
    print("slice-bad unexpected")
except TypeError:
    print("slice-bad blocked")
print("slice-state", v)
v2: list[str] = ["a"]
w2: list[object] = [9]
try:
    v2.extend(w2)
    print("extend-str-bad unexpected")
except TypeError:
    print("extend-str-bad blocked")
print("extend-str-state", v2)
v3: list[str] = ["a", "b"]
w3: list[object] = [9]
try:
    v3[0:1] = w3
    print("slice-str-bad unexpected")
except TypeError:
    print("slice-str-bad blocked")
print("slice-str-state", v3)
x: dict[str, object] = {"a": 1, "b": "z"}
try:
    y: dict[str, int] = {**x}
    print("unpack-bad unexpected", y)
except TypeError:
    print("unpack-bad blocked")
print("unpack-state", x)

# --- nested container deep validation: list[list[...]] / dict[..., list[...]] / class elements ---
def nested_li_write(xs: list[list[int]]) -> int:
    xs[0].append(9)
    return len(xs)

def nested_li_append(xs: list[list[int]]) -> int:
    xs.append([9])
    return len(xs)

def nested_ls_write(xs: list[list[str]]) -> int:
    xs[0].append("z")
    return len(xs)

def nested_dli_write(d: dict[str, list[int]]) -> int:
    d["k"].append(9)
    return len(d)

def nested_dls_write(d: dict[str, list[str]]) -> int:
    d["k"].append("z")
    return len(d)

def nested_ld_write(xs: list[dict[str, int]]) -> int:
    xs[0]["x"] = 5
    return len(xs)

def nested_dd_write(d: dict[str, dict[str, int]]) -> int:
    d["k"]["x"] = 5
    return len(d)

class Item:
    def __init__(self, v: int) -> None:
        self.v = v

class Other:
    pass

def item_list_write(xs: list[Item]) -> int:
    xs.append(Item(9))
    return len(xs)

def item_nested_write(xs: list[list[Item]]) -> int:
    xs[0].append(Item(9))
    return len(xs)

n1: list[object] = [[1, 2]]
print("nli-direct", nested_li_write(n1), n1)
n2: list[object] = [[1, 2]]
print("nli-method", Box().nested_list(n2), n2)
n3: list[object] = [[1, 2]]
print("nli-cb", via(nested_li_write, n3), n3)
n4: list[object] = []
print("nli-empty", nested_li_append(n4), n4)
n5: list[object] = [[]]
print("nli-empty-inner", nested_li_write(n5), n5)
n6: list[object] = [["a"]]
print("nls-direct", nested_ls_write(n6), n6)
n7: dict[str, object] = {"k": [1, 2]}
print("ndli-direct", nested_dli_write(n7), n7)
n8: dict[str, object] = {"k": ["a"]}
print("ndls-direct", Box().nested_dict(n8), n8)
n9: list[object] = [{"a": 1}]
print("nld-direct", nested_ld_write(n9), n9)
n10: dict[str, object] = {"k": {"a": 1}}
print("ndd-direct", nested_dd_write(n10), n10)

b1: list[object] = [[1, "x"]]
try:
    nested_li_write(b1)
    print("nli-bad unexpected")
except TypeError:
    print("nli-bad blocked")
print("nli-bad-state", b1)
b2: list[object] = [[1]]
try:
    via(nested_ls_write, b2)
    print("nls-bad unexpected")
except TypeError:
    print("nls-bad blocked")
print("nls-bad-state", b2)
b3: dict[str, object] = {"k": [1, "x"]}
try:
    nested_dli_write(b3)
    print("ndli-bad unexpected")
except TypeError:
    print("ndli-bad blocked")
print("ndli-bad-state", b3)
b4: dict[str, object] = {"k": [1]}
try:
    Box().nested_dict(b4)
    print("ndls-bad unexpected")
except TypeError:
    print("ndls-bad blocked")
print("ndls-bad-state", b4)
b5: list[object] = [{"a": "s"}]
try:
    nested_ld_write(b5)
    print("nld-bad unexpected")
except TypeError:
    print("nld-bad blocked")
print("nld-bad-state", b5)
b6: dict[str, object] = {"k": {"a": "s"}}
try:
    nested_dd_write(b6)
    print("ndd-bad unexpected")
except TypeError:
    print("ndd-bad blocked")
print("ndd-bad-state", b6)

c1: list[object] = [Item(1)]
print("item-direct", item_list_write(c1), c1[0].v, c1[1].v)
c2: list[object] = [Other()]
try:
    item_list_write(c2)
    print("item-bad unexpected")
except TypeError:
    print("item-bad blocked")
print("item-bad-state", len(c2))
c3: list[object] = [[Item(2)]]
print("item-nested", item_nested_write(c3), c3[0][0].v, c3[0][1].v)
c4: list[object] = [[Other()]]
try:
    item_nested_write(c4)
    print("item-nested-bad unexpected")
except TypeError:
    print("item-nested-bad blocked")
print("item-nested-bad-state", len(c4), len(c4[0]))

d1: dict[str, object] = {"a": [1, 2]}
print("nested-unpack", {**d1})
d2: dict[str, object] = {"a": [1, "z"]}
try:
    d3: dict[str, list[int]] = {**d2}
    print("nested-unpack-bad unexpected")
except TypeError:
    print("nested-unpack-bad blocked")
print("nested-unpack-state", d2)
s1: list[object] = [[1, 2]]
s2: list[list[int]] = s1
print("nested-assign", s2)
s3: list[object] = [[1, "x"]]
try:
    s4: list[list[int]] = s3
    print("nested-assign-bad unexpected")
except TypeError:
    print("nested-assign-bad blocked")
print("nested-assign-state", s3)
e1: list[list[int]] = [[1]]
e2: list[object] = [[2, "x"]]
try:
    e1.extend(e2)
    print("nested-extend-bad unexpected")
except TypeError:
    print("nested-extend-bad blocked")
print("nested-extend-state", e1)
e3: list[object] = [[2], [3]]
e1.extend(e3)
print("nested-extend-ok", e1)

# Static float/bool/big tables guarded at parameter entry (compiler key-domain markers distinguish dynamic tables)
def static_float_dict(d: dict[str, float]) -> float:
    return d["x"]

def static_bool_dict(d: dict[str, bool]) -> bool:
    return d["x"]

def static_big_dict(d: dict[str, big]) -> int:
    return len(d)

def static_nested_float(d: dict[str, dict[str, float]]) -> float:
    return d["k"]["x"]

def take_if(d: dict[int, float]) -> float:
    return d[1]

sfd: dict[str, float] = {"x": 1.5}
print("static-fdict", static_float_dict(sfd))
sbd: dict[str, bool] = {"x": True}
print("static-bdict", static_bool_dict(sbd))
sbg: dict[str, big] = {"x": 10 ** 20}
print("static-bigdict", static_big_dict(sbg))
snf: dict[str, dict[str, float]] = {"k": {"x": 2.5}}
print("static-nfdict", static_nested_float(snf))
sif: dict[int, int] = {1: 5}
print("promote-fdict", take_if(sif))

# --- expect ---
# li-direct 3 [1, 2, 9]
# li-method 3 [1, 2, 9]
# li-cb 3 [1, 2, 9]
# ls-direct 2 ['a', 'z']
# ls-method 2 ['a', 'z']
# ls-cb 2 ['a', 'z']
# ls-direct-bad blocked
# ls-direct-state [1, 2]
# ls-method-bad blocked
# ls-method-state [1, 2]
# ls-cb-bad blocked
# ls-cb-state [1, 2]
# li-cb-bad blocked
# li-cb-state [1, 'x']
# di-direct 2 {'k': 1, 'x': 5}
# di-method 2 {'k': 1, 'x': 5}
# di-cb 2 {'k': 1, 'x': 5}
# ds-direct 2 {'k': 's', 'x': 'y'}
# ds-method 2 {'k': 's', 'x': 'y'}
# ds-cb 2 {'k': 's', 'x': 'y'}
# di-direct-bad blocked
# di-direct-state {'k': 's'}
# di-method-bad blocked
# di-method-state {'k': 's'}
# df-cb-bad blocked
# df-cb-state {'k': 1}
# extend-bad blocked
# extend-state [1]
# slice-bad blocked
# slice-state [1, 2, 3]
# extend-str-bad blocked
# extend-str-state ['a']
# slice-str-bad blocked
# slice-str-state ['a', 'b']
# unpack-bad blocked
# unpack-state {'a': 1, 'b': 'z'}
# nli-direct 1 [[1, 2, 9]]
# nli-method 1 [[1, 2, 7]]
# nli-cb 1 [[1, 2, 9]]
# nli-empty 1 [[9]]
# nli-empty-inner 1 [[9]]
# nls-direct 1 [['a', 'z']]
# ndli-direct 1 {'k': [1, 2, 9]}
# ndls-direct 1 {'k': ['a', 'm']}
# nld-direct 1 [{'a': 1, 'x': 5}]
# ndd-direct 1 {'k': {'a': 1, 'x': 5}}
# nli-bad blocked
# nli-bad-state [[1, 'x']]
# nls-bad blocked
# nls-bad-state [[1]]
# ndli-bad blocked
# ndli-bad-state {'k': [1, 'x']}
# ndls-bad blocked
# ndls-bad-state {'k': [1]}
# nld-bad blocked
# nld-bad-state [{'a': 's'}]
# ndd-bad blocked
# ndd-bad-state {'k': {'a': 's'}}
# item-direct 2 1 9
# item-bad blocked
# item-bad-state 1
# item-nested 1 2 9
# item-nested-bad blocked
# item-nested-bad-state 1 1
# nested-unpack {'a': [1, 2]}
# nested-unpack-bad blocked
# nested-unpack-state {'a': [1, 'z']}
# nested-assign [[1, 2]]
# nested-assign-bad blocked
# nested-assign-state [[1, 'x']]
# nested-extend-bad blocked
# nested-extend-state [[1]]
# nested-extend-ok [[1], [2], [3]]
# static-fdict 1.5
# static-bdict True
# static-bigdict 1
# static-nfdict 2.5
# promote-fdict 5.0
