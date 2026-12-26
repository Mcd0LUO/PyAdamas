# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_expr_a.py —— selfhost/lower_expr.py 尾段（行限再切，按原行序纯文本切片，无逻辑改动）。
# 顺序契约：lower_expr.py → lower_expr_a.py → lower_expr2.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由仓库种子/上一代编译器编译（见 git show selfhost-r89:selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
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

# ── 表达式降级（返回 vreg）────────────────────────────────────────────
# ── scalar/ptr：C 指针类型文本与解引用（stage0 PtrLoad/PtrStore 同口径）──
def ty_ptr_inner(ty: str) -> str:
    # `ptr[T]` / `ptr[T] | None` / 裸 `ptr` -> T；非指针返回 ""。
    t: str = ty
    oi: str = ty_opt_inner(t)
    if oi != "":
        t = oi
    if t == "ptr":
        return IR_INT
    if len(t) > 5 and t[0:4] == "ptr[" and t[len(t) - 1:len(t)] == "]":
        return t[4:len(t) - 1]
    return ""

def ty_ptr_ty(elem: str) -> str:
    return "ptr[" + elem + "]"

def ty_ptr_opt_ty(elem: str) -> str:
    return ty_ptr_ty(elem) + " | None"

def ptr_none_guard(m: IrMod, f: IrFn, base: int) -> int:
    # stage0 guard_not_none：Optional 指针解引用前判空，NULL 发 AttributeError。
    ok: int = fn_new_block(f, "nn.ok")
    bad: int = fn_new_block(f, "nn.bad")
    e_branch(m, f, base, ok, bad)
    fn_switch(f, bad)
    cls: int = e_const_str(m, f, intern_str(m, "AttributeError"))
    msg: int = e_const_str(m, f, intern_str(m, "NoneType object has no pointer to dereference"))
    e_call_rt_void(m, f, "pa_raise", [cls, msg])
    end_unreachable(f)
    fn_switch(f, ok)
    return base

def ptr_elem_load(m: IrMod, f: IrFn, base: int, idx: int, elem: str) -> int:
    if elem in ("f32", "float32"):
        return builder_def(m, f, IR_FLOAT, rec_index("ptr.load4f", base, idx, -1))
    return builder_def(m, f, elem, rec_index("ptr.load", base, idx, -1))

def ptr_elem_store(m: IrMod, f: IrFn, base: int, idx: int, v: int, elem: str) -> None:
    sz: int = ty_elem_size(elem)
    op: str = "ptr.store"
    if elem in ("f32", "float32"):
        op = "ptr.store4f"
    elif sz == 1:
        op = "ptr.store1"
    elif sz == 2:
        op = "ptr.store2"
    elif sz == 4:
        op = "ptr.store4"
    builder_emit(m, f, rec_index(op, base, idx, v))

def round_signed_input(n: Node, ty: str) -> bool:
    if ty == IR_INT or ty == IR_BOOL:
        return True
    if ty == "u64" and n.head == "UnaryOp(-)" and is_u64_const_leaf(n.kids[0]):
        if big_norm_dec(const_inner(n.kids[0].head)) == "9223372036854775808":
            return True
    return False


def is_u64_const_leaf(n: Node) -> bool:
    # stage0 typecheck 把「big 上下文里的 u64 大字面量」改写成 CK::Big
    # （十进制按无符号值；位模式当 i64 会带负号）。
    if n.kind != "LEAF" or n.head[0:9] != "Constant(":
        return False
    inner: str = const_inner(n.head)
    if len(inner) > 3 and inner.endswith("u64"):
        return True
    return False
