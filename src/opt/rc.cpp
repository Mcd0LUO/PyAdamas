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

#include <cstdlib>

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

namespace {

bool rc_immortal_on() {
    static const bool on = [] {
        const char* v = std::getenv("PYADAMAS_RC_IMMORTAL");
        return !(v != nullptr && v[0] == '0' && v[1] == '\0');
    }();
    return on;
}

/* 字符串池下标 idx 是否是「单字节 ASCII 的 str 字面量」—— codegen 对这类
   字面量直接取 pa_char_tab 的驻留对象（backend/ops.cpp 的 ConstStr 分支），
   因此值恒为 immortal。判据与 backend 的 char_tab_literal 逐条一致。 */
bool char_tab_const(const IRModule& m, int32_t idx) {
    if (idx < 0 || static_cast<size_t>(idx) >= m.strings.size()) return false;
    const IRStringLit& lit = m.strings[static_cast<size_t>(idx)];
    if (lit.is_bytes || lit.text.size() != 1) return false;
    return static_cast<unsigned char>(lit.text[0]) < 0x80;
}

}  // namespace

// 前向声明：rc_immortal_elide 的尾部会调它（定义在本文件后半）。
bool rc_mark_elide(IRFunction& fn);

/* RC 惰性值消除：删掉作用于「可证 immortal / NULL」值的 inc/dec/temp。
   见文件顶部的设计注释。只做删除，不改任何所有权标记。 */
