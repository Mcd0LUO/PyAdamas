# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：asm_parse.py —— selfhost/asm_parse.py 第 2/2 段（原行 797-1578，按原行序纯文本切片，无逻辑改动）。
# 顺序契约：asm_parse_meta.py → asm_parse.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
def imp_src_finish(lines: list[str], flds: list[str], ftys: list[str],
                   mths: list[str], imp_names: list[str], imp_tys: list[str],
                   imp_hint: list[int], imp_seq: list[int]) -> None:
    if len(imp_names) == 0:
        return
    # 显式字段/后置方法优先（stage0 方法表在方法体检查前登记完）。
    keep: list[int] = []
    i: int = 0
    while i < len(imp_names):
        ok: int = 1
        j: int = 0
        while j < len(flds):
            if flds[j] == imp_names[i]:
                ok = 0
            j += 1
        j = 0
        while j < len(mths):
            if mths[j] == imp_names[i]:
                ok = 0
            j += 1
        if imp_src_external(lines, imp_names[i]) == 1:
            imp_hint[i] = 0
        if imp_tys[i] == "float":
            imp_hint[i] = 0
        if ok == 1:
            keep.append(i)
        i += 1
    hn: list[str] = []
    i = 0
    while i < len(keep):
        k: int = keep[i]
        if imp_hint[k] == 1:
            hn.append(imp_names[k])
        i += 1
    hn = imp_src_sort(hn)
    i = 0
    while i < len(hn):
        k2: int = 0
        while k2 < len(imp_names):
            if imp_names[k2] == hn[i]:
                flds.append(imp_names[k2])
                ftys.append(imp_tys[k2])
            k2 += 1
        i += 1
    i = 0
    while i < len(keep):
        k3: int = keep[i]
        if imp_hint[k3] == 0:
            flds.append(imp_names[k3])
            ftys.append(imp_tys[k3])
        i += 1


def parse_ir_source(path: str) -> Src:
    text: str = read_text(path)
    lines: list[str] = text.split("\n")
    names: list[str] = []
    nums: list[int] = []
    i: int = 0
    while i < len(lines):
        ln: str = lines[i]
        if len(ln) > 4 and ln[0:4] == "def " and ln[3:4] == " ":
            p: int = find_sub(ln, "(")
            if p < 0:
                p = len(ln)
            names.append(ln[4:p])
            nums.append(i + 1)
        i += 1
    # 类体：字段名（声明序）与方法名（声明序）。IR dump 只有类名/字段数/
    # vtable，named 表需要源代码里的名字，所以这里补一份。

    cnames: list[str] = []
    cfields: list[list[str]] = []
    cmethods: list[list[str]] = []
    cfieldtys: list[list[str]] = []
    cls_all: list[str] = []
    i = 0
    while i < len(lines):
        ln = lines[i]
        if len(ln) > 6 and ln[0:6] == "class " and (len(ln) == 6 or ln[6:7] != " "):
            hdr0: str = ln[6:]
            p0: int = find_sub(hdr0, "(")
            if p0 < 0:
                p0 = len(hdr0)
            nm0: str = strip_ws(hdr0[:p0])
            cn0: int = find_sub(nm0, ":")
            if cn0 >= 0:
                nm0 = strip_ws(nm0[:cn0])
            cls_all.append(nm0)
        i += 1
    i = 0
    i = 0
    while i < len(lines):
        ln = lines[i]
        if len(ln) > 6 and ln[0:6] == "class " and (len(ln) == 6 or ln[6:7] != " "):
            hdr: str = ln[6:]
            p2: int = find_sub(hdr, "(")
            if p2 < 0:
                p2 = len(hdr)
            cname: str = strip_ws(hdr[:p2])
            cn: int = find_sub(cname, ":")
            if cn >= 0:
                cname = strip_ws(cname[:cn])
            flds: list[str] = []
            ftys: list[str] = []
            mths: list[str] = []
            imp_names: list[str] = []
            imp_tys: list[str] = []
            imp_hint: list[int] = []
            imp_seq: list[int] = []
            mpn: list[str] = []
            mpa: list[str] = []
            lpn: list[str] = []
            lpa: list[str] = []
            body_ind: int = -1
            # R41 G21：@dataclass 类在 stage0 typecheck 里被合成 __init__（本
            # lowering 同样只合成 __init__），源码文本里看不到——补进方法表。
            is_dc: int = 0
            qdc: int = i - 1
            while qdc >= 0:
                prev: str = strip_ws(lines[qdc])
                if len(prev) == 0 or prev[0] == "#":
                    qdc -= 1
                    continue
                if prev == "@dataclass" or prev == "@dataclasses.dataclass":
                    is_dc = 1
                break
            j: int = i + 1
            while j < len(lines):
                l2: str = lines[j]
                ind: int = 0
                while ind < len(l2) and (l2[ind] == " " or l2[ind] == "\t"):
                    ind += 1
                if ind >= len(l2):
                    j += 1
                    continue
                if l2[ind] == "#":
                    j += 1
                    continue
                if ind == 0:
                    break
                if body_ind < 0:
                    body_ind = ind
                if ind < body_ind:
                    break
                if ind > body_ind:
                    imp_src_scan_line(l2[ind:], flds, ftys, mths, cls_all,
                                      imp_names, imp_tys, imp_hint, imp_seq,
                                      mpn, mpa, lpn, lpa)
                    j += 1
                    continue
                rest2: str = l2[ind:]
                if rest2[0:4] == "def ":
                    p3: int = find_sub(rest2, "(")
                    if p3 < 0:
                        fail("bad method line: " + l2)
                    if find_sub(rest2, "=") >= 0 or find_sub(rest2, "*") >= 0:
                        fail("class method signature not modeled (defaults/*args): " + l2)
                    mths.append(strip_ws(rest2[4:p3]))
                    mpn = []
                    mpa = []
                    lpn = []
                    lpa = []
                    imp_src_params(rest2, mpn, mpa)
                elif rest2[0:4] == "pass":
                    pass
                else:
                    if find_sub(rest2, "=") >= 0:
                        fail("class field default not supported: " + l2)
                    cp: int = find_sub(rest2, ":")
                    if cp <= 0:
                        fail("unsupported class body line: " + l2)
                    flds.append(strip_ws(rest2[:cp]))
                    ftys.append(strip_ws(rest2[cp + 1:]))
                j += 1
            imp_src_finish(lines, flds, ftys, mths, imp_names, imp_tys,
                           imp_hint, imp_seq)
            if is_dc == 1:
                # R59 m4-parity：stage0 dataclass 展开按 init/repr/eq 顺序合成，
                # 源码文本里看不到——补进方法表（IR vtable/类元数据同口径）。
                dn: list[str] = ["__init__", "__repr__", "__eq__"]
                dq: int = 0
                while dq < len(dn):
                    hdc: int = 0
                    mq: int = 0
                    while mq < len(mths):
                        if mths[mq] == dn[dq]:
                            hdc = 1
                        mq += 1
                    if hdc == 0:
                        mths.append(dn[dq])
                    dq += 1
            cnames.append(cname)
            cfields.append(flds)
            cmethods.append(mths)
            cfieldtys.append(ftys)
            i = j
            continue
        i += 1
    return Src(names, nums, cnames, cfields, cmethods, cfieldtys)
