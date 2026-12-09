// lower/str_iadd.cpp —— B1（0.846）：`s = s + t` 的唯一所有者原地追加
// 门控 PYADAMAS_STR_IADD=1（默认关）；关掉时直接返回，IR/asm 逐字节不变。
// 设计/实测形状见 docs/str-iadd-design.md。
#include "lower/impl.h"
#include <cstdlib>
#include <cstdio>
#include "typecheck/types.h"

namespace pyadamas {
namespace {

bool slot_is_str(const IRFunction& fn, int idx) {
    if (idx < 0 || idx >= static_cast<int>(fn.slot_ty.size())) return false;
    const TypePtr& t = fn.slot_ty[static_cast<size_t>(idx)];
    return t && t->kind == TyKind::Str;
}

size_t count_uses(const IRFunction& fn, VReg v) {
    size_t n = 0;
    for (const auto& bb : fn.blocks)
        for (const auto& in : bb.insts) {
            if (in.a == v) ++n;
            if (in.b == v) ++n;
            if (in.c == v) ++n;
            for (VReg r : in.args)
                if (r == v) ++n;
        }
    return n;
}
}  // namespace

void str_iadd_refine_globals(IRFunction& fn, bool enabled) {
    if (!enabled) return;
    const bool dbg = std::getenv("PYADAMAS_STR_IADD_DBG") != nullptr;
    for (auto& bb : fn.blocks) {
        auto& ins = bb.insts;
        for (size_t i = 0; i + 7 < ins.size(); ++i) {
            const Inst& l1 = ins[i];
            const Inst& l2 = ins[i + 1];
            const Inst& bin = ins[i + 2];
            if (bin.op != IrOp::Bin || bin.bop != BinKind::Add) continue;
            if (!bin.ty || bin.ty->kind != TyKind::Str) continue;
            if (l1.op != IrOp::LoadGlobal || l1.dst == kNoReg) continue;
            if (bin.a != l1.dst) continue;
            const bool b_const = l2.op == IrOp::ConstStr && l2.dst != kNoReg && l2.dst == bin.b;
            const bool b_global = l2.op == IrOp::LoadGlobal && l2.dst != kNoReg &&
                                  l2.dst == bin.b && l2.idx.value != l1.idx.value;
            if (!b_const && !b_global) continue;
            const Inst& tmp1 = ins[i + 3];
            const Inst& tmp2 = ins[i + 4];
            const Inst& l3 = ins[i + 5];
            const Inst& st = ins[i + 6];
            const Inst& dec = ins[i + 7];
            if (tmp1.op != IrOp::CallRt || static_cast<RtFn>(tmp1.imm) != RtFn::RcTemp ||
                tmp1.args.size() != 1 || tmp1.args[0] != bin.dst)
                continue;
            if (tmp2.op != IrOp::CallRt || static_cast<RtFn>(tmp2.imm) != RtFn::RcTempTake ||
                tmp2.args.size() != 1 || tmp2.args[0] != bin.dst)
                continue;
            if (l3.op != IrOp::LoadGlobal || l3.dst == kNoReg || l3.idx.value != l1.idx.value)
                continue;
            if (st.op != IrOp::StoreGlobal || st.idx.value != l1.idx.value ||
                st.a != bin.dst)
                continue;
            if (dec.op != IrOp::CallRt || static_cast<RtFn>(dec.imm) != RtFn::RcDec ||
                dec.args.size() != 1 || dec.args[0] != l3.dst)
                continue;
            if (count_uses(fn, l1.dst) != 1 || count_uses(fn, l3.dst) != 1) continue;
            Inst ga;
            ga.op = IrOp::GlobalAddr;
            ga.idx = l1.idx;
            ga.dst = l1.dst;
            ga.line = l1.line;
            Inst call;
            call.op = IrOp::CallRt;
            call.imm = static_cast<int64_t>(RtFn::StrAddSlot);
            call.args = {ga.dst, l2.dst};
            call.line = bin.line;
            ins[i] = ga;
            ins[i + 2] = call;
            ins.erase(ins.begin() + static_cast<std::ptrdiff_t>(i + 3),
                      ins.begin() + static_cast<std::ptrdiff_t>(i + 8));
            if (dbg) std::fprintf(stderr, "[iadd-g] REWRITTEN %s\n", fn.name.c_str());
        }
    }
}

void str_iadd_refine(IRFunction& fn, bool enabled) {
    if (!enabled) return;
    const bool dbg = std::getenv("PYADAMAS_STR_IADD_DBG") != nullptr;
    for (auto& bb : fn.blocks) {
        auto& ins = bb.insts;
        for (size_t i = 0; i + 7 < ins.size(); ++i) {
            const Inst& l1 = ins[i];
            const Inst& l2 = ins[i + 1];
            const Inst& bin = ins[i + 2];
            if (bin.op != IrOp::Bin || bin.bop != BinKind::Add) continue;
            if (!bin.ty || bin.ty->kind != TyKind::Str) continue;
            if (dbg) {
                std::fprintf(stderr, "[str-iadd] window in %s:\n", fn.name.c_str());
                for (size_t w = i; w <= i + 7 && w < ins.size(); ++w)
                    std::fprintf(stderr, "    %s\n", ins[w].text().c_str());
            }
            if (l1.op != IrOp::LoadSlot || l1.dst == kNoReg) { if (dbg) std::fprintf(stderr, "  reject: l1 shape\n"); continue; }
            const int s = l1.idx.value;
            if (!slot_is_str(fn, s)) { if (dbg) std::fprintf(stderr, "  reject: slot type\n"); continue; }
            if (s >= static_cast<int>(fn.slot_owned.size()) || !fn.slot_owned[static_cast<size_t>(s)]) { if (dbg) std::fprintf(stderr, "  reject: not owned\n"); continue; }
            // 右操作数：字面量（ConstStr，借用）或另一个 str 槽（借用）。
            const bool b_const = l2.op == IrOp::ConstStr && l2.dst != kNoReg;
            const bool b_slot = l2.op == IrOp::LoadSlot && l2.dst != kNoReg && l2.idx.value != s &&
                                slot_is_str(fn, l2.idx.value);
            if (!b_const && !b_slot) { if (dbg) std::fprintf(stderr, "  reject: b operand\n"); continue; }
            if (bin.a != l1.dst || bin.b != l2.dst) { if (dbg) std::fprintf(stderr, "  reject: bin args\n"); continue; }
            const Inst& tmp1 = ins[i + 3];
            const Inst& tmp2 = ins[i + 4];
            const Inst& l3 = ins[i + 5];
            const Inst& st = ins[i + 6];
            const Inst& dec = ins[i + 7];
            if (tmp1.op != IrOp::CallRt || static_cast<RtFn>(tmp1.imm) != RtFn::RcTemp || tmp1.args.size() != 1 || tmp1.args[0] != bin.dst) { if (dbg) std::fprintf(stderr, "  reject: tmp1\n"); continue; }
            if (tmp2.op != IrOp::CallRt || static_cast<RtFn>(tmp2.imm) != RtFn::RcTempTake || tmp2.args.size() != 1 || tmp2.args[0] != bin.dst) { if (dbg) std::fprintf(stderr, "  reject: tmp2\n"); continue; }
            if (l3.op != IrOp::LoadSlot || l3.idx.value != s || l3.dst == kNoReg) { if (dbg) std::fprintf(stderr, "  reject: l3\n"); continue; }
            if (st.op != IrOp::StoreSlot || st.idx.value != s || st.a != bin.dst) { if (dbg) std::fprintf(stderr, "  reject: store\n"); continue; }
            if (dec.op != IrOp::CallRt || static_cast<RtFn>(dec.imm) != RtFn::RcDec || dec.args.size() != 1 || dec.args[0] != l3.dst) { if (dbg) std::fprintf(stderr, "  reject: dec\n"); continue; }
            if (count_uses(fn, l1.dst) != 1 || count_uses(fn, l3.dst) != 1) { if (dbg) std::fprintf(stderr, "  reject: uses\n"); continue; }
            Inst sa;
            sa.op = IrOp::SlotAddr;
            sa.idx = Operand::slot(s);
            sa.dst = l1.dst;
            sa.line = l1.line;
            Inst call;
            call.op = IrOp::CallRt;
            call.imm = static_cast<int64_t>(RtFn::StrAddSlot);
            call.args = {sa.dst, l2.dst};
            call.line = bin.line;
            // 注意：ins[i + 1] 是「load.slot t」，call 的第二个实参要用它，
            // 必须留在原位（0.845 第一版把它一起删了 → 实参是未定义的 -1）。
            ins[i] = sa;
            ins[i + 2] = call;
            ins.erase(ins.begin() + static_cast<std::ptrdiff_t>(i + 3),
                      ins.begin() + static_cast<std::ptrdiff_t>(i + 8));
            if (dbg) std::fprintf(stderr, "  rewritten\n");
        }
    }
    str_iadd_refine_globals(fn, enabled);
}

}  // namespace pyadamas
