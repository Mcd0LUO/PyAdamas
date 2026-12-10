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
// 0.952：**预收集全模块的类名**。注解里的前向引用（`def f(a: C)` 写在 `class C`
// 之前）在 `classes_` 里还没有，`unknown type` 检查会误杀。先把类名扫进一个集合，
// 供 `parse_annotation_impl` 判断「这个名字到底有没有声明过」。
static void collect_class_names(const std::vector<StmtPtr>& body, std::set<std::string>& out) {
    for (auto& sp : body) {
        if (!sp) continue;
        switch (sp->kind) {
            case StmtKind::ClassDef: {
                auto& cd = static_cast<ClassDef&>(*sp);
                out.insert(cd.name);
                // 0.952：**类体内的绑定也要收**。`class C:` 里定义的类型别名 /
                // 嵌套类在注解里被引用（实测 `_pyrepl/reader.py` 的 RefreshCache、
                // `typing.py` 的 F 都是这样），不递归就会误报 `unknown type`。
                collect_class_names(cd.body, out);
                break;
            }
            case StmtKind::FunctionDef:
                // 函数名本身也是模块级绑定（注解里可能引用它当类型）。
                out.insert(static_cast<FunctionDef&>(*sp).name);
                collect_class_names(static_cast<FunctionDef&>(*sp).body, out);
                break;
            case StmtKind::Assign: {
                // `T = TypeVar('T')`、`StrPath = Union[...]` 这类**赋值绑定**：
                // 函数签名在 collect_toplevel 阶段就构建，那时赋值语句还没执行，
                // 光靠 lookup() 看不到它们 —— 预先扫进集合。
                auto& a = static_cast<Assign&>(*sp);
                for (auto& t : a.targets)
                    if (auto* tn = dynamic_cast<Name*>(t.get())) out.insert(tn->id);
                break;
            }
            case StmtKind::AnnAssign: {
                auto& a = static_cast<AnnAssign&>(*sp);
                if (auto* tn = dynamic_cast<Name*>(a.target.get())) out.insert(tn->id);
                break;
            }
            case StmtKind::Import: {
                auto& im = static_cast<Import&>(*sp);
                for (auto& al : im.names)
                    out.insert(al.asname.empty() ? al.name : al.asname);
                break;
            }
            case StmtKind::ImportFrom: {
                auto& im = static_cast<ImportFrom&>(*sp);
                for (auto& al : im.names)
                    out.insert(al.asname.empty() ? al.name : al.asname);
                break;
            }
            case StmtKind::If: {
                auto& i = static_cast<If&>(*sp);
                for (auto& br : i.branches) collect_class_names(br.body, out);
                collect_class_names(i.orelse, out);
                break;
            }
            case StmtKind::While:
                collect_class_names(static_cast<While&>(*sp).body, out);
                break;
            case StmtKind::For:
                collect_class_names(static_cast<For&>(*sp).body, out);
                break;
            case StmtKind::With:
                collect_class_names(static_cast<With&>(*sp).body, out);
                break;
            case StmtKind::Try: {
                auto& t = static_cast<Try&>(*sp);
                collect_class_names(t.body, out);
                for (auto& h : t.handlers) collect_class_names(h.body, out);
                collect_class_names(t.orelse, out);
                collect_class_names(t.finalbody, out);
                break;
            }
            default: break;
        }
    }
}


// 所有权契约的运行时校验：TypeChecker 析构后，它拥有的 ClassInfo/
// StructInfo 全部标死。Type::cls / Type::st 是裸指针，若在此时被访问，
// 说明有 TypePtr 活过了它的 owner —— 那是 use-after-free。
TypeChecker::~TypeChecker() {
    for (auto& c : all_classes_)
        if (c) c->alive = false;
    for (auto& st : all_structs_)
        if (st) st->alive = false;
}

