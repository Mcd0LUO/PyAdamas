# dict[str, 标量] 快路径语义钉子（R4b 起默认开；PYADAMAS_INLINE_STRDICT=0 回退）。
# 默认走 pa_dict_*_str 专用入口（=0 时走 pa_dict_* 原入口）：DictGet/DictSet/
# DictContains/DictTryGet/GetOr/GetOpt 换成 pa_dict_*_str 专用入口，
# 本用例保证两边输出逐字节一致，覆盖：增删改查、等值不同对象、SSO/8 字节/
# 长键、扩容与 reindex、墓碑复用、遍历顺序、keys/values/items/update、
# 非 str 键域回落（int/float/bool/unknown）、dict[str,str] 值域、set[str]、
# defaultdict 与缺键异常路径。
import collections

# ── 1) 基本读写 / 存在性 / 删除 ────────────────────────────────
d: dict[str, int] = {}
d["alpha"] = 1
d["beta"] = 2
d["alpha"] = d["alpha"] + 10
print(len(d), d["alpha"], d["beta"])
print("alpha" in d, "gamma" in d, "gamma" not in d)
d["gamma"] = 3
print(len(d), d["gamma"])
del d["beta"]
print(len(d), "beta" in d)

# ── 2) 动态构造的等值键（不同对象、同内容）必须命中 ─────────────
i = 0
while i < 5:
    k = "a" + str(i)
    d[k] = i
    k2 = "a" + str(i)
    if k2 in d:
        print("hit", k2, d[k2])
    i = i + 1

# ── 3) 长度边界：0 / 7(SSO) / 8 / 9 / 16；字面量与运行时构造都要覆盖 ──
keys: list[str] = ["", "0123456", "01234567", "012345678", "0123456789abcdef"]
for k in keys:
    d[k] = len(k)
for k in keys:
    print(k == "", d[k], k in d)

# ── 4) 扩容：200 个键触发多次 reindex，插完逐个查 ──────────────
i = 0
big: dict[str, int] = {}
while i < 200:
    big["k" + str(i)] = i * 3
    i = i + 1
print(len(big))
ok = 0
i = 0
while i < 200:
    if big["k" + str(i)] == i * 3:
        ok = ok + 1
    i = i + 1
print(ok)
print(big.get("k0", -7), big.get("k199", -7), big.get("nope", -1))

# ── 5) 删除 + 重插（墓碑 / 空闲链）与插入顺序 ──────────────────
s: dict[str, int] = {}
s["one"] = 1
s["two"] = 2
s["three"] = 3
del s["two"]
s["two"] = 22
s["four"] = 4
total = 0
order = ""
for k in s:
    total = total + s[k]
    order = order + k + ","
print(len(s), total, order)
print(s.pop("four"), "four" in s, s.pop("missing", 9))

# ── 6) keys / values / items / update ─────────────────────────
u: dict[str, int] = {"x": 1, "y": 2}
u.update({"z": 3, "x": 11})
print(len(u), u["x"], u["z"])
print(len(u.keys()), len(u.values()), len(u.items()))
sumv = 0
for k, v in u.items():
    sumv = sumv + v
print(sumv)

# ── 7) 非 str 键域必须回落且行为不变（int / float / unknown）───
ii: dict[int, str] = {1: "a", 2: "b"}
ii[3] = "c"
ii[1] = "A"
print(len(ii), ii[1], ii[3], 2 in ii, 9 in ii)
ff: dict[float, int] = {}
ff[1.5] = 1
ff[0.0] = 2
ff[-0.0] = 3
print(len(ff), ff[1.5], ff[0.0])
uk = {}
uk[1] = "one"
uk["1"] = "str-one"
uk[2] = "two"
print(len(uk), uk[1], uk["1"], 2 in uk)

# ── 8) dict[str, str] 值域：命中只写值，删除照旧释放 ────────────
sv: dict[str, str] = {}
j = 0
while j < 20:
    sv["key" + str(j)] = "val" + str(j)
    j = j + 1
print(len(sv), sv["key0"], sv["key19"])
del sv["key10"]
print(len(sv), "key10" in sv, sv.get("key10", "gone"))

# ── 9) set[str]（同一结构，val_own==0，命中路径同样生效）──────
st: set[str] = set()
st.add("red")
st.add("green")
st.add("red")
print(len(st), "red" in st, "blue" in st)
st.discard("green")
print(len(st), "green" in st)

# ── 10) defaultdict 工厂（命中→快路径；缺键→回退并插入）────────
dd = collections.defaultdict(int)
dd["a"] = dd["a"] + 1
dd["a"] = dd["a"] + 1
dd["b"] = dd["b"] + 5
print(len(dd), dd["a"], dd["b"])

