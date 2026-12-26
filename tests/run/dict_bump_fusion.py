# fuse_dict_bump regression: `d[k] = d.get(k, def) + delta` fuses into one pa_dict_bump.
#
# Covers the relaxed criteria (src/opt/dict_bump.cpp):
#   * loop-invariant key (LICM hoists the key load to the preheader, no key load in the body);
#   * `+1` constant materialized after get (get, const, add order);
#   * module-level global dict (LoadGlobal) + literal/variable key (ConstStr / LoadSlot);
#   * delta not 1 (+2), default not 0 (.get(k, 5));
#   * key changes each iteration (control shape that LICM cannot hoist).
# Only compares output, does not assert instruction counts; -O2 IR should contain pa_dict_bump (see report).


def bump_fixed(d: dict, key: str, delta: int, n: int) -> None:
    i = 0
    while i < n:
        d[key] = d.get(key, 0) + delta
        i = i + 1


def bump_default(d: dict, key: str, dflt: int, n: int) -> None:
    i = 0
    while i < n:
        d[key] = d.get(key, dflt) + 1
        i = i + 1


def bump_varying(d: dict, keys: list, n: int) -> None:
    # Key read from a list each iteration (no LICM key hoist) -- control shape.
    i = 0
    while i < n:
        k = keys[i % 4]
        d[k] = d.get(k, 0) + 1
        i = i + 1


def assign_only(d: dict, key: str, n: int) -> None:
    # Not a "get+add" shape: no fusion, only checks correct output.
    i = 0
    while i < n:
        d[key] = 7
        i = i + 1


keylist = ["k0", "k1", "k2", "k3"]

# 1) slot dict inside a function, fixed key (LICM hoisted), delta = 1
d = {}
bump_fixed(d, "a", 1, 1000)
print("slot_fixed", d["a"])

# 2) slot dict inside a function, delta = 2
d2 = {}
bump_fixed(d2, "x", 2, 500)
print("slot_delta2", d2["x"])

# 3) slot dict inside a function, non-zero default
d3 = {}
bump_default(d3, "y", 5, 500)
print("slot_def5", d3["y"])

# 4) slot dict inside a function, key changes each iteration (control: key load in the body)
d4 = {}
bump_varying(d4, keylist, 1000)
print("slot_varying", d4["k0"], d4["k1"], d4["k2"], d4["k3"])

# 5) module-level global dict: literal key + constant delta (LICM hoists key/constant)
g = {}
i = 0
while i < 1000:
    g["cnt"] = g.get("cnt", 0) + 1
    i = i + 1
print("global_fixed", g["cnt"])

# 6) module-level global dict: delta not 1
h = {}
i = 0
while i < 500:
    h["cnt"] = h.get("cnt", 0) + 2
    i = i + 1
print("global_delta2", h["cnt"])

# 7) module-level global dict: key changes each iteration (control)
gm = {}
i = 0
while i < 1000:
    gk = "m" + str(i % 3)
    gm[gk] = gm.get(gk, 0) + 1
    i = i + 1
print("global_varying", gm["m0"], gm["m1"], gm["m2"])

# 8) non-add shape (no fusion): correct output
d5 = {}
assign_only(d5, "z", 10)
print("assign_only", d5["z"])

# --- expect ---
# slot_fixed 1000
# slot_delta2 1000
# slot_def5 505
# slot_varying 250 250 250 250
# global_fixed 1000
# global_delta2 1000
# global_varying 334 333 333
# assign_only 7
