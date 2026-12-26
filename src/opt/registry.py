# Optimizer entry points. The IR model owns data and validation, never
# concrete passes. Registry traversal is not the O2 scheduling policy;
# that is defined by PIPE_SLOTS in pipe.py.
import time
import sys


class OptOptions:
    # Explicit optimization request for one compile command. Defaults are the
    # no-option state: no pass selection, lowering level 0, backend O2 off,
    # report and strict diagnostics off.
    def __init__(self) -> None:
        self.passes: str = ""
        self.report: bool = False
        self.strict: bool = False
        self.level: str = "0"
        self.opt2: int = 0


IR_PASS_ORDER: list[str] = [
    "fold", "inline", "self_unroll", "exc_direct",
    "licm", "forward_slot_loads", "unroll_const_loops", "forward_global_loads",
    "cse", "dict_bump", "dict_tryget", "ifconv",
    "gpromote", "vbounds", "rotate_old", "ilv",
    "scalar_replace",
    "bce", "rotate_relaxed", "rc_redundant_pairs", "parity_fuse",
    "rc_unknown_specialize", "rc_immortal_elide", "list_data_ptr", "and_chain",
    "arg_hoist", "thread_jump_blocks", "scalar_ssa",
]

# Optional analyses/optimizations are explicitly requested by name or comma
# chain. They stay out of IR_PASS_ORDER so the legacy pipeline traversal and
# its four-counter return contract remain unchanged.
OPT_IN_PASS_ORDER: list[str] = ["sccp", "gvn", "dse", "escape"]


def ir_pass_registered(name: str) -> bool:
    if name in IR_PASS_ORDER:
        return True
    return name in OPT_IN_PASS_ORDER


def pass_needs(name: str) -> str:
    if name == "sccp":
        return "cfg,slots"
    if name == "gvn":
        return "cfg,dom,slots,memory,call-effects,ownership"
    if name == "dse":
        return "cfg,slots,memory,call-effects,ownership"
    if name == "escape":
        return "ownership"
    if name == "scalar_replace":
        return "ownership,alias,escape"
    if name == "rc_immortal_elide":
        return "ownership,slots,cfg"
    if name == "scalar_ssa":
        return "cfg,dom,frontiers,slots"
    if name == "self_unroll" or name == "fold":
        return "use-def"
    if name == "exc_direct":
        return "cfg"
    if name == "licm" or name == "vbounds":
        return "cfg,dom,loops"
    if name == "ilv":
        return "cfg,dom,loops,calls,shape"
    if name == "bce" or name == "list_data_ptr":
        return "cfg,dom,calls,shape"
    if name == "parity_fuse":
        return "cfg,dom"
    if name == "forward_slot_loads":
        return "slots,cfg"
    if name == "rc_redundant_pairs":
        return "slots,use-def,liveness"
    if name == "inline":
        return "resolved-calls"
    return "-"


def pass_preserves_cfg(name: str) -> bool:
    # Preserve ordinary edges only for transformations that cannot change
    # terminators, block layout or the no-return status of a runtime call.
    return name in ("bce", "rc_unknown_specialize", "rc_immortal_elide",
                    "rc_redundant_pairs", "list_data_ptr", "gvn", "dse", "escape")


class PassManager:
    module: IRModule
    version: int
    analyses: AnalysisManager
    verify: bool
    roundtrip: bool
    trace: bool
    started: bool
    ordinal: int

    def __init__(self, module: IRModule) -> None:
        self.module: IRModule = module
        self.version: int = module.analysis_version
        self.analyses: AnalysisManager = AnalysisManager()
        mode = os.getenv("PYADAMAS_VERIFY_IR")
        self.verify: bool = mode != None and (mode == "1" or mode == "2")
        self.roundtrip: bool = mode == "2"
        self.analyses.meter.force = os.getenv("PYADAMAS_RECOMPUTE_ANALYSES") == "1"
        self.trace: bool = os.getenv("PYADAMAS_TRACE_ANALYSES") == "1"
        self.started: bool = False
        self.ordinal: int = 0

    def run(self, name: str) -> list[int]:
        if not ir_pass_registered(name):
            raise ValueError("unregistered IR pass: " + name)
        if self.verify and (not self.started or self.version != self.module.analysis_version):
            verify_stage_ir(self.module, "before " + name, self.roundtrip)
        if self.module.active_analyses:
            raise ValueError("nested pass on the same module")
        if self.version != self.module.analysis_version:
            self.analyses.invalidate(False)
            self.version = self.module.analysis_version
        self.started = True
        hits: int = self.analyses.meter.hits
        builds: int = self.analyses.meter.builds
        self.module.active_analyses.append(self.analyses)
        success: bool = False
        result: list[int] = []
        self.ordinal += 1
        start: float = time.perf_counter() if self.module.pass_trace else 0.0
        try:
            self.module.pass_phase = "running " + name
            try:
                result = dispatch_ir_pass(self.module, name)
            finally:
                if self.module.pass_trace:
                    elapsed: int = int((time.perf_counter() - start) * 1000000.0 + 0.5)
                    sys.stderr.write("pass-trace index=" + str(self.ordinal) + " name=" + name + " us=" + str(elapsed) + chr(10))
            self.module.pass_phase = ""
            if self.module.dump_dir:
                path: str = self.module.dump_dir + "/pass-" + str(self.ordinal) + "-" + name + ".ir"
                try:
                    ir_emit_file(self.module, path)
                except OSError:
                    raise ValueError("cannot write pass dump: " + path)
            if self.verify:
                verify_stage_ir(self.module, "after " + name, self.roundtrip)
            success = True
        finally:
            self.module.active_analyses.clear()
            if not success:
                self.module.analysis_version += 1
                self.analyses.invalidate(False)
        kept: str = "all"
        if not result or result[-1] != 0 or self.version != self.module.analysis_version:
            self.module.analysis_version += 1
            self.version = self.module.analysis_version
            keep_cfg: bool = pass_preserves_cfg(name)
            self.analyses.invalidate(keep_cfg)
            kept = "cfg" if keep_cfg else "none"
        if self.trace:
            self.module.stats.analysis_log.append("analysis pass=" + name + " needs=" + pass_needs(name) +
                " preserved=" + kept + " builds=" + str(self.analyses.meter.builds - builds) +
                " hits=" + str(self.analyses.meter.hits - hits))
        return result


