# Pure repr dispatch and tuple-comma leaf kernels closing runtime/rt_str_repr.c (8/8).
# RC kinds: STR=0, LIST=1, DICT=4, INSTANCE=5, CPYFLOAT=8, BIGINT=9,
# JSONNULL=10, JSONBOOL=11, ANYINT=40.
def rt_repr_any_kind_class(kind: int) -> int:
    if kind == 0:
        return 1  # str
    if kind == 9:
        return 2  # bigint
    if kind == 1:
        return 3  # list
    if kind == 4:
        return 4  # dict
    if kind == 8:
        return 5  # float
    if kind == 10:
        return 6  # None
    if kind == 11:
        return 7  # bool
    if kind == 40:
        return 8  # anyint
    if kind == 5:
        return 9  # instance
    return 0


def rt_repr_tuple_need_comma(length: int) -> int:
    if length == 1:
        return 1
    return 0
