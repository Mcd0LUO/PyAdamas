# Shared CFG flow queries: dominators, natural loops and block liveness.
# Depends only on the structured IR model in ir_model.py.


def ir_dominators(pred: list[list[int]], reach: list[int]) -> list[list[int]]:
    # 64-bit compressed bitsets: dom[b] has bit d set when d dominates b.
    # Unreachable blocks have an empty set; block 0 starts as {0}.
    nb: int = len(reach)
    nw: int = (nb + 63) // 64
    tail: int = nb & 63
    dom: list[list[int]] = []
    b: int = 0
    while b < nb:
        w: list[int] = []
        if reach[b] == 1:
            w = [-1] * nw
            if tail != 0:
                w[nw - 1] = (1 << tail) - 1
        else:
            w = ir_zero_list(nw)
        dom.append(w)
        b += 1
    if nb == 0:
        return dom
    w0: list[int] = ir_zero_list(nw)
    w0[0] = 1
    dom[0] = w0
    changed: bool = True
    while changed:
        changed = False
        b = 1
        while b < nb:
            if reach[b] == 1:
                nd: list[int] = []
                first: bool = True
                k: int = 0
                while k < len(pred[b]):
                    p: int = pred[b][k]
                    if reach[p] == 1:
                        if first:
                            nd = dom[p][:]
                            first = False
                        else:
                            wi: int = 0
                            while wi < nw:
                                nd[wi] = nd[wi] & dom[p][wi]
                                wi += 1
                    k += 1
                if first:
                    nd = [-1] * nw
                    if tail != 0:
                        nd[nw - 1] = (1 << tail) - 1
                nd[b >> 6] = nd[b >> 6] | (1 << (b & 63))
                if nd != dom[b]:
                    dom[b] = nd
                    changed = True
            b += 1
    return dom


def ir_dominates(dom: list[list[int]], dominator: int, block: int) -> bool:
    if dominator < 0 or block < 0 or dominator >= len(dom) or block >= len(dom):
        return False
    w: list[int] = dom[block]
    wi: int = dominator >> 6
    if wi >= len(w):
        return False
    return ((w[wi] >> (dominator & 63)) & 1) != 0


def ir_add_latch(pred: list[list[int]], head: int, latch: int, body: list[int]) -> None:
    # Stop at the header and accumulate multiple latches without rewalking a body.
    body[head] = 1
    work: list[int] = [latch]
    while work:
        b: int = work.pop()
        if body[b] == 0:
            body[b] = 1
            for parent in pred[b]:
                work.append(parent)


def ir_natural_loops(succ: list[list[int]], pred: list[list[int]], reach: list[int],
                     dom: list[list[int]]) -> tuple[list[list[int]], int]:
    # For each back edge n -> h (h dominates n), the loop body is {h} plus
    # the reverse closure from n to h. bodies[h] is empty when h is not a loop
    # header; otherwise it is a 0/1 vector of length len(reach).
    nb: int = len(reach)
    bodies: list[list[int]] = []
    b: int = 0
    while b < nb:
        bodies.append([])
        b += 1
    found: int = 0
    n: int = 0
    while n < nb:
        if reach[n] == 1:
            k: int = 0
            while k < len(succ[n]):
                h: int = succ[n][k]
                if h >= 0 and h < nb and ir_dominates(dom, h, n):
                    body: list[int] = bodies[h]
                    if len(body) == 0:
                        body = ir_zero_list(nb)
                        bodies[h] = body
                    ir_add_latch(pred, h, n, body)
                    found = 1
                k += 1
        n += 1
    return (bodies, found)


class IRLiveness:
    def __init__(self, live_in: list[list[int]], live_out: list[list[int]]) -> None:
        self.live_in: list[list[int]] = live_in
        self.live_out: list[list[int]] = live_out


def ir_liveness(f: IRFunc, succ: list[list[int]]) -> IRLiveness:
    # Reverse dataflow over vregs: live_in = use | (live_out - def),
    # live_out = union of successor live_in. Public results are sorted lists.
    nb: int = len(f.blocks)
    nv: int = ir_func_vreg_count(f)
    nw: int = (nv + 63) // 64
    use: list[list[int]] = []
    defs: list[list[int]] = []
    live_in: list[list[int]] = []
    live_out: list[list[int]] = []
    b: int = 0
    while b < nb:
        use_b: list[int] = ir_zero_list(nw)
        def_b: list[int] = ir_zero_list(nw)
        insts: list[IRInst] = f.blocks[b].insts
        ii: int = 0
        while ii < len(insts):
            ins: IRInst = insts[ii]
            k: int = 0
            while k < len(ins.uses):
                r: int = ins.uses[k]
                if r >= 0 and r < nv:
                    wi: int = r >> 6
                    bit: int = 1 << (r & 63)
                    if (def_b[wi] & bit) == 0:
                        use_b[wi] = use_b[wi] | bit
                k += 1
            if ins.dst >= 0 and ins.dst < nv:
                def_b[ins.dst >> 6] = def_b[ins.dst >> 6] | (1 << (ins.dst & 63))
            ii += 1
        use.append(use_b)
        defs.append(def_b)
        live_in.append(ir_zero_list(nw))
        live_out.append(ir_zero_list(nw))
        b += 1
    changed: bool = True
    while changed:
        changed = False
        b = nb - 1
        while b >= 0:
            out_b: list[int] = ir_zero_list(nw)
            if b < len(succ):
                k = 0
                while k < len(succ[b]):
                    s: int = succ[b][k]
                    if s >= 0 and s < nb:
                        wi = 0
                        while wi < nw:
                            out_b[wi] = out_b[wi] | live_in[s][wi]
                            wi += 1
                    k += 1
            in_b: list[int] = ir_zero_list(nw)
            wi = 0
            while wi < nw:
                in_b[wi] = use[b][wi] | (out_b[wi] & ~defs[b][wi])
                wi += 1
            if out_b != live_out[b] or in_b != live_in[b]:
                live_out[b] = out_b
                live_in[b] = in_b
                changed = True
            b -= 1
    out_in: list[list[int]] = []
    out_out: list[list[int]] = []
    b = 0
    while b < nb:
        regs_in: list[int] = []
        regs_out: list[int] = []
        r = 0
        while r < nv:
            wi = r >> 6
            bit = 1 << (r & 63)
            if (live_in[b][wi] & bit) != 0:
                regs_in.append(r)
            if (live_out[b][wi] & bit) != 0:
                regs_out.append(r)
            r += 1
        out_in.append(regs_in)
        out_out.append(regs_out)
        b += 1
    return IRLiveness(out_in, out_out)
