# ── R44 optspike：IR 文本 → IR 文本优化 pass（fold + DCE，opt-in，默认关）──
#
# 移植来源：src/opt/opt.cpp 的 fold_all() 核心 + src/opt/fold.cpp 的 dce_function
# （C++ 侧这组逻辑就是 -O1/-O2 的第一个 pass，见 opt.cpp PASS ORDER 注 1「fold_dce」）。
# 本 spike 只做「最小可验证核心」，子集与 C++ 的差异逐条列在 docs/arch/97-r44-optspike.md：
#   1) int 常量折叠：bin.add/sub/mul/and/or/xor（= C++ bin_is_safe_int 同集）、
#      un.neg / un.bitnot；常量条件 branch → jump（float 常量保守跳过）。
#      语义口径：pa int 就是 i64 补码回绕，与 C++ static_cast<uint64_t> 算术 + 符号回绕
#      逐位一致；不做除法/取模（除零抛异常，需要重复 C++ 的 may_raise 判据）。
#   2) DCE：dst 无读者且 op 在纯白名单里的指令整条删除（C++ inst_is_pure 的子集：
#      不收 const.str / field.get / index.get.unchecked / ptr.load / load.extern /
#      const.big / convert —— 它们进白名单前需要逐个证明 RC/异常口径，本 spike 保守收窄）。
#
# 口径：只改函数体里的指令行，不动 CFG/块编号/槽表/vreg 编号；被删行留空洞（""）。
# 门控：pa_compiler 的 --opt=fold（OPT_CFG[0]）；flag 关时本文件任何函数都不会被调用。

# 计数器：[folded, branch_folded, deleted, changed_funcs]（pa 无 global 语句，靠 list 原地改）
OPT_STATS: list[int] = [0, 0, 0, 0]

# 门控："" = 关；"fold" = 开。由 pa_compiler.main 的 --opt= 选项写入。
OPT_CFG: list[str] = [""]

OPT_BIN_INT: list[str] = ["bin.add", "bin.sub", "bin.mul", "bin.and", "bin.or", "bin.xor"]

# DCE 纯指令白名单（C++ optdetail::inst_is_pure 的 int 标量子集）
OPT_PURE: list[str] = ["const.int", "const.float", "const.none", "mov", "load.slot",
                       "load.global", "func.addr", "un.neg", "un.bitnot", "un.not",
                       "cmp.eq", "cmp.ne", "cmp.lt", "cmp.le", "cmp.gt", "cmp.ge",
                       "bin.add", "bin.sub", "bin.mul", "bin.and", "bin.or", "bin.xor",
                       "len"]


def opt_find_sub(s: str, sub: str) -> int:
    n: int = len(sub)
    i: int = 0
    while i + n <= len(s):
        if s[i:i + n] == sub:
            return i
        i += 1
    return -1


def opt_strip(s: str) -> str:
    a: int = 0
    b: int = len(s)
    while a < b and (s[a] == " " or s[a] == "\t"):
        a += 1
    while b > a and (s[b - 1] == " " or s[b - 1] == "\t"):
        b -= 1
    return s[a:b]


def opt_lead(s: str) -> int:
    a: int = 0
    while a < len(s) and s[a] == " ":
        a += 1
    return a


def opt_digits_end(s: str, i: int) -> int:
    j: int = i
    while j < len(s) and s[j] >= "0" and s[j] <= "9":
        j += 1
    return j


def opt_vregs_in(s: str) -> list[int]:
    res: list[int] = []
    i: int = 0
    while i < len(s):
        if s[i] == "%":
            j: int = opt_digits_end(s, i + 1)
            if j > i + 1:
                res.append(int(s[i + 1:j]))
            i = j
        else:
            i += 1
    return res


