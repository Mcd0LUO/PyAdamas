# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：pc_irfast.py —— R59 T-SPEED：canonical 路径的「IR 文本进程内快加载」+「源文本快扫」。
#
# 背景（docs/arch/127-r58-tspeed-batch.md §2.2）：pa 编 L5 时「IR 文本重解析」占内部时间
# 57.3%（= asm.parse_ir 回读 .ir + asm.parse_ir_source 重扫源文本）。两者的热点都是
# Python 逐字符循环（find_sub/split_ws/imp_src_external 的 O(类×行) 外扫）——本段用 C 级
# 字符串原语（find/split/rfind/slicing）重写同样语义的解析器，**不改 IR 文本契约**：.ir 照写，
# 只是不再「写盘→回读→逐字符解析」，而是直接从内存文本构建与 parse_ir 逐字段相同的 Module。
#
# 判据：tools/pc_irfast_check.py（纯 Python，无需构建）= 对同一份 IR 文本/源文本，
# 旧 parse_ir/parse_ir_source 与快加载的 Module 13 字段/Src 活字段逐字段相等。
# 保真边界：irf_scan_src 只重算 canonical 路径真正消费的三个字段（names/lines/cls_names）；
# 类体字段/方法/注解（cls_fields/cls_methods/cls_field_tys）在 canonical 路径于
# pa_compiler.compile_canonical 里被 lower 的 CLASSES 全量覆盖（R42/R55 口径），因此这里只
# 给等长占位（详见 compile_canonical 的覆盖循环）。PC_IRFAST_ON 置 0 可回退旧解析路径（A/B/排障）。
#
# 顺序契约：pc_base.py -> pc_irfast.py -> pc_native.py -> pa_compiler.py -> pc_tail.py
#（注意：class Native 的类体跨 pc_native.py -> pa_compiler.py 两段，本段只能插在 pc_native 之前。）
#（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──

# R59 快路径开关：1 = canonical 路径用本段快加载/快扫；0 = 回到 parse_ir/parse_ir_source
#（A/B 对照/排障：临时改成 0 即逐字回旧路径，无需改 pa_compiler 调用点）。
PC_IRFAST_ON: int = 1

IRF_NL: str = chr(10)
IRF_TAB: str = chr(9)

# ── R68 IR 内存交接（路线 B，docs/arch/156-r67-ir-handoff.md §5.1）────────────
# R69 起默认开（A1 生产路径）：canonical 路径用 lower 的进程内 IrMod 直构 asm Module
# （irf_from_lower；跳过 IR 文本解析层），产物逐字节不变；PYADAMAS_IR_HANDOFF=0 回退
# 旧文本路径（irf_load_module）。
# R70：生产默认 A2 —— CANON_IR_TEXT 默认 0（不写 <out>.ir）；需要 .ir 判据的
# harness/工具显式 CANON_IR_TEXT=1（见 tools/* 的 R70 改动）。
# HANDOFF_MODE 每次 compile_canonical 开头由 ir_handoff_begin 重设（batch 不泄漏）。
IRHANDOFF_ON: list[int] = [1]
IRHANDOFF_ENV_READ: list[int] = [0]
CANON_IR_TEXT_ON: list[int] = [0]
CANON_IR_TEXT_ENV_READ: list[int] = [0]
HANDOFF_MODE: list[int] = [0]


def irf_materialize(im: IrMod, idx: int) -> list[Block]:
    fn: IrFn = im.funcs[idx]
    if fn.wire == "":
        return irf_blocks(fn)
    # Pure spans cannot affect global facts or need call rewriting. Decode
    # their original instruction text directly without rebuilding Rec objects.
    fields: list[str] = fn.wire.split(chr(3))
    pos: int = 0
    blocks: list[Block] = []
    while pos < len(fields):
        name: str = fields[pos]
        count: int = int(fields[pos+1])
        pos += 2
        insts: list[Inst] = []
        while len(insts) < count:
            text: str = fields[pos+1]
            if fields[pos] == "const.str":
                text = lower_remap_literal(text, fn.literal_ids)
            elif fields[pos] == "const.big":
                text = lower_remap_literal(text, fn.big_ids)
            typ: str = fields[pos+3]
            if fields[pos+2] == "-1":
                typ = ""
            line: int = int(fields[pos+4])
            insts.append(irf_inst(text, typ, line if line > 0 else 0))
            pos += 5
        blocks.append(Block(len(blocks), name, insts))
    return blocks


