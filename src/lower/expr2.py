# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_expr2.py —— cover2：lower_expr.py 尾段按原行序切出（类继承/异常类接入后
# lower_expr.py 超 1200 行硬限；纯文本切片，无逻辑改动）。
# 顺序契约：lower_expr.py → lower_expr2.py → lower_op.py → lower_call.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由仓库种子/上一代编译器编译（见 git show selfhost-r89:selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
                rc_temp_push(m, f, eb0)
                ei0: str = expr_type(m, env, n.kids[1])
                ix0: int = gen_expr(m, f, env, n.kids[1])
                ix0 = coerce(m, f, ix0, ei0, IR_INT)
                return e_index_get(m, f, eb0, ix0, "unknown")
            if is_slice_node(n.kids[1]):
                if ty_is_cls(m.imports, bt) or pymodcls_is_ty(m.imports, bt):
                    return gen_class_getitem(m, f, env, n, bt)
                base0: int = eval_before_effect(m, f, env, n.kids[0], n.kids[1])
                sl0: Node = n.kids[1]
                start0: int = slice_bound(m, f, env, sl0, "lower:")
                stop0: int = slice_bound(m, f, env, sl0, "upper:")
                step0: int = slice_bound(m, f, env, sl0, "step:")
                if bt != IR_STR and ty_is_list_ty(bt) == 1:
                    # G1 值面：list 切片 → pa_list_slice，返回同基因 list；
                    # 与 stage0 同口径只 push_temp（不登记 fresh）。
                    lv0: int = e_call_rt(m, f, "pa_list_slice", bt,
                                         [base0, start0, stop0, step0])
                    rc_temp_push_borrowed(m, f, lv0)
                    return lv0
                if bt == "bytes":
                    # T-COV B15：bytes 切片 → pa_bytes_slice（返回新 bytes）。
                    bv0: int = e_call_rt(m, f, "pa_bytes_slice", "bytes",
                                         [base0, start0, stop0, step0])
                    rc_temp_push_borrowed(m, f, bv0)
                    return bv0
                if ty_is_tuple_ty(bt) == 1:
                    # T-COV B15：tuple 切片与 list 同用 pa_list_slice，结果
                    # 类型是变长 tuple[E, ...]（stage0 实测 static tuple 切片的
                    # typecheck 结果就是 tuple[E, ...]）。
                    tts0: str = tuple_slice_ty(m.imports, bt)
                    tv0: int = e_call_rt(m, f, "pa_list_slice", tts0,
                                         [base0, start0, stop0, step0])
                    rc_temp_push_borrowed(m, f, tv0)
                    return tv0
                if bt == IR_STRUCT_TIME:
                    # struct_time 按九个整数组成的列表切片，结果类型为 tuple[int, ...]。
                    stv0: int = e_call_rt(m, f, "pa_list_slice", "tuple[int, ...]",
                                          [base0, start0, stop0, step0])
                    rc_temp_push_borrowed(m, f, stv0)
                    return stv0
                if bt != IR_STR:
                    unsup("slice of " + bt)
                v0: int = e_call_rt(m, f, "pa_str_slice", IR_STR,
                                    [base0, start0, stop0, step0])
                # stage0 对 StrSlice 只 push_temp（不登记 fresh）：写槽走 retain。
                rc_temp_push_borrowed(m, f, v0)
                return v0
            if ty_is_range_ty(bt):
                rbase: int = eval_before_effect(m, f, env, n.kids[0], n.kids[1])
                rity: str = expr_type(m, env, n.kids[1])
                ridx: int = gen_expr(m, f, env, n.kids[1])
                ridx = coerce_index_i64(m, f, ridx, rity)
                return e_call_rt(m, f, "pa_range_get", IR_INT, [rbase, ridx])
            if ty_is_cls(m.imports, bt) or pymodcls_is_ty(m.imports, bt):
                # 实例下标通过 __getitem__ 虚调用，实参转换为声明的形参类型。
                return gen_class_getitem(m, f, env, n, bt)
            if m.semantic.types.dict_key(bt) != "":
                # G11：dict 下标读 → pa_dict_get(base, key)，返回值是容器
                # 内借用（stage0 call_runtime DictGet 不 push_temp）；写槽/返回
                # 时按所有权补 rc_inc。
                ktyd: str = m.semantic.types.dict_key(bt)
                base_d: int = eval_before_effect(m, f, env, n.kids[0], n.kids[1])
                itd: str = expr_type(m, env, n.kids[1])
                idx_d: int = gen_expr(m, f, env, n.kids[1])
                idx_d = coerce_receiver(m, f, idx_d, itd, ktyd)
                return e_call_rt(m, f, "pa_dict_get", m.semantic.types.dict_value(bt), [base_d, idx_d])
            if bt == "unknown":
                # qdebt：stage0 expr_container 的 unknown 基座下标 —— 不许
                # 静默按机器语义发 index.get（可能是 list/tuple/dict/str 指针）：
                # 运行期 pa_any_index 按头 kind 分派，返回**拥有引用** →
                # push_temp_unknown（list_sort_key 的 unknown 形参 p[0]）。
                ob: int = eval_before_effect(m, f, env, n.kids[0], n.kids[1])
                oit: str = expr_type(m, env, n.kids[1])
                oix: int = gen_expr(m, f, env, n.kids[1])
                if oit == IR_INT or oit == IR_BOOL or is_fixed_wide_ty(oit):
                    oix = coerce(m, f, oix, oit, IR_INT)
                ov: int = e_call_rt(m, f, "pa_any_index", "unknown", [ob, oix])
                rc_temp_push_unknown(m, f, ov)
                return ov
            base: int = eval_before_effect(m, f, env, n.kids[0], n.kids[1])
            it5: str = expr_type(m, env, n.kids[1])
            idx: int = gen_expr(m, f, env, n.kids[1])
            idx = coerce_index_i64(m, f, idx, it5)
            if bt == "buffer[float]":
                return e_call_rt(m, f, "pa_buffer_get_f64", IR_FLOAT, [base, idx])
            if bt == "buffer[int]":
                return e_call_rt(m, f, "pa_buffer_get_i64", IR_INT, [base, idx])
            if bt == "bytes":
                # T-COV B15：bytes 下标 → pa_bytes_at（返回 int 码点）。
                return e_call_rt(m, f, "pa_bytes_at", IR_INT, [base, idx])
            if bt == IR_STR:
                # 字符串下标产生新串：stage0 def_heap → push_temp + fresh。
                v1: int = e_index_get(m, f, base, idx, IR_STR)
                rc_temp_push(m, f, v1)
                return v1
            if ty_is_tuple_ty(bt) == 1:
                # 只有定长元组的已知合法下标才能省略运行时边界检查。
                idxn2: Node = n.kids[1]
                iv2: int = -1
                if idxn2.kind == "LEAF" and idxn2.head.startswith("Constant("):
                    iv2 = int(const_inner(idxn2.head))
                if iv2 < 0:
                    return tuple_dynamic_get(m, f, base, idx, bt)
                item_ty: str = m.semantic.types.tuple_element(bt, iv2)
                if m.semantic.types.tuple_unchecked(bt, iv2):
                    return e_index_get_unchecked(m, f, base, idx, item_ty)
                return e_index_get(m, f, base, idx, item_ty)
            # deque 返回借用引用，不压入临时栈。
            if bt == "collections.deque":
                return e_call_rt(m, f, "pa_deque_get", IR_INT, [base, idx])
            # struct_time 复用列表下标规则，负下标归一，越界抛 IndexError。
            if bt == IR_STRUCT_TIME:
                return e_index_get(m, f, base, idx, IR_INT)
            pe: str = ty_ptr_inner(bt)
            if pe != "":
                # C 指针解引用 p[i]（stage0 PtrLoad：先判空、再 *(p+i)）。
                if struct_find(m.semantic.c_imports, pe) >= 0:
                    unsup("ptr[struct] scalar load " + pe)
                base = ptr_none_guard(m, f, base)
                idx = coerce(m, f, idx, it5, IR_INT)
                return ptr_elem_load(m, f, base, idx, pe)
            et: str = container_elem_ty_unk(m.imports, bt)
            if et == "":
                unsup("subscript base type " + bt)
            return e_index_get(m, f, base, idx, et)
        if h[0:11] == "Attribute(.":
            attr: str = h[11:len(h) - 1]
            ci_c: int = cabi_member(m, n, env, 0)
            if ci_c >= 0:
                entry: CDeclaration = m.semantic.c_imports.rows[ci_c]
                if entry.signature == "#V":
                    return cabi_load_extern(m, f, entry.value)
                return cabi_const_emit(m, f, entry.value)
            # 网关：native 模块常量折叠（math.pi/os.sep/sys.maxsize/...）。
            mv: PyMemberRef = mod_resolve_attr(m.imports, n)
            if mv.kind == 1:
                if mod_const_row(m.options, mv.mod, mv.member) == "":
                    unsup("import " + mv.mod + " member " +
                          mv.member + " must be called (函数值未建模)")
                return mod_const_emit(m, f, mv.mod, mv.member)
            if mv.kind == 2:
                unsup("import " + mv.mod + " member " + mv.member +
                      " (模块成员表未建模)")
            # 纯 Python stdlib 源模块常量（extern 全局 load.global）。
            pv3: PyMemberRef = pymod_attr_resolve(m.imports, n)
            if pv3.kind == 1:
                # T-COV B04：模块函数作值（typing.overload 等）：extern 全局
                # load，类型文本 = stage0 的同名 extern 全局 func(...) 声明。
                return pymod_fn_value(m, f, n.kids[0], pv3.mod, pv3.member)
            if pv3.kind == 2:
                return pymod_gen_const(m, f, n.kids[0], pv3.mod, pv3.member)
            if pv3.kind == 3:
                unsup("import " + pv3.mod + " member " + pv3.member +
                      " (模块成员表未建模)")
            if pv3.kind == 4:
                ci3m: int = pymodcls_of_attr(m.imports, pv3.mod, pv3.member)
                return pymodcls_class_object(m, f, ci3m)
            if is_sys_mod(n.kids[0]):
                if attr == "argv":
                    # 借用全局 argv 列表（不进临时栈）。
                    return e_call_rt(m, f, "pa_sys_argv", "list[str]", [])
                if attr == "executable":
                    # 同 argv：运行时拥有该值，借用不入临时栈。
                    return e_call_rt(m, f, "pa_sys_executable", IR_STR, [])
                if attr in ("flags", "float_info"):
                    return e_const_int(m, f, 0)
                if attr == "version_info":
                    # 编译期版本快照须与 sys 接口声明保持一致。
                    v3: int = e_const_int(m, f, 3)
                    v14: int = e_const_int(m, f, 14)
                    v4: int = e_const_int(m, f, 4)
                    vfin: int = e_const_str(m, f, intern_str(m, "final"))
                    v0: int = e_const_int(m, f, 0)
                    vi: int = e_tuple_new(m, f, [v3, v14, v4, vfin, v0],
                                          "tuple[int, int, int, str, int]")
                    rc_temp_push(m, f, vi)
                    return vi
                if attr in ("stdout", "stderr", "stdin"):
                    which: int = 1
                    if attr == "stderr":
                        which = 2
                    if attr == "stdin":
                        which = 0
                    wv: int = e_const_int(m, f, which)
                    return e_call_rt(m, f, "pa_sys_stream", IR_FILE, [wv])
                unsup("sys." + attr)
            # os.environ 是运行时只读快照，作为新堆对象压入临时栈。
            if is_os_mod(n.kids[0]) and attr == "environ":
                envv: int = e_call_rt(m, f, "pa_os_environ", "dict[str, str]", [])
                rc_temp_push(m, f, envv)
                return envv
            if is_time_mod(n.kids[0]):
                unsup("time." + attr)
            # cov-class：类名接收者（`C.x`）在降级期分流（stage0
            # is_class_receiver 同口径：类名不是可求值的值）。
            # B06：类对象值（type[C]）的 __name__ → pa_class_name_any。
            if attr == "__name__" and class_val_ty(m, env, n.kids[0]) != "":
                rvg0: int = gen_expr(m, f, env, n.kids[0])
                svg0: int = e_call_rt(m, f, "pa_class_name_any", IR_STR, [rvg0])
                rc_temp_push_borrowed(m, f, svg0)
                return svg0
            # 模块类类属性读（kattr.C.LIMIT / 继承的 kattr.Sub.X）。
            pci_rc: int = pymodcls_expr_class(m.imports, n.kids[0])
            if pci_rc >= 0:
                cat2: str = pymodcls_cattr_ty(m.imports, pci_rc, attr)
                if cat2 != "":
                    return pymodcls_cattr_load(m, f, pci_rc, attr)
            rc3: Node = n.kids[0]
            if is_name_expr(rc3):
                cn3: str = head_args(rc3.head)
                cci3: int = cls_find(m.imports, cn3)
                if cci3 >= 0:
                    # 类接收者读 @staticmethod = 取方法函数值（无绑定）。
                    mi3x: int = cls_lk_find(m.imports.registry.items[cci3], attr)
                    # 类接收者读 @classmethod = 绑定静态类对象的函数值。
                    if mi3x >= 0 and m.imports.registry.items[cci3].lk_kinds[mi3x] == 2:
                        return classmethod_value(m, f, env, rc3, m.imports.registry.items[cci3],
                                                 attr, 0)
                    if mi3x >= 0 and m.imports.registry.items[cci3].lk_kinds[mi3x] == 1:
                        own3: Cls = m.imports.registry.items[m.imports.registry.items[cci3].lk_owner[mi3x]]
                        j3x: int = m.imports.registry.items[cci3].lk_own[mi3x]
                        ft3: str = ty_func(m.imports.registry.items[cci3].lk_ptys[mi3x],
                                           m.imports.registry.items[cci3].lk_rets[mi3x])
                        return e_func_addr(m, f, own3.method_fidx[j3x], ft3)
                    if cls_cattr_owner(m.imports, m.imports.registry.items[cci3], attr) < 0:
                        unsup("attribute ." + attr + " is not a field")
                    return cls_cattr_load(m, f, m.imports.registry.items[cci3], attr)
            # 类对象值（type[C]）的属性读 —— 类属性（cls.v）与方法
            # （cls.m）分流。 cls 是运行期类对象（@classmethod 的接收者
            # 实际类由调用点传入），有派生覆盖时按类对象同一性派发。
            cvt7: str = class_val_ty(m, env, n.kids[0])
            if cvt7 != "":
                cci7: int = cls_find(m.imports, cvt7[5:len(cvt7) - 1])
                if cci7 >= 0:
                    if cls_cattr_owner(m.imports, m.imports.registry.items[cci7], attr) >= 0:
                        clsv7: int = gen_expr(m, f, env, n.kids[0])
                        return cls_cattr_load_dyn_cls(m, f, m.imports.registry.items[cci7], attr,
                                                      clsv7)
                    if cls_lk_find(m.imports.registry.items[cci7], attr) >= 0:
                        unsup("class object method attribute " + attr)
                unsup("attribute on " + cvt7)
            bt3: str = ty_opt_strip(expr_type(m, env, n.kids[0]))  # B02
            # struct/ptr[struct] 字段读 —— 接收者求值后按编译期偏移读
            # （bool 字段 1 字节零扩展；int/float 8 字节机器字）。
            sb3: str = struct_base_ty(m.semantic.c_imports, bt3)
            if sb3 != "":
                read_field: CField = struct_field(m.semantic.c_imports, sb3, attr)
                base_s: int = gen_expr(m, f, env, n.kids[0])
                sfv: int = e_struct_field_get(m, f, base_s, read_field.offset, read_field.size,
                                              read_field.ty, read_field.kind)
                if m.policy.dynamic_values and read_field.kind == "b" and read_field.ty == "int | None":
                    return e_call_rt(m, f, "pa_dyn_from_optional", "int | None", [sfv])
                return sfv
            if bt3 in ("tstring.template", "tstring.interpolation"):
                tm: list[str] = template_member(bt3, attr)
                tv: int = gen_expr(m, f, env, n.kids[0])
                tr: int = e_call_rt(m, f, tm[0], tm[1], [tv])
                if tm[1] != "unknown":
                    rc_temp_push(m, f, tr)
                return tr
            if bt3 == "complex" and (attr in ("real", "imag")):
                argz: int = gen_expr(m, f, env, n.kids[0])
                return e_call_rt(m, f, "pa_complex_" + attr, IR_FLOAT, [argz])
            if bt3 == "slice":
                sidx: int = -1
                if attr == "start":
                    sidx = 0
                elif attr == "stop":
                    sidx = 1
                elif attr == "step":
                    sidx = 2
                if sidx < 0:
                    unsup("slice attribute ." + attr)
                sv0: int = gen_expr(m, f, env, n.kids[0])
                sty: str = "int | None" if m.policy.dynamic_values else IR_INT
                return e_call_rt(m, f, "pa_slice_field", sty, [sv0, e_const_int(m, f, sidx)])
            # 读取 os.uname() 的结果属性时，
            # 先求值接收者（值本身不进调用，属性由全局 uname 表读），再
            # pa_os_uname_field(which) 取 str（新堆串 → 进临时栈）。
            if bt3 == "posix.uname_result":
                ufi: int = uname_field_idx(attr)
                if ufi < 0:
                    unsup("posix.uname_result has no attribute " + attr)
                gen_expr(m, f, env, n.kids[0])
                uidx: int = e_const_int(m, f, ufi)
                uv2: int = e_call_rt(m, f, "pa_os_uname_field", IR_STR, [uidx])
                rc_temp_push(m, f, uv2)
                return uv2
            # struct_time 按九个整数存储，tm_* 字段按声明顺序取值。
            if bt3 in ("sys.flags", "sys.float_info"):
                gen_expr(m, f, env, n.kids[0])
                return sys_record_get(m, f, bt3, attr)
            if bt3 == IR_STRUCT_TIME:
                tfi: int = struct_time_field_idx(attr)
                if tfi < 0:
                    unsup("'time.struct_time' object has no attribute '" + attr + "'")
                trec: int = gen_expr(m, f, env, n.kids[0])
                tidx: int = e_const_int(m, f, tfi)
                return e_index_get(m, f, trec, tidx, IR_INT)
            # stat_result 按十个整数存储，st_* 字段按声明顺序取值。
            if bt3 == IR_STAT_RESULT:
                sfi: int = stat_result_field_idx(attr)
                if sfi < 0:
                    unsup("'os.stat_result' object has no attribute '" + attr + "'")
                srec: int = gen_expr(m, f, env, n.kids[0])
                sidx: int = e_const_int(m, f, sfi)
                return e_index_get(m, f, srec, sidx, IR_INT)
            if ty_is_range_ty(bt3):
                rv3: int = gen_expr(m, f, env, n.kids[0])
                rfn3: str = "pa_range_first"
                if attr == "stop":
                    rfn3 = "pa_range_stop"
                elif attr == "step":
                    rfn3 = "pa_range_step"
                return e_call_rt(m, f, rfn3, IR_INT, [rv3])
            # 异常对象的内置属性。
            if is_exc_value_ty(m.imports, bt3):
                if attr == "args":
                    # ExcValueArgs 返回借用元组（stage0 call_runtime 不进临时栈）。
                    rva: int = gen_expr(m, f, env, n.kids[0])
                    return e_call_rt(m, f, "pa_exc_value_args", "tuple[str, ...]", [rva])
                if attr in ("__cause__", "__context__", "__suppress_context__"):
                    rvc: int = gen_expr(m, f, env, n.kids[0])
                    if attr == "__context__":
                        return e_call_rt(m, f, "pa_exc_value_context", IR_EXC_OPT, [rvc])
                    if attr == "__suppress_context__":
                        return e_call_rt(m, f, "pa_exc_value_suppressed", IR_BOOL, [rvc])
                    return e_call_rt(m, f, "pa_exc_value_cause", IR_EXC_OPT, [rvc])
                unsup("exception attribute ." + attr)
            # R-COV：type(e).__name__（stage0 TypeObj 分支：retype 成 str）。
            if bt3 == "type":
                if attr != "__name__":
                    unsup("type attribute ." + attr)
                rvt: int = gen_expr(m, f, env, n.kids[0])
                return e_mov(m, f, rvt, IR_STR)
            nci3: int = natcls_by_ty(natcls_strip_opt(bt3))
            if nci3 >= 0:
                return natcls_attr_gen(m, f, env, n, nci3, attr)
            # 模块链：file 对象属性读（stage0 push_temp 的 str 结果 = borrowed）。
            if bt3 == IR_FILE:
                fv0: int = gen_expr(m, f, env, n.kids[0])
                if attr == "closed":
                    return e_call_rt(m, f, "pa_file_closed", IR_BOOL, [fv0])
                fsym: str = ""
                if attr == "name":
                    fsym = "pa_file_name"
                elif attr == "mode":
                    fsym = "pa_file_mode"
                elif attr == "encoding":
                    fsym = "pa_file_encoding"
                elif attr == "errors":
                    fsym = "pa_file_errors"
                else:
                    unsup("file attribute ." + attr)
                fs: int = e_call_rt(m, f, fsym, IR_STR, [fv0])
                rc_temp_push_borrowed(m, f, fs)
                return fs
            # 动态属性先求值接收者，再按常量名查找；结果按 unknown 进入临时栈。
            if ty_union_domain(bt3) == 1:
                return gen_dynattr_unknown_get(m, f, env, n, attr)
            # 内建容器/str 方法的绑定值：单捕获闭包 + 转发包装。
            bb2: str = builtin_bound_fty(m.imports, bt3, attr)
            if bb2 != "":
                return bbm_value(m, f, env, n.kids[0], bt3, attr)
            ci3: int = cls_find(m.imports, bt3)
            if ci3 < 0:
                # 模块类实例属性读（property→vcall；注解字段→field.get）。
                pci3: int = pymodcls_by_ty(m.imports, bt3)
                if pci3 >= 0:
                    if pymodcls_hook_row(m.imports, pci3, "__getattribute__") >= 0:
                        return pymodcls_hook_get(m, f, env, n, pci3, "__getattribute__")
                    prow: int = pymodcls_method_row(m.imports, pci3, attr)
                    if prow >= 0 and m.imports.methods[prow].kind == 3:
                        return pymodcls_prop_get(m, f, env, n, pci3, attr)
                    if pymodcls_field_ty(m.imports, pci3, attr) != "":
                        return pymodcls_field_get(m, f, env, n, pci3, attr)
                    if pymodcls_cattr_ty(m.imports, pci3, attr) != "":
                        gen_expr(m, f, env, n.kids[0])
                        return pymodcls_cattr_load(m, f, pci3, attr)
                    if pymodcls_hook_row(m.imports, pci3, "__getattr__") >= 0:
                        return pymodcls_hook_get(m, f, env, n, pci3, "__getattr__")
                    if m.imports.layouts[pci3].dynamic == 1:
                        # 动态属性类：静态字段缺失 → 运行期 dict 读（unknown）。
                        return pymodcls_dyn_get(m, f, env, n, attr)
                    return pymodcls_field_get(m, f, env, n, pci3, attr)
                unsup("attribute on " + bt3)
            if cls_lk_find(m.imports.registry.items[ci3], "__getattribute__") >= 0:
                return gen_dynattr_class_get(m, f, env, n, ci3, attr)
            fi3: int = cls_field_find(m.imports.registry.items[ci3], attr)
            if fi3 < 0:
                # property getter —— 读属性走 getter 槽（vcall）。
                if prop_getter_idx(m.imports.registry.items[ci3], attr) >= 0:
                    return call_prop_getter(m, f, env, n.kids[0], m.imports.registry.items[ci3], attr)
                # cov-class：实例读类属性。stage0 先求值接收者，再按运行期
                # 类号派发（派生类覆盖/COW 都走 class_attr_load_dyn 口径）。
                if cls_cattr_owner(m.imports, m.imports.registry.items[ci3], attr) >= 0:
                    rcv3: int = gen_expr(m, f, env, n.kids[0])
                    return cls_cattr_load_dyn(m, f, m.imports.registry.items[ci3], attr, rcv3)
                if cls_lk_find(m.imports.registry.items[ci3], attr) >= 0:
                    return bound_method_value(m, f, env, n.kids[0], ci3, attr)
                hook_val: int = gen_dynattr_class_get(m, f, env, n, ci3, attr)
                if hook_val >= 0:
                    return hook_val
                return gen_attr_dyn_get(m, f, env, n, ci3, attr)
            base3: int = gen_expr(m, f, env, n.kids[0])
            ft: str = m.imports.registry.items[ci3].field_tys[fi3]
            value: int = e_field_get(m, f, base3, 8 * (1 + fi3), ft)
            # A scalar field is independent of its temporary receiver. Its
            # destructor runs before the enclosing expression consumes it.
            if m.policy.owned_temporaries and is_num_ty(ft) == 1 and own_kind_of(m.imports, ft) == 0:
                if fresh_take(f, base3) == 1:
                    rc_temp_take(m, f, base3)
                    rc_dec(m, f, base3)
            return value
        if h[0:8] == "UnaryOp(":
            op: str = head_args(h)
            ud: int = gen_dunder_unary(m, f, env, n, op)
            if ud >= 0:
                return ud
            if op == "+":
                # T-COV B18：一元 +（stage0 lower_unary 的 Un.Pos 形态）：
                # 结果 IR 类型 = typecheck 类型（bool 操作数 → int），big 恒等。
                otp: str = expr_type(m, env, n.kids[0])
                if otp == "big":
                    return gen_expr(m, f, env, n.kids[0])
                vp: int = gen_expr(m, f, env, n.kids[0])
                typ: str = expr_type(m, env, n)
                return builder_def(m, f, typ, rec_unary("un.pos", vp))
            if op == "-":
                ot0: str = expr_type(m, env, n.kids[0])
                # timedelta 取负返回同类型。
                if natcls_td_ty(ot0) == 1:
                    vt0: int = gen_expr(m, f, env, n.kids[0])
                    rt0: int = e_call_rt(m, f, "pa_timedelta_neg", "timedelta", [vt0])
                    rc_temp_push(m, f, rt0)
                    return rt0
                if ot0 == "complex":
                    vn: int = gen_expr(m, f, env, n.kids[0])
                    zn: int = e_call_rt(m, f, "pa_complex_neg", "complex", [vn])
                    rc_temp_push(m, f, zn)
                    return zn
                if ot0 == "big":
                    vb: int = gen_expr(m, f, env, n.kids[0])
                    rb: int = e_call_rt(m, f, "pa_big_neg", "big", [vb])
                    rc_temp_push(m, f, rb)
                    return rb
                v: int = gen_expr(m, f, env, n.kids[0])
                if ot0 == "unknown":
                    # B02：stage0 lower_unary 的 AnyNeg 分支（标签分派，
                    # 结果 unknown 走 push_temp_unknown；-O0 无 tag 变体）。
                    ru: int = e_call_rt(m, f, "pa_any_neg", "unknown",
                                        [v, e_const_int(m, f, any_desc_of(m.imports, ot0))])
                    rc_temp_push_unknown(m, f, ru)
                    return ru
                if ot0 == IR_FLOAT:
                    return e_un_neg(m, f, v, IR_FLOAT)
                # B02：定宽操作数的 -/~ 结果保持宽度（stage0 unary 结果类型 =
                # 操作数类型）；标注/赋值期望下的「-整型字面量」用期望宽度发射。
                uty: str = expr_type(m, env, n)
                if uty == IR_INT and ot0 == IR_INT and is_fixed_wide_ty(m.expect):
                    uty = m.expect
                return e_un_neg(m, f, v, uty)
            if op == "~":
                ot2: str = expr_type(m, env, n.kids[0])
                if ot2 == "big":
                    v2b: int = gen_expr(m, f, env, n.kids[0])
                    r2b: int = e_call_rt(m, f, "pa_big_not", "big", [v2b])
                    rc_temp_push(m, f, r2b)
                    return r2b
                v2: int = gen_expr(m, f, env, n.kids[0])
                if ot2 != IR_INT and ot2 != IR_BOOL and not is_fixed_wide_ty(ot2):
                    unsup("unary ~ on non-int")
                uty2: str = expr_type(m, env, n)
                if uty2 == IR_INT and ot2 == IR_INT and is_fixed_wide_ty(m.expect):
                    uty2 = m.expect
                return e_un_bitnot(m, f, v2, uty2)
            if op == "not":
                ot3: str = expr_type(m, env, n.kids[0])
                v3: int = gen_expr(m, f, env, n.kids[0])
                if ot3 == "big":
                    # stage0 truth_bool(big) → pa_big_truth 再接 un.not。
                    return e_un_not(m, f, truth_val(m, f, env, v3, ot3))
                # T-COV B04：Optional 真值（re.Match | None）走 pa_truth_unknown。
                if len(ot3) > 7 and ot3[len(ot3) - 7:len(ot3)] == " | None":
                    return e_un_not(m, f, truth_val(m, f, env, v3, ot3))
                # 模块链：unknown 真值（itertools 扩展源的 predicate：Any）→
                # stage0 truth_bool 的 Unknown 分支 pa_truth_unknown 再接 un.not。
                if ot3 in ("unknown", ""):
                    return e_un_not(m, f, truth_val(m, f, env, v3, ot3))
                if cls_find(m.imports, ot3) >= 0:
                    return e_un_not(m, f, class_bool_value(m, f, v3, ot3))
                if (ot3 != IR_INT and ot3 != IR_BOOL and ot3 != IR_STR and
                        ot3 != "bytes" and ty_is_list_ty(ot3) == 0 and
                        not ty_is_dict_ty(ot3) and not ty_is_set_ty(ot3) and
                        ty_is_tuple_ty(ot3) == 0):
                    unsup("unary not on " + ot3)
                return e_un_not(m, f, v3)
            unsup("unary op " + op)
        if h[0:7] == "BoolOp(":
            return gen_boolop(m, f, env, n)
        unsup("expr bin " + h)
    if k == "CMP":
        return gen_compare(m, f, env, n)
    if k == "CALL":
        # 只有未被局部或全局名字遮蔽时，才按内建异常构造处理。
        fk_e: list[Node] = grp(n, "func:")
        if len(fk_e) == 1 and is_name_expr(fk_e[0]):
            cn_e: str = head_args(fk_e[0].head)
            if (is_exc_name(cn_e) and fn_slot_find(f, cn_e) < 0 and
                    gfind(m, cn_e) < 0):
                return gen_exc_value(m, f, env, n, cn_e)
        return gen_call(m, f, env, n)
    if k == "SEQ" and n.head == "List":
        et: str = list_elem_ty(m, env, n)
        if len(n.kids) == 0:
            # stage0 typecheck：空 list 字面量的元素域是洞（list[unknown]），
            # 只有 typed-literal 目标（m.expect=list[...]）才按目标定型
            # （secrets.choice([]) 与 dict 字面量值位置的 [] 实测 list[unknown]）。
            et = "unknown"
            if len(m.expect) > 5 and m.expect[0:5] == "list[" and m.expect[len(m.expect) - 1] == "]":
                et = m.expect[5:len(m.expect) - 1]
        elif len(m.expect) > 5 and m.expect[0:5] == "list[" and m.expect[len(m.expect) - 1] == "]":
            # 非空列表仅在目标元素域含 Optional 时按目标构造：避免 list[unknown]
            # 先把 None 装箱再塞进 list[int | None] 静态槽；数值提升（list[int]
            # → list[float]）仍交给调用点/赋值的既有 promote 逻辑，避免双重转换。
            ew_l: str = m.expect[5:len(m.expect) - 1]
            if ew_l.find(" | None") >= 0:
                et = ew_l
        hs_l: bool = False
        ih: int = 0
        while ih < len(n.kids):
            if n.kids[ih].kind == "BIN" and n.kids[ih].head == "Starred":
                hs_l = True
            ih += 1
        if hs_l:
            return gen_star_list_lit(m, f, env, n, "list[" + et + "]")
        vals: list[int] = []
        fresh_vals: list[int] = []
        ex_l: str = m.expect
        i4: int = 0
        while i4 < len(n.kids):
            # 嵌套列表字面量的期望类型是元素域 et（不是外层整个 list[...]）：
            # [[0.1], [0.2]] 的内层必须拿到 list[float] 而不是 list[list[float]]；
            # 非列表子表达式保持调用方原来的 m.expect，避免污染 comprehension。
            if n.kids[i4].kind == "SEQ" and n.kids[i4].head in ("List", "Tuple"):
                m.expect = et
            else:
                m.expect = ex_l
            ety4: str = expr_type(m, env, n.kids[i4])
            ev: int = gen_expr(m, f, env, n.kids[i4])
            if et == "unknown" and ety4 == IR_FLOAT:
                # stage0 coerce(float, unknown)：CPYFLOAT 装箱 + 临时栈（fresh 口径
                # 与 push_temp_any_heap 同：容器构造成功后 take 走这份引用）。
                ev = e_call_rt(m, f, "pa_any_from_f64", "unknown", [ev])
                rc_temp_push_unknown(m, f, ev)
                fresh_add(f, ev)
            else:
                ev = coerce(m, f, ev, ety4, et)
            if et == "unknown":
                # T-COV cov-unk：混合元素字面量 = list[unknown]（stage0
                # typecheck join 退化 + list_kind 2）。fresh 值（含刚装箱的
                # float 盒）先记下、容器构造完再 take；否则元素所有权按各自
                # 静态类型 retain：堆 → rc_inc、unknown 源 → rc_inc_unknown、
                # 标量不 retain（stage0 retain_elem(kind=2) 同口径）。
                if fresh_take(f, ev) == 1:
                    fresh_vals.append(ev)
                elif is_heap(m.imports, ety4):
                    rc_inc(m, f, ev)
                elif ety4 == "unknown":
                    rc_inc_unknown(m, f, ev)
            elif is_heap(m.imports, et):
                # stage0 lower_list_like：fresh 元素先记下，容器构造完再 take
                # （直接 rc_temp_take，不调整 rc_pushes —— 语句水位保留）。
                if fresh_take(f, ev) == 1:
                    fresh_vals.append(ev)
                else:
                    rc_inc(m, f, ev)
            vals.append(ev)
            i4 += 1
        m.expect = ex_l
        v: int = e_list_new(m, f, vals, "list[" + et + "]")
        rc_temp_push(m, f, v)
        i4 = 0
        while i4 < len(fresh_vals):
            rc_temp_take(m, f, fresh_vals[i4])
            i4 += 1
        return v
    if k == "SEQ" and n.head == "Tuple":
        # tuple 字面量（元素先逐个求值；堆元素 retain，整体进临时栈）。
        if len(n.kids) == 0:
            tt_e: str = expr_type(m, env, n)
            tv_e: int = e_tuple_new(m, f, [], tt_e)
            rc_temp_push(m, f, tv_e)
            return tv_e
        tt: str = expr_type(m, env, n)
        ets3: list[str] = m.semantic.types.tuple_elements(tt)
        # 容器所有权种类（stage0 build_seq_vregs 的 list_kind）：元素全标量 0 /
        # 全堆 1 / unknown 或混合 2 / 空洞 3（有元素时按 2）。kind != 0 时
        # 非 fresh 的**unknown 元素也要 retain**（rc_inc_unknown）——只按
        # is_heap 判会漏掉 tuple[int, object] 这类混合元组，容器销毁时多 dec
        # 一次把借用值提前释放（258/250 的 float 盒 double-free）。
        tk: int = tuple_elem_kind(m.imports, ets3)
        if tk == 3:
            tk = 2
        tvals: list[int] = []
        tfresh: list[int] = []
        i6: int = 0
        while i6 < len(n.kids):
            ety6: str = expr_type(m, env, n.kids[i6])
            ev6: int = gen_expr(m, f, env, n.kids[i6])
            ev6 = coerce(m, f, ev6, ety6, ets3[i6])
            if tk != 0:
                if fresh_take(f, ev6) == 1:
                    tfresh.append(ev6)
                elif is_heap(m.imports, ets3[i6]) == 1:
                    rc_inc(m, f, ev6)
                elif ets3[i6] == "unknown" or ty_union_domain(ets3[i6]) == 1:
                    rc_inc_unknown(m, f, ev6)
            tvals.append(ev6)
            i6 += 1
        tv: int = e_tuple_new(m, f, tvals, tt)
        rc_temp_push(m, f, tv)
        i6 = 0
        while i6 < len(tfresh):
            rc_temp_take(m, f, tfresh[i6])
            i6 += 1
        return tv
    if k == "SEQ" and n.head == "JoinedStr":
        if n.params == "template":
            return gen_template(m, f, env, n)
        return gen_joined(m, f, env, n)
    if k == "SEQ" and n.head == "Set":
        return gen_set_literal(m, f, env, n)
    if k == "LABELED" and n.head == "IfExp":
        return gen_ifexp(m, f, env, n)
    if k == "LABELED" and n.head == "Dict":
        return gen_dict_literal(m, f, env, n, "")
    unsup("expression kind " + k)
    return 0


