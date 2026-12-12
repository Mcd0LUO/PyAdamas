# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_call.py —— selfhost/lower_expr.py 第 3/3 段（原行 1835-2766，按原行序纯文本切片，无逻辑改动）。
# 顺序契约：lower_expr.py → lower_op.py → lower_call.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
def gen_construct(m: IrMod, f: IrFn, env: Env, ci: Cls, n: Node) -> int:
    if call_has_keywords(n) == 1:
        unsup("constructor keyword argument")
    obj: int = e_obj_new(m, f, ci)  # stage0：先 obj.new，再求实参
    if ci.init_slot >= 0:
        mi: int = cls_lk_find(ci, "__init__")
        args: list[Node] = maybe_grp(n, "args:")
        if len(args) != len(ci.init_ptys):
            unsup("constructor argument count mismatch: " + ci.name)
        argv: list[int] = [obj]
        i: int = 0
        while i < len(args):
            # R39：构造实参里的空 list 字面量按 __init__ 形参类型定型。
            expw4: str = m.expect
            m.expect = ci.init_ptys[i]
            aty: str = ""
            av4: int = -1
            if ci.init_ptys[i] == "big":
                aty = "big"
                av4 = gen_big_value(m, f, env, args[i])
            else:
                aty = expr_type(m, env, args[i])
                av4 = gen_expr(m, f, env, args[i])
            m.expect = expw4
            if aty != ci.init_ptys[i]:
                if not (aty == IR_BOOL and ci.init_ptys[i] == IR_INT):
                    unsup("constructor argument type mismatch: " + ci.name)
            argv.append(av4)
            i += 1
        if ci.init_fidx >= 0:
            e_call_direct(m, f, ci.init_fidx, ci.lk_rets[mi], argv)
        else:
            e_vcall(m, f, ci.init_slot, ci.lk_rets[mi], argv)
    return obj


def gen_cls_method_call(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node,
                        ci: Cls, attr: str) -> int:
    if call_has_keywords(n) == 1:
        unsup("class method keyword argument")
    mi: int = cls_lk_find(ci, attr)
    if mi < 0:
        unsup("class " + ci.name + " has no method " + attr)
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
        if aty != want[i + 1]:
            if not (aty == IR_BOOL and want[i + 1] == IR_INT):
                unsup("method argument type mismatch: " + attr)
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
    # stage0 import_native.cpp：sys.exit(int) 先把实参 coerce 到 int 再
    # call.rt pa_sys_exit；str 实参走 pa_sys_exit_str；None 实参按实参顺序
    # 求值后等价 exit(0)；无实参等价 exit(0)。返回 const.none。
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
    # stage0 method_misc.cpp：file.write(str) → recv 先求值，再求值实参，
    # call.rt pa_file_write(file, str) -> int（返回值可丢弃）。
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
    if at != IR_STR:
        unsup("file.write(" + at + ")")
    recv: int = gen_expr(m, f, env, fn0.kids[0])
    av: int = gen_expr(m, f, env, args[0])
    return e_call_rt(m, f, "pa_file_write", IR_INT, [recv, av])


def gen_file_read(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node, attr: str) -> int:
    # stage0 method_misc.cpp::lower_method_file：接收者先求值；read(size)/
    # readline(size) 的 size 缺省 -1（实参 coerce 到 int）；返回值是新串，
    # 由 call_runtime 进临时栈（push_temp，非 fresh）。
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
    # stage0 builtin_misc.cpp：newline 必须是字面量（None/空串/LF/CR/CRLF）→ 0..4；
    # 其它形态由 typecheck/降级报错。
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
    # stage0 builtin_misc.cpp::lower_builtin_misc(open)：
    #   1) 位置实参按序求值，然后关键字按出现顺序求值（全部求值，含被丢弃的
    #      newline 值）；
    #   2) mode 缺省 const.int 0（运行期哨兵），buffering 缺省 -1，
    #      closefd 缺省 1（缺失的 const 在 args 之前发射）；
    #   3) in.args = {path, fd=-1, mode, buffering, nl, closefd}；
    #   4) def(t_file) + push_temp；encoding/errors 任一给出时再发
    #      pa_file_config(f, enc|0, err|0)。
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
    if bty[0] != IR_STR:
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
    fdv: int = e_const_int(m, f, -1)
    nlv: int = e_const_int(m, f, nl)
    v: int = e_call_rt(m, f, "pa_file_open", IR_FILE,
                       [bound[0], fdv, mode, buffering, nlv, closefd])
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