def find_sub_from(s: str, sub: str, start: int) -> int:
    n: int = len(sub)
    i: int = start
    while i + n <= len(s):
        if s[i:i + n] == sub:
            return i
        i += 1
    return -1


def b05_asm_raw_str(vals: list[int]) -> str:
    # R62 T-COV B05：字节列表 -> 字节直通串（bytes.decode 不校验 UTF-8）。
    bv: bytes = bytes(vals)
    return bv.decode()


def parse_string_line(s: str) -> list[str]:
    # R62 T-COV B05：按**字节**解析 IR string 池项 —— bytes 字面量的非 ASCII 字节
    # 是原始字节（池行可能不是合法 UTF-8），码点索引/切片会错位；encode() 取回
    # 精确字节序列后整段按字节下标处理（正常 UTF-8 str 项同一路径，结果不变）。
    bv: bytes = s.encode()
    n: int = len(bv)
    h: int = -1
    i: int = 0
    while i < n:
        if bv[i] == 35:
            h = i
            break
        i += 1
    if h < 0:
        fail("bad string line: " + s)
    q1: int = -1
    i = 0
    while i < n:
        if bv[i] == 34:
            q1 = i
            break
        i += 1
    if q1 < 0:
        fail("bad string line: " + s)
    # 字面量内容的转义引号 \" 不算结束；从 q1 向后再扫，跳过转义对。
    j: int = q1 + 1
    q2: int = -1
    while j < n:
        if bv[j] == 92:
            j += 2
            continue
        if bv[j] == 34:
            q2 = j
            break
        j += 1
    if q2 < 0:
        fail("bad string line: " + s)
    vals: list[int] = []
    k: int = q1 + 1
    while k < q2:
        c: int = bv[k]
        if c == 92 and k + 1 < q2:
            nx: int = bv[k + 1]
            if nx == 92:
                vals.append(92)
            elif nx == 34:
                vals.append(34)
            elif nx == 110:
                vals.append(10)
            elif nx == 116:
                vals.append(9)
            elif nx == 114:
                vals.append(13)
            else:
                fail("unsupported escape in IR string literal")
            k += 2
            continue
        vals.append(c)
        k += 1
    text: str = b05_asm_raw_str(vals)
    # (pub N) 必须在字符串字面量之后找，否则内容里的 ')' 会截错（例如 "x (y)"）。
    p0: int = -1
    i2: int = q2 + 1
    m0: int = 40
    m1: int = 112
    m2: int = 117
    m3: int = 98
    m4: int = 32
    while i2 + 5 <= n:
        if (bv[i2] == m0 and bv[i2 + 1] == m1 and bv[i2 + 2] == m2 and
                bv[i2 + 3] == m3 and bv[i2 + 4] == m4):
            p0 = i2
            break
        i2 += 1
    if p0 < 0:
        fail("bad pub: " + s)
    pe: int = -1
    i3: int = p0 + 5
    while i3 < n:
        if bv[i3] == 41:
            pe = i3
            break
        i3 += 1
    if pe < 0:
        fail("bad pub: " + s)
    pub: int = 0
    i4: int = p0 + 5
    while i4 < pe:
        pub = pub * 10 + (bv[i4] - 48)
        i4 += 1
    return [text, str(pub)]


