// typecheck/call_modules.cpp —— 标准库模块调用的类型规则
#include "typecheck/typecheck.h"

#include "model/module_info.h"
#include "common/pa_format.h"
#include <optional>
#include <unordered_map>

namespace pyadamas {

// call_modules_cm.cpp —— contextmanager/lru_cache 装饰器判定（0.806 从 call_modules.cpp 拆出）

TypePtr TypeChecker::contextmanager_func_type(const std::string& name) {
    ClassInfoPtr cm_cls;
    auto cit = classes_.find("_GeneratorContextManager");
    if (cit != classes_.end()) cm_cls = cit->second;
    if (!cm_cls) {
        if (auto mod = lookup_module_alias("contextlib")) {
            auto mc = mod->classes.find("_GeneratorContextManager");
            if (mc != mod->classes.end()) cm_cls = mc->second.cls;
        }
    }
    // 0.551：check 模式下 `import cmmod` 的模块里既没有 `contextlib` 别名、
    // `classes_` 里也没有那个类（模块是独立编译的），但模块加载回调能按名字取到
    // stdlib 的 `contextlib` 接口 —— 直接查它的类表（不合成类型，只是取真类）。
    if (!cm_cls && module_lookup_) {
        if (auto mod = module_lookup_("contextlib")) {
            auto mc = mod->classes.find("_GeneratorContextManager");
            if (mc != mod->classes.end()) cm_cls = mc->second.cls;
        }
    }
    // 诊断结论（0.551，未采纳修法）：check 模式下三路都取不到那个类 ——
    //   `classes_`：没有（cmmod 里只有自己的类）；
    //   `lookup_module_alias("contextlib")`：check 只解析 cmmod 自己的 import 图，
    //     没有 `contextlib` 的模块别名；
    //   `module_lookup_("contextlib")`：**check 故意不加载 stdlib 模块**
    //     （check.cpp 的 check_load：非 --imports 时 stdlib/CPython Lib 一律返回
    //     nullptr，0.523 实测强制解析会让 626 文件 default 口径 499 → 223）。
    // 所以这不是类型推导能修的，要么放宽 check 的 stdlib 策略（风险同上），要么在
    // check 侧专门为 contextlib 开一个例外（只加载这一个模块的类表）。两条都属于
    // loader 层决策，本轮不动。
    if (!cm_cls) return nullptr;
    auto fn = std::make_shared<FuncInfo>();
    fn->name = name;
    fn->ret = mk_class(cm_cls.get());
    fn->ret_known = true;
    fn->varargs = true;
    fn->vararg_name = "args";
    fn->vararg_ty = t_unknown();
    auto ft = new_ty(TyKind::Func);
    ft->fn = fn;
    return ft;
}

bool TypeChecker::is_contextmanager_expr(const Expr* e) {
    if (auto* call = dynamic_cast<const Call*>(e)) e = call->func.get();
    if (auto* at = dynamic_cast<const Attribute*>(e)) {
        auto* rn = dynamic_cast<const Name*>(at->value.get());
        if (!rn || at->attr != "contextmanager") return false;
        auto mod = lookup_module_alias(rn->id);
        return mod && mod->name == "contextlib";
    }
    if (auto* n = dynamic_cast<const Name*>(e)) {
        if (n->id != "contextmanager") return false;
        auto* sym = lookup(n->id);
        return !sym || !sym->from_def;
    }
    return false;
}

// 0.952：`@wraps(f)` / `@functools.wraps(f)` —— 恒等装饰器。
bool TypeChecker::is_wraps_expr(const Expr* e) {
    auto* call = dynamic_cast<const Call*>(e);
    if (!call || !call->func) return false;
    if (auto* at = dynamic_cast<const Attribute*>(call->func.get()))
        return at->attr == "wraps";
    if (auto* nm = dynamic_cast<const Name*>(call->func.get()))
        return nm->id == "wraps";
    return false;
}
bool TypeChecker::is_lru_cache_expr(const Expr* e) {
    if (auto* call = dynamic_cast<const Call*>(e)) e = call->func.get();
    if (auto* at = dynamic_cast<const Attribute*>(e)) {
        auto* rn = dynamic_cast<const Name*>(at->value.get());
        if (!rn || at->attr != "lru_cache") return false;
        auto mod = lookup_module_alias(rn->id);
        return mod && mod->builtin && mod->name == "functools";
    }
    if (auto* n = dynamic_cast<const Name*>(e)) {
        auto* sym = lookup(n->id);
        return sym && sym->ty && sym->ty->kind == TyKind::Func && sym->ty->fn &&
               sym->ty->fn->name == "functools.lru_cache";
    }
    return false;
}

}  // namespace pyadamas