def container_elem_ty_unk(imports_ctx: PyImportContext, ty: str) -> str:
    # T-COV cov-unk：list 下标/迭代专用的元素类型查询。元素是 typecheck
    # 的洞（list[unknown]：裸 list 注解或混合字面量）时返回 unknown —— stage0
    # 的下标读出静态类型就是 unknown（index.get 的 unknown 值面已建模），不是
    # 未建模形态；容器构造/写入面的未知元素仍走原 container_elem_ty 的
    # fail-closed（void 路径不能静默按机器字推断元素所有权）。
    et: str = container_elem_ty(imports_ctx, ty)
    if et == "":
        # 原生类元素（如 list[pathlib.Path]）的下标读出/写入走 container_elem_ty2 扩展。
        et = container_elem_ty2(imports_ctx, ty)
    if et == "" and imports_ctx.semantic.types.list_element(ty) == "unknown":
        return "unknown"
    # T-COV B15：unknown 接收者的下标读/写结果域是 unknown（stage0 同口径）。
    if et == "" and ty == "unknown":
        return "unknown"
    return et


def list_elem_ty2(m: IrMod, env: Env, n: Node) -> str:
    # list 字面量的元素类型：int/bool 归一为 int，出现 float 则整体 float
    # （stage0 的 usual arithmetic conversions）。 T-COV cov-unk：其余
    # 不同元素类型的 join 按 stage0 typecheck 退化成 unknown（混合字面量 =
    # list[unknown]；元素可能是标量/堆指针，所有权按元素静态类型分别算）。
    et: str = IR_INT
    if len(n.kids) > 0:
        if n.kids[0].kind == "BIN" and n.kids[0].head == "Starred":
            et = star_elem_ty(m, env, n.kids[0])
        else:
            et = expr_type(m, env, n.kids[0])
        if et == IR_NONE:
            # stage0 typecheck：[None] 的元素 join 退化成 unknown。
            et = "unknown"
        if (et != IR_INT and et != IR_STR and et != IR_BOOL and et != IR_FLOAT and
                et != "unknown" and et != "bytes" and et != "big" and not ty_is_range_ty(et)):
            # list[类] / list[dict[...]] 字面量（前端 [kid] / [d]）。
            # T-COV cov-unk：函数值（func(...) -> R）是堆元素，可入列表。
            if (not ty_is_cls(m.imports, et) and ty_is_list_ty(et) != 1 and not ty_is_dict_ty(et) and
                    not pymodcls_is_ty(m.imports, et) and ty_is_tuple_ty(et) != 1 and et[0:5] != "func(" and
                    et != "vthread" and et[0:5] != "chan[" and
                    # 生成器是 RC 堆对象（stage0 traits_of(Generator).heap），
                    # 可作列表元素（如 [g1(), g1()]）。
                    ty_is_generator_ty(et) == 0 and
                    # datetime / timedelta 是原生类堆对象（stage0
                    # ty_kind_traits.heap = true），可作列表元素。
                    not natcls_is_heap_ty(et)):
                unsup("list literal element type " + et)
    i: int = 0
    while i < len(n.kids):
        ti: str = ""
        if n.kids[i].kind == "BIN" and n.kids[i].head == "Starred":
            ti = star_elem_ty(m, env, n.kids[i])
        else:
            ti = expr_type(m, env, n.kids[i])
        if ti == IR_NONE:
            ti = "unknown"
        if ti != et:
            if et == "unknown" or ti == "unknown":
                et = "unknown"
            elif et == IR_FLOAT or ti == IR_FLOAT:
                if et == IR_BOOL or ti == IR_BOOL:
                    unsup("list literal bool/float mix")
                # P0：只有 int/float 数值组合归一为 float；float 与
                # str/容器等异构组合按 stage0 typecheck join 退化成 unknown
                # （此前一律 float，导致 [nan, 'x'] 推成 list[float]。
                if (et == IR_INT and ti == IR_FLOAT) or (et == IR_FLOAT and ti == IR_INT):
                    et = IR_FLOAT
                else:
                    et = "unknown"
            elif (et == "big" and ti in [IR_INT, IR_BOOL]) or (ti == "big" and et in [IR_INT, IR_BOOL]):
                for part in n.kids:
                    if part.head == "Starred":
                        unsup("mixed big sequence expansion")
                et = "big"
            elif (et == IR_INT and ti == IR_BOOL) or (et == IR_BOOL and ti == IR_INT):
                et = IR_INT
            else:
                et = "unknown"
        i += 1
    return et


