# Optimizer entry points. The IR model owns data and validation, never
# concrete passes. Registry traversal is not the O2 scheduling policy;
# that is defined by PIPE_SLOTS in pipe.py.

IR_PASS_ORDER: list[str] = [
    "fold", "inline", "self_unroll", "exc_direct",
    "licm", "forward_slot_loads", "unroll_const_loops", "forward_global_loads",
    "cse", "dict_bump", "dict_tryget", "ifconv",
    "gpromote", "vbounds", "rotate_old", "ilv",
    "bce", "rotate_relaxed", "rc_redundant_pairs", "parity_fuse",
    "rc_unknown_specialize", "rc_immortal_elide", "list_data_ptr", "and_chain",
    "arg_hoist", "thread_jump_blocks",
]


def ir_pass_registered(name: str) -> int:
    return ir_op_in(IR_PASS_ORDER, name)


def ir_run_pass(m: IRModule, name: str) -> list[int]:
    if name == "fold":
        return opt_pass_fold(m)
    if name == "inline":
        return opt_pass_inline(m)
    if name == "self_unroll":
        return opt_pass_self_unroll(m)
    if name == "exc_direct":
        return opt_pass_exc_direct(m)
    if name == "licm":
        return opt_pass_licm(m)
    if name == "forward_slot_loads":
        return opt_pass_forward_slot_loads(m)
    if name == "unroll_const_loops":
        return opt_pass_unroll_const_loops(m)
    if name == "forward_global_loads":
        return opt_pass_forward_global_loads(m)
    if name == "dict_bump":
        return opt_pass_dict_bump(m)
    if name == "dict_tryget":
        return opt_pass_dict_tryget(m)
    if name == "cse":  # R59：C++ 槽 #20 cse#1（#22 cse#2 是 LOOP_OPT 门控）
        return opt_pass_cse(m)
    if name == "thread_jump_blocks":  # R60 P0：C++ 槽 #23（loop_opt&1 默认开）
        return opt_pass_thread_jump_blocks(m)
    if name == "rotate_old":
        return opt_pass_rotate_old(m)
    if name == "rotate_relaxed":
        return opt_pass_rotate_relaxed(m)
    if name == "ifconv":
        return opt_pass_ifconv(m)
    if name == "gpromote":
        return opt_pass_gpromote(m)
    if name == "vbounds":
        return opt_pass_vbounds(m)
    if name == "ilv":
        return opt_pass_ilv(m)
    if name == "bce":
        return opt_pass_bce(m)
    if name == "rc_redundant_pairs":
        return opt_pass_rc_redundant_pairs(m)
    if name == "parity_fuse":
        return opt_pass_parity_fuse(m)
    if name == "rc_unknown_specialize":
        return opt_pass_rc_unknown_specialize(m)
    if name == "rc_immortal_elide":
        return opt_pass_rc_immortal_elide(m)
    if name == "list_data_ptr":
        return opt_pass_list_data_ptr(m)
    if name == "and_chain":
        return opt_pass_and_chain(m)
    if name == "arg_hoist":
        return opt_pass_arg_hoist(m)
    raise ValueError("ir_model: unknown IR pass: " + name)


def ir_run_pipeline(m: IRModule) -> list[int]:
    acc: list[int] = ir_zero_list(4)
    i: int = 0
    while i < len(IR_PASS_ORDER):
        r: list[int] = ir_run_pass(m, IR_PASS_ORDER[i])
        k: int = 0
        while k < 4:
            acc[k] += r[k]
            k += 1
        i += 1
    return acc


# Run a request on an already constructed IR module. A true return means
# the selection has the historical cross-function debug-origin contract.
def opt_run_module(m: IRModule, name: str, strict: int, report: int) -> int:
    if name == "pipe":
        opt_pipe_run(m, opt_pipe_plan(strict), report)
        return 1
    if ir_find_char(name, ",", 0) >= 0:
        opt_run_chain(m, name)
        return 1
    if name == "all":
        opt_pass_fold(m)
        opt_pass_inline(m)
        opt_pass_licm(m)
        opt_pass_ilv(m)
        opt_pass_bce(m)
        return 1
    # Pipeline-only passes are not standalone options. Standalone ILV
    # includes LICM, unlike an explicit comma-separated chain.
    if name in ["unroll_const_loops", "vbounds"] or ir_pass_registered(name) == 0:
        raise ValueError("unknown pa opt pass: " + name)
    if name == "ilv":
        opt_pass_licm(m)
    ir_run_pass(m, name)
    return 0


def opt_apply(text: str, name: str) -> str:
    m: IRModule = ir_parse_text(text)
    strict: int = 1 if OPT_CFG[2] == "1" else 0
    report: int = 1 if OPT_CFG[1] == "1" else 0
    opt_run_module(m, name, strict, report)
    return ir_emit_text(m)


def opt_run_chain(m: IRModule, spec: str) -> None:
    for part in ir_split_top_commas(spec):
        p: str = ir_strip(part)
        if p != "":
            if ir_pass_registered(p) == 0:
                raise ValueError("unknown pa opt pass in chain: " + p)
            ir_run_pass(m, p)


def opt_chain_text(text: str, spec: str) -> str:
    m: IRModule = ir_parse_text(text)
    opt_run_chain(m, spec)
    return ir_emit_text(m)


def opt_pipeline_text(text: str) -> str:
    return opt_apply(text, "all")


def opt_report(name: str, stats: OptStats) -> str:
    if ir_find_char(name, ",", 0) >= 0:
        return "opt=chain " + name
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
    if name == "rotate_old" or name == "rotate_relaxed":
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
    if name == "pipe":
        return opt_pipe_report(stats)
    return ir_stats_text(name, stats.fold)
