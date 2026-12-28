# Fast in-memory IR loader and source scanner; must precede compiler.py.

# 1 uses fast in-memory IR loading/scanning; 0 falls back to parse_ir/parse_ir_source.
PC_IRFAST_ON: int = 1

IRF_NL: str = chr(10)
IRF_TAB: str = chr(9)



def irf_materialize(im: IrMod, idx: int) -> list[Block]:
    fn: IrFn = im.funcs[idx]
    if fn.wire != "":
        return irf_project_blocks(lower_packet_blocks(fn))
    return irf_blocks(fn)


def irf_project(text: str, op: str, dst: int, regs: list[int], data: IROperands,
                ty: str, line: int) -> Inst:
    # Diagnostic spelling is carried through for the assembler, never parsed.
    if op not in IR_ALL_OPS:
        fail("unsupported IR op: " + op)
    uses: list[int] = regs[:]
    slot: int = data.slot
    number: int = 0
    target: int = data.target
    func: int = -1
    if op == "const.str" or op == "const.big":
        slot = data.literal
    elif op in ("const.int", "struct.new", "struct.copy"):
        number = int(data.immediate)
    elif op == "const.float":
        number = f64_bits(data.immediate)
    elif op == "call.direct":
        func = data.function
    elif op in ("func.addr", "func.code"):
        target = data.function
    elif op == "call":
        number = uses[0]
    elif op == "vcall" or op == "vcall.static":
        number = data.method
        # vcall spells its receiver twice; the ABI only consumes the argument list.
        if op == "vcall":
            uses = uses[1:]
    elif op == "super.vcall":
        slot = data.method
        number = data.class_id
    elif op in ("obj.new", "class.addr"):
        number = data.class_id
    elif op == "import.module":
        number = data.module_id
    elif op == "gen.new":
        number = data.frame
    elif op in ("gen.await", "gen.yield"):
        number = data.state
    elif op.startswith("field."):
        number = data.offset
    elif op.startswith("cmp."):
        number = cmp_kind(op)
    elif op.startswith("bin."):
        number = bin_kind(op)
    elif op.startswith("un.") and op != "un.neg":
        number = un_kind(op)
    return Inst(text, op, dst, uses, data.global_id, slot, number, target, data.target2,
                data.symbol, func, ty, line, -1)


def irf_blocks(f: IrFn) -> list[Block]:
    return irf_project_blocks(f.blocks)


def irf_project_blocks(source: list[BBlk]) -> list[Block]:
    blocks: list[Block] = []
    bi: int = 0
    while bi < len(source):
        b: BBlk = source[bi]
        insts: list[Inst] = []
        ii: int = 0
        while ii < len(b.insts):
            r: Rec = b.insts[ii]
            # Note classification matching the text parser's typ/line fields.
            ntyp: str = ""
            if r.dst >= 0 and r.typ != "":
                ntyp = r.typ
            nline: int = 0
            if r.line > 0:
                nline = r.line
            rec_sync(r)
            insts.append(irf_project(r.text, r.op, r.dst, r.uses, r.operands, ntyp, nline))
            ii += 1
        blocks.append(Block(bi, b.name, insts))
        bi += 1
    return blocks


def irf_prepare_bodies(m: Module, im: IrMod, jobs: int) -> None:
    # Parent-side mark_env_funcs needs both the code reference and every
    # store in the referenced closure. Keep those whole functions eager.
    # Classless modules need complete type information for the entry stub.
    if len(m.cls_names) == 0 or jobs <= 1:
        idx: int = 0
        while idx < len(im.funcs):
            m.funcs[idx].blocks = irf_materialize(im, idx)
            idx += 1
        return
    eager: list[int] = [0] * len(im.funcs)
    i: int = 0
    for fn in im.funcs:
        weight: int = 8 + fn.wire_weight
        for b in fn.blocks:
            weight += len(b.insts)
            for r in b.insts:
                rec_sync(r)
                if r.op == "func.code":
                    callee: int = r.operands.function
                    if callee < 0 or callee >= len(im.funcs):
                        fail("func.code target out of range: f" + str(callee))
                    eager[i] = 1
                    eager[callee] = 1
                if m.types.tagged == 0 and r.op == "call.rt" and r.operands.symbol.startswith("pa_any_"):
                    eager[i] = 1
        m.span_weights.append(weight)
        i += 1
    i = 0
    while i < len(eager):
        if eager[i] == 1:
            m.funcs[i].blocks = irf_materialize(im, i)
        i += 1




def irf_skip_ws(s: str, i: int) -> int:
    # Skip spaces and tabs (matches split_ws whitespace, excluding newlines).
    while i < len(s) and (s[i] == " " or s[i] == IRF_TAB):
        i += 1
    return i


def irf_trim_ws(s: str) -> str:
    # Strip leading/trailing spaces and tabs only.
    i: int = 0
    if s != "" and (s[0] == " " or s[0] == IRF_TAB):
        i = irf_skip_ws(s, 0)
    if i >= len(s):
        return ""
    j: int = len(s)
    while j > i and (s[j - 1] == " " or s[j - 1] == IRF_TAB):
        j -= 1
    return s[i:j]


def irf_join_toks(s: str) -> str:
    # Fold whitespace in global types to match " ".join(tokens[4:]) from text parsing.
    toks: list[str] = s.split()
    return " ".join(toks)