bool rc_immortal_elide(IRFunction& fn, const IRModule& m) {
    if (!rc_immortal_on()) return false;
    if (fn.has_handlers || fn.is_generator || fn.alt_entry_block != 0) return false;
    const int nb = static_cast<int>(fn.blocks.size());
    const size_t ns = fn.slot_ty.size();
    const size_t nv = fn.vreg_ty.size();
    if (nb == 0 || nv == 0) return false;
    bool any_rc = false;
    for (const auto& b : fn.blocks)
        for (const auto& in : b.insts) {
            if (in.op == IrOp::Setjmp || in.op == IrOp::EhLandingPad)
                return false;
            if (in.op != IrOp::CallRt) continue;
            switch (static_cast<RtFn>(in.imm)) {
                case RtFn::RcInc:
                case RtFn::RcDec:
                case RtFn::RcIncUnknown:
                case RtFn::RcDecUnknown:
                case RtFn::RcTemp:
                case RtFn::RcTempUnknown:
                case RtFn::RcTempTake:
                    any_rc = true;
                    break;
                default:
                    break;
            }
        }
    // 没有 RC 调用的函数（绝大多数）直接返回：编译期开销压到一次扫描。
    if (!any_rc) return false;

    // 候选槽：堆类型、非形参、非闭包环境槽、不取址。
    std::vector<uint8_t> cand(ns, 0);
    for (size_t s = 0; s < ns; ++s) cand[s] = ir_is_heap(fn.slot_ty[s]) ? 1 : 0;
    for (const auto& p : fn.params)
        if (p.slot >= 0 && static_cast<size_t>(p.slot) < ns)
            cand[static_cast<size_t>(p.slot)] = 0;
    if (fn.env_slot >= 0 && static_cast<size_t>(fn.env_slot) < ns)
        cand[static_cast<size_t>(fn.env_slot)] = 0;
    for (const auto& b : fn.blocks)
        for (const auto& in : b.insts)
            if (in.op == IrOp::SlotAddr && in.idx >= 0 && static_cast<size_t>(in.idx) < ns)
                cand[static_cast<size_t>(in.idx)] = 0;

    // 静态惰性 vreg（与程序点无关）：单字节 ASCII str 字面量、整数 0、
    // str 下标的单码点结果。Mov 常量传播到不动点。
    std::vector<uint8_t> stat(nv, 0);
    auto dst_ok = [&](const Inst& in) {
        return in.dst != kNoReg && static_cast<size_t>(in.dst) < nv;
    };
    for (const auto& b : fn.blocks) {
        for (const auto& in : b.insts) {
            if (!dst_ok(in)) continue;
            switch (in.op) {
                case IrOp::ConstStr:
                    stat[in.dst] = char_tab_const(m, in.idx) ? 1 : 0;
                    break;
                case IrOp::ConstInt:
                    stat[in.dst] = in.imm == 0 ? 1 : 0;
                    break;
                case IrOp::IndexLoad: {
                    TypePtr rt = fn.vreg_ty[in.dst];
                    TypePtr ot = (in.a != kNoReg && static_cast<size_t>(in.a) < nv)
                                     ? fn.vreg_ty[in.a]
                                     : nullptr;
                    stat[in.dst] = (rt && rt->kind == TyKind::Str && ot &&
                                    ot->kind == TyKind::Str)
                                       ? 1
                                       : 0;
                    break;
                }
                default:
                    break;
            }
        }
    }
    for (bool ch = true; ch;) {
        ch = false;
        for (const auto& b : fn.blocks) {
            for (const auto& in : b.insts) {
                if (in.op != IrOp::Mov || !dst_ok(in) || stat[in.dst]) continue;
                if (in.a != kNoReg && static_cast<size_t>(in.a) < nv && stat[in.a]) {
                    stat[in.dst] = 1;
                    ch = true;
                }
            }
        }
    }

    // CFG 后继（与 backend/block.cpp 的 slots_needing_zero 同一口径）。
    std::vector<std::vector<int>> succ(static_cast<size_t>(nb));
    for (int b = 0; b < nb; ++b) {
        const auto& insts = fn.blocks[static_cast<size_t>(b)].insts;
        if (insts.empty()) {
            if (b + 1 < nb) succ[static_cast<size_t>(b)].push_back(b + 1);
            continue;
        }
        const Inst& last = insts.back();
        if (last.op == IrOp::Jump) {
            succ[static_cast<size_t>(b)].push_back(last.target);
        } else if (last.op == IrOp::Branch) {
            succ[static_cast<size_t>(b)].push_back(last.target);
            succ[static_cast<size_t>(b)].push_back(last.target2);
        } else if (last.op != IrOp::Return && last.op != IrOp::GenYield &&
                   last.op != IrOp::GenAwait && last.op != IrOp::GenRethrow &&
                   last.op != IrOp::GenDone) {
            if (b + 1 < nb) succ[static_cast<size_t>(b)].push_back(b + 1);
        }
    }

    // 槽 must 数据流：in = 所有前驱 out 的交集；入口块固定为「堆槽初始 0」。
    std::vector<std::vector<uint8_t>> bin(static_cast<size_t>(nb), cand);
    std::vector<std::vector<uint8_t>> bout(static_cast<size_t>(nb), cand);
    // 不动点：in 只减不增，最多经历「块数」轮收敛；轮数超限说明有环状
    // 争议，直接放弃本函数（保守正确，不能带着乐观状态去改代码）。
    for (int round = 0;; ++round) {
        if (round > static_cast<int>(fn.blocks.size()) * 2 + 8) return false;
        bool changed = false;
        for (int b = 0; b < nb; ++b) {
            std::vector<uint8_t> cur = bin[static_cast<size_t>(b)];
            for (const auto& in : fn.blocks[static_cast<size_t>(b)].insts) {
                if (in.op == IrOp::StoreSlot) {
                    if (in.idx < 0 || static_cast<size_t>(in.idx) >= ns) continue;
                    const bool inert = in.a != kNoReg && static_cast<size_t>(in.a) < nv &&
                                       stat[in.a];
                    cur[static_cast<size_t>(in.idx)] = inert ? 1 : 0;
                    continue;
                }
                // 运行时直写帧槽的调用（DictTryGet：值经槽指针写出，不是
                // StoreSlot —— backend/call_inst.cpp 用 in.idx 当槽地址）。
                // 值来源不可证，一律清掉该槽的惰性。任何带槽号 idx 的 CallRt
                // 都按写槽处理（与 backend/ra_opt.cpp 的 slot_write 同口径）。
                if (in.op == IrOp::CallRt && in.idx >= 0 &&
                    static_cast<size_t>(in.idx) < ns)
                    cur[static_cast<size_t>(in.idx)] = 0;
            }
            if (cur != bout[static_cast<size_t>(b)]) {
                bout[static_cast<size_t>(b)] = cur;
                changed = true;
            }
            for (int s : succ[static_cast<size_t>(b)]) {
                if (s <= 0 || s >= nb) continue;  // 回边不影响入口块
                auto& dst = bin[static_cast<size_t>(s)];
                const auto& src = bout[static_cast<size_t>(b)];
                for (size_t k = 0; k < ns; ++k) {
                    if (dst[k] && !src[k]) {
                        dst[k] = 0;
                        changed = true;
                    }
                }
            }
        }
        if (!changed) break;
    }

    // 改写：按收敛后的入口状态重走一遍，删掉惰性值上的 RC 调用。
    bool changed = false;
    std::vector<uint8_t> vinert(nv, 0);
    for (int b = 0; b < nb; ++b) {
        std::vector<uint8_t> cur = bin[static_cast<size_t>(b)];
        auto& ins = fn.blocks[static_cast<size_t>(b)].insts;
        for (size_t i = 0; i < ins.size(); ++i) {
            Inst& in = ins[i];
            if (in.dst != kNoReg && static_cast<size_t>(in.dst) < nv) {
                if (in.op == IrOp::LoadSlot) {
                    const int s = in.idx;
                    vinert[in.dst] =
                        (s >= 0 && static_cast<size_t>(s) < ns) ? cur[static_cast<size_t>(s)] : 0;
                } else {
                    vinert[in.dst] = stat[in.dst];
                }
            }
            if (in.op == IrOp::StoreSlot && in.idx >= 0 &&
                static_cast<size_t>(in.idx) < ns) {
                cur[static_cast<size_t>(in.idx)] =
                    (in.a != kNoReg && static_cast<size_t>(in.a) < nv && vinert[in.a]) ? 1 : 0;
                continue;
            }
            if (in.op == IrOp::CallRt && in.idx >= 0 &&
                static_cast<size_t>(in.idx) < ns) {
                cur[static_cast<size_t>(in.idx)] = 0;  // 运行时直写槽：值不可证
            }
            if (in.op != IrOp::CallRt || in.args.size() != 1) continue;
            const RtFn f = static_cast<RtFn>(in.imm);
            switch (f) {
                case RtFn::RcInc:
                case RtFn::RcDec:
                case RtFn::RcIncUnknown:
                case RtFn::RcDecUnknown:
                case RtFn::RcTemp:
                case RtFn::RcTempUnknown:
                case RtFn::RcTempTake: {
                    const VReg v = in.args[0];
                    if (v == kNoReg || static_cast<size_t>(v) >= nv || !vinert[v]) break;
                    ins.erase(ins.begin() + static_cast<std::ptrdiff_t>(i));
                    --i;
                    changed = true;
                    break;
                }
                default:
                    break;
            }
        }
    }
    // R25：RC temp 删干净之后，语句区间里可能一个压栈者都不剩 —— 这时
    // mark/cleanup 对是空操作（见 rc_mark_elide 注释）。
    return rc_mark_elide(fn) || changed;
}