def decode_ir_escapes(raw: str) -> str:
    # IR dump 的 Constant::quote 只转义 \" \\ \n \t \r，其余字节（含 UTF-8）
    # 原样写出。
    out: str = ""
    i: int = 0
    while i < len(raw):
        c: str = raw[i]
        if c == chr(92) and i + 1 < len(raw):
            nx: str = raw[i + 1]
            if nx == chr(92):
                out += chr(92)
            elif nx == chr(34):
                out += chr(34)
            elif nx == "n":
                out += chr(10)
            elif nx == "t":
                out += chr(9)
            elif nx == "r":
                out += chr(13)
            else:
                fail("unsupported escape in IR string literal")
            i += 2
        else:
            out += c
            i += 1
    return out


def parse_params(txt: str) -> list[Param]:
    res: list[Param] = []
    cur: str = ""
    parts: list[str] = []
    i: int = 0
    depth: int = 0
    while i < len(txt):
        c: str = txt[i]
        # R59 T-COV cov-unk：func 类型文本带括号（func(int, int) -> int），
        # 形参切分必须把 () 也计入嵌套深度，否则函数值形参被逗号切断。
        if c == "[" or c == "(":
            depth += 1
        elif c == "]" or c == ")":
            depth -= 1
        if c == "," and depth == 0:
            parts.append(cur)
            cur = ""
        else:
            cur += c
        i += 1
    if cur != "":
        parts.append(cur)
    for p in parts:
        t: str = p
        while t != "" and (t[0] == " " or t[0] == "\t"):
            t = t[1:]
        q: int = find_sub(t, ":")
        if q <= 1 or t[0] != "s":
            fail("bad param: " + p)
        slot: int = int(t[1:q])
        res.append(Param(slot, t[q + 1:]))
    return res


# Target-specific condition suffixes. Negation and operand reflection
# are different operations. FP unordered handling stays in the FP emitter.
class X64Condition:
    def __init__(self, kind: str, signed: str, unsigned: str, negated: str, negated_u: str) -> None:
        self.kind: str = kind
        self.signed: str = signed
        self.unsigned: str = unsigned
        self.negated: str = negated
        self.negated_u: str = negated_u


X64_INT_CONDITIONS: list[X64Condition] = [
    X64Condition("lt", "l",  "b",  "ge", "ae"),
    X64Condition("le", "le", "be", "g",  "a"),
    X64Condition("gt", "g",  "a",  "le", "be"),
    X64Condition("ge", "ge", "ae", "l",  "b"),
    X64Condition("eq", "e",  "e",  "ne", "ne"),
    X64Condition("ne", "ne", "ne", "e",  "e"),
]


# Materialize historical instruction tables once. Only this target layer
# knows x86 suffixes; descriptor order does not have to match relation IDs.
CMP_NAMES: list[str] = []
CMP_JCC: list[str] = []
CMP_INV: list[str] = []
CMP_SETCC: list[str] = []
CMP_SETCC_U: list[str] = []
CMP_JCC_U: list[str] = []
CMP_INV_U: list[str] = []


def init_x64_conditions() -> None:
    for rel in RELATIONS:
        CMP_NAMES.append(rel.kind)
        for cc in X64_INT_CONDITIONS:
            if rel.kind == cc.kind:
                CMP_JCC.append("j" + cc.signed)
                CMP_INV.append("j" + cc.negated)
                CMP_SETCC.append("set" + cc.signed)
                CMP_SETCC_U.append("set" + cc.unsigned)
                CMP_JCC_U.append("j" + cc.unsigned)
                CMP_INV_U.append("j" + cc.negated_u)
        if len(CMP_JCC) != len(CMP_NAMES):
            raise ValueError("missing or duplicate x86 condition: " + rel.kind)


init_x64_conditions()



def cmp_kind(op: str) -> int:
    return relation_ir(op)


def bin_kind(op: str) -> int:
    if op == "bin.add":
        return BIN_ADD
    if op == "bin.sub":
        return BIN_SUB
    if op == "bin.mul":
        return BIN_MUL
    if op == "bin.div":
        return BIN_DIV
    if op == "bin.floordiv":
        return BIN_FLOORDIV
    if op == "bin.mod":
        return BIN_MOD
    if op == "bin.pow":
        return BIN_POW
    if op == "bin.and":
        return BIN_BITAND
    if op == "bin.or":
        return BIN_BITOR
    if op == "bin.xor":
        return BIN_BITXOR
    if op == "bin.shl":
        return BIN_SHL
    if op == "bin.shr":
        return BIN_SHR
    return -1


def un_kind(op: str) -> int:
    if op == "un.neg":
        return UN_NEG
    if op == "un.pos":
        return UN_POS
    if op == "un.bitnot":
        return UN_BITNOT
    if op == "un.not":
        return UN_NOT
    return -1