def irf_call_args(txt: str) -> list[int]:
    # Fast equivalent of parse_call_args using str.split.
    res: list[int] = []
    if txt == "":
        return res
    # Single-argument fast path (no whitespace or comma) avoids extra list allocations.
    if txt.find(" ") < 0 and txt.find(",") < 0:
        res.append(parse_vreg(txt))
        return res
    segs: list[str] = txt.split(",")
    si: int = 0
    while si < len(segs):
        toks: list[str] = segs[si].split()
        ti: int = 0
        while ti < len(toks):
            res.append(parse_vreg(toks[ti]))
            ti += 1
        si += 1
    return res


def irf_two_vregs(args: str) -> list[int]:
    # Two-operand bin/cmp form: "%a, %b".
    c: int = args.find(",")
    if c < 0:
        fail("bad binary operands: " + args)
    res: list[int] = []
    res.append(parse_vreg(args[:c]))
    res.append(parse_vreg(irf_trim_ws(args[c + 1:])))
    return res


# Fast equivalent of parse_inst: find " = " once, dispatch op by first char,
# and parse notes inline without intermediate lists.
def irf_index_set_store(raw: str, typ: str, line: int) -> Inst:
    # index.set / index.set.unchecked place '=' inside operands with no def prefix.
    if raw.startswith("index.set "):
        r2: str = raw[10:]
        lb: int = r2.find("[")
        rb: int = r2.find("]")
        if lb < 0 or rb < 0:
            fail("bad index.set: " + raw)
        val: int = -1
        eq2: int = r2.find(" = ")
        if eq2 >= 0:
            val = parse_vreg(r2[eq2 + 3:])
        uses2: list[int] = []
        uses2.append(parse_vreg(r2[:lb]))
        uses2.append(parse_vreg(r2[lb + 1:rb]))
        uses2.append(val)
        return Inst(raw, "index.set", -1, uses2, -1, -1, 0, -1, -1, "", -1, typ, line, -1)
    if raw.startswith("index.set.unchecked "):
        r2u: str = raw[20:]
        lbu: int = r2u.find("[")
        rbu: int = r2u.find("]")
        if lbu < 0 or rbu < 0:
            fail("bad index.set.unchecked: " + raw)
        valu: int = -1
        equ: int = r2u.find(" = ")
        if equ >= 0:
            valu = parse_vreg(r2u[equ + 3:])
        usesu: list[int] = []
        usesu.append(parse_vreg(r2u[:lbu]))
        usesu.append(parse_vreg(r2u[lbu + 1:rbu]))
        usesu.append(valu)
        return Inst(raw, "index.set.unchecked", -1, usesu, -1, -1, 0, -1, -1, "", -1, typ, line, -1)
    fail("bad index.set: " + raw)
    return Inst(raw, "index.set", -1, [], -1, -1, 0, -1, -1, "", -1, typ, line, -1)


def irf_field_set_store(raw: str, typ: str, line: int, plen: int) -> Inst:
    # 'field.set[124] %base+off = %v' places '=' in the middle (no generic dst prefix).
    f2: str = raw[plen:]
    eqf: int = f2.find(" = ")
    if eqf < 0:
        fail("bad " + raw[0:plen - 1] + ": " + raw)
    lhs: str = f2[:eqf]
    plf: int = lhs.find("+")
    if plf < 0:
        fail("bad " + raw[0:plen - 1] + ": " + raw)
    usesf: list[int] = []
    usesf.append(parse_vreg(lhs[:plf]))
    usesf.append(parse_vreg(f2[eqf + 3:]))
    return Inst(raw, raw[0:plen - 1], -1, usesf, -1, -1, int(lhs[plf + 1:]), -1, -1,
                "", -1, typ, line, -1)


