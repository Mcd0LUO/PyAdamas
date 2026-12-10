// typecheck/typecheck.cpp —— 类型检查驱动：作用域、声明收集、函数签名、注解解析
#include "typecheck/typecheck.h"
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

// typecheck_decls.cpp —— 绑定目标/函数声明收集（0.840 从 typecheck.cpp 拆出）

void TypeChecker::bind_target(Expr& target, Scope* sc) {
        switch (target.kind) {
            case ExprKind::Name: {
                auto& n = static_cast<Name&>(target);
                // 分级占位：只有**模块级**名字用 fresh_hole（可被后续赋值/分支合并
                // 填成已知类型：sieve 的 q = p*p 只出现在 if 分支里，占位是
                // t_unknown() 时 join 永远停在 unknown，循环里每轮多一次 RC
                // 调用。函数局部名保持 t_unknown()：局部类型推断依赖「重复赋值
                // 就换类型」的旧语义（stdlib/hmac.py 的 h = md5(...) / h = sha1(...)
                // 多分支各赋值一次，洞会让旧路径退化成 unknown 报 method 不支持）。
                // 函数局部名的占位带 hoisted 标记（见 Symbol）：分支合并时
                // 未定型的占位不参与 join，R17。
                Symbol sym{sc->is_module ? fresh_hole() : t_unknown(), n.line, false, false};
                sym.hoisted = !sc->is_module;
                sc->vars.try_emplace(n.id, std::move(sym));
                return;
            }
            case ExprKind::Tuple: {
                for (auto& e : static_cast<TupleExpr&>(target).elts) bind_target(*e, sc);
                return;
            }
            case ExprKind::List: {
                for (auto& e : static_cast<ListExpr&>(target).elts) bind_target(*e, sc);
                return;
            }
            case ExprKind::Starred:
                bind_target(*static_cast<Starred&>(target).value, sc);
                return;
            default:
                return;  // a.b / a[i] 不产生新的名字
        }
    }

    void TypeChecker::hoist_module_bindings(std::vector<StmtPtr>& body) {
        hoist_scope_bindings(body, module_);
    }

    // 顶层 import / from ... import 的绑定预登记：签名构建（collect_toplevel）
    // 早于正式导入执行，注解里的模块名/导入类必须在那之前就能解析。
    // 只登记「确实可见」的模块与名字，诊断与 unsupported 记录仍由正式的
    // stmt_import 负责；cimport 有加载 .cpya 的副作用，不在这里预跑。
    void TypeChecker::hoist_import_bindings(std::vector<StmtPtr>& body, bool in_block) {
        if (!module_lookup_) return;
        for (auto& s : body) {
            if (auto* im = dynamic_cast<Import*>(s.get())) {
                for (auto& al : im->names) {
                    if (al.name.find('.') != std::string::npos && al.asname.empty()) continue;
                    std::string bind = al.asname.empty() ? al.name : al.asname;
                    if (auto pos = bind.find('.'); pos != std::string::npos)
                        bind = bind.substr(0, pos);
                    if (auto info = module_lookup_(al.name)) {
                        module_->modules[bind] = std::move(info);
                        // 0.568：**块内**的 import 还要留一个变量占位。分支作用域还原会
                        // 把 modules 里的别名一起抹掉（getpass.py 的 try/except/else 就是
                        // 这样丢的 termios），名字本身仍是模块级绑定。
                        if (in_block)
                            module_->vars.try_emplace(bind, Symbol{t_unknown(), im->line, false, false});
                    } else {
                        // 0.568：C 扩展模块（termios / msvcrt / readline）查不到 .py 接口。
                        // 名字本身仍然是模块级绑定，占位成 unknown——不然分支作用域一还原，
                        // 后面 `termios.tcgetattr(...)` 就成了「未定义名字」（getpass.py）。
                        module_->vars.try_emplace(bind, Symbol{t_unknown(), im->line, false, false});
                    }
                }
                continue;
            }
            if (auto* im = dynamic_cast<ImportFrom*>(s.get())) {
                if (im->level != 0 || im->module.empty()) continue;
                auto info = module_lookup_(im->module);
                if (!info || info->cpy_proxy) continue;
                if (im->names.size() == 1 && im->names[0].name == "*") {
                    for (auto& [n, ty] : info->globals)
                        if (!n.empty() && n[0] != '_')
                            module_->vars.try_emplace(n, Symbol{ty, im->line, false, false});
                    for (auto& [n, ic] : info->classes) {
                        if (n.empty() || n[0] == '_') continue;
                        module_->vars[n] =
                            Symbol{mk_class(ic.cls.get()), im->line, false, false};
                        class_obj_names_.insert(n);
                    }
                    continue;
                }
                for (auto& al : im->names) {
                    std::string bind = al.asname.empty() ? al.name : al.asname;
                    if (auto ci = info->classes.find(al.name); ci != info->classes.end()) {
                        module_->vars[bind] =
                            Symbol{mk_class(ci->second.cls.get()), im->line, false, false};
                        class_obj_names_.insert(bind);
                        continue;
                    }
                    if (auto it = info->globals.find(al.name); it != info->globals.end()) {
                        module_->vars[bind] = Symbol{it->second, im->line, false, false};
                        continue;
                    }
                    if (auto child = module_lookup_(im->module + "." + al.name))
                        module_->modules[bind] = std::move(child);
                }
            }
        }
    }

    void TypeChecker::hoist_scope_bindings(std::vector<StmtPtr>& body, Scope* sc) {
        auto bind_alias = [&](const Alias& a) {
            std::string bind = a.asname.empty() ? a.name : a.asname;
            if (bind == "*") { star_import_ = true; return; }
            if (auto pos = bind.find('.'); pos != std::string::npos) bind = bind.substr(0, pos);
            sc->vars.try_emplace(bind, Symbol{t_unknown(), 1, false, false});
        };
        auto bind_target_in = [&](Expr& t) { bind_target(t, sc); };
        for (auto& s : body) {
            switch (s->kind) {
                case StmtKind::Assign: {
                    auto& a = static_cast<Assign&>(*s);
                    for (auto& t : a.targets) bind_target_in(*t);
                    break;
                }
                case StmtKind::AnnAssign:
                    bind_target_in(*static_cast<AnnAssign&>(*s).target);
                    break;
                case StmtKind::AugAssign:
                    bind_target_in(*static_cast<AugAssign&>(*s).target);
                    break;
                case StmtKind::For: {
                    auto& f = static_cast<For&>(*s);
                    bind_target_in(*f.target);
                    hoist_scope_bindings(f.body, sc);
                    hoist_scope_bindings(f.orelse, sc);
                    break;
                }
                case StmtKind::While: {
                    auto& w = static_cast<While&>(*s);
                    hoist_scope_bindings(w.body, sc);
                    hoist_scope_bindings(w.orelse, sc);
                    break;
                }
                case StmtKind::If: {
                    auto& f = static_cast<If&>(*s);
                    for (auto& b : f.branches) hoist_scope_bindings(b.body, sc);
                    hoist_scope_bindings(f.orelse, sc);
                    break;
                }
                case StmtKind::Try: {
                    auto& t = static_cast<Try&>(*s);
                    hoist_scope_bindings(t.body, sc);
                    for (auto& h : t.handlers) hoist_scope_bindings(h.body, sc);
                    hoist_scope_bindings(t.orelse, sc);
                    hoist_scope_bindings(t.finalbody, sc);
                    break;
                }
                case StmtKind::With: {
                    auto& w = static_cast<With&>(*s);
                    for (auto& item : w.items)
                        if (item.optional_vars) bind_target_in(*item.optional_vars);
                    hoist_scope_bindings(w.body, sc);
                    break;
                }
                case StmtKind::FunctionDef:
                {
                    Symbol sym{t_unknown(), s->line, false, false};
                    sym.hoisted = !sc->is_module;
                    sc->vars.try_emplace(static_cast<FunctionDef&>(*s).name, std::move(sym));
                    break;
                }
                case StmtKind::ClassDef:
                {
                    Symbol sym{t_unknown(), s->line, false, false};
                    sym.hoisted = !sc->is_module;
                    sc->vars.try_emplace(static_cast<ClassDef&>(*s).name, std::move(sym));
                    break;
                }
                case StmtKind::Import:
                    // import m 绑定的是模块别名，不进普通变量表；
                    // 否则 lookup_module_alias 会被一个 unknown 变量抢先命中。
                    break;
                case StmtKind::ImportFrom: {
                    auto& imf = static_cast<ImportFrom&>(*s);
                    // from python import m 绑定的是编译期 CPython 代理别名，
                    // 不进普通变量表（与 Import 同口径）：否则
                    // lookup_module_alias 会被一个 unknown 变量抢先命中。
                    if (imf.level == 0 && imf.module == "python") break;
                    for (auto& al : imf.names) bind_alias(al);
                    break;
                }
                default:
                    break;
            }
        }
    }