def gen_call(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    fk: list[Node] = grp(n, "func:")
    if len(fk) != 1:
        unsup("call func shape")
    fn0: Node = fk[0]
    if fn0.kind == "BIN" and fn0.head[0:11] == "Attribute(.":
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
        attr: str = fn0.head[11:len(fn0.head) - 1]
        if is_sys_mod(fn0.kids[0]) == 1:
            if attr == "exit":
                return gen_sys_exit(m, f, env, n)
            unsup("sys." + attr + "()")
        if is_time_mod(fn0.kids[0]) == 1:
            if attr == "perf_counter":
                return gen_time_perf_counter(m, f, env, n)
            unsup("time." + attr + "()")
        bty4: str = expr_type(m, env, fn0.kids[0])
        if bty4 == IR_FILE:
            if attr == "write":
                return gen_file_write(m, f, env, n, fn0)
            if attr == "read" or attr == "readline":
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
            unsup("bytes method ." + attr)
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
        if attr == "append":
            bty2: str = expr_type(m, env, fn0.kids[0])
            et2: str = container_elem_ty(bty2)
            if et2 == "":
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
            if at2 != et2:
                if not (at2 == IR_BOOL and et2 == IR_INT):
                    unsup("append value type")
            flag2: int = 0
            if is_heap(et2):
                retain_elem(m, f, av2)
                flag2 = 1
            elif et2 == IR_FLOAT:
                # 堆标记 4 = 全 float 容器的 double 元素（与 list.new 同口径）。
                flag2 = 4
            zero2: int = e_const_int(m, f, flag2)
            e_call_rt_void(m, f, "pa_list_append", [base2, av2, zero2])
            return e_const_none(m, f)
        return gen_method_call(m, f, env, n, fn0, attr)
    if fn0.kind != "LEAF" or fn0.head[0:5] != "Name(":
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
    # R38 G8：open(...) 返回 file 对象（stage0 builtin open 的 IR 形态）。
    if cnm == "open":
        return gen_open(m, f, env, n)
    if cnm == "print":
        return gen_print(m, f, env, n)
    if cnm == "range":
        return gen_range_call(m, f, env, n)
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
        lty: str = expr_type(m, env, args4[0])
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
        if ty_is_range_ty(lty) == 1:
            lvr: int = gen_expr(m, f, env, args4[0])
            return e_call_rt(m, f, "pa_range_len", IR_INT, [lvr])
        if (lty != IR_STR and ty_is_list_ty(lty) == 0 and lty[0:5] != "dict[" and
                lty != "bytes" and ty_is_tuple_ty(lty) == 0):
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
        if ty_is_range_ty(atl) == 1:
            # stage0 builtin_seq list(range)：先物化（SeqAsList）再 list() 拷贝。
            avl3: int = gen_expr(m, f, env, argsl[0])
            rvl3: int = e_call_rt(m, f, "pa_range_to_list", "list[int]", [avl3])
            rc_temp_push_borrowed(m, f, rvl3)
            cp3: int = e_call_rt(m, f, "pa_list_copy", "list[int]", [rvl3])
            rc_temp_push_borrowed(m, f, cp3)
            return cp3
        # R52 cover1：list(类实例)（__iter__ 返回生成器）→ stage0
        # user_iter_to_list_v 的物化路径（pa_gen_next_opt 逐元素收进新列表）。
        ult: str = user_iter_list_ty(atl)
        if ult != "":
            return user_iter_to_list(m, f, env, argsl[0], atl)
        unsup("list(" + atl + ")")
    if cnm == "str":
        args11: list[Node] = maybe_grp(n, "args:")
        if len(args11) != 1:
            unsup("str argument count")
        at11: str = expr_type(m, env, args11[0])
        if at11 == IR_EXC:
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
        if pymodcls_by_ty(at11) >= 0:
            # R48：str(模块类实例) → vcall __str__（stage0 convert_to 的类分支）。
            return pymodcls_dunder_str(m, f, env, args11[0], at11, "__str__")
        if at11 == "unknown":
            # R49：str(unknown) → pa_str_any（stage0 convert_to 的 unknown 分支）。
            avu: int = gen_expr(m, f, env, args11[0])
            rvu: int = e_call_rt(m, f, "pa_str_any", IR_STR, [avu])
            rc_temp_push_borrowed(m, f, rvu)
            return rvu
        if at11 != IR_STR and at11 != IR_FLOAT and at11 != IR_INT and at11 != IR_BOOL:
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
        #   * 任一实参 big：全部加宽到 big → pa_big_pow / pa_big_pow_mod（big 形参原位，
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
        if at5 == IR_FLOAT:
            return e_call_rt(m, f, "pa_math_fabs", IR_FLOAT, [av5])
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
        args6: list[Node] = maybe_grp(n, "args:")
        if len(args6) != 1:
            unsup("sum argument count")
        st6: str = expr_type(m, env, args6[0])
        if st6 == "list[int]":
            sv6: int = gen_expr(m, f, env, args6[0])
            zero6: int = e_const_int(m, f, 0)
            return e_call_rt(m, f, "pa_list_sum_i64", IR_INT, [sv6, zero6])
        if st6 == "list[float]":
            # R56 covunk：stage0 sum(list[float]) → pa_list_sum_f64(list, 0.0)。
            sv6f: int = gen_expr(m, f, env, args6[0])
            zero6f: int = e_const_float(m, f, 0.0)
            return e_call_rt(m, f, "pa_list_sum_f64", IR_FLOAT, [sv6f, zero6f])
        unsup("sum on " + st6)
    if cnm == "repr":
        args7: list[Node] = maybe_grp(n, "args:")
        if len(args7) != 1:
            unsup("repr argument count")
        rt7: str = expr_type(m, env, args7[0])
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
        if rt7 == IR_INT or rt7 == IR_BOOL or rt7 == "u64" or rt7 == IR_FLOAT:
            # R56 covunk：stage0 convert_to(标量→Str) = convert %v ; str + push_temp。
            rv7n: int = gen_expr(m, f, env, args7[0])
            r7n: int = explicit_convert(m, f, rv7n, rt7, IR_STR)
            rc_temp_push(m, f, r7n)
            return r7n
        if rt7 != IR_STR:
            unsup("repr on " + rt7)
        rv7: int = gen_expr(m, f, env, args7[0])
        r7: int = e_call_rt(m, f, "pa_repr_str", IR_STR, [rv7])
        rc_temp_push_borrowed(m, f, r7)
        return r7
    if cnm == "format":
        # R37 G13：format(v, spec) → pa_fmt_*(v, spec)（def_heap：写槽 take）。
        argsf: list[Node] = maybe_grp(n, "args:")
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
        st8: str = expr_type(m, env, args8[0])
        kind8: int = sorted_kind_ty(st8)
        if kind8 < 0:
            unsup("sorted on " + st8)
        rev8: int = 0
        ig8: int = 0
        while ig8 < len(n.groups):
            gl: str = n.groups[ig8].label
            if gl[0:8] == "keyword " and gl != "args:":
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
        sv8: int = gen_expr(m, f, env, args8[0])
        # stage0 的 pa_sorted_list 第 2 实参 = 元素 kind（见 sorted_kind_ty）；
        # reverse=True 是排序后再发 pa_list_reverse（见 backend 的 sorted 调用序列）。
        kindv8: int = e_const_int(m, f, kind8)
        keytxt8: str = sorted_key_text(st8)
        key8: int = e_const_str(m, f, intern_str(m, keytxt8))
        r8: int = e_call_rt(m, f, "pa_sorted_list", st8, [sv8, kindv8, key8])
        rc_temp_push_borrowed(m, f, r8)
        if rev8 == 1:
            e_call_rt_void(m, f, "pa_list_reverse", [r8])
        return r8
    fi: int = fn_find(m, cnm)
    if fi <= 0:
        unsup("call to unknown function " + cnm)
    args: list[Node] = maybe_grp(n, "args:")
    want: list[str] = m.fn_params[fi - 1]
    if len(args) != len(want):
        unsup("call argument count mismatch: " + cnm)
    callee: int = gen_expr(m, f, env, fn0)
    argvs: list[int] = []
    atys: list[str] = []
    i: int = 0
    while i < len(args):
        # R39：空 list 字面量实参按形参类型定型（stage0 typed_literal 口径）。
        expw3: str = m.expect
        m.expect = want[i]
        if want[i] == "big":
            atys.append("big")
            argvs.append(gen_big_value(m, f, env, args[i]))
        else:
            atys.append(expr_type(m, env, args[i]))
            argvs.append(gen_expr(m, f, env, args[i]))
        m.expect = expw3
        i += 1
    # stage0：实参全部求值后再按位置 coerce 到形参类型（-O0 指令序）。
    i = 0
    while i < len(args):
        argvs[i] = coerce(m, f, argvs[i], atys[i], want[i])
        i += 1
    rtyv: str = m.fn_rets[fi - 1]
    # stage0 的 devirt pass（opt/devirt.cpp）只把「实参 ABI 类型与形参逐个相同」
    # 的 Call 改成 CallDirect；bool→int、Sub→Base、list[unknown]→list[T] 这类
    # 无指令 coerce 会保留间接调用形态（IR 逐字节判据要求同形）。
    abi_same: int = 1
    i = 0
    while i < len(args):
        ft: str = atys[i]
        tt: str = want[i]
        if ft != tt:
            if not (ft == IR_INT and tt == IR_FLOAT):
                abi_same = 0
        i += 1
    res: int = 0
    if abi_same == 1:
        res = e_call_direct(m, f, m.fn_expected[fi - 1], rtyv, argvs)
    else:
        res = e_call_ind(m, f, callee, rtyv, argvs)
    if is_heap(rtyv):
        # 调用的堆返回值带一份临时栈引用（语句边界 cleanup 兜底）。
        rc_temp_push(m, f, res)
    return res

# ── 局部名收集（复刻 typecheck hoist_scope_bindings 的遍历顺序）────────────
def hoist_add_target(tg: Node, out: list[str]) -> None:
    if tg.kind == "BIN" and tg.head[0:11] == "Attribute(.":
        return  # 属性赋值不是局部名绑定（R34 类字段）
    if tg.kind == "BIN" and tg.head == "Subscript":
        return  # 下标赋值不引入名字（R35 list[str]/list[int] 元素写）
    if tg.kind != "LEAF" or tg.head[0:5] != "Name(":
        unsup("destructuring / non-name assignment target")
    nm: str = head_args(tg.head)
    i: int = 0
    while i < len(out):
        if out[i] == nm:
            return
        i += 1
    out.append(nm)


def hoist_collect(stmts: list[Node], out: list[str]) -> None:
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "LABELED":
            h: str = st.head
            if h == "Assign":
                j: int = 0
                while j < len(st.groups):
                    if st.groups[j].label == "target:":
                        hoist_add_target(st.groups[j].kids[0], out)
                    j += 1
            elif h == "AnnAssign" or h[0:10] == "AugAssign(":
                hoist_add_target(grp(st, "target:")[0], out)
            else:
                unsup("statement " + h)
        elif k == "IF":
            j = 0
            while j < len(st.groups):
                if st.groups[j].label == "body:":
                    hoist_collect(st.groups[j].kids, out)
                elif st.groups[j].label == "orelse:":
                    # stage0 typecheck 的 hoist 走 if/else 两个体：else 里
                    # 首次绑定的局部名也必须进槽集合（否则赋值落到全局表）。
                    hoist_collect(st.groups[j].kids, out)
                j += 1
        elif k == "WHILE":
            hoist_collect(grp(st, "body:"), out)
            og: list[Node] = maybe_grp(st, "orelse:")
            if len(og) > 0:
                hoist_collect(og, out)
        elif k == "FOR":
            hoist_add_target(grp(st, "target:")[0], out)
            hoist_collect(grp(st, "body:"), out)
            og2: list[Node] = maybe_grp(st, "orelse:")
            if len(og2) > 0:
                hoist_collect(og2, out)
        elif k == "FUNCDEF":
            unsup("nested function definition")
        elif k == "TRY":
            hoist_collect(grp(st, "body:"), out)
            j = 0
            while j < len(st.groups):
                if st.groups[j].label[0:7] == "except ":
                    hoist_collect(st.groups[j].kids, out)
                elif st.groups[j].label == "finally:":
                    hoist_collect(st.groups[j].kids, out)
                j += 1
            hoist_collect(st.elsebody, out)
        elif k == "WITH":
            # R50：stage0 typecheck hoist_for_locals 的 With：先 as 目标名，
            # 再 with.body。
            j = 0
            while j < len(st.labels):
                hoist_add_target(with_name_node(st.labels[j]), out)
                j += 1
            j = 0
            while j < len(st.groups):
                hoist_collect(st.groups[j].kids, out)
                j += 1
        i += 1


def written_names_add(tg: Node, out: list[str]) -> None:
    # 函数体内的 StoreSlot 目标名（属性/下标目标不是槽写）。
    if tg.kind == "BIN":
        return
    if tg.kind != "LEAF" or tg.head[0:5] != "Name(":
        return
    nm: str = head_args(tg.head)
    i: int = 0
    while i < len(out):
        if out[i] == nm:
            return
        i += 1
    out.append(nm)


def written_names(stmts: list[Node], out: list[str], mode: int) -> None:
    # 本子集可能写槽的名字来源：Assign/AnnAssign/AugAssign 目标、for 目标，
    # 以及 if/while/for 的各分支体。mode：0=全部、1=只算重绑定写（排除
    # AugAssign）、2=只算 AugAssign 写。R56 covmod：list 的 +=/*= 是原地
    # 操作（stage0 不把它当堆形参重绑定），str/bytes 的增量赋值仍是重绑定。
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "LABELED":
            h: str = st.head
            if h == "Assign":
                if mode != 2:
                    j: int = 0
                    while j < len(st.groups):
                        if st.groups[j].label == "target:":
                            written_names_add(st.groups[j].kids[0], out)
                        j += 1
            elif h == "AnnAssign":
                if mode != 2:
                    written_names_add(grp(st, "target:")[0], out)
            elif h[0:10] == "AugAssign(":
                if mode != 1:
                    written_names_add(grp(st, "target:")[0], out)
        elif k == "IF":
            j = 0
            while j < len(st.groups):
                gl: str = st.groups[j].label
                if gl == "body:" or gl == "orelse:":
                    written_names(st.groups[j].kids, out, mode)
                j += 1
        elif k == "WHILE":
            written_names(grp(st, "body:"), out, mode)
            og: list[Node] = maybe_grp(st, "orelse:")
            if len(og) > 0:
                written_names(og, out, mode)
        elif k == "FOR":
            if mode != 2:
                written_names_add(grp(st, "target:")[0], out)
            written_names(grp(st, "body:"), out, mode)
            og2: list[Node] = maybe_grp(st, "orelse:")
            if len(og2) > 0:
                written_names(og2, out, mode)
        elif k == "WITH":
            # R50：with ... as x 写 x（同 hoist 顺序：as 名 → body）。
            if mode != 2:
                j = 0
                while j < len(st.labels):
                    written_names_add(with_name_node(st.labels[j]), out)
                    j += 1
            j = 0
            while j < len(st.groups):
                written_names(st.groups[j].kids, out, mode)
                j += 1
        i += 1


def name_in_list(xs: list[str], nm: str) -> int:
    i: int = 0
    while i < len(xs):
        if xs[i] == nm:
            return 1
        i += 1
    return 0


def param_stored_list(pn: list[str], pt: list[str], body: list[Node]) -> list[int]:
    # 被函数体写过的堆形参（形参序号）→ f.param_stored。
    w: list[str] = []
    written_names(body, w, 0)
    wn: list[str] = []
    written_names(body, wn, 1)
    wa: list[str] = []
    written_names(body, wa, 2)
    out: list[int] = []
    i: int = 0
    while i < len(pn):
        if is_heap(pt[i]) == 1:
            stored: int = name_in_list(w, pn[i])
            # list 形参只有「原地 +=/*=」时不算重绑定（stage0 不 retain）。
            if (ty_is_list_ty(pt[i]) == 1 and name_in_list(wn, pn[i]) == 0 and
                    name_in_list(wa, pn[i]) == 1):
                stored = 0
            if stored == 1:
                out.append(i)
        i += 1
    return out


def emit_param_prolog(m: IrMod, f: IrFn) -> None:
    # stage0 inc_params：入口按形参序对每个堆形参发 `load.slot + pa_rc_inc`；
    # 只读形参这一对随后被 finalize_param_borrows 删除（只剩 load 的 vreg
    # 空洞），被写过的形参保留。两种形态各消耗一个 vreg，编号必须一致。
    f.param_slots = f.params
    i: int = 0
    while i < len(f.param_ty):
        if is_heap(f.param_ty[i]) == 1:
            if param_slot_stored(f, f.params[i]) == 1:
                lv: int = e_load_slot(m, f, f.params[i], f.param_ty[i])
                rc_inc(m, f, lv)
            else:
                fn_alloc(f)
        i += 1


def collect_global_names(stmts: list[Node], out: list[str]) -> None:
    # 函数体内的 global 声明：这些名字不得在局部提升（stage0 typecheck 的
    # hoist_globals 同口径）。本子集只用于把 global 名字从局部槽集合里排除。
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "LEAF" and st.head[0:7] == "Global ":
            j: int = 0
            while j < len(st.imp_names):
                nmg: str = st.imp_names[j]
                v: int = 0
                foundg: int = 0
                while v < len(out):
                    if out[v] == nmg:
                        foundg = 1
                    v += 1
                if foundg == 0:
                    out.append(nmg)
                j += 1
        elif k == "IF":
            j = 0
            while j < len(st.groups):
                if st.groups[j].label == "body:":
                    collect_global_names(st.groups[j].kids, out)
                j += 1
        elif k == "WHILE":
            collect_global_names(grp(st, "body:"), out)
            og: list[Node] = maybe_grp(st, "orelse:")
            if len(og) > 0:
                collect_global_names(og, out)
        elif k == "FOR":
            collect_global_names(grp(st, "body:"), out)
            og2: list[Node] = maybe_grp(st, "orelse:")
            if len(og2) > 0:
                collect_global_names(og2, out)
        elif k == "TRY":
            collect_global_names(grp(st, "body:"), out)
            j = 0
            while j < len(st.groups):
                if st.groups[j].label[0:7] == "except ":
                    collect_global_names(st.groups[j].kids, out)
                elif st.groups[j].label == "finally:":
                    collect_global_names(st.groups[j].kids, out)
                j += 1
            collect_global_names(st.elsebody, out)
        i += 1


def gen_range_call(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # stage0 lower/builtin/builtin_seq.cpp range() 的 -O0 指令序：
    #   start=const0 → 求值 arg0 → step=const1 → (2+ 参时 start/stop 轮换) →
    #   3 参时再求值 step；最后 pa_range_new(start, stop, step)（push_temp）。
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) < 1 or len(args) > 3:
        unsup("range() 参数个数")
    start: int = e_const_int(m, f, 0)
    stop: int = gen_expr(m, f, env, args[0])
    at0: str = expr_type(m, env, args[0])
    stop = coerce(m, f, stop, at0, IR_INT)
    step: int = e_const_int(m, f, 1)
    if len(args) >= 2:
        start = stop
        stop = gen_expr(m, f, env, args[1])
        at1: str = expr_type(m, env, args[1])
        stop = coerce(m, f, stop, at1, IR_INT)
    if len(args) == 3:
        step = gen_expr(m, f, env, args[2])
        at2: str = expr_type(m, env, args[2])
        step = coerce(m, f, step, at2, IR_INT)
    v: int = e_call_rt(m, f, "pa_range_new", "range[int]", [start, stop, step])
    rc_temp_push_borrowed(m, f, v)
    return v


def dict_get_ty(m: IrMod, env: Env, n: Node, bty: str) -> str:
    # stage0 method_containers.cpp dict.get：两参形态直接返回 dict 值类型
    # （DictGetOr）；单参返回可选 int | None，可选值类型下游未建模 → fail-closed。
    ad: list[Node] = maybe_grp(n, "args:")
    if len(ad) != 2:
        unsup("dict.get 单参（可选返回）未建模")
    return dict_val_ty(bty)


def gen_dict_get(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node, bty: str) -> int:
    # stage0 method_containers.cpp：recv 先求值，key/default 依次 coerce 到
    # dict 的键/值类型，pa_dict_get_or(recv, key, default)。
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 2:
        unsup("dict.get 单参（可选返回）未建模")
    kt: str = dict_key_ty(bty)
    vt: str = dict_val_ty(bty)
    base: int = gen_expr(m, f, env, fn0.kids[0])
    kty: str = expr_type(m, env, args[0])
    kv: int = gen_expr(m, f, env, args[0])
    kv = coerce(m, f, kv, kty, kt)
    dty: str = expr_type(m, env, args[1])
    dv: int = gen_expr(m, f, env, args[1])
    dv = coerce(m, f, dv, dty, vt)
    return e_call_rt(m, f, "pa_dict_get_or", vt, [base, kv, dv])