def parse_inst(raw: str, typ: str, line: int) -> Inst:
    s: str = raw
    while s != "" and (s[0] == " " or s[0] == "\t"):
        s = s[1:]
    # index.set 的文本是 "index.set %a[%b] = %c"：没有 "%dst ="，不能走通用
    # 赋值解析（"=" 在末尾）。R49 ILV 的克隆存储是 index.set.unchecked（同一文本
    # 形状，op 名长 10 个字符），一并在这里解析。
    if s[0:10] == "index.set " or s[0:20] == "index.set.unchecked ":
        opn: str = "index.set"
        r2: str = s[10:]
        if s[0:20] == "index.set.unchecked ":
            opn = "index.set.unchecked"
            r2 = s[20:]
        lb: int = find_sub(r2, "[")
        rb: int = find_sub(r2, "]")
        if lb < 0 or rb < 0:
            fail("bad " + opn + ": " + raw)
        val: int = -1
        eq2: int = find_sub(r2, " = ")
        if eq2 >= 0:
            val = parse_vreg(r2[eq2 + 3:])
        uses2: list[int] = []
        uses2.append(parse_vreg(r2[:lb]))
        uses2.append(parse_vreg(r2[lb + 1:rb]))
        uses2.append(val)
        return Inst(s, opn, -1, uses2, -1, -1, 0, -1, -1, "", -1, typ, line, -1)
    if s[0:10] == "field.set ":
        # 'field.set %base+off = %v'：'=' 在中间，不能走通用 dst 解析。
        f2: str = s[10:]
        eqf: int = find_sub(f2, " = ")
        if eqf < 0:
            fail("bad field.set: " + raw)
        lhs: str = f2[:eqf]
        plf: int = find_sub(lhs, "+")
        if plf < 0:
            fail("bad field.set: " + raw)
        usesf: list[int] = []
        usesf.append(parse_vreg(lhs[:plf]))
        usesf.append(parse_vreg(f2[eqf + 3:]))
        return Inst(s, "field.set", -1, usesf, -1, -1, int(lhs[plf + 1:]), -1, -1,
                    "", -1, typ, line, -1)
    if s[0:10] == "ptr.store " or s[0:11] == "ptr.store1 " or s[0:11] == "ptr.store2 " or s[0:11] == "ptr.store4 " or s[0:12] == "ptr.store4f ":
        # R89：'ptr.store[124] %base[%idx] = %v'（stage0 IrOp::PtrStore）。
        opn2: str = "ptr.store"
        r2p: str = s[10:]
        if s[0:11] == "ptr.store1 ":
            opn2 = "ptr.store1"
            r2p = s[11:]
        elif s[0:11] == "ptr.store2 ":
            opn2 = "ptr.store2"
            r2p = s[11:]
        elif s[0:11] == "ptr.store4 ":
            opn2 = "ptr.store4"
            r2p = s[11:]
        elif s[0:12] == "ptr.store4f ":
            opn2 = "ptr.store4f"
            r2p = s[12:]
        lbp: int = find_sub(r2p, "[")
        rbp: int = find_sub(r2p, "]")
        eqp: int = find_sub(r2p, " = ")
        if lbp < 0 or rbp < 0 or eqp < 0 or eqp < rbp:
            fail("bad " + opn2 + ": " + raw)
        usesp: list[int] = []
        usesp.append(parse_vreg(r2p[:lbp]))
        usesp.append(parse_vreg(r2p[lbp + 1:rbp]))
        usesp.append(parse_vreg(r2p[eqp + 3:]))
        return Inst(s, opn2, -1, usesp, -1, -1, 0, -1, -1, "", -1, typ, line, -1)
    dst: int = -1
    rest: str = s
    eq: int = find_sub(s, " = ")
    if eq >= 0:
        lhs: str = s[:eq]
        rest = s[eq + 3:]
        if lhs != "_" and len(lhs) > 1 and lhs[0] == "%":
            dst = int(lhs[1:])
    toks: list[str] = split_ws(rest)
    if len(toks) == 0:
        fail("empty instruction: " + raw)
    op: str = toks[0]
    uses: list[int] = []
    gidx: int = -1
    sidx: int = -1
    ival: int = 0
    tgt: int = -1
    tgt2: int = -1
    rt: str = ""
    func: int = -1
    if op == "const.str":
        sidx = int(toks[1][1:])
    elif op == "const.big":
        # '%N = const.big #K'（R39 G10）：K 指向 lower 的 big 十进制池。
        sidx = int(toks[1][1:])
    elif op == "const.float":
        ival = f64_bits(toks[1])
    elif op == "const.int":
        ival = int(toks[1])
    elif op == "const.none":
        ival = 0
    elif op == "gen.new":
        # R57 T-COV async：'%d = gen.new gK'（生成器帧构造；K = 生成器表下标）。
        ival = int(toks[1][1:])
    elif op == "gen.state" or op == "gen.closing" or op == "gen.exc" or op == "gen.sent" or op == "gen.take.exc":
        pass
    elif op == "gen.set":
        # 'gen.set %g, sK, %v'：帧基址在 uses[0]，值为 uses[1]，槽号在 sidx。
        uses.append(parse_vreg(strip_comma(toks[1])))
        sidx = int(strip_comma(toks[2])[1:])
        uses.append(parse_vreg(toks[3]))
    elif op == "gen.await" or op == "gen.yield":
        # 'gen.await %v, state=K' / 'gen.yield %v, state=K'。
        uses.append(parse_vreg(strip_comma(toks[1])))
        st2: str = toks[2]
        eq2g: int = find_sub(st2, "=")
        if eq2g >= 0:
            ival = int(st2[eq2g + 1:])
    elif op == "gen.rethrow":
        pass
    elif op == "gen.done":
        if len(toks) > 1:
            uses.append(parse_vreg(toks[1]))
    elif op == "load.global":
        gidx = int(toks[1][1:])
    elif op == "store.global":
        gidx = int(strip_comma(toks[1])[1:])
        uses.append(parse_vreg(toks[2]))
    elif op == "load.extern":
        # R88：C 全局变量："%d = load.extern v<idx>"。
        gidx = int(toks[1][1:])
    elif op == "store.extern":
        # R88：C 全局变量写回："store.extern v<idx>, %a"。
        gidx = int(strip_comma(toks[1])[1:])
        uses.append(parse_vreg(toks[2]))
    elif op == "func.addr":
        tgt = int(toks[1][1:])
    elif op == "func.code":
        # R56：'%d = func.code fK'（堆闭包的裸代码地址；stage0 IrOp::FuncCode）。
        tgt = int(toks[1][1:])
    elif op == "load.slot":
        sidx = int(toks[1][1:])
    elif op == "setjmp":
        # R50：'%d = setjmp %a'（老 setjmp 异常路径；stage0 IrOp::Setjmp）。
        uses.append(parse_vreg(toks[1]))
    elif op == "store.slot":
        sidx = int(strip_comma(toks[1])[1:])
        uses.append(parse_vreg(toks[2]))
    elif op == "slot.addr":
        # '%N = slot.addr sK'（str 迭代游标槽取地址，R38 heapval）
        sidx = int(toks[1][1:])
    elif op == "mov":
        # R49 P0：'%d = mov %a'（同一性比较的机器字拷贝；stage0 IrOp::Mov）。
        uses.append(parse_vreg(toks[1]))
    elif op == "convert":
        uses.append(parse_vreg(toks[1]))
    elif op == "bin.add" or op == "bin.sub" or op == "bin.mul":
        if op == "bin.sub":
            ival = 1
        elif op == "bin.mul":
            ival = 2
        else:
            ival = 0
        uses.append(parse_vreg(strip_comma(toks[1])))
        uses.append(parse_vreg(toks[2]))
    elif op == "un.neg":
        uses.append(parse_vreg(toks[1]))
    elif cmp_kind(op) >= 0:
        ival = cmp_kind(op)
        uses.append(parse_vreg(strip_comma(toks[1])))
        uses.append(parse_vreg(toks[2]))
    elif op == "branch":
        uses.append(parse_vreg(strip_comma(toks[1])))
        tgt = parse_block_ref(toks[2])
        tgt2 = parse_block_ref(toks[3])
    elif op == "jump":
        tgt = parse_block_ref(toks[1])
    elif op == "return":
        if toks[1] == "none":
            pass
        else:
            uses.append(parse_vreg(toks[1]))
    elif op == "call.direct":
        t: str = rest[len(op):]
        while t != "" and (t[0] == " " or t[0] == "\t"):
            t = t[1:]
        q: int = find_sub(t, "(")
        if q < 0:
            fail("bad call.direct: " + rest)
        func = int(t[1:q])
        argtxt: str = t[q + 1:]
        i2: int = find_sub(argtxt, ")")
        if i2 >= 0:
            argtxt = argtxt[:i2]
        uses = parse_call_args(argtxt)
    elif op == "call.rt" or op == "call.extern":
        t2: str = rest[len(op):]
        while t2 != "" and (t2[0] == " " or t2[0] == "\t"):
            t2 = t2[1:]
        q2: int = find_sub(t2, "(")
        if q2 < 0:
            fail("bad call.rt: " + rest)
        rt = t2[:q2]
        argtxt2: str = t2[q2 + 1:]
        i3: int = find_sub(argtxt2, ")")
        if i3 >= 0:
            argtxt2 = argtxt2[:i3]
        uses = parse_call_args(argtxt2)
    elif op[0:8] == "list.new" or op[0:9] == "tuple.new":
        # "%N = list.new{%a, %b, ...}" / "tuple.new{...}"（空表 "{}"）。
        if op[0:9] == "tuple.new":
            op = "tuple.new"
        else:
            op = "list.new"
        r3: str = rest
        lb2: int = find_sub(r3, "{")
        rb2: int = find_sub(r3, "}")
        if lb2 < 0 or rb2 < 0:
            fail("bad list.new: " + raw)
        inner: str = r3[lb2 + 1:rb2]
        inner = strip_ws(inner)
        if inner != "":
            parts: list[str] = inner.split(",")
            for p in parts:
                uses.append(parse_vreg(strip_ws(p)))
    elif op == "index.get" or op == "index.get.unchecked":
        # "%N = index.get[.unchecked] %base[%idx]"
        t3: str = toks[1]
        lb3: int = find_sub(t3, "[")
        rb3: int = find_sub(t3, "]")
        if lb3 < 0 or rb3 < 0:
            fail("bad index.get: " + raw)
        uses.append(parse_vreg(t3[:lb3]))
        uses.append(parse_vreg(t3[lb3 + 1:rb3]))
    elif op == "ptr.load" or op == "ptr.load4f":
        # "%N = ptr.load %base[%idx]"（stage0 IrOp::PtrLoad）。
        t3p: str = toks[1]
        lbp2: int = find_sub(t3p, "[")
        rbp2: int = find_sub(t3p, "]")
        if lbp2 < 0 or rbp2 < 0:
            fail("bad ptr.load: " + raw)
        uses.append(parse_vreg(t3p[:lbp2]))
        uses.append(parse_vreg(t3p[lbp2 + 1:rbp2]))
    elif op == "len":
        uses.append(parse_vreg(toks[1]))
    elif bin_kind(op) >= 0:
        ival = bin_kind(op)
        uses.append(parse_vreg(strip_comma(toks[1])))
        uses.append(parse_vreg(toks[2]))
    elif un_kind(op) >= 0:
        ival = un_kind(op)
        uses.append(parse_vreg(toks[1]))
    elif op == "struct.new":
        # R89：'%d = struct.new N'（N = payload 字节数）。
        ival = int(toks[1])
    elif op == "struct.copy":
        # R89：'%d = struct.copy %a, N'（值语义复制 payload）。
        stc: str = strip_ws(rest[len(op):])
        cmc: int = find_sub(stc, ",")
        if cmc < 0:
            fail("bad struct.copy: " + raw)
        uses.append(parse_vreg(strip_ws(stc[:cmc])))
        ival = int(strip_ws(stc[cmc + 1:]))
    elif op == "class.addr" or op == "obj.new":
        ival = int(toks[1][1:])
    elif op == "class.extaddr":
        rt = toks[1]
    elif (op == "field.get" or op == "field.get1" or op == "field.get1s" or
          op == "field.get2" or op == "field.get2s" or
          op == "field.get4" or op == "field.get4u" or
          op == "field.get4f" or op == "field.addr"):
        # '%N = field.get %base+off'（field.addr 同形：返回字段地址视图）
        t4: str = toks[1]
        pl: int = find_sub(t4, "+")
        if pl < 0:
            fail("bad field.get: " + raw)
        uses.append(parse_vreg(t4[:pl]))
        ival = int(t4[pl + 1:])
    elif (op == "field.set" or op == "field.set1" or op == "field.set2" or
          op == "field.set4" or op == "field.set4f"):
        # 'field.set %base+off = %v'
        t5: str = toks[1]
        pl2: int = find_sub(t5, "+")
        if pl2 < 0:
            fail("bad field.set: " + raw)
        uses.append(parse_vreg(t5[:pl2]))
        ival = int(t5[pl2 + 1:])
        uses.append(parse_vreg(toks[3]))
    elif op == "vcall.static":
        # '%d = vcall.static %self[slot](%a...)'（stage0 IrOp::VCallStatic：self
        # 只用于 vtable 解析，不进实参 —— 静态方法在实例上调用）。
        ta: str = strip_ws(rest[len(op):])
        lba: int = find_sub(ta, "[")
        rba: int = find_sub(ta, "]")
        if lba < 0 or rba < 0:
            fail("bad vcall.static: " + raw)
        ival = int(ta[lba + 1:rba])
        qa: int = find_sub(ta, "(")
        if qa < 0:
            fail("bad vcall.static: " + raw)
        uses.append(parse_vreg(strip_ws(ta[:lba])))
        atxta: str = ta[qa + 1:]
        ia: int = find_sub(atxta, ")")
        if ia >= 0:
            atxta = atxta[:ia]
        argva: list[int] = parse_call_args(atxta)
        ja: int = 0
        while ja < len(argva):
            uses.append(argva[ja])
            ja += 1
    elif op == "vcall":
        # '%d = vcall %self[slot](%self, %a...)'
        t6: str = rest[len(op):]
        t6 = strip_ws(t6)
        lb6: int = find_sub(t6, "[")
        rb6: int = find_sub(t6, "]")
        if lb6 < 0 or rb6 < 0:
            fail("bad vcall: " + raw)
        ival = int(t6[lb6 + 1:rb6])
        q6: int = find_sub(t6, "(")
        if q6 < 0:
            fail("bad vcall: " + raw)
        argtxt6: str = t6[q6 + 1:]
        i6: int = find_sub(argtxt6, ")")
        if i6 >= 0:
            argtxt6 = argtxt6[:i6]
        uses = parse_call_args(argtxt6)
    elif op[0:6] == "super[":
        # '%d = super[cid] %self[slot](%self, %a...)'（stage0 IrOp::SuperVCall）。
        # 运行期沿实例动态 MRO 找 cid 之后的实现；限定名/方法名由类元数据补。
        t8: str = strip_ws(rest[5:])
        lb8: int = find_sub(t8, "[")
        rb8: int = find_sub(t8, "]")
        if lb8 < 0 or rb8 < 0:
            fail("bad super: " + raw)
        ival = int(t8[lb8 + 1:rb8])
        t9: str = strip_ws(t8[rb8 + 1:])
        lb9: int = find_sub(t9, "[")
        rb9: int = find_sub(t9, "]")
        if lb9 < 0 or rb9 < 0:
            fail("bad super: " + raw)
        sidx = int(t9[lb9 + 1:rb9])
        q8: int = find_sub(t9, "(")
        if q8 < 0:
            fail("bad super: " + raw)
        argtxt8: str = t9[q8 + 1:]
        i8: int = find_sub(argtxt8, ")")
        if i8 >= 0:
            argtxt8 = argtxt8[:i8]
        uses.append(parse_vreg(t9[:lb9]))
        arg8: list[int] = parse_call_args(argtxt8)
        j8: int = 0
        while j8 < len(arg8):
            uses.append(arg8[j8])
            j8 += 1
        op = "super.vcall"
    elif op == "eh.begin" or op == "eh.end" or op == "eh.landing.pad":
        # G15 零开销异常三个标记指令：无操作数；标签/调用在 gen_inst 发。
        pass
    elif op == "import.module":
        # R46：'import.module mK'（K = imports 表下标；模块名由 canonical 路径
        # 通过 lower 的池在进程内注入；asm 侧据此发 init/ready 符号地址）。
        ival = int(toks[1][1:])
    elif op == "call":
        # R46：函数值间接调用 '%d = call %f(%a, %b)'（跨模块导入函数）。
        t7: str = rest[len(op):]
        t7 = strip_ws(t7)
        q7: int = find_sub(t7, "(")
        if q7 < 0:
            fail("bad call: " + raw)
        callee: int = parse_vreg(t7[:q7])
        argtxt7: str = t7[q7 + 1:]
        i7: int = find_sub(argtxt7, ")")
        if i7 >= 0:
            argtxt7 = argtxt7[:i7]
        # callee 也是 vreg 使用（use-def/槽分配口径）：放在 uses[0]，
        # 实参从 uses[1:] 起（gen_call_indirect 同口径）。
        uses = [callee]
        arg_uses: list[int] = parse_call_args(argtxt7)
        j7: int = 0
        while j7 < len(arg_uses):
            uses.append(arg_uses[j7])
            j7 += 1
        ival = callee
    else:
        fail("unsupported IR op: " + rest)
    return Inst(s, op, dst, uses, gidx, sidx, ival, tgt, tgt2, rt, func, typ, line, -1)


