# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_async.py —— R57 新增段：async/await 最小协程子集（lower gen.* 状态机、
# asyncio run/sleep、gen 元数据侧通道；从 lower_mod2/lower_base 尾部切出保各自 <=1200 行）。
# 顺序契约：lower_mod2.py → lower_async.py → lower_async2.py → lower_closure.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
    return lower_module_ir(mod, srcpath)

def lower_file_ir(path: str) -> str:
    return lower_source_text(read_source(path), path)
# ── R68 IR 内存交接（路线 B，docs/arch/156-r67-ir-handoff.md §5.1）──────────────
# lower_module_ir 尾把本次 IrMod 存进本池，canonical 路径的 asm 侧用 irf_from_lower 直构
# Module（跳过 IR 文本解析）。与 BIG_POOL 同机制（每次替旧值，batch 多文件不泄漏）；
# 默认路径（交接关）dump_ir/返回值逐字节不变，仅多存一个池引用。
# 注：本段是 lower.py 的行序切片（文件首行不是顶层边界），池声明放文件尾（顶层）。
LOWER_IRMOD_POOL: list[IrMod] = []
LOWER_HANDOFF_SKIP: list[int] = [0]

def lower_irmod_pool() -> IrMod:
    return LOWER_IRMOD_POOL[0]

def lower_handoff_set(v: int) -> None:
    # 1 = 交接且 .ir 不落盘：lower_module_ir 跳 dump_ir 文本装配（省 29MB join），返回空串。
    LOWER_HANDOFF_SKIP[0] = v
# R57 T-COV async：生成器/协程元数据池（gen.new 的 n_slots/resume/frame_kind
# 与 gcrel 槽种类；每生成器一行 "<n_slots>|<resume_fidx>|<frame_kind>|<slot>:<kind>,..."）。
GEN_META_POOL: list[str] = []
# 每函数一标志（下标 = IR 函数下标）：1 = resume 函数（gen 帧 ABI），0 = 普通。
GEN_FUNC_POOL: list[int] = []


def lower_gen_meta() -> list[str]:
    out: list[str] = []
    i: int = 0
    while i < len(GEN_META_POOL):
        out.append(GEN_META_POOL[i])
        i += 1
    return out


def lower_gen_func_flags() -> list[int]:
    out: list[int] = []
    i: int = 0
    while i < len(GEN_FUNC_POOL):
        out.append(GEN_FUNC_POOL[i])
        i += 1
    return out

# resume 与创建包装共享槽布局；await/yield 前清临时引用、摘 handler，
# 续跑时按状态重挂。生成器另存清理动作，供 close 逆序执行。
# 异步迭代和异步上下文管理器共用 async_suspend_value。


def sig_heap_ok(t: str) -> int:
    # R73 T-COV B08/B07：生成器/异步生成器/协程值类型是 RC 堆签名类型
    #（stage0 traits_of(Generator/Coroutine).heap = true）；形参/字段/返回
    # 只声明/传递时不涉及值面建模，允许进 lower（值面由 yield/await 路径管）。
    if t == "generator" or t[0:10] == "generator[":
        return 1
    if t == "asyncgen" or t[0:9] == "asyncgen[":
        return 1
    if t == "coroutine" or t[0:10] == "coroutine[":
        return 1
    return 0


def async_unsup() -> None:
    # 归桶口径：未建模的 async 形态保持 R56 首错文本（corpus_gaps B07 规则）。
    unsup("async function")


def async_method_ret(rt: str) -> str:
    # async 方法的存储返回类型 = coroutine[元素类型]（未注解 → fail-closed，文本沿用
    # async function 归桶口径）。
    if rt == "":
        async_unsup()
    return "coroutine[" + rt + "]"


def method_is_async(ci: Cls, j: int) -> int:
    if ci.method_defs[j].head.find(" async") >= 0:
        return 1
    return 0


def coroutine_inner(t: str) -> str:
    # "coroutine[T]" -> "T"（非协程返回 ""）。
    if t[0:10] == "coroutine[" and t[len(t) - 1:len(t)] == "]":
        return t[10:len(t) - 1]
    return ""


def ty_is_coroutine(t: str) -> int:
    if t == "coroutine" or t[0:10] == "coroutine[":
        return 1
    return 0


def ty_awaitable_elem(t: str) -> str:
    # R59 B07：awaitable 的元素类型（stage0 typecheck await：coroutine/task/
    # future 的结果类型 = sub[0]）；非 awaitable 返回 ""。
    if t == "coroutine" or t[0:10] == "coroutine[":
        return coroutine_inner(t)
    if t[0:5] == "task[" and t[len(t) - 1:len(t)] == "]":
        return t[5:len(t) - 1]
    if t[0:7] == "future[" and t[len(t) - 1:len(t)] == "]":
        return t[7:len(t) - 1]
    return ""


def ty_is_awaitable(t: str) -> int:
    if ty_is_coroutine(t) == 1:
        return 1
    if ty_awaitable_elem(t) != "":
        return 1
    return 0


def await_result_ty(t: str) -> str:
    # stage0：await 的静态类型 = awaitable 的元素类型（coroutine/task/future）；
    # unknown 保持 unknown。
    inner: str = ty_awaitable_elem(t)
    if inner != "":
        return inner
    if ty_is_coroutine(t) == 1:
        return "unknown"
    if t == "unknown" or t == "":
        return "unknown"
    async_unsup()
    return "unknown"


def async_scalar_ty(t: str) -> int:
    # 本子集的标量域（堆类型不建模：堆形参/堆局部/堆返回的槽释放口径未复刻）。
    if t == IR_INT or t == IR_BOOL or t == IR_FLOAT or t == IR_NONE:
        return 1
    if t == "u64":
        return 1
    return 0


# R59 B07：asyncio 模块成员表（stage0 typecheck/call_modules.cpp 的 asyncio_call
# 名单 + lower/call_asyncio.cpp）。未列的成员保持 fail-closed（模块成员表口径）。
ASYNCIO_MEMBERS: list[str] = [
    "run", "sleep", "gather", "create_task", "Future", "Event", "Lock",
    "Queue", "Semaphore", "TaskGroup", "timeout", "wait_for",
    "wait_readable", "wait_writable",
]


def asyncio_name_ok(member: str) -> int:
    i: int = 0
    while i < len(ASYNCIO_MEMBERS):
        if ASYNCIO_MEMBERS[i] == member:
            return 1
        i += 1
    return 0