def irf_inst(raw: str, typ: str, line: int) -> Inst:
    # Inspect first character once to short-circuit rare forms.
    c0: str = raw[0]
    if c0 == "i":
        if raw.startswith("index.set ") or raw.startswith("index.set.unchecked "):
            return irf_index_set_store(raw, typ, line)
    elif c0 == "p":
        # ptr.store places '=' after operands with no def prefix.
        opn3: str = ""
        plen3: int = 0
        if raw.startswith("ptr.store "):
            opn3 = "ptr.store"
            plen3 = 10
        elif raw.startswith("ptr.store1 "):
            opn3 = "ptr.store1"
            plen3 = 11
        elif raw.startswith("ptr.store2 "):
            opn3 = "ptr.store2"
            plen3 = 11
        elif raw.startswith("ptr.store4 "):
            opn3 = "ptr.store4"
            plen3 = 11
        elif raw.startswith("ptr.store4f "):
            opn3 = "ptr.store4f"
            plen3 = 12
        if opn3 != "":
            r3p: str = raw[plen3:]
            lbp: int = r3p.find("[")
            rbp: int = r3p.find("]")
            eqp: int = r3p.find(" = ")
            if lbp < 0 or rbp < 0 or eqp < 0:
                fail("bad " + opn3 + ": " + raw)
            usesp: list[int] = []
            usesp.append(parse_vreg(r3p[:lbp]))
            usesp.append(parse_vreg(r3p[lbp + 1:rbp]))
            usesp.append(parse_vreg(r3p[eqp + 3:]))
            return Inst(raw, opn3, -1, usesp, -1, -1, 0, -1, -1, "", -1, typ, line, -1)
    elif c0 == "f":
        if raw.startswith("field.set "):
            return irf_field_set_store(raw, typ, line, 10)
        if raw.startswith("field.set1 ") or raw.startswith("field.set2 ") or raw.startswith("field.set4 "):
            return irf_field_set_store(raw, typ, line, 11)
        if raw.startswith("field.set4f "):
            return irf_field_set_store(raw, typ, line, 12)
    # Split def prefix ("%N = " / "_ = ") at the first space; fail closed on non-canonical layout.
    sp1: int = raw.find(" ")
    dst: int = -1
    body: str = raw
    if sp1 >= 0 and sp1 + 2 < len(raw) and raw[sp1 + 1] == "=" and raw[sp1 + 2] == " ":
        if sp1 > 1 and c0 == "%":
            dst = int(raw[1:sp1])
        body = raw[sp1 + 3:]
    op: str = ""
    args: str = ""
    sp2: int = body.find(" ")
    if sp2 < 0:
        op = body
    else:
        op = body[:sp2]
        args = body[sp2 + 1:]
    if op == "":
        fail("empty instruction: " + raw)
    uses: list[int] = []
    gidx: int = -1
    sidx: int = -1
    ival: int = 0
    tgt: int = -1
    tgt2: int = -1
    rt: str = ""
    func: int = -1
    # Check first char before slicing list.new/tuple.new to avoid overhead on hot ops.
    bc0: str = body[0]
    if bc0 in ("l", "t"):
        opn: str = ""
        if bc0 == "l" and body[0:8] == "list.new":
            opn = "list.new"
        elif bc0 == "t" and body[0:9] == "tuple.new":
            opn = "tuple.new"
        if opn != "":
            lb2: int = body.find("{")
            rb2: int = body.find("}")
            if lb2 < 0 or rb2 < 0:
                fail("bad list.new: " + raw)
            inner: str = irf_trim_ws(body[lb2 + 1:rb2])
            if inner != "":
                parts: list[str] = inner.split(",")
                pi: int = 0
                while pi < len(parts):
                    uses.append(parse_vreg(irf_trim_ws(parts[pi])))
                    pi += 1
            return Inst(raw, opn, dst, uses, -1, -1, 0, -1, -1, "", -1, typ, line, -1)
    oc: str = op[0]
    if oc == "l":
        if op == "load.slot":
            sidx = int(args[1:])
        elif op == "load.global":
            gidx = int(args[1:])
        elif op == "load.extern":
            # C global load: "load.extern vN".
            gidx = int(args[1:])
        elif op == "len":
            uses.append(parse_vreg(args))
        else:
            fail("unsupported IR op: " + body)
    elif oc == "c":
        if op == "call.rt" or op == "call.extern":
            q: int = args.find("(")
            if q < 0:
                fail("bad call.rt: " + raw)
            rt = args[:q]
            # Locate closing paren directly in args; skip arg parsing for empty "f()".
            i2: int = args.find(")", q + 1)
            if i2 == q + 1:
                uses = []
            elif i2 < 0:
                uses = irf_call_args(args[q + 1:])
            else:
                uses = irf_call_args(args[q + 1:i2])
        elif op == "const.int":
            ival = int(args)
        elif op == "const.str":
            sidx = int(args[1:])
        elif op == "call.direct":
            q3: int = args.find("(")
            if q3 < 0:
                fail("bad call.direct: " + raw)
            func = int(args[1:q3])
            argtxt3: str = args[q3 + 1:]
            i3: int = argtxt3.find(")")
            if i3 >= 0:
                argtxt3 = argtxt3[:i3]
            uses = irf_call_args(argtxt3)
        elif op == "call":
            q7: int = args.find("(")
            if q7 < 0:
                fail("bad call: " + raw)
            callee: int = parse_vreg(args[:q7])
            argtxt7: str = args[q7 + 1:]
            i7: int = argtxt7.find(")")
            if i7 >= 0:
                argtxt7 = argtxt7[:i7]
            uses.append(callee)
            arg_uses: list[int] = irf_call_args(argtxt7)
            j7: int = 0
            while j7 < len(arg_uses):
                uses.append(arg_uses[j7])
                j7 += 1
            ival = callee
        elif op == "const.big":
            sidx = int(args[1:])
        elif op == "const.float":
            ival = f64_bits(args)
        elif op == "const.none":
            ival = 0
        elif op == "convert":
            uses.append(parse_vreg(args))
        elif op == "class.addr":
            ival = int(args[1:])
        elif op == "class.extaddr":
            rt = args
        elif cmp_kind(op) >= 0:
            ival = cmp_kind(op)
            uses = irf_two_vregs(args)
        else:
            fail("unsupported IR op: " + body)
    elif oc == "s":
        if op == "struct.new":
            ival = int(args)
        elif op == "struct.copy":
            csc: int = args.find(",")
            if csc < 0:
                fail("bad struct.copy: " + raw)
            uses.append(parse_vreg(irf_trim_ws(args[:csc])))
            ival = int(irf_trim_ws(args[csc + 1:]))
        elif op[0:6] == "super[":
            # '%d = super[cid] %self[slot](%self, %a...)' (only bracketed non-def form).
            lb8: int = op.find("[")
            rb8: int = op.find("]")
            if lb8 < 0 or rb8 < 0:
                fail("bad super: " + raw)
            ival = int(op[lb8 + 1:rb8])
            lb9: int = args.find("[")
            rb9: int = args.find("]")
            if lb9 < 0 or rb9 < 0:
                fail("bad super: " + raw)
            sidx = int(args[lb9 + 1:rb9])
            q8: int = args.find("(")
            if q8 < 0:
                fail("bad super: " + raw)
            argtxt8: str = args[q8 + 1:]
            i8: int = argtxt8.find(")")
            if i8 >= 0:
                argtxt8 = argtxt8[:i8]
            uses.append(parse_vreg(args[:lb9]))
            arg8: list[int] = irf_call_args(argtxt8)
            j8: int = 0
            while j8 < len(arg8):
                uses.append(arg8[j8])
                j8 += 1
            op = "super.vcall"
        elif op == "store.slot":
            c1: int = args.find(",")
            if c1 < 0:
                fail("bad store.slot: " + raw)
            sidx = int(strip_comma(args[:c1])[1:])
            uses.append(parse_vreg(irf_trim_ws(args[c1 + 1:])))
        elif op == "store.global":
            c2: int = args.find(",")
            if c2 < 0:
                fail("bad store.global: " + raw)
            gidx = int(strip_comma(args[:c2])[1:])
            uses.append(parse_vreg(irf_trim_ws(args[c2 + 1:])))
        elif op == "store.extern":
            # C global store: "store.extern vN, %a".
            c3: int = args.find(",")
            if c3 < 0:
                fail("bad store.extern: " + raw)
            gidx = int(strip_comma(args[:c3])[1:])
            uses.append(parse_vreg(irf_trim_ws(args[c3 + 1:])))
        elif op == "slot.addr":
            sidx = int(args[1:])
        elif op == "setjmp":
            uses.append(parse_vreg(args))
        else:
            fail("unsupported IR op: " + body)
    elif oc == "b":
        if op == "branch":
            b1: int = args.find(",")
            b2: int = args.find(",", b1 + 1)
            if b1 < 0 or b2 < 0:
                fail("bad branch: " + raw)
            uses.append(parse_vreg(irf_trim_ws(args[:b1])))
            tgt = parse_block_ref(irf_trim_ws(args[b1 + 1:b2]))
            tgt2 = parse_block_ref(irf_trim_ws(args[b2 + 1:]))
        else:
            ival = bin_kind(op)
            if ival < 0:
                fail("unsupported IR op: " + body)
            uses = irf_two_vregs(args)
    elif oc == "f":
        if (op == "field.get" or op == "field.get1" or op == "field.get1s" or
                op == "field.get2" or op == "field.get2s" or
                op == "field.get4" or op == "field.get4u" or
                op == "field.get4f" or op == "field.addr"):
            pl: int = args.find("+")
            if pl < 0:
                fail("bad field.get: " + raw)
            uses.append(parse_vreg(args[:pl]))
            ival = int(args[pl + 1:])
        elif op == "func.addr" or op == "func.code":
            tgt = int(args[1:])
        elif op == "field.set":
            pl2: int = args.find("+")
            if pl2 < 0:
                fail("bad field.set: " + raw)
            uses.append(parse_vreg(args[:pl2]))
            ival = int(args[pl2 + 1:])
            feq: int = args.find(" = ")
            if feq < 0:
                fail("bad field.set: " + raw)
            uses.append(parse_vreg(args[feq + 3:]))
        else:
            fail("unsupported IR op: " + body)
    elif oc == "j":
        if op == "jump":
            tgt = parse_block_ref(args)
        else:
            fail("unsupported IR op: " + body)
    elif oc == "i":
        if op == "index.get" or op == "index.get.unchecked":
            lb3: int = args.find("[")
            rb3: int = args.find("]")
            if lb3 < 0 or rb3 < 0:
                fail("bad index.get: " + raw)
            uses.append(parse_vreg(args[:lb3]))
            uses.append(parse_vreg(args[lb3 + 1:rb3]))
        elif op == "import.module":
            ival = int(args[1:])
        else:
            fail("unsupported IR op: " + body)
    elif oc == "p":
        if op == "ptr.load" or op == "ptr.load4f":
            lbp2: int = args.find("[")
            rbp2: int = args.find("]")
            if lbp2 < 0 or rbp2 < 0:
                fail("bad " + op + ": " + raw)
            uses.append(parse_vreg(args[:lbp2]))
            uses.append(parse_vreg(args[lbp2 + 1:rbp2]))
        else:
            fail("unsupported IR op: " + body)
    elif oc == "g":
        if op == "gen.new":
            ival = int(args[1:])
        elif op == "gen.set":
            gc1: int = args.find(",")
            gc2: int = args.find(",", gc1 + 1)
            if gc1 < 0 or gc2 < 0:
                fail("bad gen.set: " + raw)
            uses.append(parse_vreg(irf_trim_ws(args[:gc1])))
            sidx = int(strip_comma(irf_trim_ws(args[gc1 + 1:gc2]))[1:])
            uses.append(parse_vreg(irf_trim_ws(args[gc2 + 1:])))
        elif op == "gen.await" or op == "gen.yield":
            ga: int = args.find(",")
            if ga < 0:
                fail("bad " + op + ": " + raw)
            uses.append(parse_vreg(irf_trim_ws(args[:ga])))
            st2: str = irf_trim_ws(args[ga + 1:])
            eq2g: int = st2.find("=")
            if eq2g >= 0:
                ival = int(st2[eq2g + 1:])
        elif op == "gen.done":
            if args != "":
                uses.append(parse_vreg(args))
        elif op == "gen.state" or op == "gen.closing" or op == "gen.exc" or op == "gen.sent" or op == "gen.take.exc":
            pass
        elif op == "gen.rethrow":
            pass
        else:
            fail("unsupported IR op: " + body)
    elif oc == "u":
        if op == "un.neg":
            uses.append(parse_vreg(args))
        elif un_kind(op) >= 0:
            ival = un_kind(op)
            uses.append(parse_vreg(args))
        else:
            fail("unsupported IR op: " + body)
    elif oc == "e":
        if op == "eh.begin" or op == "eh.end" or op == "eh.landing.pad":
            pass
        else:
            fail("unsupported IR op: " + body)
    elif oc == "m":
        if op == "mov":
            uses.append(parse_vreg(args))
        else:
            fail("unsupported IR op: " + body)
    elif oc == "o":
        if op == "obj.new":
            ival = int(args[1:])
        else:
            fail("unsupported IR op: " + body)
    elif oc == "r":
        if op == "return":
            if args != "none":
                uses.append(parse_vreg(args))
        else:
            fail("unsupported IR op: " + body)
    elif oc == "v":
        if op == "vcall.static":
            # 'vcall.static %self[slot](%a...)' (self is used only for vtable lookup).
            lba: int = args.find("[")
            rba: int = args.find("]")
            if lba < 0 or rba < 0:
                fail("bad vcall.static: " + raw)
            ival = int(args[lba + 1:rba])
            qa: int = args.find("(", rba + 1)
            if qa < 0:
                fail("bad vcall.static: " + raw)
            uses.append(parse_vreg(irf_trim_ws(args[:lba])))
            atxta: str = args[qa + 1:]
            ia: int = atxta.find(")")
            if ia >= 0:
                atxta = atxta[:ia]
            argva: list[int] = irf_call_args(atxta)
            ja: int = 0
            while ja < len(argva):
                uses.append(argva[ja])
                ja += 1
        elif op == "vcall":
            lb6: int = args.find("[")
            rb6: int = args.find("]")
            if lb6 < 0 or rb6 < 0:
                fail("bad vcall: " + raw)
            ival = int(args[lb6 + 1:rb6])
            q6: int = args.find("(", rb6 + 1)
            if q6 < 0:
                fail("bad vcall: " + raw)
            argtxt6: str = args[q6 + 1:]
            i6: int = argtxt6.find(")")
            if i6 >= 0:
                argtxt6 = argtxt6[:i6]
            uses = irf_call_args(argtxt6)
        else:
            fail("unsupported IR op: " + body)
    else:
        fail("unsupported IR op: " + body)
    return Inst(raw, op, dst, uses, gidx, sidx, ival, tgt, tgt2, rt, func, typ, line, -1)


