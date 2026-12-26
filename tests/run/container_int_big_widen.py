# 444: widening container elements int->big must convert element by element.
# Lists have dynamic length and cannot be rebuilt with constant indices like tuples -- lowering emits a copy loop:
# create list[big], convert_to each element, then append. Otherwise elements stay raw ints and
# are dereferenced as big pointers on read (segfault observed).


def ints() -> list[int]:
    return [5, 6]


xs: list[big] = ints()
print(sorted(xs))
print(5 in xs)
print(sum(xs))


def small_ints() -> list[int]:
    return [7, 8]


ys: list[big] = small_ints()
print(ys)

def mk_set() -> set[int]:
    return set([5, 6])


s: set[big] = mk_set()
print(len(s))
print(5 in s)
print(sorted(s))
# --- expect ---
# [5, 6]
# True
# 11
# [7, 8]
# 2
# True
# [5, 6]
