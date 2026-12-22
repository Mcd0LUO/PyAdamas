# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_fill.py ——新增段（循环惯用法：while append 批量填充）。
# 顺序契约：lower_call.py → lower_fill.py → lower_stmt.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由仓库种子/上一代编译器编译（见 git show selfhost-r89:selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
# ── P0：while append 填充惯用法（stage0 cpp-final:src/lower/stmt.cpp lower_append_fill_idiom）──
#
# 形态（循环体恰好两条语句，顺序任意）：
#
#     while i < N:                 # i 静态 int 循环变量（全局或局部），N 不含 i 的纯表达式
#         xs.append(v)             # xs 静态 list[T]，v 是纯且不含 i 的表达式
#         i = i + 1                # 或 i += 1 / i = 1 + i
#
# 条件 i < N + 每轮 i += 1 ⇒ 迭代次数恰为 n = N - i0，于是整个循环换成一次
# pa_list_fill（容量一次到位、批量写、len 一次发布）。stage0 发射形态：
# 条件在**当前块**求值后 branch fast/slow，fast 里 list.fill + i=N + jump end，
# slow 是原循环的通用降级（减法溢出/负步长等边界），最后 end 汇合。
#
# 安全护栏（全部先于任何 IR 发射，失败不留痕迹，退回通用 while 降级）：
#   1) 循环体恰好「一条 append + 一条 i 自增」，i 不是 cell/env/推导式槽；
#      当前不在 try/with/finally 清理栈里（cleanups 空）；
#   2) append 的值与终止边界 N 是纯表达式（常量/名字/一元/二元/比较/布尔的
#      递归组合）且不引用 i（每轮求值结果相同，可只求一次）；
#   3) i 与 N 的静态类型都是 int（trip count 算式/comparison 语义依赖）；
#   4) 元素类型 int/bool/None/定宽整数/float，或确定是堆对象且填充值不分配对象
#      （常量/名字；逐轮 append 写的是同一个对象，批量填充身份语义等价）。
# 与 stage0 的逐字节契约：块创建顺序 fast→slow→end→cond→body、vreg 分配序
# （i0、N、N-i0、0、cmp、list、值、heap 标记）、行号（条件行/append 行）。
def lower_fill_is_one(e: Node) -> bool:
    # 自增步长恰为整型常量 1（stage0 fill_inc_name 的 is_one）。
    if e.kind != "LEAF" or e.head[0:9] != "Constant(":
        return False
    inner: str = const_inner(e.head)
    if inner in ("True", "False", "None"):
        return False
    if inner.find(".") >= 0 or inner.find("e") >= 0 or inner.startswith("big "):
        return False
    return inner == "1"


def lower_fill_inc_name(s: Node) -> str:
    # 循环体里的自增语句 i = i + 1 / i = 1 + i / i += 1；不匹配返回 ""。
    if s.kind != "LABELED":
        return ""
    if s.head == "Assign":
        tgs: list[Node] = grp(s, "target:")
        if len(tgs) != 1 or not is_name_expr(tgs[0]):
            return ""
        vals: list[Node] = grp(s, "value:")
        if len(vals) != 1 or vals[0].kind != "BIN" or vals[0].head[0:6] != "BinOp(":
            return ""
        if head_args(vals[0].head) != "+" or len(vals[0].kids) != 2:
            return ""
        nm: str = head_args(tgs[0].head)
        l: Node = vals[0].kids[0]
        r: Node = vals[0].kids[1]
        if is_name_expr(l) and head_args(l.head) == nm:
            if lower_fill_is_one(r):
                return nm
        if is_name_expr(r) and head_args(r.head) == nm:
            if lower_fill_is_one(l):
                return nm
        return ""
    if s.head[0:10] == "AugAssign(":
        if s.head[10:len(s.head) - 1] != "+=":
            return ""
        tgs2: list[Node] = grp(s, "target:")
        vals2: list[Node] = grp(s, "value:")
        if len(tgs2) != 1 or len(vals2) != 1:
            return ""
        if not is_name_expr(tgs2[0]):
            return ""
        if not lower_fill_is_one(vals2[0]):
            return ""
        return head_args(tgs2[0].head)
    return ""


