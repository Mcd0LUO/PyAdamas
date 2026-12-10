// opt/unroll.cpp —— 常量 trip count 循环全展开（R18，PYADAMAS_UNROLL_CONST）
//
// 动机（R17 §3）：nbody 的 `for i in range(5)` 上界与步长都是编译期常量，
// gcc 把它完全展开成直线代码；pa 每轮仍付「循环守卫 + 归纳变量重算 + 下标
// 重算」。展开后 i 变成常量，循环体里由 i 派生的一切下标/边界运算都能折掉，
// 内层 j 循环各自变成独立循环（后续仍可向量化/BCE）。
//
// 判据（全结构性，不认识任何基准名/形状）：
//  * 头块 H 以 branch 结尾，前一条是 cmp，一侧是本块内 load.slot(IV)，另一侧
//    是函数内可静态求值的 int 常量 HI；
//  * 唯一前驱 P（循环外）在跳 H 前把 IV 写成常量 LO——即 IV 从 LO 起算；
//  * 回边恰好一条 B(以 jump H 结尾)，且全循环体里对 IV 的唯一写就是 B 里的
//    `IV = load IV ± STEP`（STEP 为可折叠常量、非 0）；
//  * 头块 true 后继 = 循环体唯一入口，false 后继 = 唯一出口 E，且 E 只有 H
//    一个前驱（有 break/多出口的循环一律不动，保守）；
//  * 循环体内部边只能落在循环体内；回到 H 的边只能来自回边块（continue 到
//    头块、跳出口等复杂流一律不动）；
//  * 循环体内定义的 vreg 不能在循环外使用；头块内非 cmp/branch 的指令必须纯
//    且结果只用于头块（头块会被删除）；
//  * IV 槽必须是整型、非拥有、非 unknown，全函数无 SlotAddr；函数无 handler、
//    非生成器；
//  * 用 i64 精确模拟条件，得到 trip 次数 n 与每轮 IV 值；要求 1<=n<=8（代码
//    体积上限）、循环体 <=260 条、一次展开新增 <=1100 条、函数总量 <=9000 条；
//  * **只展开体里还套着循环的外层循环**（循环体内部子图有环）。最内层循环
//    通常正是后端 2-lane 向量化的对象，在 IR 层拆成直线代码会把它变成逐元素
//    全检查的标量体（nbody j 循环实测 Ir +190%）；外层展开则把内层的边界/起始
//    值/不变量下标变成常量，内层循环本身仍交给向量化/BCE。
//  * LICM 会在头块前插只搬不变量的 preheader（它不写 IV）：起始常量沿「每级
//    唯一前驱」的链上溯找，链上有分叉就不展开。
//
// 变换：循环体（含回边块，去掉对 IV 的那条写）复制 n 份；每份里 load.slot(IV)
// 直接改成对应常量（同 vreg 同类型），因此后续 fold 能把所有 i 派生下标折成
// 常量；回边/迭代末尾的边指向下一份（最后一份指向 E）；P 的边指向第一份。
// 若循环外仍有 IV 的 load，在 E 开头补一次 `IV = LO + n*STEP` 保留出口值。
// 展开后原 H 不可达，由后续 forward_slot_loads#2 的 prune_unreachable 清掉。
// 第一份就地改写（不新增块），第 2..n 份追加在块表末尾。
//
// 配套（后端）：展开后 i 派生的下标变成 **ConstInt**（coef==0），会与内层 j
// 循环的 coef>0 访问落进同一个仿射基址键。v e c t 的基址上界守卫原来把两者
// 合并成 coef*(n-1)+off_max，等于把常量下标的 off 也乘上 coef —— nbody 副本
// i=1 变成恒失败的 len>41（实际只需 >34），内层循环整段退标量。修复见
// backend/vect_planner{,_alias}.cpp 的 AffBase::off_max_c0：coef==0 部分单独
// 做一次 0<=inv+off<len 的区间守卫（与 n 无关）。
//
// PYADAMAS_UNROLL_CONST（默认开；=0 时不进入、产物逐字节回退）。
#include "opt/detail.h"

#include <algorithm>
#include <functional>
#include <cstdlib>
#include <string>
#include <unordered_map>
#include <unordered_set>
#include <utility>
#include <vector>

