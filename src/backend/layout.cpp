// backend/layout.cpp —— 基本块发射顺序（block layout）pass。
//
// 目标：最大化「fall-through 边」的静态权重，使发射器能省掉 jmp：
//   * Jump 块：目标块就是发射顺序里的下一块 → 整条 jmp 不发；
//   * Branch 块：两个目标之一是下一块 → 只发一条条件跳转（省掉第二条 jmp）。
//
// 做法（全部是通用静态启发式，不含程序名/形状特判）：
//   1. 建 CFG，用支配关系求自然循环（回边 = 目标支配源的边），得循环嵌套深度；
//   2. 静态频率 = 100^min(深度,3) × 从入口沿「前向边」传播的分支概率估计；
//   3. 每个块最多一个 fall-through 后继、每个块最多一个 fall-through 前驱，
//      在「显式跳转/分支块」与「目标块」之间跑最大权二分匹配（Kuhn 增广）：
//      权 = 源块的静态频率（命中即省 1 条 jmp）；
//   4. 匹配可能形成环，破环时优先把环上的源块改配到另一个空闲目标（不丢权）；
//   5. 链按「入口链最前、其余按最热降序」拼接成最终发射顺序。
//
// 安全阀：n 很大 / 隐式 fall-through 约束冲突 / 覆盖不全 / 非排列 / 入口不在最前
// 一律回退 IR 原序（返回空 vector 时发射器保持旧行为，=0 亦逐字节回退）。
#include "backend/layout.h"

#include <algorithm>
#include <cstdlib>
#include <cstring>
#include <cstdint>

namespace pyadamas {

namespace {

// PYADAMAS_BLOCK_LAYOUT（默认开；=0 逐字节回退 IR 原序 + 旧布局）。
bool block_layout_on() {
    static const bool on = [] {
        const char* v = std::getenv("PYADAMAS_BLOCK_LAYOUT");
        return !(v != nullptr && v[0] == '0' && v[1] == '\0');
    }();
    return on;
}

// PYADAMAS_LAYOUT_IRPREF（默认开；=0 回退旧匹配顺序，产物逐字节回到 R12）。
// fall-through 匹配的「IR 顺序先验」：分支源块 u 的 IR 下一块（u+1）若也是
// 它的后继，优先匹配为 fall-through。IR 块序由降级器按源码顺序生成，天然把
// 「源码里先写/常走的那条路」放在下一块；旧实现只用块频率+固定的 0.6/0.4
// 真/假分支概率猜方向，对 `if row == n: return`（真分支罕见）、
// `if a and b and c:`（链式 and 失败为常走）这类形状会猜反 —— nqueens
// 热循环因此把「失败继续」路径变成 taken 分支（每轮 2 条 taken，墙钟 +10%）。
// 默认开；=0 回退。
bool layout_irpref_on() {
    static const bool on = [] {
        const char* v = std::getenv("PYADAMAS_LAYOUT_IRPREF");
        return !(v != nullptr && v[0] == '0' && v[1] == '\0');
    }();
    return on;
}


// 编译期成本保护：超大函数不跑 O(n^2) 支配分析，保持 IR 顺序（布局收益集中在
// 中小函数；后端 pass 不能把编译时间拖上去）。
constexpr int kMaxLayoutBlocks = 400;

// 对齐提示的成本保护：每个函数最多对齐 6 个热循环头（每个 ≤63B 填充 + 1 条
// 入口 jmp），避免小函数/多循环程序被填充撑大。
constexpr size_t kMaxAlignedLoopHeaders = 6;

struct Cfg {
    int n = 0;
    int words = 0;
    std::vector<std::vector<int>> succ;
    std::vector<std::vector<int>> pred;
    std::vector<char> live;  // 从入口可达（不可达块 = 守卫第二入口副本）
    std::vector<uint64_t> dom;  // n * words 位集：dom[v * words + w]
    std::vector<int> depth;     // 自然循环嵌套深度

