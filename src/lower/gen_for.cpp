// lower/gen.cpp —— 生成器/协程：yield 与 for 生成器
#include "lower/impl.h"
#include "common/pa_format.h"
#include <functional>
#include <algorithm>
#include "typecheck/typecheck.h"

namespace pyadamas {

// gen_for.cpp —— 生成器转 list 与 for-gen 降级（0.820 从 gen.cpp 拆出）

VReg Lowerer::gen_to_list(VReg gen, TypePtr gen_ty) {
    TypePtr et = (gen_ty && !gen_ty->sub.empty()) ? gen_ty->sub[0] : t_unknown();
    TypePtr lt = mk_list(et);
    int ko = list_kind_filled(lt);
    VReg l = call_runtime(RtFn::ListNew, lt, {const_int(0), const_int(ko)});
    push_temp(l);
    int l_slot = new_temp_slot(lt);
    store_slot(l_slot, l);
    TypePtr gt = gen_ty ? gen_ty : t_unknown();
    int g_slot = new_temp_slot(gt);
    store_slot(g_slot, gen);
    int ok_slot = new_temp_slot(t_int());
    store_slot(ok_slot, const_int(0));

    int cond = new_block("genlist.cond");
    int body = new_block("genlist.body");
    int end = new_block("genlist.end");

    Inst j;
    j.op = IrOp::Jump;
    j.target = cond;
    emit(std::move(j));

    switch_to(cond);
    Inst sa;
    sa.op = IrOp::SlotAddr;
    sa.idx = Operand::slot(ok_slot);
    VReg okp = def(t_unknown(), std::move(sa));
    Inst call;
    call.op = IrOp::CallRt;
    call.imm = static_cast<int64_t>(RtFn::GenNextOpt);
    call.args = {load_slot(g_slot, gt), okp};
    // 返回的是机器字（浮点也是位模式），vreg 类型只能记 unknown。
    VReg ev = def(t_unknown(), std::move(call));
    ev = retype(ev, et);
    Inst br;
    br.op = IrOp::Branch;
    br.a = load_slot(ok_slot, t_int());
    br.target = body;
    br.target2 = end;
    emit(std::move(br));

    switch_to(body);
    retain_elem(ev, ko);
    call_void(RtFn::ListAppend, {load_slot(l_slot, lt), ev, const_int(ko)});
    // 元素引用已经转给列表，产生者的那份立即还掉，否则循环里一路累积。
    // unknown 元素同口径（retain_elem 已按探针补了列表那份）。
    if (ir_is_heap(et)) call_void(RtFn::RcDec, {ev});
    else if (is_unknown(et)) call_void(RtFn::RcDecUnknown, {ev});
    Inst jb;
    jb.op = IrOp::Jump;
    jb.target = cond;
    emit(std::move(jb));

    switch_to(end);
    return load_slot(l_slot, lt);
}

// 生成器流式迭代：每取一个元素就交给 body，不建中间列表。
void Lowerer::emit_gen_for_each(VReg gen, TypePtr gen_ty,
                                const std::function<void(VReg, TypePtr, int, int)>& body) {
    TypePtr et = (gen_ty && !gen_ty->sub.empty()) ? gen_ty->sub[0] : t_unknown();
    TypePtr gt = gen_ty ? gen_ty : t_unknown();
    int g_slot = new_temp_slot(gt);
    store_slot(g_slot, gen);
    int ok_slot = new_temp_slot(t_int());
    store_slot(ok_slot, const_int(0));

    int cond = new_block("genfor.cond");
    int b = new_block("genfor.body");
    int end = new_block("genfor.end");

    Inst j;
    j.op = IrOp::Jump;
    j.target = cond;
    emit(std::move(j));

    switch_to(cond);
    Inst sa;
    sa.op = IrOp::SlotAddr;
    sa.idx = ok_slot;
    VReg okp = def(t_unknown(), std::move(sa));
    Inst call;
    call.op = IrOp::CallRt;
    call.imm = static_cast<int64_t>(RtFn::GenNextOpt);
    call.args = {load_slot(g_slot, gt), okp};
    VReg ev = def(t_unknown(), std::move(call));
    ev = retype(ev, et);
    Inst br;
    br.op = IrOp::Branch;
    br.a = load_slot(ok_slot, t_int());
    br.target = b;
    br.target2 = end;
    emit(std::move(br));

    switch_to(b);
    // 元素引用转进槽里，下一轮覆盖时自动释放；body 借槽里的值，
    // 提前跳出（any/all 短路）也不会漏掉这一份。
    int ev_slot = new_temp_slot(et);
    store_slot(ev_slot, ev);
    if (ir_is_heap(et)) call_void(RtFn::RcDec, {ev});
    else if (is_unknown(et)) call_void(RtFn::RcDecUnknown, {ev});
    body(load_slot(ev_slot, et), et, cond, end);
    if (!terminated()) {
        Inst jb;
        jb.op = IrOp::Jump;
        jb.target = cond;
        emit(std::move(jb));
    }
    switch_to(end);
}

void Lowerer::lower_for_gen(For& f, VReg seq, TypePtr seq_ty) {
    TypePtr et = seq_ty->sub.empty() ? t_unknown() : seq_ty->sub[0];
    // 生成器里 vreg 不跨 yield：序列落槽，每次重新读。
    int seq_slot = -1;
    if (st_->is_generator) {
        seq_slot = new_temp_slot(seq_ty);
        store_slot(seq_slot, seq);
    }
    auto seq_val = [&]() { return seq_slot >= 0 ? load_slot(seq_slot, seq_ty) : seq; };

    int ok_slot = new_temp_slot(t_int());
    store_slot(ok_slot, const_int(0));

    int cond = new_block("for.gen.cond");
    int body = new_block("for.gen.body");
    int end = new_block("for.gen.end");
    int orelse = f.orelse.empty() ? end : new_block("for.gen.else");

    // 每轮清理（0.615）：GenNextOpt 取出的元素会 push_temp，循环体里的临时值
    // 也一样。没有 mark 的话这些引用一直堆到整条 for 结束——实测 200 万轮
    // yield 40 字节字符串时峰值 RSS 341MB（≈170 字节/轮）。
    int loop_mark_block = -1;
    size_t loop_mark_pos = 0;
    VReg loop_mark = st_->is_generator ? kNoReg : rc_mark_at(loop_mark_block, loop_mark_pos);
    auto clean = [&]() {
        if (st_->is_generator) cleanup_gen_mark();
        else rc_cleanup(loop_mark);
    };

    Inst j;
    j.op = IrOp::Jump;
    j.target = cond;
    emit(std::move(j));

    switch_to(cond);
    // 先清上一轮（本轮的 ev 还没产生，清在这里才不会误释放）。
    clean();
    Inst sa;
    sa.op = IrOp::SlotAddr;
    sa.idx = ok_slot;
    VReg okp = def(t_unknown(), std::move(sa));
    Inst call;
    call.op = IrOp::CallRt;
    call.imm = static_cast<int64_t>(RtFn::GenNextOpt);
    call.args = {seq_val(), okp};
    // 返回的是机器字（浮点也是位模式），vreg 类型只能记 unknown。
    VReg ev = def(t_unknown(), std::move(call));
    ev = retype(ev, et);
    if (ir_is_heap(et)) push_temp(ev);
    else if (is_unknown(et)) push_temp_unknown(ev);
    VReg ok = load_slot(ok_slot, t_int());
    Inst br;
    br.op = IrOp::Branch;
    br.a = ok;
    br.target = body;
    br.target2 = orelse;
    emit(std::move(br));

    switch_to(body);
    assign_to(*f.target, ev, et);
    st_->loops.push_back({end, cond});
    st_->loop_cleanup_depth.push_back(st_->cleanups.size());
    stmts(f.body);
    st_->loops.pop_back();
    st_->loop_cleanup_depth.pop_back();
    if (!terminated()) {
        Inst jj;
        jj.op = IrOp::Jump;
        jj.target = cond;
        emit(std::move(jj));
    }

    switch_to(orelse);
    clean();  // 最后一轮的临时值
    if (!f.orelse.empty()) {
        stmts(f.orelse);
        if (!terminated()) {
            Inst jj;
            jj.op = IrOp::Jump;
            jj.target = end;
            emit(std::move(jj));
        }
    }
    switch_to(end);
}


// 0.952：**用户类的经典迭代器协议**（`__iter__` 返回 self + `__next__`）。
//
// 现状缺口：`for` 的类分支只支持「`__iter__` 返回内建容器/生成器」，返回自身时
// 返回值停在 Class 上，被 `cannot iterate over ... in the code generator` 拒绝
// （`io.StringIO` 这类标准形状）。
//
// 形状照 `gen_async.cpp` 的 `async for` 改同步版：每轮在 handler 保护区里调
// `__next__`，StopIteration 视为正常结束（跳 orelse/end），其它异常原样重抛。
//
// **RC 陷阱（同 async 版）**：handler 区内产生的堆值不能先 push_temp ——
// `pa_handler_leave` 会按 h->mark 清临时栈（rt_exc.c），必须等 HandlerLeave
// 之后再登记所有权。
void Lowerer::lower_for_iter_class(For& f, VReg it, TypePtr it_ty) {
    const MethodInfo* ne = (it_ty && it_ty->cls) ? it_ty->cls->method("__next__") : nullptr;
    if (!ne || ne->slot < 0 || ne->decorated ||
        (ne->call_sig && (!ne->call_sig->pos.empty() || ne->call_sig->varargs ||
                          ne->call_sig->kwargs))) {
        err(f.iter->line, f.iter->col,
            pa_format("cannot iterate over '{}': '__iter__' returned an object without a "
                        "usable '__next__'",
                        type_name(it_ty)));
        return;
    }
    TypePtr et = ne->call_sig ? ne->call_sig->ret : nullptr;
    if (!et) et = t_unknown();
    // 循环变量有显式标注时以标注为准（与 lower_for_seq 同口径）。
    TypePtr tt = tc_.type_of(f.target.get());
    if (tt && tt->kind != TyKind::Unknown) et = tt;

    // 生成器/协程帧里 vreg 不跨 yield：迭代器对象落帧槽。
    int it_slot = -1;
    if (st_->is_generator) {
        it_slot = new_temp_slot(it_ty);
        store_slot(it_slot, it);
    }
    auto it_val = [&]() { return it_slot >= 0 ? load_slot(it_slot, it_ty) : it; };

    int hs_slot = new_temp_slot(t_int());
    int next_try = new_block("for.iter.next");
    int fetch = new_block("for.iter.fetch");
    int land = new_block("for.iter.land");
    int reraise_b = new_block("for.iter.reraise");
    int body = new_block("for.iter.body");
    int end = new_block("for.iter.end");
    int orelse = f.orelse.empty() ? end : new_block("for.iter.else");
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
    FuncCtx::Cleanup cf;
    cf.kind = FuncCtx::Cleanup::Kind::Handler;
    cf.handler_slot = hs_slot;
    cf.land = land;
    st_->cleanups.push_back(cf);

    switch_to(fetch);
    Inst vc;
    vc.op = IrOp::VCall;
    vc.a = it_val();
    vc.imm = ne->slot;
    VReg ev = def(et, std::move(vc));
    st_->cleanups.pop_back();
    call_void(RtFn::HandlerLeave, {load_slot(hs_slot, t_int())});
    // handler 已离开，现在才能把到手的堆值挂到临时栈（语句末释放）。
    if (ir_is_heap(et)) push_temp(ev);
    assign_to(*f.target, ev, et);
    {
        Inst j;
        j.op = IrOp::Jump;
        j.target = body;
        emit(std::move(j));
    }

    switch_to(land);
    call_void(RtFn::HandlerLeave, {load_slot(hs_slot, t_int())});
    VReg m = call_runtime(RtFn::ExcMatches, t_bool(), {const_str("StopIteration")});
    int stop_ok = new_block("for.iter.stop");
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
}  // namespace pyadamas
