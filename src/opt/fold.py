# ── R45 irframe：fold + DCE pass（IRInst 级；R44 文本级实现迁移到结构化框架）──
#
# 移植来源不变：C++ src/opt/fold.cpp + src/opt/opt.cpp 的 fold_all() 最小核心；
# 语义规则与 R44 selfhost/opt_fold.py **逐条相同**（int 常量折叠 bin.{add,sub,mul,
# and,or,xor} / un.{neg,bitnot}、常量条件 branch -> jump、use-count DCE），差异只有
# 实现层：R44 按「文本行 + 保留原行 + 删行留空洞」操作；R45 改为
#   ir_model.ir_parse_text -> IRInst 级改写（ir_inst_set）-> ir_model.ir_emit_text。
# 输出一致性：canonical 335 例上 R45 的 --opt=fold IR/asm 与 R44 实现逐字节相同
#（tools/selfhost_irframe_check.py 记录迁移 A/B 口径；R44 的文本 use-count 陷阱
# 由结构化 uses/defs 从根上消除）。
#
# 保守省略项（与 R44 相同；tier C/D 另建 pass）：float 折叠（NaN 真值语义）、
# un.not/Cmp/Convert 折叠（需要重复 set_const_int 的 ty 口径）、除法/取模（除零抛
# 异常，需要 opt_may_raise 判据）、DCE 纯白名单收窄（IR_PURE_OPS）。
#
# 门控：pa_compiler --opt=fold（OPT_CFG[0]，默认关）；flag 关时本文件零函数被调用。
# R46 起本文件同时是 opt 组的门控入口：--opt=licm / --opt=all 的 dispatch 也在这里
# （通过裸名调用 selfhost/opt_licm.py 的 opt_licm_text/opt_licm_report）。
# R47 起 --opt=bce 同样从这里 dispatch（opt_bce.py 的 R22 while-BCE）；R49 起
# --opt=ilv dispatch 到 opt_ilv.py（契约 = LICM→ILV；C++ 受控链 oracle `li` 即此链）；
# --opt=all = fold → inline → licm → ilv → bce（与 C++ 固定 pass 的相对顺序一致）。
# 拼接顺序（tools/selfhost_manifest.py）：lower -> ir -> opt -> pc；opt 组内
# opt_fold.py -> opt_licm.py -> opt_bce.py -> opt_ilv.py -> opt_inline.py
# （fold → inline → licm → ilv → bce）。

# 计数器：[folded, branch_folded, deleted, changed_funcs]（pa 无 global 语句，靠 list
# 原地改；与 R44 同约定）。opt_pass_fold 每调用一次累加一次（pa_compiler 每次编译只调一次）。
OPT_STATS: list[int] = [0, 0, 0, 0]

# 门控："" = 关；"fold" = 开。由 pa_compiler.main 的 --opt= 选项写入。
OPT_CFG: list[str] = ["", "0", "0", "0"]  # [pass 名, --opt-report, --opt-strict, --opt-level]

# C++ bin_is_safe_float 的文本面（fold 与 DCE 共用；int 安全集合用 ir_model 的
# IR_BIN_INT_OPS = add/sub/mul/and/or/xor）。
IR_BIN_FLOAT_SAFE: list[str] = ["bin.add", "bin.sub", "bin.mul"]

# C++ inst_is_pure 的无副作用白名单（文本 op 面）；bin/convert 另按类型判。
# 与 IR_PURE_OPS（R44 的窄白名单）分开：本表只服务 fold 的 DCE，保持 C++ 口径
# （const.str/field.get/index.get.unchecked/convert-bool 等 C++ 会删的也删）。
OPT_FOLD_PURE_LITERAL: list[str] = [
    "const.int", "const.float", "const.str", "const.big", "const.none",
    "func.addr", "func.code", "mov", "load.slot", "load.global",
    "un.neg", "un.pos", "un.bitnot", "un.not",
    "cmp.lt", "cmp.le", "cmp.gt", "cmp.ge", "cmp.eq", "cmp.ne",
    "len", "index.get.unchecked", "field.get",
]