def split_note(raw: str) -> list[str]:
    # 返回 [instruction_text, type, line]；type 可为空，line=0 表示无行号。
    s: str = raw
    typ: str = ""
    line: int = 0
    tp: int = find_sub(s, "  ; ")
    if tp >= 0:
        note: str = s[tp + 4:]
        s = s[:tp]
        at: int = -1
        if len(note) > 1 and note[0] == "@":
            at = 0
        else:
            j: int = len(note) - 1
            while j > 0:
                if note[j] == "@" and note[j - 1] == " ":
                    at = j
                    break
                j -= 1
        if at == 0:
            line = int(note[1:])
            typ = ""
        elif at > 0:
            line = int(note[at + 1:])
            typ = note[:at - 1]
        else:
            typ = note
    return [s, typ, str(line)]


def parse_ir(path: str) -> Module:
    text: str = read_ir_text(path)
    lines: list[str] = text.split("\n")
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
        if len(ln) > 6 and ln[0:6] == "class ":
            # 'class c0 A (1 fields, vtable: f1 f2)'（空 vtable 时 'vtable:)'）
            rest: str = ln[6:]
            sp: int = find_sub(rest, " ")
            if sp < 0:
                fail("bad class line: " + ln)
            r2: str = rest[sp + 1:]
            p: int = find_sub(r2, " (")
            if p < 0:
                fail("bad class line: " + ln)
            cname: str = r2[:p]
            tail: str = r2[p + 2:]
            fsp: int = find_sub(tail, " fields, vtable:")
            if fsp < 0:
                fail("bad class line: " + ln)
            nfields: int = int(tail[:fsp])
            vtt: str = tail[fsp + 16:]
            if len(vtt) > 0 and vtt[len(vtt) - 1] == ")":
                vtt = vtt[:len(vtt) - 1]
            vtabs: list[int] = []
            toks: list[str] = split_ws(vtt)
            k: int = 0
            while k < len(toks):
                if toks[k] == "":
                    k += 1
                    continue
                vtabs.append(int(toks[k][1:]))
                k += 1
            cls_names.append(cname)
            cls_nfields.append(nfields)
            cls_vtables.append(vtabs)
            i += 1
            continue
        if len(ln) > 7 and ln[0:7] == "global ":
            toks: list[str] = split_ws(ln)
            globals_.append(toks[2])
            gty: list[str] = []
            # R47 B04：全局类型文本可能是带空格的函数类型
            #（func(str, str, unknown=?) -> str）；按冒号之后整段取，
            # 否则截断成 func(str, 会让 module_has_unknown_vreg 漏判
            #（stage0 ir_module_needs_unknown_index 对含 unknown 形参的
            # 函数类型全局要求保留索引）。标量/类类型不受影响。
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
        if len(ln) > 7 and ln[0:7] == "string ":
            r: list[str] = parse_string_line(ln)
            strings.append(r[0])
            pubs.append(int(r[1]))
            i += 1
            continue
        if len(ln) > 5 and ln[0:5] == "func ":
            # 'func f1 add_1(s0:int, s1:int) -> int {'
            rest: str = ln[5:]
            sp: int = find_sub(rest, " ")
            if sp < 0:
                fail("bad func line: " + ln)
            fidx: int = int(rest[1:sp])
            rest2: str = rest[sp + 1:]
            q1: int = find_sub(rest2, "(")
            if q1 < 0:
                fail("bad func line: " + ln)
            irname: str = rest2[:q1]
            # R62 T-COV B12：形参列表的闭合括号必须按嵌套深度配对（函数值
            # 形参的类型文本 func(int, int) -> int 里自带括号，取第一个 ")"
            # 会把形参列表截断成 s0:func(int, int）。
            q2: int = q1 + 1
            pd: int = 1
            while q2 < len(rest2):
                pc2: str = rest2[q2]
                if pc2 == "(":
                    pd += 1
                elif pc2 == ")":
                    pd -= 1
                    if pd == 0:
                        break
                q2 += 1
            if q2 < 0:
                fail("bad func line: " + ln)
            params: list[Param] = parse_params(rest2[q1 + 1:q2])
            tail: str = rest2[q2 + 1:]
            ar: int = find_sub(tail, "-> ")
            if ar < 0:
                fail("bad func line: " + ln)
            rettxt: str = strip_end(tail[ar + 3:], " {")
            ret: str = rettxt
            slot_ty: list[str] = []
            blocks: list[Block] = []
            i += 1
            if i >= len(lines):
                fail("truncated func")
            sl: str = lines[i]
            st: str = sl
            while st != "" and st[0] == " ":
                st = st[1:]
            if st == "slots:" or len(st) > 6 and st[0:6] == "slots:":
                rest3: str = st[6:]
                # 类型里可能含空格（tuple[int, int] / func(...) -> int）：
                # 按 "s<digits>=" 的声明边界切，不按空白切。
                si: int = 0
                sn: int = len(rest3)
                while si < sn:
                    while si < sn and rest3[si] == " ":
                        si += 1
                    if si >= sn:
                        break
                    if rest3[si] != "s":
                        fail("bad slot decl at: " + rest3[si:])
                    sj: int = si + 1
                    while sj < sn and rest3[sj] >= "0" and rest3[sj] <= "9":
                        sj += 1
                    if sj >= sn or rest3[sj] != "=":
                        fail("bad slot decl: " + rest3[si:])
                    ss: int = int(rest3[si + 1:sj])
                    if len(slot_ty) != ss:
                        fail("non-contiguous slot decl: " + rest3[si:sj])
                    sj += 1
                    depth: int = 0
                    sk: int = sj
                    while sk < sn:
                        ch: int = ord(rest3[sk])
                        if rest3[sk] == "[":
                            depth += 1
                        elif rest3[sk] == "]":
                            depth -= 1
                        if depth == 0 and rest3[sk] == " ":
                            # 下一个 "s<digits>=" 是下一条声明
                            sm: int = sk + 1
                            if sm < sn and rest3[sm] == "s":
                                se: int = sm + 1
                                while se < sn and rest3[se] >= "0" and rest3[se] <= "9":
                                    se += 1
                                if se < sn and rest3[se] == "=":
                                    break
                        sk += 1
                    slot_ty.append(rest3[sj:sk])
                    si = sk
            else:
                fail("expected slots line: " + sl)
            i += 1
            cur: Block = Block(-1, "", [])
            while i < len(lines):
                cl: str = lines[i]
                if cl == "}":
                    i += 1
                    break
                if len(cl) > 2 and cl[0:2] == "bb":
                    colon: int = find_sub(cl, ":")
                    if colon < 0:
                        fail("bad block line: " + cl)
                    bnumtxt: str = cl[2:colon]
                    btoks: list[str] = split_ws(bnumtxt)
                    bnum: int = int(btoks[0])
                    bname: str = ""
                    p1: int = find_sub(cl, "(")
                    p2: int = find_sub(cl, ")")
                    if p1 >= 0 and p2 > p1:
                        bname = cl[p1 + 1:p2]
                    cur = Block(bnum, bname, [])
                    blocks.append(cur)
                    i += 1
                    continue
                if len(cl) > 3 and cl[0:2] == "  " and cl[2:3] != " ":
                    r: list[str] = split_note(cl)
                    ins: Inst = parse_inst(r[0], r[1], int(r[2]))
                    if len(blocks) == 0:
                        fail("instruction outside block")
                    blocks[len(blocks) - 1].insts.append(ins)
                    i += 1
                    continue
                fail("unexpected IR line: " + cl)
            funcs.append(Func(fidx, irname, ret, params, slot_ty, blocks))
            continue
        i += 1
    m: Module = Module(globals_, strings, pubs, funcs)
    # R59 m4-parity：canonical 路径的下一次 parse 前 lower 已判定 type_tags
    #（lang_gaps 强制开 / stage0 按需开）；纯 IR 模式恒 0。
    m.type_tags = lower_type_tags()
    ASM_TYPE_TAGS[0] = m.type_tags
    m.global_tys = globals_tys
    m.cls_names = cls_names
    m.cls_nfields = cls_nfields
    m.cls_vtables = cls_vtables
    return m
