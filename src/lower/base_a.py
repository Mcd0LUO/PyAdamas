# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_base_a.py —— selfhost/lower_base.py 尾段（行限再切，按原行序纯文本切片，无逻辑改动）。
# 顺序契约：lower_base.py → lower_base_a.py → lower_ir.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由仓库种子/上一代编译器编译（见 git show selfhost-r89:selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──

def is_heap(imports_ctx: PyImportContext, ty: str) -> bool:
    # B02：typing 注解别名（Any/Dict/List/... 的全局槽类型文本就是别名
    # 本身）在是堆值（release_globals 发 pa_rc_dec）。
    if typing_alias_heap(ty) == 1:
        return True
    # R-COV：可选异常（e.__cause__ 的 "Exception | None"）按内层类型判堆。
    p0: int = ty.find(" | None")
    t0: str = ty
    if p0 >= 0:
        t0 = ty[:p0]
    if source_heap_shape(t0) == 1:
        return True
    if is_exc_name(t0):
        # 异常值（ir_is_heap：TyKind::Exception / 富异常实例）。
        return True
    # 值类型 struct 是 RC 堆对象（payload 前有隐藏 RC 头；ptr[struct] 不是）。
    if struct_find(imports_ctx.semantic.c_imports, t0) >= 0:
        return True
    if t0 in imports_ctx.registry.declared:
        return True
    # 纯 Python stdlib 模块类（queue.Queue/io.StringIO/...）与模块异常类
    # 都是 RC 堆对象（槽/临时栈/全局按堆口径处理）。
    # Ambiguous short names (-2) do not identify a layout, but still denote heap objects.
    if pymodcls_by_ty(imports_ctx, t0) != -1:
        return True
    # T-COV B04：原生模块类（datetime/timedelta/pathlib.Path/re.Pattern/
    # re.Match/collections.deque；ty_kind_traits.heap = true，含 Optional
    # 的 re.Match | None 形态）。
    if natcls_is_heap_ty(t0):
        return True
    return False

def ty_func(params: list[str], ret: str) -> str:
    s: str = "func("
    i: int = 0
    while i < len(params):
        if i > 0:
            s += ", "
        s += params[i]
        i += 1
    s += ") -> "
    s += ret
    return s

def value_func_ty(m: IrMod, env: Env, nm: str) -> str:
    # 局部/全局函数值变量的静态类型（func(...) -> R 文本）；其余返回 ""。
    t: str = comp_slot_ty_find(m, nm)
    vi: int = env.find(nm)
    if t == "" and vi >= 0:
        t = env.tys[vi]
    elif t == "":
        gi: int = gfind(m, nm)
        if gi >= 0:
            t = m.globals_t[gi]
    if t[0:5] == "func(":
        return t
    return ""
def float_ir_text(v: float) -> str:
    # const.float 文本 = IR dump 的 std::format("{}", double)：最短往返
    # 十进制，定长/科学按「谁短用谁、平手取定长」，指数至少两位带符号。
    # 这里用 pa 的 str(float)（= CPython repr，位数与 std::format 一致）拆分
    # 出 digits/decpt 后按 to_chars 的选型规则重排。
    # math.inf / math.nan 常量（IR dump 文本 "inf"/"-inf"/"nan"；
    # 位模式见 asm_analysis.f64_bits）。
    if v != v:
        return "nan"
    if v > 1.7976931348623157e308:
        return "inf"
    if v < -1.7976931348623157e308:
        return "-inf"
    neg: bool = False
    x: float = v
    if v < 0.0:
        neg = True
        x = 0.0 - v
    if x == 0.0:
        # 负零（-0.0 < 0.0 为 False）—— std::format("{}", -0.0) = "-0"。
        s0: str = str(v)
        if len(s0) > 0 and s0[0] == "-":
            return "-0"
        return "0"
    s: str = str(x)
    epos: int = s.find("e")
    ex: int = 0
    mant: str = s
    if epos >= 0:
        mant = s[0:epos]
        ex = int(s[epos + 1:len(s)])
    dot: int = mant.find(".")
    ip: str = mant
    fp: str = ""
    if dot >= 0:
        ip = mant[0:dot]
        fp = mant[dot + 1:len(mant)]
    digits: str = ip + fp
    decpt: int = len(ip) + ex
    zi: int = 0
    while zi + 1 < len(digits) and digits[zi] == "0":
        zi += 1
    digits = digits[zi:len(digits)]
    decpt = decpt - zi
    while len(digits) > 1 and digits[len(digits) - 1] == "0":
        digits = digits[0:len(digits) - 1]
    n: int = len(digits)
    fixed: str = ""
    kz: int = 0
    if decpt <= 0:
        fixed = "0."
        while kz < 0 - decpt:
            fixed += "0"
            kz += 1
        fixed += digits
    elif decpt >= n:
        fixed = digits
        while kz < decpt - n:
            fixed += "0"
            kz += 1
    else:
        fixed = digits[0:decpt] + "." + digits[decpt:n]
    sci: str = digits[0:1]
    if n > 1:
        sci += "." + digits[1:n]
    sci += "e"
    es: int = decpt - 1
    if es < 0:
        sci += "-"
        es = 0 - es
    else:
        sci += "+"
    if es < 10:
        sci += "0"
    sci += str(es)
    out: str = fixed
    if len(sci) < len(fixed):
        out = sci
    if neg:
        return "-" + out
    return out

def is_num_ty(t: str) -> int:
    if t == IR_INT or t == IR_BOOL or t == IR_FLOAT or t == "u64":
        return 1
    # 定宽整数（i8..u32/u64）是数值标量。
    if is_fixed_wide_ty(t):
        return 1
    return 0

def is_fp_ty_l(t: str) -> bool:
    return t == IR_FLOAT

def arith_ty(lt: str, rt: str, op: str) -> str:
    # usual arithmetic conversions：+ - * // % ** 在任一侧是 float 时
    # 结果是 float；真除 / 恒为 float。bool 与 float 混用 typecheck 已拒绝。
    if op == "/":
        return IR_FLOAT
    # G10（P3 big）：任一侧 big 的整数算术/位运算结果保持 big
    # （typecheck promote：big 与任何数值合并 → big；SLASH 恒 float）。
    if lt == "big" or rt == "big":
        return "big"
    if is_fp_ty_l(lt) or is_fp_ty_l(rt):
        if lt == IR_BOOL or rt == IR_BOOL:
            unsup("bool/float arithmetic")
        return IR_FLOAT
    # 位运算/移位 int_promote/int_shift_result 的整数提升；
    # & | ^ 取提升后的宽度类型，<< >> 结果跟随左操作数类型（C 口径）。
    if op in ("&", "|", "^"):
        return int_promote_ty(lt, rt)
    if op in ("<<", ">>"):
        if fixed_width_of(lt) > 0:
            return lt
        return IR_INT
    return int_promote_ty(lt, rt)