def lower_fill_pure(e: Node) -> int:
    # 纯表达式白名单：常量/名字/一元/二元/比较/布尔运算的递归组合（无调用、
    # 属性读、yield/await）。不在白名单的节点一律拒绝（保守）。
    if e.kind == "LEAF":
        return 1
    if e.kind != "BIN" and e.kind != "CMP":
        return 0
    h: str = e.head
    if h.startswith("UnaryOp("):
        if len(e.kids) != 1:
            return 0
        return lower_fill_pure(e.kids[0])
    if h.startswith("BinOp(") or h.startswith("BoolOp(") or h == "Compare":
        i: int = 0
        while i < len(e.kids):
            if lower_fill_pure(e.kids[i]) == 0:
                return 0
            i += 1
        return 1
    return 0


def lower_fill_refs(e: Node, nm: str) -> bool:
    # e 是否引用名字 nm；白名单之外的节点保守当作引用（调用方因此拒绝）。
    if e.kind == "LEAF":
        if e.head[0:5] == "Name(":
            return head_args(e.head) == nm
        return False
    h: str = e.head
    if h.startswith("UnaryOp(") or h.startswith("BinOp(") or h.startswith("BoolOp(") or h == "Compare":
        i: int = 0
        while i < len(e.kids):
            if lower_fill_refs(e.kids[i], nm):
                return True
            i += 1
        return False
    return True


def lower_fill_noalloc(e: Node) -> bool:
    # 堆元素的填充值必须「不分配新对象」：常量字面量（模块内永生对象）与名字
    # 加载（借用已有对象）——逐轮 append 写入同一对象，批量填充身份等价。
    return e.kind == "LEAF"


