# str_concat_sso_boundary —— R10：SSO 短拼接 + 短串键比较的语义钉子
#
# 覆盖三处默认开启的运行时改动（均为通用路径，非基准特判）：
#   1) pa_str_concat 对结果 <=7 字节（SSO 区）走一次分配 + 就地字节拷贝、
#      pub 直接相加：结果串的长度/码点数/内容/哈希必须与长路径完全一致；
#   2) strdict_key_eq 对 len<=7 的键按 4/2/1 字节块比较：等值不同对象必须
#      命中，不等必须不命中（含 0..7 全长度、非 ASCII 多字节）；
#   3) pa_rc_dec_slow 的 SSO 串归零释放入口快判：临时拼接串高频创建/释放
#      （含 dict 覆盖、列表存放后销毁、GC churn）不能泄漏/提前释放。
# 输出与 CPython 3.14 逐字节一致；也用于 ASan 全量套件里覆盖快路径。
#
# ── 1) 拼接长度边界 0..10（ASCII）────────────────────────────────
i = 0
while i <= 10:
    a = "0123456"[: i % 8]
    b = "abcdefghij"[: i - i % 8]
    s = a + b
    print(i, len(s), s)
    i = i + 1

# ── 2) SSO 边界两侧：7 字节 / 8 字节 / 9 字节结果 ─────────────────
p7 = "abcd" + "efg"
p8 = "abcd" + "efgh"
p9 = "abcd" + "efghi"
print(len(p7), len(p8), len(p9))
print(p7, p8, p9)
print(len("" + ""), len("a" + ""), len("" + "b"))

# ── 3) 拼接结果直接当 dict 键（懒哈希与真哈希必须同值）──────────
counts: dict[str, int] = {}
j = 0
while j < 40:
    w = "w" + str(j)
    if w in counts:
        counts[w] = counts[w] + 1
    else:
        counts[w] = 1
    j = j + 1
print(len(counts), counts["w0"], counts["w39"], "w7" in counts, "w40" in counts)

# 同一个键反复构造（每次都是新对象）都必须命中同一个槽
j = 0
while j < 40:
    k = "w" + str(j)
    counts[k] = counts[k] + 1
    j = j + 1
print(counts["w0"], counts["w7"], counts["w39"], len(counts))

# ── 4) 字面量键 vs 动态构造的等值键（chash 预算 vs 懒算）────────
lit: dict[str, int] = {"": 0, "a": 1, "ab": 2, "abc": 3, "abcd": 4,
                        "abcde": 5, "abcdef": 6, "abcdefg": 7, "abcdefgh": 8,
                        "abcdefghi": 9}
j = 0
keys: list[str] = ["", "a", "ab", "abc", "abcd", "abcde", "abcdef", "abcdefg",
                   "abcdefgh", "abcdefghi"]
while j < 10:
    dk = "abcdefghi"[: j]
    print(j, dk == keys[j], lit[dk], dk in lit)
    j = j + 1

# ── 5) 非 ASCII 拼接（pub 相加 ≠ 字节长度）───────────────────────
u1 = "é" + "ü"
u2 = "日本" + "語"
print(len(u1), len(u2), u1 == "éü", u2 == "日本語")
uc: dict[str, int] = {}
uc[u1] = 7
uc["é" + "ü"] = 8
uc[u2] = 9
print(len(uc), uc["éü"], uc["日本語"], "éü" in uc)

# ── 6) 拼接串放列表/字典后销毁（RC 释放路径）─────────────────────
total = 0
r = 0
while r < 300:
    tmp: list[str] = []
    q = 0
    while q < 8:
        tmp.append("k" + str(r) + "-" + str(q))
        q = q + 1
    x = 0
    while x < len(tmp):
        total = total + len(tmp[x])
        x = x + 1
    r = r + 1
print(total)

# ── 7) 字典键 churn：反复插入/覆盖/删除短键 ──────────────────────
d: dict[str, int] = {}
r = 0
while r < 200:
    d["a" + str(r % 17)] = r
    d["长键超过八个字节" + str(r % 5)] = r * 2
    if r % 3 == 0:
        del d["a" + str(r % 17)]
    r = r + 1
print(len(d), d["长键超过八个字节0"], "a0" in d)

# ── 8) set 短键（同一 strdict 快路径，val_own==0）────────────────
st: set[str] = set()
r = 0
while r < 30:
    st.add("s" + str(r))
    st.add("s" + str(r))
    r = r + 1
print(len(st), "s0" in st, "s29" in st, "s30" in st)

# --- expect ---
# 0 0 
# 1 1 0
# 2 2 01
# 3 3 012
# 4 4 0123
# 5 5 01234
# 6 6 012345
# 7 7 0123456
# 8 8 abcdefgh
# 9 9 0abcdefgh
# 10 10 01abcdefgh
# 7 8 9
# abcdefg abcdefgh abcdefghi
# 0 1 1
# 40 1 1 True False
# 2 2 2 40
# 0 True 0 True
# 1 True 1 True
# 2 True 2 True
# 3 True 3 True
# 4 True 4 True
# 5 True 5 True
# 6 True 6 True
# 7 True 7 True
# 8 True 8 True
# 9 True 9 True
# 2 3 True True
# 2 8 9 True
# 13520
# 16 390 True
# 30 True True False
