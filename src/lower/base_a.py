# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_base_a.py —— selfhost/lower_base.py 尾段（行限再切，按原行序纯文本切片，无逻辑改动）。
# 顺序契约：lower_base.py → lower_base_a.py → lower_ir.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由仓库种子/上一代编译器编译（见 git show selfhost-r89:selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──

def is_heap(ty: str) -> bool:
    # B02：typing 注解别名（Any/Dict/List/... 的全局槽类型文本就是别名
    # 本身）在 stage0 是堆值（release_globals 发 pa_rc_dec）。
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
        # G15：异常值（stage0 ir_is_heap：TyKind::Exception / 富异常实例）。
        return True
    # 值类型 struct 是 RC 堆对象（payload 前有隐藏 RC 头；ptr[struct] 不是）。
    if struct_find(t0) >= 0:
        return True
    i: int = 0
    while i < len(CLASS_TYS):
        if t0 == CLASS_TYS[i]:
            return True
        i += 1
    # 纯 Python stdlib 模块类（queue.Queue/io.StringIO/...）与模块异常类
    # 都是 RC 堆对象（槽/临时栈/全局按堆口径处理）。
    if pymodcls_is_ty(t0) or pymodcls_is_exc_ty(t0):
        return True
    # T-COV B04：原生模块类（datetime/timedelta/pathlib.Path/re.Pattern/
    # re.Match/collections.deque；stage0 ty_kind_traits.heap = true，含 Optional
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
    t: str = comp_slot_ty_find(nm)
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
    # const.float 文本 = stage0 IR dump 的 std::format("{}", double)：最短往返
    # 十进制，定长/科学按「谁短用谁、平手取定长」，指数至少两位带符号。
    # 这里用 pa 的 str(float)（= CPython repr，位数与 std::format 一致）拆分
    # 出 digits/decpt 后按 to_chars 的选型规则重排。
    # B04：math.inf / math.nan 常量（stage0 IR dump 文本 "inf"/"-inf"/"nan"；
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
    # B02：定宽整数（i8..u32/u64）是数值标量（stage0 is_int_kind）。
    if is_fixed_wide_ty(t):
        return 1
    return 0

def is_fp_ty_l(t: str) -> bool:
    return t == IR_FLOAT

def arith_ty(lt: str, rt: str, op: str) -> str:
    # stage0 的 usual arithmetic conversions：+ - * // % ** 在任一侧是 float 时
    # 结果是 float；真除 / 恒为 float。bool 与 float 混用 typecheck 已拒绝。
    if op == "/":
        return IR_FLOAT
    # G10（P3 big）：任一侧 big 的整数算术/位运算结果保持 big
    # （stage0 typecheck promote：big 与任何数值合并 → big；SLASH 恒 float）。
    if lt == "big" or rt == "big":
        return "big"
    if is_fp_ty_l(lt) or is_fp_ty_l(rt):
        if lt == IR_BOOL or rt == IR_BOOL:
            unsup("bool/float arithmetic")
        return IR_FLOAT
    # B02：位运算/移位按 stage0 int_promote/int_shift_result 的整数提升；
    # & | ^ 取提升后的宽度类型，<< >> 结果跟随左操作数类型（C 口径）。
    if op in ("&", "|", "^"):
        return int_promote_ty(lt, rt)
    if op in ("<<", ">>"):
        if fixed_width_of(lt) > 0:
            return lt
        return IR_INT
    return int_promote_ty(lt, rt)

def big_from_i64(m: IrMod, f: IrFn, v: int) -> int:
    # stage0 convert_to：int/bool → big 走 pa_big_from_i64；新堆值进临时栈。
    r: int = e_call_rt(m, f, "pa_big_from_i64", "big", [v])
    rc_temp_push(m, f, r)
    return r

def big_from_u64(m: IrMod, f: IrFn, v: int) -> int:
    r: int = e_call_rt(m, f, "pa_big_from_u64", "big", [v])
    rc_temp_push(m, f, r)
    return r

def big_from_f64(m: IrMod, f: IrFn, v: int) -> int:
    # stage0：float → big 按 int(float) 向零截断（pa_big_from_f64）。
    r: int = e_call_rt(m, f, "pa_big_from_f64", "big", [v])
    rc_temp_push(m, f, r)
    return r

