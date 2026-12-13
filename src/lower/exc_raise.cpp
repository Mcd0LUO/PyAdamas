// lower/exc.cpp —— 语句降级：try/except/finally、raise、import
#include <limits>
#include "lower/impl.h"
#include "common/pa_format.h"
#include <cstdlib>
#include "typecheck/tc_query.h"

namespace pyadamas {

// exc_raise.cpp —— raise 降级（0.791 从 exc.cpp 拆出）

void Lowerer::lower_raise(Raise& r) {
    // 显式和隐式异常都由保护区展开；在 raise 处抢跑 finally 会跳过内层匹配。
    if (!r.exc) {
        if (r.cause) {
            err(r.line, r.col, "'raise from' requires an exception");
            return;
        }
        call_void(raise_rt(RtFn::Reraise), {});
        return;
    }

    // 先求异常对象，再求 cause；任一表达式抛出时都由同一条展开路径处理。
    auto lower_cause = [&]() -> VReg {
        if (!r.cause) return const_int(0);
        TypePtr ct = tc_.type_of(r.cause.get());
        VReg cause = expr(*r.cause);
        // 显式 None 清除旧 cause，不能与省略 from（保留）混用。
        if (ct && ct->kind == TyKind::None) return const_int(1);
        bool flat_exc = ct && ct->kind == TyKind::Class && ct->cls &&
                        ct->cls->is_exception_class && !ct->cls->is_rich_exception;
        if (!ct || (ct->kind != TyKind::Exception && ct->kind != TyKind::Unknown &&
                    !flat_exc))
            err(r.cause->line, r.cause->col, "raise from requires an exception or None");
        return cause;
    };
    TypePtr xt = tc_.type_of(r.exc.get());

    // 富异常（自定义异常类有字段/方法）：构造真实例后抛实例。
    if (xt && xt->kind == TyKind::Class && xt->cls && xt->cls->is_rich_exception) {
        VReg inst = expr(*r.exc);
        if (r.cause) (void)lower_cause();
        call_void(RtFn::RaiseInstance, {inst, const_str(xt->cls->name)});
        return;
    }

    // pass-only 实例和类名的静态类型都可能是 Class。裸类名、直接构造
    // （包括 lib.Error(...)）仍走以下按注册名抛出路径；实例变量则传值。
    std::string type;
    Expr& e = *r.exc;
    Expr& ctor_name = e.kind == ExprKind::Call ? *static_cast<Call&>(e).func : e;
    const bool flat_value = xt && xt->kind == TyKind::Class && xt->cls &&
                            xt->cls->is_exception_class && !exc_type_name(ctor_name, type);
    if ((xt && xt->kind == TyKind::Exception) || flat_value) {
        VReg v = expr(*r.exc);
        call_void(raise_rt(RtFn::RaiseValueFrom), {v, lower_cause()});
        return;
    }
    // P4（lang_gaps）：异常类对象值当 raise 目标（E = ValueError; raise E）。
    // 运行期从类对象读名字构造异常值再抛（静态内层名可能因形参回填过期）。
    // 内建异常类内层是 Exception[name]；自定义 pass-only 异常类内层是
    // Class[异常类]（富异常类值走下面的实例构造分支）。
    if (xt && xt->kind == TyKind::ClassObj && !xt->sub.empty() && xt->sub[0]) {
        TypePtr inner = xt->sub[0];
        ClassInfo* icls = inner->kind == TyKind::Class ? inner->cls : nullptr;
        bool flat_exc = inner->kind == TyKind::Exception ||
                        (icls && icls->is_exception_class && !icls->is_rich_exception);
        if (flat_exc) {
            VReg cls = expr(*r.exc);
            Inst mk;
            mk.op = IrOp::CallRt;
            mk.imm = static_cast<int64_t>(RtFn::ExcClassValueNew);
            mk.args = {cls, const_int(0)};
            std::string en = inner->kind == TyKind::Exception ? inner->name : icls->name;
            VReg v = def_heap(mk_exception(en), std::move(mk));
            call_void(raise_rt(RtFn::RaiseValueFrom), {v, lower_cause()});
            return;
        }
        if (icls && icls->is_exception_class && icls->is_rich_exception &&
            class_state_.classes_.count(icls->name)) {
            // 富异常类值裸 raise：零参构造实例后抛实例。
            Call ctor;
            ctor.line = r.line;
            ctor.col = r.col;
            ctor.func = std::make_unique<Name>(icls->name);
            VReg inst = lower_construct(ctor, class_state_.classes_[icls->name]);
            if (r.cause) (void)lower_cause();
            call_void(RtFn::RaiseInstance, {inst, const_str(icls->name)});
            return;
        }
    }
    VReg msg = kNoReg;
    if (e.kind == ExprKind::Name) {
        if (!exc_type_name(e, type)) {
            err(e.line, e.col, "raise requires an exception name or instance");
            return;
        }
    } else if (e.kind == ExprKind::Attribute) {
        // 裸 raise lib.LibError：模块属性形式的异常类。
        if (!exc_type_name(e, type)) {
            err(e.line, e.col, "raise requires an exception name or instance");
            return;
        }
    } else if (e.kind == ExprKind::Call) {
        auto& c = static_cast<Call&>(e);
        if (c.func->kind != ExprKind::Name && c.func->kind != ExprKind::Attribute) {
            err(e.line, e.col, "raise requires an exception name or instance");
            return;
        }
        if (!exc_type_name(*c.func, type)) {
            err(e.line, e.col, "raise requires an exception name or instance");
            return;
        }
        // CPython：raise 的异常构造不接受关键字参数（TypeError）。原来这里只求值
        // 副作用、静默丢弃，等于把用户写错的东西吞掉。
        if (!c.keywords.empty()) {
            err(c.line, c.col, "raise does not accept keyword arguments");
            return;
        }
        // 多位置参：逐个字符串化收集成 list[str]，交给运行期建 args 和消息。
        // 单参数保持旧语义（消息=str，e.args == [msg]），避免行为回归。
        if (c.args.size() > 1) {
            TypePtr lt = mk_list(t_str());
            VReg arglist = call_runtime(
                RtFn::ListNew, lt,
                {const_int(static_cast<int64_t>(c.args.size())),
                 const_int(list_kind_filled(lt))});
            push_temp(arglist);
            for (auto& arg : c.args) {
                TypePtr mt = tc_.type_of(arg.get());
                VReg raw = expr(*arg);
                VReg sm = convert_to(raw, mt, t_str());
                retain_elem(sm, 1);
                call_void(RtFn::ListAppend, {arglist, sm, const_int(1)});
            }
            if (r.cause) {
                Inst in;
                in.op = IrOp::CallRt;
                in.imm = static_cast<int64_t>(RtFn::ExcValueNewArgs);
                in.args = {const_str(type), arglist};
                VReg v = def_heap(mk_exception(type), std::move(in));
                call_void(raise_rt(RtFn::RaiseValueFrom), {v, lower_cause()});
            } else {
                call_void(RtFn::RaiseArgs, {const_str(type), arglist});
            }
            return;
        }
        if (!c.args.empty()) {
            TypePtr mt = tc_.type_of(c.args[0].get());
            if (mt && (mt->kind == TyKind::List || mt->kind == TyKind::Tuple ||
                       mt->kind == TyKind::Dict || mt->kind == TyKind::Set ||
                       mt->kind == TyKind::Class || mt->kind == TyKind::Func)) {
                err(c.args[0]->line, c.args[0]->col,
                    "exception message must be a string or scalar");
                return;
            }
            VReg raw = expr(*c.args[0]);
            msg = convert_to(raw, mt, t_str());
        }
    } else {
        err(e.line, e.col, "raise requires a built-in exception name");
        return;
    }
    if (msg == kNoReg) msg = const_int(0);
    if (r.cause) {
        Inst in;
        in.op = IrOp::CallRt;
        in.imm = static_cast<int64_t>(RtFn::ExcValueNew);
        in.args = {const_str(type), msg};
        VReg v = def_heap(mk_exception(type), std::move(in));
        call_void(raise_rt(RtFn::RaiseValueFrom), {v, lower_cause()});
        return;
    }
    call_void(raise_rt(RtFn::Raise), {const_str(type), msg});
}

}  // namespace pyadamas
