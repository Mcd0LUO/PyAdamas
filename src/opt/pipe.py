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


# pa pass 名是否已注册（IR_PASS_ORDER 的唯一查询口，避免各处硬编码）。
def opt_pipe_known(name: str) -> bool:
    return ir_pass_registered(name)


def opt_pipe_covered(pa: str) -> bool:
    # ~ 表示已由前面的优化遍覆盖，不再重复执行。
    return pa.startswith("~")


def opt_pipe_has(pa: str) -> bool:
    return pa != ""


def opt_pipe_gate_default_on(gate: str) -> bool:
    # 默认 loop_opt=3；未知门控按开启处理，以免严格模式漏报。
    return gate not in ("default-off", "loop_opt&4")


def opt_pipe_plan(strict: bool) -> list[str]:
    plan: list[str] = ["fold"]
    tail_done: bool = False
    for index, slot in enumerate(PIPE_SLOTS):
        name: str = slot.implementation
        if name and not opt_pipe_covered(name):
            plan.append(name)
        elif strict and not name and opt_pipe_gate_default_on(slot.gate):
            raise ValueError("pa -O2 管线缺 C++ 槽 #" + str(index + 1) + " " +
                             slot.reference + "（--opt-strict 拒绝假装 -O2）")
        # 即使该槽由其他遍覆盖，也必须在原位置执行第二次折叠。
        if slot.reference == PIPE_FOLD_TAIL_AFTER:
            plan.append("fold")
            tail_done = True
    if not tail_done:
        plan.append("fold")
    return plan


def opt_pipe_missing() -> list[str]:
    # 报告接口按 [槽号, 名称, ...] 返回，槽号从 1 开始。
    missing: list[str] = []
    for index, slot in enumerate(PIPE_SLOTS):
        if not slot.implementation and opt_pipe_gate_default_on(slot.gate):
            missing.append(str(index + 1))
            missing.append(slot.reference)
    return missing


def opt_pipe_insts(m: IRModule) -> int:
    count: int = 0
    for func in m.funcs:
        for block in func.blocks:
            count += len(block.insts)
    return count


def opt_pipe_run(m: IRModule, plan: list[str], report: bool) -> list[int]:
    m.stats.pipe_log.clear()
    m.stats.passes_run = 0
    m.stats.passes_skipped = 0
    m.stats.changed_functions = 0
    for name in plan:
        if not ir_pass_registered(name):
            raise ValueError("opt_pipe: pass not registered: " + name)
        before: int = opt_pipe_insts(m) if report else 0
        result: list[int] = ir_run_pass(m, name)
        changed: int = result[-1] if result else 0
        m.stats.passes_run += 1
        m.stats.changed_functions += changed
        if report:
            after: int = opt_pipe_insts(m)
            m.stats.pipe_log.append("pass=" + name + " changed=" + str(changed) +
                                    " insts=" + str(before) + "->" + str(after))
    return [m.stats.passes_run, m.stats.passes_skipped, m.stats.changed_functions]


# 文本级入口（harness / plain Python 参考实现复用；pa_compiler 走 opt_apply 同一路径）。
def opt_pipe_text(text: str, strict: bool, report: bool) -> str:
    m: IRModule = ir_parse_text(text)
    plan: list[str] = opt_pipe_plan(strict)
    opt_pipe_run(m, plan, report)
    return ir_emit_text(m)


# M2：把 --opt* 解析出的 lowering 档位（OPT_CFG[3]）同步给 lower（LOWER_CFG）。
# pa_compiler 在 lower_module_ir 之前调用；默认 "0" = stage0 `ir -O0` 口径（零回归）。
def lower_sync_opt_level(level: str) -> None:
    lv: int = 0
    if level == "2":
        lv = 2
    elif level == "1":
        lv = 1
    elif level == "3":
        lv = 3
    lower_set_opt_level(lv)

# --opt / --opt-level / --opt-report / --opt-strict 的统一 CLI 解析（pa_compiler main 的
# elif 链调用；返回 1 = 已识别并写入 OPT_CFG，0 = 不是 --opt* 选项）。未知 --opt=<名> 不
# 在此 fail-closed：统一交给 opt_apply 的 pass 名校验（与旧行为一致，错误路径只有一条）。
def opt_cli_parse(arg: str) -> bool:
    # Ordinary names and comma chains share the generic --opt= handler below.
    if arg == "--opt=pipe":
        # M2：pipe = 完整 -O2 口径，lowering 同 stage0 -O2 分档（unchecked 标记等）。
        OPT_CFG[0] = "pipe"
        OPT_CFG[3] = "2"
        return True
    if arg == "--opt-level=1":
        # C++ optimize_ir 在 opt_level < 2 时直接返回（-O1 = 无优化遍），pa 同口径。
        OPT_CFG[3] = "1"
        OPT_CFG[0] = ""
        OPT_CFG[4] = "0"
        return True
    if arg == "--opt-level=2":
        OPT_CFG[3] = "2"
        OPT_CFG[0] = "pipe"
        # M4：asm 发射器切到 stage0 -O2 发射形态（入口别名/清零消除/落点省跳等）。
        OPT_CFG[4] = "1"
        return True
    if arg == "--opt-report":
        OPT_CFG[1] = "1"
        return True
    if arg == "--opt-strict":
        OPT_CFG[2] = "1"
        return True
    if arg == "--opt=none":
        OPT_CFG[0] = ""
        OPT_CFG[1] = "0"
        OPT_CFG[2] = "0"
        OPT_CFG[3] = "0"
        OPT_CFG[4] = "0"
        return True
    if arg in ("--lower-opt=0", "--lower-opt=1", "--lower-opt=2", "--lower-opt=3"):
        # M2 调试口：只切 lowering 档位、不动 pass 管线（纯 lowering 对拍用）。
        OPT_CFG[3] = arg[12:13]
        return True
    if len(arg) > 6 and arg.startswith("--opt="):
        # 逗号链（受控链 oracle/调试）：--opt=licm,ifconv；pass 名由 opt_apply 校验。
        OPT_CFG[0] = arg[6:]
        return True
    return False

# M2 缺口清单（默认开但未移植的槽）。
def opt_pipe_report(stats: OptStats) -> str:
    s: str = ("opt=pipe passes=" + str(stats.passes_run) + " changed_funcs=" +
              str(stats.changed_functions))
    for line in stats.pipe_log:
        s += chr(10) + line
    miss: list[str] = opt_pipe_missing()
    if miss:
        s += chr(10) + "pipe_gap slots=" + str(len(miss) // 2) + ":"
        k = 0
        while k < len(miss):
            s += " #" + miss[k] + "=" + miss[k + 1]
            k += 2
    return s
