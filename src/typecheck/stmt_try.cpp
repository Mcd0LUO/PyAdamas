// typecheck/stmt_forms.cpp —— stmt 按语句形态拆分
#include "typecheck/typecheck.h"

#include <algorithm>
#include <filesystem>
#include <set>

#include "model/module_info.h"
#include "common/pa_format.h"
#include <optional>
#include <unordered_map>
#include <climits>

namespace pyadamas {

// stmt_try.cpp —— try/with/raise/assert/delete 语句检查（0.808 从 stmt_forms.cpp 拆出）

// R15/R16（PYADAMAS_EXPORT_INFER，**默认开**）：导出面类型推导总开关。
// 默认开；=0 回退到改动前行为（诊断与生成码回到改动前，见 typecheck.h）。
//
// R15 曾因 `weakref_weakset.py`/`weakref_weakvaluedict.py` 默认开时段错误
// 改成 opt-in。R16 定位到根因：带洞字段读隔离（expr_attr.cpp clone_holey）
// 对**定义类自身检查期**的读也做了全量克隆，导致 WeakSet._purge 里
// `for r in self._refs` 的元素类型收不到后面 add() 的 append(ref(...)) 的
// 细化，r 停在带洞 unknown，`r()` 退化成泛化间接调用（call *(%r11)）→
// 运行期跳非可执行地址。修法：隔离只用于「定义类检查期结束之后」的读，
// 检查期内保持共享别名让同类方法间推断收敛（详见 expr_attr.cpp）。
// 修复后 =1：weakref 两例（普通 + ASan）、全量 suite、difftest O0/O2 均绿，
// 12 基准/realistic asm 与 =0 逐字节相同。
bool export_infer_enabled() {
    static const bool on = [] {
        const char* v = std::getenv("PYADAMAS_EXPORT_INFER");
        return v == nullptr || (v[0] != '\0' && std::string_view(v) != "0");
    }();
    return on;
}

void TypeChecker::stmt_try(Try& t) {
        // 异常可能在任何一条语句上抛出，所以 except 分支看到的变量
        // 类型是「try 入口」与「try 结束时」的公共上界。
        // 不做这个回滚，`v = int(v)` 之后的 `except: v.replace(...)`
        // 会被当成 int 调 str 方法。
        auto snapshot = cur_->vars;
        stmts_block(t.body);
        // R15：try 正常出口的状态。handler 检查要把作用域回滚成
        // 「入口 ∪ try 结束」上界，**这个回滚不能泄漏到 try 之后** ——
        // 否则 `try: v = open(p).read() / except OSError: return 1` 之后
        // v 被并成 unknown（tools 语料里导出函数的参数/返回类型由此
        // 一路退化成 unknown）。改为：每个 handler 从 try 正常出口出发
        // 回滚；handler 出口单独记录，try 之后只并入**会落到之后**的
        // （非终止）handler，终止型 handler（return/raise/break/continue）
        // 不参与。try 体内赋的值因此能保留下来。
        const bool infer = export_infer_enabled();
        auto try_end = cur_->vars;
        std::vector<decltype(cur_->vars)> handler_exits;
        std::vector<bool> handler_falls;
        for (auto& h : t.handlers) {
            if (h.type) expr(*h.type);
            if (infer) cur_->vars = try_end;
            for (auto& [name, sym] : cur_->vars) {
                if (sym.annotated) continue;
                auto it = snapshot.find(name);
                if (it == snapshot.end()) continue;
                if (type_eq(sym.ty, it->second.ty)) continue;
                sym.ty = join(sym.ty, it->second.ty);
            }
            if (!h.name.empty()) {
                // as e 绑定异常值对象。富异常类（有字段/方法）绑定成真实例，
                // 字段/方法走普通类访问；pass-only 或内置异常仍是 Exception 值。
                //
                // except (A, B) as e：逐个解析分支，**全部解析成同一个类型**时
                // 用它（`except (MyErr, MyErr)` 这类实际是同一个类的写法），
                // 否则退到 Exception 基类 —— 多类型的方法面是交集，静态上不
                // 硬造 union（见 docs/frontend-gaps.md）。
                auto resolve_exc = [&](Expr* e) -> TypePtr {
                    if (!e || e->kind != ExprKind::Name) return nullptr;
                    auto& hn = static_cast<Name&>(*e);
                    if (is_exception_name(hn.id)) return mk_exception(hn.id);
                    if (auto* sym = lookup(hn.id);
                        sym && sym->ty && sym->ty->kind == TyKind::Class && sym->ty->cls &&
                        sym->ty->cls->is_exception_class)
                        return sym->ty->cls->is_rich_exception ? mk_class(sym->ty->cls)
                                                               : mk_exception(sym->ty->cls->name);
                    return nullptr;
                };
                TypePtr et = mk_exception("Exception");
                if (h.type && h.type->kind == ExprKind::Tuple) {
                    TypePtr acc = nullptr;
                    bool same = true;
                    for (auto& el : static_cast<TupleExpr&>(*h.type).elts) {
                        TypePtr one = resolve_exc(el.get());
                        if (!one) {
                            same = false;
                            break;
                        }
                        if (!acc)
                            acc = one;
                        else if (!type_eq(acc, one))
                            same = false;
                    }
                    if (acc && same) et = acc;
                } else if (auto one = resolve_exc(h.type.get())) {
                    et = one;
                }
                auto sc = std::make_unique<Scope>();
                sc->parent = cur_;
                cur_ = sc.get();
                pool_.push_back(std::move(sc));
                cur_->vars[h.name] = Symbol{et, t.line, false, false};
                stmts_block(h.body);
                // Python 是**函数级作用域**：handler 体里绑定的名字（除 as e 外）
                // 属于函数作用域，必须回写到父作用域。只建临时作用域放 e 会让
                // `x = str(e)` 在子作用域里造一个同名新符号，外层 x 保持旧类型；
                // 降级按名字写同一个槽，print 却按旧类型解释新值（实测：int 槽
                // 存 str 指针，打印出一串数字而不是异常消息）。
                for (auto& [nm, sym] : cur_->vars) {
                    if (nm == h.name) continue;
                    auto pit = cur_->parent->vars.find(nm);
                    if (pit == cur_->parent->vars.end())
                        cur_->parent->vars[nm] = sym;
                    else
                        pit->second = sym;
                }
                cur_ = cur_->parent;
            } else {
                stmts_block(h.body);
            }
            if (infer) {
                handler_falls.push_back(!block_exits(h.body));
                handler_exits.push_back(cur_->vars);
            }
        }
        if (infer) cur_->vars = try_end;
        stmts_block(t.orelse);
        if (infer) {
            // orelse 只在 try 正常完成时执行；try 之后的状态 = orelse 出口
            // ∪ 非终止 handler 的出口。
            for (size_t i = 0; i < handler_exits.size(); ++i) {
                if (!handler_falls[i]) continue;
                for (auto& [name, sym] : handler_exits[i]) {
                    if (sym.annotated) continue;
                    auto it = cur_->vars.find(name);
                    if (it == cur_->vars.end() || it->second.annotated) continue;
                    if (type_eq(it->second.ty, sym.ty)) continue;
                    it->second.ty = join(it->second.ty, sym.ty);
                }
            }
        }
        stmts_block(t.finalbody);
        return;
    }

void TypeChecker::stmt_with(With& w) {
        for (auto& item : w.items) {
            auto t = expr(*item.context);
            // `with Ctx() as c` 的 c 是 __enter__ 的返回值；能查到
            // 方法签名就用它，查不到退回 unknown（with 本身不检查协议）。
            TypePtr vt = t_unknown();
            TypePtr ct = t;
            if (ct && ct->kind == TyKind::Optional && !ct->sub.empty()) ct = ct->sub[0];
            if (ct && ct->kind == TyKind::Class && ct->cls) {
                const char* enter = w.is_async ? "__aenter__" : "__enter__";
                if (auto* m = ct->cls->method(enter); m && m->call_sig && m->call_sig->ret) {
                    vt = m->call_sig->ret;
                    // 装饰后的方法调用的是类属性里的包装函数，
                    // 绑定值按包装函数的返回类型算。
                    if (m->decorated && m->decorated_ty &&
                        m->decorated_ty->kind == TyKind::Func && m->decorated_ty->fn &&
                        m->decorated_ty->fn->ret)
                        vt = m->decorated_ty->fn->ret;
                }
                if (w.is_async) {
                    // 异步上下文管理器：__aenter__/__aexit__ 必须
                    // 是 async def，绑定的是 await 之后的结果。
                    auto* ex = ct->cls->method("__aexit__");
                    if (!vt || vt->kind != TyKind::Coroutine)
                        err(item.context->line, item.context->col,
                            pa_format("'{}' does not define async __aenter__",
                                        ct->cls->name));
                    else
                        vt = vt->sub.empty() ? t_unknown() : vt->sub[0];
                    if (!ex || !ex->call_sig || !ex->call_sig->ret ||
                        ex->call_sig->ret->kind != TyKind::Coroutine)
                        err(item.context->line, item.context->col,
                            pa_format("'{}' does not define async __aexit__",
                                        ct->cls->name));
                }
            } else if (w.is_async && ct && ct->kind == TyKind::AsyncLock) {
                // 内置 Lock 的 __aenter__ 就是 await acquire()。
                vt = t_bool();
            } else if (w.is_async && ct && ct->kind == TyKind::AsyncEvent) {
                vt = t_bool();
            } else if (w.is_async && ct && ct->kind == TyKind::AsyncSemaphore) {
                vt = t_bool();
            } else if (w.is_async && ct && ct->kind == TyKind::AsyncTimeout) {
                vt = t_none();
            } else if (w.is_async && ct && ct->kind == TyKind::AsyncTaskGroup) {
                // __aenter__ 返回 TaskGroup 自身，as tg 绑定的是管理器。
                vt = ct;
            } else if (ct && ct->kind == TyKind::File) {
                // with open(...) as f：f 就是文件对象本身。
                vt = ct;
            } else if (w.is_async) {
                // 目标类型未知/跨模块（timeouts.timeout 等）或类实例的
                // __aenter__ 在别处定义：conservative 放过。
                if (ct && ct->kind != TyKind::Unknown && ct->kind == TyKind::Class &&
                    ct->cls && !ct->cls->is_open() && !imported_base_in_mro(ct->cls))
                    err(item.context->line, item.context->col,
                        "async with requires a class instance with async "
                        "__aenter__/__aexit__");
            }
            if (item.optional_vars)
                assign(*item.optional_vars, vt, w.line, w.col);
        }
        stmts_block(w.body);
        return;
    }

void TypeChecker::stmt_raise(Raise& r) {
        if (r.exc) expr(*r.exc);
        if (r.cause) {
            auto ct = expr(*r.cause);
            // 自定义异常类（pass-only）的实例在类型系统里是 Class（实例按
            // 普通类建模），运行期降级成扁平异常值。直接当 cause 时按
            // 异常子类放行；富异常实例没有扁平值表示，仍只接受 Exception。
            bool flat_exc = ct && ct->kind == TyKind::Class && ct->cls &&
                            ct->cls->is_exception_class && !ct->cls->is_rich_exception;
            if (!is_unknown(ct) && ct->kind != TyKind::None &&
                ct->kind != TyKind::Exception && !flat_exc)
                err(r.cause->line, r.cause->col,
                    "raise from requires an exception or None");
        }
        return;
    }

void TypeChecker::stmt_assert(Assert& a) {
        expr(*a.test);
        if (a.msg) expr(*a.msg);
        // `assert x is not None` 之后 x 一定非 None（0.498）。作用域是**余下的语句**，
        // 所以窄化必须登记到当前语句序列的恢复点集合：0.679 之前它不登记，
        // 靠「外层 if 分支的 restore_types 快照」兜着——但只有 if 有快照，
        // while/for/with/try 的体没有，于是循环体一次都不执行时窄化仍泄漏到块之后，
        // `return x.m()` 会把 None 当类指针解引用（实测段错误）。
        Narrowing n = narrow_on(*a.test, true);
        if (narrow_sink_ && (n.sym || !n.akey.empty())) narrow_sink_->push_back(n);
        return;
    }

void TypeChecker::stmt_delete(Delete& a) {
        for (auto& t : a.targets) {
            expr(*t);
            // 0.537（保守版）：只记名字目标；同一 statements 序列内后续读到时报错。
            if (t && t->kind == ExprKind::Name) deleted_names_.insert(static_cast<Name&>(*t).id);
        }
        return;
    }

}  // namespace pyadamas