# R44 迁移口径：R44 的 nv 只由「使用」决定（不数 def），所以「def 号 > 最大使用号」
# 的死指令 R44 不会 DCE、也不进常量表。为保持迁移前后输出**逐字节相同**，本 pass
# 沿用该 nv 口径（框架通用接口 ir_func_vreg_count 含 def，tier C/D pass 应用后者；
# 把本函数换成 ir_func_vreg_count 只会多删 241 条死 def，收益略增但会改变 R44 基线）。
def opt_use_nv(f: IRFunc) -> int:
    nv: int = 0
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            ins: IRInst = insts[ii]
            k: int = 0
            while k < len(ins.uses):
                if ins.uses[k] + 1 > nv:
                    nv = ins.uses[k] + 1
                k += 1
            ii += 1
        bi += 1
    return nv


# ── R58 fold 口径补齐（C++ opt/opt.cpp fold_all 的完整子变换面）──
# 定宽整数名字 -> [width, is_signed]（C++ common/type.h int_info_of；int 是 TyKind::Int
# 不在定宽集合里）。非定宽返回空 list。
def opt_fixed_spec(t: str) -> list[int]:
    if t == "i8":
        return [8, 1]
    if t == "i16":
        return [16, 1]
    if t == "i32":
        return [32, 1]
    if t == "u8":
        return [8, 0]
    if t == "u16":
        return [16, 0]
    if t == "u32":
        return [32, 0]
    if t == "u64":
        return [64, 0]
    return []


# C++ int_narrow_value：按定宽类型截断回绕（有符号符号扩展 / 无符号零扩展）；
# 非定宽/64 位原样（pa 的 int 本身就是 i64，位模式即 C++ static_cast<int64_t>）。
def opt_narrow(t: str, v: int) -> int:
    spec: list[int] = opt_fixed_spec(t)
    if len(spec) == 0 or spec[0] == 64:
        return v
    bits: int = spec[0]
    mask: int = (1 << bits) - 1
    w: int = v & mask
    if spec[1] == 1 and w >= (1 << (bits - 1)):
        w -= 1 << bits
    return w


# const.float 文本 = stage0 IR dump 的 std::format("{}", double)（最短往返十进制；
# 定长/科学按谁短用谁、平手取定长，指数至少两位带符号）。镜像 lower_base.float_ir_text
# （lower 组在 opt 组之前，但 plain Python 参考 harness 的 exec 列表只含 ir/opt 组，
# 所以这里保留一份 opt 组自包含拷贝；两处算法一致，改动需同步）。
def opt_float_text(v: float) -> str:
    if v != v:
        return "nan"
    if v > 1.7976931348623157e308:
        return "inf"
    if v < -1.7976931348623157e308:
        return "-inf"
    neg: int = 0
    x: float = v
    if v < 0.0:
        neg = 1
        x = 0.0 - v
    if x == 0.0:
        # R61：负零（-0.0 < 0.0 为 False）—— std::format("{}", -0.0) = "-0"。
        s0: str = str(v)
        if len(s0) > 0 and s0[0] == "-":
            return "-0"
        return "0"
    s: str = str(x)
    epos: int = s.find("e")
    ex: int = 0
    mant: str = s
    if epos >= 0:
        mant = s[0:epos]
        ex = int(s[epos + 1:len(s)])
    dot: int = mant.find(".")
    ip: str = mant
    fp: str = ""
    if dot >= 0:
        ip = mant[0:dot]
        fp = mant[dot + 1:len(mant)]
    digits: str = ip + fp
    decpt: int = len(ip) + ex
    zi: int = 0
    while zi + 1 < len(digits) and digits[zi] == "0":
        zi += 1
    digits = digits[zi:len(digits)]
    decpt = decpt - zi
    while len(digits) > 1 and digits[len(digits) - 1] == "0":
        digits = digits[0:len(digits) - 1]
    n: int = len(digits)
    fixed: str = ""
    kz: int = 0
    if decpt <= 0:
        fixed = "0."
        while kz < 0 - decpt:
            fixed += "0"
            kz += 1
        fixed += digits
    elif decpt >= n:
        fixed = digits
        while kz < decpt - n:
            fixed += "0"
            kz += 1
    else:
        fixed = digits[0:decpt] + "." + digits[decpt:n]
    sci: str = digits[0:1]
    if n > 1:
        sci += "." + digits[1:n]
    sci += "e"
    es: int = decpt - 1
    if es < 0:
        sci += "-"
        es = 0 - es
    else:
        sci += "+"
    if es < 10:
        sci += "0"
    sci += str(es)
    out: str = fixed
    if len(sci) < len(fixed):
        out = sci
    if neg == 1:
        return "-" + out
    return out


