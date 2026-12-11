// opt/intloop_bce_shift.cpp —— R53 单 IV 左移复制循环的版本化 BCE（PYADAMAS_SHIFT_BCE）
//
// 从 intloop_bce.cpp 按 check_size 的 1200 行硬限拆出（R43 同规则：纯搬移，
// 行为不变）。形态/判据/守卫/克隆语义见下方函数头注释与
// docs/arch/113-r53-fannkuch.md。
#include "opt/intloop_bce_detail.h"

#include <algorithm>
#include <cstdlib>
#include "common/target_abi.h"
#include <functional>
#include <unordered_map>

namespace pyadamas {
namespace optdetail {

// 单定义 vreg 的定义指令；不是恰好一次定义则 nullptr（与 intloop_bce.cpp 的
// 同名内部助手同实现，匿名命名空间各自一份）。
namespace {

const Inst* shift_single_def(const std::vector<IlDef>& defs, const std::vector<int>& ndefs,
                             size_t nv, VReg v) {
    if (v == kNoReg || v >= nv || ndefs[v] != 1) return nullptr;
    return defs[v].in;
}

}  // namespace

// ── R53：单 IV 左移复制循环的检查型下标版本化（PYADAMAS_SHIFT_BCE）──
//
// 形态（fannkuch 的排列前缀移位，bench/compare/fannkuch.py 行 52-54；
// C++ 侧同形循环被 g++ 变成 memmove 的正是这一处）：
//
//     while j < i:                 # 头块 h: %iv=load.slot J; %bd=<不变量>;
//         a[j] = a[j + 1]          #           cmp.lt %iv,%bd; branch B,X
//         j += 1                   # 体块 B（单块、jmp h）:
//                                  #   %idx = load.slot J + 1
//                                  #   %v = index.get a[%idx]
//                                  #   index.set a[load.slot J] = %v
//                                  #   store.slot J, %idx
//
// 不变量：进入体块时 j ∈ [0, i)；读出下标 j+1 ∈ [1, i]，写入下标 j ∈ [0, i-1]。
//   ⇒ 入口守卫 “i < len(a)”（且 a 运行期 elem_kind==0）通过时，体块里
//      读 a[j+1] / 写 a[j] 的下标在整个循环中都落在 [0, len)，于是克隆出的
//      快循环用 unchecked 下标（省掉每元素「载 len + 无符号比较 + 条件跳」
//      以及 elem_kind 判定；等价于 C++ 侧 g++ 发射的 memmove 效果，但对
//      n=1/2 这类极短移位没有调用开销）。守卫失败走原检查循环：负下标 /
//      越界 / 异常时机与基线逐位一致。守卫通过但 i<=0 时快循环一次也不
//      执行，语义不变。
//
// flag：PYADAMAS_SHIFT_BCE（默认开，=0 不进入 ⇒ 产物逐字节回退）。
bool shift_bce_on() {
    static const bool on = [] {
        const char* e = std::getenv("PYADAMAS_SHIFT_BCE");
        return !(e != nullptr && e[0] == '0' && e[1] == '\0');
    }();
    return on;
}

namespace {

// 单次尝试：在函数里找一个可版本化的「单 IV + 常量 1 左移复制」循环并改写。
// 返回 true 表示改写了（调用方可以再试其它循环）；false 表示没有候选。
bool shift_bce_once(IRFunction& fn, const std::vector<char>* shape_inert) {
    const int nb = static_cast<int>(fn.blocks.size());
    if (nb < 3) return false;
    const size_t nv = fn.vreg_ty.size();
    const size_t ns = fn.slot_ty.size();
    if (ns == 0) return false;
    // 基址槽「运行期 elem_kind==0」的静态证明（fail-closed；证明失败保留守卫）。
    const std::vector<char> k0 = il_kind0_slots(fn);
    IlCfg g = il_build_cfg(fn);
    auto dom = il_compute_dom(g);

    std::vector<IlDef> defs(nv);
    std::vector<int> ndefs(nv, 0);
    std::vector<char> slot_addr(ns, 0);
    for (int b = 0; b < nb; ++b) {
        const auto& insts = fn.blocks[static_cast<size_t>(b)].insts;
        for (size_t k = 0; k < insts.size(); ++k) {
            const Inst& in = insts[k];
            if (in.dst != kNoReg && in.dst < nv) {
                ++ndefs[in.dst];
                defs[in.dst] = IlDef{b, k, &in};
            }
            if (in.op == IrOp::SlotAddr && in.idx >= 0 && in.idx < static_cast<int>(ns))
                slot_addr[static_cast<size_t>(in.idx)] = 1;
        }
    }

    auto single_def = [&](VReg v) -> const Inst* { return shift_single_def(defs, ndefs, nv, v); };
    auto is_load_slot = [&](VReg v, int slot) -> bool {
        const Inst* d = single_def(v);
        return d && d->op == IrOp::LoadSlot && d->idx == slot;
    };
    auto is_const = [&](VReg v, int64_t val) -> bool {
        const Inst* d = single_def(v);
        return d && d->op == IrOp::ConstInt && d->imm == val;
    };
    auto slot_is_int = [&](int s) -> bool {
        return s >= 0 && s < static_cast<int>(ns) && fn.slot_ty[static_cast<size_t>(s)] &&
               fn.slot_ty[static_cast<size_t>(s)]->kind == TyKind::Int;
    };
    // 写入值的静态种类：0 非堆标量 / 1 堆 / 2 unknown / 4 float（与
    // backend/index.cpp 的 idx_store_heap_kind 同口径）。
    auto store_hk = [&](VReg v) -> int {
        TypePtr ct = v < nv ? fn.vreg_ty[v] : nullptr;
        if (ct && ct->kind == TyKind::Float) return 4;
        if (ir_is_heap(ct)) return 1;
        if (!ct || ct->kind == TyKind::Unknown) return 2;
        return 0;
    };

    for (int h = 0; h < nb; ++h) {
        Block& hb = fn.blocks[static_cast<size_t>(h)];
        if (hb.cold) continue;  // 已版本化过的原循环（回退冷路径）不再处理
        const auto& hi = hb.insts;
        if (hi.size() < 3) continue;
        const Inst& br = hi.back();
        if (br.op != IrOp::Branch || br.a == kNoReg) continue;
        const Inst& cmp = hi[hi.size() - 2];
        if (cmp.op != IrOp::Cmp || cmp.cop != CmpKind::Lt || cmp.dst != br.a) continue;
        // 头块里给 cmp.a 的 load.slot 是循环 IV；cmp.b 是循环不变量上界。
        int load_iv = -1;
        for (size_t k = 0; k + 2 < hi.size(); ++k) {
            if (hi[k].op != IrOp::LoadSlot || hi[k].dst == kNoReg) continue;
            if (hi[k].dst == cmp.a) { load_iv = static_cast<int>(k); break; }
        }
        if (load_iv < 0) continue;
        const int s_iv = hi[static_cast<size_t>(load_iv)].idx;
        if (!slot_is_int(s_iv)) continue;
        const VReg bound_v = cmp.b;
        if (bound_v == kNoReg || bound_v >= nv || ndefs[bound_v] != 1) continue;
        {
            TypePtr bt = fn.vreg_ty[bound_v];
            if (!bt || bt->kind != TyKind::Int) continue;
        }
        const int entry = br.target;
        if (entry < 0 || entry >= nb || entry == h || !g.reach[static_cast<size_t>(entry)])
            continue;
        // 自然循环：唯一回边 n->h（h 支配 n），body = 从 n 反向可达 ∪ {h}。
        int back = -1;
        for (int n : g.pred[static_cast<size_t>(h)]) {
            if (n < 0 || n >= nb) continue;
            if (!dom[static_cast<size_t>(n)][static_cast<size_t>(h)]) continue;
            if (back >= 0) { back = -2; break; }  // 多个回边：保守放弃
            back = n;
        }
        if (back < 0) continue;
        std::vector<char> in_loop(static_cast<size_t>(nb), 0);
        in_loop[static_cast<size_t>(h)] = 1;
        {
            std::vector<int> work{back};
            while (!work.empty()) {
                int x = work.back();
                work.pop_back();
                if (x < 0 || x >= nb || in_loop[static_cast<size_t>(x)]) continue;
                in_loop[static_cast<size_t>(x)] = 1;
                for (int p : g.pred[static_cast<size_t>(x)]) work.push_back(p);
            }
        }
        // 只处理块数恰为 2 的循环（头 + 单块体），体块单前驱 = 头块。
        int n_loop = 0;
        for (int b = 0; b < nb; ++b) n_loop += in_loop[static_cast<size_t>(b)] ? 1 : 0;
        if (n_loop != 2 || !in_loop[static_cast<size_t>(entry)]) continue;
        if (back != entry) continue;  // 体块就是回边块（单块体）
        if (g.pred[static_cast<size_t>(entry)].size() != 1 ||
            g.pred[static_cast<size_t>(entry)][0] != h) continue;
        if (g.pred[static_cast<size_t>(h)].size() != 2) continue;
        int pre = -1;
        for (int p : g.pred[static_cast<size_t>(h)]) {
            if (p < 0 || p >= nb) continue;
            if (!in_loop[static_cast<size_t>(p)]) pre = p;
        }
        if (pre < 0 || pre == h) continue;
        // 体块：以 jump h 结尾、体内无其它终止指令。
        const auto& ei = fn.blocks[static_cast<size_t>(entry)].insts;
        if (ei.empty()) continue;
        if (ei.back().op != IrOp::Jump || ei.back().target != h) continue;
        {
            bool inner_term = false;
            for (size_t k = 0; k + 1 < ei.size(); ++k)
                if (is_terminator(ei[k])) { inner_term = true; break; }
            if (inner_term) continue;
        }
        // 循环内槽写统计。
        std::vector<int> stores_loop(ns, 0);
        for (int b : {h, entry}) {
            for (const auto& in : fn.blocks[static_cast<size_t>(b)].insts)
                if (in.op == IrOp::StoreSlot && in.idx >= 0 && in.idx < static_cast<int>(ns))
                    ++stores_loop[static_cast<size_t>(in.idx)];
        }
        // IV 约束：不取址；循环内恰一处 store，值是 load.slot J + 1。
        if (slot_addr[static_cast<size_t>(s_iv)] || stores_loop[static_cast<size_t>(s_iv)] != 1)
            continue;
        // 循环体候选访问：恰一处 IndexLoad + 恰一处 IndexStore，且都落在
        // 头部条件与 IV store 之间。
        int ld_pos = -1, st_pos = -1, st_iv_pos = -1;
        VReg st_iv_val = kNoReg;
        for (size_t k = 0; k < ei.size(); ++k) {
            const Inst& in = ei[k];
            if (in.op == IrOp::StoreSlot && in.idx == s_iv) {
                st_iv_pos = static_cast<int>(k);
                st_iv_val = in.a;
            } else if (in.op == IrOp::IndexLoad) {
                if (ld_pos >= 0) { ld_pos = -2; break; }
                ld_pos = static_cast<int>(k);
            } else if (in.op == IrOp::IndexStore) {
                if (st_pos >= 0) { st_pos = -2; break; }
                st_pos = static_cast<int>(k);
            }
        }
        if (ld_pos < 0 || st_pos < 0 || st_iv_pos < 0) continue;  // -2 也表示拒绝
        if (!(ld_pos < st_pos && st_pos < st_iv_pos)) continue;
        // IV 自增链：st_iv_val = load.slot J + 1，且同一 vreg 是 IndexLoad 的
        // 下标（`j += 1` 与 `a[j+1]` 共用一次加法）。
        {
            const Inst* d = single_def(st_iv_val);
            if (!d || d->op != IrOp::Bin || d->bop != BinKind::Add) continue;
            if (!((is_load_slot(d->a, s_iv) && is_const(d->b, 1)) ||
                  (is_const(d->a, 1) && is_load_slot(d->b, s_iv)))) continue;
            if (defs[st_iv_val].block != entry ||
                static_cast<int>(defs[st_iv_val].pos) > st_iv_pos) continue;
        }
        const Inst& ld = ei[static_cast<size_t>(ld_pos)];
        const Inst& st = ei[static_cast<size_t>(st_pos)];
        if (ld.b != st_iv_val) continue;  // 读下标 == IV+1
        // 写值 == 读结果（直接依赖，中间没有可能改值的指令）。
        if (st.c != ld.dst) continue;
        // 两侧基址都是同一个循环内不变的 list 槽 load。
        const Inst* bld = single_def(ld.a);
        const Inst* bst = single_def(st.a);
        if (!bld || !bst || bld->op != IrOp::LoadSlot || bst->op != IrOp::LoadSlot) continue;
        if (bld->idx != bst->idx) continue;
        const int base_slot = bld->idx;
        if (base_slot < 0 || base_slot >= static_cast<int>(ns)) continue;
        if (base_slot == s_iv) continue;
        const size_t bsz = static_cast<size_t>(base_slot);
        if (!fn.slot_ty[bsz] || fn.slot_ty[bsz]->kind != TyKind::List) continue;
        if (slot_addr[bsz] || stores_loop[bsz] != 0) continue;
        if (defs[ld.a].block != entry || static_cast<int>(defs[ld.a].pos) > ld_pos) continue;
        if (defs[st.a].block != entry || static_cast<int>(defs[st.a].pos) > st_pos) continue;
        // unchecked 读不做 kind/tag 处理：元素类型必须已知非堆；unchecked 写
        // 只翻 kind0 已证纯 mov 存储。
        if (!ld.ty || ld.ty->kind == TyKind::Unknown || ir_is_heap(ld.ty)) continue;
        if (store_hk(st.c) != 0) continue;
        // 循环体指令白名单：形状不变（被调函数必须 shape_inert），长度证明
        // 才在后续迭代继续成立；并集头/体都检查（头块克隆同样要安全）。
        {
            bool safe = true;
            for (int b : {h, entry}) {
                for (const auto& in : fn.blocks[static_cast<size_t>(b)].insts)
                    if (!il_loop_op_safe(in, shape_inert)) { safe = false; break; }
                if (!safe) break;
            }
            if (!safe) continue;
        }
        // 上界：唯一定义在体外、支配头块。
        {
            const IlDef& bd = defs[bound_v];
            if (!bd.in || in_loop[static_cast<size_t>(bd.block)]) continue;
            if (!dom[static_cast<size_t>(h)][static_cast<size_t>(bd.block)]) continue;
        }
        // 入口前驱 pre：IV 的最后一次 store 必须是常量 0（j=0）。
        {
            bool pre_iv = false;
            for (const auto& in : fn.blocks[static_cast<size_t>(pre)].insts)
                if (in.op == IrOp::StoreSlot && in.idx == s_iv) pre_iv = is_const(in.a, 0);
            if (!pre_iv) continue;
        }
        // vreg 逃逸检查：克隆把头/体块里的定义换成新 vreg，快路径上原 vreg
        // 不再被写。任何被循环外读取（或本身有循环外定义）的 vreg 都放弃，
        // 否则循环出口会读到未定义/旧值。
        {
            std::vector<char> loop_def(nv, 0);
            for (int b : {h, entry})
                for (const auto& in : fn.blocks[static_cast<size_t>(b)].insts)
                    if (in.dst != kNoReg && in.dst < nv) loop_def[in.dst] = 1;
            bool esc = false;
            for (int b = 0; b < nb && !esc; ++b) {
                const bool inside = (b == h || b == entry);
                for (const auto& in : fn.blocks[static_cast<size_t>(b)].insts) {
                    auto touch = [&](VReg r) {
                        if (r == kNoReg || r >= nv || !loop_def[r]) return;
                        if (!inside || ndefs[r] != 1) esc = true;
                    };
                    touch(in.a);
                    touch(in.b);
                    touch(in.c);
                    for (VReg r : in.args) touch(r);
                }
            }
            if (esc) continue;
        }
        // 寄存器压力门控（同 R33）：循环内整型槽 + 新增 data 缓存槽 + 1 余量
        // 不能超过 callee-saved 池，否则克隆拉长活跃区间反而丢寄存器。
        {
            std::vector<char> seen_int(ns, 0);
            int n_int_slots = 0;
            for (int b : {h, entry}) {
                for (const auto& in : fn.blocks[static_cast<size_t>(b)].insts) {
                    if ((in.op != IrOp::LoadSlot && in.op != IrOp::StoreSlot) ||
                        in.idx < 0 || in.idx >= static_cast<int>(ns)) continue;
                    const size_t s = static_cast<size_t>(in.idx);
                    if (seen_int[s] || !fn.slot_ty[s] ||
                        fn.slot_ty[s]->kind != TyKind::Int) continue;
                    seen_int[s] = 1;
                    ++n_int_slots;
                }
            }
            const int pool = target_abi().n_callee_pool;
            if (pool <= 0) continue;
            if (n_int_slots + 1 /* data 缓存槽 */ + 1 > pool) continue;
        }

        // ── 守卫（短路检查链块，取值与比较同块）+ 快克隆 ───────────────
        // 检查 1：i < len(a)；检查 2：a 运行期 elem_kind == 0。失败边回原
        // 检查循环 h。检查链之后接空的 shift.pre 块（list_data_ptr 会把
        // data 指针缓存序列插在该块）。
        const int guard_idx = nb;
        const int chk_base = nb + 1;
        // 基址槽的 elem_kind==0 若能静态证明（il_kind0_slots），省掉运行期
        // kind 守卫；否则保留（unchecked 写只对 kind0 是安全的）。
        const bool need_kind =
            !(base_slot >= 0 && static_cast<size_t>(base_slot) < k0.size() &&
              k0[static_cast<size_t>(base_slot)]);
        const int n_checks = need_kind ? 2 : 1;
        const int pre_idx = chk_base + n_checks;
        const int cl_h = pre_idx + 1;
        const int cl_e = cl_h + 1;
        auto alloc_v = [&](TypePtr t) {
            VReg v = static_cast<VReg>(fn.vreg_ty.size());
            fn.vreg_ty.push_back(t ? t : t_unknown());
            fn.vreg_nonneg.push_back(0);
            return v;
        };
        TypePtr bty = fn.slot_ty[bsz];
        std::vector<Block> gblocks;
        {
            Block gb;
            gb.name = "shift.guard";
            Inst j;
            j.op = IrOp::Jump;
            j.target = chk_base;
            gb.insts.push_back(std::move(j));
            gblocks.push_back(std::move(gb));
        }
        auto emit_check = [&](CmpKind cop, std::vector<Inst> preinst, VReg av, VReg bv) {
            Block cb;
            cb.name = "shift.chk";
            for (auto& pi : preinst) cb.insts.push_back(std::move(pi));
            VReg cv = alloc_v(t_bool());
            Inst cm;
            cm.op = IrOp::Cmp;
            cm.cop = cop;
            cm.a = av;
            cm.b = bv;
            cm.dst = cv;
            cm.ty = t_bool();
            cb.insts.push_back(std::move(cm));
            Inst brn;
            brn.op = IrOp::Branch;
            brn.a = cv;
            brn.target = -1;  // 下面统一填「下一个检查 / shift.pre」
            brn.target2 = h;
            cb.insts.push_back(std::move(brn));
            gblocks.push_back(std::move(cb));
        };
        {
            VReg bv = alloc_v(bty);
            VReg len = alloc_v(t_int());
            std::vector<Inst> preinst;
            Inst lb;
            lb.op = IrOp::LoadSlot;
            lb.idx = Operand::slot(base_slot);
            lb.dst = bv;
            lb.ty = bty;
            preinst.push_back(std::move(lb));
            Inst ln;
            ln.op = IrOp::Len;
            ln.a = bv;
            ln.dst = len;
            ln.ty = t_int();
            preinst.push_back(std::move(ln));
            emit_check(CmpKind::Lt, std::move(preinst), bound_v, len);  // i < len
        }
        if (need_kind) {
            VReg bv = alloc_v(bty);
            VReg kv = alloc_v(t_int());
            VReg zero = alloc_v(t_int());
            std::vector<Inst> preinst;
            Inst lb;
            lb.op = IrOp::LoadSlot;
            lb.idx = Operand::slot(base_slot);
            lb.dst = bv;
            lb.ty = bty;
            preinst.push_back(std::move(lb));
            Inst fl;
            fl.op = IrOp::FieldLoad;
            fl.a = bv;
            fl.imm = 24;
            fl.fwidth = 8;
            fl.dst = kv;
            fl.ty = t_int();
            preinst.push_back(std::move(fl));
            Inst zc;
            zc.op = IrOp::ConstInt;
            zc.imm = 0;
            zc.dst = zero;
            zc.ty = t_int();
            preinst.push_back(std::move(zc));
            emit_check(CmpKind::Eq, std::move(preinst), kv, zero);  // kind == 0
        }
        for (int k = 0; k < n_checks; ++k) {
            Block& cb = gblocks[static_cast<size_t>(k) + 1];
            Inst& brn = cb.insts.back();
            // 下一个检查块号 = chk_base + k + 1（gblocks[k+1] 在 chk_base+k）。
            brn.target = (k + 1 < n_checks) ? chk_base + k + 1 : pre_idx;
        }
        // 克隆头块 + 体块（vreg 全换新，跳转目标映射到克隆体；体块里两处
        // 候选访问翻成 unchecked，写侧 imm=1 = kind0 已由守卫证明）。
        std::vector<VReg> vmap(nv, kNoReg);
        for (int b : {h, entry})
            for (const auto& in : fn.blocks[static_cast<size_t>(b)].insts)
                if (in.dst != kNoReg && in.dst < nv) vmap[in.dst] = alloc_v(in.ty);
        auto remap_v = [&](VReg r) -> VReg {
            if (r == kNoReg || r >= nv) return r;
            return vmap[r] != kNoReg ? vmap[r] : r;
        };
        std::vector<Block> clones(2);
        {
            const auto& src = fn.blocks[static_cast<size_t>(h)].insts;
            clones[0].name = "shift." + fn.blocks[static_cast<size_t>(h)].name;
            for (const auto& in : src) {
                Inst out = in;
                out.id = 0;
                out.a = remap_v(out.a);
                out.b = remap_v(out.b);
                out.c = remap_v(out.c);
                for (VReg& r : out.args) r = remap_v(r);
                if (out.dst != kNoReg && out.dst < nv) out.dst = vmap[out.dst];
                if (out.op == IrOp::Jump) {
                    if (out.target == entry) out.target = cl_e;
                    else if (out.target == h) out.target = cl_h;
                } else if (out.op == IrOp::Branch) {
                    if (out.target == entry) out.target = cl_e;
                    else if (out.target == h) out.target = cl_h;
                    if (out.target2 == entry) out.target2 = cl_e;
                    else if (out.target2 == h) out.target2 = cl_h;
                }
                clones[0].insts.push_back(std::move(out));
            }
            const auto& srce = fn.blocks[static_cast<size_t>(entry)].insts;
            clones[1].name = "shift." + fn.blocks[static_cast<size_t>(entry)].name;
            for (size_t k = 0; k < srce.size(); ++k) {
                Inst out = srce[k];
                out.id = 0;
                out.a = remap_v(out.a);
                out.b = remap_v(out.b);
                out.c = remap_v(out.c);
                for (VReg& r : out.args) r = remap_v(r);
                if (out.dst != kNoReg && out.dst < nv) out.dst = vmap[out.dst];
                if (static_cast<int>(k) == ld_pos) out.op = IrOp::IndexLoadUnchecked;
                if (static_cast<int>(k) == st_pos) {
                    out.op = IrOp::IndexStoreUnchecked;
                    out.imm = 1;  // kind0 由入口 kind 守卫证明
                }
                if (out.op == IrOp::Jump && out.target == h) out.target = cl_h;
                clones[1].insts.push_back(std::move(out));
            }
        }
        // 循环外前驱改指守卫。
        bool redirected = false;
        {
            auto& pi = fn.blocks[static_cast<size_t>(pre)].insts;
            if (!pi.empty()) {
                Inst& last = pi.back();
                if (last.op == IrOp::Jump && last.target == h) {
                    last.target = guard_idx;
                    redirected = true;
                } else if (last.op == IrOp::Branch) {
                    if (last.target == h) { last.target = guard_idx; redirected = true; }
                    if (last.target2 == h) { last.target2 = guard_idx; redirected = true; }
                }
            }
            if (!redirected && !fn.blocks[static_cast<size_t>(pre)].terminated()) {
                Inst j;
                j.op = IrOp::Jump;
                j.target = guard_idx;
                pi.push_back(std::move(j));
                redirected = true;
            }
        }
        if (!redirected) continue;
        {
            for (auto& gb : gblocks) fn.blocks.push_back(std::move(gb));
            {
                Block pb;
                pb.name = "shift.pre";
                Inst j;
                j.op = IrOp::Jump;
                j.target = cl_h;
                pb.insts.push_back(std::move(j));
                fn.blocks.push_back(std::move(pb));
            }
            fn.blocks.push_back(std::move(clones[0]));
            fn.blocks.push_back(std::move(clones[1]));
        }
        fn.blocks[static_cast<size_t>(h)].cold = true;
        fn.blocks[static_cast<size_t>(entry)].cold = true;
        if (std::getenv("PYADAMAS_SHIFT_DBG") != nullptr) {
            std::fprintf(stderr, "[shiftbce] %s: h=bb%d entry=bb%d base=s%d iv=s%d\n",
                         fn.name.c_str(), h, entry, base_slot, s_iv);
        }
        fn.rebuild_use_def();
        return true;
    }
    return false;
}

}  // namespace

bool shift_bce_function(IRFunction& fn, const std::vector<char>* shape_inert) {
    if (!shift_bce_on()) return false;
    if (fn.has_handlers || fn.is_generator || !fn.eh_regions.empty()) return false;
    bool any = false;
    for (int round = 0; round < 8; ++round) {
        if (!shift_bce_once(fn, shape_inert)) break;
        any = true;
    }
    return any;
}

}  // namespace optdetail
}  // namespace pyadamas