def asyncio_member_name(n: Node) -> str:
    # `asyncio.<member>(...)` 的成员名；非 asyncio 模块调用返回 ""。
    fk: list[Node] = maybe_grp(n, "func:")
    if len(fk) != 1:
        return ""
    fn0: Node = fk[0]
    if fn0.kind != "BIN" or fn0.head[0:11] != "Attribute(.":
        return ""
    if mod_node_module(fn0.kids[0]) != "asyncio":
        return ""
    return fn0.head[11:len(fn0.head) - 1]


def async_call_shape_ok(e: Node) -> int:
    # 值/await 位置的调用形态白名单：名字调用（模块级函数/原生函数）与属性
    # 调用（asyncio 成员或类实例方法）。类型面与降级面由 gen 层 fail-closed
    # （await 的类型检查失败仍走 async_unsup → B07 归桶口径）。
    if e.kind != "CALL":
        return 0
    fk: list[Node] = maybe_grp(e, "func:")
    if len(fk) != 1:
        return 0
    fn0: Node = fk[0]
    if fn0.kind == "LEAF" and fn0.head[0:5] == "Name(":
        return 1
    if fn0.kind == "BIN" and fn0.head[0:11] == "Attribute(.":
        member: str = asyncio_member_name(e)
        if member != "":
            return asyncio_name_ok(member)
        return 1
    return 0


def async_awaitable_ok(e: Node) -> None:
    # await 的操作数：R57 只允许「协程函数直接调用 / asyncio.sleep」；R59 放宽
    # 到整句位置的值面（名字 / 调用）；awaitable 类型由 gen_await 按静态类型
    # 校验（stage0 typecheck 的 await 结果类型 = coroutine/task/future 的 sub[0]）。
    if e.kind == "LEAF" and e.head[0:5] == "Name(":
        return
    if e.kind == "CALL" and async_call_shape_ok(e) == 1:
        return
    async_unsup()


def async_simple_expr(e: Node) -> int:
    # 非 await 的「简单标量表达式」白名单（不产生堆值/协程）：常量（非 str/
    # bytes）、名字、算术/比较/布尔/一元/条件表达式、print(...) 调用。
    if e.kind == "LEAF":
        h: str = e.head
        if h[0:5] == "Name(":
            return 1
        if h[0:9] == "Constant(":
            inner: str = const_inner(h)
            if inner == "None" or inner == "True" or inner == "False":
                return 1
            if len(inner) > 0 and (inner[0] == chr(34) or inner[0] == chr(39)):
                return 0
            if len(inner) > 1 and inner[0] == "b":
                return 0
            return 1
        return 0
    if e.kind == "SEQ":
        return 0
    if e.kind == "CALL":
        fk: list[Node] = grp(e, "func:")
        if len(fk) != 1:
            return 0
        fn0: Node = fk[0]
        if fn0.kind != "LEAF" or fn0.head != "Name(print)":
            # R59 B07：值位置的普通调用（协程/任务构造、同步函数调用）——
            # 具体指令形态由 gen_call 生成，gen 不支持的形态在此前已 fail-closed。
            return async_call_shape_ok(e)
        args: list[Node] = maybe_grp(e, "args:")
        i: int = 0
        while i < len(args):
            if async_simple_expr(args[i]) == 0:
                return 0
            i += 1
        return 1
    if e.kind == "BIN":
        h = e.head
        if h[0:11] == "Attribute(.":
            # R59 B07：方法体里的 `self.<字段>` 读（标量字段；堆字段的槽释放
            # 口径由 gen 层处理）。只放行 self 接收者，其它属性保持 fail-closed。
            b0: Node = e.kids[0]
            if b0.kind == "LEAF" and b0.head == "Name(self)":
                return 1
            return 0
        if h == "Subscript":
            return 0
        if h == "Await" or h[0:7] == "Yield(" or h == "YieldFrom":
            return 0
        if h[0:9] == "JoinedStr":
            return 0
    i = 0
    while i < len(e.kids):
        if async_simple_expr(e.kids[i]) == 0:
            return 0
        i += 1
    i = 0
    while i < len(e.groups):
        j: int = 0
        while j < len(e.groups[i].kids):
            if async_simple_expr(e.groups[i].kids[j]) == 0:
                return 0
            j += 1
        i += 1
    return 1


def async_check_stmt(st: Node) -> None:
    k: str = st.kind
    if k == "LABELED":
        h: str = st.head
        if h == "Assign":
            tg: Node = grp(st, "target:")[0]
            if tg.kind == "BIN" and tg.head[0:11] == "Attribute(.":
                return
            if tg.kind != "LEAF" or tg.head[0:5] != "Name(":
                async_unsup()
            return
        if h == "AnnAssign":
            tg2: Node = grp(st, "target:")[0]
            if tg2.kind != "LEAF" or tg2.head[0:5] != "Name(":
                async_unsup()
            return
        if h[0:10] == "AugAssign(":
            return
        async_unsup()
    if k == "BIN":
        if st.head == "ExprStmt":
            # R60 covasync3：表达式语句接受任意表达式（print/await/普通调用）。
            return
        if st.head == "Return":
            return
        if st.head == "Raise":
            return
        async_unsup()
    if k == "LEAF":
        if st.head == "Pass" or st.head == "Break" or st.head == "Continue":
            # R80：break/continue 的早退清理走 cleanups 的 loop_brk/loop_cont
            #（与 stage0 可挂起函数同一份 emit_cleanup_exits）。
            return
        async_unsup()
    if k == "IF":
        i: int = 0
        while i < len(st.groups):
            g: Group = st.groups[i]
            if g.label == "branch(test):":
                pass
            else:
                j: int = 0
                while j < len(g.kids):
                    async_check_stmt(g.kids[j])
                    j += 1
            i += 1
        return
    if k == "WHILE" or k == "FOR":
        i = 0
        while i < len(st.groups):
            g2: Group = st.groups[i]
            if g2.label == "body:" or g2.label == "orelse:":
                j2: int = 0
                while j2 < len(g2.kids):
                    async_check_stmt(g2.kids[j2])
                    j2 += 1
            i += 1
        return
    if k == "TRY":
        # R60 covasync3：try/except（finally 与「保护区内含 await」暂未建模）
        # 走 stage0 对可挂起函数固定的老 setjmp 路径。
        # R80：finally 走可挂起函数的状态机路径（gen_finally 的 is_coro 分支，
        # pend 槽 + ExcDone.pending_slot），与 stage0 lower_finally 同口径。
        i = 0
        while i < len(st.groups):
            g3: Group = st.groups[i]
            j3: int = 0
            while j3 < len(g3.kids):
                async_check_stmt(g3.kids[j3])
                j3 += 1
            i += 1
        return
    if k == "WITH":
        # R80：普通 with 与 async with（head "With async"）都准入——with 的
        # handler 记录已由挂起快照/suspend/rearm/close 建模（stage0 同一份
        # 状态机）；未建模的管理器形态由 gen_with 自己 fail-closed。
        i = 0
        while i < len(st.groups):
            g4: Group = st.groups[i]
            if g4.label == "":
                j4: int = 0
                while j4 < len(g4.kids):
                    async_check_stmt(g4.kids[j4])
                    j4 += 1
            i += 1
        return
    if async_genexpr_def(st) == 0:
        async_unsup()