def lower_append_fill_idiom(m: IrMod, f: IrFn, env: Env, n: Node) -> bool:
    # 匹配成功返回 1 并**已发射**该 while 的全部 IR；失败返回 0 且无副作用。
    if len(f.cleanups) != 0:
        return False
    og: list[Node] = maybe_grp(n, "orelse:")
    if og:
        return False
    cond: Node = grp(n, "cond:")[0]
    if cond.kind != "CMP" or len(cond.labels) != 1 or cond.labels[0] != "<":
        return False
    if len(cond.kids) != 2:
        return False
    left: Node = cond.kids[0]
    if not is_name_expr(left):
        return False
    loop_var: str = head_args(left.head)
    bound: Node = cond.kids[1]
    body: list[Node] = grp(n, "body:")
    if len(body) != 2:
        return False
    app: Node = Node()
    app_line: int = 0
    found: bool = False
    inc_name: str = ""
    i: int = 0
    while i < len(body):
        sp: Node = body[i]
        if sp.kind == "BIN" and sp.head == "ExprStmt":
            if found:
                return False
            found = True
            app = sp.kids[0]
            app_line = sp.line
            i += 1
            continue
        if inc_name != "":
            return False
        inc_name = lower_fill_inc_name(sp)
        if inc_name == "":
            return False
        i += 1
    if not found or inc_name != loop_var:
        return False
    if app.kind != "CALL":
        return False
    fk: list[Node] = grp(app, "func:")
    if len(fk) != 1:
        return False
    fn0: Node = fk[0]
    if not is_attribute_expr(fn0):
        return False
    if fn0.head[11:len(fn0.head) - 1] != "append":
        return False
    recv: Node = fn0.kids[0]
    if not is_name_expr(recv):
        return False
    if head_args(recv.head) == loop_var:
        return False
    j: int = 0
    while j < len(app.groups):
        if app.groups[j].label[0:8] == "keyword ":
            return False
        j += 1
    args: list[Node] = maybe_grp(app, "args:")
    if len(args) != 1:
        return False
    value: Node = args[0]
    ity: str = expr_type(m, env, left)
    bty: str = expr_type(m, env, bound)
    if ity != IR_INT or bty != IR_INT:
        return False
    lt: str = expr_type(m, env, recv)
    if ty_is_list_ty(lt) != 1:
        return False
    et: str = container_elem_ty(m.imports, lt)
    if et in ("", "unknown"):
        return False
    heap: int = 0
    if is_heap(m.imports, et) == True:
        heap = 1
    elif et == IR_FLOAT:
        heap = 4
    vty: str = expr_type(m, env, value)
    if heap == 1:
        if et == IR_NONE:
            return False
        if vty == "" or vty == "unknown" or vty == IR_NONE:
            return False
        if is_heap(m.imports, vty) == False:
            return False
        if not lower_fill_noalloc(value):
            return False
    if lower_fill_pure(bound) != 1 or lower_fill_refs(bound, loop_var):
        return False
    if lower_fill_pure(value) != 1 or lower_fill_refs(value, loop_var):
        return False
    if fn_slot_find(f, loop_var) < 0 and gfind(m, loop_var) < 0:
        return False
    # ── 发射（stage0 逐字节：顺序/行号/vreg 分配全部同口径）──
    m.cur_line = n.line
    i0: int = gen_expr(m, f, env, left)
    nv: int = gen_expr(m, f, env, bound)
    sub: int = e_bin(m, f, "sub", nv, i0)
    zero: int = e_const_int(m, f, 0)
    cc: int = e_cmp(m, f, "gt", sub, zero)
    fast: int = fn_new_block(f, "fill.fast")
    slow: int = fn_new_block(f, "fill.slow")
    end: int = fn_new_block(f, "fill.end")
    e_branch(m, f, cc, fast, slow)
    fn_switch(f, fast)
    m.cur_line = app_line
    lv: int = gen_expr(m, f, env, recv)
    vv: int = gen_expr(m, f, env, value)
    vv = coerce(m, f, vv, vty, et)
    hc: int = e_const_int(m, f, heap)
    e_call_rt_void(m, f, "pa_list_fill", [lv, vv, sub, hc])
    gen_assign_to(m, f, env, left, nv, ity)
    e_jump(m, f, end)
    fn_switch(f, slow)
    scond: int = fn_new_block(f, "fill.cond")
    sbody: int = fn_new_block(f, "fill.body")
    e_jump(m, f, scond)
    fn_switch(f, scond)
    m.cur_line = n.line
    c2: int = gen_expr(m, f, env, cond)
    c2 = truth_val(m, f, env, c2, expr_type(m, env, cond))
    e_branch(m, f, c2, sbody, end)
    fn_switch(f, sbody)
    gen_stmts(m, f, env, grp(n, "body:"))
    if not fn_term(f):
        e_jump(m, f, scond)
    fn_switch(f, end)
    return True


