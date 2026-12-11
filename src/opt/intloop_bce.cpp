// opt/intloop_bce.cpp —— 仿射 IV 边界检查消除系列（拆分后的主 TU）
//
// 从 opt/intloop.cpp 拆出；R34 再按职责拆成 3 个 TU（纯搬移，行为不变）：
//   * 本文件：配置谓词 + CFG/白名单分析 + R22 while BCE + R33 双 IV BCE + 入口驱动
//   * intloop_bce_ilv.cpp：bit1 ILV（仿射 IV 版本化）
//   * intloop_bce_guard.cpp：ILV 守卫特化克隆（GUARD_SPEC/_ENTRY）
// 共享类型/声明见 intloop_bce_detail.h。位掩码 bit1 门控，见 opt/opt.h。
#include "opt/intloop_bce_detail.h"

#include <algorithm>
#include <cstdlib>
#include "common/target_abi.h"
#include <functional>
#include <string_view>
#include <unordered_map>
#include <unordered_set>

namespace pyadamas {
namespace optdetail {


// PYADAMAS_GUARD_SPEC（R16，**opt-in**，=1 打开，默认关）：入口 ILV 守卫的
// 「调用间不变」部分在递归自调用点已经是已知事实（参数按原槽透传 +
// 被调函数 shape_inert ⇒ len/kind/循环上界与调用方守卫里刚证过的完全相同），
// 于是给该函数生成一份省掉这些检查的克隆体，已证调用点直调克隆体。
// nqueens 的 place_1：守卫 51 条里 21 条（cols 上界 + 3 个 kind）可省，
// 每次递归调用 −21 条（842k 次 ⇒ 全程序 Ir −7.9%）。
bool guard_spec_on() {
    static const bool on = [] {
        const char* e = std::getenv("PYADAMAS_GUARD_SPEC");
        return !(e != nullptr && e[0] == '0' && e[1] == '\0');
    }();
    return on;
}

// PYADAMAS_GUARD_SPEC_ENTRY（R17，opt-in，=1 打开，默认关）：R16 GUARD_SPEC 的
// 「第二入口」版本。**不复制热循环体**：在本函数末尾追加一份精简守卫副本
// （保留检查所需的纯计算 + 保留检查链），后端在函数末尾发射一份 prologue
// 副本作为第二入口跳进去，随后落入既有的版本化循环体。已证的不变检查不
// 出现在副本里，副本里没人用的计算由收尾 DCE 清掉。
// 动态指令数与 R16 克隆体相同（省掉不变检查 + 它们专属的计算），但热循环
// 体的执行地址与基线逐字节相同（R16 的 +7% 墙钟回退是热体复制导致）。
bool guard_spec_entry_on() {
    static const bool on = [] {
        const char* e = std::getenv("PYADAMAS_GUARD_SPEC_ENTRY");
        return e != nullptr && e[0] != '\0' && e[0] != '0';
    }();
    return on;
}
// 容器形状不变分析（IR 结构判据）：一个函数若不含任何会改变列表长度或元素
// 种类的操作，也不调用会改变的函数，则它执行前后所有列表的 len/elem_kind
// 保持不变。递归按最小不动点处理（自递归边不算违例）。循环版本化据此允许
// 循环体内调用这类函数：入口守卫证明的 len/kind 在整个循环中始终成立。

IlCfg il_build_cfg(const IRFunction& fn) {
    const int nb = static_cast<int>(fn.blocks.size());
    IlCfg g;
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
        } else if (!fn.blocks[static_cast<size_t>(b)].terminated() && b + 1 < nb) {
            g.succ[static_cast<size_t>(b)].push_back(b + 1);
        }
    }
    for (int b = 0; b < nb; ++b)
        for (int s : g.succ[static_cast<size_t>(b)])
            g.pred[static_cast<size_t>(s)].push_back(b);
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

std::vector<std::vector<char>> il_compute_dom(const IlCfg& g) {
    const int nb = static_cast<int>(g.succ.size());
    std::vector<std::vector<char>> dom(static_cast<size_t>(nb),
                                       std::vector<char>(static_cast<size_t>(nb), 0));
    for (int b = 0; b < nb; ++b)
        if (g.reach[static_cast<size_t>(b)])
            dom[static_cast<size_t>(b)].assign(static_cast<size_t>(nb), 1);
    if (nb == 0) return dom;
    dom[0].assign(static_cast<size_t>(nb), 0);
    dom[0][0] = 1;
    bool changed = true;
    while (changed) {
        changed = false;
        for (int b = 1; b < nb; ++b) {
            if (!g.reach[static_cast<size_t>(b)]) continue;
            std::vector<char> nd(static_cast<size_t>(nb), 1);
            bool first = true;
            for (int p : g.pred[static_cast<size_t>(b)]) {
                if (!g.reach[static_cast<size_t>(p)]) continue;
                if (first) {
                    nd = dom[static_cast<size_t>(p)];
                    first = false;
                    continue;
                }
                const auto& dp = dom[static_cast<size_t>(p)];
                for (size_t i = 0; i < nd.size(); ++i) nd[i] = nd[i] && dp[i];
            }
            nd[static_cast<size_t>(b)] = 1;
            if (nd != dom[static_cast<size_t>(b)]) {
                dom[static_cast<size_t>(b)] = std::move(nd);
                changed = true;
            }
        }
    }
    return dom;
}

bool il_rtfn_pure_scalar(RtFn f) {
    switch (f) {
        case RtFn::MathSqrt: case RtFn::MathSin: case RtFn::MathCos:
        case RtFn::MathTan: case RtFn::MathAsin: case RtFn::MathAcos:
        case RtFn::MathAtan: case RtFn::MathAtan2: case RtFn::MathExp:
        case RtFn::MathLog: case RtFn::MathLog2: case RtFn::MathLog10:
        case RtFn::MathPow: case RtFn::MathFabs: case RtFn::MathFloor:
        case RtFn::MathCeil: case RtFn::MathTrunc: case RtFn::MathFmod:
        case RtFn::MathHypot: case RtFn::MathCopysign:
            return true;
        case RtFn::RcInc:
        case RtFn::RcTemp: case RtFn::RcTempTake:
        case RtFn::RcMark:
            return true;
        default:
            return false;
    }
}

// 循环体指令白名单：可能改容器长度/跑用户代码的 op 必须额外证明形状不变。
bool il_loop_op_safe(const Inst& in, const std::vector<char>* shape_inert) {
    switch (in.op) {
        case IrOp::ConstInt: case IrOp::ConstFloat: case IrOp::ConstStr:
        case IrOp::ConstNone: case IrOp::ConstBig: case IrOp::FuncAddr:
        case IrOp::Mov: case IrOp::LoadSlot: case IrOp::StoreSlot:
        case IrOp::LoadGlobal:
        case IrOp::Len:
        case IrOp::IndexLoad: case IrOp::IndexLoadUnchecked:
        case IrOp::IndexStore: case IrOp::IndexStoreUnchecked:
        case IrOp::Jump: case IrOp::Branch:
            return true;
        case IrOp::CallDirect:
            // 只接受形状不变的直接调用：入口守卫证明的 len/kind 全程成立。
            return shape_inert && in.idx >= 0 &&
                   static_cast<size_t>(in.idx) < shape_inert->size() &&
                   (*shape_inert)[static_cast<size_t>(in.idx)];
        case IrOp::Bin: case IrOp::Un: case IrOp::Cmp: case IrOp::Convert:
            return in.ty && (in.ty->kind == TyKind::Int ||
                             in.ty->kind == TyKind::Float ||
                             in.ty->kind == TyKind::Bool);
        case IrOp::CallRt:
            return il_rtfn_pure_scalar(static_cast<RtFn>(in.imm));
        default:
            return false;
    }
}

// ── R2b 扩展（PYADAMAS_BCE，默认关）─────────────────────────────
//
// 旧路径只覆盖 coeff=±1 的仿射下标、循环入口 IV 恒为常量 0、且要求循环体内
// 有「形状不变直接调用」（否则整段拒绝：历史实测纯算术循环克隆会因活跃
// 区间拉长丢寄存器）。R2b 把这三条都放宽：
//   - 系数：idx = c*IV + cst + Σoff（c 为任意正编译期常量，如 nbody 的 7；
//     off 是逐项系数 +1 的循环不变量）——守卫用「最大下标 < len」一条证明，
//     最小下标由 c>0、IV>=init>=0、各项非负自动成立；
//   - IV 初值：允许循环外常量 0 以外的循环不变量（range(i+1,5) 形态）；
//   - 循环选择：无直接调用（或仅形状不变直接调用）的纯算术循环也版本化；
//   - kind 守卫：按存储基址槽分类，全部替 float 写时把 kind∈{0,4} 合并成
//     一次 (kind & ~4)==0 比较（与 backend/index.cpp 内联存储快路径同口径）。
// 关闭时所有新分支不进入，asm 逐字节不变。证明细节见提交说明与测试
// tests/run/bce_affine.py。
bool bce_ext_on() {
    static const bool on = [] {
        const char* e = std::getenv("PYADAMAS_BCE");
        return e != nullptr && e[0] != '\0' && std::string_view(e) != "0";
    }();
    return on;
}

// 旧守卫路径的强度削减（R11，PYADAMAS_ILV_GUARD_SLIM，默认开，=0 逐字节
// 回退）：① 同一槽的基址/长度在 gcompute 里只 load 一次（长度守卫与 kind
// 守卫原本各 load 一次）；② 仿射偏移 off 恒为 0 时 max = bound-1 + 0 直接
// 用 bound-1，'off >= 0' 这条恒真守卫整条省掉。只改守卫的算法，不改判据。
bool ilv_guard_slim_on() {
    static const bool on = [] {
        const char* e = std::getenv("PYADAMAS_ILV_GUARD_SLIM");
        return e == nullptr || e[0] == '\0' || std::string_view(e) != "0";
    }();
    return on;
}

// PYADAMAS_ILV_GUARD_V2（默认开）：R12 守卫再削。R11 的 SLIM 用「基址/长度按
// 槽缓存」省重复 load，但缓存值必须跨检查块存活 → 每个列表多一对「存基址 +
// 重载」（nqueens 实测比不缓存多 3 条/次进入，其它 11 基准 ±30 条 = 噪声）。
// V2 改成不缓存（单次使用时直接算更便宜），只保留真正的便宜化：off 是编译期
// 常量 0 时省掉 bound-1+0 的 add、恒真的 off>=0、以及可被 max<len 覆盖的回绕
// 检查（bound-1<0 时版本化循环一次都不执行，克隆体无 unchecked 访问）。
// =0 回到 R11 行为（缓存版 SLIM）。
bool ilv_guard_v2_on() {
    static const bool on = [] {
        const char* e = std::getenv("PYADAMAS_ILV_GUARD_V2");
        return !(e != nullptr && e[0] == '0' && e[1] == '\0');
    }();
    return on;
}

// ── R22：while 形态的「循环条件即下标上界」BCE（PYADAMAS_WHILE_BCE）──
//
// queue_sim 的 `while head < n: item = pending[head]` 形态：n == len(pending)
// 在循环内不变、head 从 0 每轮 +1，于是头块条件 head < n 本身就证明了体入口
// 处 head ∈ [0, len(pending))。ILV（version_bounds_affine_loop）只认
// `for v in range(bound)` 的规范 IV 并对整段做「入口守卫 + 克隆」，而 while
// 循环首轮可能一次都不执行（queue_sim 每程序 5.2M 次循环入口、只有 6.6M 次
// 迭代），守卫的固定成本吃不回来 —— 这里不版本化、不加守卫，直接使用循环
// 条件里已有的比较。
//
// 判据（全 IR 结构，与具体程序无关）：
//   * 头块：`%iv = load.slot S; %b = <bound>; %c = cmp.lt %iv,%b; branch %c,body,exit`；
//   * S：体外恰一次 store（常量 0、支配头块）；体内至少一次 store，且每次
//     存的值都是 `load.slot S + 1` ⇒ 进体块时 IV ∈ [0, bound) 且非负；
//   * bound 的唯一定义在体外、支配头块，且可经至多 4 层槽中转追溯到
//     `len(load.slot B)`；B（及各中转槽）体内无 store、无取址；
//   * 循环体内每条指令都在 il_loop_op_safe 白名单里（形状不变：体内被调
//     函数必须 shape_inert ⇒ B 指向的容器 len 全程不变）；
//   * 体入口块单前驱 = 头块，且块内没有对 IV 槽的 store。
//   ⇒ 体入口块里 `index.get base[B][idx=S]` 的下标必在 [0, len) 内，改
//     unchecked（每轮省「载 len + 无符号比较 + 条件跳」= 3 条）。
bool while_bce_on() {
    static const bool on = [] {
        const char* e = std::getenv("PYADAMAS_WHILE_BCE");
        return !(e != nullptr && e[0] == '0' && e[1] == '\0');
    }();
    return on;
}

bool loop_bound_bce_function(IRFunction& fn, const std::vector<char>* shape_inert) {
    if (!while_bce_on()) return false;
    if (fn.has_handlers || fn.is_generator || !fn.eh_regions.empty()) return false;
    const int nb = static_cast<int>(fn.blocks.size());
    if (nb < 3) return false;
    IlCfg g = il_build_cfg(fn);
    auto dom = il_compute_dom(g);
    const size_t nv = fn.vreg_ty.size();
    const size_t ns = fn.slot_ty.size();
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
    bool any = false;
    for (int h = 0; h < nb; ++h) {
        const auto& hi = fn.blocks[static_cast<size_t>(h)].insts;
        if (hi.size() < 3) continue;
        const Inst& br = hi.back();
        if (br.op != IrOp::Branch || br.a == kNoReg) continue;
        // 头块形状：load.slot IV; cmp.lt IV, bound; branch（成立进体块）。
        const Inst& cmp = hi[hi.size() - 2];
        if (cmp.op != IrOp::Cmp || cmp.cop != CmpKind::Lt || cmp.dst != br.a) continue;
        int iv_load_pos = -1;
        VReg bound_v = kNoReg;
        for (size_t k = 0; k + 2 < hi.size(); ++k) {
            if (hi[k].op != IrOp::LoadSlot || hi[k].dst == kNoReg) continue;
            if (hi[k].dst == cmp.a) { iv_load_pos = static_cast<int>(k); bound_v = cmp.b; break; }
            if (hi[k].dst == cmp.b) { iv_load_pos = static_cast<int>(k); bound_v = cmp.a; break; }
        }
        if (iv_load_pos < 0 || bound_v == kNoReg) continue;
        const int iv_slot = hi[static_cast<size_t>(iv_load_pos)].idx;
        if (iv_slot < 0 || iv_slot >= static_cast<int>(ns)) continue;
        if (!fn.slot_ty[static_cast<size_t>(iv_slot)] ||
            fn.slot_ty[static_cast<size_t>(iv_slot)]->kind != TyKind::Int) continue;
        // 回边：pred n→h 且 h 支配 n；自然循环体 = 从 n 反向可达、止于 h。
        int back = -1;
        for (int n : g.pred[static_cast<size_t>(h)])
            if (n >= 0 && n < nb && dom[static_cast<size_t>(n)][static_cast<size_t>(h)]) { back = n; break; }
        if (back < 0) continue;
        std::vector<char> in_loop(static_cast<size_t>(nb), 0);
        in_loop[static_cast<size_t>(h)] = 1;
        {
            std::vector<int> work{back};
            in_loop[static_cast<size_t>(back)] = 1;
            while (!work.empty()) {
                int x = work.back();
                work.pop_back();
                for (int p : g.pred[static_cast<size_t>(x)]) {
                    if (p < 0 || p >= nb || in_loop[static_cast<size_t>(p)]) continue;
                    in_loop[static_cast<size_t>(p)] = 1;
                    work.push_back(p);
                }
            }
        }
        const int entry = br.target;
        if (entry < 0 || entry >= nb || entry == h || !in_loop[static_cast<size_t>(entry)]) continue;
        if (g.pred[static_cast<size_t>(entry)].size() != 1 ||
            g.pred[static_cast<size_t>(entry)][0] != h) continue;
        // 槽写统计（体内 / 体外）。
        std::vector<int> stores_loop(ns, 0), stores_out(ns, 0);
        std::vector<int> store_out_block(ns, -1);
        std::vector<VReg> store_out_val(ns, kNoReg);
        for (int b = 0; b < nb; ++b) {
            for (const auto& in : fn.blocks[static_cast<size_t>(b)].insts) {
                if (in.op != IrOp::StoreSlot || in.idx < 0 || in.idx >= static_cast<int>(ns))
                    continue;
                if (in_loop[static_cast<size_t>(b)]) {
                    ++stores_loop[static_cast<size_t>(in.idx)];
                } else {
                    ++stores_out[static_cast<size_t>(in.idx)];
                    store_out_block[static_cast<size_t>(in.idx)] = b;
                    store_out_val[static_cast<size_t>(in.idx)] = in.a;
                }
            }
        }
        // IV 槽：体外一次常量 0、体内全是 +1；非取址。
        if (slot_addr[static_cast<size_t>(iv_slot)] || stores_loop[static_cast<size_t>(iv_slot)] < 1 ||
            stores_out[static_cast<size_t>(iv_slot)] != 1)
            continue;
        if (!dom[static_cast<size_t>(h)]
                [static_cast<size_t>(store_out_block[static_cast<size_t>(iv_slot)])])
            continue;
        {
            VReg ov = store_out_val[static_cast<size_t>(iv_slot)];
            if (ov == kNoReg || ov >= nv || ndefs[ov] != 1) continue;
            const IlDef& od = defs[ov];
            if (!od.in || od.in->op != IrOp::ConstInt || od.in->imm != 0) continue;
        }
        auto is_slot_load = [&](VReg r, int slot) {
            if (r == kNoReg || r >= nv || ndefs[r] != 1) return false;
            const IlDef& d = defs[r];
            return d.in && d.in->op == IrOp::LoadSlot && d.in->idx == slot;
        };
        auto is_const = [&](VReg r, int64_t val) {
            if (r == kNoReg || r >= nv || ndefs[r] != 1) return false;
            const IlDef& d = defs[r];
            return d.in && d.in->op == IrOp::ConstInt && d.in->imm == val;
        };
        bool iv_ok = true;
        for (int b = 0; b < nb && iv_ok; ++b) {
            if (!in_loop[static_cast<size_t>(b)]) continue;
            for (const auto& in : fn.blocks[static_cast<size_t>(b)].insts) {
                if (in.op != IrOp::StoreSlot || in.idx != iv_slot) continue;
                VReg v = in.a;
                if (v == kNoReg || v >= nv || ndefs[v] != 1) { iv_ok = false; break; }
                const IlDef& d = defs[v];
                if (!d.in || d.in->op != IrOp::Bin || d.in->bop != BinKind::Add) { iv_ok = false; break; }
                if (!((is_slot_load(d.in->a, iv_slot) && is_const(d.in->b, 1)) ||
                      (is_const(d.in->a, 1) && is_slot_load(d.in->b, iv_slot)))) {
                    iv_ok = false;
                    break;
                }
            }
        }
        if (!iv_ok) continue;
        // 上界：唯一定义在体外、支配头块，可追溯到 len(load.slot B)。
        if (bound_v >= nv || ndefs[bound_v] != 1) continue;
        {
            const IlDef& bd = defs[bound_v];
            if (!bd.in || in_loop[static_cast<size_t>(bd.block)] ||
                !dom[static_cast<size_t>(h)][static_cast<size_t>(bd.block)])
                continue;
        }
        int base_slot = -1;
        std::function<bool(VReg, int)> trace_len = [&](VReg v, int depth) -> bool {
            if (depth > 4 || v == kNoReg || v >= nv || ndefs[v] != 1) return false;
            const IlDef& d = defs[v];
            if (!d.in) return false;
            if (d.in->op == IrOp::Len) {
                VReg b = d.in->a;
                if (b == kNoReg || b >= nv || ndefs[b] != 1) return false;
                const IlDef& lb = defs[b];
                if (!lb.in || lb.in->op != IrOp::LoadSlot) return false;
                const int bs = lb.in->idx;
                if (bs < 0 || bs >= static_cast<int>(ns)) return false;
                if (slot_addr[static_cast<size_t>(bs)] || stores_loop[static_cast<size_t>(bs)] != 0)
                    return false;
                base_slot = bs;
                return true;
            }
            if (d.in->op == IrOp::LoadSlot) {
                const int ts = d.in->idx;
                if (ts < 0 || ts >= static_cast<int>(ns) || ts == iv_slot) return false;
                if (slot_addr[static_cast<size_t>(ts)] || stores_loop[static_cast<size_t>(ts)] != 0)
                    return false;
                if (stores_out[static_cast<size_t>(ts)] != 1) return false;
                if (!dom[static_cast<size_t>(h)]
                        [static_cast<size_t>(store_out_block[static_cast<size_t>(ts)])])
                    return false;
                return trace_len(store_out_val[static_cast<size_t>(ts)], depth + 1);
            }
            return false;
        };
        if (!trace_len(bound_v, 0) || base_slot < 0) continue;
        // 循环体形状不变白名单。
        bool safe = true;
        for (int b = 0; b < nb && safe; ++b) {
            if (!in_loop[static_cast<size_t>(b)]) continue;
            for (const auto& in : fn.blocks[static_cast<size_t>(b)].insts)
                if (!il_loop_op_safe(in, shape_inert)) { safe = false; break; }
        }
        if (!safe) continue;
        // 体入口块内不能有 IV 槽 store。
        auto& ei = fn.blocks[static_cast<size_t>(entry)].insts;
        for (const auto& in : ei)
            if (in.op == IrOp::StoreSlot && in.idx == iv_slot) { safe = false; break; }
        if (!safe) continue;
        // 体入口块里的 index.get base[B][idx=S] → unchecked。
        bool changed = false;
        for (auto& in : ei) {
            if (in.op != IrOp::IndexLoad) continue;
            if (in.a == kNoReg || in.a >= nv || in.b == kNoReg || in.b >= nv) continue;
            TypePtr bt = fn.vreg_ty[in.a];
            if (!bt || (bt->kind != TyKind::List && bt->kind != TyKind::Tuple)) continue;
            if (!in.ty || in.ty->kind == TyKind::Unknown) continue;
            if (!is_slot_load(in.a, base_slot)) continue;
            if (!is_slot_load(in.b, iv_slot)) continue;
            in.op = IrOp::IndexLoadUnchecked;
            changed = true;
        }
        if (changed) any = true;
    }
    return any;
}

// ── R33：双 IV 对消循环的检查型下标版本化（PYADAMAS_DUAL_IV_BCE）──
//
// 形态（fannkuch 的翻转内循环，bench/compare/fannkuch.py 的 swap 循环）：
//
//     while i < m:                     # 头块 h: %iv=load.slot S; %bd=load.slot M;
//         t = a[i]                     #           %c=cmp.lt %iv,%bd; branch %c,B,X
//         a[i] = a[m]                  # 体块 B（单块、jmp h）: 体内 i+=1、m-=1
//         a[m] = t
//         i += 1
//         m -= 1
//
// 不变量：i 从 0 每轮 +1，m 从循环入口的 m0 每轮 -1，进入体块时 i<m。
//   ⇒ 任何一次迭代：i ∈ [0, m-1] ⊆ [0, m0-1]，m ∈ [1, m0]。
//   入口守卫 “m0 < len(a)”（+ 存储基址的 elem_kind==0）通过时，体块里所有
//   a[i] / a[m] 的下标在整个循环中都落在 [0, len)，于是克隆出的快循环
//   用 unchecked 下标；守卫失败走原检查循环（负下标/越界/异常时机不变）。
//   零次迭代（m0<=0）时守卫可能通过、快循环也一次都不执行，语义不变。
//
// 与 ILV（version_bounds_affine_loop）的区别：不要求 range 的规范 IV、不
// 外提任何 load，只克隆「头块 + 单块循环体」并翻候选访问的 op；守卫是
// 一次长度比较而不是区间算式的检查链。与 R22 while-BCE 的区别：那条
// 直接用「头块条件 == 下标上界」、不版本化；这里 m 是随迭代递减的边界，
// 头块条件不足以证明上界 < len，必须加一次入口守卫。
//
// flag：PYADAMAS_DUAL_IV_BCE（默认开，=0 不进入 ⇒ 产物逐字节回退）。
// 寄存器压力门控：循环体里会被后端提升到 callee-saved 的整型槽数 + 本 pass
// 会新增的 data 缓存槽数（list_data_ptr 至多每循环 3 个）预留 1 个寄存器后
// 超过 callee-saved 池就放弃版本化（R32 教训：多占一个 callee-saved 反而
// Ir +1.2%，clone 拉长活跃区间时必须先卡住）。
bool dual_iv_bce_on() {
    static const bool on = [] {
        const char* e = std::getenv("PYADAMAS_DUAL_IV_BCE");
        return !(e != nullptr && e[0] == '0' && e[1] == '\0');
    }();
    return on;
}

namespace {

// 单定义 vreg 的定义指令；不是恰好一次定义则 nullptr。
const Inst* dv_single_def(const std::vector<IlDef>& defs, const std::vector<int>& ndefs,
                          size_t nv, VReg v) {
    if (v == kNoReg || v >= nv || ndefs[v] != 1) return nullptr;
    return defs[v].in;
}

// 单次尝试：在函数里找一个可版本化的双 IV 对消循环并改写。
// 返回 true 表示改写了（调用方可以再试其它循环）；false 表示没有候选。
bool dual_iv_bce_once(IRFunction& fn, const std::vector<char>* shape_inert) {
    const int nb = static_cast<int>(fn.blocks.size());
    if (nb < 3) return false;
    const size_t nv = fn.vreg_ty.size();
    const size_t ns = fn.slot_ty.size();
    if (ns == 0) return false;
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

    auto is_load_slot = [&](VReg v, int slot) -> bool {
        const Inst* d = dv_single_def(defs, ndefs, nv, v);
        return d && d->op == IrOp::LoadSlot && d->idx == slot;
    };
    auto is_const = [&](VReg v, int64_t val) -> bool {
        const Inst* d = dv_single_def(defs, ndefs, nv, v);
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
        // 头块里两个 load.slot 分别给出 cmp 的左右操作数（i 与 m）。
        int load_a = -1, load_b = -1;
        for (size_t k = 0; k + 2 < hi.size(); ++k) {
            if (hi[k].op != IrOp::LoadSlot || hi[k].dst == kNoReg) continue;
            if (hi[k].dst == cmp.a && load_a < 0) load_a = static_cast<int>(k);
            if (hi[k].dst == cmp.b && load_b < 0) load_b = static_cast<int>(k);
        }
        if (load_a < 0 || load_b < 0 || load_a == load_b) continue;
        const int s_iv = hi[static_cast<size_t>(load_a)].idx;
        const int s_bd = hi[static_cast<size_t>(load_b)].idx;
        if (s_iv == s_bd || !slot_is_int(s_iv) || !slot_is_int(s_bd)) continue;
        const int entry = br.target;
        if (entry < 0 || entry >= nb || entry == h || !g.reach[static_cast<size_t>(entry)])
            continue;
        // 自然循环：唯一回边 n->h（n 支配 h），body = 从 n 反向可达 ∪ {h}。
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
        // 只处理最内层、块数恰为 2 的循环（头 + 单块体），体块单前驱 = 头块。
        int n_loop = 0;
        for (int b = 0; b < nb; ++b) n_loop += in_loop[static_cast<size_t>(b)] ? 1 : 0;
        if (n_loop != 2 || !in_loop[static_cast<size_t>(entry)]) continue;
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
        {
            const auto& ei = fn.blocks[static_cast<size_t>(entry)].insts;
            if (ei.empty()) continue;
            const Inst& et = ei.back();
            if (et.op != IrOp::Jump || et.target != h) continue;
            bool inner_term = false;
            for (size_t k = 0; k + 1 < ei.size(); ++k)
                if (is_terminator(ei[k])) { inner_term = true; break; }
            if (inner_term) continue;
        }
        // 循环内槽写统计（只统计循环内，越界不处理）。
        std::vector<int> stores_loop(ns, 0);
        for (int b = 0; b < nb; ++b) {
            if (!in_loop[static_cast<size_t>(b)]) continue;
            for (const auto& in : fn.blocks[static_cast<size_t>(b)].insts)
                if (in.op == IrOp::StoreSlot && in.idx >= 0 && in.idx < static_cast<int>(ns))
                    ++stores_loop[static_cast<size_t>(in.idx)];
        }
        // IV 约束：s_iv 体内恰一处 S+1；s_bd 体内恰一处 M-1；都非取址。
        if (slot_addr[static_cast<size_t>(s_iv)] || slot_addr[static_cast<size_t>(s_bd)])
            continue;
        if (stores_loop[static_cast<size_t>(s_iv)] != 1 ||
            stores_loop[static_cast<size_t>(s_bd)] != 1) continue;
        // 体块里定位两处 store 的位置与值。
        int st_iv_pos = -1, st_bd_pos = -1;
        VReg st_iv_val = kNoReg, st_bd_val = kNoReg;
        {
            const auto& ei = fn.blocks[static_cast<size_t>(entry)].insts;
            for (size_t k = 0; k < ei.size(); ++k) {
                if (ei[k].op != IrOp::StoreSlot) continue;
                if (ei[k].idx == s_iv) { st_iv_pos = static_cast<int>(k); st_iv_val = ei[k].a; }
                if (ei[k].idx == s_bd) { st_bd_pos = static_cast<int>(k); st_bd_val = ei[k].a; }
            }
        }
        if (st_iv_pos < 0 || st_bd_pos < 0) continue;
        {
            const Inst* d = dv_single_def(defs, ndefs, nv, st_iv_val);
            if (!d || d->op != IrOp::Bin || d->bop != BinKind::Add) continue;
            if (!((is_load_slot(d->a, s_iv) && is_const(d->b, 1)) ||
                  (is_const(d->a, 1) && is_load_slot(d->b, s_iv)))) continue;
            if (defs[st_iv_val].block != entry || static_cast<int>(defs[st_iv_val].pos) > st_iv_pos)
                continue;
        }
        {
            const Inst* d = dv_single_def(defs, ndefs, nv, st_bd_val);
            if (!d || d->op != IrOp::Bin || d->bop != BinKind::Sub) continue;
            if (!(is_load_slot(d->a, s_bd) && is_const(d->b, 1))) continue;
            if (defs[st_bd_val].block != entry || static_cast<int>(defs[st_bd_val].pos) > st_bd_pos)
                continue;
        }
        // 单入口前驱 pre：i 的最后一次 store 必须是常量 0；m 的最后一次 store
        // 给出入口值 m0（不变量、支配头块）。
        VReg pre_iv_val = kNoReg, pre_bd_val = kNoReg;
        {
            const auto& pi = fn.blocks[static_cast<size_t>(pre)].insts;
            for (const auto& in : pi) {
                if (in.op != IrOp::StoreSlot) continue;
                if (in.idx == s_iv) pre_iv_val = in.a;
                if (in.idx == s_bd) pre_bd_val = in.a;
            }
        }
        if (!is_const(pre_iv_val, 0)) continue;
        if (pre_bd_val == kNoReg || pre_bd_val >= nv || ndefs[pre_bd_val] != 1) continue;
        {
            const int db = defs[pre_bd_val].block;
            if (db < 0 || db >= nb || in_loop[static_cast<size_t>(db)]) continue;
            if (!dom[static_cast<size_t>(h)][static_cast<size_t>(db)]) continue;
        }
        // 循环体指令白名单：形状不变（被调函数必须 shape_inert），长度证明才
        // 在后续迭代继续成立。
        {
            bool safe = true;
            for (int b = 0; b < nb && safe; ++b) {
                if (!in_loop[static_cast<size_t>(b)]) continue;
                for (const auto& in : fn.blocks[static_cast<size_t>(b)].insts)
                    if (!il_loop_op_safe(in, shape_inert)) { safe = false; break; }
            }
            if (!safe) continue;
        }
        // 候选访问：体块里、两处 IV store 之前的检查型下标；base 是循环内
        // 不变的 list/tuple 槽 load，idx 是 s_iv/s_bd 的 load.slot。
        struct DvRw {
            size_t pos = 0;
            int base_slot = -1;
            bool is_store = false;
        };
        std::vector<DvRw> rws;
        std::vector<int> base_slots;
        std::vector<int> kind_slots;
        bool cand_ok = true;
        {
            const auto& ei = fn.blocks[static_cast<size_t>(entry)].insts;
            const int limit = std::min(st_iv_pos, st_bd_pos);
            for (size_t k = 0; k < static_cast<size_t>(limit) && cand_ok; ++k) {
                const Inst& in = ei[k];
                if (in.op != IrOp::IndexLoad && in.op != IrOp::IndexStore) continue;
                const Inst* bd = dv_single_def(defs, ndefs, nv, in.a);
                if (!bd || bd->op != IrOp::LoadSlot || bd->idx < 0 ||
                    bd->idx >= static_cast<int>(ns)) { cand_ok = false; break; }
                if (defs[in.a].block != entry || defs[in.a].pos >= k) { cand_ok = false; break; }
                const int bs = bd->idx;
                const size_t bsz = static_cast<size_t>(bs);
                if (!fn.slot_ty[bsz] || (fn.slot_ty[bsz]->kind != TyKind::List &&
                                         fn.slot_ty[bsz]->kind != TyKind::Tuple)) {
                    cand_ok = false;
                    break;
                }
                if (slot_addr[bsz] || stores_loop[bsz] != 0) { cand_ok = false; break; }
                const Inst* id = dv_single_def(defs, ndefs, nv, in.b);
                if (!id || id->op != IrOp::LoadSlot ||
                    (id->idx != s_iv && id->idx != s_bd)) { cand_ok = false; break; }
                if (defs[in.b].block != entry || defs[in.b].pos >= k) { cand_ok = false; break; }
                if (in.op == IrOp::IndexLoad) {
                    // unchecked 读不做 kind/tag 处理：元素类型必须已知非堆。
                    if (!in.ty || in.ty->kind == TyKind::Unknown || ir_is_heap(in.ty)) {
                        cand_ok = false;
                        break;
                    }
                } else {
                    if (store_hk(in.c) != 0 && store_hk(in.c) != 4) { cand_ok = false; break; }
                    kind_slots.push_back(bs);
                }
                if (std::find(base_slots.begin(), base_slots.end(), bs) == base_slots.end())
                    base_slots.push_back(bs);
                rws.push_back(DvRw{k, bs, in.op == IrOp::IndexStore});
            }
        }
        if (!cand_ok) continue;
        if (rws.size() < 2) continue;
        if (base_slots.size() > 3) continue;
        std::sort(kind_slots.begin(), kind_slots.end());
        kind_slots.erase(std::unique(kind_slots.begin(), kind_slots.end()), kind_slots.end());
        // 寄存器压力门控（见文件头注释）：循环内整型槽 + 新增 data 缓存槽
        // 数 + 1 个余量不能超过 callee-saved 池。
        {
            std::vector<char> seen_int(ns, 0);
            int n_int_slots = 0;
            for (int b = 0; b < nb; ++b) {
                if (!in_loop[static_cast<size_t>(b)]) continue;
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
            const int need = n_int_slots + static_cast<int>(base_slots.size()) + 1;
            if (need > pool) continue;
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

        // ── 守卫（短路检查链块，取值与比较同块）+ 快克隆 ───────────────
        // 每个检查独占一块，块内顺序「取值指令 + Cmp + Branch」：Cmp 只被紧邻
        // branch 读 → 后端融合成 cmp+jcc；Len 的结果只被紧邻 Cmp 读 → 也融合
        // 成一条内存比较（省掉 len 落 vreg）。检查链之后接空的 dv.pre 块：
        // list_data_ptr 把 data 指针缓存序列插在该块，不拆散 cmp/branch。
        const int guard_idx = nb;
        const int chk_base = nb + 1;
        int n_checks = 0;
        for (int bs : base_slots)
            n_checks += (std::find(kind_slots.begin(), kind_slots.end(), bs) !=
                         kind_slots.end())
                            ? 2
                            : 1;
        const int pre_idx = chk_base + n_checks;
        const int cl_h = pre_idx + 1;
        const int cl_e = cl_h + 1;
        auto alloc_v = [&](TypePtr t) {
            VReg v = static_cast<VReg>(fn.vreg_ty.size());
            fn.vreg_ty.push_back(t ? t : t_unknown());
            fn.vreg_nonneg.push_back(0);
            return v;
        };
        std::vector<Block> gblocks;
        {
            Block gb;
            gb.name = "dv.guard";
            Inst j;
            j.op = IrOp::Jump;
            j.target = chk_base;
            gb.insts.push_back(std::move(j));
            gblocks.push_back(std::move(gb));
        }
        auto emit_check = [&](CmpKind cop, std::vector<Inst> preinst, VReg av, VReg bv) {
            Block cb;
            cb.name = "dv.chk";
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
            brn.target = -1;  // 下面统一填「下一个检查 / dv.pre」
            brn.target2 = h;
            cb.insts.push_back(std::move(brn));
            gblocks.push_back(std::move(cb));
        };
        for (int bs : base_slots) {
            TypePtr bty = fn.slot_ty[static_cast<size_t>(bs)];
            {
                VReg bv = alloc_v(bty);
                VReg len = alloc_v(t_int());
                std::vector<Inst> preinst;
                Inst ld;
                ld.op = IrOp::LoadSlot;
                ld.idx = Operand::slot(bs);
                ld.dst = bv;
                ld.ty = bty;
                preinst.push_back(std::move(ld));
                Inst ln;
                ln.op = IrOp::Len;
                ln.a = bv;
                ln.dst = len;
                ln.ty = t_int();
                preinst.push_back(std::move(ln));
                emit_check(CmpKind::Lt, std::move(preinst), pre_bd_val, len);  // m0 < len
            }
            if (std::find(kind_slots.begin(), kind_slots.end(), bs) != kind_slots.end()) {
                VReg bv = alloc_v(bty);
                VReg kv = alloc_v(t_int());
                VReg zero = alloc_v(t_int());
                std::vector<Inst> preinst;
                Inst ld;
                ld.op = IrOp::LoadSlot;
                ld.idx = Operand::slot(bs);
                ld.dst = bv;
                ld.ty = bty;
                preinst.push_back(std::move(ld));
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
        }
        for (int k = 0; k < n_checks; ++k) {
            Block& cb = gblocks[static_cast<size_t>(k) + 1];
            Inst& brn = cb.insts.back();
            brn.target = (k + 1 < n_checks) ? chk_base + k + 2 : pre_idx;
        }
        // 克隆头块 + 体块（vreg 全换新，跳转目标映射到克隆体）。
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
            clones[0].name = "dv." + fn.blocks[static_cast<size_t>(h)].name;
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
            clones[1].name = "dv." + fn.blocks[static_cast<size_t>(entry)].name;
            for (size_t k = 0; k < srce.size(); ++k) {
                Inst out = srce[k];
                out.id = 0;
                out.a = remap_v(out.a);
                out.b = remap_v(out.b);
                out.c = remap_v(out.c);
                for (VReg& r : out.args) r = remap_v(r);
                if (out.dst != kNoReg && out.dst < nv) out.dst = vmap[out.dst];
                for (const auto& rw : rws) {
                    if (rw.pos != k) continue;
                    if (out.op == IrOp::IndexLoad) {
                        out.op = IrOp::IndexLoadUnchecked;
                    } else if (out.op == IrOp::IndexStore) {
                        out.op = IrOp::IndexStoreUnchecked;
                        out.imm = 1;  // kind0 由入口 kind 守卫证明
                    }
                }
                if (out.op == IrOp::Jump && out.target == h) out.target = cl_h;
                clones[1].insts.push_back(std::move(out));
            }
        }
        // ── 克隆体内的标量临时槽转发（局部且 fail-closed）─────────────
        // 降级器把 t = a[i] 的 t 落进槽（store.slot 后紧接单次 load.slot）。
        // 克隆体是单块直线代码：把「块内恰一处 store + 其后只读的 load」转发
        // 成值直用，并删掉这对槽写/读；原循环冷路径不动，语义不变（快路径
        // 上该槽的值本来就只被这一处 load 读）。安全条件：标量槽（无 RC/GC
        // 语义）、未取址、循环块（克隆 + 原 h/entry）之外没有任何该槽的
        // load/store（否则出口可能读到快路径没写的旧值）、克隆体里 store
        // 恰一处且在全部 load 之前、头块不碰该槽。
        {
            std::vector<Inst>& bi = clones[1].insts;
            for (int s = 0; s < static_cast<int>(ns); ++s) {
                if (s == s_iv || s == s_bd) continue;
                TypePtr st = fn.slot_ty[static_cast<size_t>(s)];
                if (!st || (st->kind != TyKind::Int && st->kind != TyKind::Bool &&
                            st->kind != TyKind::Float)) continue;
                if (slot_addr[static_cast<size_t>(s)]) continue;
                bool skip = false;
                for (const auto& in : fn.blocks[static_cast<size_t>(h)].insts)
                    if ((in.op == IrOp::LoadSlot || in.op == IrOp::StoreSlot) &&
                        in.idx == s) { skip = true; break; }
                if (skip) continue;
                for (int b = 0; b < nb && !skip; ++b) {
                    if (b == h || b == entry) continue;
                    for (const auto& in : fn.blocks[static_cast<size_t>(b)].insts)
                        if ((in.op == IrOp::LoadSlot || in.op == IrOp::StoreSlot) &&
                            in.idx == s) { skip = true; break; }
                }
                if (skip) continue;
                int sp = -1;
                VReg sv = kNoReg;
                int n_st = 0;
                bool load_before = false;
                for (size_t k = 0; k < bi.size(); ++k) {
                    if (bi[k].op == IrOp::StoreSlot && bi[k].idx == s) {
                        ++n_st;
                        sp = static_cast<int>(k);
                        sv = bi[k].a;
                    } else if (bi[k].op == IrOp::LoadSlot && bi[k].idx == s && sp < 0) {
                        load_before = true;
                    }
                }
                if (n_st != 1 || load_before || sv == kNoReg) continue;
                std::unordered_map<VReg, VReg> fwd;
                std::vector<Inst> out;
                out.reserve(bi.size());
                for (const auto& src : bi) {
                    Inst in = src;
                    auto rp = [&](VReg r) -> VReg {
                        auto it = fwd.find(r);
                        return it == fwd.end() ? r : it->second;
                    };
                    in.a = rp(in.a);
                    in.b = rp(in.b);
                    in.c = rp(in.c);
                    for (VReg& r : in.args) r = rp(r);
                    if (in.op == IrOp::StoreSlot && in.idx == s) continue;
                    if (in.op == IrOp::LoadSlot && in.idx == s) {
                        if (in.dst != kNoReg) fwd[in.dst] = sv;
                        continue;
                    }
                    out.push_back(std::move(in));
                }
                bi = std::move(out);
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
                pb.name = "dv.pre";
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
        if (std::getenv("PYADAMAS_DUAL_IV_DBG") != nullptr) {
            std::fprintf(stderr,
                         "[dv] %s: h=bb%d entry=bb%d rw=%d bases=%d checks=%d\n",
                         fn.name.c_str(), h, entry, static_cast<int>(rws.size()),
                         static_cast<int>(base_slots.size()),
                         n_checks);
        }
        fn.rebuild_use_def();
        return true;
    }
    return false;
}

}  // namespace

bool dual_iv_bce_function(IRFunction& fn, const std::vector<char>* shape_inert) {
    if (!dual_iv_bce_on()) return false;
    if (fn.has_handlers || fn.is_generator || !fn.eh_regions.empty()) return false;
    bool any = false;
    for (int round = 0; round < 8; ++round) {
        if (!dual_iv_bce_once(fn, shape_inert)) break;
        any = true;
    }
    return any;
}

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

    auto single_def = [&](VReg v) -> const Inst* { return dv_single_def(defs, ndefs, nv, v); };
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
        constexpr int n_checks = 2;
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
        {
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
            brn.target = (k + 1 < n_checks) ? chk_base + k + 2 : pre_idx;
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

bool version_bounds_affine_function(IRFunction& fn, const std::vector<char>* shape_inert,
                                    int self_fi, std::vector<GuardCloneReq>* clones) {
    if (fn.has_handlers || fn.is_generator || !fn.eh_regions.empty()) return false;
    bool any = false;
    std::unordered_set<int> done;
    for (int guard = 0; guard < 8; ++guard) {
        const int nb = static_cast<int>(fn.blocks.size());
        if (nb < 2) break;
        IlCfg g = il_build_cfg(fn);
        auto dom = il_compute_dom(g);
        std::vector<std::vector<char>> bodies(static_cast<size_t>(nb));
        std::vector<char> is_header(static_cast<size_t>(nb), 0);
        bool found = false;
        for (int n = 0; n < nb; ++n) {
            if (!g.reach[static_cast<size_t>(n)]) continue;
            for (int h : g.succ[static_cast<size_t>(n)]) {
                if (h < 0 || h >= nb ||
                    !dom[static_cast<size_t>(n)][static_cast<size_t>(h)]) continue;
                is_header[static_cast<size_t>(h)] = 1;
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
        for (int h = 0; h < nb; ++h) {
            if (bodies[static_cast<size_t>(h)].empty() || done.contains(h)) continue;
            done.insert(h);
            // R2b 扩展失败时不放弃：回退旧 ±1 分析（旧路径的状态机与守卫发射
            // 不变），保证「扩展开启」不会因为更严格的扩展门槛而丢掉旧收益。
            bool ok = version_bounds_affine_loop(fn, h, bodies[static_cast<size_t>(h)], dom,
                                                 is_header, shape_inert, true, self_fi,
                                                 clones);
            if (!ok)
                ok = version_bounds_affine_loop(fn, h, bodies[static_cast<size_t>(h)], dom,
                                                is_header, shape_inert, false, self_fi,
                                                clones);
            if (ok) {
                changed = true;
                any = true;
                break;  // 块表变了，重建 CFG 再来
            }
        }
        if (!changed) break;
    }
    return any;
}

}  // namespace optdetail
}  // namespace pyadamas