void TypeChecker::check_once(Module& m) {
        auto mod = std::make_unique<Scope>();
        mod->is_module = true;
        module_ = mod.get();
        cur_ = module_;
        const char* ts = std::getenv("PYADAMAS_TYPE_STATS");
        type_stats_on_ = ts && std::string_view(ts) != "0";
        pool_.push_back(std::move(mod));

        // 签名在 collect_toplevel 里一次建好，早于 import 语句的正式执行；
        // 形参/返回注解里的 `mod.Cls`、`from mod import Cls` 因此只能解析
        // 成 unknown，一路带到降级层报「attribute access is only supported
        // as a method call」。先把顶层导入的绑定登记进模块作用域，签名构建
        // 期就能看到这些类。正式 stmt_import 稍后照常执行（重复登记幂等）。
        collect_class_names(m.body, decl_class_names_);
        hoist_import_bindings(m.body);
        collect_toplevel(m.body);
        hoist_module_bindings(m.body);
        hoist_global_decls(m.body);
        for (auto& s : m.body) stmt(*s);
        // 单态化回填：没标注的形参在调用点拿到实参类型后，函数体是按旧
        // 的 unknown 形参查过的，需要按新签名重查一遍。只重查被回填过的
        // 函数，保持文本顺序检查的其它语义（生成器返回类型、match 分发）
        // 完全不变。
        // 单态化回填的定点迭代。没标注的形参在调用点拿到实参类型后，函数体
        // 是按旧的 unknown 形参查过的，需要按新签名重查。
        //
        // 这里用 worklist 而不是「固定 N 轮」：每重查一个函数，它可能让
        // 别的函数变 dirty（互递归、A 调 B 调 A），固定轮数会在依赖链
        // 深度超过 N 时静默截断，留下半收敛的签名。worklist 一直跑到
        // 没有 dirty 为止；max_iterations 只是防「收敛不了」的死循环兜底
        // （正常代码远用不到）。
        {
            std::deque<FunctionDef*> worklist(func_defs_.begin(), func_defs_.end());
            std::unordered_set<FunctionDef*> queued(func_defs_.begin(), func_defs_.end());
            size_t max_iterations = func_defs_.size() * 8 + 64;
            while (!worklist.empty() && max_iterations-- > 0) {
                FunctionDef* fd = worklist.front();
                worklist.pop_front();
                queued.erase(fd);
                auto it = func_infos_.find(fd);
                if (it == func_infos_.end() || !it->second || !it->second->sig_dirty) continue;
                it->second->sig_dirty = false;
                auto oit = func_owners_.find(fd);
                // 嵌套的合成生成器函数：重查要回到它定义时的词法父作用域，
                // 否则体里的自由变量会当成模块全局。
                Scope* saved_cur = cur_;
                if (auto nit = nested_recheck_parent_.find(fd);
                    nit != nested_recheck_parent_.end())
                    cur_ = nit->second;
                auto owner = oit == func_owners_.end() ? nullptr : oit->second;
                auto* saved_class = cur_class_;
                cur_class_ = owner.get();
                funcdef_impl(*fd, owner);
                cur_class_ = saved_class;
                cur_ = saved_cur;
                if (owner) {
                    for (auto& method : owner->methods) {
                        if (method.def != fd || !method.call_sig || method.decorated) continue;
                        method.call_sig->ret = method.sig->ret;
                        method.call_sig->ret_known = method.sig->ret_known;
                        for (size_t i = 0; i < method.call_sig->pos.size(); ++i)
                            method.call_sig->pos[i] = method.sig->pos[i + method.call_sig->outer_off];
                        method.call_sig->kwonly = method.sig->kwonly;
                    }
                }
                // 重查可能把别的函数标脏（形参回填 / 装饰器 / 互递归）：
                // 把所有新脏的重新入队。没有 call graph，按全表扫一遍，
                // 只对 dirty 且未入队的入队——摊还下来仍是收敛级。
                for (auto* other : func_defs_) {
                    if (queued.count(other)) continue;
                    auto oit2 = func_infos_.find(other);
                    if (oit2 == func_infos_.end() || !oit2->second || !oit2->second->sig_dirty)
                        continue;
                    worklist.push_back(other);
                    queued.insert(other);
                }
            }
        }
        // 装饰器函数体可能在上面的单态化回填里重查过（第一个形参被回填
        // 成被装饰方法的类型），返回的函数类型会变精确。装饰方法的
        // decorated_ty / call_sig 和类属性类型在这里按最终类型刷新一次。
        for (auto& ci : all_classes_) {
            if (!ci) continue;
            for (auto& mm : ci->methods) {
                if (!mm.decorated || !mm.sig || !mm.def || mm.def->decorators.empty()) continue;
                TypePtr cur = new_ty(TyKind::Func);
                cur->fn = mm.sig;
                bool known = true;
                for (auto it = mm.def->decorators.rbegin();
                     it != mm.def->decorators.rend(); ++it) {
                    TypePtr dt = type_of(it->get());
                    if (dt && dt->kind == TyKind::Func && dt->fn && dt->fn->ret)
                        cur = dt->fn->ret;
                    else {
                        known = false;
                        break;
                    }
                }
                mm.decorated_ty = known ? cur : t_unknown();
                // 第一遍检查时装饰器返回类型可能还没定下来，类属性表里
                // 没有这个方法。调用点要靠类属性里的函数值做间接调用，
                // 无论最终类型是否已知都补一条。
                ClassAttrInfo* attr = nullptr;
                for (auto& ca : ci->class_attrs)
                    if (ca.name == mm.name) {
                        attr = &ca;
                        break;
                    }
                if (!attr) {
                    ClassAttrInfo ai;
                    ai.name = mm.name;
                    ai.ty = t_unknown();
                    ai.owner = ci.get();
                    ci->class_attrs.push_back(std::move(ai));
                    attr = &ci->class_attrs.back();
                }
                if (known && cur && cur->kind == TyKind::Func) attr->ty = cur;
                if (!known || !cur || cur->kind != TyKind::Func || !cur->fn) {
                    mm.call_sig = nullptr;
                    continue;
                }
                mm.call_sig = std::make_shared<FuncInfo>(*cur->fn);
                mm.call_sig->name = mm.name;
                mm.call_sig->outer = mm.sig.get();
                mm.call_sig->outer_off = 0;
                if (mm.call_sig->pos.empty()) {
                    mm.call_sig = nullptr;
                    continue;
                }
                mm.call_sig->pos.erase(mm.call_sig->pos.begin());
                mm.call_sig->outer_off = 1;
                if (mm.call_sig->n_posonly > 0) --mm.call_sig->n_posonly;
            }
        }
        // 合成生成器函数的元素类型在重查后才定下来，调用点缓存的表达式
        // 类型跟着刷新——降级层按它选流式迭代路径。
        for (auto& [ce, fi] : genexpr_call_sites_)
            if (fi && fi->ret) expr_types_[ce] = fi->ret;

        // 函数体都查完了，dunder 的返回类型此时才有定论。
        check_inferred_default_overrides();
        check_dunder_returns();
        // u64 大字面量收尾：没被 u64 上下文消费的照旧报 too large for int64。
        check_u64_literals();
        // 模块级作用域里没填上的洞归一化成全局 unknown 单例（见 helper 注释）。
        for (auto& [n, sym] : module_->vars) normalize_type_holes(sym.ty, 0);
        if (type_stats_on_) {
            // import 别名（from x import y）单独归一类。
            std::set<std::string> import_aliases;
            for (auto& s : m.body) {
                if (s->kind == StmtKind::Import) {
                    for (auto& al : static_cast<Import&>(*s).names) {
                        std::string bind = al.asname.empty() ? al.name : al.asname;
                        if (auto pos = bind.find('.'); pos != std::string::npos)
                            bind = bind.substr(0, pos);
                        if (bind != "*") import_aliases.insert(bind);
                    }
                    continue;
                }
                if (s->kind != StmtKind::ImportFrom) continue;
                auto& imf = static_cast<ImportFrom&>(*s);
                for (auto& al : imf.names) {
                    std::string bind = al.asname.empty() ? al.name : al.asname;
                    if (auto pos = bind.find('.'); pos != std::string::npos) bind = bind.substr(0, pos);
                    if (bind != "*") import_aliases.insert(bind);
                }
            }
            for (auto& [n, sym] : module_->vars) {
                if (sym.ty && (sym.ty->kind == TyKind::Func || sym.ty->kind == TyKind::Class)) continue;
                if (is_unknown(sym.ty) && !sym.annotated) {
                    if (import_aliases.count(n))
                        type_stat("import_alias", n);
                    else
                        type_stat("global_unknown", n);
                } else if (type_contains_unknown_elem(sym.ty)) {
                    type_stat("container_elem", n);
                }
            }
            for (auto& [cat, cnt] : type_stats_) {
                fprintf(stderr, "[type-stats] cat=%s count=%ld examples=", cat.c_str(), cnt);
                auto& ex = type_stats_examples_[cat];
                for (size_t i = 0; i < ex.size(); ++i)
                    fprintf(stderr, "%s%s", i ? "," : "", ex[i].c_str());
                fprintf(stderr, "\n");
            }
        }
    }

