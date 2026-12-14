# One row per historical slot. A tilde denotes work covered by a different
# pass; an empty implementation is a real gap, not a no-op. Gate labels
# affect strict gap diagnostics, not the order of implemented passes.
class PipelineSlot:
    def __init__(self, reference: str, implementation: str, gate: str) -> None:
        self.reference: str = reference
        self.implementation: str = implementation
        self.gate: str = gate


PIPE_SLOTS: list[PipelineSlot] = [
    PipelineSlot("inline#1", "inline", ""),
    PipelineSlot("rewrite_direct_calls", "~inline", ""),
    PipelineSlot("inline#2", "~inline", ""),
    PipelineSlot("tailr1", "", "default-off"),
    PipelineSlot("self_unroll", "self_unroll", ""),
    PipelineSlot("exc_direct", "exc_direct", "default-off"),
    PipelineSlot("licm", "licm", ""),
    PipelineSlot("forward_slot_loads#1", "forward_slot_loads", ""),
    PipelineSlot("unroll_const_loops", "unroll_const_loops", ""),
    PipelineSlot("forward_global_loads", "forward_global_loads", ""),
    PipelineSlot("fuse_dict_bump", "dict_bump", ""),
    PipelineSlot("fuse_dict_tryget", "dict_tryget", ""),
    PipelineSlot("if_convert_accumulators#1", "ifconv", ""),
    PipelineSlot("promote_globals_in_loops", "gpromote", ""),
    PipelineSlot("fuse_dict_tryget#2", "dict_tryget", ""),
    PipelineSlot("if_convert_accumulators#2", "ifconv", ""),
    PipelineSlot("version_bounds_function", "vbounds", ""),
    PipelineSlot("rotate_loops_function#1", "rotate_old", ""),
    PipelineSlot("forward_slot_loads#2", "forward_slot_loads", ""),
    PipelineSlot("cse#1", "cse", ""),
    PipelineSlot("dedup_block_loads", "", "loop_opt&4"),
    PipelineSlot("cse#2", "", "loop_opt&4"),
    PipelineSlot("thread_jump_blocks", "thread_jump_blocks", ""),
    PipelineSlot("version_bounds_affine", "ilv", "loop_opt&2"),
    PipelineSlot("loop_bound_bce", "bce", "loop_opt&2"),
    PipelineSlot("rotate_loops_function#2", "rotate_relaxed", ""),
    PipelineSlot("rc_redundant_pairs", "rc_redundant_pairs", ""),
    PipelineSlot("parity_fuse", "parity_fuse", ""),
    PipelineSlot("rc_unknown_specialize", "rc_unknown_specialize", ""),
    PipelineSlot("rc_immortal_elide", "rc_immortal_elide", ""),
    PipelineSlot("inline_tuple_load", "", "default-off"),
    PipelineSlot("list_data_ptr", "list_data_ptr", ""),
    PipelineSlot("and_chain", "and_chain", ""),
    PipelineSlot("arg_hoist", "arg_hoist", ""),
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
    while i < len(PIPE_SLOTS):
        pa: str = PIPE_SLOTS[i].implementation
        if pa != "" and opt_pipe_covered(pa) == 0:
            plan.append(pa)
        elif strict == 1 and opt_pipe_gate_default_on(PIPE_SLOTS[i].gate) == 1 and pa == "":
            raise ValueError("pa -O2 管线缺 C++ 槽 #" + str(i + 1) + " " +
                             PIPE_SLOTS[i].reference + "（--opt-strict 拒绝假装 -O2）")
        # C++ 第二次 fold_stats() 的位置：and_chain 槽之后、arg_hoist 之前。
        if PIPE_SLOTS[i].reference == PIPE_FOLD_TAIL_AFTER:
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
    while i < len(PIPE_SLOTS):
        if PIPE_SLOTS[i].implementation == "" and opt_pipe_gate_default_on(PIPE_SLOTS[i].gate) == 1:
            out.append(str(i + 1))
            out.append(PIPE_SLOTS[i].reference)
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
    # Ordinary names and comma chains share the generic --opt= handler below.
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