namespace pyadamas {
namespace optdetail {
namespace {

bool unroll_const_on() {
    static const bool on = [] {
        const char* v = std::getenv("PYADAMAS_UNROLL_CONST");
        return !(v != nullptr && v[0] == '0' && v[1] == '\0');
    }();
    return on;
}

// 展开预算。取「小 trip + 小体」：nbody 的 i 循环体（含内层 j 循环）约 90 条，
// trip 5；更大的循环展开只会撑爆 I-cache，交给内层优化/向量化。
constexpr int kMaxTrip = 8;         // trip 上限
constexpr int kMaxBodyInsts = 260;  // 循环体指令数上限
constexpr int kMaxExpansion = 1100;  // 一次展开新增指令上限（n*体）
constexpr int kMaxFuncInsts = 9000; // 展开后函数指令数上限
constexpr int64_t kMaxAbsVal = int64_t(1) << 40;  // 常量绝对值上限（防 i64 溢出）
constexpr int kMaxRounds = 24;      // 每函数最多展开的循环个数

// 函数内 vreg → 唯一定义点。多定义的 vreg 标记为不可信（不参与常量求值）。
// 用稠密 vector（vreg 号就是下标）而不是 unordered_map：大函数上每轮一次全量哈希
// 插入是纯编译期开销，实测让无循环可展开的模块（nqueens）编译 +5%。
struct Defs {
    static constexpr int64_t kAmbiguous = -2;
    // 编码：block<<32 | inst；-1 = 无定义，kAmbiguous = 多定义。
    std::vector<int64_t> pos;

