# 容器边界等价矩阵：同一列表/字典经直接传参、方法、回调和批量写入。
# 合法动态值按目标类型逐元素/逐键值校验后共享；错配值在写入前抛 TypeError，
# 失败后原对象保持不变。
# ⚠️ 与 CPython 的差异（故意）：CPython 不检查容器元素注解，本用例按
# PyAdamas 的 fail-closed 边界口径断言 TypeError，不做 CPython 逐字节对拍。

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

def via(f, x):
    return f(x)

# 合法：list[int] / list[str] 直接、方法、回调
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

# 错配：list 元素类型不符，失败后原列表不变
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

# 合法：dict[str, int] / dict[str, str] 直接、方法、回调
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

# 错配：dict 值类型不符或浮点目标不能直接共享动态值，失败后原字典不变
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

# 批量写入：extend / 切片 / 字典解包错配也在写入前拒绝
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
