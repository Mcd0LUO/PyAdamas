# Pure glob segment matching and dot-name decisions for runtime/rt_path.c.
def rt_path_glob_match(pat: ptr[u8], pn: int, name: ptr[u8], sn: int) -> int:
    pi: int = 0
    si: int = 0
    star: int = -1
    mark: int = 0
    while si < sn:
        if pi < pn and (pat[pi] == 63 or pat[pi] == name[si]):
            pi += 1
            si += 1
        elif pi < pn and pat[pi] == 42:
            star = pi
            pi += 1
            mark = si
        elif star >= 0:
            pi = star + 1
            mark += 1
            si = mark
        else:
            return 0
    while pi < pn and pat[pi] == 42:
        pi += 1
    if pi == pn:
        return 1
    return 0


def rt_path_is_dot(name: ptr[u8], n: int) -> int:
    if n <= 0:
        return 0
    if name[0] != 46:
        return 0
    if n == 1:
        return 1
    if n == 2 and name[1] == 46:
        return 1
    return 0