def irf_slots(rest3: str) -> list[str]:
    # Parse 's0=int s1=list[int] ...' respecting types with spaces; fast-path when no '[', '(', '|'.
    out: list[str] = []
    if rest3.find("[") < 0 and rest3.find("(") < 0 and rest3.find("|") < 0:
        toks: list[str] = rest3.split()
        ti: int = 0
        while ti < len(toks):
            t: str = toks[ti]
            eqp: int = t.find("=")
            if eqp < 2 or t[0] != "s":
                fail("bad slot decl at: " + t)
            kd: int = 1
            while kd < eqp:
                if t[kd] < "0" or t[kd] > "9":
                    fail("bad slot decl at: " + t)
                kd += 1
            ss: int = int(t[1:eqp])
            if len(out) != ss:
                fail("non-contiguous slot decl: " + t[:eqp])
            out.append(t[eqp + 1:])
            ti += 1
        return out
    i: int = 0
    n: int = len(rest3)
    while i < n:
        i = irf_skip_ws(rest3, i)
        if i >= n:
            break
        if rest3[i] != "s":
            fail("bad slot decl at: " + rest3[i:])
        j: int = i + 1
        while j < n and rest3[j] >= "0" and rest3[j] <= "9":
            j += 1
        if j >= n or rest3[j] != "=":
            fail("bad slot decl: " + rest3[i:])
        ss2: int = int(rest3[i + 1:j])
        if len(out) != ss2:
            fail("non-contiguous slot decl: " + rest3[i:j])
        j += 1
        depth: int = 0
        k: int = j
        while k < n:
            c: str = rest3[k]
            if c == "[":
                depth += 1
            elif c == "]":
                depth -= 1
            if depth == 0 and c == " ":
                k2: int = k + 1
                if k2 < n and rest3[k2] == "s":
                    e: int = k2 + 1
                    while e < n and rest3[e] >= "0" and rest3[e] <= "9":
                        e += 1
                    if e < n and rest3[e] == "=":
                        break
            k += 1
        out.append(rest3[j:k])
        i = k
    return out


