// lower/list_suffix.cpp —— B2（0.849）：`rest = []; copy_range(rest, src, lo, hi); src = rest`
// 的唯一持有者原地后缀收缩。
//
// 门控 PYADAMAS_LIST_SUFFIX=1（**默认关**）；关掉时 IR/asm 逐字节不变。
//
// 降级后的形状（queue_sim 实测，跨两个块）：
//   %m   = list.new{}                 ; rest = []（每轮新分配）
//   %old = load.slot d
//          store.slot d, %m
//          call.rt pa_rc_dec(%old)
//   %lo  = load.slot ..               ; 区间下界
//   %hi  = load.slot ..               ; 区间上界
//   %dr  = load.slot d
//   %sr  = load.slot s
//          call.rt pa_list_copy_range(%dr, %sr, %lo, %hi, ...)
//          cmp.lt %lo, %hi; branch -> 两个目标都汇聚到 T
//   T:   %a = load.slot d; call.rt pa_rc_inc(%a); %b = load.slot s;
//        store.slot s, %a; call.rt pa_rc_dec(%b); jump T2
// 改写：块 b 截断到 copy_range 之前，追加
//   %sa = slot.addr s; call.rt pa_list_self_suffix(%sa, %lo, %hi); jump T2
// 原 T 块变成不可达（保留原指令不影响语义，后续 DCE 清理）。
//
// 安全条件（fail-closed）：d 是 local owned list 槽，只在上述窗口内被读写；
// s 是 local owned list 槽，全函数只有两条实写（新分配 + 上面那条自赋值），
// 且所有 LoadSlot(s) 的消费都在只读白名单里（不得逃逸到别的槽/全局/容器/用户调用）。
#include "lower/impl.h"
#include <cstdlib>
#include <cstdio>
#include <unordered_set>
#include "typecheck/types.h"