def async_subtree_has_await(n: Node, depth: int) -> int:
    # 仅允许当前推导式自己的异步迭代层；嵌套表达式里的挂起会清掉外层临时栈。
    if (n.kind == "BIN" and n.head == "Await") or (depth > 1 and n.head == "Comprehension async"):
        return 1
    if n.kind == "FUNCDEF" or n.kind == "CLASSDEF" or n.kind == "LAMBDA":
        return 0
    i: int = 0
    while i < len(n.kids):
        if async_subtree_has_await(n.kids[i], depth + 1) == 1:
            return 1
        i += 1
    j: int = 0
    while j < len(n.groups):
        gk: list[Node] = n.groups[j].kids
        k2: int = 0
        while k2 < len(gk):
            if async_subtree_has_await(gk[k2], depth + 1) == 1:
                return 1
            k2 += 1
        j += 1
    return 0


def async_body_ok(m: IrMod, n: Node) -> None:
    # async def 的最小可用子集校验（fail-closed 统一报 "async function"）。
    # R73 堆返回由 gen_finish 交接；R80 asyncgen：体内有 yield → asyncgen[Y]。
    body: list[Node] = grp(n, "body:")
    agen_y: int = cov_has_yield_block(body)
    r: str = ret_ty(n)
    if r == "" and agen_y == 0:
        if async_ret_missing_none(body) == 1:
            r = IR_NONE
        else:
            r = async_infer_ret(m, n, body)
    r = async_ret_fill(r)
    # R89：返回类型推断成 unknown（未注解 + 返回 unknown 值域表达式，例如装饰器
    # 工厂里的 async wrapper）是合法的 —— 协程结果按 unknown 机器字交接。
    if agen_y == 0 and async_scalar_ty(r) == 0 and is_heap(r) == 0 and r != "unknown":
        async_unsup()
    i: int = 0
    while i < len(n.args_info):
        a: ArgRec = n.args_info[i]
        if (a.kind == "posonly" or a.kind == "arg") and async_genexpr_def(n) == 0:
            t: str = ann_ty(a.ann)
            # 合成迭代器的形参由外层实参推断，infer_validate 会核对最终类型。
            # R87：缺注解（t == ""）不是「不支持的类型」——它由
            # infer_missing_annot 回填，仍回填不了时由 infer_validate 拒绝
            # （口径见 lower_infer.infer_validate）。此前这里把空注解当成
            # 未知类型面直接 async_unsup()，使任何带未注解形参的 async
            # 函数整体被拒。
            if (t != "" and async_scalar_ty(t) == 0 and is_heap(t) == 0 and
                    t != "unknown"):
                async_unsup()
        i += 1
    i = 0
    while i < len(body):
        async_check_stmt(body[i])
        i += 1


def cleanup_gen_mark(m: IrMod, f: IrFn) -> None:
    # stage0 Lowerer::cleanup_gen_mark：临时栈水位从帧槽读回后 cleanup。
    if f.gen_mark_slot < 0:
        return
    mv: int = e_load_slot(m, f, f.gen_mark_slot, IR_INT)
    rc_cleanup(m, f, mv)


def exc_enter_coro(m: IrMod, f: IrFn) -> None:
    # stage0 Lowerer::exc_enter（gen_suspend 版）：把本帧的异常上下文挂上。
    c: int = e_slot_addr(m, f, f.gen_exc_cur)
    t: int = e_slot_addr(m, f, f.gen_exc_top)
    tok: int = e_call_rt(m, f, "pa_exc_enter", IR_INT, [c, t])
    e_store_slot(m, f, f.gen_exc_tok, tok)


def exc_leave_coro(m: IrMod, f: IrFn) -> None:
    c: int = e_slot_addr(m, f, f.gen_exc_cur)
    t: int = e_slot_addr(m, f, f.gen_exc_top)
    tok: int = e_load_slot(m, f, f.gen_exc_tok, IR_INT)
    e_call_rt_void(m, f, "pa_exc_leave", [c, t, tok])


def gen_finish(m: IrMod, f: IrFn, v: int, rty: str) -> None:
    # stage0 Lowerer::gen_finish：返回值交接 -> 清临时栈 -> 释放帧槽 -> 摘异常
    # 上下文 -> gen.done（无返回值时 gen.done 不带操作数）。
    # R75：完成值的所有权先接管（堆值 rc_inc、unknown rc_inc_unknown），再做
    # 清理——与 emit_yield 同口径，否则清理释放帧槽时可能是唯一强引用。
    if v >= 0:
        if is_heap(rty):
            rc_inc(m, f, v)
        elif rty == "unknown":
            rc_inc_unknown(m, f, v)
    cleanup_gen_mark(m, f)
    release_heap_slots(m, f)
    exc_leave_coro(m, f)
    if v >= 0:
        fn_emit(m, f, "gen.done", "gen.done " + vs(v))
    else:
        fn_emit(m, f, "gen.done", "gen.done")