# 只把「def 赋值」的 " = " 当作分界线：lhs 是 vreg 或 "_"。
# 反例：`index.set %a[%b] = %c` / `field.set %a+8 = %b` 的 " = " 在操作数之后，
# 不能拿它切 uses（否则 %a/%b 不计入使用计数，DCE 会把仍被读的 load 删掉 -> 段错误）。
def opt_arrow(code: str) -> int:
    p: int = opt_find_sub(code, " = ")
    if p < 0:
        return -1
    lhs: str = opt_strip(code[:p])
    if lhs == "_":
        return p
    if len(lhs) >= 2 and lhs[0] == "%":
        j: int = opt_digits_end(lhs, 1)
        if j == len(lhs):
            return p
    return -1


# 有 dst 的指令返回 vreg 号；`_ = ...` / 无赋值指令返回 -1
def opt_inst_dst(code: str) -> int:
    p: int = opt_arrow(code)
    if p < 0:
        return -1
    lhs: str = opt_strip(code[:p])
    if len(lhs) < 2 or lhs[0] != "%":
        return -1
    j: int = opt_digits_end(lhs, 1)
    if j != len(lhs):
        return -1
    return int(lhs[1:])


def opt_inst_rhs(code: str) -> str:
    p: int = opt_arrow(code)
    if p < 0:
        return ""
    return opt_strip(code[p + 3:])


def opt_rhs_op(rhs: str) -> str:
    i: int = 0
    while i < len(rhs) and rhs[i] != " ":
        i += 1
    return rhs[:i]


def opt_in(names: list[str], nm: str) -> int:
    i: int = 0
    while i < len(names):
        if names[i] == nm:
            return 1
        i += 1
    return 0


# 一条指令读过的 vreg（去掉 "  ; " 注释后；有 dst 时跳过 lhs）
def opt_inst_uses(code: str) -> list[int]:
    p: int = opt_arrow(code)
    if p >= 0:
        return opt_vregs_in(code[p + 3:])
    return opt_vregs_in(code)


# 拆出 (code, comment)；comment 从 "  ; " 起原样保留（类型注解与 @行号）
def opt_code_of(line: str) -> str:
    p: int = opt_find_sub(line, "  ; ")
    if p < 0:
        return line
    return line[:p]


def opt_comment_of(line: str) -> str:
    p: int = opt_find_sub(line, "  ; ")
    if p < 0:
        return ""
    return line[p:]


# 注释里的类型注解（"  ; int @4" -> "int"）；无注解返回 ""
def opt_ann_type(line: str) -> str:
    com: str = opt_comment_of(line)
    if len(com) < 4:
        return ""
    rest: str = com[4:]
    j: int = 0
    while j < len(rest) and rest[j] != " ":
        j += 1
    return rest[:j]


# 解析 "%a, %b"；失败返回 (0, 0)，ok 用第三位标记更好的写法是返回 list[int]
def opt_two_vregs(s: str) -> list[int]:
    res: list[int] = []
    t: str = opt_strip(s)
    if len(t) < 2 or t[0] != "%":
        return res
    j: int = opt_digits_end(t, 1)
    if j <= 1:
        return res
    res.append(int(t[1:j]))
    rest: str = opt_strip(t[j:])
    if len(rest) < 2 or rest[0] != ",":
        return []
    t2: str = opt_strip(rest[1:])
    if len(t2) < 2 or t2[0] != "%":
        return []
    j2: int = opt_digits_end(t2, 1)
    if j2 != len(t2):
        return []
    res.append(int(t2[1:j2]))
    return res


# 解析单个 "%a"；失败返回 -1
def opt_one_vreg(s: str) -> int:
    t: str = opt_strip(s)
    if len(t) < 2 or t[0] != "%":
        return -1
    j: int = opt_digits_end(t, 1)
    if j != len(t):
        return -1
    return int(t[1:j])


# 解析 "bb12" -> 12；失败返回 -1
def opt_bb_idx(s: str) -> int:
    t: str = opt_strip(s)
    if len(t) < 3 or t[0] != "b" or t[1] != "b":
        return -1
    j: int = opt_digits_end(t, 2)
    if j != len(t) or j <= 2:
        return -1
    return int(t[2:j])


def opt_zero_list(nv: int) -> list[int]:
    res: list[int] = []
    i: int = 0
    while i < nv:
        res.append(0)
        i += 1
    return res