def irf_inst_line(cl: str) -> Inst:
    # Parse one indented instruction line (note + instruction).
    tp: int = cl.find("  ; ")
    if tp < 0:
        return irf_inst(cl[2:], "", 0)
    # Handle the common "@line" and "type @line" notes without intermediate slicing.
    n0: int = tp + 4
    if len(cl) > n0 + 1 and cl[n0] == "@":
        return irf_inst(cl[2:tp], "", int(cl[n0 + 1:]))
    note: str = cl[n0:]
    at: int = note.rfind(" @")
    if at > 0:
        return irf_inst(cl[2:tp], note[:at], int(note[at + 2:]))
    return irf_inst(cl[2:tp], note, 0)


def irf_load_module(text: str) -> Module:
    # Fast in-memory equivalent of parse_ir (the .ir file is still written for diagnostics).
    lines: list[str] = text.split(IRF_NL)
    globals_: list[str] = []
    globals_tys: list[str] = []
    strings: list[str] = []
    pubs: list[int] = []
    target: OutputPlan = OutputPlan()
    funcs: list[Func] = []
    cls_names: list[str] = []
    cls_nfields: list[int] = []
    cls_vtables: list[list[int]] = []
    i: int = 0
    while i < len(lines):
        ln: str = lines[i]
        if ln == "" or ln[0] == ";":
            i += 1
            continue
        c0: str = ln[0]
        if c0 == "c" and len(ln) > 6 and ln.startswith("class "):
            rest: str = ln[6:]
            sp: int = rest.find(" ")
            if sp < 0:
                fail("bad class line: " + ln)
            r2: str = rest[sp + 1:]
            p: int = r2.find(" (")
            if p < 0:
                fail("bad class line: " + ln)
            cname: str = r2[:p]
            tail: str = r2[p + 2:]
            fsp: int = tail.find(" fields, vtable:")
            if fsp < 0:
                fail("bad class line: " + ln)
            nfields: int = int(tail[:fsp])
            vtt: str = tail[fsp + 16:]
            if len(vtt) > 0 and vtt[len(vtt) - 1] == ")":
                vtt = vtt[:len(vtt) - 1]
            vtabs: list[int] = []
            vtoks: list[str] = vtt.split()
            k: int = 0
            while k < len(vtoks):
                vtabs.append(int(vtoks[k][1:]))
                k += 1
            cls_names.append(cname)
            cls_nfields.append(nfields)
            cls_vtables.append(vtabs)
            i += 1
            continue
        if c0 == "g" and len(ln) > 7 and ln.startswith("global "):
            toks: list[str] = ln.split()
            if len(toks) < 5:
                fail("bad global line: " + ln)
            globals_.append(toks[2])
            gty_s: str = ""
            j5: int = 4
            while j5 < len(toks):
                if j5 > 4:
                    gty_s += " "
                gty_s += toks[j5]
                j5 += 1
            globals_tys.append(gty_s)
            i += 1
            continue
        if c0 == "s" and len(ln) > 7 and ln.startswith("string "):
            r: list[str] = parse_string_line(ln)
            strings.append(r[0])
            pubs.append(int(r[1]))
            i += 1
            continue
        if c0 == "f" and len(ln) > 5 and ln.startswith("func "):
            # Header checks match parse_ir (inlined to avoid mixed return types).
            hrest: str = ln[5:]
            hsp: int = hrest.find(" ")
            if hsp < 0 or hrest[0] != "f":
                fail("bad func line: " + ln)
            fidx: int = int(hrest[1:hsp])
            hrest2: str = hrest[hsp + 1:]
            hq1: int = hrest2.find("(")
            if hq1 < 0:
                fail("bad func line: " + ln)
            irname: str = hrest2[:hq1]
            # Match parameter-list closing paren by depth so func(int, int) -> int types do not truncate.
            hq2: int = hq1 + 1
            hpd: int = 1
            while hq2 < len(hrest2):
                hpc: str = hrest2[hq2]
                if hpc == "(":
                    hpd += 1
                elif hpc == ")":
                    hpd -= 1
                    if hpd == 0:
                        break
                hq2 += 1
            if hq2 < 0:
                fail("bad func line: " + ln)
            params: list[Param] = parse_params(hrest2[hq1 + 1:hq2])
            htail: str = hrest2[hq2 + 1:]
            har: int = htail.find("-> ")
            if har < 0:
                fail("bad func line: " + ln)
            ret: str = strip_end(htail[har + 3:], " {")
            i += 1
            if i >= len(lines):
                fail("truncated func")
            sl: str = lines[i]
            st: str = sl
            while st != "" and st[0] == " ":
                st = st[1:]
            srest: str = ""
            if st == "slots:":
                srest = ""
            elif len(st) > 6 and st[0:6] == "slots:":
                srest = st[6:]
            else:
                fail("expected slots line: " + sl)
            slot_ty: list[str] = irf_slots(srest)
            i += 1
            blocks: list[Block] = []
            # Cache current block's inst list; empty-block errors are caught by len(blocks) == 0 below.
            cur: list[Inst] = []
            while i < len(lines):
                cl: str = lines[i]
                if cl == "}":
                    i += 1
                    break
                if len(cl) > 2 and cl[0] == "b" and cl[1] == "b":
                    colon: int = cl.find(":")
                    if colon < 0:
                        fail("bad block line: " + cl)
                    btoks: list[str] = cl[2:colon].split()
                    if not btoks:
                        fail("bad block line: " + cl)
                    bnum: int = int(btoks[0])
                    bname: str = ""
                    p1: int = cl.find("(")
                    p2: int = cl.find(")")
                    if p1 >= 0 and p2 > p1:
                        bname = cl[p1 + 1:p2]
                    blocks.append(Block(bnum, bname, []))
                    cur = blocks[len(blocks) - 1].insts
                    i += 1
                    continue
                if len(cl) > 3 and cl[0] == " " and cl[1] == " " and cl[2] != " ":
                    if not blocks:
                        fail("instruction outside block")
                    cur.append(irf_inst_line(cl))
                    i += 1
                    continue
                fail("unexpected IR line: " + cl)
            funcs.append(Func(fidx, irname, ret, params, slot_ty, blocks, target))
            continue
        i += 1
    target.types.local = cls_names
    m: Module = Module(globals_, strings, pubs, funcs, target)
    m.global_tys = globals_tys
    m.cls_nfields = cls_nfields
    m.cls_vtables = cls_vtables
    return m

