// opt/loop.cpp —— 循环不变量外提与检查型下标版本化
#include "opt/detail.h"
#include <algorithm>
#include <cstdlib>
#include <unordered_map>
#include <unordered_set>

namespace pyadamas {

using namespace optdetail;

namespace {

// ── 循环不变量外提（LICM） ─────────────────────────────────────
//
// 只搬不会抛异常的纯计算和只读装载：纯算术/比较/数值转换、循环内没被写过
// 的局部槽装载、循环内没有调用且没被写过的全局装载。检查型下标会抛越界，
// 外提会让零次循环也执行它，所以不搬。
// 外提点是一个新增前置块：循环外的前驱先跳到它，它再跳到循环头。这样它
// 只在真正进入循环时执行一次。

bool is_terminator(IrOp op) {
    switch (op) {
        case IrOp::Jump:
        case IrOp::Branch:
        case IrOp::Return:
        case IrOp::GenYield:
        case IrOp::GenAwait:
        case IrOp::GenRethrow:
        case IrOp::GenDone:
            return true;
        default:
            return false;
    }
}

struct Cfg {
    std::vector<std::vector<int>> succ;
    std::vector<std::vector<int>> pred;
    std::vector<char> reach;
};

Cfg build_cfg(const IRFunction& fn) {
    const int nb = static_cast<int>(fn.blocks.size());
    Cfg g;
    g.succ.assign(static_cast<size_t>(nb), {});
    g.pred.assign(static_cast<size_t>(nb), {});
    for (int b = 0; b < nb; ++b) {
        const auto& insts = fn.blocks[static_cast<size_t>(b)].insts;
        if (insts.empty()) {
            if (b + 1 < nb) g.succ[static_cast<size_t>(b)].push_back(b + 1);
            continue;
        }
        const Inst& last = insts.back();
        if (last.op == IrOp::Jump) {
            if (last.target >= 0 && last.target < nb)
                g.succ[static_cast<size_t>(b)].push_back(last.target);
        } else if (last.op == IrOp::Branch) {
            if (last.target >= 0 && last.target < nb)
                g.succ[static_cast<size_t>(b)].push_back(last.target);
            if (last.target2 >= 0 && last.target2 < nb)
                g.succ[static_cast<size_t>(b)].push_back(last.target2);
        } else if (!is_terminator(last.op) && b + 1 < nb) {
            g.succ[static_cast<size_t>(b)].push_back(b + 1);
        }
    }
    for (int b = 0; b < nb; ++b)
        for (int s : g.succ[static_cast<size_t>(b)]) g.pred[static_cast<size_t>(s)].push_back(b);
    g.reach.assign(static_cast<size_t>(nb), 0);
    if (nb > 0) {
        std::vector<int> work{0};
        g.reach[0] = 1;
        while (!work.empty()) {
            int b = work.back();
            work.pop_back();
            for (int s : g.succ[static_cast<size_t>(b)])
                if (!g.reach[static_cast<size_t>(s)]) {
                    g.reach[static_cast<size_t>(s)] = 1;
                    work.push_back(s);
                }
        }
    }
    return g;
}

// dom[b] 是 b 的支配块集合。
//
// 用按 64 位字打包的位集表示（语义与原逐字节向量完全相同：同一个不动点、
// 同一次交集顺序、同样的 all-ones 初始化）。大函数上 nb 可达数百到上千，
// 原来每块 nb 字节的逐字节 AND + 逐字节比较是 O(nb^3) 的字节流量，
// 这里是 O(nb^3/64) 的字流量，支配计算结果逐位不变。
class DomSet {
  public:
    DomSet() = default;
    DomSet(size_t words, bool ones)
        : w_(words, ones ? ~0ULL : 0ULL) {}

    uint64_t* words() { return w_.data(); }
    const uint64_t* words() const { return w_.data(); }
    size_t nwords() const { return w_.size(); }
    bool operator==(const DomSet& o) const { return w_ == o.w_; }
    bool has(size_t b) const {
        return b < w_.size() * 64 && ((w_[b >> 6] >> (b & 63)) & 1ULL) != 0;
    }
    // 末字只保留 nb 位有效位，其余清零，保证比较/与运算都一致。
    void mask(size_t nb) {
        if (w_.empty()) return;
        const size_t tail = nb & 63;
        if (tail != 0) w_.back() &= (~0ULL >> (64 - tail));
    }
    // 块数增加后扩到新的字数；新字全 0（新增块在此之前不存在，不能被当成支配者）。
    void grow(size_t words) {
        if (w_.size() < words) w_.resize(words, 0ULL);
    }
    void set_bit(size_t b) { w_[b >> 6] |= 1ULL << (b & 63); }

