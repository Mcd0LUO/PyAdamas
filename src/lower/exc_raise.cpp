// lower/exc.cpp —— 语句降级：try/except/finally、raise、import
#include <limits>
#include "lower/impl.h"
#include "common/pa_format.h"
#include <cstdlib>
#include "typecheck/tc_query.h"

namespace pyadamas {

// exc_raise.cpp —— raise 降级（0.791 从 exc.cpp 拆出）

void Lowerer::lower_raise(Raise& r) {
    // raise 是退出路径，和 return / break / continue 一样必须先跑完活跃清理
    // （except 块的 ExcDone、with 的 __exit__、finally 等）。
    //
    // 原来这里直接 call_void(Reraise) 就 return 了 —— 于是 `except ...: raise`
    // 跳过 ExcDone，pa_exc_accept_value 压的 PyAdamasExcSave 节点永远不释放。
    // ASan 实测 32_exception_value 泄漏 16 字节（正好 sizeof(PyAdamasExcSave)），
    // 运行时计数也印证：accept=6 done=5 reraise=0。
    if (!r.exc) {
        if (r.cause) {
            err(r.line, r.col, "'raise from' requires an exception");
            return;
        }
        // **不能在这里跑 emit_cleanup_exits**：裸 `raise` 重抛的正是
        // `current_exc`，而清理项里的 ExcDone 会把它 free 掉，于是运行时
        // 报 "No active exception to reraise"（实测 119_gen_except_suspend）。
        //
        // save 节点的释放交给 pa_exc_reraise 自己在 longjmp 前做 ——
        // 那里能安全地恢复 current_exc 到外层值。
        //
        // 但 handler 体里登记的内联 finally 体还是要跑（`except E: raise` 也要
        // 走 finally，CPython 如此）。只跑 FinallyBody，绝不碰 ExcDone ——
        // 前者不涉及 current_exc，后者会把它 free 掉。
        int inner_fin = -1;
        for (size_t i = 0; i < st_->cleanups.size(); ++i)
            if (st_->cleanups[i].kind == FuncCtx::Cleanup::Kind::FinallyBody)
                inner_fin = static_cast<int>(i);
        if (inner_fin >= 0) {
            const size_t idx = static_cast<size_t>(inner_fin);
            auto* fbody = st_->cleanups[idx].body;
            if (fbody) {
                auto saved = st_->cleanups;
                st_->cleanups.resize(idx);
                stmts(*fbody);
                st_->cleanups = std::move(saved);
            }
        }
        call_void(raise_rt(RtFn::Reraise), {});
        return;
    }
    // 显式 `raise X` 在 **except/handler 体里**要先跑一遍待处理的 finally 体。
    //
    // 结构化的 finally 只覆盖「try 保护区里抛出来」的情况：进入 handler 时
    // 已经 pa_eh_leave 出了保护区，handler 体里再 raise 就不会经过本 try 的
    // landing pad 了。所以 handler 体降级时会给 `Cleanup::FinallyBody` 登记一份
    // 内联的 finally 体（return/break/continue 靠它跑），raise 也必须用它，
    // 否则 `except E: raise OtherError()` 会跳过 finally。
    //
    // 只在「确实登记了 FinallyBody」时才跑：普通 try 体里的 raise 由结构化
    // 展开自己跑 finally，这里再跑一次就会打印两遍（实测过）。
    // 只跑到**最内层那一份** FinallyBody 为止：更外层的 try 还在保护区里，
    // 它们的 finally 会由结构化展开自己跑，这里顺手跑掉就会打印两遍
    // （嵌套形态实测过：C-outer-fin 出现两次）。
    int inner_fin = -1;
    for (size_t i = 0; i < st_->cleanups.size(); ++i)
        if (st_->cleanups[i].kind == FuncCtx::Cleanup::Kind::FinallyBody)
            inner_fin = static_cast<int>(i);
    if (inner_fin >= 0) emit_cleanup_exits(static_cast<size_t>(inner_fin));

    VReg cause = kNoReg;
    if (r.cause) {
        TypePtr ct = tc_.type_of(r.cause.get());
        if (ct && ct->kind == TyKind::None) {
            cause = const_int(0);
        } else {
            cause = expr(*r.cause);
            // pass-only 自定义异常类实例静态类型是 Class，但这里的 expr()
            // 走异常构造器路径，产出扁平异常值（PyAdamasExcValue），可直接
            // 作为 cause。富异常实例没有扁平值表示，维持原诊断。
            bool flat_exc = ct && ct->kind == TyKind::Class && ct->cls &&
                            ct->cls->is_exception_class && !ct->cls->is_rich_exception;
            if (!ct || (ct->kind != TyKind::Exception && ct->kind != TyKind::Unknown &&
                        !flat_exc))
                err(r.cause->line, r.cause->col,
                    "raise from requires an exception or None");
        }
    }
    TypePtr xt = tc_.type_of(r.exc.get());

    // 富异常（自定义异常类有字段/方法）：构造真实例后抛实例。

    if (xt && xt->kind == TyKind::Class && xt->cls && xt->cls->is_rich_exception) {

        VReg inst = expr(*r.exc);

        call_void(RtFn::RaiseInstance, {inst, const_str(xt->cls->name)});
        return;

    }

    if (xt && xt->kind == TyKind::Exception) {
        VReg v = expr(*r.exc);
        call_void(raise_rt(RtFn::RaiseValueFrom), {v, cause == kNoReg ? const_int(0) : cause});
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
            call_void(raise_rt(RtFn::RaiseValueFrom), {v, cause == kNoReg ? const_int(0) : cause});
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
            call_void(RtFn::RaiseInstance, {inst, const_str(icls->name)});
            return;
        }
    }
    std::string type;
    VReg msg = kNoReg;
    Expr& e = *r.exc;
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
            call_void(RtFn::RaiseArgs, {const_str(type), arglist});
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
    if (msg == kNoReg) msg = const_str("");
    if (cause != kNoReg) {
        Inst in;
        in.op = IrOp::CallRt;
        in.imm = static_cast<int64_t>(RtFn::ExcValueNew);
        in.args = {const_str(type), const_int(0)};
        VReg v = def_heap(mk_exception(type), std::move(in));
        call_void(raise_rt(RtFn::RaiseValueFrom), {v, cause});
        return;
    }
    call_void(raise_rt(RtFn::Raise), {const_str(type), msg});
}

}  // namespace pyadamas