# ── 0.904 B1 运行期健全性检查（stage0 lower/expr_assign_target emit_dyn_assign_check）──
def dyn_heap_elem(scope_ctx: PyImportContext, et: str) -> bool:
    # stage0 只对「堆元素列表」做运行期检查：class/str/bytes/list/dict/set/
    # tuple/Exception/file/generator/coroutine/func/type 对象（标量列表不拦）。
    if ty_is_cls(scope_ctx, et) or is_exc_name(et):
        return True
    if et == IR_STR or et == "bytes" or et == IR_FILE:
        return True
    if (ty_is_list_ty(et) == 1 or ty_is_dict_ty(et) or
            ty_is_set_ty(et) or ty_is_tuple_ty(et) == 1):
        return True
    if et[0:10] == "generator" or et[0:10] == "coroutine":
        return True
    if et.startswith("func(") or et.startswith("type[") or et == "type":
        return True
    return False


def dyn_assign_check(m: IrMod, f: IrFn, v: int, src_ty: str, want: str) -> None:
    # Any/unknown 值写入有标注目标时的运行期检查：list[类] 逐元素按类 id
    # isinstance（kind=2/cid），其他堆元素列表按 elem_kind==1（kind=4）。
    # 类实例本身不检查（cast/isinstance 动态写法不误伤，stage0 同口径）。
    if src_ty != "unknown" or not want.startswith("list[") or len(want) <= 6:
        return
    et: str = want[5:len(want) - 1]
    if dyn_target_needs_desc(m, et) and dyn_emit_nested_check(m, f, v, want):
        return
    if not dyn_heap_elem(m.imports, et):
        return
    if et == IR_STR or et == "bytes":
        code: int = tt_type_code(et)
        if code > 0:
            e_call_rt_void(m, f, "pa_dyn_check",
                           [v, e_const_int(m, f, 6), e_const_int(m, f, code)])
            return
    if ty_is_cls(m.imports, et):
        ci: int = cls_find(m.imports, et)
        if ci >= 0:
            e_call_rt_void(m, f, "pa_dyn_check",
                           [v, e_const_int(m, f, 2), e_const_int(m, f, m.imports.registry.items[ci].cid)])
            return
    e_call_rt_void(m, f, "pa_dyn_check", [v, e_const_int(m, f, 4), e_const_int(m, f, 0)])


