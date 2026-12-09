// typecheck/query.h —— 类型显示（type_name）与 Func 签名相等
//
// 纯判定（is_num/is_unknown/type_eq 主体）已下沉 common/type.h；这里只剩
// 需要 FuncInfo/ClassInfo/StructInfo 完整定义的显示逻辑。
// 由 typecheck/types.h 末尾统一包含，不要单独 include。
#pragma once

#include "typecheck/types.h"
#include "common/pa_format.h"

namespace pyadamas {

// ── 显示 ──────────────────────────────────────────────────────────

inline std::string type_name_impl(const TypePtr& t, int depth) {
    if (!t) return "unknown";
    if (depth > 12) return "...";
    switch (t->kind) {
        case TyKind::Unknown: {
            if (!is_union_ty(t)) return "unknown";
            std::string out;
            for (auto& m : t->sub) {
                if (!out.empty()) out += " | ";
                out += type_name_impl(m, depth + 1);
            }
            return out;
        }
        case TyKind::List:
            return t->sub.empty() ? "list"
                                  : pa_format("list[{}]", type_name_impl(t->sub[0], depth + 1));
        case TyKind::Range:
            return t->sub.empty() ? "range"
                                  : pa_format("range[{}]", type_name_impl(t->sub[0], depth + 1));
        case TyKind::Buffer:
            return t->sub.empty() ? "buffer"
                                  : pa_format("buffer[{}]", type_name_impl(t->sub[0], depth + 1));
        case TyKind::Set:
            return t->sub.empty() ? "set"
                                  : pa_format("set[{}]", type_name_impl(t->sub[0], depth + 1));
        case TyKind::Dict:
            return t->sub.size() < 2
                       ? "dict"
                       : pa_format("dict[{}, {}]", type_name_impl(t->sub[0], depth + 1),
                                     type_name_impl(t->sub[1], depth + 1));
        case TyKind::Optional:
            return pa_format("{} | None",
                               t->sub.empty() ? "unknown" : type_name_impl(t->sub[0], depth + 1));
        case TyKind::Tuple: {
            if (t->variadic)
                return pa_format("tuple[{}, ...]",
                                   t->sub.empty() ? "unknown" : type_name_impl(t->sub[0], depth + 1));
            std::string s = "tuple[";
            for (size_t i = 0; i < t->sub.size(); ++i) {
                if (i) s += ", ";
                s += type_name_impl(t->sub[i], depth + 1);
            }
            return s + "]";
        }
        case TyKind::Func: {
            if (!t->fn) return "func";
            std::string s = "func(";
            bool first = true;
            for (const auto& p : t->fn->pos) {
                if (!first) s += ", ";
                first = false;
                s += type_name_impl(p.ty, depth + 1);
                if (p.has_default) s += "=?";
            }
            if (t->fn->varargs) {
                if (!first) s += ", ";
                first = false;
                s += "*" + type_name_impl(t->fn->vararg_ty, depth + 1);
            }
            if (!t->fn->kwonly.empty() && !t->fn->varargs) {
                if (!first) s += ", ";
                s += "*";
                first = false;
            }
            for (const auto& p : t->fn->kwonly) {
                if (!first) s += ", ";
                first = false;
                s += type_name_impl(p.ty, depth + 1);
                if (p.has_default) s += "=?";
            }
            if (t->fn->kwargs) {
                if (!first) s += ", ";
                s += "**" + type_name_impl(t->fn->kwarg_ty, depth + 1);
            }
            s += ") -> ";
            s += t->fn->ret ? type_name_impl(t->fn->ret, depth + 1) : "None";
            return s;
        }
        case TyKind::BoundMethod:
            return pa_format("method '{}' of {}", t->name,
                               t->sub.empty() ? "?" : type_name_impl(t->sub[0], depth + 1));
        case TyKind::Class:
            return t->cls ? t->cls->name : "class";
        case TyKind::Struct:
            return t->st ? t->st->name : "struct";
        case TyKind::StructPtr:
            return t->st ? pa_format("ptr[{}]", t->st->name) : "ptr";
        case TyKind::Generator:
            return t->sub.empty()
                       ? "generator"
                       : pa_format("generator[{}]", type_name_impl(t->sub[0], depth + 1));
        case TyKind::Coroutine:
            return t->sub.empty()
                       ? "coroutine"
                       : pa_format("coroutine[{}]", type_name_impl(t->sub[0], depth + 1));
        case TyKind::Task:
            return t->sub.empty() ? "task"
                                  : pa_format("task[{}]", type_name_impl(t->sub[0], depth + 1));
        case TyKind::AsyncGenerator:
            return t->sub.empty()
                       ? "asyncgen"
                       : pa_format("asyncgen[{}]", type_name_impl(t->sub[0], depth + 1));
        case TyKind::Future:
            return t->sub.empty() ? "future"
                                  : pa_format("future[{}]", type_name_impl(t->sub[0], depth + 1));
        case TyKind::ClassObj:
            return t->sub.empty() ? "type"
                                  : pa_format("type[{}]", type_name_impl(t->sub[0], depth + 1));
        case TyKind::AsyncQueue:
            return t->sub.empty()
                       ? "asyncio.Queue"
                       : pa_format("asyncio.Queue[{}]",
                                     type_name_impl(t->sub[0], depth + 1));
        case TyKind::Exception:
            return t->name.empty() ? "Exception" : t->name;
        case TyKind::Chan:
            return t->sub.empty() ? "chan"
                                  : pa_format("chan[{}]", type_name_impl(t->sub[0], depth + 1));
        default:
            // 叶子 kind 的显示名在 traits 表里（common/type.h）。
            return traits_of(t->kind).display;
    }
}

inline std::string type_name(const TypePtr& t) { return type_name_impl(t, 0); }

// 错误消息里的类型名不带参数：CPython 说 'tuple'，不说 'tuple[int]'。
inline std::string bare_type_name(const TypePtr& t) {
    if (!t) return "unknown";
    switch (t->kind) {
        case TyKind::None: return "NoneType";
        case TyKind::Bool: return "bool";
        case TyKind::Int: return "int";
        case TyKind::Big: return "int";      // CPython 语义：big 是 int
        case TyKind::Float: return "float";
        case TyKind::Complex: return "complex";
        case TyKind::Str: return "str";
        case TyKind::Bytes: return "bytes";
        case TyKind::List: return "list";
        case TyKind::Range: return "range";
        case TyKind::Buffer: return "buffer";
        case TyKind::Set: return "set";
        case TyKind::Dict: return "dict";
        case TyKind::Tuple: return "tuple";
        case TyKind::Generator: return "generator";
        default: return type_name_impl(t, 0);
    }
}

// Func 签名相等（common/type.h 的 type_eq 调用）：需要 FuncInfo 完整定义。
bool type_eq_func_sig(const TypePtr& a, const TypePtr& b);

}  // namespace pyadamas