# ── 分析 ─────────────────────────────────────────────────────
# libstdc++ std::sort 的精确复刻（ranges 的排序用；相等键的相对顺序由
# introsort 的划分决定，逐字节契约要求一致，不能用稳定插入排序）。
SORT_THRESHOLD: int = 16


def srt_cmp(s: list[int], e: list[int], a: int, b: int) -> int:
    if s[a] != s[b]:
        if s[a] < s[b]:
            return 1
        return 0
    if e[a] < e[b]:
        return 1
    return 0


def srt_swap(idx: list[int], i: int, j: int) -> None:
    t: int = idx[i]
    idx[i] = idx[j]
    idx[j] = t


def srt_unguarded_linear_insert(idx: list[int], s: list[int], e: list[int], last: int) -> None:
    value: int = idx[last]
    nxt: int = last - 1
    while srt_cmp(s, e, value, idx[nxt]) == 1:
        idx[last] = idx[nxt]
        last = nxt
        nxt -= 1
    idx[last] = value


def srt_insertion_sort(idx: list[int], s: list[int], e: list[int], first: int, last: int) -> None:
    if first == last:
        return
    i: int = first + 1
    while i != last:
        if srt_cmp(s, e, idx[i], idx[first]) == 1:
            value: int = idx[i]
            j: int = i
            while j > first:
                idx[j] = idx[j - 1]
                j -= 1
            idx[first] = value
        else:
            srt_unguarded_linear_insert(idx, s, e, i)
        i += 1