def big_to(m: IrMod, f: IrFn, v: int, to_ty: str) -> int:
    # stage0 convert_to 的 big 来源分支：出 big 不是机器字直通。
    if to_ty == IR_INT or to_ty == IR_BOOL:
        return e_call_rt(m, f, "pa_big_to_i64", IR_INT, [v])
    # cov：定宽整数目标 = BigToI64 再按目标宽度 convert（stage0：
    # BigToI64 后 is_fixed_int(to) 再 convert_to int→to）。
    if is_fixed_wide_ty(to_ty):
        w0: int = e_call_rt(m, f, "pa_big_to_i64", IR_INT, [v])
        return fn_def(m, f, to_ty, "convert " + vs(w0))
    if to_ty == "u64":
        w: int = e_call_rt(m, f, "pa_big_to_i64", IR_INT, [v])
        return fn_def(m, f, "u64", "convert " + vs(w))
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

def dyn_meta_enable(ci: int, need_dict: int) -> None:
    # 本次 lower 的类表随模块重置；字段编码为模块级开关，字典随实例布局继承。
    for cl in CLASSES:
        cl.dyn_meta = 1
        if need_dict == 1:
            if ci < 0 or cl.cid == ci:
                cl.needs_dict = 1
            for base in cl.mro:
                if base == ci:
                    cl.needs_dict = 1


def ty_opt_inner(ty: str) -> str:
    # stage0 TypeKind::Optional 的文本形态 "X | None" → X；非 Optional 返回空串。
    if len(ty) > 7 and ty.endswith(" | None"):
        return ty[0:len(ty) - 7]
    return ""

def ty_opt_strip(ty: str) -> str:
    # B02：值面分派用的「Optional 内层类型」（stage0 的 expr 静态类型在
    # 窄化后是内层 T，但 IR vreg/槽类型仍是 "T | None"）——只影响分派判据，
    # 不影响 IR 类型文本（类型文本继续用原 Optional 形态）。
    oi: str = ty_opt_inner(ty)
    if oi != "":
        return oi
    return ty

def tuple_elem_kind(ts: list[str]) -> int:
    # stage0 list_kind（Tuple 分支）：元素 unknown→3 / 堆→1 / 标量→0；不同→2。
    k: int = 3
    i: int = 0
    while i < len(ts):
        t: str = ts[i]
        o: int = 3
        if t not in ("", "unknown"):
            if is_heap(t) == 1:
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
    # stage0 convert_to 的元组元素级重建（build_seq_vregs(is_tuple=true)）：
    # 同元数定长 tuple 且元素类型有差异时逐元素 index.get.unchecked → coerce →
    # tuple.new；新元组自己持有元素引用（fresh 值延迟 take，堆值 retain）。
    fe: list[str] = tuple_elem_tys(from_ty)
    te: list[str] = tuple_elem_tys(to_ty)
    if len(fe) != len(te) or len(fe) == 0:
        return v
    if fe[len(fe) - 1] == "..." or te[len(te) - 1] == "...":
        # 变长元组（tuple[T, ...]）不做元素级重建（stage0 同口径：variadic 跳过）。
        return v
    differs: bool = False
    i: int = 0
    while i < len(fe):
        if fe[i] != te[i]:
            differs = True
        i += 1
    if not differs:
        return v
    kind: int = tuple_elem_kind(te)
    # stage0 build_seq_vregs 两遍：先逐元素取原值（vreg 类型 = 源元素类型），
    # 再按目标元素类型 coerce + 所有权记账（IR 行序逐字节同 stage0）。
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
        ev: int = coerce_receiver(m, f, raw[i], fe[i], te[i])
        if kind != 0:
            if fresh_take(f, ev) == 1:
                fresh_vals.append(ev)
            else:
                evt: str = fn_vty(f, ev)
                if is_heap(evt) == 1:
                    rc_inc(m, f, ev)
                elif evt in ("unknown", ""):
                    rc_inc_unknown(m, f, ev)
        vals.append(ev)
        i += 1
    tv: int = e_tuple_new(m, f, vals, to_ty)
    rc_temp_push(m, f, tv)
    i = 0
    while i < len(fresh_vals):
        rc_temp_take(m, f, fresh_vals[i])
        i += 1
    return tv