// 0.951（编译速度）：前向调用链的**按需函数体检查**。
//
// 背景：TypeChecker::check 是「整模块跑一遍 → collect_result_hints → 重建
// checker 再跑一遍」的定点迭代。若 f0 调用文本上更晚定义的 f1、f1 调 f2……
// 每轮只能把返回类型往前推**一格**，于是 rounds = 链长，每轮重跑整个模块
// → O(N²)。实测（N 个函数/方法的前向链，每翻一倍约 ×4）：
//     class 方法链 N=100/200/400/800 → 54/222/1024/5486 ms
// 同一份代码加 `-> int` 标注后 rounds=1，N=200 只要 8.7 ms。
//
// 修法：调用点发现被调函数**体还没检查过**时就地查。链在一次 DFS 内自底
// 向上解出，rounds 降到 1–2。
//
// 递归/互递归不会死循环：checked_bodies_ 在 funcdef_impl 进入函数体**之前**
// 就插入，所以「正在检查中」与「已完成」都被它挡住。
// 方法需要 owner 才能把 self 绑定对，用声明期记下的 decl_owners_。
void TypeChecker::ensure_body_checked(const FuncInfoPtr& fn) {
    if (!fn) return;
    // 0.952：**方法调用点传进来的是 `call_sig`，不是 `sig`**。
    //
    // `signature_defs_` 只登记了 `sig`（类骨架收集时），所以直接按 fn 查永远
    // 查不到 —— 这就是「函数链修好、方法链没修好」的分界线（实测 160k 次调用
    // 全部空转，36 Ir/次，一个函数体也没查）。`call_sig->outer` 指回活的 sig。
    auto sd = signature_defs_.find(fn.get());
    if (sd == signature_defs_.end() && fn->outer) sd = signature_defs_.find(fn->outer);
    if (sd == signature_defs_.end() || !sd->second) return;
    FunctionDef* fd = const_cast<FunctionDef*>(sd->second);
    auto oit = decl_owners_.find(fd);
    ClassInfoPtr owner = oit == decl_owners_.end() ? nullptr : oit->second;
    // **把活的 sig 的返回类型同步回 call_sig**：方法调用点的 check_args 读的是
    // `m->call_sig`（注册时的深拷贝），只在整类查完后才刷新。不回写的话即使
    // DFS 查出了返回类型，调用点读到的还是 null —— 白查，rounds 仍 N+1。
    auto sync_call_sig = [&] {
        if (!owner) return;
        for (auto& m : owner->methods) {
            if (m.def != fd || !m.call_sig || !m.sig || m.decorated) continue;
            m.call_sig->ret = m.sig->ret;
            m.call_sig->ret_known = m.sig->ret_known;
        }
    };
    if (checked_bodies_.count(fd)) {   // 已检查 / 正在检查
        sync_call_sig();
        return;
    }
    fn->sig_dirty = false;
    Scope* saved_cur = cur_;
    // **被调方必须在它自己的词法作用域里检查**：嵌套函数用定义时的父作用域，
    // 模块级函数/方法用 module_。用调用者作用域会让被调体查不到模块级名字。
    if (auto nit = nested_recheck_parent_.find(fd); nit != nested_recheck_parent_.end())
        cur_ = nit->second;
    else
        cur_ = module_;
    auto* saved_class = cur_class_;
    auto* saved_fn_def = cur_fn_def_;
    cur_class_ = owner.get();
    // **方法默认值/装饰器在类体命名空间求值**（Python 的 def 执行点语义）。
    //
    // `lookup` 的类体分支要求 `cur_fn_def_ == nullptr`（typecheck.cpp 的
    // `if (class_body_cls_ && !cur_fn_def_)`）。早期 DFS 是从**别的方法体**里进来的，
    // `cur_fn_def_` 还指着调用者，于是类体分支被跳过 → 类体属性查不到。实测
    // CPython 语料 `_zstdfile.py` 的 `def flush(self, mode=FLUSH_BLOCK)`（FLUSH_BLOCK
    // 是类体属性、定义在 def 之前）误报 `undefined name`。清空 cur_fn_def_ 即可，
    // **不用跳过默认值检查**（保留诊断覆盖）。
    if (owner) cur_fn_def_ = nullptr;
    // **深度计数器必须归零再进被调函数体**：ensure_body_checked 是在外层的
    // expr() 栈里被调用的，expr_depth_ 此时非零。不重置的话内层体的深度会
    // 在外层基础上累加，N=400 的前向调用链就被误报成「expression nested
    // too deeply」（typecheck 的上限是 800）。
    // 这类似于进入一个新函数体时的「从零开始数」。
    int saved_expr_depth = std::exchange(expr_depth_, 0);
    int saved_loop_depth = std::exchange(loop_depth_, 0);
    funcdef_impl(*fd, owner);
    sync_call_sig();   // 0.952：回写 call_sig（否则调用点仍读旧值）
    cur_fn_def_ = saved_fn_def;   // 0.952：回写 call_sig（否则调用点仍读旧值）
    expr_depth_ = saved_expr_depth;
    loop_depth_ = saved_loop_depth;
    cur_class_ = saved_class;
    cur_ = saved_cur;
}

