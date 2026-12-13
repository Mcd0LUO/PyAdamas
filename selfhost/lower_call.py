# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_call.py —— selfhost/lower_expr.py 第 3/3 段（原行 1835-2766，按原行序纯文本切片，无逻辑改动）。
# 顺序契约：lower_expr.py → lower_op.py → lower_call.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
def gen_cls_method_call(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node,
                        ci: Cls, attr: str) -> int:
    mi: int = cls_lk_find(ci, attr)
    if mi < 0:
        unsup("class " + ci.name + " has no method " + attr)
    own_c: int = ci.lk_owner[mi]
    own_j: int = ci.lk_own[mi]
    if meth_simple(CLASSES[own_c].method_meta[own_j]) == 0:
        return meth_call_abi(m, f, env, n, fn0, ci, mi)
    if call_has_keywords(n) == 1:
        unsup("class method keyword argument")
    want: list[str] = ci.lk_ptys[mi]
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != len(want) - 1:
        unsup("method argument count mismatch: " + ci.name + "." + attr)
    recv: int = gen_expr(m, f, env, fn0.kids[0])
    argv: list[int] = [recv]
    i: int = 0
    while i < len(args):
        # R39：空 list 字面量实参按形参类型定型（stage0 typed_literal 口径，
        # 与 append 的实参期望类型同款）。
        expw: str = m.expect
        m.expect = want[i + 1]
        aty: str = ""
        av: int = -1
        if want[i + 1] == "big":
            aty = "big"
            av = gen_big_value(m, f, env, args[i])
        else:
            aty = expr_type(m, env, args[i])
            av = gen_expr(m, f, env, args[i])
        m.expect = expw
        # R74 模块链：实参转换按 stage0 bind_args 口径 —— 容器元素域不同先
        # promote_container（list[int] → list[float] / list[T] → list[unknown]
        # 洞），标量交给 coerce；只有「既非数值、也非洞、也非可 promote」的
        # 组合才是真不匹配（保持 fail-closed）。
        wv0: str = want[i + 1]
        if bad_elem_container(aty, wv0) == 1:
            pcm: int = promote_container(m, f, av, aty, wv0)
            if pcm < 0:
                unsup("method argument type mismatch: " + attr +
                      " want=" + wv0 + " got=" + aty)
            av = pcm
        elif aty != wv0:
            hole: int = 0
            if aty == "unknown" or wv0 == "unknown" or aty == "" or wv0 == "":
                hole = 1
            elif (is_num_ty(aty) == 1 and is_num_ty(wv0) == 1) or (aty == IR_BOOL and wv0 == IR_INT):
                hole = 1
            elif ty_is_list_ty(aty) == 1 and ty_is_list_ty(wv0) == 1:
                hole = 1
            elif ty_is_dict_ty(aty) == 1 and ty_is_dict_ty(wv0) == 1:
                hole = 1
            elif ty_is_set_ty(aty) == 1 and ty_is_set_ty(wv0) == 1:
                hole = 1
            elif ty_is_tuple_ty(aty) == 1 and ty_is_tuple_ty(wv0) == 1:
                hole = 1
            if hole == 0:
                unsup("method argument type mismatch: " + attr +
                      " want=" + wv0 + " got=" + aty)
        av = coerce(m, f, av, aty, wv0)
        argv.append(av)
        i += 1
    rty: str = ci.lk_rets[mi]
    slot: int = ci.lk_slots[mi]
    fidx: int = -1
    # stage0 method.cpp：接收者静态类「本模块没有子类」（sealed）时，vtable 槽在
    # 编译期已解析成具体实现 → call.direct；否则 vcall（槽可能被子类覆盖）。
    if cls_sealed(ci) == 1 and slot >= 0 and slot < len(ci.vtable):
        fidx = ci.vtable[slot]
    res: int = -1
    if fidx >= 0:
        res = e_call_direct(m, f, fidx, rty, argv)
    else:
        res = e_vcall(m, f, slot, rty, argv)
    if is_heap(rty):
        rc_temp_push(m, f, res)
    return res
def gen_sys_exit(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # stage0 import_native.cpp：sys.exit(int|str|None|无参) → pa_sys_exit[_str]。
    ig: int = 0
    while ig < len(n.groups):
        lab: str = n.groups[ig].label
        if lab[0:8] == "keyword " and lab != "args:":
            unsup("sys.exit keyword argument")
        ig += 1
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) > 1:
        unsup("sys.exit argument count")
    if len(args) == 0:
        e_call_rt_void(m, f, "pa_sys_exit", [e_const_int(m, f, 0)])
        return e_const_none(m, f)
    at: str = expr_type(m, env, args[0])
    if at == IR_STR:
        # R38：stage0 coerce(expr, str, str) 是空操作 → 直接 pa_sys_exit_str。
        avs: int = gen_expr(m, f, env, args[0])
        e_call_rt_void(m, f, "pa_sys_exit_str", [avs])
        return e_const_none(m, f)
    if at == IR_NONE:
        # stage0：None 字面量无副作用，但仍按实参顺序求值，再 exit(0)。
        gen_expr(m, f, env, args[0])
        e_call_rt_void(m, f, "pa_sys_exit", [e_const_int(m, f, 0)])
        return e_const_none(m, f)
    if at != IR_INT and at != IR_BOOL:
        unsup("sys.exit(" + at + ")")
    av: int = gen_expr(m, f, env, args[0])
    av = coerce(m, f, av, at, IR_INT)
    e_call_rt_void(m, f, "pa_sys_exit", [av])
    return e_const_none(m, f)

def gen_time_perf_counter(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # stage0 import_native.cpp：time.perf_counter() 是无参 double 返回的 native
    # 调用（R41 L5 缺口）→ call.rt pa_time_perf_counter()（float，%xmm0 返回）。
    ig: int = 0
    while ig < len(n.groups):
        lab: str = n.groups[ig].label
        if lab[0:8] == "keyword " and lab != "args:":
            unsup("time.perf_counter keyword argument")
        ig += 1
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) > 0:
        unsup("time.perf_counter argument count")
    return e_call_rt(m, f, "pa_time_perf_counter", IR_FLOAT, [])
def gen_file_write(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node) -> int:
    # stage0 method_misc.cpp：file.write(str|unknown) → recv → 实参 → pa_file_write。
    ig: int = 0
    while ig < len(n.groups):
        lab: str = n.groups[ig].label
        if lab[0:8] == "keyword " and lab != "args:":
            unsup("file.write keyword argument")
        ig += 1
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 1:
        unsup("file.write argument count")
    at: str = expr_type(m, env, args[0])
    if at != IR_STR and at != "unknown":
        unsup("file.write(" + at + ")")
    recv: int = gen_expr(m, f, env, fn0.kids[0])
    av: int = gen_expr(m, f, env, args[0])
    return e_call_rt(m, f, "pa_file_write", IR_INT, [recv, av])

def gen_file_read(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node, attr: str) -> int:
    # stage0 method_misc.cpp::lower_method_file：read/readline/readlines(size)，
    # size 缺省 -1；返回值进临时栈（push_temp，非 fresh）。
    if call_has_keywords(n) == 1:
        unsup("file method keyword argument")
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) > 1:
        unsup("file." + attr + " argument count")
    recv: int = gen_expr(m, f, env, fn0.kids[0])
    nv: int = 0
    if len(args) == 0:
        nv = e_const_int(m, f, -1)
    else:
        at: str = expr_type(m, env, args[0])
        av: int = gen_expr(m, f, env, args[0])
        nv = coerce(m, f, av, at, IR_INT)
    # R62 T-COV B05：readlines(hint) → pa_file_readlines（list[str]）。
    if attr == "readlines":
        rvl: int = e_call_rt(m, f, "pa_file_readlines", "list[str]", [recv, nv])
        rc_temp_push_borrowed(m, f, rvl)
        return rvl
    fn: str = "pa_file_read"
    if attr == "readline":
        fn = "pa_file_readline"
    rv: int = e_call_rt(m, f, fn, IR_STR, [recv, nv])
    rc_temp_push_borrowed(m, f, rv)
    return rv

