// lower/exc.cpp —— 语句降级：try/except/finally、raise、import
#include <limits>
#include "lower/impl.h"
#include "common/pa_format.h"
#include <cstdlib>
#include "typecheck/tc_query.h"

namespace pyadamas {

void Lowerer::delete_target(Expr& target) {
    switch (target.kind) {
        case ExprKind::Name: {
            auto& n = static_cast<Name&>(target);
            // 与 release_slots 一样只释放 owned 引用。先清槽，再运行可能重入的析构。
            auto clear_slot = [&](int slot) {
                const auto& fn = *st_->fn;
                TypePtr ty = fn.slot_ty[slot];
                VReg old = load_slot(slot, ty);
                store_slot_raw(slot, const_int(0));
                if (st_->borrow_slots.count(slot)) return;
                if (!ty || ty->kind == TyKind::Unknown) {
                    if (fn.slot_owned[slot]) rc_dec_unknown(old);
                } else if (ir_is_heap(ty)) {
                    if (fn.slot_unknown[slot]) rc_dec_unknown(old);
                    else rc_dec(old);
                }
            };
            if (int cs = comp_slot(n.id); cs >= 0) {
                clear_slot(cs);
                return;
            }
            if (is_cell(n.id) || is_env(n.id)) {
                TypePtr T = captured_ty(n.id);
                write_cell(n.id, zero_value(T), T);
                return;
            }
            if (st_->globals_decl.count(n.id) || !is_local(n.id)) {
                int gi = global_idx(n.id);
                TypePtr T = mod_.globals[gi].ty;
                VReg old = load_global(gi, T);
                store_global_raw(gi, const_int(0));
                if ((T && T->kind == TyKind::Unknown) || mod_.globals[gi].maybe_unknown)
                    rc_dec_unknown(old);
                else if (ir_is_heap(T)) rc_dec(old);
                return;
            }
            clear_slot(st_->slots[n.id]);
            return;
        }
        case ExprKind::Tuple:
        case ExprKind::List: {
            auto& elts = target.kind == ExprKind::Tuple
                             ? static_cast<TupleExpr&>(target).elts
                             : static_cast<ListExpr&>(target).elts;
            for (auto& e : elts)
                if (e) delete_target(*e);
            return;
        }
        case ExprKind::Subscript: {
            auto& s = static_cast<Subscript&>(target);
            VReg obj = expr(*s.value);
            TypePtr ot = tc_.type_of(s.value.get());
            if (s.slice->kind == ExprKind::Slice) {
                if (!ot || (ot->kind != TyKind::List && ot->kind != TyKind::Unknown)) {
                    err(target.line, target.col,
                        pa_format("'{}' does not support slice deletion",
                                    type_name(ot)));
                    return;
                }
                auto& sl = static_cast<SliceExpr&>(*s.slice);
                constexpr int64_t kNone = std::numeric_limits<int64_t>::min();
                auto bound = [&](ExprPtr& e) -> VReg {
                    if (!e) return const_int(kNone);
                    VReg b = expr(*e);
                    return coerce(b, tc_.type_of(e.get()), t_int());
                };
                VReg start = bound(sl.lower);
                VReg stop = bound(sl.upper);
                VReg step = bound(sl.step);
                // 独立运行时入口：扩展步长（del a[::2]）不能用「赋空序列」实现，
                // 那会撞上「扩展切片长度必须相等」检查而抛 ValueError。
                call_void(RtFn::ListSliceDel, {obj, start, stop, step});
                return;
            }
            VReg idx = expr(*s.slice);
            if (ot && ot->kind == TyKind::Dict) {
                TypePtr kt = ot->sub.empty() ? t_unknown() : ot->sub[0];
                idx = coerce(idx, tc_.type_of(s.slice.get()), kt);
                call_void(RtFn::DictRemove, {obj, idx, const_int(0)});
                return;
            }
            if (ot && ot->kind == TyKind::List) {
                idx = coerce(idx, tc_.type_of(s.slice.get()), t_int());
                call_void(RtFn::ListDelIndex, {obj, idx});
                return;
            }
            err(target.line, target.col,
                pa_format("'{}' does not support item deletion", type_name(ot)));
            return;
        }
        case ExprKind::Attribute: {
            auto& at = static_cast<Attribute&>(target);
            TypePtr raw = tc_.type_of(at.value.get());
            TypePtr ot = strip_optional(raw);
            bool opt = ot != raw;
            if (ot && ot->kind == TyKind::Class && ot->cls) {
                if (const PropertyInfo* p = ot->cls->property(at.attr)) {
                    if (!p->owner || p->deleter < 0 ||
                        p->deleter >= static_cast<int>(p->owner->methods.size())) {
                        err(target.line, target.col,
                            pa_format("property '{}' has no deleter", at.attr));
                        return;
                    }
                    const MethodInfo& dm = p->owner->methods[p->deleter];
                    VReg obj = expr(*at.value);
                    if (opt) obj = guard_not_none(obj, pa_format("property '{}'", at.attr));
                    Inst vc;
                    vc.op = IrOp::VCall;
                    vc.a = obj;
                    vc.imm = dm.slot;
                    emit(std::move(vc));
                    return;
                }
                auto* f = ot->cls->field(at.attr);
                if (!f) {
                    err(target.line, target.col,
                        pa_format("'{}' object has no field '{}'", ot->cls->name, at.attr));
                    return;
                }
                VReg obj = expr(*at.value);
                if (opt) obj = guard_not_none(obj, pa_format("field '{}'", at.attr));
                int off = static_cast<int>(8 * (1 + ot->cls->field_index(at.attr)));
                store_field(f->ty, obj, off, const_none());
                return;
            }
            err(target.line, target.col, "unsupported del target", "E3001");
            return;
        }
        default:
            err(target.line, target.col, "unsupported del target", "E3001");
            return;
    }
}

void Lowerer::lower_delete(Delete& d) {
    // del 可能改变列表长度（del xs[i] / del xs[a:b]），保守地算一次
    // 副作用，让外层 for/推导式关闭下标免检查。
    ++side_effect_seq_;
    for (auto& t : d.targets)
        if (t) delete_target(*t);
}



// ── 零开销异常（Z5，默认开启；--no-zero-cost-exc 可回退）──────────────
//
// 逐个 try 独立判定形状：非可挂起函数里满足条件的 try 走表驱动路径，其余
// 留在 setjmp 路径。当前支持单层与嵌套 try、多 handler / typed catch、
// finally、try-else、return/break/continue 早退穿过保护区。
//
// 永久排除（设计降级，不是过渡状态）：
//   - 生成器 / 协程 / 异步生成器（5 处 C 级 setjmp 兜底抓不到 _Unwind）；
//   - with 在 try 体内（with 用 setjmp 保护 __exit__，与 _Unwind 混用不可靠）；
//   - 富异常实例 / 多参 raise（没有 _Unwind 版）。

}  // namespace pyadamas