    void build(const IRFunction& fn) {
        pos.assign(fn.vreg_ty.size(), -1);
        const int nb = static_cast<int>(fn.blocks.size());
        for (int b = 0; b < nb; ++b) {
            const auto& insts = fn.blocks[static_cast<size_t>(b)].insts;
            for (int i = 0; i < static_cast<int>(insts.size()); ++i) {
                const VReg d = insts[static_cast<size_t>(i)].dst;
                if (d == kNoReg || d >= pos.size()) continue;
                pos[d] = pos[d] == -1 ? ((static_cast<int64_t>(b) << 32) | i) : kAmbiguous;
            }
        }
    }
    int block_of(VReg v) const {
        if (v == kNoReg || v >= pos.size() || pos[v] < 0) return -1;
        return static_cast<int>(pos[v] >> 32);
    }
    const Inst* inst(const IRFunction& fn, VReg v) const {
        if (v == kNoReg || v >= pos.size() || pos[v] < 0) return nullptr;
        const int64_t p = pos[v];
        return &fn.blocks[static_cast<size_t>(p >> 32)]
                    .insts[static_cast<size_t>(p & 0xffffffff)];
    }
};

// 函数内 int 常量的递归求值（只认无副作用的算术）。与 fold 同口径：
// 整数运算按 u64 回绕，float 结果不参与。
bool eval_const(const IRFunction& fn, const Defs& defs, VReg r, int64_t& out, int depth) {
    if (r == kNoReg || depth > 8) return false;
    const Inst* in = defs.inst(fn, r);
    if (in == nullptr) return false;
    switch (in->op) {
        case IrOp::ConstInt:
            out = in->imm;
            return true;
        case IrOp::Mov:
            return eval_const(fn, defs, in->a, out, depth + 1);
        case IrOp::Bin: {
            if (ir_is_float(in->ty)) return false;
            int64_t x = 0, y = 0;
            if (!eval_const(fn, defs, in->a, x, depth + 1)) return false;
            if (!eval_const(fn, defs, in->b, y, depth + 1)) return false;
            const uint64_t ux = static_cast<uint64_t>(x), uy = static_cast<uint64_t>(y);
            uint64_t uv = 0;
            switch (in->bop) {
                case BinKind::Add: uv = ux + uy; break;
                case BinKind::Sub: uv = ux - uy; break;
                case BinKind::Mul: uv = ux * uy; break;
                case BinKind::BitAnd: uv = ux & uy; break;
                case BinKind::BitOr: uv = ux | uy; break;
                case BinKind::BitXor: uv = ux ^ uy; break;
                default: return false;
            }
            out = static_cast<int64_t>(uv);
            return true;
        }
        case IrOp::Un: {
            int64_t x = 0;
            if (!eval_const(fn, defs, in->a, x, depth + 1)) return false;
            switch (in->uop) {
                case UnKind::Neg: out = static_cast<int64_t>(uint64_t(0) - static_cast<uint64_t>(x)); return true;
                case UnKind::Pos: out = x; return true;
                case UnKind::BitNot: out = static_cast<int64_t>(~static_cast<uint64_t>(x)); return true;
                case UnKind::Not: out = x == 0 ? 1 : 0; return true;
            }
            return false;
        }
        case IrOp::Convert: {
            int64_t x = 0;
            if (!eval_const(fn, defs, in->a, x, depth + 1)) return false;
            if (!in->ty) return false;
            const TyKind k = in->ty->kind;
            if (k == TyKind::Int || k == TyKind::Bool || is_fixed_int(in->ty)) {
                out = x;
                return true;
            }
            return false;
        }
        case IrOp::Cmp: {
            int64_t x = 0, y = 0;
            if (!eval_const(fn, defs, in->a, x, depth + 1)) return false;
            if (!eval_const(fn, defs, in->b, y, depth + 1)) return false;
            bool res = false;
            switch (in->cop) {
                case CmpKind::Lt: res = x < y; break;
                case CmpKind::Le: res = x <= y; break;
                case CmpKind::Gt: res = x > y; break;
                case CmpKind::Ge: res = x >= y; break;
                case CmpKind::Eq: res = x == y; break;
                case CmpKind::Ne: res = x != y; break;
            }
            out = res ? 1 : 0;
            return true;
        }
        default:
            return false;
    }
}

struct UnrollPlan {
    int h = -1;            // 头块
    int iv = -1;           // 归纳变量槽
    int body_entry = -1;   // 头块 true 后继（循环体入口）
    int exit_block = -1;   // 头块 false 后继（正常出口）
    int latch = -1;        // 唯一回边块（以 jump H 结尾）
    CmpKind kind = CmpKind::Lt;
    int64_t bound = 0;     // 条件里的编译期上界
    int64_t final_val = 0; // 循环正常结束后 IV 的值（LO + n*STEP）
    int trip = 0;
    std::vector<int64_t> vals;  // 每轮 IV 值
    std::vector<int> body;      // 循环体块下标（升序）
};

CmpKind flip_cmp(CmpKind k) {
    switch (k) {
        case CmpKind::Lt: return CmpKind::Gt;
        case CmpKind::Gt: return CmpKind::Lt;
        case CmpKind::Le: return CmpKind::Ge;
        case CmpKind::Ge: return CmpKind::Le;
        default: return k;
    }
}

void build_preds(const IRFunction& fn, std::vector<std::vector<int>>& preds) {
    const int nb = static_cast<int>(fn.blocks.size());
    preds.assign(static_cast<size_t>(nb), {});
    for (int b = 0; b < nb; ++b) {
        const auto& insts = fn.blocks[static_cast<size_t>(b)].insts;
        auto link = [&](int t) {
            if (t >= 0 && t < nb) preds[static_cast<size_t>(t)].push_back(b);
        };
        if (insts.empty()) {
            if (b + 1 < nb) link(b + 1);
            continue;
        }
        const Inst& last = insts.back();
        if (last.op == IrOp::Jump) link(last.target);
        else if (last.op == IrOp::Branch) {
            link(last.target);
            link(last.target2);
        } else if (!is_terminator(last)) {
            if (b + 1 < nb) link(b + 1);
        }
    }
}

// dst 集合是否只在 allowed[块]=1 的块里被读到。用来保证「要复制/删除的块里定义
// 的 vreg 不会在别处被使用」。按候选做一次函数扫描（候选数=循环数，很小），
// 不建全局 uses 表 —— 大函数上按 vreg 分配 vector 是主要编译期开销之一。
bool dsts_only_used_in(const IRFunction& fn, const std::vector<VReg>& dsts,
                       const std::vector<uint8_t>& allowed) {
    if (dsts.empty()) return true;
    std::unordered_set<VReg> want;
    want.reserve(dsts.size() * 2);
    for (VReg d : dsts) want.insert(d);
    const int nb = static_cast<int>(fn.blocks.size());
    auto used = [&](VReg r) { return r != kNoReg && want.count(r) != 0; };
    for (int b = 0; b < nb; ++b) {
        if (allowed[static_cast<size_t>(b)]) continue;
        for (const Inst& in : fn.blocks[static_cast<size_t>(b)].insts) {
            if (used(in.a) || used(in.b) || used(in.c)) return false;
            for (VReg r : in.args)
                if (used(r)) return false;
        }
    }
    return true;
}

// 头块里「cmp 的一侧 = 本块 load.slot」的形态识别与 trip 计数。成功时填好
// plan（不含 body 集合）并输出 preheader 下标 p。
bool analyze_loop(const IRFunction& fn, int h, const Defs& defs,
                  const std::vector<std::vector<int>>& preds,
                  UnrollPlan& pl, int& preheader, std::vector<uint8_t>& inbody) {
    const int nb = static_cast<int>(fn.blocks.size());
    const auto& hinsts = fn.blocks[static_cast<size_t>(h)].insts;
    if (h < 1 || hinsts.size() < 3) return false;
    const Inst& br = hinsts.back();
    if (br.op != IrOp::Branch || br.a == kNoReg) return false;
    if (br.target < 0 || br.target2 < 0 || br.target == br.target2) return false;
    const Inst& cmp = hinsts[hinsts.size() - 2];
    if (cmp.op != IrOp::Cmp || cmp.dst != br.a) return false;

    // cmp 的一侧必须是头块内定义的 load.slot。
    auto find_iv_load = [&](VReg r, int& pos, int& slot) -> bool {
        if (r == kNoReg) return false;
        for (int i = 0; i + 2 < static_cast<int>(hinsts.size()); ++i) {
            const Inst& in = hinsts[static_cast<size_t>(i)];
            if (in.op == IrOp::LoadSlot && in.dst == r) {
                pos = i;
                slot = in.idx.value;
                return true;
            }
        }
        return false;
    };
    int iv = -1, load_pos = -1;
    VReg bound_reg = kNoReg;
    CmpKind kind = cmp.cop;
    if (find_iv_load(cmp.a, load_pos, iv)) {
        bound_reg = cmp.b;
    } else if (find_iv_load(cmp.b, load_pos, iv)) {
        bound_reg = cmp.a;
        kind = flip_cmp(cmp.cop);
    } else {
        return false;
    }
    if (iv < 0 || static_cast<size_t>(iv) >= fn.slot_ty.size()) return false;
    TypePtr iv_ty = fn.slot_ty[static_cast<size_t>(iv)];
    if (!iv_ty || iv_ty->kind != TyKind::Int) return false;
    if (static_cast<size_t>(iv) < fn.slot_owned.size() && fn.slot_owned[static_cast<size_t>(iv)])
        return false;
    if (static_cast<size_t>(iv) < fn.slot_unknown.size() &&
        fn.slot_unknown[static_cast<size_t>(iv)])
        return false;

    int64_t bound = 0;
    if (!eval_const(fn, defs, bound_reg, bound, 0)) return false;
    if (bound > kMaxAbsVal || bound < -kMaxAbsVal) return false;


    // 回边候选：所有以 jump H 结尾的块。LICM 会在头块前插一个只搬不变量的
    // preheader，它也 jump H —— 真回边的判据是「它的自然循环包含体入口、不含
    // 出口」（自然循环 = 从回边反向可达且不穿过 H）。
    std::vector<int> latch_cands;
    for (int b = 0; b < nb; ++b) {
        if (b == h) continue;
        const auto& bi = fn.blocks[static_cast<size_t>(b)].insts;
        if (bi.empty()) continue;
        const Inst& last = bi.back();
        if (last.op == IrOp::Jump && last.target == h) latch_cands.push_back(b);
    }
    if (latch_cands.empty()) return false;
    const int body_entry = br.target;  // true 后继
    const int exit_block = br.target2; // false 后继
    if (body_entry >= nb || exit_block >= nb) return false;
    int latch = -1;
    for (int cand : latch_cands) {
        inbody.assign(static_cast<size_t>(nb), 0);
        std::vector<int> stack{cand};
        inbody[static_cast<size_t>(cand)] = 1;
        while (!stack.empty()) {
            const int b = stack.back();
            stack.pop_back();
            for (int q : preds[static_cast<size_t>(b)]) {
                if (q == h) continue;
                if (!inbody[static_cast<size_t>(q)]) {
                    inbody[static_cast<size_t>(q)] = 1;
                    stack.push_back(q);
                }
            }
        }
        if (!inbody[static_cast<size_t>(body_entry)]) continue;
        if (inbody[static_cast<size_t>(exit_block)]) continue;
        latch = cand;
        break;
    }
    if (latch < 0) return false;

    // 循环体单入口：每个体块的前驱只能在循环体内或头块；H 的循环外前驱唯一。
    for (int b = 0; b < nb; ++b) {
        if (!inbody[static_cast<size_t>(b)]) continue;
        for (int q : preds[static_cast<size_t>(b)])
            if (q != h && !inbody[static_cast<size_t>(q)]) return false;
    }
    int pre = -1;
    for (int q : preds[static_cast<size_t>(h)]) {
        if (inbody[static_cast<size_t>(q)]) continue;
        if (q == h) return false;
        if (pre >= 0) return false;
        pre = q;
    }
    if (pre < 0) return false;

    // 出口块只有头块一个前驱（含 break/else 的循环一律不动）。
    if (preds[static_cast<size_t>(exit_block)].size() != 1 ||
        preds[static_cast<size_t>(exit_block)][0] != h)
        return false;

    // 体块都必须显式终止；出边只能落在循环体内（回到 H 的边只能来自回边块，
    // 跳出口 = break 一律拒绝）。
    int iv_store_count = 0;
    int iv_store_block = -1;
    for (int b = 0; b < nb; ++b) {
        if (!inbody[static_cast<size_t>(b)]) continue;
        const auto& bi = fn.blocks[static_cast<size_t>(b)].insts;
        if (bi.empty() || !is_terminator(bi.back())) return false;
        const Inst& last = bi.back();
        if (last.op == IrOp::Jump) {
            if (last.target == h) {
                if (b != latch) return false;
            } else if (!inbody[static_cast<size_t>(last.target)]) {
                return false;
            }
        } else if (last.op == IrOp::Branch) {
            for (int t : {last.target, last.target2}) {
                if (t < 0 || t >= nb) return false;
                if (!inbody[static_cast<size_t>(t)]) return false;
            }
        }
        for (const Inst& in : bi) {
            if (in.op == IrOp::StoreSlot && in.idx.value == iv) {
                ++iv_store_count;
                iv_store_block = b;
            }
        }
    }
    if (iv_store_count != 1 || iv_store_block != latch) return false;

    // 头块里除「IV load / cmp / branch」外的指令：必须纯、结果只在头块用（头
    // 块整体会被删除）。cmp 结果与 IV load 结果同样只能在头块用。
    {
        std::vector<VReg> h_dsts;
        for (int i = 0; i + 2 < static_cast<int>(hinsts.size()); ++i) {
            const Inst& in = hinsts[static_cast<size_t>(i)];
            if (!inst_is_pure(in)) return false;
            if (in.dst != kNoReg) h_dsts.push_back(in.dst);
        }
        if (cmp.dst != kNoReg) h_dsts.push_back(cmp.dst);
        std::vector<uint8_t> only_h(static_cast<size_t>(nb), 0);
        only_h[static_cast<size_t>(h)] = 1;
        if (!dsts_only_used_in(fn, h_dsts, only_h)) return false;
    }
    // IV 的递推：回边块里 `IV = load IV ± STEP`（STEP 可折叠常量、非 0）。
    const Inst* iv_store = nullptr;
    for (const Inst& in : fn.blocks[static_cast<size_t>(latch)].insts) {
        if (in.op == IrOp::StoreSlot && in.idx.value == iv) iv_store = &in;
    }
    if (iv_store == nullptr || iv_store->a == kNoReg) return false;
    const int inc_block = defs.block_of(iv_store->a);
    if (inc_block < 0 || !inbody[static_cast<size_t>(inc_block)]) return false;
    const Inst* inc = defs.inst(fn, iv_store->a);
    if (inc == nullptr || inc->op != IrOp::Bin) return false;
    if (inc->bop != BinKind::Add && inc->bop != BinKind::Sub) return false;
    int load_operand = -1;  // 0=a, 1=b
    int64_t step_const = 0;
    {
        const Inst* la = defs.inst(fn, inc->a);
        const Inst* lb = defs.inst(fn, inc->b);
        int64_t cval = 0;
        auto load_ok = [&](const Inst* ld, VReg const_reg) -> bool {
            if (ld == nullptr || ld->op != IrOp::LoadSlot || ld->idx.value != iv) return false;
            const int ld_block = defs.block_of(ld->dst);
            if (ld_block < 0 || !inbody[static_cast<size_t>(ld_block)]) return false;
            return eval_const(fn, defs, const_reg, cval, 0);
        };
        if (load_ok(la, inc->b)) {
            load_operand = 0;
            step_const = cval;
        } else if (inc->bop == BinKind::Add && load_ok(lb, inc->a)) {
            load_operand = 1;
            step_const = cval;
        } else {
            return false;
        }
    }
    (void)load_operand;
    int64_t step = inc->bop == BinKind::Add ? step_const : -step_const;
    if (inc->bop == BinKind::Sub && step_const == INT64_MIN) return false;
    if (step == 0) return false;
    if (step > kMaxAbsVal || step < -kMaxAbsVal) return false;

    // 只展开「体里还套着循环」的外层循环：展开外层能把内层循环的边界/起始值
    // 变成常量（内层循环本身仍交给后端向量化/BCE）；直接展开最内层循环会把
    // 向量化的循环体拆成标量直线代码（nbody 的 j 循环实测 Ir +190%）。
    // 判据：循环体内部子图是否有环（环 = 体内还有循环）。
    bool has_inner = false;
    {
        std::vector<uint8_t> color(static_cast<size_t>(nb), 0);  // 0 白 1 灰 2 黑
        std::function<bool(int)> dfs = [&](int b) -> bool {
            color[static_cast<size_t>(b)] = 1;
            const auto& bi = fn.blocks[static_cast<size_t>(b)].insts;
            int ts[2] = {-1, -1};
            int nt = 0;
            if (!bi.empty()) {
                const Inst& last = bi.back();
                if (last.op == IrOp::Jump) {
                    ts[nt++] = last.target;
                } else if (last.op == IrOp::Branch) {
                    ts[nt++] = last.target;
                    ts[nt++] = last.target2;
                }
            }
            for (int i = 0; i < nt; ++i) {
                const int t = ts[i];
                if (t < 0 || t >= nb || !inbody[static_cast<size_t>(t)]) continue;
                if (color[static_cast<size_t>(t)] == 1) return true;
                if (color[static_cast<size_t>(t)] == 0 && dfs(t)) return true;
            }
            color[static_cast<size_t>(b)] = 2;
            return false;
        };
        for (int b = 0; b < nb && !has_inner; ++b)
            if (inbody[static_cast<size_t>(b)] && color[static_cast<size_t>(b)] == 0)
                has_inner = dfs(b);
    }
    if (!has_inner) return false;

    // IV 的起始常量 LO：从 H 的唯一外部前驱往上找「最后一次写 IV」的块。
    // LICM 会在头块前插只搬不变量的 preheader（它不写 IV），所以不能只看
    // 直接前驱：沿「每级唯一前驱」的链上溯到写 IV 的块；链上任何一级有分叉
    // （多条路径到达，IV 值可能不同）就不展开。
    int64_t lo = 0;
    bool have_lo = false;
    {
        // 直接前驱必须真的跳到 H。
        bool edge = false;
        const auto& pinsts0 = fn.blocks[static_cast<size_t>(pre)].insts;
        if (!pinsts0.empty()) {
            const Inst& last = pinsts0.back();
            if (last.op == IrOp::Jump) edge = (last.target == h);
            else if (last.op == IrOp::Branch)
                edge = (last.target == h || last.target2 == h);
        }
        if (!edge) return false;
        int cur = pre;
        for (int guard = 0; guard < nb && !have_lo; ++guard) {
            const auto& pinsts = fn.blocks[static_cast<size_t>(cur)].insts;
            for (auto it = pinsts.rbegin(); it != pinsts.rend(); ++it) {
                if (it->op == IrOp::StoreSlot && it->idx.value == iv) {
                    if (!eval_const(fn, defs, it->a, lo, 0)) return false;
                    have_lo = true;
                    break;
                }
            }
            if (have_lo) break;
            // 本块没有写 IV：只允许沿唯一前驱继续（且前驱不能是头块/循环体）。
            if (preds[static_cast<size_t>(cur)].size() != 1) break;
            const int q = preds[static_cast<size_t>(cur)][0];
            if (q == h || q == cur) break;
            if (inbody[static_cast<size_t>(q)]) break;
            cur = q;
        }
    }
    if (!have_lo) return false;
    if (lo > kMaxAbsVal || lo < -kMaxAbsVal) return false;

    // 循环体内定义的 vreg 不能在循环外使用；全函数不得对 IV 取地址。
    {
        std::vector<VReg> body_dsts;
        for (int b = 0; b < nb; ++b) {
            const auto& bi = fn.blocks[static_cast<size_t>(b)].insts;
            for (const Inst& in : bi) {
                if (in.op == IrOp::SlotAddr && in.idx.value == iv) return false;
                if (inbody[static_cast<size_t>(b)] && in.dst != kNoReg)
                    body_dsts.push_back(in.dst);
            }
        }
        if (!dsts_only_used_in(fn, body_dsts, inbody)) return false;
    }

    // 用 i64 精确模拟条件：得到每轮 IV 值与 trip 次数。
    auto cond = [&](int64_t cur) -> bool {
        switch (kind) {
            case CmpKind::Lt: return cur < bound;
            case CmpKind::Le: return cur <= bound;
            case CmpKind::Gt: return cur > bound;
            case CmpKind::Ge: return cur >= bound;
            case CmpKind::Eq: return cur == bound;
            case CmpKind::Ne: return cur != bound;
        }
        return false;
    };
    std::vector<int64_t> vals;
    int64_t cur = lo;
    while (cond(cur)) {
        if (static_cast<int>(vals.size()) >= kMaxTrip) return false;
        vals.push_back(cur);
        const __int128 next = static_cast<__int128>(cur) + step;
        if (next > (static_cast<__int128>(1) << 46) || next < -(static_cast<__int128>(1) << 46))
            return false;
        cur = static_cast<int64_t>(next);
    }
    if (vals.empty()) return false;  // 零次循环：展开无收益，留给下游

    // 体积预算。
    long long body_insts = 0;
    for (int b = 0; b < nb; ++b)
        if (inbody[static_cast<size_t>(b)])
            body_insts += static_cast<long long>(fn.blocks[static_cast<size_t>(b)].insts.size());
    const long long n = static_cast<long long>(vals.size());
    if (body_insts > kMaxBodyInsts) return false;
    if (n * body_insts > kMaxExpansion) return false;
    long long fn_insts = 0;
    for (const auto& blk : fn.blocks) fn_insts += static_cast<long long>(blk.insts.size());
    if (fn_insts + n * body_insts > kMaxFuncInsts) return false;

    pl.h = h;
    pl.iv = iv;
    pl.body_entry = body_entry;
    pl.exit_block = exit_block;
    pl.latch = latch;
    pl.kind = kind;
    pl.bound = bound;
    pl.final_val = cur;
    pl.trip = static_cast<int>(vals.size());
    pl.vals = std::move(vals);
    for (int b = 0; b < nb; ++b)
        if (inbody[static_cast<size_t>(b)]) pl.body.push_back(b);
    preheader = pre;
    return true;
}

// 就地改写第 1 份 + 追加第 2..n 份。失败（不应发生）返回 false 且不改 IR。
bool apply_unroll(IRFunction& fn, const UnrollPlan& pl, int pre) {
    const int n = pl.trip;
    const int nb = static_cast<int>(fn.blocks.size());
    const int B0 = pl.body_entry;
    std::vector<int> pos(static_cast<size_t>(nb), -1);
    for (int i = 0; i < static_cast<int>(pl.body.size()); ++i)
        pos[static_cast<size_t>(pl.body[static_cast<size_t>(i)])] = i;
    // 第 1 份就地改写，第 2..n 份追加到块表末尾；start[k]（k>=1）是第 k 份的
    // 首块下标 = nb + (k-1)*|body|。
    std::vector<int> start(static_cast<size_t>(n), 0);
    {
        int base = nb;
        for (int k = 1; k < n; ++k) {
            start[static_cast<size_t>(k)] = base;
            base += static_cast<int>(pl.body.size());
        }
    }
    auto new_index = [&](int k, int b) {
        return start[static_cast<size_t>(k)] + pos[static_cast<size_t>(b)];
    };
    // 迭代末尾：回边块（以及任何 jump H 的块）→ 下一份入口；最后一份 → 出口。
    auto next_iter = [&](int k) { return (k + 1 < n) ? new_index(k + 1, B0) : pl.exit_block; };
    auto remap_t = [&](int k, int t) -> int {
        if (t < 0) return t;
        if (t == pl.h) return next_iter(k);
        if (pos[static_cast<size_t>(t)] >= 0) return new_index(k, t);
        return t;  // 分析阶段已拒绝其它出口；保留以保守回退
    };

    // 第 2..n 份：整块复制（vreg 换新、IV 的 load 改常量、IV 的写删掉）。
    // vreg 映射按「份」建：循环体里跨块使用的 vreg 必须映射到同一份的新号。
    std::vector<Block> clones;
    clones.reserve(static_cast<size_t>(n - 1) * pl.body.size());
    for (int k = 1; k < n; ++k) {
        std::unordered_map<VReg, VReg> vm;
        for (int b : pl.body)
            for (const Inst& in : fn.blocks[static_cast<size_t>(b)].insts) {
                if (in.dst == kNoReg) continue;
                vm.emplace(in.dst, static_cast<VReg>(fn.vreg_ty.size()));
                fn.vreg_ty.push_back(in.ty);
            }
        auto mv = [&](VReg r) -> VReg {
            auto it = vm.find(r);
            return it == vm.end() ? r : it->second;
        };
        for (int b : pl.body) {
            Block out;
            out.name = fn.blocks[static_cast<size_t>(b)].name + ".u" + std::to_string(k);
            const auto& src = fn.blocks[static_cast<size_t>(b)].insts;
            out.insts.reserve(src.size());
            for (const Inst& s : src) {
                if (s.op == IrOp::StoreSlot && s.idx.value == pl.iv) continue;
                Inst in = s;
                in.id = 0;
                if (in.op == IrOp::LoadSlot && in.idx.value == pl.iv) {
                    set_const_int(in, pl.vals[static_cast<size_t>(k)]);
                    in.dst = mv(s.dst);
                    out.insts.push_back(std::move(in));
                    continue;
                }
                in.a = mv(s.a);
                in.b = mv(s.b);
                in.c = mv(s.c);
                for (VReg& r : in.args) r = mv(r);
                if (s.dst != kNoReg) in.dst = mv(s.dst);
                if (s.op == IrOp::Jump) {
                    in.target = remap_t(k, s.target);
                } else if (s.op == IrOp::Branch) {
                    in.target = remap_t(k, s.target);
                    in.target2 = remap_t(k, s.target2);
                }
                out.insts.push_back(std::move(in));
            }
            clones.push_back(std::move(out));
        }
    }

    // 第 1 份就地改写：load IV → const(vals[0])、删 IV 写、jump H → 下一份。
    for (int b : pl.body) {
        auto& insts = fn.blocks[static_cast<size_t>(b)].insts;
        for (Inst& in : insts)
            if (in.op == IrOp::LoadSlot && in.idx.value == pl.iv)
                set_const_int(in, pl.vals[0]);
        insts.erase(std::remove_if(insts.begin(), insts.end(),
                                   [&](const Inst& in) {
                                       return in.op == IrOp::StoreSlot &&
                                              in.idx.value == pl.iv;
                                   }),
                    insts.end());
        if (insts.empty()) continue;
        Inst& last = insts.back();
        if (last.op == IrOp::Jump) {
            if (last.target == pl.h) last.target = next_iter(0);
        } else if (last.op == IrOp::Branch) {
            if (last.target == pl.h) last.target = next_iter(0);
            if (last.target2 == pl.h) last.target2 = next_iter(0);
        }
    }

    // 追加快照。
    const size_t old_nb = fn.blocks.size();
    fn.blocks.reserve(old_nb + clones.size());
    for (Block& blk : clones) fn.blocks.push_back(std::move(blk));

    // 前驱 P 的边指向第一份入口（第一份就地，入口下标仍是 B0）。
    {
        auto& pinsts = fn.blocks[static_cast<size_t>(pre)].insts;
        if (!pinsts.empty()) {
            Inst& last = pinsts.back();
            if (last.op == IrOp::Jump) {
                if (last.target == pl.h) last.target = B0;
            } else if (last.op == IrOp::Branch) {
                if (last.target == pl.h) last.target = B0;
                if (last.target2 == pl.h) last.target2 = B0;
            }
        }
    }

    // 循环外仍读 IV 时，正常出口补 `IV = final`（保留循环后变量值；无读者时
    // 后续 drop_dead_slot_stores 会删掉）。
    bool outside_read = false;
    for (int b = 0; b < nb && !outside_read; ++b) {
        if (b == pl.h || (b < static_cast<int>(pos.size()) && pos[static_cast<size_t>(b)] >= 0))
            continue;
        for (const Inst& in : fn.blocks[static_cast<size_t>(b)].insts) {
            if (in.op == IrOp::LoadSlot && in.idx.value == pl.iv) {
                outside_read = true;
                break;
            }
        }
    }
    if (outside_read && pl.exit_block >= 0 && pl.exit_block < nb) {
        Block& e = fn.blocks[static_cast<size_t>(pl.exit_block)];
        Inst c;
        c.op = IrOp::ConstInt;
        c.imm = pl.final_val;
        c.dst = static_cast<VReg>(fn.vreg_ty.size());
        c.ty = fn.slot_ty[static_cast<size_t>(pl.iv)];
        fn.vreg_ty.push_back(c.ty);
        Inst st;
        st.op = IrOp::StoreSlot;
        st.idx = pl.iv;
        st.a = c.dst;
        e.insts.insert(e.insts.begin(), std::move(c));
        e.insts.insert(e.insts.begin() + 1, std::move(st));
    }

    fn.rebuild_use_def();
    return true;
}

}  // namespace

bool unroll_const_loops(IRFunction& fn) {
    if (!unroll_const_on()) return false;
    // 异常展开/生成器里槽的生命周期与帧布局另有约定，保守跳过；守卫第二入口
    // （PYADAMAS_GUARD_SPEC_ENTRY，opt-in）的跳转目标块不能被展开改语义。
    if (fn.has_handlers || fn.is_generator || !fn.eh_regions.empty()) return false;
    if (fn.alt_entry_block != 0) return false;
    // 先做一次便宜的候选扫描（以 branch 结尾且前一条是 cmp 的块）：一个都没有就
    // 直接返回，不建任何全局分析表。
    auto has_header_candidate = [&fn]() {
        for (const Block& blk : fn.blocks) {
            const size_t n = blk.insts.size();
            if (n < 3) continue;
            if (blk.insts[n - 1].op == IrOp::Branch && blk.insts[n - 2].op == IrOp::Cmp)
                return true;
        }
        return false;
    };
    bool any = false;
    for (int round = 0; round < kMaxRounds; ++round) {
        const int nb = static_cast<int>(fn.blocks.size());
        if (nb < 3 || !has_header_candidate()) break;
        Defs defs;
        defs.build(fn);
        std::vector<std::vector<int>> preds;
        build_preds(fn, preds);
        bool did = false;
        for (int h = 1; h < nb && !did; ++h) {
            const auto& insts = fn.blocks[static_cast<size_t>(h)].insts;
            if (insts.size() < 3 || insts.back().op != IrOp::Branch) continue;
            UnrollPlan pl;
            int pre = -1;
            std::vector<uint8_t> inbody;
            if (!analyze_loop(fn, h, defs, preds, pl, pre, inbody)) continue;
            did = apply_unroll(fn, pl, pre);
        }
        if (!did) break;
        any = true;
    }
    return any;
}

}  // namespace optdetail
}  // namespace pyadamas
