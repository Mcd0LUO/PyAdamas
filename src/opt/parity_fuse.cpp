// opt/parity_fuse.cpp —— 奇偶分派循环的「奇数臂 + 后续偶数步」融合（R55）
//
// 问题形状（collatz 一类）：
//     while n != K:              # H：退出检查
//         if n % 2 == 0:         # B：奇偶分派
//             n = n // 2         # E：偶数臂
//         else:
//             n = f(n)           # O：奇数臂
//         c += 1                 # I：计数
// 每步执行「退出检查 + 奇偶检查」两条分支；奇数步之后的那次偶数步（n 变偶，
// 必然走 E）还要再回来走一遍 H/B。若奇数臂算出的值 u 的奇偶性可证为偶，则
// 下一轮必然走 E、且必然不退出（u 偶 ⇒ u != K，K 为奇），于是可以把
// 「E 的除法 + 计数 +2」直接融进奇数臂：等价于 g++ 对 Collatz 做的算法级
// 融合，但这里是**纯 IR 结构 + 局部奇偶格**，不含源码特征/变量名/3n+1 特判。
//
// 判据（任一不满足就跳过；不新建块，只在 O 内追加 6 条指令）：
//  - 函数无 handler / 生成器 / EH 标记；
//  - B 以 `branch cond, E, O` 结尾，cond = (x % 2 == 0)，x = load.slot s（int）；
//  - E = load.slot s; floordiv(_, 2); store.slot s; jump I（访存/终止结构固定）；
//  - O 以 jump I 结尾；对 s 恰有一次 store，值是 u；在「s 为奇数」的假设下
//    用 Add/Sub/Mul/Mod/BitAnd 的奇偶格可证 u 为偶；
//  - I = load.slot t; add(_, 1); store.slot t; jump H（t != s，int）；
//  - H 以 `branch cmp.ne(load.slot s, K), B, <exit>` 结尾，K 为奇常量。
// 变换：O 内追加 `%d = u floordiv 2; store.slot s, %d; %c = load.slot t;
//   store.slot t, %c + 2;`，并把 O 的 jump 目标从 I 改成 H。语义等价依据：
//   u 偶 ⇒ (u != K) 且 (u % 2 == 0)，所以正常路径 [O; I(+1); H(继续); B(偶);
//   E; I(+1)] 与融合路径 [O; d=u//2; +2; H(继续); B(偶)] 到达同一状态。
//
// PYADAMAS_PARITY_FUSE（默认开；=0 逐字节回退）。见 docs/arch/121-r55-collatz.md。
#include "opt/detail.h"
#include "opt/loop_cfg.h"

#include <cstddef>
#include <cstdlib>
#include <unordered_map>
#include <vector>