def gen_file_close(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node, attr: str) -> int:
    # stage0：close/flush 无实参，接收者先求值；call.rt 返回 void，
    # 表达式语句再补一个 const.none（与 f.close() 的 IR 一致）。
    if call_has_keywords(n) == 1:
        unsup("file method keyword argument")
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 0:
        unsup("file." + attr + " argument count")
    recv: int = gen_expr(m, f, env, fn0.kids[0])
    fn: str = "pa_file_close"
    if attr == "flush":
        fn = "pa_file_flush"
    e_call_rt_void(m, f, fn, [recv])
    return e_const_none(m, f)


OPEN_PARAMS: list[str] = ["file", "mode", "buffering", "encoding", "errors",
                          "newline", "closefd", "opener"]

def open_param_index(nm: str) -> int:
    i: int = 0
    while i < len(OPEN_PARAMS):
        if OPEN_PARAMS[i] == nm:
            return i
        i += 1
    return -1

def open_newline_const(n: Node) -> int:
    # stage0 builtin_misc.cpp：newline 必须是字面量（None/空串/LF/CR/CRLF）→ 0..4。
    if n.kind != "LEAF" or n.head[0:9] != "Constant(":
        unsup("open newline must be a literal")
    inner: str = const_inner(n.head)
    if inner == "None":
        return 0
    if len(inner) < 2:
        unsup("open newline value")
    q: str = inner[0]
    if q != chr(34) and q != chr(39):
        unsup("open newline value")
    s: str = decode_str_inner(inner[1:len(inner) - 1])
    if len(s) == 0:
        return 1
    if s == chr(10):
        return 2
    if s == chr(13):
        return 3
    if s == chr(13) + chr(10):
        return 4
    unsup("open newline value")
    return 0

def gen_open(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # stage0 builtin_misc.cpp::lower_builtin_misc(open)：位置实参按序求值，关键字按
    # 出现顺序求值（含被丢弃的 newline 值）；def(t_file)+push_temp；encoding/errors
    # 任一给出时再发 pa_file_config(f, enc|0, err|0)。
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) > 8:
        unsup("open argument count")
    bound: list[int] = []
    bty: list[str] = []
    bnode: list[Node] = []
    i: int = 0
    while i < 8:
        bound.append(-1)
        bty.append("")
        bnode.append(Node())
        i += 1
    i = 0
    while i < len(args):
        if args[i].kind == "BIN" and args[i].head == "Starred":
            unsup("open starred argument")
        bound[i] = gen_expr(m, f, env, args[i])
        bty[i] = expr_type(m, env, args[i])
        bnode[i] = args[i]
        i += 1
    ig: int = 0
    while ig < len(n.groups):
        lab: str = n.groups[ig].label
        if lab[0:8] == "keyword ":
            if lab == "keyword **:":
                unsup("open **kwargs")
            kname: str = lab[8:len(lab) - 1]
            kidx: int = open_param_index(kname)
            if kidx < 0:
                unsup("open unexpected keyword " + kname)
            if bound[kidx] >= 0:
                unsup("open multiple values for " + kname)
            kv: list[Node] = n.groups[ig].kids
            if len(kv) != 1:
                unsup("open keyword shape")
            bound[kidx] = gen_expr(m, f, env, kv[0])
            bty[kidx] = expr_type(m, env, kv[0])
            bnode[kidx] = kv[0]
        ig += 1
    if bound[0] < 0:
        unsup("open missing file argument")
    if bound[7] >= 0:
        unsup("open opener argument")
    # R61 T-COV B04：path-like 协议 —— open(Path) → pa_path_str；unknown → 运行期探针。
    if bty[0] == "pathlib.Path":
        pv0: int = e_call_rt(m, f, "pa_path_str", IR_STR, [bound[0]])
        rc_temp_push(m, f, pv0)
        bound[0] = pv0
    elif bty[0] == "unknown":
        # R62 T-COV B05：unknown 域路径 → pa_any_path_str 运行期 str/Path 探针。
        pv0u: int = e_call_rt(m, f, "pa_any_path_str", IR_STR, [bound[0]])
        rc_temp_push(m, f, pv0u)
        bound[0] = pv0u
    elif bty[0] != IR_STR and bty[0] != IR_INT:
        unsup("open path type " + bty[0])
    mode: int = 0
    if bound[1] < 0:
        mode = e_const_int(m, f, 0)
    else:
        if bty[1] != IR_STR:
            unsup("open mode type " + bty[1])
        mode = bound[1]
    buffering: int = 0
    if bound[2] < 0:
        buffering = e_const_int(m, f, -1)
    else:
        buffering = coerce(m, f, bound[2], bty[2], IR_INT)
    nl: int = 0
    if bound[5] >= 0:
        nl = open_newline_const(bnode[5])
    closefd: int = 0
    if bound[6] < 0:
        closefd = e_const_int(m, f, 1)
    else:
        closefd = coerce(m, f, bound[6], bty[6], IR_INT)
    pathv: int = bound[0]
    fdv: int = 0
    if bty[0] == IR_INT:
        # R62 T-COV B05：open(fd) —— path 常量 0 在 closefd 之后发射，fd 作第 2 实参。
        fdv = bound[0]
        pathv = e_const_int(m, f, 0)
    else:
        fdv = e_const_int(m, f, -1)
    nlv: int = e_const_int(m, f, nl)
    v: int = e_call_rt(m, f, "pa_file_open", IR_FILE,
                       [pathv, fdv, mode, buffering, nlv, closefd])
    rc_temp_push_borrowed(m, f, v)
    if bound[3] >= 0 or bound[4] >= 0:
        encv: int = 0
        if bound[3] < 0:
            encv = e_const_int(m, f, 0)
        else:
            if bty[3] != IR_STR and bty[3] != IR_NONE:
                unsup("open encoding type " + bty[3])
            encv = bound[3]
        errv: int = 0
        if bound[4] < 0:
            errv = e_const_int(m, f, 0)
        else:
            if bty[4] != IR_STR and bty[4] != IR_NONE:
                unsup("open errors type " + bty[4])
            errv = bound[4]
        e_call_rt_void(m, f, "pa_file_config", [v, encv, errv])
    return v

def name_val_ty(m: IrMod, env: Env, nm: str) -> str:
    # 名字的静态类型文本：先局部槽表、再模块全局表；都没登记返回 ""。
    vi: int = env.find(nm)
    if vi >= 0:
        return env.tys[vi]
    gi: int = gfind(m, nm)
    if gi >= 0:
        return m.globals_t[gi]
    return ""

def gen_dyn_unknown_call(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node) -> int:
    # R59 T-COV cov-unk：被调者静态类型 unknown（回调/装饰器形参/从容器取出的
    # 函数值）→ stage0 lower_call 的通用路径：先求值被调者，实参按位置求值，
    # float 实参按 unknown 域装箱（coerce(float, unknown) = pa_any_from_f64），
    # IR 形态 = call %callee(args)，结果类型 unknown（def_heap 的 user_call
    # 分支 → RcTempUnknown 接管返回值）。
    if call_has_keywords(n) == 1:
        unsup("dynamic call keyword argument")
    args: list[Node] = maybe_grp(n, "args:")
    callee: int = gen_expr(m, f, env, fn0)
    argvs: list[int] = []
    i: int = 0
    while i < len(args):
        if args[i].kind == "BIN" and args[i].head == "Starred":
            unsup("dynamic call *args")
        aty: str = expr_type(m, env, args[i])
        av: int = gen_expr(m, f, env, args[i])
        if aty == IR_FLOAT:
            av = e_call_rt(m, f, "pa_any_from_f64", "unknown", [av])
            rc_temp_push_unknown(m, f, av)
        argvs.append(av)
        i += 1
    res: int = e_call_ind(m, f, callee, "unknown", argvs)
    rc_temp_push_unknown(m, f, res)
    return res

