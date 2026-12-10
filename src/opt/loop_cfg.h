// opt/loop_cfg.h —— 循环 pass 共用的 CFG/支配集helpers（R26）
//
// 从 opt/loop.cpp 的匿名命名空间抽出，供 loop.cpp 与 loop_ptr.cpp 共用。
// 全部 inline，避免多 TU 重复符号；语义与 R26 之前的 loop.cpp 实现逐字一致。
#pragma once

#include <cstddef>
#include <cstdint>
#include <vector>

namespace pyadamas {
namespace loopcfg {

inline bool is_terminator(IrOp op) {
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

inline Cfg build_cfg(const IRFunction& fn) {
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
    inline bool has(size_t b) const {
        return b < w_.size() * 64 && ((w_[b >> 6] >> (b & 63)) & 1ULL) != 0;
    }
    // 末字只保留 nb 位有效位，其余清零，保证比较/与运算都一致。
    inline void mask(size_t nb) {
        if (w_.empty()) return;
        const size_t tail = nb & 63;
        if (tail != 0) w_.back() &= (~0ULL >> (64 - tail));
    }
    // 块数增加后扩到新的字数；新字全 0（新增块在此之前不存在，不能被当成支配者）。
    inline void grow(size_t words) {
        if (w_.size() < words) w_.resize(words, 0ULL);
    }
    void set_bit(size_t b) { w_[b >> 6] |= 1ULL << (b & 63); }

  private:
    std::vector<uint64_t> w_;
};

inline std::vector<DomSet> compute_dom(const Cfg& g) {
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
inline void extend_dom_for_preheader(std::vector<DomSet>& dom, const Cfg& g, int p) {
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

}  // namespace loopcfg
}  // namespace pyadamas