# 按数据类的字段声明顺序合成方法，保留源码行号。
#   __repr__: return "<Qual>(" + "f=" + repr(self.f) + ", " + ... + ")"
#   __eq__  : if isinstance(other, <Qual>):
#                 __pa_dc_o: <Qual> = other
#                 return self.f == __pa_dc_o.f and ...
#             return False
# 合成节点行号统一 = 类定义行（stage0 同口径；IR 的 @行号契约）。
def dc_str_leaf(s: str, line: int) -> Node:
    n: Node = new_node("LEAF", "Constant(" + quote_str(s) + ")")
    n.line = line
    return n

def dc_name_leaf(nm: str, line: int) -> Node:
    n: Node = new_node("LEAF", "Name(" + nm + ")")
    n.line = line
    return n

def dc_self_attr(field: str, line: int) -> Node:
    n: Node = new_node("BIN", "Attribute(." + field + ")")
    n.line = line
    n.kids.append(dc_name_leaf("self", line))
    return n

def dc_bin_add(l: Node, r: Node, line: int) -> Node:
    n: Node = new_node("BIN", "BinOp(+)")
    n.line = line
    n.kids.append(l)
    n.kids.append(r)
    return n

def dc_call1(fname: str, arg: Node, line: int) -> Node:
    n: Node = new_node("CALL", "Call")
    n.line = line
    n.kids.append(dc_name_leaf(fname, line))
    add_group(n, "func:", n.kids)
    n.kids = []
    add_group(n, "args:", [arg])
    return n