def irf_blocks(f: IrFn) -> list[Block]:
    blocks: list[Block] = []
    bi: int = 0
    while bi < len(f.blocks):
        b: BBlk = f.blocks[bi]
        insts: list[Inst] = []
        ii: int = 0
        while ii < len(b.insts):
            r: Rec = b.insts[ii]
            # dump_ir 的 note 判据（= 文本路径解析出的 typ/line）。
            ntyp: str = ""
            if r.dst >= 0 and r.typ != "":
                ntyp = r.typ
            nline: int = 0
            if r.line > 0:
                nline = r.line
            insts.append(irf_inst(r.text, ntyp, nline))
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
                if r.text.find("func.code ") >= 0:
                    edge: Inst = irf_inst(r.text, "", 0)
                    if edge.op == "func.code":
                        if edge.tgt < 0 or edge.tgt >= len(im.funcs):
                            fail("func.code target out of range: f" + str(edge.tgt))
                        eager[i] = 1
                        eager[edge.tgt] = 1
                if m.type_tags == 0 and r.text.find("call.rt pa_any_") >= 0:
                    eager[i] = 1
        m.span_weights.append(weight)
        i += 1
    i = 0
    while i < len(eager):
        if eager[i] == 1:
            m.funcs[i].blocks = irf_materialize(im, i)
        i += 1


def ir_handoff_on() -> int:
    # 懒读一次环境变量（与 asm_o2_ra 的 RA_CALLER 同机制；默认开，=0 回退）。
    if IRHANDOFF_ENV_READ[0] == 1:
        return IRHANDOFF_ON[0]
    IRHANDOFF_ENV_READ[0] = 1
    v = os.getenv("PYADAMAS_IR_HANDOFF")
    if v != None:
        if v == "0":
            IRHANDOFF_ON[0] = 0
    return IRHANDOFF_ON[0]


def canon_ir_text_on() -> int:
    # .ir 落盘契约开关（CANON_IR_TEXT）：R70 生产默认 0（不写 .ir）；
    # 需要 .ir 判据的 harness/工具显式 CANON_IR_TEXT=1（两向都认）。
    if CANON_IR_TEXT_ENV_READ[0] == 1:
        return CANON_IR_TEXT_ON[0]
    CANON_IR_TEXT_ENV_READ[0] = 1
    v = os.getenv("CANON_IR_TEXT")
    if v != None:
        if v == "0":
            CANON_IR_TEXT_ON[0] = 0
        elif v == "1":
            CANON_IR_TEXT_ON[0] = 1
    return CANON_IR_TEXT_ON[0]


def ir_handoff_begin() -> None:
    # compile_canonical 的交接决策（每次 compile 重设，batch 不泄漏）：
    # 生效条件 = 快路径开 + 交接开关开 + 无 IR 文本优化管线（--opt=* 在文本域，需要文本）。
    h: int = 0
    if PC_IRFAST_ON == 1 and ir_handoff_on() == 1 and OPT_CFG[0] == "":
        h = 1
    if (PC_IRFAST_ON == 1 and ir_handoff_on() == 1 and OPT_CFG[0] == "pipe" and
            canon_ir_text_on() == 0):
        h = 2
    HANDOFF_MODE[0] = h
    if h != 0 and canon_ir_text_on() == 0:
        lower_handoff_set(1)
    else:
        lower_handoff_set(0)


# ── 小工具（C 级原语；与 asm_parse_meta 的 find_sub/split_ws 语义对齐）──────────
def irf_skip_ws(s: str, i: int) -> int:
    # 跳过空格/制表符（split_ws 的空白口径，不含换行）。
    while i < len(s) and (s[i] == " " or s[i] == IRF_TAB):
        i += 1
    return i