# Header and body are separate so workers can materialize functions on demand.
def irf_module_header(im: IrMod) -> Module:
    globals_: list[str] = []
    globals_tys: list[str] = []
    i: int = 0
    while i < len(im.globals_n):
        globals_.append(im.globals_n[i])
        globals_tys.append(irf_join_toks(im.globals_t[i]))
        i += 1
    strings: list[str] = []
    pubs: list[int] = []
    i = 0
    while i < len(im.strings):
        strings.append(im.strings[i])
        pubs.append(pool_pub_len(im, i))
        i += 1
    target: OutputPlan = OutputPlan()
    funcs: list[Func] = []
    fi: int = 0
    while fi < len(im.funcs):
        f: IrFn = im.funcs[fi]
        params: list[Param] = []
        pi: int = 0
        while pi < len(f.params):
            params.append(Param(f.params[pi], f.param_ty[pi]))
            pi += 1
        slot_ty: list[str] = f.slot_ty[:]
        blocks: list[Block] = []
        funcs.append(Func(fi, f.label, f.ret, params, slot_ty, blocks, target))
        fi += 1
    m: Module = Module(globals_, strings, pubs, funcs, target)
    target.types.tagged = im.facts.type_tags
    m.global_tys = globals_tys
    for layout in im.facts.classes:
        m.cls_names.append(layout.name)
        m.cls_nfields.append(layout.field_count)
        m.cls_vtables.append(layout.vtable[:])
    return m


