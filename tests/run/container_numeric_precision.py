def dynamic(i: object, f: object) -> None:
    values: list[object] = [i]
    print(f in values, values.count(f))
    try:
        print(values.index(f))
    except ValueError:
        print("missing")
    values.append(f)
    print(sorted(values), sorted(values, key=lambda x: x, reverse=True))
    table: dict[object, int] = {i: 1, f: 2}
    print(len(table), table[i], table[f])
    keys: set[object] = {i, f}
    print(len(keys), i in keys, f in keys)


dynamic(9007199254740993, 9007199254740992.0)
dynamic(-9007199254740993, -9007199254740992.0)
dynamic(9007199254740992, 9007199254740992.0)
i = 9007199254740993
f = 9007199254740992.0
ints = [i, 1]
floats = [f, 1.0]
print(i in floats, f in ints, 1.5 in ints, 1.0 in ints)
print(ints.count(f), floats.count(i), ints.count(1.5))
print(1.5 in (1, 2), i in (f, 1.0))
print(ints == floats, [1] == [1.0], [1.0] == [1])
print(floats.index(1), ints.index(1.0))

# --- expect ---
# False 0
# missing
# [9007199254740992.0, 9007199254740993] [9007199254740993, 9007199254740992.0]
# 2 1 2
# 2 True True
# False 0
# missing
# [-9007199254740993, -9007199254740992.0] [-9007199254740992.0, -9007199254740993]
# 2 1 2
# 2 True True
# True 1
# 0
# [9007199254740992, 9007199254740992.0] [9007199254740992, 9007199254740992.0]
# 1 2 2
# 1 True True
# False False False True
# 0 0 0
# False False
# False True True
# 1 1