def irf_trim_ws(s: str) -> str:
    # 等价 strip_ws（只剥空格/制表符）：首部走 irf_skip_ws、尾部从末端回退（均只扫空白量）。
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
    # IR 文本行的空白折叠口径：文本路径的 global 类型 = " ".join(行 split()[4:])，
    # lower 的 globals_t 是原始类型文本 → 这里按同一口径折叠才逐字段等价。
    toks: list[str] = s.split()
    return " ".join(toks)


def irf_call_args(txt: str) -> list[int]:
    # parse_call_args 的等价快版：旧实现逐字符在 ','/' ' 上切 token；这里 split 是 C 级。
    res: list[int] = []
    if txt == "":
        return res
    # R66：单实参（无空白/逗号）是最常见形态，直接 parse_vreg，省两次 split 的列表/串分配。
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
    # bin/cmp 的双操作数形态 "%a, %b"（旧 = strip_comma(toks[1]) + toks[2]）。
    c: int = args.find(",")
    if c < 0:
        fail("bad binary operands: " + args)
    res: list[int] = []
    res.append(parse_vreg(args[:c]))
    res.append(parse_vreg(irf_trim_ws(args[c + 1:])))
    return res


# ── 单条指令解析（asm.parse.parse_inst 的逐字段等价快版）────────────────────
# 快在三点（全部是「同一语法事实的 C 级写法」，语义不变）：
#   1) 只做 1 次 find 同时切出 def 前缀/op/args（旧 = find(" = ") + split_ws 逐字符）；
#   2) op 分派按首字符分组、组内按 L5 频次排序（旧是 30 项线性链）；
#   3) note 解析内联，不再经 list[str] 中转 / 不生成中间十进制串。
def irf_index_set_store(raw: str, typ: str, line: int) -> Inst:
    # R49 ILV：index.set / index.set.unchecked 的 "'=' 在操作数里" 形态（无 def 前缀）。
    if raw[0:10] == "index.set ":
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
    if raw[0:20] == "index.set.unchecked ":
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
    # 'field.set[124] %base+off = %v'（'=' 在中间，不能走通用 dst 解析）。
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
    # R66 T-SPEED：首字符只取一次（旧版每行取 2-3 次 raw[0]），稀有形态按首字符短路。
    c0: str = raw[0]
    if c0 == "i":
        if raw[0:10] == "index.set " or raw[0:20] == "index.set.unchecked ":
            return irf_index_set_store(raw, typ, line)
    elif c0 == "p":
        # R89 scalar/ptr：ptr.store 的 "=" 在操作数后（无 def 前缀）。
        opn3: str = ""
        plen3: int = 0
        if raw[0:10] == "ptr.store ":
            opn3 = "ptr.store"
            plen3 = 10
        elif raw[0:11] == "ptr.store1 ":
            opn3 = "ptr.store1"
            plen3 = 11
        elif raw[0:11] == "ptr.store2 ":
            opn3 = "ptr.store2"
            plen3 = 11
        elif raw[0:11] == "ptr.store4 ":
            opn3 = "ptr.store4"
            plen3 = 11
        elif raw[0:12] == "ptr.store4f ":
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
        if raw[0:10] == "field.set ":
            return irf_field_set_store(raw, typ, line, 10)
        if raw[0:11] == "field.set1 " or raw[0:11] == "field.set2 " or raw[0:11] == "field.set4 ":
            return irf_field_set_store(raw, typ, line, 11)
        if raw[0:12] == "field.set4f ":
            return irf_field_set_store(raw, typ, line, 12)
    # 通用切分：首空格处看是否 "= "（def 前缀 "%N = " / "_ = "）；其余 = 无 def 指令。
    # 规范形下与旧实现（find(" = ") 后 split_ws）逐字段一致；非规范排版走 fail-closed。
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
    # R66：list.new/tuple.new 是低占频形态；旧版对每条指令都切 body[0:8]/body[0:9]（~220ns），
    # 这里先看首字符再切，正则/热路径（load.slot 等）零额外切片。
    bc0: str = body[0]
    if bc0 == "l" or bc0 == "t":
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
            # R88：C 全局变量装载（"load.extern vN"）。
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
            # R66：直接在原 args 上定位右括号（旧版先切 argtxt 后再切一次），
            # 无实参（"f()"）走空表快路径，省 2 次切片 + irf_call_args 调用。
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
            # '%d = super[cid] %self[slot](%self, %a...)'（唯一 non-'%d = 名字' 的
            # 方括号形态；与 asm.parse_inst 的 super 分支同语义）。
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
            # R88：C 全局变量写回（"store.extern vN, %a"）。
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
        elif op == "bin.add" or op == "bin.sub" or op == "bin.mul":
            if op == "bin.sub":
                ival = 1
            elif op == "bin.mul":
                ival = 2
            else:
                ival = 0
            uses = irf_two_vregs(args)
        elif bin_kind(op) >= 0:
            ival = bin_kind(op)
            uses = irf_two_vregs(args)
        else:
            fail("unsupported IR op: " + body)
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
            # R89：'vcall.static %self[slot](%a...)'（self 只用于 vtable 解析）。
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
    # 's0=int s1=list[int] ...'：类型可含空格（tuple[int, int] / func(int, int) -> int），
    # 按 ' s<digits>=' 的声明边界切。快路径：无 '[', '(', '|' 时按空白切即可（C 级 split）。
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
    # 一条指令行（含 2 空格缩进）：拆 note + 解析指令；与 asm.parse.split_note+parse_inst 同语义。
    tp: int = cl.find("  ; ")
    if tp < 0:
        return irf_inst(cl[2:], "", 0)
    # R66：最常见两种 note（"@行号" 与 "类型 @行号"）各走一条不定中间 note 串的路径
    # （旧版先切 note 再切 note[1:]，这里直接切原行，省 1 次切片）。
    n0: int = tp + 4
    if len(cl) > n0 + 1 and cl[n0] == "@":
        return irf_inst(cl[2:tp], "", int(cl[n0 + 1:]))
    note: str = cl[n0:]
    at: int = note.rfind(" @")
    if at > 0:
        return irf_inst(cl[2:tp], note[:at], int(note[at + 2:]))
    return irf_inst(cl[2:tp], note, 0)