def irf_from_lower(im: IrMod) -> Module:
    # Keep the standalone IR handoff API fully decoded.
    m: Module = irf_module_header(im)
    i: int = 0
    while i < len(im.funcs):
        m.funcs[i].blocks = irf_blocks(im.funcs[i])
        i += 1
    return m


# Preserve source order and copy mutable arrays before running any pass.
def irf_opt_input(im: IrMod) -> IRModule:
    m: IRModule = IRModule()
    m.hdr_globals = len(im.globals_n)
    i: int = 0
    while i < m.hdr_globals:
        m.globals.append(IRGlobal(im.globals_n[i], im.globals_t[i]))
        i += 1
    i = 0
    while i < len(im.strings):
        m.strings.append(IRString(im.strings[i], pool_pub_len(im, i)))
        i += 1
    for layout in im.facts.classes:
        m.classes.append(IRClass(len(m.classes), layout.name, layout.field_count, layout.vtable[:]))
    for f in im.funcs:
        params: list[IRParam] = []
        i = 0
        while i < len(f.params):
            params.append(IRParam(f.params[i], f.param_ty[i]))
            i += 1
        blocks: list[IRBlock] = []
        for b in f.blocks:
            insts: list[IRInst] = []
            for r in b.insts:
                rec_sync(r)
                if r.op not in IR_ALL_OPS:
                    fail("unsupported IR op: " + r.op)
                ins: IRInst = IRInst()
                ins.op = r.op
                ins.args = r.args
                ins.dst = r.dst
                ins.dash = r.dash
                ins.uses = r.uses[:]
                ins.operands = r.operands.copy()
                if r.dst >= 0:
                    ins.typ = r.typ
                if r.line > 0:
                    ins.line = r.line
                insts.append(ins)
            blocks.append(IRBlock(len(blocks), b.name, insts))
        m.funcs.append(IRFunc(len(m.funcs), f.label, f.ret, params, f.slot_ty[:], blocks))
    return m


def irf_optimize(ctx: ModuleContext, im: IrMod, text: str) -> str:
    # Only the driver attaches non-text metadata. Parsing arbitrary text must
    # never pick up a previous compilation's vreg bounds or closure flags.
    m: IRModule = irf_opt_input(im) if ctx.transfer == PC_OPTIMIZED else ir_parse_text(text)
    ir_apply_opt_meta(m, im.facts, im.str_bytes)
    m.scalar_enabled = target_spec(ctx.build.target).abi.arch == "x86_64"
    if ctx.language_gaps == 1:
        for fn0 in m.funcs:
            for block0 in fn0.blocks:
                for inst0 in block0.insts:
                    if inst0.op == "call.rt" and inst0.operands.symbol == "pa_exc_info":
                        m.observable_frames = 1
    m.dump_dir = ctx.dump_dir
    m.pass_trace = ctx.pass_trace
    m.pass_limit = ctx.pass_limit
    if ctx.dump_dir:
        pc_snapshot(ctx, "input.ir", ir_emit_text(m))
    try:
        if opt_run_module(m, ctx.build.passes, ctx.build.strict, ctx.build.report):
            ctx.origins = ir_collect_origins(m)
    except ValueError:
        if m.pass_phase and not m.pass_phase.startswith("running "):
            ctx.diagnostic.enter("verify", "E3001", "Inspect the IR " + m.pass_phase + ".")
        elif m.pass_phase:
            ctx.diagnostic.hint = "Failure while " + m.pass_phase + "; replay the previous pass prefix."
        raise
    if ctx.dump_dir:
        pc_snapshot(ctx, "optimized.ir", ir_emit_text(m))
    ctx.opt_summary = opt_report(ctx.build.passes, m.stats)
    # Keep the sparse tail even when the optimized IR itself travels as text.
    for fn in m.funcs:
        ctx.inlined.append(fn.inlined)
    if ctx.transfer == PC_OPTIMIZED:
        ctx.optimized.append(m)
        return ""
    return ir_emit_text(m)