void TypeChecker::recheck_synth_gen(const FuncInfoPtr& fn) {
    if (!fn || !fn->sig_dirty) return;
    for (auto* fd : func_defs_) {
        auto it = func_infos_.find(fd);
        if (it == func_infos_.end() || it->second != fn) continue;
        fn->sig_dirty = false;
        Scope* saved_cur = cur_;
        if (auto nit = nested_recheck_parent_.find(fd); nit != nested_recheck_parent_.end())
            cur_ = nit->second;
        auto oit = func_owners_.find(fd);
        auto owner = oit == func_owners_.end() ? nullptr : oit->second;
        auto* saved_class = cur_class_;
        cur_class_ = owner.get();
        funcdef_impl(*fd, owner);
        cur_class_ = saved_class;
        cur_ = saved_cur;
        return;
    }
}

std::vector<std::pair<std::string, std::string>> TypeChecker::top_symbols() const {
        std::vector<std::pair<std::string, std::string>> out;
        if (!module_) return out;
        for (auto& [name, sym] : module_->vars)
            out.emplace_back(name, type_name(sym.ty));
        std::ranges::sort(out, [](auto& a, auto& b) { return a.first < b.first; });
        return out;
    }

Symbol* TypeChecker::lookup(const std::string& name) {
        for (Scope* s = cur_; s; s = s->parent) {
            auto it = s->vars.find(name);
            if (it == s->vars.end()) continue;
            // 命中祖先函数作用域 = 闭包捕获。模块 / 推导式 / 类作用域
            // 的 fn_owner 是空的，不算捕获。
            if (cur_fn_def_ && s->fn_owner && s->fn_owner != cur_fn_def_)
                free_refs_[cur_fn_def_].insert(name);
            return &it->second;
        }
        // 0.569：类体作用域 —— 类体语句与方法默认值在类命名空间里求值
        //（class C: x = 5; y = x + 1）。放在作用域链**之后**：类体里也能看到
        // 外层函数的局部变量（闭包），那比类属性优先。
        if (class_body_cls_ && !cur_fn_def_) {
            if (auto pit = class_body_pre_.find(name);
                pit != class_body_pre_.end() && pit->second) {
                auto& slot = class_body_syms_[name];
                slot.ty = pit->second;
                slot.annotated = true;
                return &slot;
            }
            if (auto ait = class_body_attrs_.find(name);
                ait != class_body_attrs_.end() && ait->second) {
                auto& slot = class_body_syms_[name];
                slot.ty = ait->second;
                slot.annotated = true;
                return &slot;
            }
            for (auto& fld : class_body_cls_->fields) {
                if (fld.name != name || !fld.ty) continue;
                auto& slot = class_body_syms_[name];
                slot.ty = fld.ty;
                slot.annotated = true;
                return &slot;
            }
        }
        return nullptr;
    }

