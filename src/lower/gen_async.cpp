// lower/gen_async.cpp —— async for 与可挂起函数编译
#include "lower/impl.h"
#include "common/pa_format.h"
#include "typecheck/types.h"

namespace pyadamas {

void Lowerer::lower_async_for(For& f, VReg seq, TypePtr seq_ty) {
    // 自定义 __aiter__：先调用拿到异步迭代器，再按它的类型驱动。
    if (seq_ty && seq_ty->kind == TyKind::Class && seq_ty->cls) {
        const MethodInfo* ai = seq_ty->cls->method("__aiter__");
        if (!ai) {
            err(f.iter->line, f.iter->col,
                pa_format("async for requires an async generator or a class with "
                            "__aiter__, got '{}'",
                            type_name(seq_ty)));
            return;
        }
        TypePtr rt = t_unknown();
        if (ai->call_sig && ai->call_sig->ret) rt = ai->call_sig->ret;
        if (ai->decorated && ai->decorated_ty && ai->decorated_ty->kind == TyKind::Func &&
            ai->decorated_ty->fn && ai->decorated_ty->fn->ret)
            rt = ai->decorated_ty->fn->ret;
        VReg iter = kNoReg;
        if (ai->decorated) {
            iter = dunder_call(seq, seq_ty, "__aiter__", {}, nullptr);
        } else if (ai->slot >= 0) {
            Inst vc;
            vc.op = IrOp::VCall;
            vc.a = seq;
            vc.imm = ai->slot;
            iter = def_heap(rt, std::move(vc));
        }
        if (iter == kNoReg) {
            err(f.iter->line, f.iter->col,
                pa_format("__aiter__ on '{}' must be an instance method",
                            seq_ty->cls->name));
            return;
        }
        seq = iter;
        seq_ty = rt;
    }
    TypePtr et = t_unknown();
    const MethodInfo* ne = nullptr;
    bool use_anext = false;
    if (seq_ty && seq_ty->kind == TyKind::AsyncGenerator) {
        et = seq_ty->sub.empty() ? t_unknown() : seq_ty->sub[0];
    } else if (seq_ty && seq_ty->kind == TyKind::Class && seq_ty->cls &&
               (ne = seq_ty->cls->method("__anext__")) != nullptr) {
        // __aiter__ 返回自身（或另一个异步迭代器）：每轮 await __anext__()。
        TypePtr nt = ne->call_sig ? ne->call_sig->ret : nullptr;
        if (ne->decorated && ne->decorated_ty && ne->decorated_ty->kind == TyKind::Func &&
            ne->decorated_ty->fn)
            nt = ne->decorated_ty->fn->ret;
        if (nt && nt->kind == TyKind::Coroutine)
            et = nt->sub.empty() ? t_unknown() : nt->sub[0];
        use_anext = true;
    } else if (seq_ty && seq_ty->kind != TyKind::Unknown) {
        err(f.iter->line, f.iter->col,
            pa_format("async for requires an async generator or a class with "
                        "__aiter__, got '{}'",
                        type_name(seq_ty)));
        return;
    }
    // 挂起会丢 vreg：序列落帧槽。
    int seq_slot = -1;
    TypePtr sst = seq_ty ? seq_ty : t_unknown();
    if (st_->is_generator) {
        seq_slot = new_temp_slot(sst);
        store_slot(seq_slot, seq);
    }
    auto seq_val = [&]() { return seq_slot >= 0 ? load_slot(seq_slot, sst) : seq; };

    int hs_slot = new_temp_slot(t_int());
    int next_try = new_block("afor.next");
    int fetch = new_block("afor.fetch");
    int land = new_block("afor.land");
    int reraise_b = new_block("afor.reraise");
    int body = new_block("afor.body");
    int end = new_block("afor.end");
    int orelse = f.orelse.empty() ? end : new_block("afor.else");

    {
        Inst j;
        j.op = IrOp::Jump;
        j.target = next_try;
        emit(std::move(j));
    }

    switch_to(next_try);
    VReg h = call_runtime(RtFn::HandlerPush, t_int(), {});
    store_slot(hs_slot, h);
    VReg sj = setjmp_handler(hs_slot);
    {
        Inst br;
        br.op = IrOp::Branch;
        br.a = sj;
        br.target = land;
        br.target2 = fetch;
        emit(std::move(br));
    }

    // 这一层 handler 保护「__anext__ + await」，异常（含 StopAsyncIteration）
    // 由 landing 分派；挂起时它和普通 try 一样会被摘下/重挂。
    FuncCtx::Cleanup cf;
    cf.kind = FuncCtx::Cleanup::Kind::Handler;
    cf.handler_slot = hs_slot;
    cf.land = land;
    st_->cleanups.push_back(cf);

    switch_to(fetch);
    VReg w = kNoReg;
    if (use_anext) {
        if (ne->decorated) {
            w = dunder_call(seq_val(), seq_ty, "__anext__", {}, nullptr);
        } else if (ne->slot >= 0) {
            Inst vc;
            vc.op = IrOp::VCall;
            vc.a = seq_val();
            vc.imm = ne->slot;
            w = def_heap(mk_coroutine(et), std::move(vc));
        }
        if (w == kNoReg) {
            err(f.iter->line, f.iter->col,
                pa_format("__anext__ on '{}' must be an async instance method",
                            seq_ty->cls->name));
            return;
        }
    } else {
        Inst call;
        call.op = IrOp::CallRt;
        call.imm = static_cast<int64_t>(RtFn::AsyncGenANext);
        call.args = {seq_val()};
        w = def_heap(mk_coroutine(et), std::move(call));
    }
    VReg val = suspend_on_awaitable(w, et, f.line, f.col,
                                    static_cast<size_t>(-1), false);
    st_->cleanups.pop_back();
    call_void(RtFn::HandlerLeave, {load_slot(hs_slot, t_int())});
    // handler 已离开，现在才能把到手的堆值挂到临时栈（语句末释放）。
    if (ir_is_heap(et)) push_temp(val);
    assign_to(*f.target, val, et);
    {
        Inst j;
        j.op = IrOp::Jump;
        j.target = body;
        emit(std::move(j));
    }

    switch_to(land);
    call_void(RtFn::HandlerLeave, {load_slot(hs_slot, t_int())});
    VReg m = call_runtime(RtFn::ExcMatches, t_bool(), {const_str("StopAsyncIteration")});
    int stop_ok = new_block("afor.stop");
    {
        Inst br;
        br.op = IrOp::Branch;
        br.a = m;
        br.target = stop_ok;
        br.target2 = reraise_b;
        emit(std::move(br));
    }
    switch_to(reraise_b);
    call_void(RtFn::ExcReraise, {});
    end_unreachable();
    switch_to(stop_ok);
    call_void(RtFn::ExcClear, {});
    {
        Inst j;
        j.op = IrOp::Jump;
        j.target = orelse;
        emit(std::move(j));
    }

    switch_to(body);
    st_->loops.push_back({end, next_try});
    st_->loop_cleanup_depth.push_back(st_->cleanups.size());
    stmts(f.body);
    st_->loops.pop_back();
    st_->loop_cleanup_depth.pop_back();
    if (!terminated()) {
        Inst j;
        j.op = IrOp::Jump;
        j.target = next_try;
        emit(std::move(j));
    }

    switch_to(orelse);
    if (!f.orelse.empty()) {
        stmts(f.orelse);
        if (!terminated()) {
            Inst j;
            j.op = IrOp::Jump;
            j.target = end;
            emit(std::move(j));
        }
    }
    switch_to(end);
}

// 生成器/协程 = resume 状态机 + 创建包装。
//   resume: 槽位在堆帧里，入口按 state 分发到续跑块；
//   包装:   普通函数，按原签名收参，分配帧、把实参 retain 进帧槽、
//           绑定闭包环境，返回生成器/协程对象。函数值指向包装。
}  // namespace pyadamas