def big_from_i64(m: IrMod, f: IrFn, v: int) -> int:
    # convert_to：int/bool → big 走 pa_big_from_i64；新堆值进临时栈。
    r: int = e_call_rt(m, f, "pa_big_from_i64", "big", [v])
    rc_temp_push(m, f, r)
    return r

def big_from_u64(m: IrMod, f: IrFn, v: int) -> int:
    r: int = e_call_rt(m, f, "pa_big_from_u64", "big", [v])
    rc_temp_push(m, f, r)
    return r

def big_from_f64(m: IrMod, f: IrFn, v: int) -> int:
    # float → big 按 int(float) 向零截断（pa_big_from_f64）。
    r: int = e_call_rt(m, f, "pa_big_from_f64", "big", [v])
    rc_temp_push(m, f, r)
    return r

def big_to(m: IrMod, f: IrFn, v: int, to_ty: str) -> int:
    # convert_to 的 big 来源分支：出 big 不是机器字直通。
    if to_ty == IR_INT or to_ty == IR_BOOL:
        return e_call_rt(m, f, "pa_big_to_i64", IR_INT, [v])
    # cov：定宽整数目标 = BigToI64 再按目标宽度 convert（
    # BigToI64 后 is_fixed_int(to) 再 convert_to int→to）。
    if is_fixed_wide_ty(to_ty):
        w0: int = e_call_rt(m, f, "pa_big_to_i64", IR_INT, [v])
        return builder_def(m, f, to_ty, rec_unary("convert", w0))
    if to_ty == "u64":
        w: int = e_call_rt(m, f, "pa_big_to_i64", IR_INT, [v])
        return builder_def(m, f, "u64", rec_unary("convert", w))
    if to_ty == IR_FLOAT:
        return e_call_rt(m, f, "pa_big_to_f64", IR_FLOAT, [v])
    if to_ty == IR_STR:
        r: int = e_call_rt(m, f, "pa_big_str", IR_STR, [v])
        rc_temp_push(m, f, r)
        return r
    if to_ty == "big":
        return v
    unsup("big -> " + to_ty + " conversion")
    return v

def dyn_meta_enable(scope_ctx: PyImportContext, ci: int, need_dict: int) -> None:
    # 本次 lower 的类表随模块重置；字段编码为模块级开关，字典随实例布局继承。
    for cl in scope_ctx.registry.items:
        cl.dyn_meta = 1
        if need_dict == 1:
            if ci < 0 or cl.cid == ci:
                cl.needs_dict = 1
            for base in cl.mro:
                if base == ci:
                    cl.needs_dict = 1


def ty_opt_inner(ty: str) -> str:
    # TypeKind::Optional 的文本形态 "X | None" → X；非 Optional 返回空串。
    if len(ty) > 7 and ty.endswith(" | None"):
        return ty[0:len(ty) - 7]
    return ""

def ty_opt_strip(ty: str) -> str:
    # 值面分派用的「Optional 内层类型」（expr 静态类型在
    # 窄化后是内层 T，但 IR vreg/槽类型仍是 "T | None"）——只影响分派判据，
    # 不影响 IR 类型文本（类型文本继续用原 Optional 形态）。
    oi: str = ty_opt_inner(ty)
    if oi != "":
        return oi
    return ty

def split_container_args(ty: str) -> tuple[str, list[str]] | None:
    prefixes: tuple[str, ...] = ("list[", "set[", "dict[", "tuple[")
    p: str = ""
    i: int = 0
    while i < len(prefixes):
        if ty.startswith(prefixes[i]) and ty.endswith("]"):
            p = prefixes[i]
            break
        i += 1
    if p == "":
        return None
    inner: str = ty[len(p):len(ty) - 1]
    args: list[str] = []
    start: int = 0
    depth: int = 0
    j: int = 0
    while j < len(inner):
        c: str = inner[j]
        if c == "[":
            depth += 1
        elif c == "]":
            depth -= 1
        elif c == "," and depth == 0:
            args.append(inner[start:j].strip())
            start = j + 1
        j += 1
    args.append(inner[start:].strip())
    return p, args

def is_dynamic_container_element_ty(ty: str) -> bool:
    if ty == "unknown" or ty == "object":
        return True
    inner: str = ty_opt_inner(ty)
    return inner == "unknown" or inner == "object"

def is_numeric_optional_element_ty(ty: str) -> bool:
    inner: str = ty_opt_inner(ty)
    return inner != "" and inner != IR_INT and is_num_ty(inner) == 1

def dynamic_numeric_optional_container_guard_args(
        from_ty: str, to_ty: str) -> tuple[int, int, int] | None:
    # 运行期只检查真正带 None 标签/混合所有权的元素；Optional[int] 与动态域共用
    # pa_dyn_none() 单例（排除 IR_INT），仅 Optional[bool]/Optional[float] 等哨兵槽
    # 需要守卫。嵌套容器需逐元素/递归重建，属容器 ABI/RC 评审范围。
    src: str = ty_opt_inner(from_ty) or from_ty
    dst: str = ty_opt_inner(to_ty) or to_ty
    sa = split_container_args(src)
    da = split_container_args(dst)
    if sa is None or da is None or sa[0] != da[0]:
        return None
    kind: str = sa[0]
    if kind == "list[":
        if len(sa[1]) != 1 or len(da[1]) != 1:
            return None
        if (is_dynamic_container_element_ty(sa[1][0]) and
                is_numeric_optional_element_ty(da[1][0])):
            return (0, 0, 1)
        return None
    if kind == "set[":
        if len(sa[1]) != 1 or len(da[1]) != 1:
            return None
        if (is_dynamic_container_element_ty(sa[1][0]) and
                is_numeric_optional_element_ty(da[1][0])):
            return (1, 1, 0)
        return None
    if kind == "tuple[":
        if len(sa[1]) < 1 or len(da[1]) < 1:
            return None
        if (is_dynamic_container_element_ty(sa[1][0]) and
                is_numeric_optional_element_ty(da[1][0])):
            return (0, 0, 1)
        return None
    if kind == "dict[":
        if len(sa[1]) != 2 or len(da[1]) != 2:
            return None
        check_keys: int = 0
        check_values: int = 0
        if (is_dynamic_container_element_ty(sa[1][0]) and
                is_numeric_optional_element_ty(da[1][0])):
            check_keys = 1
        if (is_dynamic_container_element_ty(sa[1][1]) and
                is_numeric_optional_element_ty(da[1][1])):
            check_values = 1
        if check_keys != 0 or check_values != 0:
            return (1, check_keys, check_values)
    return None

