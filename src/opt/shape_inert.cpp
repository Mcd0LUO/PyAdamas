// opt/intloop_bce.cpp —— 仿射 IV 边界检查消除 / 循环版本化 / 容器形状不变分析
//
// 从 opt/intloop.cpp 拆出（纯搬移，行为不变）。位掩码 bit1 门控，见 opt/opt.h。
#include "opt/detail.h"

#include <functional>
#include <set>
#include <tuple>
#include <unordered_map>
#include <unordered_set>

namespace pyadamas {
namespace optdetail {

// shape_inert.cpp —— 形状惰性函数标记（0.797 从 intloop_bce.cpp 拆出）

std::vector<char> shape_inert_functions(const IRModule& m) {
    const size_t nf = m.funcs.size();
    std::vector<char> inert(nf, 1);
    auto list_mutating_rt = [](RtFn f) {
        switch (f) {
            case RtFn::ListAppend: case RtFn::ListSet: case RtFn::ListSetLen:
            case RtFn::ListPrep: case RtFn::ListInsert: case RtFn::ListDelIndex:
            case RtFn::ListSliceAssign: case RtFn::ListSliceDel:
            case RtFn::ListExtend: case RtFn::ListInplaceRepeat:
            case RtFn::ListFill:
            case RtFn::ListReverse: case RtFn::ListSort:
            // R54/R55：fresh-slice 融合的复用入口会就地改旧表的 len/data。
            case RtFn::ListSliceReuseDo:
            case RtFn::DictSet: case RtFn::DictRemove: case RtFn::DictClear:
            case RtFn::DictUpdate: case RtFn::DictBump:
            case RtFn::DictSetDefaultFactory: case RtFn::DictPop:
            case RtFn::DictPopItem: case RtFn::DictPopLast:
            case RtFn::SetIntersectUpdate: case RtFn::SetDifferenceUpdate:
            case RtFn::SetSymdiffUpdate:
                return true;
            default:
                return false;
        }
    };
    bool changed = true;
    while (changed) {
        changed = false;
        for (size_t fi = 0; fi < nf; ++fi) {
            if (!inert[fi]) continue;
            const IRFunction& fn = *m.funcs[fi];
            for (const auto& b : fn.blocks) {
                for (const auto& in : b.insts) {
                    bool bad = false;
                    switch (in.op) {
                        case IrOp::CallRt:
                            bad = list_mutating_rt(static_cast<RtFn>(in.imm));
                            break;
                        case IrOp::CallDirect: case IrOp::CallPtr: case IrOp::VCall:
                        case IrOp::VCallStatic: case IrOp::SuperVCall:
                        case IrOp::CallExtern:
                            bad = !(in.op == IrOp::CallDirect && in.idx >= 0 &&
                                    static_cast<size_t>(in.idx) < nf &&
                                    inert[static_cast<size_t>(in.idx)]);
                            break;
                        case IrOp::StoreGlobal: case IrOp::Setjmp:
                            bad = true;
                            break;
                        case IrOp::IndexStore: case IrOp::IndexStoreUnchecked: {
                            TypePtr ct = in.c < fn.vreg_ty.size()
                                             ? fn.vreg_ty[in.c] : nullptr;
                            bad = (!ct || ct->kind == TyKind::Unknown || ir_is_heap(ct));
                            break;
                        }
                        default:
                            break;
                    }
                    if (bad) { inert[fi] = 0; changed = true; break; }
                }
                if (!inert[fi]) break;
            }
        }
    }
    return inert;
}

}  // namespace optdetail
}  // namespace pyadamas