def lower_copy_range_while_idiom(m: IrMod, f: IrFn, env: Env, n: Node) -> bool:
    # covmod：while 形态切片拷贝惯用法（stage0 cpp-final:src/lower/stmt.cpp
    # lower_copy_range_while_idiom 的 -O0 形态）：
    #     while i < N: dst.append(src[i]); i += 1
    # → i0=load i; nv=load N; cmp.lt; branch fast/end; fast 块（行号 = append 行）：
    #   dv=load dst; sv=load src; pa_list_copy_range(dv, sv, i0, nv, heap);
    #   store i, nv; jump end。匹配失败返回 0（不发射 IR），退回通用 while 降级。
    if len(f.cleanups) != 0:
        return False
    og: list[Node] = maybe_grp(n, "orelse:")
    if og:
        return False
    cond: Node = grp(n, "cond:")[0]
    if cond.kind != "CMP" or len(cond.labels) != 1 or cond.labels[0] != "<":
        return False
    if len(cond.kids) != 2:
        return False
    left: Node = cond.kids[0]
    if not is_name_expr(left):
        return False
    loop_var: str = head_args(left.head)
    bound: Node = cond.kids[1]
    body: list[Node] = grp(n, "body:")
    if len(body) != 2:
        return False
    a0: Node = body[0]
    if a0.kind != "BIN" or a0.head != "ExprStmt" or len(a0.kids) != 1:
        return False
    app: Node = a0.kids[0]
    if app.kind != "CALL":
        return False
    if lower_fill_inc_name(body[1]) != loop_var:
        return False
    fk: list[Node] = grp(app, "func:")
    if len(fk) != 1:
        return False
    fn0: Node = fk[0]
    if not is_attribute_expr(fn0):
        return False
    if fn0.head[11:len(fn0.head) - 1] != "append":
        return False
    recv: Node = fn0.kids[0]
    if not is_name_expr(recv):
        return False
    if head_args(recv.head) == loop_var:
        return False
    args: list[Node] = maybe_grp(app, "args:")
    if len(args) != 1:
        return False
    value: Node = args[0]
    if value.kind != "BIN" or value.head != "Subscript" or len(value.kids) != 2:
        return False
    sv: Node = value.kids[0]
    sx: Node = value.kids[1]
    if not is_name_expr(sv):
        return False
    if not is_name_expr(sx):
        return False
    if head_args(sx.head) != loop_var or head_args(sv.head) == loop_var:
        return False
    # 类型护栏（stage0 同口径）：i/N int，dst/src 都是 list 且元素种类相同、
    # 非 unknown/Optional/None；N 是纯表达式且不引用 i；i 是局部槽。
    if expr_type(m, env, left) != IR_INT or expr_type(m, env, bound) != IR_INT:
        return False
    lt: str = expr_type(m, env, recv)
    st: str = expr_type(m, env, sv)
    if ty_is_list_ty(lt) != 1 or ty_is_list_ty(st) != 1:
        return False
    dt: str = container_elem_ty(m.imports, lt)
    et: str = container_elem_ty(m.imports, st)
    if et == "" or dt == "" or et != dt:
        return False
    if et == "unknown" or et == IR_NONE or et.find("| None") >= 0:
        return False
    if lower_fill_pure(bound) != 1 or lower_fill_refs(bound, loop_var):
        return False
    if fn_slot_find(f, loop_var) < 0:
        return False
    heap: int = 0
    if is_heap(m.imports, et) == True:
        heap = 1
    elif et == IR_FLOAT:
        heap = 4
    # ── 发射（stage0 逐字节：块创建序 fast→end、行号 while/append）──
    m.cur_line = n.line
    i0: int = gen_expr(m, f, env, left)
    nv: int = gen_expr(m, f, env, bound)
    cc: int = e_cmp(m, f, "lt", i0, nv)
    fast: int = fn_new_block(f, "copyrange.fast")
    end: int = fn_new_block(f, "copyrange.end")
    e_branch(m, f, cc, fast, end)
    fn_switch(f, fast)
    m.cur_line = a0.line
    dv: int = gen_expr(m, f, env, recv)
    svv: int = gen_expr(m, f, env, sv)
    hv: int = e_const_int(m, f, heap)
    e_call_rt_void(m, f, "pa_list_copy_range", [dv, svv, i0, nv, hv])
    gen_assign_to(m, f, env, left, nv, IR_INT)
    e_jump(m, f, end)
    fn_switch(f, end)
    return True


