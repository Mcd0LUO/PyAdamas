# Parallel-copy resolution and independent symbolic verification for IR phi
# lowering. The algorithm is pure and self-contained (no imports, no caches).

def ir_parallel_copies(destinations: list[int], sources: list[int],
                       first_temp: int) -> list[list[int]]:
    if len(destinations) != len(sources):
        raise ValueError("ir_parallel_copies: destinations/sources length mismatch")
    if first_temp < 0:
        raise ValueError("ir_parallel_copies: negative first_temp")
    used: dict[int, int] = {}
    seen_dst: dict[int, int] = {}
    ds: list[int] = []
    ss: list[int] = []
    i: int = 0
    while i < len(destinations):
        d: int = destinations[i]
        s: int = sources[i]
        if d < 0 or s < 0:
            raise ValueError("ir_parallel_copies: negative register")
        if d in seen_dst:
            raise ValueError("ir_parallel_copies: duplicate destination " + str(d))
        seen_dst[d] = 1
        used[d] = 1
        used[s] = 1
        if d != s:
            ds.append(d)
            ss.append(s)
        i += 1
    steps: list[list[int]] = []
    while len(ds) > 0:
        pick: int = -1
        i = 0
        while i < len(ds):
            d = ds[i]
            is_source: bool = False
            k: int = 0
            while k < len(ss):
                if ss[k] == d:
                    is_source = True
                    break
                k += 1
            if not is_source:
                pick = i
                break
            i += 1
        if pick >= 0:
            steps.append([ds[pick], ss[pick]])
            ds.pop(pick)
            ss.pop(pick)
            continue
        # All remaining destinations are used as sources: break a cycle by
        # saving one destination to a fresh temporary register.
        d = ds[0]
        t: int = first_temp
        while t in used:
            t += 1
        used[t] = 1
        steps.append([t, d])
        k = 0
        while k < len(ss):
            if ss[k] == d:
                ss[k] = t
            k += 1
    return steps


def ir_verify_copies(destinations: list[int], sources: list[int],
                     first_temp: int, steps: list[list[int]]) -> None:
    if len(destinations) != len(sources):
        raise ValueError("ir_verify_copies: destinations/sources length mismatch")
    if first_temp < 0:
        raise ValueError("ir_verify_copies: negative first_temp")
    dest_set: dict[int, int] = {}
    source_set: dict[int, int] = {}
    i: int = 0
    while i < len(destinations):
        d: int = destinations[i]
        s: int = sources[i]
        if d < 0 or s < 0:
            raise ValueError("ir_verify_copies: negative register")
        if d in dest_set:
            raise ValueError("ir_verify_copies: duplicate destination " + str(d))
        dest_set[d] = 1
        source_set[s] = 1
        i += 1
    # Symbolic values start as the register's own id. A register not in the
    # destination/source sets may only be written if it is a fresh temp
    # allocated at or above first_temp.
    values: dict[int, int] = {}
    i = 0
    while i < len(destinations):
        d = destinations[i]
        s = sources[i]
        if d not in values:
            values[d] = d
        if s not in values:
            values[s] = s
        i += 1
    i = 0
    while i < len(steps):
        st: list[int] = steps[i]
        if len(st) != 2:
            raise ValueError("ir_verify_copies: malformed step")
        d = st[0]
        s = st[1]
        if d < 0 or s < 0:
            raise ValueError("ir_verify_copies: negative step register")
        if d not in values:
            values[d] = d
        if s not in values:
            values[s] = s
        i += 1
    i = 0
    while i < len(steps):
        st = steps[i]
        d = st[0]
        s = st[1]
        if d not in dest_set:
            if d < first_temp or d in source_set:
                raise ValueError("ir_verify_copies: modifies unrelated register " + str(d))
        values[d] = values[s]
        i += 1
    i = 0
    while i < len(destinations):
        d = destinations[i]
        s = sources[i]
        if values[d] != s:
            raise ValueError("ir_verify_copies: parallel result mismatch at " + str(d))
        i += 1
