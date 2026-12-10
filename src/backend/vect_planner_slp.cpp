// backend/vect_planner_slp.cpp —— 组件轴 SLP（R21，PYADAMAS_VECT_SLP）
//
// 从 backend/vect_planner_loop.cpp 拆出（该文件已到 1200 行硬限制）：只放
// 「组件偏移轴 SLP」的分析/判据 slp_plan；发射在 backend/vect_planner_body.cpp
// （emit_body_slp / emit_scalar_instr）。判据与语义等价性证明见函数头注释与
// docs/arch/r21-vect-slp.md。
#include <algorithm>
#include <charconv>
#include <cstring>
#include <functional>
#include <unordered_map>
#include <unordered_set>
#include <vector>

#include "backend/vect_planner.h"
#include "backend/impl.h"   // AsmGen 完整定义（gen_ 的成员访问）
#include "backend/vect_hoist.h"   // R21：PYADAMAS_VECT_SLP 开关

namespace pyadamas {

namespace {
// double 的位模式（与 backend/vect_planner_loop.cpp 的同名 helper 同口径）。
uint64_t f64_bits_slp(double x) {
    uint64_t u;
    std::memcpy(&u, &x, 8);
    return u;
}
}  // namespace

// ── R21：组件轴 SLP（PYADAMAS_VECT_SLP，默认开）──────────────────────────
//
// 见 vect_planner.h 的字段注释。这里只做「分析与判据」：命中才把 lane1 的
// 体块位置改成 Skip、lane0 的装载/算术/写出登记进 slp_packed，并记下展开
// 起点/上界；失败时丢弃所有临时改动、返回 false（调用方继续走原 2-lane
// 路径，产物逐字节不变）。
//
// 语义等价性（构造性证明）：命中的两条语句是同一个表达式 DAG 的两次拷贝，
// 只有元素偏移整体差 1。SLP 把 lane1 的写从它自己的 IR 位置提前到 lane0 写
// 的位置（lane1 的读也随 packed 装载提前到 lane0 的读位置）。可能的可观测
// 差异只有「跨这两条语句的读写顺序」，因此判据强制：
//   * 两条语句在发射序（role != Skip 的体块位置序）里各自连续成段、lane0 段
//     紧跟 lane1 段之前 —— 两段之间只有它们自己的装载/算术（无写）；
//   * lane1 的每个装载偏移 != lane0 的唯一写偏移（否则 lane1 应该读到新值，
//     而 packed 装载在写之前）。
// 除此之外 packed 逐 lane 的 IEEE 运算与标量逐位一致（每 lane 独立舍入、
// 同一运算顺序），因此展开后的输出与标量/2-lane 路径逐字节相同。
bool VectPlanner::Loop::slp_plan() {
    if (!vect_slp_on()) return false;
    if (!reds.empty() || !acc_stores.empty() || has_stride || has_cmp ||
        has_convert || has_sqrt || has_int_mul || has_intdiv || has_j_operand)
        return false;
    if (n_op.kind != MOperandKind::Imm) return false;
    const int64_t hi = n_op.imm;
    if (accesses.empty() || BI.empty()) return false;
    // 单一仿射族：同 list 键、同 coef>1、同 inv（展开位移才能是纯编译期常量，
    // 且整个循环只有一组跨步访问，别名推理最简单）。
    const std::string fam_key = list_key(accesses[0].list);
    const int64_t fam_coef = accesses[0].coef;
    const VReg fam_inv = accesses[0].inv;
    if (fam_coef <= 1) return false;
    for (const Access& a : accesses)
        if (a.coef != fam_coef || a.inv != fam_inv || list_key(a.list) != fam_key)
            return false;
    // 体块内不允许跳转（末尾回 cond/incr 的那条除外）：展开假定线性执行。
    for (size_t i = 0; i + 1 < BI.size(); ++i)
        if (BI[i].op == IrOp::Jump || BI[i].op == IrOp::Branch) return false;
    if (BI.back().op != IrOp::Jump) return false;
    if (BI.back().target != cond_bi && BI.back().target != incr_bi) return false;
    // 角色白名单 + 类型：展开后每份都按这些角色发（Load/Bin/MapStore float）。
    int n_store = 0;
    for (size_t i = 0; i < BI.size(); ++i) {
        const Inst& in = BI[i];
        switch (role[i]) {
            case Role::Skip:
                break;
            case Role::Load: {
                if (in.op != IrOp::IndexLoad && in.op != IrOp::IndexLoadUnchecked)
                    return false;
                TypePtr t = gen_.ty_of(in.dst);
                if (!t || t->kind != TyKind::Float) return false;
                if (static_cast<size_t>(acc_at[i]) >= accesses.size()) return false;
                break;
            }
            case Role::Bin: {
                if (in.op != IrOp::Bin) return false;
                if (in.bop != BinKind::Add && in.bop != BinKind::Sub &&
                    in.bop != BinKind::Mul && in.bop != BinKind::Div)
                    return false;
                TypePtr td = gen_.ty_of(in.dst);
                TypePtr ta = gen_.ty_of(in.a);
                TypePtr tb = gen_.ty_of(in.b);
                if (!td || td->kind != TyKind::Float) return false;
                if (!ta || ta->kind != TyKind::Float) return false;
                if (!tb || tb->kind != TyKind::Float) return false;
                break;
            }
            case Role::MapStore: {
                TypePtr tc = gen_.ty_of(in.c);
                if (!tc || tc->kind != TyKind::Float) return false;
                ++n_store;
                break;
            }
            default:
                return false;
        }
    }
    if (n_store < 2) return false;
    // 起点常量：归纳槽 sJ 在循环外的每一处写入都解析到同一个 ConstInt。
    // （运行期 j != LO 时入口守卫会跳标量尾，所以这里只需「LO 是合法的循环
    // 起点值」这一条，不依赖支配关系。）
    int64_t lo = 0;
    bool have_lo = false;
    auto const_int_of = [&](VReg v, int64_t* out) {
        for (int d = 0; d < 8 && v != kNoReg; ++d) {
            const Inst* df = gen_.simd_def(v);
            if (df == nullptr) return false;
            if (df->op == IrOp::ConstInt) { *out = df->imm; return true; }
            if (df->op == IrOp::Mov) { v = df->a; continue; }
            return false;
        }
        return false;
    };
    const IRFunction* fn = gen_.cur_func();
    if (fn == nullptr) return false;
    for (const Block& blk : fn->blocks) {
        const int bi = static_cast<int>(&blk - fn->blocks.data());
        if (bi == cond_bi || bi == body_bi || bi == incr_bi) continue;
        for (const Inst& in : blk.insts) {
            if (in.op != IrOp::StoreSlot || in.idx != sJ) continue;
            int64_t v = 0;
            if (!const_int_of(in.a, &v)) return false;
            if (have_lo && v != lo) return false;
            lo = v;
            have_lo = true;
        }
    }
    if (!have_lo) return false;
    const int64_t trip = hi - lo;
    if (trip < 1 || trip > 8) return false;
    // 候选写语句：按偏移排序；同地址多写放弃（展开语义复杂）。
    struct StoreRef {
        int64_t off;
        int pos;
    };
    std::vector<StoreRef> st;
    for (size_t i = 0; i < BI.size(); ++i)
        if (role[i] == Role::MapStore)
            st.push_back({accesses[static_cast<size_t>(acc_at[i])].off,
                          static_cast<int>(i)});
    std::sort(st.begin(), st.end(),
              [](const StoreRef& a, const StoreRef& b) { return a.off < b.off; });
    for (size_t i = 1; i < st.size(); ++i)
        if (st[i].off == st[i - 1].off) return false;
    // 发射序（role != Skip 的体块位置）与位置 → 序号映射：配对的两段必须在
    // 发射序里各自连续且相邻（见文件头等价性说明）。
    std::vector<int> eseq;
    for (size_t i = 0; i < BI.size(); ++i)
        if (role[i] != Role::Skip) eseq.push_back(static_cast<int>(i));
    std::unordered_map<int, int> eidx;
    for (size_t k = 0; k < eseq.size(); ++k) eidx[eseq[k]] = static_cast<int>(k);
    // 已提交的配对状态。
    std::unordered_map<int, int> packed;       // lane0 位置 → lane1 位置
    std::unordered_set<int> used_pos;          // 已折进 packed 的体块位置
    std::vector<int> lane1_pos;                // lane1 的全部体块位置（发射时 Skip）
    std::unordered_set<VReg> lane1_vals;       // lane1 定义的值（使用点闭包检查）
    // 结构匹配：lane0 表达式树 vs lane1 表达式树。只允许不变量（值来源相同）
    // 与「偏移整体差 1」的同族下标访问；VecF 算术逐节点同 op。
    std::vector<int> cur0, cur1;
    std::unordered_map<int, int> cur_packed;
    std::vector<Access> cur_l1_loads;
    std::function<bool(VReg, VReg, int)> match = [&](VReg va, VReg vb, int depth) -> bool {
        if (depth > 24) return false;
        VReg ra = resolve_src(va), rb = resolve_src(vb);
        auto kit = cls.find(ra);
        auto kit2 = cls.find(rb);
        if (kit == cls.end() || kit2 == cls.end()) return false;
        const vect::VK ka = kit->second.kind;
        if (ka != kit2->second.kind) return false;
        if (ka == vect::VK::InvF || ka == vect::VK::InvI) {
            if (ra == rb) return true;
            const Inst* d0 = gen_.simd_def(ra);
            const Inst* d1 = gen_.simd_def(rb);
            if (d0 == nullptr || d1 == nullptr) return false;
            if (d0->op == IrOp::LoadSlot && d1->op == IrOp::LoadSlot &&
                d0->idx == d1->idx) {
                auto it = si.find(d0->idx);
                return it == si.end() || it->second.writers == 0;
            }
            if (d0->op == IrOp::ConstFloat && d1->op == IrOp::ConstFloat)
                return f64_bits_slp(d0->fimm) == f64_bits_slp(d1->fimm);
            if (d0->op == IrOp::ConstInt && d1->op == IrOp::ConstInt)
                return d0->imm == d1->imm;
            return false;
        }
        if (ka != vect::VK::VecF) return false;   // 整数/其它向量值不参与 SLP
        // VecF：两 lane 必须各自是未归并的独立定义（CSE 归并过的值结构不再
        // 逐节点对应，保守跳过）。
        if (ra != va || rb != vb) return false;
        const Inst* d0 = gen_.simd_def(ra);
        const Inst* d1 = gen_.simd_def(rb);
        if (d0 == nullptr || d1 == nullptr) return false;
        const int p0 = static_cast<int>(d0 - BI.data());
        const int p1 = static_cast<int>(d1 - BI.data());
        if (p0 < 0 || p1 < 0 || static_cast<size_t>(p0) >= BI.size() ||
            static_cast<size_t>(p1) >= BI.size() || p0 == p1)
            return false;
        if (used_pos.count(p0) || used_pos.count(p1)) return false;
        if (cur_packed.count(p0)) return false;
        const bool ld0 = d0->op == IrOp::IndexLoad || d0->op == IrOp::IndexLoadUnchecked;
        const bool ld1 = d1->op == IrOp::IndexLoad || d1->op == IrOp::IndexLoadUnchecked;
        if (ld0 != ld1) return false;
        if (ld0) {
            if (role[p0] != Role::Load || role[p1] != Role::Load) return false;
            if (static_cast<size_t>(acc_at[p0]) >= accesses.size() ||
                static_cast<size_t>(acc_at[p1]) >= accesses.size())
                return false;
            const Access& a0 = accesses[static_cast<size_t>(acc_at[p0])];
            const Access& a1 = accesses[static_cast<size_t>(acc_at[p1])];
            if (a0.write || a1.write) return false;
            if (a1.off != a0.off + 1) return false;
            if (a1.coef != a0.coef || a1.inv != a0.inv ||
                list_key(a1.list) != list_key(a0.list))
                return false;
            cur0.push_back(p0);
            cur1.push_back(p1);
            cur_packed[p0] = p1;
            cur_l1_loads.push_back(a1);
            lane1_vals.insert(rb);
            return true;
        }
        if (d0->op != IrOp::Bin || d1->op != IrOp::Bin) return false;
        if (d0->bop != d1->bop) return false;
        if (role[p0] != Role::Bin || role[p1] != Role::Bin) return false;
        if (!match(d0->a, d1->a, depth + 1)) return false;
        if (!match(d0->b, d1->b, depth + 1)) return false;
        cur0.push_back(p0);
        cur1.push_back(p1);
        cur_packed[p0] = p1;
        lane1_vals.insert(rb);
        return true;
    };
    // 逐对尝试相邻（偏移差 1）的写语句。
    for (size_t i = 0; i + 1 < st.size(); ++i) {
        if (used_pos.count(st[i].pos) || used_pos.count(st[i + 1].pos)) continue;
        if (st[i + 1].off != st[i].off + 1) continue;
        cur0.clear();
        cur1.clear();
        cur_packed.clear();
        cur_l1_loads.clear();
        const int s0 = st[i].pos;
        const int s1 = st[i + 1].pos;
        if (role[s0] != Role::MapStore || role[s1] != Role::MapStore) continue;
        // 卷起本对的 lane1_vals 增量，失败时回滚。
        std::unordered_set<VReg> vals_before = lane1_vals;
        if (!match(BI[static_cast<size_t>(s0)].c, BI[static_cast<size_t>(s1)].c, 0)) {
            lane1_vals = std::move(vals_before);
            continue;
        }
        // 发射序结构：lane0 段（含 store s0）连续且以 s0 结尾；lane1 段（含
        // store s1）连续且紧跟其后。
        bool ok = true;
        if (used_pos.count(s0) || used_pos.count(s1)) ok = false;
        std::vector<int> ep0, ep1;
        for (int p : cur0) if (eidx.count(p)) ep0.push_back(eidx[p]); else ok = false;
        for (int p : cur1) if (eidx.count(p)) ep1.push_back(eidx[p]); else ok = false;
        if (eidx.count(s0)) ep0.push_back(eidx[s0]); else ok = false;
        if (eidx.count(s1)) ep1.push_back(eidx[s1]); else ok = false;
        std::sort(ep0.begin(), ep0.end());
        std::sort(ep1.begin(), ep1.end());
        if (ok) {
            if (ep0.empty() || ep1.empty()) ok = false;
            else if (ep0.back() != eidx[s0] || ep1.back() != eidx[s1]) ok = false;
            else if (ep0.front() + static_cast<int>(ep0.size()) - 1 != ep0.back()) ok = false;
            else if (ep1.front() + static_cast<int>(ep1.size()) - 1 != ep1.back()) ok = false;
            else if (ep1.front() != ep0.back() + 1) ok = false;
        }
        // 跨 lane 依赖：lane1 的装载偏移不能等于 lane0 的唯一写偏移（否则
        // lane1 在标量语义里读的是 lane0 写入后的新值，而 packed 装载在读之前）。
        if (ok) {
            const int64_t w0 = accesses[static_cast<size_t>(acc_at[s0])].off;
            for (const Access& a1 : cur_l1_loads)
                if (a1.off == w0) { ok = false; break; }
        }
        if (!ok) {
            lane1_vals = std::move(vals_before);
            continue;
        }
        // 提交。
        for (const auto& [p0, p1] : cur_packed) {
            packed[p0] = p1;
            used_pos.insert(p0);
            used_pos.insert(p1);
        }
        used_pos.insert(s0);
        used_pos.insert(s1);
        lane1_pos.insert(lane1_pos.end(), cur1.begin(), cur1.end());
        lane1_pos.push_back(s1);
        packed[s0] = s1;
    }
    if (packed.empty()) return false;
    // lane1 定义的每个值只能被 lane1 内部使用：其它块/其它指令使用 → 放弃
    // （展开后 lane1 的值不再发射，使用方会读到错误寄存器）。
    for (const Block& blk : fn->blocks) {
        const int bi = static_cast<int>(&blk - fn->blocks.data());
        for (size_t ii = 0; ii < blk.insts.size(); ++ii) {
            const Inst& in = blk.insts[ii];
            const VReg ops[3] = {in.a, in.b, in.c};
            std::vector<VReg> allops;
            for (int k = 0; k < 3; ++k) if (ops[k] != kNoReg) allops.push_back(ops[k]);
            for (VReg op : in.args) if (op != kNoReg) allops.push_back(op);
            for (VReg op : allops) {
                if (!lane1_vals.count(resolve_src(op))) continue;
                if (bi != body_bi) return false;
                bool in_l1 = false;
                for (int p : lane1_pos) if (p == static_cast<int>(ii)) in_l1 = true;
                if (!in_l1) return false;
            }
        }
    }
    // 全部通过：lane1 的角色改 Skip（lane0 保持 Load/Bin/MapStore，发射 packed
    // 版），登记展开参数。
    for (int p : lane1_pos) role[static_cast<size_t>(p)] = Role::Skip;
    std::sort(lane1_pos.begin(), lane1_pos.end());
    lane1_pos.erase(std::unique(lane1_pos.begin(), lane1_pos.end()), lane1_pos.end());
    slp_packed = std::move(packed);
    slp_lo = lo;
    slp_hi = hi;
    slp_coef = fam_coef;
    slp_iters = static_cast<int>(trip);
    slp = true;
    return true;
}

// R21：展开入口守卫 —— 只有归纳变量恰为常量起点 LO 时展开体才成立；其它值
// 交给标量尾（每轮回到这里都安全：非 LO 一律走标量体）。LO>=0 蕴含 j>=0。
bool VectPlanner::Loop::emit_slp_entry() {
    gen_.emit_imm(MOp::kCmpq, slp_lo, JREG);
    gen_.emit_jmp(MOp::kJne, tail);
    return true;
}

// R21：展开出口 —— trip 份直线代码跑完 j 必为 HI，写回归纳变量后由公共
// jmp cond 精确退出（cond 看到 j==HI）。
bool VectPlanner::Loop::emit_slp_exit() {
    gen_.emit_imm(MOp::kMovq, slp_hi, JREG);
    if (j_stack) gen_.emit2(MOp::kMovq, JREG, gen_.slot_mop(sJ));
    return true;
}

}  // namespace pyadamas