  private:
    std::vector<uint64_t> w_;
};

std::vector<DomSet> compute_dom(const Cfg& g) {
    const int nb = static_cast<int>(g.succ.size());
    const size_t words = (static_cast<size_t>(nb) + 63) / 64;
    std::vector<DomSet> dom(static_cast<size_t>(nb), DomSet(words, false));
    for (int b = 0; b < nb; ++b)
        if (g.reach[static_cast<size_t>(b)]) dom[static_cast<size_t>(b)] = DomSet(words, true);
    if (nb == 0) return dom;
    for (auto& d : dom) d.mask(static_cast<size_t>(nb));
    dom[0] = DomSet(words, false);
    dom[0].words()[0] = 1ULL;
    bool changed = true;
    while (changed) {
        changed = false;
        for (int b = 1; b < nb; ++b) {
            if (!g.reach[static_cast<size_t>(b)]) continue;
            DomSet nd(words, true);
            nd.mask(static_cast<size_t>(nb));
            bool first = true;
            for (int p : g.pred[static_cast<size_t>(b)]) {
                if (!g.reach[static_cast<size_t>(p)]) continue;
                if (first) {
                    nd = dom[static_cast<size_t>(p)];
                    first = false;
                    continue;
                }
                const uint64_t* dp = dom[static_cast<size_t>(p)].words();
                uint64_t* dst = nd.words();
                for (size_t i = 0; i < words; ++i) dst[i] &= dp[i];
            }
            nd.words()[static_cast<size_t>(b) >> 6] |= 1ULL << (static_cast<size_t>(b) & 63);
            if (!(nd == dom[static_cast<size_t>(b)])) {
                dom[static_cast<size_t>(b)] = std::move(nd);
                changed = true;
            }
        }
    }
    return dom;
}

inline bool dom_has(const std::vector<DomSet>& dom, int h, int b) {
    if (h < 0 || b < 0 || static_cast<size_t>(h) >= dom.size()) return false;
    return dom[static_cast<size_t>(h)].has(static_cast<size_t>(b));
}

// LICM 批量化的配套：hoist_loop 只在函数块表尾部追加一个前置块 p。原实现
// 每 hoist 一个循环就 break 重算 CFG + 支配集（234_re_opt 上 64 轮、64 次
// compute_dom，占该文件 -O2 时间 56%），这里用一次增量更新把新块并入 dom，
// 结果与重新 compute_dom 逐位相同：
//
//   - 插入 p 只把「循环外前驱 o -> 循环头 h」的边换成「o -> p -> h」；旧块
//     之间的路径把 o->p->h 折回 o->h 即可双向映射，支配关系不变；
//   - p 到达的块里，只有「删掉 p 后从入口不可达」的块被 p 支配，补 p 位；
//   - dom[p] = {p} ∪（可达前驱的 dom 交集），与 compute_dom 的闭式一致。
// 两块 DFS（删 p 后入口可达集 r0、从 p 出发可达集 rp）给出 p 的支配域。
void extend_dom_for_preheader(std::vector<DomSet>& dom, const Cfg& g, int p) {
    const int nb = static_cast<int>(g.succ.size());
    const size_t words = (static_cast<size_t>(nb) + 63) / 64;
    for (auto& d : dom) d.grow(words);
    dom.resize(static_cast<size_t>(nb), DomSet(words, false));
    // 不可达的新块：compute_dom 给空集，且它不支配任何人。
    if (!g.reach[static_cast<size_t>(p)]) return;
    // 删掉 skip 块后从 start 出发的可达集（skip < 0 表示不删块）。
    auto reach_from = [&](int start, int skip) {
        std::vector<char> seen(static_cast<size_t>(nb), 0);
        std::vector<int> work{start};
        seen[static_cast<size_t>(start)] = 1;
        while (!work.empty()) {
            const int b = work.back();
            work.pop_back();
            for (int s : g.succ[static_cast<size_t>(b)]) {
                if (s == skip || seen[static_cast<size_t>(s)]) continue;
                seen[static_cast<size_t>(s)] = 1;
                work.push_back(s);
            }
        }
        return seen;
    };
    const std::vector<char> r0 = reach_from(0, p);
    const std::vector<char> rp = reach_from(p, -1);
    bool first = true;
    DomSet nd(words, true);
    nd.mask(static_cast<size_t>(nb));
    for (int q : g.pred[static_cast<size_t>(p)]) {
        if (!g.reach[static_cast<size_t>(q)]) continue;
        if (first) {
            nd = dom[static_cast<size_t>(q)];
            first = false;
            continue;
        }
        const uint64_t* dq = dom[static_cast<size_t>(q)].words();
        uint64_t* dst = nd.words();
        for (size_t i = 0; i < words; ++i) dst[i] &= dq[i];
    }
    if (first) nd = DomSet(words, false);
    nd.set_bit(static_cast<size_t>(p));
    dom[static_cast<size_t>(p)] = std::move(nd);
    // 只补「被 p 支配」的块；p 自己已由 dom[p] 覆盖。
    for (int b = 0; b < nb; ++b) {
        if (b == p || !rp[static_cast<size_t>(b)] || r0[static_cast<size_t>(b)]) continue;
        dom[static_cast<size_t>(b)].set_bit(static_cast<size_t>(p));
    }
}

bool numeric_ty(const TypePtr& t) {
    return t && (t->kind == TyKind::Bool || t->kind == TyKind::Int ||
                 t->kind == TyKind::Float);
}

bool hoist_loop(IRFunction& fn, int h, const std::vector<char>& body,
                const std::vector<DomSet>& dom, size_t n_globals) {
    const int nb = static_cast<int>(fn.blocks.size());
    const auto in_loop = [&](int b) { return body[static_cast<size_t>(b)] != 0; };

    // 循环外前驱；没有就没法插前置块。
    std::vector<int> outside;
    for (int b = 0; b < nb; ++b) {
        if (in_loop(b)) continue;
        const auto& insts = fn.blocks[static_cast<size_t>(b)].insts;
        bool to_h = false;
        if (!insts.empty()) {
            const Inst& last = insts.back();
            if (last.op == IrOp::Jump)
                to_h = last.target == h;
            else if (last.op == IrOp::Branch)
                to_h = last.target == h || last.target2 == h;
            else if (!is_terminator(last.op) && b + 1 == h)
                to_h = true;
        } else if (b + 1 == h) {
            to_h = true;
        }
        if (to_h) outside.push_back(b);
    }
    if (outside.empty()) return false;

    // 循环内的写/调用事实。
    std::vector<char> slot_written(fn.slot_ty.size(), 0);
    std::vector<char> global_written(n_globals, 0);
    bool has_call = false;
    for (int b = 0; b < nb; ++b) {
        if (!in_loop(b)) continue;
        for (const auto& in : fn.blocks[static_cast<size_t>(b)].insts) {
            switch (in.op) {
                case IrOp::StoreSlot:
                    if (in.idx >= 0 && in.idx < static_cast<int>(slot_written.size()))
                        slot_written[static_cast<size_t>(in.idx)] = 1;
                    break;
                case IrOp::StoreGlobal:
                    if (in.idx >= 0 && in.idx < static_cast<int>(global_written.size()))
                        global_written[static_cast<size_t>(in.idx)] = 1;
                    break;
                case IrOp::Call:
                case IrOp::CallRt:
                case IrOp::CallExtern:
                case IrOp::CallDirect:
                case IrOp::VCall:
                case IrOp::VCallStatic:
                case IrOp::SuperVCall:
                    has_call = true;
                    break;
                default:
                    break;
            }
        }
    }
    // 地址被取过的槽不搬（可能被间接写）。
    std::vector<char> slot_addr(fn.slot_ty.size(), 0);
    for (const auto& b : fn.blocks)
        for (const auto& in : b.insts)
            if (in.op == IrOp::SlotAddr && in.idx >= 0 &&
                in.idx < static_cast<int>(slot_addr.size()))
                slot_addr[static_cast<size_t>(in.idx)] = 1;

    // 定义块/多次定义用定长数组（原来是一张 unordered_map + 一个
    // unordered_set）：hoist_loop 每个循环头调用一次、每次都要重建，
    // perf 上「逐指令 emplace + 结点 malloc/free」占编译时间 ~14%。
    // 语义完全一致：首定义块保留（emplace 不覆盖），后续定义打多次标记，
    // 「有没有定义」等价于 def_block >= 0。
    size_t nv = fn.vreg_ty.size();
    std::vector<int> def_block(nv, -1);
    std::vector<uint8_t> multi_def(nv, 0);
    auto grow = [&](VReg r) {
        if (static_cast<size_t>(r) < nv) return;
        nv = static_cast<size_t>(r) + 1;
        def_block.resize(nv, -1);
        multi_def.resize(nv, 0);
    };
    for (int b = 0; b < nb; ++b)
        for (const auto& in : fn.blocks[static_cast<size_t>(b)].insts)
            if (in.dst != kNoReg) {
                grow(in.dst);
                if (def_block[in.dst] < 0)
                    def_block[in.dst] = b;
                else
                    multi_def[in.dst] = 1;
            }

    std::vector<Inst> hoisted;
    std::unordered_set<VReg> hoisted_dst;

    auto operand_ok = [&](VReg r) {
        if (r == kNoReg) return true;
        if (hoisted_dst.contains(r)) return true;
        if (static_cast<size_t>(r) < nv && multi_def[r]) return false;
        const int db = static_cast<size_t>(r) < nv ? def_block[r] : -1;
        if (db < 0) return true;  // 形参等无定义值
        if (in_loop(db)) return false;
        return dom_has(dom, h, db);
    };
    auto operand_numeric = [&](VReg r) {
        return r != kNoReg && r < static_cast<VReg>(fn.vreg_ty.size()) &&
               numeric_ty(fn.vreg_ty[r]);
    };
    auto hoistable = [&](const Inst& in) {
        // 可能抛异常的指令绝不外提：外提会把异常提前到循环之前，甚至让
        // 「零次循环」也抛（0.676 前 float→int Convert 就漏在这里，-O2 与
        // -O0 实测输出不同）。判据统一走 opt_may_raise（共享谓词），不再
        // 在下面各 case 里零散维护。
        if (opt_may_raise(in, &fn)) return false;
        if (in.dst == kNoReg) return false;
        switch (in.op) {
            case IrOp::ConstInt:
            case IrOp::ConstFloat:
            case IrOp::ConstStr:
            case IrOp::ConstNone:
            case IrOp::ConstBig:
            case IrOp::FuncAddr:
                return true;
            case IrOp::Mov:
                return operand_ok(in.a);
            case IrOp::Cmp:
                return operand_ok(in.a) && operand_ok(in.b) && operand_numeric(in.a) &&
                       operand_numeric(in.b);
            case IrOp::Un: {
                TypePtr at = in.a < static_cast<VReg>(fn.vreg_ty.size())
                                 ? fn.vreg_ty[in.a]
                                 : nullptr;
                if (!numeric_ty(at)) return false;
                return operand_ok(in.a);
            }
            case IrOp::Bin: {
                if (!numeric_ty(in.ty)) return false;
                bool ok = ir_is_float(in.ty) ? bin_is_safe_float(in.bop)
                                             : bin_is_safe_int(in.bop);
                return ok && operand_ok(in.a) && operand_ok(in.b) && operand_numeric(in.a) &&
                       operand_numeric(in.b);
            }
            case IrOp::Convert: {
                TypePtr at = in.a < static_cast<VReg>(fn.vreg_ty.size())
                                 ? fn.vreg_ty[in.a]
                                 : nullptr;
                // 可能抛异常的 float→int 已由函数开头的 opt_may_raise 拦掉，
                // 这里只管「能外提的数值转换」。
                return numeric_ty(in.ty) && numeric_ty(at) && operand_ok(in.a);
            }
            case IrOp::LoadSlot: {
                if (in.idx < 0 || in.idx >= static_cast<int>(slot_written.size()))
                    return false;
                // 堆槽（持有引用的槽）不搬。
                //
                // 两个理由：
                //   1) 帧记录登记的是栈槽地址，异常展开按地址读值 ——
                //      把堆指针提到寄存器会让栈槽里留下过期值；
                //   2) 循环里可能有 IndexStore / RC 操作间接影响它，
                //      「槽本身没被 StoreSlot 写过」不足以证明值不变。
                //
                // 实测：nbody 的 energy 把 `load.slot s0`（列表 b）提到
                // licm.pre 之后，栈槽被别的 vreg 复用时读到垃圾指针 ——
                // 段错误在 b[i*7]。这个 bug 在 HEAD 上就存在，只是栈槽
                // 恰好没被覆盖才没暴露。
                if (in.idx < static_cast<int>(fn.slot_ty.size()) &&
                    ir_is_heap(fn.slot_ty[static_cast<size_t>(in.idx)]))
                    return false;
                return !slot_written[static_cast<size_t>(in.idx)] &&
                       !slot_addr[static_cast<size_t>(in.idx)];
            }
            case IrOp::LoadGlobal: {
                if (in.idx < 0 || in.idx >= static_cast<int>(global_written.size()))
                    return false;
                return !has_call && !global_written[static_cast<size_t>(in.idx)];
            }
            default:
                return false;
        }
    };

    bool again = true;
    while (again) {
        again = false;
        for (int b = 0; b < nb; ++b) {
            if (!in_loop(b)) continue;
            auto& insts = fn.blocks[static_cast<size_t>(b)].insts;
            for (size_t i = 0; i < insts.size();) {
                if (!hoistable(insts[i])) {
                    ++i;
                    continue;
                }
                hoisted.push_back(std::move(insts[i]));
                hoisted_dst.insert(hoisted.back().dst);
                insts.erase(insts.begin() + static_cast<std::ptrdiff_t>(i));
                again = true;
            }
        }
    }
    if (hoisted.empty()) return false;

    const int pidx = nb;
    for (int b : outside) {
        auto& insts = fn.blocks[static_cast<size_t>(b)].insts;
        bool terminated = !insts.empty() && is_terminator(insts.back().op);
        bool redirected = false;
        if (!insts.empty()) {
            Inst& last = insts.back();
            if (last.op == IrOp::Jump && last.target == h) {
                last.target = pidx;
                redirected = true;
            } else if (last.op == IrOp::Branch) {
                if (last.target == h) {
                    last.target = pidx;
                    redirected = true;
                }
                if (last.target2 == h) {
                    last.target2 = pidx;
                    redirected = true;
                }
            }
        }
        if (!terminated && !redirected && b + 1 == h) {
            Inst j;
            j.op = IrOp::Jump;
            j.target = pidx;
            insts.push_back(std::move(j));
        }
    }

    Block pre;
    pre.name = "licm.pre";
    pre.insts = std::move(hoisted);
    Inst j;
    j.op = IrOp::Jump;
    j.target = h;
    pre.insts.push_back(std::move(j));
    fn.blocks.push_back(std::move(pre));
    return true;
}

// ── 检查型下标外提（循环版本化） ─────────────────────────────
//
// 循环里 `row[i]` 这类下标如果 base 和 index 都是循环不变量，且循环内
// 没有调用、没有下标写入（长度和元素都不会变），就可以在循环入口检一次
// 边界：通过就走“无检查”的循环副本，不通过走原循环（越界照常在第一次
// 执行的迭代里抛）。两版循环共用槽，只有一版会执行。
// 负下标落到原循环，语义不变；检查型下标本身不会被外提执行，零次循环
// 不会因此多抛异常。

bool version_bounds_loop(IRFunction& fn, int h, const std::vector<char>& body,
                         const std::vector<DomSet>& dom) {
    const int nb = static_cast<int>(fn.blocks.size());
    const auto in_loop = [&](int b) { return body[static_cast<size_t>(b)] != 0; };

    // 循环体内的调用可能改变列表长度/元素，下标版本化就失效了。
    //
    // **但「纯数学运行时函数」不会碰容器** —— pa_math_sqrt / pa_math_sin
    // 之类只算一个标量。实测 bench/compare/nbody.py：热循环里有
    // `math.sqrt(d2)`，因为这条一刀切的判断，整个循环的版本化被放弃，
    // 39 个 index.get + 44 个 index.set 全部带边界检查（18ms vs Go 5ms）。
    //
    // 这里放行「参数全是标量、返回值也是标量」的运行时函数。判据用 RtFn
    // 白名单而不是黑名单 —— 漏放一个容器函数会静默算错，宁可保守。
    auto rtfn_is_pure_scalar = [](RtFn f) {
        switch (f) {
            // 数学：只吃/吐标量
            case RtFn::MathSqrt: case RtFn::MathSin: case RtFn::MathCos:
            case RtFn::MathTan: case RtFn::MathAsin: case RtFn::MathAcos:
            case RtFn::MathAtan: case RtFn::MathAtan2: case RtFn::MathExp:
            case RtFn::MathLog: case RtFn::MathLog2: case RtFn::MathLog10:
            case RtFn::MathPow: case RtFn::MathFabs: case RtFn::MathFloor:
            case RtFn::MathCeil: case RtFn::MathTrunc: case RtFn::MathFmod:
            case RtFn::MathHypot: case RtFn::MathCopysign:
                return true;
            // 只允许不释放引用的记账。Dec 和 Cleanup 可能执行生成器
            // finally，经用户代码改动容器或其元素。
            case RtFn::RcInc:
            case RtFn::RcTemp: case RtFn::RcTempTake:
            case RtFn::RcMark:
                return true;
            default:
                return false;
        }
    };
    for (int b = 0; b < nb; ++b) {
        if (!in_loop(b)) continue;
        for (const auto& in : fn.blocks[static_cast<size_t>(b)].insts) {
            switch (in.op) {
                case IrOp::Call:
                case IrOp::CallExtern:
                case IrOp::CallDirect:
                case IrOp::VCall:
                case IrOp::VCallStatic:
                case IrOp::SuperVCall:
                    return false;
                case IrOp::CallRt:
                    if (!rtfn_is_pure_scalar(static_cast<RtFn>(in.imm))) return false;
                    break;
                // **IndexStore 必须放弃版本化。**
                //
                // 试过放行（理由：IndexStore 只改已有元素、不改 len），
                // 但 `51_bounds_versioning.py` 立刻回归 —— 版本化把候选的
                // IndexLoad 外提到循环入口，如果循环体里的写入改了同一个
                // 位置，外提读到的就是**旧值**，算错。
                //
                // 要安全放行需要做「写后读依赖分析」，判定写入位置和候选
                // 下标是否可能别名 —— 那是独立的一轮工作。
                case IrOp::IndexStore:
                    return false;
                default:
                    break;
            }
        }
    }

    // 同上：定义块/多次定义/循环外使用 三个集合改成定长数组。
    size_t nv = fn.vreg_ty.size();
    std::vector<int> def_block(nv, -1);
    std::vector<uint8_t> multi_def(nv, 0);
    std::vector<uint8_t> used_outside(nv, 0);
    auto grow = [&](VReg r) {
        if (static_cast<size_t>(r) < nv) return;
        nv = static_cast<size_t>(r) + 1;
        def_block.resize(nv, -1);
        multi_def.resize(nv, 0);
        used_outside.resize(nv, 0);
    };
    for (int b = 0; b < nb; ++b) {
        for (const auto& in : fn.blocks[static_cast<size_t>(b)].insts) {
            auto touch = [&](VReg r) {
                if (r == kNoReg || in_loop(b)) return;
                grow(r);
                used_outside[r] = 1;
            };
            touch(in.a);
            touch(in.b);
            touch(in.c);
            for (VReg r : in.args) touch(r);
            if (in.dst != kNoReg) {
                grow(in.dst);
                if (def_block[in.dst] < 0)
                    def_block[in.dst] = b;
                else
                    multi_def[in.dst] = 1;
            }
        }
    }
    auto invariant = [&](VReg r) {
        if (r == kNoReg || (static_cast<size_t>(r) < nv && multi_def[r])) return false;
        const int db = static_cast<size_t>(r) < nv ? def_block[r] : -1;
        if (db < 0) return true;
        if (in_loop(db)) return false;
        return dom_has(dom, h, db);
    };

    struct Cand {
        VReg dst = kNoReg;
        VReg base = kNoReg;
        VReg idx = kNoReg;
        TypePtr ty;
    };
    std::vector<Cand> cands;
    std::unordered_set<VReg> cand_dsts;
    for (int b = 0; b < nb; ++b) {
        if (!in_loop(b)) continue;
        for (const auto& in : fn.blocks[static_cast<size_t>(b)].insts) {
            if (in.op != IrOp::IndexLoad || in.dst == kNoReg) continue;
            if (static_cast<size_t>(in.dst) < nv && used_outside[in.dst]) continue;
            if (!invariant(in.a) || !invariant(in.b)) continue;
            TypePtr bt = in.a < static_cast<VReg>(fn.vreg_ty.size())
                             ? fn.vreg_ty[in.a]
                             : nullptr;
            TypePtr it = in.b < static_cast<VReg>(fn.vreg_ty.size())
                             ? fn.vreg_ty[in.b]
                             : nullptr;
            if (!bt || (bt->kind != TyKind::List && bt->kind != TyKind::Tuple)) continue;
            if (!numeric_ty(it)) continue;
            cands.push_back(Cand{in.dst, in.a, in.b, in.ty});
            cand_dsts.insert(in.dst);
        }
    }
    if (cands.empty()) return false;

    // 循环外前驱（和 LICM 一样，插前置块需要至少一个入口边）。
    std::vector<int> outside;
    for (int b = 0; b < nb; ++b) {
        if (in_loop(b)) continue;
        const auto& insts = fn.blocks[static_cast<size_t>(b)].insts;
        bool to_h = false;
        if (!insts.empty()) {
            const Inst& last = insts.back();
            if (last.op == IrOp::Jump)
                to_h = last.target == h;
            else if (last.op == IrOp::Branch)
                to_h = last.target == h || last.target2 == h;
            else if (!is_terminator(last.op) && b + 1 == h)
                to_h = true;
        } else if (b + 1 == h) {
            to_h = true;
        }
        if (to_h) outside.push_back(b);
    }
    if (outside.empty()) return false;

    std::vector<int> body_sorted;
    for (int b = 0; b < nb; ++b)
        if (in_loop(b)) body_sorted.push_back(b);

    const int guard_idx = nb;
    const int fast_entry_idx = nb + 1;
    const int clone_base = nb + 2;
    std::unordered_map<int, int> block_map;
    for (size_t k = 0; k < body_sorted.size(); ++k)
        block_map[body_sorted[k]] = clone_base + static_cast<int>(k);

    auto alloc_v = [&](TypePtr t) {
        VReg v = static_cast<VReg>(fn.vreg_ty.size());
        fn.vreg_ty.push_back(t ? t : t_unknown());
        return v;
    };

    // 快速循环里每个候选下标对应一个外提好的元素。
    std::vector<VReg> elems;
    std::unordered_map<VReg, VReg> redirect;
    for (const auto& c : cands) {
        VReg e = alloc_v(c.ty);
        elems.push_back(e);
        redirect[c.dst] = e;
    }

    std::vector<VReg> vmap(fn.vreg_ty.size(), kNoReg);
    for (int b : body_sorted) {
        for (const auto& in : fn.blocks[static_cast<size_t>(b)].insts) {
            if (in.dst == kNoReg || cand_dsts.contains(in.dst)) continue;
            vmap[in.dst] = alloc_v(in.ty);
        }
    }
    auto remap_v = [&](VReg r) -> VReg {
        if (r == kNoReg) return r;
        auto it = redirect.find(r);
        if (it != redirect.end()) return it->second;
        if (r < static_cast<VReg>(vmap.size()) && vmap[r] != kNoReg) return vmap[r];
        return r;
    };

    std::vector<Inst> guard;
    VReg ok = kNoReg;
    for (const auto& c : cands) {
        VReg len = alloc_v(t_int());
        Inst ln;
        ln.op = IrOp::Len;
        ln.a = c.base;
        ln.dst = len;
        ln.ty = t_int();
        guard.push_back(std::move(ln));

        VReg zero = alloc_v(t_int());
        Inst zc;
        zc.op = IrOp::ConstInt;
        zc.imm = 0;
        zc.dst = zero;
        zc.ty = t_int();
        guard.push_back(std::move(zc));

        VReg ge = alloc_v(t_bool());
        Inst g;
        g.op = IrOp::Cmp;
        g.cop = CmpKind::Ge;
        g.a = c.idx;
        g.b = zero;
        g.dst = ge;
        g.ty = t_bool();
        guard.push_back(std::move(g));

        VReg lt = alloc_v(t_bool());
        Inst l;
        l.op = IrOp::Cmp;
        l.cop = CmpKind::Lt;
        l.a = c.idx;
        l.b = len;
        l.dst = lt;
        l.ty = t_bool();
        guard.push_back(std::move(l));

        VReg hit = alloc_v(t_int());
        Inst an;
        an.op = IrOp::Bin;
        an.bop = BinKind::BitAnd;
        an.a = ge;
        an.b = lt;
        an.dst = hit;
        an.ty = t_int();
        guard.push_back(std::move(an));

        if (ok == kNoReg) {
            ok = hit;
        } else {
            VReg both = alloc_v(t_int());
            Inst an2;
            an2.op = IrOp::Bin;
            an2.bop = BinKind::BitAnd;
            an2.a = ok;
            an2.b = hit;
            an2.dst = both;
            an2.ty = t_int();
            guard.push_back(std::move(an2));
            ok = both;
        }
    }
    {
        Inst br;
        br.op = IrOp::Branch;
        br.a = ok;
        br.target = fast_entry_idx;
        br.target2 = h;
        guard.push_back(std::move(br));
    }

    std::vector<Inst> fast_entry;
    for (size_t ci = 0; ci < cands.size(); ++ci) {
        Inst ld;
        ld.op = IrOp::IndexLoadUnchecked;
        ld.a = cands[ci].base;
        ld.b = cands[ci].idx;
        ld.dst = elems[ci];
        ld.ty = cands[ci].ty;
        fast_entry.push_back(std::move(ld));
    }
    {
        Inst j;
        j.op = IrOp::Jump;
        j.target = block_map[h];
        fast_entry.push_back(std::move(j));
    }

    std::vector<Block> clones;
    for (int b : body_sorted) {
        Block cb;
        cb.name = "ver." + fn.blocks[static_cast<size_t>(b)].name;
        for (const auto& in : fn.blocks[static_cast<size_t>(b)].insts) {
            if (in.op == IrOp::IndexLoad && cand_dsts.contains(in.dst)) continue;
            Inst out = in;
            out.a = remap_v(in.a);
            out.b = remap_v(in.b);
            out.c = remap_v(in.c);
            for (VReg& r : out.args) r = remap_v(r);
            if (out.dst != kNoReg) out.dst = vmap[in.dst];
            if (out.op == IrOp::Jump) {
                auto m = block_map.find(out.target);
                if (m != block_map.end()) out.target = m->second;
            } else if (out.op == IrOp::Branch) {
                auto m = block_map.find(out.target);
                if (m != block_map.end()) out.target = m->second;
                auto m2 = block_map.find(out.target2);
                if (m2 != block_map.end()) out.target2 = m2->second;
            }
            cb.insts.push_back(std::move(out));
        }
        clones.push_back(std::move(cb));
    }

    // 循环外前驱改跳到守卫块。
    for (int b : outside) {
        auto& insts = fn.blocks[static_cast<size_t>(b)].insts;
        bool terminated = !insts.empty() && is_terminator(insts.back().op);
        bool redirected = false;
        if (!insts.empty()) {
            Inst& last = insts.back();
            if (last.op == IrOp::Jump && last.target == h) {
                last.target = guard_idx;
                redirected = true;
            } else if (last.op == IrOp::Branch) {
                if (last.target == h) {
                    last.target = guard_idx;
                    redirected = true;
                }
                if (last.target2 == h) {
                    last.target2 = guard_idx;
                    redirected = true;
                }
            }
        }
        if (!terminated && !redirected && b + 1 == h) {
            Inst j;
            j.op = IrOp::Jump;
            j.target = guard_idx;
            insts.push_back(std::move(j));
        }
    }

    Block gb;
    gb.name = "ver.guard";
    gb.insts = std::move(guard);
    fn.blocks.push_back(std::move(gb));

    Block fb;
    fb.name = "ver.entry";
    fb.insts = std::move(fast_entry);
    fn.blocks.push_back(std::move(fb));

    for (auto& c : clones) fn.blocks.push_back(std::move(c));
    // R12：原循环体现在只从守卫失败边进入 = 回退冷路径（见 Block::cold）。
    for (int b : body_sorted) fn.blocks[static_cast<size_t>(b)].cold = true;
    return true;
}

}  // namespace

namespace optdetail {

bool licm_function(IRFunction& fn, size_t n_globals) {
    if (fn.has_handlers || fn.is_generator) return false;
    const int nb0 = static_cast<int>(fn.blocks.size());
    if (nb0 < 2) return false;

    // **批量化**：CFG 与支配集只算一次，一轮里扫描所有候选循环。原实现每
    // hoist 一个循环就 break、重建 CFG 再跑一遍 compute_dom（234_re_opt 上
    // 64 轮 × O(nb^3/64)，占该文件 -O2 的 56%+）。两次 hoist 之间只有两类
    // 增量事实要维护，语义与「整轮重算」相同：
    //   1) 新增前置块 p 的支配关系 —— extend_dom_for_preheader()；
    //   2) p 落在哪些循环体内 —— 每个循环体也只有「新增块」这一种变化；
    //      p 的唯一后继是它的目标循环头 h，所以 p 在循环 i 体内 ⇔ h 在
    //      body[i] 里且 i != h。
    // 循环头不会变（新增块是前置块，没有边指回它），候选集也只需建一次。
    Cfg g = build_cfg(fn);
    std::vector<DomSet> dom = compute_dom(g);
    std::vector<std::vector<char>> bodies(static_cast<size_t>(nb0));
    bool found = false;
    for (int n = 0; n < nb0; ++n) {
        if (!g.reach[static_cast<size_t>(n)]) continue;
        for (int h : g.succ[static_cast<size_t>(n)]) {
            if (h < 0 || h >= nb0 || !dom_has(dom, n, h)) continue;
            auto& body = bodies[static_cast<size_t>(h)];
            if (body.empty()) {
                body.assign(static_cast<size_t>(nb0), 0);
                body[static_cast<size_t>(h)] = 1;
            }
            std::vector<int> work{n};
            while (!work.empty()) {
                int x = work.back();
                work.pop_back();
                if (x == h || body[static_cast<size_t>(x)]) continue;
                body[static_cast<size_t>(x)] = 1;
                for (int p : g.pred[static_cast<size_t>(x)]) work.push_back(p);
            }
            found = true;
        }
    }
    if (!found) return false;

    bool any = false;
    // 轮数上限保留 64（与原实现同口径）：层叠循环需要下一轮再扫一遍
    // （内层 preheader 的值被外层循环用到时，外层的候选状态要下一轮才变），
    // 实测降到 1–2 轮；有变化就一定继续，不会漏提。
    for (int guard = 0; guard < 64; ++guard) {
        bool changed = false;
        for (int h = 0; h < nb0; ++h) {
            const auto& body = bodies[static_cast<size_t>(h)];
            if (body.empty()) continue;
            if (!hoist_loop(fn, h, body, dom, n_globals)) continue;
            changed = true;
            any = true;
            // hoist_loop 只在块表尾部追加一个前置块。
            const int p = static_cast<int>(fn.blocks.size()) - 1;
            const Cfg ng = build_cfg(fn);
            extend_dom_for_preheader(dom, ng, p);
            for (int i = 0; i < nb0; ++i) {
                auto& b = bodies[static_cast<size_t>(i)];
                if (b.empty()) continue;
                const bool inside = i != h && b[static_cast<size_t>(h)] != 0;
                b.push_back(inside ? 1 : 0);
            }
        }
        if (!changed) break;
    }
    return any;
}

bool version_bounds_function(IRFunction& fn) {
    if (fn.has_handlers || fn.is_generator) return false;
    std::unordered_set<int> done;
    bool any = false;
    for (int guard = 0; guard < 8; ++guard) {
        const int nb = static_cast<int>(fn.blocks.size());
        if (nb < 2) break;
        Cfg g = build_cfg(fn);
        auto dom = compute_dom(g);

        std::vector<std::vector<char>> bodies(static_cast<size_t>(nb));
        bool found = false;
        for (int n = 0; n < nb; ++n) {
            if (!g.reach[static_cast<size_t>(n)]) continue;
            for (int h : g.succ[static_cast<size_t>(n)]) {
                if (h < 0 || h >= nb || !dom_has(dom, n, h)) continue;
                auto& body = bodies[static_cast<size_t>(h)];
                if (body.empty()) {
                    body.assign(static_cast<size_t>(nb), 0);
                    body[static_cast<size_t>(h)] = 1;
                }
                std::vector<int> work{n};
                while (!work.empty()) {
                    int x = work.back();
                    work.pop_back();
                    if (x == h || body[static_cast<size_t>(x)]) continue;
                    body[static_cast<size_t>(x)] = 1;
                    for (int p : g.pred[static_cast<size_t>(x)]) work.push_back(p);
                }
                found = true;
            }
        }
        if (!found) break;

        bool changed = false;
        for (int h = 0; h < nb && !changed; ++h) {
            if (bodies[static_cast<size_t>(h)].empty() || done.contains(h)) continue;
            if (version_bounds_loop(fn, h, bodies[static_cast<size_t>(h)], dom)) {
                done.insert(h);
                changed = true;
            } else {
                done.insert(h);
            }
        }
        if (!changed) break;
        any = true;
    }
    return any;
}

// ── list data 指针提升（R26）────────────────────────────────────
//
// 问题（docs/arch/66-r25-results.md §3 的定量）：nqueens 每次 cols[c] 访问
// 都走「load 基址槽（list 对象指针）→ 从对象 +16 取 data 指针 → 元素」，
// 两级依赖链；Go 的 slice data 指针常驻 callee-saved，一次访问只有一级。
// 同一循环里同一 list 的多次访问共享同一个 data 指针，可以提到循环外。
//
// 形态：自然循环 L 里用同一堆槽 s 的下标访问点**全部**是 unchecked、且元素
// 确定是标量（int/bool，无 tag/RC 歧义）时：
//   1) 循环前置块：%P = load.slot s; %D = field.get %P+16; store.slot t, %D
//      （t = 新建槽，内容是 data 指针，不是引用 —— 无 RC/GC 语义）
//   2) 每个访问点前插一条 load.slot t（单次使用 → 后端别名成槽寄存器），
//      访问点的 a 改指它并打 Inst::raw_data_base，后端跳过 +16 那一级装载。
//   3) 循环体内每条调用之后重新执行 (1) 的三条：被调方可能 append 到同一个
//      list 对象（原地扩容会让 data 指针变）。这是唯一的失效点 —— 下标写入
//      不改变 data 指针（不扩容），load.slot s 在循环内不被写，GC 不移动
//      list 存储（runtime 的非移动 GC）。
// 正确性依据：任何路径上「t 的值」要么来自进入循环前的前置块，要么来自紧
// 跟调用的重载；两者都在任何使用之前，且调用之外没有别的东西能改 data 指针。
// 缓存槽由后端寄存器分配**优先**放进 callee-saved（IRFunction::slot_data_cache），
// 否则每次访问仍多一条栈装载，收益减半。
//
// flag：PYADAMAS_LIST_PTR（默认开，=0 逐字节回退；参与 modcache 指纹）。
// 结构判据（不做基准特判）：可改写访问 ≥ 2 且 ≥ 循环内调用数 + 1；每循环至多
// 3 个槽；同一槽只由最内层循环缓存一次。

namespace {

bool lp_is_call_op(IrOp op) {
    switch (op) {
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
            return false;
    }
}

// 可以安全缓存的元素/值类型：确定是 int/bool —— 机器表示不可能是指针
//（无 GC/RC 语义），静态已知 → 无 unknown tag、无 float 位模式歧义。
bool lp_scalar_int_ty(const TypePtr& t) {
    return t && (t->kind == TyKind::Int || t->kind == TyKind::Bool);
}

// 这条调用能不能改任何 list 的存储（进而改 data 指针）？
// 判据复用模块级 shape_inert 分析（opt/intloop_bce.cpp）：一个函数被标
// inert ⇔ 它可达的代码里没有 list/dict/set 变更运行时调用、没有非直接
// 调用/外部调用/StoreGlobal/setjmp、没有堆值下标写入。这正好是「被调方
// 不可能 append/扩容任何 list」的保守充分条件 —— 满足时缓存值跨该调用
// 仍然有效，不需要重载。非直接调用（可能走到任意代码）一律按会失效处理。
bool lp_call_shapes_inert(const Inst& in, const std::vector<char>& inert) {
    if (in.op != IrOp::CallDirect) return false;
    if (in.idx < 0 || in.idx >= static_cast<int64_t>(inert.size())) return false;
    return inert[static_cast<size_t>(in.idx)] != 0;
}

}  // namespace

bool list_data_ptr_loop(IRFunction& fn, int h, const std::vector<char>& body,
                        const std::vector<char>& addr_taken,
                        const std::vector<int>& def_cnt,
                        const std::vector<char>& shape_inert,
                        std::vector<char>& handled, int& cache_budget) {
    const int nb = static_cast<int>(fn.blocks.size());
    const int ns = static_cast<int>(fn.slot_ty.size());
    // 唯一循环外前驱（前置块）；没有或有多个就放弃（插入点不唯一）。
    int pre = -1;
    int n_out = 0;
    for (int b = 0; b < nb; ++b) {
        if (body[static_cast<size_t>(b)]) continue;
        const auto& insts = fn.blocks[static_cast<size_t>(b)].insts;
        if (insts.empty()) continue;
        const Inst& last = insts.back();
        const bool to_h = (last.op == IrOp::Jump && last.target == h) ||
                          (last.op == IrOp::Branch &&
                           (last.target == h || last.target2 == h));
        if (to_h) {
            pre = b;
            ++n_out;
        }
    }
    if (pre < 0 || n_out != 1) return false;

    // 循环内堆槽 LoadSlot → vreg 的槽号。
    std::unordered_map<VReg, int> vreg_slot;
    for (int b = 0; b < nb; ++b) {
        if (!body[static_cast<size_t>(b)]) continue;
        for (const auto& in : fn.blocks[static_cast<size_t>(b)].insts) {
            if (in.op != IrOp::LoadSlot || in.dst == kNoReg) continue;
            // 多定义 vreg 的「这次」值不一定是这个 LoadSlot，不能按槽号改写。
            if (in.dst < static_cast<VReg>(def_cnt.size()) && def_cnt[in.dst] != 1) continue;
            if (in.idx < 0 || in.idx >= ns) continue;
            if (!ir_is_heap(fn.slot_ty[static_cast<size_t>(in.idx)])) continue;
            if (addr_taken[static_cast<size_t>(in.idx)]) continue;
            vreg_slot[in.dst] = in.idx;
        }
    }
    if (vreg_slot.empty()) return false;

    // 循环内的写槽 / 调用。
    std::vector<char> slot_written(static_cast<size_t>(ns), 0);
    std::vector<int> call_blocks;
    int n_calls = 0;
    for (int b = 0; b < nb; ++b) {
        if (!body[static_cast<size_t>(b)]) continue;
        bool has_call = false;
        for (const auto& in : fn.blocks[static_cast<size_t>(b)].insts) {
            if (in.op == IrOp::StoreSlot && in.idx >= 0 && in.idx < ns)
                slot_written[static_cast<size_t>(in.idx)] = 1;
            // 只有「可能改 list 存储」的调用才是缓存失效点（见
            // lp_call_shapes_inert）；形状惰性的直接调用不产生重载。
            if (lp_is_call_op(in.op) && !lp_call_shapes_inert(in, shape_inert)) {
                has_call = true;
                ++n_calls;
            }
        }
        if (has_call) call_blocks.push_back(b);
    }

    // 可改写访问点（块内指令下标）。
    std::vector<std::vector<std::pair<size_t, int>>> rewrites(static_cast<size_t>(nb));
    std::unordered_map<int, int> cand_cnt;
    for (int b = 0; b < nb; ++b) {
        if (!body[static_cast<size_t>(b)]) continue;
        const auto& insts = fn.blocks[static_cast<size_t>(b)].insts;
        for (size_t i = 0; i < insts.size(); ++i) {
            const Inst& in = insts[i];
            if (in.op != IrOp::IndexLoadUnchecked && in.op != IrOp::IndexStoreUnchecked)
                continue;
            if (in.a == kNoReg) continue;
            auto it = vreg_slot.find(in.a);
            if (it == vreg_slot.end()) continue;
            const int s = it->second;
            if (slot_written[static_cast<size_t>(s)]) continue;
            if (in.op == IrOp::IndexLoadUnchecked) {
                if (!lp_scalar_int_ty(in.ty)) continue;
            } else {
                // 只改「kind0 已证」的纯 mov 存储快路径（imm==1）：
                // 通用 unchecked 存储要读 list 对象的 kind 元数据，裸 data
                // 指针拿不到对象。
                if (in.imm != 1) continue;
                TypePtr vt = in.c < fn.vreg_ty.size() ? fn.vreg_ty[in.c] : nullptr;
                if (!lp_scalar_int_ty(vt)) continue;
            }
            rewrites[static_cast<size_t>(b)].push_back({i, s});
            ++cand_cnt[s];
        }
    }

    // 资格：(a) 未被别的（更内层）循环缓存过；(b) 可改写访问 ≥ 2；
    // (c) 收益摊得平调用后的重载：访问数 ≥ 调用数 + 1。
    std::vector<int> cands;
    for (const auto& [s, c] : cand_cnt) {
        if (s >= static_cast<int>(handled.size()) || handled[static_cast<size_t>(s)])
            continue;
        if (c < 2 || c < n_calls + 1) continue;
        cands.push_back(s);
    }
    if (cands.empty()) return false;
    std::sort(cands.begin(), cands.end(), [&](int a, int b) {
        const int ca = cand_cnt[a];
        const int cb = cand_cnt[b];
        return ca != cb ? ca > cb : a < b;
    });
    constexpr int kMaxPerLoop = 3;
    if (static_cast<int>(cands.size()) > kMaxPerLoop) cands.resize(kMaxPerLoop);
    if (static_cast<int>(cands.size()) > cache_budget)
        cands.resize(static_cast<size_t>(cache_budget));
    if (cands.empty()) return false;
    cache_budget -= static_cast<int>(cands.size());

    std::unordered_map<int, int> t_of;  // 原槽 → data 指针缓存槽
    for (int s : cands) {
        const int t = fn.new_slot(t_int());
        fn.slot_data_cache.resize(fn.slot_ty.size(), 0);
        fn.slot_data_cache[static_cast<size_t>(t)] = 1;
        t_of[s] = t;
    }
    for (auto& rw : rewrites)
        std::erase_if(rw, [&](const auto& p) { return !t_of.contains(p.second); });

    auto alloc_v = [&](TypePtr ty) {
        VReg v = static_cast<VReg>(fn.vreg_ty.size());
        fn.vreg_ty.push_back(ty ? ty : t_unknown());
        if (fn.vreg_nonneg.size() < fn.vreg_ty.size()) fn.vreg_nonneg.push_back(0);
        return v;
    };
    // 「取一次 data 指针并写进缓存槽 t」的三条。
    auto cache_seq = [&](int s) {
        std::vector<Inst> out;
        VReg p = alloc_v(fn.slot_ty[static_cast<size_t>(s)]);
        Inst ld;
        ld.op = IrOp::LoadSlot;
        ld.idx = s;
        ld.dst = p;
        ld.ty = fn.slot_ty[static_cast<size_t>(s)];
        out.push_back(std::move(ld));
        VReg d = alloc_v(t_int());
        Inst fl;
        fl.op = IrOp::FieldLoad;
        fl.a = p;
        fl.imm = 16;
        fl.fwidth = 8;
        fl.dst = d;
        fl.ty = t_int();
        out.push_back(std::move(fl));
        Inst st;
        st.op = IrOp::StoreSlot;
        st.idx = t_of[s];
        st.a = d;
        out.push_back(std::move(st));
        return out;
    };

    // ── 1) 访问点改写（先做，按原始下标；后面插重载不依赖下标） ──
    for (int b = 0; b < nb; ++b) {
        if (rewrites[static_cast<size_t>(b)].empty()) continue;
        auto& insts = fn.blocks[static_cast<size_t>(b)].insts;
        auto& rw = rewrites[static_cast<size_t>(b)];
        std::vector<Inst> nin;
        nin.reserve(insts.size() + rw.size());
        size_t ri = 0;
        for (size_t i = 0; i < insts.size(); ++i) {
            if (ri < rw.size() && rw[ri].first == i) {
                const int t = t_of[rw[ri].second];
                VReg tv = alloc_v(t_int());
                Inst ld;
                ld.op = IrOp::LoadSlot;
                ld.idx = t;
                ld.dst = tv;
                ld.ty = t_int();
                nin.push_back(std::move(ld));
                Inst op = insts[i];
                op.a = tv;
                op.raw_data_base = true;
                nin.push_back(std::move(op));
                ++ri;
            } else {
                nin.push_back(insts[i]);
            }
        }
        insts = std::move(nin);
    }

    // ── 2) 前置块初始化 ──
    {
        auto& insts = fn.blocks[static_cast<size_t>(pre)].insts;
        std::vector<Inst> add;
        for (int s : cands) {
            auto seq = cache_seq(s);
            add.insert(add.end(), seq.begin(), seq.end());
        }
        const auto pos = insts.end() - 1;  // 终止指令之前
        insts.insert(pos, add.begin(), add.end());
    }

    // ── 3) 循环内每条调用之后重载（失效点） ──
    for (int b : call_blocks) {
        const auto& src = fn.blocks[static_cast<size_t>(b)].insts;
        std::vector<Inst> nin;
        nin.reserve(src.size() + static_cast<size_t>(cands.size()) * 3 * 2);
        for (const auto& in : src) {
            nin.push_back(in);
            if (!lp_is_call_op(in.op)) continue;
            if (is_terminator(in)) continue;  // 不返回的调用：后面没有使用者
            if (lp_call_shapes_inert(in, shape_inert)) continue;  // 形状惰性：data 指针不变
            for (int s : cands) {
                auto seq = cache_seq(s);
                nin.insert(nin.end(), seq.begin(), seq.end());
            }
        }
        fn.blocks[static_cast<size_t>(b)].insts = std::move(nin);
    }

    for (int s : cands) handled[static_cast<size_t>(s)] = 1;
    return true;
}

bool list_data_ptr_function_impl(IRFunction& fn, const std::vector<char>& shape_inert) {
    if (fn.has_handlers || fn.is_generator) return false;
    const int nb0 = static_cast<int>(fn.blocks.size());
    const int ns0 = static_cast<int>(fn.slot_ty.size());
    if (nb0 < 3 || ns0 <= 0) return false;
    // 槽地址被取过 → 可能被间接写，不缓存。
    std::vector<char> addr_taken(static_cast<size_t>(ns0), 0);
    for (const auto& b : fn.blocks)
        for (const auto& in : b.insts)
            if (in.op == IrOp::SlotAddr && in.idx >= 0 && in.idx < ns0)
                addr_taken[static_cast<size_t>(in.idx)] = 1;

    const Cfg g = build_cfg(fn);
    const std::vector<DomSet> dom = compute_dom(g);

    // 自然循环：对每条「n → h 且 h 支配 n」的边，body = h + n 的反向可达。
    struct LoopInfo {
        int h = -1;
        std::vector<char> body;
    };
    std::vector<LoopInfo> loops;
    std::vector<char> seen(static_cast<size_t>(nb0), 0);
    for (int n = 0; n < nb0; ++n) {
        if (!g.reach[static_cast<size_t>(n)]) continue;
        for (int h : g.succ[static_cast<size_t>(n)]) {
            if (h < 0 || h >= nb0 || !dom_has(dom, n, h)) continue;
            if (seen[static_cast<size_t>(h)]) continue;
            seen[static_cast<size_t>(h)] = 1;
            LoopInfo li;
            li.h = h;
            li.body.assign(static_cast<size_t>(nb0), 0);
            li.body[static_cast<size_t>(h)] = 1;
            std::vector<int> work{n};
            while (!work.empty()) {
                const int x = work.back();
                work.pop_back();
                if (x == h || li.body[static_cast<size_t>(x)]) continue;
                li.body[static_cast<size_t>(x)] = 1;
                for (int p : g.pred[static_cast<size_t>(x)]) work.push_back(p);
            }
            loops.push_back(std::move(li));
        }
    }
    if (loops.empty()) return false;
    // 最内层（体最小）先处理：同一槽只由最内层循环缓存一次。
    std::stable_sort(loops.begin(), loops.end(), [](const LoopInfo& a, const LoopInfo& b) {
        size_t ca = 0;
        size_t cb = 0;
        for (char c : a.body) ca += c ? 1u : 0u;
        for (char c : b.body) cb += c ? 1u : 0u;
        return ca != cb ? ca < cb : a.h < b.h;
    });

    std::vector<char> handled(static_cast<size_t>(ns0), 0);
    // 单定义才安全改写（多定义 vreg 在不同点可能是别的值）。
    std::vector<int> def_cnt(fn.vreg_ty.size(), 0);
    for (const auto& b : fn.blocks)
        for (const auto& in : b.insts)
            if (in.dst != kNoReg && in.dst < static_cast<VReg>(def_cnt.size()))
                ++def_cnt[static_cast<size_t>(in.dst)];
    // 每函数最多 4 个缓存槽：留给其它变量至少 2 个 callee-saved。
    int cache_budget = 4;
    bool any = false;
    for (const auto& li : loops) {
        if (list_data_ptr_loop(fn, li.h, li.body, addr_taken, def_cnt, shape_inert,
                               handled, cache_budget))
            any = true;
    }
    return any;
}

// ── 循环旋转 ───────────────────────────────────────────────────
//
}  // namespace optdetail

bool list_data_ptr_on() {
    static const bool on = [] {
        const char* v = std::getenv("PYADAMAS_LIST_PTR");
        return !(v != nullptr && v[0] == '0' && v[1] == '\0');
    }();
    return on;
}

bool list_data_ptr_function(IRFunction& fn, const std::vector<char>& shape_inert) {
    return optdetail::list_data_ptr_function_impl(fn, shape_inert);
}

}  // namespace pyadamas