ModuleInfoPtr TypeChecker::lookup_module_alias(const std::string& name) const {
        for (Scope* s = cur_; s; s = s->parent) {
            // 普通变量可以遮蔽同名的模块别名（Python 里 import 也只是
            // 一次普通赋值）；先看 vars 再看 modules。
            if (s->vars.count(name)) return nullptr;
            auto it = s->modules.find(name);
            if (it != s->modules.end()) return it->second;
        }
        return nullptr;
    }

Scope* TypeChecker::assign_target_scope(const std::string& name) {
        if (cur_ == module_) return module_;
        if (global_decl_.count(name)) return module_;
        if (nonlocal_decl_.count(name)) {
            for (Scope* s = cur_fn_scope_ ? cur_fn_scope_->parent : cur_->parent; s; s = s->parent) {
                if (s->is_module) break;
                if (s->vars.count(name)) return s;
            }
            return cur_;  // 声明阶段已经报过「no binding」
        }
        return cur_;
    }

void TypeChecker::declare(const std::string& name, TypePtr ty, int line, int col, bool annotated) {
        deleted_names_.erase(name);  // 0.537：重新赋值即复活（保守版 del）
        // `x = None` 只是占位或清空，不是「这个槽位就是 None」。
        // 让它参与收窄会把 `loader_cls = None` 之前推出来的类型抹掉，
        // 也会把「先置 None、分支里再赋值」的代码判成 None 属性访问。
        bool assigning_none = ty && ty->kind == TyKind::None;
        Scope* sc = assign_target_scope(name);
        // 函数作用域内一个名字只允许一种标注类型，**块内的声明也算**：
        // Python 的名字是函数作用域，`if ...: c: str = ...` 与后面函数级的
        // `c: big = ...` 指的是同一个槽。只按当前作用域查 vars 会漏掉已经
        // 结束的块（块作用域是临时的），于是同一个名字被解释成两种类型，
        // 后续按旧类型检查 → `c == 0` 恒假这类静默错型。
        if (annotated && cur_fn_scope_ && ty && !assigning_none) {
            auto& seen = cur_fn_scope_->ann_seen;
            auto sit = seen.find(name);
            if (sit == seen.end()) {
                seen[name] = {ty, line};
            } else if (!assignable(sit->second.first, ty)) {
                err(line, col,
                    pa_format("cannot assign '{}' to '{}' variable '{}' "
                                "(annotated at line {})",
                                type_name(ty), type_name(sit->second.first), name,
                                sit->second.second),
                    "E2002");
                return;
            }
        }
        auto it = sc->vars.find(name);
        if (it != sc->vars.end()) {
            it->second.maybe_undefined = false;  // 0.721：赋值即已定值
            // R17：赋值即「占位已定型」，分支合并时可以参与 join 了。
            it->second.hoisted = false;
        }
        if (it == sc->vars.end()) {
            // 模块级 None 占位：函数体读它时，实际值取决于调用时机
            // （mimetypes 的 init() 就是通过 global 重新赋值），只能当 unknown
            if (assigning_none && sc->is_module) ty = t_unknown();
            sc->vars[name] = Symbol{std::move(ty), line, annotated, false};
            return;
        }
        // 同作用域重复赋值：类型必须保持一致
        Symbol& sym = it->second;
        if (annotated && !sym.annotated) {
            // 预扫描（hoist_scope_bindings）会先用「无标注」给模块级名字占位。
            // 真正的 `x: int = ...` 到这里才出现，必须把符号升级成有标注，
            // 否则后面 `x = "s"` 会走「无标注可改类型」的分支，静默变成 unknown。
            sym.ty = std::move(ty);
            sym.annotated = true;
            sym.dynamic = false;  // 显式标注优先于此前的动态退化
            return;
        }
        // 槽已被 for 的异构绑定退化成动态表示（见 stmt_for）：后续赋值
        // 不能再把槽收窄回具体类型，否则前面循环的存储点会按新类型做
        // 逐元素转换，而读取点仍按当时的元素类型解释（位模式错读）。
        if (sym.dynamic) return;
        // 0.952：**函数名被重新绑定成另一个函数时换签名**（Python 允许）。
        //
        // 装饰器脱糖（syntax/desugar.cpp）正是这个形态：
        //     __pyadamas$dec_N = deco
        //     def add(a, b): ...
        //     add = __pyadamas$dec_N(add)
        // 不换签名的话调用点按原签名装配实参 —— `@deco def add(a,b)` 之后
        // `add(9,9)` 把 9 当成 `*args` 列表指针，包装器解引用崩溃。
        //
        // 必须放在 `sym.annotated` 之前：模块级 def 会被 hoist 预扫描登记成
        // 有标注的符号，走下面那条分支只会报「cannot assign」。
        if (sym.from_def && sym.ty && sym.ty->kind == TyKind::Func && ty &&
            ty->kind == TyKind::Func && sym.ty->fn != ty->fn) {
            sym.ty = ty;
            return;
        }
        if (sym.annotated) {
            // 函数名被重新绑定成非函数的东西（协程对象、装饰器返回值）：
            // 继续按原签名检查只会误报，直接退化成 unknown
            if (sym.from_def && (!is_unknown(ty) && ty->kind != TyKind::Func)) {
                sym.ty = t_unknown();
                return;
            }
            // 给有标注的变量赋 None 当「清空」用，这是 Python 里的常见写法，
            // 真当成类型错误会大面积误杀；保持原类型，不收窄也不报错。
            // 空容器字面量重赋值（cur = {}）：洞按已有标注填。
            if (ty && ty_contains_hole(ty, 0)) fill_holes_recursive(ty, sym.ty, 0);
            // PYADAMAS_NARROW_FLOW：`if v is None:` 分支把标注 Optional 的槽
            // 窄化成 None，之后 `v = ...` 必须能把槽换成赋值的确定类型
            // （与下面 Optional 的规则同理；None 与 T 都是 8 字节槽，表示不变）。
            // 没有这条，`v: list[int] | None` + `if v is None: v = []` 会报
            // "cannot assign 'list[int]' to 'list[int] | None' variable"。
            if (!assigning_none && ty && sym.ty && sym.ty->kind == TyKind::None &&
                sym.ty.get() == t_none().get()) {
                sym.ty = ty;
                return;
            }
            // 0.498（窄化配套）：给 `T | None` 标注的变量赋一个确定值，槽里
            // 从此就是那个确定类型 —— 否则 `if x is None: x = 0` 之后分支合并
            // 把 Optional 又并回来，下一步 `x + 1` 误报 may be None。
            // 只对 Optional 生效：float 等其它标注的槽语义（裸 double vs 整数）
            // 不能因为这个改动漂移。
            if (!assigning_none && ty && sym.ty && sym.ty->kind == TyKind::Optional &&
                assignable(sym.ty, ty)) {
                sym.ty = ty;
                return;
            }
            if (!assigning_none && !assignable(sym.ty, ty))
                err(line, col,
                    pa_format("cannot assign '{}' to '{}' variable '{}'", type_name(ty),
                                type_name(sym.ty), name),
                    "E2002");
            return;
        }
        if (assigning_none) return;  // 保持已有类型，不清空也不收窄
        // PYADAMAS_NARROW_FALSY：假值守卫分支（`if not v:` / `if v:` 的 else）
        // 里 v 的类型保守地保持 T|None；分支内一旦赋值，槽里就是赋值的确切
        // 类型，直接换型 —— 否则下面的 join 又把 None 并回来，分支出口仍是
        // Optional（`if not v: v = [0]` 之后的 len(v) 继续误报 may be None）。
        if (!falsy_flow_.empty() && falsy_flow_.count(&sym) && ty) {
            sym.ty = ty;
            return;
        }
        // 模块级全局的「先定义后初始化」：_P = None if cond else 92 这类条件
        // 赋值会把类型并成 T | None，随后 a < _P 就被判成「可能为 None」而拒绝
        // （multiprocessing/util.py 的 _SUN_PATH_MAX）。模块级名字的值取决于模块
        // 代码跑到哪一步，已经有一处确定类型时不要把 None 并回来 —— 与上面
        // 「模块级 None 占位 → unknown」同一条口径。只对未标注的模块级名字生效：
        // x: int | None = ... 是显式语义，必须保留。
        if (sc->is_module && !sym.annotated && ty && ty->kind == TyKind::Optional &&
            ty->celem == CKind::None && ty->cdims.empty() && !ty->st && !assigning_none &&
            sym.ty && !is_unknown(sym.ty) && sym.ty->kind != TyKind::Optional &&
            sym.ty->kind != TyKind::None && !ty->sub.empty())
            ty = ty->sub[0];
        // 无标注变量按 Python 习惯可以改类型：x = None 只是占位，
        // x = [] 的元素类型待定。取公共上界；合不上就退化成 unknown，
        // 后续检查自动放行 —— 宁可漏报，不可误杀。
        if (sym.ty && sym.ty->kind == TyKind::None) { sym.ty = ty; return; }
        if (is_unknown(sym.ty)) { sym.ty = ty; return; }
        // 空容器字面量重赋值：洞按已推出的类型填（否则建表种类退化）。
        if (ty && ty_contains_hole(ty, 0)) fill_holes_recursive(ty, sym.ty, 0);
        // **未标注变量在 int 与 float 之间换表示 = 编译期报错**（0.951）。
        //
        // 为什么危险：float 在槽里是裸 double，int 是机器字。同一个未标注变量
        // 先存 int 再存 float（或反过来），槽被加宽成 double，但**加宽之前的
        // 读点**已按旧表示降级，读出来是位模式：
        //   x = 1; print(x); x = 1.5   → 4607182418800017408（double 1.0 位模式）
        //   while i < n（i 被加宽）    → int 与 double 比 → 死循环
        //   if x > 1（加宽后）         → ucomisd $1, %xmm0（立即数非法）→ 汇编失败
        //
        // 为什么不能只修读点：加宽在**写点**就不可逆 —— `x = 2**62+1; x = 1.5`
        // 会先把 2**62+1 转 double 丢低位。
        //
        // 为什么不做「表示回退」：那要按活跃区间给每个变量分配表示，等于把静态
        // 类型换成流敏感分析；而真实代码里这个形态基本都是笔误。
        //
        // 为什么不放宽（试过「读点行号」判据）：决定安全与否的是**读点的使用
        // 方式** —— `d < best` 的比较按 double 处理所以对，`print(x)` 按 int
        // 处理所以错 —— 静态区分不了，放宽只会让真错值漏网。
        //
        // 收窄条件：**两侧都必须是具体数值类型**。目标是 unknown 时安全 ——
        // unknown 槽本来就能容纳任何表示（CPython stdlib 里 `x = 1.5` 之后
        // `x = some_call()` 这种写法很常见，不能误杀）。
        // 已标注变量不受影响（`x: float = 1` 走显式转换），增量赋值也不受影响
        // （`x += 0.5` 由 stmt_aug_assign 专门处理）。
        if (sym.ty && ty) {
            bool float_mix = (sym.ty->kind == TyKind::Float) != (ty->kind == TyKind::Float);
            bool both_concrete = !is_unknown(sym.ty) && !is_unknown(ty);
            if (float_mix && both_concrete && !sym.annotated && !in_aug_assign_) {
                err(line, col,
                    pa_format("variable '{}' holds '{}', cannot rebind to '{}' "
                                "(an unannotated variable cannot switch between int and "
                                "float: the earlier reads keep the old representation; "
                                "annotate it, e.g. '{}: {} = ...')",
                                name, type_name(sym.ty), type_name(ty),
                                name, type_name(ty)));
                return;
            }
        }
        if (assignable(sym.ty, ty)) {
            // 来源 unknown 时不要死守旧类型：变量可能已经换了一种东西
            if (is_unknown(ty)) sym.ty = t_unknown();
            // 0.952：**函数名被重新绑定成另一个函数时换签名**。
            //
            // 两个 Func 类型互相 assignable，所以原来这里的 `return` 让符号
            // 一直保留**原**签名。而装饰器脱糖（syntax/desugar.cpp）正是这个形态：
            //     __pyadamas$dec_N = deco
            //     def add(a, b): ...
            //     add = __pyadamas$dec_N(add)
            // 不换签名的话，调用点按原签名装配实参 —— `@deco def add(a,b)` 之后
            // `add(9,9)` 会把 9 当成 `*args` 列表的指针，包装器解引用崩溃。
            else if (ty->kind == TyKind::Func &&
                     (sym.ty->kind != TyKind::Func || sym.ty->fn != ty->fn))
                sym.ty = ty;
            return;
        }
        sym.ty = join(sym.ty, ty);
    }

