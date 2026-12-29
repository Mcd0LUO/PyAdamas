# Pure task, queue and semaphore decisions for runtime/rt_task.c.
def rt_task_result_kind(kind: int) -> int:
    if kind < 0 or kind > 2:
        return 2
    return kind


def rt_task_defer_kind(sub_kind: int) -> int:
    if sub_kind >= 1 and sub_kind <= 6:
        return 1
    if sub_kind == 8:
        return 1
    return 0


def rt_task_kind_matches(is_await: int, kind: int, want: int) -> int:
    if is_await == 0:
        return 0
    if kind == want:
        return 1
    return 0


def rt_queue_full_check(maxsize: int, length: int) -> int:
    if maxsize > 0 and length >= maxsize:
        return 1
    return 0


def rt_queue_empty_check(length: int) -> int:
    if length == 0:
        return 1
    return 0


def rt_sem_has_permit(value: int) -> int:
    if value > 0:
        return 1
    return 0