def tuple_elem_kind(imports_ctx: PyImportContext, ts: list[str]) -> int:
    # list_kind（Tuple 分支）：元素 unknown→3 / 堆→1 / 标量→0；不同→2。
    k: int = 3
    i: int = 0
    while i < len(ts):
        t: str = ts[i]
        o: int = 3
        if t not in ("", "unknown"):
            if is_heap(imports_ctx, t) == 1:
                o = 1
            else:
                o = 0
        if i == 0:
            k = o
        elif o != k:
            return 2
        i += 1
    return k

def tuple_convert(m: IrMod, f: IrFn, v: int, from_ty: str, to_ty: str) -> int:
    # convert_to 的元组元素级重建（build_seq_vregs(is_tuple=true)）：
    # 同元数定长 tuple 且元素类型有差异时逐元素 index.get.unchecked → coerce →
    # tuple.new；新元组自己持有元素引用（fresh 值延迟 take，堆值 retain）。
    fe: list[str] = m.semantic.types.tuple_elements(from_ty)
    te: list[str] = m.semantic.types.tuple_elements(to_ty)
    te, out_ty = tuple_box_targets(m, fe, te, to_ty)
    if out_ty == "":
        return v
    if len(fe) != len(te) or len(fe) == 0:
        return v
    if fe[len(fe) - 1] == "..." or te[len(te) - 1] == "...":
        # 变长元组（tuple[T, ...]）不做元素级重建（同口径：variadic 跳过）。
        return v
    differs: bool = False
    i: int = 0
    while i < len(fe):
        if fe[i] != te[i]:
            differs = True
        i += 1
    if not differs:
        return v
    kind: int = tuple_elem_kind(m.imports, te)
    # build_seq_vregs 两遍：先逐元素取原值（vreg 类型 = 源元素类型），
    # 再按目标元素类型 coerce + 所有权记账（IR 行序逐字节同）。
    raw: list[int] = []
    i: int = 0
    while i < len(fe):
        iv: int = e_const_int(m, f, i)
        raw.append(e_index_get_unchecked(m, f, v, iv, fe[i]))
        i += 1
    vals: list[int] = []
    fresh_vals: list[int] = []
    i = 0
    while i < len(fe):
        if fe[i] != te[i] and decl_container_kind(fe[i]) != 0 and decl_container_kind(te[i]) != 0:
            check_dynamic_list_alias(fe[i], te[i])
            ev: int = bind_coerce_ty(m, f, raw[i], fe[i], te[i])
        else:
            ev = coerce_receiver(m, f, raw[i], fe[i], te[i])
        if kind != 0:
            if fresh_take(f, ev) == 1:
                fresh_vals.append(ev)
            else:
                evt: str = fn_vty(f, ev)
                if is_heap(m.imports, evt) == 1:
                    rc_inc(m, f, ev)
                elif evt in ("unknown", ""):
                    rc_inc_unknown(m, f, ev)
        vals.append(ev)
        i += 1
    tv: int = e_tuple_new(m, f, vals, out_ty)
    rc_temp_push(m, f, tv)
    i = 0
    while i < len(fresh_vals):
        rc_temp_take(m, f, fresh_vals[i])
        i += 1
    return tv

def check_int_list_words(m: IrMod, f: IrFn, v: int, src: str, dst: str) -> None:
    # 整数列表不能直接接收动态盒；裸 list 的元素可能已经是整数。
    if m.policy.dynamic_values and src == "list[unknown]" and dst == "list[int]":
        code: int = tt_type_code(IR_INT)
        e_call_rt_void(m, f, "pa_dyn_check", [v, e_const_int(m, f, 5), e_const_int(m, f, code)])


def coerce_receiver(m: IrMod, f: IrFn, v: int, src: str, dst: str) -> int:
    check_int_list_words(m, f, v, src, dst)
    # Inferred loop slots may carry arbitrary words; decode only at a typed boundary.
    if m.policy.dynamic_values and src == "unknown":
        if dst == IR_INT:
            return e_call_rt(m, f, "pa_any_to_i64", IR_INT, [v])
        if dst == IR_BOOL:
            return e_call_rt(m, f, "pa_truth_unknown", IR_BOOL, [v])
    return coerce(m, f, v, src, dst)


def coerce_index_i64(m: IrMod, f: IrFn, v: int, src: str) -> int:
    # 容器下标只允许整数语义；未知来源需在运行期按标签拒绝 float/str。
    if m.policy.dynamic_values and src == "unknown":
        return e_call_rt(m, f, "pa_any_index_i64", IR_INT, [v])
    return coerce(m, f, v, src, IR_INT)


def decl_container_kind(t: str) -> int:
    if ty_is_list_ty(t) == 1:
        return 1
    if ty_is_dict_ty(t):
        return 2
    if ty_is_set_ty(t):
        return 3
    if ty_is_tuple_ty(t) == 1:
        return 4
    return 0


def decl_scalar_primitive(t: str) -> int:
    # 基础标量（数值/文本/big/定宽）与容器错配必须拒绝；
    # 类实例等用户值保留既有的宽松路径（同函数内先作值后重标注等历史形态）。
    if t == IR_INT or t == IR_BOOL or t == IR_FLOAT or t == IR_STR or t == "bytes":
        return 1
    if t == "big" or t == "complex" or t == IR_NONE:
        return 1
    if is_fixed_wide_ty(t):
        return 1
    return 0


def decl_container_open(t: str) -> int:
    # 裸容器/元素为 unknown 的推断洞：容器族差异属于历史推断路径，不误拒。
    k: int = decl_container_kind(t)
    if k == 1:
        e: str = t[5:len(t) - 1]
        return 1 if e == "" or e == "unknown" else 0
    if k == 2:
        parts: list[str] = ty_split_top(dict_inner_ty(t))
        if len(parts) < 2:
            return 1
        if parts[0] == "" or parts[1] == "" or parts[0] == "unknown" or parts[1] == "unknown":
            return 1
        return 0
    if k == 3:
        e2: str = t[4:len(t) - 1]
        return 1 if e2 == "" or e2 == "unknown" else 0
    if k == 4:
        if t.find("unknown") >= 0:
            return 1
        parts2: list[str] = ty_split_top(t[6:len(t) - 1])
        if len(parts2) == 0:
            return 1
        i: int = 0
        while i < len(parts2):
            if parts2[i] == "" or parts2[i] == "unknown":
                return 1
            i += 1
        return 0
    return 0


