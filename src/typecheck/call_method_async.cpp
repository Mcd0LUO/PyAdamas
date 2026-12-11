// call_method_async.cpp —— method_call 的接收者族拆分（R38b 从 typecheck/call_method.cpp 拆出）
//
// 纯代码搬移（行为零变化）：原来 1080 行的 TypeChecker::method_call 按接收者族
// 拆成 class/async/seq/native/native2 五段，本文件承载其中一段。拆分动机是
// 单 TU 的 -O2 per-function 成本随文件规模增长；各族 TyKind 互斥，语义等价。

#include "typecheck/typecheck.h"

#include "common/pa_format.h"

namespace pyadamas {

TypePtr TypeChecker::method_call_async_(const TypePtr& recv, const std::string& name,
                                        Call& c, std::vector<TypePtr>& a) {
    auto argc = [&](size_t lo, size_t hi) {
        if (a.size() < lo || a.size() > hi) {
            err(c.line, c.col,
                pa_format("'{}.{}' expects {} argument{}, got {}", type_name(recv), name,
                          lo == hi ? std::to_string(lo) : pa_format("{}..{}", lo, hi),
                          hi == 1 ? "" : "s", a.size()), "E2003");
        }
    };
    auto elem = [&]() { return recv->sub.empty() ? t_unknown() : recv->sub[0]; };
        if (recv->kind == TyKind::Generator) {
            if (name == "send") {
                argc(1, 1);
                // Generator[Y, S, R] 标注了 send 值类型时按 S 检查；
                // 返回的仍是下一次 yield 的值（Y）。
                TypePtr st = recv->sub.size() > 1 ? recv->sub[1] : nullptr;
                if (st && !is_unknown(st) && a.size() == 1 && a[0] && !is_unknown(a[0]) &&
                    !assignable(st, a[0]))
                    err(c.line, c.col,
                        pa_format("send() expects {}, got {}", type_name(st), type_name(a[0])));
                return elem();
            }
            if (name == "throw") {
                argc(1, 1);
                TypePtr a0t = a.empty() ? nullptr : a[0];
                if (a0t && a0t->kind == TyKind::ClassObj && !a0t->sub.empty()) a0t = a0t->sub[0];
                // 异常类（内置或自定义）等价于无消息实例。
                bool exc_class = a0t && a0t->kind == TyKind::Class &&
                                 a0t->cls && a0t->cls->is_exception_class;
                if (a0t && !is_unknown(a0t) &&
                    a0t->kind != TyKind::Exception && !exc_class)
                    err(c.line, c.col, "throw() expects an exception instance");
                return t_unknown();
            }
            if (name == "__next__" || name == "close") {
                argc(0, 0);
                return name == "close" ? t_none() : elem();
            }
            err(c.line, c.col, pa_format("'generator' object has no method '{}'", name));
            return t_unknown();
        }

        if (recv->kind == TyKind::AsyncGenerator) {
            TypePtr et = elem();
            if (name == "asend") {
                argc(1, 1);
                return mk_coroutine(et);
            }
            if (name == "athrow") {
                argc(1, 1);
                TypePtr a0t = a.empty() ? nullptr : a[0];
                if (a0t && a0t->kind == TyKind::ClassObj && !a0t->sub.empty()) a0t = a0t->sub[0];
                // 异常类（内置或自定义）等价于无消息实例。
                bool exc_class = a.size() == 1 && a0t && a0t->kind == TyKind::Class &&
                                 a0t->cls && a0t->cls->is_exception_class;
                if (a.size() == 1 && a0t && !is_unknown(a0t) &&
                    a0t->kind != TyKind::Exception && !exc_class)
                    err(c.line, c.col, "athrow() expects an exception instance");
                return mk_coroutine(et);
            }
            if (name == "__anext__") {
                argc(0, 0);
                return mk_coroutine(et);
            }
            if (name == "aclose") {
                argc(0, 0);
                return mk_coroutine(t_none());
            }
            err(c.line, c.col,
                pa_format("'async generator' object has no method '{}'", name));
            return t_unknown();
        }

        if (recv->kind == TyKind::Task) {
            if (name == "done" || name == "cancel" || name == "cancelled") {
                argc(0, 0);
                return t_bool();
            }
            if (name == "result") {
                argc(0, 0);
                return elem();
            }
            if (name == "exception") {
                argc(0, 0);
                return mk_optional(mk_exception("Exception"));
            }
            err(c.line, c.col, pa_format("'task' object has no method '{}'", name));
            return t_unknown();
        }

        if (recv->kind == TyKind::Future) {
            if (name == "done" || name == "cancel" || name == "cancelled") {
                argc(0, 0);
                return t_bool();
            }
            if (name == "set_result") {
                argc(1, 1);
                return t_none();
            }
            if (name == "set_exception") {
                argc(1, 1);
                if (a.size() == 1 && !is_unknown(a[0]) && a[0]->kind != TyKind::Str &&
                    a[0]->kind != TyKind::Exception)
                    err(c.line, c.col,
                        "set_exception() expects an exception instance or message string");
                return t_none();
            }
            if (name == "add_done_callback") {
                argc(1, 1);
                if (a.size() == 1 && !is_unknown(a[0]) && a[0]->kind != TyKind::Func)
                    err(c.line, c.col,
                        "add_done_callback() expects a function taking the future");
                return t_none();
            }
            if (name == "result") {
                argc(0, 0);
                return elem();
            }
            if (name == "exception") {
                argc(0, 0);
                return mk_optional(mk_exception("Exception"));
            }
            err(c.line, c.col, pa_format("'future' object has no method '{}'", name));
            return t_unknown();
        }

        if (recv->kind == TyKind::Chan) {
            if (name == "send") {
                argc(1, 1);
                TypePtr et = elem();
                if (a.size() == 1 && a[0] && !is_unknown(a[0]) && !is_unknown(et) &&
                    !assignable(et, a[0]))
                    err(c.line, c.col,
                        pa_format("send() expects {}, got {}", type_name(et), type_name(a[0])));
                return t_none();
            }
            if (name == "recv") {
                argc(0, 0);
                return elem();
            }
            err(c.line, c.col, pa_format("'chan' object has no method '{}'", name));
            return t_unknown();
        }

        if (recv->kind == TyKind::AsyncEvent) {
            if (name == "wait") {
                argc(0, 0);
                return mk_future(t_bool());
            }
            if (name == "set") {
                argc(0, 0);
                return t_none();
            }
            if (name == "is_set") {
                argc(0, 0);
                return t_bool();
            }
            err(c.line, c.col, pa_format("'asyncio.Event' has no method '{}'", name));
            return t_unknown();
        }

        if (recv->kind == TyKind::AsyncLock) {
            if (name == "acquire") {
                argc(0, 0);
                return mk_future(t_bool());
            }
            if (name == "release") {
                argc(0, 0);
                return t_none();
            }
            if (name == "locked") {
                argc(0, 0);
                return t_bool();
            }
            err(c.line, c.col, pa_format("'asyncio.Lock' has no method '{}'", name));
            return t_unknown();
        }

        if (recv->kind == TyKind::AsyncQueue) {
            if (name == "put") {
                argc(1, 1);
                return mk_future(t_none());
            }
            if (name == "get") {
                argc(0, 0);
                return mk_future(elem());
            }
            if (name == "qsize") {
                argc(0, 0);
                return t_int();
            }
            if (name == "empty") {
                argc(0, 0);
                return t_bool();
            }
            if (name == "full") {
                argc(0, 0);
                return t_bool();
            }
            if (name == "join") {
                argc(0, 0);
                return mk_future(t_none());
            }
            if (name == "task_done") {
                argc(0, 0);
                return t_none();
            }
            if (name == "put_nowait") {
                argc(1, 1);
                return t_none();
            }
            if (name == "get_nowait") {
                argc(0, 0);
                return elem();
            }
            err(c.line, c.col, pa_format("'asyncio.Queue' has no method '{}'", name));
            return t_unknown();
        }

        if (recv->kind == TyKind::AsyncTimeout) {
            if (name == "expired") {
                argc(0, 0);
                return t_bool();
            }
            err(c.line, c.col, pa_format("'asyncio.Timeout' has no method '{}'", name));
            return t_unknown();
        }

        if (recv->kind == TyKind::AsyncSemaphore) {
            if (name == "acquire") {
                argc(0, 0);
                return mk_future(t_bool());
            }
            if (name == "release") {
                argc(0, 0);
                return t_none();
            }
            if (name == "locked") {
                argc(0, 0);
                return t_bool();
            }
            err(c.line, c.col,
                pa_format("'asyncio.Semaphore' has no method '{}'", name));
            return t_unknown();
        }

        if (recv->kind == TyKind::AsyncTaskGroup) {
            if (name == "create_task") {
                argc(1, 1);
                if (a.size() == 1 && !is_unknown(a[0]) && a[0]->kind != TyKind::Coroutine)
                    err(c.line, c.col,
                        pa_format("TaskGroup.create_task() expects a coroutine, got '{}'",
                                    type_name(a[0])));
                return mk_task(t_unknown());
            }
            err(c.line, c.col,
                pa_format("'asyncio.TaskGroup' has no method '{}'", name));
            return t_unknown();
        }
        return nullptr;
}

}  // namespace pyadamas
