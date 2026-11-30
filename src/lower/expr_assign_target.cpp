// lower/expr_assign.cpp —— 赋值目标与表达式主分派
#include <cstdio>
#include "lower/impl.h"
#include "common/pa_format.h"
#include <limits>
#include <unordered_map>
#include <cstdlib>

namespace pyadamas {

void Lowerer::assign_to(Expr& target, VReg v, TypePtr vty) {
    // B1-min 健全性：记住「哪个名字/哪个 self 字段被写过」的版本号，绑定点与调用点
    // 之间版本变了就不走重放（否则会出现 `push = xs.append; xs = ys; push()` 这种
    // 静默错值）。
    if (auto* tn = dynamic_cast<Name*>(&target)) {
        ++st_->name_version[tn->id];
    } else if (auto* ta = dynamic_cast<Attribute*>(&target)) {
        if (auto* bn = dynamic_cast<Name*>(ta->value.get()))
            ++st_->field_version[bn->id + "." + ta->attr];
    }
    // 以 vreg 上记录的类型为准：调用方传进来的 vty 有时是目标侧的类型
    TypePtr src_ty = vreg_ty(v);
    if (!src_ty || src_ty->kind == TyKind::Unknown) src_ty = vty;
    // 值语义：`q = p` 必须复制一份 payload，不能共享同一个对象。
    if (src_ty && src_ty->kind == TyKind::Struct && src_ty->st)
        v = struct_copy(v, src_ty->st);
    switch (target.kind) {
        case ExprKind::Name: {
            auto& n = static_cast<Name&>(target);
            if (int cs = comp_slot(n.id); cs >= 0) {
                TypePtr want = st_->fn->slot_ty[cs];
                if (bad_elem(src_ty, want)) {
                    VReg conv = promote_container(v, src_ty, want);
                    if (conv == kNoReg)
                        err(target.line, target.col,
                            pa_format("'{}' cannot be stored into '{}': element type "
                                        "conversion is not supported by the code generator yet",
                                        type_name(src_ty), type_name(want)));
                    else
                        v = conv;
                }
                v = coerce(v, src_ty, want);
                store_slot(cs, v);
                break;
            }
            if (is_cell(n.id) || is_env(n.id)) {
                write_cell(n.id, v, src_ty);
                break;
            }
            if (st_->globals_decl.count(n.id) || !is_local(n.id)) {
                int gi = global_idx(n.id);
                TypePtr want = mod_.globals[gi].ty;
                if (bad_elem(src_ty, want)) {
                    VReg conv = promote_container(v, src_ty, want);
                    if (conv == kNoReg)
                        err(target.line, target.col,
                            pa_format("'{}' cannot be stored into '{}': element type "
                                        "conversion is not supported by the code generator yet",
                                        type_name(src_ty), type_name(want)));
                    else
                        v = conv;
                }
                v = coerce(v, src_ty, want);
                store_global(gi, v);
            } else {
                int slot = st_->slots[n.id];
                TypePtr want = st_->fn->slot_ty[slot];
                if (bad_elem(src_ty, want)) {
                    VReg conv = promote_container(v, src_ty, want);
                    if (conv == kNoReg)
                        err(target.line, target.col,
                            pa_format("'{}' cannot be stored into '{}': element type "
                                        "conversion is not supported by the code generator yet",
                                        type_name(src_ty), type_name(want)));
                    else
                        v = conv;
                }
                v = coerce(v, src_ty, want);
                store_slot(slot, v);
            }
            break;
        }
        case ExprKind::Tuple:
        case ExprKind::List: {
            auto& elts = (target.kind == ExprKind::Tuple ? static_cast<TupleExpr&>(target).elts
                                                         : static_cast<ListExpr&>(target).elts);
            for (size_t i = 0; i < elts.size(); ++i) {
                if (!elts[i]) continue;
                if (elts[i]->kind == ExprKind::Starred) {
                    err(elts[i]->line, elts[i]->col,
                        "starred unpacking is not supported by the code generator yet");
                    continue;
                }
                // 元素类型优先取**源序列**里的静态类型。模块级
                // for k, v in d.items() 的目标变量可能因全局预绑定/join 在
                // 符号表里停在 unknown，而源类型是 tuple[str, float]。
                // 0.324 的 unknown->float 解盒把这个不一致暴露成数值错误
                // （v 被当成裸 int 位模式解盒）；按源类型取元素既更精确，
                // 也让后面的 store 直接走静态 float 路径。
                TypePtr et = tc_.type_of(elts[i].get());
                if (src_ty && src_ty->kind == TyKind::Tuple) {
                    if (src_ty->variadic) {
                        if (!src_ty->sub.empty()) et = src_ty->sub[0];
                    } else if (i < src_ty->sub.size()) {
                        et = src_ty->sub[i];
                    }
                } else if (src_ty && src_ty->kind == TyKind::List && !src_ty->sub.empty()) {
                    et = src_ty->sub[0];
                }
                Inst in;
                in.op = IrOp::IndexLoad;
                in.a = v;
                in.b = const_int(static_cast<int64_t>(i));
                // 从字符串解包出的每个元素都是新串，必须入临时栈。
                VReg ev = (src_ty && src_ty->kind == TyKind::Str)
                              ? def_heap(et, std::move(in))
                              : def(et, std::move(in));
                assign_to(*elts[i], ev, et);
            }
            break;
        }
        case ExprKind::Subscript: {
            auto& s = static_cast<Subscript&>(target);
            // os.environ["K"] = "v"：environ 是只读快照（每次访问重建），
            // 写 dict 不会 setenv —— CPython 语义做不到就显式报错，不静默失效。
            if (auto* at = dynamic_cast<Attribute*>(s.value.get())) {
                if (auto* mn = dynamic_cast<Name*>(at->value.get());
                    mn && at->attr == "environ") {
                    if (auto mod = resolve_module_alias(mn->id);
                        mod && mod->builtin && mod->name == "os") {
                        err(target.line, target.col,
                            "os.environ is a read-only snapshot; setting environment "
                            "variables is not supported by the code generator yet");
                        break;
                    }
                }
            }
            if (s.slice->kind == ExprKind::Slice) {
                ++side_effect_seq_;  // 切片赋值可能改变列表长度
                auto& sl = static_cast<SliceExpr&>(*s.slice);
                TypePtr ot = tc_.type_of(s.value.get());
                if (!ot || (ot->kind != TyKind::List && ot->kind != TyKind::Tuple &&
                            ot->kind != TyKind::Unknown)) {
                    err(target.line, target.col,
                        pa_format("'{}' object does not support item assignment",
                                    type_name(ot)));
                    break;
                }
                if (src_ty && src_ty->kind != TyKind::List && src_ty->kind != TyKind::Tuple &&
                    src_ty->kind != TyKind::Str && src_ty->kind != TyKind::Unknown) {
                    err(target.line, target.col,
                        pa_format("cannot assign '{}' to a slice", type_name(src_ty)));
                    break;
                }
                VReg obj = expr(*s.value);
                constexpr int64_t kNone = std::numeric_limits<int64_t>::min();
                auto bound = [&](ExprPtr& e) -> VReg {
                    if (!e) return const_int(kNone);
                    VReg b = expr(*e);
                    return coerce(b, tc_.type_of(e.get()), t_int());
                };
                VReg start = bound(sl.lower);
                VReg stop = bound(sl.upper);
                VReg step = bound(sl.step);
                VReg src = v;
                if (src_ty && src_ty->kind == TyKind::Str) {
                    src = call_runtime(RtFn::StrToList, mk_list(t_str()), {v});
                    push_temp(src);
                }
                call_void(RtFn::ListSliceAssign, {obj, start, stop, step, src});
                break;
            }
            VReg obj = expr(*s.value);
            VReg idx = expr(*s.slice);
            TypePtr ot = tc_.type_of(s.value.get());
            if (is_cptr(ot)) {
                VReg base = guard_not_none(obj, "pointer to dereference");
                idx = coerce(idx, tc_.type_of(s.slice.get()), t_int());
                TypePtr et = cptr_elem_type(ot->celem);
                VReg val = coerce(v, src_ty, et);
                Inst in;
                in.op = IrOp::PtrStore;
                in.a = base;
                in.b = idx;
                in.c = val;
                in.imm = ckind_width(ot->celem);
                in.fwidth = static_cast<uint8_t>(in.imm);
                in.ty = et;
                emit(std::move(in));
                break;
            }
            if (ot && ot->kind == TyKind::Dict) {
                TypePtr kt = ot->sub.empty() ? t_unknown() : ot->sub[0];
                TypePtr vt = ot->sub.size() > 1 ? ot->sub[1] : t_unknown();
                idx = coerce(idx, tc_.type_of(s.slice.get()), kt);
                v = coerce(v, src_ty, vt);
                if (!move_fresh(idx, kt)) retain_elem(idx, own_kind(kt));
                if (!move_fresh(v, vt)) retain_elem(v, own_kind(vt));
                call_void(RtFn::DictSet, {obj, idx, v});
                break;
            }
            if (ot && ot->kind == TyKind::Set) {
                err(target.line, target.col, "'set' object does not support item assignment");
                break;
            }
            // 0.536：连续内存缓冲区按下标写（越界在运行期 panic，与 list 同口径）。
            if (ot && ot->kind == TyKind::Buffer) {
                TypePtr et = ot->sub.empty() ? t_float() : ot->sub[0];
                if (et && et->kind == TyKind::Float) {
                    v = coerce(v, src_ty, t_float());
                    call_void(RtFn::BufferSetF64, {obj, idx, v});
                } else {
                    v = coerce(v, src_ty, t_int());
                    call_void(RtFn::BufferSetI64, {obj, idx, v});
                }
                break;
            }
            // time.struct_time 只读（0.518）：类型检查层已在两处拦截，这里是
            // 降级层的兜底（同一句消息），保证不会走到 IndexStore 把对象当 list 改写。
            if (ot && ot->kind == TyKind::StructTime) {
                err(target.line, target.col,
                    "'time.struct_time' object is immutable (assign to a variable first)");
                break;
            }
            // 用户类：MRO 里有 __setitem__ 时按 dunder 分发，否则报错。
            // 以前直接落到 IndexStore，把对象当 PyAdamasList 解引用 -> 段错误。
            if (ot && ot->kind == TyKind::Class) {
                std::vector<TypePtr> gtys{tc_.type_of(s.slice.get()), src_ty};
                VReg g = dunder_call(obj, ot, "__setitem__", {idx, v}, nullptr, &gtys);
                if (g == kNoReg)
                    err(target.line, target.col,
                        pa_format("'{}' object does not support item assignment",
                                    type_name(ot)));
                break;
            }
            // 下标**写**在 unknown 接收者上仍按机器语义（IndexStore）：本轮
            // 只堵了读（见 lower_subscript）。取证：全仓 2 处、stdlib 0 处，
            // 写在 docs/frontend-fixes.md 记为剩余缺口。
            {
                static const bool diag_unknown_index =
                    std::getenv("PYADAMAS_DIAG_UNKNOWN_INDEX") != nullptr;
                if (diag_unknown_index && (!ot || ot->kind == TyKind::Unknown))
                    std::fprintf(stderr, "DIAG unknown-index-store %s:%d\n", file_.c_str(),
                                 target.line);
            }
            // 列表有元素类型，存进去的值要跟着转
            if (ot && ot->kind == TyKind::List && !ot->sub.empty())
                v = coerce(v, src_ty, ot->sub[0]);
            // 接收者静态类型 unknown：元素域就是 unknown —— float 必须装箱
            // （CPYFLOAT），和实参/返回/异构容器的既有约定一致。否则裸 double
            // 位模式进 unknown 容器后，动态读回会被当成 int（A1 同族静默错值）。
            if ((!ot || ot->kind == TyKind::Unknown) && src_ty &&
                src_ty->kind == TyKind::Float)
                v = coerce(v, src_ty, t_unknown());
            // 运行时 list_set 只负责 dec 旧值；新值的 retain（以及空列表的
            // 元素种类定型）在这里做。
            bool moved = ot && ot->kind == TyKind::List && !ot->sub.empty() &&
                         move_fresh(v, ot->sub[0]);
            store_list_elem(obj, strip_optional(ot), v, moved);
            Inst in;
            in.op = IrOp::IndexStore;
            in.a = obj;
            in.b = idx;
            in.c = v;
            emit(std::move(in));
            break;
        }
        case ExprKind::Attribute: {
            auto& at = static_cast<Attribute&>(target);
            if (auto* n = dynamic_cast<Name*>(at.value.get())) {
                if (const CImportDecl* cd = tc_.cmodule(n->id)) {
                    bool handled = false;
                    for (auto& cv : cd->vars) {
                        if (cv.py_name != at.attr) continue;
                        handled = true;
                        if (cv.kind == CKind::Str || cv.kind == CKind::OptStr) {
                            err(target.line, target.col,
                                pa_format("cannot assign to C string variable '{}.{}'",
                                            n->id, at.attr));
                            break;
                        }
                        v = coerce(v, src_ty, cvar_type(cv));
                        Inst si;
                        si.op = IrOp::StoreExtern;
                        si.idx = Operand::ext(extern_var_idx(cv));
                        si.a = v;
                        emit(std::move(si));
                        break;
                    }
                    if (handled) break;
                    err(target.line, target.col,
                        pa_format("cannot assign to cimport attribute '{}.{}'", n->id, at.attr));
                    break;
                }
            }
            if (auto* n = dynamic_cast<Name*>(at.value.get())) {
                if (auto mod = resolve_module_alias(n->id); mod && mod->builtin) {
                    err(target.line, target.col,
                        pa_format("cannot assign to builtin module attribute '{}.{}'", n->id,
                                    at.attr));
                    break;
                }
            }
            if (auto gi = module_member(at)) {
                TypePtr mt = mod_.globals[*gi].ty;
                v = coerce(v, src_ty, mt);
                store_global(*gi, v);
                break;
            }
            TypePtr raw = tc_.type_of(at.value.get());
            TypePtr ot = strip_optional(raw);
            bool opt = ot != raw;
            if (ot && (ot->kind == TyKind::Struct || ot->kind == TyKind::StructPtr)) {
                const StructInfo* s = ot->st;
                const StructFieldInfo* f = s ? s->field(at.attr) : nullptr;
                if (!f) {
                    err(target.line, target.col,
                        pa_format("struct '{}' has no field '{}'",
                                    s ? s->name : std::string("?"), at.attr));
                    break;
                }
                VReg obj = expr(*at.value);
                if (opt) obj = guard_not_none(obj, pa_format("field '{}'", at.attr));
                v = coerce(v, src_ty, f->ty);
                if (f->is_array()) {
                    err(at.line, at.col,
                        pa_format("cannot assign to array field '{}' as a whole; assign its "
                                    "elements instead", at.attr));
                    break;
                }
                field_store(obj, static_cast<int>(f->offset), v,
                            static_cast<uint8_t>(f->size), f->c_unsigned);
                break;
            }
            if (ot && ot->kind == TyKind::ClassObj && !ot->sub.empty()) ot = ot->sub[0];
            if (ot && ot->kind == TyKind::Class && ot->cls) {
                // `C.x = v`：写类属性的共享存储
                if (is_class_receiver(at)) {
                    const ClassInfo* rcls = class_receiver_cls(at, ot);
                    const ClassAttrInfo* ca = rcls ? rcls->class_attr(at.attr) : nullptr;
                    if (!ca) {
                        err(target.line, target.col,
                            pa_format("class '{}' has no attribute '{}'",
                                        rcls ? rcls->name : ot->cls->name, at.attr));
                        break;
                    }
                    class_attr_store(rcls, ca, v, src_ty);
                    break;
                }
                if (const PropertyInfo* p = ot->cls->property(at.attr)) {
                    ++side_effect_seq_;  // setter 可能改动容器
                    if (!p->owner || p->setter < 0 ||
                        p->setter >= static_cast<int>(p->owner->methods.size())) {
                        err(target.line, target.col,
                            pa_format("property '{}' has no setter", at.attr));
                        break;
                    }
                    const MethodInfo& sm = p->owner->methods[p->setter];
                    VReg obj = expr(*at.value);
                    if (opt) obj = guard_not_none(obj, pa_format("property '{}'", at.attr));
                    TypePtr vt = sm.call_sig && !sm.call_sig->pos.empty()
                                     ? sm.call_sig->pos[0].ty
                                     : t_unknown();
                    v = coerce(v, src_ty, vt);
                    Inst vc;
                    vc.op = IrOp::VCall;
                    vc.a = obj;
                    vc.imm = sm.slot;
                    vc.args = {v};
                    emit(std::move(vc));
                    break;
                }
                auto* f = ot->cls->field(at.attr);
                if (!f) {
                    // 静态没有这个字段：写进运行期动态属性表。
                    ot->cls->needs_dict = true;
                    VReg obj2 = expr(*at.value);
                    if (opt) obj2 = guard_not_none(obj2, pa_format("attribute '{}'", at.attr));
                    v = coerce(v, src_ty, t_unknown());
                    call_void(RtFn::AttrSet, {obj2, const_str(at.attr), v});
                    break;
                }
                VReg obj = expr(*at.value);
                if (opt) obj = guard_not_none(obj, pa_format("field '{}'", at.attr));
                v = coerce(v, src_ty, f->ty);
                int off = static_cast<int>(8 * (1 + ot->cls->field_index(at.attr)));
                store_field(f->ty, obj, off, v);
                break;
            }
            // 0.879（M3）：unknown/联合接收者的字段写走动态车道（运行期按名字沿 MRO
            // 链查字段表；inc 新值/dec 旧值/写屏障由运行期负责）。
            if (!ot || ot->kind == TyKind::Unknown || is_union_ty(ot)) {
                VReg obj = expr(*at.value);
                if (opt) obj = guard_not_none(obj, pa_format("attribute '{}'", at.attr));
                VReg bv = coerce(v, src_ty, t_unknown());
                call_void(RtFn::DynSetAttr, {obj, const_str(at.attr), bv});
                break;
            }
            // 0.556（J1）：函数值没有运行期字典，属性写不能编译成动态属性写。
            // 给出可执行的替代方案，而不是笼统的 unsupported assignment target。
            if (at.value->kind == ExprKind::Name || at.value->kind == ExprKind::Attribute) {
                TypePtr bt = tc_.type_of(at.value.get());
                if (bt && bt->kind == TyKind::Func) {
                    err(target.line, target.col,
                        "function values have no runtime attribute dict; "
                        "use a closure cell (nonlocal counter) or a module-level dict instead");
                    break;
                }
            }
            err(target.line, target.col, "unsupported assignment target");
            break;
        }
        default:
            err(target.line, target.col, "unsupported assignment target");
            break;
    }
}

// ────────────────────────── 表达式 ──────────────────────────

}  // namespace pyadamas