def decl_dyn_dict_reason(t: str) -> str:
    parts: list[str] = ty_split_top(dict_inner_ty(t))
    if len(parts) < 2:
        return ""
    rk: str = decl_dyn_elem_reason(parts[0], "dict_key")
    if rk != "":
        return rk
    return decl_dyn_elem_reason(parts[1], "dict_value")


def decl_dyn_tuple_reason(t: str) -> str:
    if t.find("...") >= 0:
        return ""
    parts: list[str] = ty_split_top(t[6:len(t) - 1])
    i: int = 0
    while i < len(parts):
        r: str = decl_dyn_elem_reason(parts[i], "tuple")
        if r != "":
            return r
        i += 1
    return ""


def decl_dyn_elem_reason(src_elem: str, family: str) -> str:
    # 元素进入动态域（unknown）时能否保持表示/身份无损。
    # list[float] 已有 elem_kind=4 标记 + 动态视图装箱，可无损；
    # dict/set/tuple 与 list[bool] 没有逐元素域标记，必须显式拒绝。
    if src_elem == "" or src_elem == "unknown":
        return ""
    if family == "list":
        if src_elem == IR_FLOAT:
            return ""
        if src_elem == IR_BOOL:
            return "bool list element cannot be widened to a dynamic list without boxing"
        if ty_is_list_ty(src_elem) == 1:
            return decl_dyn_elem_reason(src_elem[5:len(src_elem) - 1], "list")
        if ty_is_dict_ty(src_elem):
            return decl_dyn_dict_reason(src_elem)
        if ty_is_set_ty(src_elem):
            return decl_dyn_elem_reason(src_elem[4:len(src_elem) - 1], "set")
        if ty_is_tuple_ty(src_elem) == 1:
            return decl_dyn_tuple_reason(src_elem)
        return ""
    if family == "dict_key":
        if src_elem == IR_FLOAT or src_elem == IR_BOOL:
            return "float/bool dict key cannot be widened to a dynamic key domain"
        if (ty_is_list_ty(src_elem) == 1 or ty_is_dict_ty(src_elem) or
                ty_is_set_ty(src_elem) or ty_is_tuple_ty(src_elem) == 1):
            return "container dict key cannot be widened to a dynamic key domain"
        return ""
    if family == "dict_value" or family == "set":
        if src_elem == IR_FLOAT:
            return "float " + family + " element cannot be widened to dynamic without a representation tag"
        if src_elem == IR_BOOL:
            return "bool " + family + " element cannot be widened to dynamic without boxing"
        if ty_is_list_ty(src_elem) == 1:
            return decl_dyn_elem_reason(src_elem[5:len(src_elem) - 1], "list")
        if ty_is_dict_ty(src_elem):
            return decl_dyn_dict_reason(src_elem)
        if ty_is_set_ty(src_elem):
            return decl_dyn_elem_reason(src_elem[4:len(src_elem) - 1], "set")
        if ty_is_tuple_ty(src_elem) == 1:
            return decl_dyn_tuple_reason(src_elem)
        return ""
    if family == "tuple":
        # 定长 tuple 走 tuple_convert 逐元素重建/装箱，标量域拓宽无损。
        if src_elem == IR_FLOAT or src_elem == IR_BOOL:
            return ""
        if ty_is_list_ty(src_elem) == 1:
            return decl_dyn_elem_reason(src_elem[5:len(src_elem) - 1], "list")
        if ty_is_dict_ty(src_elem):
            return decl_dyn_dict_reason(src_elem)
        if ty_is_set_ty(src_elem):
            return decl_dyn_elem_reason(src_elem[4:len(src_elem) - 1], "set")
        if ty_is_tuple_ty(src_elem) == 1:
            return decl_dyn_tuple_reason(src_elem)
        return ""
    return ""


def bad_decl_elem_cross(src_elem: str, dst_elem: str, family: str) -> str:
    if src_elem == dst_elem or src_elem == "" or dst_elem == "":
        return ""
    if src_elem == "unknown":
        if family == "list" and dst_elem in (IR_FLOAT, IR_BOOL, "big"):
            return "dynamic list elements require explicit conversion"
        return ""
    if dst_elem == "unknown":
        return decl_dyn_elem_reason(src_elem, family)
    return bad_decl_cross(src_elem, dst_elem)


def bad_decl_cross(src: str, dst: str) -> str:
    # 显式标注边界的跨域错配谓词：非空串为拒编原因，空串放行原有转换。
    # 保护 unknown/联合域/Optional 域/容器洞与数值拓宽（int→float、int→big）。
    if src == dst or src == "" or dst == "":
        return ""
    if src == "unknown" or dst == "unknown":
        return ""
    if ty_union_domain(src) == 1 or ty_union_domain(dst) == 1:
        return ""
    if ty_opt_inner(src) != "" or ty_opt_inner(dst) != "":
        return ""
    sk: int = decl_container_kind(src)
    dk: int = decl_container_kind(dst)
    if sk != 0 or dk != 0:
        if src == IR_NONE:
            # 标注容器赋 None 是文档承诺的「清空」语义，保留放行。
            return ""
        if sk == 0:
            if decl_scalar_primitive(src) == 1:
                return "scalar assigned to container type"
            return ""
        if dk == 0:
            return "container assigned to scalar type"
        if sk != dk:
            if decl_container_open(dst) == 1:
                return ""
            return "container kind mismatch"
        if sk == 1:
            return bad_decl_elem_cross(src[5:len(src) - 1], dst[5:len(dst) - 1], "list")
        if sk == 2:
            sp: list[str] = ty_split_top(dict_inner_ty(src))
            dp: list[str] = ty_split_top(dict_inner_ty(dst))
            if len(sp) < 2 or len(dp) < 2:
                return ""
            rk: str = bad_decl_elem_cross(sp[0], dp[0], "dict_key")
            if rk != "":
                return rk
            return bad_decl_elem_cross(sp[1], dp[1], "dict_value")
        if sk == 3:
            return bad_decl_elem_cross(src[4:len(src) - 1], dst[4:len(dst) - 1], "set")
        if sk == 4:
            if src.find("...") >= 0 or dst.find("...") >= 0:
                return ""
            sp2: list[str] = ty_split_top(src[6:len(src) - 1])
            dp2: list[str] = ty_split_top(dst[6:len(dst) - 1])
            if len(sp2) != len(dp2):
                return ""
            i: int = 0
            while i < len(sp2):
                # 元组内嵌容器保持既有宽松口径：空 list 洞的上下文推断
                # 可能生成与声明不同的嵌套容器类型，不能据此误拒。
                if decl_container_kind(sp2[i]) == 0 and decl_container_kind(dp2[i]) == 0:
                    rt: str = bad_decl_elem_cross(sp2[i], dp2[i], "tuple")
                    if rt != "":
                        return rt
                i += 1
            return ""
    if src == IR_NONE and dst != IR_NONE:
        return "None assigned to non-optional type"
    s_txt: bool = src == IR_STR or src == "bytes"
    d_txt: bool = dst == IR_STR or dst == "bytes"
    if s_txt and is_num_ty(dst) == 1:
        return "str/bytes assigned to numeric type"
    if d_txt and is_num_ty(src) == 1:
        return "numeric type assigned to str/bytes (use str())"
    if src == IR_FLOAT and (dst == IR_INT or dst == IR_BOOL or is_fixed_wide_ty(dst)):
        return "implicit float to int narrowing (use int())"
    return ""


