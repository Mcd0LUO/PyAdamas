// typecheck/call_method.cpp —— 方法表与 method_call
#include "typecheck/typecheck.h"

#include "common/ast.h"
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

        // R38b：按接收者族把原来的单一 1080 行 method_call 拆成 5 个私有辅助函数。
        // 巨型函数让 GCC -O2 的 per-function 趟（calltime functions expansion）超线性膨胀；
        // 各族按 TyKind 互斥分发（返回 nullptr = 该族不处理，继续下一个族），语义零变化。
        if (recv->kind == TyKind::Class)
            return method_call_class_(recv, name, c, self_recv);
        if (auto r = method_call_async_(recv, name, c, a)) return r;
        if (auto r = method_call_seq_(recv, name, c, a)) return r;
        if (auto r = method_call_native_(recv, name, c, a)) return r;
        if (auto r = method_call_native2_(recv, name, c, a)) return r;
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
            static const char* const type_ctor[] = {
                "int", "float", "str", "bool", "bytes", "bytearray", "complex", "set",
                "frozenset", "list", "tuple", "dict",
            };
            static const char* const type_methods[] = {
                "from_bytes", "fromhex", "to_bytes", "bit_length", "as_integer_ratio",
                "is_integer", "decode", "encode",
            };
            if (c.args.size() <= 4 && in_list(recv->fn->name, type_ctor) && in_list(name, type_methods)) {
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


// ───────────────────────── R38b：method_call 的族拆分 ─────────────────────────
// 每个函数只处理一组互斥的 TyKind；返回 nullptr 表示「本族不处理」，调用方继续往下。

TypePtr TypeChecker::method_call_class_(TypePtr recv, const std::string& name, Call& c,
                                        bool self_recv) {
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

}  // namespace pyadamas