# C++ consts 里某个 vreg 的整数值（float 常量按 static_cast<int64_t> 截断）。
def opt_val_i(cv: list[int], cf: list[float], isf: list[int], v: int) -> int:
    if isf[v] == 1:
        return int(cf[v])
    return cv[v]


# C++ consts 里某个 vreg 的 double 值（int 常量 static_cast<double>）。
def opt_val_f(cv: list[int], cf: list[float], isf: list[int], v: int) -> float:
    if isf[v] == 1:
        return cf[v]
    return float(cv[v])


# const.float 文本 -> double（镜像 asm_analysis.f64_bits 的文本面：inf/-inf/nan 特判，
# 其余 float() 还原最短往返十进制）。
def opt_parse_float_text(txt: str) -> float:
    if txt == "nan":
        return float("nan")
    if txt == "inf":
        return float("inf")
    if txt == "-inf":
        return float("-inf")
    return float(txt)


# vreg 常量表：扫 const.int / const.float 定义（vreg 单赋值 => 常量静态；与 C++
# fold_all 的 consts 同口径，不做支配检查）。返回四个等长 list：
#   isc: 1=整数常量；cv: i64 值；isf: 1=float 常量；cf: double 值。
def opt_const_table(f: IRFunc, nv: int) -> tuple[list[int], list[int], list[int], list[float]]:
    isc: list[int] = ir_zero_list(nv)
    cv: list[int] = ir_zero_list(nv)
    isf: list[int] = ir_zero_list(nv)
    # pa 编译器拒绝 list[int] -> list[float] 的 coerce（stage1 L5 自编译门槛），
    # 这里按元素 append(0.0) 直接建 float 表。
    cf: list[float] = []
    zi0: int = 0
    while zi0 < nv:
        cf.append(0.0)
        zi0 += 1
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            ins: IRInst = insts[ii]
            if ins.dst >= 0 and ins.dst < nv:
                if ins.op == "const.int":
                    isc[ins.dst] = 1
                    cv[ins.dst] = ir_parse_int_text(ins.args, "const.int")
                elif ins.op == "const.float":
                    isf[ins.dst] = 1
                    cf[ins.dst] = opt_parse_float_text(ins.args)
            ii += 1
        bi += 1
    return (isc, cv, isf, cf)


# vreg -> 定义指令的注解类型（C++ fn.vreg_ty 的文本面：用于 convert 的源类型
# U64->float 口径与 cmp 的无符号比较）。
def opt_def_types(f: IRFunc, nv: int) -> list[str]:
    out: list[str] = []
    i: int = 0
    while i < nv:
        out.append("")
        i += 1
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            ins: IRInst = insts[ii]
            if ins.dst >= 0 and ins.dst < nv:
                out[ins.dst] = ins.typ
            ii += 1
        bi += 1
    return out