# 纯量 i64 回绕（pa int 即 i64；显式写出来以免依赖编译器契约）
def opt_wrap(v: int) -> int:
    # 本函数不参与折叠，只作注释性口径：pa 的 int 运算本身按 i64 补码回绕。
    return v


# 常量折叠 + 常量分支 + DCE，输入/输出都是指令行 list（同长度，被删行置 ""）
def opt_fold_func(insts: list[str]) -> tuple[list[str], int, int, int]:
    n: int = len(insts)
    work: list[str] = []
    i: int = 0
    while i < n:
        work.append(insts[i])
        i += 1
    # ── 1) vreg 上界 + int 常量表 ──
    nv: int = 0
    i = 0
    while i < n:
        vs: list[int] = opt_inst_uses(opt_code_of(work[i]))
        k: int = 0
        while k < len(vs):
            if vs[k] + 1 > nv:
                nv = vs[k] + 1
            k += 1
        i += 1
    isc: list[int] = opt_zero_list(nv)
    cv: list[int] = opt_zero_list(nv)
    i = 0
    while i < n:
        code: str = opt_code_of(work[i])
        d: int = opt_inst_dst(code)
        if d >= 0 and d < nv:
            rhs: str = opt_inst_rhs(code)
            if rhs.startswith("const.int "):
                isc[d] = 1
                cv[d] = int(rhs[10:])
        i += 1
    # ── 2) 折叠（顺序扫描，折叠结果回写常量表 -> 级联，与 C++ 同序）──
    folded: int = 0
    branches: int = 0
    i = 0
    while i < n:
        line: str = work[i]
        code: str = opt_code_of(line)
        com: str = opt_comment_of(line)
        ind: int = opt_lead(code)
        d: int = opt_inst_dst(code)
        if d < 0:
            # 常量条件 branch -> jump
            sc: str = opt_strip(code)
            if sc.startswith("branch "):
                rest: str = sc[7:]
                c: int = opt_one_vreg(rest)
                # opt_one_vreg 要求整段是单个 vreg；branch 还有两个目标，手工拆
                if len(rest) > 1 and rest[0] == "%":
                    j: int = opt_digits_end(rest, 1)
                    if j > 1:
                        c = int(rest[1:j])
                        tail: str = opt_strip(rest[j:])
                        if len(tail) > 1 and tail[0] == ",":
                            t2: str = tail[1:]
                            cut: int = opt_find_sub(t2, ",")
                            if cut > 0:
                                b1: str = opt_strip(t2[:cut])
                                b2: str = opt_strip(t2[cut + 1:])
                                if c < nv and isc[c] == 1 and opt_bb_idx(b1) >= 0 and opt_bb_idx(b2) >= 0:
                                    tgt: str = b2
                                    if cv[c] != 0:
                                        tgt = b1
                                    work[i] = code[:ind] + "jump " + tgt + com
                                    branches += 1
            i += 1
            continue
        rhs = opt_inst_rhs(code)
        op: str = opt_rhs_op(rhs)
        ann: str = opt_ann_type(line)
        folded_here: int = 0
        nvres: int = -1
        nvval: int = 0
        if ann == "int" and opt_in(OPT_BIN_INT, op) == 1:
            ops: list[int] = opt_two_vregs(rhs[len(op):])
            if len(ops) == 2 and ops[0] < nv and ops[1] < nv:
                if isc[ops[0]] == 1 and isc[ops[1]] == 1:
                    x: int = cv[ops[0]]
                    y: int = cv[ops[1]]
                    v: int = 0
                    if op == "bin.add":
                        v = x + y
                    elif op == "bin.sub":
                        v = x - y
                    elif op == "bin.mul":
                        v = x * y
                    elif op == "bin.and":
                        v = x & y
                    elif op == "bin.or":
                        v = x | y
                    else:
                        v = x ^ y
                    nvval = opt_wrap(v)
                    nvres = d
                    folded_here = 1
        elif ann == "int" and (op == "un.neg" or op == "un.bitnot"):
            a: int = opt_one_vreg(rhs[len(op):])
            if a >= 0 and a < nv and isc[a] == 1:
                x2: int = cv[a]
                v2: int = 0 - x2
                if op == "un.bitnot":
                    v2 = ~x2
                nvval = opt_wrap(v2)
                nvres = d
                folded_here = 1
        if folded_here == 1 and nvres >= 0:
            work[i] = code[:ind] + "%" + str(nvres) + " = const.int " + str(nvval) + com
            isc[nvres] = 1
            cv[nvres] = nvval
            folded += 1
            # 折叠出的常量继续参与后续同函数内折叠（C++ 的 consts[in.dst] = ...）
        i += 1
    # ── 3) DCE（使用计数 + 反复删到不动点；删一条纯指令精确递减其操作数）──
    uses: list[int] = opt_zero_list(nv)
    i = 0
    while i < n:
        if work[i] != "":
            vs2: list[int] = opt_inst_uses(opt_code_of(work[i]))
            k = 0
            while k < len(vs2):
                if vs2[k] < nv:
                    uses[vs2[k]] += 1
                k += 1
        i += 1
    deleted: int = 0
    changed: int = 1
    while changed == 1:
        changed = 0
        i = 0
        while i < n:
            if work[i] != "":
                code2: str = opt_code_of(work[i])
                d2: int = opt_inst_dst(code2)
                if d2 >= 0 and d2 < nv and uses[d2] == 0:
                    rhs2: str = opt_inst_rhs(code2)
                    if opt_in(OPT_PURE, opt_rhs_op(rhs2)) == 1:
                        vs3: list[int] = opt_inst_uses(code2)
                        k = 0
                        while k < len(vs3):
                            if vs3[k] < nv:
                                uses[vs3[k]] -= 1
                            k += 1
                        work[i] = ""
                        deleted += 1
                        changed = 1
            i += 1
    return (work, folded, branches, deleted)