void TypeChecker::collect_fn_decls(std::vector<StmtPtr>& body,
                                   std::unordered_set<std::string>& globals,
                                   std::unordered_set<std::string>& nonlocals) {
        for (auto& s : body) {
            switch (s->kind) {
                case StmtKind::Global:
                    for (auto& n : static_cast<Global&>(*s).names) globals.insert(n);
                    break;
                case StmtKind::Nonlocal:
                    for (auto& n : static_cast<Nonlocal&>(*s).names) nonlocals.insert(n);
                    break;
                case StmtKind::If: {
                    auto& f = static_cast<If&>(*s);
                    for (auto& b : f.branches) collect_fn_decls(b.body, globals, nonlocals);
                    collect_fn_decls(f.orelse, globals, nonlocals);
                    break;
                }
                case StmtKind::While: {
                    auto& w = static_cast<While&>(*s);
                    collect_fn_decls(w.body, globals, nonlocals);
                    collect_fn_decls(w.orelse, globals, nonlocals);
                    break;
                }
                case StmtKind::For: {
                    auto& f = static_cast<For&>(*s);
                    collect_fn_decls(f.body, globals, nonlocals);
                    collect_fn_decls(f.orelse, globals, nonlocals);
                    break;
                }
                case StmtKind::Try: {
                    auto& t = static_cast<Try&>(*s);
                    collect_fn_decls(t.body, globals, nonlocals);
                    for (auto& h : t.handlers) collect_fn_decls(h.body, globals, nonlocals);
                    collect_fn_decls(t.orelse, globals, nonlocals);
                    collect_fn_decls(t.finalbody, globals, nonlocals);
                    break;
                }
                case StmtKind::With:
                    collect_fn_decls(static_cast<With&>(*s).body, globals, nonlocals);
                    break;
                case StmtKind::FunctionDef:
                case StmtKind::ClassDef:
                    // 嵌套函数 / 类是独立作用域，它们的声明不算本函数的
                    break;
                default:
                    break;
            }
        }
    }

}  // namespace pyadamas
