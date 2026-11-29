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
               std::vector<std::string>& out) {
    if (!sig || sig->unchecked) return;
    check_params(sig->pos, owner, out);
    check_params(sig->kwonly, owner, out);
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

bool contract_mode() {
    static const bool on = std::getenv("PYADAMAS_STRICT_CONTRACT") != nullptr;
    return on;
}

bool annotation_spells_any(const Expr* e) {
    if (!e) return false;
    if (e->kind != ExprKind::Name) return false;
    const auto& id = static_cast<const Name&>(*e).id;
    return id == "Any" || id == "object";
}

std::vector<std::string> check_module_contract(const TypeChecker& tc) {
    std::vector<std::string> out;
    const Scope* sc = tc.module_scope();
    if (!sc) return out;
    for (const auto& [name, sym] : sc->vars) {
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
                if (type_incomplete(f.ty))
                    out.push_back(pa_format("契约：类 '{}' 的字段 '{}' 类型未知（请加标注）",
                                            name, f.name));
            for (const auto& m : cls->methods) {
                const FuncInfoPtr& sig = m.call_sig ? m.call_sig : m.sig;
                check_sig(sig, pa_format("类 '{}' 的方法 '{}'", name, m.name), out);
            }
            continue;
        }
        if (t->kind == TyKind::Unknown)
            out.push_back(pa_format(
                "契约：导出全局 '{}' 类型未知（请加标注；动态值待 Any 支持后标 Any）",
                name));
    }
    return out;
}

}  // namespace pyadamas
