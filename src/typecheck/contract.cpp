// typecheck/contract.cpp —— 静态边界契约检查（0.868，M1）
//
// 规则：模块导出面（模块级函数/全局/类方法/类字段）不允许隐式 unknown。
// 显式动态值将来用 `Any` 标注（M2）；当前没有 Any 语法，所以只做「未知就报错」。
// 只在 PYADAMAS_STRICT_CONTRACT=1 时由驱动调用，默认不改变行为。
#include "typecheck/contract.h"

#include "typecheck/typecheck.h"
#include "typecheck/query.h"

#include <cstdlib>
#include <cstdio>
#include <unordered_set>

namespace pyadamas {
namespace {

// unknown / 带 unknown 成员 / 未收敛的洞，都算「类型不完整」。
bool type_incomplete(const TypePtr& t, int depth = 0) {
    if (!t || depth > 8) return true;
    if (t->kind == TyKind::Unknown) return true;
    for (const auto& sub : t->sub)
        if (type_incomplete(sub, depth + 1)) return true;
    return false;
}

void check_params(const std::vector<Param>& ps, const std::string& owner,
                  std::vector<std::string>& out) {
    for (const auto& p : ps) {
        if (p.ann_unknown) continue;  // 显式 Any：留给 M2 的动态车道
        if (type_incomplete(p.ty))
            out.push_back(pa_format(
                "契约：{} 的形参 '{}' 类型未知（请加标注；动态值待 Any 支持后标 Any）",
                owner, p.name));
    }
}

void check_sig(const FuncInfoPtr& sig, const std::string& owner,
               std::vector<std::string>& out, bool dunder = false) {
    if (!sig || sig->unchecked) return;
    // 协议方法（__eq__ 等）的 other 参数天然动态（例如 dataclass 合成的方法），
    // 不要求标注；返回类型仍然检查。
    if (!dunder) {
        check_params(sig->pos, owner, out);
        check_params(sig->kwonly, owner, out);
    }
    if (sig->ret_specialized || sig->ret_ann_unknown) return;  // 显式 Any 返回
    if (!sig->ret_known) {
        out.push_back(pa_format("契约：{} 的返回类型未收敛（请加 -> T 标注）", owner));
        return;
    }
    if (sig->ret && type_incomplete(sig->ret))
        out.push_back(pa_format("契约：{} 的返回类型未知（请加 -> T 标注）", owner));
}

bool exportable(const std::string& n) { return !n.empty() && n[0] != '_'; }

}  // namespace

bool contract_forced() {
    const char* v = std::getenv("PYADAMAS_STRICT_CONTRACT");
    if (v) return std::string(v) != "0";
    return std::getenv("PYADAMAS_STRICT_CONTRACT_ENTRY") != nullptr ||
           std::getenv("PYADAMAS_STRICT_CONTRACT_DEPS") != nullptr;
}

bool contract_mode() {
    // 0.872：默认打开（项目模块的导出面契约）；PYADAMAS_STRICT_CONTRACT=0 关闭。
    const char* v = std::getenv("PYADAMAS_STRICT_CONTRACT");
    if (!v) return true;
    return std::string(v) != "0";
}

namespace {

bool bare_container_name(const std::string& id) {
    // 裸容器注解等价于 list[Any]/dict[Any,Any]：元素动态是显式选择，不是隐式 unknown。
    return id == "list" || id == "dict" || id == "set" || id == "tuple" ||
           id == "List" || id == "Dict" || id == "Set" || id == "Tuple";
}

bool spells_any_rec(const Expr* e) {
    if (!e) return false;
    switch (e->kind) {
        case ExprKind::Name: {
            const auto& id = static_cast<const Name&>(*e).id;
            return id == "Any" || id == "object" || id == "unknown";
        }
        case ExprKind::Subscript: {
            const auto& sub = static_cast<const Subscript&>(*e);
            return spells_any_rec(sub.value.get()) || spells_any_rec(sub.slice.get());
        }
        case ExprKind::Tuple: {
            for (const auto& el : static_cast<const TupleExpr&>(*e).elts)
                if (spells_any_rec(el.get())) return true;
            return false;
        }
        case ExprKind::BinOp: {
            const auto& b = static_cast<const BinOp&>(*e);
            return b.op == Tok::VBAR && (spells_any_rec(b.left.get()) ||
                                         spells_any_rec(b.right.get()));
        }
        case ExprKind::Attribute: {
            const auto& at = static_cast<const Attribute&>(*e).attr;
            return at == "Any" || at == "object" || at == "unknown";
        }
        default: return false;
    }
}

}  // namespace

bool annotation_spells_any(const Expr* e) {
    if (!e) return false;
    // 只有**整条注解就是裸容器**时才算显式动态；list[str] 里的 list 不算。
    if (e->kind == ExprKind::Name && bare_container_name(static_cast<const Name&>(*e).id))
        return true;
    return spells_any_rec(e);
}

std::vector<std::string> check_module_contract(const TypeChecker& tc,
                                             const Module* mod) {
    std::vector<std::string> out;
    const Scope* sc = tc.module_scope();
    if (!sc) return out;
    // import 绑定名：契约由定义模块负责；本模块只是转发，类型 unknown 也不报。
    std::unordered_set<std::string> import_bound;
    if (mod) {
        for (const auto& st : mod->body) {
            if (st->kind == StmtKind::Import) {
                for (const auto& al : static_cast<const Import&>(*st).names) {
                    std::string base = al.asname.empty() ? al.name : al.asname;
                    auto dot = base.find('.');
                    if (dot != std::string::npos) base.resize(dot);
                    import_bound.insert(base);
                }
            } else if (st->kind == StmtKind::ImportFrom) {
                for (const auto& al : static_cast<const ImportFrom&>(*st).names) {
                    if (al.name == "*") continue;
                    import_bound.insert(al.asname.empty() ? al.name : al.asname);
                }
            }
        }
    }
    for (const auto& [name, sym] : sc->vars) {
        if (import_bound.count(name)) continue;
        if (!exportable(name) || !sym.ty) continue;
        const TypePtr& t = sym.ty;
        if (t->kind == TyKind::Func && t->fn) {
            // 只检查本模块定义的函数：导入函数的 ABI 由定义模块的契约负责。
            if (!tc.signature_def(t->fn.get())) continue;

            check_sig(t->fn, pa_format("导出函数 '{}'", name), out);
            continue;
        }
        if (t->kind == TyKind::Class && t->cls && !t->cls->imported()) {
            const ClassInfo* cls = t->cls;
            for (const auto& f : cls->fields)
                if (!f.ann_unknown && !f.implicit && type_incomplete(f.ty))
                    out.push_back(pa_format("契约：类 '{}' 的字段 '{}' 类型未知（请加标注）",
                                            name, f.name));
            for (const auto& m : cls->methods) {
                const FuncInfoPtr& sig = m.call_sig ? m.call_sig : m.sig;
                const bool is_dunder = m.name.size() > 4 && m.name.rfind("__", 0) == 0 &&
                                       m.name.rfind("__") == m.name.size() - 2;
                check_sig(sig, pa_format("类 '{}' 的方法 '{}'", name, m.name), out,
                          is_dunder);
            }
            continue;
        }
        if (t->kind == TyKind::Unknown && !sym.annotated)
            out.push_back(pa_format(
                "契约：导出全局 '{}' 类型未知（请加标注；动态值待 Any 支持后标 Any）",
                name));
    }
    return out;
}

}  // namespace pyadamas
