# Pure complex formatting mode leaf kernel closing runtime/rt_complex.c (13/13).
def rt_complex_fmt_mode(re_zero_pos: int, im_neg: int) -> int:
    if re_zero_pos != 0:
        return 0  # "%sj"
    if im_neg != 0:
        return 1  # "(%s%sj)"
    return 2  # "(%s+%sj)"