def ir_run_pass(m: IRModule, name: str) -> list[int]:
    manager: PassManager = PassManager(m)
    return manager.run(name)


def dispatch_ir_pass(m: IRModule, name: str) -> list[int]:
    match name:
        case "scalar_replace":
            return ir_replace_local_tuples(m)
        case "scalar_ssa":
            return ir_promote_scalars(m)
        case "fold":
            return opt_pass_fold(m)
        case "inline":
            return opt_pass_inline(m)
        case "self_unroll":
            return opt_pass_self_unroll(m)
        case "exc_direct":
            return opt_pass_exc_direct(m)
        case "licm":
            return opt_pass_licm(m)
        case "forward_slot_loads":
            return opt_pass_forward_slot_loads(m)
        case "unroll_const_loops":
            return opt_pass_unroll_const_loops(m)
        case "forward_global_loads":
            return opt_pass_forward_global_loads(m)
        case "dict_bump":
            return opt_pass_dict_bump(m)
        case "dict_tryget":
            return opt_pass_dict_tryget(m)
        case "cse":
            return opt_pass_cse(m)
        case "thread_jump_blocks":
            return opt_pass_thread_jump_blocks(m)
        case "rotate_old":
            return opt_pass_rotate_old(m)
        case "rotate_relaxed":
            return opt_pass_rotate_relaxed(m)
        case "ifconv":
            return opt_pass_ifconv(m)
        case "gpromote":
            return opt_pass_gpromote(m)
        case "vbounds":
            return opt_pass_vbounds(m)
        case "ilv":
            return opt_pass_ilv(m)
        case "bce":
            return opt_pass_bce(m)
        case "rc_redundant_pairs":
            return opt_pass_rc_redundant_pairs(m)
        case "parity_fuse":
            return opt_pass_parity_fuse(m)
        case "rc_unknown_specialize":
            return opt_pass_rc_unknown_specialize(m)
        case "rc_immortal_elide":
            return opt_pass_rc_immortal_elide(m)
        case "list_data_ptr":
            return opt_pass_list_data_ptr(m)
        case "and_chain":
            return opt_pass_and_chain(m)
        case "arg_hoist":
            return opt_pass_arg_hoist(m)
        case "sccp":
            return opt_pass_sccp(m)
        case "gvn":
            return opt_pass_gvn(m)
        case "dse":
            return opt_pass_dse(m)
        case "escape":
            return opt_pass_escape(m)
        case _:
            raise ValueError("ir_model: unknown IR pass: " + name)


def ir_run_pipeline(m: IRModule) -> list[int]:
    totals: list[int] = ir_zero_list(4)
    manager: PassManager = PassManager(m)
    for name in IR_PASS_ORDER:
        result: list[int] = manager.run(name)
        for index in range(4):
            totals[index] += result[index]
    return totals


def opt_run_module(m: IRModule, name: str, strict: bool, report: bool) -> bool:
    """Run a named optimization pass, pipeline, or comma-separated chain on ``m``.

    Mutates ``m`` in place and raises ValueError for unknown or pipeline-only
    names. Returns True when the selection carries the debug-origin contract.
    """
    m.stats.analysis_log.clear()
    if name == "pipe" or name == "pipe3":
        opt_pipe_run(m, opt_pipeline_plan(name, strict), report, name)
        return True
    if ir_find_char(name, ",", 0) >= 0:
        opt_run_chain(m, name)
        return True
    manager: PassManager = PassManager(m)
    if name == "all":
        for pass_name in ("fold", "inline", "licm", "ilv", "bce"):
            manager.run(pass_name)
        return True
    # Pipeline-only passes are not standalone options. Standalone ILV
    # includes LICM, unlike an explicit comma-separated chain.
    if name in ["unroll_const_loops", "vbounds"] or not ir_pass_registered(name):
        raise ValueError("unknown pa opt pass: " + name)
    if name == "ilv":
        manager.run("licm")
    manager.run(name)
    return False


