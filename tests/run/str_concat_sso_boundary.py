# str_concat_sso_boundary -- semantic pins for SSO short concat + short str key compare
#
# Covers three runtime changes enabled by default (generic paths, no benchmark special-casing):
#   1) pa_str_concat for results <=7 bytes (SSO area) uses one allocation + in-place byte copy,
#      pub direct add: length/codepoints/content/hash must match the long path exactly;
#   2) strdict_key_eq compares keys with len<=7 by 4/2/1 byte chunks: equal distinct objects must
#      hit, unequal must miss (all lengths 0..7, non-ASCII multibyte);
#   3) pa_rc_dec_slow SSO string zero-release entry fast check: high-frequency temp concat create/free
#      (incl. dict overwrite, list store then destroy, GC churn) must not leak or free early.
# Output matches CPython 3.14 byte-for-byte; also covers fast paths in the full ASan suite.
#
# -- 1) Concat length boundaries 0..10 (ASCII) --
i = 0
while i <= 10:
    a = "0123456"[: i % 8]
    b = "abcdefghij"[: i - i % 8]
    s = a + b
    print(i, len(s), s)
    i = i + 1

# -- 2) Both sides of SSO boundary: 7 / 8 / 9 byte results --
p7 = "abcd" + "efg"
p8 = "abcd" + "efgh"
p9 = "abcd" + "efghi"
print(len(p7), len(p8), len(p9))
print(p7, p8, p9)
print(len("" + ""), len("a" + ""), len("" + "b"))

# -- 3) Concat result used directly as dict key (lazy hash and real hash must agree) --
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

# Same key constructed repeatedly (new object each time) must hit the same slot
j = 0
while j < 40:
    k = "w" + str(j)
    counts[k] = counts[k] + 1
    j = j + 1
print(counts["w0"], counts["w7"], counts["w39"], len(counts))

# -- 4) Literal key vs dynamically built equal key (chash budget vs lazy compute) --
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

# -- 5) Non-ASCII concat (pub add != byte length) --
u1 = "é" + "ü"
u2 = "日本" + "語"
print(len(u1), len(u2), u1 == "éü", u2 == "日本語")
uc: dict[str, int] = {}
uc[u1] = 7
uc["é" + "ü"] = 8
uc[u2] = 9
print(len(uc), uc["éü"], uc["日本語"], "éü" in uc)

# -- 6) Concat strings stored in list/dict then destroyed (RC release path) --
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

# -- 7) Dict key churn: repeatedly insert/overwrite/delete short keys --
d: dict[str, int] = {}
r = 0
while r < 200:
    d["a" + str(r % 17)] = r
    d["长键超过八个字节" + str(r % 5)] = r * 2
    if r % 3 == 0:
        del d["a" + str(r % 17)]
    r = r + 1
print(len(d), d["长键超过八个字节0"], "a0" in d)

# -- 8) set short keys (same strdict fast path, val_own==0) --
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
