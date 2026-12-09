// lower/expr_ops.cpp —— 常量、格式化、算术/比较与下标
#include "lower/impl.h"
#include "common/pa_format.h"
#include <optional>
#include <algorithm>
#include "typecheck/types.h"

namespace pyadamas {

// expr_ops_eq.cpp —— 容器相等/元素链/排序键（0.811 从 expr_ops.cpp 拆出）

void Lowerer::append_elem_chain(TypePtr container, std::string& chain) {
    if (!container) { chain += 'x'; return; }
    TypePtr et;
    switch (container->kind) {
        case TyKind::List:
        case TyKind::Set:
            et = container->sub.empty() ? t_unknown() : container->sub[0];
            break;
        case TyKind::Tuple: {
            et = container->sub.empty() ? t_unknown() : container->sub[0];
            // 定长异构元组的元素类型各不相同，没法用一种方式比
            if (!container->variadic && container->sub.size() > 1) {
                int k = key_kind(container->sub[0]);
                for (size_t i = 1; i < container->sub.size(); ++i)
                    if (key_kind(container->sub[i]) != k) { et = t_unknown(); break; }
            }
            break;
        }
        case TyKind::Dict:
            // dict 比的是值（键由 dict 自己的 key_kind 比）
            et = container->sub.size() > 1 ? container->sub[1] : t_unknown();
            break;
        default:
            et = t_unknown();
            break;
    }
    if (et && (et->kind == TyKind::List || et->kind == TyKind::Tuple)) {
        chain += 'l';
        append_elem_chain(et, chain);
    } else if (et && et->kind == TyKind::Dict) {
        chain += 'd';
        append_elem_chain(et, chain);
    } else if (et && et->kind == TyKind::Set) {
        chain += 't';
        append_elem_chain(et, chain);
    } else {
        switch (key_kind(et)) {
            case 0: chain += 'i'; break;
            case 1: chain += 's'; break;
            case 2: chain += 'f'; break;
            case 4: chain += 'b'; break;   // big：运行时 pa_big_cmp
            default: chain += 'x'; break;
        }
    }
}

// 排序描述符（0.312）：与相等链（每层一个字符、同质）不同，排序要支持
// 定长异构元组的逐位置字典序，所以描述符是自定界前缀树：
//   i/f/s/x = int/bool/None、float、str、机器字（unknown/其它）；
//   u = u64（无符号比较，P1 收尾）；
//   l + 子描述符 = list / 变长元组（逐元素字典序 + 短者小）；
//   t + arity 字节 + 逐位置描述符 = 定长元组。
// 运行时 sort_desc_cmp 按同一格式消费（rt_list.c）。深度/长度预算防
// 病态类型；超限返回 false，调用方退 "x"（机器字，修复前行为）。
bool Lowerer::append_sort_desc(TypePtr t, std::string& d, int depth) {
    if (depth > 12 || d.size() > 400) return false;
    if (!t) { d += 'x'; return true; }
    switch (t->kind) {
        case TyKind::Int:
        case TyKind::Bool:
        case TyKind::None:
            d += 'i';
            return true;
        case TyKind::U64:
            // u64 元素按无符号比（≥2^63 的位模式是负数）。其余定宽落
            // default 的 'x'：槽内规范值下机器字有符号比较逐例等价。
            d += 'u';
            return true;
        case TyKind::Float:
            d += 'f';
            return true;
        case TyKind::Str:
            d += 's';
            return true;
        case TyKind::Big:
            d += 'b';   // 运行时 sort_desc_cmp 用 pa_big_cmp 按值比
            return true;
        case TyKind::List: {
            d += 'l';
            TypePtr et = t->sub.empty() ? t_unknown() : t->sub[0];
            return append_sort_desc(et, d, depth + 1);
        }
        case TyKind::Tuple: {
            if (t->variadic || t->sub.empty()) {
                d += 'l';
                TypePtr et = t->sub.empty() ? t_unknown() : t->sub[0];
                return append_sort_desc(et, d, depth + 1);
            }
            if (t->sub.size() > 255) return false;
            d += 't';
            d += static_cast<char>(static_cast<unsigned char>(t->sub.size()));
            for (const auto& s : t->sub)
                if (!append_sort_desc(s, d, depth + 1)) return false;
            return true;
        }
        default:
            d += 'x';
            return true;
    }
}

VReg Lowerer::lower_container_eq(VReg l, TypePtr lt, VReg r, TypePtr rt) {
    if (!lt || !rt) return kNoReg;
    auto is_seq = [](TypePtr t) {
        return t->kind == TyKind::List || t->kind == TyKind::Tuple;
    };
    if (is_seq(lt) && is_seq(rt)) {
        // list 和 tuple 是不同类型，CPython 里不相等；pyadamas 运行时表示相同，
        // 但静态类型分得清，就按静态类型判。
        bool l_list = lt->kind == TyKind::List;
        bool r_list = rt->kind == TyKind::List;
        if (l_list != r_list) return const_bool(false);
        std::string lc, rc;
        append_elem_chain(lt, lc);
        append_elem_chain(rt, rc);
        // 元素类型不同（list[int] vs list[float] 这种）没法用一条链比，退回指针比较。
        //
        // **例外：一边的元素链是「未知」（全 'x'）时，它不是冲突而是信息缺失** ——
        // 典型来源是「变量声明成裸 list、经裸 list 形参调用后停在 list[unknown]」，
        // 与另一边已知的 list[str] 比较。退回指针比较会让 x == ['fin'] 恒为 False
        // （实测 tests/run/503_async_cancel.py 的 log == ['fin']）。
        // 此时用**已知那一侧的链**：unknown 元素在运行时走动态分派，
        // 与 pa_list_eq 的链式比较并不冲突。
        if (lc != rc) {
            auto all_unknown = [](const std::string& c) {
                return !c.empty() && c.find_first_not_of('x') == std::string::npos;
            };
            const bool lu = all_unknown(lc), ru = all_unknown(rc);
            if (lu && ru) return kNoReg;            // 两边都是 unknown：保持原行为
            if (lu || ru) {
                // **合并成 'x'，不要用具体那一侧的链**：'x' 在 runtime 走
                // unknown_kind_value_eq（先判 pa_unknown_is_heap，再按内容比），
                // 而具体链（如 's'）会把未知元素直接当 str 指针解引用 ——
                // 实测 x: list = [] 后装 int 再与 ['fin'] 比会段错误。
                lc = "x";
                rc = "x";
            } else {
                return kNoReg;                       // 真冲突（list[int] vs list[float]）
            }
        }
        return call_runtime(RtFn::ListEq, t_bool(), {l, r, const_str(lc)});
    }
    if (lt->kind == TyKind::Dict && rt->kind == TyKind::Dict) {
        std::string lc, rc;
        append_elem_chain(lt, lc);
        append_elem_chain(rt, rc);
        // 同 list 分支：一边全 'x'（信息缺失）时两边都降级成 'x'，
        // 不要退回指针比较 —— 否则裸 dict 变量（dict[unknown]）与
        // 具体 dict 字面量比较恒为 False（实测 x == {'k': 'v'}）。
        // 只降级、不升级：'x' 走运行期探针，安全的。
        if (lc != rc) {
            auto all_unknown = [](const std::string& c) {
                return !c.empty() && c.find_first_not_of('x') == std::string::npos;
            };
            const bool lu = all_unknown(lc), ru = all_unknown(rc);
            if (lu && ru) return kNoReg;
            if (lu || ru) { lc = "x"; rc = "x"; }
            else return kNoReg;
        }
        return call_runtime(RtFn::DictEq, t_bool(), {l, r, const_str(lc)});
    }
    if (lt->kind == TyKind::Set && rt->kind == TyKind::Set) {
        return call_runtime(RtFn::SetEq, t_bool(), {l, r});
    }
    if (lt->kind == TyKind::Range && rt->kind == TyKind::Range) {
        // range 按边界比，不物化
        return call_runtime(RtFn::RangeEq, t_bool(), {l, r});
    }
    return kNoReg;
}

}  // namespace pyadamas
