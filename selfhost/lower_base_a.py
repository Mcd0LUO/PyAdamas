# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_base_a.py —— selfhost/lower_base.py 尾段（R60 行限再切，按原行序纯文本切片，无逻辑改动）。
# 顺序契约：lower_base.py → lower_base_a.py → lower_ir.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
    # R74 cov：定宽整数目标 = BigToI64 再按目标宽度 convert（stage0：
    # BigToI64 后 is_fixed_int(to) 再 convert_to int→to）。
    if is_fixed_wide_ty(to_ty) == 1:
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

def tuple_elem_kind(ts: list[str]) -> int:
    # stage0 list_kind（Tuple 分支）：元素 unknown→3 / 堆→1 / 标量→0；不同→2。
    k: int = 3
    i: int = 0
    while i < len(ts):
        t: str = ts[i]
        o: int = 3
        if t != "" and t != "unknown":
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
    differs: int = 0
    i: int = 0
    while i < len(fe):
        if fe[i] != te[i]:
            differs = 1
        i += 1
    if differs == 0:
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
        ev: int = coerce(m, f, raw[i], fe[i], te[i])
        if kind != 0:
            if fresh_take(f, ev) == 1:
                fresh_vals.append(ev)
            else:
                evt: str = fn_vty(f, ev)
                if is_heap(evt) == 1:
                    rc_inc(m, f, ev)
                elif evt == "unknown" or evt == "":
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

def coerce(m: IrMod, f: IrFn, v: int, from_ty: str, to_ty: str) -> int:
    # stage0 Lowerer::coerce 的逐分支移植（src/lower/expr_convert.cpp:273）。
    # 顺序与 stage0 一致：数值标量 → 类指针 → 容器洞 → unknown 域（float
    # 装箱/解盒）→ big → Optional 剥壳 → Path→str → 非数值直通。
    # R69 B02：联合类型与 unknown 同值域（机器字直通 / float 装箱口径一致）。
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
        # stage0 convert_to 0.359：同元数、元素类型不同的定长 tuple 转换必须
        # 逐元素重建（机器字直通会让 int 位模式冒充 double/big 指针）。
        return tuple_convert(m, f, v, from_ty, to_ty)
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
            # R74 cov：unknown → big = stage0 AnyToBig（运行期按 i64/f64/str 标签
            # 分派）→ push_temp + fresh（def_heap + push_temp 同口径）。
            ab: int = e_call_rt(m, f, "pa_any_to_big", "big", [v])
            rc_temp_push(m, f, ab)
            return ab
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
            # def_heap 产物进临时栈 + fresh_vregs）。
            bs: int = e_call_rt(m, f, "pa_big_from_str", "big", [v, e_const_int(m, f, 10)])
            rc_temp_push(m, f, bs)
            return bs
        unsup("coerce " + from_ty + " -> big @line " + str(m.cur_line))
    if from_ty == "big":
        return big_to(m, f, v, to_ty)
    # R73 B17：complex 不是机器字直通（16 字节堆对象）。目标 complex 时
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
    # R71 B06：类对象值类型 type[C]（stage0 ClassObj[mk_class(cls)] 签名面；
    # 机器表示 = 运行期类对象指针，8 字节堆值）。
    if t[0:5] == "type[" and len(t) > 6 and t[len(t) - 1] == "]":
        if cls_find(t[5:len(t) - 1]) >= 0:
            return 1
    return 0


def ann_sub_extra(bn: str) -> str:
    # R67 B02：collections.deque 的元素类型在 stage0 IR 类型文本里被擦除
    # （type_name = "collections.deque"），deque[int]/Deque[str] 解码成同一文本。
    if bn == "deque" or bn == "Deque":
        return "collections.deque"
    return ""


# ── R68 M4：进程内元数据交接（IR dump 不可见的 stage0 进程状态）────────────
# ① SLUNK：每函数基础槽的 slot_unknown（stage0 IRFunction::slot_unknown）。
#    stage0 build_frame_scan_info 的帧记录 scan 清单判据是
#    !owned && (slot_unknown || 类型是 unknown)；堆类型槽「曾收到非堆/unknown
#    源」也置位。canonical -O2 要精确重建（文本启发式看不到这个历史位）。
# ② VMP：每函数基础 vreg 的 maybe-pointer 位（stage0 build_frame_scan_info 的
#    maybe_pointer(fn.vreg_ty[v])）。-O2 优化删掉定义指令后的幽灵 vreg 在 IR
#    文本里不可见，但 C++ 的 vreg_ty 仍参与临时区扫描位图（scan_mask）的收窄。
# 交接机制与 HANDLER_POOL/VREG_POOL/OWNED_FLAT 一致：lower 结束按函数序填充，
# asm 侧按 f.idx 取用；-O0 不消费（契约产物逐字节不变）。
SLUNK_FLAT: list[int] = []
SLUNK_OFF: list[int] = []
VMP_FLAT: list[int] = []
VMP_OFF: list[int] = []
# ③ NN（R70 M4）：每函数基础 vreg 的非负打标位（stage0 IRFunction::vreg_nonneg
#    的 lower 期口径）。-O2 优化遍把 call 折叠成非负 const.int 后，IR 文本看不出
#    「该位来自 lower 期 call = 0」；asm 若从最终文本重算会过度打标，div-const 判据
#    就与 stage0 不一致（走 mulhi 无符号速判 vs stage0 有符号路径）。inline 追加
#    vreg 走 asm_nn 的 INL_NN 稀疏表（同 R68 VMP 模式）；-O0 不消费。
NN_FLAT: list[int] = []
NN_OFF: list[int] = []


