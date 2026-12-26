# Mixed return types: same function returns a class instance or a tuple with float/bool/None; caller with unknown
# dynamic indexing must extract correct element values (boxing of fixed tuple elements in mixed returns).
class Box:
    v: int

    def __init__(self, v: int) -> None:
        self.v = v


def pick(flag: bool):
    if flag:
        return Box(7)
    return (1.5, True, None, "x", 4)


r = pick(False)
print(r[0], r[1], r[2], r[3], r[4])
print(r[1] is True, r[2] is None)
b = pick(True)
print(b.v)


def pick_list(flag: bool):
    if flag:
        return Box(3)
    return [2.5, 4.5]


print(pick_list(False)[0], pick_list(False)[1])


def pick_nested(flag: bool):
    if flag:
        return Box(1)
    return ((6.5, 7.5), 8)


n = pick_nested(False)
print(n[0][0], n[0][1], n[1])


def pick_obj(flag: bool) -> object:
    if flag:
        return Box(9)
    return (3.5, 4)


o = pick_obj(False)
print(o[0], o[1])

# --- expect ---
# 1.5 True None x 4
# True True
# 7
# 2.5 4.5
# 6.5 7.5 8
# 3.5 4
