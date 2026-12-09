// opt/loop_rotate.cpp —— 循环旋转（R12：旧形状 #1 与通用形状 #2）
//
// 从 opt/loop.cpp 拆出（文件行数硬限 1200）。实现与判据不变，声明在
// opt/detail.h：rotate_loops_function（#16 旧形状）、rotate_loops_relaxed_function
// （#23 通用形状，#PYADAMAS_LOOP_ROTATE 门控）。
#include "opt/detail.h"

#include <cstdlib>
#include <vector>

namespace pyadamas {
namespace optdetail {

// while 循环的形状是「头块算条件 + branch；体块结尾 jmp 头块」。每次迭代
// 都要执行一条无条件 jmp。把头的条件计算克隆成一个 latch 块、插在体块
// 后面，体块的回边改成跳到 latch：条件求值次数不变（k+1 次），但
// 「jmp 头块」被 latch 末尾的 cmp + 条件跳转替代，而体块→latch 是相邻块，
// 代码生成会省掉这条 jmp。
//
// 旧形状（PYADAMAS_LOOP_ROTATE=0 时唯一启用的口径）：头块 branch 的两个
// 目标里必须有一个就是回边块 B（单块循环体 while）。
// 通用形状（PYADAMAS_LOOP_ROTATE 默认开）：只要求头块 branch 的两个目标
// 都不是头块自己 —— 变换只是把 B→h 这条边换成 B→latch（克隆头块），其余
// 入边保持指向原头块；每条边到达时条件仍求值一次，与旋转前逐点相同。
// for 循环 cond→body→incr→cond、带 continue 的多块循环体因此也能旋转。
//
// 前提（任一不满足就跳过这个循环）：
//  - 函数没有 handler / 不是生成器（块下标改动不碰 landing pad）；
//  - 头块不是函数入口块（入口块的前缀是 rc_mark 之类的序言）；
//  - 头块末尾是 cmp+branch，且 cmp 的操作数在头块内定义时只被头块使用；
//  - 指向头块的回边恰好一条，且该块以 jump 头块结尾。
//
// PYADAMAS_LOOP_ROTATE（默认开；=0 只保留旧形状，产物逐字节回到改动前）：
// 读取点在本文件 rotate_relaxed_on()（函数内 static，进程读一次）；已进
// src/driver/build_cache.cpp 缓存键与 tools/config_registry.def。
static bool rotate_relaxed_on() {
    static const bool on = [] {
        const char* v = std::getenv("PYADAMAS_LOOP_ROTATE");
        return !(v != nullptr && v[0] == '0' && v[1] == '\0');
    }();
    return on;
}

bool rotate_one_loop(IRFunction& fn, bool relaxed) {
    const int nb = static_cast<int>(fn.blocks.size());
    for (int h = 1; h < nb; ++h) {
        auto& hi = fn.blocks[static_cast<size_t>(h)].insts;
        if (hi.size() < 2) continue;
        const Inst& br = hi.back();
        if (br.op != IrOp::Branch || br.a == kNoReg) continue;
        const Inst& cmp = hi[hi.size() - 2];
        if (cmp.op != IrOp::Cmp || cmp.dst != br.a) continue;

        // 从头块可达的块才算循环体；前置块也有「jump 头块」，那是入口边。
        std::vector<char> reach(static_cast<size_t>(nb), 0);
        {
            std::vector<int> stack = {h};
            reach[static_cast<size_t>(h)] = 1;
            while (!stack.empty()) {
                int b = stack.back();
                stack.pop_back();
                if (b < 0 || b >= nb) continue;
                auto& bi = fn.blocks[static_cast<size_t>(b)].insts;
                if (bi.empty()) continue;
                const Inst& last = bi.back();
                auto visit = [&](int t) {
                    if (t >= 0 && t < nb && !reach[static_cast<size_t>(t)]) {
                        reach[static_cast<size_t>(t)] = 1;
                        stack.push_back(t);
                    }
                };
                if (last.op == IrOp::Jump) visit(last.target);
                else if (last.op == IrOp::Branch) {
                    visit(last.target);
                    visit(last.target2);
                } else if (last.op != IrOp::Return && last.op != IrOp::GenYield &&
                           last.op != IrOp::GenAwait && last.op != IrOp::GenRethrow &&
                           last.op != IrOp::GenDone) {
                    visit(b + 1);
                }
            }
        }

        // 头块必须有循环外的前驱（真正的入口边）；否则它只是上一轮旋转
        // 加出来的 latch，再转一次只会复制出死块。
        bool has_outside_pred = false;
        for (int b = 0; b < nb && !has_outside_pred; ++b) {
            if (reach[static_cast<size_t>(b)]) continue;
            auto& bi = fn.blocks[static_cast<size_t>(b)].insts;
            if (bi.empty()) {
                has_outside_pred = (b + 1 == h);
                continue;
            }
            const Inst& last = bi.back();
            if (last.op == IrOp::Jump) {
                has_outside_pred = (last.target == h);
            } else if (last.op == IrOp::Branch) {
                has_outside_pred = (last.target == h || last.target2 == h);
            } else if (last.op != IrOp::Return && last.op != IrOp::GenYield &&
                       last.op != IrOp::GenAwait && last.op != IrOp::GenRethrow &&
                       last.op != IrOp::GenDone) {
                has_outside_pred = (b + 1 == h);
            }
        }
        if (!has_outside_pred) continue;

        // 唯一回边（只数循环体内跳回头块的块）
        int B = -1;
        bool multi = false;
        for (int b = 0; b < nb; ++b) {
            if (b == h) continue;
            if (!reach[static_cast<size_t>(b)]) continue;
            auto& bi = fn.blocks[static_cast<size_t>(b)].insts;
            if (!bi.empty() && bi.back().op == IrOp::Jump && bi.back().target == h) {
                if (B >= 0) {
                    multi = true;
                    break;
                }
                B = b;
            }
        }
        if (multi || B < 0) continue;
        if (!relaxed) {
            // 旧形状：头块的两个后继里必须有一个就是回边块 B（单块循环体
            // while 的形态），另一个是出口。
            int E = -1;
            if (br.target == B) E = br.target2;
            else if (br.target2 == B) E = br.target;
            else continue;
            if (E == h || E == B) continue;
        } else {
            // 通用形状：头块后继不必是回边块（for 的 cond→body 边、continue
            // 路径都行），但后继不能是头块自己 —— 否则 latch 分支又跳回 h，
            // 条件被求值两次。条件操作数的外部使用仍由下面的 external_use
            // 判据把住：h 内定义的 vreg 只能在 h 内使用，否则旋转后别的块
            // 会读到只在循环入口算过一次的陈旧值。
            if (br.target == h || br.target2 == h) continue;
            // 单入口自然循环：循环体内除唯一回边 B 外不能再有其它边进入头块
            //（continue 直接跳头块、顺序贯穿进头块都算）。这类边旋转后仍指向
            // 原头块，语义本身不变，但「单回边」前提被打破时块布局/频率假设
            // 不再成立，保守跳过。
            bool other_entry = false;
            for (int b = 0; b < nb && !other_entry; ++b) {
                if (b == h || !reach[static_cast<size_t>(b)]) continue;
                const auto& bi = fn.blocks[static_cast<size_t>(b)].insts;
                if (bi.empty()) {
                    other_entry = (b + 1 == h);
                    continue;
                }
                const Inst& last = bi.back();
                if (last.op == IrOp::Branch) {
                    other_entry = (last.target == h || last.target2 == h);
                } else if (last.op != IrOp::Return && last.op != IrOp::GenYield &&
                           last.op != IrOp::GenAwait && last.op != IrOp::GenRethrow &&
                           last.op != IrOp::GenDone) {
                    other_entry = (b + 1 == h);
                }
            }
            if (other_entry) continue;
        }

        // 头块里 cmp 之前定义的 vreg 不能在别的块被使用：克隆版只会
        // 在入口执行一次，外部读者会拿到过期值。
        bool external_use = false;
        for (size_t k = 0; k + 1 < hi.size() && !external_use; ++k) {
            VReg dv = hi[k].dst;
            if (dv == kNoReg) continue;
            for (int b = 0; b < nb && !external_use; ++b) {
                if (b == h) continue;
                for (const auto& in : fn.blocks[static_cast<size_t>(b)].insts) {
                    if (in.a == dv || in.b == dv || in.c == dv) {
                        external_use = true;
                        break;
                    }
                    for (VReg r : in.args)
                        if (r == dv) {
                            external_use = true;
                            break;
                        }
                    if (external_use) break;
                }
            }
        }
        if (external_use) continue;

        // 克隆头块（含 branch）到 latch，vreg 全部换新。
        Block latch;
        latch.name = "rot.latch";
        std::unordered_map<VReg, VReg> sub;
        auto mv = [&](VReg r) {
            auto it = sub.find(r);
            return it == sub.end() ? r : it->second;
        };
        latch.insts.reserve(hi.size());
        for (const Inst& src : hi) {
            Inst in = src;
            in.a = mv(src.a);
            in.b = mv(src.b);
            in.c = mv(src.c);
            for (VReg& r : in.args) r = mv(r);
            if (src.dst != kNoReg) {
                VReg nv = static_cast<VReg>(fn.vreg_ty.size());
                fn.vreg_ty.push_back(src.ty);
                sub[src.dst] = nv;
                in.dst = nv;
            }
            latch.insts.push_back(std::move(in));
        }

        // 插入位置 B+1：所有 >= B+1 的块整体后移一格。
        auto bump = [&](int t) { return t >= B + 1 ? t + 1 : t; };
        for (auto& blk : fn.blocks) {
            if (blk.insts.empty()) continue;
            Inst& last = blk.insts.back();
            if (last.op == IrOp::Jump) {
                last.target = bump(last.target);
            } else if (last.op == IrOp::Branch) {
                last.target = bump(last.target);
                last.target2 = bump(last.target2);
            }
        }
        for (auto& in : latch.insts) {
            if (in.op == IrOp::Jump) {
                in.target = bump(in.target);
            } else if (in.op == IrOp::Branch) {
                in.target = bump(in.target);
                in.target2 = bump(in.target2);
            }
        }
        Inst& bj = fn.blocks[static_cast<size_t>(B)].insts.back();
        bj.target = B + 1;
        fn.blocks.insert(fn.blocks.begin() + (B + 1), std::move(latch));
        return true;
    }
    return false;
}

// rotate_loops_function 的 O(nb+边) 前置判断：CFG 没有环（没有回边）时
// rotate_one_loop 不可能成功 —— 它需要一条 B→h 且 B 从 h 可达的回边。
//
// 单函数多块但没有循环的函数（典型：5120 个 if ≈10k 块）里，rotate_one_loop
// 会对每个候选头块做一次整图 DFS + 全块扫描（最坏 O(nb^2)），外层最多 24 轮；
// 这里先用 Kahn 拓扑排序判环：吃不完所有块 ⇔ 有环，没有就直接返回。
// 出边口径与 build_cfg 一致（Jump/Branch 目标；空块/非终止符块顺序贯穿到下一块）；
// 空块的顺序贯穿是 rotate_one_loop 的 DFS 没有的额外边，只会多判出环，
// 因此「判出无环 ⇒ 一定没有可旋转的回边」成立，不会漏掉真正的循环。
static bool cfg_has_cycle(const IRFunction& fn) {
    const int nb = static_cast<int>(fn.blocks.size());
    if (nb < 2) return false;
    std::vector<int> indeg(static_cast<size_t>(nb), 0);
    std::vector<int> succ1(static_cast<size_t>(nb), -1);
    std::vector<int> succ2(static_cast<size_t>(nb), -1);
    auto note_succ = [&](int src, int tgt) {
        if (tgt < 0 || tgt >= nb) return;
        if (succ1[static_cast<size_t>(src)] < 0)
            succ1[static_cast<size_t>(src)] = tgt;
        else
            succ2[static_cast<size_t>(src)] = tgt;
        ++indeg[static_cast<size_t>(tgt)];
    };
    for (int b = 0; b < nb; ++b) {
        const auto& insts = fn.blocks[static_cast<size_t>(b)].insts;
        if (insts.empty()) {
            if (b + 1 < nb) note_succ(b, b + 1);
            continue;
        }
        const Inst& last = insts.back();
        if (last.op == IrOp::Jump) {
            note_succ(b, last.target);
        } else if (last.op == IrOp::Branch) {
            note_succ(b, last.target);
            note_succ(b, last.target2);
        } else if (last.op != IrOp::Return && last.op != IrOp::GenYield &&
                   last.op != IrOp::GenAwait && last.op != IrOp::GenRethrow &&
                   last.op != IrOp::GenDone) {
            if (b + 1 < nb) note_succ(b, b + 1);
        }
    }
    std::vector<int> work;
    work.reserve(static_cast<size_t>(nb));
    for (int b = 0; b < nb; ++b)
        if (indeg[static_cast<size_t>(b)] == 0) work.push_back(b);
    int seen = 0;
    while (!work.empty()) {
        const int b = work.back();
        work.pop_back();
        ++seen;
        const size_t bi = static_cast<size_t>(b);
        for (int k = 0; k < 2; ++k) {
            const int s = k == 0 ? succ1[bi] : succ2[bi];
            if (s < 0) continue;
            if (--indeg[static_cast<size_t>(s)] == 0) work.push_back(s);
        }
    }
    return seen < nb;
}

static bool rotate_loops_impl(IRFunction& fn, bool relaxed) {
    if (fn.has_handlers || fn.is_generator) return false;
    if (!cfg_has_cycle(fn)) return false;
    bool any = false;
    for (int i = 0; i < 24; ++i)
        if (rotate_one_loop(fn, relaxed)) any = true;
        else break;
    return any;
}

// #16（内外层 before BCE/ILV）：旧形状，行为与改动前逐字节相同。
bool rotate_loops_function(IRFunction& fn) { return rotate_loops_impl(fn, false); }

// #23（BCE/ILV 之后）：通用形状。放在 BCE 之后是硬要求 —— 旋转会把
// 「回边→头块」改成「回边→latch」，BCE 的循环识别按自然循环回边定位头块，
// 先旋转会让 BCE 匹配不到（实测 nqueens BCE 收益 −31M Ir 全部丢失）。
// BCE/ILV 的克隆循环已生成，这里旋转它们也安全（守卫引用的 IV/bound 不变）。
// PYADAMAS_LOOP_ROTATE（默认开；=0 时本函数直接返回、产物与改动前逐字节相同）。
bool rotate_loops_relaxed_function(IRFunction& fn) {
    if (!rotate_relaxed_on()) return false;
    return rotate_loops_impl(fn, true);
}


}  // namespace optdetail
}  // namespace pyadamas
