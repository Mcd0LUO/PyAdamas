# Pure buffer element-size leaf kernel closing runtime/rt_buffer.c (9/9 exports).
def rt_buffer_elem_size(kind: int) -> int:
    if kind == 1 or kind == 2:
        return 4
    return 8