void TypeChecker::collect_toplevel(std::vector<StmtPtr>& body) {
        for (auto& s : body) {
            if (auto* f = dynamic_cast<FunctionDef*>(s.get())) {
                ++n_func;
                // 装饰器的返回值是装饰器决定的，静态上无从知道；
                // 把名字登记成 unknown，避免把 `@special_form def Union` 之后
                // 的 Union[...] 误报成「函数不可下标」。
                if (!f->decorators.empty()) {
                    module_->vars[f->name] = Symbol{t_unknown(), f->line, true, false};
                    continue;
                }
                auto info = build_sig(*f);
                signature_defs_[info.get()] = f;
                auto t = new_ty(TyKind::Func);
                t->fn = info;
                module_->vars[f->name] = Symbol{t, f->line, true, false};
            } else if (auto* c = dynamic_cast<ClassDef*>(s.get())) {
                // 类骨架先登记：函数签名（返回标注、形参标注）可能引用
                // 类名，而签名是在 collect_toplevel 里一次性建好的。
                // 字段与方法由后面的 classdef 填进同一个对象。
                class_obj_names_.insert(c->name);
                if (!classes_.count(c->name)) {
                    auto cls = std::make_shared<ClassInfo>();
                    cls->name = c->name;
                    // R31：骨架阶段就登记 AST 类定义，字段定型 hints 的重映射
                    // 在类体检查前就能按 ClassDef 身份找到目标 ClassInfo。
                    cls->def = c;
                    class_by_def_[c] = cls.get();
                    classes_[c->name] = cls;
                    module_->vars[c->name] = Symbol{mk_class(cls.get()), c->line, true, false};
                }
            } else if (auto* st = dynamic_cast<StructDef*>(s.get())) {
                // struct 的字段只有 int/float/bool，布局不依赖其它声明，
                // 这里一次算完，函数签名里就能用 `p: Point`。
                build_struct(*st);
            } else if (auto* a = dynamic_cast<Assign*>(s.get())) {
                // 模块级字面量常量要**按源码顺序**先记下来：函数签名在
                // collect_toplevel 里就建好了，默认参数 `x: int = K` 需要
                // K 在定义点之前的值折叠成可跨模块表示的字面量。
                if (a->targets.size() == 1)
                    if (auto* tn = dynamic_cast<Name*>(a->targets[0].get()))
                        note_module_literal_assign(tn->id, a->value.get());
            } else if (auto* aa = dynamic_cast<AnnAssign*>(s.get())) {
                if (auto* tn = dynamic_cast<Name*>(aa->target.get()))
                    note_module_literal_assign(tn->id, aa->value.get());
            } else if (auto* ag = dynamic_cast<AugAssign*>(s.get())) {
                if (auto* tn = dynamic_cast<Name*>(ag->target.get()))
                    forget_module_const(tn->id);
            }
        }
    }

