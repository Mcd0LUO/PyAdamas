# Pure pointer-hit scan kernel closing runtime/rt_list_compare.c (7/7 exports).
def rt_list_str_ptr_hit(data: ptr[int], n: int, target: int) -> int:
    i = 0
    while i < n:
        if data[i] == target:
            return i
        i += 1
    return -1
