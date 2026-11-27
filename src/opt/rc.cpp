// opt/rc.cpp —— RC 冗余消除
//
// 降低器为了保证异常安全，会在每个「新产生的堆值」后面发射
// `pa_rc_temp(v)` 把引用挂到临时栈（异常展开时由 cleanup 释放）。
// 但有些位置会紧接着再发一条操作，让这两条指令互相抵消或重复：
//
//   1. `pa_rc_temp(v)` 紧跟 `pa_rc_temp_take(v)` —— 纯抵消，两条都能删；
//   2. `pa_rc_temp(v)` 紧跟 `pa_rc_inc(v)` —— take 走栈、inc 补引用，
//      但后续若立刻把 v 交给容器（list.new/dict.set 会接管引用），
//      这一次 inc 就是多余的。
//
// 实测（188 个测试用例的 IR 汇总）：683 处形态 1、795 处形态 2。
// `bench_rc_gen` 的热循环里两种形态每轮各出现一次，合计 30 万次冗余 RC。
//
// **只做形态 1**：它是严格语义等价的（push 后立刻 pop 同一值，栈水位不变，
// 引用计数也不变）。形态 2 需要证明「后续接管者一定存在」，跨块数据流分析
// 才能安全判定，不在这一步做。
#include "opt/detail.h"