def irf_load_module(text: str) -> Module:
    # asm.parse_ir 的等价快版：只吃内存文本（.ir 落盘仍保留作契约/诊断），不回读文件。
    lines: list[str] = text.split(IRF_NL)
    globals_: list[str] = []
    globals_tys: list[str] = []
    strings: list[str] = []
    pubs: list[int] = []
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
        if c0 == "c" and len(ln) > 6 and ln[0:6] == "class ":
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
        if c0 == "g" and len(ln) > 7 and ln[0:7] == "global ":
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
        if c0 == "s" and len(ln) > 7 and ln[0:7] == "string ":
            r: list[str] = parse_string_line(ln)
            strings.append(r[0])
            pubs.append(int(r[1]))
            i += 1
            continue
        if c0 == "f" and len(ln) > 5 and ln[0:5] == "func ":
            # header 判据与 asm.parse_ir 的 header 段逐条相同（内联以避开混合类型返回值）。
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
            # R62 T-COV B12：形参列表闭合括号按嵌套深度配对（函数值形参的
            # 类型文本 func(int, int) -> int 自带括号，取第一个 ")" 会截断）。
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
            # R66：cur 缓存当前块的指令表（旧版每条指令都做 blocks[len-1].insts 三连）；
            # 空块状态由"指令先于 bb"的 fail-closed 检查兜底（cur 初始为上一函数遗留的
            # 空列表引用也无副作用：只有真正 append 才可见——见下方 len(blocks)==0 判据）。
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
                    if len(btoks) == 0:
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
                    if len(blocks) == 0:
                        fail("instruction outside block")
                    cur.append(irf_inst_line(cl))
                    i += 1
                    continue
                fail("unexpected IR line: " + cl)
            funcs.append(Func(fidx, irname, ret, params, slot_ty, blocks))
            continue
        i += 1
    m: Module = Module(globals_, strings, pubs, funcs)
    # R59 m4-parity：asm.parse_ir 的 P2（type_tags）交接在快加载路径上同样要做 ——
    # 否则 type_tags 构建的 ptag/模块 stub 发射被静默跳过（fixedpoint stage2
    # 链接会因 import.module 的模块符号无定义而失败）。R73：判定源扩到
    # lang_gaps 强制开 + stage0 按需开（lower.type_tags）。
    m.type_tags = lower_type_tags()
    ASM_TYPE_TAGS[0] = m.type_tags
    m.global_tys = globals_tys
    m.cls_names = cls_names
    m.cls_nfields = cls_nfields
    m.cls_vtables = cls_vtables
    return m



