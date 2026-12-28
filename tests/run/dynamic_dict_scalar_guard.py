# The dynamic entry guard must recheck scalar words after alias writes.
def lookup(d: dict[int, int], k: int) -> int:
    return d[k]


def check() -> None:
    d: dict[object, object] = {}
    d[0] = 65535
    print(lookup(d, 0))
    d[65536] = -1
    print(lookup(d, 0), lookup(d, 65536))
    d[0] = "wrong"
    try:
        print(lookup(d, 65536))
    except TypeError:
        print("value blocked")
    d[0] = 1
    d["wrong"] = 2
    try:
        print(lookup(d, 0))
    except TypeError:
        print("key blocked")


check()

# --- expect ---
# 65535
# 65535 -1
# value blocked
# key blocked
