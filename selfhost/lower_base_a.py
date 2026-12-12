# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_base_a.py —— selfhost/lower_base.py 尾段（R60 行限再切，按原行序纯文本切片，无逻辑改动）。
# 顺序契约：lower_base.py → lower_base_a.py → lower_ir.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
def ty_opt_inner(ty: str) -> str:
    # stage0 TypeKind::Optional 的文本形态 "X | None" → X；非 Optional 返回空串。
    if len(ty) > 7 and ty[len(ty) - 7:] == " | None":
        return ty[0:len(ty) - 7]
    return ""

def ty_opt_strip(ty: str) -> str:
    # R63 B02：值面分派用的「Optional 内层类型」（stage0 的 expr 静态类型在
    # 窄化后是内层 T，但 IR vreg/槽类型仍是 "T | None"）——只影响分派判据，
    # 不影响 IR 类型文本（类型文本继续用原 Optional 形态）。
    oi: str = ty_opt_inner(ty)
    if oi != "":
        return oi
    return ty

def coerce(m: IrMod, f: IrFn, v: int, from_ty: str, to_ty: str) -> int:
    # stage0 Lowerer::coerce 的逐分支移植（src/lower/expr_convert.cpp:273）。
    # 顺序与 stage0 一致：数值标量 → 类指针 → 容器洞 → unknown 域（float
    # 装箱/解盒）→ big → Optional 剥壳 → Path→str → 非数值直通。
    if from_ty == to_ty:
        return v
    # ── 数值域标量（stage0：定宽目标总发 Convert；float 目标从定宽发 Convert；
    #    其余 from_int==to_int 直通，否则 convert）──
    if is_num_ty(from_ty) == 1 and is_num_ty(to_ty) == 1:
        if to_ty == "u64":
            return fn_def(m, f, "u64", "convert " + vs(v))
        # R63 B02：定宽整数（含 u64）目标总发 Convert（按宽度截断 + 扩展）——
        # 这是「宽→窄」的唯一落地点（stage0 coerce 的 is_fixed_int(to) 分支）。
        if is_fixed_wide_ty(to_ty) == 1:
            return fn_def(m, f, to_ty, "convert " + vs(v))
        if to_ty == IR_FLOAT and is_fixed_wide_ty(from_ty) == 1:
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
    # R39 G10：类指针之间的赋值/传参是**无指令**的（ABI 都是 8 字节堆指针；
    # stage0 typecheck 对未知联合槽按首个静态类型定型，lower 直接 store）。
    if ty_is_cls(from_ty) == 1 and ty_is_cls(to_ty) == 1:
        return v
    # R48 P0：带 unknown 元素域的容器是 typecheck 的「洞」，赋给具体元素类型的
    # 容器是**无指令**的（同一 8 字节堆指针；stage0 assignable 允许 unknown → 任意）。
    if from_ty[0:5] == "list[" and to_ty[0:5] == "list[":
        if from_ty[5:len(from_ty) - 1] == "unknown":
            return v
    # R60 T-COV B04：dict 的 unknown 洞（defaultdict(int) 的 dict[unknown,int]）
    # 赋给具体键/值类型是**无指令**的（同一堆指针；stage0 assignable 同口径）。
    if from_ty[0:5] == "dict[" and to_ty[0:5] == "dict[":
        if dict_key_ty(from_ty) == "unknown" or dict_val_ty(from_ty) == "unknown":
            return v
    # R49 P0（取反方向）：具体元素类型的容器传给「裸 list 注解」的形参
    # （模块接口里是 list[unknown]，stage0 typecheck 的洞）同样是无指令的。
    if to_ty[5:len(to_ty) - 1] == "unknown":
        return v
    fi_r: str = from_ty[5:len(from_ty) - 1]
    ti_r: str = to_ty[5:len(to_ty) - 1]
    if fi_r[0:5] == "list[" and ti_r[0:5] == "list[":
        if fi_r[5:len(fi_r) - 1] == "unknown" or ti_r[5:len(ti_r) - 1] == "unknown":
            return v
    # R60 cov-set：set/dict/tuple 同族容器指针赋值/传参无指令（同一堆指针）。
    if ty_is_set_ty(from_ty) == 1 and ty_is_set_ty(to_ty) == 1:
        return v
    if ty_is_dict_ty(from_ty) == 1 and ty_is_dict_ty(to_ty) == 1:
        return v
    if ty_is_tuple_ty(from_ty) == 1 and ty_is_tuple_ty(to_ty) == 1:
        return v
    # ── unknown 域（stage0 convert_to 的进出）──
    # float 进 unknown 要装箱（CPYFLOAT 表示），unknown 出 float 要解盒；
    # 其余 unknown 与非数值目标之间是机器字直通（stage0 coerce 同口径）。
    if from_ty == "unknown" or to_ty == "unknown":
        if from_ty == IR_FLOAT and to_ty == "unknown":
            bx: int = e_call_rt(m, f, "pa_any_from_f64", "unknown", [v])
            rc_temp_push_unknown(m, f, bx)
            return bx
        if from_ty == "unknown" and to_ty == IR_FLOAT:
            return e_call_rt(m, f, "pa_any_to_f64", IR_FLOAT, [v])
        if to_ty == "big":
            # R67 B02 负结论：unknown → big 需要 stage0 的 pa_any_to_big（动态
            # i64/f64/str 分派），但 selfhost asm 侧未注册该 rt 名（asm_* 属另一
            # 轨），lower 侧单点发射会在 asm 阶段 fail —— 保持 fail-closed。
            unsup("coerce " + from_ty + " -> big")
        return v
    # R39 G10（P3 big）：stage0 convert_to 的 big 目标/来源分支。
    if to_ty == "big":
        if from_ty == "u64":
            return big_from_u64(m, f, v)
        if from_ty == IR_FLOAT:
            return big_from_f64(m, f, v)
        if from_ty == IR_INT or from_ty == IR_BOOL:
            return big_from_i64(m, f, v)
        if from_ty == IR_STR:
            # R67 B02：str → big 按十进制解析（stage0：RtFn::BigFromStr(v, 10)，
            # def_heap 产物 = 新堆值直接拥有，不进临时栈）。
            bs: int = e_call_rt(m, f, "pa_big_from_str", "big", [v, e_const_int(m, f, 10)])
            fresh_add(f, bs)
            return bs
        unsup("coerce " + from_ty + " -> big @line " + str(m.cur_line))
    if from_ty == "big":
        return big_to(m, f, v, to_ty)
    # ── Optional 剥壳（stage0：from 侧先剥，再 to 侧；None 字面量不剥）──
    fo: str = ty_opt_inner(from_ty)
    if fo != "":
        to2: str = ty_opt_inner(to_ty)
        if to2 == "":
            to2 = to_ty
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

