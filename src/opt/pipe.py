# ── R56 optpipe：pa 侧 -O2 管线框架（pass 顺序表 / 注册 / 报告 / fail-closed）──
#
# 目标（docs/arch/120-selfhost-replace-cpp-plan.md M2）：C++ 生产 -O2 的 pass 顺序由
# src/opt/opt.cpp 的 PASS ORDER CONTRACT（PASS-ORDER-BEGIN/END 注释块，tools/check_pass_order.py
# 校验）固定；pa 要逐字节复现 stage0 -O2，就必须按**同一相对顺序**执行同一批 pass。
# 本文件把该契约落成 pa 侧唯一顺序表 + 管线驱动：
#
#   PIPE_SLOT   C++ 槽号（1..N，与 opt.cpp 注释表一一对应；重复调度各占一槽）
#   PIPE_CPP    该槽在 C++ 侧的名字（注释表 / opt_stats 名）
#   PIPE_PA     该槽对应的 pa pass 名（"" = 尚未移植，M2 缺口）
#   PIPE_GATE   该槽的门控说明（默认开/默认关/loop_opt 位/opt-in env；"" = 无条件）
#
# 执行语义：
#   * 管线 = 按 PIPE_SLOT 升序执行 PIPE_PA 非空的槽（C++ 相对顺序不变）；未移植槽
#     **跳过并记录**（opt_pipe_missing），不会静默假装 -O2 完整。
#   * 门控默认关的槽（tailr1 / inline_tuple_load / devirt 族）在 pa 侧没有对应 pass
#     时不需要实现——默认产物不含它们；标 "default-off" 便于 M2 对账。
#   * fail-closed：未知 pass 名 / 未注册 pass / pass 抛 ValueError 一律向上传播，
#     pa_compiler 捕获后 exit 2（不产出 .s），绝不静默跳过。
#   * `--opt-strict`：若本次管线仍缺任何**默认开**的 C++ 槽则直接报错退出（M2 判据
#     未达成时不允许把 pa --opt-level=2 当成 stage0 -O2 的等价物）。
#
# 与旧 `--opt=all` 的关系：all 保留 R44-R50 的 5-pass 旧语义
# （fold -> inline -> licm -> ilv -> bce），避免旧 harness（licm/bce/ilv/inline check）
# 的 --opt=all 判据漂移；新管线走 --opt=pipe / --opt-level=2。
#
# 拼接顺序（tools/selfhost_manifest.py 的 opt 组）：放在 opt_inline.py 之后、pc 之前；
# 运行时函数在整模块加载后才被 pa_compiler 调用（依赖 opt_*.py 的 pass 函数与 ir_model API）。

# 统计口径：每 pass 返回 list，**最后一元素 = changed_funcs**（fold/inline/licm/ilv/bce/
# ifconv 六者统一）；管线只消费最后一元素与指令数增量。

# C++ PASS ORDER CONTRACT 的完整槽位表（src/opt/opt.cpp 注释表 R55 版；34 槽 =
# R54 的 33 槽 + R55 在 #28 追加的 parity_fuse）。
# 每槽三元组 (cpp_name, pa_name, gate)。
PIPE_CPP: list[str] = [
    "inline#1", "rewrite_direct_calls", "inline#2", "tailr1", "self_unroll",
    "exc_direct", "licm", "forward_slot_loads#1", "unroll_const_loops",
    "forward_global_loads", "fuse_dict_bump", "fuse_dict_tryget",
    "if_convert_accumulators#1", "promote_globals_in_loops", "fuse_dict_tryget#2",
    "if_convert_accumulators#2", "version_bounds_function",
    "rotate_loops_function#1", "forward_slot_loads#2", "cse#1",
    "dedup_block_loads", "cse#2", "thread_jump_blocks", "version_bounds_affine",
    "loop_bound_bce", "rotate_loops_function#2", "rc_redundant_pairs",
    "parity_fuse", "rc_unknown_specialize", "rc_immortal_elide",
    "inline_tuple_load", "list_data_ptr", "and_chain", "arg_hoist",
]