# 折叠单条指令；返回 1 = 折了（常量表已级联更新），0 = 没折。逐条对应 C++
# opt/opt.cpp fold_all 的扫描体（R58 起补全 Cmp/Convert/un.not/float/定宽回绕，
# 不再是 R44 的 int 子集）：
#   * 只有 def 指令参与常量折叠（branch 单独处理）；操作数必须在常量表里（不查支配）；
#   * 结果类型取指令注解 typ（= C++ Inst::ty），定宽整数结果按 int_narrow_value 回绕；
#   * i64 补码回绕由 pa 的 int 运算本身保证（与 C++ uint64 算术 + 符号回绕逐位一致）。
def opt_fold_inst(ins: IRInst, isc: list[int], cv: list[int], isf: list[int],
                  cf: list[float], nv: int, dtype: list[str]) -> int:
    op: str = ins.op
    vs2: list[int] = ins.uses
    if op == "branch" and ins.dst < 0:
        # 常量条件 branch -> jump（C++ 口径：int/float 常量都折；float NaN 为真）。
        if len(vs2) != 1 or vs2[0] >= nv:
            return 0
        a: int = vs2[0]
        if isc[a] != 1 and isf[a] != 1:
            return 0
        truth: int = 0
        if isf[a] == 1:
            if cf[a] != 0.0 or cf[a] != cf[a]:
                truth = 1
        elif cv[a] != 0:
            truth = 1
        tg: list[int] = ir_inst_bb_targets(ins)
        if len(tg) != 2:
            return 0
        tgt: int = tg[1]
        if truth == 1:
            tgt = tg[0]
        ir_inst_set(ins, -1, 0, "jump", "bb" + str(tgt))
        return 1
    if ins.dst < 0 or ins.dst >= nv:
        return 0
    dst: int = ins.dst
    t: str = ins.typ
    if len(op) >= 4 and op[0:4] == "bin.":
        if len(vs2) != 2 or vs2[0] >= nv or vs2[1] >= nv:
            return 0
        a = vs2[0]
        b: int = vs2[1]
        if (isc[a] != 1 and isf[a] != 1) or (isc[b] != 1 and isf[b] != 1):
            return 0
        if t != "float" and (isf[a] == 1 or isf[b] == 1):
            return 0
        if t == "float":
            if ir_op_in(IR_BIN_FLOAT_SAFE, op) == 0:
                return 0
            xf: float = opt_val_f(cv, cf, isf, a)
            yf: float = opt_val_f(cv, cf, isf, b)
            vf: float = 0.0
            if op == "bin.add":
                vf = xf + yf
            elif op == "bin.sub":
                vf = xf - yf
            else:
                vf = xf * yf
            ir_inst_set(ins, dst, 0, "const.float", opt_float_text(vf))
            isc[dst] = 0
            isf[dst] = 1
            cf[dst] = vf
            return 1
        if ir_op_in(IR_BIN_INT_OPS, op) == 0:
            return 0
        x: int = opt_val_i(cv, cf, isf, a)
        y: int = opt_val_i(cv, cf, isf, b)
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
        v = opt_narrow(t, v)
        ir_inst_set(ins, dst, 0, "const.int", str(v))
        isc[dst] = 1
        isf[dst] = 0
        cv[dst] = v
        return 1
    if len(op) >= 3 and op[0:3] == "un.":
        if len(vs2) != 1 or vs2[0] >= nv:
            return 0
        a = vs2[0]
        if isc[a] != 1 and isf[a] != 1:
            return 0
        if t == "float":
            if op != "un.neg":
                return 0
            # R61：必须用一元负号（C++ set_const_float(in, -x)）而不是 0.0-x ——
            # 后者对 +0.0 得 +0.0，丢负零（-0.0 的 const.float 文本是 "-0"）。
            vf = -opt_val_f(cv, cf, isf, a)
            ir_inst_set(ins, dst, 0, "const.float", opt_float_text(vf))
            isc[dst] = 0
            isf[dst] = 1
            cf[dst] = vf
            return 1
        x = opt_val_i(cv, cf, isf, a)
        v = 0
        if op == "un.neg":
            v = opt_narrow(t, 0 - x)
        elif op == "un.bitnot":
            v = opt_narrow(t, ~x)
        elif op == "un.not":
            if isf[a] == 1:
                if cf[a] != 0.0:
                    v = 0
                else:
                    v = 1
            elif x != 0:
                v = 0
            else:
                v = 1
        else:
            return 0
        ir_inst_set(ins, dst, 0, "const.int", str(v))
        isc[dst] = 1
        isf[dst] = 0
        cv[dst] = v
        return 1
    if op == "convert":
        if len(vs2) != 1 or vs2[0] >= nv:
            return 0
        a = vs2[0]
        if isc[a] != 1 and isf[a] != 1:
            return 0
        if t == "" or t == "str":
            return 0
        if t == "bool":
            v = 0
            if isf[a] == 1:
                if cf[a] != 0.0:
                    v = 1
            elif cv[a] != 0:
                v = 1
            ir_inst_set(ins, dst, 0, "const.int", str(v))
            isc[dst] = 1
            isf[dst] = 0
            cv[dst] = v
            return 1
        if t == "int":
            v = 0
            if isf[a] == 1:
                d: float = cf[a]
                if not (d >= -9.2e18 and d <= 9.2e18):
                    return 0
                v = int(d)
            else:
                v = cv[a]
            ir_inst_set(ins, dst, 0, "const.int", str(v))
            isc[dst] = 1
            isf[dst] = 0
            cv[dst] = v
            return 1
        if len(opt_fixed_spec(t)) > 0:
            raw: int = 0
            if isf[a] == 1:
                d = cf[a]
                if not (d >= -9.2e18 and d <= 9.2e18):
                    return 0
                raw = int(d)
            else:
                raw = cv[a]
            v = opt_narrow(t, raw)
            ir_inst_set(ins, dst, 0, "const.int", str(v))
            isc[dst] = 1
            isf[dst] = 0
            cv[dst] = v
            return 1
        if t == "float":
            vf = 0.0
            if isf[a] == 1:
                vf = cf[a]
            elif a < len(dtype) and dtype[a] == "u64" and cv[a] < 0:
                # u64 -> double 必须按无符号解释；负数 i64 的位模式 >= 2^63。
                # 2^64 用 float 常量（double 可精确表示），不做逐位仿真。
                vf = float(cv[a]) + 18446744073709551616.0
            else:
                vf = float(cv[a])
            ir_inst_set(ins, dst, 0, "const.float", opt_float_text(vf))
            isc[dst] = 0
            isf[dst] = 1
            cf[dst] = vf
            return 1
        return 0
    if len(op) >= 4 and op[0:4] == "cmp.":
        if len(vs2) != 2 or vs2[0] >= nv or vs2[1] >= nv:
            return 0
        a = vs2[0]
        b = vs2[1]
        if (isc[a] != 1 and isf[a] != 1) or (isc[b] != 1 and isf[b] != 1):
            return 0
        res: int = 0
        if isf[a] == 1 or isf[b] == 1:
            xf = opt_val_f(cv, cf, isf, a)
            yf = opt_val_f(cv, cf, isf, b)
            if op == "cmp.lt":
                if xf < yf:
                    res = 1
            elif op == "cmp.le":
                if xf <= yf:
                    res = 1
            elif op == "cmp.gt":
                if xf > yf:
                    res = 1
            elif op == "cmp.ge":
                if xf >= yf:
                    res = 1
            elif op == "cmp.eq":
                if xf == yf:
                    res = 1
            elif xf != yf:
                res = 1
        else:
            x = cv[a]
            y = cv[b]
            uns: int = 0
            if a < len(dtype) and dtype[a] == "u64":
                uns = 1
            if uns == 1 and ((x < 0) != (y < 0)):
                # 无符号比较：异号时负数侧是 >=2^63 的大数。lt/le -> 非负侧更小，
                # gt/ge -> 负数侧更大；eq/ne 直接比位模式。
                xn: int = 0
                if x < 0:
                    xn = 1
                if op == "cmp.lt" or op == "cmp.le":
                    if xn == 0:
                        res = 1
                elif op == "cmp.gt" or op == "cmp.ge":
                    if xn == 1:
                        res = 1
                elif op == "cmp.eq":
                    res = 0
                else:
                    res = 1
            elif op == "cmp.lt":
                if x < y:
                    res = 1
            elif op == "cmp.le":
                if x <= y:
                    res = 1
            elif op == "cmp.gt":
                if x > y:
                    res = 1
            elif op == "cmp.ge":
                if x >= y:
                    res = 1
            elif op == "cmp.eq":
                if x == y:
                    res = 1
            elif x != y:
                res = 1
        ir_inst_set(ins, dst, 0, "const.int", str(res))
        isc[dst] = 1
        isf[dst] = 0
        cv[dst] = res
        return 1
    return 0


