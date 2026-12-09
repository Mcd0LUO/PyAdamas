// typecheck/call_forms.cpp —— call 按被调表达式形态拆分
#include "typecheck/typecheck.h"
#include <cstdio>

#include "common/re_groups.h"

#include "model/module_info.h"
#include "common/pa_format.h"

namespace pyadamas {

// call_value.cpp —— 值调用类型检查（0.818 从 call_forms.cpp 拆出）

TypePtr TypeChecker::call_value(Call& c) {
    auto ft = expr(*c.func);
    if (is_unknown(ft)) {
        for (auto& arg : c.args) expr(*arg);
        for (auto& kw : c.keywords) expr(*kw.value);
        return t_unknown();
    }
    if (ft->kind == TyKind::BoundMethod) return method_call(ft->sub[0], ft->name, c);
    if (ft->kind == TyKind::Struct) {
        // 值类型构造：Point(1.0, 2.0)，按字段声明顺序逐位置传参。
        auto st = ft->st;
        if (!st) {
            for (auto& arg : c.args) expr(*arg);
            for (auto& kw : c.keywords) expr(*kw.value);
            return t_unknown();
        }
        if (!c.keywords.empty())
            err(c.line, c.col, "struct constructor does not take keyword arguments");
        for (auto& kw : c.keywords) expr(*kw.value);
        if (c.args.size() != st->fields.size()) {
            err(c.line, c.col,
                pa_format("'{}' takes {} positional argument{} but {} were given",
                            st->name, st->fields.size(),
                            st->fields.size() == 1 ? "" : "s", c.args.size()),
                "E2003");
        }
        for (size_t i = 0; i < c.args.size() && i < st->fields.size(); ++i) {
            TypePtr at = expr(*c.args[i]);
            const auto& f = st->fields[i];
            if (!assignable(f.ty, at))
                err(c.args[i]->line, c.args[i]->col,
                    pa_format("field '{}' of '{}' expects '{}', got '{}'", f.name,
                                st->name, type_name(f.ty), type_name(at)),
                    "E2002");
        }
        for (size_t i = st->fields.size(); i < c.args.size(); ++i) expr(*c.args[i]);
        return mk_struct(st);
    }
    bool class_value = ft->kind == TyKind::ClassObj;
    if (class_value && !ft->sub.empty() && ft->sub[0]) ft = ft->sub[0];
    // P4（lang_gaps）：异常类对象值当构造器（E = ValueError; E("x")）→
    // 异常值。类型名取内层 Exception[name]；运行期从类对象读名字构造。
    if (class_value && ft->kind == TyKind::Exception) {
        for (auto& arg : c.args) expr(*arg);
        for (auto& kw : c.keywords) expr(*kw.value);
        return mk_exception(ft->name);
    }
    // P4：自定义 pass-only 异常类对象值（M = MyErr; M("x")）→ 扁平异常值。
    // 富异常类走下面的实例构造（vtable 对象）。
    if (class_value && ft->kind == TyKind::Class && ft->cls &&
        ft->cls->is_exception_class && !ft->cls->is_rich_exception) {
        for (auto& arg : c.args) expr(*arg);
        for (auto& kw : c.keywords) expr(*kw.value);
        return mk_exception(ft->cls->name);
    }
    if (ft->kind == TyKind::Class) {
        // 类类型既可能是类本身，也可能是实例值：类名以外的来源
        // （变量、调用结果）都是实例，调用走 __call__。
        // 类名的来源是「构造」，其余任何形态（变量、下标 a[0]、属性、调用结果…）
        // 都是**实例值**，调用必须走 __call__。0.953 前这里只把 Call 形态当实例，
        // 于是 a[0]() / d[1]() 被误当成重新构造 —— 静默错值（实测打印 <C object>
        // 而不是 __call__ 的返回值）。
        bool is_instance = !class_value;
        if (!class_value)
            if (auto* cn = dynamic_cast<Name*>(c.func.get()))
                is_instance = !name_is_class(*cn);
        if (is_instance) {
            const MethodInfo* cm = ft->cls ? ft->cls->method("__call__") : nullptr;
            if (!ft->cls || !cm || !cm->call_sig) {
                // 类实例无 __call__：可能是「类名当值」被误推成实例（
                // Fraction(...) 这类），保守放行返回 unknown。
                for (auto& arg : c.args) expr(*arg);
                for (auto& kw : c.keywords) expr(*kw.value);
                return t_unknown();
            }
            return check_args(cm->call_sig, c);
        }
        // 构造：分配 + 字段初值 + 调 __init__。参数按 __init__ 的
        // 调用签名检查（已去掉 self），返回值是实例。
        auto cls = ft->cls;
        if (!cls) {
            for (auto& arg : c.args) expr(*arg);
            for (auto& kw : c.keywords) expr(*kw.value);
            return t_unknown();
        }
        if (!cls->complete && cls != cur_class_) {
            // 类体还没检查到：按未知放行，别把「先使用后定义」判死
            for (auto& arg : c.args) expr(*arg);
            for (auto& kw : c.keywords) expr(*kw.value);
            return mk_class(cls);
        }
        // abc：含未实现抽象方法的类不能实例化（CPython 在构造点抛 TypeError）。
        if (auto abs = unimplemented_abstract(cls); !abs.empty()) {
            err(c.line, c.col,
                pa_format("cannot instantiate abstract class '{}' (abstract method '{}' "
                            "is not implemented)",
                            cls->name, abs));
            for (auto& arg : c.args) expr(*arg);
            for (auto& kw : c.keywords) expr(*kw.value);
            return mk_class(cls);
        }
        // enum 构造：Color(1) 是按值反查成员（CPython EnumMeta.__call__）。
        // P1：实参形状与值类型由 check_enum_call 统一校验。
        if (cls->is_enum) {
            check_enum_call(cls, c);
            return mk_class(cls);
        }
        if (cls->has_init) {
            if (auto* im = cls->method("__init__"); im && im->call_sig)
                check_args(im->call_sig, c);
            else
                for (auto& arg : c.args) expr(*arg);
        } else {
            // 没有 __init__：CPython 对带实参的实例化报 TypeError。以前
            // 为了 uuid.SafeUUID 一律放过——但 SafeUUID 其实是 @simple_enum
            // 生成的枚举，SafeUUID(0) 是 Enum 的值查找，根本不是「无
            // __init__ 带参实例化」。真正的来源是 @dataclass（装饰器在
            // 运行期合成 __init__，静态看不到）。所以恢复检查，只对
            // dataclass 和基类来源未知（is_open）的类放行。
            // @dataclass 的 __init__ 只有 lang-gaps 门控打开时才会在
            // typecheck/dataclass.cpp 里合成。门控关时它只是一个恒等装饰器，
            // 放行带参构造等于**静默丢参**（P(1) 得到 x == 0）。宁可在
            // 编译期拒绝，也不要生成错值。
            if ((!c.args.empty() || !c.keywords.empty()) && !cls->is_open() &&
                !(cls->is_dataclass && lang_gaps_enabled()))
                err(c.line, c.col,
                    pa_format("'{}' takes no arguments (no __init__)", cls->name));
            for (auto& arg : c.args) expr(*arg);
            for (auto& kw : c.keywords) expr(*kw.value);
        }
        return mk_class(cls);
    }
    if (ft->kind == TyKind::TypeObj) {
        // type(self)(...)：动态类型实例化。类型对象当构造器调用，
        // 结果类型静态未知，conservative 返回 unknown。
        for (auto& arg : c.args) expr(*arg);
        for (auto& kw : c.keywords) expr(*kw.value);
        return t_unknown();
    }
    if (ft->kind != TyKind::Func) {
        err(c.line, c.col, pa_format("'{}' object is not callable", type_name(ft)));
        for (auto& arg : c.args) expr(*arg);
        for (auto& kw : c.keywords) expr(*kw.value);
        return t_unknown();
    }
    return check_args(ft->fn, c);
    }

}  // namespace pyadamas