// 函数体里写 `global x` 就是在模块作用域造名字（turtledemo/colormixer.py
// 的 screen 就是 main() 里 global 出来的）。函数体按文本顺序检查，
// 早于该函数定义的其他函数读 x 时必须已经能查到，所以先整体扫一遍。
// 归一化未填的「类型洞」：函数/模块类型检查完成后，作用域里仍是 fresh_hole
// 的符号类型要变回全局 unknown 单例。
//
// 洞只是**推断期**的待填占位；剩下没填上的洞如果留到 lowering，会被当成
// 「已知的 Unknown 类型」——codegen 的 unknown 动态分派只认 t_unknown() 单例
// （stdlib/hmac.py 的 `h = hashlib.md5(...)` 两分支各赋值一次，merge 后停在
// 洞上，`h.digest()` 就报「method not supported」）。
void TypeChecker::type_stat(const std::string& cat, const std::string& example) {
    if (!type_stats_on_) return;
    type_stats_[cat] += 1;
    auto& v = type_stats_examples_[cat];
    if (v.size() < 6) v.push_back(example);
}

bool type_contains_unknown_elem(const TypePtr& t) {
    if (!t || t->kind == TyKind::Unknown) return false;
    switch (t->kind) {
        case TyKind::List:
        case TyKind::Set:
        case TyKind::Tuple:
        case TyKind::Generator:
        case TyKind::Coroutine:
        case TyKind::AsyncGenerator:
        case TyKind::Dict:
            break;
        default:
            return false;
    }
    for (auto& sub : t->sub)
        if (is_unknown(sub) || type_contains_unknown_elem(sub)) return true;
    return false;
}

