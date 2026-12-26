# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_call_gen.py —— gen_call 完整调用降级。
# 顺序契约：lower_call_b.py → lower_call.py → lower_call_c.py → lower_call_gen.py → lower_call_a.py → lower_call2.py
# ── R43-SPLIT-HEADER 结束 ──
def gen_call(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    fk: list[Node] = grp(n, "func:")
    if len(fk) != 1:
        unsup("call func shape")
    fn0: Node = fk[0]
    r_special: int = _gen_call_special(m, f, env, n, fn0)
    if r_special != -2:
        return r_special
    cnm: str = head_args(fn0.head)
    r_resolve: int = _gen_call_name_resolve(m, f, env, n, fn0, cnm)
    if r_resolve != -2:
        return r_resolve
    r_core: int = _gen_call_builtin_core(m, f, env, n, cnm)
    if r_core != -2:
        return r_core
    r_cont: int = _gen_call_builtin_container(m, f, env, n, cnm)
    if r_cont != -2:
        return r_cont
    r_text: int = _gen_call_builtin_text(m, f, env, n, cnm)
    if r_text != -2:
        return r_text
    return gen_call_bound_name(m, f, env, n, fn0, cnm)
def _gen_call_special(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node) -> int:
    if is_name_expr(fn0):
        cbn0: str = head_args(fn0.head)
        if cbn0 == "sizeof" and struct_builtin_free(m, env, cbn0):
            return sizeof_call(m, f, env, n)
        if cbn0 == "addr" and struct_builtin_free(m, env, cbn0):
            return addr_call(m, f, env, n)
        if struct_find(m.semantic.c_imports, cbn0) >= 0 and fn_slot_find(f, cbn0) < 0 and gfind(m, cbn0) < 0:
            return struct_construct(m, f, env, n, cbn0)
    # @classmethod 里的 cls(...) —— 构造**运行期实际类**（子类也正确），
    # 不是声明类的静态构造（类接收者分支口径）。
    if env.class_receiver != "" and fn0.kind == "LEAF" and \
            fn0.head == "Name(" + env.class_receiver + ")":
        crt: str = env.tys[env.find(env.class_receiver)] if env.find(env.class_receiver) >= 0 else ""
        if crt.startswith("type["):
            cci: int = cls_find(m.imports, crt[5:len(crt) - 1])
            if cci >= 0:
                cmv: int = cm_ctor_gen(m, f, env, n, fn0, m.imports.registry.items[cci])
                if cmv >= 0:
                    return cmv
    # 模块类接收者上的 static/class 方法调用（fn0 = mod.Cls.m 或 C.m）：
    # 先于 instance_call_type/natcls_callee_gen，避免对 kcm.K 求值类对象。
    if is_attribute_expr(fn0):
        pcc_early: int = pymodcls_expr_class(m.imports, fn0.kids[0])
        if pcc_early >= 0:
            return pymodcls_method_call(m, f, env, n, fn0, pcc_early,
                                        fn0.head[11:len(fn0.head) - 1])
    # B13：类实例调用（r() / a[0]()）→ __call__ vcall（类名本身仍走构造）。
    bty_ic: str = instance_call_type(m, env, f, fn0)
    if bty_ic != "":
        return gen_instance_call_lower(m, f, env, n, fn0, m.imports.registry.items[cls_find(m.imports, bty_ic)])
    if is_attribute_expr(fn0):
        sattr0: str = c_struct_attr_name(m, fn0)
        if sattr0 != "" and struct_find(m.semantic.c_imports, sattr0) >= 0:
            return struct_construct(m, f, env, n, sattr0)
        cf_c: int = cabi_member(m, fn0, env, 1)
        if cf_c >= 0:
            return cabi_call(m, f, env, n, cf_c)
        # T-COV B04：itertools.chain.from_iterable（语法形态特判）。
        if it_is_fromiter(m.imports, fn0):
            return it_fromiter_gen(m, f, env, n)
        # 模块链：super().<m>(...) → 基类实现直接调用（stdlib/configparser）。
        if is_super_receiver(fn0.kids[0]):
            return gen_super_method_call(m, f, env, n, fn0)
        ncg: int = natcls_callee_gen(m, f, env, n, fn0)
        if ncg >= 0:
            return ncg

        # B13：类型名上的未绑定方法（int.from_bytes/float.fromhex/...）。
        tv0: str = type_attr_target(fn0)
        if tv0 != "":
            return gen_type_attr_call(m, f, env, n, tv0, fn0.head[11:len(fn0.head) - 1])
        # 网关：native 模块成员调用（math.sqrt/os.path.exists/net.bind/...）。
        mv: PyMemberRef = mod_resolve_attr(m.imports, fn0)
        if mv.kind == 1:
            return mod_call(m, f, env, n, mv.mod, mv.member)
        if mv.kind == 2:
            unsup("import " + mv.mod + " member " + mv.member +
                  " (模块成员表未建模)")
        # 纯 Python stdlib 源模块成员调用（模块编译管线：extern 全局
        # 函数值 + 间接 call，默认实参在调用点补 const）。
        pv: PyMemberRef = pymod_attr_resolve(m.imports, fn0)
        if pv.kind == 1:
            return pymod_call(m, f, env, n, pv.mod, pv.member, -1)
        if pv.kind == 2:
            unsup("import " + pv.mod + " member " + pv.member +
                  " 不可调用 (常量)")
        if pv.kind == 3:
            unsup("import " + pv.mod + " member " + pv.member +
                  " (模块成员表未建模)")
        if pv.kind == 4:
            # 模块类构造（extern ctor 全局 + 间接 call + def_heap 口径）。
            return pymodcls_construct(m, f, env, n, pv.mod, pv.member)
        if pv.kind == 5:
            # T-COV B04：itertools 原生成员（rt 直调，lower_itertools）。
            if pv.mod == "functools":
                return ft_gen(m, f, env, n, pv.member)
            return it_gen(m, f, env, n, pv.member)
        attr: str = fn0.head[11:len(fn0.head) - 1]
        if is_sys_mod(fn0.kids[0]):
            if attr == "exit":
                return gen_sys_exit(m, f, env, n)
            unsup("sys." + attr + "()")
        if is_time_mod(fn0.kids[0]):
            if attr == "perf_counter":
                return gen_time_perf_counter(m, f, env, n)
            unsup("time." + attr + "()")
        # B02：Optional[T] 接收者的方法分派按内层 T（值面窄化口径）。
        bty4: str = ty_opt_strip(expr_type(m, env, fn0.kids[0]))
        if bty4 == "dylib":
            handle: int = gen_expr(m, f, env, fn0.kids[0])
            return lazy_invoke(m, f, env, n, attr, handle)
        if bty4 == "complex" and attr == "conjugate":
            if len(maybe_grp(n, "args:")) != 0 or call_has_keywords(n) == 1:
                unsup("conjugate takes no arguments")
            zrecv: int = gen_expr(m, f, env, fn0.kids[0])
            zconj: int = e_call_rt(m, f, "pa_complex_conj", "complex", [zrecv])
            rc_temp_push(m, f, zconj)
            return zconj
        if bty4[0:5] == "chan[":
            return vt_method(m, f, env, n, fn0.kids[0], bty4, attr)
        # B06：类对象值接收者（type[C]）按类接收者分派（
        # 类对象分支：ot = ot->sub[0] 后走类方法路径）。
        if bty4[0:5] == "type[" and len(bty4) > 6 and bty4[len(bty4) - 1] == "]":
            bty4 = bty4[5:len(bty4) - 1]
        # 只接管已建模的 Task/Future 方法，不截获其它类的同名方法。
        attr_cf: str = fn0.head[11:len(fn0.head) - 1]
        if tf_attr_ok(attr_cf, False):
            if ty_is_task_ty(bty4):
                return gen_task_future_method(m, f, env, n, fn0, True)
            if ty_is_future_ty(bty4):
                return gen_task_future_method(m, f, env, n, fn0, False)
        if bty4 == IR_FILE:
            if attr == "write":
                return gen_file_write(m, f, env, n, fn0)
            if attr in ("read", "readline", "readlines"):
                return gen_file_read(m, f, env, n, fn0, attr)
            if attr in ("close", "flush"):
                return gen_file_close(m, f, env, n, fn0, attr)
            return gen_file_misc(m, f, env, n, fn0, attr)
        if bty4 == "bytes" and attr == "decode":
            return gen_bytes_decode_call(m, f, env, n, fn0)
        if bty4 == "bytes":
            # bytes.startswith/endswith(tuple) —— 运行期 op 42/43 直接读取
            # 与 list 同布局的 tuple；静态元素必须是 bytes（空/变长 tuple 允许）。
            bargs8: list[Node] = maybe_grp(n, "args:")
            if ((attr in ("startswith", "endswith")) and len(bargs8) == 1 and
                    ty_is_tuple_ty(ty_opt_strip(expr_type(m, env, bargs8[0]))) == 1):
                btup8: str = ty_opt_strip(expr_type(m, env, bargs8[0]))
                if btup8 == "tuple":
                    unsup("bytes." + attr + " untyped tuple argument")
                betys8: list[str] = m.semantic.types.tuple_elements(btup8)
                ib8: int = 0
                while ib8 < len(betys8):
                    if betys8[ib8] != "..." and betys8[ib8] != "bytes":
                        unsup("bytes." + attr + " tuple element type " + betys8[ib8])
                    ib8 += 1
                bop8: int = 42
                if attr == "endswith":
                    bop8 = 43
                brev8: int = gen_expr(m, f, env, fn0.kids[0])
                btv8: int = gen_expr(m, f, env, bargs8[0])
                return emit_bytes_method(m, f, brev8, bop8, IR_BOOL, btv8, -1, -1)
            # T-COV B14：bytes 方法面（实现见 lower_call2.gen_bytes_method_call）。
            return gen_bytes_method_call(m, f, env, n, fn0, attr)
        if bty4 == IR_STR and attr == "encode":
            return gen_str_encode_call(m, f, env, n, fn0)
        ci4: int = cls_find(m.imports, bty4)
        if ci4 >= 0:
            return gen_cls_method_call(m, f, env, n, fn0, m.imports.registry.items[ci4], attr)
        if m.semantic.types.dict_key(bty4) != "" and attr == "get":
            return gen_dict_get(m, f, env, n, fn0, bty4)
        pci4: int = pymodcls_by_ty(m.imports, bty4)
        if pci4 >= 0:
            # 模块类实例方法（vcall 槽来自模块方法表）。
            return pymodcls_method_call(m, f, env, n, fn0, pci4, attr)
        # T-COV B04：原生模块类实例方法（rt 直调 + 数据表签名）。
        if natcls_by_ty(natcls_strip_opt(bty4)) >= 0:
            return natcls_meth_gen(m, f, env, n, fn0, bty4, attr)
        if attr == "append":
            bty2: str = expr_type(m, env, fn0.kids[0])
            et2: str = container_elem_ty_unk(m.imports, bty2)
            if et2 == "":
                unsup("append on " + bty2)
            lk2: int = seq_list_kind(m.imports, bty2)
            if lk2 < 0:
                unsup("append on " + bty2)
            args3: list[Node] = maybe_grp(n, "args:")
            base2: int = eval_before_args(m, f, env, fn0.kids[0], args3, 0)
            if len(args3) != 1:
                unsup("append argument count")
            # 空容器实参按目标元素类型定型（ds.append({})：期望类型来自
            # list[dict[...]] 的元素域，从调用点参数类型拿到）。
            exp2: str = m.expect
            m.expect = et2
            av2: int = gen_expr(m, f, env, args3[0])
            at2: str = expr_type(m, env, args3[0])
            m.expect = exp2
            # 显式标注的 list（局部/全局/字段）append 元素边界：即使在
            # 表达式上下文也先做跨域预检；未标注/推断容器保持原口径。
            if et2 != "unknown" and at2 != IR_NONE:
                recv2: Node = fn0.kids[0]
                declared2: bool = False
                if is_name_expr(recv2):
                    declared2 = name_declared_ann(m, f, env, head_args(recv2.head))
                elif is_attribute_expr(recv2) and len(recv2.kids) == 1:
                    attr2: str = recv2.head[11:len(recv2.head) - 1]
                    bt02: str = expr_type(m, env, recv2.kids[0])
                    ci2: int = cls_find(m.imports, ty_opt_strip(bt02))
                    if ci2 >= 0 and cls_field_find(m.imports.registry.items[ci2], attr2) >= 0:
                        declared2 = cls_field_annotated(m.imports, ci2, attr2) == 1
                if declared2:
                    check_list_actual(m, f, env, args3[0], at2, et2)
                    decl_cross_guard(at2, et2, "list.append")
            at2e: str = at2
            if et2 == "unknown" and at2 == IR_FLOAT:
                # coerce(float, unknown)：CPYFLOAT 装箱（临时栈 unknown 口径）。
                av2 = e_call_rt(m, f, "pa_any_from_f64", "unknown", [av2])
                rc_temp_push_unknown(m, f, av2)
                fresh_add(f, av2)
                at2e = "unknown"
            else:
                av2 = coerce(m, f, av2, at2, et2)
                # 写入种类取转换后的寄存器类型：int 转 float 后按浮点写入，
                # 其余（含 int/heap→unknown）保持源类型（unknown 只对 float 装箱）。
                at2e = at2
                if at2 == IR_INT and et2 == IR_FLOAT:
                    at2e = IR_FLOAT
            owned2: int = take_owned_fresh(m, f, av2, et2, at2e)
            store_list_elem_pa(m, f, base2, bty2, av2, at2e, owned2)
            e_call_rt_void(m, f, "pa_list_append",
                           [base2, av2, e_const_int(m, f, heap_arg_of(m.imports, et2))])
            return e_const_none(m, f)
        return gen_method_call(m, f, env, n, fn0, attr)
    if not is_name_expr(fn0):
        # cov-class：类泛型下标构造 `C[int](...)`（类型参数擦除后仍构造）。
        if fn0.kind == "BIN" and fn0.head == "Subscript" and len(fn0.kids) == 2:
            if is_name_expr(fn0.kids[0]):
                gcn: str = head_args(fn0.kids[0].head)
                if cls_find(m.imports, gcn) >= 0:
                    return gen_construct(m, f, env, m.imports.registry.items[cls_find(m.imports, gcn)], n)
            receiver_ci: int = pymodcls_by_ty(m.imports, expr_type(m, env, fn0))
            if receiver_ci >= 0:
                return pymodcls_instance_call(m, f, env, n, fn0, receiver_ci)
        indirect_ty: str = chained_call_type(m, env, fn0)
        if indirect_ty != "":
            return call_hook_value(m, f, env, n, fn0, indirect_ty)
        if expr_type(m, env, fn0) == "unknown":
            # 未知签名的链式调用值（functools.update_wrapper(x, y)(...)）
            # → 调用降级的通用动态调用路径。
            return gen_dyn_unknown_call(m, f, env, n, fn0)
        unsup("indirect call: " + fn0.head + " at " + str(n.line) + " of " + expr_type(m, env, fn0))
    return -2

def _gen_call_name_resolve(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node, cnm: str) -> int:
    if fn_slot_find(f, cnm) >= 0 or gfind(m, cnm) >= 0:
        bty_call: str = expr_type(m, env, fn0)
        pci_call: int = pymodcls_by_ty(m.imports, bty_call)
        if pci_call >= 0:
            # cover1：from <模块> import <类> 的绑定名调用是**构造**（类别名），
            # 不是实例调用；此前把 `from io import BytesIO` 后的 BytesIO() 当成
            # 实例 __call__ 拒绝。局部槽同名（遮蔽）仍按实例调用。
            is_cls_bind: bool = False
            if fn_slot_find(f, cnm) < 0:
                frx: PySymbolBinding = pymod_from_row(m.imports, cnm)
                if frx.kind == 3:
                    is_cls_bind = True
            if not is_cls_bind:
                return pymodcls_instance_call(m, f, env, n, fn0, pci_call)
            # 类别名绑定是**构造**（导入构造）：构造点
            # 发射 extern ctor 符号 + 间接 call，不是实例 __call__。
            return pymodcls_construct(m, f, env, n, frx.mod, frx.member)
    # T-COV B04：from itertools import <原生成员> 之后的名字调用。
    if it_imp_find(m.imports, cnm):
        return it_gen(m, f, env, n, it_imp_member(m.imports, cnm))
    # from functools import <原生成员> 之后的名字调用。
    if ft_imp_find(m.imports, cnm):
        return ft_imp_gen(m, f, env, n, cnm)
    ngi: int = natcls_imp_gen(m, f, env, n, cnm)
    if ngi >= 0:
        return ngi
    # 网关：from <native> import <fn> 之后的名字调用。
    native_call: PyMemberRef = mod_resolve_call_name(m.imports, cnm)
    if native_call.kind == 1:
        return mod_call(m, f, env, n, native_call.mod, native_call.member)
    # issubclass 常量折叠（模块类继承链）。
    if cnm == "issubclass" and builtin_name_free(m, f, cnm):
        return gen_issubclass(m, f, env, n)
    # from <纯 Python 模块> import <fn|cls> 之后的名字调用。
    fr: PySymbolBinding = pymod_from_row(m.imports, cnm)
    if fr.kind > 0 and not (fr.mod == "typing" and cls_find(m.imports, cnm) >= 0):
        fkf: int = fr.kind
        if fkf == 1:
            return pymod_call_bound(m, f, env, n, fr)
        if fkf == 3:
            return pymodcls_construct(m, f, env, n, fr.mod, fr.member)
        unsup("from-import " + cnm + " 不可调用 (常量)")
    if cls_find(m.imports, cnm) >= 0:
        eci3: int = cls_find(m.imports, cnm)
        if m.imports.registry.items[eci3].is_enum == 1:
            # 枚举类按值构造 `Color(2)`：逐成员比 value，命中返回成员对象。
            return enum_construct(m, f, env, m.imports.registry.items[eci3], n)
        return gen_construct(m, f, env, m.imports.registry.items[eci3], n)
    # B06：类对象值当构造器（静态类型 type[C]）——仍是原类直接构造
    # （类对象分支：静态类型已知，直接 obj.new）。
    if is_name_expr(fn0):
        bty_cv0: str = ""
        gvi: int = gfind(m, cnm)
        if gvi >= 0:
            bty_cv0 = m.globals_t[gvi]
        svi: int = fn_slot_find(f, cnm)
        if svi >= 0:
            bty_cv0 = f.slot_ty[svi]
        if bty_cv0[0:5] == "type[" and len(bty_cv0) > 6 and bty_cv0[len(bty_cv0) - 1] == "]":
            cnv0: str = bty_cv0[5:len(bty_cv0) - 1]
            if flat_exception_type(m.imports, cnv0):
                return gen_exc_class_value_ctor(m, f, env, n, cnv0)
            pci_cv0: int = pymodcls_by_ty(m.imports, cnv0)
            if pci_cv0 >= 0:
                return pymodcls_construct(m, f, env, n, m.imports.layouts[pci_cv0].mod, m.imports.layouts[pci_cv0].name)
            if cls_find(m.imports, cnv0) >= 0:
                return gen_construct(m, f, env, m.imports.registry.items[cls_find(m.imports, cnv0)], n)
    # 用户函数/全局/局部绑定遮蔽同名内建：用户绑定优先于内建降级。
    if user_name_bound(m, f, env, cnm):
        return gen_call_bound_name(m, f, env, n, fn0, cnm)
    return -2

def _gen_call_builtin_core(m: IrMod, f: IrFn, env: Env, n: Node, cnm: str) -> int:
    if cnm == "open":
        return gen_open(m, f, env, n)
    if cnm in ("make_chan", "join", "sleep"):
        if builtin_name_free(m, f, cnm):
            return vt_builtin(m, f, env, n, cnm)
    if cnm == "print":
        return gen_print(m, f, env, n)
    if cnm == "input" and builtin_name_free(m, f, cnm):
        return gen_input_call(m, f, env, n)
    if cnm == "range" and builtin_name_free(m, f, cnm):
        return gen_range_call(m, f, env, n)
    if cnm == "slice" and builtin_name_free(m, f, cnm):
        asl: list[Node] = maybe_grp(n, "args:")
        if call_has_keywords(n) != 0 or len(asl) < 1 or len(asl) > 3:
            unsup("slice() argument shape")
        avals: list[int] = []
        si: int = 0
        if m.policy.dynamic_values:
            while si < len(asl):
                saty: str = expr_type(m, env, asl[si])
                sav: int = gen_expr(m, f, env, asl[si])
                avals.append(coerce(m, f, sav, saty, "int | None"))
                si += 1
            if len(avals) == 1:
                sln0: int = e_call_rt(m, f, "pa_dyn_none", "int | None", [])
                sln2: int = e_call_rt(m, f, "pa_dyn_none", "int | None", [])
                avals = [sln0, avals[0], sln2]
            elif len(avals) == 2:
                avals.append(e_call_rt(m, f, "pa_dyn_none", "int | None", []))
        else:
            while si < len(asl):
                saty = expr_type(m, env, asl[si])
                sav = gen_expr(m, f, env, asl[si])
                avals.append(coerce(m, f, sav, saty, IR_INT))
                si += 1
            while si < 3:
                avals.append(e_const_int(m, f, INT64_MIN_V))
                si += 1
        svl: int = e_call_rt(m, f, "pa_slice_new", "slice", avals)
        rc_temp_push_borrowed(m, f, svl)
        return svl
    if cnm == "type":
        # R-COV：type(e)（异常分支）：pa_exc_value_type_name + mov。
        argst: list[Node] = maybe_grp(n, "args:")
        if len(argst) != 1:
            unsup("type argument count")
        tty: str = expr_type(m, env, argst[0])
        if is_exc_value_ty(m.imports, tty):
            evt: int = gen_expr(m, f, env, argst[0])
            stv: int = e_call_rt(m, f, "pa_exc_value_type_name", IR_STR, [evt])
            rc_temp_push(m, f, stv)
            return e_mov(m, f, stv, "type")
        # B13：非异常值 → const.str(类型名) + mov；动态值/类实例走
        # 运行期 pa_any_type_name（返回类型名串）。
        tnv: str = ty_tag_name(tty)
        if tnv == "":
            if tty == "":
                unsup("type() on " + tty)
            avt: int = gen_expr(m, f, env, argst[0])
            stv2: int = e_call_rt(m, f, "pa_any_type_name", IR_STR, [avt])
            rc_temp_push_borrowed(m, f, stv2)
            return e_mov(m, f, stv2, "type")
        gen_expr(m, f, env, argst[0])
        return gen_type_value(m, f, tnv)
    if cnm == "len_bytes":
        # len_bytes(str/bytes) → pa_len_bytes（UTF-8 字节数，O(1)）。
        args4b: list[Node] = maybe_grp(n, "args:")
        if len(args4b) != 1:
            unsup("len_bytes argument count")
        lty4: str = expr_type(m, env, args4b[0])
        if lty4 != IR_STR and lty4 != "bytes":
            unsup("len_bytes on " + lty4)
        lv4: int = gen_expr(m, f, env, args4b[0])
        return e_call_rt(m, f, "pa_len_bytes", IR_INT, [lv4])
    if cnm in ("complex", "buffer", "buffer_i32", "buffer_f32"):
        return gen_numeric_constructor(m, f, env, n, cnm)
    if cnm == "len":
        args4: list[Node] = maybe_grp(n, "args:")
        if len(args4) != 1:
            unsup("len argument count")
        lty: str = ty_opt_strip(expr_type(m, env, args4[0]))  # B02
        imported: int = pymodcls_expr_class(m.imports, args4[0])
        if imported >= 0 and m.imports.layouts[imported].is_enum == 1:
            return e_const_int(m, f, len(m.imports.layouts[imported].members))
        eci: int = enum_cls_of_ty(m.imports, lty)
        if eci >= 0:
            # len(枚举类对象) = 成员个数（len 内建的
            # enum_cls_obj 分支：类名/类对象属性没有副作用，不求值）。
            return e_const_int(m, f, len(m.imports.registry.items[eci].enum_members))
        eci_m: int = pymodcls_enum_of_class_ty(m.imports, lty)
        if eci_m >= 0:
            return e_const_int(m, f, len(m.imports.layouts[eci_m].members))
        if lty in ("buffer[float]", "buffer[int]"):
            return e_call_rt(m, f, "pa_buffer_len", IR_INT, [gen_expr(m, f, env, args4[0])])
        if ty_is_cls(m.imports, lty) or pymodcls_is_ty(m.imports, lty):
            # len(类实例) → dunder __len__ 的 vcall（len 内建的
            # 类分支；返回类型必须是数值域，堆返回未建模 → fail-closed）。
            if not iter_m_total(m.imports, lty, "__len__", 0):
                unsup("len on " + lty)
            rty4: str = iter_m_ret(m.imports, lty, "__len__")
            if is_heap(m.imports, rty4) == 1:
                unsup("__len__ return type " + rty4)
            rv4: int = gen_expr(m, f, env, args4[0])
            return e_vcall(m, f, iter_m_slot(m.imports, lty, "__len__"), rty4, [rv4])
        # cover1：list[unknown]（通用可迭代列表 / 生成器物化）也有 len。
        # T-COV B04：range/deque 的 len 走 rt 直调（pa_range_len/pa_deque_len）。
        if ty_is_range_ty(lty) or lty == "collections.deque":
            return seq_len_gen(m, f, env, args4[0], lty)
        # T-COV cov-unk：unknown 上的 len 不许按 list 布局硬解引用
        # （通用长度分支：运行期探堆标记 + kind 分派，
        # 非容器抛 TypeError）。
        if lty == "unknown":
            lvu0: int = gen_expr(m, f, env, args4[0])
            return e_call_rt(m, f, "pa_any_len", IR_INT, [lvu0])
        # time.struct_time 运行期是 9 个 int 的 list（len = 9）。
        if (lty != IR_STR and ty_is_list_ty(lty) == 0 and not lty.startswith("dict[") and
                lty != "bytes" and ty_is_tuple_ty(lty) == 0 and not ty_is_set_ty(lty) and
                lty != IR_STRUCT_TIME):
            unsup("len on " + lty)
        lv: int = gen_expr(m, f, env, args4[0])
        return e_len(m, f, lv)
    if cnm in ("anext", "aiter"):
        async_args: list[Node] = maybe_grp(n, "args:")
        if cnm == "anext" and len(async_args) == 2 and call_has_keywords(n) == 0:
            source_ty: str = expr_type(m, env, async_args[0])
            if ty_is_asyncgen(source_ty):
                source_v: int = eval_before_args(m, f, env, async_args[0], async_args, 1)
                default_v: int = gen_expr(m, f, env, async_args[1])
                default_v = coerce(m, f, default_v, expr_type(m, env, async_args[1]), "unknown")
                flags_v: int = e_const_int(m, f, dynamic_scalar_flags(asyncgen_inner(source_ty)))
                driver_v: int = e_call_rt(m, f, "pa_asyncgen_anext_default", mk_coro_ty("unknown"),
                                          [source_v, default_v, flags_v])
                rc_temp_push(m, f, driver_v)
                return driver_v
        if len(async_args) == 1 and call_has_keywords(n) == 0:
            async_ty: str = expr_type(m, env, async_args[0])
            if ty_is_asyncgen(async_ty):
                av_async: int = gen_expr(m, f, env, async_args[0])
                if cnm == "aiter":
                    return av_async
                co_async: int = e_call_rt(m, f, "pa_asyncgen_anext", aiter_meth_ty(async_ty, "__anext__"), [av_async])
                rc_temp_push(m, f, co_async)
                return co_async
    if cnm == "iter":
        # iter(x)：类实例 → dunder __iter__ 的
        # vcall（def_heap：堆返回进临时栈）；内建容器/unknown → 原值直通。
        argsi: list[Node] = maybe_grp(n, "args:")
        if len(argsi) != 1:
            unsup("iter argument count")
        itx: str = expr_type(m, env, argsi[0])
        if ty_is_generator_ty(itx) == 1:
            return gen_expr(m, f, env, argsi[0])
        ik: int = builtin_iter_kind(itx)
        if m.policy.iterator_protocol and ik >= 0:
            source: int = gen_expr(m, f, env, argsi[0])
            it_ty: str = builtin_iter_type(m.imports, itx)
            elem_it: str = generator_elem_ty(it_ty)
            if ty_is_tuple_ty(itx) == 1:
                source = tuple_iteration_source(m, f, source, itx, elem_it)
            own_it: int = 4 if elem_it == IR_FLOAT else own_kind_of(m.imports, elem_it)
            it_obj: int = e_call_rt(m, f, "pa_builtin_iter", it_ty,
                [source, e_const_int(m, f, ik), e_const_int(m, f, own_it)])
            rc_temp_push(m, f, it_obj)
            return it_obj
        if ty_is_cls(m.imports, itx) or pymodcls_is_ty(m.imports, itx):
            if not iter_m_total(m.imports, itx, "__iter__", 0):
                unsup("iter() of " + itx + " (no usable __iter__)")
            rix: str = iter_m_ret(m.imports, itx, "__iter__")
            seqi: int = gen_expr(m, f, env, argsi[0])
            rvi: int = e_vcall(m, f, iter_m_slot(m.imports, itx, "__iter__"), rix, [seqi])
            if is_heap(m.imports, rix) == 1:
                rc_temp_push(m, f, rvi)
            return rvi
        if (itx == IR_STR or ty_is_list_ty(itx) == 1 or ty_is_tuple_ty(itx) == 1 or
                ty_is_dict_ty(itx) or itx == "bytes" or itx == "unknown"):
            return gen_expr(m, f, env, argsi[0])
        unsup("iter() of " + itx)
    if cnm == "next":
        # next(x)（类迭代器分支）：直接 vcall
        # __next__，StopIteration 自然向外传播；堆返回进临时栈（push_temp）。
        argsn: list[Node] = maybe_grp(n, "args:")
        if len(argsn) == 2:
            elem_n: str = generator_elem_ty(expr_type(m, env, argsn[0]))
            if elem_n != "":
                return gen_next_default(m, f, env, argsn, elem_n)
            custom_ty: str = expr_type(m, env, argsn[0])
            custom_next_type(m, env, argsn, custom_ty)
            return custom_next_default(m, f, env, argsn, custom_ty)
        if len(argsn) != 1:
            unsup("next argument count")
        gtn: str = expr_type(m, env, argsn[0])
        if generator_elem_ty(gtn) != "": return gen_next_v(m, f, env, argsn[0])
        if ty_is_cls(m.imports, gtn) or pymodcls_is_ty(m.imports, gtn):
            if not iter_m_total(m.imports, gtn, "__next__", 0):
                unsup("next() on " + gtn + " (no usable __next__)")
            etn: str = iter_m_ret(m.imports, gtn, "__next__")
            objn: int = gen_expr(m, f, env, argsn[0])
            rvn: int = e_vcall(m, f, iter_m_slot(m.imports, gtn, "__next__"), etn, [objn])
            if is_heap(m.imports, etn) == 1:
                rc_temp_push_borrowed(m, f, rvn)
            return rvn
        unsup("next() on " + gtn)
    if cnm == "int":
        args9: list[Node] = maybe_grp(n, "args:")
        if len(args9) == 2:
            # int(str, base) → pa_str_to_i64(s, base)；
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
            # int(str) → pa_str_to_i64(s, 10)。
            av9s: int = gen_expr(m, f, env, args9[0])
            base9: int = e_const_int(m, f, 10)
            return e_call_rt(m, f, "pa_str_to_i64", IR_INT, [av9s, base9])
        if at9 == "big":
            # int(big) 是恒等（big 类型原样返回）。
            return gen_expr(m, f, env, args9[0])
        # 模块链：int(unknown) → pa_any_to_i64（unknown 转 int 解盒；
        # stdlib/struct.py 的 int(code)）。
        if at9 in ("unknown", ""):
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
        if dunder_unary_ret(m.imports, "__float__", at10) == IR_FLOAT:
            return gen_dunder_unary_named(m, f, env, args10[0], at10, "__float__")
        if at10 == IR_STR:
            # float(str) → pa_str_to_f64(s)（返回值在 %xmm0）。
            av10s: int = gen_expr(m, f, env, args10[0])
            return e_call_rt(m, f, "pa_str_to_f64", IR_FLOAT, [av10s])
        if at10 == "big":
            av10b: int = gen_expr(m, f, env, args10[0])
            return e_call_rt(m, f, "pa_big_to_f64", IR_FLOAT, [av10b])
        if is_fixed_wide_ty(at10):
            # B17：定宽整数（u64 等）→ float（类型转换的
            # is_fixed_int(from) 分支发 Convert）。
            av10w: int = gen_expr(m, f, env, args10[0])
            return explicit_convert(m, f, av10w, at10, IR_FLOAT)
        if (at10 != IR_INT and at10 != IR_BOOL and at10 != IR_FLOAT and
                at10 != "" and ty_union_domain(at10) == 0):
            unsup("float() on " + at10)
        av10: int = gen_expr(m, f, env, args10[0])
        # isinstance 可窄化流类型，但联合槽仍含动态装箱值。按实际表示解盒。
        if ty_union_domain(fn_vty(f, av10)) == 1 or at10 == "":
            return e_call_rt(m, f, "pa_any_to_f64", IR_FLOAT, [av10])
        if at10 == IR_FLOAT:
            return av10
        return explicit_convert(m, f, av10, at10, IR_FLOAT)
    if cnm == "cast_u64":
        argsc64: list[Node] = maybe_grp(n, "args:")
        if len(argsc64) != 1:
            unsup("cast_u64 argument count")
        atc64: str = expr_type(m, env, argsc64[0])
        if ty_union_domain(atc64) == 1:
            return gen_cast_call(m, f, env, n, cnm)
        if atc64 != IR_INT and atc64 != IR_BOOL and not is_fixed_wide_ty(atc64):
            unsup("cast_u64(" + atc64 + ")")
        avc64: int = gen_expr(m, f, env, argsc64[0])
        return explicit_convert(m, f, avc64, atc64, "u64")
    if cnm == "cast_i64":
        # G1：内建调用降级的 cast_* 一视同仁走类型转换；
        # 这里补符号版：int/bool/u64/float → int 全部是显式 convert
        # （int→int 无指令，同）。
        argsi64: list[Node] = maybe_grp(n, "args:")
        if len(argsi64) != 1:
            unsup("cast_i64 argument count")
        ati64: str = expr_type(m, env, argsi64[0])
        if ty_union_domain(ati64) == 1:
            return gen_cast_call(m, f, env, n, cnm)
        if ati64 == "big":
            # 大整数转 int64 使用 pa_big_to_i64。
            avi64b: int = gen_expr(m, f, env, argsi64[0])
            return coerce(m, f, avi64b, "big", IR_INT)
        if ati64 != IR_INT and ati64 != IR_BOOL and not is_fixed_wide_ty(ati64) and ati64 != IR_FLOAT:
            unsup("cast_i64(" + ati64 + ")")
        avi64: int = gen_expr(m, f, env, argsi64[0])
        return explicit_convert(m, f, avi64, ati64, IR_INT)
    if cnm == "bytes":
        return gen_bytes_builtin_call(m, f, env, n)
    return -2

def _gen_call_builtin_container(m: IrMod, f: IrFn, env: Env, n: Node, cnm: str) -> int:
    if cnm == "list":
        argsl: list[Node] = maybe_grp(n, "args:")
        if not argsl:
            return gen_empty_list_call(m, f, n)
        if len(argsl) != 1:
            unsup("list argument count")
        atl: str = expr_type(m, env, argsl[0])
        if ty_is_tuple_ty(atl) == 1:
            seq_l: int = gen_expr(m, f, env, argsl[0])
            elt_l: str = tuple_iter_elem_ty(m.imports, atl)
            boxed_l: int = tuple_iteration_source(m, f, seq_l, atl, elt_l)
            if boxed_l != seq_l:
                return boxed_l
            copy_l: int = e_call_rt(m, f, "pa_list_copy", "list[" + elt_l + "]", [seq_l])
            rc_temp_push_borrowed(m, f, copy_l)
            return copy_l
        ecil: int = enum_cls_of_ty(m.imports, atl)
        if ecil >= 0:
            # list(枚举类对象) = 成员表（容器内建的
            # enum 类对象分支：物化成员表后按 list 处理）。
            return enum_member_list(m, f, m.imports.registry.items[ecil])
        ecil_m: int = pymodcls_enum_of_class_ty(m.imports, atl)
        if ecil_m >= 0:
            return pymodcls_enum_member_list(m, f, ecil_m)
        # 模块链：list(unknown) → 运行期按种类物化 pa_any_iter_list
        # （容器内建的通用可迭代列表分支；stdlib/difflib.py）。
        if atl == "unknown":
            au0: int = gen_expr(m, f, env, argsl[0])
            rl0: int = e_call_rt(m, f, "pa_any_iter_list", "list[unknown]", [au0])
            rc_temp_push_borrowed(m, f, rl0)
            # Iteration may borrow the original list. The list constructor
            # must create an independent shallow copy, even for unknown x.
            if m.policy.owned_temporaries:
                fresh: int = e_call_rt(m, f, "pa_list_copy", "list[unknown]", [rl0])
                rc_temp_push_borrowed(m, f, fresh)
                return fresh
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
        if ty_is_range_ty(atl) or atl == "collections.deque":
            # 序列内建 list(range)/list(deque)：物化（+range 再拷贝）。
            return builtin_list_seq(m, f, env, argsl[0], atl)
        if ty_is_set_ty(atl):
            # T-COV B14：list(set) —— 序列物化的 Set 分支
            # （pa_dict_keys 按插入序物化，新 list 进临时栈）。
            avl3: int = gen_expr(m, f, env, argsl[0])
            etl3: str = m.semantic.types.set_element(atl)
            rvl3: int = e_call_rt(m, f, "pa_dict_keys", "list[" + etl3 + "]", [avl3])
            rc_temp_push_borrowed(m, f, rvl3)
            return rvl3
        # cover1：list(类实例)（__iter__ 返回生成器）→
        # user_iter_to_list_v 的物化路径（pa_gen_next_opt 逐元素收进新列表）。
        ult: str = user_iter_list_ty(m.imports, atl)
        if ult != "":
            return user_iter_to_list(m, f, env, argsl[0], atl)
        # 经典 __iter__/__next__ 协议使用独立异常边收集器，不改变其它
        # 消费方仍使用的生成器/共享 seq_as_list 行为。
        if classic_iter_elem_ty(m.imports, atl) != "":
            return user_class_iter_to_list(m, f, env, argsl[0], atl)
        if generator_elem_ty(atl) != "": return gen_to_list_v(m, f, env, argsl[0])
        if atl == "bytes":
            # T-COV B05：list(bytes) → pa_bytes_to_list 物化 list[int]。
            avlb: int = gen_expr(m, f, env, argsl[0])
            rvlb: int = e_call_rt(m, f, "pa_bytes_to_list", "list[int]", [avlb])
            rc_temp_push_borrowed(m, f, rvlb)
            return rvlb
        unsup("list(" + atl + ")")
    # T-COV：dict()/dict(d)（dict 内建）。空实参 = 空 dict 字面量
    # 同形的 pa_dict_new（key_kind/own_kind 由类型定）；dict(d) = pa_dict_copy
    # （结果类型沿用实参；堆值进临时栈，写槽时 retain，与 dict 字面量同口径）。
    if cnm == "dict":
        # cov-set：dict()/dict(d)/dict(pairs)/dict(**kwargs)（实现见 lower_set.py）。
        return gen_builtin_dict_call(m, f, env, n)
    # T-COV：内建 divmod(a, b)（int/bool 域与 big 域；见 lower_op）。
    if cnm == "divmod":
        return gen_builtin_divmod(m, f, env, n)
    # T-COV：内建 isinstance（静态类型可判定 → const bool；见 lower_op）。
    if cnm == "dir" and builtin_name_free(m, f, cnm):
        return gen_static_dir(m, f, env, n)
    if cnm == "callable" and builtin_name_free(m, f, cnm):
        ca: list[Node] = maybe_grp(n, "args:")
        if len(ca) != 1 or call_has_keywords(n) == 1:
            unsup("callable arguments")
        target: Node = ca[0]
        if is_name_expr(target):
            sym: str = head_args(target.head)
            if sym in ["abs", "len", "print", "sum", "max", "min", "bool", "int", "str", "range"]:
                if builtin_name_free(m, f, sym):
                    return e_const_bool(m, f, 1)
        arg_ty: str = expr_type(m, env, target)
        gen_expr(m, f, env, target)
        if arg_ty.startswith("func(") or arg_ty.startswith("type["):
            return e_const_bool(m, f, 1)
        if arg_ty == IR_INT or arg_ty == IR_FLOAT or arg_ty == IR_BOOL or arg_ty == IR_STR:
            return e_const_bool(m, f, 0)
        unsup("callable on " + arg_ty)
    if cnm == "isinstance":
        return gen_builtin_isinstance(m, f, env, n)
    return -2

def _gen_call_builtin_text(m: IrMod, f: IrFn, env: Env, n: Node, cnm: str) -> int:
    if cnm == "str":
        args11: list[Node] = maybe_grp(n, "args:")
        if len(args11) != 1:
            unsup("str argument count")
        at11: str = expr_type(m, env, args11[0])
        if at11 == IR_EXC or at11 == IR_EXC_OPT or is_exc_name(at11):
            # str(异常值) → pa_exc_value_str（类型转换
            # Exception→Str 的分支）。call.rt 新堆串 + 临时栈（借用口径：
            # 写槽时走 rc_inc，不是 take）。
            av11e: int = gen_expr(m, f, env, args11[0])
            r11e: int = e_call_rt(m, f, "pa_exc_value_str", IR_STR, [av11e])
            rc_temp_push_borrowed(m, f, r11e)
            return r11e
        if at11 == "big":
            # 类型转换 Big→Str：pa_big_str（新堆串 + 临时栈）。
            av11b: int = gen_expr(m, f, env, args11[0])
            r11b: int = e_call_rt(m, f, "pa_big_str", IR_STR, [av11b])
            rc_temp_push(m, f, r11b)
            return r11b
        if at11 == "type":
            return builtin_type_repr(m, f, gen_expr(m, f, env, args11[0]))
        if at11.startswith("type["):
            # B06：str(类对象) = pa_class_repr（类型转换类对象分支）。
            av11c: int = gen_expr(m, f, env, args11[0])
            r11c: int = e_call_rt(m, f, "pa_class_repr", IR_STR, [av11c])
            rc_temp_push_borrowed(m, f, r11c)
            return r11c
        if pymodcls_by_ty(m.imports, at11) >= 0:
            # str(模块类实例) → vcall __str__（类型转换的类分支）。
            return pymodcls_dunder_str(m, f, env, args11[0], at11, "__str__")
        # 模块链：str(本模块用户类实例) → 类型转换的 Class 分支
        # （dunder_str：__str__ → __repr__ → class_default_str；stdlib/uuid.py 的
        # str(UUID)）。发射形态与 print(类实例) 同一助手（lower_print）。
        if ty_is_range_ty(at11) or at11 == "complex":
            ra11: int = gen_expr(m, f, env, args11[0])
            rfn11: str = "pa_range_repr" if at11 != "complex" else "pa_complex_str"
            rs11: int = e_call_rt(m, f, rfn11, IR_STR, [ra11])
            rc_temp_push(m, f, rs11)
            return rs11
        if print_cls_ok(m.imports, at11):
            av11p: int = gen_expr(m, f, env, args11[0])
            return print_cls_str_v(m, f, av11p, at11, 0)
        if ty_is_tuple_ty(at11) == 1:
            # B17：str(tuple) 与 repr(tuple) 相同。
            sv11: int = gen_expr(m, f, env, args11[0])
            return tuple_repr_v(m, f, sv11, at11)
        nscg: int = natcls_str_conv_gen(m, f, env, args11[0], at11)
        if nscg >= 0:
            return nscg
        if at11 == "unknown" or (m.policy.dynamic_values and ty_opt_inner(at11) == IR_INT):
            # str(unknown / Optional[int]) → pa_str_any。
            avu: int = gen_expr(m, f, env, args11[0])
            rvu: int = e_call_rt(m, f, "pa_str_any", IR_STR, [avu])
            rc_temp_push_borrowed(m, f, rvu)
            return rvu
        if ty_is_tuple_ty(at11) == 1:
            # str(tuple) 与 repr(tuple) 同形 → tuple 文本。
            return gen_tuple_text(m, f, env, args11[0], at11)
        # T-COV B18：定宽 u64 的 str()（类型转换 U64→Str：IR 是
        # convert 到 str，asm 侧 gen_convert 走 pa_str_from_u64）。
        if (at11 != IR_STR and at11 != IR_FLOAT and at11 != IR_INT and
                at11 != IR_BOOL and at11 != "u64"):
            unsup("str() on " + at11)
        av11: int = gen_expr(m, f, env, args11[0])
        if at11 == IR_STR:
            return av11
        raw_ty: str = fn_vty(f, av11)
        if ty_opt_inner(raw_ty) == at11:
            av11 = e_mov(m, f, av11, at11)
        r11: int = explicit_convert(m, f, av11, at11, IR_STR)
        rc_temp_push(m, f, r11)
        return r11
    if cnm == "pow":
        # covunk：内建 pow。-O0 口径：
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
        anybig: bool = False
        i = 0
        while i < len(atsp):
            if atsp[i] == "big":
                anybig = True
            i += 1
        avsp: list[int] = []
        if len(argsp) == 2 and not anybig:
            rtyp: str = IR_INT
            i = 0
            while i < len(atsp):
                if atsp[i] == IR_FLOAT:
                    rtyp = IR_FLOAT
                i += 1
            # 逐参「求值后立即 coerce」（pow(2, 3.5) 的 convert 行序钉住）。
            i = 0
            while i < len(argsp):
                avsp.append(gen_expr(m, f, env, argsp[i]))
                avsp[i] = coerce(m, f, avsp[i], atsp[i], rtyp)
                i += 1
            return e_bin_ty(m, f, "pow", rtyp, avsp[0], avsp[1])
        if anybig:
            # 大整数实参必须逐个求值并立即转换。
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
        if not anybig:
            return e_call_rt(m, f, "pa_big_to_i64", IR_INT, [rp3])
        return rp3
    if cnm == "abs":
        args5: list[Node] = maybe_grp(n, "args:")
        if len(args5) != 1:
            unsup("abs argument count")
        at5: str = expr_type(m, env, args5[0])
        if at5 == "complex":
            return e_call_rt(m, f, "pa_complex_abs", IR_FLOAT, [gen_expr(m, f, env, args5[0])])
        abs_v: int = gen_dunder_unary_named(m, f, env, args5[0], at5, "__abs__")
        if abs_v >= 0:
            return abs_v
        av5: int = gen_expr(m, f, env, args5[0])
        if at5 == "big":
            # B17：abs(big) = pa_big_abs（big 绝对值，新堆 big）。
            r5b: int = e_call_rt(m, f, "pa_big_abs", "big", [av5])
            rc_temp_push(m, f, r5b)
            return r5b
        if at5 == IR_FLOAT:
            return e_call_rt(m, f, "pa_math_fabs", IR_FLOAT, [av5])
        if at5 != IR_INT and at5 != IR_BOOL and (at5 == "u64" or not is_fixed_wide_ty(at5)):
            unsup("abs on " + at5)
        return e_call_rt(m, f, "pa_abs_i64", IR_INT, [av5])
    if cnm == "round":
        argsr: list[Node] = maybe_grp(n, "args:")
        if len(argsr) == 0 or len(argsr) > 2:
            unsup("round argument count")
        atr: str = expr_type(m, env, argsr[0])
        if atr == "big":
            # covunk：round(big, n) = pa_big_round(big, int) → big。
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
        if round_signed_input(argsr[0], atr):
            # covunk：round(int, n) = pa_round_i64(int, int) → int；
            # round(int) 1 参 = identity（无调用）。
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
            # round(float) 的结果是 int（float 取整 → convert int）。
            return explicit_convert(m, f, rvr, IR_FLOAT, IR_INT)
        return rvr
    if cnm == "sum":
        # B13：sum(iterable[, start])（实现见 lower_builtin3.gen_sum_call）。
        return gen_sum_call(m, f, env, n)
    if cnm == "repr":
        args7: list[Node] = maybe_grp(n, "args:")
        if len(args7) != 1:
            unsup("repr argument count")
        rt7: str = expr_type(m, env, args7[0])
        if ty_is_tuple_ty(rt7) == 1:
            # B17：repr(tuple) = str(tuple)（tuple 文本）。
            rv7t: int = gen_expr(m, f, env, args7[0])
            return tuple_repr_v(m, f, rv7t, rt7)
        if pymodcls_by_ty(m.imports, rt7) >= 0:
            # repr(模块类实例) → vcall __repr__。
            return pymodcls_dunder_str(m, f, env, args7[0], rt7, "__repr__")
        if rt7 == "unknown":
            # repr(unknown) → pa_repr_any（字符串带引号）。
            rv7u: int = gen_expr(m, f, env, args7[0])
            r7u: int = e_call_rt(m, f, "pa_repr_any", IR_STR, [rv7u])
            rc_temp_push_borrowed(m, f, r7u)
            return r7u
        if rt7 == "big":
            # covunk：repr(big) = pa_big_str + push_temp（与 str 同形）。
            rv7b: int = gen_expr(m, f, env, args7[0])
            r7b: int = e_call_rt(m, f, "pa_big_str", IR_STR, [rv7b])
            rc_temp_push(m, f, r7b)
            return r7b
        if rt7.startswith("type["):
            # B06：repr(类对象) = pa_class_repr（类型转换类对象分支）。
            rv7k: int = gen_expr(m, f, env, args7[0])
            r7k: int = e_call_rt(m, f, "pa_class_repr", IR_STR, [rv7k])
            rc_temp_push_borrowed(m, f, r7k)
            return r7k
        if rt7 == IR_INT or rt7 == IR_BOOL or rt7 == "u64" or rt7 == IR_FLOAT:
            # covunk：类型转换(标量→Str) = convert %v ; str + push_temp。
            rv7n: int = gen_expr(m, f, env, args7[0])
            r7n: int = explicit_convert(m, f, rv7n, rt7, IR_STR)
            rc_temp_push(m, f, r7n)
            return r7n
        if m.facts.language_gaps == 1 and (ty_is_list_ty(rt7) == 1 or ty_is_dict_ty(rt7) or
                             rt7 == "bytes"):
            # m4-parity：lang_gaps 下静态容器/bytes 的 repr 走运行期探针
            # （lang_gaps 分支；dataclass 合成 __repr__
            # 的字段 repr 用）：list/dict → pa_repr_any，bytes → pa_repr_bytes。
            rv7c: int = gen_expr(m, f, env, args7[0])
            fn7: str = "pa_repr_any"
            if rt7 == "bytes":
                fn7 = "pa_repr_bytes"
            r7c: int = e_call_rt(m, f, fn7, IR_STR, [rv7c])
            rc_temp_push(m, f, r7c)
            return r7c
        if ty_is_range_ty(rt7):
            rv7g: int = gen_expr(m, f, env, args7[0])
            rg7: int = e_call_rt(m, f, "pa_range_repr", IR_STR, [rv7g])
            rc_temp_push(m, f, rg7)
            return rg7
        lci7: int = cls_find(m.imports, rt7)
        if lci7 >= 0 and m.imports.registry.items[lci7].is_enum == 1:
            # repr(枚举成员) = `<ClassName.member：value>`（class_default_repr）。
            rv7e: int = gen_expr(m, f, env, args7[0])
            r7e: int = enum_repr_of(m, f, m.imports.registry.items[lci7], rv7e)
            return r7e
        if lci7 >= 0:
            # fix：repr(用户类实例) = vcall __repr__（dataclass 合成使该槽
            # 必然存在；无 __repr__ 仍 fail-closed）。
            mi7: int = cls_method_find(m.imports.registry.items[lci7], "__repr__")
            if mi7 < 0:
                unsup("repr on " + rt7 + " without __repr__")
            rv7r: int = gen_expr(m, f, env, args7[0])
            r7r: int = e_vcall(m, f, m.imports.registry.items[lci7].method_slots[mi7], IR_STR, [rv7r])
            rc_temp_push(m, f, r7r)
            return r7r
        if ty_is_tuple_ty(rt7) == 1:
            # repr(tuple) → tuple 文本。
            return gen_tuple_text(m, f, env, args7[0], rt7)
        if rt7 != IR_STR:
            unsup("repr on " + rt7)
        rv7: int = gen_expr(m, f, env, args7[0])
        r7: int = e_call_rt(m, f, "pa_repr_str", IR_STR, [rv7])
        rc_temp_push_borrowed(m, f, r7)
        return r7
    if cnm == "format":
        # G13：format(v[, spec]) → pa_fmt_*(v, spec)（def_heap：写槽 take）。
        argsf: list[Node] = maybe_grp(n, "args:")
        if len(argsf) == 1:
            return format_one_arg(m, f, env, argsf[0])
        if len(argsf) != 2:
            unsup("format argument count")
        atf: str = expr_type(m, env, argsf[0])
        stf: str = expr_type(m, env, argsf[1])
        if stf != IR_STR:
            unsup("format spec type " + stf)
        slotf: int = class_format_slot(m.imports, atf)
        vf: int = gen_expr(m, f, env, argsf[0])
        sf: int = gen_expr(m, f, env, argsf[1])
        rf: int = -1
        if slotf >= 0:
            rf = e_vcall(m, f, slotf, IR_STR, [vf, sf])
        else:
            rf = e_call_rt(m, f, fmt_fn_for(atf), IR_STR, [vf, sf])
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
        # 返回值是 int：不 push_temp。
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
        # 返回值是新串：只 push_temp（不登记 fresh）。
        rvc: int = e_call_rt(m, f, "pa_chr", IR_STR, [avc])
        rc_temp_push_borrowed(m, f, rvc)
        return rvc
    if cnm == "sorted":
        args8: list[Node] = maybe_grp(n, "args:")
        if len(args8) != 1:
            unsup("sorted argument count")
        st8: str = sorted_input_ty(m, env, args8[0])
        # B13：sorted(str)/sorted(unknown) 按 seq_as_list 物化后的类型排序。
        st8n: str = sorted_norm_ty(st8)
        rev8: bool = False
        keyn8: Node = Node()
        hask8: bool = False
        ig8: int = 0
        while ig8 < len(n.groups):
            gl: str = n.groups[ig8].label
            if gl.startswith("keyword ") and gl != "args:":
                if gl == "keyword key:":
                    kws8: list[Node] = n.groups[ig8].kids
                    if len(kws8) != 1:
                        unsup("sorted key shape")
                    keyn8 = kws8[0]
                    hask8 = True
                    ig8 += 1
                    continue
                if gl != "keyword reverse:":
                    unsup("sorted keyword")
                kv: list[Node] = n.groups[ig8].kids
                if len(kv) != 1:
                    unsup("sorted keyword reverse shape")
                ktxt: str = kv[0].head
                if ktxt == "Constant(True)":
                    rev8 = True
                elif ktxt == "Constant(False)":
                    rev8 = False
                else:
                    unsup("sorted reverse value")
            ig8 += 1
        sv8: int = sorted_src_value(m, f, env, args8[0], st8)
        if hask8:
            # T-COV B17：sorted(key=) —— 先按 key 建键表，再 pa_list_sorted_by。
            et8: str = sk_seq_elem_ty(m.imports, st8n)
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
            if rev8:
                kav8 = -kav8 - 1
            kdv8: int = e_const_int(m, f, kav8)
            dcs8: int = e_const_str(m, f, intern_str(m, seq_sort_desc(m.imports, kinfo8[0])))
            r8k: int = e_call_rt(m, f, "pa_list_sorted_by", out8,
                                 [sv8, keys8, kdv8, dcs8])
            rc_temp_push_borrowed(m, f, r8k)
            return r8k
        kind8: int = 0
        keytxt8: str = ""
        out8b: str = st8n
        if ty_is_list_ty(st8n) == 1:
            kind8 = sorted_kind_ty(m.imports, st8n)
            keytxt8 = sorted_key_text(m.imports, st8n)
        elif ty_is_tuple_ty(st8) == 1:
            # T-COV B17：sorted(tuple) —— stage0 seq_as_list 直接把 tuple
            # 交给 pa_sorted_list（运行期 tuple/list 同表示），结果 list[元素]。
            et8t: str = sk_seq_elem_ty(m.imports, st8)
            if et8t == "":
                unsup("sorted on " + st8)
            kind8 = seq_sort_kind(et8t)
            keytxt8 = seq_sort_desc(m.imports, et8t)
            out8b = "list[" + et8t + "]"
        else:
            unsup("sorted on " + st8)
        if kind8 < 0:
            unsup("sorted on " + st8)
        # stage0 的 pa_sorted_list 第 2 实参 = 元素 kind（见 sorted_kind_ty）；
        # reverse=True 是排序后再发 pa_list_reverse（见 backend 的 sorted 调用序列）。
        kindv8: int = e_const_int(m, f, kind8)
        key8: int = e_const_str(m, f, intern_str(m, keytxt8))
        r8: int = e_call_rt(m, f, "pa_sorted_list", out8b, [sv8, kindv8, key8])
        rc_temp_push_borrowed(m, f, r8)
        if rev8:
            e_call_rt_void(m, f, "pa_list_reverse", [r8])
        return r8
    return -2