namespace pyadamas {
namespace {

const Inst* def_of(const IRFunction& fn, VReg v) {
    if (v == kNoReg) return nullptr;
    for (const auto& bb : fn.blocks)
        for (const auto& in : bb.insts)
            if (in.dst == v) return &in;
    return nullptr;
}

bool is_list_slot(const IRFunction& fn, int idx) {
    if (idx < 0 || idx >= static_cast<int>(fn.slot_ty.size())) return false;
    const TypePtr& t = fn.slot_ty[static_cast<size_t>(idx)];
    return t && t->kind == TyKind::List;
}
}  // namespace

void list_suffix_refine(IRFunction& fn, bool enabled) {
    if (!enabled) return;
    for (size_t b = 0; b < fn.blocks.size(); ++b) {
        auto& ins = fn.blocks[b].insts;
        for (size_t i = 0; i < ins.size(); ++i) {
            if (ins[i].op != IrOp::CallRt) continue;
            if (static_cast<RtFn>(ins[i].imm) != RtFn::ListCopyRange) continue;
            if (ins[i].args.size() != 5) continue;
            const VReg dst_load = ins[i].args[0], src_load = ins[i].args[1];
            const VReg lo = ins[i].args[2], hi = ins[i].args[3];
            int d = -1, s = -1;
            for (size_t j = 0; j < i; ++j) {
                if (ins[j].op != IrOp::LoadSlot || ins[j].dst == kNoReg) continue;
                if (ins[j].dst == dst_load) d = ins[j].idx.value;
                if (ins[j].dst == src_load) s = ins[j].idx.value;
            }
            if (d < 0 || s < 0 || d == s) continue;
            if (!is_list_slot(fn, d) || !is_list_slot(fn, s)) continue;
            if (d >= static_cast<int>(fn.slot_owned.size()) || !fn.slot_owned[static_cast<size_t>(d)])
                continue;
            if (s >= static_cast<int>(fn.slot_owned.size()) || !fn.slot_owned[static_cast<size_t>(s)])
                continue;
            // d 的窗口：store.slot d, %m（%m = 空 list.new），前后配 old load/dec。
            bool d_prologue = false;
            size_t store_pos = 0;
            for (size_t k = i; k-- > 0;) {
                if (ins[k].op != IrOp::StoreSlot || ins[k].idx.value != d) continue;
                const Inst* m = def_of(fn, ins[k].a);
                if (!m || m->op != IrOp::MakeList || !m->args.empty()) continue;
                if (k < 1 || k < 2) continue;
                if (ins[k - 1].op != IrOp::LoadSlot || ins[k - 1].idx.value != d) continue;
                if (k + 1 >= ins.size() || ins[k + 1].op != IrOp::CallRt) continue;
                {
                    const RtFn df = static_cast<RtFn>(ins[k + 1].imm);
                    if ((df != RtFn::RcDec && df != RtFn::RcDecUnknown) ||
                        ins[k + 1].args.size() != 1 || ins[k + 1].args[0] != ins[k - 1].dst)
                        continue;
                }
                d_prologue = true;
                store_pos = k;
                break;
            }
            if (!d_prologue) continue;
            (void)store_pos;
            // s 的唯一性：全函数两条实写（新分配 + T 块自赋值）。
            std::vector<int64_t> s_stores;
            for (const auto& bb : fn.blocks)
                for (const auto& in : bb.insts)
                    if (in.op == IrOp::StoreSlot && in.idx.value == s) {
                        const Inst* z = def_of(fn, in.a);
                        const bool exit_zero = z && z->op == IrOp::ConstInt && z->imm == 0;
                        if (!exit_zero) s_stores.push_back(in.a);
                    }
            if (s_stores.size() != 2) continue;
            bool s_fresh = false, s_self = false;
            for (VReg v : s_stores) {
                const Inst* df = def_of(fn, v);
                if (!df) continue;
                if (df->op == IrOp::MakeList ||
                    (df->op == IrOp::CallRt && static_cast<RtFn>(df->imm) == RtFn::ListNew))
                    s_fresh = true;
                else
                    s_self = true;  // 自赋值那条来自 load.slot d 的 inc，下面用 T 块形状确认
            }
            if (!s_fresh || !s_self) continue;
            // s 不得取地址、不得逃逸。
            bool s_ok = true;
            for (const auto& bb : fn.blocks) {
                for (const auto& in : bb.insts) {
                    if (in.op == IrOp::SlotAddr && in.idx.value == s) s_ok = false;
                    if (in.op == IrOp::StoreSlot && in.idx.value == s) continue;
                    if (in.op == IrOp::LoadSlot && in.idx.value == s) {
                        const VReg v = in.dst;
                        if (v == kNoReg) { s_ok = false; continue; }
                        for (const auto& u : bb.insts) {
                            bool uses = (u.a == v || u.b == v || u.c == v);
                            for (VReg r : u.args) uses = uses || (r == v);
                            if (!uses) continue;
                            switch (u.op) {
                                case IrOp::IndexLoad:
                                case IrOp::IndexLoadUnchecked:
                                case IrOp::Len:
                                case IrOp::Mov:
                                    break;
                                case IrOp::CallRt: {
                                    const RtFn f = static_cast<RtFn>(u.imm);
                                    if (f == RtFn::ListAppend || f == RtFn::ListExtend ||
                                        f == RtFn::ListContains || f == RtFn::ListCount ||
                                        f == RtFn::ListGet || f == RtFn::ListSumI64 ||
                                        f == RtFn::ListSumF64 || f == RtFn::ListCopyRange ||
                                        f == RtFn::RcInc || f == RtFn::RcDec)
                                        break;
                                    s_ok = false;
                                    break;
                                }
                                default:
                                    s_ok = false;
                                    break;
                            }
                        }
                    }
                }
            }
            if (!s_ok) continue;
            // copy_range 之后的控制流：Jump 或 Branch 两目标汇聚到同一 T。
            size_t nxt = i + 1;
            while (nxt < ins.size() && ins[nxt].op == IrOp::Cmp) ++nxt;
            if (nxt >= ins.size()) continue;
            std::vector<int> cands;
            auto push_cand = [&](int t) {
                if (t < 0 || t >= static_cast<int>(fn.blocks.size())) return;
                const auto& bi = fn.blocks[static_cast<size_t>(t)].insts;
                if (bi.size() == 1 && bi[0].op == IrOp::Jump) cands.push_back(bi[0].target);
                else cands.push_back(t);
            };
            if (ins[nxt].op == IrOp::Jump) {
                push_cand(ins[nxt].target);
            } else if (ins[nxt].op == IrOp::Branch) {
                push_cand(ins[nxt].target);
                push_cand(ins[nxt].target2);
            } else {
                continue;
            }
            int T = -1, T2 = -1;
            for (int cand : cands) {
                if (cand < 0 || cand >= static_cast<int>(fn.blocks.size())) continue;
                auto& ti = fn.blocks[static_cast<size_t>(cand)].insts;
                if (ti.size() < 6) continue;
                if (ti[0].op != IrOp::LoadSlot || ti[0].idx.value != d || ti[0].dst == kNoReg)
                    continue;
                const VReg a = ti[0].dst;
                if (ti[1].op != IrOp::CallRt || static_cast<RtFn>(ti[1].imm) != RtFn::RcInc ||
                    ti[1].args.size() != 1 || ti[1].args[0] != a)
                    continue;
                if (ti[2].op != IrOp::LoadSlot || ti[2].idx.value != s || ti[2].dst == kNoReg)
                    continue;
                const VReg bv = ti[2].dst;
                if (ti[3].op != IrOp::StoreSlot || ti[3].idx.value != s || ti[3].a != a) continue;
                if (ti[4].op != IrOp::CallRt || static_cast<RtFn>(ti[4].imm) != RtFn::RcDec ||
                    ti[4].args.size() != 1 || ti[4].args[0] != bv)
                    continue;
                if (ti[5].op != IrOp::Jump) continue;
                T = cand;
                T2 = ti[5].target;
                break;
            }
            if (T < 0 || T2 < 0 || T2 >= static_cast<int>(fn.blocks.size())) continue;
            // d 的其余使用必须在窗口内（b 块 copy_range 之前 / T 块 / 出口清零）。
            bool d_ok = true;
            for (size_t bb = 0; bb < fn.blocks.size() && d_ok; ++bb) {
                for (size_t k = 0; k < fn.blocks[bb].insts.size() && d_ok; ++k) {
                    const Inst& q = fn.blocks[bb].insts[k];
                    if (q.op == IrOp::SlotAddr && q.idx.value == d) { d_ok = false; break; }
                    const bool touches = ((q.op == IrOp::LoadSlot || q.op == IrOp::StoreSlot) &&
                                          q.idx.value == d);
                    if (!touches) continue;
                    const bool in_b = (bb == b && k < i);
                    const bool in_T = (bb == static_cast<size_t>(T));
                    if (!in_b && !in_T) {
                        // 出口清理：store.slot d, 0 或 load.slot d 只喂给 dec/dec_unknown。
                        if (q.op == IrOp::StoreSlot) {
                            const Inst* z = def_of(fn, q.a);
                            if (z && z->op == IrOp::ConstInt && z->imm == 0) continue;
                        } else {
                            bool only_dec = q.dst != kNoReg;
                            for (const auto& u : fn.blocks[bb].insts) {
                                bool uses = (u.args.size() == 1 && u.args[0] == q.dst);
                                if (!uses) continue;
                                const RtFn df = static_cast<RtFn>(u.imm);
                                if (u.op != IrOp::CallRt ||
                                    (df != RtFn::RcDec && df != RtFn::RcDecUnknown))
                                    only_dec = false;
                            }
                            if (only_dec) continue;
                        }
                        d_ok = false;
                        break;
                    }
                }
            }
            if (!d_ok) continue;
            // 改写。
            ins.resize(i);
            VReg rv = static_cast<VReg>(fn.vreg_ty.size());
            fn.vreg_ty.push_back(fn.slot_ty[static_cast<size_t>(s)]);
            fn.vreg_nonneg.push_back(0);
            Inst call;
            call.op = IrOp::CallRt;
            call.imm = static_cast<int64_t>(RtFn::ListSelfSuffix);
            call.args = {src_load, lo, hi};
            call.dst = rv;
            Inst jmp;
            jmp.op = IrOp::Jump;
            jmp.target = T2;
            ins.push_back(call);
            ins.push_back(jmp);
            fn.rebuild_use_def();
            return;
        }
    }
}

}  // namespace pyadamas