def coerce_receiver(m: IrMod, f: IrFn, v: int, src: str, dst: str) -> int:
    # Inferred loop slots may carry arbitrary words; decode only at a typed boundary.
    if m.legacy_canonical == 0 and src == "unknown":
        if dst == IR_INT:
            return e_call_rt(m, f, "pa_any_to_i64", IR_INT, [v])
        if dst == IR_BOOL:
            return e_call_rt(m, f, "pa_truth_unknown", IR_BOOL, [v])
    return coerce(m, f, v, src, dst)


def coerce_index_i64(m: IrMod, f: IrFn, v: int, src: str) -> int:
    # 容器下标只允许整数语义；未知来源需在运行期按标签拒绝 float/str。
    if m.legacy_canonical == 0 and src == "unknown":
        return e_call_rt(m, f, "pa_any_index_i64", IR_INT, [v])
    return coerce(m, f, v, src, IR_INT)


def coerce_declared(m: IrMod, f: IrFn, v: int, src: str, dst: str, declared: int) -> int:
    # 仅显式标注/声明边界按目标类型解盒；推断槽保留动态值。
    if declared == 1:
        return coerce_receiver(m, f, v, src, dst)
    return coerce(m, f, v, src, dst)

def cls_field_annotated(ci: int, attr: str) -> int:
    # 对象字段写只在字段有显式标注时按声明类型解盒；
    # self.x = 0 这类隐式字段的推断类型会被后续未知值重绑定，不能硬转。
    mro: list[int] = CLASSES[ci].mro
    j: int = 0
    while j < len(mro):
        bc: Cls = CLASSES[mro[j]]
        k: int = bc.pre_field_n
        while k < len(bc.fields):
            if bc.fields[k] == attr:
                if k < bc.pre_field_n + bc.own_field_n:
                    return 1
                return 0
            k += 1
        j += 1
    return 1

