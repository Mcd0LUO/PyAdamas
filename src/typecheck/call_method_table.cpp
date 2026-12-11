// typecheck/call_method.cpp —— 方法表与 method_call
#include "typecheck/typecheck.h"
#include <cstdio>

#include "model/module_info.h"

#include "cimport/native_sigs.h"
#include "common/pa_format.h"

namespace {
// 编译期字面量表 + 线性查找：替代 static std::unordered_set。后者在 -O2 下要为
// 每个 TU 实例化整套 hashtable 模板并展开所有 insert 调用，per-TU 优化成本高；
// 这里只在编译器自身运行期用（不进生成代码），语义与集合成员判定逐字等价。
template <std::size_t N>
inline bool in_list(const std::string& m, const char* const (&xs)[N]) {
    for (std::size_t i = 0; i < N; ++i)
        if (m == xs[i]) return true;
    return false;
}
}  // namespace
namespace pyadamas {

// call_method_table.cpp —— 方法表辅助：has_method / imported_base_in_mro / super_method（0.792 从 call_method.cpp 拆出）

bool TypeChecker::has_method(const TypePtr& t, const std::string& m) {
        if (!t) return true;
        switch (t->kind) {
            case TyKind::List: {
                static const char* const ms[] = {
                    "append", "extend", "insert", "remove", "pop",    "clear",
                    "index",  "count",  "sort",   "reverse", "copy", "sort",
                };
                return in_list(m, ms);
            }
            case TyKind::Generator:
                return m == "send" || m == "throw" || m == "close" || m == "__next__";
            case TyKind::AsyncGenerator:
                return m == "asend" || m == "athrow" || m == "aclose" || m == "__anext__";
            case TyKind::Task:
                return m == "done" || m == "cancel" || m == "cancelled" ||
                       m == "result" || m == "exception";
            case TyKind::Future:
                return m == "done" || m == "cancel" || m == "cancelled" ||
                       m == "result" || m == "exception" || m == "set_result" ||
                       m == "set_exception" || m == "add_done_callback";
            case TyKind::Chan:
                return m == "send" || m == "recv";
            case TyKind::Str: {
                static const char* const ms[] = {
                    "upper",    "lower",     "strip",  "lstrip", "rstrip", "split",
                    "rsplit",   "join",      "replace", "find",  "rfind",  "startswith",
                    "endswith", "format",    "isdigit", "isalpha", "isspace", "isupper",
                    "islower",  "title",     "capitalize", "count", "index", "zfill",
                    "ljust",    "rjust",     "center", "encode", "removeprefix",
                    "removesuffix", "splitlines", "casefold", "swapcase", "partition",
                    "rpartition",   "isnumeric", "isalnum",  "isdecimal", "isidentifier",
                    "isprintable",  "istitle",   "expandtabs", "translate", "maketrans",
                    "format_map",   "rsplit",    "ljust", "isascii",
                };
                return in_list(m, ms);
            }
            case TyKind::Dict: {
                static const char* const ms[] = {
                    "get",   "keys",   "values", "items",  "pop",    "update",
                    "setdefault", "clear", "copy", "popitem", "most_common",
                };
                return in_list(m, ms);
            }
            case TyKind::Set: {
                static const char* const ms[] = {
                    "add", "remove", "discard", "pop", "clear", "copy", "update",
                    "union", "intersection", "difference", "issubset", "issuperset",
                    "difference_update", "intersection_update", "symmetric_difference",
                    "symmetric_difference_update", "isdisjoint",
                };
                return in_list(m, ms);
            }
            case TyKind::Tuple: {
                static const char* const ms[] = {"count", "index"};
                return in_list(m, ms);
            }
            case TyKind::File: {
                static const char* const ms[] = {
                    "read",    "readline", "readlines", "write",    "writelines",
                    "close",   "flush",    "seek",      "tell",     "truncate",
                    "fileno",  "isatty",   "readable",  "writable", "seekable",
                    "__enter__", "__exit__",
                };
                return in_list(m, ms);
            }
            case TyKind::Random:
                // 方法表来自 .pysig 的 class Random（不再硬编码）。
                return nativesig::class_has_method("random", "Random", m);
            case TyKind::Regex:
                // 方法表来自 .pysig 的 class Pattern（不再硬编码）。
                return nativesig::class_has_method("re", "Pattern", m);
            case TyKind::Match:
                // 方法表来自 .pysig 的 class Match（不再硬编码）。
                return nativesig::class_has_method("re", "Match", m);
            case TyKind::DateTime:
                // date/datetime 共用 TyKind::DateTime，方法表取两个声明类的并集。
                return nativesig::class_has_method("datetime", "date", m) ||
                       nativesig::class_has_method("datetime", "datetime", m);
            case TyKind::TimeDelta:
                return nativesig::class_has_method("datetime", "timedelta", m);
            case TyKind::Deque:
                return nativesig::class_has_method("collections", "deque", m);
            // 数值类型没有真正的「方法表」，但这些名字确实存在；
            // 缺了就是标准库里的假错误（statistics 用 int.bit_length）。
            case TyKind::Int:
            case TyKind::Bool:
            case TyKind::Float: {
                static const char* const ms[] = {
                    "bit_length", "to_bytes", "from_bytes", "as_integer_ratio",
                    "conjugate",  "hex",      "fromhex",    "is_integer",
                    "numerator",  "denominator", "real",    "imag",
                };
                return in_list(m, ms);
            }
            default:
                return false;
        }
    }

bool TypeChecker::imported_base_in_mro(const ClassInfo* c) const {
    if (!c) return false;
    for (const ClassInfo* k : c->mro) {
        if (k == c) continue;
        if (k->imported() || k->is_open()) return true;
    }
    // 骨架/导入类没有 C3 表时，退回逐层看基类
    for (const ClassInfo* p = c->base; p; p = p->base)
        if (p->imported() || p->is_open()) return true;
    for (const ClassInfo* e : c->extra_bases)
        if (e->imported() || e->is_open()) return true;
    return false;
}

const MethodInfo* TypeChecker::super_method(const std::string& name) const {
        if (!cur_class_) return nullptr;
        bool after = false;
        for (const ClassInfo* k : cur_class_->mro) {
            if (!after) {
                if (k == cur_class_) after = true;
                continue;
            }
            if (auto* m = k->own_method(name)) return m;
        }
        return nullptr;
    }

}  // namespace pyadamas