# pa 侧对应 pass 名："" = M2 缺口；"~name" = 已被前一槽的 pa pass 覆盖（不重复调用）。
# 说明：inline 覆盖 C++ #1/#2/#3 三段（opt_inline.py 的内部链与受控链 oracle 'n' 同口径，
#       所以 #2/#3 标 ~inline）；bce 目前只覆盖 C++ #25 的 R22 while-BCE 子遍
#       （dual_iv/shift 变体未移植）；ilv 对应 C++ #24 version_bounds_affine
#       （canonical 语料命中 0，但顺序位保留）。
# R57 T-OPT：新增 forward_slot_loads（#8/#19 两次调度）与 forward_global_loads（#10）。
# R57c T-OPT：新增 rc_redundant_pairs（#27）与 rc_immortal_elide（#30，含 rc_mark_elide）。
# 默认 -O2 产物口径（C++ 默认：SLOT_COPY/WIDE 开、SLOT_XBLOCK 关）。
# R57c T-OPT：rotate_loops_function #1（旧形状，BCE/ILV 之前）与 #2（通用形状，
# BCE/ILV 之后、PYADAMAS_LOOP_ROTATE 默认开）两槽接通。
# R58：self_unroll（槽 #5）移植（opt_selfun.py；受控链 oracle ns=fold->inline->self_unroll 450/455，
# 5 例为 inline env_slot 文本不可见既有差，R61 lower->IR 闭包形态交接后该族已消除）。
# R59：unroll/gpromote/dict/vbounds/lptr/and/arghoist 全接通（槽位见 PIPE_CPP）。
# R60 P0：thread_jump_blocks（槽 #23）移植（opt_jump.py）；loop_opt 门控口径按
#         src/main.cpp:493 的 -O2 默认 loop_opt=3 修正（&1/&2 默认开、&4 默认关，见 §门控）。
PIPE_PA: list[str] = [
    "inline", "~inline", "~inline", "", "self_unroll",
    "exc_direct", "licm", "forward_slot_loads", "unroll_const_loops",
    "forward_global_loads", "dict_bump", "dict_tryget",
    "ifconv", "gpromote", "dict_tryget",
    "ifconv", "vbounds",
    "rotate_old", "forward_slot_loads", "cse",
    "", "", "thread_jump_blocks", "ilv",
    "bce", "rotate_relaxed", "rc_redundant_pairs",
    "parity_fuse", "rc_unknown_specialize", "rc_immortal_elide",
    "", "list_data_ptr", "and_chain", "arg_hoist",
]

# 门控（默认关的槽在 pa 侧不需要实现才能对齐默认 -O2 产物）。
# R60 口径修正：C++ -O2 默认 loop_opt = 3（src/main.cpp:493），所以 "loop_opt&1"
# （thread_jump_blocks）与 "loop_opt&2"（version_bounds_affine / loop_bound_bce）
# **默认开**，"loop_opt&4"（dedup_block_loads / cse#2）默认关 —— R59 文档/工具把
# 3 个 loop_opt 槽一律当默认关是误判（docs/arch/133 §5）。
PIPE_GATE: list[str] = [
    "", "", "", "default-off", "",
    "default-off", "", "", "", "",
    "", "", "", "", "",
    "", "", "", "", "",
    "loop_opt&4", "loop_opt&4", "", "loop_opt&2", "loop_opt&2",
    "", "", "", "", "",
    "default-off", "", "", "",
]

# fold_dce 不在 PASS-ORDER 表里（C++ 走 opt_stats_observe，首尾各一次，见 opt.cpp 注 1）：
# pa 管线把「开头 fold」表示成 slot 0，「结尾 fold」表示成 slot 100。C++ 的第二次 fold
# 位于 and_chain 之后、arg_hoist 之前（opt.cpp: and_chain 循环 → fold_stats() → arg_hoist
# 循环），所以按 PIPE_FOLD_TAIL_AFTER 指定的 C++ 槽名把它插在该槽之后。
PIPE_FOLD_HEAD: int = 0
PIPE_FOLD_TAIL: int = 100
PIPE_FOLD_TAIL_AFTER: str = "and_chain"

# 本次管线执行记录（每项 "pass=name changed=N ir=M"；OPT_REPORT 打印用）。
PIPE_LOG: list[str] = []
PIPE_STATS: list[int] = [0, 0, 0]  # [passes_run, passes_skipped, changed_funcs_total]


# pa pass 名是否已注册（IR_PASS_ORDER 的唯一查询口，避免各处硬编码）。
def opt_pipe_known(name: str) -> int:
    return ir_pass_registered(name)


# 管线计划：返回按 C++ 槽序执行的 pa pass 名列表（含 fold 首尾）。
# strict=1 时：存在默认开的未移植槽 -> raise ValueError（M2 未达成的诚实门控）。
# 槽是否已被前一槽覆盖（PIPE_PA 以 '~' 开头）。
def opt_pipe_covered(pa: str) -> int:
    if len(pa) > 0 and pa[0] == "~":
        return 1
    return 0