# 整段 IR 文本的入口：逐函数应用 opt_fold_func，函数外的行（globals/strings/class/空行）原样透传
def opt_fold_text(text: str) -> str:
    lines: list[str] = text.split("\n")
    out: list[str] = []
    i: int = 0
    while i < len(lines):
        ln: str = lines[i]
        if ln.startswith("func "):
            out.append(ln)
            j: int = i + 1
            body: list[str] = []
            while j < len(lines) and lines[j] != "}":
                body.append(lines[j])
                j += 1
            insts: list[str] = []
            pos: list[int] = []
            k: int = 0
            while k < len(body):
                bl: str = body[k]
                if bl.startswith("  ") and not bl.startswith("  slots:"):
                    insts.append(bl)
                    pos.append(k)
                k += 1
            res: tuple[list[str], int, int, int] = opt_fold_func(insts)
            newi: list[str] = res[0]
            OPT_STATS[0] += res[1]
            OPT_STATS[1] += res[2]
            OPT_STATS[2] += res[3]
            if res[1] + res[2] + res[3] > 0:
                OPT_STATS[3] += 1
            pi: int = 0
            k = 0
            while k < len(body):
                if pi < len(pos) and pos[pi] == k:
                    if newi[pi] != "":
                        out.append(newi[pi])
                    pi += 1
                else:
                    out.append(body[k])
                k += 1
            if j < len(lines):
                out.append("}")
                i = j + 1
            else:
                i = j
            continue
        out.append(ln)
        i += 1
    return "\n".join(out)


# 门控入口：pa_compiler 只在 OPT_CFG[0] != "" 时调用
def opt_apply(text: str, name: str) -> str:
    if name == "fold":
        return opt_fold_text(text)
    raise ValueError("unknown pa opt pass: " + name)


def opt_report() -> str:
    return ("opt=" + OPT_CFG[0] + " folded=" + str(OPT_STATS[0]) +
            " branch_folded=" + str(OPT_STATS[1]) + " deleted=" + str(OPT_STATS[2]) +
            " changed_funcs=" + str(OPT_STATS[3]))