def dc_fields_of(bs: list[Node]) -> list[str]:
    out: list[str] = []
    j: int = 0
    while j < len(bs):
        b: Node = bs[j]
        if b.kind == "LABELED" and b.head == "AnnAssign":
            tg: Node = grp(b, "target:")[0]
            if not is_name_expr(tg):
                unsup("dataclass field target")
            out.append(head_args(tg.head))
        j += 1
    return out

def dc_repr_node(m: IrMod, st: Node, bs: list[Node]) -> Node:
    line: int = st.line
    fn: Node = new_node("FUNCDEF", "FunctionDef(__repr__)")
    fn.line = line
    fn.dc_synth = 1
    fn.args_info.append(make_arg("self", "arg"))
    fn.pannot.append(Node())
    fn.params = format_params(fn.args_info)
    one_group(fn, "returns:", dc_name_leaf("str", line))
    fnames: list[str] = dc_fields_of(bs)
    acc: Node = dc_str_leaf(dc_display_name(m, st) + "(", line)
    j: int = 0
    while j < len(fnames):
        if j > 0:
            acc = dc_bin_add(acc, dc_str_leaf(", ", line), line)
        acc = dc_bin_add(acc, dc_str_leaf(fnames[j] + "=", line), line)
        acc = dc_bin_add(acc, dc_call1("repr", dc_self_attr(fnames[j], line), line), line)
        j += 1
    acc = dc_bin_add(acc, dc_str_leaf(")", line), line)
    ret: Node = new_node("BIN", "Return")
    ret.line = line
    ret.kids.append(acc)
    add_group(fn, "body:", [ret])
    return fn

