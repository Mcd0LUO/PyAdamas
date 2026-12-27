# dict counting idiom fusion: `if k in d: d[k] = d[k] + delta else: d[k] = def`
# is equivalent in IR to one pa_dict_bump (one hash + one probe); the baseline is
# contains+getitem+setitem with two probes. This case covers:
#   * module-level / function-local / parameter dicts, module-level and local loops;
#   * str / int / bool keys, arbitrary constant delta, non-zero def;
#   * the effect of insert-on-miss and accumulate-on-hit on insertion order;
#   * shape mismatches must fall back to the original path (then is not an addition, no else, different dict/key in the two arms,
#     value type not int, etc.).


def count_words(words: list[str]) -> dict[str, int]:
    counts: dict[str, int] = {}
    i = 0
    while i < len(words):
        w = words[i]
        if w in counts:
            counts[w] = counts[w] + 1
        else:
            counts[w] = 1
        i = i + 1
    return counts


def count_step(words: list[str], delta: int, base: int) -> dict[str, int]:
    d: dict[str, int] = {}
    for w in words:
        if w in d:
            d[w] = d[w] + delta
        else:
            d[w] = base
    return d


def count_mixed(n: int) -> None:
    # int keys + local variable loop
    d: dict[int, int] = {}
    i = 0
    while i < n:
        k = i % 7
        if k in d:
            d[k] = d[k] + 2
        else:
            d[k] = 100
        i += 1
    print("mixed", len(d), d[0], d[3], d[6])


def count_param(d: dict[str, int], words: list[str]) -> None:
    for w in words:
        if w in d:
            d[w] = d[w] + 1
        else:
            d[w] = 1


def count_nested(rows: list[list[str]]) -> None:
    total = 0
    r: dict[str, int] = {}
    for row in rows:
        for w in row:
            if w in r:
                r[w] = r[w] + 1
            else:
                r[w] = 1
    for w in sorted(r.keys()):
        total = total + r[w]
    print("nested", len(r), total, r["a"], r["c"])


def count_negative_shapes(words: list[str]) -> None:
    # 1) then is not an addition -> no fusion
    a: dict[str, int] = {}
    for w in words:
        if w in a:
            a[w] = a[w] * 2
        else:
            a[w] = 1
    # 2) no else -> no fusion (no insert on miss)
    b: dict[str, int] = {}
    for w in words:
        if w in b:
            b[w] = b[w] + 1
    # 3) different dicts in the two arms -> no fusion
    c: dict[str, int] = {"a": 1, "b": 2}
    e: dict[str, int] = {}
    for w in words:
        if w in c:
            e[w] = c[w] + 1
        else:
            e[w] = 1
    # 4) value type is not int (float) -> no fusion
    f: dict[str, float] = {}
    for w in words:
        if w in f:
            f[w] = f[w] + 0.5
        else:
            f[w] = 0.25
    print("neg", len(a), a["a"], len(b), b.get("a", 0), len(e), e["a"], f["a"], f["b"])


def count_big(n: int) -> None:
    # Mixed hit/miss, insertion order
    d: dict[int, int] = {}
    i = 0
    while i < n:
        k = (i * 37) % 11
        if k in d:
            d[k] = d[k] + 1
        else:
            d[k] = 5
        i = i + 1
    keys = list(d.keys())
    print("big", len(d), keys[0], keys[10], d[0], d[10])


def count_defaultdict(words: list[str]) -> None:
    from collections import defaultdict
    dd: dict[str, int] = defaultdict(int)
    for w in words:
        if w in dd:
            dd[w] = dd[w] + 1
        else:
            dd[w] = 5
    print("dd", len(dd), dd["a"], dd["b"])


def count_fresh(n: int) -> None:
    # A fresh key object each round: hits compare by content, misses insert (refcount per bump's borrowed-key contract)
    d: dict[str, int] = {}
    i = 0
    while i < n:
        k = "k" + str(i % 5)
        if k in d:
            d[k] = d[k] + 1
        else:
            d[k] = 1
        i = i + 1
    print("fresh", len(d), d["k0"], d["k4"])


def count_bool_keys(n: int) -> None:
    d: dict[bool, int] = {}
    i = 0
    while i < n:
        k = i % 3 == 0
        if k in d:
            d[k] = d[k] + 1
        else:
            d[k] = 7
        i += 1
    print("bool", d[True], d[False])


words = ["a", "b", "a", "c", "a", "b", "a"]
print("words", count_words(words))
print("step", count_step(words, 3, 10))
count_mixed(40)
d0: dict[str, int] = {"a": 10}
count_param(d0, words)
print("param", d0)
count_nested([["a", "b"], ["a", "c", "a"], ["b", "c"]])
count_negative_shapes(words)
count_big(100)
count_defaultdict(words)
count_fresh(37)
count_bool_keys(20)


# --- expect ---
# words {'a': 4, 'b': 2, 'c': 1}
# step {'a': 19, 'b': 13, 'c': 10}
# mixed 7 110 110 108
# param {'a': 14, 'b': 2, 'c': 1}
# nested 3 7 3 2
# neg 3 8 0 0 3 2 1.75 0.75
# big 11 0 7 14 13
# dd 3 8 6
# fresh 5 8 7
# bool 13 19
