// opt/intloop_bce.cpp —— 仿射 IV 边界检查消除 / 循环版本化 / 容器形状不变分析
//
// 从 opt/intloop.cpp 拆出（纯搬移，行为不变）。位掩码 bit1 门控，见 opt/opt.h。
#include "opt/detail.h"

#include <algorithm>
#include "common/target_abi.h"
#include <cstdlib>
#include <functional>
#include <map>
#include <set>
#include <string_view>
#include <tuple>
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

// ── bit1：仿射 IV 边界检查消除 ───────────────────────────────────
//
// 形状：for v in range(bound) 的自然循环（单 IV、初值 0、步长 +1、
// bound 循环不变），体内下标 idx = IV + off（off 不变）或 idx = off。
// 入口守卫 off>=0 && (bound-1)+off < len(base)（max>=off 检测回绕），
// 通过走 unchecked 克隆循环，不通过走原检查循环。正确性论证见
// docs/intloop-design.md §2 P2。与旧 version_bounds 的关键区别：
//   - 不外提 load（无 cand_dsts/redirect 混用——旧 attempt 死循环根因），
//     克隆是纯复制 + 候选 op 翻 unchecked；
//   - 允许 IndexStore（只改元素不改 len；不外提就没有读旧值问题）；
//   - 只版本化最内层循环（避免嵌套克隆爆炸）。

