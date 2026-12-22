# Dominance frontiers and SSA phi placement helpers.
# Uses only the structured IR model and the shared flow queries.


def ir_idoms(dom: list[list[int]], reach: list[int]) -> list[int]:
    # Immediate dominator for every reachable block. The entry block 0,
    # unreachable blocks and reachable roots without a strict dominator get -1.
    nb: int = len(reach)
    idom: list[int] = []
    b: int = 0
    while b < nb:
        idom.append(-1)
        b += 1
    b = 1
    while b < nb:
        if reach[b] == 1:
            candidate: int = -1
            d: int = 0
            while d < nb:
                if d != b and reach[d] == 1 and ir_dominates(dom, d, b):
                    if candidate < 0 or ir_dominates(dom, candidate, d):
                        candidate = d
                d += 1
            idom[b] = candidate
        b += 1
    return idom


def ir_frontiers(pred: list[list[int]], reach: list[int], idom: list[int]) -> list[list[int]]:
    # Dominance frontier per reachable block. Self loops, duplicate edges and
    # multiple -1 roots are handled; unreachable blocks stay empty.
    nb: int = len(reach)
    nw: int = (nb + 63) // 64
    marks: list[list[int]] = []
    b: int = 0
    while b < nb:
        marks.append(ir_zero_list(nw))
        b += 1
    b = 0
    while b < nb:
        if reach[b] == 1:
            k: int = 0
            while k < len(pred[b]):
                runner: int = pred[b][k]
                if runner >= 0 and runner < nb and reach[runner] == 1:
                    while runner != -1 and runner != idom[b]:
                        marks[runner][b >> 6] = marks[runner][b >> 6] | (1 << (b & 63))
                        nxt: int = idom[runner]
                        if nxt < -1 or nxt >= nb:
                            runner = -1
                        else:
                            runner = nxt
                k += 1
        b += 1
    out: list[list[int]] = []
    b = 0
    while b < nb:
        row: list[int] = []
        d: int = 0
        while d < nb:
            if (marks[b][d >> 6] & (1 << (d & 63))) != 0:
                row.append(d)
            d += 1
        out.append(row)
        b += 1
    return out


def ir_phi_sites(frontiers: list[list[int]], definitions: list[int],
                 live_in: list[int]) -> list[int]:
    # Iterated dominance frontier of definition blocks, then drop blocks whose
    # variable is not live-in at entry (dead phi pruning). Result is block-sorted.
    nb: int = len(frontiers)
    in_phi: list[int] = ir_zero_list(nb)
    queued: list[int] = ir_zero_list(nb)
    work: list[int] = []
    i: int = 0
    while i < len(definitions):
        d: int = definitions[i]
        if d >= 0 and d < nb and queued[d] == 0:
            queued[d] = 1
            work.append(d)
        i += 1
    while work:
        x: int = work.pop()
        j: int = 0
        while j < len(frontiers[x]):
            y: int = frontiers[x][j]
            if y >= 0 and y < nb and in_phi[y] == 0:
                in_phi[y] = 1
                if queued[y] == 0:
                    queued[y] = 1
                    work.append(y)
            j += 1
    out: list[int] = []
    b: int = 0
    while b < nb:
        if in_phi[b] == 1 and b < len(live_in) and live_in[b] != 0:
            out.append(b)
        b += 1
    return out
