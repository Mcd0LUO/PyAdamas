// typecheck/expr.cpp —— 表达式类型检查：运算、容器、推导式、迭代
#include "typecheck/typecheck.h"

#include "model/module_info.h"
#include "common/pa_format.h"
#include <cstdio>
#include <cctype>

namespace pyadamas {

// expr_ops.cpp —— 比较/下标/迭代元素类型（0.798 从 expr.cpp 拆出）

void TypeChecker::compare_type(CmpOp op, TypePtr l, TypePtr r, int line, int col) {
        auto container = [](const TypePtr& t) {
            return t && (t->kind == TyKind::List || t->kind == TyKind::Tuple ||
                         t->kind == TyKind::Dict || t->kind == TyKind::Set);
        };
        // big 元素的比较已经支持：list/tuple 走按值链（'b'）；dict/set 的
        // 键走 kind 9 按值哈希、值走同一条相等链，所以 ==/!= 也已按值实现
        // （lower_container_eq → DictEq/SetEq，运行时 chain_dict_eq/chain_set_eq）。
        // 仍然不支持的是有序比较（< <= > >=）。
        auto big_ok_container = [](const TypePtr& t) {
            return t && (t->kind == TyKind::List || t->kind == TyKind::Tuple);
        };
        auto bad_for_big = [&](const TypePtr& t) {
            if (!container(t) || !has_big_value(t)) return false;
            // dict/set：in 走键哈希，==/!= 走逐项按值比较；只剩有序比较没实现。
            if (t->kind == TyKind::Dict || t->kind == TyKind::Set)
                return op != CmpOp::In && op != CmpOp::NotIn &&
                       op != CmpOp::Eq && op != CmpOp::Ne;
            if (!big_ok_container(t)) return true;
            return op != CmpOp::Eq && op != CmpOp::Ne && op != CmpOp::In &&
                   op != CmpOp::NotIn;                          // 有序比较
        };
        if (op != CmpOp::Is && op != CmpOp::IsNot &&
            (bad_for_big(l) || bad_for_big(r) ||
             ((op == CmpOp::In || op == CmpOp::NotIn) && container(r) &&
              has_big_value(l) && !big_ok_container(r) && r->kind != TyKind::Dict &&
              r->kind != TyKind::Set))) {
            err(line, col, "container comparisons involving big are not supported");
            return;
        }
        if (is_unknown(l) || is_unknown(r)) return;
        if (l->kind == TyKind::Optional || r->kind == TyKind::Optional) {
            // 与 None 的 is/is not/==/!= 是判空本身，不报；排序比较要先判空（0.498）。
            const bool ordering = op == CmpOp::Lt || op == CmpOp::Le || op == CmpOp::Gt ||
                                  op == CmpOp::Ge;
            if (ordering) {
                err(line, col, "this value may be None here; check it first "
                               "(if x is not None:) or use assert");
            }
            return;
        }
        switch (op) {
            case CmpOp::Eq:
            case CmpOp::Ne:
            case CmpOp::Is:
            case CmpOp::IsNot:
                return;
            case CmpOp::Lt:
            case CmpOp::Le:
            case CmpOp::Gt:
            case CmpOp::Ge:
                if (is_num(l) && is_num(r)) return;
                if (l->kind == TyKind::Str && r->kind == TyKind::Str) return;
                if (l->kind == TyKind::Bytes && r->kind == TyKind::Bytes) return;
                // None 与任何有序类型比较：常见于 optional 守卫没窄化；
                // 保守放行（运行时才真正决定合法性）。
                if (l->kind == TyKind::None || r->kind == TyKind::None) return;
                // 元组按字典序比较（版本号、日期这类 (a, b) 比较很常见）
                if (l->kind == TyKind::Tuple && r->kind == TyKind::Tuple) return;
                if (l->kind == TyKind::List && r->kind == TyKind::List) return;
                if (l->kind == TyKind::Set && r->kind == TyKind::Set) return;
                if ((l->kind == TyKind::DateTime && r->kind == TyKind::DateTime) ||
                    (l->kind == TyKind::TimeDelta && r->kind == TyKind::TimeDelta))
                    return;
                // 类实例只有实现了 __lt__/__le__/__gt__/__ge__（含镜像）
                // 才可排序，否则后端会拿指针当整数比——必须在这里拦住。
                if (l->kind == TyKind::Class || r->kind == TyKind::Class) {
                    if (dunder_cmp_ok(op, l, r)) return;
                    err(line, col,
                        pa_format("'{}' and '{}' are not orderable (no matching "
                                    "__lt__/__le__/__gt__/__ge__)",
                                    type_name(l), type_name(r)),
                        "E2002");
                    return;
                }
                err(line, col,
                    pa_format("'{}' and '{}' are not orderable", type_name(l), type_name(r)),
                    "E2002");
                return;
            case CmpOp::In:
            case CmpOp::NotIn:
                if (r->kind == TyKind::List || r->kind == TyKind::Set || r->kind == TyKind::Str ||
                    r->kind == TyKind::Bytes || r->kind == TyKind::Dict ||
                    r->kind == TyKind::Tuple || r->kind == TyKind::Range ||
                    r->kind == TyKind::None)
                    return;
                // 类可能实现了 __iter__（或从外部基类继承），静态上看不见
                if (r->kind == TyKind::Class) return;
                err(line, col,
                    pa_format("argument of type '{}' is not iterable", type_name(r)), "E2002");
                return;
        }
    }

TypePtr TypeChecker::subscript_type(TypePtr obj, TypePtr idx, int line, int col) {
        if (is_unknown(obj)) return t_unknown();
        if (obj->kind == TyKind::Optional) {
            // 没有表达式可指，消息用泛化主语（0.498）。
            err(line, col, "this value may be None here; check it first "
                           "(if x is not None:) or use assert");
            return t_unknown();
        }
        switch (obj->kind) {
            case TyKind::List:
                if (!is_unknown(idx) && !is_int_like(idx))
                    err(line, col, pa_format("list index must be int, got '{}'", type_name(idx)), "E2002");
                return obj->sub[0];
            case TyKind::Buffer:  // 0.536：连续内存按下标读写
                if (!is_unknown(idx) && !is_int_like(idx))
                    err(line, col, pa_format("buffer index must be int, got '{}'", type_name(idx)), "E2002");
                return obj->sub.empty() ? t_unknown() : obj->sub[0];
            case TyKind::Range:
                if (!is_unknown(idx) && !is_int_like(idx))
                    err(line, col, pa_format("range index must be int, got '{}'", type_name(idx)), "E2002");
                return obj->sub.empty() ? t_int() : obj->sub[0];
            case TyKind::Str:
                if (!is_unknown(idx) && !is_int_like(idx))
                    err(line, col, pa_format("string index must be int, got '{}'", type_name(idx)), "E2002");
                return t_str();
            case TyKind::Bytes:
                // bytes 下标取的是那个字节的整数值，不是单字节切片
                if (!is_unknown(idx) && !is_int_like(idx))
                    err(line, col, pa_format("bytes index must be int, got '{}'", type_name(idx)), "E2002");
                return t_int();
            case TyKind::Tuple:
                // 长度不定的元组，下标拿到的就是元素类型
                return obj->variadic && !obj->sub.empty() ? obj->sub[0] : t_unknown();
            case TyKind::Dict:
                // big 键已支持（哈希键种类 9，按值哈希 + pa_big_eq）。
                if (!assignable(obj->sub[0], idx))
                    err(line, col,
                        pa_format("dict key type is '{}', got '{}'", type_name(obj->sub[0]),
                                    type_name(idx)));
                return obj->sub[1];
            case TyKind::Deque:
                return obj->sub.empty() ? t_unknown() : obj->sub[0];
            case TyKind::StructTime:
                // time.struct_time 的下标形态：9 个 int（旧 tuple 语义，0.518 保留）。
                return t_int();
            default:
                // 0.565：类名下标是泛型参数（`Box[int]`）—— 我们不做泛型，擦除即可，
                // 让它能继续用于构造（`Box[int](3)`）。
                if (obj->kind == TyKind::ClassObj) return obj;
                // 类名下标是泛型参数（`MyList[int]`、`Generic[T]`），
                // 我们不做泛型，返回 unknown 比判死有用
                if (obj->kind == TyKind::Class) {
                    // A1：类实例下标 `b[i]` 的类型取 `__getitem__` 的返回标注。
                    // 以前一律 unknown，导致 `print(b[1])` / `str(b[1])` / 容器字面量
                    // 把 float 结果按机器字（double 位模式）处理 —— 静默错值。
                    if (obj->cls) {
                        if (const MethodInfo* gi = obj->cls->method("__getitem__"))
                            if (gi->call_sig && gi->call_sig->ret) return gi->call_sig->ret;
                    }
                    return t_unknown();
                }
                err(line, col,
                    pa_format("'{}' object is not subscriptable", type_name(obj)), "E2002");
                return t_unknown();
        }
    }

TypePtr TypeChecker::iter_elem(TypePtr it, int line, int col) {
        if (is_unknown(it) || it->kind == TyKind::Optional) return t_unknown();
        // enum 类对象：迭代产出成员对象（for c in Color / list(Color)）。
        if (it->kind == TyKind::ClassObj && !it->sub.empty() && it->sub[0] &&
            it->sub[0]->cls && it->sub[0]->cls->is_enum)
            return mk_class(it->sub[0]->cls);
        switch (it->kind) {
            case TyKind::List:
            case TyKind::Set:
                return it->sub[0];
            case TyKind::Range:
                return it->sub.empty() ? t_int() : it->sub[0];
            case TyKind::Str: return t_str();
            case TyKind::Bytes: return t_int();
            case TyKind::Dict: return it->sub[0];
            case TyKind::File: return t_str();  // for line in f
            case TyKind::Tuple: {
                // 同构元组取元素类型；异构元组取公共上界（合不上就是 unknown）。
                // 取第一个元素会让 `for x in (1, "a")` 得到 int，属于误判。
                if (it->sub.empty()) return t_unknown();
                TypePtr acc = it->sub[0];
                for (size_t i = 1; i < it->sub.size(); ++i) acc = join(acc, it->sub[i]);
                return acc;
            }
            case TyKind::Generator:
                return it->sub.empty() ? t_unknown() : it->sub[0];
            case TyKind::Deque:
                return it->sub.empty() ? t_unknown() : it->sub[0];
            case TyKind::None:
                // None 被迭代：多是 optional 守卫没窄化，conservative。
                return t_unknown();
            default:
                // 类实现了 __iter__ 时，元素类型取它返回的容器/生成器的
                // 元素类型；没有实现就维持 unknown（生成阶段再报错）。
                if (it->kind == TyKind::Class) {
                    const MethodInfo* m = it->cls ? it->cls->method("__iter__") : nullptr;
                    if (m && m->kind == MethodKind::Normal && m->call_sig && m->call_sig->ret) {
                        TypePtr rt = m->call_sig->ret;
                        if ((rt->kind == TyKind::Generator || rt->kind == TyKind::List ||
                             rt->kind == TyKind::Tuple || rt->kind == TyKind::Str) &&
                            !rt->sub.empty())
                            return rt->sub[0];
                    }
                    return t_unknown();
                }
                err(line, col, pa_format("'{}' object is not iterable", type_name(it)),
                    "E2002");
                return t_unknown();
        }
    }

}  // namespace pyadamas