def vs(v: int) -> str:
    return "%" + str(v)


# ── IR 发射原语 ──────────────────────────────────────────────────────
def fn_alloc(f: IrFn) -> int:
    v: int = f.nv
    f.nv += 1
    f.vtypes.append("")
    return v


def fn_term(f: IrFn) -> bool:
    b: BBlk = f.blocks[f.cur]
    if len(b.insts) == 0:
        return False
    last: Rec = b.insts[len(b.insts) - 1]
    if last.op == "jump" or last.op == "branch" or last.op == "return":
        return True
    # R57/R59：gen.await/gen.rethrow/gen.done/gen.yield 是 stage0 终止指令。
    if last.op == "gen.await" or last.op == "gen.rethrow" or last.op == "gen.done" or last.op == "gen.yield":
        return True
    if last.op == "call.rt" and is_noreturn_rt(last.text) == 1:
        # stage0 is_terminator：raise/reraise 等 noreturn 运行时调用也算终止。
        return True
    return False


def sup_ty_extra(t: str) -> int:
    # R67 B02：签名类型面（形参/返回/类成员/模块全局）的两种 stage0 合法形态。
    #   * unknown：显式 object/Any 注解的解码结果（stage0 TyKind::Unknown）。
    #     签名面只决定机器字表示（8 字节、按 unknown 探针判堆）；值面未建模的
    #     运算仍由 expr_type/coerce 逐点 fail-closed。
    #   * range[T]：pa_range_new 产出的 RC 堆值（stage0 traits_of(Range).heap）。
    #     len/下标/迭代值面已建模（is_heap 同口径）。
    if t == "unknown":
        return 1
    if t == "range" or t[0:6] == "range[":
        return 1
    return 0


def ann_sub_extra(bn: str) -> str:
    # R67 B02：collections.deque 的元素类型在 stage0 IR 类型文本里被擦除
    # （type_name = "collections.deque"），deque[int]/Deque[str] 解码成同一文本。
    if bn == "deque" or bn == "Deque":
        return "collections.deque"
    return ""