namespace {

bool rc_mark_elide_on() {
    static const bool on = [] {
        const char* v = std::getenv("PYADAMAS_RC_MARK_ELIDE");
        return !(v != nullptr && v[0] == '0' && v[1] == '\0');
    }();
    return on;
}

}  // namespace

/* mark/cleanup 空区间消除（R25，PYADAMAS_RC_MARK_ELIDE 默认开；=0 逐字节回退）。
 *
 * 降低器每条语句发射 `m = pa_rc_mark()` … `pa_rc_cleanup(m)`，后者把临时栈
 * 水位弹回 m —— 唯一用途是释放语句内新产生、尚未转移所有权的临时值，并让
 * 异常展开能释放它们。如果区间内**一次都没有往临时栈压过值**（没有任何
 * RcTemp / RcTempUnknown / RcTempTake），cleanup 在运行期就是
 * `mark == temp_len` 的立即返回：两条指令都是空操作。
 *
 * 为什么现在能消：R24 的 rc_immortal_elide 把「恒 immortal」值上的 rc_temp
 * 删掉之后，`s[i]` 这类表达式所在的语句区间里已经没有任何压栈者，只剩
 * mark/cleanup 这对壳（fasta 的 hash 循环每轮约 8 条指令）。
 *
 * 安全性：栈水位、引用计数、GC 根、异常清理语义全部不变 —— 区间内没有临时
 * 值需要展开/释放，异常在区间内抛出的处理与原来一致（mark 从未被 handler
 * 读取，handler 用自己的 mark 恢复）。只认同块、mark 结果单次使用、唯一
 * 使用者是同块 cleanup、且区间内不出现任何 temp 栈操作的形态。调用方
 * （rc_immortal_elide）已经排除带 handler / 生成器 / 守卫第二入口的函数。
 * 诊断口径：pa_rc_mark/cleanup 只在 rc_stats_on 时计数，删掉后统计少计，
 * 不影响语义。 */