    bool dom_test(int a, int b) const {  // a ∈ dom(b)
        return (dom[static_cast<size_t>(b) * words + static_cast<size_t>(a >> 6)] >>
                static_cast<unsigned>(a & 63)) & 1u;
    }
};

void build_succ(const IRFunction& f, Cfg& g) {
    g.n = static_cast<int>(f.blocks.size());
    g.words = (g.n + 63) / 64;
    g.succ.assign(static_cast<size_t>(g.n), {});
    g.pred.assign(static_cast<size_t>(g.n), {});
    for (int b = 0; b < g.n; ++b) {
        const Block& blk = f.blocks[static_cast<size_t>(b)];
        if (blk.insts.empty()) {
            if (b + 1 < g.n) g.succ[static_cast<size_t>(b)].push_back(b + 1);
            continue;
        }
        const Inst& last = blk.insts.back();
        if (last.op == IrOp::Jump) {
            if (last.target >= 0 && last.target < g.n &&
                last.target != b)
                g.succ[static_cast<size_t>(b)].push_back(last.target);
        } else if (last.op == IrOp::Branch) {
            for (int t : {last.target, last.target2})
                if (t >= 0 && t < g.n && t != b) g.succ[static_cast<size_t>(b)].push_back(t);
        } else if (!is_terminator(last)) {
            if (b + 1 < g.n) g.succ[static_cast<size_t>(b)].push_back(b + 1);
        }
    }
    for (int u = 0; u < g.n; ++u)
        for (int v : g.succ[static_cast<size_t>(u)]) g.pred[static_cast<size_t>(v)].push_back(u);
    // 入口可达性：不可达块（守卫第二入口副本）不参与布局/支配/循环深度 ——
    // 否则它们指向热块的边（回退边）会污染热布局（实测 nqueens 热循环被拆散）。
    g.live.assign(static_cast<size_t>(g.n), 0);
    if (g.n > 0) {
        std::vector<int> work{0};
        g.live[0] = 1;
        while (!work.empty()) {
            const int u = work.back();
            work.pop_back();
            for (int v : g.succ[static_cast<size_t>(u)])
                if (!g.live[static_cast<size_t>(v)]) {
                    g.live[static_cast<size_t>(v)] = 1;
                    work.push_back(v);
                }
        }
    }
}

// 迭代支配集合（Cooper-Harvey-Kennedy 风格的位集实现；n 小，直接不动点）。
bool compute_doms(Cfg& g) {
    const size_t n = static_cast<size_t>(g.n);
    const size_t words = static_cast<size_t>(g.words);
    g.dom.assign(n * words, ~uint64_t{0});
    for (size_t w = 0; w < words; ++w) {
        // 未定义位清零，避免多出的高位污染交集。
        if (g.n % 64 != 0 && w + 1 == words) g.dom[w] &= (uint64_t{1} << (g.n % 64)) - 1;
    }
    // 入口 dom = {0}
    for (size_t w = 0; w < words; ++w) g.dom[w] = 0;
    g.dom[0] = 1;
    bool changed = true;
    int rounds = 0;
    while (changed && rounds++ < g.n + 4) {
        changed = false;
        for (int v = 1; v < g.n; ++v) {
            std::vector<uint64_t> nd(words, ~uint64_t{0});
            const auto& ps = g.pred[static_cast<size_t>(v)];
            if (ps.empty()) {
                std::fill(nd.begin(), nd.end(), 0);
            } else {
                bool first = true;
                for (int p : ps) {
                    const size_t po = static_cast<size_t>(p) * words;
                    if (first) {
                        std::copy(g.dom.begin() + static_cast<std::ptrdiff_t>(po),
                                  g.dom.begin() + static_cast<std::ptrdiff_t>(po + words), nd.begin());
                        first = false;
                    } else {
                        for (size_t w = 0; w < words; ++w) nd[w] &= g.dom[po + w];
                    }
                }
            }
            // v ∈ dom(v)
            nd[static_cast<size_t>(v) >> 6] |= uint64_t{1} << (static_cast<unsigned>(v) & 63);
            // 截断多余高位
            if (g.n % 64 != 0) nd[words - 1] &= (uint64_t{1} << (g.n % 64)) - 1;
            const size_t vo = static_cast<size_t>(v) * words;
            if (!std::equal(nd.begin(), nd.end(), g.dom.begin() + static_cast<std::ptrdiff_t>(vo))) {
                std::copy(nd.begin(), nd.end(), g.dom.begin() + static_cast<std::ptrdiff_t>(vo));
                changed = true;
            }
        }
    }
    return true;
}

// 自然循环深度：回边 u→v（v 支配 u）的循环体 = {v} ∪ 「不经过 v 可达 u 的前驱」。
void compute_loop_depth(Cfg& g) {
    g.depth.assign(static_cast<size_t>(g.n), 0);
    std::vector<uint8_t> inloop(static_cast<size_t>(g.n), 0);
    for (int u = 0; u < g.n; ++u) {
        for (int v : g.succ[static_cast<size_t>(u)]) {
            if (v >= u || v == u) continue;      // 回边：目标在源之前
            if (!g.dom_test(v, u)) continue;     // 且目标支配源
            std::fill(inloop.begin(), inloop.end(), 0);
            std::vector<int> stack{u};
            inloop[static_cast<size_t>(v)] = 1;
            inloop[static_cast<size_t>(u)] = 1;  // 锁存块（回边源）本身也在循环体里
            while (!stack.empty()) {
                const int x = stack.back();
                stack.pop_back();
                for (int p : g.pred[static_cast<size_t>(x)]) {
                    if (p == v || inloop[static_cast<size_t>(p)]) continue;
                    inloop[static_cast<size_t>(p)] = 1;
                    stack.push_back(p);
                }
            }
            for (int x = 0; x < g.n; ++x)
                if (inloop[static_cast<size_t>(x)]) ++g.depth[static_cast<size_t>(x)];
        }
    }
}

// 分支概率启发式（目标 = 真分支，target2 = 假分支）：
//   回边（目标在源之前）→ 0.9；进入更深循环 → 0.85；离开循环 → 0.15；
//   其余按「真分支略热」0.6。loop.cond / if 结构都落在这个模型里。
void branch_probs(const IRFunction& f, const Cfg& g, std::vector<double>& pt,
                  std::vector<double>& pt2) {
    pt.assign(static_cast<size_t>(g.n), 1.0);
    pt2.assign(static_cast<size_t>(g.n), 1.0);
    for (int u = 0; u < g.n; ++u) {
        const Block& blk = f.blocks[static_cast<size_t>(u)];
        if (blk.insts.empty() || blk.insts.back().op != IrOp::Branch) continue;
        const int t = blk.insts.back().target;
        const int t2 = blk.insts.back().target2;
        const int dt = (t >= 0 && t < g.n) ? g.depth[static_cast<size_t>(t)] : 0;
        const int d2 = (t2 >= 0 && t2 < g.n) ? g.depth[static_cast<size_t>(t2)] : 0;
        const bool tb = (t >= 0 && t < u);
        const bool t2b = (t2 >= 0 && t2 < u);
        if (tb && !t2b) {
            pt[static_cast<size_t>(u)] = 0.9;
            pt2[static_cast<size_t>(u)] = 0.1;
        } else if (t2b && !tb) {
            pt[static_cast<size_t>(u)] = 0.1;
            pt2[static_cast<size_t>(u)] = 0.9;
        } else if (dt > d2) {
            pt[static_cast<size_t>(u)] = 0.85;
            pt2[static_cast<size_t>(u)] = 0.15;
        } else if (d2 > dt) {
            pt[static_cast<size_t>(u)] = 0.15;
            pt2[static_cast<size_t>(u)] = 0.85;
        } else {
            pt[static_cast<size_t>(u)] = 0.6;
            pt2[static_cast<size_t>(u)] = 0.4;
        }
    }
}

// 从入口沿前向边 BFS 传播路径概率（只用于块间频率的相对排序）。
void path_probs(const IRFunction& f, const Cfg& g, std::vector<double>& prob) {
    std::vector<double> pt, pt2;
    branch_probs(f, g, pt, pt2);
    prob.assign(static_cast<size_t>(g.n), 0.0);
    prob[0] = 1.0;
    std::vector<char> seen(static_cast<size_t>(g.n), 0);
    seen[0] = 1;
    std::vector<int> q{0};
    for (size_t qi = 0; qi < q.size(); ++qi) {
        const int u = q[qi];
        const auto& ss = g.succ[static_cast<size_t>(u)];
        const Block& blk = f.blocks[static_cast<size_t>(u)];
        const bool br = !blk.insts.empty() && blk.insts.back().op == IrOp::Branch;
        for (size_t k = 0; k < ss.size(); ++k) {
            const int v = ss[k];
            if (v <= u) continue;  // 只沿前向边建树（回边会把概率放大成不动点）
            double p = 1.0;
            if (br && ss.size() == 2) p = (k == 0) ? pt[static_cast<size_t>(u)] : pt2[static_cast<size_t>(u)];
            if (seen[static_cast<size_t>(v)]) continue;
            seen[static_cast<size_t>(v)] = 1;
            prob[static_cast<size_t>(v)] = prob[static_cast<size_t>(u)] * p;
            q.push_back(v);
        }
    }
    // 前向树覆盖不到的块（例如只经回边到达的循环头之后继）用前驱概率的
    // 「最大值」补齐；不动点最多 n 轮。
    for (int round = 0; round < g.n; ++round) {
        bool changed = false;
        for (int u = 0; u < g.n; ++u) {
            if (seen[static_cast<size_t>(u)]) continue;
            double best = 0.0;
            const auto& ps = g.pred[static_cast<size_t>(u)];
            for (int x : ps) {
                if (!seen[static_cast<size_t>(x)]) continue;
                const auto& ss = g.succ[static_cast<size_t>(x)];
                const Block& xb = f.blocks[static_cast<size_t>(x)];
                const bool xbr = !xb.insts.empty() && xb.insts.back().op == IrOp::Branch;
                double p = 1.0;
                if (xbr && ss.size() == 2 && ss[0] == u) p = pt[static_cast<size_t>(x)];
                else if (xbr && ss.size() == 2 && ss[1] == u) p = pt2[static_cast<size_t>(x)];
                best = std::max(best, prob[static_cast<size_t>(x)] * p);
            }
            if (best > 0.0) {
                prob[static_cast<size_t>(u)] = best;
                seen[static_cast<size_t>(u)] = 1;
                changed = true;
            }
        }
        if (!changed) break;
    }
    for (int u = 0; u < g.n; ++u)
        if (!seen[static_cast<size_t>(u)]) prob[static_cast<size_t>(u)] = 1.0;
}

}  // namespace

// PYADAMAS_ALIGN_HOTLOOP（默认开；=0 逐字节回退）：把真自然循环头对齐到
// 64B 边界，让热循环起始地址与前面代码的尺寸波动解耦（地址/DSB 布局效应，
// 见 docs/arch/56-r18-guard-chain.md）。只产出对齐提示，不改变发射顺序。
bool align_hotloop_on() {
    static const bool on = [] {
        const char* v = std::getenv("PYADAMAS_ALIGN_HOTLOOP");
        return !(v != nullptr && v[0] == '0' && v[1] == '\0');
    }();
    return on;
}

// PYADAMAS_GUARD_COLD（默认开；=0 逐字节回退旧形态）：栈守卫冷路径化。
// 旧发射 `cmpq floor,%rsp; jae 1f; call guard; 1:` 里的 jae 是**每次调用都
// taken** 的条件跳转（跳过内联 call）；改成热路径 fall-through、越界跳函数
// 末尾冷块后，热路径只剩一条不 taken 的 jb（fib 实测每调用省 ~1.9 cycles）。
bool guard_cold_on() {
    static const bool on = [] {
        const char* v = std::getenv("PYADAMAS_GUARD_COLD");
        return !(v != nullptr && v[0] == '0' && v[1] == '\0');
    }();
    return on;
}

// PYADAMAS_ALIGN_TAIL（R26，默认 5 = 32B；=0 关；=6 用 64B）：热循环尾块
// 地址稳定化对齐。尾块 = 含自然回边、且回边目标是被判定的热循环头的块。
// 只在被 list data 指针提升改过循环体的函数里生效（见 backend/block.cpp）。
//
// 动因：热循环体尺寸一变，尾块/回边地址就整体漂移，nqueens 实测「Ir 降
// 但墙钟升」多次由它主导（R25 §3 的 IDX_MEMCMP：Ir −7.97% / 墙钟 +12.7%，
// 只是尾块前移 3 字节；R26 的 list data 指针提升同样 −7.6% Ir 却 +6% 墙钟）。
// 把尾块对齐到固定边界后，它的地址只取决于对齐、不再随循环体长度漂移。
// 填充不在执行路径上：上一块若顺序落入尾块，先发一条 jmp 跳板再对齐。
int align_tail_level() {
    static const int level = [] {
        const char* v = std::getenv("PYADAMAS_ALIGN_TAIL");
        if (v == nullptr) return 5;
        if (v[0] == '0' && v[1] == '\0') return 0;
        if (v[0] == '6' && v[1] == '\0') return 6;
        return 5;
    }();
    return level;
}



BlockLayoutPlan compute_block_layout_plan(const IRFunction& f) {
    BlockLayoutPlan plan;
    if (!block_layout_on()) return plan;
    const int n = static_cast<int>(f.blocks.size());
    if (n < 3 || n > kMaxLayoutBlocks) return plan;
    // 有异常处理区的函数不重排：LSDA 的 call-site 区间是「EhBegin 标签 →
    // EhEnd 标签」之间的**连续地址范围**（见 backend/codegen_eh.cpp），
    // 重排会让保护区内外块交错、甚至 end 落在 begin 之前（uleb128 负数差）。
    if (f.has_handlers) return plan;
    // 末尾块若没有终止指令，函数靠 codegen 在**最后发射的块**后面补兜底
    // epilogue；重排会把它挪到中间，顺序落入下一块 -> 语义变了。不重排。
    if (f.blocks.back().insts.empty() || !f.blocks.back().terminated()) return plan;

    Cfg g;
    build_succ(f, g);
    // 摘掉不可达块（守卫第二入口副本）的所有边：后面的支配/循环深度/匹配
    // 只看可达块，结果与「没有这些块」逐位相同；它们最后整体追加到末尾。
    {
        std::vector<char> dead(static_cast<size_t>(n), 0);
        for (int u = 0; u < n; ++u)
            if (!g.live[static_cast<size_t>(u)]) dead[static_cast<size_t>(u)] = 1;
        for (int u = 0; u < n; ++u) {
            auto& es = g.succ[static_cast<size_t>(u)];
            if (dead[static_cast<size_t>(u)]) {
                es.clear();
                continue;
            }
            es.erase(std::remove_if(es.begin(), es.end(), [&](int v) {
                         return dead[static_cast<size_t>(v)] != 0;
                     }),
                     es.end());
        }
        for (int v = 0; v < n; ++v) {
            auto& ps = g.pred[static_cast<size_t>(v)];
            ps.erase(std::remove_if(ps.begin(), ps.end(), [&](int u) {
                         return dead[static_cast<size_t>(u)] != 0;
                     }),
                     ps.end());
        }
    }
    compute_doms(g);
    compute_loop_depth(g);
    std::vector<double> prob;
    path_probs(f, g, prob);
    std::vector<double> pt, pt2;
    branch_probs(f, g, pt, pt2);

    // 静态频率：循环深度主导（10^2 一档），分支概率微调。
    std::vector<int64_t> freq(static_cast<size_t>(n), 1);
    for (int b = 0; b < n; ++b) {
        int d = std::min(g.depth[static_cast<size_t>(b)], 3);
        int64_t base = 1;
        for (int k = 0; k < d; ++k) base *= 100;
        double p = prob[static_cast<size_t>(b)];
        if (p <= 0.0) p = 1.0;
        if (p > 1.0) p = 1.0;
        freq[static_cast<size_t>(b)] = std::max<int64_t>(1, static_cast<int64_t>(base * p * 100.0));
    }

    // ── 热自然循环头（PYADAMAS_ALIGN_HOTLOOP，默认开；纯对齐提示） ─────────
    // 回边 u→v（v 支配 u）的 v 是真循环头。只把它标成对齐点、**不改变发射
    // 顺序**：发射器把它的入口对齐到 64B，让热循环地址与「前面代码尺寸」
    // 解耦（guard chain 融合会缩短守卫 183B 并把热循环挪进坏地址槽，墙钟
    // +14% 而非 Ir 收益；见 docs/arch/56-r18-guard-chain.md §3）。
    // 频率/深度与布局匹配共用同一套静态估计；冷循环不入选，避免代码膨胀。
    if (align_hotloop_on()) {
        plan.hot_loop_header.assign(static_cast<size_t>(n), 0);
        plan.backedge_src.assign(static_cast<size_t>(n), 0);
        // 排序键：循环嵌套深度优先（深度高的循环每外层迭代都要进入），其次
        // 静态频率，再次块号（确定性）。不能用「频率阈值」筛热循环：nqueens 的
        // 热循环前面是一串 ilv 检查块，path_probs 沿「每个检查都按真分支走」
        // 连乘后概率被低估两个数量级（实测 freq≈60），真正的热循环会被漏掉。
        struct HotHdr {
            int depth;
            int64_t freq;
            int block;
        };
        std::vector<HotHdr> hot;
        std::vector<char> seen(static_cast<size_t>(n), 0);
        for (int u = 0; u < n; ++u) {
            if (!g.live[static_cast<size_t>(u)]) continue;
            const Block& blk = f.blocks[static_cast<size_t>(u)];
            if (blk.insts.empty()) continue;
            const Inst& t = blk.insts.back();
            const int nt = (t.op == IrOp::Jump) ? 1 : (t.op == IrOp::Branch ? 2 : 0);
            for (int k = 0; k < nt; ++k) {
                const int v = (k == 0) ? t.target : t.target2;
                if (v < 0 || v >= n || v == u || !g.live[static_cast<size_t>(v)]) continue;
                if (!g.dom_test(v, u)) continue;  // 不是自然回边
                plan.backedge_src[static_cast<size_t>(u)] = 1;
                // 入口块（函数序言）不做循环头对齐：它由 FN_ALIGN 处理。
                if (v == 0 || seen[static_cast<size_t>(v)]) continue;
                seen[static_cast<size_t>(v)] = 1;
                if (g.depth[static_cast<size_t>(v)] < 1) continue;  // 非自然循环
                hot.push_back({g.depth[static_cast<size_t>(v)], freq[static_cast<size_t>(v)], v});
            }
        }
        std::sort(hot.begin(), hot.end(), [](const HotHdr& a, const HotHdr& b) {
            if (a.depth != b.depth) return a.depth > b.depth;
            if (a.freq != b.freq) return a.freq > b.freq;
            return a.block < b.block;
        });
        for (size_t i = 0; i < hot.size() && i < kMaxAlignedLoopHeaders; ++i)
            plan.hot_loop_header[static_cast<size_t>(hot[i].block)] = 1;
    }

    // 目标块的后继优先序：静态频率降序，其次分支概率降序，再次块号（确定性）。
    // ── R36：最热**顶层**自然循环的循环头（PYADAMAS_ALIGN_LOOPBODY） ──
    // 旋转后的热循环起点就是 header（queue_sim 的 for 体入口 = 自然回边目标）。
    // 只取一个：填充会改变其后所有块的地址，两层叠着对齐实测 queue_sim 反而
    // +15%（见 layout.h 的说明）。判据纯 CFG/静态频率，无程序特判。
    if (align_loopbody_on()) {
        plan.hot_loop_body.assign(static_cast<size_t>(n), 0);
        int64_t best_freq = -1;
        int best_block = -1;
        std::vector<char> seen_body(static_cast<size_t>(n), 0);
        for (int u = 0; u < n; ++u) {
            if (!g.live[static_cast<size_t>(u)]) continue;
            const Block& blk = f.blocks[static_cast<size_t>(u)];
            if (blk.insts.empty()) continue;
            const Inst& t = blk.insts.back();
            const int nt = (t.op == IrOp::Jump) ? 1 : (t.op == IrOp::Branch ? 2 : 0);
            for (int k = 0; k < nt; ++k) {
                const int v = (k == 0) ? t.target : t.target2;
                if (v < 0 || v >= n || v == u || !g.live[static_cast<size_t>(v)]) continue;
                if (!g.dom_test(v, u)) continue;              // 非自然回边
                if (g.depth[static_cast<size_t>(v)] != 1) continue;  // 只做顶层循环
                if (seen_body[static_cast<size_t>(v)]) continue;
                seen_body[static_cast<size_t>(v)] = 1;
                // 只对齐「大且含调用的循环体」：小的纯算术热循环对任何代码位移都
                // 极敏感（collatz 实测 +21%），而大循环体（queue_sim/dict）的
                // 对齐收益稳定（−3%/−5%）。判据纯结构，无程序特判。
                std::vector<char> in_body(static_cast<size_t>(n), 0);
                {
                    std::vector<int> work{u};
                    in_body[static_cast<size_t>(u)] = 1;
                    while (!work.empty()) {
                        const int x = work.back();
                        work.pop_back();
                        for (int p : g.pred[static_cast<size_t>(x)]) {
                            if (p == v || p < 0 || p >= n) continue;
                            if (!g.live[static_cast<size_t>(p)] || in_body[static_cast<size_t>(p)])
                                continue;
                            in_body[static_cast<size_t>(p)] = 1;
                            work.push_back(p);
                        }
                    }
                }
                int body_blocks = 0;
                int body_insts = 0;
                bool body_has_call = false;
                for (int b = 0; b < n; ++b) {
                    if (!in_body[static_cast<size_t>(b)]) continue;
                    ++body_blocks;
                    for (const auto& in2 : f.blocks[static_cast<size_t>(b)].insts) {
                        ++body_insts;
                        switch (in2.op) {
                            case IrOp::Call:
                            case IrOp::CallRt:
                            case IrOp::CallExtern:
                            case IrOp::CallDirect:
                            case IrOp::CallPtr:
                            case IrOp::VCall:
                            case IrOp::VCallStatic:
                            case IrOp::SuperVCall:
                                body_has_call = true;
                                break;
                            default: break;
                        }
                    }
                }
                if (!body_has_call || body_blocks < 6 || body_insts < 30) continue;
                const int64_t fh = freq[static_cast<size_t>(v)];
                if (best_block < 0 || fh > best_freq ||
                    (fh == best_freq && v < best_block)) {
                    best_freq = fh;
                    best_block = v;
                }
            }
        }
        if (best_block >= 0) plan.hot_loop_body[static_cast<size_t>(best_block)] = 1;
    }
    std::vector<std::vector<int>> pref(static_cast<size_t>(n));
    for (int u = 0; u < n; ++u) {
        const auto& ss = g.succ[static_cast<size_t>(u)];
        const Block& blk = f.blocks[static_cast<size_t>(u)];
        const bool br = !blk.insts.empty() && blk.insts.back().op == IrOp::Branch;
        std::vector<std::pair<int, double>> cand;
        for (size_t k = 0; k < ss.size(); ++k) {
            double p = 1.0;
            if (br && ss.size() == 2) p = (k == 0) ? pt[static_cast<size_t>(u)] : pt2[static_cast<size_t>(u)];
            cand.push_back({ss[k], p});
        }
        const bool irpref = layout_irpref_on();
        std::sort(cand.begin(), cand.end(), [&](const auto& a, const auto& b) {
            // IR 顺序先验：源块 u 的 IR 下一块若本身是后继，优先作为
            // fall-through（见 layout_irpref_on 注释）。
            if (irpref) {
                const bool air = a.first == u + 1;
                const bool bir = b.first == u + 1;
                if (air != bir) return air;
            }
            const int64_t fa = freq[static_cast<size_t>(a.first)];
            const int64_t fb = freq[static_cast<size_t>(b.first)];
            if (fa != fb) return fa > fb;
            if (a.second != b.second) return a.second > b.second;
            return a.first < b.first;
        });
        for (const auto& c : cand) pref[static_cast<size_t>(u)].push_back(c.first);
    }

    std::vector<int> match(static_cast<size_t>(n), -1);   // 源块 → fall-through 目标
    std::vector<int> indeg(static_cast<size_t>(n), -1);   // 目标块 ← fall-through 源
    // 隐式 fall-through（块没有显式终止指令）是硬约束：必须紧邻 b+1。
    for (int u = 0; u < n; ++u) {
        const Block& blk = f.blocks[static_cast<size_t>(u)];
        const bool implicit = blk.insts.empty() ? (u + 1 < n)
                                                : !is_terminator(blk.insts.back());
        if (!implicit) continue;
        const auto& ss = g.succ[static_cast<size_t>(u)];
        if (ss.empty()) continue;
        const int v = ss[0];
        if (v == 0 || indeg[static_cast<size_t>(v)] != -1) return plan;  // 约束冲突 → 回退
        match[static_cast<size_t>(u)] = v;
        indeg[static_cast<size_t>(v)] = u;
    }

    std::vector<int> sources;
    for (int u = 0; u < n; ++u) {
        const Block& blk = f.blocks[static_cast<size_t>(u)];
        if (blk.insts.empty()) continue;
        const IrOp op = blk.insts.back().op;
        if ((op == IrOp::Jump || op == IrOp::Branch) && match[static_cast<size_t>(u)] == -1 &&
            !g.succ[static_cast<size_t>(u)].empty())
            sources.push_back(u);
    }
    std::sort(sources.begin(), sources.end(), [&](int a, int b) {
        const int64_t fa = freq[static_cast<size_t>(a)];
        const int64_t fb = freq[static_cast<size_t>(b)];
        if (fa != fb) return fa > fb;
        return a < b;
    });

    // Kuhn 增广：按源块频率降序逐个找目标，能找到就换掉更冷的源块。
    auto try_aug = [&](auto&& self, int u, std::vector<char>& vis) -> bool {
        for (int v : pref[static_cast<size_t>(u)]) {
            if (v == 0 || v < 0 || v >= n) continue;
            if (vis[static_cast<size_t>(v)]) continue;
            vis[static_cast<size_t>(v)] = 1;
            if (indeg[static_cast<size_t>(v)] == -1) {
                match[static_cast<size_t>(u)] = v;
                indeg[static_cast<size_t>(v)] = u;
                return true;
            }
            const int p = indeg[static_cast<size_t>(v)];
            const int old = match[static_cast<size_t>(u)];
            match[static_cast<size_t>(u)] = -1;
            if (self(self, p, vis)) {
                match[static_cast<size_t>(u)] = v;
                indeg[static_cast<size_t>(v)] = u;
                return true;
            }
            match[static_cast<size_t>(u)] = old;
        }
        return false;
    };
    for (int u : sources) {
        std::vector<char> vis(static_cast<size_t>(n), 0);
        try_aug(try_aug, u, vis);
    }

    // 破环：匹配可能形成环（a→b→c→a）。优先把环上某个源块改配到另一个空闲
    // 目标（权重不丢）；实在没有替代目标时，断开环上最冷源块的边。
    for (int iter = 0; iter < 10; ++iter) {
        std::vector<int> color(static_cast<size_t>(n), 0);
        std::vector<int> idx(static_cast<size_t>(n), -1);
        std::vector<std::vector<int>> cycles;
        for (int s = 0; s < n; ++s) {
            if (color[static_cast<size_t>(s)]) continue;
            std::vector<int> path;
            int x = s;
            while (x != -1 && !color[static_cast<size_t>(x)] && idx[static_cast<size_t>(x)] == -1) {
                idx[static_cast<size_t>(x)] = static_cast<int>(path.size());
                path.push_back(x);
                x = match[static_cast<size_t>(x)];
            }
            if (x != -1 && idx[static_cast<size_t>(x)] != -1 &&
                color[static_cast<size_t>(x)] == 0)
                cycles.push_back(std::vector<int>(path.begin() + idx[static_cast<size_t>(x)], path.end()));
            for (int y : path) color[static_cast<size_t>(y)] = 1;
            for (int y : path) idx[static_cast<size_t>(y)] = -1;
        }
        if (cycles.empty()) break;
        bool changed = false;
        for (auto& cyc : cycles) {
            std::sort(cyc.begin(), cyc.end(), [&](int a, int b) {
                return freq[static_cast<size_t>(a)] < freq[static_cast<size_t>(b)];
            });
            bool done = false;
            for (int u : cyc) {
                for (int v : pref[static_cast<size_t>(u)]) {
                    if (v == match[static_cast<size_t>(u)] || v == 0 || v < 0 || v >= n) continue;
                    if (indeg[static_cast<size_t>(v)] != -1) continue;
                    // 加 u→v 后若 v 沿匹配链能回到 u 就成环。
                    bool cyc_new = false;
                    std::vector<char> hit(static_cast<size_t>(n), 0);
                    int x = v;
                    while (x != -1 && !hit[static_cast<size_t>(x)]) {
                        if (x == u) {
                            cyc_new = true;
                            break;
                        }
                        hit[static_cast<size_t>(x)] = 1;
                        x = match[static_cast<size_t>(x)];
                    }
                    if (cyc_new) continue;
                    const int old = match[static_cast<size_t>(u)];
                    match[static_cast<size_t>(u)] = v;
                    indeg[static_cast<size_t>(v)] = u;
                    if (old >= 0) indeg[static_cast<size_t>(old)] = -1;
                    done = true;
                    changed = true;
                    break;
                }
                if (done) break;
            }
            if (!done) {
                const int u = *std::min_element(cyc.begin(), cyc.end(), [&](int a, int b) {
                    return freq[static_cast<size_t>(a)] < freq[static_cast<size_t>(b)];
                });
                const int old = match[static_cast<size_t>(u)];
                match[static_cast<size_t>(u)] = -1;
                if (old >= 0) indeg[static_cast<size_t>(old)] = -1;
                changed = true;
            }
        }
        if (!changed) break;
    }

    // 匹配 = fall-through 边集合（每个块至多一进一出）→ 拼成链。
    std::vector<char> has_pred(static_cast<size_t>(n), 0);
    for (int u = 0; u < n; ++u)
        if (match[static_cast<size_t>(u)] >= 0) has_pred[static_cast<size_t>(match[static_cast<size_t>(u)])] = 1;
    std::vector<std::vector<int>> chains;
    for (int h = 0; h < n; ++h) {
        if (has_pred[static_cast<size_t>(h)]) continue;
        std::vector<int> chain;
        int x = h;
        while (x != -1) {
            chain.push_back(x);
            x = match[static_cast<size_t>(x)];
        }
        chains.push_back(std::move(chain));
    }
    size_t covered = 0;
    for (const auto& c : chains) covered += c.size();
    if (covered != static_cast<size_t>(n)) return plan;

    // 入口链最前；其余链按「链上最大频率降序、最小块号升序」。
    std::vector<int> order;
    std::vector<char> used(chains.size(), 0);
    for (size_t i = 0; i < chains.size(); ++i)
        if (!chains[i].empty() && chains[i][0] == 0) {
            order = chains[i];
            used[i] = 1;
            break;
        }
    if (order.empty()) return plan;   // 入口块必须是某条链的头
    std::vector<size_t> rest;
    for (size_t i = 0; i < chains.size(); ++i)
        if (!used[i]) rest.push_back(i);
    std::sort(rest.begin(), rest.end(), [&](size_t a, size_t b) {
        int64_t fa = 0, fb = 0;
        int ma = n, mb = n;
        for (int x : chains[a]) {
            fa = std::max(fa, freq[static_cast<size_t>(x)]);
            ma = std::min(ma, x);
        }
        for (int x : chains[b]) {
            fb = std::max(fb, freq[static_cast<size_t>(x)]);
            mb = std::min(mb, x);
        }
        if (fa != fb) return fa > fb;
        return ma < mb;
    });
    for (size_t i : rest) order.insert(order.end(), chains[i].begin(), chains[i].end());

    // 不可达块统一追加到末尾（IR 顺序）：不占热布局的 fall-through 槽位。
    {
        std::vector<int> lo;
        lo.reserve(order.size());
        for (int b : order)
            if (g.live[static_cast<size_t>(b)]) lo.push_back(b);
        for (int b = 0; b < n; ++b)
            if (!g.live[static_cast<size_t>(b)]) lo.push_back(b);
        order = std::move(lo);
    }

    // 最终自检：完整排列、入口最前、隐式 fall-through 相邻。任何不满足 → 回退。
    if (static_cast<int>(order.size()) != n) return plan;
    std::vector<int> pos(static_cast<size_t>(n), -1);
    for (int i = 0; i < n; ++i) {
        const int b = order[static_cast<size_t>(i)];
        if (b < 0 || b >= n || pos[static_cast<size_t>(b)] != -1) return plan;
        pos[static_cast<size_t>(b)] = i;
    }
    if (pos[0] != 0) return plan;
    for (int u = 0; u < n; ++u) {
        const Block& blk = f.blocks[static_cast<size_t>(u)];
        const bool implicit = blk.insts.empty() ? (u + 1 < n)
                                                : !is_terminator(blk.insts.back());
        if (!implicit || u + 1 >= n) continue;
        if (pos[static_cast<size_t>(u)] + 1 != pos[static_cast<size_t>(u + 1)]) return plan;
    }
    // order == 原序时没有收益，返回空让它走旧路径（保持逐字节兼容）。
    bool identity = true;
    for (int i = 0; i < n; ++i)
        if (order[static_cast<size_t>(i)] != i) {
            identity = false;
            break;
        }
    if (identity) return plan;
    // ── R42：depth>=2 热自然循环「死区 padding」提示（PYADAMAS_INNERLOOP_PAD）──
    // opt-in + fail-closed：δ 非法/未给 → 不标记（产物与关闭逐字节相同）；
    // 找不到「上一发射块以无条件跳转/返回结束」的死点 → 不标记（绝不把填充
    // 放进执行路径）。选点：按「深度降序、静态频率降序、块号升序」遍历深度>=2
    // 的自然回边目标（循环头），取第一个有死点锚点的循环。
    if (innerloop_pad_delta() > 0) {
        struct InnerLoop {
            int depth;
            int64_t freq;
            int header;
            int latch;
        };
        std::vector<InnerLoop> loops;
        std::vector<char> seen_il(static_cast<size_t>(n), 0);
        for (int u = 0; u < n; ++u) {
            if (!g.live[static_cast<size_t>(u)]) continue;
            const Block& blk = f.blocks[static_cast<size_t>(u)];
            if (blk.insts.empty()) continue;
            const Inst& t = blk.insts.back();
            const int nt = (t.op == IrOp::Jump) ? 1 : (t.op == IrOp::Branch ? 2 : 0);
            for (int k = 0; k < nt; ++k) {
                const int v = (k == 0) ? t.target : t.target2;
                if (v < 0 || v >= n || v == u || !g.live[static_cast<size_t>(v)]) continue;
                if (!g.dom_test(v, u)) continue;                    // 非自然回边
                if (g.depth[static_cast<size_t>(v)] < 2) continue;   // 只要 depth>=2
                if (seen_il[static_cast<size_t>(v)]) continue;
                seen_il[static_cast<size_t>(v)] = 1;
                loops.push_back({g.depth[static_cast<size_t>(v)],
                                 freq[static_cast<size_t>(v)], v, u});
            }
        }
        std::sort(loops.begin(), loops.end(), [](const InnerLoop& a, const InnerLoop& b) {
            if (a.depth != b.depth) return a.depth > b.depth;
            if (a.freq != b.freq) return a.freq > b.freq;
            return a.header < b.header;
        });
        for (const InnerLoop& lp : loops) {
            // 自然循环 = header + 「不经过 header 能到达 latch」的块。
            std::vector<char> in_loop(static_cast<size_t>(n), 0);
            in_loop[static_cast<size_t>(lp.header)] = 1;
            in_loop[static_cast<size_t>(lp.latch)] = 1;
            std::vector<int> work{lp.latch};
            while (!work.empty()) {
                const int x = work.back();
                work.pop_back();
                for (int p : g.pred[static_cast<size_t>(x)]) {
                    if (p < 0 || p >= n || p == lp.header) continue;
                    if (!g.live[static_cast<size_t>(p)] ||
                        in_loop[static_cast<size_t>(p)])
                        continue;
                    in_loop[static_cast<size_t>(p)] = 1;
                    work.push_back(p);
                }
            }
            int first = -1;
            for (int i = 0; i < n; ++i)
                if (in_loop[static_cast<size_t>(order[static_cast<size_t>(i)])]) {
                    first = i;
                    break;
                }
            if (first <= 0) continue;   // 循环从入口块开始：没有死点可插
            const int pb = order[static_cast<size_t>(first - 1)];
            const Block& pblk = f.blocks[static_cast<size_t>(pb)];
            if (pblk.insts.empty()) continue;   // 隐式 fall-through，填充会执行
            const Inst& pterm = pblk.insts.back();
            if (pterm.op == IrOp::Branch) continue;  // 条件分支可能顺序落入
            if (!is_terminator(pterm)) continue;     // 非终止指令 = 顺序落入
            plan.innerloop_pad_before.assign(static_cast<size_t>(n), 0);
            plan.innerloop_pad_before[static_cast<size_t>(order[static_cast<size_t>(first)])] = 1;
            break;
        }
    }

    plan.order = std::move(order);
    return plan;
}

// PYADAMAS_FN_ALIGN（默认开；=0 逐字节回退旧的「标签在 .p2align 之前」布局）：
// .LfN 是 entry_ref（直接调用/入口引用）的目标。标签若排在 .p2align 5 之前，
// 每次 call 都要先执行对齐填充的 nop 串才落到函数体。实测 fib(32)（约 7.05M
// 次自调用）每次调用多 1 条 nop（11 字节 data16 nop），Ir +7.05M（+6.0%）。
// 对齐后标签与函数体入口同址，填充不再被执行。
bool fn_align_on() {
    static const bool on = [] {
        const char* e = std::getenv("PYADAMAS_FN_ALIGN");
        return !(e != nullptr && std::strcmp(e, "0") == 0);
    }();
    return on;
}

// PYADAMAS_ALIGN_COND（默认开，=0 回退）：循环头对齐只给「以条件分支结尾」
// 的候选块。见 emit_function 里 loop_header 过滤处。
bool align_cond_on() {
    static const bool on = [] {
        const char* v = std::getenv("PYADAMAS_ALIGN_COND");
        return !(v && v[0] == '0' && v[1] == '\0');
    }();
    return on;
}


// PYADAMAS_ALIGN_LOOPBODY（R36，默认开，=0 回退）：每个函数**最热的那一层顶层
// 自然循环**的循环头（支配分析求出的自然回边目标）对齐到 16B。只做一个：两层
// 都对齐实测 queue_sim 墙钟 +15%（填充叠层把后续块推进坏地址）；探针（同一份
// asm 手工加/不加 .p2align 4）31 轮 pin-min 配对中位墙钟 0.950–0.955，Ir 不变。
bool align_loopbody_on() {
    static const bool on = [] {
        const char* v = std::getenv("PYADAMAS_ALIGN_LOOPBODY");
        return !(v && v[0] == '0' && v[1] == '\0');
    }();
    return on;
}

// R42：depth>=2 热自然循环「死区 padding」δ（PYADAMAS_INNERLOOP_PAD，opt-in）。
// fail-closed：未设 / 非整数 / 越界一律返回 0（不发任何填充，产物逐字节不变）。
int innerloop_pad_delta() {
    static const int d = [] {
        const char* e = std::getenv("PYADAMAS_INNERLOOP_PAD");
        if (e == nullptr || e[0] == '\0') return 0;
        char* end = nullptr;
        const long v = std::strtol(e, &end, 10);
        if (end == e || *end != '\0' || v < 1 || v > 4096) return 0;
        return static_cast<int>(v);
    }();
    return d;
}
}  // namespace pyadamas