# 槽是否有 pa 实现（直接实现或覆盖）。
def opt_pipe_has(pa: str) -> int:
    if pa == "":
        return 0
    return 1


# 槽的 C++ 默认 -O2 门控是否**开**（pipe_gap / --opt-strict 的默认开口径）：
#   ""            = 无条件跑          -> 开
#   "default-off" = C++ opt-in 默认关 -> 关
#   "loop_opt&4"  = loop_opt=3 的 bit2 未置 -> 关（R60 修正）
#   "loop_opt&1"/"loop_opt&2" = loop_opt=3 的低两位，默认开
#   其它未知门控保守按开（不允许静默跳过默认开槽）。
def opt_pipe_gate_default_on(gate: str) -> int:
    if gate == "":
        return 1
    if gate == "default-off":
        return 0
    if gate == "loop_opt&4":
        return 0
    return 1


def opt_pipe_plan(strict: int) -> list[str]:
    plan: list[str] = []
    plan.append("fold")
    tail_done: int = 0
    i: int = 0
    while i < len(PIPE_CPP):
        pa: str = PIPE_PA[i]
        if pa != "" and opt_pipe_covered(pa) == 0:
            plan.append(pa)
        elif strict == 1 and opt_pipe_gate_default_on(PIPE_GATE[i]) == 1 and pa == "":
            raise ValueError("pa -O2 管线缺 C++ 槽 #" + str(i + 1) + " " +
                             PIPE_CPP[i] + "（--opt-strict 拒绝假装 -O2）")
        # C++ 第二次 fold_stats() 的位置：and_chain 槽之后、arg_hoist 之前。
        if PIPE_CPP[i] == PIPE_FOLD_TAIL_AFTER:
            plan.append("fold")
            tail_done = 1
        i += 1
    if tail_done == 0:
        plan.append("fold")
    return plan


# 未移植的默认开槽清单（M2 进度表用；返回 [(槽号, C++ 名)] 的扁平 list：
# [号, 名, 号, 名, ...] —— pa 无 tuple/dict，扁平编码）。
def opt_pipe_missing() -> list[str]:
    out: list[str] = []
    i: int = 0
    while i < len(PIPE_CPP):
        if PIPE_PA[i] == "" and opt_pipe_gate_default_on(PIPE_GATE[i]) == 1:
            out.append(str(i + 1))
            out.append(PIPE_CPP[i])
        i += 1
    return out


# IR 指令数（报告用；只数块内指令，不做文本发射）。
def opt_pipe_insts(m: IRModule) -> int:
    n: int = 0
    fi: int = 0
    while fi < len(m.funcs):
        bi: int = 0
        while bi < len(m.funcs[fi].blocks):
            n += len(m.funcs[fi].blocks[bi].insts)
            bi += 1
        fi += 1
    return n


# 跑一条管线（一次 parse，按 plan 顺序执行，一次 emit）。
# report=1 时把每 pass 摘要写进 PIPE_LOG；返回 [passes, skipped, changed_funcs_total]。
def opt_pipe_run(m: IRModule, plan: list[str], report: int) -> list[int]:
    while len(PIPE_LOG) > 0:
        PIPE_LOG.pop()
    PIPE_STATS[0] = 0
    PIPE_STATS[1] = 0
    PIPE_STATS[2] = 0
    i: int = 0
    while i < len(plan):
        name: str = plan[i]
        if ir_pass_registered(name) == 0:
            raise ValueError("opt_pipe: pass not registered: " + name)
        before: int = opt_pipe_insts(m) if report == 1 else 0
        r: list[int] = ir_run_pass(m, name)
        after: int = opt_pipe_insts(m) if report == 1 else 0
        ch: int = 0
        if len(r) > 0:
            ch = r[len(r) - 1]
        PIPE_STATS[0] += 1
        PIPE_STATS[2] += ch
        if report == 1:
            PIPE_LOG.append("pass=" + name + " changed=" + str(ch) +
                            " insts=" + str(before) + "->" + str(after))
        i += 1
    return [PIPE_STATS[0], PIPE_STATS[1], PIPE_STATS[2]]


