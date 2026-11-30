// syntax/desugar_lambda_annot.cpp —— M4 lambda 期望类型推断的语法层工具
#include "syntax/desugar_lambda_annot.h"

#include <memory>
#include <utility>

namespace pyadamas {
namespace desugar_annot {

namespace {

// 克隆注解里的一段类型表达式（Name/Subscript/List/Tuple/Attribute/常量）。
ExprPtr clone_type_expr(const Expr* e) {
    if (!e) return nullptr;
    switch (e->kind) {
        case ExprKind::Name: {
            auto n = std::make_unique<Name>(static_cast<const Name*>(e)->id);
            n->line = e->line;
            n->col = e->col;
            return n;
        }
        case ExprKind::Attribute: {
            auto& a = static_cast<const Attribute&>(*e);
            auto at = std::make_unique<Attribute>();
            at->line = e->line;
            at->col = e->col;
            at->value = clone_type_expr(a.value.get());
            at->attr = a.attr;
            return at;
        }
        case ExprKind::Subscript: {
            auto& s = static_cast<const Subscript&>(*e);
            auto sub = std::make_unique<Subscript>();
            sub->line = e->line;
            sub->col = e->col;
            sub->value = clone_type_expr(s.value.get());
            sub->slice = clone_type_expr(s.slice.get());
            return sub;
        }
        case ExprKind::List: {
            auto l = std::make_unique<ListExpr>();
            l->line = e->line;
            l->col = e->col;
            for (auto& x : static_cast<const ListExpr&>(*e).elts)
                l->elts.push_back(clone_type_expr(x.get()));
            return l;
        }
        case ExprKind::Tuple: {
            auto t = std::make_unique<TupleExpr>();
            t->line = e->line;
            t->col = e->col;
            for (auto& x : static_cast<const TupleExpr&>(*e).elts)
                t->elts.push_back(clone_type_expr(x.get()));
            return t;
        }
        case ExprKind::Constant: {
            auto& c = static_cast<const Constant&>(*e);
            auto n = std::make_unique<Constant>();
            n->line = e->line;
            n->col = e->col;
            n->ck = c.ck;
            n->i = c.i;
            n->s = c.s;
            return n;
        }
        default:
            return nullptr;
    }
}

}  // namespace

void collect_defs(const std::vector<StmtPtr>& body,
                  std::unordered_map<std::string, FunctionDef*>& defs) {
    for (auto& s : body) {
        if (!s) continue;
        if (s->kind == StmtKind::FunctionDef) {
            auto& fd = static_cast<FunctionDef&>(*s);
            defs[fd.name] = &fd;
            collect_defs(fd.body, defs);
        } else if (s->kind == StmtKind::ClassDef) {
            collect_defs(static_cast<ClassDef&>(*s).body, defs);
        }
    }
}

std::vector<ExprPtr> callable_param_clones(const Expr* ann) {
    std::vector<ExprPtr> out;
    const auto* sub = dynamic_cast<const Subscript*>(ann);
    if (!sub) return out;
    const auto* base = dynamic_cast<const Name*>(sub->value.get());
    if (!base || (base->id != "Callable" && base->id != "callable")) return out;
    const auto* tup = dynamic_cast<const TupleExpr*>(sub->slice.get());
    if (!tup || tup->elts.size() != 2) return out;
    const auto* pl = dynamic_cast<const ListExpr*>(tup->elts[0].get());
    if (!pl) return out;
    for (auto& x : pl->elts) out.push_back(clone_type_expr(x.get()));
    return out;
}

Expr* container_elem_annotation(const Expr* ann) {
    const auto* sub = dynamic_cast<const Subscript*>(ann);
    if (!sub) return nullptr;
    const auto* base = dynamic_cast<const Name*>(sub->value.get());
    if (!base) return nullptr;
    const std::string& b = base->id;
    const bool seq = (b == "list" || b == "List" || b == "set" || b == "Set" ||
                      b == "frozenset" || b == "FrozenSet" || b == "tuple" ||
                      b == "Tuple");
    if (!seq) return nullptr;
    if (const auto* tup = dynamic_cast<const TupleExpr*>(sub->slice.get()))
        return tup->elts.empty() ? nullptr : tup->elts[0].get();
    return sub->slice.get();
}

Expr* callee_param_annotation(const FunctionDef* fd, size_t i) {
    if (!fd) return nullptr;
    size_t idx = 0;
    for (auto& a : fd->args.posonly) {
        if (idx == i) return a.annotation.get();
        ++idx;
    }
    for (auto& a : fd->args.args) {
        if (idx == i) return a.annotation.get();
        ++idx;
    }
    return nullptr;
}

}  // namespace desugar_annot
}  // namespace pyadamas