# C++ fold.cpp inst_is_pure（fold 的 DCE 口径；fn=nullptr 的 convert 保守判据）：
#   * bin：str/complex 目标不纯；float 只认 add/sub/mul；其余按 int 安全集合；
#   * convert：str 目标不纯；目标 Int（i64）在无函数上下文时 opt_may_raise 保守算
#     可能抛 -> 不纯；目标 Bool/定宽整数/float 纯；其它目标不纯。
def opt_inst_pure(ins: IRInst) -> int:
    op: str = ins.op
    if ir_op_in(OPT_FOLD_PURE_LITERAL, op) == 1:
        return 1
    if len(op) >= 4 and op[0:4] == "bin.":
        t: str = ins.typ
        if t == "str" or t == "complex":
            return 0
        if t == "float":
            return ir_op_in(IR_BIN_FLOAT_SAFE, op)
        return ir_op_in(IR_BIN_INT_OPS, op)
    if op == "convert":
        t = ins.typ
        if t == "" or t == "int" or t == "str":
            return 0
        if t == "bool" or t == "float" or len(opt_fixed_spec(t)) > 0:
            return 1
        return 0
    return 0


# 单函数折叠 + DCE；返回 [folded, branch_folded, deleted, changed]（与 R44 的
# opt_fold_func 返回值同构，changed 是本函数是否被改过）。
# R58（T-OPT fold 口径复核）：DCE/常量表 nv 改用 ir_func_vreg_count（= C++
# fn.vreg_ty.size() 口径：lower meta 就绪时含幽灵 vreg；plain 参考实现退文本最大
# vreg+1）。R44/R45 的 opt_use_nv（只看使用）会让「def 号 > 最大使用号」的死指令
# 不被 DCE —— 实测 canonical 455 上 C++ fold 与 pa fold 有 164 例差在此，是 -O2 全链
# 逐字节的首要缺口（R57 文档 §5.4 列的待复核项）。
def opt_fold_func(f: IRFunc) -> list[int]:
    nv: int = ir_func_vreg_count(f)
    ct: tuple[list[int], list[int], list[int], list[float]] = opt_const_table(f, nv)
    isc: list[int] = ct[0]
    cv: list[int] = ct[1]
    isf: list[int] = ct[2]
    cf: list[float] = ct[3]
    dtype: list[str] = opt_def_types(f, nv)
    folded: int = 0
    branches: int = 0
    # ── 1) 顺序扫描折叠（结果回写常量表 => 级联，与 C++ 同序）──
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            ins: IRInst = insts[ii]
            hit: int = opt_fold_inst(ins, isc, cv, isf, cf, nv, dtype)
            if hit == 1:
                if ins.op == "jump" and ins.dst < 0:
                    branches += 1
                else:
                    folded += 1
            ii += 1
        bi += 1
    # ── 2) DCE：使用计数 + 反复删到不动点（删纯指令时精确递减操作数计数）──
    ud: IRUseDef = ir_func_use_def(f)
    uses: list[int] = ud.uses
    deleted: int = 0
    changed: int = 1
    while changed == 1:
        changed = 0
        bi = 0
        while bi < len(f.blocks):
            insts = f.blocks[bi].insts
            keep: list[IRInst] = []
            ii = 0
            while ii < len(insts):
                ins = insts[ii]
                dead: int = 0
                if ins.dst >= 0 and (ins.dst >= nv or uses[ins.dst] == 0):
                    if opt_inst_pure(ins) == 1:
                        dead = 1
                if dead == 1:
                    k: int = 0
                    while k < len(ins.uses):
                        if ins.uses[k] < nv:
                            uses[ins.uses[k]] -= 1
                        k += 1
                    deleted += 1
                    changed = 1
                else:
                    keep.append(ins)
                ii += 1
            f.blocks[bi].insts = keep
            bi += 1
    changed_funcs: int = 0
    if folded + branches + deleted > 0:
        changed_funcs = 1
    res: list[int] = [folded, branches, deleted, changed_funcs]
    return res