def dc_eq_node(st: Node, bs: list[Node]) -> Node:
    line: int = st.line
    cname: str = head_args(st.head)
    fn: Node = new_node("FUNCDEF", "FunctionDef(__eq__)")
    fn.line = line
    fn.dc_synth = 1
    fn.args_info.append(make_arg("self", "arg"))
    fn.pannot.append(Node())
    # stage0：other 无注解（typecheck 后是 unknown 域，isinstance 走运行期探针）。
    fn.args_info.append(make_arg("other", "arg"))
    fn.pannot.append(Node())
    fn.params = format_params(fn.args_info)
    one_group(fn, "returns:", dc_name_leaf("bool", line))
    guard: Node = new_node("CALL", "Call")
    guard.line = line
    guard.kids.append(dc_name_leaf("isinstance", line))
    add_group(guard, "func:", guard.kids)
    guard.kids = []
    add_group(guard, "args:", [dc_name_leaf("other", line), dc_name_leaf(cname, line)])
    ifn: Node = new_node("IF", "If")
    ifn.line = line
    one_group(ifn, "branch(test):", guard)
    bd: list[Node] = []
    bind: Node = new_node("LABELED", "AnnAssign")
    bind.line = line
    one_group(bind, "target:", dc_name_leaf("__pa_dc_o", line))
    one_group(bind, "annotation:", dc_name_leaf(cname, line))
    one_group(bind, "value:", dc_name_leaf("other", line))
    bd.append(bind)
    ret: Node = new_node("BIN", "Return")
    ret.line = line
    fnames: list[str] = dc_fields_of(bs)
    if not fnames:
        ret.kids.append(dc_name_leaf("True", line))
    else:
        conj: Node = new_node("BIN", "BoolOp(and)")
        conj.line = line
        j: int = 0
        while j < len(fnames):
            cmp: Node = new_node("CMP", "Compare")
            cmp.line = line
            cmp.labels.append("==")
            cmp.kids.append(dc_self_attr(fnames[j], line))
            rhs: Node = new_node("BIN", "Attribute(." + fnames[j] + ")")
            rhs.line = line
            rhs.kids.append(dc_name_leaf("__pa_dc_o", line))
            cmp.kids.append(rhs)
            conj.kids.append(cmp)
            j += 1
        ret.kids.append(conj.kids[0] if len(conj.kids) == 1 else conj)
    bd.append(ret)
    add_group(ifn, "body:", bd)
    retf: Node = new_node("BIN", "Return")
    retf.line = line
    retf.kids.append(dc_name_leaf("False", line))
    add_group(ifn, "orelse:", [retf])
    add_group(fn, "body:", [ifn])
    return fn

def dc_expand_repr_eq(m: IrMod, st: Node, bs: list[Node]) -> None:
    has_repr: bool = False
    has_eq: bool = False
    j: int = 0
    while j < len(bs):
        b: Node = bs[j]
        if b.kind == "FUNCDEF":
            mn: str = head_args(b.head)
            if mn == "__repr__":
                has_repr = True
            elif mn == "__eq__":
                has_eq = True
        j += 1
    if not has_repr:
        bs.append(dc_repr_node(m, st, bs))
    if not has_eq:
        bs.append(dc_eq_node(st, bs))