def list_alias_conflict(src: str, dst: str) -> bool:
    # 同层容器共享存储；逐层剥去共同的 list 外壳，不把外层复制当成深拷贝。
    if src == dst or not dst.startswith("list["):
        return False
    while src.startswith("list[") and dst.startswith("list["):
        src = src[5:len(src) - 1]
        dst = dst[5:len(dst) - 1]
    return src == IR_INT and dst == "unknown"


def check_dynamic_list_alias(src: str, dst: str) -> None:
    if list_alias_conflict(src, dst):
        unsup("int list cannot share storage with a mutable dynamic list")


def decl_cross_guard(src: str, dst: str, where: str) -> None:
    why: str = bad_decl_cross(src, dst)
    if why != "":
        unsup("declared type mismatch at " + where + ": " + src + " -> " + dst + " (" + why + ")")


def fn_ast_node(m: IrMod, f: IrFn) -> Node:
    # 取当前源码函数/方法的 FUNCDEF 节点；合成转发器或找不到时返回空 Node。
    if f.idx <= 0:
        return Node()
    if f.is_method == 1:
        i: int = 0
        while i < len(m.imports.registry.items):
            ci: Cls = m.imports.registry.items[i]
            j: int = 0
            while j < len(ci.methods) and j < len(ci.method_defs):
                if f.label == ci.name + "_" + ci.methods[j] + "_" + str(f.idx):
                    return ci.method_defs[j]
                j += 1
            i += 1
        return Node()
    n: int = len(m.fn_nodes)
    if len(m.fn_expected) < n:
        n = len(m.fn_expected)
    if len(m.fn_names) < n:
        n = len(m.fn_names)
    i = 0
    while i < n:
        if m.fn_expected[i] == f.idx and f.label == m.fn_names[i] + "_" + str(f.idx):
            return m.fn_nodes[i]
        i += 1
    return Node()


def check_list_actual(m: IrMod, f: IrFn, env: Env, value: Node, src: str, dst: str) -> None:
    if src != dst and ty_is_dict_ty(src) and ty_is_dict_ty(dst):
        check_dynamic_list_alias(m.semantic.types.dict_value(src), m.semantic.types.dict_value(dst))
        return
    # 只检查已有的受约束别名。字面量无旧别名，开放列表允许写入时拓宽。
    if not list_alias_conflict(src, dst):
        return
    if value.kind == "SEQ" and value.head == "List":
        if dst.startswith("list[list["):
            for item in value.kids:
                check_list_actual(m, f, env, item, expr_type(m, env, item), dst[5:len(dst) - 1])
        return
    if is_name_expr(value) and not name_declared_ann(m, f, env, head_args(value.head)):
        return
    check_dynamic_list_alias(src, dst)


def check_dynamic_list_param(m: IrMod, f: IrFn, env: Env, fn: Node, name: str,
                             value: Node, src: str, dst: str) -> None:
    if list_alias_conflict(src, dst) or (src != dst and ty_is_dict_ty(src) and ty_is_dict_ty(dst)):
        for arg in fn.args_info:
            if arg.name == name and lh_ann_explicit_unknown(arg.ann) == 1:
                check_list_actual(m, f, env, value, src, dst)
                return


def param_explicit_ann(n: Node, name: str) -> int:
    # 形参是否有显式类型注解：-1 非本函数形参，0 未标注，1 已标注。
    if n.kind == "":
        return -1
    i: int = 0
    while i < len(n.args_info):
        if n.args_info[i].name == name:
            if n.args_info[i].ann.kind != "":
                return 1
            if i < len(n.pannot) and n.pannot[i].kind != "":
                return 1
            return 0
        i += 1
    return -1


def name_declared_ann(m: IrMod, f: IrFn, env: Env, nm: str) -> bool:
    # 变量是否受显式类型标注约束（区分未标注形参/未标注局部变量重绑定）。
    pe: int = param_explicit_ann(fn_ast_node(m, f), nm)
    if pe >= 0:
        return pe == 1
    if fn_slot_find(f, nm) < 0 and (nm in m.annotated_globals or nm in env.declared_globals):
        return nm in m.annotated_globals
    return env_ann_has(env, nm)


def coerce_declared(m: IrMod, f: IrFn, v: int, src: str, dst: str, declared: int,
                    check: int = 1, where: str = "declaration") -> int:
    # 仅显式标注/声明边界按目标类型解盒；推断槽保留动态值。
    # check 只控制跨域拒编预检（未标注形参的 env.ann 与推断槽仍走原转换路径）。
    if declared == 1:
        if check == 1:
            check_dynamic_list_alias(src, dst)
            decl_cross_guard(src, dst, where)
        return coerce_receiver(m, f, v, src, dst)
    return coerce(m, f, v, src, dst)

def self_ann_in_stmts(stmts: list[Node], attr: str) -> bool:
    # 方法体（含分支/循环/异常嵌套块）里是否有 self.<attr>：T 显式标注。
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        if st.kind == "LABELED" and st.head == "AnnAssign":
            tg: list[Node] = maybe_grp(st, "target:")
            if len(tg) == 1 and attr_self_name(tg[0]) == attr:
                return True
        if st.kind in ("IF", "WHILE", "FOR", "TRY", "WITH", "MATCH"):
            g: int = 0
            while g < len(st.groups):
                lab: str = st.groups[g].label
                if lab in ("", "body:", "orelse:", "finally:") or lab.startswith("except "):
                    if self_ann_in_stmts(st.groups[g].kids, attr):
                        return True
                g += 1
            if st.kind == "TRY" and self_ann_in_stmts(st.elsebody, attr):
                return True
        i += 1
    return False


def cls_self_field_ann(bc: Cls, attr: str) -> bool:
    i: int = 0
    while i < len(bc.method_defs):
        if self_ann_in_stmts(grp(bc.method_defs[i], "body:"), attr):
            return True
        i += 1
    return False


