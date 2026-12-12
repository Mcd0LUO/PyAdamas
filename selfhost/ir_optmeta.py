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


def ir_stats_text(name: str, st: list[int]) -> str:
    return ("opt=" + name + " folded=" + str(st[0]) + " branch_folded=" + str(st[1]) +
            " deleted=" + str(st[2]) + " changed_funcs=" + str(st[3]))


# IR 字符串字面量用的反斜杠（避免在源码里写转义字面量，便于 pa 自编译）。
BS: str = chr(92)
# ── R57 T-OPT：lower -> IR 框架的进程内优化元信息交接（ir 组第二段，ir_model.py 之后）──
#
# C++ 优化 pass 读三个 IR dump 里**看不见**的字段，pa 侧必须从 lower 进程内交接：
#   1) fn.vreg_ty.size()：lower 期 erase 指令后尾部仍留已分配 vreg（幽灵 vreg），
#      新 vreg 编号从它起（否则 str_cmp_all_ops 类用例差 1 号）；
#   2) fn.has_handlers：**不等于**有 setjmp —— for 迭代老路径（gen_for.cpp）直接
#      call_runtime(HandlerPush) 不置位（块名 for.iter.*），try/with 的 push_handler 置位；
#   3) R57c rc_immortal_elide 的字符串池 is_bytes 标志（canonical IR dump 不打印，
#      但 C++ char_tab_const 要求 !is_bytes：单字节 ASCII bytes 字面量与 str 字面量
#      文本相同，判据必须用 lower 的真实标志）。
#
# 交接路径：lower_mod2 写 VREG_POOL / R50 HANDLER_POOL / R57c STRBYTES_POOL ->
# pa_compiler 在 --opt=* 前调 ir_set_opt_meta(lower_vreg_sizes(), lower_handler_flags(),
# lower_str_bytes()) -> ir_parse_text 末尾
# 调 ir_apply_opt_meta 按函数下标填 IRFunc.vreg_size / handler_flag。
# 不在拼接编译器里的 plain Python 参考实现（tools/selfhost_*_check.py exec 本模块）
# 不调用 setter，池为空 -> apply 为空操作 -> 退回文本口径。
IR_OPT_META_READY: int = 1
IR_VREG_SIZES: list[int] = []
IR_HANDLER_FLAGS: list[int] = []
IR_STR_BYTES: list[int] = []


def ir_set_opt_meta(sizes: list[int], flags: list[int], str_bytes: list[int]) -> None:
    while len(IR_VREG_SIZES) > 0:
        IR_VREG_SIZES.pop()
    while len(IR_HANDLER_FLAGS) > 0:
        IR_HANDLER_FLAGS.pop()
    while len(IR_STR_BYTES) > 0:
        IR_STR_BYTES.pop()
    i: int = 0
    while i < len(sizes):
        IR_VREG_SIZES.append(sizes[i])
        i += 1
    i = 0
    while i < len(flags):
        IR_HANDLER_FLAGS.append(flags[i])
        i += 1
    i = 0
    while i < len(str_bytes):
        IR_STR_BYTES.append(str_bytes[i])
        i += 1


# R57c：字符串池第 idx 项是否 bytes 字面量（C++ IRStringLit::is_bytes；无 lower
# 交接时按 str 退回文本口径）。
def ir_str_is_bytes(idx: int) -> int:
    if idx >= 0 and idx < len(IR_STR_BYTES):
        return IR_STR_BYTES[idx]
    return 0


# R57：C++ fn.has_handlers 判据（ifconv/forward 等 pass 门禁）。真实值优先；
# 文本启发式 = eh.* => 1；setjmp 且 block 名 try.*/with.* => 1（for 迭代老路径
# gen_for.cpp 直接 call_runtime(HandlerPush) 不置 has_handlers、块名 for.iter.*）。
def ir_func_has_handlers(f: IRFunc) -> int:
    if ir_func_is_generator(f) == 1:
        return 1
    if f.handler_flag >= 0:
        return f.handler_flag
    has_eh: int = 0
    has_sj: int = 0
    named: int = 0
    bi: int = 0
    while bi < len(f.blocks):
        nm: str = f.blocks[bi].name
        if len(nm) >= 4 and nm[:4] == "try.":
            named = 1
        if len(nm) >= 5 and nm[:5] == "with.":
            named = 1
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            op: str = insts[ii].op
            if op == "eh.begin" or op == "eh.end" or op == "eh.landing.pad":
                has_eh = 1
            elif op == "setjmp":
                has_sj = 1
            ii += 1
        bi += 1
    if has_eh == 1 or (has_sj == 1 and named == 1):
        return 1
    return 0


# R60 M2 收尾：C++ fn.is_generator（resume 函数；lower/gen_suspend.cpp:27 置位）的文本面。
# resume 函数的 gen.state/gen.yield/gen.await/gen.done/... 只在可挂起函数里出现；
# 包装函数只有 gen.new/gen.set（C++ can_inline=false，见 opt_inline 的判据），不算。
def ir_func_is_generator(f: IRFunc) -> int:
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            op: str = insts[ii].op
            if len(op) > 4 and op[0:4] == "gen." and op != "gen.new" and op != "gen.set":
                return 1
            ii += 1
        bi += 1
    return 0


# ir_parse_text 末尾调用：按函数下标装 meta（IRModule/IRFunc 由 ir_model.py 定义）。
def ir_apply_opt_meta(m: IRModule) -> None:
    if len(IR_VREG_SIZES) == 0 and len(IR_HANDLER_FLAGS) == 0:
        return
    fi: int = 0
    while fi < len(m.funcs):
        if fi < len(IR_VREG_SIZES):
            m.funcs[fi].vreg_size = IR_VREG_SIZES[fi]
        if fi < len(IR_HANDLER_FLAGS):
            m.funcs[fi].handler_flag = IR_HANDLER_FLAGS[fi]
        fi += 1