# ── R68 路线 B：lower 的进程内 IrMod → asm Module（irf_load_module 的等价直构）──────
# 判据：tools/pc_irfast_check.py --from-lower（同源 lower 两路 Module 全字段相等）+ canonical
# 572 asm_cases 的 IR/asm 逐字节 + L5 自编译 .s/.ir 逐字节（A/B md5）。字段映射与
# irf_load_module(IR 文本) 逐项对应（docs/arch/156 §5.1）：
#   globals/global_tys ← globals_n/globals_t（类型按 dump 行的空白口径折叠）；
#   strings/pubs ← strings + pool_pub_len（与 dump_ir 的 quote/(pub N) 同源）；
#   funcs/params/slot_ty/blocks ← IrFn/BBlk（下标/名字按 dump 的行序口径，f.idx 不用）；
#   Inst ← 逐条 irf_inst(Rec.text, note_typ, note_line)：dump_ir 的 note 只在
#     dst>=0 且 typ 非空时输出类型、line>0 时输出 @行号 —— 这里复刻同一判据
#     （文本路径的唯一信息来源），逐指令解析照付（路线 B 的已知成本，见 156 §4.2）；
#   type_tags/ASM_TYPE_TAGS ← lower_lang_gaps()（irf_load_module 的隐藏副作用）；
#   cls_names/nfields/vtables ← CLASSES（dump_ir 的 class 行同源）。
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
        funcs.append(Func(fi, f.label, f.ret, params, slot_ty, blocks))
        fi += 1
    m: Module = Module(globals_, strings, pubs, funcs)
    # 与 irf_load_module 同源的隐藏副作用（漏做 → ptag 发射静默失效）。
    m.type_tags = lower_type_tags()
    ASM_TYPE_TAGS[0] = m.type_tags
    m.global_tys = globals_tys
    cls_names: list[str] = []
    cls_nfields: list[int] = []
    cls_vtables: list[list[int]] = []
    ci: int = 0
    while ci < len(CLASSES):
        cl: Cls = CLASSES[ci]
        cls_names.append(cl.name)
        cls_nfields.append(len(cl.fields))
        vt: list[int] = []
        vi: int = 0
        while vi < len(cl.vtable):
            vt.append(cl.vtable[vi])
            vi += 1
        cls_vtables.append(vt)
        ci += 1
    m.cls_names = cls_names
    m.cls_nfields = cls_nfields
    m.cls_vtables = cls_vtables
    return m


def irf_from_lower(im: IrMod) -> Module:
    # Keep the standalone IR handoff API fully decoded.
    m: Module = irf_module_header(im)
    i: int = 0
    while i < len(im.funcs):
        m.funcs[i].blocks = irf_blocks(im.funcs[i])
        i += 1
    return m


# Only the canonical O2 pipeline can bypass both text boundaries. Keep the
# text path for explicit IR, pass chains and source-sensitive language gaps.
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
    for cl in CLASSES:
        m.classes.append(IRClass(len(m.classes), cl.name, len(cl.fields), cl.vtable[:]))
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
                ins: IRInst = ir_parse_inst(r.text)
                if r.dst >= 0:
                    ins.typ = r.typ
                if r.line > 0:
                    ins.line = r.line
                insts.append(ins)
            blocks.append(IRBlock(len(blocks), b.name, insts))
        m.funcs.append(IRFunc(len(m.funcs), f.label, f.ret, params, f.slot_ty[:], blocks))
    ir_apply_opt_meta(m)
    return m


