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


def opt_apply(text: str, name: str) -> str:
    if ir_find_char(name, ",", 0) >= 0:
        return opt_chain_text(text, name)
    if name == "all":
        return opt_pipeline_text(text)
    if name == "pipe":
        strict: int = 1 if OPT_CFG[2] == "1" else 0
        report: int = 1 if OPT_CFG[1] == "1" else 0
        return opt_pipe_text(text, strict, report)
    # These two passes have only ever been pipeline/chain operations.
    if name in ["unroll_const_loops", "vbounds"] or ir_pass_registered(name) == 0:
        raise ValueError("unknown pa opt pass: " + name)
    # The historical single-pass ILV entry runs LICM first. A chain does not.
    if name == "ilv":
        return opt_ilv_text(text)
    m: IRModule = ir_parse_text(text)
    ir_run_pass(m, name)
    return ir_emit_text(m)


# Chains parse and emit once, retaining the requested pass order.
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
