// typecheck/call_method.cpp —— 方法表与 method_call
#include "typecheck/typecheck.h"
#include <cstdio>
#include <optional>

#include "common/ast.h"
#include "model/module_info.h"

#include "cimport/native_sigs.h"
#include "common/pa_format.h"
#include <unordered_set>

namespace pyadamas {

TypePtr TypeChecker::method_call(TypePtr recv, const std::string& name, Call& c,
                                 bool self_recv) {
        // Optional[Class] 上的方法：内层类的方法表是确定的，运行时有
        // None 检查兜底，静态上直接按内层查，避免收窄不到位就误杀。
        // 0.557：Optional[T] 上的方法 —— 只要内层类型有这个方法就按内层查（原来是
        // 只放行 Class / Match）。运行期有 guard_not_none 兜底，静态上收窄不到位不该误杀。
        if (recv && recv->kind == TyKind::Optional && !recv->sub.empty() && recv->sub[0] &&
            has_method(recv->sub[0], name))
            recv = recv->sub[0];
        // 0.557：联合接收者（`dict[str, int] | None` 这类）。类型收窄做不到逐条路径成立，
        // 运行期对 None 有 guard_not_none 兜底；静态上挑**能接住这个方法**的成员来查，
        // 避免「本身就是 Optional」的代码被误杀（标准库基线里 5 个文件是这类）。
        // 多命中时取第一个：方法的返回类型可能不精确，但不会误报。
        if (recv && recv->kind == TyKind::Unknown && !recv->sub.empty()) {
            TypePtr pick;
            int hits = 0;
            int classes = 0;   // 非 None 的成员数
            for (auto& m : recv->sub) {
                if (!m) continue;
                if (m->kind == TyKind::None) continue;
                ++classes;
                if (has_method(m, name)) { pick = m; ++hits; }
            }
            // 0.678：**只有「其余成员是 None」的 Optional 形态**才能按命中者查——
            // 那里运行期有 guard_not_none 兜底。真·多类联合（`C | D`）里若 D 没有该方法，
            // 选 C 会让降级层直接发 `call C.m(x)`（无 tag 守卫），D 的实例会读错字段甚至越界。
            // 所以要求**所有非 None 成员都有**才选；否则不选（下面按 unknown 处理，
            // codegen 会明确报「不支持」而不是静默错值）。
            if (hits >= 1 && hits == classes) recv = pick;
        }
        std::vector<TypePtr> a;
        for (auto& arg : c.args) a.push_back(expr(*arg));
        for (auto& kw : c.keywords) expr(*kw.value);
        // C3（0.534）：complex.conjugate() -> complex（无参数）。
        if (recv && recv->kind == TyKind::Complex && name == "conjugate") {
            if (!a.empty() || !c.keywords.empty()) {
                err(c.line, c.col, "conjugate() takes no arguments", "E2003");
                return t_complex();
            }
            return t_complex();
        }

        auto argc = [&](size_t lo, size_t hi) {
            if (a.size() < lo || a.size() > hi) {
                err(c.line, c.col,
                    pa_format("'{}.{}' expects {} argument{}, got {}", type_name(recv), name,
                                lo == hi ? std::to_string(lo) : pa_format("{}..{}", lo, hi),
                                hi == 1 ? "" : "s", a.size()), "E2003");
            }
        };
        auto elem = [&]() { return recv->sub.empty() ? t_unknown() : recv->sub[0]; };

        // R19：str/bytes 的 startswith/endswith 接受元组形态（CPython：
        // s.startswith(("a", "b"))）。元组元素必须是串/字节串；unknown 元素在
        // 降级层会把未知机器字按 PyAdamasStr* 解引用 —— 静态证明不了就显式
        // 拒绝（消息要求先标注），不做运行期猜测。
        auto check_affix_tuple = [&](const TypePtr& t, const char* kind_name) {
            if (!t || t->kind != TyKind::Tuple) return;
            for (auto& e : t->sub) {
                if (!e || e->kind == TyKind::Unknown) {
                    err(c.line, c.col,
                        pa_format("{}.{}() tuple elements must be {} (element type is "
                                    "'unknown'; annotate the tuple first)",
                                    kind_name, name, kind_name));
                    return;
                }
                if (e->kind != TyKind::Str && e->kind != TyKind::Bytes) {
                    err(c.line, c.col,
                        pa_format("{}.{}() tuple elements must be {}, got '{}'", kind_name,
                                    name, kind_name, type_name(e)));
                    return;
                }
            }
        };

        if (recv->kind == TyKind::Class) {
            if (!recv->cls) return t_unknown();
            // 骨架（还没看到类体）才放宽；本类方法体里成员表是齐的
            if (!recv->cls->complete && recv->cls != cur_class_) return t_unknown();
            auto* m = recv->cls->method(name);
            // 0.536：装饰器链的结果是**类属性**（运行期闭包值），接口里不导出。
            // 以前跨模块调用按 vtable 走空槽直接段错误；现在在 check 阶段就报清楚
            // （temp-proj/DECORATORS.md 的 J2）。
            if (m && m->decorated && recv->cls->imported()) {
                err(c.line, c.col,
                    pa_format("decorated method '{}' of imported class '{}' is not available "
                                "across modules; call it inside its own module or drop the decorator",
                                name, recv->cls->name));
                return t_unknown();
            }
            if (!m) {
                // P5（dynattr）：CPython 动态属性协议。类声明了 __getattr__（或
                // __getattribute__）时，`obj.m(...)` 是「取属性 → 动态调用」：
                // 实例 dict / __getattr__ 的返回值不可能是静态方法表里的函数，
                // 静态只能按返回值类型放行（Func 注解时连实参一起校验）。
                if (recv->cls->getattr_slot >= 0 ||
                    recv->cls->getattribute_slot >= 0) {
                    TypePtr vt;
                    if (recv->cls->getattribute_slot >= 0) {
                        if (const MethodInfo* ga = dynattr_dunder(recv->cls, "__getattribute__")) {
                            if (ga->call_sig && ga->call_sig->ret) vt = ga->call_sig->ret;
                        } else if (recv->cls->getattribute_ret_float) {
                            // 跨模块继承拿不到 MethodInfo：接口里的 float 位兜底。
                            vt = t_float();
                        }
                    } else if (const MethodInfo* gm =
                                   dynattr_dunder(recv->cls, "__getattr__")) {
                        if (gm->call_sig && gm->call_sig->ret) vt = gm->call_sig->ret;
                    } else if (recv->cls->getattr_ret_float) {
                        vt = t_float();
                    }
                    if (vt && vt->kind == TyKind::Func && vt->fn) {
                        TypePtr r = check_args(vt->fn, c);
                        return r ? r : t_unknown();
                    }
                    return t_unknown();
                }
                // 父类是外部类型：方法可能在那边，实参也无从检查。
                // self 上调不到的方法同理——mixin 组合出来的成员静态看不见。
                if (self_recv || recv->cls->is_open()) return t_unknown();
                err(c.line, c.col,
                    pa_format("'{}' object has no method '{}'", recv->cls->name, name));
                return t_unknown();
            }
            // 0.954：实例接收者的 @classmethod（p.cm()）也传运行期类对象。
            if (m->kind == MethodKind::ClassMethod) recv->cls->value_used = true;
            auto r = m->call_sig ? check_args(m->call_sig, c) : t_unknown();
            return r;
        }

        if (recv->kind == TyKind::Random) {
            if (!c.keywords.empty())
                err(c.line, c.col,
                    pa_format("random.Random.{}() does not take keyword arguments", name), "E2003");
            // 方法表来自 .pysig 的 `class Random`（nativesig::class_info），不再硬编码。
            const auto* cls = nativesig::class_info("random", "Random");
            if (!cls) return t_unknown();
            auto it = cls->methods.find(name);
            if (it == cls->methods.end()) {
                err(c.line, c.col,
                    pa_format("class 'Random' has no attribute '{}'", name), "E2001");
                return t_unknown();
            }
            const FuncInfoPtr& fn = it->second;
            const size_t npos = fn->pos.size();
            size_t ndef = 0;
            for (auto& p : fn->pos)
                if (p.has_default) ++ndef;
            argc(npos - ndef, npos);
            for (size_t i = 0; i < a.size() && i < npos; ++i) {
                TypePtr want = fn->pos[i].ty;
                TypePtr got = a[i];
                if (!want || !got || is_unknown(got)) continue;
                // 数值参数放宽（int 实参进 float 形参是 Python 常规用法）。
                if (want->kind == TyKind::Float && is_num(got)) continue;
                if (assignable(want, got)) continue;
                err(c.args[i]->line, c.args[i]->col,
                    pa_format("argument '{}' of 'random.Random.{}' expects '{}', got '{}'",
                                fn->pos[i].name, name, type_name(want), type_name(got)), "E2002");
            }
            if (fn->ret_specialized) {
                // @ret_specialized：与硬编码 choice 同口径——序列的元素类型。
                TypePtr st = a.empty() ? nullptr : a[0];
                if (st && st->kind == TyKind::List)
                    return st->sub.empty() ? t_unknown() : st->sub[0];
                if (st && st->kind == TyKind::Tuple) {
                    if (st->sub.empty()) return t_unknown();
                    TypePtr acc = st->sub[0];
                    for (size_t i = 1; i < st->sub.size(); ++i) acc = join(acc, st->sub[i]);
                    return acc;
                }
                if (st && st->kind == TyKind::Str) return t_str();
                return t_unknown();
            }
            return fn->ret_known ? fn->ret : t_unknown();
        }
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

        if (recv->kind == TyKind::List) {
            auto e = elem();
            if (name == "append") {
                argc(1, 1);
                if (a.size() == 1) {
                    // 定宽元素 + 字面量实参：范围内隐式 coerce（与声明/赋值
                    // 同口径），超范围 accept_literal_into 已报错。非字面量
                    // 仍走 merge_elem（窄化要 cast，锁住就报错）。
                    if (is_fixed_int(e) && accept_literal_into(e, c.args[0].get()))
                        a[0] = e;
                    if (!merge_elem(recv->sub[0], recv, a[0], recv->locked))
                        err(c.line, c.col,
                            pa_format("list element type is '{}', got '{}'", type_name(e),
                                        type_name(a[0])));
                }
                return t_none();
            }
            if (name == "extend") {
                argc(1, 1);
                if (a.size() == 1) {
                    // 定宽元素 + 字面量列表实参：逐元素 coerce（同口径）。
                    if (is_fixed_int(e) && c.args[0]->kind == ExprKind::List &&
                        coerce_container_literal(recv, c.args[0].get()))
                        a[0] = recv;
                    auto ie = iter_elem(a[0], c.line, c.col);
                    if (!merge_elem(recv->sub[0], recv, ie, recv->locked))
                        err(c.line, c.col,
                            pa_format("list element type is '{}', got '{}'", type_name(e),
                                        type_name(ie)));
                }
                return t_none();
            }
            if (name == "insert") {
                argc(2, 2);
                // 元素检查与 append 同口径（此前 insert 完全没有元素检查，
                // 定宽列表会被静默窄化；现在字面量 coerce、非字面量要 cast）。
                if (a.size() == 2) {
                    if (is_fixed_int(e) && accept_literal_into(e, c.args[1].get()))
                        a[1] = e;
                    if (!merge_elem(recv->sub[0], recv, a[1], recv->locked))
                        err(c.line, c.col,
                            pa_format("list element type is '{}', got '{}'", type_name(e),
                                        type_name(a[1])));
                }
                return t_none();
            }
            if (name == "remove") { argc(1, 1); return t_none(); }
            if (name == "pop") { argc(0, 1); return e; }
            if (name == "index") { argc(1, 3); return t_int(); }
            if (name == "count") { argc(1, 1); return t_int(); }
            if (name == "sort" || name == "reverse") { argc(0, 0); return t_none(); }
            if (name == "clear") { argc(0, 0); return t_none(); }
            if (name == "copy") { argc(0, 0); return recv; }
        }

        if (recv->kind == TyKind::Bytes) {
            if (!c.keywords.empty())
                err(c.line, c.col, pa_format("bytes.{}() does not take keyword arguments", name), "E2003");
            if (name == "decode") {
                argc(0, 2);
                return t_str();
            }
            if (name == "upper" || name == "lower" || name == "strip" || name == "lstrip" ||
                name == "rstrip") {
                argc(0, 1);
                return t_bytes();
            }
            if (name == "capitalize" || name == "title" || name == "swapcase") {
                argc(0, 0);
                return t_bytes();
            }
            if (name == "startswith" || name == "endswith") {
                argc(1, 1);
                if (a.size() == 1) check_affix_tuple(a[0], "bytes");
                return t_bool();
            }
            if (name == "find" || name == "rfind") {
                argc(1, 3);
                return t_int();
            }
            if (name == "count") {
                argc(1, 1);
                return t_int();
            }
            if (name == "join") {
                argc(1, 1);
                return t_bytes();
            }
            if (name == "replace") {
                argc(2, 3);
                return t_bytes();
            }
            if (name == "isascii") {
                argc(0, 0);
                return t_bool();
            }
            if (name == "rindex") {
                argc(1, 3);
                return t_int();
            }
            if (name == "translate") {
                argc(1, 1);
                return t_bytes();
            }
            if (name == "split") {
                argc(0, 2);
                return mk_list(t_bytes());
            }
            if (name == "partition" || name == "rpartition") {
                argc(1, 1);
                return mk_tuple({t_bytes(), t_bytes(), t_bytes()});
            }
            if (name == "hex") {
                argc(0, 0);
                return t_str();
            }
            err(c.line, c.col, pa_format("bytes has no method '{}'", name));
            return t_unknown();
        }
        if (recv->kind == TyKind::Str) {
            if (name == "upper" || name == "lower" || name == "strip" || name == "lstrip" ||
                name == "rstrip" || name == "title" || name == "capitalize" ||
                name == "casefold" || name == "swapcase" || name == "removeprefix" ||
                name == "removesuffix")
                return t_str();
            if (name == "split" || name == "rsplit" || name == "splitlines")
                return mk_list(t_str());
            if (name == "join") {
                argc(1, 1);
                if (a.size() == 1) iter_elem(a[0], c.line, c.col);
                return t_str();
            }
            if (name == "replace") { argc(2, 3); return t_str(); }
            if (name == "find" || name == "rfind" || name == "count" || name == "index" ||
                name == "rindex")
                return t_int();
            if (name == "startswith" || name == "endswith") {
                argc(1, 1);
                if (a.size() == 1) check_affix_tuple(a[0], "str");
                return t_bool();
            }
            if (name == "isdigit" || name == "isalpha" || name == "isspace" ||
                name == "isupper" || name == "islower" || name == "isnumeric" ||
                name == "isalnum" || name == "isdecimal" || name == "isidentifier" ||
                name == "isprintable" || name == "istitle" || name == "isascii")
                return t_bool();
            if (name == "format") return t_str();
            if (name == "zfill" || name == "ljust" || name == "rjust" || name == "center" ||
                name == "expandtabs" || name == "translate" || name == "format_map")
                return t_str();
            if (name == "partition" || name == "rpartition")
                return mk_tuple({t_str(), t_str(), t_str()});
            if (name == "encode") return t_bytes();
            if (name == "decode") { argc(0, 2); return t_str(); }  // bytes 误推成 str 时的 decode
            if (name == "maketrans") { argc(1, 3); return t_unknown(); }
        }

        if (recv->kind == TyKind::DateTime || recv->kind == TyKind::TimeDelta) {
            const bool is_dt = recv->kind == TyKind::DateTime;
            const char* cls = is_dt ? "datetime" : "timedelta";
            // replace 是唯一允许关键字参数的方法（原有口径）。
            if (!c.keywords.empty() && !(is_dt && name == "replace"))
                err(c.line, c.col,
                    pa_format("datetime.{}() does not take keyword arguments", name), "E2003");
            const auto* info = nativesig::class_info("datetime", cls);
            if (!info) return t_unknown();
            auto it = info->methods.find(name);
            if (it == info->methods.end()) {
                err(c.line, c.col,
                    pa_format("class '{}' has no attribute '{}'", cls, name), "E2001");
                return t_unknown();
            }
            const FuncInfoPtr& fn = it->second;
            // 位置参数个数按声明检查（replace 只收关键字，0 位置参）。
            if (!fn->varargs) {
                size_t ndef = 0;
                for (auto& pp : fn->pos) if (pp.has_default) ++ndef;
                argc(fn->pos.size() - ndef, fn->pos.size());
            }
            for (size_t i = 0; i < a.size() && i < fn->pos.size(); ++i) {
                TypePtr want = fn->pos[i].ty;
                TypePtr got = a[i];
                if (!want || !got || is_unknown(got)) continue;
                if (assignable(want, got)) continue;
                err(c.args[i]->line, c.args[i]->col,
                    pa_format("argument '{}' of 'datetime.{}.{}' expects '{}', got '{}'",
                                fn->pos[i].name, cls, name, type_name(want), type_name(got)), "E2002");
            }
            // replace 的关键字集合校验保留（原有口径）。
            if (is_dt && name == "replace") {
                for (auto& kw : c.keywords) {
                    if (kw.arg == "year" || kw.arg == "month" || kw.arg == "day" ||
                        kw.arg == "hour" || kw.arg == "minute" || kw.arg == "second") {
                        expr(*kw.value);
                    } else {
                        err(kw.value->line, kw.value->col,
                            pa_format("datetime.replace() got an unexpected keyword "
                                        "argument '{}'",
                                        kw.arg), "E2003");
                    }
                }
                return new_ty(TyKind::DateTime);
            }
            // 返回类型用 pysig 声明（都是 str/int/float，可表达）。
            return fn->ret_known ? fn->ret : t_unknown();
        }
        if (recv->kind == TyKind::Path) {
            if (name == "mkdir") {
                // mkdir(mode=0o777, parents=False, exist_ok=False)：只收关键字。
                argc(0, 0);
                for (auto& kw : c.keywords) {
                    if (kw.arg == "mode") {
                        expr(*kw.value);
                    } else if (kw.arg == "parents" || kw.arg == "exist_ok") {
                        expr(*kw.value);
                    } else {
                        err(kw.value->line, kw.value->col,
                            pa_format("pathlib.Path.mkdir() got an unexpected keyword "
                                        "argument '{}'",
                                        kw.arg), "E2003");
                    }
                }
                return t_none();
            }
            // R16：read_text/write_text 收 encoding=/errors= 关键字。运行期按
            // UTF-8 读写（不转码），所以只接受 encoding="utf-8"/None；其它编码
            // 在这里显式拒绝，绝不静默按 UTF-8 读。
            const bool text_io_kw = (name == "read_text" || name == "write_text");
            if (!c.keywords.empty() && !text_io_kw) {
                if (lenient_native()) {
                    // 前端宽、后端严：check 模式放行签名表未覆盖的关键字。
                    for (auto& kw : c.keywords) expr(*kw.value);
                } else {
                    err(c.line, c.col,
                        pa_format("pathlib.Path.{}() does not take keyword arguments", name),
                        "E2003");
                }
            }
            if (text_io_kw) {
                auto str_lit = [](const Expr* e) -> std::optional<std::string> {
                    if (!e || e->kind != ExprKind::Constant) return std::nullopt;
                    const auto& cc = static_cast<const Constant&>(*e);
                    if (cc.ck != Constant::CK::Str) return std::nullopt;
                    return cc.s;
                };
                for (auto& kw : c.keywords) {
                    TypePtr kt = expr(*kw.value);
                    const bool none_lit = kt && kt->kind == TyKind::None;
                    if (kw.arg == "encoding") {
                        auto lit = str_lit(kw.value.get());
                        const bool ok = none_lit ||
                            (lit && (*lit == "utf-8" || *lit == "utf8" || *lit == "UTF-8"));
                        if (!ok)
                            err(kw.value->line, kw.value->col,
                                pa_format("pathlib.Path.{}() only supports encoding=\"utf-8\" "
                                            "(pyadamas reads/writes UTF-8 without transcoding; "
                                            "transcode explicitly first)", name));
                    } else if (kw.arg == "errors") {
                        auto lit = str_lit(kw.value.get());
                        const bool ok = none_lit ||
                            (lit && (*lit == "strict" || *lit == "replace" || *lit == "ignore"));
                        if (!ok)
                            err(kw.value->line, kw.value->col,
                                pa_format("pathlib.Path.{}() errors= must be one of "
                                            "'strict'/'replace'/'ignore'", name));
                    } else {
                        err(kw.value->line, kw.value->col,
                            pa_format("pathlib.Path.{}() got an unexpected keyword argument '{}'",
                                      name, kw.arg));
                    }
                }
            }
            // unlink/rmdir 没有 pa_path_* 运行期入口（降级是 PathStr + OsRemove/
            // OsRmdir），声明文件表达不了，保留在这里。
            if (name == "unlink" || name == "rmdir") {
                argc(0, 0);
                return t_none();
            }
            const auto* info = nativesig::class_info("pathlib", "Path");
            if (!info) return t_unknown();
            auto it = info->methods.find(name);
            if (it == info->methods.end()) {
                // R16：签名表未覆盖的方法（如 rglob）在 check 模式按 unknown
                // 放行（前端宽、后端严）；实参照常求值。
                if (lenient_native()) {
                    for (auto& arg : c.args) expr(*arg);
                    for (auto& kw : c.keywords) expr(*kw.value);
                    return t_unknown();
                }
                err(c.line, c.col, pa_format("pathlib.Path has no method '{}'", name));
                return t_unknown();
            }
            const FuncInfoPtr& fn = it->second;
            if (!fn->varargs) {
                size_t ndef = 0;
                for (auto& pp : fn->pos) if (pp.has_default) ++ndef;
                argc(fn->pos.size() - ndef, fn->pos.size());
            }
            for (size_t i = 0; i < a.size() && i < fn->pos.size(); ++i) {
                TypePtr want = fn->pos[i].ty;
                TypePtr got = a[i];
                if (!want || !got || is_unknown(want) || is_unknown(got)) continue;
                if (assignable(want, got)) continue;
                err(c.args[i]->line, c.args[i]->col,
                    pa_format("argument '{}' of 'pathlib.Path.{}' expects '{}', got '{}'",
                                fn->pos[i].name, name, type_name(want), type_name(got)), "E2002");
            }
            // 返回类型按接收者特化（pysig 用 object 占位）。
            if (name == "iterdir" || name == "glob" || name == "rglob")
                return mk_list(new_ty(TyKind::Path));
            if (name == "with_suffix" || name == "with_name" || name == "joinpath" ||
                name == "relative_to" ||
                name == "resolve" || name == "absolute")
                return new_ty(TyKind::Path);
            return fn->ret_known ? fn->ret : t_unknown();
        }
        if (recv->kind == TyKind::Deque) {
            if (!c.keywords.empty())
                err(c.line, c.col,
                    pa_format("collections.deque.{}() does not take keyword arguments", name), "E2003");
            const auto* info = nativesig::class_info("collections", "deque");
            if (!info) return t_unknown();
            auto it = info->methods.find(name);
            if (it == info->methods.end()) {
                err(c.line, c.col,
                    pa_format("class 'deque' has no attribute '{}'", name), "E2001");
                return t_unknown();
            }
            const FuncInfoPtr& fn = it->second;
            if (!fn->varargs) {
                size_t ndef = 0;
                for (auto& pp : fn->pos) if (pp.has_default) ++ndef;
                argc(fn->pos.size() - ndef, fn->pos.size());
            }
            for (size_t i = 0; i < a.size() && i < fn->pos.size(); ++i) {
                TypePtr want = fn->pos[i].ty;
                TypePtr got = a[i];
                if (!want || !got || is_unknown(want) || is_unknown(got)) continue;
                if (assignable(want, got)) continue;
                err(c.args[i]->line, c.args[i]->col,
                    pa_format("argument '{}' of 'collections.deque.{}' expects '{}', got '{}'",
                                fn->pos[i].name, name, type_name(want), type_name(got)), "E2002");
            }
            // pop/popleft/copy 返回接收者的元素类型（pysig 用 object 占位）。
            if (name == "pop" || name == "popleft") return elem();
            if (name == "copy") return mk_deque(elem());
            return fn->ret_known ? fn->ret : t_unknown();
        }
        if (recv->kind == TyKind::Popen) {
            if (name == "wait") {
                argc(0, 0);
                for (auto& kw : c.keywords) {
                    if (kw.arg == "timeout") {
                        expr(*kw.value);
                    } else {
                        err(kw.value->line, kw.value->col,
                            pa_format("Popen.wait() got an unexpected keyword argument '{}'",
                                        kw.arg), "E2003");
                    }
                }
                return t_int();
            }
            if (name == "communicate") {
                argc(0, 0);
                for (auto& kw : c.keywords) {
                    if (kw.arg == "input") {
                        expr(*kw.value);
                    } else {
                        err(kw.value->line, kw.value->col,
                            pa_format("Popen.communicate() got an unexpected keyword "
                                        "argument '{}'",
                                        kw.arg), "E2003");
                    }
                }
                return mk_tuple({t_str(), t_str()});
            }
            if (name == "kill" || name == "terminate") {
                if (!c.keywords.empty())
                    err(c.line, c.col,
                        pa_format("Popen.{}() does not take keyword arguments", name), "E2003");
                argc(0, 0);
                return t_none();
            }
            if (name == "send_signal") {
                if (!c.keywords.empty())
                    err(c.line, c.col, "Popen.send_signal() does not take keyword arguments", "E2003");
                argc(1, 1);
                return t_none();
            }
            err(c.line, c.col, pa_format("Popen has no method '{}'", name));
            return t_unknown();
        }
        if (recv->kind == TyKind::Regex || recv->kind == TyKind::Match) {
            const bool is_pattern = recv->kind == TyKind::Regex;
            const char* mod = "re";
            const char* cls = is_pattern ? "Pattern" : "Match";
            if (!c.keywords.empty())
                err(c.line, c.col,
                    pa_format("re.{}.{}() does not take keyword arguments", cls, name), "E2003");
            const auto* info = nativesig::class_info(mod, cls);
            if (!info) return t_unknown();
            auto it = info->methods.find(name);
            if (it == info->methods.end()) {
                err(c.line, c.col,
                    pa_format("class '{}' has no attribute '{}'", cls, name), "E2001");
                return t_unknown();
            }
            const FuncInfoPtr& fn = it->second;
            // argc 按声明的位置参数/默认值个数检查（可变参方法用 varargs）。
            if (!fn->varargs) {
                size_t ndef = 0;
                for (auto& pp : fn->pos) if (pp.has_default) ++ndef;
                argc(fn->pos.size() - ndef, fn->pos.size());
            }
            for (size_t i = 0; i < a.size() && i < fn->pos.size(); ++i) {
                TypePtr want = fn->pos[i].ty;
                TypePtr got = a[i];
                if (!want || !got || is_unknown(got)) continue;
                if (assignable(want, got)) continue;
                err(c.args[i]->line, c.args[i]->col,
                    pa_format("argument '{}' of 're.{}.{}' expects '{}', got '{}'",
                                fn->pos[i].name, cls, name, type_name(want), type_name(got)), "E2002");
            }
            // sub 的 repl 回调形参：re.sub 的 repl 一定吃一个 Match。
            if (is_pattern && name == "sub" && a.size() >= 1 && a[0] &&
                a[0]->kind == TyKind::Func && a[0]->fn && a[0]->fn->pos.size() == 1) {
                Param& cp = a[0]->fn->pos[0];
                if (!cp.ty || cp.ty->kind == TyKind::Unknown) {
                    cp.ty = t_match();
                    cp.inferred = true;
                    a[0]->fn->sig_dirty = true;
                }
            }
            // 返回类型：pysig 无法表达 Optional[Match] / 变长 group 的元组返回，
            // 这些保留专门口径（与硬编码时代逐字一致）。
            if (is_pattern) {
                if (name == "search" || name == "match" || name == "fullmatch")
                    return mk_optional(t_match());
                if (name == "findall") return mk_list(t_str());
                if (name == "finditer") return mk_list(t_match());
                if (name == "sub") return t_str();
                if (name == "split") return mk_list(t_str());
            } else {
                if (name == "group") {
                    if (c.args.size() > 1) return mk_tuple_rest(t_str());
                    return t_str();
                }
                if (name == "groups") return mk_list(t_str());
                if (name == "groupdict") return mk_dict(t_str(), t_str());
                if (name == "start" || name == "end") return t_int();
                if (name == "span") return mk_tuple({t_int(), t_int()});
                if (name == "expand") return t_str();
            }
            return fn->ret_known ? fn->ret : t_unknown();
        }
        if (recv->kind == TyKind::File) {
            if (name == "read" || name == "readline") {
                argc(0, 1);
                return t_str();
            }
            if (name == "readlines") {
                argc(0, 1);
                return mk_list(t_str());
            }
            if (name == "write") {
                argc(1, 1);
                if (!a.empty() && !is_unknown(a[0]) && (!a[0] || a[0]->kind != TyKind::Str))
                    err(c.line, c.col, "write() expects a string argument", "E2002");
                return t_int();
            }
            if (name == "writelines") {
                argc(1, 1);
                if (!a.empty() && !is_unknown(a[0]) &&
                    (!a[0] || (a[0]->kind != TyKind::List && a[0]->kind != TyKind::Tuple)))
                    err(c.line, c.col, "writelines() expects a list of strings");
                return t_none();
            }
            if (name == "seek") {
                argc(1, 2);
                return t_int();
            }
            if (name == "tell" || name == "fileno") {
                argc(0, 0);
                return t_int();
            }
            if (name == "truncate") {
                argc(0, 1);
                return t_int();
            }
            if (name == "isatty" || name == "readable" || name == "writable" ||
                name == "seekable") {
                argc(0, 0);
                return t_bool();
            }
            if (name == "close" || name == "flush" || name == "__exit__") {
                argc(0, name == "__exit__" ? 3 : 0);
                return t_none();
            }
            if (name == "__enter__") {
                argc(0, 0);
                return recv;
            }
        }

        // R23：setdefault 缺省值的「容器外壳」类型：保留容器种类与键类型，
        // 元素类型降成 unknown（见 setdefault 分支的注释）。
        auto default_shell = [&](auto&& self, const TypePtr& t) -> TypePtr {
            if (!t) return t_unknown();
            switch (t->kind) {
                case TyKind::List: return mk_list(t_unknown());
                case TyKind::Set: return mk_set(t_unknown());
                case TyKind::Deque: return mk_deque(t_unknown());
                case TyKind::Dict:
                    return mk_dict(self(self, t->sub.empty() ? t_unknown() : t->sub[0]),
                                   self(self, t->sub.size() > 1 ? t->sub[1] : t_unknown()));
                default: return t;  // 标量/元组等：保持原类型（计数器惯用法需要）
            }
        };
        if (recv->kind == TyKind::Dict) {
            auto kt = recv->sub.size() > 0 ? recv->sub[0] : t_unknown();
            auto vt = recv->sub.size() > 1 ? recv->sub[1] : t_unknown();
            if (name == "get") {
                argc(1, 2);
                if (!a.empty() && !assignable(kt, a[0]))
                    err(c.line, c.col,
                        pa_format("dict key type is '{}', got '{}'", type_name(kt),
                                    type_name(a[0])));
                // 只有一个参数时可能缺失，返回类型是 Optional[值类型]。
                // 两参数形式的缺省值本身就是返回类型的一部分：空 dict 的值
                // 类型还是「洞」时，用 join(值类型, 缺省值类型) 把洞填成
                // 缺省值的域（counts.get(w, 0) + 1 这类计数器惯用法因此
                // 留在 int 快路径，不必落到 unknown 的动态算术）。
                if (a.size() == 1) return mk_optional(vt);
                return join(vt, a[1]);
            }
            if (name == "keys") { argc(0, 0); return mk_list(kt); }
            if (name == "values") { argc(0, 0); return mk_list(vt); }
            if (name == "items") { argc(0, 0); return mk_list(mk_tuple({kt, vt})); }
            if (name == "pop") { argc(1, 2); return vt; }
            if (name == "setdefault") {
                argc(1, 2);
                // R23：空 dict 的键/值类型是「洞」。缺省值给出的是**容器外壳**的
                // 证据（与 get(k, default) 同口径），但元素类型不保证：键已存在时
                // 返回的是既有值，不是缺省值。而且过细的元素类型会触发「未标注
                // 变量 int/float 换表示」守卫（rebench 的 ap 先当 ArgumentParser、
                // 后面复用成 float）。所以只填外壳，容器元素一律降成 unknown ——
                // unknown 是任何表示都容得下的安全表示（动态通道）。
                if (a.size() == 2 && vt && !is_unknown(a[1])) {
                    if (is_unknown(kt) && recv->sub.size() > 0 && !is_unknown(a[0]))
                        recv->sub[0] = a[0];
                    TypePtr def = default_shell(default_shell, a[1]);
                    if (def) {
                        if (vt->kind == TyKind::Unknown && !is_union_ty(vt))
                            fill_hole(vt, def);
                        else
                            return join(vt, def);
                    }
                }
                return vt;
            }
            if (name == "update") { argc(0, 1); return t_none(); }
            if (name == "clear") { argc(0, 0); return t_none(); }
            if (name == "copy") { argc(0, 0); return recv; }
            if (name == "popitem") { return mk_tuple({kt, vt}); }
            if (name == "most_common") {
                // pyadamas 扩展：Counter 返回普通 dict，计数排序走这个方法。
                argc(0, 1);
                if (a.size() == 1 && a[0] && !is_unknown(a[0]) &&
                    a[0]->kind != TyKind::Int)
                    err(c.line, c.col, "most_common() count must be int", "E2002");
                if (vt && !is_unknown(vt) && vt->kind != TyKind::Int)
                    err(c.line, c.col, "most_common() expects a dict with int values");
                return mk_list(mk_tuple({kt, t_int()}));
            }
        }

        if (recv->kind == TyKind::Tuple) {
            if (name == "count") { argc(1, 1); return t_int(); }
            if (name == "index") { argc(1, 3); return t_int(); }
        }

        if (recv->kind == TyKind::Set) {
            auto e = elem();
            if (name == "add") {
                argc(1, 1);
                // 定宽元素 + 字面量实参：范围内 coerce、超范围报错（与
                // list.append 同口径）。非字面量的既有路径不动。
                if (a.size() == 1 && is_fixed_int(e)) accept_literal_into(e, c.args[0].get());
                return t_none();
            }
            if (name == "remove" || name == "discard") { argc(1, 1); return t_none(); }
            if (name == "pop") { argc(0, 0); return e; }
            if (name == "clear") { argc(0, 0); return t_none(); }
            if (name == "copy" || name == "union" || name == "intersection" ||
                name == "difference" || name == "symmetric_difference")
                return recv;
            if (name == "update" || name == "difference_update" ||
                name == "intersection_update" || name == "symmetric_difference_update")
                return t_none();
            if (name == "issubset" || name == "issuperset" || name == "isdisjoint")
                return t_bool();
        }

        if (is_int_kind(recv->kind) || recv->kind == TyKind::Float ||
            recv->kind == TyKind::Bool) {
            if (name == "bit_length") { argc(0, 0); return t_int(); }
            if (name == "bit_count") { argc(0, 0); return t_int(); }
            if (name == "as_integer_ratio") { argc(0, 0); return mk_tuple({t_int(), t_int()}); }
            if (name == "is_integer") { argc(0, 0); return t_bool(); }
            if (name == "to_bytes") { argc(1, 3); return t_unknown(); }
            if (name == "conjugate" || name == "real" || name == "imag" || name == "numerator" ||
                name == "denominator")
                return recv;
            // hex/fromhex/from_bytes：参数形态与结果类型不一致，暂按 unknown
            if (name == "hex" || name == "fromhex" || name == "from_bytes") return t_unknown();
        }

        if (recv->kind == TyKind::Func && recv->fn && recv->fn->unchecked) {
            static const std::unordered_set<std::string> type_ctor = {
                "int", "float", "str", "bool", "bytes", "bytearray", "complex", "set",
                "frozenset", "list", "tuple", "dict",
            };
            static const std::unordered_set<std::string> type_methods = {
                "from_bytes", "fromhex", "to_bytes", "bit_length", "as_integer_ratio",
                "is_integer", "decode", "encode",
            };
            if (c.args.size() <= 4 && type_ctor.count(recv->fn->name) && type_methods.count(name)) {
                (void)argc(0, 4);
                return t_unknown();
            }
        }

        if (recv->kind == TyKind::Exception) {
            // BaseException 的方法：with_traceback 返回自身，args 是元组，
            // __str__ 返回消息；其余保守放行（异常类常有自定义协议）。
            if (name == "with_traceback") { argc(1, 1); return recv; }
            if (name == "args") { argc(0, 0); return mk_tuple({t_unknown()}); }
            if (name == "__str__" || name == "add_note" || name == "__reduce__")
                return t_unknown();
            unsupported.push_back("method on a builtin exception value");
            return t_unknown();
        }

        if (recv->kind == TyKind::None) {
            // None 接收者多为 flow-narrowing 丢失（is not None 守卫没
            // 更新类型）；保守求值实参后放行，避免误杀。
            for (auto& arg : c.args) expr(*arg);
            for (auto& kw : c.keywords) expr(*kw.value);
            return t_unknown();
        }
        err(c.line, c.col,
            pa_format("'{}' object has no method '{}'", type_name(recv), name));
        return t_unknown();
    }



}  // namespace pyadamas
