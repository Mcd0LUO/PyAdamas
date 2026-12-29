# Pure allocation/append/suffix decisions for runtime/rt_list.c.
# -1 negative capacity, -2 invalid element kind, 1..7 allocation action.
def rt_list_new_plan(cap: int, elem_kind: int, untracked_on: int, alloc_fast: int) -> int:
    if cap < 0:
        return -1
    if elem_kind < 0 or elem_kind > 4:
        return -2
    untracked = 0
    if (elem_kind == 0 or elem_kind == 4) and untracked_on != 0:
        untracked = 1
    if untracked != 0 and cap == 0 and alloc_fast != 0:
        return 1
    if cap >= 1 and cap <= 4:
        if untracked != 0:
            return 3
        return 2
    if cap <= 8:
        if untracked != 0:
            return 5
        return 4
    if untracked != 0:
        return 7
    return 6


def rt_list_filled_size_ok(n: int) -> int:
    if n < 0 or n > 4:
        return 0
    return 1


# Env value "0" disables untracked kind-0 lists.
def rt_list_kind0_untracked(eq_zero: int) -> int:
    if eq_zero != 0:
        return 0
    return 1


def rt_list_append_grow_cap(cap: int, grow32: int, grow64: int) -> int:
    if cap == 8 and grow64 != 0:
        return 64
    if cap == 8 and grow32 != 0:
        return 32
    if cap == 0:
        return 4
    return cap * 2


# Packed result: new_kind | (track << 4) | (from_float << 5).
def rt_list_append_kind_plan(kind: int, heap: int, v_is_heap: int, untracked_on: int) -> int:
    new_kind = kind
    track = 0
    from_float = 0
    if kind != 2 and kind != heap:
        if kind == 3:
            if heap == 2:
                if v_is_heap != 0:
                    new_kind = 1
                else:
                    new_kind = 0
            else:
                new_kind = heap
        else:
            vh = heap
            if heap == 2:
                if kind == 4:
                    vh = 2
                elif v_is_heap != 0:
                    vh = 1
                else:
                    vh = 0
            elif heap == 4:
                vh = 4
            if vh != kind:
                if (kind == 0 or kind == 4) and untracked_on != 0:
                    track = 1
                if kind == 4:
                    from_float = 1
                new_kind = 2
    return new_kind | (track << 4) | (from_float << 5)


# 0 none, 1 drop bits (heap==2), 2 reserve bits.
def rt_list_append_bits_action(heap: int, elem_kind: int, length: int, has_bits: int,
                               from_float: int) -> int:
    if heap == 2:
        if has_bits != 0:
            return 1
        return 0
    if length == 0 and elem_kind == 2:
        return 2
    if from_float != 0 and has_bits == 0:
        return 2
    return 0


def rt_list_append_bit_is_heap(heap: int, v_is_heap: int) -> int:
    if heap == 2:
        if v_is_heap != 0:
            return 1
        return 0
    if heap == 1:
        return 1
    return 0


def rt_list_drop_bits_plan(has_bits: int) -> int:
    if has_bits != 0:
        return 1
    return 0


def rt_list_suffix_fast_ok(elem_kind: int, hi: int, length: int, lo: int, slow_mode: int,
                           rc_index_off: int) -> int:
    if elem_kind != 1 or hi != length:
        return 0
    if lo < 1 or lo > 4 or lo > hi:
        return 0
    if slow_mode != 0 or rc_index_off == 0:
        return 0
    return 1


def rt_list_suffix_pool_fits(count: int, lo: int, max_count: int) -> int:
    if count + lo <= max_count:
        return 1
    return 0
