# Decide whether the user __del__ hook may run (present object and not re-entrant).
def rt_del_should_call(present: int, in_del: int) -> int:
    if present != 0 and in_del == 0:
        return 1
    return 0
