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
#   4) R61：fn.env_slot（有捕获的嵌套函数 >= 0）与 ClosureMeta.cells 是否非空 ——
#      C++ can_inline = simple_closure && !has_handlers && ...（src/lower/lower.cpp:711），
#      其中 simple_closure = env.empty() && cells.empty()；rewrite_direct_calls 另需
#      callee.env_slot < 0（src/opt/inline.cpp:755）。env 槽只表现为一个 unknown 槽、
#      cell 槽与普通 list 槽同形 —— IR 文本完全不可见，只能由 lower 交接。
#
# Metadata belongs to the IR that receives it. The text-only reference
# has no lowering metadata and uses the original conservative defaults.
def ir_str_is_bytes(m: IRModule, idx: int) -> int:
    if idx >= 0 and idx < len(m.str_bytes):
        return m.str_bytes[idx]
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


def ir_apply_opt_meta(m: IRModule, sizes: list[int], flags: list[int], str_bytes: list[int],
                      env_slots: list[int], cell_flags: list[int]) -> None:
    m.str_bytes = str_bytes[:]
    fi: int = 0
    while fi < len(m.funcs):
        if fi < len(sizes):
            m.funcs[fi].vreg_size = sizes[fi]
        if fi < len(flags):
            m.funcs[fi].handler_flag = flags[fi]
        # R61：closure_flag = env_slot>=0 + 2*cells非空（-1 = 未交接，退文本口径）。
        if fi < len(env_slots) and fi < len(cell_flags):
            cf: int = 0
            if env_slots[fi] >= 0:
                cf += 1
            if cell_flags[fi] == 1:
                cf += 2
            m.funcs[fi].closure_flag = cf
        fi += 1


# Instruction positions are meaningful only in the final optimized layout.
def ir_collect_origins(m: IRModule) -> list[list[int]]:
    result: list[list[int]] = []
    for f in m.funcs:
        one: list[int] = []
        for b in f.blocks:
            for ins in b.insts:
                one.append(ins.origin)
        result.append(one)
    return result
