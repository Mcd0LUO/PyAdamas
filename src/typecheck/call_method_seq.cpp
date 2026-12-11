// call_method_seq.cpp —— method_call 的接收者族拆分（R38b 从 typecheck/call_method.cpp 拆出）
//
// 纯代码搬移（行为零变化）：原来 1080 行的 TypeChecker::method_call 按接收者族
// 拆成 class/async/seq/native/native2 五段，本文件承载其中一段。拆分动机是
// 单 TU 的 -O2 per-function 成本随文件规模增长；各族 TyKind 互斥，语义等价。

#include "typecheck/typecheck.h"

#include "common/pa_format.h"

namespace pyadamas {

TypePtr TypeChecker::method_call_seq_(const TypePtr& recv, const std::string& name,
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
        return nullptr;
}

}  // namespace pyadamas