# 框架 pass 入口（ir_run_pass 的 "fold" dispatch；返回本次增量，累加进 OPT_STATS）。
def opt_pass_fold(m: IRModule) -> list[int]:
    folded: int = 0
    branches: int = 0
    deleted: int = 0
    changed_funcs: int = 0
    fi: int = 0
    while fi < len(m.funcs):
        r: list[int] = opt_fold_func(m.funcs[fi])
        folded += r[0]
        branches += r[1]
        deleted += r[2]
        changed_funcs += r[3]
        fi += 1
    OPT_STATS[0] += folded
    OPT_STATS[1] += branches
    OPT_STATS[2] += deleted
    OPT_STATS[3] += changed_funcs
    res: list[int] = [folded, branches, deleted, changed_funcs]
    return res


# 模块级入口（文本 -> 文本）：解析 -> 跑 pass -> 发射。供 harness/plain Python 参考
# 实现复用；pa_compiler 走 opt_apply（同一路径）。
def opt_fold_text(text: str) -> str:
    m: IRModule = ir_parse_text(text)
    opt_pass_fold(m)
    return ir_emit_text(m)


# 门控入口：pa_compiler 只在 OPT_CFG[0] != "" 时调用（默认路径零调用）。
# R46：新增 "licm"（单一 LICM）与 "all"（fold → licm，与 C++ 固定 pass 顺序的
# fold → licm 相对次序一致；C++ 中间还有 inline 等尚未移植的 pass）。
def opt_apply(text: str, name: str) -> str:
    if ir_find_char(name, ",", 0) >= 0:
        return opt_chain_text(text, name)
    if name == "fold":
        return opt_fold_text(text)
    if name == "licm":
        return opt_licm_text(text)
    if name == "ilv":
        return opt_ilv_text(text)
    if name == "inline":
        return opt_inline_text(text)
    if name == "self_unroll":
        return opt_selfun_text(text)
    # R59 T-OPT：C++ exc_direct（槽 #6；只对带 land.direct 直跳结构的输入生效）。
    if name == "exc_direct":
        return opt_exc_direct_text(text)
    if name == "bce":
        return opt_bce_text(text)
    if name == "ifconv":
        return opt_ifconv_text(text)
    # R59：C++ global_promote.cpp 的 promote_globals_in_loops（槽 #14，默认开）。
    if name == "gpromote":
        return opt_gpromote_text(text)
    # R57 T-OPT：C++ forward.cpp 的两个 pass（槽 #8/#19 槽位转发、#10 全局转发）。
    if name == "forward_slot_loads":
        return opt_fwd_text(text)
    if name == "forward_global_loads":
        return opt_fwg_text(text)
    # R59 T-OPT：C++ src/opt/dict_bump.cpp / dict_fuse.cpp（槽 #11 / #12+#15）。
    if name == "dict_bump":
        return opt_dict_bump_text(text)
    if name == "dict_tryget":
        return opt_dict_tryget_text(text)
    # R57c T-OPT：C++ loop_rotate.cpp 的两个调度点（槽 #18 旧形状 / #26 通用形状）。
    if name == "rotate_old":
        return opt_rotate_old_text(text)
    if name == "rotate_relaxed":
        return opt_rotate_relaxed_text(text)
    # R57c T-OPT：C++ rc.cpp 的两个 pass（槽 #27/#30）。
    if name == "rc_redundant_pairs":
        return opt_rc_redundant_pairs_text(text)
    # R59 T-OPT：C++ parity_fuse（#28）与 rc_unknown_specialize（#29）。
    if name == "parity_fuse":
        return opt_parity_fuse_text(text)
    if name == "rc_unknown_specialize":
        return opt_rc_unknown_specialize_text(text)
    if name == "rc_immortal_elide":
        return opt_rc_immortal_elide_text(text)
    # R59 T-OPT：晚序三连（C++ 槽 #32/#33/#34；单 pass oracle / A-B 用）。
    if name == "list_data_ptr":
        return opt_lptr_text(text)
    if name == "and_chain":
        return opt_and_text(text)
    if name == "arg_hoist":
        return opt_arg_text(text)
    # R59：C++ cse.cpp 的 cse_function（槽 #20 cse#1，默认开；#22 cse#2 门控不开）。
    if name == "cse":
        return opt_cse_text(text)
    # R60 P0：C++ intloop.cpp 的 thread_jump_blocks（槽 #23，loop_opt&1 默认开）。
    if name == "thread_jump_blocks":
        return opt_jump_text(text)
    if name == "all":
        return opt_pipeline_text(text)
    if name == "pipe":
        # R56 optpipe：可扩展 -O2 管线（selfhost/opt_pipe.py 的 PIPE 顺序表；只跑已移植
        # 的 C++ 槽位，未移植槽跳过并在报告里记账；OPT_CFG[2]=1 = --opt-strict 逐槽拒绝）。
        strict: int = 0
        if len(OPT_CFG) > 2 and OPT_CFG[2] == "1":
            strict = 1
        report: int = 0
        if len(OPT_CFG) > 1 and OPT_CFG[1] == "1":
            report = 1
        return opt_pipe_text(text, strict, report)
    raise ValueError("unknown pa opt pass: " + name)