def cls_field_annotated(scope_ctx: PyImportContext, ci: int, attr: str) -> int:
    # 对象字段写只在字段有显式标注时按声明类型解盒；
    # self.x = 0 这类隐式字段的推断类型会被后续未知值重绑定，不能硬转。
    mro: list[int] = scope_ctx.registry.items[ci].mro
    j: int = 0
    while j < len(mro):
        bc: Cls = scope_ctx.registry.items[mro[j]]
        k: int = bc.pre_field_n
        while k < len(bc.fields):
            if bc.fields[k] == attr:
                if k < bc.pre_field_n + bc.own_field_n:
                    return 1
                return 1 if cls_self_field_ann(bc, attr) else 0
            k += 1
        j += 1
    return 1

def coerce(m: IrMod, f: IrFn, v: int, from_ty: str, to_ty: str) -> int:
    # 转换顺序：数值和类指针、容器类型洞、动态值装箱或拆箱、大整数、可选值、路径。
    # B02：联合类型与 unknown 同值域（机器字直通 / float 装箱口径一致）。
    # 值类型 struct 的赋值/传参/返回一律复制 payload（值语义；源与目标
    # 同一 struct 时也要复制）。复制品是新堆值：进临时栈并由写槽 take。
    if struct_find(m.semantic.c_imports, from_ty) >= 0 and struct_find(m.semantic.c_imports, to_ty) >= 0:
        copy_op: Rec = rec_unary("struct.copy", v)
        copy_op.operands.immediate = str(struct_size(m.semantic.c_imports, to_ty))
        cp: int = builder_def(m, f, to_ty, copy_op)
        rc_temp_push(m, f, cp)
        return cp
    if ty_union_domain(from_ty) == 1 and from_ty != "unknown":
        from_ty = "unknown"
    if ty_union_domain(to_ty) == 1 and to_ty != "unknown":
        to_ty = "unknown"
    container_guard = dynamic_numeric_optional_container_guard_args(from_ty, to_ty)
    if container_guard is not None:
        e_call_rt(
            m, f, "pa_dyn_optional_container_guard", IR_INT,
            [v,
             e_const_int(m, f, container_guard[0]),
             e_const_int(m, f, container_guard[1]),
             e_const_int(m, f, container_guard[2])])
    if from_ty == to_ty:
        return v
    if (from_ty == "slice" and to_ty == "unknown") or (from_ty == "unknown" and to_ty == "slice"):
        return v
    # ── 数值域标量（定宽目标总发 Convert；float 目标从定宽发 Convert；
    #    其余 from_int==to_int 直通，否则 convert）──
    if is_num_ty(from_ty) == 1 and is_num_ty(to_ty) == 1:
        if to_ty == "u64":
            return builder_def(m, f, "u64", rec_unary("convert", v))
        # B02：定宽整数（含 u64）目标总发 Convert（按宽度截断 + 扩展）——
        # 这是「宽→窄」的唯一落地点（coerce 的 is_fixed_int(to) 分支）。
        if is_fixed_wide_ty(to_ty):
            return builder_def(m, f, to_ty, rec_unary("convert", v))
        if to_ty == IR_FLOAT and is_fixed_wide_ty(from_ty):
            return builder_def(m, f, to_ty, rec_unary("convert", v))
        fi: int = 1
        if from_ty == IR_FLOAT:
            fi = 0
        ti: int = 1
        if to_ty == IR_FLOAT:
            ti = 0
        if fi == ti:
            # int/bool（含定宽→int、int→bool）位模式已是规范值：无指令。
            return v
        return builder_def(m, f, to_ty, rec_unary("convert", v))
    # G10：类指针之间的赋值/传参是**无指令**的（ABI 都是 8 字节堆指针；
    # typecheck 对未知联合槽按首个静态类型定型，lower 直接 store）。
    if ty_is_cls(m.imports, from_ty) and ty_is_cls(m.imports, to_ty):
        return v
    # P0：带 unknown 元素域的容器是 typecheck 的「洞」，赋给具体元素类型的
    # 容器是**无指令**的（同一 8 字节堆指针；assignable 允许 unknown → 任意）。
    if from_ty[0:5] == "list[" and to_ty[0:5] == "list[":
        if from_ty[5:len(from_ty) - 1] == "unknown":
            return v
    # T-COV B04：dict 的 unknown 洞（defaultdict(int) 的 dict[unknown,int]）
    # 赋给具体键/值类型是**无指令**的（同一堆指针；assignable 同口径）。
    if from_ty[0:5] == "dict[" and to_ty[0:5] == "dict[":
        if m.semantic.types.dict_key(from_ty) == "unknown" or m.semantic.types.dict_value(from_ty) == "unknown":
            return v
    # P0（取反方向）：具体元素类型的容器传给「裸 list 注解」的形参
    # （模块接口里是 list[unknown]，typecheck 的洞）同样是无指令的。
    if to_ty[5:len(to_ty) - 1] == "unknown":
        return v
    fi_r: str = from_ty[5:len(from_ty) - 1]
    ti_r: str = to_ty[5:len(to_ty) - 1]
    if fi_r.startswith("list[") and ti_r.startswith("list["):
        if fi_r[5:len(fi_r) - 1] == "unknown" or ti_r[5:len(ti_r) - 1] == "unknown":
            return v
    # cov-set：set/dict/tuple 同族容器指针赋值/传参无指令（同一堆指针）。
    if ty_is_set_ty(from_ty) and ty_is_set_ty(to_ty):
        return v
    if ty_is_dict_ty(from_ty) and ty_is_dict_ty(to_ty):
        return v
    if ty_is_tuple_ty(from_ty) == 1 and ty_is_tuple_ty(to_ty) == 1:
        # 同元数、元素类型不同的定长 tuple 转换必须逐元素重建。
        return tuple_convert(m, f, v, from_ty, to_ty)
    # ── unknown 域（convert_to 的进出）：float 进 unknown 装箱，其余机器字直通 ──
    if from_ty == "unknown" or to_ty == "unknown":
        if to_ty == "unknown" and m.policy.dynamic_values:
            # 0.953：动态标量规范化。None/bool 进 unknown 域使用单例盒，
            # 整数（含 0）保持裸机器字；非数值源（含 Optional 非数值与
            # 推断漏进静态类的 0 空指针）的 0 转成 None 盒。
            if from_ty == IR_NONE:
                return e_call_rt(m, f, "pa_dyn_none", "unknown", [])
            if from_ty == IR_BOOL:
                return e_call_rt(m, f, "pa_dyn_bool", "unknown", [v])
            fb_d: str = ty_opt_inner(from_ty)
            if fb_d == "":
                fb_d = from_ty
            if fb_d != "unknown" and fb_d != "big" and fb_d != "complex" and is_num_ty(fb_d) == 0:
                nv_d: int = e_call_rt(m, f, "pa_dyn_from_optional", "unknown", [v])
                if fresh_take(f, v) == 1:
                    fresh_add(f, nv_d)
                return nv_d
        if from_ty == "unknown" and m.policy.dynamic_values:
            to_o: str = ty_opt_inner(to_ty)
            if to_o != "":
                # 仅真正的 Optional 目标走可空槽解码（Optional[int] 用 pa_dyn_none() 单例；
                # Optional[bool]/Optional[float] 仍无 None 标签，遇 None 抛 TypeError）。
                # 非 Optional 目标保留原有口径：动态容器下标与待宽化推断槽不能在此强转。
                tb_d: str = to_o
                if tb_d != "unknown" and tb_d != "big" and tb_d != "complex" and is_num_ty(tb_d) == 1:
                    if tb_d == IR_FLOAT:
                        nv_num: int = e_call_rt(m, f, "pa_dyn_to_optional_f64", IR_FLOAT, [v])
                        return coerce(m, f, nv_num, IR_FLOAT, to_ty)
                    want_bool: int = 1 if tb_d == IR_BOOL else (2 if tb_d == IR_INT else 0)
                    nv_i: int = e_call_rt(
                        m, f, "pa_dyn_to_optional_scalar", IR_INT,
                        [v, e_const_int(m, f, want_bool)])
                    return coerce(m, f, nv_i, IR_INT, to_ty)
                if tb_d != "unknown" and tb_d != "big" and tb_d != "complex" and is_num_ty(tb_d) == 0:
                    if tb_d == IR_STR:
                        nv_o: int = e_call_rt(m, f, "pa_dyn_to_optional_str", to_ty, [v])
                    else:
                        nv_o = e_call_rt(m, f, "pa_dyn_to_optional", to_ty, [v])
                    if fresh_take(f, v) == 1:
                        fresh_add(f, nv_o)
                    return nv_o
            elif is_num_ty(to_ty) == 0 and to_ty != "big" and to_ty != "complex":
                nv_n: int = e_call_rt(m, f, "pa_dyn_to_optional", to_ty, [v])
                if fresh_take(f, v) == 1:
                    fresh_add(f, nv_n)
                return nv_n
        if from_ty == IR_FLOAT and to_ty == "unknown":
            bx: int = e_call_rt(m, f, "pa_any_from_f64", "unknown", [v])
            rc_temp_push_unknown(m, f, bx)
            return bx
        if from_ty == "unknown" and to_ty == IR_FLOAT:
            return e_call_rt(m, f, "pa_any_to_f64", IR_FLOAT, [v])
        if to_ty == "big":
            # cov：unknown → big = AnyToBig（运行期按 i64/f64/str 标签
            # 分派）→ push_temp + fresh（def_heap + push_temp 同口径）。
            ab: int = e_call_rt(m, f, "pa_any_to_big", "big", [v])
            rc_temp_push(m, f, ab)
            return ab
        return v
    # G10（P3 big）：convert_to 的 big 目标/来源分支。
    if to_ty == "big":
        if from_ty == "u64":
            return big_from_u64(m, f, v)
        if from_ty == IR_FLOAT:
            return big_from_f64(m, f, v)
        if from_ty == IR_INT or from_ty == IR_BOOL:
            return big_from_i64(m, f, v)
        if from_ty == IR_STR:
            # str → big 按十进制解析（RtFn::BigFromStr(v, 10)，
            # def_heap 产物进临时栈 + fresh_vregs）。
            bs: int = e_call_rt(m, f, "pa_big_from_str", "big", [v, e_const_int(m, f, 10)])
            rc_temp_push(m, f, bs)
            return bs
        unsup("coerce " + from_ty + " -> big @line " + str(m.cur_line))
    if from_ty == "big":
        return big_to(m, f, v, to_ty)
    # B17：complex 不是机器字直通（16 字节堆对象）。目标 complex 时
    # int/bool/float → pa_complex_new(float(v), 0.0)（convert_to 的
    # TyKind::Complex 分支；def_heap = fresh，进临时栈）。
    if to_ty == "complex":
        if from_ty == "complex":
            return v
        cf: int = coerce(m, f, v, from_ty, IR_FLOAT)
        cr: int = e_call_rt(m, f, "pa_complex_new", "complex",
                            [cf, e_const_float(m, f, 0.0)])
        rc_temp_push(m, f, cr)
        return cr
    if from_ty == "complex" and to_ty == IR_BOOL:
        # convert_to：complex → bool 走 pa_complex_truth。
        return e_call_rt(m, f, "pa_complex_truth", IR_BOOL, [v])
    # ── Optional 剥壳（from 侧先剥，再 to 侧；None 字面量不剥）──
    fo: str = ty_opt_inner(from_ty)
    if fo != "":
        to2: str = ty_opt_inner(to_ty)
        if to2 == "":
            to2 = to_ty
        if fo == "unknown":
            return coerce_receiver(m, f, v, fo, to2)
        return coerce(m, f, v, fo, to2)
    to3: str = ty_opt_inner(to_ty)
    if to3 != "":
        if from_ty == IR_NONE:
            if to3 == IR_INT and m.policy.dynamic_values:
                return e_call_rt(m, f, "pa_dyn_none", to_ty, [])
            return v
        return coerce(m, f, v, from_ty, to3)
    # Path → str（coerce 的 path-like 协议分支）。
    if to_ty == IR_STR and from_ty == "pathlib.Path":
        ps: int = e_call_rt(m, f, "pa_path_str", IR_STR, [v])
        rc_temp_push(m, f, ps)
        return ps
    # 非数值域任一侧 → 原样直通（coerce 末尾口径；指针/整数机器字）。
    if is_num_ty(from_ty) == 0 or is_num_ty(to_ty) == 0:
        return v
    unsup("coerce " + from_ty + " -> " + to_ty + " @line " + str(m.cur_line))
    return v

