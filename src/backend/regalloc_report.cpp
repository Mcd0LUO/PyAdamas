// backend/regalloc.cpp —— 寄存器/栈槽分配与函数帧
#include <charconv>
#include "backend/impl.h"
#include <queue>
#include <algorithm>

#include "common/block_bitset.h"
#include "backend/live_interval.h"
#include <functional>
#include <ranges>
#include <cstdlib>
#include <cstdio>
#include <climits>

namespace pyadamas {

// regalloc_report.cpp —— 槽区间/精度报告/线性扫描寄存器池（0.801 从 regalloc.cpp 拆出）

bool AsmGen::slot_range_has_call(int64_t beg, int64_t end) const {
        const int64_t kBlockStride = 1 << 20;
        const int64_t b0 = beg / kBlockStride;
        const int64_t b1 = end / kBlockStride;
        // 跨块一律保守判为「有调用」：块之间的跳转可能经过调用点。
        if (b0 != b1) return true;
        if (b0 < 0 || b0 >= static_cast<int64_t>(f_->blocks.size())) return true;
        const auto& insts = f_->blocks[static_cast<size_t>(b0)].insts;
        for (const auto& in : insts) {
            switch (in.op) {
                case IrOp::Call:
                case IrOp::CallRt:
                case IrOp::CallExtern:
                case IrOp::CallPtr:
                case IrOp::CallDirect:
                case IrOp::VCall:
                case IrOp::VCallStatic:
                case IrOp::SuperVCall:
                case IrOp::Setjmp:
                    return true;
                default:
                    break;
            }
        }
        return false;
    }

// ── 通用线性扫描（整型 / 浮点共用）──────────────────────────────
//
// 输入：候选槽号列表、寄存器池、池大小。输出：slot -> 寄存器名（空 = 落栈）。
//
// 与 assign_slot_regs_linear 的区别：那个函数把「区间计算 + 扫描 + 写回
// ra_.slot_reg」揉在一起，只服务整型。这里抽出纯扫描部分，让浮点也能复用 ——
// 浮点原本是「按频次挑前 N 个整函数常驻」，在 nbody 这种同时活跃临时值
// 超过 8 个的函数里浪费严重（实测 79 次 movsd 写栈 + 70 次读栈）。
// ── 精确区间诊断（PYADAMAS_LI_STATS）────────────────────────────
//
// 对比「精确活跃区间」与「[first,last] 粗近似」的差距，用来验证
// 阶段 A（精确 LiveInterval）到底能省多少。
//
// 输出：每个函数的总精确长度 / 总包络长度 / 浪费比例。
// 浪费比例高 = 粗近似把大量不活跃位置算成了活跃 = 图着色/线性扫描
// 会误判冲突。
void AsmGen::report_interval_precision() {
        if (!std::getenv("PYADAMAS_LI_STATS")) return;
        auto ivs = build_precise_intervals(*f_);
        int n_used = 0;
        int64_t precise = 0, envelope = 0, wasted = 0;
        for (const auto& li : ivs) {
            if (li.empty()) continue;
            ++n_used;
            precise += li.totalLength();
            envelope += li.lastPos() - li.firstPos();
            wasted += li.wastedByEnvelope();
        }
        if (n_used == 0) return;
        // **峰值压力对比：精确区间 vs 包络。**
        //
        // 这是「区间级分配能带来多少收益」的上限判据：
        //   - 精确峰值 <= 6（GPR 数）   -> 洞感知分配能让所有槽常驻寄存器；
        //   - 包络峰值 > 6               -> 现在的整函数分配必然溢出。
        // 两者差距越大，重写的价值越大。
        auto peak = [](const std::vector<LiveInterval>& v, bool use_env) {
            std::vector<std::pair<int64_t, int>> ev;
            for (const auto& li : v) {
                if (li.empty()) continue;
                if (use_env) {
                    ev.emplace_back(li.firstPos(), 1);
                    ev.emplace_back(li.lastPos(), -1);
                } else {
                    for (const auto& r : li.ranges) {
                        ev.emplace_back(r.start, 1);
                        ev.emplace_back(r.end, -1);
                    }
                }
            }
            std::ranges::sort(ev, [](const auto& x, const auto& y) {
                return x.first != y.first ? x.first < y.first : x.second < y.second;
            });
            int cur = 0, mx = 0;
            for (const auto& e : ev) { cur += e.second; mx = std::max(mx, cur); }
            return mx;
        };
        std::fprintf(stderr,
                     "[li] %-20s slots=%2d precise=%6lld env=%6lld waste=%4.1f%%  peak: precise=%d env=%d\n",
                     f_->name.c_str(), n_used, static_cast<long long>(precise),
                     static_cast<long long>(envelope),
                     envelope > 0 ? 100.0 * static_cast<double>(wasted) / static_cast<double>(envelope) : 0.0,
                     peak(ivs, false), peak(ivs, true));
}

void AsmGen::linear_scan_pool(const std::vector<int>& cands, const char* const* regs,
                              int nreg, std::vector<std::string>& out) {
        const int nc = static_cast<int>(cands.size());
        if (nc == 0 || nreg <= 0) return;

        // 0) 建立「全局候选下标 -> 本函数局部下标」的映射。
        //    cands 可能是 ra_.slot_reg_cand 的子集（整型 / 浮点分开扫），
        //    而 ra_.slot_reg_cand_idx 存的是**全局**下标 —— 直接用会把区间
        //    算到别的槽上（实测：nbody 输出完全错乱）。
        std::vector<int> local_of(f_->slot_ty.size(), -1);
        for (int ci = 0; ci < nc; ++ci)
            local_of[static_cast<size_t>(cands[static_cast<size_t>(ci)])] = ci;

        // 1) 活跃区间：块内读写位置 + live-in/out 覆盖的整块。
        const int64_t kBlockStride = 1 << 20;
        std::vector<int64_t> first(static_cast<size_t>(nc), INT64_MAX);
        std::vector<int64_t> last(static_cast<size_t>(nc), -1);
        auto touch = [&](int ci, int64_t lo, int64_t hi) {
            if (lo < first[static_cast<size_t>(ci)])
                first[static_cast<size_t>(ci)] = lo;
            if (hi > last[static_cast<size_t>(ci)])
                last[static_cast<size_t>(ci)] = hi;
        };
        for (int b = 0; b < static_cast<int>(f_->blocks.size()); ++b) {
            const int64_t blk_lo = static_cast<int64_t>(b) * kBlockStride;
            const int64_t blk_hi =
                blk_lo + static_cast<int64_t>(f_->blocks[static_cast<size_t>(b)].insts.size());
            int64_t pos = blk_lo;
            for (const auto& in : f_->blocks[static_cast<size_t>(b)].insts) {
                if (in.idx >= 0 && in.idx < static_cast<int>(local_of.size())) {
                    int ci = local_of[static_cast<size_t>(in.idx)];
                    if (ci >= 0 && (in.op == IrOp::LoadSlot || in.op == IrOp::StoreSlot))
                        touch(ci, pos, pos);
                }
                ++pos;
            }
            if (b < static_cast<int>(slot_live_in_.size())) {
                // live 位图是按**全局**候选下标（ra_.slot_reg_cand 的位置）编码的，
                // 这里要通过 ra_.slot_reg_cand_idx 反查后再映射到局部下标。
                for (int ci = 0; ci < nc; ++ci) {
                    int gi = ra_.slot_reg_cand_idx[static_cast<size_t>(cands[static_cast<size_t>(ci)])];
                    if (gi < 0) continue;
                    size_t w = static_cast<size_t>(gi >> 6);
                    uint64_t bit = 1ULL << (gi & 63);
                    if ((slot_live_in_[static_cast<size_t>(b)][w] & bit) ||
                        (slot_live_out_[static_cast<size_t>(b)][w] & bit))
                        touch(ci, blk_lo, blk_hi);
                }
            }
        }

        // 2) 按起点排序。
        struct Live {
            int64_t beg;
            int64_t end;
            int ci;
        };
        std::vector<Live> lives;
        for (int ci = 0; ci < nc; ++ci) {
            if (last[static_cast<size_t>(ci)] < 0) continue;
            lives.push_back({first[static_cast<size_t>(ci)],
                             last[static_cast<size_t>(ci)], ci});
        }
        if (lives.empty()) return;
        std::ranges::sort(lives, [](const Live& a, const Live& b) {
            return a.beg != b.beg ? a.beg < b.beg : a.ci < b.ci;
        });

        // 3) 扫描 + 溢出。
        std::vector<Live> active;
        std::vector<int> owner(static_cast<size_t>(nreg), -1);  // 寄存器 -> ci
        for (const Live& lv : lives) {
            for (size_t i2 = 0; i2 < active.size();) {
                if (active[i2].end < lv.beg) {
                    for (int r = 0; r < nreg; ++r)
                        if (owner[static_cast<size_t>(r)] == active[i2].ci)
                            owner[static_cast<size_t>(r)] = -1;
                    active.erase(active.begin() + static_cast<long>(i2));
                } else {
                    ++i2;
                }
            }
            int free_r = -1;
            for (int r = 0; r < nreg; ++r)
                if (owner[static_cast<size_t>(r)] < 0) {
                    free_r = r;
                    break;
                }
            if (free_r >= 0) {
                owner[static_cast<size_t>(free_r)] = lv.ci;
                out[static_cast<size_t>(cands[static_cast<size_t>(lv.ci)])] = regs[free_r];
                active.push_back(lv);
                continue;
            }
            // 寄存器耗尽：溢出「当前终点最远」的区间（它最晚空出来）。
            size_t worst = 0;
            for (size_t i2 = 1; i2 < active.size(); ++i2)
                if (active[i2].end > active[worst].end) worst = i2;
            if (active[worst].end > lv.end) {
                int freed = -1;
                for (int r = 0; r < nreg; ++r)
                    if (owner[static_cast<size_t>(r)] == active[worst].ci) {
                        freed = r;
                        break;
                    }
                if (freed >= 0) {
                    out[static_cast<size_t>(cands[static_cast<size_t>(active[worst].ci)])].clear();
                    owner[static_cast<size_t>(freed)] = lv.ci;
                    out[static_cast<size_t>(cands[static_cast<size_t>(lv.ci)])] = regs[freed];
                    active[worst] = lv;
                }
            }
        }
    }

}  // namespace pyadamas
