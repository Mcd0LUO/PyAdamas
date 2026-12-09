// lower/expr_container.cpp —— 列表/字典/集合/条件表达式构造
#include "lower/impl.h"
#include "common/pa_format.h"
#include <limits>
#include <cstdlib>
#include <cstdio>
#include "typecheck/tc_query.h"

namespace pyadamas {

VReg Lowerer::lower_subscript(Subscript& s) {
    VReg obj = expr(*s.value);
    TypePtr ot = tc_.type_of(s.value.get());
    TypePtr ty = tc_.type_of(&s);
    // time.struct_time（0.518）：运行期就是 9 个 int 的 list，所以下标读 = ListGet，
    // 切片 = ListSlice 且类型仍按 tuple[int, ...]（与旧的 tuple 语义完全一致，
    // `gmtime(0)[:6] == (1970,1,1,0,0,0)` 照旧成立）。对象本身只读，写在类型检查
    // 层就拒绝，不会走到这里。
    if (ot && ot->kind == TyKind::StructTime) {
        if (s.slice->kind == ExprKind::Slice) {
            auto& sl = static_cast<SliceExpr&>(*s.slice);
            constexpr int64_t kNone = std::numeric_limits<int64_t>::min();
            auto bound = [&](ExprPtr& e) -> VReg {
                if (!e) return const_int(kNone);
                return coerce(expr(*e), tc_.type_of(e.get()), t_int());
            };
            VReg start = bound(sl.lower);
            VReg stop = bound(sl.upper);
            VReg step = bound(sl.step);
            VReg v = call_runtime(RtFn::ListSlice, mk_tuple_rest(t_int()), {obj, start, stop, step});
            push_temp(v);
            return v;
        }
        VReg si = coerce(expr(*s.slice), tc_.type_of(s.slice.get()), t_int());
        return call_runtime(RtFn::ListGet, t_int(), {obj, si});
    }

    // 0.536：连续内存缓冲区。只支持下标；切片明确报错，不静默降级。
    if (ot && ot->kind == TyKind::Buffer) {
        if (s.slice->kind == ExprKind::Slice) {
            err(s.line, s.col, "buffer does not support slicing");
            return const_none();
        }
        VReg si = coerce(expr(*s.slice), tc_.type_of(s.slice.get()), t_int());
        TypePtr et = ot->sub.empty() ? t_float() : ot->sub[0];
        if (et && et->kind == TyKind::Float)
            return call_runtime(RtFn::BufferGetF64, t_float(), {obj, si});
        return call_runtime(RtFn::BufferGetI64, t_int(), {obj, si});
    }

    if (s.slice->kind == ExprKind::Slice) {
        auto& sl = static_cast<SliceExpr&>(*s.slice);
        constexpr int64_t kNone = std::numeric_limits<int64_t>::min();
        auto bound = [&](ExprPtr& e) -> VReg {
            if (!e) return const_int(kNone);
            VReg v = expr(*e);
            return coerce(v, tc_.type_of(e.get()), t_int());
        };
        VReg start = bound(sl.lower);
        VReg stop = bound(sl.upper);
        VReg step = bound(sl.step);
        if (ot && ot->kind == TyKind::Str) {
            // str 切片按码点（运行时内部先换算字节偏移）
            VReg v = call_runtime(RtFn::StrSlice, ty, {obj, start, stop, step});
            push_temp(v);
            return v;
        }
        if (ot && ot->kind == TyKind::Bytes) {
            // bytes 切片按字节，语义与改动前一致
            VReg v = call_runtime(RtFn::BytesSlice, ty, {obj, start, stop, step});
            push_temp(v);
            return v;
        }
        if (ot && (ot->kind == TyKind::List || ot->kind == TyKind::Tuple)) {
            VReg v = call_runtime(RtFn::ListSlice, ty, {obj, start, stop, step});
            push_temp(v);
            return v;
        }
        err(s.line, s.col, pa_format("'{}' is not sliceable", type_name(ot)));
        return const_none();
    }

    VReg idx = expr(*s.slice);
    // .cpya 定长数组的地址视图：中间层下标得到「下一层地址」，最后一层的
    // struct 元素也是地址（交给 StructPtr 字段访问）；1 维标量数组落到下面
    // 的 ptr[T] 路径直接读元素。
    if (ot && ot->kind == TyKind::Optional && !ot->cdims.empty() && ot->sub.size() == 1 &&
        ot->sub[0]->kind == TyKind::Int) {
        const bool yields_address = ot->cdims.size() > 1 || ot->st != nullptr;
        if (yields_address) {
            VReg base = guard_not_none(obj, "pointer to dereference");
            idx = coerce(idx, tc_.type_of(s.slice.get()), t_int());
            // 步长 = 元素字节数 × 剩余维数之积（行优先）。
            int64_t elem = ot->st ? ot->st->size
                                  : (ot->celem != CKind::None
                                         ? ckind_width(ot->celem)
                                         : 8);
            int64_t stride = elem;
            for (size_t k = 1; k < ot->cdims.size(); ++k) stride *= ot->cdims[k];
            Inst mul;
            mul.op = IrOp::Bin;
            mul.bop = BinKind::Mul;
            mul.a = idx;
            mul.b = const_int(stride);
            VReg off = def(t_int(), std::move(mul));
            Inst add;
            add.op = IrOp::Bin;
            add.bop = BinKind::Add;
            add.a = base;
            add.b = off;
            VReg addr = def(t_int(), std::move(add));
            return retype(addr, ty);
        }
    }
    // ptr[T] 解引用：Optional[int] 上带元素种类时读 *(p + i)。
    if (is_cptr(ot)) {
        VReg base = guard_not_none(obj, "pointer to dereference");
        idx = coerce(idx, tc_.type_of(s.slice.get()), t_int());
        Inst in;
        in.op = IrOp::PtrLoad;
        in.a = base;
        in.b = idx;
        in.imm = ckind_width(ot->celem);
        in.fwidth = static_cast<uint8_t>(in.imm);
        in.funsigned = ot->celem == CKind::UInt32 || ot->celem == CKind::UInt8 ||
                       ot->celem == CKind::UInt16 || ot->celem == CKind::UInt64;
        return def(cptr_elem_type(ot->celem), std::move(in));
    }
    if (ot && ot->kind == TyKind::Dict) {
        TypePtr kt = ot->sub.empty() ? t_unknown() : ot->sub[0];
        idx = coerce(idx, tc_.type_of(s.slice.get()), kt);
        VReg dv = call_runtime(RtFn::DictGet, ty, {obj, idx});
        if (nanbox_int_tag_ && ty && (is_int_kind(ty->kind) || ty->kind == TyKind::Bool))
            dv = call_runtime(RtFn::AnyUntagValue, ty, {dv});
        return dv;
    }
    if (ot && ot->kind == TyKind::Set) {
        err(s.line, s.col, "set is not subscriptable");
        return const_none();
    }
    if (ot && ot->kind == TyKind::Bytes) {
        // bytes 下标返回 0..255 的整数，不是单字节切片
        idx = coerce(idx, tc_.type_of(s.slice.get()), t_int());
        return call_runtime(RtFn::BytesAt, t_int(), {obj, idx});
    }
    if (ot && ot->kind == TyKind::Deque) {
        // 返回 deque 内部的借用引用，和 list 的 IndexLoad 语义一致
        idx = coerce(idx, tc_.type_of(s.slice.get()), t_int());
        TypePtr et = tc_.type_of(&s);
        if (!et || et->kind == TyKind::Unknown) et = t_int();
        return call_runtime(RtFn::DequeGet, et, {obj, idx});
    }
    if (ot && ot->kind == TyKind::Range) {
        // range 下标按边界算，不物化
        idx = coerce(idx, tc_.type_of(s.slice.get()), t_int());
        return call_runtime(RtFn::RangeGet, t_int(), {obj, idx});
    }
    // 用户类：静态类型是类且 MRO 里有 __getitem__ 时按 dunder 分发。
    // 以前直接落到 IndexLoad，把对象当 PyAdamasList 解引用 -> 段错误。
    if (ot && ot->kind == TyKind::Class) {
        std::vector<TypePtr> gtys{tc_.type_of(s.slice.get())};
        VReg g = dunder_call(obj, ot, "__getitem__", {idx}, nullptr, &gtys);
        if (g != kNoReg) return g;
        err(s.line, s.col,
            pa_format("'{}' object is not subscriptable", type_name(ot)));
        return const_none();
    }
    // 外层是 for k in range(len(a)) 且提示仍然有效：记下这条 IndexLoad，
    // 等循环体降级完、确认没有副作用后再改成免检查。
    FuncCtx::BoundsHint* bounds_hit = nullptr;
    if (!st_->bounds_hints.empty() && ot &&
        (ot->kind == TyKind::List || ot->kind == TyKind::Tuple) &&
        s.value->kind == ExprKind::Name && s.slice->kind == ExprKind::Name) {
        const std::string& seq_name = static_cast<Name&>(*s.value).id;
        const std::string& idx_name = static_cast<Name&>(*s.slice).id;
        auto bit = st_->slots.find(seq_name);
        auto sit = st_->slots.find(idx_name);
        if (bit != st_->slots.end() && sit != st_->slots.end() && !is_cell(seq_name) &&
            !is_cell(idx_name)) {
            for (auto* h : st_->bounds_hints)
                if (h->valid && h->seq_slot == bit->second && h->idx_slot == sit->second) {
                    bounds_hit = h;
                    break;
                }
        }
    }
    // **unknown 上的下标：不许静默按机器语义解码。**
    //
    // 静态推不出容器种类时（典型：原生函数/容器元素返回 unknown），以前的
    // 代码直接发 IndexLoad，把 8 字节值当 PyAdamasList 指针解引用 —— 运行期
    // 可能是段错误，也可能是「看起来正常」的垃圾值（docs/stdlib-round2.md §7.3）。
    // 现在走运行期分派 pa_any_index：探针确认是堆对象时按头上 kind 取元素
    // （list/tuple/dict/str），非容器抛 TypeError；探针看不见的标量元组沿用
    // 机器语义（详见 runtime/rt_class.c 的说明）。返回值是**拥有引用**，所以
    // 进临时栈。
    //
    // 为什么不做成编译期报错：全仓实测 195 处（tests 143 / bench 22 / stdlib 30，
    // 36 个文件，含 contextlib/itertools/pprint/string/tarfile 五个模块）都是
    // 「运行期确实是容器、静态就是 unknown」的正当用法，禁掉等于让核心标准库
    // 编不过。取证与取舍见 docs/frontend-fixes.md。
    if (!ot || ot->kind == TyKind::Unknown) {
        static const bool diag_unknown_index =
            std::getenv("PYADAMAS_DIAG_UNKNOWN_INDEX") != nullptr;
        if (diag_unknown_index)
            std::fprintf(stderr, "DIAG unknown-index-load %s:%d\n", file_.c_str(), s.line);
        // 下标原样传：dict 的键可能是字符串（"k"），强转 int 会把它算错。
        // 只有静态已知是整数时才做一次 int 归一（定宽/无符号）。
        TypePtr it = tc_.type_of(s.slice.get());
        if (it && is_int_like(it)) idx = coerce(idx, it, t_int());
        VReg v = call_runtime(RtFn::AnyIndex, t_unknown(), {obj, idx});
        push_temp_unknown(v);  // 结果可能是 int（list[int] 的元素），必须走保守 dec
        return v;
    }
    Inst in;
    // **固定元数的 tuple + 常量下标：静态可证在界内，免边界检查。**
    //
    // 元组的元数是静态类型的一部分（tuple[int, int] 的 sub.size() == 2），
    // 而 tuple 不可变，所以运行期长度必然等于 arity；常量下标又静态已知，
    // 于是 t[0] 的边界检查完全是多余的。
    //
    // 实测 bench/realistic/queue_sim.py：内层 while 每轮两次 tuple 下标
    // （item[0] / item[1]），每次省掉「取 len + cmp + jcc」三条指令。
    // 负下标不能走这条路径（Python 语义要回绕）。
    bool static_idx_ok = false;
    if (ot && ot->kind == TyKind::Tuple && !ot->variadic && !ot->sub.empty() &&
        s.slice->kind == ExprKind::Constant) {
        const auto& c = static_cast<const Constant&>(*s.slice);
        if (c.ck == Constant::CK::Int && c.i >= 0 &&
            c.i < static_cast<int64_t>(ot->sub.size()))
            static_idx_ok = true;
    }
    // 0.923（nanbox）：下标是 unknown 时先归一成 int（tagged int 必须解码，
    // 否则运行期把 0xFFF9... 当场负数/越界）。legacy 模式下 coerce 对
    // unknown→int 是直通，不发指令、IR 不变。
    TypePtr ity = tc_.type_of(s.slice.get());
    if (ity && ity->kind == TyKind::Unknown) idx = coerce(idx, ity, t_int());
    in.op = static_idx_ok ? IrOp::IndexLoadUnchecked : IrOp::IndexLoad;
    in.a = obj;
    in.b = idx;
    // 只有「字符串下标」产生新串；list[str]/tuple[str] 返回的是容器内部的
    // 借用引用，不能入临时栈，否则会比容器多减一次引用。
    VReg r;
    if (ty && ty->kind == TyKind::Str && ot && ot->kind == TyKind::Str)
        r = def_heap(ty, std::move(in));
    else
        r = def(ty, std::move(in));
    // 0.939（int-tag）：静态元素类型是 int/bool 时，容器里可能存着 tagged 字
    // （容器曾是 list[unknown] 被无类型参数重解释），读出来先归一成裸 int。
    if (nanbox_int_tag_ && ty && (is_int_kind(ty->kind) || ty->kind == TyKind::Bool))
        r = call_runtime(RtFn::AnyUntagValue, ty, {r});
    if (bounds_hit) bounds_hit->patches.push_back({st_->blk, r});
    return r;
}

// 按静态类型从序列里取第 idx 个元素（元数静态已知时免边界检查）。
// 返回的是容器内部的**借用**引用，调用方负责 retain（如果要存起来）。
VReg Lowerer::seq_elem_at(VReg seq, TypePtr seq_ty, int64_t idx) {
    TypePtr et = (seq_ty && idx >= 0 && static_cast<size_t>(idx) < seq_ty->sub.size())
                     ? seq_ty->sub[static_cast<size_t>(idx)]
                     : t_unknown();
    Inst in;
    in.op = IrOp::IndexLoadUnchecked;
    in.a = seq;
    in.b = const_int(idx);
    VReg r = def(et, std::move(in));
    if (nanbox_int_tag_ && et && (is_int_kind(et->kind) || et->kind == TyKind::Bool))
        r = call_runtime(RtFn::AnyUntagValue, et, {r});
    return r;
}

// 用已经降级好的 vreg 构造 tuple/list（lower_list_like 的 vreg 版本）。
// 元素所有权类别与字面量构造完全一致：kind != 0 时先 retain，构造成功后
// 再 take 走临时栈那份。
VReg Lowerer::build_seq_vregs(std::vector<VReg> vals, std::vector<TypePtr> tys,
                              TypePtr ty, bool is_tuple) {
    int kind = list_kind(ty);
    if (kind == 3 && !vals.empty()) kind = 2;
    std::vector<VReg> args;
    std::vector<VReg> fresh_args;
    args.reserve(vals.size());
    for (size_t i = 0; i < vals.size(); ++i) {
        TypePtr want;
        if (ty && !is_tuple && !ty->sub.empty())
            want = ty->sub[0];
        else if (ty && is_tuple && !ty->variadic && !ty->sub.empty() && i < ty->sub.size())
            want = ty->sub[i];
        else if (ty && is_tuple && ty->variadic && !ty->sub.empty())
            want = ty->sub[0];
        VReg v = coerce(vals[i], i < tys.size() ? tys[i] : nullptr, want);
        if (kind != 0 && st_->fresh_vregs.count(v)) {
            st_->fresh_vregs.erase(v);
            fresh_args.push_back(v);
        } else {
            retain_elem(v, kind);
        }
        args.push_back(v);
    }
    Inst in;
    in.op = is_tuple ? IrOp::MakeTuple : IrOp::MakeList;
    in.imm = kind;
    in.args = std::move(args);
    VReg out = def_heap(ty, std::move(in));
    for (VReg v : fresh_args) rc_temp_take(v);
    return out;
}

VReg Lowerer::lower_list_like(std::vector<ExprPtr>& elts, TypePtr ty, bool is_tuple) {
    // 0.565：`[*a, x, *b]` —— 逐段扩展。元素先各自包成单元素列表（复用正常字面量路径，
    // 元素类型转换与引用计数都不变），再 extend 到结果里；星号段直接展开。
    if (!is_tuple) {
        bool has_star = false;
        for (auto& e : elts)
            if (e->kind == ExprKind::Starred) has_star = true;
        if (has_star) {
            // 元素所有权类别与普通字面量同口径：0 非堆 / 1 堆 / 2 unknown（3 未定按 2）。
            int ek = list_kind(ty);
            if (ek == 3) ek = 2;
            VReg acc = call_runtime(RtFn::ListNew, ty,
                                    {const_int(static_cast<int64_t>(elts.size())),
                                     const_int(ek)});
            for (auto& e : elts) {
                VReg seg;
                if (e->kind == ExprKind::Starred) {
                    auto& st = static_cast<Starred&>(*e);
                    seg = expr(*st.value);
                    TypePtr st_type = tc_.type_of(st.value.get());
                    if (st_type && st_type->kind != TyKind::List &&
                        st_type->kind != TyKind::Tuple && st_type->kind != TyKind::Unknown) {
                        err(e->line, e->col,
                            pa_format("'*' unpacking expects a list, got '{}'",
                                        type_name(st_type)));
                        return const_none();
                    }
                } else {
                    VReg v = expr(*e);
                    TypePtr want;
                    if (ty && !ty->sub.empty()) want = ty->sub[0];
                    v = coerce(v, tc_.type_of(e.get()), want);
                    // 保守：按 unknown 元素类别 append（会走 pa_unknown_is_heap 判定）
                    retain_elem(v, ek);
                    call_void(RtFn::ListAppend, {acc, v, const_int(ek)});
                    continue;
                }
                call_void(RtFn::ListExtend, {acc, seg});
            }
            return acc;
        }
    }
    std::vector<VReg> args;
    args.reserve(elts.size());
    // 元素所有权类别：0 非堆 / 1 堆 / 2 unknown 或混合。
    // kind 1/2 的元素在写入前 retain；kind 1 的容器销毁时由运行时 release。
    // 空字面量可以停在「未定」，第一次写入时再定型；有元素时容器一开始
    // 就带引用，沿用保守的 2。
    int kind = list_kind(ty);
    if (kind == 3 && !elts.empty()) kind = 2;
    std::vector<VReg> fresh_args;
    for (size_t i = 0; i < elts.size(); ++i) {
        auto& e = elts[i];
        if (e->kind == ExprKind::Starred) {
            err(e->line, e->col, "starred element is not supported by the code generator yet", "E3001");
            continue;
        }
        VReg v = expr(*e);
        // 字面量的元素类型是按全部元素推出来的（`[1, 2.5]` 是 list[float]），
        // 前面的整数元素得在构造时就转成 double。
        TypePtr want;
        if (ty && !is_tuple && !ty->sub.empty()) want = ty->sub[0];
        else if (ty && is_tuple && !ty->sub.empty() && !ty->variadic && i < ty->sub.size())
            want = ty->sub[i];
        else if (ty && is_tuple && ty->variadic && !ty->sub.empty())
            want = ty->sub[0];
        v = coerce(v, tc_.type_of(e.get()), want);
        // 新值直接交给容器：先不 retain，构造成功后 take 走临时栈的引用。
        // 中途有元素求值抛异常时，临时栈仍持有它，cleanup 会正常释放。
        if (kind != 0 && st_->fresh_vregs.count(v)) {
            st_->fresh_vregs.erase(v);
            fresh_args.push_back(v);
        } else {
            retain_elem(v, kind);
        }
        args.push_back(v);
    }
    Inst in;
    in.op = is_tuple ? IrOp::MakeTuple : IrOp::MakeList;
    in.imm = kind;
    in.args = std::move(args);
    VReg out = def_heap(ty, std::move(in));
    // 容器已经直接持有这些引用，cleanup 不再 dec。
    for (VReg v : fresh_args) rc_temp_take(v);
    return out;
}

VReg Lowerer::lower_dict(DictExpr& d, TypePtr ty) {
    TypePtr kt = t_unknown(), vt = t_unknown();
    if (ty && ty->kind == TyKind::Dict) {
        if (!ty->sub.empty()) kt = ty->sub[0];
        if (ty->sub.size() > 1) vt = ty->sub[1];
    }
    TypePtr dtype = (ty && ty->kind == TyKind::Dict) ? ty : mk_dict(kt, vt);
    // 0.952：`{**a, **b}` 的类型从**解包源**借用 —— 否则是 dict[unknown, unknown]，
    // `.items()` / `.keys()` 会推成 unknown，下游 `sorted(...)` 走运行期动态路径，
    // 把 list 当 dict 读 → 段错误（ASan 定位在 pa_dict_keys）。
    if (!(ty && ty->kind == TyKind::Dict)) {
        for (size_t ui = 0; ui < d.keys.size(); ++ui) {
            if (d.keys[ui]) continue;
            TypePtr ot2 = tc_.type_of(d.values[ui].get());
            if (ot2 && ot2->kind == TyKind::Dict && ot2->sub.size() >= 2) {
                dtype = ot2;
                kt = ot2->sub[0];
                vt = ot2->sub[1];
                break;
            }
        }
    }
    // big 键走 hash_key_kind 的 9（raw-or-big）：按值哈希 + pa_big_eq。
    int kk = hash_key_kind(kt);
    int ko = own_kind(kt);
    int vo = own_kind(vt);

    auto [hslot, eslot] = dunder_key_slots(kt);
    VReg dict = call_runtime(RtFn::DictNew, dtype,
                             {const_int(kk), const_int(ko), const_int(vo),
                              const_int(hslot), const_int(eslot)});
    push_temp(dict);
    for (size_t i = 0; i < d.values.size(); ++i) {
        if (!d.keys[i]) {
            VReg other = expr(*d.values[i]);
            TypePtr ot = tc_.type_of(d.values[i].get());
            if (!ot || (ot->kind != TyKind::Dict && ot->kind != TyKind::Unknown)) {
                if (ot) {
                    err(d.values[i]->line, d.values[i]->col,
                        pa_format("'**' in a dict display requires a dict, got '{}'",
                                    type_name(ot)));
                }
                continue;
            }
            call_void(RtFn::DictUpdate, {dict, other});
            continue;
        }
        VReg k = expr(*d.keys[i]);
        k = coerce(k, tc_.type_of(d.keys[i].get()), kt);
        if (!move_fresh(k, kt)) retain_elem(k, ko);
        VReg v = expr(*d.values[i]);
        v = coerce(v, tc_.type_of(d.values[i].get()), vt);
        if (!move_fresh(v, vt)) retain_elem(v, vo);
        call_void(RtFn::DictSet, {dict, k, v});
    }
    return dict;
}

VReg Lowerer::lower_set(SetExpr& s, TypePtr ty) {
    TypePtr et = t_unknown();
    if (ty && ty->kind == TyKind::Set && !ty->sub.empty()) et = ty->sub[0];
    TypePtr stype = (ty && ty->kind == TyKind::Set) ? ty : mk_set(et);
    // big 键走 hash_key_kind 的 9（raw-or-big）。
    int ek = hash_key_kind(et);
    int eo = own_kind(et);

    auto [hslot, eslot] = dunder_key_slots(et);
    VReg set = call_runtime(RtFn::DictNew, stype,
                            {const_int(ek), const_int(eo), const_int(0),
                             const_int(hslot), const_int(eslot)});
    push_temp(set);
    for (auto& e : s.elts) {
        VReg v = expr(*e);
        v = coerce(v, tc_.type_of(e.get()), et);
        if (!move_fresh(v, et)) retain_elem(v, eo);
        call_void(RtFn::DictSet, {set, v, const_int(0)});
    }
    return set;
}


VReg Lowerer::lower_ifexp(IfExp& e) {
    TypePtr ty = tc_.type_of(&e);
    int tmp = new_borrow_slot(ty);
    VReg c = expr(*e.test);
    c = truth_bool(c, tc_.type_of(e.test.get()));
    int then_b = new_block("ifexp.then");
    int else_b = new_block("ifexp.else");
    int end = new_block("ifexp.end");

    Inst br;
    br.op = IrOp::Branch;
    br.a = c;
    br.target = then_b;
    br.target2 = else_b;
    emit(std::move(br));

    switch_to(then_b);
    {
        // 分支值要按整个 if 表达式的类型落槽：`2.5 if c else 3` 的 else
        // 分支是 int，直接塞进 float 借槽会生成 `movq $3, %xmm8`（汇编器
        // 直接报 operand type mismatch）。
        VReg bv = expr(*e.body);
        bv = coerce(bv, tc_.type_of(e.body.get()), ty);
        store_borrow_slot(tmp, bv);
    }
    Inst j1;
    j1.op = IrOp::Jump;
    j1.target = end;
    emit(std::move(j1));

    switch_to(else_b);
    {
        VReg ov = expr(*e.orelse);
        ov = coerce(ov, tc_.type_of(e.orelse.get()), ty);
        store_borrow_slot(tmp, ov);
    }
    Inst j2;
    j2.op = IrOp::Jump;
    j2.target = end;
    emit(std::move(j2));

    switch_to(end);
    return load_slot(tmp, ty);
}

// ── 协议 dunder ────────────────────────────────────────────────
//
// 静态类型是用户类、且 MRO 里有签名可用的实现时，构造一次普通 VCall：
// vtable 槽按方法名全局分配，子类覆盖天然生效；没有实现就返回 kNoReg，
// 调用点退回默认行为（指针比较 / `<P object>` / 指针非空真值）。
VReg Lowerer::dunder_call(VReg recv, TypePtr recv_ty, const char* name,
                          std::vector<VReg> args, TypePtr want_ret,
                          const std::vector<TypePtr>* arg_tys) {
    if (!recv_ty || recv_ty->kind != TyKind::Class || !recv_ty->cls) return kNoReg;
    const MethodInfo* m = recv_ty->cls->method(name);
    if (!m || m->kind != MethodKind::Normal || !m->call_sig) return kNoReg;
    if (m->call_sig->varargs || m->call_sig->kwargs) return kNoReg;
    if (m->call_sig->pos.size() != args.size()) return kNoReg;
    // 形参是具体类时，实参必须能赋值给它（unknown 放行：由用户自己保证，
    // 方法体里的 isinstance 守卫是运行时行为）。不匹配就不走 dunder，
    // 留给调用点回退。
    if (arg_tys && arg_tys->size() == args.size()) {
        for (size_t i = 0; i < args.size(); ++i) {
            TypePtr pt = m->call_sig->pos[i].ty;
            TypePtr at = (*arg_tys)[i];
            if (!pt || pt->kind != TyKind::Class || !at) continue;
            if (at->kind == TyKind::Unknown) continue;
            if (!assignable(pt, at)) return kNoReg;
        }
    }
    TypePtr rt = m->call_sig->ret ? m->call_sig->ret : t_none();
    if (want_ret && !type_eq(rt, want_ret)) return kNoReg;
    // 实参按形参类型 coerce（P0-A）：gen_vcall 按**实参 vreg 的静态类型**分类 ABI，
    // 而这里过去直接把 args 塞进 VCall —— 形参是 union（unknown，走整型寄存器）而实参
    // 是 float（走 xmm）时，callee 读到的是 double 的位模式（q + 2.0 静默算错）。
    // bind_args 里早就有这一步，dunder 调用漏了。
    for (size_t i = 0; i < args.size(); ++i) {
        if (args[i] == kNoReg) continue;
        TypePtr want = m->call_sig->pos[i].ty;
        args[i] = coerce(args[i], vreg_ty(args[i]), want);
    }
    if (m->decorated) {
        // 装饰后的 dunder 存在类属性里：取包装函数，把 self 显式传进去。
        const ClassAttrInfo* ca = recv_ty->cls->class_attr(name);
        TypePtr wty = ca ? ca->ty : nullptr;
        FuncInfoPtr winfo =
            (wty && wty->kind == TyKind::Func) ? wty->fn : nullptr;
        if (!winfo || winfo->varargs || winfo->kwargs) return kNoReg;
        if (winfo->pos.size() != args.size() + 1) return kNoReg;
        VReg fv = class_lower_.class_attr_load_dyn(recv, recv_ty->cls, ca);
        Inst in;
        in.op = IrOp::Call;
        in.a = fv;
        in.args.reserve(args.size() + 1);
        in.args.push_back(recv);
        for (VReg a : args) in.args.push_back(a);
        return def_heap(rt, std::move(in));
    }
    if (m->slot < 0) return kNoReg;
    Inst vc;
    vc.op = IrOp::VCall;
    vc.a = recv;
    vc.imm = m->slot;
    vc.args = std::move(args);
    return def_heap(rt, std::move(vc));
}


}  // namespace pyadamas