def explicit_convert(m: IrMod, f: IrFn, v: int, from_ty: str, to_ty: str) -> int:
    # int(x)/float(x) 的显式转换：IR 类型不同就发 convert（bool→int 也发），
    # 相同的（int(int)、float(float)）不发指令（同）。
    if from_ty == to_ty:
        return v
    return builder_def(m, f, to_ty, rec_unary("convert", v))

def vs(v: int) -> str:
    return "%" + str(v)


def sup_ty_extra(scope_ctx: PyImportContext, t: str) -> bool:
    # 签名类型面（形参/返回/类成员/模块全局）的两种合法形态。
    # * unknown：显式 object/Any 注解的解码结果。
    #     签名面只决定机器字表示（8 字节、按 unknown 探针判堆）；值面未建模的
    #     运算仍由 expr_type/coerce 逐点 fail-closed。
    # * range[T]：pa_range_new 产出的 RC 堆值（traits_of(Range).heap）。
    #     len/下标/迭代值面已建模（is_heap 同口径）。
    if t == "unknown":
        return True
    if t == "range" or t.startswith("range["):
        return True
    # 类对象值类型 type[C]（ClassObj[mk_class(cls)] 签名面；
    # 机器表示 = 运行期类对象指针，8 字节堆值）。
    if t.startswith("type[") and len(t) > 6 and t[len(t) - 1] == "]":
        if cls_find(scope_ctx, t[5:len(t) - 1]) >= 0:
            return True
    return False


