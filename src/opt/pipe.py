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
    PipelineSlot("scalar_replace", "scalar_replace", ""),
    PipelineSlot("rc_redundant_pairs", "rc_redundant_pairs", ""),
    PipelineSlot("parity_fuse", "parity_fuse", ""),
    PipelineSlot("rc_unknown_specialize", "rc_unknown_specialize", ""),
    PipelineSlot("rc_immortal_elide", "rc_immortal_elide", ""),
    PipelineSlot("inline_tuple_load", "", "default-off"),
    PipelineSlot("list_data_ptr", "list_data_ptr", ""),
    PipelineSlot("and_chain", "and_chain", ""),
    PipelineSlot("arg_hoist", "arg_hoist", ""),
]

# fold 不在 PASS-ORDER 表里：管线在开头和结尾各执行一次。管线把「开头 fold」表示成
# slot 0，「结尾 fold」表示成 slot 100；第二次 fold 位于 and_chain 之后、arg_hoist 之前，
# 所以按 PIPE_FOLD_TAIL_AFTER 指定的槽名把它插在该槽之后。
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
            raise ValueError("pa -O2 管线缺槽 #" + str(index + 1) + " " +
                             slot.reference + "（--opt-strict 拒绝假装 -O2）")
        # 即使该槽由其他遍覆盖，也必须在原位置执行第二次折叠。
        if slot.reference == PIPE_FOLD_TAIL_AFTER:
            plan.append("fold")
            tail_done = True
    if not tail_done:
        plan.append("fold")
    # Edge copies can define the same destination in distinct predecessors.
    # No subsequent scalar optimization may assume unique register definitions.
    if os.getenv("PYADAMAS_SCALAR_SSA") != "0":
        plan.append("scalar_ssa")
    return plan


def opt_pipeline_plan(name: str, strict: bool) -> list[str]:
    if name == "pipe":
        return opt_pipe_plan(strict)
    if name == "pipe3":
        base: list[str] = opt_pipe_plan(strict)
        plan: list[str] = []
        inserted: int = 0
        i: int = 0
        while i < len(base):
            plan.append(base[i])
            if base[i] == "inline" and inserted == 0:
                plan.append("escape")
                inserted = 1
            i += 1
        if inserted == 0:
            raise ValueError("pipe3 requires an inline pass")
        return plan
    raise ValueError("unknown pa pipeline: " + name)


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


def opt_pipe_run(m: IRModule, plan: list[str], report: bool, pipeline: str = "pipe") -> list[int]:
    m.stats.pipe_log.clear()
    m.stats.analysis_log.clear()
    m.stats.scalar = [0, 0, 0, 0]
    if pipeline == "pipe3":
        m.stats.escape = [0, 0, 0]
        m.stats.escape_objects = 0
    m.stats.passes_run = 0
    m.stats.passes_skipped = 0
    m.stats.changed_functions = 0
    manager: PassManager = PassManager(m)
    if m.pass_limit > len(plan):
        raise ValueError("PYADAMAS_PASS_LIMIT exceeds pipeline length " + str(len(plan)))
    if m.pass_limit == 0 and manager.verify:
        verify_stage_ir(m, "before pipeline", manager.roundtrip)
    for name in plan:
        if m.stats.passes_run == m.pass_limit:
            m.stats.passes_skipped = len(plan) - m.stats.passes_run
            break
        before: int = opt_pipe_insts(m) if report else 0
        result: list[int] = manager.run(name)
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


# --opt / --opt-level / --opt-report / --opt-strict / --lower-opt 的统一 CLI 解析。
# 把识别出的选项写入调用方传入的显式 OptOptions；返回 True = 已识别，False = 不是这些选项。
# 未知 --opt=<名> 不在此 fail-closed：统一交给 opt_run_module 的 pass 名校验。
def opt_cli_parse(arg: str, opt: OptOptions) -> bool:
    # Ordinary names and comma chains share the generic --opt= handler below.
    if arg == "--opt=pipe":
        # pipe = 完整 -O2 管线，lowering 档位 2；后端 O2 标记独立，不在此改动。
        opt.passes = "pipe"
        opt.level = "2"
        return True
    if arg == "--opt=pipe3":
        # pipe3 = 完整 -O3（O2 管线 inline 后插 escape）；与 --opt-level=3 同义。
        opt.passes = "pipe3"
        opt.level = "3"
        opt.opt2 = 1
        return True
    if arg == "--opt-level=1":
        # -O1 = lowering 档位 1、无优化遍、后端 O2 关。
        opt.level = "1"
        opt.passes = ""
        opt.opt2 = 0
        return True
    if arg == "--opt-level=2":
        opt.level = "2"
        opt.passes = "pipe"
        # asm 发射器切到 O2 形态（入口别名/清零消除/落点省跳等）。
        opt.opt2 = 1
        return True
    if arg == "--opt-level=3":
        opt.level = "3"
        opt.passes = "pipe3"
        opt.opt2 = 1
        return True
    if arg == "--opt-report":
        opt.report = True
        return True
    if arg == "--opt-strict":
        opt.strict = True
        return True
    if arg == "--opt=none":
        opt.passes = ""
        opt.report = False
        opt.strict = False
        opt.level = "0"
        opt.opt2 = 0
        return True
    if arg in ("--lower-opt=0", "--lower-opt=1", "--lower-opt=2", "--lower-opt=3"):
        # 只切 lowering 档位，不动 pass 管线（纯 lowering 对拍用）。
        opt.level = arg[12:13]
        return True
    if len(arg) > 6 and arg.startswith("--opt="):
        # 逗号链（受控链 oracle/调试）：--opt=licm,ifconv；pass 名由 opt_run_module 校验。
        opt.passes = arg[6:]
        return True
    return False

# M2 缺口清单（默认开但未移植的槽）。
def opt_pipe_report(stats: OptStats, name: str = "pipe") -> str:
    s: str = ("opt=" + name + " passes=" + str(stats.passes_run) + " changed_funcs=" +
              str(stats.changed_functions))
    for line in stats.pipe_log:
        s += chr(10) + line
    if stats.replaced_tuples:
        s += chr(10) + "opt=scalar_replace tuples=" + str(stats.replaced_tuples)
    if name == "pipe3":
        s += chr(10) + opt_escape_report(stats.escape, stats.escape_objects)
    if stats.scalar[3] > 0:
        s += chr(10) + scalar_report(stats)
    miss: list[str] = opt_pipe_missing()
    if miss:
        s += chr(10) + "pipe_gap slots=" + str(len(miss) // 2) + ":"
        k = 0
        while k < len(miss):
            s += " #" + miss[k] + "=" + miss[k + 1]
            k += 2
    return s