def gen_call(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    fk: list[Node] = grp(n, "func:")
    if len(fk) != 1:
        unsup("call func shape")
    fn0: Node = fk[0]
    # R58 B13：类实例调用（r() / a[0]()）→ __call__ vcall（类名本身仍走构造）。
    bty_ic: str = instance_call_type(m, env, f, fn0)
    if bty_ic != "":
        return gen_instance_call_lower(m, f, env, n, fn0, CLASSES[cls_find(bty_ic)])
    if fn0.kind == "BIN" and fn0.head[0:11] == "Attribute(.":
        # R60 T-COV B04：itertools.chain.from_iterable（语法形态特判）。
        if it_is_fromiter(fn0) == 1:
            return it_fromiter_gen(m, f, env, n)
        # R74 模块链：super().<m>(...) → 基类实现直接调用（stdlib/configparser）。
        if is_super_receiver(fn0.kids[0]) == 1:
            return gen_super_method_call(m, f, env, n, fn0)
        ncg: int = natcls_callee_gen(m, f, env, n, fn0)
        if ncg >= 0:
            return ncg

        # R58 B13：类型名上的未绑定方法（int.from_bytes/float.fromhex/...）。
        tv0: str = type_attr_target(fn0)
        if tv0 != "":
            return gen_type_attr_call(m, f, env, n, tv0, fn0.head[11:len(fn0.head) - 1])
        # R45 网关：native 模块成员调用（math.sqrt/os.path.exists/net.bind/...）。
        mv: int = mod_resolve_attr(fn0)
        if mv == 1:
            return mod_call(m, f, env, n, MOD_RES_M[0], MOD_RES_N[0])
        if mv == 2:
            unsup("import " + MOD_RES_M[0] + " member " + MOD_RES_N[0] +
                  " (模块成员表未建模)")
        # R46：纯 Python stdlib 源模块成员调用（模块编译管线：extern 全局
        # 函数值 + 间接 call，默认实参在调用点补 const）。
        pv: int = pymod_attr_resolve(fn0)
        if pv == 1:
            return pymod_call(m, f, env, n, PY_RES_M[0], PY_RES_N[0], -1)
        if pv == 2:
            unsup("import " + PY_RES_M[0] + " member " + PY_RES_N[0] +
                  " 不可调用 (常量)")
        if pv == 3:
            unsup("import " + PY_RES_M[0] + " member " + PY_RES_N[0] +
                  " (模块成员表未建模)")
        if pv == 4:
            # R48：模块类构造（extern ctor 全局 + 间接 call + def_heap 口径）。
            return pymodcls_construct(m, f, env, n, PY_RES_M[0], PY_RES_N[0])
        if pv == 5:
            # R60 T-COV B04：itertools 原生成员（rt 直调，lower_itertools）。
            return it_gen(m, f, env, n, PY_RES_N[0])
        attr: str = fn0.head[11:len(fn0.head) - 1]
        if is_sys_mod(fn0.kids[0]) == 1:
            if attr == "exit":
                return gen_sys_exit(m, f, env, n)
            unsup("sys." + attr + "()")
        if is_time_mod(fn0.kids[0]) == 1:
            if attr == "perf_counter":
                return gen_time_perf_counter(m, f, env, n)
            unsup("time." + attr + "()")
        # R63 B02：Optional[T] 接收者的方法分派按内层 T（值面窄化口径）。
        bty4: str = ty_opt_strip(expr_type(m, env, fn0.kids[0]))
        # R71 B06：类对象值接收者（type[C]）按类接收者分派（stage0
        # expr_assign.cpp 的 ClassObj 分支：ot = ot->sub[0] 后走类方法路径）。
        if bty4[0:5] == "type[" and len(bty4) > 6 and bty4[len(bty4) - 1] == "]":
            bty4 = bty4[5:len(bty4) - 1]
        # R59 B07：Task/Future 的最小方法集（done/cancel/cancelled；stage0
        # lower_method_task/future 的 call_runtime 形态）。其余属性保持 fail-closed。
        attr_cf: str = fn0.head[11:len(fn0.head) - 1]
        if (attr_cf == "done" or attr_cf == "cancel" or attr_cf == "cancelled"):
            if ty_is_task_ty(bty4) == 1:
                return gen_task_future_method(m, f, env, n, fn0, 1)
            if ty_is_future_ty(bty4) == 1:
                return gen_task_future_method(m, f, env, n, fn0, 0)
        if bty4 == IR_FILE:
            if attr == "write":
                return gen_file_write(m, f, env, n, fn0)
            if attr == "read" or attr == "readline" or attr == "readlines":
                return gen_file_read(m, f, env, n, fn0, attr)
            if attr == "close" or attr == "flush":
                return gen_file_close(m, f, env, n, fn0, attr)
            unsup("file method ." + attr)
        if bty4 == "bytes" and attr == "decode":
            # stage0：recv 先求值，encoding/errors 实参照常求值后丢弃，
            # pa_bytes_decode 只吃接收者。
            recv0: int = gen_expr(m, f, env, fn0.kids[0])
            bargs: list[Node] = maybe_grp(n, "args:")
            ib: int = 0
            while ib < len(bargs):
                gen_expr(m, f, env, bargs[ib])
                ib += 1
            rvb: int = e_call_rt(m, f, "pa_bytes_decode", IR_STR, [recv0])
            rc_temp_push_borrowed(m, f, rvb)
            return rvb
        if bty4 == "bytes":
            # R61 T-COV B14：bytes 方法面（实现见 lower_call2.gen_bytes_method_call）。
            return gen_bytes_method_call(m, f, env, n, fn0, attr)
        if bty4 == IR_STR and attr == "encode":
            # stage0：recv 先求值，encoding 实参求值后丢弃，pa_str_encode(recv)。
            recv1: int = gen_expr(m, f, env, fn0.kids[0])
            eargs: list[Node] = maybe_grp(n, "args:")
            ie: int = 0
            while ie < len(eargs):
                gen_expr(m, f, env, eargs[ie])
                ie += 1
            rve: int = e_call_rt(m, f, "pa_str_encode", "bytes", [recv1])
            rc_temp_push_borrowed(m, f, rve)
            return rve
        ci4: int = cls_find(bty4)
        if ci4 >= 0:
            return gen_cls_method_call(m, f, env, n, fn0, CLASSES[ci4], attr)
        if dict_key_ty(bty4) != "" and attr == "get":
            return gen_dict_get(m, f, env, n, fn0, bty4)
        pci4: int = pymodcls_by_ty(bty4)
        if pci4 >= 0:
            # R48：模块类实例方法（vcall 槽来自模块方法表）。
            return pymodcls_method_call(m, f, env, n, fn0, pci4, attr)
        # R57 T-COV B04：原生模块类实例方法（rt 直调 + 数据表签名）。
        if natcls_by_ty(natcls_strip_opt(bty4)) >= 0:
            return natcls_meth_gen(m, f, env, n, fn0, bty4, attr)
        if attr == "append":
            bty2: str = expr_type(m, env, fn0.kids[0])
            et2: str = container_elem_ty_unk(bty2)
            if et2 == "":
                unsup("append on " + bty2)
            lk2: int = seq_list_kind(bty2)
            if lk2 < 0:
                unsup("append on " + bty2)
            base2: int = gen_expr(m, f, env, fn0.kids[0])
            args3: list[Node] = maybe_grp(n, "args:")
            if len(args3) != 1:
                unsup("append argument count")
            # 空容器实参按目标元素类型定型（ds.append({})：期望类型来自
            # list[dict[...]] 的元素域，stage0 从调用点参数类型拿到）。
            exp2: str = m.expect
            m.expect = et2
            av2: int = gen_expr(m, f, env, args3[0])
            at2: str = expr_type(m, env, args3[0])
            m.expect = exp2
            at2e: str = at2
            if et2 == "unknown" and at2 == IR_FLOAT:
                # stage0 coerce(float, unknown)：CPYFLOAT 装箱（临时栈 unknown 口径）。
                av2 = e_call_rt(m, f, "pa_any_from_f64", "unknown", [av2])
                rc_temp_push_unknown(m, f, av2)
                fresh_add(f, av2)
                at2e = "unknown"
            else:
                av2 = coerce(m, f, av2, at2, et2)
                # 写入种类按 stage0 coerce 后的 vreg 类型：int→float 变 float，
                # 其余（含 int/heap→unknown）保持源类型（unknown 只对 float 装箱）。
                at2e = at2
                if at2 == IR_INT and et2 == IR_FLOAT:
                    at2e = IR_FLOAT
            owned2: int = take_owned_fresh(m, f, av2, et2, at2e)
            store_list_elem_pa(m, f, base2, bty2, av2, at2e, owned2)
            e_call_rt_void(m, f, "pa_list_append",
                           [base2, av2, e_const_int(m, f, heap_arg_of(et2))])
            return e_const_none(m, f)
        return gen_method_call(m, f, env, n, fn0, attr)
    if fn0.kind != "LEAF" or fn0.head[0:5] != "Name(":
        # R60 cov-class：类泛型下标构造 `C[int](...)`（类型参数擦除后仍构造）。
        if fn0.kind == "BIN" and fn0.head == "Subscript" and len(fn0.kids) == 2:
            if fn0.kids[0].kind == "LEAF" and fn0.kids[0].head[0:5] == "Name(":
                gcn: str = head_args(fn0.kids[0].head)
                if cls_find(gcn) >= 0:
                    return gen_construct(m, f, env, CLASSES[cls_find(gcn)], n)
        unsup("indirect call")
    cnm: str = head_args(fn0.head)
    # R49：模块类实例调用 r(...)（__call__）：vcall 槽 + 返回类型（推断后）口径。
    if fn_slot_find(f, cnm) >= 0 or gfind(m, cnm) >= 0:
        bty_call: str = expr_type(m, env, fn0)
        pci_call: int = pymodcls_by_ty(bty_call)
        if pci_call >= 0:
            # R52 cover1：from <模块> import <类> 的绑定名调用是**构造**（类别名），
            # 不是实例调用；此前把 `from io import BytesIO` 后的 BytesIO() 当成
            # 实例 __call__ 拒绝。局部槽同名（遮蔽）仍按实例调用。
            is_cls_bind: int = 0
            if fn_slot_find(f, cnm) < 0:
                frx: int = pymod_from_row(cnm)
                if frx >= 0 and PY_FROM_KIND[frx] == 3:
                    is_cls_bind = 1
            if is_cls_bind == 0:
                return pymodcls_instance_call(m, f, env, n, fn0, pci_call)
    # R60 T-COV B04：from itertools import <原生成员> 之后的名字调用。
    if it_imp_find(cnm) >= 0:
        return it_gen(m, f, env, n, it_imp_member(cnm))
    ngi: int = natcls_imp_gen(m, f, env, n, cnm)
    if ngi >= 0:
        return ngi
    # R45 网关：from <native> import <fn> 之后的名字调用。
    if mod_resolve_call_name(cnm) == 1:
        return mod_call(m, f, env, n, MOD_RES_M[0], MOD_RES_N[0])
    # R49：issubclass 常量折叠（模块类继承链）。
    if cnm == "issubclass":
        return gen_issubclass(m, f, env, n)
    # R49：from <纯 Python 模块> import <fn|cls> 之后的名字调用。
    fr: int = pymod_from_row(cnm)
    if fr >= 0:
        fkf: int = PY_FROM_KIND[fr]
        if fkf == 1:
            return pymod_call_bound(m, f, env, n, fr)
        if fkf == 3:
            return pymodcls_construct(m, f, env, n, PY_FROM_MOD[fr], PY_FROM_MEM[fr])
        unsup("from-import " + cnm + " 不可调用 (常量)")
    if cls_find(cnm) >= 0:
        return gen_construct(m, f, env, CLASSES[cls_find(cnm)], n)
    # R71 B06：类对象值当构造器（静态类型 type[C]）——仍是原类直接构造
    # （stage0 lower/call.cpp 的 ClassObj 分支：静态类型已知，直接 obj.new）。
    if fn0.kind == "LEAF" and fn0.head[0:5] == "Name(":
        bty_cv0: str = ""
        gvi: int = gfind(m, cnm)
        if gvi >= 0:
            bty_cv0 = m.globals_t[gvi]
        svi: int = fn_slot_find(f, cnm)
        if svi >= 0:
            bty_cv0 = f.slot_ty[svi]
        if bty_cv0[0:5] == "type[" and len(bty_cv0) > 6 and bty_cv0[len(bty_cv0) - 1] == "]":
            cnv0: str = bty_cv0[5:len(bty_cv0) - 1]
            if cls_find(cnv0) >= 0:
                return gen_construct(m, f, env, CLASSES[cls_find(cnv0)], n)
    # R38 G8：open(...) 返回 file 对象（stage0 builtin open 的 IR 形态）。
    if cnm == "open":
        return gen_open(m, f, env, n)
    if cnm == "print":
        return gen_print(m, f, env, n)
    if cnm == "range":
        return gen_range_call(m, f, env, n)
    if cnm == "type":
        # R57 R-COV：type(e)（stage0 builtin_reflect.cpp 异常分支）：pa_exc_value_type_name + mov。
        argst: list[Node] = maybe_grp(n, "args:")
        if len(argst) != 1:
            unsup("type argument count")
        tty: str = expr_type(m, env, argst[0])
        if is_exc_value_ty(tty) == 1:
            evt: int = gen_expr(m, f, env, argst[0])
            stv: int = e_call_rt(m, f, "pa_exc_value_type_name", IR_STR, [evt])
            rc_temp_push(m, f, stv)
            return e_mov(m, f, stv, "type")
        # R73 B13：非异常值 → const.str(类型名) + mov（类/未建模域 fail-closed）。
        tnv: str = ty_tag_name(tty)
        if tnv == "":
            unsup("type() on " + tty)
        gen_expr(m, f, env, argst[0])
        return gen_type_value(m, f, tnv)
    if cnm == "len_bytes":
        # R39：len_bytes(str/bytes) → pa_len_bytes（UTF-8 字节数，O(1)）。
        args4b: list[Node] = maybe_grp(n, "args:")
        if len(args4b) != 1:
            unsup("len_bytes argument count")
        lty4: str = expr_type(m, env, args4b[0])
        if lty4 != IR_STR and lty4 != "bytes":
            unsup("len_bytes on " + lty4)
        lv4: int = gen_expr(m, f, env, args4b[0])
        return e_call_rt(m, f, "pa_len_bytes", IR_INT, [lv4])
    if cnm == "len":
        args4: list[Node] = maybe_grp(n, "args:")
        if len(args4) != 1:
            unsup("len argument count")
        lty: str = ty_opt_strip(expr_type(m, env, args4[0]))  # R63 B02
        if ty_is_cls(lty) == 1 or pymodcls_is_ty(lty) == 1:
            # R50：len(类实例) → dunder __len__ 的 vcall（stage0 builtin len 的
            # 类分支；返回类型必须是数值域，堆返回未建模 → fail-closed）。
            if iter_m_total(lty, "__len__", 0) == 0:
                unsup("len on " + lty)
            rty4: str = iter_m_ret(lty, "__len__")
            if is_heap(rty4) == 1:
                unsup("__len__ return type " + rty4)
            rv4: int = gen_expr(m, f, env, args4[0])
            return e_vcall(m, f, iter_m_slot(lty, "__len__"), rty4, [rv4])
        # R52 cover1：list[unknown]（AnyIterList / 生成器物化）也有 len。
        # R60 T-COV B04：range/deque 的 len 走 rt 直调（pa_range_len/pa_deque_len）。
        if ty_is_range_ty(lty) == 1 or lty == "collections.deque":
            return seq_len_gen(m, f, env, args4[0], lty)
        # R59 T-COV cov-unk：unknown 上的 len 不许按 list 布局硬解引用
        # （stage0 builtin_seq.cpp 的 AnyLen 分支：运行期探堆标记 + kind 分派，
        # 非容器抛 TypeError）。
        if lty == "unknown":
            lvu0: int = gen_expr(m, f, env, args4[0])
            return e_call_rt(m, f, "pa_any_len", IR_INT, [lvu0])
        if (lty != IR_STR and ty_is_list_ty(lty) == 0 and lty[0:5] != "dict[" and
                lty != "bytes" and ty_is_tuple_ty(lty) == 0 and ty_is_set_ty(lty) == 0):
            unsup("len on " + lty)
        lv: int = gen_expr(m, f, env, args4[0])
        return e_len(m, f, lv)
    if cnm == "iter":
        # R50：iter(x)（stage0 builtin_seq.cpp）：类实例 → dunder __iter__ 的
        # vcall（def_heap：堆返回进临时栈）；内建容器/unknown → 原值直通。
        argsi: list[Node] = maybe_grp(n, "args:")
        if len(argsi) != 1:
            unsup("iter argument count")
        itx: str = expr_type(m, env, argsi[0])
        if ty_is_cls(itx) == 1 or pymodcls_is_ty(itx) == 1:
            if iter_m_total(itx, "__iter__", 0) == 0:
                unsup("iter() of " + itx + " (no usable __iter__)")
            rix: str = iter_m_ret(itx, "__iter__")
            seqi: int = gen_expr(m, f, env, argsi[0])
            rvi: int = e_vcall(m, f, iter_m_slot(itx, "__iter__"), rix, [seqi])
            if is_heap(rix) == 1:
                rc_temp_push(m, f, rvi)
            return rvi
        if (itx == IR_STR or ty_is_list_ty(itx) == 1 or ty_is_tuple_ty(itx) == 1 or
                ty_is_dict_ty(itx) == 1 or itx == "bytes" or itx == "unknown"):
            return gen_expr(m, f, env, argsi[0])
        unsup("iter() of " + itx)
    if cnm == "next":
        # R50：next(x)（stage0 builtin_seq.cpp 的类迭代器分支）：直接 vcall
        # __next__，StopIteration 自然向外传播；堆返回进临时栈（push_temp）。
        argsn: list[Node] = maybe_grp(n, "args:")
        if len(argsn) != 1:
            unsup("next argument count")
        gtn: str = expr_type(m, env, argsn[0])
        if generator_elem_ty(gtn) != "": return gen_next_v(m, f, env, argsn[0])
        if ty_is_cls(gtn) == 1 or pymodcls_is_ty(gtn) == 1:
            if iter_m_total(gtn, "__next__", 0) == 0:
                unsup("next() on " + gtn + " (no usable __next__)")
            etn: str = iter_m_ret(gtn, "__next__")
            objn: int = gen_expr(m, f, env, argsn[0])
            rvn: int = e_vcall(m, f, iter_m_slot(gtn, "__next__"), etn, [objn])
            if is_heap(etn) == 1:
                rc_temp_push_borrowed(m, f, rvn)
            return rvn
        unsup("next() on " + gtn)
    if cnm == "int":
        args9: list[Node] = maybe_grp(n, "args:")
        if len(args9) == 2:
            # stage0 builtin_text.cpp：int(str, base) → pa_str_to_i64(s, base)；
            # 首参非 str 由 typecheck 报错，这里 fail-closed（先求值 s 再 base）。
            at9b: str = expr_type(m, env, args9[0])
            if at9b != IR_STR:
                unsup("int(x, base) requires a string first argument")
            av9b: int = gen_expr(m, f, env, args9[0])
            bt9: str = expr_type(m, env, args9[1])
            bv9: int = gen_expr(m, f, env, args9[1])
            bv9 = coerce(m, f, bv9, bt9, IR_INT)
            return e_call_rt(m, f, "pa_str_to_i64", IR_INT, [av9b, bv9])
        if len(args9) != 1:
            unsup("int argument count")
        at9: str = expr_type(m, env, args9[0])
        if at9 == IR_STR:
            # R39：int(str) → pa_str_to_i64(s, 10)（stage0 builtin_text.cpp）。
            av9s: int = gen_expr(m, f, env, args9[0])
            base9: int = e_const_int(m, f, 10)
            return e_call_rt(m, f, "pa_str_to_i64", IR_INT, [av9s, base9])
        if at9 == "big":
            # stage0 builtin_text.cpp：int(big) 是恒等（big 类型原样返回）。
            return gen_expr(m, f, env, args9[0])
        # R74 模块链：int(unknown) → pa_any_to_i64（stage0 AnyToI64 解盒；
        # stdlib/struct.py 的 int(code)）。
        if at9 == "unknown" or at9 == "":
            avu9: int = gen_expr(m, f, env, args9[0])
            return e_call_rt(m, f, "pa_any_to_i64", IR_INT, [avu9])
        if at9 != IR_INT and at9 != IR_BOOL and at9 != IR_FLOAT:
            unsup("int() on " + at9)
        av9: int = gen_expr(m, f, env, args9[0])
        if at9 == IR_INT:
            return av9
        return explicit_convert(m, f, av9, at9, IR_INT)
    if cnm == "float":
        args10: list[Node] = maybe_grp(n, "args:")
        if len(args10) != 1:
            unsup("float argument count")
        at10: str = expr_type(m, env, args10[0])
        if at10 == IR_STR:
            # R39：float(str) → pa_str_to_f64(s)（返回值在 %xmm0）。
            av10s: int = gen_expr(m, f, env, args10[0])
            return e_call_rt(m, f, "pa_str_to_f64", IR_FLOAT, [av10s])
        if at10 == "big":
            av10b: int = gen_expr(m, f, env, args10[0])
            return e_call_rt(m, f, "pa_big_to_f64", IR_FLOAT, [av10b])
        if is_fixed_wide_ty(at10) == 1:
            # R73 B17：定宽整数（u64 等）→ float（stage0 convert_to 的
            # is_fixed_int(from) 分支发 Convert）。
            av10w: int = gen_expr(m, f, env, args10[0])
            return explicit_convert(m, f, av10w, at10, IR_FLOAT)
        # R74 模块链：float(unknown) → pa_any_to_f64（stage0 builtin_text 的
        # AnyToF64 解盒；stdlib/statistics.py 的 float(mu)）。
        if at10 == "unknown" or at10 == "":
            av10u: int = gen_expr(m, f, env, args10[0])
            return e_call_rt(m, f, "pa_any_to_f64", IR_FLOAT, [av10u])
        if at10 != IR_INT and at10 != IR_BOOL and at10 != IR_FLOAT:
            # R39 G2：str→float 在 stage0 是 pa_str_to_f64 运行时调用。
            if at10 != IR_STR:
                unsup("float() on " + at10)
            avs10: int = gen_expr(m, f, env, args10[0])
            return e_call_rt(m, f, "pa_str_to_f64", IR_FLOAT, [avs10])
        av10: int = gen_expr(m, f, env, args10[0])
        if at10 == IR_FLOAT:
            return av10
        return explicit_convert(m, f, av10, at10, IR_FLOAT)
    if cnm == "cast_u64":
        argsc64: list[Node] = maybe_grp(n, "args:")
        if len(argsc64) != 1:
            unsup("cast_u64 argument count")
        atc64: str = expr_type(m, env, argsc64[0])
        if atc64 != IR_INT and atc64 != IR_BOOL and atc64 != "u64":
            unsup("cast_u64(" + atc64 + ")")
        avc64: int = gen_expr(m, f, env, argsc64[0])
        return explicit_convert(m, f, avc64, atc64, "u64")
    if cnm == "cast_i64":
        # R39 G1：stage0 lower_builtin_call 的 cast_* 一视同仁走 convert_to；
        # 这里补符号版：int/bool/u64/float → int 全部是显式 convert
        # （int→int 无指令，stage0 同）。
        argsi64: list[Node] = maybe_grp(n, "args:")
        if len(argsi64) != 1:
            unsup("cast_i64 argument count")
        ati64: str = expr_type(m, env, argsi64[0])
        if ati64 == "big":
            # R73 B17：cast_i64(big) = stage0 convert_to big→int（pa_big_to_i64）。
            avi64b: int = gen_expr(m, f, env, argsi64[0])
            return coerce(m, f, avi64b, "big", IR_INT)
        if ati64 != IR_INT and ati64 != IR_BOOL and ati64 != "u64" and ati64 != IR_FLOAT:
            unsup("cast_i64(" + ati64 + ")")
        avi64: int = gen_expr(m, f, env, argsi64[0])
        return explicit_convert(m, f, avi64, ati64, IR_INT)
    if cnm == "bytes":
        # stage0 builtin_seq bytes()：list 实参先求值一次（丢弃），再求值一次
        # 交给 pa_bytes_from_list（-O0 IR 里是两条 list.new 序列）。
        argsb: list[Node] = maybe_grp(n, "args:")
        if len(argsb) == 0 or len(argsb) > 2:
            unsup("bytes argument count")
        atb: str = expr_type(m, env, argsb[0])
        if atb == "bytes":
            return gen_expr(m, f, env, argsb[0])
        if atb != "list[int]" and atb != "list[bool]":
            unsup("bytes(" + atb + ")")
        gen_expr(m, f, env, argsb[0])
        itemb: int = gen_expr(m, f, env, argsb[0])
        rvb2: int = e_call_rt(m, f, "pa_bytes_from_list", "bytes", [itemb])
        rc_temp_push_borrowed(m, f, rvb2)
        return rvb2
    # R39：stage0 builtin list(x)/list()（pa_str_to_list / pa_list_copy /
    # 空表 pa_list_new(0, kind)）；返回值是新堆值，push_temp 口径 = borrowed。
    if cnm == "list":
        argsl: list[Node] = maybe_grp(n, "args:")
        if len(argsl) == 0:
            unsup("list() 空表（stage0 结果类型 list[unknown]）未建模")
        if len(argsl) != 1:
            unsup("list argument count")
        atl: str = expr_type(m, env, argsl[0])
        # R74 模块链：list(unknown) → 运行期按种类物化 pa_any_iter_list
        #（stage0 builtin_container 的 AnyIterList 分支；stdlib/difflib.py）。
        if atl == "unknown":
            au0: int = gen_expr(m, f, env, argsl[0])
            rl0: int = e_call_rt(m, f, "pa_any_iter_list", "list[unknown]", [au0])
            rc_temp_push_borrowed(m, f, rl0)
            return rl0
        if atl == IR_STR:
            avl: int = gen_expr(m, f, env, argsl[0])
            rvl: int = e_call_rt(m, f, "pa_str_to_list", "list[str]", [avl])
            rc_temp_push_borrowed(m, f, rvl)
            return rvl
        if ty_is_list_ty(atl) == 1:
            avl2: int = gen_expr(m, f, env, argsl[0])
            rvl2: int = e_call_rt(m, f, "pa_list_copy", atl, [avl2])
            rc_temp_push_borrowed(m, f, rvl2)
            return rvl2
        if ty_is_range_ty(atl) == 1 or atl == "collections.deque":
            # stage0 builtin_seq list(range)/list(deque)：物化（+range 再拷贝）。
            return builtin_list_seq(m, f, env, argsl[0], atl)
        if ty_is_set_ty(atl) == 1:
            # R61 T-COV B14：list(set) —— stage0 value_as_list 的 Set 分支
            # （pa_dict_keys 按插入序物化，新 list 进临时栈）。
            avl3: int = gen_expr(m, f, env, argsl[0])
            etl3: str = set_elem_ty(atl)
            rvl3: int = e_call_rt(m, f, "pa_dict_keys", "list[" + etl3 + "]", [avl3])
            rc_temp_push_borrowed(m, f, rvl3)
            return rvl3
        # R52 cover1：list(类实例)（__iter__ 返回生成器）→ stage0
        # user_iter_to_list_v 的物化路径（pa_gen_next_opt 逐元素收进新列表）。
        ult: str = user_iter_list_ty(atl)
        if ult != "":
            return user_iter_to_list(m, f, env, argsl[0], atl)
        if generator_elem_ty(atl) != "": return gen_to_list_v(m, f, env, argsl[0])
        if atl == "bytes":
            # R62 T-COV B05：list(bytes) → pa_bytes_to_list 物化 list[int]。
            avlb: int = gen_expr(m, f, env, argsl[0])
            rvlb: int = e_call_rt(m, f, "pa_bytes_to_list", "list[int]", [avlb])
            rc_temp_push_borrowed(m, f, rvlb)
            return rvlb
        unsup("list(" + atl + ")")
    # R57 T-COV：dict()/dict(d)（stage0 builtin dict）。空实参 = 空 dict 字面量
    # 同形的 pa_dict_new（key_kind/own_kind 由类型定）；dict(d) = pa_dict_copy
    # （结果类型沿用实参；堆值进临时栈，写槽时 retain，与 dict 字面量同口径）。
    if cnm == "dict":
        # R60 cov-set：dict()/dict(d)/dict(pairs)/dict(**kwargs)（实现见 lower_set.py）。
        return gen_builtin_dict_call(m, f, env, n)
    # R57 T-COV：内建 divmod(a, b)（int/bool 域与 big 域；见 lower_op）。
    if cnm == "divmod":
        return gen_builtin_divmod(m, f, env, n)
    # R57 T-COV：内建 isinstance（静态类型可判定 → const bool；见 lower_op）。
    if cnm == "isinstance":
        return gen_builtin_isinstance(m, f, env, n)
    if cnm == "str":
        args11: list[Node] = maybe_grp(n, "args:")
        if len(args11) != 1:
            unsup("str argument count")
        at11: str = expr_type(m, env, args11[0])
        if at11 == IR_EXC or is_exc_name(at11) == 1:
            # R40：str(异常值) → pa_exc_value_str（stage0 convert_to
            # Exception→Str 的分支）。call.rt 新堆串 + 临时栈（借用口径：
            # 写槽时 stage0 走 rc_inc，不是 take）。
            av11e: int = gen_expr(m, f, env, args11[0])
            r11e: int = e_call_rt(m, f, "pa_exc_value_str", IR_STR, [av11e])
            rc_temp_push_borrowed(m, f, r11e)
            return r11e
        if at11 == "big":
            # stage0 convert_to Big→Str：pa_big_str（新堆串 + 临时栈）。
            av11b: int = gen_expr(m, f, env, args11[0])
            r11b: int = e_call_rt(m, f, "pa_big_str", IR_STR, [av11b])
            rc_temp_push(m, f, r11b)
            return r11b
        if at11[0:5] == "type[":
            # R71 B06：str(类对象) = pa_class_repr（stage0 convert_to ClassObj 分支）。
            av11c: int = gen_expr(m, f, env, args11[0])
            r11c: int = e_call_rt(m, f, "pa_class_repr", IR_STR, [av11c])
            rc_temp_push_borrowed(m, f, r11c)
            return r11c
        if pymodcls_by_ty(at11) >= 0:
            # R48：str(模块类实例) → vcall __str__（stage0 convert_to 的类分支）。
            return pymodcls_dunder_str(m, f, env, args11[0], at11, "__str__")
        # R74 模块链：str(本模块用户类实例) → stage0 convert_to 的 Class 分支
        #（dunder_str：__str__ → __repr__ → class_default_str；stdlib/uuid.py 的
        # str(UUID)）。发射形态与 print(类实例) 同一助手（lower_print）。
        if print_cls_ok(at11) == 1:
            av11p: int = gen_expr(m, f, env, args11[0])
            return print_cls_str_v(m, f, av11p, at11, 0)
        if ty_is_tuple_ty(at11) == 1:
            # R73 B17：str(tuple) 与 repr(tuple) 相同（stage0 builtin_text.cpp）。
            sv11: int = gen_expr(m, f, env, args11[0])
            return tuple_repr_v(m, f, sv11, at11)
        nscg: int = natcls_str_conv_gen(m, f, env, args11[0], at11)
        if nscg >= 0:
            return nscg
        if at11 == "unknown":
            # R49：str(unknown) → pa_str_any（stage0 convert_to 的 unknown 分支）。
            avu: int = gen_expr(m, f, env, args11[0])
            rvu: int = e_call_rt(m, f, "pa_str_any", IR_STR, [avu])
            rc_temp_push_borrowed(m, f, rvu)
            return rvu
        if ty_is_tuple_ty(at11) == 1:
            # stage0 builtin_text.cpp：str(tuple) 与 repr(tuple) 同形 → tuple_text。
            return gen_tuple_text(m, f, env, args11[0], at11)
        # R62 T-COV B18：定宽 u64 的 str()（stage0 convert_to U64→Str：IR 是
        # convert 到 str，asm 侧 gen_convert 走 pa_str_from_u64）。
        if (at11 != IR_STR and at11 != IR_FLOAT and at11 != IR_INT and
                at11 != IR_BOOL and at11 != "u64"):
            unsup("str() on " + at11)
        av11: int = gen_expr(m, f, env, args11[0])
        if at11 == IR_STR:
            return av11
        r11: int = explicit_convert(m, f, av11, at11, IR_STR)
        rc_temp_push(m, f, r11)
        return r11
    if cnm == "pow":
        # R56 covunk：内建 pow。stage0 -O0 口径：
        #   * 2 参标量：int/bool → bin.pow(int)；含 float → 两侧 coerce float + bin.pow(float)；
        #     int 形参求值后立即 coerce；三参全 int 时结果 pa_big_to_i64 回 int）。
        argsp: list[Node] = maybe_grp(n, "args:")
        if len(argsp) != 2 and len(argsp) != 3:
            unsup("pow argument count")
        atsp: list[str] = []
        i = 0
        while i < len(argsp):
            atsp.append(expr_type(m, env, argsp[i]))
            i += 1
        anybig: int = 0
        i = 0
        while i < len(atsp):
            if atsp[i] == "big":
                anybig = 1
            i += 1
        avsp: list[int] = []
        if len(argsp) == 2 and anybig == 0:
            rtyp: str = IR_INT
            i = 0
            while i < len(atsp):
                if atsp[i] == IR_FLOAT:
                    rtyp = IR_FLOAT
                i += 1
            # stage0 逐参「求值后立即 coerce」（pow(2, 3.5) 的 convert 行序钉住）。
            i = 0
            while i < len(argsp):
                avsp.append(gen_expr(m, f, env, argsp[i]))
                avsp[i] = coerce(m, f, avsp[i], atsp[i], rtyp)
                i += 1
            return e_bin_ty(m, f, "pow", rtyp, avsp[0], avsp[1])
        if anybig == 1:
            # 逐参「求值后立即 coerce」（stage0 的 big 域调用序）。
            i = 0
            while i < len(argsp):
                avsp.append(gen_expr(m, f, env, argsp[i]))
                if atsp[i] != "big":
                    avsp[i] = coerce(m, f, avsp[i], atsp[i], "big")
                i += 1
        else:
            # 三参全 int/bool：先全部求值，再按序加宽到 big。
            i = 0
            while i < len(argsp):
                avsp.append(gen_expr(m, f, env, argsp[i]))
                i += 1
            i = 0
            while i < len(avsp):
                avsp[i] = coerce(m, f, avsp[i], atsp[i], "big")
                i += 1
        if len(argsp) == 2:
            rp2: int = e_call_rt(m, f, "pa_big_pow", "big", [avsp[0], avsp[1]])
            rc_temp_push(m, f, rp2)
            return rp2
        rp3: int = e_call_rt(m, f, "pa_big_pow_mod", "big", [avsp[0], avsp[1], avsp[2]])
        rc_temp_push(m, f, rp3)
        if anybig == 0:
            return e_call_rt(m, f, "pa_big_to_i64", IR_INT, [rp3])
        return rp3
    if cnm == "abs":
        args5: list[Node] = maybe_grp(n, "args:")
        if len(args5) != 1:
            unsup("abs argument count")
        at5: str = expr_type(m, env, args5[0])
        av5: int = gen_expr(m, f, env, args5[0])
        if at5 == "big":
            # R73 B17：abs(big) = pa_big_abs（stage0 RtFn::BigAbs，新堆 big）。
            r5b: int = e_call_rt(m, f, "pa_big_abs", "big", [av5])
            rc_temp_push(m, f, r5b)
            return r5b
        if at5 == IR_FLOAT:
            return e_call_rt(m, f, "pa_math_fabs", IR_FLOAT, [av5])
        if at5 == "big":
            return big_abs_call(m, f, av5)
        if at5 != IR_INT and at5 != IR_BOOL:
            unsup("abs on " + at5)
        return e_call_rt(m, f, "pa_abs_i64", IR_INT, [av5])
    if cnm == "round":
        argsr: list[Node] = maybe_grp(n, "args:")
        if len(argsr) == 0 or len(argsr) > 2:
            unsup("round argument count")
        atr: str = expr_type(m, env, argsr[0])
        if atr == "big":
            # R56 covunk：stage0 round(big, n) = pa_big_round(big, int) → big。
            avrb: int = gen_expr(m, f, env, argsr[0])
            nrb: int = 0
            if len(argsr) == 2:
                ntyb: str = expr_type(m, env, argsr[1])
                nrb = gen_expr(m, f, env, argsr[1])
                nrb = coerce(m, f, nrb, ntyb, IR_INT)
            else:
                nrb = e_const_int(m, f, 0)
            rvb: int = e_call_rt(m, f, "pa_big_round", "big", [avrb, nrb])
            rc_temp_push(m, f, rvb)
            return rvb
        if atr == IR_INT or atr == IR_BOOL:
            # R56 covunk：round(int, n) = pa_round_i64(int, int) → int；
            # round(int) 1 参 = identity（stage0 无调用）。
            avri: int = gen_expr(m, f, env, argsr[0])
            if len(argsr) == 1:
                return coerce(m, f, avri, atr, IR_INT)
            ntyi: str = expr_type(m, env, argsr[1])
            nri: int = gen_expr(m, f, env, argsr[1])
            avri = coerce(m, f, avri, atr, IR_INT)
            nri = coerce(m, f, nri, ntyi, IR_INT)
            return e_call_rt(m, f, "pa_round_i64", IR_INT, [avri, nri])
        if atr != IR_FLOAT:
            unsup("round on " + atr)
        avr: int = gen_expr(m, f, env, argsr[0])
        nr: int = 0
        if len(argsr) == 2:
            nty: str = expr_type(m, env, argsr[1])
            nr = gen_expr(m, f, env, argsr[1])
            nr = coerce(m, f, nr, nty, IR_INT)
        else:
            nr = e_const_int(m, f, 0)
        rvr: int = e_call_rt(m, f, "pa_round_f64", IR_FLOAT, [avr, nr])
        if len(argsr) == 1:
            # round(float) 的结果是 int（stage0：round_f64 → convert int）。
            return explicit_convert(m, f, rvr, IR_FLOAT, IR_INT)
        return rvr
    if cnm == "sum":
        # R73 B13：sum(iterable[, start])（实现见 lower_builtin3.gen_sum_call）。
        return gen_sum_call(m, f, env, n)
    if cnm == "repr":
        args7: list[Node] = maybe_grp(n, "args:")
        if len(args7) != 1:
            unsup("repr argument count")
        rt7: str = expr_type(m, env, args7[0])
        if ty_is_tuple_ty(rt7) == 1:
            # R73 B17：repr(tuple) = str(tuple)（stage0 builtin_text.cpp tuple_text）。
            rv7t: int = gen_expr(m, f, env, args7[0])
            return tuple_repr_v(m, f, rv7t, rt7)
        if pymodcls_by_ty(rt7) >= 0:
            # R48：repr(模块类实例) → vcall __repr__。
            return pymodcls_dunder_str(m, f, env, args7[0], rt7, "__repr__")
        if rt7 == "unknown":
            # R49：repr(unknown) → pa_repr_any（字符串带引号）。
            rv7u: int = gen_expr(m, f, env, args7[0])
            r7u: int = e_call_rt(m, f, "pa_repr_any", IR_STR, [rv7u])
            rc_temp_push_borrowed(m, f, r7u)
            return r7u
        if rt7 == "big":
            # R56 covunk：stage0 repr(big) = pa_big_str + push_temp（与 str 同形）。
            rv7b: int = gen_expr(m, f, env, args7[0])
            r7b: int = e_call_rt(m, f, "pa_big_str", IR_STR, [rv7b])
            rc_temp_push(m, f, r7b)
            return r7b
        if rt7[0:5] == "type[":
            # R71 B06：repr(类对象) = pa_class_repr（stage0 convert_to ClassObj 分支）。
            rv7k: int = gen_expr(m, f, env, args7[0])
            r7k: int = e_call_rt(m, f, "pa_class_repr", IR_STR, [rv7k])
            rc_temp_push_borrowed(m, f, r7k)
            return r7k
        if rt7 == IR_INT or rt7 == IR_BOOL or rt7 == "u64" or rt7 == IR_FLOAT:
            # R56 covunk：stage0 convert_to(标量→Str) = convert %v ; str + push_temp。
            rv7n: int = gen_expr(m, f, env, args7[0])
            r7n: int = explicit_convert(m, f, rv7n, rt7, IR_STR)
            rc_temp_push(m, f, r7n)
            return r7n
        if lg_on() == 1 and (ty_is_list_ty(rt7) == 1 or ty_is_dict_ty(rt7) == 1 or
                             rt7 == "bytes"):
            # R59 m4-parity：lang_gaps 下静态容器/bytes 的 repr 走运行期探针
            # （stage0 builtin_text.cpp 的 lang_gaps 分支；dataclass 合成 __repr__
            # 的字段 repr 用）：list/dict → pa_repr_any，bytes → pa_repr_bytes。
            rv7c: int = gen_expr(m, f, env, args7[0])
            fn7: str = "pa_repr_any"
            if rt7 == "bytes":
                fn7 = "pa_repr_bytes"
            r7c: int = e_call_rt(m, f, fn7, IR_STR, [rv7c])
            rc_temp_push(m, f, r7c)
            return r7c
        lci7: int = cls_find(rt7)
        if lg_on() == 1 and lci7 >= 0:
            # R59 fix：repr(用户类实例) = vcall __repr__（stage0 expr_dunder.cpp；
            # dataclass 合成使该槽必然存在；无 __repr__ 仍 fail-closed）。
            mi7: int = cls_method_find(CLASSES[lci7], "__repr__")
            if mi7 < 0:
                unsup("repr on " + rt7 + " without __repr__")
            rv7r: int = gen_expr(m, f, env, args7[0])
            r7r: int = e_vcall(m, f, CLASSES[lci7].method_slots[mi7], IR_STR, [rv7r])
            rc_temp_push(m, f, r7r)
            return r7r
        if ty_is_tuple_ty(rt7) == 1:
            # stage0 builtin_text.cpp：repr(tuple) → tuple_text。
            return gen_tuple_text(m, f, env, args7[0], rt7)
        if rt7 != IR_STR:
            unsup("repr on " + rt7)
        rv7: int = gen_expr(m, f, env, args7[0])
        r7: int = e_call_rt(m, f, "pa_repr_str", IR_STR, [rv7])
        rc_temp_push_borrowed(m, f, r7)
        return r7
    if cnm == "format":
        # R37 G13：format(v[, spec]) → pa_fmt_*(v, spec)（def_heap：写槽 take）。
        argsf: list[Node] = maybe_grp(n, "args:")
        if len(argsf) == 1:
            return format_one_arg(m, f, env, argsf[0])
        if len(argsf) != 2:
            unsup("format argument count")
        atf: str = expr_type(m, env, argsf[0])
        stf: str = expr_type(m, env, argsf[1])
        if stf != IR_STR:
            unsup("format spec type " + stf)
        fnf: str = fmt_fn_for(atf)
        vf: int = gen_expr(m, f, env, argsf[0])
        sf: int = gen_expr(m, f, env, argsf[1])
        rf: int = e_call_rt(m, f, fnf, IR_STR, [vf, sf])
        rc_temp_push(m, f, rf)
        return rf
    if cnm == "ord":
        argso: list[Node] = maybe_grp(n, "args:")
        if len(argso) != 1:
            unsup("ord argument count")
        ato: str = expr_type(m, env, argso[0])
        if ato != IR_STR:
            unsup("ord(" + ato + ")")
        avo: int = gen_expr(m, f, env, argso[0])
        # 返回值是 int：stage0 不 push_temp。
        return e_call_rt(m, f, "pa_ord", IR_INT, [avo])
    if cnm == "chr":
        argsc: list[Node] = maybe_grp(n, "args:")
        if len(argsc) != 1:
            unsup("chr argument count")
        atc: str = expr_type(m, env, argsc[0])
        if atc != IR_INT and atc != IR_BOOL:
            unsup("chr(" + atc + ")")
        avc: int = gen_expr(m, f, env, argsc[0])
        avc = coerce(m, f, avc, atc, IR_INT)
        # 返回值是新串：stage0 只 push_temp（不登记 fresh）。
        rvc: int = e_call_rt(m, f, "pa_chr", IR_STR, [avc])
        rc_temp_push_borrowed(m, f, rvc)
        return rvc
    if cnm == "sorted":
        args8: list[Node] = maybe_grp(n, "args:")
        if len(args8) != 1:
            unsup("sorted argument count")
        st8: str = sorted_input_ty(m, env, args8[0])
        # R73 B13：sorted(str)/sorted(unknown) 按 seq_as_list 物化后的类型排序。
        st8n: str = sorted_norm_ty(st8)
        rev8: int = 0
        keyn8: Node = Node()
        hask8: int = 0
        ig8: int = 0
        while ig8 < len(n.groups):
            gl: str = n.groups[ig8].label
            if gl[0:8] == "keyword " and gl != "args:":
                if gl == "keyword key:":
                    kws8: list[Node] = n.groups[ig8].kids
                    if len(kws8) != 1:
                        unsup("sorted key shape")
                    keyn8 = kws8[0]
                    hask8 = 1
                    ig8 += 1
                    continue
                if gl != "keyword reverse:":
                    unsup("sorted keyword")
                kv: list[Node] = n.groups[ig8].kids
                if len(kv) != 1:
                    unsup("sorted keyword reverse shape")
                ktxt: str = kv[0].head
                if ktxt == "Constant(True)":
                    rev8 = 1
                elif ktxt == "Constant(False)":
                    rev8 = 0
                else:
                    unsup("sorted reverse value")
            ig8 += 1
        sv8: int = sorted_src_value(m, f, env, args8[0], st8)
        if hask8 == 1:
            # R62 T-COV B17：sorted(key=) —— 先按 key 建键表，再 pa_list_sorted_by。
            et8: str = sk_seq_elem_ty(st8n)
            if et8 == "":
                unsup("sorted on " + st8)
            out8: str = st8n
            if ty_is_list_ty(st8n) == 0:
                out8 = "list[" + et8 + "]"
            kinfo8: list[str] = ["unknown", "unknown", "-1", "0"]
            sk_key_info(m, env, keyn8, et8, kinfo8)
            sop8: int = -1
            if kinfo8[2] != "-1":
                sop8 = int(kinfo8[2])
            keys8: int = sk_build_keys(m, f, env, sv8, et8, keyn8, kinfo8[0],
                                       kinfo8[1], sop8, int(kinfo8[3]))
            # stage0 builtin_seq.cpp：key= 路径的 reverse 用 ~kind 编码（负数 =
            # 按键降序，相等键仍按原下标升序），不再排完再 pa_list_reverse。
            kav8: int = seq_sort_kind(kinfo8[0])
            if rev8 == 1:
                kav8 = -kav8 - 1
            kdv8: int = e_const_int(m, f, kav8)
            dcs8: int = e_const_str(m, f, intern_str(m, seq_sort_desc(kinfo8[0])))
            r8k: int = e_call_rt(m, f, "pa_list_sorted_by", out8,
                                 [sv8, keys8, kdv8, dcs8])
            rc_temp_push_borrowed(m, f, r8k)
            return r8k
        kind8: int = 0
        keytxt8: str = ""
        out8b: str = st8n
        if ty_is_list_ty(st8n) == 1:
            kind8 = sorted_kind_ty(st8n)
            keytxt8 = sorted_key_text(st8n)
        elif ty_is_tuple_ty(st8) == 1:
            # R62 T-COV B17：sorted(tuple) —— stage0 seq_as_list 直接把 tuple
            # 交给 pa_sorted_list（运行期 tuple/list 同表示），结果 list[元素]。
            et8t: str = sk_seq_elem_ty(st8)
            if et8t == "":
                unsup("sorted on " + st8)
