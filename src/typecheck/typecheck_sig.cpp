// typecheck/typecheck.cpp —— 类型检查驱动：作用域、声明收集、函数签名、注解解析
#include "typecheck/builtin_sigs.h"
#include "typecheck/typecheck.h"
#include "typecheck/contract.h"
#include <cstdio>

#include <deque>

#include "model/module_info.h"
#include "common/pa_format.h"
#include <optional>
#include <unordered_set>
#include <ranges>
#include <set>
#include <cstdlib>

namespace pyadamas {

// typecheck_sig.cpp —— yield 检测与函数签名构建（0.795 从 typecheck.cpp 拆出）

namespace {

// 语法预扫描：函数体还没检查时，前向引用的调用点也要能区分「协程」和
// 「异步生成器」。这里只看语句/表达式里可能出现的 yield，不进入嵌套
// def / class（它们的 yield 属于它们自己）。
bool expr_has_yield(const Expr* e);

bool exprs_have_yield(const std::vector<ExprPtr>& es) {
    for (auto& x : es)
        if (expr_has_yield(x.get())) return true;
    return false;
}

bool expr_has_yield(const Expr* e) {
    if (!e) return false;
    switch (e->kind) {
        case ExprKind::Yield:
        case ExprKind::YieldFrom: return true;
        case ExprKind::Await: return expr_has_yield(static_cast<const Await*>(e)->value.get());
        case ExprKind::BinOp: {
            auto& b = static_cast<const BinOp&>(*e);
            return expr_has_yield(b.left.get()) || expr_has_yield(b.right.get());
        }
        case ExprKind::UnaryOp:
            return expr_has_yield(static_cast<const UnaryOp&>(*e).operand.get());
        case ExprKind::BoolOp:
            return exprs_have_yield(static_cast<const BoolOp&>(*e).values);
        case ExprKind::Compare: {
            auto& c = static_cast<const Compare&>(*e);
            return expr_has_yield(c.left.get()) || exprs_have_yield(c.comparators);
        }
        case ExprKind::Call: {
            auto& c = static_cast<const Call&>(*e);
            if (expr_has_yield(c.func.get()) || exprs_have_yield(c.args)) return true;
            for (auto& kw : c.keywords)
                if (expr_has_yield(kw.value.get())) return true;
            return false;
        }
        case ExprKind::Attribute:
            return expr_has_yield(static_cast<const Attribute&>(*e).value.get());
        case ExprKind::Subscript: {
            auto& s = static_cast<const Subscript&>(*e);
            return expr_has_yield(s.value.get()) || expr_has_yield(s.slice.get());
        }
        case ExprKind::List:
            return exprs_have_yield(static_cast<const ListExpr&>(*e).elts);
        case ExprKind::Tuple:
            return exprs_have_yield(static_cast<const TupleExpr&>(*e).elts);
        case ExprKind::Set:
            return exprs_have_yield(static_cast<const SetExpr&>(*e).elts);
        case ExprKind::Dict: {
            auto& d = static_cast<const DictExpr&>(*e);
            return exprs_have_yield(d.keys) || exprs_have_yield(d.values);
        }
        case ExprKind::Starred:
            return expr_has_yield(static_cast<const Starred&>(*e).value.get());
        case ExprKind::IfExp: {
            auto& i = static_cast<const IfExp&>(*e);
            return expr_has_yield(i.test.get()) || expr_has_yield(i.body.get()) ||
                   expr_has_yield(i.orelse.get());
        }
        case ExprKind::NamedExpr:
            return expr_has_yield(static_cast<const NamedExpr&>(*e).value.get());
        default: return false;
    }
}

bool stmt_has_yield(const Stmt& s);

bool body_has_yield(const std::vector<StmtPtr>& body) {
    for (auto& s : body)
        if (s && stmt_has_yield(*s)) return true;
    return false;
}

bool stmt_has_yield(const Stmt& s) {
    switch (s.kind) {
        case StmtKind::Expr: return expr_has_yield(static_cast<const ExprStmt&>(s).value.get());
        case StmtKind::Assign: return expr_has_yield(static_cast<const Assign&>(s).value.get());
        case StmtKind::AnnAssign: {
            auto& a = static_cast<const AnnAssign&>(s);
            return a.value && expr_has_yield(a.value.get());
        }
        case StmtKind::AugAssign:
            return expr_has_yield(static_cast<const AugAssign&>(s).value.get());
        case StmtKind::Return: {
            auto& r = static_cast<const Return&>(s);
            return r.value && expr_has_yield(r.value.get());
        }
        case StmtKind::If: {
            auto& f = static_cast<const If&>(s);
            for (auto& b : f.branches)
                if (expr_has_yield(b.cond.get()) || body_has_yield(b.body)) return true;
            return body_has_yield(f.orelse);
        }
        case StmtKind::While: {
            auto& w = static_cast<const While&>(s);
            return expr_has_yield(w.cond.get()) || body_has_yield(w.body) ||
                   body_has_yield(w.orelse);
        }
        case StmtKind::For: {
            auto& f = static_cast<const For&>(s);
            return expr_has_yield(f.iter.get()) || body_has_yield(f.body) ||
                   body_has_yield(f.orelse);
        }
        case StmtKind::With: {
            auto& w = static_cast<const With&>(s);
            for (auto& it : w.items)
                if (expr_has_yield(it.context.get())) return true;
            return body_has_yield(w.body);
        }
        case StmtKind::Try: {
            auto& t = static_cast<const Try&>(s);
            if (body_has_yield(t.body) || body_has_yield(t.orelse) ||
                body_has_yield(t.finalbody))
                return true;
            for (auto& h : t.handlers)
                if (body_has_yield(h.body)) return true;
            return false;
        }
        case StmtKind::Match: {
            auto& m = static_cast<const Match&>(s);
            if (expr_has_yield(m.subject.get())) return true;
            for (auto& c : m.cases) {
                if (c.guard && expr_has_yield(c.guard.get())) return true;
                if (body_has_yield(c.body)) return true;
            }
            return false;
        }
        default: return false;
    }
}

}  // namespace

FuncInfoPtr TypeChecker::build_sig(FunctionDef& f) {
        auto info = std::make_shared<FuncInfo>();
        info->name = f.name;
        auto& a = f.args;
        size_t total_pos = a.posonly.size() + a.args.size();
        size_t ndef = a.defaults.size();

        // 默认参数只收字面量；接口序列化需要不依赖 AST 的表示。
        auto literal_of = [this](const Expr* value, const TypePtr& ty) {
            if (ty && ty->kind == TyKind::Big && value && value->kind == ExprKind::Constant) {
                const auto& c = static_cast<const Constant&>(*value);
                if (c.ck == Constant::CK::Int && c.u64_lit) {
                    LiteralValue lit;
                    lit.kind = LiteralValue::Kind::Big;
                    lit.s = std::to_string(static_cast<uint64_t>(c.i));
                    return std::optional<LiteralValue>(std::move(lit));
                }
            }
            return const_fold_expr(value);
        };

        // 默认值只作用于「最后 ndef 个位置参数」，与位置参数前缀无关
        auto add_pos = [&](Arg& arg, bool posonly) {
            Param p;
            p.name = arg.name;
            p.ty = parse_annotation(arg.annotation.get(), f.line);
            // 联合类型（kind 仍是 Unknown，带成员表）**不是**「显式 unknown」：
            // 它要按成员逐个检查实参，不能被 ann_unknown 的早退放行（0.488 Bug A）。
            p.ann_unknown = (arg.annotation && p.ty && p.ty->kind == TyKind::Unknown &&
                             !is_union_ty(p.ty)) ||
                            pyadamas::annotation_spells_any(arg.annotation.get());
            size_t idx = info->pos.size();
            p.has_default = idx + ndef >= total_pos;
            p.kwonly = false;
            if (p.has_default) {
                size_t di = idx - (total_pos - ndef);
                if (di < a.defaults.size()) {
                    p.default_expr = a.defaults[di].get();
                    p.default_lit = literal_of(p.default_expr, p.ty);
                }
            }
            info->pos.push_back(std::move(p));
            if (posonly) ++info->n_posonly;
        };
        for (auto& arg : a.posonly) add_pos(arg, true);
        for (auto& arg : a.args) add_pos(arg, false);

        for (size_t i = 0; i < a.kwonly.size(); ++i) {
            Param p;
            p.name = a.kwonly[i].name;
            p.ty = parse_annotation(a.kwonly[i].annotation.get(), f.line);
            p.ann_unknown = (a.kwonly[i].annotation && p.ty &&
                             p.ty->kind == TyKind::Unknown && !is_union_ty(p.ty)) ||
                            pyadamas::annotation_spells_any(a.kwonly[i].annotation.get());
            p.has_default = i < a.kw_defaults.size() && a.kw_defaults[i] != nullptr;
            p.kwonly = true;
            if (i < a.kw_defaults.size()) {
                p.default_expr = a.kw_defaults[i].get();
                p.default_lit = literal_of(p.default_expr, p.ty);
            }
            info->kwonly.push_back(std::move(p));
        }
        if (a.vararg) {
            info->varargs = true;
            info->vararg_name = a.vararg->name;
            info->vararg_ty = parse_annotation(a.vararg->annotation.get(), f.line);
        }
        if (a.kwarg) {
            info->kwargs = true;
            info->kwarg_name = a.kwarg->name;
            info->kwarg_ty = parse_annotation(a.kwarg->annotation.get(), f.line);
        }
        info->ret = parse_annotation(f.returns.get(), f.line);
        info->ret_declared = f.returns != nullptr;
        info->ret_ann_unknown = pyadamas::annotation_spells_any(f.returns.get());
        info->is_async = f.is_async;
        // 语法预扫一次：异步生成器要在前向引用时定型；同步函数的 return
        // 检查也要在体检查期间知道「这确实是生成器函数」（见 stmt_return）。
        info->body_has_yield = body_has_yield(f.body);
        if (f.is_async) {
            // 先按语法扫一遍 yield：前向引用时也要把异步生成器标成
            // AsyncGenerator，而不是 Coroutine。
            if (info->body_has_yield) {
                TypePtr gen = (info->ret && info->ret->kind == TyKind::AsyncGenerator)
                                  ? info->ret
                                  : nullptr;
                info->is_async_generator = true;
                info->ret = gen ? gen : mk_async_generator(t_unknown());
                info->async_result = t_none();
                return info;
            }
            // 调用 async def 得到协程对象；return/await 看到的是结果类型。
            info->async_result = info->ret;
            info->ret = mk_coroutine(info->ret ? info->ret : t_unknown());
        }
        return info;
    }

// 语句块是否必然离开：最后一条是 return/raise/break/continue，
// 或者是 if/else 且所有分支都离开。用来识别提前退出的 None 守卫。

void TypeChecker::err_member(const std::string& module, const std::string& name, int line,
                              int col) {
    if (auto msg = reject_message(module, name); !msg.empty()) {
        err(line, col, msg, "E2001");
        return;
    }
    err(line, col, pa_format("module '{}' has no attribute '{}'", module, name), "E2001");
}

}  // namespace pyadamas
