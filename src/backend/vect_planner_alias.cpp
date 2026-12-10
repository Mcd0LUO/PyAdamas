#include <charconv>
#include "backend/vect_planner.h"
#include "backend/impl.h"
#include <algorithm>
#include <map>
#include <string>
#include <vector>

namespace pyadamas {
bool VectPlanner::plan_aliases(Loop& L) {
    using Access = VAccess;
    // ── 别名/依赖分析 ────────────────────────────────────────────────────
    // 按逻辑数组分组。同对象读+写：只允许「同一 (coef, off)、inv 运行期
    // 相等、读在写前」的逐元素原地 map —— 此时每个 lane 读写的都是同一个
    // 元素，跨 lane / 跨迭代都不存在依赖（coef>=1，相邻 lane 组互不相交）。
    // 其余同对象读写（偏移不同、inv 证不等）→ 保守跳过。inv 不同但可能相等
    // 的（如 c[i*N+j] 的读与写由两次等价计算得到）走运行期判等守卫。
    for (size_t ai = 0; ai < L.accesses.size(); ++ai) {
        std::string k = L.list_key(L.accesses[ai].list);
        L.by_list[k].push_back(static_cast<int>(ai));
        L.list_rep[k] = L.accesses[ai].list;
    }
    for (auto& [lv, accs] : L.by_list) L.lists.push_back(lv);
    // ── 别名 / 跨 lane 依赖分析（阶段 B5 阶段 4）：实现在
    // backend/vect_planner.cpp 的 Loop::vect_alias_plan（按 (list, coef) 分组
    // 证明跨 lane 无依赖：同组偏移差判定 + 异组运行期区间不相交守卫）。
    if (!L.vect_alias_plan()) return false;

    // 基址键 = (逻辑数组, inv)：一个 GPR 存 data + inv*8；coef>1 的访问共用
    // 一个按 coef 去重的运行期跨步计数器 K。
    for (Access& a : L.accesses) {
        int bi = -1;
        std::string k = L.list_key(a.list);
        for (size_t j = 0; j < L.bases.size(); ++j)
            if (L.bases[j].inv == a.inv && L.bases[j].key == k) { bi = static_cast<int>(j); break; }
        if (bi < 0) {
            AffBase nb;
            nb.key = k; nb.inv = a.inv;
            if (a.inv != kNoReg) nb.inv_src = L.list_base_mop(a.inv);
            nb.coef = a.coef;
            // coef==0 的 off 单独记：上界守卫对它不乘 coef（见 AffBase::off_max_c0）。
            nb.off_max = a.coef == 0 ? 0 : a.off;
            nb.off_min = a.off;
            nb.off_max_c0 = a.coef == 0 ? a.off : -1;
            L.bases.push_back(nb);
            bi = static_cast<int>(L.bases.size()) - 1;
        } else {
            AffBase& bb = L.bases[static_cast<size_t>(bi)];
            bb.coef = std::max(bb.coef, a.coef);
            if (a.coef == 0) bb.off_max_c0 = std::max(bb.off_max_c0, a.off);
            else bb.off_max = std::max(bb.off_max, a.off);
            bb.off_min = std::min(bb.off_min, a.off);
        }
        a.bidx = bi;
    }
    // 只有 coef==0 访问的基址：上界就是那些 off 的最大值（coef==0 守卫路径用它）。
    for (AffBase& b : L.bases)
        if (b.coef == 0 && b.off_max_c0 >= 0) b.off_max = b.off_max_c0;
    for (const Access& a : L.accesses)
        // coef==0 是循环内不变下标（广播装载），没有跨步，不占 K 计数器。
        if (a.coef != 1 && a.coef != 0 &&
            std::find(L.kcoefs.begin(), L.kcoefs.end(), a.coef) == L.kcoefs.end())
            L.kcoefs.push_back(a.coef);
    std::sort(L.kcoefs.begin(), L.kcoefs.end());
    if (!vect_affine_plan_ok(L.bases)) return false;

    return true;
}

// R7（PYADAMAS_VECT_PRO_CLEAN，默认开）：跨组「地址区间不相交」守卫证明后的
// 重复装载合并。
//
// R6 的重复装载合并（vect_planner_loop.cpp）只认两种结构事实：写不同 list 键
// （入口别名守卫已证两对象不等），或写同 list 且 (coef,inv) 相同而 off 不同。
// 同 list、不同 (coef,inv) 组之间的写一律保守拒绝，于是 nbody 内层 j 体里
// b[j*7+6] 的三次装载（被 b[i*7+*] 的写隔开）与 b[i*7+6] 的三次广播
// （被 b[j*7+*] 的写隔开）都没能合并。
//
// 但入口的跨组「地址区间不相交」守卫（vect_alias_plan 产出的 dj_guards）在
// 运行期已经证明：写组 W 的整段地址区间与读组 R 的整段地址区间不相交。因此
// 落在 W 区间内的任何一次写都不可能命中落在 R 区间内的装载的任何 lane 元素。
// 这条结论对「同一 list、不同组」的重复装载同样够用，判据只有「装载/写是否
// 落在某个已发射 dj 守卫的 (r/w) 组区间内」这一结构事实，没有基准名/循环形状
// 特判。守卫失败（区间有交集）时控制流在入口就跳到标量尾，根本进不了向量体，
// 所以向量体内可以无条件使用这条证明。
void VectPlanner::Loop::load_cse_disjoint() {
    auto key_of = [&](const Access& a) {
        std::string k = list_key(a.list);
        k += '\x1f'; k += std::to_string(a.coef);
        k += '\x1f'; k += std::to_string(static_cast<long long>(a.inv));
        k += '\x1f'; k += std::to_string(static_cast<long long>(a.off));
        return k;
    };
    // 写 w 与装载 a 是否被某条入口「区间不相交」守卫证明不同址。
    auto write_disjoint = [&](const Access& w, const Access& a) {
        const std::string wk = list_key(w.list);
        if (wk != list_key(a.list)) return false;
        for (const VDisjointGuard& dg : dj_guards) {
            if (dg.w.key != wk || dg.r.key != wk) continue;
            if (dg.w.coef != w.coef || dg.w.inv != w.inv) continue;
            if (dg.r.coef != a.coef || dg.r.inv != a.inv) continue;
            if (w.off < dg.wmin || w.off > dg.wmax) continue;
            if (a.off < dg.rmin || a.off > dg.rmax) continue;
            return true;
        }
        return false;
    };
    std::map<std::string, int> first;      // 键 → 首个装载的体块位置
    for (size_t i = 0; i < BI.size(); ++i) {
        if (role[i] != Role::Load) continue;
        const Inst& in = BI[i];
        if (in.op != IrOp::IndexLoad && in.op != IrOp::IndexLoadUnchecked) continue;
        const int pos = static_cast<int>(i);
        const Access& a = accesses[static_cast<size_t>(acc_at[i])];
        const std::string k = key_of(a);
        auto it = first.find(k);
        if (it == first.end()) { first.emplace(k, pos); continue; }
        const int p1 = it->second;
        // 两次装载之间的每一次写都必须被守卫证明不可能命中该元素。
        bool ok = true;
        for (int p = p1 + 1; p < pos && ok; ++p) {
            if (role[static_cast<size_t>(p)] != Role::MapStore &&
                role[static_cast<size_t>(p)] != Role::AccStore) continue;
            const Access& w = accesses[static_cast<size_t>(acc_at[static_cast<size_t>(p)])];
            if (!write_disjoint(w, a)) ok = false;
        }
        if (!ok) continue;
        auto ci = cls.find(in.dst);
        if (ci == cls.end() || ci->second.kind == vect::VK::Fail) continue;
        role[i] = Role::Skip;
        cls[in.dst].mov_src = resolve_src(BI[static_cast<size_t>(p1)].dst);
    }
}
}  // namespace pyadamas