# ── 11) 缺键异常路径（快路径未命中必须回落到 KeyError）─────────
miss = 0
try:
    x = d["no-such-key"]
    miss = x
except KeyError:
    miss = -1
print(miss)

# ── 12) 嵌套字典（值域是堆 → set 回落通用入口）─────────────────
nested: dict[str, dict[str, int]] = {}
nested["a"] = {"k": 1}
nested["b"] = {"k": 2}
nested["a"]["k"] = nested["a"]["k"] + 40
print(len(nested), nested["a"]["k"], nested["b"]["k"])


# ── 13) dict[int, int]（rec_memo 形状）：R4b 形状收窄后应保持通用入口；
#        命中 / 未命中 / 递归传参都要与 CPython 一致 ──────────────────
def fib_memo(n: int, memo: dict[int, int]) -> int:
    if n < 2:
        return n
    if n in memo:
        return memo[n]
    v = fib_memo(n - 1, memo) + fib_memo(n - 2, memo)
    memo[n] = v
    return v

fib_total = 0
for r in range(3):
    fm = {}
    fib_total = fib_total + fib_memo(20, fm)
    print(len(fm), fm[2], fm[20])
print(fib_total)

im: dict[int, int] = {}
for i in range(10):
    im[i] = i * i
print(len(im), im[0], im[9], 5 in im, 50 in im)
im[5] = im[5] + 1
print(im[5], im.get(50, -1))

# ── 14) 未注解 `{}`（205 形态）：静态类型不是 str+标量时应保持通用入口，
#        行为不变；迭代顺序 = 插入顺序 ─────────────────────────────
for r in range(3):
    memo = {}
    for i in range(5):
        memo[i] = i * i + r
    acc14 = 0
    for k in memo:
        acc14 += memo[k]
    print(acc14)

# ── 15) str 键 + 堆值域：set 进不了快路径（val_own!=0），必须回落且语义不变 ──
hv: dict[str, list[str]] = {}
hv["a"] = ["x", "y"]
hv["b"] = ["z"]
hv["a"].append("w")
print(len(hv), len(hv["a"]), hv["b"][0], "c" in hv)
del hv["b"]
print(len(hv), "b" in hv)
hs: dict[str, str] = {"k": "v"}
hs["k"] = hs["k"] + "!"
print(len(hs), hs["k"], hs.get("nope", "d"))

# ── 16) 标量值域的另外两种：float / bool ───────────────────────
fd: dict[str, float] = {}
fd["pi"] = 3.5
fd["e"] = fd["pi"] + 1.0
print(len(fd), fd["pi"], fd["e"], fd.get("x", 0.0))
bd: dict[str, bool] = {}
bd["t"] = True
bd["f"] = False
print(len(bd), bd["t"], bd["f"], "t" in bd, bd.get("z", True))

# ── 17) dict 传参 / 返回 / 迭代顺序（跨函数形状不变）─────────────
def bump(d: dict[str, int], k: str) -> int:
    d[k] = d.get(k, 0) + 1
    return d[k]

def collect(keys: list[str]) -> dict[str, int]:
    out: dict[str, int] = {}
    for k in keys:
        bump(out, k)
    return out

def count_into(d, k: str):
    d[k] = d.get(k, 0) + 1

res = collect(["b", "a", "b", "c", "b"])
order = ""
for k in res:
    order = order + k + ":" + str(res[k]) + ","
print(len(res), res["b"], res["a"], res["c"], order)
ud = {}
count_into(ud, "x")
count_into(ud, "x")
count_into(ud, "y")
print(len(ud), ud["x"], ud["y"])
# --- expect ---
# 2 11 2
# True False True
# 3 3
# 2 False
# hit a0 0
# hit a1 1
# hit a2 2
# hit a3 3
# hit a4 4
# True 0 True
# False 7 True
# False 8 True
# False 9 True
# False 16 True
# 200
# 200
# 0 597 -1
# 4 30 one,three,two,four,
# 4 False 9
# 3 11 3
# 3 3 3
# 16
# 3 A c True False
# 2 1 3
# 3 one str-one True
# 20 val0 val19
# 19 False gone
# 2 True False
# 1 False
# 2 2 5
# -1
# 2 41 2
# 19 1 6765
# 19 1 6765
# 19 1 6765
# 20295
# 10 0 81 True False
# 26 -1
# 30
# 35
# 40
# 2 3 z False
# 1 False
# 1 v! d
# 2 3.5 4.5 0.0
# 2 True False True True
# 3 3 1 1 b:3,a:1,c:1,
# 2 2 1