def irf_opt_output(ir: IRModule) -> Module:
    names: list[str] = []
    types: list[str] = []
    strings: list[str] = []
    pubs: list[int] = []
    target: OutputPlan = OutputPlan()
    funcs: list[Func] = []
    for g in ir.globals:
        names.append(g.name)
        types.append(irf_join_toks(g.ty))
    for s in ir.strings:
        strings.append(s.text)
        pubs.append(s.pub)
    for f in ir.funcs:
        params: list[Param] = []
        for p in f.params:
            params.append(Param(p.slot, p.ty))
        blocks: list[Block] = []
        for b in f.blocks:
            insts: list[Inst] = []
            for ins in b.insts:
                ty: str = ins.typ if ins.dst >= 0 else ""
                insts.append(irf_project(ir_inst_render(ins), ins.op, ins.dst, ins.uses,
                                         ins.operands, ty, ins.line))
            # Layout and rotations can leave stale .number fields. The
            # canonical emitter always numbers blocks and functions by order.
            blocks.append(Block(len(blocks), b.name, insts))
        funcs.append(Func(len(funcs), f.label, f.ret, params, f.slot_tys[:], blocks, target))
    m: Module = Module(names, strings, pubs, funcs, target)
    m.global_tys = types
    for c in ir.classes:
        m.cls_names.append(c.name)
        m.cls_nfields.append(c.nfields)
        m.cls_vtables.append(c.vtable[:])
    return m


# Bind module-owned inputs once for text, lowered and optimized IR alike.
def pc_bind_backend(ctx: ModuleContext, im: IrMod, m: Module) -> None:
    bind_output_plan(m.plan, im.identity, ctx.build.opt2, ctx.build.link_closure)
    bind_output_plan_target(m.plan, ctx.build.target)
    m.plan.policy = im.policy
    m.types.boxed_optionals = im.policy.dynamic_values
    facts: LoweringFacts = im.facts
    if len(m.funcs) != len(facts.frames):
        raise ValueError("backend function count does not match lowering result")
    if len(ctx.inlined) != 0 and len(ctx.inlined) != len(m.funcs):
        raise ValueError("inline metadata does not match backend functions")
    for fi in range(len(m.funcs)):
        m.funcs[fi].frame = facts.frames[fi]
        if len(ctx.inlined) > 0:
            m.funcs[fi].inlined = ctx.inlined[fi]
    m.layouts = facts.classes
    target_bind_facts(m.types, facts)
    if ctx.build.passes != "":
        m.env_slots = facts.env_slots
    m.debug_origins = ctx.origins
    m.bigs = im.bigs
    m.imports = facts.imports
    m.handler_flags = facts.handlers
    m.dyn_box_sites = facts.dyn_box_sites
    m.extern_vars = facts.extern_vars
    m.gen_meta = im.gen_meta
    m.gen_flags = facts.gen_flags




def ir_handoff_take(ctx: ModuleContext, im: IrMod, irtxt: str, irpath: str) -> Module:
    if ctx.transfer == PC_OPTIMIZED:
        return irf_opt_output(ctx.optimized.pop())
    if ctx.transfer == PC_LOWERED:
        return irf_module_header(im)
    if PC_IRFAST_ON == 1:
        return irf_load_module(irtxt)
    return parse_ir(irpath)


def irf_scan_src(text: str) -> Src:
    # Fast source scan: extracts only defnames/deflines (debug line table) and cls_names
    # (for class count/order validation against lower's CLASSES).
    # Detailed class field/method scanning is overwritten by CLASSES and skipped here.
    lines: list[str] = text.split(IRF_NL)
    names: list[str] = []
    nums: list[int] = []
    cnames: list[str] = []
    i: int = 0
    while i < len(lines):
        ln: str = lines[i]
        if len(ln) > 4 and ln.startswith("def "):
            p: int = ln.find("(")
            if p < 0:
                p = len(ln)
            names.append(ln[4:p])
            nums.append(i + 1)
        if ln.find("class ") >= 0:
            ln = irf_trim_ws(ln)
        if len(ln) > 6 and ln.startswith("class ") and ln[6] != " ":
            hdr0: str = ln[6:]
            p0: int = hdr0.find("(")
            if p0 < 0:
                p0 = len(hdr0)
            nm0: str = irf_trim_ws(hdr0[:p0])
            bracket: int = nm0.find("[")
            if bracket >= 0:
                nm0 = irf_trim_ws(nm0[:bracket])
            cn0: int = nm0.find(":")
            if cn0 >= 0:
                nm0 = irf_trim_ws(nm0[:cn0])
            cnames.append(nm0)
        i += 1
    cfields: list[list[str]] = []
    cmethods: list[list[str]] = []
    cfieldtys: list[list[str]] = []
    i = 0
    while i < len(cnames):
        cfields.append([])
        cmethods.append([])
        cfieldtys.append([])
        i += 1
    return Src(names, nums, cnames, cfields, cmethods, cfieldtys)