void normalize_type_holes(TypePtr& t, int depth) {
    if (!t || depth > 6) return;
    if (t->kind == TyKind::Unknown) {
        if (t.get() != t_unknown().get()) t = t_unknown();
        return;
    }
    for (auto& sub : t->sub) normalize_type_holes(sub, depth + 1);
}

void TypeChecker::hoist_global_decls(std::vector<StmtPtr>& body) {
        for (auto& s : body) {
            switch (s->kind) {
                case StmtKind::Global:
                    for (auto& n : static_cast<Global&>(*s).names)
                        module_->vars.try_emplace(n, Symbol{t_unknown(), s->line, false, false});
                    break;
                case StmtKind::FunctionDef:
                case StmtKind::ClassDef: {
                    auto& b = s->kind == StmtKind::FunctionDef
                                  ? static_cast<FunctionDef&>(*s).body
                                  : static_cast<ClassDef&>(*s).body;
                    hoist_global_decls(b);
                    break;
                }
                case StmtKind::If: {
                    auto& f = static_cast<If&>(*s);
                    for (auto& br : f.branches) hoist_global_decls(br.body);
                    hoist_global_decls(f.orelse);
                    break;
                }
                case StmtKind::While: {
                    auto& w = static_cast<While&>(*s);
                    hoist_global_decls(w.body);
                    hoist_global_decls(w.orelse);
                    break;
                }
                case StmtKind::For: {
                    auto& f = static_cast<For&>(*s);
                    hoist_global_decls(f.body);
                    hoist_global_decls(f.orelse);
                    break;
                }
                case StmtKind::Try: {
                    auto& t = static_cast<Try&>(*s);
                    hoist_global_decls(t.body);
                    for (auto& h : t.handlers) hoist_global_decls(h.body);
                    hoist_global_decls(t.orelse);
                    hoist_global_decls(t.finalbody);
                    break;
                }
                case StmtKind::With: {
                    hoist_global_decls(static_cast<With&>(*s).body);
                    break;
                }
                default: break;
            }
        }
    }

// Func 签名相等（common/type.h 里 type_eq 的 Func 分支）：需要 FuncInfo 完整
// 定义，故实现留在类型检查层。
bool type_eq_func_sig(const TypePtr& a, const TypePtr& b) {
    if (!a->fn || !b->fn) return a->fn == b->fn;
    if (a->fn->pos.size() != b->fn->pos.size() ||
        a->fn->kwonly.size() != b->fn->kwonly.size())
        return false;
    for (size_t i = 0; i < a->fn->pos.size(); ++i)
        if (!type_eq(a->fn->pos[i].ty, b->fn->pos[i].ty)) return false;
    for (size_t i = 0; i < a->fn->kwonly.size(); ++i)
        if (!type_eq(a->fn->kwonly[i].ty, b->fn->kwonly[i].ty)) return false;
    return type_eq(a->fn->ret, b->fn->ret);
}

}  // namespace pyadamas
