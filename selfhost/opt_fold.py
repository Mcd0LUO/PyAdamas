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


# vreg 常量表：扫 const.int 定义（vreg 单赋值 => 常量静态；与 C++ fold_all 同口径，
# 不做支配检查）。返回两个等长 list（isc: 1=已知常量；cv: i64 值）。
def opt_const_table(f: IRFunc, nv: int) -> tuple[list[int], list[int]]:
    isc: list[int] = ir_zero_list(nv)
    cv: list[int] = ir_zero_list(nv)
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            ins: IRInst = insts[ii]
            if ins.op == "const.int" and ins.dst >= 0 and ins.dst < nv:
                isc[ins.dst] = 1
                cv[ins.dst] = ir_parse_int_text(ins.args, "const.int")
            ii += 1
        bi += 1
    return (isc, cv)


# 折叠单条指令；返回 1 = 折了（isc/cv 已级联更新），0 = 没折。语义与 R44 的
# opt_fold_func 第 2 步逐步对应：
#   * 只有 def 指令参与常量折叠（branch 单独处理）；
#   * bin/un 只在注解类型 == "int" 时折（R44 的 opt_ann_type(line) == "int"）；
#   * 操作数必须都在常量表里（不查支配，与 C++/R44 一致）；
#   * i64 补码回绕由 pa 的 int 运算本身保证（与 C++ uint64 算术 + 符号回绕逐位一致）。
def opt_fold_inst(ins: IRInst, isc: list[int], cv: list[int], nv: int) -> int:
    if ins.op == "branch" and ins.dst < 0:
        # 常量条件 branch -> jump（float 常量不在 const.int 表里 => 保守跳过）。
        vs: list[int] = ins.uses
        if len(vs) != 1 or vs[0] >= nv or isc[vs[0]] != 1:
            return 0
        tg: list[int] = ir_inst_bb_targets(ins)
        if len(tg) != 2:
            return 0
        tgt: int = tg[1]
        if cv[vs[0]] != 0:
            tgt = tg[0]
        ir_inst_set(ins, -1, 0, "jump", "bb" + str(tgt))
        return 1
    if ins.dst < 0 or ins.typ != "int":
        return 0
    if ins.dst >= nv:
        # R44 原始实现此处会越界（语料未命中）；按 nv 口径保守跳过。
        return 0
    op: str = ins.op
    vs2: list[int] = ins.uses
    if ir_op_in(IR_BIN_INT_OPS, op) == 1:
        if len(vs2) != 2 or vs2[0] >= nv or vs2[1] >= nv:
            return 0
        if isc[vs2[0]] != 1 or isc[vs2[1]] != 1:
            return 0
        x: int = cv[vs2[0]]
        y: int = cv[vs2[1]]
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
        ir_inst_set(ins, ins.dst, 0, "const.int", str(v))
        isc[ins.dst] = 1
        cv[ins.dst] = v
        return 1
    if ir_op_in(IR_UN_INT_OPS, op) == 1:
        if len(vs2) != 1 or vs2[0] >= nv or isc[vs2[0]] != 1:
            return 0
        x2: int = cv[vs2[0]]
        v2: int = 0 - x2
        if op == "un.bitnot":
            v2 = ~x2
        ir_inst_set(ins, ins.dst, 0, "const.int", str(v2))
        isc[ins.dst] = 1
        cv[ins.dst] = v2
        return 1
    return 0


# 单函数折叠 + DCE；返回 [folded, branch_folded, deleted, changed]（与 R44 的
# opt_fold_func 返回值同构，changed 是本函数是否被改过）。
def opt_fold_func(f: IRFunc) -> list[int]:
    nv: int = opt_use_nv(f)
    ct: tuple[list[int], list[int]] = opt_const_table(f, nv)
    isc: list[int] = ct[0]
    cv: list[int] = ct[1]
    folded: int = 0
    branches: int = 0
    # ── 1) 顺序扫描折叠（结果回写常量表 => 级联，与 C++ 同序）──
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            ins: IRInst = insts[ii]
            hit: int = opt_fold_inst(ins, isc, cv, nv)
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
                if ins.dst >= 0 and ins.dst < nv and uses[ins.dst] == 0:
                    if ir_op_in(IR_PURE_OPS, ins.op) == 1:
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
    if name == "bce":
        return opt_bce_text(text)
    if name == "ifconv":
        return opt_ifconv_text(text)
    # R57 T-OPT：C++ forward.cpp 的两个 pass（槽 #8/#19 槽位转发、#10 全局转发）。
    if name == "forward_slot_loads":
        return opt_fwd_text(text)
    if name == "forward_global_loads":
        return opt_fwg_text(text)
    # R57c T-OPT：C++ loop_rotate.cpp 的两个调度点（槽 #18 旧形状 / #26 通用形状）。
    if name == "rotate_old":
        return opt_rotate_old_text(text)
    if name == "rotate_relaxed":
        return opt_rotate_relaxed_text(text)
    # R57c T-OPT：C++ rc.cpp 的两个 pass（槽 #27/#30）。
    if name == "rc_redundant_pairs":
        return opt_rc_redundant_pairs_text(text)
    if name == "rc_immortal_elide":
        return opt_rc_immortal_elide_text(text)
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
    if OPT_CFG[0] == "all":
        return (ir_stats_text("fold", OPT_STATS) + chr(10) + opt_inline_report() +
                chr(10) + opt_licm_report() + chr(10) + opt_ilv_report() +
                chr(10) + opt_bce_report())
    if OPT_CFG[0] == "ifconv":
        return opt_ifconv_report()
    if OPT_CFG[0] == "forward_slot_loads":
        return opt_fwd_report()
    if OPT_CFG[0] == "forward_global_loads":
        return opt_fwg_report()
    if OPT_CFG[0] == "rotate_old" or OPT_CFG[0] == "rotate_relaxed":
        return opt_rotate_report()
    if OPT_CFG[0] == "rc_redundant_pairs":
        return opt_rc_pair_report()
    if OPT_CFG[0] == "rc_immortal_elide":
        return opt_rc_immortal_report()
    if OPT_CFG[0] == "pipe":
        return opt_pipe_report()
    return ir_stats_text(OPT_CFG[0], OPT_STATS)
