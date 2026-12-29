# Pure set key-type validation leaf kernel (runtime/rt_dict_set.c).
def rt_set_key_type_ok(got_code: int, is_heap: int, want_code: int) -> int:
    if got_code != want_code:
        return 0
    if want_code == 2 and is_heap != 0:
        return 0
    return 1