bool rc_mark_elide(IRFunction& fn) {
    if (!rc_mark_elide_on()) return false;
    const size_t nv = fn.vreg_ty.size();
    if (nv == 0) return false;
    // **全函数**使用计数：mark 的结果可能被另一块的 cleanup 用（try 入口
    // mark、handler/后续块 cleanup 是普通形态）。只数本块会误删仍被别处
    // 引用的 mark 定义 —— 实测 326_contextlib 的 "invalid temporary stack
    // mark"。要求全函数只用一次（就是本次配对的 cleanup）。
    std::vector<uint16_t> uses(nv, 0);
    for (const auto& bb : fn.blocks)
        for (const auto& in : bb.insts) {
            for (VReg r : {in.a, in.b, in.c})
                if (r != kNoReg && static_cast<size_t>(r) < nv) ++uses[r];
            for (VReg r : in.args)
                if (r != kNoReg && static_cast<size_t>(r) < nv) ++uses[r];
        }
    bool changed = false;
    for (auto& b : fn.blocks) {
        auto& ins = b.insts;
        if (ins.size() < 3) continue;
        for (size_t i = 0; i + 2 < ins.size(); ++i) {
            const Inst& a = ins[i];
            if (a.op != IrOp::CallRt || static_cast<RtFn>(a.imm) != RtFn::RcMark) continue;
            if (a.dst == kNoReg || static_cast<size_t>(a.dst) >= nv) continue;
            if (uses[a.dst] != 1) continue;
            size_t j = i + 1;
            bool ok = true;
            for (; j < ins.size(); ++j) {
                const Inst& c = ins[j];
                if (c.op != IrOp::CallRt) continue;
                const RtFn f = static_cast<RtFn>(c.imm);
                if (f == RtFn::RcCleanup) {
                    // 只认「这一对」：arg 必须正是本 mark 的结果；嵌套
                    // cleanup 说明区间里有别的 mark 对，保守放弃。
                    if (c.args.size() == 1 && c.args[0] == a.dst) {
                        ins.erase(ins.begin() + static_cast<std::ptrdiff_t>(j));
                        ins.erase(ins.begin() + static_cast<std::ptrdiff_t>(i));
                        changed = true;
                        if (i > 0) --i;
                    } else {
                        ok = false;
                    }
                    break;
                }
                if (f == RtFn::RcTemp || f == RtFn::RcTempUnknown ||
                    f == RtFn::RcTempTake) {
                    ok = false;  // 区间内有压栈/弹栈：cleanup 不是空操作
                    break;
                }
            }
            if (!ok || j >= ins.size()) continue;
        }
    }
    return changed;
}
}  // namespace optdetail
}  // namespace pyadamas
