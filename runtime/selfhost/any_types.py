# Pure dynamic tag/type-code classification leaf kernels (runtime/rt_any_types.c).
# Exact RC kinds: STR=0, LIST=1, DICT=4, INSTANCE=5, CPYFLOAT=8, BIGINT=9,
# JSONNULL=10, JSONBOOL=11, OBJ_CLASS=21, ANYINT=40.
# Exact PA_TAG_*: UNK=0, INT=1, FRAW=2, FBOX=3, STR=4, HEAP=5, NONE=6, BOOL=7,
# TUPLE=8, SET=9, BYTES=10, CLASS=11, BIG=12.
# Exact PA_TYPE_*: NONE=0, BOOL=1, INT=2, FLOAT=3, STR=4, BYTES=5, LIST=6,
# DICT=7, TUPLE=8, SET=9, OBJECT=10, CLASS=11, OTHER=12, BIG=13.
def rt_any_type_from_kind(kind: int, is_class_obj: int) -> int:
    if kind == 0:
        return 4
    if kind == 1:
        return 6
    if kind == 4:
        return 7
    if kind == 8:
        return 3
    if kind == 9:
        return 13
    if kind == 10:
        return 0
    if kind == 11:
        return 1
    if kind == 40:
        return 2
    if kind == 21:
        if is_class_obj != 0:
            return 11
        return 10
    return 10


def rt_any_type_from_tag(tag: int) -> int:
    if tag == 6:
        return 0
    if tag == 7:
        return 1
    if tag == 1:
        return 2
    if tag == 2 or tag == 3:
        return 3
    if tag == 4:
        return 4
    if tag == 10:
        return 5
    if tag == 8:
        return 8
    if tag == 9:
        return 9
    if tag == 11:
        return 11
    if tag == 12:
        return 13
    return -1


def rt_any_type_is_match(t: int, code: int) -> int:
    if code == 10:
        return 1
    if code == 2:
        if t == 2 or t == 1 or t == 13:
            return 1
        return 0
    if t == code:
        return 1
    return 0


def rt_dyn_has_ref(tag: int, v: int) -> int:
    if v == 0:
        return 0
    if tag == 3 or tag == 4 or tag == 5 or tag == 8 or tag == 9 or tag == 10 or tag == 11 or tag == 12:
        return 1
    return 0
