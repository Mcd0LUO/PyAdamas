# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_expr_a.py —— selfhost/lower_expr.py 尾段（R60 行限再切，按原行序纯文本切片，无逻辑改动）。
# 顺序契约：lower_expr.py → lower_expr_a.py → lower_expr2.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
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
    if is_int_const_leaf(n) == 1:
        return e_const_big(m, f, big_norm_dec(const_inner(n.head)))
    if is_u64_const_leaf(n) == 1:
        return e_const_big(m, f, big_norm_dec(const_inner(n.head)))
    if n.kind == 'BIN' and n.head[0:8] == 'UnaryOp(':
        op: str = head_args(n.head)
        if (op == '-' or op == '+') and len(n.kids) == 1 and is_int_const_leaf(n.kids[0]) == 1:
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
    if k == "LABELED" and n.head == "Call":
        if desugar_call_ok(n) == 0:
            unsup("decorator application (desugar-synthesized call)")
        k = "CALL"  # R66 B10：仅生成器表达式合成调用降级同 CALL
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
            # R60 cov-class：类体求值命名空间（stage0 expr Name 的
            # class_body_vals 分支：复用类体已算出的 vreg，堆值补一份引用）。
            cbi2: int = cb_val_find(m, nm)
            if cbi2 >= 0:
                vcb: int = m.cb_vals[cbi2]
                if is_heap(m.cb_tys[cbi2]) == 1:
                    rc_inc(m, f, vcb)
                return vcb
            csv: int = comp_slot_find(nm)
            if csv >= 0:
                return e_load_slot(m, f, csv, f.slot_ty[csv])
            # R56 T-COV-2：嵌套 def 的函数体内对自身名字的引用 = func.addr
            # （stage0 lower_expr 的 st_->self_def 分支；不走局部槽/全局）。
            if nm == f.self_name:
                return e_func_addr(m, f, f.self_idx, f.self_fty)
            # R56 T-COV-2：cell/env 读（lower_closure.capture_read）。
            capv: int = capture_read(m, f, nm)
            if capv >= 0:
                return capv
            s: int = fn_slot_find(f, nm)
            if s >= 0:
                st_ld: str = f.slot_ty[s]
                va_hit: int = 0
                va_i: int = 0
                while va_i < len(f.vararg_slots):
                    if f.vararg_slots[va_i] == s:
                        va_hit = 1
                    va_i += 1
                if va_hit == 1 and st_ld[0:5] == "list[":
                    # R69 qdebt：*args 的 load.slot 表达式类型是 tuple[T, ...]（stage0
                    # load_slot(slot, expr_type)；槽存储类型仍是 list[T]）。
                    return e_load_slot(m, f, s, "tuple[" + st_ld[5:len(st_ld) - 1] + ", ...]")
                return e_load_slot(m, f, s, st_ld)
            # R60 cov-class：类体命名空间里前面几行定义的类属性。
            cai2: int = cb_attr_find(m, nm)
            if cai2 >= 0:
                return e_load_global(m, f, m.cb_attr_gis[cai2], m.cb_attr_tys[cai2])
            # R71 B06：类名在值位置 → 类定义点写好的运行期类对象单例。
            if cls_find(nm) >= 0:
                cgi2: int = gfind(m, "__pyadamas$class$" + nm)
                if cgi2 < 0:
                    unsup("class value not modeled: " + nm)
                return e_load_global(m, f, cgi2, "type[" + nm + "]")
            gi: int = gfind(m, nm)
            if gi >= 0:
                return e_load_global(m, f, gi, m.globals_t[gi])
            return gen_unresolved_name(m, f, nm)
        if h[0:9] == "Constant(":
            inner: str = const_inner(h)
            if inner == "True":
                return e_const_bool(m, f, 1)
            if inner == "False":
                return e_const_bool(m, f, 0)
            if inner == "None":
                return e_const_none(m, f)
            if node_has_label(n, "float") == 1:
                return e_const_float(m, f, float(n.ftext))
            if len(inner) > 0 and (inner[0] == chr(34) or inner[0] == chr(39)):
                txt: str = decode_str_inner(inner[1:len(inner) - 1])
                return e_const_str(m, f, intern_str(m, txt))
            if len(inner) > 1 and inner[0] == "b" and (inner[1] == chr(34) or inner[1] == chr(39)):
                # R62 T-COV B05：bytes 字面量按**原始字节**入池（含非 ASCII 字节；
                # bytes_inner_raw 见 lower_io.py）。
                return e_const_str_ty(m, f, intern_bytes(m, bytes_inner_raw(inner[2:len(inner) - 1])), "bytes")
            if inner[0:4] == "big ":
                # R39 G10（P3）：parser/desugar 产出的超 u64 字面量。
                return e_const_big(m, f, big_norm_dec(inner[4:len(inner)]))
            if len(inner) > 3 and inner[len(inner) - 3:] == "u64":
                return e_const_int_ty(m, f, parse_u64_text(inner[0:len(inner) - 3]), "u64")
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
        # R69 B02：walrus 表达式 (name := value)：先求值 value，再按普通赋值
        # 目标写名字（未提升的新绑定按 env 类型补局部槽），返回 value。
        if h == "NamedExpr":
            return gen_namedexpr(m, f, env, n)
        # R59 T-COV B08：生成器挂起点（stage0 lower_yield → gen.yield）。
        if h == "Yield" or h == "YieldFrom":
            return gen_yield_dispatch(m, f, env, n)
        if h[0:6] == "BinOp(":
            return gen_binop(m, f, env, n)
        if h == "Subscript":
            bt: str = ty_opt_strip(expr_type(m, env, n.kids[0]))  # R63 B02
            if (len(n.kids) >= 1 and n.kids[0].kind == "SEQ" and
                    n.kids[0].head == "List" and len(n.kids[0].kids) == 0 and
                    is_slice_node(n.kids[1]) == 0):
                # R57 R-COV：stage0 空 list 字面量下标：list.new{} (list[unknown])
                # → index.get 出 unknown 值（借自容器）。
                eb0: int = e_list_new(m, f, [], "list[unknown]")