def lower_ty_maybe_pointer(t: str) -> int:
    # stage0 backend/block.cpp build_frame_scan_info 的 maybe_pointer 类型面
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


def lower_meta_pools_fill(m: IrMod) -> None:
    while len(SLUNK_FLAT) > 0:
        SLUNK_FLAT.pop()
    while len(SLUNK_OFF) > 0:
        SLUNK_OFF.pop()
    while len(VMP_FLAT) > 0:
        VMP_FLAT.pop()
    while len(VMP_OFF) > 0:
        VMP_OFF.pop()
    while len(NN_FLAT) > 0:
        NN_FLAT.pop()
    while len(NN_OFF) > 0:
        NN_OFF.pop()
    i: int = 0
    while i < len(m.funcs):
        of: IrFn = m.funcs[i]
        SLUNK_OFF.append(len(SLUNK_FLAT))
        # R68 M4：C++ store_slot 的「unknown→已知类型升级」历史位（typecheck 把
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
        s: int = 0
        while s < len(of.slot_ty):
            SLUNK_FLAT.append(su[s])
            s += 1
        VMP_OFF.append(len(VMP_FLAT))
        v: int = 0
        while v < len(of.vtypes):
            VMP_FLAT.append(lower_ty_maybe_pointer(of.vtypes[v]))
            v += 1
        NN_OFF.append(len(NN_FLAT))
        v = 0
        while v < of.nv:
            nn2: int = 0
            if v < len(of.vnn):
                nn2 = of.vnn[v]
            NN_FLAT.append(nn2)
            v += 1
        i += 1
    SLUNK_OFF.append(len(SLUNK_FLAT))
    VMP_OFF.append(len(VMP_FLAT))
    NN_OFF.append(len(NN_FLAT))


def lower_slot_unknown_flags(fi: int) -> list[int]:
    out: list[int] = []
    if fi < 0 or fi + 1 >= len(SLUNK_OFF):
        return out
    i: int = SLUNK_OFF[fi]
    while i < SLUNK_OFF[fi + 1]:
        out.append(SLUNK_FLAT[i])
        i += 1
    return out


def lower_vreg_mp_flag(fi: int, v: int) -> int:
    if fi < 0 or fi + 1 >= len(VMP_OFF) or v < 0:
        return 0
    if v >= VMP_OFF[fi + 1] - VMP_OFF[fi]:
        return 0
    return VMP_FLAT[VMP_OFF[fi] + v]


def lower_vreg_mp_flags(fi: int) -> list[int]:
    out: list[int] = []
    if fi < 0 or fi + 1 >= len(VMP_OFF):
        return out
    i: int = VMP_OFF[fi]
    while i < VMP_OFF[fi + 1]:
        out.append(VMP_FLAT[i])
        i += 1
    return out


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
    neg: int = 0
    i: int = 0
    if len(t) > 0 and t[0] == "-":
        neg = 1
        i = 1
    val: int = 0
    while i < len(t):
        c: str = t[i]
        if c < "0" or c > "9":
            break
        val = val * 10 + (ord(c) - 48)
        i += 1
    if neg == 1:
        val = 0 - val
    return val


def lower_nn_of_body(f: IrFn, body: str) -> int:
    # stage0 Lowerer::nonneg_of（src/lower/idiom.cpp）的 lower 期文本面复刻：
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


def lower_vreg_nn_flag(fi: int, v: int) -> int:
    if fi < 0 or fi + 1 >= len(NN_OFF) or v < 0:
        return 0
    if v >= NN_OFF[fi + 1] - NN_OFF[fi]:
        return 0
    return NN_FLAT[NN_OFF[fi] + v]


def lower_vreg_nn_flags(fi: int) -> list[int]:
    out: list[int] = []
    if fi < 0 or fi + 1 >= len(NN_OFF):
        return out
    i: int = NN_OFF[fi]
    while i < NN_OFF[fi + 1]:
        out.append(NN_FLAT[i])
        i += 1
    return out