def coerce(m: IrMod, f: IrFn, v: int, from_ty: str, to_ty: str) -> int:
    # stage0 Lowerer::coerce 的逐分支移植（cpp-final:src/lower/expr_convert.cpp:273）。
    # 顺序与 stage0 一致：数值标量 → 类指针 → 容器洞 → unknown 域（float
    # 装箱/解盒）→ big → Optional 剥壳 → Path→str → 非数值直通。
    # B02：联合类型与 unknown 同值域（机器字直通 / float 装箱口径一致）。
    # 值类型 struct 的赋值/传参/返回一律复制 payload（值语义；源与目标
    # 同一 struct 时也要复制）。复制品是新堆值：进临时栈并由写槽 take。
    if struct_find(from_ty) >= 0 and struct_find(to_ty) >= 0:
        cp: int = fn_def(m, f, to_ty, "struct.copy " + vs(v) + ", " +
                         str(struct_size(to_ty)))
        rc_temp_push(m, f, cp)
        return cp
    if ty_union_domain(from_ty) == 1 and from_ty != "unknown":
        from_ty = "unknown"
    if ty_union_domain(to_ty) == 1 and to_ty != "unknown":
        to_ty = "unknown"
    if from_ty == to_ty:
        return v
    # ── 数值域标量（stage0：定宽目标总发 Convert；float 目标从定宽发 Convert；
    #    其余 from_int==to_int 直通，否则 convert）──
    if is_num_ty(from_ty) == 1 and is_num_ty(to_ty) == 1:
        if to_ty == "u64":
            return fn_def(m, f, "u64", "convert " + vs(v))
        # B02：定宽整数（含 u64）目标总发 Convert（按宽度截断 + 扩展）——
        # 这是「宽→窄」的唯一落地点（stage0 coerce 的 is_fixed_int(to) 分支）。
        if is_fixed_wide_ty(to_ty):
            return fn_def(m, f, to_ty, "convert " + vs(v))
        if to_ty == IR_FLOAT and is_fixed_wide_ty(from_ty):
            return fn_def(m, f, to_ty, "convert " + vs(v))
        fi: int = 1
        if from_ty == IR_FLOAT:
            fi = 0
        ti: int = 1
        if to_ty == IR_FLOAT:
            ti = 0
        if fi == ti:
            # int/bool（含定宽→int、int→bool）位模式已是规范值：无指令。
            return v
        return fn_def(m, f, to_ty, "convert " + vs(v))
    # G10：类指针之间的赋值/传参是**无指令**的（ABI 都是 8 字节堆指针；
    # stage0 typecheck 对未知联合槽按首个静态类型定型，lower 直接 store）。
    if ty_is_cls(from_ty) and ty_is_cls(to_ty):
        return v
    # P0：带 unknown 元素域的容器是 typecheck 的「洞」，赋给具体元素类型的
    # 容器是**无指令**的（同一 8 字节堆指针；stage0 assignable 允许 unknown → 任意）。
    if from_ty[0:5] == "list[" and to_ty[0:5] == "list[":
        if from_ty[5:len(from_ty) - 1] == "unknown":
            return v
    # T-COV B04：dict 的 unknown 洞（defaultdict(int) 的 dict[unknown,int]）
    # 赋给具体键/值类型是**无指令**的（同一堆指针；stage0 assignable 同口径）。
    if from_ty[0:5] == "dict[" and to_ty[0:5] == "dict[":
        if dict_key_ty(from_ty) == "unknown" or dict_val_ty(from_ty) == "unknown":
            return v
    # P0（取反方向）：具体元素类型的容器传给「裸 list 注解」的形参
    # （模块接口里是 list[unknown]，stage0 typecheck 的洞）同样是无指令的。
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
        # stage0 convert_to 0.359：同元数、元素类型不同的定长 tuple 转换必须
        # 逐元素重建（机器字直通会让 int 位模式冒充 double/big 指针）。
        return tuple_convert(m, f, v, from_ty, to_ty)
    # ── unknown 域（stage0 convert_to 的进出）──
    # float 进 unknown 要装箱（CPYFLOAT 表示），unknown 出 float 要解盒；
    # 其余 unknown 与非数值目标之间是机器字直通（stage0 coerce 同口径）。
    if from_ty == "unknown" or to_ty == "unknown":
        if to_ty == "unknown":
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
        if from_ty == "unknown":
            to_o: str = ty_opt_inner(to_ty)
            tb_d: str = to_o
            if tb_d == "":
                tb_d = to_ty
            if tb_d != "unknown" and tb_d != "big" and tb_d != "complex" and is_num_ty(tb_d) == 0:
                nv_o: int = e_call_rt(m, f, "pa_dyn_to_optional", to_ty, [v])
                if fresh_take(f, v) == 1:
                    fresh_add(f, nv_o)
                return nv_o
        if from_ty == IR_FLOAT and to_ty == "unknown":
            bx: int = e_call_rt(m, f, "pa_any_from_f64", "unknown", [v])
            rc_temp_push_unknown(m, f, bx)
            return bx
        if from_ty == "unknown" and to_ty == IR_FLOAT:
            return e_call_rt(m, f, "pa_any_to_f64", IR_FLOAT, [v])
        if to_ty == "big":
            # cov：unknown → big = stage0 AnyToBig（运行期按 i64/f64/str 标签
            # 分派）→ push_temp + fresh（def_heap + push_temp 同口径）。
            ab: int = e_call_rt(m, f, "pa_any_to_big", "big", [v])
            rc_temp_push(m, f, ab)
            return ab
        return v
    # G10（P3 big）：stage0 convert_to 的 big 目标/来源分支。
    if to_ty == "big":
        if from_ty == "u64":
            return big_from_u64(m, f, v)
        if from_ty == IR_FLOAT:
            return big_from_f64(m, f, v)
        if from_ty == IR_INT or from_ty == IR_BOOL:
            return big_from_i64(m, f, v)
        if from_ty == IR_STR:
            # B02：str → big 按十进制解析（stage0：RtFn::BigFromStr(v, 10)，
            # def_heap 产物进临时栈 + fresh_vregs）。
            bs: int = e_call_rt(m, f, "pa_big_from_str", "big", [v, e_const_int(m, f, 10)])
            rc_temp_push(m, f, bs)
            return bs
        unsup("coerce " + from_ty + " -> big @line " + str(m.cur_line))
    if from_ty == "big":
        return big_to(m, f, v, to_ty)
    # B17：complex 不是机器字直通（16 字节堆对象）。目标 complex 时
    # int/bool/float → pa_complex_new(float(v), 0.0)（stage0 convert_to 的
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
        # stage0 convert_to：complex → bool 走 pa_complex_truth。
        return e_call_rt(m, f, "pa_complex_truth", IR_BOOL, [v])
    # ── Optional 剥壳（stage0：from 侧先剥，再 to 侧；None 字面量不剥）──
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
            return v
        return coerce(m, f, v, from_ty, to3)
    # Path → str（stage0 coerce 的 path-like 协议分支）。
    if to_ty == IR_STR and from_ty == "pathlib.Path":
        ps: int = e_call_rt(m, f, "pa_path_str", IR_STR, [v])
        rc_temp_push(m, f, ps)
        return ps
    # 非数值域任一侧 → 原样直通（stage0 coerce 末尾口径；指针/整数机器字）。
    if is_num_ty(from_ty) == 0 or is_num_ty(to_ty) == 0:
        return v
    unsup("coerce " + from_ty + " -> " + to_ty + " @line " + str(m.cur_line))
    return v

