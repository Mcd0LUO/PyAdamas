# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_expr_type.py —— expr_type 类型推导。
# 顺序契约：lower_expr.py → lower_expr_type.py → lower_expr_a.py → lower_expr_gen.py → lower_expr2.py → lower_sequence_ops.py
# ── R43-SPLIT-HEADER 结束 ──
def expr_type(m: IrMod, env: Env, n: Node) -> str:
    k: str = n.kind
    if k == "AUG_VALUE":
        return n.head
    if k == "LABELED" and n.head == "Call" and desugar_call_ok(n):
        k = "CALL"  # B10：仅生成器表达式合成调用与 parser 的 CALL 同形
    if k == "LEAF":
        h: str = n.head
        if h[0:5] == "Name(":
            nm: str = head_args(h)
            if nm in ("True", "False"):
                return IR_BOOL
            # cov-class：类体求值命名空间（class_body_vals，先于
            # 局部槽/全局；类属性在局部槽之后，见下）。
            cbi: int = cb_val_find(m, nm)
            if cbi >= 0:
                return m.cb_tys[cbi]
            cst: str = comp_slot_ty_find(m, nm)
            if cst != "":
                return cst
            # B06：类名在值位置 = 运行期类对象单例（静态类型 type[C]）。
            # 类名全局槽在 setup_globals 里的类型文本就是 C；env 里该名字的类型
            # 也是 C 时按类值口径返回（同名局部变量类型不同则按普通名字）。
            if cls_find(m.imports, nm) >= 0:
                vi0: int = env.find(nm)
                if vi0 < 0 or env.tys[vi0] == nm:
                    return "type[" + nm + "]"
            vi: int = env.find(nm)
            if vi >= 0:
                return env.tys[vi]
            cai: int = cb_attr_find(m, nm)
            if cai >= 0:
                return m.cb_attr_tys[cai]
            gi: int = gfind(m, nm)
            if gi >= 0:
                return m.globals_t[gi]
            if cabi_is_alias(m, nm):
                # cimport 的别名是模块名（只作为 c.member 的接收者；
                # 单独取值无意义）。类型记成 cmod，值位置拒编。
                return "cmod"
            return unresolved_name_ty(m, env, nm)
        if h[0:9] == "Constant(":
            inner: str = const_inner(h)
            if inner in ("True", "False"):
                return IR_BOOL
            if inner == "None":
                return IR_NONE
            if node_has_label(n, "float"):
                return IR_FLOAT
            if len(inner) > 0 and (inner[0] == chr(34) or inner[0] == chr(39)):
                return IR_STR
            if len(inner) > 1 and inner[0] == "b" and (inner[1] == chr(34) or inner[1] == chr(39)):
                return "bytes"
            if inner.startswith("big "):
                return "big"
            if len(inner) > 3 and inner.endswith("u64"):
                return "u64"
            if len(inner) > 1 and inner[len(inner) - 1] == "j":
                return "complex"
            if inner.find(".") >= 0 or inner.find("e") >= 0:
                unsup("float constant")
            return IR_INT
        unsup("expr leaf " + h)
    if k == "BIN":
        h = n.head
        # B02：walrus 表达式的静态类型 = 被赋值 value 的类型。
        if h == "Go":
            return "vthread"
        if h == "NamedExpr":
            return expr_type(m, env, n.kids[1])
        if h == "Await":
            return await_result_ty(expr_type(m, env, n.kids[0]))
        # yield 表达式的静态类型 = send 值类型（本子集恒 unknown）。
        if h == "Yield" or h == "YieldFrom":
            return "unknown"
        if h[0:6] == "BinOp(":
            op: str = head_args(h)
            lt: str = expr_type(m, env, n.kids[0])
            rt: str = expr_type(m, env, n.kids[1])
            return binary_type(m.imports, op, lt, rt)
        if h == "Subscript":
            # 值位置的泛型别名（list[int] / dict[str, float]）：文本化结果。
            if is_name_expr(n.kids[0]):
                bn_al: str = head_args(n.kids[0].head)
                if bn_al in ("list", "dict", "tuple", "set") and env.find(bn_al) < 0 and gfind(m, bn_al) < 0:
                    return IR_STR
            if (len(n.kids) >= 1 and n.kids[0].kind == "SEQ" and
                    n.kids[0].head == "List" and len(n.kids[0].kids) == 0 and
                    not is_slice_node(n.kids[1])):
                # 空 list 字面量是元素洞 list[unknown]，
                # 下标取值类型 unknown（index.get 的 unknown 值面已建模）。
                return "unknown"
            bt: str = ty_opt_strip(expr_type(m, env, n.kids[0]))  # B02
            if bt == "unknown": return "unknown"
            if is_slice_node(n.kids[1]):
                # 用户类/模块类实例切片：__getitem__ 接收 slice 值，返回类型
                # 取方法返回类型（不再按内建容器切片语义拒绝）。
                if ty_is_cls(m.imports, bt) or pymodcls_is_ty(m.imports, bt):
                    if iter_m_total(m.imports, bt, "__getitem__", 1):
                        rt_s: str = iter_m_ret(m.imports, bt, "__getitem__")
                        if rt_s != "":
                            return rt_s
                    lci_s: int = cls_find(m.imports, bt)
                    if lci_s >= 0 and lk_dunder_total(m.imports.registry.items[lci_s], "__getitem__", 1):
                        rt_s = lk_ret_of(m.imports.registry.items[lci_s], "__getitem__")
                        if rt_s != "":
                            return rt_s
                sliced: str = m.semantic.types.subscript_result(bt, True)
                if sliced != "":
                    return sliced
                # time.struct_time 切片 = 9 元 int 元组（
                # StructTime 分支：ListSlice，
                # 返回 tuple[int, ...]）。
                if bt == IR_STRUCT_TIME:
                    return "tuple[int, ...]"
                return nonlist_slice_ty(m.imports, bt)
            # time.struct_time 下标 = int（9 个 int 的 list 形态）。
            if bt == IR_STRUCT_TIME:
                return IR_INT
            if bt == "buffer[float]":
                return IR_FLOAT
            if bt == "buffer[int]":
                return IR_INT
            pe0: str = ty_ptr_inner(bt)
            if pe0 != "":
                # C 指针解引用 p[i] 的静态类型 = 元素类型（f32 归一为 float）。
                if struct_find(m.semantic.c_imports, pe0) >= 0:
                    unsup("ptr[struct] scalar load " + pe0)
                if pe0 in ("f32", "float32"):
                    return IR_FLOAT
                return pe0
            if ty_is_range_ty(bt) or bt == "bytes":
                return IR_INT
            # deque 下标（Deque 分支：
            # 元素类型未知 → tc 类型仍是 unknown，print 等消费点走 unknown 面）。
            if bt == "collections.deque":
                return "unknown"
            if bt == IR_STR:
                # str 下标返回单字符 str（新的堆串）。
                it0: str = expr_type(m, env, n.kids[1])
                if it0 != IR_INT and it0 != IR_BOOL and not (m.policy.dynamic_values and it0 == "unknown"):
                    unsup("str index type " + it0)
                return m.semantic.types.subscript_result(bt, False)
            if ty_is_tuple_ty(bt) == 1:
                idxn: Node = n.kids[1]
                if idxn.kind != "LEAF" or not idxn.head.startswith("Constant("):
                    return m.semantic.types.tuple_variadic_element(bt)
                iv: int = int(const_inner(idxn.head))
                if iv < 0:
                    return m.semantic.types.tuple_variadic_element(bt)
                return m.semantic.types.tuple_element(bt, iv)
            # cover1：类实例下标的结果类型 = __getitem__ 返回注解。
            # 继承来的 __getitem__ 按 lk_* 展开表取返回类型。
            if ty_is_cls(m.imports, bt) or pymodcls_is_ty(m.imports, bt):
                if iter_m_total(m.imports, bt, "__getitem__", 1):
                    rt0: str = iter_m_ret(m.imports, bt, "__getitem__")
                    if rt0 == "":
                        unsup("subscript base type " + bt)
                    return rt0
                lci0: int = cls_find(m.imports, bt)
                if lci0 >= 0 and lk_dunder_total(m.imports.registry.items[lci0], "__getitem__", 1):
                    rt0 = lk_ret_of(m.imports.registry.items[lci0], "__getitem__")
                    if rt0 == "":
                        unsup("subscript base type " + bt)
                    return rt0
                unsup("subscript base type " + bt)
            # G11：dict 下标读的值类型来自 dict[K, V] 注解。
            if m.semantic.types.dict_key(bt) != "":
                return m.semantic.types.subscript_result(bt, False)
            it: str = expr_type(m, env, n.kids[1])
            # bool 下标是 int 子类型（index.get 的 coerce
            # bool→int 无指令），放行。
            if (it != IR_INT and it != IR_BOOL and not is_fixed_wide_ty(it) and
                    not (m.policy.dynamic_values and it == "unknown")):
                if n.line > 0:
                    m.cur_line = n.line
                unsup("subscript index type " + it)
            et: str = container_elem_ty_unk(m.imports, bt)
            if et == "":
                unsup("subscript base type " + bt)
            return et
        if h[0:11] == "Attribute(.":
            attr: str = h[11:len(h) - 1]
            ci_c: int = cabi_member(m, n, env, 0)
            if ci_c >= 0:
                return cabi_member_ty(m.semantic.c_imports.rows[ci_c])
            # B06：类对象值（type[C]）的 __name__ → 运行期类名。
            if attr == "__name__" and class_val_ty(m, env, n.kids[0]) != "":
                return IR_STR
            # 网关：native 模块常量（math.pi/os.sep/sys.maxsize/...）。
            mv: PyMemberRef = mod_resolve_attr(m.imports, n)
            if mv.kind == 1:
                if mod_const_row(m.options, mv.mod, mv.member) == "":
                    unsup("import " + mv.mod + " member " +
                          mv.member + " must be called (函数值未建模)")
                return mod_const_ty(m.options, mv.mod, mv.member)
            if mv.kind == 2:
                unsup("import " + mv.mod + " member " + mv.member +
                      " (模块成员表未建模)")
            # 纯 Python stdlib 源模块成员（模块编译管线，pymod_attr_resolve）。
            pv: PyMemberRef = pymod_attr_resolve(m.imports, n)
            if pv.kind == 1:
                return pymod_member_ty_text(m.imports, pv.mod, pv.member)
            if pv.kind == 2:
                return pymod_member_ty_text(m.imports, pv.mod, pv.member)
            if pv.kind == 3:
                unsup("import " + pv.mod + " member " + pv.member +
                      " (模块成员表未建模)")
            if pv.kind == 4:
                # 模块类作为值（`C = queue.Queue` / isinstance 等）。
                pci4v: int = pymodcls_of_attr(m.imports, pv.mod, pv.member)
                if pci4v >= 0:
                    return "type[" + m.imports.layouts[pci4v].ty + "]"
                return "type[" + pymodcls_type(pv.mod, pv.member) + "]"
            if is_sys_mod(n.kids[0]):
                if attr == "argv":
                    return "list[str]"
                if attr == "executable":
                    return IR_STR
                if attr in ("flags", "float_info"):
                    return "sys." + attr
                if attr == "version_info":
                    # sys.version_info = (3, 14, 4, "final", 0)（编译期快照）。
                    return "tuple[int, int, int, str, int]"
                if attr in ("stdout", "stderr", "stdin"):
                    return IR_FILE
                unsup("sys." + attr)
            # os.environ（运行期 dict[str,str] 只读快照；
            # builtin_value 分支同口径）。
            if is_os_mod(n.kids[0]) and attr == "environ":
                return "dict[str, str]"
            if is_time_mod(n.kids[0]):
                unsup("time." + attr)
            # 类名接收者 C.x 单独解析，不能把 C 当实例求值。
            rc0: Node = n.kids[0]
            if is_name_expr(rc0):
                cn0: str = head_args(rc0.head)
                cci0: int = cls_find(m.imports, cn0)
                if cci0 >= 0:
                    # @staticmethod 在类接收者上的值 = 普通函数值。
                    mi0x: int = cls_lk_find(m.imports.registry.items[cci0], attr)
                    if mi0x >= 0 and m.imports.registry.items[cci0].lk_kinds[mi0x] == 1:
                        own0: Cls = m.imports.registry.items[m.imports.registry.items[cci0].lk_owner[mi0x]]
                        j0x: int = m.imports.registry.items[cci0].lk_own[mi0x]
                        return ty_func(method_bound_ptys(own0, j0x,
                                       m.imports.registry.items[cci0].lk_ptys[mi0x], 0),
                                       m.imports.registry.items[cci0].lk_rets[mi0x])
                    # 类接收者读 @classmethod = 绑定静态类对象的函数值。
                    if mi0x >= 0 and m.imports.registry.items[cci0].lk_kinds[mi0x] == 2:
                        return classmethod_value_ty(m.imports, m.imports.registry.items[cci0], mi0x)
                    if cls_cattr_owner(m.imports, m.imports.registry.items[cci0], attr) < 0:
                        unsup("attribute ." + attr + " is not a field")
                    return cls_cattr_ty(m.imports, m.imports.registry.items[cci0], attr)
            bt2: str = ty_opt_strip(expr_type(m, env, n.kids[0]))  # B02
            # 值类型 struct / ptr[struct] 的字段类型（C 布局表）。
            sb2: str = struct_base_ty(m.semantic.c_imports, bt2)
            if sb2 != "":
                return struct_field_ty(m.semantic.c_imports, sb2, attr)
            if bt2 in ("tstring.template", "tstring.interpolation"):
                return template_member(bt2, attr)[1]
            if bt2 == "complex" and (attr in ("real", "imag")):
                return IR_FLOAT
            # B04：os.uname() 结果对象属性（posix.uname_result；5 个 str 字段）。
            if bt2 == "posix.uname_result":
                if uname_field_idx(attr) < 0:
                    unsup("posix.uname_result has no attribute " + attr)
                return IR_STR
            # time.struct_time 的 tm_* 字段（9 个 int；
            # StructTime 分支同口径）。
            if bt2 in ("sys.flags", "sys.float_info"):
                return sys_record_ty(bt2, attr)
            if bt2 == IR_STRUCT_TIME:
                if struct_time_field_idx(attr) < 0:
                    unsup("'time.struct_time' object has no attribute '" + attr + "'")
                return IR_INT
            # os.stat_result 的 st_* 字段（10 个 int；
            # StatResult 分支同口径）。
            if bt2 == IR_STAT_RESULT:
                if stat_result_field_idx(attr) < 0:
                    unsup("'os.stat_result' object has no attribute '" + attr + "'")
                return IR_INT
            if bt2 == "slice":
                if attr in ("start", "stop", "step"):
                    return "int | None" if m.policy.dynamic_values else IR_INT
                unsup("slice attribute ." + attr)
            if ty_is_range_ty(bt2):
                return range_attr_ty(attr)
            nat_attr: str = natcls_attr_ty(bt2, attr)
            if nat_attr != "":
                return nat_attr
            # 异常值的内置属性：
            # args → tuple[str, ...]，cause/context → Exception | None。
            if is_exc_value_ty(m.imports, bt2):
                if attr == "args":
                    return "tuple[str, ...]"
                if attr in ("__cause__", "__context__"):
                    return IR_EXC_OPT
                if attr == "__suppress_context__":
                    return IR_BOOL
                unsup("exception attribute ." + attr)
            # type(e) 结果的 __name__（retype(tv, t_str())）。
            if bt2 == "type":
                if attr == "__name__":
                    return IR_STR
                unsup("type attribute ." + attr)
            # 模块链：file 对象属性（expr_assign 的 TyKind::File 分支；
            # configparser.read_file 的 `src = f.name`）。
            if bt2 == IR_FILE:
                if attr == "closed":
                    return IR_BOOL
                if (attr == "name" or attr == "mode" or attr == "encoding" or
                        attr == "errors"):
                    return IR_STR
                unsup("file attribute ." + attr)
            # B02：unknown 值域（含显式联合）接收者的运行期属性读
            # （pa_dyn_get_attr 路径，结果静态类型 unknown）。
            if ty_union_domain(bt2) == 1:
                return "unknown"
            # 内建容器/str 方法的绑定值（xs.append / s.upper 作函数值）。
            bb1: str = builtin_bound_fty(m.imports, bt2, attr)
            if bb1 != "":
                return bb1
            ci2: int = cls_find(m.imports, bt2)
            if ci2 < 0:
                # 类对象值（type[C]）的属性类型 —— 类属性按声明类解析。
                if bt2.startswith("type["):
                    cci2: int = cls_find(m.imports, bt2[5:len(bt2) - 1])
                    if cci2 >= 0 and cls_cattr_owner(m.imports, m.imports.registry.items[cci2], attr) >= 0:
                        return cls_cattr_ty(m.imports, m.imports.registry.items[cci2], attr)
                    pci2c: int = pymodcls_by_ty(m.imports, bt2[5:len(bt2) - 1])
                    if pci2c >= 0:
                        cat: str = pymodcls_cattr_ty(m.imports, pci2c, attr)
                        if cat != "":
                            return cat
                # 模块类实例属性（property getter 走 vcall；注解字段走布局）。
                pci2: int = pymodcls_by_ty(m.imports, bt2)
                if pci2 >= 0:
                    return pymodcls_attr_ty(m.imports, pci2, attr)
                unsup("attribute on " + bt2)
            if cls_lk_find(m.imports.registry.items[ci2], "__getattribute__") >= 0:
                override: str = cls_lk_ret(m.imports.registry.items[ci2], "__getattribute__")
                return override if override != "" else "unknown"
            fi2: int = cls_field_find(m.imports.registry.items[ci2], attr)
            if fi2 < 0:
                # property getter 的返回类型。
                pg2: int = prop_getter_idx(m.imports.registry.items[ci2], attr)
                if pg2 >= 0:
                    po2: int = m.imports.registry.items[ci2].prop_getter_owners.get(attr, ci2)
                    return m.imports.registry.items[po2].method_rets[pg2]
                # cov-class：实例读类属性（窄子集：无派生覆盖/无 COW）。
                if cls_cattr_owner(m.imports, m.imports.registry.items[ci2], attr) >= 0:
                    return cls_cattr_ty(m.imports, m.imports.registry.items[ci2], attr)
                if cls_lk_find(m.imports.registry.items[ci2], attr) >= 0:
                    return bound_value_type(m.imports, m.imports.registry.items[ci2], attr)
                hook: str = cls_lk_ret(m.imports.registry.items[ci2], "__getattr__")
                return hook if hook != "" else "unknown"
            return m.imports.registry.items[ci2].field_tys[fi2]
        if h[0:8] == "UnaryOp(":
            op = head_args(h)
            ot: str = expr_type(m, env, n.kids[0])
            if is_num_ty(ot) == 0:
                ur: str = dunder_unary_ret(m.imports, dunder_unary_name(op), ot)
                if ur != "":
                    return ur
            if op == "+":
                # typecheck：一元 + 的结果类型 = 操作数类型（bool→int）。
                if ot == IR_BOOL:
                    return IR_INT
                return ot
            if op == "-":
                # timedelta 的一元负号（typecheck：结果类型 = timedelta）。
                if natcls_td_ty(ot) == 1:
                    return "timedelta"
                if ot == "complex":
                    return ot
                if ot == "big":
                    return "big"
                if ot == IR_FLOAT:
                    return IR_FLOAT
                if is_fixed_wide_ty(ot):
                    return ot
                # unknown 的一元负（expr_ops：结果 unknown，
                # 运行期按标签分派 int / boxed float）。
                if ot == "unknown":
                    return "unknown"
                if ot != IR_INT and ot != IR_BOOL:
                    unsup("unary - on non-int")
                return IR_INT
            if op == "not":
                return IR_BOOL
            if op == "~":
                if ot == "big":
                    return "big"
                if is_fixed_wide_ty(ot):
                    return ot
                if ot == "unknown":
                    return ot
                if ot != IR_INT and ot != IR_BOOL:
                    unsup("unary ~ on non-int")
                return IR_INT
            unsup("unary op " + op)
        if h[0:7] == "BoolOp(":
            # 值语义 BoolOp：结果类型 = 各操作数的 join（typecheck
            # BoolOp 分支）：
            #   * 任一侧 big + 其它域 → unknown；float 与 int/bool 混 → unknown
            #     （运行期按选中的值动态分派）；
            #   * 其余逐对 join（int/bool→int、容器同壳逐元素 join、不同域→unknown）。
            t0: str = expr_type(m, env, n.kids[0])
            joined: str = t0
            has_big: bool = False
            has_other: bool = False
            has_float: bool = False
            has_int: bool = False
            if t0 == "big":
                has_big = True
            else:
                has_other = True
            if t0 == IR_FLOAT:
                has_float = True
            if t0 == IR_INT or t0 == IR_BOOL:
                has_int = True
            i: int = 1
            while i < len(n.kids):
                ti: str = expr_type(m, env, n.kids[i])
                if ti == "big":
                    has_big = True
                else:
                    has_other = True
                if ti == IR_FLOAT:
                    has_float = True
                if ti == IR_INT or ti == IR_BOOL:
                    has_int = True
                joined = boolop_join_ty(m.imports, joined, ti)
                i += 1
            if has_big and has_other:
                return "unknown"
            if has_float and has_int:
                return "unknown"
            return joined
        unsup("expr bin " + h)
    if k == "CMP":
        if len(n.labels) < 1 or len(n.kids) != len(n.labels) + 1:
            unsup("malformed comparison")
        return IR_BOOL
    if k == "CALL":
        fk: list[Node] = grp(n, "func:")
        if len(fk) != 1:
            unsup("call func shape")
        fn0: Node = fk[0]
        # sizeof → int；addr(struct) → ptr[struct]；struct 名构造 → struct。
        if is_name_expr(fn0):
            cbn0: str = head_args(fn0.head)
            if cbn0 == "sizeof" and struct_builtin_free(m, env, cbn0):
                return IR_INT
            if cbn0 == "addr" and struct_builtin_free(m, env, cbn0):
                argsa: list[Node] = maybe_grp(n, "args:")
                if len(argsa) != 1:
                    return "unknown"
                ta: str = expr_type(m, env, argsa[0])
                sba: str = struct_base_ty(m.semantic.c_imports, ta)
                if sba != "":
                    return "ptr[" + sba + "]"
                return ta
            if struct_find(m.semantic.c_imports, cbn0) >= 0:
                return cbn0
        if is_attribute_expr(fn0):
            sattr0: str = c_struct_attr_name(m, fn0)
            if sattr0 != "" and struct_find(m.semantic.c_imports, sattr0) >= 0:
                return sattr0
            attr0: str = method_attr_name(fn0)
            pcc0: int = pymodcls_expr_class(m.imports, fn0.kids[0])
            if pcc0 >= 0:
                prow0: int = pymodcls_method_owner(m.imports, pcc0, attr0)
                if prow0 < 0:
                    unsup("module class " + m.imports.layouts[pcc0].name + " has no method " + attr0)
                if m.imports.methods[prow0].signature.ret == "":
                    unsup("module class " + m.imports.layouts[pcc0].name + "." + attr0 +
                          " return type not annotated (inference not modeled)")
                if m.imports.methods[prow0].kind == 1 or m.imports.methods[prow0].kind == 2:
                    return m.imports.methods[prow0].signature.ret
                unsup("module class " + m.imports.layouts[pcc0].name + "." + attr0 +
                      " instance method on class receiver not modeled")
            cf_c: int = cabi_member(m, fn0, env, 1)
            if cf_c >= 0:
                return cabi_ret_ty(m.semantic.c_imports.rows[cf_c])
            # T-COV B04：itertools.chain.from_iterable（语法形态特判；先于
            # asyncio/natcls 的成员解析，避免对中间 Attribute 求类型）。
            if it_is_fromiter(m.imports, fn0):
                return it_fromiter_ret(m, env, n)
            # 模块链：super().<m>(...) 的结果类型 = 基类实现的返回类型。
            if is_super_receiver(fn0.kids[0]):
                rt0: str = super_method_ret_ty_cls(m, env.receiver_type,
                                                   fn0.head[11:len(fn0.head) - 1])
                if rt0 == "":
                    unsup("super() method return type not modeled")
                return rt0
            asyrt: str = asyncio_attr_ret(m, env, n)
            if asyrt != "":
                return asyrt
            nck2: str = natcls_callee_ret(m, env, n, fn0)
            if nck2 != "":
                return nck2
            # 网关：native 模块成员调用（math.sqrt/os.path.exists/...）。

            tcall: str = type_attr_call_ty(m, env, fn0, n)
            if tcall != "":
                return tcall
            mv: PyMemberRef = mod_resolve_attr(m.imports, fn0)
            if mv.kind == 1:
                if mv.mod == "json":
                    return json_ret(m, env, n, mv.member)
                rty: str = mod_fn_ret_ty(mv.mod, mv.member)
                if rty == "":
                    if mv.mod == "os.path" and mv.member == "join":
                        return IR_STR
                    srty: str = mod_special_ret_ty(m, env, n, mv.mod, mv.member)
                    if srty != "": return srty
                    unsup("import " + mv.mod + " member " +
                          mv.member + " 不可调用")
                return rty
            if mv.kind == 2:
                unsup("import " + mv.mod + " member " + mv.member +
                      " (模块成员表未建模)")
            # 纯 Python stdlib 源模块成员调用。
            pv2: PyMemberRef = pymod_attr_resolve(m.imports, fn0)
            if pv2.kind == 1:
                ret_copy: str = pymod_ret_ty_text(m.imports, pv2.mod, pv2.member)
                return pymod_special_result(m, env, n, pv2.mod, pv2.member, ret_copy)
            if pv2.kind == 2:
                unsup("import " + pv2.mod + " member " + pv2.member +
                      " 不可调用 (常量)")
            if pv2.kind == 3:
                unsup("import " + pv2.mod + " member " + pv2.member +
                      " (模块成员表未建模)")
            if pv2.kind == 4:
                pci4: int = pymodcls_of_attr(m.imports, pv2.mod, pv2.member)
                if pci4 >= 0:
                    return m.imports.layouts[pci4].ty
                return pymodcls_type(pv2.mod, pv2.member)
            if pv2.kind == 5:
                # T-COV B04：itertools 原生成员（结果类型按实参特化）。
                if pv2.mod == "functools":
                    return ft_call_ret(m, env, n, pv2.member)
                return it_call_ret(m, env, n, pv2.member)
            attr0: str = method_attr_name(fn0)
            if is_sys_mod(fn0.kids[0]):
                if attr0 == "exit":
                    return IR_NONE
                unsup("sys." + attr0 + "()")
            if is_time_mod(fn0.kids[0]):
                if attr0 == "perf_counter":
                    return IR_FLOAT
                unsup("time." + attr0 + "()")
            bty0: str = ty_opt_strip(expr_type(m, env, fn0.kids[0]))  # B02
            if bty0 == "dylib":
                return lazy_result(m, env, n)
            if bty0 == "complex" and attr0 == "conjugate":
                return "complex"
            if bty0[0:5] == "chan[":
                if attr0 == "send":
                    return IR_NONE
                if attr0 == "recv":
                    return bty0[5:len(bty0) - 1]
                unsup("channel method " + attr0)
            # B06：类对象值接收者（type[C]）按类接收者取方法返回类型。
            if bty0[0:5] == "type[" and len(bty0) > 6 and bty0[len(bty0) - 1] == "]":
                bty0 = bty0[5:len(bty0) - 1]
            if bty0 == IR_FILE:
                if attr0 == "write":
                    return IR_INT
                # G8：read/readline 返回新串；close/flush 返回 None。
                if attr0 in ("read", "readline"):
                    return IR_STR
                # T-COV B05：file.readlines(hint) → list[str]。
                if attr0 == "readlines":
                    return "list[str]"
                if attr0 in ("close", "flush"):
                    return IR_NONE
                # 文件方法余项（返回类型与 lower_call.gen_file_misc 对齐）：
                # tell/fileno/seek/truncate -> int；isatty/readable/writable/
                # seekable -> bool；writelines -> None。
                if (attr0 == "tell" or attr0 == "fileno" or attr0 == "seek" or
                        attr0 == "truncate"):
                    return IR_INT
                if (attr0 == "isatty" or attr0 == "readable" or attr0 == "writable" or
                        attr0 == "seekable"):
                    return IR_BOOL
                if attr0 == "writelines":
                    return IR_NONE
                unsup("file method ." + attr0)
            if bty0 == "bytes" and attr0 == "decode":
                return IR_STR
            if bty0 == "bytes":
                return bytes_method_ret_ty(attr0)
            if bty0 == IR_STR and attr0 == "encode":
                return "bytes"
            if m.semantic.types.dict_key(bty0) != "" and attr0 == "get":
                return dict_get_ty(m, env, n, bty0)
            if attr0 == "pop" and ty_is_dict_ty(bty0):
                if dict_mixed_default(m, env, maybe_grp(n, "args:"), m.semantic.types.dict_value(bty0)):
                    return "unknown"
            if ty_is_set_ty(bty0) and (attr0 == "union" or attr0 == "intersection" or
                    attr0 == "difference" or attr0 == "symmetric_difference"):
                sd1: list[Node] = maybe_grp(n, "args:")
                if len(sd1) != 1:
                    unsup("set method " + attr0 + " argument count")
                return set_expr_join_ty(m.imports, bty0, expr_type(m, env, sd1[0]))
            ci0: int = cls_find(m.imports, bty0)
            if ci0 >= 0:
                mi0: int = cls_lk_find(m.imports.registry.items[ci0], attr0)
                if mi0 < 0:
                    hook_ty: str = callable_member_sig(m.imports.registry.items[ci0], attr0)
                    if hook_ty != "":
                        return indirect_ret_type(hook_ty)
                    unsup("class method ." + attr0)
                return m.imports.registry.items[ci0].lk_rets[mi0]
            pci0: int = pymodcls_by_ty(m.imports, bty0)
            if pci0 >= 0:
                prt: str = pymodcls_method_ret(m.imports, pci0, attr0)
                if prt == "":
                    unsup("module class " + bty0 + "." + attr0 +
                          " return type not annotated (inference not modeled)")
                return prt
            nret_m: str = natcls_meth_ret_ty_call(m, env, n, bty0, attr0)
            if nret_m != "":
                return nret_m
            if generator_elem_ty(bty0) != "":
                if attr0 == "close" and m.policy.generator_protocol:
                    return "unknown"
                return gen_method_ret_ty2(attr0, bty0)
            return method_ret_ty(m, env, attr0, bty0)
        # cov-class：类泛型下标构造 `C[int](...)` 的静态类型 = C（擦除）。
        if fn0.kind == "BIN" and fn0.head == "Subscript" and len(fn0.kids) == 2:
            if is_name_expr(fn0.kids[0]):
                gcn0: str = head_args(fn0.kids[0].head)
                if cls_find(m.imports, gcn0) >= 0:
                    return gcn0
        if is_name_expr(fn0):
            cnm: str = head_args(fn0.head)
            if cls_find(m.imports, cnm) >= 0:
                return cnm
            # B06：类对象值当构造器（静态类型 type[C]）的构造结果类型 = C。
            cvt0: str = class_val_ty(m, env, fn0)
            if cvt0 != "":
                return cvt0[5:len(cvt0) - 1]
            # 网关：from <native> import <fn> 之后的名字调用。
            native_call: PyMemberRef = mod_resolve_call_name(m.imports, cnm)
            if native_call.kind == 1:
                # B07：from-import 绑定名调用的结果类型（asyncio 成员走
                # asyncio_call 规则，其余走 native 成员表）。
                nrt: str = mod_res_call_ret(m, env, n, native_call.mod, native_call.member)
                if nrt == "":
                    if native_call.mod == "os.path" and native_call.member == "join":
                        return IR_STR
                    unsup("import " + native_call.mod + " member " +
                          native_call.member + " 不可调用")
                return nrt
            nimp: str = natcls_imp_call_ty(m, env, n, cnm)
            if nimp != "":
                return nimp
            # T-COV B04：from itertools import <原生成员> 之后的名字调用。
            itr0: str = it_imp_call_ret(m, env, n, cnm)
            if itr0 != "":
                return itr0
            # from functools import <原生成员> 之后的名字调用。
            ftr0: str = ft_imp_call_ret(m, env, n, cnm)
            if ftr0 != "":
                return ftr0
            # from <纯 Python 模块> import 成员之后的名字调用。
            frt_i: PySymbolBinding = pymod_from_row(m.imports, cnm)
            if frt_i.kind > 0:
                frt: str = pymod_from_ret(m.imports, cnm)
                if frt == "":
                    unsup("from-import " + cnm + " 不可调用")
                return frt
            if builtin_name_shadowed(m, env, cnm):
                return shadowed_call_ret_ty(m, env, n, fn0, cnm)
            # issubclass 常量折叠 → bool。
            if cnm == "issubclass":
                return IR_BOOL
            if cnm == "range" and value_func_ty(m, env, cnm) == "":
                return range_call_ty(m, env, n)
            if cnm == "type":
                # R-COV / B13：type(x) → type（TyKind::TypeObj，IR 文本 "type"）。
                # 值面（异常值运行期类名 / 非异常值 const 类型名）由 lower_call 分派。
                tb0: list[Node] = maybe_grp(n, "args:")
                if len(tb0) != 1:
                    unsup("type argument count")
                return "type"
            if cnm == "slice":
                tb1: list[Node] = maybe_grp(n, "args:")
                if len(tb1) < 1 or len(tb1) > 3:
                    unsup("slice argument count")
                return "slice"
            if cnm in ("make_chan", "join", "sleep"):
                if env.find(cnm) < 0 and gfind(m, cnm) < 0 and fn_find(m, cnm) <= 0:
                    if cnm == "make_chan":
                        return vt_chan_ty(n)
                    return IR_NONE
            if cnm == "print":
                return IR_NONE
            if cnm == "complex":
                return "complex"
            if cnm in ("buffer", "buffer_f32"):
                return "buffer[float]"
            if cnm == "buffer_i32":
                return "buffer[int]"
            if cnm in ("len", "len_bytes"):
                return IR_INT
            if cnm == "int":
                ib0: list[Node] = maybe_grp(n, "args:")
                if len(ib0) == 1 and expr_type(m, env, ib0[0]) == "big":
                    return "big"
                return IR_INT
            if cnm == "float":
                return IR_FLOAT
            if cnm == "bool":
                # cov-set：bool(x) 的静态结果类型（实现见 lower_builtin2）。
                return IR_BOOL
            if cnm == "cast_u64":
                return "u64"
            # G1：cast_i64 是 cast_u64 的符号版（同宽重解释/截断），结果 IR 类型恒 int。
            if cnm == "cast_i64":
                return IR_INT
            if cnm == "bytes":
                return "bytes"
            if cnm == "pow":
                # covunk：内建 pow 的静态结果类型（实现见 lower_for_cls）。
                return builtin_pow_ret_ty(m, env, n)
            if cnm == "abs":
                ab0: list[Node] = maybe_grp(n, "args:")
                if len(ab0) != 1:
                    unsup("abs argument count")
                abs_ty: str = expr_type(m, env, ab0[0])
                if abs_ty == "complex":
                    return IR_FLOAT
                abs_ret: str = dunder_unary_ret(m.imports, "__abs__", abs_ty)
                if abs_ret != "":
                    return abs_ret
                if abs_ty == IR_FLOAT or abs_ty == "big":
                    return abs_ty
                return IR_INT
            if cnm == "round":
                rb0: list[Node] = maybe_grp(n, "args:")
                if len(rb0) == 0 or len(rb0) > 2:
                    unsup("round argument count")
                rt0: str = expr_type(m, env, rb0[0])
                if rt0 == "big":
                    # covunk：round(big, n) → big（pa_big_round）。
                    return "big"
                if round_signed_input(rb0[0], rt0):
                    # covunk：round(int[, n]) → int（pa_round_i64 / 1 参恒等）。
                    return IR_INT
                if rt0 != IR_FLOAT:
                    unsup("round on non-float")
                if len(rb0) == 1:
                    return IR_INT
                return IR_FLOAT
            if cnm == "str":
                return IR_STR
            if cnm == "sum":
                # sum 的静态结果由元素和可选初始值共同决定。
                return sum_builtin_ret_ty(m, env, n)
            if cnm == "sorted":
                sd0: list[Node] = maybe_grp(n, "args:")
                if len(sd0) != 1:
                    unsup("sorted argument count")
                std0: str = sorted_input_ty(m, env, sd0[0])
                # B13：sorted(str) → list[str]、sorted(unknown) → list[unknown]
                # （stage0 seq_as_list 的物化口径；元素洞在运行时按 unknown 比较）。
                if std0 == "unknown":
                    return "list[unknown]"
                if std0 == "bytes" or ty_is_range_ty(std0):
                    return "list[int]"
                if std0 == IR_STR:
                    return "list[str]"
                # 生成器：物化成 list[Y] 后排序（stage0 seq_as_list 的 Generator 分支）。
                gsd0: str = generator_elem_ty(std0)
                if gsd0 != "":
                    return "list[" + gsd0 + "]"
                # covunk：sorted 的结果类型 = 实参列表类型（元素 kind 按
                # sorted_kind_ty 补第 2 实参）。
                # T-COV B17：tuple 入参（运行期同表示）结果类型 list[元素]。
                if ty_is_list_ty(std0) == 0:
                    return sk_sort_seq_ret(m.imports, std0)
                if sorted_kind_ty(m.imports, std0) < 0:
                    unsup("sorted on " + std0)
                return std0
            if cnm == "repr":
                return IR_STR
            if cnm == "format":
                return IR_STR
            if cnm == "ord":
                return IR_INT
            if cnm == "chr":
                return IR_STR
            # G8：open() 返回 file 堆对象（stage0 t_file()）。
            if cnm == "open":
                return IR_FILE
            # list(x) 静态结果类型（空表 = list[unknown] → fail-closed）。
            if cnm == "list":
                lb0: list[Node] = maybe_grp(n, "args:")
                if not lb0:
                    return "list[unknown]"
                if len(lb0) != 1:
                    unsup("list argument count")
                lt0: str = expr_type(m, env, lb0[0])
                if ty_is_tuple_ty(lt0) == 1:
                    return "list[" + tuple_iter_elem_ty(m.imports, lt0) + "]"
                if lt0 == IR_STR:
                    return "list[str]"
                if ty_is_list_ty(lt0) == 1:
                    return lt0
                if ty_is_range_ty(lt0):
                    return "list[int]"
                # T-COV B05：list(bytes) → list[int]（pa_bytes_to_list）。
                if lt0 == "bytes":
                    return "list[int]"
                if ty_is_set_ty(lt0): return set_to_list_ty(m.imports, lt0)
                # 模块链：list(unknown) 静态类型 = list[unknown]（stage0 tc 同）。
                if lt0 == "unknown":
                    return "list[unknown]"
                if lt0 == "collections.deque":
                # B04：list(deque) 的 tc 类型是 list[unknown]（IR 侧 vreg 文本 list[int]）。
                    return "list[unknown]"
                # cover1：list(类实例) 且 __iter__ 返回生成器 → list[元素]。
                uct0: str = user_iter_list_ty(m.imports, lt0)
                if uct0 != "":
                    return uct0
                # 经典 __iter__/__next__ 协议单独定型，不扩展共享生成器分支。
                cct0: str = classic_iter_elem_ty(m.imports, lt0)
                if cct0 != "":
                    return cct0
                if generator_elem_ty(lt0) != "": return "list[" + generator_elem_ty(lt0) + "]"
                eci_t: int = enum_cls_of_ty(m.imports, lt0)
                if eci_t >= 0:
                    return "list[" + m.imports.registry.items[eci_t].name + "]"
                eci_tm: int = pymodcls_enum_of_class_ty(m.imports, lt0)
                if eci_tm >= 0:
                    return "list[" + m.imports.layouts[eci_tm].ty + "]"
                unsup("list(" + lt0 + ")")
            # T-COV：dict()/dict(d) 与 divmod 的静态结果类型（实现见 lower_op）。
            if cnm == "dict":
                return builtin_dict_ty(m, env, n)
            if cnm in ("isinstance", "callable"):
                return IR_BOOL
            if cnm == "dir":
                return "list[str]"
            if cnm == "divmod":
                return builtin_divmod_ty(m, env, n)
            # iter(x)/next(x) 的静态结果类型（类实例走 __iter__/__next__）。
            if cnm == "reversed":
                rev_args: list[Node] = maybe_grp(n, "args:")
                if len(rev_args) == 1:
                    rev_t: str = expr_type(m, env, rev_args[0])
                    if iter_m_total(m.imports, rev_t, "__reversed__", 0):
                        return iter_m_ret(m.imports, rev_t, "__reversed__")
            if cnm in ("anext", "aiter"):
                async_args: list[Node] = maybe_grp(n, "args:")
                if cnm == "anext" and len(async_args) == 2 and ty_is_asyncgen(expr_type(m, env, async_args[0])):
                    return mk_coro_ty("unknown")
                if len(async_args) == 1:
                    async_ty: str = expr_type(m, env, async_args[0])
                    if ty_is_asyncgen(async_ty):
                        return async_ty if cnm == "aiter" else aiter_meth_ty(async_ty, "__anext__")
            if cnm == "iter":
                ai: list[Node] = maybe_grp(n, "args:")
                if len(ai) != 1:
                    unsup("iter argument count")
                it0: str = expr_type(m, env, ai[0])
                if ty_is_generator_ty(it0) == 1:
                    return it0
                if m.policy.iterator_protocol and builtin_iter_kind(it0) >= 0:
                    return builtin_iter_type(m.imports, it0)
                if ty_is_cls(m.imports, it0) or pymodcls_is_ty(m.imports, it0):
                    if not iter_m_total(m.imports, it0, "__iter__", 0):
                        unsup("iter() of " + it0)
                    return iter_m_ret(m.imports, it0, "__iter__")
                if (it0 == IR_STR or ty_is_list_ty(it0) == 1 or
                        ty_is_tuple_ty(it0) == 1 or ty_is_dict_ty(it0) or
                        it0 == "bytes" or it0 == "unknown"):
                    return it0
                unsup("iter() of " + it0)
            if cnm == "next":
                ai2: list[Node] = maybe_grp(n, "args:")
                if len(ai2) < 1 or len(ai2) > 2:
                    unsup("next argument count")
                it1: str = expr_type(m, env, ai2[0])
                if generator_elem_ty(it1) != "":
                    return next_result_type(m, env, ai2, generator_elem_ty(it1))
                if len(ai2) != 1:
                    return custom_next_type(m, env, ai2, it1)
                if ty_is_cls(m.imports, it1) or pymodcls_is_ty(m.imports, it1):
                    if not iter_m_total(m.imports, it1, "__next__", 0):
                        unsup("next() on " + it1)
                    # next() 的**表达式**静态类型是 unknown（stage0 typecheck 口径；
                    # 实测 print(next(c)) 走 pa_print_any，而 vcall 本身按 __next__
                    # 返回类型 int 发射）。
                    return "unknown"
                unsup("next() on " + it1)
            # R-COV：函数值间接调用的结果类型。生成器函数名直接调用
            # 用第一阶段返回类型快照（stage0 typecheck 两阶段口径）。
            fi_g: int = fn_find(m, cnm)
            if (fi_g > 0 and m.fn_gen[fi_g - 1] == 1 and env.find(cnm) < 0 and
                    cm_func_has(m, fi_g) == 0):
                return m.semantic.call_type(fi_g - 1)
            vfty: str = value_func_ty(m, env, cnm)
            if vfty != "":
                # An empty result is an inference hole, not a non-callable value.
                result_id: int = m.semantic.types.resolve(vfty).result
                if result_id < 0:
                    unsup("call of non-function value " + cnm)
                return m.semantic.types.nodes[result_id].text
            fi: int = fn_find(m, cnm)
            # 模块类实例调用 r()（__call__）的静态结果类型 = 推断出的
            # __call__ 返回类型（与 lower_call 的实例调用降级同口径）。
            if env.find(cnm) >= 0 or gfind(m, cnm) >= 0:
                pci_c: int = pymodcls_by_ty(m.imports, expr_type(m, env, fn0))
                if pci_c >= 0:
                    row_c: int = pymodcls_method_row(m.imports, pci_c, "__call__")
                    if row_c >= 0:
                        if m.imports.methods[row_c].signature.ret != "":
                            return m.imports.methods[row_c].signature.ret
            if fi > 0:
                # 调用点类型用第一阶段快照（stage0 typecheck 口径）。
                return m.semantic.call_type(fi - 1)
            # T-COV cov-unk：静态类型 unknown 的函数值（回调/装饰器形参）
            # 动态调用，结果类型 unknown（stage0 lower_call 的 !info 通用路径）。
            if name_val_ty(m, env, cnm) == "unknown":
                return "unknown"
            # cov-exc2：内建异常值构造表达式的静态类型 = 异常名
            # （stage0 typecheck 的 mk_exception(name)）。
            if is_exc_name(cnm):
                return cnm
            return builtin_misc_ty(m, env, n, cnm)
        # 临时实例调用 Made()(x) 的结果类型 = 该类的 __call__ 返回注解。
        if fn0.kind == "CALL":
            bty_cc0: str = ty_opt_strip(expr_type(m, env, fn0))
            cci_cc: int = cls_find(m.imports, bty_cc0)
            if cci_cc >= 0:
                mi_cc: int = cls_lk_find(m.imports.registry.items[cci_cc], "__call__")
                if mi_cc < 0:
                    unsup("'" + bty_cc0 + "' object is not callable")
                return m.imports.registry.items[cci_cc].lk_rets[mi_cc]
        itc: str = chained_call_type(m, env, fn0)
        if itc != "":
            return indirect_ret_type(itc)
        if expr_type(m, env, fn0) == "unknown":
            # 未知签名的链式调用值（functools.update_wrapper(x, y)(...)）
            # 结果域 = unknown（stage0 lower_call 通用路径）。
            return "unknown"
        return indirect_call_ty(m, env, n, fn0)
    if k == "SEQ" and n.head == "List":
        # 与 gen_expr 保持一致；无上下文的 [] 不能给外层容器提供 int 证据。
        if len(n.kids) == 0:
            if m.expect[0:5] == "list[":
                return m.expect
            return "list[unknown]"
        return "list[" + list_elem_ty(m, env, n) + "]"
    if k == "SEQ" and n.head == "Tuple":
        # tuple 字面量的推导类型（前端 ("文本", 下标) 返回）。
        if len(n.kids) == 0:
            # cov-set：空 tuple 字面量的 typecheck 类型恒为 tuple[]（注解
            # want 由 AnnAssign 的 typed-literal 路径按目标类型构造，见 lower_mod）。
            return "tuple[]"
        txt: str = "tuple["
        i5: int = 0
        while i5 < len(n.kids):
            if i5 > 0:
                txt += ", "
            txt += expr_type(m, env, n.kids[i5])
            i5 += 1
        return txt + "]"
    if k == "SEQ" and n.head == "JoinedStr":
        if n.params == "template":
            return "tstring.template"
        return IR_STR
    if k == "SEQ" and n.head == "Set":
        # cov-set：set 字面量静态类型（元素 join；实现见 lower_set.py）。
        return set_literal_ty(m, env, n)
    if k == "LABELED" and n.head == "IfExp":
        return ifexp_ty(m, env, n)
    if k == "LABELED" and n.head == "Dict":
        return dict_literal_ty(m, env, n)
    if k == "LC" or k == "SCGE" or k == "DCMP":
        return comp_expr_ty(m, env, n)
    unsup("expression kind " + k)
    return ""