def lower_copy_range_idiom(m: IrMod, f: IrFn, env: Env, n: Node, tg: Node,
                           args: list[Node]) -> bool:
    # stage0 cpp-final:src/lower/idiom.cpp lower_copy_range_idiom（for 形态切片拷贝惯用法）：
    #     for k in range(lo, hi): dst.append(src[k])
    # → 一次 pa_list_copy_range + 循环变量终值菱形（kfinal 块写 k=hi-1）。
    # 匹配失败返回 0（不发射任何 IR），调用点退回通用 for-range 降级。
    # 与 stage0 的逐字节契约：块创建顺序 kfinal→end、vreg 分配序（lo、hi、
    # dst、src、heap、cmp、1、sub）、行号（lo/hi 取 range 行，其余取 body 行）。
    og: list[Node] = maybe_grp(n, "orelse:")
    if og:
        return False
    body: list[Node] = grp(n, "body:")
    if len(body) != 1:
        return False
    if not is_name_expr(tg):
        return False
    kid: str = head_args(tg.head)
    if len(args) < 1 or len(args) > 3:
        return False
    if len(args) == 3:
        # 步长必须是整型/布尔常量 1（stage0 as_const 口径）。
        if is_const_int_node(args[2]) == 0:
            return False
        if const_int_node(args[2]) != 1:
            return False
    stmt0: Node = body[0]
    if stmt0.kind != "BIN" or stmt0.head != "ExprStmt" or len(stmt0.kids) != 1:
        return False
    call: Node = stmt0.kids[0]
    if call.kind != "CALL":
        return False
    cargs: list[Node] = maybe_grp(call, "args:")
    if len(cargs) != 1:
        return False
    if len(call.groups) > 2:
        return False
    fk: list[Node] = grp(call, "func:")
    if len(fk) != 1:
        return False
    fn0: Node = fk[0]
    if not is_attribute_expr(fn0):
        return False
    if fn0.head[11:len(fn0.head) - 1] != "append":
        return False
    recv: Node = fn0.kids[0]
    if not is_name_expr(recv):
        return False
    dst_nm: str = head_args(recv.head)
    sub: Node = cargs[0]
    if sub.kind != "BIN" or sub.head != "Subscript" or len(sub.kids) != 2:
        return False
    sv: Node = sub.kids[0]
    sx: Node = sub.kids[1]
    if not is_name_expr(sv):
        return False
    if not is_name_expr(sx):
        return False
    src_nm: str = head_args(sv.head)
    if head_args(sx.head) != kid:
        return False
    if dst_nm == kid or src_nm == kid:
        return False
    # 静态类型：两侧都是 list（append 内置、下标是列表读）。
    dt: str = expr_type(m, env, recv)
    st: str = expr_type(m, env, sv)
    if ty_is_list_ty(dt) != 1 or ty_is_list_ty(st) != 1:
        return False
    # 语义护栏（stage0 同口径）：不在清理栈里、k 是普通局部槽。
    if len(f.cleanups) != 0:
        return False
    if gfind(m, kid) >= 0:
        return False
    if fn_slot_find(f, kid) < 0:
        return False
    if closure_index(kid, f.cells) >= 0:
        return False
    if closure_index(kid, f.captures) >= 0:
        return False
    if comp_slot_find(m, kid) >= 0:
        return False
    # ── 发射（stage0 逐字节：vreg 序 lo→hi→dv→sv→heap→cmp→1→sub）──
    lo: int = 0
    if len(args) >= 2:
        lo = gen_expr(m, f, env, args[0])
    else:
        lo = e_const_int(m, f, 0)
    hi_node: Node = args[0]
    if len(args) > 1:
        hi_node = args[1]
    hi: int = gen_expr(m, f, env, hi_node)
    dv: int = gen_expr(m, f, env, recv)
    svv: int = gen_expr(m, f, env, sv)
    # heap 参数 = 源元素静态种类（append 降级点的 heap_arg 同口径）：
    # 0 非堆 / 1 堆 / 2 unknown / 4 float。
    et: str = container_elem_ty(m.imports, st)
    heap: int = 0
    if et in ("", "unknown"):
        heap = 2
    elif et == IR_FLOAT:
        heap = 4
    elif is_heap(m.imports, et) == True:
        heap = 1
    hv: int = e_const_int(m, f, heap)
    e_call_rt_void(m, f, "pa_list_copy_range", [dv, svv, lo, hi, hv])
    setblk: int = fn_new_block(f, "copyrange.kfinal")
    endblk: int = fn_new_block(f, "copyrange.end")
    cc: int = e_cmp(m, f, "lt", lo, hi)
    e_branch(m, f, cc, setblk, endblk)
    fn_switch(f, setblk)
    c1: int = e_const_int(m, f, 1)
    sb: int = e_bin(m, f, "sub", hi, c1)
    gen_assign_to(m, f, env, tg, sb, IR_INT)
    e_jump(m, f, endblk)
    fn_switch(f, endblk)
    return True
