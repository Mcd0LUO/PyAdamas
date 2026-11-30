// typecheck/lambda_defer.cpp —— M4（0.913）：合成 lambda 的调用点重查
//
// 脱糖发生在类型检查之前，看不到导入函数/方法签名，所以 `apply(lambda x: ...)`
// 里被调函数来自别的模块时，lambda 形参只能停在 unknown。合成 lambda 先按原
// 行为检查（保证不改变既有推断语义），同时在调用点拿到期望 Func 签名后，如果
// 形参还是 unknown，就把形参类型反向写成注解 AST 并**重查一次**函数体。
#include <memory>
#include <utility>

#include "typecheck/typecheck.h"

namespace pyadamas {

namespace {

ExprPtr ann_name(const std::string& id, int line) {
    auto n = std::make_unique<Name>(id);
    n->line = line;
    n->col = 1;
    return n;
}

ExprPtr ann_subscript(ExprPtr base, ExprPtr slice, int line) {
    auto s = std::make_unique<Subscript>();
    s->line = line;
    s->col = 1;
    s->value = std::move(base);
    s->slice = std::move(slice);
    return s;
}

ExprPtr ann_tuple(std::vector<ExprPtr> elts, int line) {
    auto t = std::make_unique<TupleExpr>();
    t->line = line;
    t->col = 1;
    t->elts = std::move(elts);
    return t;
}

}  // namespace

bool TypeChecker::is_synthetic_lambda(const std::string& name) const {
    return name.rfind("__pyadamas$lambda_", 0) == 0;
}

ExprPtr TypeChecker::type_to_annotation(TypePtr t) {
    if (!t) return nullptr;
    const int line = 1;
    switch (t->kind) {
        case TyKind::Int: return ann_name("int", line);
        case TyKind::Float: return ann_name("float", line);
        case TyKind::Bool: return ann_name("bool", line);
        case TyKind::Str: return ann_name("str", line);
        case TyKind::Bytes: return ann_name("bytes", line);
        case TyKind::List: {
            auto el = t->sub.empty() ? nullptr : type_to_annotation(t->sub[0]);
            if (!el) return nullptr;
            return ann_subscript(ann_name("list", line), std::move(el), line);
        }
        case TyKind::Set: {
            auto el = t->sub.empty() ? nullptr : type_to_annotation(t->sub[0]);
            if (!el) return nullptr;
            return ann_subscript(ann_name("set", line), std::move(el), line);
        }
        case TyKind::Dict: {
            auto k = t->sub.size() > 0 ? type_to_annotation(t->sub[0]) : nullptr;
            auto v = t->sub.size() > 1 ? type_to_annotation(t->sub[1]) : nullptr;
            if (!k || !v) return nullptr;
            std::vector<ExprPtr> elts;
            elts.push_back(std::move(k));
            elts.push_back(std::move(v));
            return ann_subscript(ann_name("dict", line),
                                 ann_tuple(std::move(elts), line), line);
        }
        case TyKind::Optional: {
            auto el = t->sub.empty() ? nullptr : type_to_annotation(t->sub[0]);
            if (!el) return nullptr;
            return ann_subscript(ann_name("Optional", line), std::move(el), line);
        }
        case TyKind::Func: {
            if (!t->fn) return nullptr;
            std::vector<ExprPtr> ps;
            for (auto& p : t->fn->pos) {
                auto a = type_to_annotation(p.ty ? p.ty : t_unknown());
                if (!a) return nullptr;
                ps.push_back(std::move(a));
            }
            auto ret = type_to_annotation(t->fn->ret ? t->fn->ret : t_unknown());
            if (!ret) return nullptr;
            auto list = std::make_unique<ListExpr>();
            list->line = line;
            list->col = 1;
            list->elts = std::move(ps);
            std::vector<ExprPtr> pair;
            pair.push_back(std::move(list));
            pair.push_back(std::move(ret));
            return ann_subscript(ann_name("Callable", line),
                                 ann_tuple(std::move(pair), line), line);
        }
        case TyKind::Class:
            if (t->cls && !t->cls->name.empty()) return ann_name(t->cls->name, line);
            return nullptr;
        default:
            return nullptr;
    }
}

void TypeChecker::retype_synthetic_lambda(const std::string& name, const FuncInfoPtr& want) {
    auto it = synthetic_lambdas_.find(name);
    if (it == synthetic_lambdas_.end() || !want) return;
    if (synthetic_lambda_rechecked_.count(name)) return;
    // 首次检查就有诊断的 lambda 不重查，避免同一错误报两遍。
    auto cit = synthetic_lambda_clean_.find(name);
    if (cit == synthetic_lambda_clean_.end() || !cit->second) {
        synthetic_lambda_rechecked_[name] = true;
        return;
    }
    FunctionDef* fd = it->second;
    const size_t n = fd->args.posonly.size() + fd->args.args.size();
    if (want->varargs || want->kwargs || !fd->args.kwonly.empty() || n != want->pos.size()) {
        synthetic_lambda_rechecked_[name] = true;
        return;
    }
    // 现有签名里还有 unknown 形参才需要重查；已经是具体类型说明调用点之间
    // 已经统一，不必再查。
    auto* sym = lookup(name);
    if (!sym || !sym->ty || sym->ty->kind != TyKind::Func || !sym->ty->fn) return;
    bool any_unknown = false;
    for (auto& p : sym->ty->fn->pos)
        if (!p.ty || p.ty->kind == TyKind::Unknown) any_unknown = true;
    if (!any_unknown) {
        synthetic_lambda_rechecked_[name] = true;
        return;
    }
    size_t i = 0;
    for (auto& p : fd->args.posonly) {
        if (i >= want->pos.size()) break;
        if (auto a = type_to_annotation(want->pos[i].ty)) p.annotation = std::move(a);
        ++i;
    }
    for (auto& p : fd->args.args) {
        if (i >= want->pos.size()) break;
        if (auto a = type_to_annotation(want->pos[i].ty)) p.annotation = std::move(a);
        ++i;
    }
    // 清掉旧签名缓存与符号，让 funcdef_impl 按刚注入的注解重新 build_sig。
    if (auto fit = func_infos_.find(fd); fit != func_infos_.end()) func_infos_.erase(fit);
    sym->ty = t_unknown();
    sym->annotated = false;
    sym->from_def = false;
    sym->dynamic = false;
    synthetic_lambda_rechecked_[name] = true;
    Scope* saved_cur = cur_;
    ClassInfo* saved_cls = cur_class_;
    if (auto sit = synthetic_lambda_scopes_.find(name); sit != synthetic_lambda_scopes_.end())
        cur_ = sit->second ? sit->second : module_;
    if (auto clit = synthetic_lambda_classes_.find(name); clit != synthetic_lambda_classes_.end())
        cur_class_ = clit->second;
    funcdef_impl(*fd, nullptr);
    cur_ = saved_cur;
    cur_class_ = saved_cls;
}

}  // namespace pyadamas