# R56：逗号链（受控链 oracle / 调试用）：--opt=licm,ifconv 按给定顺序跑已注册 pass，
# 一次 parse、一次 emit。用于「licm → ifconv」这类 C++ 相对顺序子链与 C++ 单 pass/链
# oracle 逐字节对拍（与 R48 ILV 的 'li' 受控链同口径）；未知 pass 名 fail-closed。
def opt_chain_text(text: str, spec: str) -> str:
    m: IRModule = ir_parse_text(text)
    parts: list[str] = ir_split_top_commas(spec)
    i: int = 0
    while i < len(parts):
        p: str = ir_strip(parts[i])
        if p != "":
            if ir_pass_registered(p) == 0:
                raise ValueError("unknown pa opt pass in chain: " + p)
            ir_run_pass(m, p)
        i += 1
    ir_dbg_origin_record(m)
    return ir_emit_text(m)


# 组合管线：一次 parse，fold -> licm -> ilv -> bce（与 C++ 固定 pass 相对顺序一致；
# 四个 pass 都只经框架 API 改写）。
def opt_pipeline_text(text: str) -> str:
    m: IRModule = ir_parse_text(text)
    opt_pass_fold(m)
    opt_pass_inline(m)
    opt_pass_licm(m)
    opt_pass_ilv(m)
    opt_pass_bce(m)
    ir_dbg_origin_record(m)
    return ir_emit_text(m)


