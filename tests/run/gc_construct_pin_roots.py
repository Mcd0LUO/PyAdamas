# GC 'constructing object not on a root' stress case (for the pa_gc_pin fix in runtime/rt_*.c).
#
# Background: the cycle collector's major collection only uses four root sources: global root table / temp value stack / frame records / registers.
# An object just allocated inside a C runtime function and not yet returned to the caller exists only in C locals;
# if a major collection triggers between two allocations it is swept as garbage and the function gets a dangling pointer.
# Such windows do not show up normally: cumulative allocation must cross the major threshold (about 8MB and up) and land
# exactly on those few allocations in the window. So this case uses large inputs + construction loops to push allocation to
# tens of MB so every fixed construction path meets a major collection:
#   str.split / split(sep) / splitlines、enumerate、zip、dict.items、
#   pathlib.Path.parts、re.findall、itertools.permutations、file.readlines、
#   % formatting, Match.groups.
# If these paths miss a root during construction they later read reused heap memory: mild gives wrong length/content,
# severe gives SIGSEGV (before the fix each of these sections reproduced 139).
#
# Note the unknown index: when the whole program has no unknown values, strings are untracked leaves and
# rc_alloc does not count toward the collection threshold, so the construction stress does not land. A generator in the module =>
# the compile-time liveness index turns on => strings enter the GC heap. The function itself is never called; it only forces the index.


def _force_unknown_index() -> int:
    yield 1


def stress_split() -> int:
    # split() on whitespace: each substring str_new in the loop, the result list lives only in C locals.
    ws: str = "ab " * 120000
    parts: list = ws.split()
    a: int = len(parts) + len(parts[0]) + len(parts[119999])
    # split(sep): the same construction loop, additionally covering the maxsplit=0 branch.
    comma: str = "ab," * 120000
    cp: list = comma.split(",")
    b: int = len(cp) + len(cp[120000])
    # splitlines: one allocation per newline.
    lines: str = "ab\n" * 120000
    ln: list = lines.splitlines()
    c: int = len(ln)
    return a + b + c


def stress_pairs() -> int:
    # enumerate / zip: outer list + one pair list per loop iteration.
    xs: list[int] = list(range(120000))
    en: list = list(enumerate(xs))
    a: int = len(en) + en[119999][0] + en[119999][1]
    zs: list = list(zip(xs, xs))
    b: int = len(zs) + zs[119999][1]
    return a + b


def stress_dict_items() -> int:
    # dict.items(): one (key,value) tuple allocated per loop iteration.
    d: dict[str, int] = {}
    i: int = 0
    while i < 90000:
        d["k" + str(i)] = i
        i += 1
    items: list = d.items()
    return len(items) + items[0][1]


def stress_path_parts() -> int:
    # Path.parts: one string per path segment.
    from pathlib import Path
    p = Path("/" + "a/" * 100000)
    return len(p.parts)


def stress_refindall() -> int:
    # re.findall: one string per match, appended to a C local list.
    import re
    found: list = re.findall(r"ab", "ab " * 150000)
    return len(found)


def stress_permutations() -> int:
    # itertools.permutations: one tuple per permutation in recursion (about 35MB of allocations).
    from itertools import permutations
    xs: list[int] = list(range(9))
    perm: list = list(permutations(xs))
    return len(perm)


def stress_readlines() -> int:
    # file.readlines: one str_new per line.
    path: str = "/tmp/pyadamas_174_lines.txt"
    f = open(path, "w")
    i: int = 0
    while i < 100000:
        f.write("line\n")
        i += 1
    f.close()
    g = open(path, "r")
    rows: list = g.readlines()
    n: int = len(rows) + len(rows[0])
    g.close()
    return n


def stress_percent() -> int:
    # % formatting: several temporary strings per iteration (pa_str_from_i64 -> fmt_pad).
    total: int = 0
    i: int = 0
    while i < 150000:
        s: str = "%d-%s" % (i, "xy")
        total += len(s)
        i += 1
    return total


def stress_groups() -> int:
    # Match.groups(): one string per capture group, appended to a list.
    import re
    rx = re.compile(r"(a)(b)(c)(d)(e)")
    total: int = 0
    i: int = 0
    while i < 100000:
        m = rx.search("xxabcdeyy")
        if m is not None:
            gs = m.groups()
            total += len(gs)
        i += 1
    return total


print(stress_split())
print(stress_pairs())
print(stress_dict_items())
print(stress_path_parts())
print(stress_refindall())
print(stress_permutations())
print(stress_readlines())
print(stress_percent())
print(stress_groups())

# --- expect ---
# 360005
# 599997
# 90000
# 100001
# 150000
# 362880
# 100005
# 1238890
# 500000