# 文本级入口（harness / plain Python 参考实现复用；pa_compiler 走 opt_apply 同一路径）。
def opt_pipe_text(text: str, strict: int, report: int) -> str:
    m: IRModule = ir_parse_text(text)
    plan: list[str] = opt_pipe_plan(strict)
    opt_pipe_run(m, plan, report)
    # R72 M4：把每指令 debug_origin 按发射顺序登记进进程内池（asm 侧消费）。
    ir_dbg_origin_record(m)
    return ir_emit_text(m)


# R61 M2：把 --opt* 解析出的 lowering 档位（OPT_CFG[3]）同步给 lower（LOWER_CFG）。
# pa_compiler 在 lower_module_ir 之前调用；默认 "0" = stage0 `ir -O0` 口径（零回归）。
def lower_sync_opt_level() -> None:
    lv: int = 0
    if OPT_CFG[3] == "2":
        lv = 2
    elif OPT_CFG[3] == "1":
        lv = 1
    elif OPT_CFG[3] == "3":
        lv = 3
    lower_set_opt_level(lv)

# --opt / --opt-level / --opt-report / --opt-strict 的统一 CLI 解析（pa_compiler main 的
# elif 链调用；返回 1 = 已识别并写入 OPT_CFG，0 = 不是 --opt* 选项）。未知 --opt=<名> 不
# 在此 fail-closed：统一交给 opt_apply 的 pass 名校验（与旧行为一致，错误路径只有一条）。
def opt_cli_parse(arg: str) -> int:
    if arg == "--opt=fold":
        OPT_CFG[0] = "fold"
        return 1
    if arg == "--opt=inline":
        OPT_CFG[0] = "inline"
        return 1
    if arg == "--opt=licm":
        OPT_CFG[0] = "licm"
        return 1
    if arg == "--opt=ilv":
        OPT_CFG[0] = "ilv"
        return 1
    if arg == "--opt=bce":
        OPT_CFG[0] = "bce"
        return 1
    if arg == "--opt=ifconv":
        OPT_CFG[0] = "ifconv"
        return 1
    if arg == "--opt=all":
        OPT_CFG[0] = "all"
        return 1
    if arg == "--opt=pipe":
        # R61 M2：pipe = 完整 -O2 口径，lowering 同 stage0 -O2 分档（unchecked 标记等）。
        OPT_CFG[0] = "pipe"
        OPT_CFG[3] = "2"
        return 1
    if arg == "--opt-level=1":
        # C++ optimize_ir 在 opt_level < 2 时直接返回（-O1 = 无优化遍），pa 同口径。
        OPT_CFG[3] = "1"
        OPT_CFG[0] = ""
        ASM_OPT2[0] = 0
        return 1
    if arg == "--opt-level=2":
        OPT_CFG[3] = "2"
        OPT_CFG[0] = "pipe"
        # R61 M4：asm 发射器切到 stage0 -O2 发射形态（入口别名/清零消除/落点省跳等）。
        ASM_OPT2[0] = 1
        return 1
    if arg == "--opt-report":
        OPT_CFG[1] = "1"
        return 1
    if arg == "--opt-strict":
        OPT_CFG[2] = "1"
        return 1
    if arg == "--opt=none":
        OPT_CFG[0] = ""
        OPT_CFG[1] = "0"
        OPT_CFG[2] = "0"
        OPT_CFG[3] = "0"
        ASM_OPT2[0] = 0
        return 1
    if arg == "--lower-opt=0" or arg == "--lower-opt=1" or arg == "--lower-opt=2" or arg == "--lower-opt=3":
        # R61 M2 调试口：只切 lowering 档位、不动 pass 管线（纯 lowering 对拍用）。
        OPT_CFG[3] = arg[12:13]
        return 1
    if len(arg) > 6 and arg[0:6] == "--opt=":
        # 逗号链（受控链 oracle/调试）：--opt=licm,ifconv；pass 名由 opt_apply 校验。
        OPT_CFG[0] = arg[6:]
        return 1
    return 0

# M2 缺口清单（默认开但未移植的槽）。
def opt_pipe_report() -> str:
    s: str = ("opt=pipe passes=" + str(PIPE_STATS[0]) + " changed_funcs=" +
              str(PIPE_STATS[2]))
    k: int = 0
    while k < len(PIPE_LOG):
        s += chr(10) + PIPE_LOG[k]
        k += 1
    miss: list[str] = opt_pipe_missing()
    if len(miss) > 0:
        s += chr(10) + "pipe_gap slots=" + str(len(miss) // 2) + ":"
        k = 0
        while k < len(miss):
            s += " #" + miss[k] + "=" + miss[k + 1]
            k += 2
    return s