def explicit_convert(m: IrMod, f: IrFn, v: int, from_ty: str, to_ty: str) -> int:
    # int(x)/float(x) 的显式转换：IR 类型不同就发 convert（bool→int 也发），
    # 相同的（int(int)、float(float)）不发指令（stage0 同）。
    if from_ty == to_ty:
        return v
    return fn_def(m, f, to_ty, "convert " + vs(v))

VS_CACHE: list[str] = []
def vs(v: int) -> str:
    n: int = len(VS_CACHE)
    if v >= 0 and v < n:
        s: str = VS_CACHE[v]
        if s != "":
            return s
    else:
        while len(VS_CACHE) <= v:
            VS_CACHE.append("")
    w: str = "%" + str(v)
    if v >= 0:
        VS_CACHE[v] = w
    return w


# ── IR 发射原语 ──────────────────────────────────────────────────────
def fn_alloc(f: IrFn) -> int:
    v: int = f.nv
    f.nv += 1
    f.vtypes.append("")
    f.vnn.append(0)
    return v


def fn_term(f: IrFn) -> bool:
    b: BBlk = f.blocks[f.cur]
    if len(b.insts) == 0:
        return False
    last: Rec = b.insts[len(b.insts) - 1]
    if last.op == "jump" or last.op == "branch" or last.op == "return":
        return True
    # gen.await/gen.rethrow/gen.done/gen.yield 是 stage0 终止指令。
    if last.op == "gen.await" or last.op == "gen.rethrow" or last.op == "gen.done" or last.op == "gen.yield":
        return True
    if last.op == "call.rt" and is_noreturn_rt(last.text):
        # stage0 is_terminator：raise/reraise 等 noreturn 运行时调用也算终止。
        return True
    return False


def sup_ty_extra(t: str) -> bool:
    # B02：签名类型面（形参/返回/类成员/模块全局）的两种 stage0 合法形态。
    #   * unknown：显式 object/Any 注解的解码结果（stage0 TyKind::Unknown）。
    #     签名面只决定机器字表示（8 字节、按 unknown 探针判堆）；值面未建模的
    #     运算仍由 expr_type/coerce 逐点 fail-closed。
    #   * range[T]：pa_range_new 产出的 RC 堆值（stage0 traits_of(Range).heap）。
    #     len/下标/迭代值面已建模（is_heap 同口径）。
    if t == "unknown":
        return True
    if t == "range" or t.startswith("range["):
        return True
    # B06：类对象值类型 type[C]（stage0 ClassObj[mk_class(cls)] 签名面；
    # 机器表示 = 运行期类对象指针，8 字节堆值）。
    if t.startswith("type[") and len(t) > 6 and t[len(t) - 1] == "]":
        if cls_find(t[5:len(t) - 1]) >= 0:
            return True
    return False


def ann_sub_extra(bn: str) -> str:
    # B02：collections.deque 的元素类型在 stage0 IR 类型文本里被擦除
    # （type_name = "collections.deque"），deque[int]/Deque[str] 解码成同一文本。
    if bn in ("deque", "Deque"):
        return "collections.deque"
    return ""