def gen_big_ann_value(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # AnnAssign 的 big 标注走 stage0 语法层脱糖（desugar fold_big_ann）：
    #   * 整型字面量 → Constant(big <正十进制>)；
    #   * 负字面量 → UnaryOp(- Constant(big <绝对值>))（再走 pa_big_neg）；
    #   * 正号字面量 → Constant(big <正十进制>)（折叠后无 UnaryOp）。
    if is_int_const_leaf(n):
        return e_const_big(m, f, big_norm_dec(const_inner(n.head)))
    if is_u64_const_leaf(n):
        # u64 大字面量在 big 标注下按无符号值改写为 CK::Big。
        return e_const_big(m, f, big_norm_dec(const_inner(n.head)))
    if n.kind == 'BIN' and n.head[0:8] == 'UnaryOp(' and len(n.kids) == 1 and is_int_const_leaf(n.kids[0]):
        op: str = head_args(n.head)
        lit: str = const_inner(n.kids[0].head)
        if op == '-':
            vb: int = e_const_big(m, f, big_norm_dec(lit))
            rb: int = e_call_rt(m, f, 'pa_big_neg', 'big', [vb])
            rc_temp_push(m, f, rb)
            return rb
        if op == '+':
            return e_const_big(m, f, big_norm_dec(lit))
    return gen_expr(m, f, env, n)
def gen_big_value(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # stage0 typed literal（accept_literal_into 目标 Big）的直接值：
    #   * 普通整型字面量 → const.big #十进制（lower_constant 的 ct->Big 分支）；
    #   * 一元 +/- 的整型字面量：accept_literal_into 只给一元节点定型，操作数
    #     仍是 int → const.int 后按 pa_big_from_i64 加宽，取负走 pa_big_neg；
    #   * 其余表达式 → 正常 gen_expr（调用方按需 coerce）。
    if is_int_const_leaf(n):
        return e_const_big(m, f, big_norm_dec(const_inner(n.head)))
    if is_u64_const_leaf(n):
        return e_const_big(m, f, big_norm_dec(const_inner(n.head)))
    if n.kind == 'BIN' and n.head[0:8] == 'UnaryOp(':
        op: str = head_args(n.head)
        if (op in ('-', '+')) and len(n.kids) == 1 and is_int_const_leaf(n.kids[0]):
            v: int = e_const_int(m, f, int(const_inner(n.kids[0].head)))
            bv: int = big_from_i64(m, f, v)
            if op == '-':
                r: int = e_call_rt(m, f, 'pa_big_neg', 'big', [bv])
                rc_temp_push(m, f, r)
                return r
            return bv
    return gen_expr(m, f, env, n)
def gen_expr(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # stage0 Lowerer::expr 入口：`if (e.line > 0) cur_line_ = e.line;`。
    # 单行语句里各节点行 == 语句行（无变化）；多行表达式（跨行 list 字面量等）
    # 每个元素按自己 token 所在行标注。行号为 0 的合成节点回退语句行口径。
    if n.line > 0:
        m.cur_line = n.line
    elif m.expr_line > 0:
        m.cur_line = m.expr_line
    k: str = n.kind
    if k == "AUG_VALUE":
        return int(n.params)
    if k == "LABELED" and n.head == "Call":
        if not desugar_call_ok(n):
            unsup("decorator application (desugar-synthesized call)")
        k = "CALL"  # B10：仅生成器表达式合成调用降级同 CALL
    if k == "LC" or k == "SCGE" or k == "DCMP":
        return gen_comp(m, f, env, n)
    if k == "LEAF":
        h: str = n.head
        if h[0:5] == "Name(":
            nm: str = head_args(h)
            if nm == "True":

                return e_const_bool(m, f, 1)
            if nm == "False":
                return e_const_bool(m, f, 0)
            # cov-class：类体求值命名空间（stage0 expr Name 的
            # class_body_vals 分支：复用类体已算出的 vreg，堆值补一份引用）。
            cbi2: int = cb_val_find(m, nm)
            if cbi2 >= 0:
                vcb: int = m.cb_vals[cbi2]
                if is_heap(m.imports, m.cb_tys[cbi2]) == 1:
                    rc_inc(m, f, vcb)
                return vcb
            csv: int = comp_slot_find(m, nm)
            if csv >= 0:
                return e_load_slot(m, f, csv, f.slot_ty[csv])
            # T-COV-2：嵌套 def 的函数体内对自身名字的引用 = func.addr
            # （stage0 lower_expr 的 st_->self_def 分支；不走局部槽/全局）。
            if nm == f.self_name:
                if f.env_slot >= 0:
                    return e_load_slot(m, f, f.env_slot, f.self_fty)
                return e_func_addr(m, f, f.self_idx, f.self_fty)
            # T-COV-2：cell/env 读（lower_closure.capture_read）。
            capv: int = capture_read(m, f, nm)
            if capv >= 0:
                return capv
            s: int = fn_slot_find(f, nm)
            if s >= 0:
                st_ld: str = f.slot_ty[s]
                va_hit: bool = False
                va_i: int = 0
                while va_i < len(f.vararg_slots):
                    if f.vararg_slots[va_i] == s:
                        va_hit = True
                    va_i += 1
                if va_hit and st_ld.startswith("list["):
                    # qdebt：*args 的 load.slot 表达式类型是 tuple[T, ...]（stage0
                    # load_slot(slot, expr_type)；槽存储类型仍是 list[T]）。
                    return local_read(m, f, s, "tuple[" + st_ld[5:len(st_ld) - 1] + ", ...]")
                return local_read(m, f, s, st_ld)
            # cov-class：类体命名空间里前面几行定义的类属性。
            cai2: int = cb_attr_find(m, nm)
            if cai2 >= 0:
                return e_load_global(m, f, m.cb_attr_gis[cai2], m.cb_attr_tys[cai2])
            # B06：类名在值位置 → 类定义点写好的运行期类对象单例。
            if cls_find(m.imports, nm) >= 0:
                cgi2: int = gfind(m, "__pyadamas$class$" + nm)
                if cgi2 < 0:
                    ci2: int = cls_find(m.imports, nm)
                    if ci2 >= 0 and m.imports.registry.items[ci2].is_exc == 1:
                        # 平自定义异常类（无实例布局，类定义点只登记父子名）
                        # 的类值 = 运行期按限定名取的单例（与内建异常类当值同
                        # 口径；repr/__name__/同一性/suppress/issubclass 都走
                        # pa_exc_class_obj/pa_exc_class_is_a 的名字面）。
                        ecv2: int = e_const_str(m, f, intern_str(m, m.imports.registry.items[ci2].qual))
                        eco2: int = e_call_rt(m, f, "pa_exc_class_obj",
                                              "type[" + nm + "]", [ecv2])
                        rc_temp_push(m, f, eco2)
                        return eco2
                    unsup("class value not modeled: " + nm)
                return e_load_global(m, f, cgi2, "type[" + nm + "]")
            nv0: int = natcls_value_gen(m, f, nm)
            if nv0 >= 0:
                return nv0
            gi: int = gfind(m, nm)
            if gi >= 0:
                return e_load_global(m, f, gi, m.globals_t[gi])
            if cabi_is_alias(m, nm):
                unsup("cimport alias as value " + nm)
            return gen_unresolved_name(m, f, nm)
        if h[0:9] == "Constant(":
            inner: str = const_inner(h)
            if inner == "True":
                return e_const_bool(m, f, 1)
            if inner == "False":
                return e_const_bool(m, f, 0)
            if inner == "None":
                return e_const_none(m, f)
            if node_has_label(n, "float"):
                return e_const_float(m, f, float(n.ftext))
            if len(inner) > 0 and (inner[0] == chr(34) or inner[0] == chr(39)):
                txt: str = decode_str_inner(inner[1:len(inner) - 1])
                return e_const_str(m, f, intern_str(m, txt))
            if len(inner) > 1 and inner[0] == "b" and (inner[1] == chr(34) or inner[1] == chr(39)):
                # T-COV B05：bytes 字面量按**原始字节**入池（含非 ASCII 字节；
                # bytes_inner_raw 见 lower_io.py）。
                return e_const_str_ty(m, f, intern_bytes(m, bytes_inner_raw(inner[2:len(inner) - 1])), "bytes")
            if inner.startswith("big "):
                # G10（P3）：parser/desugar 产出的超 u64 字面量。
                return e_const_big(m, f, big_norm_dec(inner[4:len(inner)]))
            if len(inner) > 3 and inner.endswith("u64"):
                return e_const_int_ty(m, f, parse_u64_text(inner[0:len(inner) - 3]), "u64")
            if len(inner) > 1 and inner[len(inner) - 1] == "j":
                imag: int = e_const_float(m, f, float(inner[0:len(inner) - 1]))
                zv: int = e_call_rt(m, f, "pa_complex_new", "complex",
                                    [e_const_float(m, f, 0.0), imag])
                rc_temp_push(m, f, zv)
                return zv
            if inner.find(".") >= 0 or inner.find("e") >= 0:
                unsup("float constant")
            return e_const_int(m, f, int(inner))
        unsup("expr leaf " + h)
    if k == "BIN":
        h = n.head
        if h == "Go":
            return vt_go(m, f, env, n)
        if h == "Await":
            return gen_await(m, f, env, n)
        # B02：walrus 表达式 (name := value)：先求值 value，再按普通赋值
        # 目标写名字（未提升的新绑定按 env 类型补局部槽），返回 value。
        if h == "NamedExpr":
            return gen_namedexpr(m, f, env, n)
        # T-COV B08：生成器挂起点（stage0 lower_yield → gen.yield）。
        if h == "Yield" or h == "YieldFrom":
            return gen_yield_dispatch(m, f, env, n)
        if h[0:6] == "BinOp(":
            return gen_binop(m, f, env, n)
        if h == "Subscript":
            if is_name_expr(n.kids[0]):
                bn_av: str = head_args(n.kids[0].head)
                if bn_av in ("list", "dict", "tuple", "set") and builtin_name_free(m, f, bn_av):
                    ta_txt: str = bn_av + "[" + type_alias_text(n.kids[1]) + "]"
                    return e_const_str(m, f, intern_str(m, ta_txt))
            bt: str = ty_opt_strip(expr_type(m, env, n.kids[0]))  # B02
            if (len(n.kids) >= 1 and n.kids[0].kind == "SEQ" and
                    n.kids[0].head == "List" and len(n.kids[0].kids) == 0 and
                    not is_slice_node(n.kids[1])):
                # R-COV：stage0 空 list 字面量下标：list.new{} (list[unknown])
                # → index.get 出 unknown 值（借自容器）。
                eb0: int = e_list_new(m, f, [], "list[unknown]")