def irf_finish_lower(text: str) -> str:
    # lang-gaps is determined during lowering, not at ir_handoff_begin.
    # Its traceback guard must inspect the complete current module before
    # inline decisions. Never consult the previous module's language mode.
    if HANDOFF_MODE[0] == 2 and lg_on() == 1:
        HANDOFF_MODE[0] = 0
        return dump_ir(lower_irmod_pool())
    return text


def irf_optimize(text: str, result: list[IRModule]) -> str:
    if HANDOFF_MODE[0] != 2:
        return opt_apply(text, OPT_CFG[0])
    m: IRModule = irf_opt_input(lower_irmod_pool())
    strict: int = 1 if OPT_CFG[2] == "1" else 0
    report: int = 1 if OPT_CFG[1] == "1" else 0
    opt_pipe_run(m, opt_pipe_plan(strict), report)
    ir_dbg_origin_record(m)
    result.append(m)
    return ""


def irf_opt_output(ir: IRModule) -> Module:
    names: list[str] = []
    types: list[str] = []
    strings: list[str] = []
    pubs: list[int] = []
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
                insts.append(irf_inst(ir_inst_render(ins), ty, ins.line))
            # Layout and rotations can leave stale .number fields. The
            # canonical emitter always numbers blocks and functions by order.
            blocks.append(Block(len(blocks), b.name, insts))
        funcs.append(Func(len(funcs), f.label, f.ret, params, f.slot_tys[:], blocks))
    m: Module = Module(names, strings, pubs, funcs)
    m.type_tags = lower_type_tags()
    ASM_TYPE_TAGS[0] = m.type_tags
    m.global_tys = types
    for c in ir.classes:
        m.cls_names.append(c.name)
        m.cls_nfields.append(c.nfields)
        m.cls_vtables.append(c.vtable[:])
    return m


def ir_handoff_take(irtxt: str, irpath: str, optimized: list[IRModule]) -> Module:
    if HANDOFF_MODE[0] == 2:
        return irf_opt_output(optimized[0])
    # canonical 的 IR 交接点：1 = 从 lower 池直构 Module；0 = 文本快加载（旧路径回退旧解析）。
    if HANDOFF_MODE[0] == 1:
        return irf_module_header(lower_irmod_pool())
    if PC_IRFAST_ON == 1:
        return irf_load_module(irtxt)
    return parse_ir(irpath)


# ── 源文本快扫（asm.parse_ir_source 的 canonical 路径等价快版）────────────────
def irf_scan_src(text: str) -> Src:
    # canonical 路径实际消费的只有三个字段：
    #   names/lines -> m.defnames/m.deflines（顶层 def 的源码名/行号，调试行表用）；
    #   cls_names   -> 与 lower 的 CLASSES 做类数/类序 fail-closed 校验。
    # 旧 parse_ir_source 的类体字段/方法/注解扫描（含 imp_src_external 的 O(类×行) 外扫）
    # 结果随后被 pa_compiler 用 CLASSES 全量覆盖，属死数据——这里给等长占位，省掉整段扫描。
    lines: list[str] = text.split(IRF_NL)
    names: list[str] = []
    nums: list[int] = []
    i: int = 0
    while i < len(lines):
        ln: str = lines[i]
        if len(ln) > 4 and ln[0:4] == "def " and ln[3:4] == " ":
            p: int = ln.find("(")
            if p < 0:
                p = len(ln)
            names.append(ln[4:p])
            nums.append(i + 1)
        i += 1
    cnames: list[str] = []
    i = 0
    while i < len(lines):
        ln = irf_trim_ws(lines[i])
        if len(ln) > 6 and ln[0:6] == "class " and ln[6:7] != " ":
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
