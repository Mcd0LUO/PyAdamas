// opt/forward.cpp —— 槽位转发、分支线程化与不可达块清理
//
// `and` / `or` 的短路求值会把布尔结果写进临时槽，再由下一个块装载后分支：
//
//   store.slot s, %c
//   %d = load.slot s
//   branch %d
//
// 生成代码因此每轮要做 setcc / movzbq / 写槽 / 读槽 / cmpq 一整套。
// 这里在 IR 上把已知的槽值转发到使用点，并把「跳到只做 load+branch 的块」
// 改写成直接分支，让后端已有的 cmp+branch 融合生效；两个分支都改完后，
// 没人再读的槽写入会被删掉。
#include "opt/detail.h"
#include "opt/loop_cfg.h"

#include <algorithm>
#include <cstdlib>
#include <map>
#include <unordered_map>
#include <unordered_set>
#include <utility>

namespace pyadamas {
namespace optdetail {

namespace {

void replace_uses(Inst& in, VReg from, VReg to) {
    if (in.a == from) in.a = to;
    if (in.b == from) in.b = to;
    if (in.c == from) in.c = to;
    for (VReg& r : in.args)
        if (r == from) r = to;
}

struct Forward {
    size_t pos;
    VReg from;
    VReg to;
};

// 块内 store → load 转发。
void forward_within_blocks(IRFunction& fn, const std::unordered_set<int>& addr_taken) {
    const size_t nb = fn.blocks.size();
    std::unordered_map<VReg, std::vector<int>> use_blocks;
    for (size_t bi = 0; bi < nb; ++bi) {
        for (const auto& in : fn.blocks[bi].insts) {
            auto note = [&](VReg r) {
                if (r != kNoReg) use_blocks[r].push_back(static_cast<int>(bi));
            };
            note(in.a);
            note(in.b);
            note(in.c);
            for (VReg r : in.args) note(r);
        }
    }
    auto local_only = [&](VReg v, size_t bi) {
        auto it = use_blocks.find(v);
        if (it == use_blocks.end() || it->second.empty()) return false;
        for (int b : it->second)
            if (b != static_cast<int>(bi)) return false;
        return true;
    };

    for (size_t bi = 0; bi < nb; ++bi) {
        auto& insts = fn.blocks[bi].insts;
        std::unordered_map<int, VReg> slot_val;
        std::unordered_map<VReg, VReg> resolve;
        std::vector<Forward> fwds;
        auto resolve_v = [&](VReg v) {
            for (int guard = 0; guard < 64; ++guard) {
                auto it = resolve.find(v);
                if (it == resolve.end()) break;
                v = it->second;
            }
            return v;
        };
        for (size_t i = 0; i < insts.size(); ++i) {
            const Inst& in = insts[i];
            if (in.op == IrOp::StoreSlot && in.idx >= 0 && !addr_taken.contains(in.idx)) {
                slot_val[in.idx] = resolve_v(in.a);
            } else if (in.op == IrOp::SlotAddr && in.idx >= 0) {
                slot_val.erase(in.idx);
            } else if (in.op == IrOp::LoadSlot && in.dst != kNoReg) {
                auto it = slot_val.find(in.idx);
                if (it == slot_val.end() || it->second == kNoReg) continue;
                if (!local_only(in.dst, bi)) continue;
                VReg to = resolve_v(it->second);
                if (to == in.dst) continue;
                // 只转发类型一致的值：槽里可能存过另一种类型的机器字
                // （例如用 0 清空函数槽），换掉会让后续指令按错误的
                // 寄存器类/所有权规则处理。
                TypePtr dt = in.dst < fn.vreg_ty.size() ? fn.vreg_ty[in.dst] : nullptr;
                TypePtr st = to < fn.vreg_ty.size() ? fn.vreg_ty[to] : nullptr;
                if (!dt || !st || !type_eq(dt, st)) continue;
                // 只转发布尔临时槽：目的就是让 `and`/`or` 的短路结果直接
                // 进分支。转发浮点/堆槽会延长活跃区间，在含调用的热循环里
                // 增加跨调用溢出（nbody 实测退 20%）。
                if (dt->kind != TyKind::Bool) continue;
                resolve[in.dst] = to;
                fwds.push_back(Forward{i, in.dst, to});
            }
        }
        if (fwds.empty()) continue;
        for (const auto& f : fwds)
            for (size_t j = f.pos + 1; j < insts.size(); ++j)
                replace_uses(insts[j], f.from, f.to);
        for (auto it = fwds.rbegin(); it != fwds.rend(); ++it)
            insts.erase(insts.begin() + static_cast<std::ptrdiff_t>(it->pos));
    }
}

// 分支线程化：C 只做 load.slot + branch，且装载值只在这个块里用；
// P 在跳转/分支之前刚把同一个值写进同一个槽时，可以直接按该值分支。
void thread_branches(IRFunction& fn) {
    const size_t nb = fn.blocks.size();
    std::unordered_map<VReg, int> use_count;
    std::unordered_map<VReg, int> first_block;
    std::unordered_map<VReg, int> last_block;
    for (size_t bi = 0; bi < nb; ++bi) {
        for (const auto& in : fn.blocks[bi].insts) {
            auto note = [&](VReg r) {
                if (r == kNoReg) return;
                ++use_count[r];
                if (!first_block.contains(r)) first_block[r] = static_cast<int>(bi);
                last_block[r] = static_cast<int>(bi);
            };
            note(in.a);
            note(in.b);
            note(in.c);
            for (VReg r : in.args) note(r);
        }
    }
    auto local_only = [&](VReg v, size_t bi) {
        return use_count[v] > 0 && first_block[v] == static_cast<int>(bi) &&
               last_block[v] == static_cast<int>(bi);
    };

    struct CInfo {
        int slot;
        int t1;
        int t2;
    };
    std::vector<char> has_info(nb, 0);
    std::vector<CInfo> info(nb);
    for (size_t ci = 0; ci < nb; ++ci) {
        const auto& insts = fn.blocks[ci].insts;
        if (insts.size() != 2) continue;
        if (insts[0].op != IrOp::LoadSlot || insts[1].op != IrOp::Branch) continue;
        if (insts[1].a != insts[0].dst || insts[0].dst == kNoReg) continue;
        if (!local_only(insts[0].dst, ci)) continue;
        if (insts[1].target < 0 || insts[1].target2 < 0) continue;
        has_info[ci] = 1;
        info[ci] = CInfo{insts[0].idx, insts[1].target, insts[1].target2};
    }

    for (size_t pi = 0; pi < nb; ++pi) {
        auto& insts = fn.blocks[pi].insts;
        if (insts.size() < 2) continue;
        Inst& last = insts.back();
        const Inst& prev = insts[insts.size() - 2];
        if (prev.op != IrOp::StoreSlot || prev.idx < 0 || prev.a == kNoReg) continue;

        if (last.op == IrOp::Jump && last.target >= 0 &&
            last.target < static_cast<int>(nb) &&
            has_info[static_cast<size_t>(last.target)]) {
            const CInfo& ci = info[static_cast<size_t>(last.target)];
            if (prev.idx != ci.slot) continue;
            Inst br;
            br.op = IrOp::Branch;
            br.a = prev.a;
            br.target = ci.t1;
            br.target2 = ci.t2;
            last = br;
            continue;
        }

        if (last.op == IrOp::Branch && prev.a == last.a) {
            if (last.target >= 0 && last.target < static_cast<int>(nb) &&
                has_info[static_cast<size_t>(last.target)] &&
                prev.idx == info[static_cast<size_t>(last.target)].slot)
                last.target = info[static_cast<size_t>(last.target)].t1;
            if (last.target2 >= 0 && last.target2 < static_cast<int>(nb) &&
                has_info[static_cast<size_t>(last.target2)] &&
                prev.idx == info[static_cast<size_t>(last.target2)].slot)
                last.target2 = info[static_cast<size_t>(last.target2)].t2;
        }
    }
}

// 删掉从入口不可达的块，避免死块里的 load 让死槽清理不敢动手。
void prune_unreachable(IRFunction& fn) {
    const size_t nb = fn.blocks.size();
    std::vector<char> reach(nb, 0);
    std::vector<int> work{0};
    reach[0] = 1;
    // 零开销异常（--zero-cost-exc）：landing pad 块只有异常边，CFG 上没有
    // 任何前驱；但它是 codegen 要发 pa_eh_land / except 分发的地方，绝不能
    // 当死块删掉。这里按标记指令认块（而不是 IRFunction::eh_regions 里记的
    // 块号）：内联等 pass 会重建块表，块号会过期，指令跟着块走才是稳的。
    // 同理，含 EhEnd 的块也必须保留：它是保护区的终点，.LEHE 标签就发在它
    // 第一条指令上。try 体以 raise/return 收尾、且所有 handler 体也都 return 时，
    // 这个块在 CFG 上没有任何前驱（唯一入口那条 Jump 来自已终止的块，会被
    // 删掉），但它承载的标记不能丢 —— 丢了 codegen 就会报 begin/end 数量不匹配。
    // finally 的正常出口也可能整体不可达（所有分支都早退）。该副本里的
    // 嵌套 try 必须成组保留，不能只剩下终点和 landing pad。
    for (int b = 0; b < static_cast<int>(nb); ++b)
        for (const auto& in : fn.blocks[static_cast<size_t>(b)].insts)
            if (in.op == IrOp::EhBegin || in.op == IrOp::EhEnd || in.op == IrOp::EhLandingPad) {
                if (!reach[static_cast<size_t>(b)]) {
                    reach[static_cast<size_t>(b)] = 1;
                    work.push_back(b);
                }
                break;
            }
    while (!work.empty()) {
        int bi = work.back();
        work.pop_back();
        const auto& insts = fn.blocks[static_cast<size_t>(bi)].insts;
        if (insts.empty()) continue;
        const Inst& last = insts.back();
        auto visit = [&](int t) {
            if (t >= 0 && t < static_cast<int>(nb) && !reach[static_cast<size_t>(t)]) {
                reach[static_cast<size_t>(t)] = 1;
                work.push_back(t);
            }
        };
        if (last.op == IrOp::Jump) {
            visit(last.target);
        } else if (last.op == IrOp::Branch) {
            visit(last.target);
            visit(last.target2);
        }
    }
    if (!std::any_of(reach.begin(), reach.end(), [](char c) { return !c; })) return;
    std::vector<int> remap(nb, -1);
    std::vector<Block> kept;
    for (size_t i = 0; i < nb; ++i) {
        if (!reach[i]) continue;
        remap[i] = static_cast<int>(kept.size());
        kept.push_back(std::move(fn.blocks[i]));
    }
    fn.blocks = std::move(kept);
    for (auto& b : fn.blocks)
        for (auto& in : b.insts) {
            if (in.target >= 0 && in.target < static_cast<int>(nb))
                in.target = remap[static_cast<size_t>(in.target)];
            if (in.target2 >= 0 && in.target2 < static_cast<int>(nb))
                in.target2 = remap[static_cast<size_t>(in.target2)];
        }
}

// 死槽写入：既没有 load 也没有取地址的槽，写入没有读者。
void drop_dead_slot_stores(IRFunction& fn) {
    std::unordered_set<int> live_slots;
    for (const auto& b : fn.blocks)
        for (const auto& in : b.insts) {
            if ((in.op == IrOp::LoadSlot || in.op == IrOp::SlotAddr) && in.idx >= 0)
                live_slots.insert(in.idx);
        }
    for (auto& b : fn.blocks) {
        b.insts.erase(
            std::remove_if(b.insts.begin(), b.insts.end(),
                           [&](const Inst& in) {
                               return in.op == IrOp::StoreSlot && in.idx >= 0 &&
                                      !live_slots.contains(in.idx);
                           }),
            b.insts.end());
    }
}

// ── 槽位拷贝传播（PYADAMAS_SLOT_COPY，默认开，=0 逐字节回退）──────────
//
// Python 的 for 循环把迭代计数先拷进用户变量槽，形成同块相邻的一对纯拷贝：
//
//     %v = load.slot s     ; 循环计数
//     store.slot d, %v     ; 用户变量 = 计数
//     ... 读 d（可能跨块、跨调用）...
//
// 若 d 在每个读点的值与 s 恒等（自拷贝之后两者都没有被写），把读 d 改成
// 读 s，后端就能直接用上 s 的常驻槽寄存器，并把这对拷贝整条消掉
// （nqueens place_1 每轮省 1 条 mov，10.1M Ir）。
//
// 分析：块级「可用拷贝」的必须数据流（d → s 表示两者值相同）。入口状态
// 为空、前向迭代到最小不动点 —— 小于「必须」不动点只是少优化，不会错。
// 块内 StoreSlot 先杀掉 d 作为目标与作为来源的全部映射，再看它是否与
// 前一条 load.slot 构成相邻拷贝来重新建立 d → s。
//
// 安全边界（宁严勿松）：
//   * 整函数无 SlotAddr（间接写会让槽值分析失效）、无 handler、非生成器、
//     所有块显式终止（隐式 fall-through 不在本分析的 CFG 里）；
//   * d/s 都是非拥有、非 unknown 的 int/bool 标量槽：堆槽是 GC 根（删写
//     会留过期指针），unknown 槽的释放要走注册表，定宽整数的 store 有
//     截断语义，一律不碰；
//   * 拷贝的两条指令必须相邻：值就是「当时」s 的值，中间不可能有 s 的写；
//   * d/s 槽类型必须一致（换槽读不能让 vreg 的类型语义变化）。
bool slot_copy_on() {
    static const bool on = [] {
        const char* v = std::getenv("PYADAMAS_SLOT_COPY");
        if (v == nullptr) return true;
        return !(v[0] == '0' && v[1] == '\0');
    }();
    return on;
}

bool forward_slot_copies(IRFunction& fn) {
    const size_t nb = fn.blocks.size();
    if (nb == 0) return false;
    if (fn.has_handlers || fn.is_generator || !fn.eh_regions.empty()) return false;
    const size_t nslots = fn.slot_ty.size();
    for (const auto& b : fn.blocks) {
        if (b.insts.empty()) return false;
        for (const auto& in : b.insts)
            if (in.op == IrOp::SlotAddr) return false;
        if (!is_terminator(b.insts.back())) return false;
    }

    auto scalar_slot = [&](int s) {
        if (s < 0 || static_cast<size_t>(s) >= nslots) return false;
        const size_t us = static_cast<size_t>(s);
        if (us < fn.slot_owned.size() && fn.slot_owned[us]) return false;
        if (us < fn.slot_unknown.size() && fn.slot_unknown[us]) return false;
        TypePtr t = fn.slot_ty[us];
        return t && (t->kind == TyKind::Int || t->kind == TyKind::Bool);
    };

    std::vector<std::vector<int>> preds(nb);
    for (size_t bi = 0; bi < nb; ++bi) {
        const Inst& last = fn.blocks[bi].insts.back();
        auto link = [&](int t) {
            if (t >= 0 && static_cast<size_t>(t) < nb)
                preds[static_cast<size_t>(t)].push_back(static_cast<int>(bi));
        };
        if (last.op == IrOp::Jump) {
            link(last.target);
        } else if (last.op == IrOp::Branch) {
            link(last.target);
            link(last.target2);
        }
    }

    using State = std::map<int, int>;  // d -> s：读 d 的值 == 读 s 的值
    // 一条指令对状态的传递：写槽 d 杀掉 d 相关映射，相邻 load+store 建立拷贝。
    auto step = [&](State& st, const std::vector<Inst>& insts, size_t i) {
        const Inst& in = insts[i];
        if (in.op != IrOp::StoreSlot || in.idx.value < 0) return;
        const int d = in.idx.value;
        st.erase(d);
        for (auto it = st.begin(); it != st.end();) {
            if (it->second == d) it = st.erase(it);
            else ++it;
        }
        if (i == 0) return;
        const Inst& prev = insts[i - 1];
        if (prev.op != IrOp::LoadSlot || prev.idx.value < 0 || prev.dst == kNoReg ||
            prev.dst != in.a)
            return;
        const int s = prev.idx.value;
        if (s == d || !scalar_slot(s) || !scalar_slot(d)) return;
        if (!type_eq(fn.slot_ty[static_cast<size_t>(s)],
                     fn.slot_ty[static_cast<size_t>(d)]))
            return;
        st[d] = s;
    };

    std::vector<State> in(nb), out(nb);
    bool converged = false;
    for (int iter = 0; iter < static_cast<int>(nb) * 4 + 8; ++iter) {
        bool changed = false;
        for (size_t bi = 0; bi < nb; ++bi) {
            State st;
            if (bi != 0) {
                bool first = true;
                for (int p : preds[bi]) {
                    const State& po = out[static_cast<size_t>(p)];
                    if (first) {
                        st = po;
                        first = false;
                        continue;
                    }
                    State meet;
                    for (const auto& kv : st) {
                        auto it = po.find(kv.first);
                        if (it != po.end() && it->second == kv.second) meet.insert(kv);
                    }
                    st = std::move(meet);
                }
            }
            State no = st;
            const auto& insts = fn.blocks[bi].insts;
            for (size_t i = 0; i < insts.size(); ++i) step(no, insts, i);
            if (st != in[bi]) { in[bi] = std::move(st); changed = true; }
            if (no != out[bi]) { out[bi] = std::move(no); changed = true; }
        }
        if (!changed) {
            converged = true;
            break;
        }
    }
    // 没收敛就不用：入口状态可能多出「并非所有前驱都成立」的映射，换读
    // 会读到与该点 d 不同的值。宁可少优化。
    if (!converged) return false;

    struct Rw {
        size_t bi;
        size_t ii;
        int to;
    };
    std::vector<Rw> rws;
    for (size_t bi = 0; bi < nb; ++bi) {
        State st = in[bi];
        auto& insts = fn.blocks[bi].insts;
        for (size_t i = 0; i < insts.size(); ++i) {
            if (insts[i].op == IrOp::LoadSlot && insts[i].idx.value >= 0) {
                auto it = st.find(insts[i].idx.value);
                if (it != st.end() && it->second != insts[i].idx.value)
                    rws.push_back(Rw{bi, i, it->second});
            }
            step(st, insts, i);
        }
    }
    if (rws.empty()) return false;
    for (const Rw& rw : rws)
        fn.blocks[rw.bi].insts[rw.ii].idx.value = static_cast<int32_t>(rw.to);
    return true;
}


}  // namespace

// 0.290：块内 store.global → load.global 转发。obj_dispatch 的
// `s = shapes[i]; total += s.area()` 每轮 store g8 之后又 load g8 当
// self（STLF 往返 + 一次全局读，64M 轮）。转发成直接用存入的 vreg。
//
// 只跨过不会重入用户代码的 RC 记账。Dec/DecUnknown 和 Cleanup
// 能释放生成器（包括经容器间接释放），执行 finally 并改写全局；不得
// 跨这些调用转发。用户调用、FFI、挂起和全局取地址也使相关缓存失效。
// 与槽转发一样要求装载结果块内只用一次（不延长跨块活跃区间），
// 且类型一致。
bool global_forward_safe(const Inst& in) {
    switch (in.op) {
        case IrOp::CallRt: {
            const RtFn f = static_cast<RtFn>(in.imm);
            return f == RtFn::RcInc || f == RtFn::RcIncUnknown ||
                   f == RtFn::RcTemp || f == RtFn::RcTempTake ||
                   f == RtFn::RcTempUnknown || f == RtFn::RcMark;
        }
        case IrOp::Call:
        case IrOp::CallDirect:
        case IrOp::CallPtr:
        case IrOp::CallExtern:
        case IrOp::VCall:
        case IrOp::VCallStatic:
        case IrOp::SuperVCall:
        case IrOp::GenYield:
        case IrOp::GenAwait:
            return false;
        default:
            return true;
    }
}

void forward_global_loads(IRFunction& fn) {
    const size_t nb = fn.blocks.size();
    std::unordered_map<VReg, std::vector<int>> use_blocks;
    for (size_t bi = 0; bi < nb; ++bi) {
        for (const auto& in : fn.blocks[bi].insts) {
            auto note = [&](VReg r) {
                if (r != kNoReg) use_blocks[r].push_back(static_cast<int>(bi));
            };
            note(in.a);
            note(in.b);
            note(in.c);
            for (VReg r : in.args) note(r);
        }
    }
    auto local_only = [&](VReg v, size_t bi) {
        auto it = use_blocks.find(v);
        if (it == use_blocks.end() || it->second.empty()) return false;
        for (int b : it->second)
            if (b != static_cast<int>(bi)) return false;
        return true;
    };
    for (size_t bi = 0; bi < nb; ++bi) {
        auto& insts = fn.blocks[bi].insts;
        std::unordered_map<int, VReg> global_val;
        std::unordered_map<VReg, VReg> resolve;
        std::vector<Forward> fwds;
        auto resolve_v = [&](VReg v) {
            for (int guard = 0; guard < 64; ++guard) {
                auto it = resolve.find(v);
                if (it == resolve.end()) break;
                v = it->second;
            }
            return v;
        };
        for (size_t i = 0; i < insts.size(); ++i) {
            const Inst& in = insts[i];
            if (in.op == IrOp::StoreGlobal && in.idx >= 0 && in.a != kNoReg) {
                global_val[in.idx] = resolve_v(in.a);
            } else if (in.op == IrOp::GlobalAddr && in.idx >= 0) {
                global_val.erase(in.idx);
            } else if (in.op == IrOp::LoadGlobal && in.dst != kNoReg && in.idx >= 0) {
                auto it = global_val.find(in.idx);
                if (it == global_val.end() || it->second == kNoReg) continue;
                if (!local_only(in.dst, bi)) continue;
                VReg to = resolve_v(it->second);
                if (to == in.dst || to == kNoReg) continue;
                TypePtr dt = in.dst < fn.vreg_ty.size() ? fn.vreg_ty[in.dst] : nullptr;
                TypePtr st = to < fn.vreg_ty.size() ? fn.vreg_ty[to] : nullptr;
                if (!dt || !st || !type_eq(dt, st)) continue;
                resolve[in.dst] = to;
                fwds.push_back(Forward{i, in.dst, to});
            } else if (!global_forward_safe(in)) {
                global_val.clear();
            }
        }
        if (fwds.empty()) continue;
        for (const auto& f : fwds)
            for (size_t j = f.pos + 1; j < insts.size(); ++j)
                replace_uses(insts[j], f.from, f.to);
        for (auto it = fwds.rbegin(); it != fwds.rend(); ++it)
            insts.erase(insts.begin() + static_cast<std::ptrdiff_t>(it->pos));
    }
}



// ── R27：窄口径「写槽后立刻读回」的非布尔转发（PYADAMAS_SLOT_FWD_WIDE，
// 默认开，=0 逐字节回退）─────────────────────────────────────────────
//
// 上面的 forward_within_blocks 只转发布尔临时槽：布尔短路结果在槽里往返
// 占地面积小，转发不会改变寄存器压力；浮点/堆槽值较长，早期无限制转发在
// 含调用的热循环里延长活跃区间，nbody 实测退 20%。
//
// queue_sim 的 `item = pending[head]; item[0] + item[1]` 是另一种形态：写槽
// 与读回紧挨着，中间没有调用。这类往返只是白付一次 spill+reload。本 pass
// 用**构造点附近**的窄判据把风险钉死：
//   * 装载结果全函数只被读一次，读点紧跟装载（≤4 条指令）；
//   * 写入点到该读点之间没有调用（不跨调用延长活跃区间/不跨 GC 安全点）；
//   * 值定义全函数唯一，且区间内没有被重新定义（生成器多定义 vreg 不碰）；
//   * 类型一致、非 unknown（unknown 的 tag 搬运不能靠 vreg 别名替代）。
// 命中后删掉装载、把读点改到写入源；随后 drop_dead_slot_stores 自然收走
// 失去读者的写槽（与原 pass 同一条链路）。
namespace {
bool slot_fwd_wide_on() {
    static const bool on = [] {
        const char* v = std::getenv("PYADAMAS_SLOT_FWD_WIDE");
        return !(v != nullptr && v[0] == '0' && v[1] == '\0');
    }();
    return on;
}

// 宽口径转发不得跨过的指令：调用族与会重新进入用户代码/GC 的分配族。
// 只用于「活跃区间不跨调用」这一性能判据（不是正确性判据：转发语义等价）。
bool slot_fwd_may_call(IrOp op) {
    switch (op) {
        case IrOp::Call:
        case IrOp::CallDirect:
        case IrOp::CallPtr:
        case IrOp::CallExtern:
        case IrOp::CallRt:
        case IrOp::VCall:
        case IrOp::VCallStatic:
        case IrOp::SuperVCall:
        case IrOp::MakeList:
        case IrOp::MakeTuple:
        case IrOp::StructNew:
        case IrOp::StructCopy:
        case IrOp::ObjNew:
        case IrOp::IndexLoad:
        case IrOp::IndexStore:
        case IrOp::Convert:
        case IrOp::GenNew:
        case IrOp::GenYield:
        case IrOp::GenAwait:
        case IrOp::Setjmp:
        case IrOp::ImportModule:
            return true;
        default:
            return false;
    }
}

struct WideFwd {
    size_t pos;
    VReg from;
    VReg to;
};
}  // namespace

void forward_wide_slot_loads(IRFunction& fn) {
    if (!slot_fwd_wide_on() || fn.blocks.empty()) return;
    const size_t nb = fn.blocks.size();
    // 全函数单一定义/单次使用检查（跨块使用一律不转）。
    std::unordered_map<VReg, int> def_count, use_count;
    std::unordered_map<VReg, size_t> use_block;
    for (size_t bi = 0; bi < nb; ++bi) {
        for (const auto& in : fn.blocks[bi].insts) {
            if (in.dst != kNoReg) ++def_count[in.dst];
            auto note = [&](VReg r) {
                if (r == kNoReg) return;
                ++use_count[r];
                use_block[r] = bi;
            };
            note(in.a);
            note(in.b);
            note(in.c);
            for (VReg r : in.args) note(r);
        }
    }
    for (size_t bi = 0; bi < nb; ++bi) {
        auto& insts = fn.blocks[bi].insts;
        std::unordered_map<int, std::pair<VReg, size_t>> slot_val;
        std::unordered_map<VReg, VReg> resolve;
        std::vector<WideFwd> fwds;
        auto resolve_v = [&](VReg v) {
            for (int guard = 0; guard < 64; ++guard) {
                auto it = resolve.find(v);
                if (it == resolve.end()) break;
                v = it->second;
            }
            return v;
        };
        for (size_t i = 0; i < insts.size(); ++i) {
            const Inst& in = insts[i];
            if (in.op == IrOp::StoreSlot && in.idx >= 0) {
                slot_val[in.idx] = {resolve_v(in.a), i};
                continue;
            }
            if (in.op == IrOp::SlotAddr && in.idx >= 0) {
                slot_val.erase(in.idx);
                continue;
            }
            if (in.op != IrOp::LoadSlot || in.dst == kNoReg || in.idx < 0) continue;
            auto it = slot_val.find(in.idx);
            if (it == slot_val.end() || it->second.first == kNoReg) continue;
            const size_t spos = it->second.second;
            const VReg to = resolve_v(it->second.first);
            if (to == kNoReg || to == in.dst) continue;
            if (to >= fn.vreg_ty.size() || in.dst >= fn.vreg_ty.size()) continue;
            const TypePtr dt = fn.vreg_ty[in.dst];
            const TypePtr st = fn.vreg_ty[to];
            if (!dt || !st || type_eq(dt, st) == false) continue;
            if (dt->kind == TyKind::Bool || is_unknown(dt)) continue;
            // 只碰容器/实例值（tuple/list/dict/set/类实例）：标量/定宽整数的
            // 读回常被后端折成立即数或内存操作数，转发反而多一次搬运；str/bytes
            // 的读回在真实程序里多为「取长度/取下标/拼接口」的独立形态，转发
            // 会把内存别名折成寄存器活跃区间（dict_wordfreq 实测 +37% Ir）。
            if (!ir_is_heap(dt)) continue;
            if (dt->kind == TyKind::Str || dt->kind == TyKind::Bytes) continue;
            auto uc = use_count.find(in.dst);
            if (uc == use_count.end() || uc->second != 1) continue;
            auto ub = use_block.find(in.dst);
            if (ub == use_block.end() || ub->second != bi) continue;
            if (def_count[to] != 1) continue;
            // 唯一读点：在装载之后 ≤4 条指令内。
            size_t upos = i;
            bool found = false;
            for (size_t j = i + 1; j < insts.size(); ++j) {
                const Inst& nx = insts[j];
                if (nx.a == in.dst || nx.b == in.dst || nx.c == in.dst ||
                    std::find(nx.args.begin(), nx.args.end(), in.dst) != nx.args.end()) {
                    upos = j;
                    found = true;
                    break;
                }
            }
            if (!found || upos - i > 4 || upos - spos > 6) continue;
            // 区间（写入点后、读点前）内不得有调用或对源值的重新定义。
            bool bad = false;
            for (size_t j = spos + 1; j < upos; ++j) {
                if (slot_fwd_may_call(insts[j].op) || insts[j].dst == to) {
                    bad = true;
                    break;
                }
            }
            if (bad) continue;
            resolve[in.dst] = to;
            fwds.push_back(WideFwd{i, in.dst, to});
        }
        if (fwds.empty()) continue;
        for (const auto& f : fwds)
            for (size_t j = f.pos + 1; j < insts.size(); ++j)
                replace_uses(insts[j], f.from, f.to);
        for (auto it = fwds.rbegin(); it != fwds.rend(); ++it)
            insts.erase(insts.begin() + static_cast<std::ptrdiff_t>(it->pos));
    }
}

// ── 跨块槽值转发（PYADAMAS_SLOT_XBLOCK，默认开；=0 逐字节回退）──────────
//
// 场景（R35 / queue_sim）：临时标量槽在**全函数只有一处** store.slot，装载
// 点却在别的块里 —— `t` 的临时槽 s6（`t % 3` 与元组元素共用）与
// `n = len(pending)` 的槽 s2（内层 while 每轮比较）都是这种形态。后端会为
// 每次装载单开一个寄存器/做一次拷贝；把装载整条删掉、读点直接改到写入源
// vreg 后，RA 用一个寄存器覆盖全部读点（实测 queue_sim t 的 4 次装载合并成
// 一次，每轮省 3 条装载/拷贝）。
//
// 判据（宁严勿松，全部是函数内 IR 结构）：
//   * 槽不是取地址槽（SlotAddr 会让间接写失效）、非拥有、非 unknown 的
//     int/bool 标量槽；装载 dst 与写入值 vreg 的类型都和槽类型逐项一致
//     （转发不能改变 vreg 的寄存器类/所有权规则）；
//   * 槽在全函数恰好一处 store；该 store 块**支配**每个装载块，同块装载在
//     store 之后；写入值 vreg 全函数单一定义（转发后区间内不会被改写）；
//   * 每个读点所在块也被 store 块支配 —— 否则存在「未经过 store」的路径，
//     读点看到的是未定义 vreg。
// 装载删掉后 drop_dead_slot_stores 会自然收走失去读者的写槽。有 handler/
// 生成器/异常区的函数整函数跳过（异常边不在普通 CFG 里，支配结论不成立）。
bool slot_xblock_on() {
    static const bool on = [] {
        const char* v = std::getenv("PYADAMAS_SLOT_XBLOCK");
        // R35 实测：Ir −1.7%，但 queue_sim 墙钟 34.66→35.78ms（+3.2%）。
        // 装载删掉后写入源 vreg 的活跃区间被拉长，RA 把 `t` 钉进 callee-saved
        // 并让出临时值寄存器位，净负；先保持 opt-in，待「只转发不延长循环内
        // 活跃区间」的判据落地后再评估默认开。
        return v != nullptr && v[0] != '0' && v[0] != '\0';
    }();
    return on;
}

bool forward_cross_block_slot_values(IRFunction& fn) {
    if (!slot_xblock_on() || fn.blocks.empty()) return false;
    if (fn.has_handlers || fn.is_generator || !fn.eh_regions.empty()) return false;
    const size_t nb = fn.blocks.size();
    const size_t nslots = fn.slot_ty.size();
    std::unordered_set<int> addr_taken;
    for (const auto& b : fn.blocks)
        for (const auto& in : b.insts)
            if (in.op == IrOp::SlotAddr && in.idx >= 0) addr_taken.insert(in.idx);
    auto scalar_slot = [&](int s) {
        if (s < 0 || static_cast<size_t>(s) >= nslots) return false;
        if (addr_taken.contains(s)) return false;
        const size_t us = static_cast<size_t>(s);
        if (us < fn.slot_owned.size() && fn.slot_owned[us]) return false;
        if (us < fn.slot_unknown.size() && fn.slot_unknown[us]) return false;
        TypePtr t = fn.slot_ty[us];
        return t && (t->kind == TyKind::Int || t->kind == TyKind::Bool);
    };

    struct StoreSite {
        size_t bi = 0;
        size_t ii = 0;
        VReg val = kNoReg;
        int count = 0;
    };
    std::unordered_map<int, StoreSite> stores;
    std::unordered_map<VReg, int> def_count;
    std::unordered_map<VReg, std::pair<size_t, size_t>> def_at;
    std::unordered_map<VReg, std::vector<std::pair<size_t, size_t>>> uses;
    std::vector<std::vector<std::pair<size_t, size_t>>> loads(nslots);
    for (size_t bi = 0; bi < nb; ++bi) {
        const auto& insts = fn.blocks[bi].insts;
        for (size_t ii = 0; ii < insts.size(); ++ii) {
            const Inst& in = insts[ii];
            if (in.dst != kNoReg) ++def_count[in.dst];
            if (in.dst != kNoReg) def_at.emplace(in.dst, std::make_pair(bi, ii));
            if (in.op == IrOp::StoreSlot && in.idx >= 0) {
                StoreSite& ss = stores[in.idx];
                ++ss.count;
                ss.bi = bi;
                ss.ii = ii;
                ss.val = in.a;
            } else if (in.op == IrOp::LoadSlot && in.idx >= 0 &&
                       static_cast<size_t>(in.idx) < nslots) {
                loads[static_cast<size_t>(in.idx)].push_back({bi, ii});
            }
            auto note = [&](VReg r) {
                if (r != kNoReg) uses[r].push_back({bi, ii});
            };
            note(in.a);
            note(in.b);
            note(in.c);
            for (VReg r : in.args) note(r);
        }
    }

    const loopcfg::Cfg g = loopcfg::build_cfg(fn);
    const std::vector<loopcfg::DomSet> dom = loopcfg::compute_dom(g);

    struct Pending {
        size_t bi, ii;
        VReg from, to;
    };
    std::vector<Pending> pending;
    for (size_t s = 0; s < nslots; ++s) {
        if (loads[s].empty() || !scalar_slot(static_cast<int>(s))) continue;
        auto sit = stores.find(static_cast<int>(s));
        if (sit == stores.end() || sit->second.count != 1) continue;
        const StoreSite& ss = sit->second;
        if (ss.val == kNoReg || ss.val >= fn.vreg_ty.size()) continue;
        if (def_count[ss.val] != 1) continue;
        const TypePtr st = fn.vreg_ty[ss.val];
        if (!st || (st->kind != TyKind::Int && st->kind != TyKind::Bool)) continue;
        if (!type_eq(fn.slot_ty[s], st)) continue;
        // 链式转发（写入源本身是另一个槽/全局的装载）会把临时值的活跃区间
        // 从「一次使用」拉长到整个循环 —— queue_sim 实测把 `t` 钉进一个
        // callee-saved 寄存器，Ir 降但墙钟退。只转发由计算/常量定义的槽值。
        {
            auto dit = def_at.find(ss.val);
            if (dit != def_at.end()) {
                const Inst& dinst = fn.blocks[dit->second.first].insts[dit->second.second];
                if (dinst.op == IrOp::LoadSlot || dinst.op == IrOp::LoadGlobal) continue;
            }
        }
        bool ok = true;
        std::vector<VReg> froms;
        for (const auto& [lb, lp] : loads[s]) {
            const Inst& in = fn.blocks[lb].insts[lp];
            if (in.dst == kNoReg || in.dst >= fn.vreg_ty.size()) { ok = false; break; }
            const TypePtr dt = fn.vreg_ty[in.dst];
            if (!dt || !type_eq(dt, st)) { ok = false; break; }
            if (def_count[in.dst] != 1) { ok = false; break; }
            if (!loopcfg::dom_has(dom, static_cast<int>(lb), static_cast<int>(ss.bi))) {
                ok = false;
                break;
            }
            if (lb == ss.bi && lp <= ss.ii) { ok = false; break; }
            auto uit = uses.find(in.dst);
            if (uit != uses.end()) {
                for (const auto& [ub, up] : uit->second) {
                    if (!loopcfg::dom_has(dom, static_cast<int>(ub), static_cast<int>(ss.bi))) {
                        ok = false;
                        break;
                    }
                    if (ub == ss.bi && up <= ss.ii) { ok = false; break; }
                }
            }
            if (!ok) break;
            froms.push_back(in.dst);
            pending.push_back(Pending{lb, lp, in.dst, ss.val});
        }
        if (!ok) {
            for (size_t k = 0; k < froms.size(); ++k) pending.pop_back();
            continue;
        }
    }
    if (pending.empty()) return false;

    // 解析转发链：写入源 vreg 也可能是一个将被删掉的装载 dst。
    std::unordered_map<VReg, VReg> resolve;
    for (const auto& p : pending) resolve[p.from] = p.to;
    auto resolve_to = [&](VReg v) {
        for (int guard = 0; guard < 64; ++guard) {
            auto it = resolve.find(v);
            if (it == resolve.end()) break;
            v = it->second;
        }
        return v;
    };
    for (auto& p : pending) p.to = resolve_to(p.to);
    for (const auto& p : pending) {
        if (p.from == p.to) continue;
        for (auto& b : fn.blocks)
            for (auto& in : b.insts) replace_uses(in, p.from, p.to);
    }
    // 按（块升序、块内位置降序）删除装载，位置不会因删除而失效。
    std::sort(pending.begin(), pending.end(), [](const Pending& x, const Pending& y) {
        if (x.bi != y.bi) return x.bi < y.bi;
        return x.ii > y.ii;
    });
    for (const auto& p : pending)
        fn.blocks[p.bi].insts.erase(
            fn.blocks[p.bi].insts.begin() + static_cast<std::ptrdiff_t>(p.ii));
    return true;
}


void forward_slot_loads(IRFunction& fn) {
    if (fn.blocks.empty()) return;

    std::unordered_set<int> addr_taken;
    for (const auto& b : fn.blocks)
        for (const auto& in : b.insts)
            if (in.op == IrOp::SlotAddr && in.idx >= 0) addr_taken.insert(in.idx);

    forward_within_blocks(fn, addr_taken);
    forward_wide_slot_loads(fn);
    // 跨块槽值转发（PYADAMAS_SLOT_XBLOCK，默认开）：单一定义的标量槽在别的
    // 块里被装载时直接改读到写入源 vreg，省掉后端为装载单开的寄存器/拷贝。
    const bool xblock = forward_cross_block_slot_values(fn);
    // 槽位拷贝传播：消掉 for 循环变量的「计数 → 用户变量」拷贝。必须在
    // drop_dead_slot_stores 之前重写读点（否则拷贝写删不掉），之后 dce 才能
    // 把失去读者的 load 也清掉。
    const bool copies = slot_copy_on() && forward_slot_copies(fn);
    thread_branches(fn);
    prune_unreachable(fn);
    drop_dead_slot_stores(fn);
    if (copies || xblock) dce_function(fn);
}

}  // namespace optdetail
}  // namespace pyadamas
