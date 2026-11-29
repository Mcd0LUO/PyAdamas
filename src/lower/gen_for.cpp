// lower/gen.cpp —— 生成器/协程：yield 与 for 生成器
#include "lower/impl.h"
#include "common/pa_format.h"
#include <functional>
#include <algorithm>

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

}  // namespace pyadamas