def opt_report() -> str:
    if ir_find_char(OPT_CFG[0], ",", 0) >= 0:
        return "opt=chain " + OPT_CFG[0]
    if OPT_CFG[0] == "licm":
        return opt_licm_report()
    if OPT_CFG[0] == "ilv":
        return opt_ilv_report()
    if OPT_CFG[0] == "bce":
        return opt_bce_report()
    if OPT_CFG[0] == "inline":
        return opt_inline_report()
    if OPT_CFG[0] == "self_unroll":
        return opt_selfun_report()
    if OPT_CFG[0] == "exc_direct":
        return opt_exc_report()
    if OPT_CFG[0] == "all":
        return (ir_stats_text("fold", OPT_STATS) + chr(10) + opt_inline_report() +
                chr(10) + opt_licm_report() + chr(10) + opt_ilv_report() +
                chr(10) + opt_bce_report())
    if OPT_CFG[0] == "ifconv":
        return opt_ifconv_report()
    if OPT_CFG[0] == "gpromote":
        return opt_gpromote_report()
    if OPT_CFG[0] == "forward_slot_loads":
        return opt_fwd_report()
    if OPT_CFG[0] == "forward_global_loads":
        return opt_fwg_report()
    if OPT_CFG[0] == "dict_bump":
        return opt_dict_bump_report()
    if OPT_CFG[0] == "dict_tryget":
        return opt_dict_tryget_report()
    if OPT_CFG[0] == "rotate_old" or OPT_CFG[0] == "rotate_relaxed":
        return opt_rotate_report()
    if OPT_CFG[0] == "rc_redundant_pairs":
        return opt_rc_pair_report()
    if OPT_CFG[0] == "parity_fuse":
        return opt_parity_report()
    if OPT_CFG[0] == "rc_unknown_specialize":
        return opt_rc_unknown_report()
    if OPT_CFG[0] == "rc_immortal_elide":
        return opt_rc_immortal_report()
    if OPT_CFG[0] == "list_data_ptr":
        return opt_lptr_report()
    if OPT_CFG[0] == "and_chain":
        return opt_and_report()
    if OPT_CFG[0] == "arg_hoist":
        return opt_arg_report()
    if OPT_CFG[0] == "cse":
        return opt_cse_report()
    if OPT_CFG[0] == "thread_jump_blocks":
        return opt_jump_report()
    if OPT_CFG[0] == "pipe":
        return opt_pipe_report()
    return ir_stats_text(OPT_CFG[0], OPT_STATS)