def async_suspend_value(m: IrMod, f: IrFn, wv: int, rt: str) -> int:
    # stage0 Lowerer::suspend_on_awaitable 的值面（从 gen_await 抽出供 async
    # with/for 复用）：awaitable 所有权交给 out -> 摘异常上下文 -> 清临时栈 ->
    # 摘 handler 记录/快照 -> gen.await -> 续跑块入口 gen.sent（事件循环把结果
    # 引用转进来）。
    if GEN_CLOSE_REPLAY[0] == 1:
        unsup("await in generator close cleanup")
    wvt: str = f.vtypes[wv]
    if is_heap(wvt):
        rc_inc(m, f, wv)
    elif wvt == "unknown":
        rc_inc_unknown(m, f, wv)
    exc_leave_coro(m, f)
    cleanup_gen_mark(m, f)
    gen_suspend_handlers(m, f)
    sid: int = f.gen_state_next
    f.gen_state_next += 1
    cont: int = fn_new_block(f, "g.await")
    f.gen_states.append(sid)
    f.gen_cont.append(cont)
    gen_snap_capture(f)
    if f.gen_kind == 3:
        gen_ck_capture(f)
    fn_emit(m, f, "gen.await", "gen.await " + vs(wv) + ", state=" + str(sid))
    fn_switch(f, cont)
    sent: int = fn_def(m, f, rt, "gen.sent")
    # stage0 suspend_on_awaitable：堆结果（list/tuple/dict/...）进临时栈，
    # 语句末由 gen_stmt_coro_hook 的 cleanup 释放。
    if is_heap(rt):
        rc_temp_push_borrowed(m, f, sent)
    return sent