def ann_sub_extra(bn: str) -> str:
    # collections.deque 的元素类型在IR 类型文本里被擦除
    # （type_name = "collections.deque"），deque[int]/Deque[str] 解码成同一文本。
    if bn in ("deque", "Deque"):
        return "collections.deque"
    return ""


# ── M4：进程内元数据交接（IR dump 不可见的进程状态）────────────
# ① SLUNK：每函数基础槽的 slot_unknown。
# build_frame_scan_info 的帧记录 scan 清单判据是
#    !owned && (slot_unknown || 类型是 unknown)；堆类型槽「曾收到非堆/unknown
#    源」也置位。canonical -O2 要精确重建（文本启发式看不到这个历史位）。
# ② VMP：每函数基础 vreg 的 maybe-pointer 位（build_frame_scan_info 的
#    maybe_pointer(fn.vreg_ty[v])）。-O2 优化删掉定义指令后的幽灵 vreg 在 IR
# 文本里不可见，但vreg_ty 仍参与临时区扫描位图（scan_mask）的收窄。
# The original function owns its base facts. Inlining adds overrides without
# modifying these lists, including register holes left by dead code.


def lower_ty_maybe_pointer(t: str) -> int:
    # build_frame_scan_info 的 maybe_pointer 类型面
    # （TyKind::Unknown/BoundMethod/StructPtr；Optional 递归到内层）。
    t2: str = t
    k: int = 0
    while k + 7 <= len(t2):
        if t2[k:k + 7] == " | None":
            t2 = t2[0:k]
            k = -1
            break
        k += 1
    if t2 == "unknown":
        return 1
    if t2[0:4] == "ptr[" or t2 == "ptr":
        return 1
    if t2[0:7] == "method ":
        return 1
    return 0


def lower_store_slot_idx(rec: Rec) -> int:
    if rec.op == "store.slot":
        return rec.operands.slot
    return -1


def lower_frame_facts(m: IrMod) -> None:
    i: int = 0
    while i < len(m.funcs):
        of: IrFn = m.funcs[i]
        frame: FrameFacts = m.facts.frames[i]
        # store_slot 的「unknown→已知类型升级」历史位（typecheck 把
        # 循环目标声成 unknown、lower 首次写已知值时置 slot_unknown；IR 文本面
        # 不可见）。可观测来源（全语料实测只有这两类）：
        #   ① 函数内 for-gen 循环目标、槽类型 None：generator 元素类型 tc 未定；
        #   ② 函数内用户类迭代目标（for.iter 老 setjmp 路径）：__next__ 动态派发。
        # 模块级循环目标落在全局（无槽），入口 __pa_main 因此排除。
        su: list[int] = []
        s = 0
        while s < len(of.slot_ty):
            u: int = 0
            if s < len(of.ownership.dynamic) and of.ownership.dynamic[s] == 1:
                u = 1
            su.append(u)
            s += 1
        b: int = 0
        while b < len(of.blocks):
            nm: str = of.blocks[b].name
            gen_loop: int = nm.find("for.gen.body")
            it_loop: int = nm.find("for.iter.fetch")
            if gen_loop >= 0 or it_loop >= 0:
                first_s: int = -1
                last_s: int = -1
                for in2 in of.blocks[b].insts:
                    if in2.op == "store.slot":
                        sidx: int = lower_store_slot_idx(in2)
                    else:
                        sidx = -1
                    if sidx >= 0:
                        if first_s < 0:
                            first_s = sidx
                        last_s = sidx
                tgt: int = -1
                if gen_loop >= 0:
                    tgt = first_s
                    if tgt >= 0 and tgt < len(of.slot_ty):
                        if of.slot_ty[tgt] != "None" and of.slot_ty[tgt] != "unknown":
                            tgt = -1
                else:
                    tgt = last_s
                    if of.idx == 0:
                        tgt = -1
                if tgt >= 0 and tgt < len(su):
                    su[tgt] = 1
            b += 1
        frame.unknown = su
        v: int = 0
        while v < len(of.vtypes):
            frame.maybe_ptr.append(lower_ty_maybe_pointer(of.vtypes[v]))
            v += 1
        v = 0
        while v < of.nv:
            nn2: int = 0
            if v < len(of.vnn):
                nn2 = of.vnn[v]
            frame.nonnegative.append(nn2)
            v += 1
        i += 1


def lower_nn_int_text(t: str) -> int:
    # const.int 的十进制文本（可带负号）-> int64 值（只用于判 >=0）。
    neg: bool = False
    i: int = 0
    if len(t) > 0 and t[0] == "-":
        neg = True
        i = 1
    val: int = 0
    while i < len(t):
        c: str = t[i]
        if c < "0" or c > "9":
            break
        val = val * 10 + (ord(c) - 48)
        i += 1
    if neg:
        val = 0 - val
    return val


def lower_nn_of_body(f: IrFn, rec: Rec) -> int:
    # Only earlier definitions can prove non-negativity at this point.
    op: str = rec.op
    if op == "const.int":
        if lower_nn_int_text(rec.operands.immediate) >= 0:
            return 1
        return 0
    if op == "len":
        return 1
    if op == "bin.and" or op == "bin.shr" or op == "bin.mod":
        if len(rec.uses) != 2:
            return 0
        a: int = rec.uses[0]
        b: int = rec.uses[1]
        n: int = len(f.vnn)
        if op == "bin.mod":
            if b >= 0 and b < n and f.vnn[b] == 1:
                return 1
            return 0
        if a >= 0 and a < n and f.vnn[a] == 1:
            return 1
        if op == "bin.shr":
            return 0
        if b >= 0 and b < n and f.vnn[b] == 1:
            return 1
        return 0
    return 0