# ── M4：进程内元数据交接（IR dump 不可见的 stage0 进程状态）────────────
# ① SLUNK：每函数基础槽的 slot_unknown（stage0 IRFunction::slot_unknown）。
#    stage0 build_frame_scan_info 的帧记录 scan 清单判据是
#    !owned && (slot_unknown || 类型是 unknown)；堆类型槽「曾收到非堆/unknown
#    源」也置位。canonical -O2 要精确重建（文本启发式看不到这个历史位）。
# ② VMP：每函数基础 vreg 的 maybe-pointer 位（stage0 build_frame_scan_info 的
#    maybe_pointer(fn.vreg_ty[v])）。-O2 优化删掉定义指令后的幽灵 vreg 在 IR
#    文本里不可见，但 C++ 的 vreg_ty 仍参与临时区扫描位图（scan_mask）的收窄。
# The original function owns its base facts. Inlining adds overrides without
# modifying these lists, including register holes left by dead code.


def lower_ty_maybe_pointer(t: str) -> int:
    # stage0 cpp-final:src/backend/block.cpp build_frame_scan_info 的 maybe_pointer 类型面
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
    # Rec.text 形如 "store.slot s3, %15"（lower 期 store.slot 的槽号面）。
    tx: str = rec.text
    lead: str = "store.slot s"
    i: int = 0
    while i + 12 <= len(tx):
        if tx[i:i + 12] == lead:
            v: int = 0
            i += 12
            while i < len(tx) and tx[i] >= "0" and tx[i] <= "9":
                v = v * 10 + (ord(tx[i]) - 48)
                i += 1
            return v
        i += 1
    return -1


def lower_frame_facts(m: IrMod) -> None:
    i: int = 0
    while i < len(m.funcs):
        of: IrFn = m.funcs[i]
        frame: FrameFacts = m.facts.frames[i]
        # M4：C++ store_slot 的「unknown→已知类型升级」历史位（typecheck 把
        # 循环目标声成 unknown、lower 首次写已知值时置 slot_unknown；IR 文本面
        # 不可见）。可观测来源（C++ 全语料实测只有这两类）：
        #   ① 函数内 for-gen 循环目标、槽类型 None：generator 元素类型 tc 未定；
        #   ② 函数内用户类迭代目标（for.iter 老 setjmp 路径）：__next__ 动态派发。
        # 模块级循环目标落在全局（无槽），入口 __pa_main 因此排除。
        su: list[int] = []
        s = 0
        while s < len(of.slot_ty):
            u: int = 0
            if s < len(of.slot_unknown) and of.slot_unknown[s] == 1:
                u = 1
            su.append(u)
            s += 1
        b: int = 0
        while b < len(of.blocks):
            nm: str = of.blocks[b].name
            gen_loop: int = find_sub(nm, "for.gen.body")
            it_loop: int = find_sub(nm, "for.iter.fetch")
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


def lower_nn_vreg_text(t: str) -> int:
    # IR 文本操作数 "%<digits>" -> vreg 号；其它形态返回 -1。
    if len(t) < 2 or t[0] != "%":
        return -1
    v: int = 0
    i: int = 1
    while i < len(t):
        c: str = t[i]
        if c < "0" or c > "9":
            return -1
        v = v * 10 + (ord(c) - 48)
        i += 1
    return v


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


def lower_nn_of_body(f: IrFn, body: str) -> int:
    # stage0 Lowerer::nonneg_of（cpp-final:src/lower/idiom.cpp）的 lower 期文本面复刻：
    #   const.int>=0 / len / LoadSlot 非负窗口 / bin.and(任一侧) / bin.shr(被移位数)
    #   / bin.mod(除数非负 -> 结果与除数同号)。
    # fn_def 在**定义时刻**调用（此时 f.vnn 已有全部前序定义），与 C++ def() 等价；
    # load.slot 的窗口位（-O1+ 的 for-range）由 asm 侧按形状还原（见 asm_nn），
    # 这里给 0。
    sp: int = body.find(" ")
    op: str = body
    args: str = ""
    if sp >= 0:
        op = body[0:sp]
        args = body[sp + 1:]
    if op == "const.int":
        if lower_nn_int_text(args) >= 0:
            return 1
        return 0
    if op == "len":
        return 1
    if op == "bin.and" or op == "bin.shr" or op == "bin.mod":
        c: int = args.find(", ")
        if c < 0:
            return 0
        a: int = lower_nn_vreg_text(args[0:c])
        b: int = lower_nn_vreg_text(args[c + 2:])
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
