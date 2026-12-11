// call_method_native.cpp —— method_call 的接收者族拆分（R38b 从 typecheck/call_method.cpp 拆出）
//
// 纯代码搬移（行为零变化）：原来 1080 行的 TypeChecker::method_call 按接收者族
// 拆成 class/async/seq/native/native2 五段，本文件承载其中一段。拆分动机是
// 单 TU 的 -O2 per-function 成本随文件规模增长；各族 TyKind 互斥，语义等价。

#include "typecheck/typecheck.h"

#include "cimport/native_sigs.h"
#include "common/pa_format.h"

namespace pyadamas {

TypePtr TypeChecker::method_call_native_(const TypePtr& recv, const std::string& name,
                                         Call& c, std::vector<TypePtr>& a) {
    auto argc = [&](size_t lo, size_t hi) {
        if (a.size() < lo || a.size() > hi) {
            err(c.line, c.col,
                pa_format("'{}.{}' expects {} argument{}, got {}", type_name(recv), name,
                          lo == hi ? std::to_string(lo) : pa_format("{}..{}", lo, hi),
                          hi == 1 ? "" : "s", a.size()), "E2003");
        }
    };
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
        return nullptr;
}

TypePtr TypeChecker::method_call_native2_(const TypePtr& recv, const std::string& name,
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
        return nullptr;
}

}  // namespace pyadamas