// 容器形状不变分析（IR 结构判据）：一个函数若不含任何会改变列表长度或元素
// 种类的操作，也不调用会改变的函数，则它执行前后所有列表的 len/elem_kind
// 保持不变。递归按最小不动点处理（自递归边不算违例）。循环版本化据此允许
// 循环体内调用这类函数：入口守卫证明的 len/kind 在整个循环中始终成立。
namespace {

struct IlCfg {
    std::vector<std::vector<int>> succ;
    std::vector<std::vector<int>> pred;
    std::vector<char> reach;
};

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

struct IlDef {
    int block = -1;
    size_t pos = 0;
    const Inst* in = nullptr;
};

struct IlAffine {
    bool ok = false;
    int coeff = 0;       // -1/0/1: idx = off + off2 + coeff*IV
    VReg off = kNoReg;   // kNoReg = 0
    VReg off2 = kNoReg;  // 第二个不变偏移（守卫里求和）
};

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

// 扩展仿射式：idx = coeff*IV + cst + Σoffs。coeff>=0（负数保守拒绝）；
// cst 为编译期常量；offs 每项的系数固定 +1，且必须是循环外定义、支配头的
// 不变量（守卫里逐个证 >= 0）。
struct IlAffine2 {
    bool ok = false;
    int64_t coeff = 0;
    int64_t cst = 0;
    std::vector<VReg> offs;
};

// 扩展路径只认的系数上界：再大就一律保守拒绝（守卫溢出论证依赖常量上界）。
constexpr int64_t kIlMaxCoeff = int64_t{1} << 40;

// PYADAMAS_GUARD_SPEC_ENTRY：第二入口守卫副本只允许「纯、不抛、不读内存数组」
// 的取值指令 —— 副本会被无条件执行（哪怕原路径上它只在某个分支里），
// 所以不能复制可能抛异常 / 可能越界 / 有副作用 / 依赖 RC 的指令。
// 不满足就整条放弃第二入口（保守回退到原守卫）。
bool alt_copyable(const Inst& in) {
    switch (in.op) {
        case IrOp::ConstInt:
        case IrOp::ConstFloat:
        case IrOp::ConstNone:
        case IrOp::Mov:
        case IrOp::LoadSlot:
        case IrOp::Len:
        case IrOp::FieldLoad:
        case IrOp::Un:
            return true;
        case IrOp::Bin: {
            TypePtr t = in.ty;
            if (!t) return false;
            if (ir_is_float(t)) return bin_is_safe_float(in.bop);
            if (t->kind != TyKind::Int && !is_fixed_int(t)) return false;
            return bin_is_safe_int(in.bop);
        }
        default:
            return false;
    }
}

bool version_bounds_affine_loop(IRFunction& fn, int h, const std::vector<char>& body,
                                const std::vector<std::vector<char>>& dom,
                                const std::vector<char>& is_header,
                                const std::vector<char>* shape_inert, bool allow_ext,
                                int self_fn, std::vector<GuardCloneReq>* clone_reqs) {
    const int nb = static_cast<int>(fn.blocks.size());
    const auto in_loop = [&](int b) { return body[static_cast<size_t>(b)] != 0; };
    // PYADAMAS_BCE=1 才放宽 R2b 的三条限制；默认关闭时下面所有 ext 分支都不进。
    // allow_ext=false 强制走旧分析（R2b 扩展失败时的回退，见调用点）。
    const bool ext = allow_ext && bce_ext_on();

    // 只版本化含「形状不变直接调用」的循环：纯算术循环（matmul 等）版本化会
    // 因克隆拉长活跃区间而丢寄存器（历史实测 +400%）；含调用的循环本来就有
    // 调用边界 forcing spill，克隆不再新增寄存器压力，且原先因调用被整段拒绝。
    bool has_shape_inert_call = false;
    if (shape_inert) {
        for (int b = 0; b < nb && !has_shape_inert_call; ++b) {
            if (!in_loop(b)) continue;
            for (const auto& in : fn.blocks[static_cast<size_t>(b)].insts) {
                if (in.op == IrOp::CallDirect && in.idx >= 0 &&
                    static_cast<size_t>(in.idx) < shape_inert->size() &&
                    (*shape_inert)[static_cast<size_t>(in.idx)]) {
                    has_shape_inert_call = true;
                    break;
                }
            }
        }
    }
    // R2b：纯算术循环（无调用或只有纯标量运行期调用）也允许版本化——由
    // 下方 op 白名单与候选密度门槛兜底（历史 +400% 回退来自 matmul 形态的
    // 低密度克隆，此处要求「体内全部检查型下标都是候选」）。
    if (!has_shape_inert_call && !ext) return false;

    // 只版本化最内层循环：体内含别的循环头就跳过（防嵌套克隆爆炸）。
    for (int b = 0; b < nb; ++b)
        if (b != h && in_loop(b) && is_header[static_cast<size_t>(b)]) return false;

    // ── 头块形状：load.slot S; cmp.lt iv, bound; branch ──
    const auto& hi = fn.blocks[static_cast<size_t>(h)].insts;
    if (hi.size() < 3) return false;
    const Inst& br = hi.back();
    if (br.op != IrOp::Branch || br.a == kNoReg) return false;
    const Inst& cmp = hi[hi.size() - 2];
    if (cmp.op != IrOp::Cmp || cmp.cop != CmpKind::Lt || cmp.dst != br.a) return false;
    int iv_load_pos = -1;
    VReg bound_v = kNoReg;
    for (size_t k = 0; k + 2 < hi.size(); ++k) {
        if (hi[k].op != IrOp::LoadSlot || hi[k].dst == kNoReg) continue;
        if (hi[k].dst == cmp.a) { iv_load_pos = static_cast<int>(k); bound_v = cmp.b; break; }
        if (hi[k].dst == cmp.b) { iv_load_pos = static_cast<int>(k); bound_v = cmp.a; break; }
    }
    if (iv_load_pos < 0 || bound_v == kNoReg) return false;
    const int iv_slot = hi[static_cast<size_t>(iv_load_pos)].idx;
    if (iv_slot < 0 || iv_slot >= static_cast<int>(fn.slot_ty.size())) return false;
    if (!fn.slot_ty[static_cast<size_t>(iv_slot)] ||
        fn.slot_ty[static_cast<size_t>(iv_slot)]->kind != TyKind::Int) return false;
    // branch 恰一个目标在体内。
    bool t_in = in_loop(br.target), t2_in = in_loop(br.target2);
    if (t_in == t2_in) return false;
    // 扩展路径要求「条件成立进循环体」（Cmp Lt 成立 = IV < bound），否则
    // 进入循环时 IV>=bound，区间证明整体反向，保守跳过。
    if (ext && !t_in) return false;

    // 全函数定义表 + 槽写/取地址事实。
    const size_t nv = fn.vreg_ty.size();
    std::vector<IlDef> defs(nv);
    std::vector<int> ndefs(nv, 0);
    const size_t ns = fn.slot_ty.size();
    std::vector<int> slot_stores_loop(ns, 0), slot_stores_out(ns, 0);
    std::vector<int> slot_store_out_block(ns, -1);
    std::vector<VReg> slot_store_out_val(ns, kNoReg);
    std::vector<char> slot_addr(ns, 0);
    std::vector<int> slot_store_loop_block(ns, -1);
    std::vector<int> slot_store_loop_pos(ns, -1);
    std::vector<VReg> slot_store_loop_val(ns, kNoReg);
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
            if (in.op == IrOp::StoreSlot && in.idx >= 0 && in.idx < static_cast<int>(ns)) {
                size_t s = static_cast<size_t>(in.idx);
                if (in_loop(b)) {
                    ++slot_stores_loop[s];
                    slot_store_loop_block[s] = b;
                    slot_store_loop_pos[s] = static_cast<int>(k);
                    slot_store_loop_val[s] = in.a;
                } else {
                    ++slot_stores_out[s];
                    slot_store_out_block[s] = b;
                    slot_store_out_val[s] = in.a;
                }
            }
        }
    }
    auto const_val = [&](VReg v, int64_t want) -> bool {
        if (v == kNoReg || v >= nv || ndefs[v] != 1) return false;
        const IlDef& d = defs[v];
        return d.in && d.in->op == IrOp::ConstInt && d.in->imm == want;
    };
    auto const_any = [&](VReg v, int64_t& out) -> bool {
        if (v == kNoReg || v >= nv || ndefs[v] != 1) return false;
        const IlDef& d = defs[v];
        if (!d.in || d.in->op != IrOp::ConstInt) return false;
        out = d.in->imm;
        return true;
    };
    auto invariant_v = [&](VReg v) -> bool {
        if (v == kNoReg || v >= nv || ndefs[v] != 1) return false;
        int db = defs[v].block;
        return !in_loop(db) && dom[static_cast<size_t>(h)][static_cast<size_t>(db)] != 0;
    };

    // ── IV 认定：体内恰一处 S += 1，体外恰一处 S = 0 且支配头 ──
    if (slot_addr[static_cast<size_t>(iv_slot)]) return false;
    if (slot_stores_loop[static_cast<size_t>(iv_slot)] != 1) return false;
    if (slot_stores_out[static_cast<size_t>(iv_slot)] != 1) return false;
    VReg iv_init_v = kNoReg;  // 扩展路径：非平凡初值（循环不变量）
    int64_t iv_init_c = 0;    // 扩展路径：常量初值
    {
        size_t s = static_cast<size_t>(iv_slot);
        VReg ov = slot_store_out_val[s];
        if (ext) {
            // R2b：允许非 0 的循环不变量初值（range(i+1, n) 形态）。初值在
            // 循环入口存在（支配头）⇒ 守卫里可直接读；负初值保守拒绝。
            if (!const_any(ov, iv_init_c)) {
                if (!invariant_v(ov)) return false;
                iv_init_v = ov;
            } else if (iv_init_c < 0) {
                return false;
            }
        } else if (!const_val(ov, 0)) {
            return false;
        }
        if (!dom[static_cast<size_t>(h)][static_cast<size_t>(slot_store_out_block[s])])
            return false;
        int lb = slot_store_loop_block[s];
        VReg av = slot_store_loop_val[s];
        if (av == kNoReg || av >= nv || ndefs[av] != 1) return false;
        const IlDef& ad = defs[av];
        if (ad.block != lb || !ad.in || ad.in->op != IrOp::Bin ||
            ad.in->bop != BinKind::Add) return false;
        VReg la = ad.in->a, lb2 = ad.in->b;
        auto is_iv_load = [&](VReg v) {
            if (v == kNoReg || v >= nv || ndefs[v] != 1) return false;
            const IlDef& d = defs[v];
            return d.block == lb && d.in && d.in->op == IrOp::LoadSlot &&
                   d.in->idx == iv_slot;
        };
        bool ok = (is_iv_load(la) && const_val(lb2, 1)) ||
                  (is_iv_load(lb2) && const_val(la, 1));
        if (!ok) return false;
    }

    // ── bound 分类：不变 vreg（含常量，体外单定义支配头）/ 头块槽读 ──
    // 守卫在循环入口执行，bound 必须在那时已有定义：体外定义且支配头
    // ⇒ 支配每个循环外前驱 ⇒ 守卫里可直接读。头块槽读则在守卫里重读
    // （槽在体内无写，入口值 == 头块首轮读到的值）。
    int bound_reload_slot = -1;
    if (!invariant_v(bound_v)) {
        if (bound_v < nv && ndefs[bound_v] == 1 && defs[bound_v].block == h &&
            defs[bound_v].in && defs[bound_v].in->op == IrOp::LoadSlot) {
            int bs = defs[bound_v].in->idx;
            if (bs >= 0 && bs < static_cast<int>(ns) &&
                !slot_addr[static_cast<size_t>(bs)] &&
                slot_stores_loop[static_cast<size_t>(bs)] == 0)
                bound_reload_slot = bs;
        }
        if (bound_reload_slot < 0) return false;
    }

    // ── 循环体 op 白名单 + 多定义 vreg ⇒ 拒绝 + 体内定义被体外使用 ⇒ 拒绝 ──
    for (int b = 0; b < nb; ++b) {
        if (!in_loop(b)) continue;
        for (const auto& in : fn.blocks[static_cast<size_t>(b)].insts) {
            if (!il_loop_op_safe(in, shape_inert)) return false;
            // 克隆按 dst 重映射 vreg：多定义会让映射互相覆盖，拒绝。
            if (in.dst != kNoReg && in.dst < nv && ndefs[in.dst] != 1) return false;
        }
    }
    for (int b = 0; b < nb; ++b) {
        if (in_loop(b)) continue;
        const auto& insts = fn.blocks[static_cast<size_t>(b)].insts;
        for (const auto& in : insts) {
            auto chk = [&](VReg v) -> bool {
                if (v == kNoReg || v >= nv || ndefs[v] != 1) return false;
                return in_loop(defs[v].block);
            };
            if (chk(in.a) || chk(in.b) || chk(in.c)) return false;
            for (VReg r : in.args) if (chk(r)) return false;
        }
    }

    // ── 副本槽链：T 体内唯一写 ← load.slot(IV 或已知副本) ──
    std::vector<char> is_iv_copy(ns, 0);
    is_iv_copy[static_cast<size_t>(iv_slot)] = 1;
    bool chg = true;
    while (chg) {
        chg = false;
        for (size_t s = 0; s < ns; ++s) {
            if (is_iv_copy[s] || slot_addr[s] || slot_stores_loop[s] != 1) continue;
            if (!fn.slot_ty[s] || fn.slot_ty[s]->kind != TyKind::Int) continue;
            VReg sv = slot_store_loop_val[s];
            if (sv == kNoReg || sv >= nv || ndefs[sv] != 1) continue;
            const IlDef& d = defs[sv];
            if (!d.in || d.in->op != IrOp::LoadSlot || d.in->idx < 0 ||
                d.in->idx >= static_cast<int>(ns)) continue;
            if (d.block != slot_store_loop_block[s]) continue;
            if (is_iv_copy[static_cast<size_t>(d.in->idx)]) {
                is_iv_copy[s] = 1;
                chg = true;
            }
        }
    }

    // ── 仿射下标分析 ──
    // off 必须守卫时已有定义：体外单定义且支配头（含常量）。体内定义
    // 的值守卫读不到，一律不认（宁保守）。
    auto off_ok = [&](VReg v) -> bool {
        if (v == kNoReg) return true;
        return invariant_v(v);
    };
    // affine(v)：coeff 0/1 + off。只认 IV+off / off 两种形状。
    std::function<IlAffine(VReg, int)> affine = [&](VReg v, int depth) -> IlAffine {
        IlAffine fail;
        if (v == kNoReg) return IlAffine{true, 0, kNoReg};
        if (v >= nv || ndefs[v] != 1 || depth > 8) return fail;
        const IlDef& d = defs[v];
        if (!d.in) return fail;
        if (d.in->op == IrOp::ConstInt) return IlAffine{true, 0, v};
        if (!in_loop(d.block)) {
            if (dom[static_cast<size_t>(h)][static_cast<size_t>(d.block)])
                return IlAffine{true, 0, v};
            return fail;
        }
        if (d.in->op == IrOp::LoadSlot && d.in->idx >= 0 &&
            d.in->idx < static_cast<int>(ns) &&
            is_iv_copy[static_cast<size_t>(d.in->idx)])
            return IlAffine{true, 1, kNoReg};
        if (d.in->op == IrOp::Mov) return affine(d.in->a, depth + 1);
        if (d.in->op == IrOp::Bin && (d.in->bop == BinKind::Add || d.in->bop == BinKind::Sub)) {
            IlAffine x = affine(d.in->a, depth + 1);
            IlAffine y = affine(d.in->b, depth + 1);
            if (!x.ok || !y.ok) return fail;
            const bool sub = d.in->bop == BinKind::Sub;
            if (sub && y.coeff != 0) {
                // 只认 (不变 - IV) 形态：a 不含 IV，b 是 IV + 零偏移。
                if (x.coeff != 0 || y.off != kNoReg || y.off2 != kNoReg) return fail;
                return IlAffine{true, -1, x.off, x.off2};
            }
            int nc = x.coeff + (sub ? -y.coeff : y.coeff);
            if (nc < -1 || nc > 1) return fail;
            VReg o1 = x.off, o2 = x.off2;
            auto add_off = [&](VReg o) {
                if (o == kNoReg) return;
                if (o1 == kNoReg) o1 = o;
                else if (o2 == kNoReg) o2 = o;
            };
            add_off(y.off); add_off(y.off2);
            if (o1 != kNoReg && o1 == o2) return fail;  // 2*同一偏移：保守拒绝
            if (!off_ok(o1) || !off_ok(o2)) return fail;
            return IlAffine{true, nc, o1, o2};
        }
        return fail;
    };

    // ── R2b 扩展仿射分析（PYADAMAS_BCE）──
    // idx = coeff*IV + cst + Σoffs。乘法只认「仿射式 × 编译期常量」且仿射式
    // 不含 offs（offs 每项系数固定 +1）；加减合并 cst/offs。系数绝对值超过
    // kIlMaxCoeff 保守拒绝。IV 项来自副本槽 load（同旧路径的 is_iv_copy 判据）。
    std::function<IlAffine2(VReg, int)> affine2 = [&](VReg v, int depth) -> IlAffine2 {
        IlAffine2 fail;
        if (v == kNoReg) return IlAffine2{true, 0, 0, {}};
        if (v >= nv || ndefs[v] != 1 || depth > 8) return fail;
        const IlDef& d = defs[v];
        if (!d.in) return fail;
        if (d.in->op == IrOp::ConstInt) return IlAffine2{true, 0, d.in->imm, {}};
        if (!in_loop(d.block)) {
            if (!dom[static_cast<size_t>(h)][static_cast<size_t>(d.block)]) return fail;
            IlAffine2 r;
            r.ok = true;
            r.offs.push_back(v);
            return r;
        }
        if (d.in->op == IrOp::LoadSlot && d.in->idx >= 0 &&
            d.in->idx < static_cast<int>(ns) &&
            is_iv_copy[static_cast<size_t>(d.in->idx)]) {
            IlAffine2 r;
            r.ok = true;
            r.coeff = 1;
            return r;
        }
        if (d.in->op == IrOp::Mov) return affine2(d.in->a, depth + 1);
        if (d.in->op == IrOp::Bin && (d.in->bop == BinKind::Add ||
                                      d.in->bop == BinKind::Sub)) {
            IlAffine2 x = affine2(d.in->a, depth + 1);
            IlAffine2 y = affine2(d.in->b, depth + 1);
            if (!x.ok || !y.ok) return fail;
            const __int128 cst =
                static_cast<__int128>(x.cst) +
                (d.in->bop == BinKind::Sub ? -static_cast<__int128>(y.cst)
                                           : static_cast<__int128>(y.cst));
            const __int128 coeff =
                static_cast<__int128>(x.coeff) +
                (d.in->bop == BinKind::Sub ? -static_cast<__int128>(y.coeff)
                                           : static_cast<__int128>(y.coeff));
            if (cst < INT64_MIN || cst > INT64_MAX || coeff < 0 ||
                coeff > kIlMaxCoeff) return fail;
            // 减法只认「仿射式 - 常量」：offs 的系数固定 +1，负 offs 不展开。
            if (d.in->bop == BinKind::Sub && !y.offs.empty()) return fail;
            if (x.offs.size() + y.offs.size() > 8) return fail;
            x.offs.insert(x.offs.end(), y.offs.begin(), y.offs.end());
            x.cst = static_cast<int64_t>(cst);
            x.coeff = static_cast<int64_t>(coeff);
            return x;
        }
        if (d.in->op == IrOp::Bin && d.in->bop == BinKind::Mul) {
            int64_t kc = 0;
            const bool a_const = const_any(d.in->a, kc);
            const bool b_const = !a_const && const_any(d.in->b, kc);
            if (!a_const && !b_const) return fail;
            IlAffine2 y = affine2(a_const ? d.in->b : d.in->a, depth + 1);
            if (!y.ok || !y.offs.empty()) return fail;
            const __int128 k = static_cast<__int128>(y.coeff) * kc;
            const __int128 c = static_cast<__int128>(y.cst) * kc;
            if (k < 0 || k > kIlMaxCoeff || c < INT64_MIN || c > INT64_MAX)
                return fail;
            y.coeff = static_cast<int64_t>(k);
            y.cst = static_cast<int64_t>(c);
            return y;
        }
        return fail;
    };
    // 副本槽的写必须**支配**读到它的那条 load（同旧路径 420 用例的判据）：
    // 跨块比支配，同块要求写在前。扩展分析里下标链可能含 mul/add，逐 vreg
    // 递归找 IV 副本的 load。
    std::function<bool(VReg, int)> iv_dom_ok = [&](VReg v, int depth) -> bool {
        if (v == kNoReg || depth > 12) return true;
        if (v >= nv || ndefs[v] != 1) return false;
        const IlDef& d = defs[v];
        if (!d.in) return false;
        if (!in_loop(d.block)) return true;
        if (d.in->op == IrOp::LoadSlot && d.in->idx >= 0 &&
            d.in->idx < static_cast<int>(ns) &&
            is_iv_copy[static_cast<size_t>(d.in->idx)]) {
            const size_t s = static_cast<size_t>(d.in->idx);
            const int sb = slot_store_loop_block[s];
            const int sp = slot_store_loop_pos[s];
            if (sb < 0 || sp < 0) return false;
            // IV 槽本身：体内读到的必须是「本轮递增前」的值。同块要求读在
            // 写前；跨块的分支相对顺序无法静态确定，保守拒绝。
            if (s == static_cast<size_t>(iv_slot))
                return sb == d.block && static_cast<int>(d.pos) < sp;
            if (sb != d.block)
                return dom[static_cast<size_t>(d.block)][static_cast<size_t>(sb)] != 0;
            return sp < static_cast<int>(d.pos);
        }
        if (d.in->op == IrOp::Mov) return iv_dom_ok(d.in->a, depth + 1);
        if (d.in->op == IrOp::Bin)
            return iv_dom_ok(d.in->a, depth + 1) && iv_dom_ok(d.in->b, depth + 1);
        return true;
    };

    struct Cand {
        int block;
        size_t pos;
        int base_slot;
        int coeff;
        VReg off;
        VReg off2;
        bool is_store;
    };
    // R2b 扩展候选：idx = coeff*IV + cst + Σoffs（coeff>=0）。
    struct Cand2 {
        int block;
        size_t pos;
        int base_slot;
        int64_t coeff;
        int64_t cst;
        std::vector<VReg> offs;
        bool is_store;
    };
    // 存储值静态写入种类（与 codegen idx_store_heap_kind 同口径）：
    // 0 非堆标量 / 1 堆 / 2 unknown / 4 float（非堆 double，A1）。
    auto store_hk = [&](VReg v) -> int {
        TypePtr ct = v < nv ? fn.vreg_ty[v] : nullptr;
        if (ct && ct->kind == TyKind::Float) return 4;
        if (ir_is_heap(ct)) return 1;
        if (!ct || ct->kind == TyKind::Unknown) return 2;
        return 0;
    };
    // kind0 证明前提：循环里**每个**存储都是 hk0/hk4 标量（克隆体的内联
    // mov/movsd 不改 elem_kind，入口 kind==0 守卫保得住全程；float 走
    // movsd，不写种类）。存储基址槽必须稳定。
    std::set<int> kind_slots;
    // R2b：按存储基址槽记录写入种类类别（bit0=有 hk0 写 / bit1=有 hk4 写）。
    // 单槽两类混写 ⇒ 无法用一次 kind 守卫覆盖，扩展路径整段跳过该循环。
    std::map<int, int> slot_hk_mask;
    int n_checked_stores = 0;
    for (int b = 0; b < nb; ++b) {
        if (!in_loop(b)) continue;
        for (const auto& in : fn.blocks[static_cast<size_t>(b)].insts) {
            if (in.op != IrOp::IndexStore && in.op != IrOp::IndexStoreUnchecked) continue;
            if (store_hk(in.c) != 0 && store_hk(in.c) != 4) return false;
            if (in.op == IrOp::IndexStore) ++n_checked_stores;
            VReg base = in.a;
            if (base == kNoReg || base >= nv || ndefs[base] != 1) return false;
            const IlDef& bd = defs[base];
            if (!bd.in || bd.in->op != IrOp::LoadSlot || bd.in->idx < 0 ||
                bd.in->idx >= static_cast<int>(ns)) return false;
            size_t bs = static_cast<size_t>(bd.in->idx);
            if (!fn.slot_ty[bs] ||
                (fn.slot_ty[bs]->kind != TyKind::List &&
                 fn.slot_ty[bs]->kind != TyKind::Tuple)) return false;
            if (slot_addr[bs] || slot_stores_loop[bs] != 0) return false;
            kind_slots.insert(static_cast<int>(bs));
            slot_hk_mask[static_cast<int>(bs)] |=
                store_hk(in.c) == 4 ? 2 : 1;
        }
    }
    std::vector<Cand> cands;
    std::vector<Cand2> cands2;
    int n_checked_access = 0;  // R2b 密度门槛：循环体内全部检查型下标数
    for (int b = 0; b < nb; ++b) {
        if (!in_loop(b)) continue;
        const auto& insts = fn.blocks[static_cast<size_t>(b)].insts;
        for (size_t k = 0; k < insts.size(); ++k) {
            const Inst& in = insts[k];
            if (in.op != IrOp::IndexLoad && in.op != IrOp::IndexStore) continue;
            ++n_checked_access;
            VReg base = in.a;
            if (base == kNoReg || base >= nv || ndefs[base] != 1) continue;
            const IlDef& bd = defs[base];
            if (!bd.in || bd.in->op != IrOp::LoadSlot || bd.in->idx < 0 ||
                bd.in->idx >= static_cast<int>(ns)) continue;
            size_t bs = static_cast<size_t>(bd.in->idx);
            if (!fn.slot_ty[bs] ||
                (fn.slot_ty[bs]->kind != TyKind::List &&
                 fn.slot_ty[bs]->kind != TyKind::Tuple)) continue;
            if (slot_addr[bs] || slot_stores_loop[bs] != 0) continue;
            if (ext) {
                // R2b：任意正系数仿射 + 非零不变初值。
                IlAffine2 af = affine2(in.b, 0);
                if (!af.ok) continue;
                if (!iv_dom_ok(in.b, 0)) continue;
                // 读元素的静态类型必须已知非堆：unchecked 读不做 kind/tag
                // 处理，未知/堆元素的负载与所有权语义未在此证明。
                if (in.op == IrOp::IndexLoad) {
                    TypePtr lt = in.ty;
                    if (!lt || lt->kind == TyKind::Unknown || ir_is_heap(lt)) continue;
                }
                cands2.push_back(Cand2{b, k, static_cast<int>(bs), af.coeff, af.cst,
                                       std::move(af.offs), in.op == IrOp::IndexStore});
                continue;
            }
            IlAffine af = affine(in.b, 0);
            if (!af.ok) continue;
            // 副本槽的写必须**支配读到它的那条 load**：既要在支配意义上
            // 先于它，同块内还要在它前面。只按块支配检查是不够的 ——
            //     for i in range(10):
            //         a[j] = i      # 这里的 j 还是上一轮（或循环外）的值
            //         j = i
            // 里 store(j) 与 load(j) 同块、写在后，块级支配恒真，于是守卫
            // 证明的是 i（本轮 IV）而不是实际下标的旧值，unchecked 越界写。
            // 同块必须 pos(store) < pos(load)。
            if (af.coeff == 1) {
                VReg ivv = in.b;
                std::function<bool(VReg, int)> dom_check = [&](VReg v, int depth) -> bool {
                    if (v == kNoReg || depth > 8) return true;
                    if (v >= nv || ndefs[v] != 1) return false;
                    const IlDef& d = defs[v];
                    if (!d.in || !in_loop(d.block)) return true;
                    if (d.in->op == IrOp::LoadSlot && d.in->idx >= 0 &&
                        d.in->idx < static_cast<int>(ns)) {
                        size_t s = static_cast<size_t>(d.in->idx);
                        if (is_iv_copy[s] && s != static_cast<size_t>(iv_slot)) {
                            const int sb = slot_store_loop_block[s];
                            const int sp = slot_store_loop_pos[s];
                            if (sb < 0 || sp < 0) return false;
                            if (sb != d.block) {
                                // 不同块：写块必须支配 load 所在块。
                                if (!dom[static_cast<size_t>(d.block)][static_cast<size_t>(sb)])
                                    return false;
                            } else if (sp >= static_cast<int>(d.pos)) {
                                // 同块：读在写前（或正是写自己）→ 读到的是旧值。
                                return false;
                            }
                        }
                        return true;
                    }
                    if (d.in->op == IrOp::Mov) return dom_check(d.in->a, depth + 1);
                    if (d.in->op == IrOp::Bin && d.in->bop == BinKind::Add)
                        return dom_check(d.in->a, depth + 1) && dom_check(d.in->b, depth + 1);
                    return true;
                };
                if (!dom_check(ivv, 0)) continue;
            }
            cands.push_back(Cand{b, k, static_cast<int>(bs), af.coeff, af.off, af.off2,
                                 in.op == IrOp::IndexStore});
        }
    }
    if (ext) {
        // ── R2b 门槛 ──
        // 密度：体内所有检查型下标都必须是候选（克隆后不留检查，收益才不被
        // 冷路径 call 的溢出/分支吃掉；也把低密度克隆的寄存器风险挡在外面）。
        if (cands2.empty()) return false;
        if (static_cast<int>(cands2.size()) != n_checked_access) return false;
        // 单槽混写种类：一次 kind 守卫无法同时覆盖 hk0/hk4，保守跳过。
        for (const auto& kv : slot_hk_mask) {
            if (kv.second == 3) return false;
        }
        // 扩展只服务「非 ±1 系数」形态（nbody 的 i*7）：纯 ±1 仿射交给旧
        // 分析，避免扩展克隆抢走默认向量化（matmul 内层 ±1 点积，实测
        // clone 后 xmm 行 50→3、Ir +451%）。旧路径本身对纯算术循环不版本化。
        {
            bool needs_ext = false;
            for (const auto& c2 : cands2)
                if (c2.coeff > 1) { needs_ext = true; break; }
            if (!needs_ext) return false;
        }
        // 负常量偏移（a[c*i-2]）的负下标回绕语义交给检查路径：扩展路径只证
        // 「全部下标 >= 0」，负偏移一律不进克隆。
        for (const auto& c2 : cands2)
            if (c2.coeff > 0 && c2.cst < 0) return false;
        // 摊销门槛（守卫成本 ≈ 2×基址数 + 2×组数 + 少量加法，每轮收益
        // ≈ 5~8×候选数）：常量 bound 用 bound×候选数；运行期 bound 未知，
        // 保守要求候选数 >= 2（单访问内层循环守卫摊不回来）。
        bool const_bound = bound_v < nv && ndefs[bound_v] == 1 && defs[bound_v].in &&
                           defs[bound_v].in->op == IrOp::ConstInt;
        const int64_t ncand = static_cast<int64_t>(cands2.size());
        if (const_bound) {
            const int64_t bval = defs[bound_v].in->imm;
            if (bval <= 0 || static_cast<__int128>(bval) * ncand < 24) return false;
            // 常量 bound：c*(bound-1) 守卫里作常量，必须编译期算得下。
            for (const auto& c2 : cands2) {
                if (c2.coeff == 0) continue;
                const __int128 p = static_cast<__int128>(c2.coeff) * (bval - 1);
                if (p < INT64_MIN || p > INT64_MAX) return false;
            }
        } else if (ncand < 3) {
            return false;
        }
    } else {
        if (cands.empty()) return false;
        // 每个检查型存储都必须是候选：否则它的冷路径 call 还在，块内临时值
        // 依旧溢出，克隆白做（实测这是 BCE 收益的关键——不是去 cmp，是去 call）。
        int n_store_cands = 0;
        for (const auto& c : cands) if (c.is_store) ++n_store_cands;
        if (n_store_cands != n_checked_stores) return false;

        // 摊销门槛：守卫成本 ≈ 8+6×去重守卫数 条指令/每次进入循环，每轮收益
        // ≈ 3×候选数。fannkuch 的 perm 旋转循环平均 ~3.5 轮，摊不平守卫
        // （实测 BCE-only +1.7%）。常量 bound>=8 保证摊销；运行时 bound 未知，
        // 保守要求候选数>=3（matmul 内循环形态）。宁保守跳过。
        {
            bool const_bound = bound_v < nv && ndefs[bound_v] == 1 && defs[bound_v].in &&
                               defs[bound_v].in->op == IrOp::ConstInt;
            if (const_bound) {
                if (defs[bound_v].in->imm < 8) return false;
            } else if (cands.size() < 3) {
                return false;
            }
        }
    }

    // ── 循环外前驱（守卫块插在这些边上） ──
    std::vector<int> outside;
    for (int b = 0; b < nb; ++b) {
        if (in_loop(b)) continue;
        const auto& insts = fn.blocks[static_cast<size_t>(b)].insts;
        bool to_h = false;
        if (!insts.empty()) {
            const Inst& last = insts.back();
            if (last.op == IrOp::Jump) to_h = last.target == h;
            else if (last.op == IrOp::Branch) to_h = last.target == h || last.target2 == h;
            else if (!fn.blocks[static_cast<size_t>(b)].terminated() && b + 1 == h) to_h = true;
        } else if (b + 1 == h) {
            to_h = true;
        }
        if (to_h) outside.push_back(b);
    }
    if (outside.empty()) return false;

    // ── 克隆映射：紧跟循环体之后插入（保住槽区间紧凑） ──
    // 追加到函数末尾会把循环槽的线性扫描区间拉成跨全函数，热槽丢寄存器
    // （实测 matmul +10%）。紧跟体块插入让克隆与原循环同区间邻域，重叠
    // 结构与原循环一致。块号平移用 rotate_one_loop 同款 bump 逻辑。
    std::vector<int> body_sorted;
    for (int b = 0; b < nb; ++b) if (in_loop(b)) body_sorted.push_back(b);
    const int insert_pos = body_sorted.back() + 1;
    const int n_clones = static_cast<int>(body_sorted.size());

    fn.vreg_nonneg.resize(fn.vreg_ty.size(), 0);
    auto alloc_v = [&](TypePtr t, uint8_t nn) {
        VReg v = static_cast<VReg>(fn.vreg_ty.size());
        fn.vreg_ty.push_back(t ? t : t_unknown());
        fn.vreg_nonneg.push_back(nn);
        return v;
    };
    std::vector<VReg> vmap(nv, kNoReg);
    for (int b : body_sorted)
        for (const auto& in : fn.blocks[static_cast<size_t>(b)].insts)
            if (in.dst != kNoReg && in.dst < nv) {
                uint8_t nn = in.dst < fn.vreg_nonneg.size()
                                 ? fn.vreg_nonneg[in.dst] : 0;
                vmap[in.dst] = alloc_v(in.ty, nn);
            }
    auto remap_v = [&](VReg r) -> VReg {
        if (r == kNoReg || r >= nv) return r;
        return vmap[r] != kNoReg ? vmap[r] : r;
    };
    std::unordered_set<uint64_t> cand_keys;
    if (ext) {
        for (const auto& c : cands2)
            cand_keys.insert((static_cast<uint64_t>(static_cast<uint32_t>(c.block)) << 32) |
                             static_cast<uint32_t>(c.pos));
    } else {
        for (const auto& c : cands)
            cand_keys.insert((static_cast<uint64_t>(static_cast<uint32_t>(c.block)) << 32) |
                             static_cast<uint32_t>(c.pos));
    }

    // ── 守卫：计算块 + 短路检查块链 ──
    // 每个检查独占一块（cmp+branch，codegen 融合成 cmp+jcc，不物化
    // bool、不 setcc/spill）；任一失败跳回原检查循环 h，异常时机不变。
    std::vector<Inst> gcompute;
    auto emitc = [&](Inst in) { gcompute.push_back(std::move(in)); };
    auto new_const = [&](int64_t v) {
        VReg d = alloc_v(t_int(), v >= 0 ? 1 : 0);
        Inst in;
        in.op = IrOp::ConstInt;
        in.imm = v;
        in.dst = d;
        in.ty = t_int();
        emitc(in);
        return d;
    };
    VReg zero = new_const(0);
    VReg one = new_const(1);
    VReg gbound = bound_v;
    if (bound_reload_slot >= 0) {
        gbound = alloc_v(t_int(), 0);
        Inst in;
        in.op = IrOp::LoadSlot;
        in.idx = Operand::slot(bound_reload_slot);
        in.dst = gbound;
        in.ty = t_int();
        emitc(in);
    }
    // 守卫里所有仿射下标都要 bound-1（coeff=±1 的 max/min 计算），
    // 在 gcompute 里只算一次，复用给全部检查——避免每个候选重复一条 sub。
    VReg gbound_m1 = alloc_v(t_int(), 0);
    {
        Inst in;
        in.op = IrOp::Bin;
        in.bop = BinKind::Sub;
        in.a = gbound;
        in.b = one;
        in.dst = gbound_m1;
        in.ty = t_int();
        emitc(in);
    }
    // inv：这条检查是否「调用间不变」（PYADAMAS_GUARD_SPEC 用的标注，默认全 0
    // = 保守；只在旧守卫路径、且能证明全部操作数只依赖透传形参槽时置 1）。
    struct Check { VReg a; VReg b; CmpKind cop; bool inv = false; };
    std::vector<Check> checks;
    if (ext) {
        // ── R2b 守卫（PYADAMAS_BCE）──────────────────────────────
        // c>0 时只需证「最大下标 < len」：最大下标在 IV=bound-1 取到，
        // 最小下标 = c*init+cst+Σoff 由 c>0、init>=0、cst>=0、off>=0 自动
        // 非负（init 是 IV 入口值，循环体内 IV>=init）。每次非负加法都做
        // 回绕检测；运行期 bound 还要先证 c*(bound-1) 不溢出。
        std::unordered_map<int, VReg> base_cache, len_cache;
        std::unordered_set<VReg> nonneg_ok;
        std::unordered_map<int64_t, VReg> consts;
        auto cst_v = [&](int64_t v) -> VReg {
            auto it = consts.find(v);
            if (it != consts.end()) return it->second;
            VReg d = new_const(v);
            consts.emplace(v, d);
            return d;
        };
        auto need_nonneg = [&](VReg v) {
            if (v == kNoReg) return;
            if (v < nv && ndefs[v] == 1 && defs[v].in &&
                defs[v].in->op == IrOp::ConstInt && defs[v].in->imm >= 0)
                return;
            if (v < fn.vreg_nonneg.size() && fn.vreg_nonneg[v]) return;
            if (!nonneg_ok.insert(v).second) return;
            checks.push_back(Check{v, zero, CmpKind::Ge});
        };
        auto add_nonneg = [&](VReg acc, VReg v) -> VReg {
            VReg r = alloc_v(t_int(), 0);
            Inst in;
            in.op = IrOp::Bin;
            in.bop = BinKind::Add;
            in.a = acc;
            in.b = v;
            in.dst = r;
            in.ty = t_int();
            emitc(in);
            checks.push_back(Check{r, v, CmpKind::Ge});  // 两项非负时的回绕检测
            return r;
        };
        auto add_cst = [&](VReg acc, int64_t c) -> VReg {
            if (c == 0) return acc;
            if (c > 0) return add_nonneg(acc, cst_v(c));
            VReg r = alloc_v(t_int(), 0);
            Inst in;
            in.op = IrOp::Bin;
            in.bop = BinKind::Add;
            in.a = acc;
            in.b = cst_v(c);
            in.dst = r;
            in.ty = t_int();
            emitc(in);
            return r;  // 非负 + 负常量不会回绕；结果可能为负，由后续比较判定
        };
        auto base_of = [&](int bs) -> VReg {
            auto it = base_cache.find(bs);
            if (it != base_cache.end()) return it->second;
            VReg base = alloc_v(fn.slot_ty[static_cast<size_t>(bs)], 0);
            Inst in;
            in.op = IrOp::LoadSlot;
            in.idx = Operand::slot(bs);
            in.dst = base;
            in.ty = fn.slot_ty[static_cast<size_t>(bs)];
            emitc(in);
            base_cache.emplace(bs, base);
            return base;
        };
        auto len_of = [&](int bs) -> VReg {
            auto it = len_cache.find(bs);
            if (it != len_cache.end()) return it->second;
            VReg len = alloc_v(t_int(), 1);
            Inst in;
            in.op = IrOp::Len;
            in.a = base_of(bs);
            in.dst = len;
            in.ty = t_int();
            emitc(in);
            len_cache.emplace(bs, len);
            return len;
        };
        const bool const_bound2 = bound_v < nv && ndefs[bound_v] == 1 &&
                                  defs[bound_v].in &&
                                  defs[bound_v].in->op == IrOp::ConstInt;
        const int64_t bval2 = const_bound2 ? defs[bound_v].in->imm : 0;
        std::set<std::tuple<int, int64_t, int64_t, std::vector<VReg>>> guard2_done;
        std::set<int64_t> big_guarded;
        for (const auto& c2 : cands2) {
            auto gk = std::make_tuple(c2.base_slot, c2.coeff, c2.cst, c2.offs);
            if (!guard2_done.insert(gk).second) continue;
            const VReg len = len_of(c2.base_slot);
            if (c2.coeff == 0) {
                // idx = cst + Σoff：逐项证非负并求和，再 0 <= idx < len。
                VReg idx = zero;
                for (VReg off : c2.offs) {
                    need_nonneg(off);
                    idx = add_nonneg(idx, off);
                }
                if (c2.cst > 0) idx = add_nonneg(idx, cst_v(c2.cst));
                else if (c2.cst < 0) idx = add_cst(idx, c2.cst);
                if (c2.cst < 0) checks.push_back(Check{idx, zero, CmpKind::Ge});
                checks.push_back(Check{idx, len, CmpKind::Lt});
                continue;
            }
            // coeff > 0：最大下标在 IV=bound-1。
            VReg high;
            if (const_bound2) {
                const __int128 p =
                    static_cast<__int128>(c2.coeff) * (bval2 - 1);
                high = cst_v(static_cast<int64_t>(p));  // 门槛里已证不溢出
            } else {
                if (big_guarded.insert(c2.coeff).second) {
                    // t = bound-1 <= INT64_MAX/coeff ⇒ coeff*t 不溢出。
                    checks.push_back(
                        Check{gbound_m1, cst_v(INT64_MAX / c2.coeff), CmpKind::Le});
                }
                high = alloc_v(t_int(), 0);
                Inst in;
                in.op = IrOp::Bin;
                in.bop = BinKind::Mul;
                in.a = gbound_m1;
                in.b = cst_v(c2.coeff);
                in.dst = high;
                in.ty = t_int();
                emitc(in);
            }
            if (iv_init_v != kNoReg) need_nonneg(iv_init_v);  // IV 入口值 >= 0
            high = add_cst(high, c2.cst);
            for (VReg off : c2.offs) {
                need_nonneg(off);
                high = add_nonneg(high, off);
            }
            checks.push_back(Check{high, len, CmpKind::Lt});
        }
        // kind 守卫：按存储基址槽的写入种类类别。全 float 写时把 kind∈{0,4}
        // 合并成一次 (kind & ~4)==0（与 backend/index.cpp 的 float 内联存储
        // 快路径同口径）；全 hk0 写仍要求 kind==0。循环体内存储都走内联
        // mov/movsd、不改 elem_kind ⇒ 入口证一次即全程成立。
        for (const auto& kv : slot_hk_mask) {
            VReg base = base_of(kv.first);
            VReg kind = alloc_v(t_int(), 0);
            {
                Inst in;
                in.op = IrOp::FieldLoad;
                in.a = base;
                in.imm = 24;
                in.fwidth = 8;
                in.dst = kind;
                in.ty = t_int();
                emitc(in);
            }
            if (kv.second == 2) {
                VReg masked = alloc_v(t_int(), 0);
                Inst in;
                in.op = IrOp::Bin;
                in.bop = BinKind::BitAnd;
                in.a = kind;
                in.b = cst_v(-5);  // ~4
                in.dst = masked;
                in.ty = t_int();
                emitc(in);
                checks.push_back(Check{masked, zero, CmpKind::Eq});
            } else {
                checks.push_back(Check{kind, zero, CmpKind::Eq});
            }
        }
    } else {
    // 旧守卫路径（默认；ext 关时走这里）。基址/长度按槽缓存：同一槽的
    // 多个仿射候选、以及 kind 守卫都会反复用同一个基址，重复 load.slot
    // 是纯冗余（nqueens 每调用 3 条；kind 守卫与长度守卫各 load 一次）。
    const bool slim = ilv_guard_slim_on();
    const bool v2 = ilv_guard_v2_on();
    // R12/V2 不做基址/长度缓存：缓存值跨检查块要用栈槽中转，单次使用时比
    // 直接重算（load.slot + 取字段）更贵；nqueens 的 3 个列表都是单次使用。
    const bool cache_dup = slim && !v2;
    std::unordered_map<int, VReg> base_cache, len_cache;
    auto base_of = [&](int bs) -> VReg {
        auto it = base_cache.find(bs);
        if (cache_dup && it != base_cache.end()) return it->second;
        VReg base = alloc_v(fn.slot_ty[static_cast<size_t>(bs)], 0);
        Inst in;
        in.op = IrOp::LoadSlot;
        in.idx = Operand::slot(bs);
        in.dst = base;
        in.ty = fn.slot_ty[static_cast<size_t>(bs)];
        emitc(in);
        if (cache_dup) base_cache.emplace(bs, base);
        return base;
    };
    auto len_of = [&](int bs) -> VReg {
        auto it = len_cache.find(bs);
        if (cache_dup && it != len_cache.end()) return it->second;
        VReg len = alloc_v(t_int(), 1);
        Inst in;
        in.op = IrOp::Len;
        in.a = base_of(bs);
        in.dst = len;
        in.ty = t_int();
        emitc(in);
        if (cache_dup) len_cache.emplace(bs, len);
        return len;
    };
    std::set<std::tuple<int, int, VReg, VReg>> guard_done;
    // off 是否为编译期常量 0：仿射分析对 a[IV] 形态给出的 off 是函数体里的
    // const 0 vreg（不是 kNoReg，也不是本守卫新建的 zero），只比对同一个
    // vreg 会让下面的便宜化失效（nqueens 的 cols[c]）。
    auto is_const_zero = [&](VReg v) {
        if (v == kNoReg || v >= nv || ndefs[v] != 1) return false;
        const IlDef& d = defs[v];
        return d.in && d.in->op == IrOp::ConstInt && d.in->imm == 0;
    };
    for (const auto& c : cands) {
        auto gk = std::make_tuple(c.base_slot, c.coeff, c.off, c.off2);
        if (!guard_done.insert(gk).second) continue;
        VReg len = len_of(c.base_slot);
        VReg off = c.off;
        if (off == kNoReg) off = zero;
        if (c.off2 != kNoReg) {
            VReg sum = alloc_v(t_int(), 0);
            Inst in;
            in.op = IrOp::Bin;
            in.bop = BinKind::Add;
            in.a = off;
            in.b = c.off2;
            in.dst = sum;
            in.ty = t_int();
            emitc(in);
            off = sum;
        }
        // off == 0 的便宜化：max = bound-1 + 0 就是 bound-1 本身，不用
        // 再发一条 add；'off >= 0' 也恒真（0 >= 0），守卫检查整条省掉。
        // R12/V2：off 是编译期常量 0 时同样成立；V2 关时保持 R11 判据。
        const bool off_is_zero = v2 ? (off == zero || is_const_zero(off))
                                    : (slim && off == zero);
        VReg max = off;
        if (c.coeff == 1 && !off_is_zero) {
            VReg bm1 = gbound_m1;
            max = alloc_v(t_int(), 0);
            Inst in;
            in.op = IrOp::Bin;
            in.bop = BinKind::Add;
            in.a = bm1;
            in.b = off;
            in.dst = max;
            in.ty = t_int();
            emitc(in);
        } else if (c.coeff == 1) {
            max = gbound_m1;
        }
        if (c.coeff == -1) {
            // idx = off - IV, IV in [0, bound-1]: max=off (IV=0), min=off-(bound-1)。
            VReg bm1 = gbound_m1;
            VReg minv = alloc_v(t_int(), 0);
            {
                Inst in; in.op = IrOp::Bin; in.bop = BinKind::Sub;
                in.a = off; in.b = bm1; in.dst = minv; in.ty = t_int();
                emitc(in);
            }
            checks.push_back(Check{minv, zero, CmpKind::Ge});  // min >= 0
            checks.push_back(Check{off, len, CmpKind::Lt});    // max < len
        } else {
            if (!off_is_zero) checks.push_back(Check{off, zero, CmpKind::Ge});  // off >= 0
            // 回绕检测：off_is_zero 时 max = bound-1，若 bound-1 < 0 则 IV 区间
            // [0,bound-1] 为空 ⇒ 版本化循环一次都不执行，克隆体里的 unchecked
            // 访问不会发生；这条检查只可能挡掉本来就不执行的循环，故整条省掉
            // （不能假设 bound-1 >= 0：守卫在 bound<=0 时放行是安全的）。
            // 前提 t_in：只有「条件成立进循环体」时 IV 区间才是 [0,bound-1]。
            // body 在条件不成立时进入（t_in=false）的循环只会在 bound<=0 时
            // 执行，此时这条检查是唯一的兜底（R11 靠它落回检查路径），不能省。
            if (!(v2 && off_is_zero && t_in))
                checks.push_back(Check{max, off, CmpKind::Ge});  // 回绕检测
            checks.push_back(Check{max, len, CmpKind::Lt});    // max < len
        }
    }
    // kind==0 守卫：存储基址的 elem_kind（偏移 24）。入口 kind0 + 循环内
    // 全是 hk0 标量存储 ⇒ kind 恒 0 ⇒ 克隆存储免 kind 检查（imm=1 快路径）。
    for (int ks : kind_slots) {
        VReg base = base_of(ks);
        VReg kind = alloc_v(t_int(), 0);
        Inst in;
        in.op = IrOp::FieldLoad;
        in.a = base;
        in.imm = 24;
        in.fwidth = 8;
        in.dst = kind;
        in.ty = t_int();
        emitc(in);
        checks.push_back(Check{kind, zero, CmpKind::Eq});
    }
    }  // if (ext) ... else（旧守卫路径）

    // ── 调用点特化分析（PYADAMAS_GUARD_SPEC，opt-in；默认关时 gspec.active 恒 0）──
    // 在插入守卫块之前做：此时循环体还是原始块，自调用点的实参定义仍在同一
    // 份 defs 表里。判据全部只依赖 IR 结构：
    //   ① 函数形状不变（shape_inert）：守卫证过的 len/kind 到调用点前不变；
    //   ② 循环体里有直接自调用点，且「不变检查」依赖的形参槽在该点按原槽
    //      透传（实参 = 同一槽的 load.slot，且全函数没有对该槽的 store）；
    //   ③ 不变检查非空 —— 不变 = 操作数只由常量 / 透传形参槽的 load.slot /
    //      它们的 len·field·算术组成。
    struct GuardSpecInfo {
        bool active = false;
        std::vector<char> check_inv;
        std::vector<int> site_blocks;
        std::vector<int> site_pos;
        int n_inv = 0;
    } gspec;
    if (clone_reqs != nullptr && self_fn >= 0 && !ext &&
        (guard_spec_on() || guard_spec_entry_on()) && shape_inert &&
        static_cast<size_t>(self_fn) < shape_inert->size() &&
        (*shape_inert)[static_cast<size_t>(self_fn)] && !checks.empty()) {
        std::unordered_map<int, int> param_of_slot;
        for (size_t p = 0; p < fn.params.size(); ++p)
            if (fn.params[p].slot >= 0)
                param_of_slot[fn.params[p].slot] = static_cast<int>(p);
        std::unordered_set<int> stored_slots;
        for (const auto& bb : fn.blocks)
            for (const auto& in : bb.insts)
                if (in.op == IrOp::StoreSlot && in.idx >= 0) stored_slots.insert(in.idx);
        const size_t np = fn.params.size();
        // ① 第一个自调用点决定「哪些形参按原槽透传」。
        std::vector<char> passthru(np, 0);
        int fb = -1, fp = -1;
        for (int b = 0; b < nb && fb < 0; ++b) {
            if (!in_loop(b)) continue;
            const auto& insts = fn.blocks[static_cast<size_t>(b)].insts;
            for (size_t k = 0; k < insts.size(); ++k) {
                const Inst& in = insts[k];
                if (in.op != IrOp::CallDirect || in.idx != self_fn) continue;
                if (in.args.size() != np) continue;
                fb = b;
                fp = static_cast<int>(k);
                break;
            }
        }
        if (fb >= 0) {
            const Inst& site = fn.blocks[static_cast<size_t>(fb)]
                                   .insts[static_cast<size_t>(fp)];
            for (size_t p = 0; p < np; ++p) {
                const int s = fn.params[p].slot;
                const VReg av = site.args[p];
                if (s < 0 || av == kNoReg || av >= nv || ndefs[av] != 1) continue;
                const IlDef& d = defs[av];
                if (d.in && d.in->op == IrOp::LoadSlot && d.in->idx == s &&
                    !stored_slots.contains(s))
                    passthru[p] = 1;
            }
            // ② gcompute 里新建的 vreg 也要能找到定义。
            std::unordered_map<VReg, int> gidx;
            for (int i = 0; i < static_cast<int>(gcompute.size()); ++i) {
                const Inst& gi = gcompute[static_cast<size_t>(i)];
                if (gi.dst != kNoReg && gi.dst >= nv) gidx.emplace(gi.dst, i);
            }
            auto def_inst = [&](VReg v) -> const Inst* {
                if (v == kNoReg) return nullptr;
                if (v >= nv) {
                    auto it = gidx.find(v);
                    return it == gidx.end() ? nullptr : &gcompute[static_cast<size_t>(it->second)];
                }
                if (v >= ndefs.size() || ndefs[v] != 1 || !defs[v].in) return nullptr;
                return defs[v].in;
            };
            std::vector<signed char> memo(fn.vreg_ty.size(), -1);
            std::function<bool(VReg)> inv = [&](VReg v) -> bool {
                if (v == kNoReg) return false;
                if (v < memo.size() && memo[v] >= 0) return memo[v] == 1;
                bool r = false;
                if (const Inst* d = def_inst(v)) {
                    switch (d->op) {
                        case IrOp::ConstInt:
                        case IrOp::ConstFloat:
                            r = true;
                            break;
                        case IrOp::LoadSlot: {
                            auto it = param_of_slot.find(d->idx);
                            r = it != param_of_slot.end() &&
                                passthru[static_cast<size_t>(it->second)] &&
                                !stored_slots.contains(d->idx);
                            break;
                        }
                        case IrOp::Len:
                        case IrOp::FieldLoad:
                            r = inv(d->a);
                            break;
                        case IrOp::Bin:
                            r = inv(d->a) && inv(d->b);
                            break;
                        case IrOp::Un:
                            r = inv(d->a);
                            break;
                        default:
                            break;
                    }
                }
                if (v < memo.size()) memo[v] = r ? 1 : 0;
                return r;
            };
            gspec.check_inv.assign(checks.size(), 0);
            for (size_t i = 0; i < checks.size(); ++i) {
                gspec.check_inv[i] =
                    (inv(checks[i].a) && inv(checks[i].b)) ? 1 : 0;
                gspec.n_inv += gspec.check_inv[i];
            }
            if (gspec.n_inv > 0) {
                // ③ 不变检查依赖的形参槽：所有候选调用点都要按原槽透传。
                std::unordered_set<int> need_slots;
                std::function<void(VReg)> walk = [&](VReg v) {
                    const Inst* d = def_inst(v);
                    if (!d) return;
                    if (d->op == IrOp::LoadSlot) {
                        need_slots.insert(d->idx);
                        return;
                    }
                    walk(d->a);
                    walk(d->b);
                };
                for (size_t i = 0; i < checks.size(); ++i)
                    if (gspec.check_inv[i]) {
                        walk(checks[i].a);
                        walk(checks[i].b);
                    }
                for (int b = 0; b < nb; ++b) {
                    if (!in_loop(b)) continue;
                    const auto& insts = fn.blocks[static_cast<size_t>(b)].insts;
                    for (size_t k = 0; k < insts.size(); ++k) {
                        const Inst& in = insts[k];
                        if (in.op != IrOp::CallDirect || in.idx != self_fn) continue;
                        if (in.args.size() != np) continue;
                        bool ok = true;
                        for (size_t p = 0; p < np && ok; ++p) {
                            const int s = fn.params[p].slot;
                            if (s < 0 || !need_slots.contains(s)) continue;
                            const VReg av = in.args[p];
                            ok = av != kNoReg && av < nv && ndefs[av] == 1 &&
                                 defs[av].in && defs[av].in->op == IrOp::LoadSlot &&
                                 defs[av].in->idx == s && !stored_slots.contains(s);
                        }
                        if (!ok) continue;
                        gspec.site_blocks.push_back(b);
                        gspec.site_pos.push_back(static_cast<int>(k));
                    }
                }
                gspec.active = !gspec.site_blocks.empty();
            }
        }
    }

    const int n_checks = static_cast<int>(checks.size());
    const int shift = 1 + n_checks + n_clones;
    const int guard_idx = insert_pos;
    const int check_base = insert_pos + 1;
    const int clone_base = insert_pos + 1 + n_checks;
    std::unordered_map<int, int> block_map;
    for (size_t k = 0; k < body_sorted.size(); ++k)
        block_map[body_sorted[k]] = clone_base + static_cast<int>(k);
    auto bump = [&](int t) { return t >= insert_pos ? t + shift : t; };

    // 计算块尾跳第一个检查块。
    {
        Inst j;
        j.op = IrOp::Jump;
        j.target = check_base;
        gcompute.push_back(std::move(j));
    }
    std::vector<Block> gblocks;
    {
        Block gb;
        gb.name = "ilv.guard";
        gb.insts = std::move(gcompute);
        gblocks.push_back(std::move(gb));
    }
    for (int i = 0; i < n_checks; ++i) {
        Block cb;
        cb.name = "ilv.chk";
        VReg cv = alloc_v(t_bool(), 0);
        Inst cm;
        cm.op = IrOp::Cmp;
        cm.cop = checks[static_cast<size_t>(i)].cop;
        cm.a = checks[static_cast<size_t>(i)].a;
        cm.b = checks[static_cast<size_t>(i)].b;
        cm.dst = cv;
        cm.ty = t_bool();
        cb.insts.push_back(std::move(cm));
        Inst brn;
        brn.op = IrOp::Branch;
        brn.a = cv;
        brn.target = (i + 1 < n_checks) ? check_base + i + 1 : block_map[h];
        brn.target2 = h;
        cb.insts.push_back(std::move(brn));
        gblocks.push_back(std::move(cb));
    }

    // ── 克隆循环体（纯复制 + 候选翻 unchecked，无外提/重定向） ──
    std::vector<Block> clones;
    for (int b : body_sorted) {
        Block cb;
        cb.name = "ilv." + fn.blocks[static_cast<size_t>(b)].name;
        const auto& insts = fn.blocks[static_cast<size_t>(b)].insts;
        for (size_t k = 0; k < insts.size(); ++k) {
            Inst out = insts[k];
            out.id = 0;  // 新指令重新分配 id
            out.a = remap_v(out.a);
            out.b = remap_v(out.b);
            out.c = remap_v(out.c);
            for (VReg& r : out.args) r = remap_v(r);
            if (out.dst != kNoReg && out.dst < nv) out.dst = vmap[out.dst];
            uint64_t key = (static_cast<uint64_t>(static_cast<uint32_t>(b)) << 32) |
                           static_cast<uint32_t>(k);
            if (cand_keys.contains(key)) {
                if (out.op == IrOp::IndexLoad) out.op = IrOp::IndexLoadUnchecked;
                else if (out.op == IrOp::IndexStore) {
                    out.op = IrOp::IndexStoreUnchecked;
                    out.imm = 1;  // kind0 已证（守卫），走纯 mov 快路径
                }
            } else if (out.op == IrOp::IndexStoreUnchecked) {
                out.imm = 1;  // 降级器已证下标；kind0 由本轮守卫补证
            }
            if (out.op == IrOp::Jump) {
                auto m = block_map.find(out.target);
                out.target = m != block_map.end() ? m->second : bump(out.target);
            } else if (out.op == IrOp::Branch) {
                auto m = block_map.find(out.target);
                out.target = m != block_map.end() ? m->second : bump(out.target);
                auto m2 = block_map.find(out.target2);
                out.target2 = m2 != block_map.end() ? m2->second : bump(out.target2);
            }
            cb.insts.push_back(std::move(out));
        }
        clones.push_back(std::move(cb));
    }

    // ── 原块目标平移（>= insert_pos 的块整体后移 shift 格） ──
    for (auto& blk : fn.blocks) {
        if (blk.insts.empty()) continue;
        Inst& last = blk.insts.back();
        if (last.op == IrOp::Jump) {
            last.target = bump(last.target);
        } else if (last.op == IrOp::Branch) {
            last.target = bump(last.target);
            last.target2 = bump(last.target2);
        }
    }
    // ── 循环外前驱改指守卫 ──
    // 注意：此时块还没插入，前驱仍在**原下标** b（bump 只用于目标引用，
    // 不用于块位置——用平移后的下标会越界，实测 fannkuch 编译期 SEGV）。
    // h < insert_pos，目标 h 不受平移影响。
    for (int b : outside) {
        auto& insts = fn.blocks[static_cast<size_t>(b)].insts;
        bool redirected = false;
        if (!insts.empty()) {
            Inst& last = insts.back();
            if (last.op == IrOp::Jump && last.target == h) {
                last.target = guard_idx;
                redirected = true;
            } else if (last.op == IrOp::Branch) {
                if (last.target == h) { last.target = guard_idx; redirected = true; }
                if (last.target2 == h) { last.target2 = guard_idx; redirected = true; }
            }
        }
        if (!redirected && !fn.blocks[static_cast<size_t>(b)].terminated() && b + 1 == h) {
            Inst j;
            j.op = IrOp::Jump;
            j.target = guard_idx;
            insts.push_back(std::move(j));
        }
    }

    fn.blocks.insert(fn.blocks.begin() + insert_pos,
                     std::make_move_iterator(gblocks.begin()),
                     std::make_move_iterator(gblocks.end()));
    fn.blocks.insert(fn.blocks.begin() + clone_base,
                     std::make_move_iterator(clones.begin()),
                     std::make_move_iterator(clones.end()));
    // R12：原循环体现在只从守卫失败边进入 = 回退冷路径（见 Block::cold）。
    for (int b : body_sorted) fn.blocks[static_cast<size_t>(b)].cold = true;
        fn.rebuild_use_def();
        // ── 生成守卫特化克隆体（PYADAMAS_GUARD_SPEC）──────────────────────
        // 克隆体 = 本函数逐指令复制，删掉「不变检查」块，检查链的成功边改指下
        // 一条保留的检查（全删则直落版本化循环）。死掉的计算由收尾 DCE 清掉，
        // 因此这里不需要依赖分析。克隆体是普通函数：序言/帧/EH/调用约定全走
        // 既有路径；只有本函数里「已证」的自调用点会改调它（驱动在 append 之后
        // 回填下标）。
        if (gspec.active && clone_reqs != nullptr) {
            if (guard_spec_entry_on()) {
                // ── 守卫第二入口（PYADAMAS_GUARD_SPEC_ENTRY）──────────────
                // 与 R16 克隆体的区别：热循环体只保留一份。第二入口 = 后端
                // 发射的 prologue 副本 + 「入口→守卫」前导区的逐块重放 +
                // 精简守卫（保留检查所需计算 + 保留检查链），随后落入既有
                // 版本化循环体。
                // 前导区（循环预置、基准情形 return、IV 初值等）必须重放：
                // 版本化循环体读的是它的槽/vreg 状态。重放块沿用**原 vreg**
                // —— 后端对「同一 vreg 多次定义」给全函数独占槽（regalloc.cpp
                // 的 def_count > 1 分支），两个入口写同一位置，共享的循环体
                // 读到的值一致；前导区里已算过的值也不用再进精简守卫。
                const int nb2 = static_cast<int>(fn.blocks.size());
                std::vector<int> kept;
                for (int i = 0; i < n_checks; ++i)
                    if (!gspec.check_inv[static_cast<size_t>(i)]) kept.push_back(i);
                bool ok = true;
                // ① 前导区 = 从入口可达、且不经过守卫的全部块（守卫是进入
                //    循环的唯一入口：循环外前驱已改指守卫）。
                std::vector<int> region;
                {
                    std::vector<char> seen(static_cast<size_t>(nb2), 0);
                    std::vector<int> work{0};
                    seen[0] = 1;
                    while (!work.empty() && ok) {
                        const int b = work.back();
                        work.pop_back();
                        region.push_back(b);
                        const Block& blk = fn.blocks[static_cast<size_t>(b)];
                        if (!blk.terminated()) { ok = false; break; }
                        const Inst& t = blk.insts.back();
                        if (t.op != IrOp::Jump && t.op != IrOp::Branch) continue;
                        const int tg[2] = {t.target, t.op == IrOp::Branch ? t.target2 : -1};
                        for (int sb : tg) {
                            if (sb < 0) continue;
                            if (sb >= nb2) { ok = false; break; }
                            if (sb == guard_idx) continue;
                            if (seen[static_cast<size_t>(sb)]) continue;
                            seen[static_cast<size_t>(sb)] = 1;
                            work.push_back(sb);
                        }
                    }
                    std::sort(region.begin(), region.end());
                    size_t ninst = 0;
                    for (int b : region)
                        ninst += fn.blocks[static_cast<size_t>(b)].insts.size();
                    // 前导区太大就不做（代码体积/收益比失控）。
                    if (region.empty() || ninst > 400) ok = false;
                }
                std::unordered_map<int, int> rpos;  // 原块号 → region 内位置
                for (size_t k = 0; k < region.size(); ++k)
                    rpos[region[k]] = static_cast<int>(k);
                const int rbase = nb2;
                const int nregion = static_cast<int>(region.size());
                // kept 为空时整段守卫（含计算块）都不需要，直接进版本化循环体。
                const int guard_target = kept.empty() ? block_map[h] : rbase + nregion;
                std::vector<Block> alt;
                // ② 前导区逐块重放：指令逐字节复制（沿用原 vreg），只把
                //    块目标重定向到副本；指向守卫的边改指精简守卫入口。
                for (int k = 0; k < nregion && ok; ++k) {
                    const Block& src =
                        fn.blocks[static_cast<size_t>(region[static_cast<size_t>(k)])];
                    Block nbk;
                    nbk.name = "ilv.alt." + src.name;
                    for (const Inst& in : src.insts) {
                        Inst out = in;
                        out.id = 0;
                        if (out.op == IrOp::Jump || out.op == IrOp::Branch) {
                            auto fix = [&](int& t) {
                                if (t == guard_idx) { t = guard_target; return true; }
                                auto it = rpos.find(t);
                                if (it == rpos.end()) return false;
                                t = rbase + it->second;
                                return true;
                            };
                            if (!fix(out.target)) { ok = false; break; }
                            if (out.op == IrOp::Branch && !fix(out.target2)) { ok = false; break; }
                        }
                        nbk.insts.push_back(std::move(out));
                    }
                    if (!ok) break;
                    alt.push_back(std::move(nbk));
                }
                // ③ 精简守卫：保留检查操作数的定义闭包；前导区已重放的定义
                //    直接可用，其余只允许来自守卫计算块（纯取值指令）。
                std::vector<Inst> altg;
                if (ok && !kept.empty()) {
                    std::unordered_map<VReg, std::pair<int, int>> defpos;
                    std::unordered_set<VReg> multi;
                    for (int b = 0; b < nb2; ++b) {
                        const auto& ins_b = fn.blocks[static_cast<size_t>(b)].insts;
                        for (int k = 0; k < static_cast<int>(ins_b.size()); ++k) {
                            const VReg d = ins_b[static_cast<size_t>(k)].dst;
                            if (d == kNoReg) continue;
                            if (!defpos.emplace(d, std::make_pair(b, k)).second)
                                multi.insert(d);
                        }
                    }
                    std::unordered_set<VReg> need;
                    std::vector<VReg> work;
                    auto push = [&](VReg v) {
                        if (v == kNoReg || need.contains(v)) return;
                        need.insert(v);
                        work.push_back(v);
                    };
                    for (int i : kept) {
                        push(checks[static_cast<size_t>(i)].a);
                        push(checks[static_cast<size_t>(i)].b);
                    }
                    while (!work.empty() && ok) {
                        const VReg v = work.back();
                        work.pop_back();
                        auto it = defpos.find(v);
                        if (it == defpos.end() || multi.contains(v)) { ok = false; break; }
                        const int db = it->second.first;
                        if (rpos.contains(db)) continue;   // 前导区已重放
                        if (db != guard_idx) { ok = false; break; }
                        const Inst& d = fn.blocks[static_cast<size_t>(db)]
                                            .insts[static_cast<size_t>(it->second.second)];
                        if (!alt_copyable(d)) { ok = false; break; }
                        push(d.a);
                        push(d.b);
                        push(d.c);
                        for (VReg r : d.args) push(r);
                    }
                    if (ok) {
                        for (const Inst& d : fn.blocks[static_cast<size_t>(guard_idx)].insts) {
                            if (d.dst == kNoReg || !need.contains(d.dst)) continue;
                            Inst out = d;
                            out.id = 0;
                            altg.push_back(std::move(out));
                        }
                    }
                }
                // ④ 组装：前导区副本 + [精简守卫块 + 保留检查链]。
                if (ok) {
                    const int gidx = rbase + nregion;
                    if (!kept.empty()) {
                        Block gb;
                        gb.name = "ilv.altguard";
                        gb.insts = std::move(altg);
                        Inst j;
                        j.op = IrOp::Jump;
                        j.target = gidx + 1;
                        gb.insts.push_back(std::move(j));
                        alt.push_back(std::move(gb));
                        for (size_t jj = 0; jj < kept.size(); ++jj) {
                            const auto& ck = checks[static_cast<size_t>(kept[jj])];
                            Block cb;
                            cb.name = "ilv.altchk";
                            const VReg cv = alloc_v(t_bool(), 0);
                            Inst cm;
                            cm.op = IrOp::Cmp;
                            cm.cop = ck.cop;
                            cm.a = ck.a;
                            cm.b = ck.b;
                            cm.dst = cv;
                            cm.ty = t_bool();
                            cb.insts.push_back(std::move(cm));
                            Inst brn;
                            brn.op = IrOp::Branch;
                            brn.a = cv;
                            brn.target = (jj + 1 < kept.size())
                                            ? gidx + 1 + static_cast<int>(jj) + 1
                                            : block_map[h];
                            brn.target2 = h;
                            cb.insts.push_back(std::move(brn));
                            alt.push_back(std::move(cb));
                        }
                    }
                    const size_t base = fn.blocks.size();
                    for (auto& bb : alt) fn.blocks.push_back(std::move(bb));
                    fn.rebuild_use_def();
                    fn.alt_entry_block = fn.blocks[base].id;
                    // 版本化循环体（热副本）里已证的自调用点改调第二入口。
                    for (size_t i = 0; i < gspec.site_blocks.size(); ++i) {
                        const int clb = block_map[static_cast<size_t>(gspec.site_blocks[i])];
                        if (clb < 0 || clb >= static_cast<int>(fn.blocks.size())) continue;
                        const int pos = gspec.site_pos[i];
                        auto& insts = fn.blocks[static_cast<size_t>(clb)].insts;
                        if (pos < 0 || pos >= static_cast<int>(insts.size())) continue;
                        Inst& in = insts[static_cast<size_t>(pos)];
                        if (in.op == IrOp::CallDirect && in.idx == self_fn) in.imm = 1;
                    }
                }
            } else {
            const int nb2 = static_cast<int>(fn.blocks.size());
            std::vector<char> removed(static_cast<size_t>(nb2), 0);
            for (int i = 0; i < n_checks; ++i)
                if (gspec.check_inv[static_cast<size_t>(i)])
                    removed[static_cast<size_t>(check_base + i)] = 1;
            std::vector<int> redirect(static_cast<size_t>(nb2), -1);
            for (int i = 0; i < n_checks; ++i) {
                if (!gspec.check_inv[static_cast<size_t>(i)]) continue;
                int nxt = block_map[h];
                for (int j = i + 1; j < n_checks; ++j)
                    if (!gspec.check_inv[static_cast<size_t>(j)]) {
                        nxt = check_base + j;
                        break;
                    }
                redirect[static_cast<size_t>(check_base + i)] = nxt;
            }
            std::unique_ptr<IRFunction> cl(new IRFunction(fn));
            std::vector<int> newidx(static_cast<size_t>(nb2), -1);
            std::vector<Block> nbs;
            nbs.reserve(static_cast<size_t>(nb2));
            for (int b = 0; b < nb2; ++b) {
                if (removed[static_cast<size_t>(b)]) continue;
                newidx[static_cast<size_t>(b)] = static_cast<int>(nbs.size());
                nbs.push_back(std::move(cl->blocks[static_cast<size_t>(b)]));
            }
            for (auto& blk : nbs) {
                if (blk.insts.empty()) continue;
                Inst& last = blk.insts.back();
                auto fix = [&](int& t) {
                    if (t < 0 || t >= nb2) return;
                    if (removed[static_cast<size_t>(t)]) {
                        const int r = redirect[static_cast<size_t>(t)];
                        t = (r >= 0 && newidx[static_cast<size_t>(r)] >= 0)
                                ? newidx[static_cast<size_t>(r)]
                                : -1;
                    } else {
                        t = newidx[static_cast<size_t>(t)];
                    }
                };
                if (last.op == IrOp::Jump) {
                    fix(last.target);
                } else if (last.op == IrOp::Branch) {
                    fix(last.target);
                    fix(last.target2);
                }
            }
            cl->blocks = std::move(nbs);
            cl->name = fn.name + "$ng";  // 显示名口径与原名一致（debug_display_name 在 '$' 处截断）
            cl->can_inline = false;
            cl->rebuild_use_def();
            GuardCloneReq req;
            req.src = &fn;
            req.self_idx = self_fn;
            for (size_t i = 0; i < gspec.site_blocks.size(); ++i) {
                const int clb = block_map[static_cast<size_t>(gspec.site_blocks[i])];
                req.sites.emplace_back(fn.blocks[static_cast<size_t>(clb)].id,
                                       gspec.site_pos[i]);
            }
            req.fn = std::move(cl);
            clone_reqs->push_back(std::move(req));
            }
        }
        return true;
}

}  // namespace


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