def gen_await(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # stage0 Lowerer::lower_await + suspend_on_awaitable：
    #   awaitable 所有权交给 out -> 摘异常上下文 -> 清临时栈 -> gen.await ->
    #   续跑块入口 gen.sent（事件循环把结果引用转进来）。
    if f.is_coro != 1:
        async_unsup()
    aw: Node = n.kids[0]
    wt: str = expr_type(m, env, aw)
    rt: str = ""
    if ty_is_awaitable(wt) == 1:
        rt = await_result_ty(wt)
    elif wt == "unknown":
        rt = "unknown"
    else:
        async_unsup()
    wv: int = gen_expr(m, f, env, aw)
    return async_suspend_value(m, f, wv, rt)


def mk_coro_ty(t: str) -> str:
    return "coroutine[" + t + "]"


def mk_task_ty(t: str) -> str:
    return "task[" + t + "]"


def mk_future_ty(t: str) -> str:
    return "future[" + t + "]"


def mk_queue_ty(t: str) -> str:
    return "asyncio.Queue[" + t + "]"


def list_kind_filled_ty(t: str) -> int:
    # stage0 list_kind_filled(mk_list(T))：0 非堆 / 1 堆 / 2 mixed·unknown / 4 全 float。
    if t[0:5] == "list[" and t[len(t) - 1:len(t)] == "]":
        e: str = t[5:len(t) - 1]
        if e == "unknown":
            return 2
        if e == IR_FLOAT:
            return 4
        if is_heap(e):
            return 1
        return 0
    return 2


def queue_kind_of_ty(t: str) -> int:
    # stage0 queue_kind：元素 unknown/容器未知 → 1（引用域），非堆标量 → 0。
    if t[0:14] == "asyncio.Queue[" and t[len(t) - 1:len(t)] == "]":
        e: str = t[14:len(t) - 1]
        if e == "unknown":
            return 1
        if is_heap(e):
            return 1
        return 0
    return 1


def ty_join_narrow(a: str, b: str) -> str:
    # gather 元素类型的窄 join（stage0 join 的标量面）：同型/数值提升；合不了
    # 返回 ""（调用点 fail-closed，不猜类型）。
    if a == "":
        return b
    if b == "":
        return a
    if a == b:
        return a
    if is_num_ty(a) == 1 and is_num_ty(b) == 1:
        if a == IR_FLOAT or b == IR_FLOAT:
            return IR_FLOAT
        return IR_INT
    return ""


def asyncio_run_ret_ty(cty: str) -> str:
    # stage0 call_asyncio.cpp：run 的结果类型 = 协程元素类型；unknown/float 退化成
    # unknown（float 结果按机器字位模式返回，不能当 float 值解释）。
    inner: str = coroutine_inner(cty)
    if inner == "":
        return "unknown"
    if inner == "unknown":
        return "unknown"
    return inner


def asyncio_gather_ret_ty(m: IrMod, env: Env, args: list[Node]) -> str:
    # stage0 typecheck gather：结果 = coroutine[list[join(各实参结果类型)]]；
    # 非 awaitable 实参类型在 stage0 是类型错误，这里 fail-closed。
    elems: list[str] = []
    i: int = 0
    while i < len(args):
        at: str = expr_type(m, env, args[i])
        e: str = ty_awaitable_elem(at)
        if e == "" and at != "unknown":
            unsup("asyncio.gather() argument is not awaitable: " + at)
        elems.append(e)
        i += 1
    acc: str = ""
    i = 0
    while i < len(elems):
        if elems[i] == "":
            i += 1
            continue
        if acc == "":
            acc = elems[i]
        else:
            acc = ty_join_narrow(acc, elems[i])
            if acc == "":
                unsup("asyncio.gather() mixed element types")
        i += 1
    if acc == "":
        acc = "unknown"
    return mk_coro_ty("list[" + acc + "]")


def asyncio_call_ret(m: IrMod, env: Env, n: Node, member: str) -> str:
    # asyncio 成员调用的静态结果类型（stage0 typecheck/call_modules.cpp 的
    # asyncio_call）：模块属性调用与 from-import 绑定名共用。
    args: list[Node] = maybe_grp(n, "args:")
    if member == "run":
        if len(args) != 1:
            unsup("asyncio.run() takes exactly one coroutine")
        return asyncio_run_ret_ty(expr_type(m, env, args[0]))
    if member == "sleep":
        return mk_coro_ty(IR_NONE)
    if member == "Future":
        return mk_future_ty("unknown")
    if member == "Event":
        return "asyncio.Event"
    if member == "Lock":
        return "asyncio.Lock"
    if member == "Queue":
        # R60 covasync3：带标注的赋值（q: asyncio.Queue[float] = asyncio.Queue()）
        # 把标注的目标类型交给构造（stage0 pending_queue_ty_ 口径）。
        if m.expect[0:14] == "asyncio.Queue[" and m.expect[len(m.expect) - 1:len(m.expect)] == "]":
            return m.expect
        return mk_queue_ty("unknown")
    if member == "Semaphore":
        return "asyncio.Semaphore"
    if member == "TaskGroup":
        return "asyncio.TaskGroup"
    if member == "timeout":
        return "asyncio.Timeout"
    if member == "wait_for":
        if len(args) != 2:
            unsup("asyncio.wait_for() takes exactly two arguments")
        e2: str = ty_awaitable_elem(expr_type(m, env, args[0]))
        if e2 == "":
            e2 = "unknown"
        return mk_coro_ty(e2)
    if member == "wait_readable" or member == "wait_writable":
        return mk_coro_ty(IR_NONE)
    if member == "create_task":
        if len(args) != 1:
            unsup("asyncio.create_task() takes exactly one coroutine")
        at3: str = expr_type(m, env, args[0])
        if (ty_is_coroutine(at3) == 0 and ty_is_task_ty(at3) == 0 and
                ty_is_future_ty(at3) == 0 and at3 != "unknown"):
            unsup("asyncio.create_task() expects a coroutine, got " + at3)
        e3: str = ty_awaitable_elem(at3)
        if e3 == "":
            e3 = "unknown"
        return mk_task_ty(e3)
    if member == "gather":
        return asyncio_gather_ret_ty(m, env, args)
    return ""


def asyncio_attr_ret(m: IrMod, env: Env, n: Node) -> str:
    # `asyncio.<member>(...)` 的静态结果类型（非 asyncio 调用返回 ""）。
    member: str = asyncio_member_name(n)
    if member == "":
        # R60 covasync3：asyncio 原语实例方法（Event/Lock/Queue/Semaphore）。
        pm: str = asyncio_prim_receiver_meth_ret(m, env, n)
        if pm != "":
            return pm
        # R59 B07：Task/Future 的最小方法集（done/cancel/cancelled）返回 bool。
        return task_future_attr_ret(m, env, n)
    return asyncio_call_ret(m, env, n, member)


def task_future_attr_ret(m: IrMod, env: Env, n: Node) -> str:
    # Task/Future 的 done/cancel/cancelled 结果类型（bool）；其它属性返回 ""。
    # R80：成员表放宽（result/exception/set_result/set_exception/add_done_callback
    # 等）由 lower_async2.py 的 tf_attr_ret 维护（拼接顺序在其后，调用期解析）。
    return tf_attr_ret(m, env, n)
# ── R73 T-COV B07/B08：挂起点 handler 快照（stage0 gen_suspend.cpp close/arm）──
# 每 resume 函数（按 f.idx）每个挂起点（按 gen_states 下标）的编译期 cleanup 栈
# handler 项快照：handler 槽 + 该 try 的 landing pad 块。挂起时 handler 记录从
# 运行期链上摘下（gen.await/gen.yield 前的 exc_leave），续跑时要按原顺序重新压栈
# 并重新 setjmp（jmp_buf 属于已经返回的旧 resume 帧）；close 路径要把这些记录
# free 掉。池按函数下标索引，编译函数头重建对应项。
GEN_STATE_HS: list[list[list[int]]] = []
GEN_STATE_HL: list[list[list[int]]] = []


def gen_state_snap_init(f: IrFn) -> None:
    while len(GEN_STATE_HS) <= f.idx:
        GEN_STATE_HS.append([])
        GEN_STATE_HL.append([])
    GEN_STATE_HS[f.idx] = []
    GEN_STATE_HL[f.idx] = []


def gen_snap_grow(f: IrFn) -> None:
    while len(GEN_STATE_HS) <= f.idx:
        GEN_STATE_HS.append([])
        GEN_STATE_HL.append([])


def gen_snap_slot_of(text: str, slot: int) -> int:
    # "load.slot sN" 的槽号是否等于 slot（避免 s1/s10 前缀误配）。
    p: int = text.find("load.slot s")
    if p < 0:
        return 0
    q: int = p + 11
    num: int = 0
    got: int = 0
    while q < len(text) and text[q] >= "0" and text[q] <= "9":
        num = num * 10 + (ord(text[q]) - 48)
        got = 1
        q += 1
    if got == 0:
        return 0
    if num == slot:
        return 1
    return 0


def gen_snap_land(f: IrFn, slot: int) -> int:
    # handler 槽对应 setjmp 的 landing pad：`%h = load.slot sN; %sj = setjmp %h;
    # branch %sj, bbLAND, bbBODY` 三元组 -> 返回 bbLAND；找不到返回 -1。
    b: int = 0
    while b < len(f.blocks):
        ins: list[Rec] = f.blocks[b].insts
        j: int = 0
        while j + 1 < len(ins):
            r: Rec = ins[j]
            if r.op == "setjmp" and j >= 1:
                pv: Rec = ins[j - 1]
                if pv.op == "load.slot" and gen_snap_slot_of(pv.text, slot) == 1:
                    bt: str = ins[j + 1].text
                    if bt[0:7] == "branch ":
                        p1: int = bt.find(", bb")
                        if p1 >= 0:
                            return ir_int_at(bt, p1 + 4)
            j += 1
        b += 1
    return -1


def ck_runtime_handler(k: str) -> int:
    # stage0 has_runtime_handler：cleanup 栈项是否在运行期 handler 链上占用一条记录
    #（挂起要摘、续跑要重挂、close 要 free）。已建模 handler/finally/with/awith。
    if k == "handler" or k == "finally" or k == "with" or k == "awith":
        return 1
    return 0


def gen_suspend_handlers(m: IrMod, f: IrFn) -> None:
    # stage0 gen.cpp emit_yield/suspend_on_awaitable：挂起前把 handler 记录从
    # 运行期全局链上按内到外摘下（resume 帧已返回，longjmp 进去是野跳）；续跑
    # 时由 g.arm 重挂 + 重新 setjmp。
    i: int = len(f.ck_kind) - 1
    while i >= 0:
        if ck_runtime_handler(f.ck_kind[i]) == 1:
            e_call_rt_void(m, f, "pa_handler_suspend", [e_load_slot(m, f, f.ck_slot[i], IR_INT)])
        i -= 1


def gen_snap_capture(f: IrFn) -> None:
    # 挂起点成立时快照当前 cleanup 栈里的 handler 项（stage0 gs.cleanups 口径）。
    gen_snap_grow(f)
    hs: list[int] = []
    hl: list[int] = []
    i: int = 0
    while i < len(f.ck_kind):
        if ck_runtime_handler(f.ck_kind[i]) == 1:
            hs.append(f.ck_slot[i])
            hl.append(gen_snap_land(f, f.ck_slot[i]))
        i += 1
    GEN_STATE_HS[f.idx].append(hs)
    GEN_STATE_HL[f.idx].append(hl)


def gen_snap_hs(f: IrFn, i: int) -> list[int]:
    gen_snap_grow(f)
    if i < len(GEN_STATE_HS[f.idx]):
        return GEN_STATE_HS[f.idx][i]
    return []


def gen_snap_hl(f: IrFn, i: int) -> list[int]:
    gen_snap_grow(f)
    if i < len(GEN_STATE_HL[f.idx]):
        return GEN_STATE_HL[f.idx][i]
    return []


def gen_close_handler_blocks(m: IrMod, f: IrFn, close_blocks: list[int],
                             close_states: list[int]) -> None:
    # stage0 gen_suspend.cpp close 路径（handler 子集）：有 handler 快照的挂起点
    # 生成 g.close 块——按快照逆序 free handler 记录，再走统一收尾（水位/帧槽/
    # 异常上下文/gen.done）。块/指令顺序与 stage0 同序（影响 vreg 编号）。
    i: int = 0
    while i < len(f.gen_states):
        hs: list[int] = gen_snap_hs(f, i)
        if len(hs) > 0:
            cb: int = fn_new_block(f, "g.close")
            fn_switch(f, cb)
            j: int = len(hs) - 1
            while j >= 0:
                e_call_rt_void(m, f, "pa_handler_free", [e_load_slot(m, f, hs[j], IR_INT)])
                j -= 1
            cleanup_gen_mark(m, f)
            release_heap_slots(m, f)
            exc_leave_coro(m, f)
            fn_emit(m, f, "gen.done", "gen.done")
            close_blocks.append(cb)
            close_states.append(f.gen_states[i])
        i += 1


def gen_arm_handlers(m: IrMod, f: IrFn, hs: list[int], hl: list[int],
                     next_name: str) -> None:
    # stage0 g.arm 块：按快照顺序 HandlerRearm + 重新 setjmp（分支失败即 longjmp
    # 回本帧的 landing pad），全部重挂后由调用方 jump 续跑/重抛。
    j: int = 0
    while j < len(hs):
        e_call_rt_void(m, f, "pa_handler_rearm", [e_load_slot(m, f, hs[j], IR_INT)])
        sj: int = e_setjmp_handler(m, f, hs[j])
        nb: int = fn_new_block(f, next_name)
        e_branch(m, f, sj, hl[j], nb)
        fn_switch(f, nb)
        j += 1


def gen_dispatch_norm(m: IrMod, f: IrFn, st_v: int, cur: int) -> int:
    # 正常恢复分发：state == id -> （有 handler 快照时先进 g.arm 重挂）续跑块。
    i: int = 0
    while i < len(f.gen_states):
        fn_switch(f, cur)
        cid: int = e_const_int(m, f, f.gen_states[i])
        cc: int = e_cmp(m, f, "eq", st_v, cid)
        hs: list[int] = gen_snap_hs(f, i)
        target: int = f.gen_cont[i]
        if len(hs) > 0:
            target = fn_new_block(f, "g.arm")
        nextb: int = fn_new_block(f, "g.disp")
        e_branch(m, f, cc, target, nextb)
        if len(hs) > 0:
            fn_switch(f, target)
            gen_arm_handlers(m, f, hs, gen_snap_hl(f, i), "g.arm.next")
            e_jump(m, f, f.gen_cont[i])
        cur = nextb
        i += 1
    return cur


def gen_dispatch_throw(m: IrMod, f: IrFn, st_v: int, tcur: int) -> int:
    # 异常注入分发：先重挂 handler 再 rethrow（throw()/await 失败落到挂起点的
    # try/except 要能抓到）。
    i: int = 0
    while i < len(f.gen_states):
        fn_switch(f, tcur)
        cid: int = e_const_int(m, f, f.gen_states[i])
        cc: int = e_cmp(m, f, "eq", st_v, cid)
        arm: int = fn_new_block(f, "g.throw.arm")
        nextb: int = fn_new_block(f, "g.throw.disp")
        e_branch(m, f, cc, arm, nextb)
        fn_switch(f, arm)
        gen_arm_handlers(m, f, gen_snap_hs(f, i), gen_snap_hl(f, i), "g.throw.arm.next")
        # R89：yield from 委托挂起点——取走帧里的异常（所有权转移），交回
        # 委托循环的 cond，由它改走 throw 路转给子生成器（stage0 的
        # delegate_cond 口径）；非委托挂起点照旧在本帧重新抛出。
        dcond: int = gen_del_get(f, i, 0)
        if dcond >= 0:
            dexc: int = gen_del_get(f, i, 1)
            excp: int = fn_def(m, f, IR_INT, "gen.take.exc")
            if dexc >= 0:
                e_store_slot(m, f, dexc, excp)
            e_jump(m, f, dcond)
        else:
            fn_emit(m, f, "gen.rethrow", "gen.rethrow")
        tcur = nextb
        i += 1
    return tcur


def gen_dispatch_close(m: IrMod, f: IrFn, st_v: int, close_disp: int,
                       close_states: list[int], close_blocks: list[int],
                       close_default: int) -> None:
    # close 分发：state == id -> 该挂起点的 g.close 块，否则落 close.default。
    fn_switch(f, close_disp)
    ccur: int = close_disp
    i: int = 0
    while i < len(close_states):
        fn_switch(f, ccur)
        cid: int = e_const_int(m, f, close_states[i])
        cc: int = e_cmp(m, f, "eq", st_v, cid)
        nextb: int = fn_new_block(f, "g.close.disp")
        e_branch(m, f, cc, close_blocks[i], nextb)
        ccur = nextb
        i += 1
    fn_switch(f, ccur)
    e_jump(m, f, close_default)


def compile_coro_pair(m: IrMod, label: str, fidx: int, cty: str, body: list[Node],
                      pn: list[str], pt: list[str], kind: int,
                      caps: list[str], captys: list[str]) -> None:
    # stage0 compile_suspendable_function 的最小协程版：先 append resume（fidx，
    # 命名 label+"$resume"），再 append 创建包装（fidx+1，命名 label）；槽/块/vreg
    # 的分配顺序与 stage0 逐条一致。模块级协程与 async 方法共用这一份（方法只是
    # label = Cls_meth_<fidx> 且第一个形参是 self）。
    # R80 asyncgen：kind=3 → frame_kind=2/gen_kind=3、包装返回 asyncgen[Y]。
    art: str = ""
    if kind == 3:
        art = asyncgen_inner(cty)
    else:
        art = coroutine_inner(cty)
    if art == "":
        async_unsup()
    resume: IrFn = IrFn(fidx, label + "$resume", IR_NONE)
    m.funcs.append(resume)
    wrapper: IrFn = IrFn(fidx + 1, label, cty)
    m.funcs.append(wrapper)
    resume.is_coro = 1
    resume.gen_kind = kind
    resume.gen_async_result = ""
    if kind == 2:
        resume.gen_async_result = art
    # stage0 的 state id 从 1 起（0 保留给「未启动」的隐式状态）。
    resume.gen_state_next = 1
    gen_state_snap_init(resume)
    if kind == 3:
        gen_ck_init(resume)
    entry: int = fn_new_block(resume, "g.entry")
    start: int = fn_new_block(resume, "g.start")
    fn_switch(resume, start)
    resume.pnames = pn
    env: Env = Env()
    i: int = 0
    while i < len(pn):
        s: int = fn_slot_new(resume, pt[i])
        resume.slot_names[s] = pn[i]
        resume.params.append(s)
        resume.param_ty.append(pt[i])
        env.set(pn[i], pt[i])
        env_ann_add(env, pn[i])
        i += 1
    # R89：嵌套协程的闭包环境槽（与嵌套生成器同口径：env 槽由 resume 分配，
    # 指针由创建包装 gen.set 进同号帧槽；槽归帧所有，出口按注册表 dec）。
    if len(caps) > 0:
        es: int = fn_slot_new(resume, "unknown")
        resume.env_slot = es
        resume.slot_owned[es] = 1
        resume.caps = caps
        resume.cap_tys = captys
        i = 0
        while i < len(caps):
            env.set(caps[i], captys[i])
            i += 1
    hn: list[str] = []
    hoist_collect(body, hn)
    gnames: list[str] = []
    collect_global_names(body, gnames)
    if len(gnames) > 0:
        hn2: list[str] = []
        ig: int = 0
        while ig < len(hn):
            isg: int = 0
            jg: int = 0
            while jg < len(gnames):
                if gnames[jg] == hn[ig]:
                    isg = 1
                jg += 1
            if isg == 0:
                hn2.append(hn[ig])
            ig += 1
        hn = hn2
    refine_empty_locals(m, env, body, gnames)
    infer_stmts(m, env, body)
    # R89：协程体里的嵌套 def/lambda 按 stage0 的 closure_meta 口径先算子函数
    # env，为本帧被捕获的形参/局部建 cell（嵌套生成器路径同款）。
    compute_child_caps(m, env, all_names(pn, hn), body, resume)
    prealloc_param_cells(resume, pn)
    order: list[str] = um_order(all_names(pn, hn))
    i = 0
    while i < len(order):
        if idx_in_list(order[i], pn) < 0:
            alloc_local_slot(env, resume, order[i])
        i += 1
    # 帧内固定槽：mark -> exc_cur -> exc_top -> exc_tok（stage0 同序）。
    resume.gen_mark_slot = fn_slot_new(resume, IR_INT)
    resume.gen_exc_cur = fn_slot_new(resume, IR_INT)
    resume.gen_exc_top = fn_slot_new(resume, IR_INT)
    resume.gen_exc_tok = fn_slot_new(resume, IR_INT)
    # R89：被内层捕获的本帧形参/局部在第一次启动时建 cell（位置 = 生成器路径
    # 的 create_cells：固定帧槽之后、body 之前；跨挂起由帧槽注册表持有）。
    emit_cells(m, resume)
    gen_stmts(m, resume, env, body)
    spill_across_suspends(m, resume)
    if not fn_term(resume):
        gen_finish(m, resume, -1, "")
    # close 路径：有 handler 快照的挂起点先生成 g.close 块（stage0 同序），
    # 再统一 close.default。
    close_blocks: list[int] = []
    close_states: list[int] = []
    if kind == 3:
        gen_close_replay(m, resume, env, close_blocks, close_states)
    else:
        gen_close_handler_blocks(m, resume, close_blocks, close_states)
    close_default: int = fn_new_block(resume, "g.close.default")
    fn_switch(resume, close_default)
    cleanup_gen_mark(m, resume)
    release_heap_slots(m, resume)
    exc_leave_coro(m, resume)
    fn_emit(m, resume, "gen.done", "gen.done")
    # 入口分发（stage0 入口块指令在 body/close 之后发射：vreg 编号同序）。
    fn_switch(resume, entry)
    mk: int = e_call_rt(m, resume, "pa_rc_mark", IR_INT, [])
    e_store_slot(m, resume, resume.gen_mark_slot, mk)
    exc_enter_coro(m, resume)
    st_v: int = fn_def(m, resume, IR_INT, "gen.state")
    cl_v: int = fn_def(m, resume, IR_INT, "gen.closing")
    close_disp: int = fn_new_block(resume, "g.close.dispatch")
    normal_disp: int = fn_new_block(resume, "g.dispatch")
    throw_disp: int = fn_new_block(resume, "g.throw.dispatch")
    after_close: int = fn_new_block(resume, "g.not.closing")
    e_branch(m, resume, cl_v, close_disp, after_close)
    fn_switch(resume, after_close)
    exc_v: int = fn_def(m, resume, IR_INT, "gen.exc")
    e_branch(m, resume, exc_v, throw_disp, normal_disp)
    # 正常恢复分发：state == id -> （有 handler 快照先重挂）续跑块。
    cur: int = gen_dispatch_norm(m, resume, st_v, normal_disp)
    fn_switch(resume, cur)
    e_jump(m, resume, start)
    # 异常注入分发：重挂 handler 后在各挂起点重抛。
    tcur: int = gen_dispatch_throw(m, resume, st_v, throw_disp)
    fn_switch(resume, tcur)
    fn_emit(m, resume, "gen.rethrow", "gen.rethrow")
    # close 分发：有 handler 快照的挂起点走 g.close 块。
    gen_dispatch_close(m, resume, st_v, close_disp, close_states, close_blocks,
                       close_default)
    # 创建包装：槽表与 resume 完全一致（stage0 cw->params/cw->slot_ty 拷贝）。
    i = 0
    while i < len(resume.slot_ty):
        wrapper.slot_ty.append(resume.slot_ty[i])
        wrapper.slot_owned.append(0)
        wrapper.slot_names.append(resume.slot_names[i])
        wrapper.slot_ids.append(i)
        i += 1
    i = 0
    while i < len(resume.params):
        wrapper.params.append(resume.params[i])
        wrapper.param_ty.append(resume.param_ty[i])
        i += 1
    fn_new_block(wrapper, "entry")
    fn_switch(wrapper, 0)
    gidx: int = m.gen_count
    m.gen_count += 1
    gv: int = fn_def(m, wrapper, cty, "gen.new g" + str(gidx))
    i = 0
    while i < len(wrapper.params):
        s2: int = wrapper.params[i]
        t2: str = wrapper.param_ty[i]
        pv: int = e_load_slot(m, wrapper, s2, t2)
        if is_heap(t2):
            rc_inc(m, wrapper, pv)
        elif t2 == "unknown":
            rc_inc_unknown(m, wrapper, pv)
        fn_emit(m, wrapper, "gen.set", "gen.set " + vs(gv) + ", s" + str(s2) + ", " + vs(pv))
        i += 1
    if resume.env_slot >= 0:
        # 闭包环境：wrapper 从 %r10 取出（mark_env_funcs 判定的 env 槽），retain
        # 一份写进帧；resume 从同号槽读（这份引用归帧所有）。wrapper.env_slot
        # 同步登记，asm 侧经 lower_env_slots() 显式通道拿到该槽。
        wrapper.env_slot = resume.env_slot
        ev: int = e_load_slot(m, wrapper, resume.env_slot, "unknown")
        rc_inc_unknown(m, wrapper, ev)
        fn_emit(m, wrapper, "gen.set",
                "gen.set " + vs(gv) + ", s" + str(resume.env_slot) + ", " + vs(ev))
    e_return(m, wrapper, gv)
    # asm 侧通道：gen.new 的 n_slots/resume/frame_kind + gcrel 的槽释放种类。
    ks: str = ""
    i = 0
    while i < len(resume.slot_ty):
        kd: int = 0
        sty2: str = resume.slot_ty[i]
        if i == resume.gen_exc_cur:
            kd = 3
        elif i == resume.gen_exc_top:
            kd = 4
        elif is_heap(sty2):
            kd = 1
        elif sty2 == "unknown":
            kd = 2
        if kd != 0:
            if ks != "":
                ks += ","
            ks += str(i) + ":" + str(kd)
        i += 1
    # frame_kind：同步生成器 0 / 协程 1 / 异步生成器 2（gen_kind - 1）。
    m.gen_meta.append(str(len(resume.slot_ty)) + "|" + str(fidx) + "|" + str(kind - 1) + "|" + ks)


def compile_async_fn(m: IrMod, n: Node, fi: int) -> None:
    # 模块级协程：label = <名字>_<fidx>，形参/返回来自顶层函数表。
    nm: str = m.fn_names[fi - 1]
    fidx: int = m.fn_expected[fi - 1]
    cty: str = m.fn_rets[fi - 1]
    compile_coro_pair(m, nm + "_" + str(fidx), fidx, cty, grp(n, "body:"),
                      arg_pos_params(n), m.fn_params[fi - 1], 2, [], [])


def compile_asyncgen_fn(m: IrMod, n: Node, fi: int) -> None:
    # 模块级异步生成器：与协程共用 compile_coro_pair（frame_kind=2 / gen_kind=3）。
    nm: str = m.fn_names[fi - 1]
    fidx: int = m.fn_expected[fi - 1]
    cty: str = m.fn_rets[fi - 1]
    compile_coro_pair(m, nm + "_" + str(fidx), fidx, cty, grp(n, "body:"),
                      arg_pos_params(n), m.fn_params[fi - 1], 3, [], [])


def async_method_body_ok(m: IrMod, ci: Cls, j: int) -> None:
    # async 方法的最小可用子集：返回/形参标量域（self 除外），方法体语句形态与
    # 模块级协程同一白名单；任何未建模形态 fail-closed 到 "async function"。
    body: list[Node] = grp(ci.method_defs[j], "body:")
    rt: str = coroutine_inner(ci.method_rets[j])
    if rt == "":
        rt = async_infer_ret(m, ci.method_defs[j], body)
        if rt == "":
            if async_ret_missing_none(body) == 1:
                rt = IR_NONE
            else:
                async_unsup()
        rt = async_ret_fill(rt)
    if async_scalar_ty(rt) == 0 and is_heap(rt) == 0:
        async_unsup()
    i: int = 1
    while i < len(ci.method_ptys[j]):
        if (async_scalar_ty(ci.method_ptys[j][i]) == 0
                and is_heap(ci.method_ptys[j][i]) == 0
                and ci.method_ptys[j][i] != "unknown"):
            # R80：__aexit__(self, exc_type: object, ...) 的 object 形参在协程帧里
            # 按 unknown 机器字存（stage0 同一口径，值面不建模）。
            async_unsup()
        i += 1
    i = 0
    while i < len(body):
        async_check_stmt(body[i])
        i += 1


def compile_async_method(m: IrMod, ci: Cls, j: int, fi: int) -> int:
    CUR_PARAM0[0] = ci.name
    # stage0 class_lower.cpp：async 方法经 compile_function_body →
    # compile_suspendable_function（owner 非空），返回创建包装的下标；vtable 槽
    # 指向包装（普通函数），方法体状态机是 resume（fi）。
    async_method_body_ok(m, ci, j)
    label: str = ci.name + "_" + ci.methods[j] + "_" + str(fi)
    compile_coro_pair(m, label, fi, ci.method_rets[j],
                      grp(ci.method_defs[j], "body:"),
                      ci.method_pnames[j], ci.method_ptys[j], 2, [], [])
    return fi + 1


def ci_fn_slots(ci: Cls) -> int:
    # 类的自有方法占的顶层函数槽数：async 方法 = 2（resume + 创建包装），
    # 普通方法 = 1（stage0 compile_suspendable_function 先 add_func 两次）。
    n: int = 0
    i: int = 0
    while i < len(ci.methods):
        if method_is_async(ci, i) == 1:
            n += 2
        elif ci.method_gen[i] == 1:
            # R60：生成器方法同样 = resume + 创建包装。
            n += 2
        else:
            n += 1
        # R89：自定义装饰器方法额外占一个转发 trampoline 函数槽。
        if ci.method_kinds[i] == 9:
            n += 1
        i += 1
    return n


# ── R57 T-COV async：lower_mod 钩子体（提取到段尾保持 lower_mod <=1200 行）──
def gen_stmt_coro_hook(m: IrMod, f: IrFn, env: Env, n: Node) -> None:
    cpush0: int = f.rc_pushes
    gen_stmt_inner(m, f, env, n)
    if f.rc_pushes != cpush0 and not fn_term(f):
        cleanup_gen_mark(m, f)
