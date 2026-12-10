// Replay type checking when a call consumed a provisional return type.
#include "typecheck/typecheck.h"
#include "common/pa_format.h"
#include <ranges>
#include <cstdio>

namespace pyadamas {
namespace {

// Replay uses a fresh module and scope graph. Carry only structural value
// types across rounds; class/struct layouts and callable signatures belong
// to the checker that built them.
bool replayable(const TypePtr& ty, int depth = 0) {
    if (!ty || depth > 12 || ty->celem != CKind::None) return false;
    switch (ty->kind) {
        case TyKind::Unknown: return ty == t_unknown();
        case TyKind::None:
        case TyKind::Bool:
        case TyKind::Int:
        case TyKind::Float:
        case TyKind::Complex:
        case TyKind::Str:
        case TyKind::Bytes: return true;
        case TyKind::List:
        case TyKind::Set:
        case TyKind::Dict:
        case TyKind::Tuple:
        case TyKind::Optional:
            return std::ranges::all_of(ty->sub, [&](const auto& sub) {
                return replayable(sub, depth + 1);
            });
        default: return false;
    }
}

TypePtr snapshot(const TypePtr& ty) {
    if (ty->sub.empty()) return ty;
    auto copy = std::make_shared<Type>(*ty);
    for (auto& sub : copy->sub) sub = snapshot(sub);
    return copy;
}

}  // namespace

void TypeChecker::check(Module& m) {
    check_once(m);
    if (type_stats_on_) std::fprintf(stderr, "[type-stats] round-boundary" "\n");
    size_t rounds_left = func_defs_.size() + 16;
    // R31：字段定型 hints 与调用点结果 hints 共用同一条 replay 循环（都是
    // 「本轮推断结果 → 下一轮从干净作用域重放」）。两边都收集，任一变化就
    // 再跑一轮；字段 hints 的收敛/上限由 collect_field_hints 自己兜底。
    while (collect_result_hints() | collect_field_hints()) {
        if (rounds_left-- == 0) {
            err(1, 1, "call result type inference did not converge; add return annotations");
            break;
        }
        // Do not re-run statements on a partially mutated scope graph. In
        // particular, assignments, imports, classes and narrowing must all
        // see their original source order, and provisional diagnostics must
        // not leak into the final pass.
        TypeChecker next(file_);
        next.module_lookup_ = module_lookup_;
        next.lenient_imports_ = lenient_imports_;
        next.strict_native_ = strict_native_;
        next.strict_module_names_ = strict_module_names_;
        next.cinclude_dirs_ = cinclude_dirs_;
        // P4（lang_gaps）：门控必须随重查传递——否则重查轮里异常类名退回
        // unknown/Class 旧口径，与首轮缓存的 ClassObj 分叉（递归函数触发
        // result-hint 重查时，isinstance(e, ValueError) 在降级期报「第二参
        // 不是类」，350 实测）。门控关时 false→false，逐字不变。
        next.set_lang_gaps(lang_gaps_);
        next.result_hints_ = std::move(result_hints_);
        // R31：字段 hints 跨轮携带（含旧代 ClassInfo → AST ClassDef 映射与
        // 迭代轮数/禁用状态）。check_once 在类体检查前把类型重映射进新一代。
        next.field_hints_ = std::move(field_hints_);
        next.hint_old_defs_ = std::move(hint_old_defs_);
        next.field_hint_retried_ = std::move(field_hint_retried_);
        next.field_hint_rounds_ = field_hint_rounds_;
        next.field_hint_disabled_ = field_hint_disabled_;
        next.check_once(m);
        // 旧一代 ClassInfo 延迟释放（3.13）：这一轮重建了类世界，上一代的
        // ClassInfo 可能仍被 Type 的裸 cls 指针引用（跨轮缓存/接口快照）。
        // 直接 move 赋值会释放它们，随后 enc_type 读 cls->name 就是
        // heap-use-after-free（check --imports 在 sched/random/threading 上
        // 段错误）。转移到 next 的 retired 列表，随本 checker 一起析构。
        for (auto& kv : classes_) next.retired_classes_.push_back(kv.second);
        for (auto& c2 : all_classes_) next.retired_classes_.push_back(c2);
        *this = std::move(next);
    }
}

TypePtr TypeChecker::observe_call_result(Call& c, const FuncInfoPtr& fn, TypePtr result) {
    auto* sig = fn->outer ? fn->outer : fn.get();
    auto def = signature_defs_.find(sig);
    if (def == signature_defs_.end() || sig->is_async || sig->is_generator) {
        observed_results_.erase(&c);
        return result;
    }
    if (auto it = result_hints_.find(&c);
        it != result_hints_.end() && it->second.def == def->second) {
        result = snapshot(it->second.ty);
    }
    // Track the type consumed now, not a mutable container that callers may
    // subsequently widen or an annotation whose holes may be filled later.
    observed_results_.insert_or_assign(&c, CallResult{def->second,
                                      replayable(result) ? snapshot(result) : result});
    return result;
}

bool TypeChecker::collect_result_hints() {
    bool changed = false;
    decltype(result_hints_) next;
    for (auto& [call, observed] : observed_results_) {
        auto it = func_infos_.find(observed.def);
        if (it == func_infos_.end() || !it->second->ret_known || it->second->is_generator) continue;
        TypePtr result = it->second->ret ? it->second->ret : t_none();
        if (!replayable(result)) {
            // If an earlier round supplied a hint that is no longer sound,
            // remove it and recheck instead of keeping the stale value type.
            if (auto old = result_hints_.find(call);
                old != result_hints_.end() && old->second.def == observed.def) changed = true;
            continue;
        }
        if (!type_eq(observed.ty, result)) changed = true;
        next.emplace(call, CallResult{observed.def, snapshot(result)});
    }
    if (changed) result_hints_ = std::move(next);
    return changed;
}

void TypeChecker::check_inferred_default_overrides() {
    auto is_float = [](const Param& p) { return p.ty && p.ty->kind == TyKind::Float; };
    auto same_slots = [&](const auto& a, const auto& b) {
        return a.size() == b.size() && std::ranges::equal(a, b, [&](const Param& x, const Param& y) {
            return is_float(x) == is_float(y);
        });
    };
    for (const auto* def : func_defs_) {
        if (!methods_with_float_defaults_.contains(def) || def->name == "__init__") continue;
        const ClassInfo* owner = func_owners_.at(def).get();
        const auto& sig = func_infos_.at(def);
        if (const auto* method = owner->own_method(def->name);
            !method || method->kind == MethodKind::Static) continue;
        for (const auto& cls : all_classes_) {
            if (!cls || cls.get() == owner) continue;
            if (!cls->is_subclass_of(owner) && !owner->is_subclass_of(cls.get())) continue;
            const auto* method = cls->method(def->name);
            if (!method || method->kind == MethodKind::Static ||
                method->def == def || !method->sig) continue;
            bool sig_float_return = sig->ret && sig->ret->kind == TyKind::Float;
            bool override_float_return = method->sig->ret && method->sig->ret->kind == TyKind::Float;
            if (!same_slots(sig->pos, method->sig->pos) ||
                !same_slots(sig->kwonly, method->sig->kwonly) ||
                sig_float_return != override_float_return) {
                err(def->line, def->col, pa_format(
                    "default of '{}.{}' infers float slots incompatible with override '{}.{}'; "
                    "use compatible parameter annotations", owner->name, def->name,
                    cls->name, def->name));
                break;
            }
        }
    }
}

}  // namespace pyadamas