namespace pyadamas {
namespace optdetail {

/* 消除 `pa_rc_temp(v)` 紧跟 `pa_rc_temp_take(v)` 的成对指令。
 *
 * 安全性：
 *   - temp 把 v 压栈（栈水位 +1），take 从栈里移除同一个 v（水位 -1）；
 *   - 两条都不改 rc（temp 接管的是产生者已有的引用，take 只是把它移出栈）；
 *   - 所以删掉这两条后，栈水位和引用计数都与原来一致。
 *
 * 要求：两条必须**相邻**且操作数相同。中间有任何指令都不动 —— 那可能是
 * 会抛异常的调用，temp 的保护是必要的。 */
/* 判定一条指令会不会动临时值栈（RcTemp/TempTake/RcCleanup）。 */
static bool touches_temp_stack(const Inst& in) {
    if (in.op != IrOp::CallRt) return false;
    RtFn f = static_cast<RtFn>(in.imm);
    return f == RtFn::RcTemp || f == RtFn::RcTempTake || f == RtFn::RcCleanup;
}

/* 形态 1b 的额外安全条件：删掉 temp+take 之后，中间这段区间里 v 不在临时栈
 * 上、不是 GC 根。所以中间只允许「不分配（不触发 GC）、不跑用户代码、不抛
 * 异常」的指令——inst_is_pure 覆盖这类；再放开纯内存写（写本身不分配、也不
 * 减引用）。0.726 修复：此前只挡 touches_temp_stack，于是
 *   %obj = obj.new; temp(%obj); call.direct __init__(%obj); take(%obj)
 * 这种实例构造模式会把 temp 删掉；构造期对象在 __init__ 内的分配触发 GC 时
 * 被回收 → 返回后 dec 就是 UAF（pyaweb keep-alive 崩溃，最小复现
 * tests/run/rc_ctor_gc_root.py）。 */
static bool safe_between_temp_and_take(const Inst& in) {
    switch (in.op) {
        case IrOp::StoreSlot:
        case IrOp::StoreGlobal:
        case IrOp::StoreExtern:
        case IrOp::FieldStore:
        case IrOp::PtrStore:
        case IrOp::IndexStoreUnchecked:
            return true;
        default:
            return inst_is_pure(in);
    }
}

bool rc_redundant_pairs(IRFunction& fn) {
    bool changed = false;
    for (auto& b : fn.blocks) {
        auto& ins = b.insts;
        // 形态 1b（0.532）：`temp(v)` 与 `take(v)` **同块**、中间只有不碰临时值栈
        // 的指令（field.set / const / bin …）。temp 只把 v 压进临时栈、不改 rc，
        // take 只是把它移除 —— 两条一起删掉，rc 与栈水位都不变，异常路径也一样
        // （owner 自己的引用还在）。以前只认**相邻**，`obj.new` + `field.set` 这种
        // 最常见的实例构造因此一直没被消掉。
        for (size_t i = 0; i + 1 < ins.size(); ++i) {
            const Inst& a = ins[i];
            if (a.op != IrOp::CallRt || static_cast<RtFn>(a.imm) != RtFn::RcTemp) continue;
            if (a.args.size() != 1) continue;
            size_t j = i + 1;
            for (; j < ins.size(); ++j) {
                if (touches_temp_stack(ins[j])) break;
                // 中间有不安全指令（调用/分配/可能抛异常）→ 不删，v 必须继续
                // 由临时栈做 GC 根与异常清理兜底。
                if (!safe_between_temp_and_take(ins[j])) break;
            }
            if (j >= ins.size()) break;
            const Inst& c = ins[j];
            if (c.op != IrOp::CallRt || static_cast<RtFn>(c.imm) != RtFn::RcTempTake) continue;
            if (c.args.size() != 1 || c.args[0] != a.args[0]) continue;
            ins.erase(ins.begin() + static_cast<std::ptrdiff_t>(j));
            ins.erase(ins.begin() + static_cast<std::ptrdiff_t>(i));
            changed = true;
            if (i > 0) --i;
            continue;
        }
        for (size_t i = 0; i + 1 < ins.size(); ++i) {
            const Inst& a = ins[i];
            const Inst& c = ins[i + 1];
            if (a.op != IrOp::CallRt || c.op != IrOp::CallRt) continue;
            RtFn fa = static_cast<RtFn>(a.imm);
            RtFn fc = static_cast<RtFn>(c.imm);
            if (fa != RtFn::RcTemp || fc != RtFn::RcTempTake) continue;
            if (a.args.size() != 1 || c.args.size() != 1) continue;
            if (a.args[0] != c.args[0]) continue;
            // 命中：两条都删掉。IR 没有 Nop 指令，直接 erase。
            // 先删后面的，避免前面的下标失效。
            ins.erase(ins.begin() + static_cast<std::ptrdiff_t>(i + 1));
            ins.erase(ins.begin() + static_cast<std::ptrdiff_t>(i));
            changed = true;
            if (i > 0) --i;   // 前一条可能也能与新的后继配对
        }
    }
    return changed;
}


/* 把 pa_rc_dec_unknown(v) 特化为 pa_rc_dec(v)：当 v 的静态类型是已知
 * 堆类型（list/str/dict/tuple/class/...）时，unknown 版多做的小整数
 * 排除 + 堆注册表查询全是冗余 —— 静态类型已经保证 v 是堆指针（或 0，
 * pa_rc_dec 对 NULL 安全）。
 *
 * 判据是 IR 结构：CallRt RtFn::RcDecUnknown 且唯一实参 vreg 的静态类型
 * ir_is_heap() 为真。适用于所有「槽从 unknown 升级成堆类型后残留
 * dec_unknown」的形态，不限具体变量/函数。
 *
 * 与 opt/inline.cpp 里同类重写一致（那边按 unk_ty 判定，这里按 vreg 类型）。
 */
bool rc_unknown_specialize(IRFunction& fn) {
    bool changed = false;
    const size_t nv = fn.vreg_ty.size();
    for (auto& b : fn.blocks) {
        for (auto& in : b.insts) {
            if (in.op != IrOp::CallRt || in.imm != static_cast<int64_t>(RtFn::RcDecUnknown)) continue;
            if (in.args.size() != 1) continue;
            VReg v = in.args[0];
            if (v == kNoReg || static_cast<size_t>(v) >= nv) continue;
            if (!ir_is_heap(fn.vreg_ty[static_cast<size_t>(v)])) continue;
            in.imm = static_cast<int64_t>(RtFn::RcDec);
            changed = true;
        }
    }
    return changed;
}

}  // namespace optdetail
}  // namespace pyadamas