def opt_apply(text: str, name: str, opt: OptOptions) -> str:
    m: IRModule = ir_parse_text(text)
    opt_run_module(m, name, opt.strict, opt.report)
    return ir_emit_text(m)


def opt_run_chain(m: IRModule, spec: str) -> None:
    manager: PassManager = PassManager(m)
    terminal: bool = False
    for part in ir_split_top_commas(spec):
        p: str = ir_strip(part)
        if p != "":
            if terminal:
                raise ValueError("scalar_ssa must be last in an optimization chain")
            terminal = p == "scalar_ssa"
            if not ir_pass_registered(p):
                raise ValueError("unknown pa opt pass in chain: " + p)
            manager.run(p)


def opt_chain_text(text: str, spec: str) -> str:
    m: IRModule = ir_parse_text(text)
    opt_run_chain(m, spec)
    return ir_emit_text(m)


def opt_pipeline_text(text: str) -> str:
    return opt_apply(text, "all", OptOptions())


def scalar_report(stats: OptStats) -> str:
    return ("opt=scalar_ssa promoted=" + str(stats.scalar[0]) + " phis=" + str(stats.scalar[1]) +
            " splits=" + str(stats.scalar[2]) + " changed_funcs=" + str(stats.scalar[3]))


def opt_report(name: str, stats: OptStats) -> str:
    report: str = opt_pass_report(name, stats)
    for trace in stats.analysis_log:
        report += chr(10) + trace
    return report


def opt_pass_report(name: str, stats: OptStats) -> str:
    """Format the summary report line(s) for pass or pipeline ``name`` from ``stats``.

    Pure formatter: does not mutate ``stats`` or IR, and does not touch RC.
    """
    if name == "scalar_replace":
        return "opt=scalar_replace tuples=" + str(stats.replaced_tuples)
    if name == "scalar_ssa":
        return scalar_report(stats)
    if ir_find_char(name, ",", 0) >= 0:
        report: str = "opt=chain " + name
        parts: list[str] = ir_split_top_commas(name)
        pi: int = 0
        while pi < len(parts):
            part: str = ir_strip(parts[pi])
            if part == "sccp":
                report += chr(10) + opt_sccp_report(stats.sccp)
            elif part == "gvn":
                report += chr(10) + opt_gvn_report(stats.gvn)
            elif part == "dse":
                report += chr(10) + opt_dse_report(stats.dse)
            elif part == "escape":
                report += chr(10) + opt_escape_report(stats.escape, stats.escape_objects)
            pi += 1
        return report
    if name == "sccp":
        return opt_sccp_report(stats.sccp)
    if name == "gvn":
        return opt_gvn_report(stats.gvn)
    if name == "dse":
        return opt_dse_report(stats.dse)
    if name == "escape":
        return opt_escape_report(stats.escape, stats.escape_objects)
    if name == "licm":
        return opt_licm_report(stats)
    if name == "ilv":
        return opt_ilv_report(stats)
    if name == "bce":
        return opt_bce_report(stats)
    if name == "inline":
        return opt_inline_report(stats)
    if name == "self_unroll":
        return opt_selfun_report(stats)
    if name == "exc_direct":
        return opt_exc_report(stats)
    if name == "all":
        return (ir_stats_text("fold", stats.fold) + chr(10) + opt_inline_report(stats) +
                chr(10) + opt_licm_report(stats) + chr(10) + opt_ilv_report(stats) +
                chr(10) + opt_bce_report(stats))
    if name == "ifconv":
        return opt_ifconv_report(stats)
    if name == "gpromote":
        return opt_gpromote_report(stats)
    if name == "forward_slot_loads":
        return opt_fwd_report(stats)
    if name == "forward_global_loads":
        return opt_fwg_report(stats)
    if name == "dict_bump":
        return opt_dict_bump_report(stats)
    if name == "dict_tryget":
        return opt_dict_tryget_report(stats)
    if name in ("rotate_old", "rotate_relaxed"):
        return opt_rotate_report(stats)
    if name == "rc_redundant_pairs":
        return opt_rc_pair_report(stats)
    if name == "parity_fuse":
        return opt_parity_report(stats)
    if name == "rc_unknown_specialize":
        return opt_rc_unknown_report(stats)
    if name == "rc_immortal_elide":
        return opt_rc_immortal_report(stats)
    if name == "list_data_ptr":
        return opt_lptr_report(stats)
    if name == "and_chain":
        return opt_and_report(stats)
    if name == "arg_hoist":
        return opt_arg_report(stats)
    if name == "cse":
        return opt_cse_report(stats)
    if name == "thread_jump_blocks":
        return opt_jump_report(stats)
    if name == "pipe" or name == "pipe3":
        return opt_pipe_report(stats, name)
    return ir_stats_text(name, stats.fold)
