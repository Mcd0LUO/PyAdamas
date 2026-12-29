# Dynamic container dispatch decisions for runtime/rt_class_container.c.
# Action codes are interpreted by the C bridge; RC kind numbers match rt_api_layout.h.
def rt_any_iter_plan(v: int, is_heap: int, heap_kind: int) -> int:
    if is_heap == 0:
        if v == 0:
            return 1
        return 2
    if heap_kind == 1:
        return 3
    if heap_kind == 0:
        return 4
    if heap_kind == 4:
        return 5
    if heap_kind == 13:
        return 6
    if heap_kind == 10:
        return 7
    if heap_kind == 11:
        return 8
    if heap_kind == 40:
        return 9
    return 10


def rt_any_index_plan(v: int, is_heap: int, heap_kind: int) -> int:
    if is_heap == 0:
        if v == 0:
            return 1
        if v < 65536:
            return 2
        return 3
    if heap_kind == 1:
        return 4
    if heap_kind == 4:
        return 5
    if heap_kind == 0:
        return 6
    if heap_kind == 10:
        return 7
    if heap_kind == 11:
        return 8
    if heap_kind == 40:
        return 9
    if heap_kind == 5:
        return 10
    return 11


def rt_any_len_plan(v: int, is_heap: int, heap_kind: int) -> int:
    if is_heap == 0:
        if v == 0:
            return 1
        if v < 65536:
            return 2
        return 3
    if heap_kind == 1:
        return 4
    if heap_kind == 4:
        return 5
    if heap_kind == 0:
        return 6
    if heap_kind == 6:
        return 7
    if heap_kind == 10:
        return 8
    if heap_kind == 11:
        return 9
    if heap_kind == 40:
        return 10
    return 11


def rt_any_contains_plan(hay: int, is_heap: int, heap_kind: int) -> int:
    if is_heap == 0:
        if hay == 0:
            return 1
        if hay < 65536:
            return 2
        return 3
    if heap_kind == 1:
        return 4
    if heap_kind == 4:
        return 5
    if heap_kind == 0:
        return 6
    if heap_kind == 6:
        return 7
    if heap_kind == 10:
        return 8
    if heap_kind == 11:
        return 9
    if heap_kind == 40:
        return 10
    return 11


def rt_any_setindex_plan(v: int, is_heap: int, heap_kind: int) -> int:
    if is_heap == 0:
        if v == 0:
            return 1
        if v < 65536:
            return 2
        return 3
    if heap_kind == 1:
        return 4
    if heap_kind == 4:
        return 5
    if heap_kind == 0:
        return 6
    if heap_kind == 10:
        return 7
    if heap_kind == 11:
        return 8
    if heap_kind == 40:
        return 9
    return 10


def rt_any_delindex_plan(v: int, is_heap: int, heap_kind: int) -> int:
    if is_heap == 0:
        if v == 0:
            return 1
        if v < 65536:
            return 2
        return 3
    if heap_kind == 1:
        return 4
    if heap_kind == 4:
        return 5
    if heap_kind == 0:
        return 6
    if heap_kind == 10:
        return 7
    if heap_kind == 11:
        return 8
    if heap_kind == 40:
        return 9
    return 10


# tag numbers match PA_TAG_* in rt_api_layout.h.
def rt_any_iter_list_t_plan(v: int, tag: int, heap_kind: int) -> int:
    if tag == 8:
        return 1
    if tag == 9:
        return 2
    if tag == 4 or tag == 10:
        return 3
    if tag == 5:
        if heap_kind == 1:
            return 1
        if heap_kind == 4:
            return 2
        if heap_kind == 0:
            return 3
        if heap_kind == 40:
            return 8
        return 10
    if tag == 6:
        return 5
    if tag == 0:
        return 6
    if tag == 7:
        return 7
    if tag == 1:
        return 8
    if tag == 2 or tag == 3:
        return 9
    return 10


def rt_any_dict_items_plan(v: int, tag: int, is_heap: int, heap_kind: int) -> int:
    if tag == 5:
        if heap_kind == 4:
            return 1
        return 2
    if tag == 0:
        if is_heap != 0 and heap_kind == 4:
            return 1
        return 2
    return 2