namespace pyadamas {
namespace optdetail {
namespace {

bool parity_fuse_on() {
    static const bool on = [] {
        const char* v = std::getenv("PYADAMAS_PARITY_FUSE");
        return !(v != nullptr && v[0] == '0' && v[1] == '\0');
    }();
    return on;
}

VReg alloc_vreg(IRFunction& fn, TypePtr ty) {
    VReg v = static_cast<VReg>(fn.vreg_ty.size());
    fn.vreg_ty.push_back(std::move(ty));
    if (fn.vreg_nonneg.size() < fn.vreg_ty.size()) fn.vreg_nonneg.push_back(0);
    return v;
}

// vreg 是否在块内某条指令里被定义；返回下标或 -1。
int def_index_in_block(const Block& b, VReg v) {
    for (int i = 0; i < static_cast<int>(b.insts.size()); ++i)
        if (b.insts[static_cast<size_t>(i)].dst == v) return i;
    return -1;
}

bool int_ty(const TypePtr& ty) { return ty && ty->kind == TyKind::Int; }

// 奇偶格：0 未知 / 1 偶 / 2 奇。
constexpr int kEven = 1;
constexpr int kOdd = 2;

int parity_of_const(int64_t v) { return (v & 1) ? kOdd : kEven; }

// `a op b` 的奇偶性（不可证返回 0）。
int bin_parity(BinKind bop, int pa, int pb, bool b_is_const2) {
    switch (bop) {
        case BinKind::Add:
        case BinKind::Sub:
            if (!pa || !pb) return 0;
            return pa == pb ? kEven : kOdd;
        case BinKind::Mul:
            if (pa == kEven || pb == kEven) return kEven;
            if (pa == kOdd && pb == kOdd) return kOdd;
            return 0;
        case BinKind::BitAnd:
            if (pa == kEven || pb == kEven) return kEven;
            return 0;
        case BinKind::BitOr:
            if (pa == kOdd && pb == kOdd) return kOdd;
            return 0;
        case BinKind::BitXor:
            if (!pa || !pb) return 0;
            return pa == pb ? kEven : kOdd;
        case BinKind::Mod:
            // x % 2 ∈ {0,1}（Python 取模余数非负），奇偶性与 x 相同。
            if (b_is_const2) return pa;
            return 0;
        default:
            return 0;
    }
}

struct ConstInfo {
    int64_t imm = 0;
    int block = -1;  // 定义所在块下标（用于支配判断）
};

std::unordered_map<VReg, ConstInfo> collect_const_info(const IRFunction& fn) {
    std::unordered_map<VReg, ConstInfo> m;
    for (int bi = 0; bi < static_cast<int>(fn.blocks.size()); ++bi)
        for (const Inst& in : fn.blocks[static_cast<size_t>(bi)].insts)
            if (in.op == IrOp::ConstInt && in.dst != kNoReg)
                m[in.dst] = ConstInfo{in.imm, bi};
    return m;
}

// 选一个「定义块支配块 dom_to」的 const 2 vreg；不存在返回 kNoReg。
// 按 vreg 下标升序遍历，保证产物确定（不依赖 unordered_map 顺序）。
VReg pick_dominating_const2(const IRFunction& fn,
                            const std::unordered_map<VReg, ConstInfo>& consts,
                            const std::vector<loopcfg::DomSet>& dom, int dom_to) {
    for (size_t v = 0; v < fn.vreg_ty.size(); ++v) {
        auto it = consts.find(static_cast<VReg>(v));
        if (it == consts.end() || it->second.imm != 2) continue;
        if (it->second.block < 0) continue;
        // dom_has(dom, x, y) = 「y 支配 x」。
        if (loopcfg::dom_has(dom, dom_to, it->second.block)) return static_cast<VReg>(v);
    }
    return kNoReg;
}

}  // namespace

bool parity_fuse_function(IRFunction& fn) {
    if (!parity_fuse_on()) return false;
    // 带异常 handler / 生成器 / 任何 EH 标记：CFG 与 landing pad 复杂，整段不做
    // （与 opt/ifconv.cpp 同口径）。
    if (fn.has_handlers || fn.is_generator) return false;
    for (const Block& b : fn.blocks)
        for (const Inst& in : b.insts)
            if (in.op == IrOp::EhBegin || in.op == IrOp::EhEnd ||
                in.op == IrOp::EhLandingPad) return false;

    const int nb = static_cast<int>(fn.blocks.size());
    if (nb < 6) return false;
    const auto consts = collect_const_info(fn);
    const loopcfg::Cfg cfg = loopcfg::build_cfg(fn);
    if (cfg.pred.size() != fn.blocks.size()) return false;
    const std::vector<loopcfg::DomSet> dom = loopcfg::compute_dom(cfg);

    std::vector<int> preds(static_cast<size_t>(nb), 0);
    for (const auto& succs : cfg.succ)
        for (int s : succs) ++preds[static_cast<size_t>(s)];

    bool changed = false;
    for (int bix = 1; bix < nb; ++bix) {
        Block& B = fn.blocks[static_cast<size_t>(bix)];
        if (B.insts.size() < 4) continue;
        const Inst br = B.insts.back();
        if (br.op != IrOp::Branch || br.a == kNoReg) continue;
        const int cond_i = def_index_in_block(B, br.a);
        if (cond_i < 0) continue;
        const Inst cmp = B.insts[static_cast<size_t>(cond_i)];
        if (cmp.op != IrOp::Cmp || cmp.cop != CmpKind::Eq) continue;
        // 条件两侧：一侧是 Mod(x,2)，另一侧是常量 0。
        int mod_i = -1;
        bool zero_ok = false;
        for (int side = 0; side < 2; ++side) {
            const VReg op = side == 0 ? cmp.a : cmp.b;
            if (op == kNoReg) continue;
            const int oi = def_index_in_block(B, op);
            if (oi >= 0 && B.insts[static_cast<size_t>(oi)].op == IrOp::Bin &&
                B.insts[static_cast<size_t>(oi)].bop == BinKind::Mod) {
                if (mod_i >= 0) { mod_i = -2; break; }
                mod_i = oi;
            } else {
                auto ci = consts.find(op);
                if (ci != consts.end() && ci->second.imm == 0) zero_ok = true;
            }
        }
        if (mod_i < 0 || !zero_ok) continue;
        const Inst& mod = B.insts[static_cast<size_t>(mod_i)];
        if (!int_ty(mod.ty) || mod.b == kNoReg) continue;
        const int load_i = def_index_in_block(B, mod.a);
        if (load_i < 0) continue;
        const Inst& ld = B.insts[static_cast<size_t>(load_i)];
        if (ld.op != IrOp::LoadSlot || !int_ty(ld.ty)) continue;
        const int slot_s = ld.idx.value;
        if (slot_s < 0 || static_cast<size_t>(slot_s) >= fn.slot_ty.size()) continue;
        if (!int_ty(fn.slot_ty[static_cast<size_t>(slot_s)])) continue;
        auto c2 = consts.find(mod.b);
        if (c2 == consts.end() || c2->second.imm != 2) continue;

        const int eix = br.target;   // 偶数臂
        const int oix = br.target2;  // 奇数臂
        if (eix <= 0 || oix <= 0 || eix >= nb || oix >= nb) continue;
        if (eix == oix || eix == bix || oix == bix) continue;
        // 奇数臂只能从 B 的奇边进入（奇偶事实的有效范围）。
        if (preds[static_cast<size_t>(oix)] != 1) continue;
        // 偶数臂只能从 B 的偶边进入（融合形状要求，保守）。
        if (preds[static_cast<size_t>(eix)] != 1) continue;

        // ── E：load.slot s; floordiv(_, 2); store.slot s; jump I ──
        const Block& E = fn.blocks[static_cast<size_t>(eix)];
        if (E.insts.size() != 4) continue;
        const Inst& e0 = E.insts[0];
        const Inst& e1 = E.insts[1];
        const Inst& e2 = E.insts[2];
        const Inst& e3 = E.insts[3];
        if (e0.op != IrOp::LoadSlot || e0.idx.value != slot_s) continue;
        if (e1.op != IrOp::Bin || e1.bop != BinKind::FloorDiv || e1.a != e0.dst) continue;
        auto e2c = consts.find(e1.b);
        if (e2c == consts.end() || e2c->second.imm != 2) continue;
        if (!int_ty(e1.ty)) continue;
        if (e2.op != IrOp::StoreSlot || e2.idx.value != slot_s || e2.a != e1.dst) continue;
        if (e3.op != IrOp::Jump || e3.target <= 0 || e3.target >= nb) continue;
        const int iix = e3.target;

        // ── O：以 jump I 结尾；对 s 恰有一次 store，值 u 可证为偶 ──
        Block& O = fn.blocks[static_cast<size_t>(oix)];
        if (O.insts.size() < 4) continue;
        const Inst oterm = O.insts.back();
        if (oterm.op != IrOp::Jump || oterm.target != iix) continue;
        std::unordered_map<VReg, int> par;  // 局部奇偶格：s 在奇边上为奇
        int store_cnt = 0;
        int store_idx = -1;
        VReg u = kNoReg;
        bool reject = false;
        for (int k = 0; k + 1 < static_cast<int>(O.insts.size()); ++k) {
            const Inst& in = O.insts[static_cast<size_t>(k)];
            if (store_idx >= 0 && (in.op == IrOp::LoadSlot || in.op == IrOp::StoreSlot) &&
                in.idx.value == slot_s) {  // store 之后还碰 s：s 的最终值不是 u
                reject = true;
                break;
            }
            if (in.op == IrOp::StoreSlot && in.idx.value == slot_s) {
                ++store_cnt;
                if (store_cnt > 1) { reject = true; break; }
                store_idx = k;
                u = in.a;
                continue;
            }
            if (in.dst == kNoReg) continue;
            int p = 0;
            switch (in.op) {
                case IrOp::ConstInt: p = parity_of_const(in.imm); break;
                case IrOp::LoadSlot:
                    p = (in.idx.value == slot_s) ? kOdd : 0;
                    break;
                case IrOp::Mov: {
                    auto it = par.find(in.a);
                    p = it == par.end() ? 0 : it->second;
                    break;
                }
                case IrOp::Convert: {
                    if (int_ty(in.ty)) {
                        auto it = par.find(in.a);
                        p = it == par.end() ? 0 : it->second;
                    }
                    break;
                }
                case IrOp::Bin: {
                    auto opar = [&](VReg v) {
                        auto it = par.find(v);
                        if (it != par.end()) return it->second;
                        auto ci = consts.find(v);
                        return ci == consts.end() ? 0 : parity_of_const(ci->second.imm);
                    };
                    const int pa = opar(in.a);
                    const int pb = opar(in.b);
                    bool bc2 = false;
                    auto cb = consts.find(in.b);
                    if (cb != consts.end()) bc2 = cb->second.imm == 2;
                    p = bin_parity(in.bop, pa, pb, bc2);
                    break;
                }
                default: p = 0; break;
            }
            par[in.dst] = p;
        }
        if (reject || store_cnt != 1 || store_idx < 0 || u == kNoReg) continue;
        auto iu = par.find(u);
        if (iu == par.end() || iu->second != kEven) continue;
        if (def_index_in_block(O, u) < 0) continue;

        // ── I：load.slot t; add(_, 1); store.slot t; jump H ──
        const Block& I = fn.blocks[static_cast<size_t>(iix)];
        if (I.insts.size() != 4) continue;
        const Inst& i0 = I.insts[0];
        const Inst& i1 = I.insts[1];
        const Inst& i2 = I.insts[2];
        const Inst& i3 = I.insts[3];
        if (i0.op != IrOp::LoadSlot || !int_ty(i0.ty)) continue;
        const int slot_t = i0.idx.value;
        if (slot_t < 0 || static_cast<size_t>(slot_t) >= fn.slot_ty.size()) continue;
        if (!int_ty(fn.slot_ty[static_cast<size_t>(slot_t)])) continue;
        if (slot_t == slot_s) continue;
        if (i1.op != IrOp::Bin || i1.bop != BinKind::Add || !int_ty(i1.ty)) continue;
        VReg one_v = kNoReg;
        if (i1.a == i0.dst) one_v = i1.b;
        else if (i1.b == i0.dst) one_v = i1.a;
        else continue;
        auto one_c = consts.find(one_v);
        if (one_c == consts.end() || one_c->second.imm != 1) continue;
        if (i2.op != IrOp::StoreSlot || i2.idx.value != slot_t || i2.a != i1.dst) continue;
        if (i3.op != IrOp::Jump || i3.target <= 0 || i3.target >= nb) continue;
        const int hix = i3.target;
        if (hix == bix || hix == oix || hix == eix || hix == iix) continue;

        // ── H：branch cmp.ne(load.slot s, K), B, exit；K 为奇常量 ──
        const Block& H = fn.blocks[static_cast<size_t>(hix)];
        if (H.insts.size() < 3) continue;
        const Inst hbr = H.insts.back();
        if (hbr.op != IrOp::Branch || hbr.a == kNoReg || hbr.target != bix) continue;
        const int hcond_i = def_index_in_block(H, hbr.a);
        if (hcond_i < 0) continue;
        const Inst hcmp = H.insts[static_cast<size_t>(hcond_i)];
        if (hcmp.op != IrOp::Cmp || hcmp.cop != CmpKind::Ne) continue;
        int hload_i = -1;
        VReg k_v = kNoReg;
        for (int side = 0; side < 2; ++side) {
            const VReg op = side == 0 ? hcmp.a : hcmp.b;
            if (op == kNoReg) continue;
            const int oi = def_index_in_block(H, op);
            if (oi >= 0 && H.insts[static_cast<size_t>(oi)].op == IrOp::LoadSlot) {
                if (hload_i >= 0) { hload_i = -2; break; }
                hload_i = oi;
            } else if (consts.find(op) != consts.end()) {
                k_v = op;
            }
        }
        if (hload_i < 0 || k_v == kNoReg) continue;
        if (H.insts[static_cast<size_t>(hload_i)].idx.value != slot_s) continue;
        auto kc = consts.find(k_v);
        if (kc == consts.end() || (kc->second.imm & 1) == 0) continue;

        // ── 变换：O 内追加融合指令，jump 改指 H ──
        VReg two = pick_dominating_const2(fn, consts, dom, oix);
        std::vector<Inst> add;
        if (two == kNoReg) {
            Inst cst;
            cst.op = IrOp::ConstInt;
            cst.imm = 2;
            cst.dst = alloc_vreg(fn, t_int());
            cst.ty = t_int();
            two = cst.dst;
            add.push_back(std::move(cst));
        }
        Inst dv;  // %d = u floordiv 2
        dv.op = IrOp::Bin;
        dv.bop = BinKind::FloorDiv;
        dv.a = u;
        dv.b = two;
        dv.dst = alloc_vreg(fn, t_int());
        dv.ty = t_int();
        dv.line = e1.line;
        add.push_back(std::move(dv));
        const VReg d_v = add.back().dst;
        Inst st;  // store.slot s, %d
        st.op = IrOp::StoreSlot;
        st.idx = Operand::slot(slot_s);
        st.a = d_v;
        st.line = e2.line;
        add.push_back(std::move(st));
        Inst cl;  // %c = load.slot t
        cl.op = IrOp::LoadSlot;
        cl.idx = Operand::slot(slot_t);
        cl.dst = alloc_vreg(fn, t_int());
        cl.ty = t_int();
        cl.line = i0.line;
        add.push_back(std::move(cl));
        const VReg c_v = add.back().dst;
        Inst ca;  // %c2 = %c + 2
        ca.op = IrOp::Bin;
        ca.bop = BinKind::Add;
        ca.a = c_v;
        ca.b = two;
        ca.dst = alloc_vreg(fn, t_int());
        ca.ty = t_int();
        ca.line = i1.line;
        add.push_back(std::move(ca));
        const VReg c2_v = add.back().dst;
        Inst st2;  // store.slot t, %c2
        st2.op = IrOp::StoreSlot;
        st2.idx = Operand::slot(slot_t);
        st2.a = c2_v;
        st2.line = i2.line;
        add.push_back(std::move(st2));
        Inst jm;  // jump H
        jm.op = IrOp::Jump;
        jm.target = hix;
        jm.line = oterm.line;
        add.push_back(std::move(jm));
        // 原 `store.slot s, u` 被紧随其后的 `store.slot s, d` 覆盖（中间没有
        // 任何 s 的读写，上面已验）：删掉它，省掉一次 store 与 %u 的具体化。
        O.insts.erase(O.insts.begin() + static_cast<std::ptrdiff_t>(store_idx));
        O.insts.pop_back();  // 去掉原 jump（O 内最后一条）
        for (Inst& in : add) {
            fn.ensure_inst_id(in);
            O.insts.push_back(std::move(in));
        }
        changed = true;
    }
    return changed;
}

}  // namespace optdetail
}  // namespace pyadamas
