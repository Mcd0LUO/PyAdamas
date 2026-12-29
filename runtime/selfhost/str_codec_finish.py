# Pure type-name classification for codec argument errors (runtime/rt_str_codec.c).
# Returns a small id matching the runtime error-message type name table.
def rt_codec_arg_tname(tc: int, is_str: int, is_none: int, any_type: int) -> int:
    if tc == 1 or (tc == 0 and is_str != 0):
        return 0
    if tc == 0:
        if is_none != 0:
            return 1
        if any_type == 0:
            return 1
        if any_type == 1:
            return 2
        if any_type == 2 or any_type == 13:
            return 3
        if any_type == 3:
            return 4
        if any_type == 5:
            return 5
        if any_type == 6:
            return 6
        if any_type == 7:
            return 7
        if any_type == 8:
            return 8
        if any_type == 9:
            return 9
        return 10
    if tc == 2:
        return 1
    if tc == 3:
        return 3
    if tc == 4:
        return 4
    if tc == 5:
        return 2
    if tc == 6:
        return 5
    if tc == 7:
        return 6
    if tc == 8:
        return 8
    if tc == 9:
        return 7
    if tc == 10:
        return 9
    return 10
