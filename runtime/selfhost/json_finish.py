# JSON dynamic dispatch decisions for runtime/rt_json.c.
# JC_* numbers match runtime/rt_json_value.h.
def rt_json_type_name_id(jc: int) -> int:
    if jc == 0 or jc == 7 or jc == 8:
        return 0
    if jc == 1:
        return 1
    if jc == 2:
        return 2
    if jc == 3:
        return 3
    if jc == 4:
        return 4
    if jc == 5:
        return 5
    if jc == 6:
        return 6
    return 7


def rt_json_truthy_action(jc: int) -> int:
    if jc == 0:
        return 1
    if jc == 1:
        return 2
    if jc == 2:
        return 3
    if jc == 3:
        return 4
    if jc == 5:
        return 5
    if jc == 6:
        return 6
    if jc == 4:
        return 7
    if jc == 7:
        return 8
    if jc == 8:
        return 9
    return 10


def rt_json_len_action(jc: int) -> int:
    if jc == 3:
        return 1
    if jc == 5:
        return 2
    if jc == 6:
        return 3
    if jc == 7 or jc == 8:
        return 4
    return 0


def rt_json_get_action(jc: int) -> int:
    if jc == 6:
        return 1
    if jc == 5:
        return 2
    if jc == 3:
        return 3
    return 0


def rt_json_dict_key_ok(dict_key_kind: int, key_jc: int) -> int:
    if dict_key_kind == 1:
        if key_jc == 3:
            return 1
        return 0
    if dict_key_kind == 0 or dict_key_kind == 2:
        if key_jc == 0:
            return 1
        return 0
    return 1


def rt_json_seq_key_ok(key_jc: int) -> int:
    if key_jc == 0:
        return 1
    return 0


def rt_json_as_int_action(jc: int) -> int:
    if jc == 0:
        return 1
    if jc == 8:
        return 2
    if jc == 2:
        return 3
    return 0


def rt_json_as_double_action(jc: int) -> int:
    if jc == 0:
        return 1
    if jc == 8:
        return 2
    if jc == 2:
        return 3
    if jc == 4:
        return 4
    return 0


def rt_json_miss_action(jc: int, fname_kind: int) -> int:
    if fname_kind == 1:
        return 1
    if jc == 5:
        return 2
    if jc == 6:
        return 3
    return 4
