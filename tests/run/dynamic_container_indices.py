# Dynamic integer indices through static containers unbox runtime ints; non-int index raises TypeError.
def read_list(xs: list[object], key: object) -> object:
    return xs[key]
def write_list(xs: list[object], key: object, value: object) -> None:
    xs[key] = value
def read_tuple(xs: tuple[object, object, object], key: object) -> object:
    return xs[key]
def read_str(s: str, key: object) -> str:
    return s[key]
def read_dict(d: dict[int, str], key: object) -> str:
    return d[key]
def write_dict(d: dict[int, str], key: object, value: str) -> None:
    d[key] = value

zero = next(iter([0]), None)
one = next(iter([1]), None)
flag = next(iter([True]), None)
xs: list[object] = [10, 20, 30]
print(read_list(xs, zero), read_list(xs, one), read_list(xs, flag))
write_list(xs, zero, "changed")
print(xs)
print(read_tuple((4, 5, 6), one))
print(read_str("abc", one))

di: dict[int, str] = {0: "zero", 1: "one"}
print(read_dict(di, zero), read_dict(di, one))
write_dict(di, one, "ONE")
print(di)

for bad in [0.5, "0"]:
    try:
        print(read_list(xs, bad))
    except TypeError:
        print("bad index rejected")
    try:
        write_list(xs, bad, "x")
    except TypeError:
        print("bad store rejected")
    try:
        print(read_str("abc", bad))
    except TypeError:
        print("bad str index rejected")

# --- expect ---
# 10 20 20
# ['changed', 20, 30]
# 5
# b
# zero one
# {0: 'zero', 1: 'ONE'}
# bad index rejected
# bad store rejected
# bad str index rejected
# bad index rejected
# bad store rejected
# bad str index rejected
