// backend/vect_planner.cpp —— 见 docs/vect-planner-design.md
#include <charconv>
#include "backend/vect_planner.h"

#include <algorithm>
#include <climits>
#include <cstring>
#include <functional>
#include <unordered_map>
#include <vector>

#include "backend/impl.h"   // 只为 AsmGen::op_imm / op_reg / mreg_operand 这些静态工厂
#include "backend/vect_hoist.h"   // 守卫 setup 的编译期提升（PYADAMAS_VECT_HOIST）

namespace pyadamas {
namespace {

// 正 2 的幂 → m（除数 == 2^m，0 <= m <= 62）；其余（<= 0、非幂、负数）→ -1。
int pow2_shift_i64(int64_t d) {
    if (d < 1) return -1;
    if ((d & (d - 1)) != 0) return -1;
    int m = 0;
    while ((d >> m) != 1) ++m;
    return m;
}

// double 的位模式（从 backend/vect_jvec.cpp 的匿名命名空间原样搬来，
// 与 backend/vect.cpp 的同名 helper 同口径）。
uint64_t jvec_f64_bits(double x) {
    uint64_t u;
    std::memcpy(&u, &x, 8);
    return u;
}

// 守卫上界/区间端点的求值结果（PYADAMAS_VECT_GUARD_OPT）：寄存器结果、编译期
// 常量（折叠后的上界 / coef==0 且无 inv 的不变量下标）、或「必跳标量尾」。
// 只有常量那一档能省掉「movq $imm + cmpq」里的 movq（改成 cmpq $imm 直接比）。
struct VGuardVal {
    enum class Kind : uint8_t { kReg, kConst, kBail };
    Kind kind = Kind::kReg;
    MReg reg = kMRegNone;
    int64_t imm = 0;
};

}  // namespace

bool VectPlanner::vect_div_pow2(VReg b, int* sh) const {
    if (b == kNoReg || sh == nullptr) return false;
    const Inst* def = nullptr;
    for (int hop = 0; hop < 8 && b != kNoReg; ++hop) {
        def = val_.simd_def(b);
        if (def == nullptr) return false;
        if (def->op == IrOp::ConstInt) break;
        if (def->op != IrOp::Mov) return false;
        b = def->a;
    }
    if (def == nullptr || def->op != IrOp::ConstInt) return false;
    const int m = pow2_shift_i64(def->imm);
    if (m < 0 || m > 62) return false;
    *sh = m;
    return true;
}

void VectPlanner::vect_intdiv2(MReg rd, MReg tmp, bool is_mod, int sh) {
    if (sh <= 0) {
        // m == 0：x // 1 == x（rd 已经是 x，什么都不发）；x % 1 == 0。
        if (is_mod) emit_.emit2(MOp::kPxor, mreg_operand(rd), mreg_operand(rd));
        return;
    }
    if (is_mod) {
        // x % 2^m = x & (2^m - 1)：左移把高 m 位推出去，再逻辑右移回来。
        emit_.emit_imm(MOp::kPsllq, 64 - sh, mreg_operand(rd));
        emit_.emit_imm(MOp::kPsrlq, 64 - sh, mreg_operand(rd));
        return;
    }
    // floor：sign = (x >> 31 每 dword 取符号) → pshufd 复制到 64 位 lane →
    // 左移 (64-m) 得到「高 m 位全 1 或 0」→ 与 (x 逻辑右移 m) 相或。
    emit_.emit2(MOp::kMovapd, mreg_operand(rd), mreg_operand(tmp));
    emit_.emit_imm(MOp::kPsrad, 31, mreg_operand(tmp));
    {
        MInstr ins;                          // pshufd 本 GAS 只认三操作数写法
        ins.op = MOp::kPshufd;
        ins.ops.push_back(AsmGen::op_imm(0xF5));
        ins.ops.push_back(AsmGen::op_reg(tmp));
        ins.ops.push_back(AsmGen::op_reg(tmp));
        emit_.emit_instr(std::move(ins));
    }
    emit_.emit_imm(MOp::kPsllq, 64 - sh, mreg_operand(tmp));
    emit_.emit_imm(MOp::kPsrlq, sh, mreg_operand(rd));
    emit_.line("por " + std::string(mreg_name(tmp)) + ", " + std::string(mreg_name(rd)));
}

void VectPlanner::vect_affine_kinit(MReg k, MReg jreg, int64_t coef) {
    emit_.emit2(MOp::kMovq, mreg_operand(jreg), mreg_operand(k));
    emit_.emit_imm(MOp::kImulq, coef * 8, mreg_operand(k));
}

void VectPlanner::vect_affine_step(MReg k, int64_t coef) {
    emit_.emit_imm(MOp::kAddq, coef * 16, mreg_operand(k));
}

void VectPlanner::vect_affine_load(MReg base, MReg j, MReg k, int64_t coef, int64_t off,
                                   MReg dst, MReg scratch) {
    if (coef == 0) {
        // 循环内不变的下标元素（b[i*7+1] / b[3]）：每个 lane 读同一个元素 →
        // 一次 movsd 装载、movlhps 把低 lane 复制到高 lane 变成 [v, v]。
        emit_.emit2(MOp::kMovsd, AsmGen::op_mem(base, off * 8), mreg_operand(dst));
        emit_.emit2(MOp::kMovlhps, mreg_operand(dst), mreg_operand(dst));
        return;
    }
    if (coef == 1) {
        emit_.emit2(MOp::kMovupd, AsmGen::op_mem(base, j, 8, off * 8), mreg_operand(dst));
        return;
    }
    emit_.emit2(MOp::kMovsd, AsmGen::op_mem(base, k, 1, off * 8), mreg_operand(dst));
    emit_.emit2(MOp::kMovsd, AsmGen::op_mem(base, k, 1, (off + coef) * 8), mreg_operand(scratch));
    emit_.emit2(MOp::kUnpcklpd, mreg_operand(scratch), mreg_operand(dst));
}


// 别名 / 跨 lane 依赖分析（阶段 B5 阶段 4）：2-lane 向量循环把相邻两轮迭代
// （lane0 = j、lane1 = j+1）合进一次迭代，每条指令对两个 lane 同时执行。
// 与标量语义的差别只可能来自「同一地址被不同 lane 访问」，所以按
// (list, coef) 分组证明跨 lane 无依赖；证明不了就返回 false（整段标量）。
// 判据全是 IR 结构（coef/偏移/指令位置），没有基准特化。细节见逐条注释。
bool VectPlanner::Loop::vect_alias_plan() {
    // ── 别名 / 跨 lane 依赖分析（阶段 B5 阶段 4）──────────────────────────
    // 2-lane 向量循环把相邻两轮迭代（lane0 = j、lane1 = j+1）合进一次迭代，
    // 每条指令对两个 lane 同时执行。与标量语义的差别只可能来自「同一地址被
    // 不同 lane 访问」，因此按 (list, coef) 分组证明跨 lane 无依赖：
    //   同组（coef 相同）：偏移集合直接判：
    //     * off_w == off_r + coef（lane0 写 = lane1 读）→ 只有「写指令在读
    //       指令之后」才安全（否则 lane1 读到新值、标量读到旧值）→ 拒绝；
    //     * off_w + coef == off_r（lane1 写 = lane0 读）→ 只有「写指令在读
    //       指令之前」才安全 → 否则拒绝；
    //   异组（coef 不同）：入口发一次运行期「地址区间不相交」守卫
    //     [inv + coef*j + off_min, inv + coef*(n-1) + off_max]，失败跳标量尾。
    //     区间不相交 ⇒ 所有 lane 的地址都不同 ⇒ 上面两种碰撞都不存在。
    // 纯写 list（无任何读）没有跨 lane 依赖；写写只在 coef==0 时可能同址，
    // 而 coef==0 的写只允许「重复地址累加」形态（已在角色阶段单独校验）。
    // 累加写的配对 (load, store) 是刻意保留的同址读写（有序合并），跳过位置检查。
    for (const std::string& lk : lists) {
        const std::vector<int>& ix = by_list[lk];
        struct Grp {
            int64_t coef = 0;
            VReg inv = kNoReg;
            std::vector<int64_t> wo, ro;
            std::vector<int> wpos, rpos;
        };
        std::vector<Grp> gs;
        for (int ai : ix) {
            const Access& a = accesses[static_cast<size_t>(ai)];
            Grp* g = nullptr;
            for (Grp& x : gs)
                if (x.coef == a.coef && x.inv == a.inv) { g = &x; break; }
            if (g == nullptr) {
                gs.push_back(Grp{a.coef, a.inv, {}, {}, {}, {}});
                g = &gs.back();
            }
            if (a.write) { g->wo.push_back(a.off); g->wpos.push_back(a.pos); }
            else { g->ro.push_back(a.off); g->rpos.push_back(a.pos); }
        }
        bool has_r = false, has_w = false;
        for (const Grp& g : gs) {
            if (!g.ro.empty()) has_r = true;
            if (!g.wo.empty()) has_w = true;
        }
        if (!has_r) {
            // 纯写 list：多个跨步时写与写也可能跨 lane 撞车，证起来不值当 → 拒绝。
            if (gs.size() > 1) return false;
            continue;
        }
        if (!has_w) continue;
        // 同一 coef 内不同 inv：按旧规则用入口判等守卫归一到代表（证不出相等
        // 则整段标量 —— 守卫失败跳标量尾）。这一步与旧实现逐字对应，保证已能
        // 向量化的循环（如 matmul 的 c[i*N+j] += ...）产物不变。
        {
            std::vector<Grp> merged;
            for (Grp& g : gs) {
                Grp* hit = nullptr;
                for (Grp& m : merged)
                    if (m.coef == g.coef) { hit = &m; break; }
                if (hit == nullptr) { merged.push_back(g); continue; }
                if (g.inv != hit->inv) {
                    VReg rep = hit->inv;
                    bool seen = false;
                    for (const AffEq& pr : inv_eq)
                        if ((pr.x == rep && pr.y == g.inv) ||
                            (pr.x == g.inv && pr.y == rep)) seen = true;
                    if (!seen) {
                        AffEq eq;
                        eq.x = rep; eq.y = g.inv;
                        if (rep != kNoReg) eq.xm = list_base_mop(rep);
                        if (g.inv != kNoReg) eq.ym = list_base_mop(g.inv);
                        inv_eq.push_back(eq);
                    }
                    for (int ai : by_list[lk]) {
                        Access& a = accesses[static_cast<size_t>(ai)];
                        if (a.coef == g.coef && a.inv == g.inv) a.inv = rep;
                    }
                }
                hit->wo.insert(hit->wo.end(), g.wo.begin(), g.wo.end());
                hit->wpos.insert(hit->wpos.end(), g.wpos.begin(), g.wpos.end());
                hit->ro.insert(hit->ro.end(), g.ro.begin(), g.ro.end());
                hit->rpos.insert(hit->rpos.end(), g.rpos.begin(), g.rpos.end());
            }
            gs = std::move(merged);
        }
        auto is_acc_pair = [&](int rpos, int wpos) {
            for (const VAccStore& as : acc_stores)
                if (as.store_pos == wpos && as.load_pos == rpos) return true;
            return false;
        };
        for (const Grp& g : gs) {
            for (size_t wi = 0; wi < g.wo.size(); ++wi) {
                for (size_t ri = 0; ri < g.ro.size(); ++ri) {
                    const int64_t w = g.wo[wi], r = g.ro[ri];
                    const int p = g.wpos[wi], q = g.rpos[ri];
                    if (is_acc_pair(q, p)) continue;
                    if (w == r + g.coef && p > q) return false;
                    if (w + g.coef == r && p < q) return false;
                }
            }
        }
        if (gs.size() == 1) continue;
        for (const Grp& gw : gs) {
            for (const Grp& gr : gs) {
                if (gw.coef == gr.coef) continue;
                if (gw.wo.empty() || gr.ro.empty()) continue;
                VDisjointGuard dg;
                dg.w.key = lk; dg.w.inv = gw.inv; dg.w.coef = gw.coef;
                if (gw.inv != kNoReg) dg.w.inv_src = list_base_mop(gw.inv);
                dg.r.key = lk; dg.r.inv = gr.inv; dg.r.coef = gr.coef;
                if (gr.inv != kNoReg) dg.r.inv_src = list_base_mop(gr.inv);
                dg.wmin = *std::min_element(gw.wo.begin(), gw.wo.end());
                dg.wmax = *std::max_element(gw.wo.begin(), gw.wo.end());
                dg.rmin = *std::min_element(gr.ro.begin(), gr.ro.end());
                dg.rmax = *std::max_element(gr.ro.begin(), gr.ro.end());
                dj_guards.push_back(dg);
            }
        }
    }
    return true;
}
// ── 守卫 prologue 值缓存（R8，PYADAMAS_VECT_GUARD_PROV）───────────────
// 见 vect_planner.h 的 VGuardProv。只在「守卫 + setup」直线段内使用：同一
// 入口可读内存操作数（槽/全局）只装一次，后续守卫/基址发射点直接复用寄存器。
// 判据只有「操作数是不是内存操作数」+ 容量，没有基准名/循环形状特判。
bool VectPlanner::prov_reg(VGuardProv& P, const MOperand& src, MReg* out) {
    if (!P.on) return false;
    // 寄存器操作数本来就不花装载（直接当操作数用），缓存它没有收益。
    if (src.kind != MOperandKind::Mem) return false;
    const MReg hit = P.find(src.text);
    if (hit != kMRegNone) { *out = hit; return true; }
    if (P.n >= VGuardProv::kCap) return false;
    MReg r = P.pool[P.n];
    if (r == kMRegNone) return false;
    emit_.emit2(MOp::kMovq, src, mreg_operand(r));
    P.key[P.n] = src.text;
    P.reg[P.n] = r;
    ++P.n;
    *out = r;
    return true;
}
VGuardProv VectPlanner::make_prov() const {
    VGuardProv P;
    if (!vect_guard_prov_on() || target_abi().n_scratch < 4) return P;
    P.on = true;
    P.pool[0] = mreg_from_name(target_abi().scratch[2]);
    P.pool[1] = mreg_from_name(target_abi().scratch[3]);
    return P;
}
MReg VectPlanner::prov_load(VGuardProv& P, const MOperand& src, MReg dflt) {
    MReg r = kMRegNone;
    if (prov_reg(P, src, &r)) return r;
    emit_.emit2(MOp::kMovq, src, mreg_operand(dflt));
    return dflt;
}
// 跨组（不同 coef）地址区间不相交守卫（阶段 B5 阶段 4）。
// 入口 kind 守卫（从 try_loop 搬出，发射序列不变）：每 list 一次，要求
// elem_kind 在入口就证明是「非堆 8 字节元素」（kind&~4==0）—— 向量路径不做
// 逐元素检查，类型/kind 必须在入口一次证完；kind==4 是 0.903 A1 起的
// list[float] 口径，与 kind==0 都走内联 movsd，逐位一致。
bool VectPlanner::emit_kind_guards(Loop& L, VGuardProv& P, bool float_list) {
    for (const std::string& lk : L.lists) {
        // 守卫 prologue 值缓存（R8）：list 对象指针在后续守卫/基址发射点复用。
        const MReg orr = prov_load(P, L.list_base_mop(L.list_rep[lk]), kRax);
        if (float_list && L.list_elem_float(L.list_rep[lk]) == 0) {
            emit_.emit2(MOp::kMovq, AsmGen::op_mem(orr, 24), kRax);
            emit_.emit_imm(MOp::kAndq, -5, kRax);
            emit_.emit_jmp(MOp::kJne, L.tail);
        } else {
            emit_.emit_imm(MOp::kCmpq, 0, AsmGen::op_mem(orr, 24));
            emit_.emit_jmp(MOp::kJne, L.tail);
        }
    }
    return true;
}
// 2-lane 向量循环里两个 lane 的地址分别是 inv + coef*j + off 与
// inv + coef*(j+1) + off。只要「写组的地址区间」与「读组的地址区间」不相交，
// 所有 lane 的写地址与读地址就互不相同，跨 lane 依赖不可能存在。区间用
// 整段循环范围（j 取入口值 JREG，上界取 n-1），偏保守但只需一次入口检查。
// 返回 false = 参数不可安全发射（应保守拒绝整段）。
bool VectPlanner::vect_affine_disjoint(const AffBase& w, int64_t wmin, int64_t wmax,
                                       const AffBase& r, int64_t rmin, int64_t rmax,
                                       MReg jreg, const MOperand& n_op,
                                       const std::string& tail, VGuardProv* P) {
    // PYADAMAS_VECT_GUARD_OPT（默认开；=0 逐字节回退旧序列）：区间端点直接算进
    // 结果寄存器（kRax / kRcx），无 inv 时不再发「movq $0 + addq」两步；折叠成
    // 编译期常量的端点不回写寄存器，比较处直接 cmpq $imm。判据只有「inv 是否
    // 存在」与「端点是否编译期常量」，无基准名/循环形状特判。溢出检查一条不少：
    // 直接路径的每一步加法后仍发 jo → 跳标量尾（保守退出，语义不变）。
    const bool opt = vect_guard_opt_on();
    VGuardVal lo_w, hi_r, hi_w, lo_r;
    // 段内可用值缓存（R8）：返回持有 src 的寄存器；未命中/关闭 → kMRegNone。
    auto cached = [&](const MOperand& src) -> MReg {
        MReg hit = kMRegNone;
        return (P != nullptr && prov_reg(*P, src, &hit)) ? hit : kMRegNone;
    };
    // lo(g, off) = inv + coef*j + off  → kRax
    auto lo_of = [&](const AffBase& b, int64_t off, VGuardVal* out) -> bool {
        if (b.inv != kNoReg && !AsmGen::simd_scratch_safe(b.inv_src)) return false;
        if (b.coef == 0) {
            if (b.inv == kNoReg) {
                if (opt) { out->kind = VGuardVal::Kind::kConst; out->imm = off; return true; }
                emit_.emit_imm(MOp::kMovq, off, kRax);
            } else {
                // 缓存命中：off==0 时端点就是缓存寄存器（零指令）；要加位移时
                // 仍走 rax（addq + jo 的溢出语义不变，只是少了装载）。
                MReg ir = cached(b.inv_src);
                if (ir != kMRegNone) {
                    if (off != 0) {
                        emit_.emit2(MOp::kMovq, mreg_operand(ir), mreg_operand(kRax));
                        emit_.emit_imm(MOp::kAddq, off, kRax);
                        emit_.emit_jmp("jo", tail);
                        ir = kRax;
                    }
                    out->reg = ir;
                    return true;
                }
                emit_.emit2(MOp::kMovq, b.inv_src, kRax);
                if (off != 0) { emit_.emit_imm(MOp::kAddq, off, kRax); emit_.emit_jmp("jo", tail); }
            }
            out->reg = kRax;
            return true;
        }
        if (opt && b.inv == kNoReg) {
            // 无 inv：从 j 起算，结果直接落在 kRax（旧序列先 movq $0 再 add）。
            emit_.emit2(MOp::kMovq, mreg_operand(jreg), kRax);
            if (b.coef != 1) { emit_.emit_imm(MOp::kImulq, b.coef, kRax); emit_.emit_jmp("jo", tail); }
            if (off != 0) { emit_.emit_imm(MOp::kAddq, off, kRax); emit_.emit_jmp("jo", tail); }
            out->reg = kRax;
            return true;
        }
        if (b.inv != kNoReg) emit_.emit2(MOp::kMovq, b.inv_src, kRax);
        else emit_.emit_imm(MOp::kMovq, 0, kRax);
        if (b.coef != 0) {
            emit_.emit2(MOp::kMovq, mreg_operand(jreg), kRdx);
            if (b.coef != 1) { emit_.emit_imm(MOp::kImulq, b.coef, kRdx); emit_.emit_jmp("jo", tail); }
            emit_.emit2(MOp::kAddq, kRdx, kRax);
            emit_.emit_jmp("jo", tail);
        }
        if (off != 0) { emit_.emit_imm(MOp::kAddq, off, kRax); emit_.emit_jmp("jo", tail); }
        out->reg = kRax;
        return true;
    };
    // hi(g, off) = inv + coef*(n-1) + off → kRcx
    auto hi_of = [&](const AffBase& b, int64_t off, VGuardVal* out) -> bool {
        if (b.inv != kNoReg && !AsmGen::simd_scratch_safe(b.inv_src)) return false;
        if (b.coef != 0 && b.inv == kNoReg) {
            const VectNConstFold nf = vect_guard_n_const(n_op, b.coef, off);
            if (nf.kind == VectNConstFold::Kind::kAlwaysBail) {
                emit_.emit_jmp(MOp::kJmp, tail);
                out->kind = VGuardVal::Kind::kBail;
                return true;
            }
            if (nf.kind == VectNConstFold::Kind::kConst) {
                if (opt) { out->kind = VGuardVal::Kind::kConst; out->imm = nf.value; return true; }
                emit_.emit_imm(MOp::kMovq, nf.value, kRcx);
                out->reg = kRcx;
                return true;
            }
            if (opt) {
                // 未折叠（n 非立即数）：从 n 起算，结果直接落 kRcx（旧序列先 movq $0）。
                emit_.emit2(MOp::kMovq, n_op, kRcx);
                if (b.coef != 1) { emit_.emit_imm(MOp::kImulq, b.coef, kRcx); emit_.emit_jmp("jo", tail); }
                const int64_t d = off - b.coef;
                if (d != 0) { emit_.emit_imm(MOp::kAddq, d, kRcx); emit_.emit_jmp("jo", tail); }
                out->reg = kRcx;
                return true;
            }
        }
        // 段内可用值缓存（R8）：coef==0 的端点 = inv(+off)，命中缓存时
        // off==0 直接零指令（reg 就是缓存寄存器），否则只省装载。
        if (b.inv != kNoReg && b.coef == 0) {
            const MReg ir = cached(b.inv_src);
            if (ir != kMRegNone) {
                if (off != 0) {
                    emit_.emit2(MOp::kMovq, mreg_operand(ir), mreg_operand(kRcx));
                    emit_.emit_imm(MOp::kAddq, off, kRcx);
                    emit_.emit_jmp("jo", tail);
                    out->reg = kRcx;
                } else {
                    out->reg = ir;
                }
                return true;
            }
        }
        if (b.inv != kNoReg) emit_.emit2(MOp::kMovq, b.inv_src, kRcx);
        else emit_.emit_imm(MOp::kMovq, 0, kRcx);
        if (b.coef != 0) {
            emit_.emit2(MOp::kMovq, n_op, kRdx);
            if (b.coef != 1) { emit_.emit_imm(MOp::kImulq, b.coef, kRdx); emit_.emit_jmp("jo", tail); }
            const int64_t d = off - b.coef;
            if (d != 0) { emit_.emit_imm(MOp::kAddq, d, kRdx); emit_.emit_jmp("jo", tail); }
            emit_.emit2(MOp::kAddq, kRdx, kRcx);
            emit_.emit_jmp("jo", tail);
        } else if (off != 0) {
            emit_.emit_imm(MOp::kAddq, off, kRcx);
            emit_.emit_jmp("jo", tail);
        }
        out->reg = kRcx;
        return true;
    };
    // a > b 时跳 ok。a 在 kRax、b 在 kRcx（常量端点按立即数比较）。
    auto jump_gt = [&](const VGuardVal& a, const VGuardVal& b, const std::string& ok) {
        if (a.kind == VGuardVal::Kind::kBail || b.kind == VGuardVal::Kind::kBail) return;
        const bool ac = a.kind == VGuardVal::Kind::kConst;
        const bool bc = b.kind == VGuardVal::Kind::kConst;
        if (ac && bc) {
            if (a.imm > b.imm) emit_.emit_jmp(MOp::kJmp, ok);
            return;
        }
        if (bc) {   // cmpq $imm, %rax → flags = a - imm；jg = a > b
            emit_.emit_imm(MOp::kCmpq, b.imm, a.reg);
            emit_.emit_jmp(MOp::kJg, ok);
            return;
        }
        if (ac) {   // cmpq $imm, %rcx → flags = b - imm；a > b ⇔ b < a
            emit_.emit_imm(MOp::kCmpq, a.imm, b.reg);
            emit_.emit_jmp(MOp::kJl, ok);
            return;
        }
        emit_.emit2(MOp::kCmpq, b.reg, a.reg);   // flags = a - b
        emit_.emit_jmp(MOp::kJg, ok);
    };
    const std::string ok = emit_.fresh_label("vectdj");
    // 条件 1：lo_W > hi_R（写组整体在读组上方）
    if (!lo_of(w, wmin, &lo_w)) return false;
    if (!hi_of(r, rmax, &hi_r)) return false;
    jump_gt(lo_w, hi_r, ok);
    // 条件 2：hi_W < lo_R（写组整体在读组下方）⇔ lo_R > hi_W
    if (!hi_of(w, wmax, &hi_w)) return false;
    if (!lo_of(r, rmin, &lo_r)) return false;
    jump_gt(lo_r, hi_w, ok);
    emit_.emit_jmp(MOp::kJmp, tail);       // 两方向都有交集 → 保守标量
    emit_.label(ok);
    return true;
}
void VectPlanner::vect_affine_store(MReg base, MReg j, int64_t off, MReg src) {
    emit_.emit2(MOp::kMovupd, mreg_operand(src), AsmGen::op_mem(base, j, 8, off * 8));
}

void VectPlanner::vect_jvec2(MReg jreg, int64_t off, MReg dst, MReg scr) {
    emit_.emit2(MOp::kLeaq, AsmGen::op_mem(jreg, off), mreg_operand(kRax));
    emit_.emit2(MOp::kMovq, mreg_operand(kRax), mreg_operand(dst));
    emit_.emit2(MOp::kLeaq, AsmGen::op_mem(jreg, off + 1), mreg_operand(kRax));
    emit_.emit2(MOp::kMovq, mreg_operand(kRax), mreg_operand(scr));
    emit_.emit2(MOp::kMovlhps, mreg_operand(scr), mreg_operand(dst));  // dst.hi = j+off+1
}

bool VectPlanner::vect_affine_guard(const MOperand& list_obj, const AffBase& b,
                               const MOperand& n_op, const std::string& tail,
                               VGuardProv* P) {
    const int64_t coef = b.coef;
    const int64_t off = b.off_max;
    // PYADAMAS_VECT_GUARD_OPT（默认开；=0 逐字节回退）：上界是编译期常量时直接
    // cmpq $imm 比 len（省掉 movq $imm + movq len 两条）；coef==0 的不变量下标
    // 守卫把非负与上界检查合并成一次（inv 只载一次，比较直接用 len 内存操作数）。
    const bool opt = vect_guard_opt_on();
    if (coef < 0 || coef > kAffMaxCoef || off < 0 || off > kAffMaxOff) return false;
    if (off - coef < INT32_MIN || off - coef > INT32_MAX) return false;
    if (coef == 0) {
        // 循环内不变的下标（b[i*7+1] / b[3]）：只做**一次性**区间检查
        //   0 <= inv + off  且  inv + off < len
        // 不随 j 变化，所以既不用 n、也不用 j 守卫。任一不成立 → 跳标量尾：
        // 越界 IndexError 由标量按原时机抛出；负下标（Python 从尾部索引）
        // 语义不同，一律交给标量。具体发射见 vect_affine_guard_c0（混合基址
        // 的 coef==0 部分复用它）。
        return vect_affine_guard_c0(list_obj, b.inv, b.inv_src, off, tail, P);
    }
    // inv 的入口可读来源由调用方用 list_base_mop 解析好（跨块值取 vreg home
    // 的冻结值、体内装载取槽现值）—— 直接 src_mop(v) 会在 vreg 的 home 还没
    // 写出来的情况下读到垃圾。
    const MOperand& iv = b.inv_src;
    if (b.inv != kNoReg && !AsmGen::simd_scratch_safe(iv)) return false;
    // 非负守卫：inv + off_min >= 0。inv 可能为负（i*N 在 i 为负时不保证），
    // 负下标会变成 Python 的从尾部索引 → 语义不同，必须走标量。
    if (b.inv != kNoReg) {
        MReg ir = kRax;
        if (P != nullptr) ir = prov_load(*P, iv, kRax);
        if (b.off_min != 0) {
            if (ir != kRax) emit_.emit2(MOp::kMovq, mreg_operand(ir), mreg_operand(kRax));
            emit_.emit_imm(MOp::kAddq, b.off_min, kRax);
            ir = kRax;
        }
        emit_.emit2(MOp::kTestq, mreg_operand(ir), mreg_operand(ir));
        emit_.emit_jmp(MOp::kJs, tail);
    }
    // 上界守卫：value = coef*(n-1) + inv + off_max，要求 value < len。
    // 逐步 jo：任一溢出都说明下标算不准 → 直接标量（不猜）。
    // PYADAMAS_VECT_HOIST：inv 不存在时整段是编译期常量；n 是立即数就折成一条
    // mov（任一步编译期溢出 ⇒ 原码运行期必跳标量尾 → 无条件 jmp tail）。
    const VectNConstFold nf = b.inv == kNoReg ? vect_guard_n_const(n_op, coef, off)
                                              : VectNConstFold{};
    if (nf.kind == VectNConstFold::Kind::kAlwaysBail) {
        emit_.emit_jmp(MOp::kJmp, tail);
        return true;
    }
    if (nf.kind == VectNConstFold::Kind::kConst && opt) {
        // 上界是编译期常量：直接 cmpq $imm, 0(obj)（flags = len - value），
        // 省掉旧序列的「movq $imm + movq len」两条。
        MReg orr = kRax;
        if (P != nullptr) orr = prov_load(*P, list_obj, kRax);
        emit_.emit_imm(MOp::kCmpq, nf.value, AsmGen::op_mem(orr, 0));
        emit_.emit_jmp(MOp::kJle, tail);                             // len <= value → 标量
        // 混合基址里 coef==0 的访问单独守（它的 off 不能被乘上 coef）。
        if (b.off_max_c0 >= 0 &&
            !vect_affine_guard_c0(list_obj, b.inv, b.inv_src, b.off_max_c0, tail, P))
            return false;
        return true;
    }
    if (nf.kind == VectNConstFold::Kind::kConst) {
        emit_.emit_imm(MOp::kMovq, nf.value, kRcx);              // rcx = coef*(n-1)+off
    } else {
        emit_.emit2(MOp::kMovq, n_op, kRcx);
        if (coef != 1) {
            emit_.emit_imm(MOp::kImulq, coef, kRcx);             // rcx = coef*n
            emit_.emit_jmp("jo", tail);                          // jo 不在 MOp 表：文本兜底
        }
        if (b.inv != kNoReg) {
            emit_.emit2(MOp::kAddq, iv, kRcx);                   // + inv
            emit_.emit_jmp("jo", tail);
        }
        if (off != coef) {
            emit_.emit_imm(MOp::kAddq, off - coef, kRcx);        // - coef + off
            emit_.emit_jmp("jo", tail);
        }
    }
    MReg orr = kRax;
    if (P != nullptr) orr = prov_load(*P, list_obj, kRax);
    emit_.emit2(MOp::kMovq, AsmGen::op_mem(orr, 0), kRdx);              // len
    emit_.emit2(MOp::kCmpq, kRcx, kRdx);
    emit_.emit_jmp(MOp::kJle, tail);                             // len <= value → 标量
    // 混合基址里 coef==0 的访问单独守（它的 off 不能被乘上 coef）。
    if (b.off_max_c0 >= 0 &&
        !vect_affine_guard_c0(list_obj, b.inv, b.inv_src, b.off_max_c0, tail, P))
        return false;
    return true;
}

// coef==0（循环内不变下标）的一次性区间守卫：0 <= inv + off < len，不依赖 n/j。
// 单独抽出来供「混合基址」复用：同一基址键下既有 coef>0 的跨步访问、又有
// coef==0 的不变量下标访问时，上界必须分开守 —— 合并成 coef*(n-1)+off_max
// 会把 coef==0 访问的 off 也乘上 coef，产生恒失败的静态守卫。
bool VectPlanner::vect_affine_guard_c0(const MOperand& list_obj, VReg inv,
                                       MOperand inv_src, int64_t off,
                                       const std::string& tail, VGuardProv* P) {
    const bool opt = vect_guard_opt_on();
    if (inv != kNoReg) {
        const MOperand& iv = inv_src;
        if (!AsmGen::simd_scratch_safe(iv)) return false;
        if (opt) {
            // 非负与上界一次算完：rax = inv + off，比较用 cmpq %rax, 0(obj)。
            MReg ir = kRax;
            if (P != nullptr) ir = prov_load(*P, iv, kRax);
            emit_.emit2(MOp::kTestq, mreg_operand(ir), mreg_operand(ir));
            emit_.emit_jmp(MOp::kJs, tail);
            if (off != 0) {
                if (ir != kRax) emit_.emit2(MOp::kMovq, mreg_operand(ir), mreg_operand(kRax));
                emit_.emit_imm(MOp::kAddq, off, kRax);
                emit_.emit_jmp("jo", tail);
                ir = kRax;
            }
            MReg orr = kRcx;
            if (P != nullptr) orr = prov_load(*P, list_obj, kRcx);
            emit_.emit2(MOp::kCmpq, mreg_operand(ir), AsmGen::op_mem(orr, 0));
            emit_.emit_jmp(MOp::kJle, tail);
            return true;
        }
        emit_.emit2(MOp::kMovq, iv, kRax);
        emit_.emit2(MOp::kTestq, kRax, kRax);
        emit_.emit_jmp(MOp::kJs, tail);
        emit_.emit2(MOp::kMovq, iv, kRcx);
        if (off != 0) {
            emit_.emit_imm(MOp::kAddq, off, kRcx);
            emit_.emit_jmp("jo", tail);
        }
    } else {
        if (opt) {
            MReg orr = kRax;
            if (P != nullptr) orr = prov_load(*P, list_obj, kRax);
            emit_.emit_imm(MOp::kCmpq, off, AsmGen::op_mem(orr, 0));
            emit_.emit_jmp(MOp::kJle, tail);
            return true;
        }
        emit_.emit_imm(MOp::kMovq, off, kRcx);
    }
    emit_.emit2(MOp::kMovq, list_obj, kRax);
    emit_.emit2(MOp::kMovq, AsmGen::op_mem(kRax, 0), kRdx);
    emit_.emit2(MOp::kCmpq, kRcx, kRdx);
    emit_.emit_jmp(MOp::kJle, tail);
    return true;
}

void VectPlanner::vect_affine_base(const MOperand& list_obj, const AffBase& b, MReg reg,
                                   VGuardProv* P) {
    // 段内可用值缓存（R8）：list 对象指针与 inv 来源在守卫段里通常已经装过，
    // 这里直接用缓存寄存器（每个 base 省 1–2 条装载）。
    MReg orr = kRax;
    if (P != nullptr) orr = prov_load(*P, list_obj, kRax);
    emit_.emit2(MOp::kMovq, AsmGen::op_mem(orr, 16), reg);              // data 指针常驻
    if (b.inv == kNoReg) return;
    MReg ir = kRax;
    if (P != nullptr) ir = prov_load(*P, b.inv_src, kRax);
    emit_.emit2(MOp::kLeaq, AsmGen::op_mem(reg, ir, 8), reg);          // reg = data + inv*8
}

void VectPlanner::vect_affine_inv_eq(const AffEq& eq, const std::string& tail,
                                     VGuardProv* P) {
    if (eq.x == kNoReg && eq.y == kNoReg) return;
    if (eq.x == kNoReg || eq.y == kNoReg) {                // 与「无 inv」比较 = 比 0
        const MOperand& src = eq.x == kNoReg ? eq.ym : eq.xm;
        MReg r = kRax;
        if (P != nullptr) r = prov_load(*P, src, kRax);
        emit_.emit2(MOp::kTestq, mreg_operand(r), mreg_operand(r));
        emit_.emit_jmp(MOp::kJne, tail);
        return;
    }
    MReg xr = kRax;
    if (P != nullptr) xr = prov_load(*P, eq.xm, kRax);
    emit_.emit2(MOp::kCmpq, eq.ym, mreg_operand(xr));
    emit_.emit_jmp(MOp::kJne, tail);
}

// ── 仿射下标解析（阶段 3 第 6 步：从 backend/vect_affine.cpp 搬来）──────
// 解析结果用「coef*j + inv + off」三元组表示，其中最多一个运行期项 inv。
// 常量解析成 {0, 无, c}：这样 Add 规则自然把常量折进 off，不用特判。
AffIdx VectPlanner::vect_affine_index(VReg v, const std::vector<int>& jalias,
                                      const std::function<bool(VReg)>& inv_ok,
                                      int depth) const {
    AffIdx bad;
    if (v == kNoReg || depth > 24) return bad;
    const Inst* d = val_.simd_def(v);
    auto is_jalias = [&](int s) {
        for (int x : jalias) if (x == s) return true;
        return false;
    };
    // 归纳变量（j 本身或 j 的副本槽）：仿射的基准项。
    if (d && d->op == IrOp::LoadSlot && is_jalias(d->idx)) {
        AffIdx r; r.ok = true; r.coef = 1; r.inv = kNoReg; r.off = 0;
        return r;
    }
    // 常量：{0, 无, c}。单独出现时 coef==0 → 调用方拒绝（不是逐 lane 访问）。
    // 常量允许暂时为负（后续 Add 可能抵消），最终 off>=0 由调用方校验。
    if (d && d->op == IrOp::ConstInt) {
        if (d->imm < -kAffMaxOff || d->imm > kAffMaxOff) return bad;
        AffIdx r; r.ok = true; r.coef = 0; r.off = d->imm;
        return r;
    }
    // 跨块 Mov 当不变量用**它自己**的 home：源 vreg 的活跃区间可能已在循环外
    // 结束（栈槽被复用），入口读源槽会取到别的值。体块内的 Mov 还没发射，
    // 只能往下解析。
    if (d && d->op == IrOp::Mov) {
        if (inv_ok(v)) {
            AffIdx r; r.ok = true; r.coef = 0; r.inv = v; r.off = 0;
            return r;
        }
        return vect_affine_index(d->a, jalias, inv_ok, depth + 1);
    }
    if (d && d->op == IrOp::Bin && d->bop == BinKind::Add) {
        AffIdx a = vect_affine_index(d->a, jalias, inv_ok, depth + 1);
        AffIdx b = vect_affine_index(d->b, jalias, inv_ok, depth + 1);
        // 两个运行期项相加不是仿射（那是运行期加法，不能折进寻址位移）。
        if (a.ok && b.ok && (a.inv == kNoReg || b.inv == kNoReg)) {
            int64_t coef = 0, off = 0;
            if (!__builtin_add_overflow(a.coef, b.coef, &coef) &&
                !__builtin_add_overflow(a.off, b.off, &off)) {
                AffIdx r;
                r.ok = true; r.coef = coef; r.off = off;
                r.inv = a.inv != kNoReg ? a.inv : b.inv;
                return r;
            }
        }
    }
    if (d && d->op == IrOp::Bin && d->bop == BinKind::Mul) {
        AffIdx a = vect_affine_index(d->a, jalias, inv_ok, depth + 1);
        AffIdx b = vect_affine_index(d->b, jalias, inv_ok, depth + 1);
        // 常量侧 = 纯常量（coef 0、无 inv）；被放大侧必须是纯仿射。
        const bool ac = a.ok && a.coef == 0 && a.inv == kNoReg;
        const bool bc = b.ok && b.coef == 0 && b.inv == kNoReg;
        const AffIdx& k = ac ? a : b;          // 常量
        const AffIdx& x = ac ? b : a;          // 被放大
        if ((ac || bc) && k.off >= 0 && k.off <= kAffMaxCoef && x.ok && x.inv == kNoReg) {
            int64_t coef = 0, off = 0;
            if (!__builtin_mul_overflow(x.coef, k.off, &coef) &&
                !__builtin_mul_overflow(x.off, k.off, &off) &&
                coef <= kAffMaxCoef && off <= kAffMaxOff) {
                AffIdx r; r.ok = true; r.coef = coef; r.off = off;
                return r;
            }
        }
    }
    // 兜底：循环不变 int 值（跨块计算 / 体内不写槽的装载）→ {0, v, 0}。
    // 它不依赖 j，整体折进基址；这里不要求是常量（那是 i*N 这类外层次计算）。
    if (inv_ok(v)) {
        AffIdx r; r.ok = true; r.coef = 0; r.inv = v; r.off = 0;
        return r;
    }
    return bad;
}

// 规划期校验（发射前，失败则一个字节不发）：所有基址键的 coef/off 都必须
// 小到能用 imulq 立即数与 disp32 表示。解析期已经卡过上界，这里再兜一次。
bool VectPlanner::vect_affine_plan_ok(const std::vector<AffBase>& bases) const {
    for (const AffBase& b : bases) {
        // coef==0：整条基址键只有循环内不变的下标访问（一次装载 + 广播），
        // 守卫换成一次性区间检查（见 vect_affine_guard），不参与跨步计数器。
        if (b.coef < 0 || b.coef > kAffMaxCoef) return false;
        if (b.off_max < 0 || b.off_max > kAffMaxOff) return false;
        if (b.off_min < 0 || b.off_min > kAffMaxOff) return false;
        // coef>1 的装载需要两次标量 movsd + unpcklpd 的打包 scratch；同 coef
        // 的访问共用一个跨步计数器，理论上界由调用方按寄存器池另行检查。
        if (b.coef * 16 > INT32_MAX || b.coef * 8 > INT32_MAX) return false;
    }
    return true;
}

// ── 同值常量归并（阶段 3 第 6 步：从 backend/vect_jvec.cpp 搬来）──────
// 常量常被 LICM 外提成多个独立 vreg —— 同一个 1 出现两次就占两个广播寄存器。
// 按值归并到首个 vreg（ConstInt 同 imm、ConstFloat 同位模式，且结果类型相同），
// 语义完全等价；给 j 算术腾出寄存器。顺序按 vreg 号，生成代码确定。
void VectPlanner::vect_merge_const_invs(std::unordered_map<VReg, VClass>* cls) {
    if (cls == nullptr) return;
    std::vector<VReg> vs;
    for (auto& [v, c] : *cls)
        if ((c.kind == vect::VK::InvI || c.kind == vect::VK::InvF) && c.mov_src == kNoReg)
            vs.push_back(v);
    std::sort(vs.begin(), vs.end());
    std::unordered_map<int64_t, VReg> ci;
    std::unordered_map<uint64_t, VReg> cf;
    for (VReg v : vs) {
        const Inst* d = val_.simd_def(v);
        if (d == nullptr) continue;
        auto same_ty = [&](VReg u) {
            TypePtr tu = val_.ty_of(u), tv = val_.ty_of(v);
            return tu && tv && tu->kind == tv->kind;
        };
        if (d->op == IrOp::ConstInt) {
            auto [it, fresh] = ci.emplace(d->imm, v);
            if (!fresh && same_ty(it->second)) (*cls)[v].mov_src = it->second;
        } else if (d->op == IrOp::ConstFloat) {
            auto [it, fresh] = cf.emplace(jvec_f64_bits(d->fimm), v);
            if (!fresh && same_ty(it->second)) (*cls)[v].mov_src = it->second;
        }
    }
}


    // ── 方法：槽 / 归约 / 临时值 / 寄存器分配（阶段 A4 第 2 步，原捕获 lambda）──
bool VectPlanner::Loop::in_loop(int bi) const {
    return bi == cond_bi || bi == body_bi || bi == incr_bi;
}

bool VectPlanner::Loop::slot_is_jalias(int slot) const {
    for (int s : jalias) if (s == slot) return true;
    return false;
}

bool VectPlanner::Loop::slot_is_red(int slot) const {
    for (const Red& r : reds) if (r.slot == slot) return true;
    return false;
}

VectPlanner::Loop::Red* VectPlanner::Loop::red_of_slot(int slot) {
    for (Red& r : reds) if (r.slot == slot) return &r;
    return nullptr;
}

bool VectPlanner::Loop::is_red_add(VReg v) const {
    for (const Red& r : reds) if (r.add == v) return true;
    return false;
}

bool VectPlanner::Loop::slot_is_temp(int slot) const {
    for (int s : temp_slots) if (s == slot) return true;
    return false;
}

VReg VectPlanner::Loop::temp_store_val(int slot) const {
    for (const Inst& in : BI)
        if (in.op == IrOp::StoreSlot && in.idx == slot) return in.a;
    return kNoReg;
}

MReg VectPlanner::Loop::take(MReg prefer) {
    for (size_t i = 0; i < xmm_pool.size(); ++i)
        if (xmm_pool[i] == prefer) { MReg r = xmm_pool[i]; xmm_pool.erase(xmm_pool.begin() + static_cast<long>(i)); return r; }
    if (xmm_pool.empty()) return kMRegNone;
    MReg r = xmm_pool.front(); xmm_pool.erase(xmm_pool.begin()); return r;
}

VReg VectPlanner::Loop::resolve_src(VReg v) const {
    while (true) {
        auto it = cls.find(v);
        if (it == cls.end() || it->second.mov_src == kNoReg) return v;
        v = it->second.mov_src;
    }
}


    // ── 方法：仿射下标解析 / 逻辑数组身份 / 基址 / 4-lane 上下文（阶段 A4 第 2 步）──
bool VectPlanner::Loop::is_jalias_load(VReg v) const {
    const Inst* d = gen_.simd_def(v);
    if (!d || d->op != IrOp::LoadSlot) return false;
    for (int s : jalias) if (d->idx == s) return true;
    return false;
}

int64_t VectPlanner::Loop::index_off(VReg v) const {
    if (v == kNoReg) return -1;
    const Inst* d = gen_.simd_def(v);
    if (!d) return -1;
    if (d->op == IrOp::LoadSlot && slot_is_jalias(d->idx)) return 0;
    if (d->op == IrOp::Bin && d->bop == BinKind::Add) {
        const Inst* ca = gen_.simd_def(d->a);
        const Inst* cb = gen_.simd_def(d->b);
        int64_t oa = index_off(d->a), ob = index_off(d->b);
        if (oa >= 0 && cb && cb->op == IrOp::ConstInt && cb->imm >= 0) return oa + cb->imm;
        if (ob >= 0 && ca && ca->op == IrOp::ConstInt && ca->imm >= 0) return ob + ca->imm;
    }
    return -1;
}

bool VectPlanner::Loop::cross_block(VReg v) const {
    return gen_.simd_outside(v, cond_bi, body_bi, incr_bi);
}

MOperand VectPlanner::Loop::list_base_mop(VReg lv) const {
    const Inst* d = gen_.simd_def(lv);
    if (d && d->op == IrOp::LoadSlot)
        return cross_block(lv) ? gen_.src_mop(lv) : gen_.slot_mop(d->idx);
    if (d && d->op == IrOp::LoadGlobal)
        return cross_block(lv) ? gen_.src_mop(lv) : gen_.global_mop(d->idx);
    // 跨块 Mov 取**自己的** home：源 vreg 的活跃区间可能已经在循环外
    // 结束（内联 RC move-from 清槽后，分配器会把那个栈槽复用给别的值），
    // 取源槽会在入口读到垃圾——本文件头注释里的同一类陷阱。跨块 Mov 的
    // home 由循环外的发射写定，入口读它才是冻结值。
    if (d && d->op == IrOp::Mov)
        return cross_block(lv) ? gen_.src_mop(lv) : list_base_mop(d->a);
    return gen_.src_mop(lv);
}

std::string VectPlanner::Loop::list_key(VReg lv) const {
    const Inst* d = gen_.simd_def(lv);
    if (d && d->op == IrOp::LoadSlot)
        return cross_block(lv) ? "v" + std::to_string(lv) : "s" + std::to_string(d->idx);
    if (d && d->op == IrOp::LoadGlobal)
        return cross_block(lv) ? "v" + std::to_string(lv) : "g" + std::to_string(d->idx);
    if (d && d->op == IrOp::Mov) return list_key(d->a);
    return "v" + std::to_string(lv);
}

bool VectPlanner::Loop::list_base_ok(VReg lv) {
    const Inst* d = gen_.simd_def(lv);
    if (!d) return false;
    if (d->op == IrOp::LoadSlot) {
        if (cross_block(lv)) return true;           // home 持冻结值，与槽现值无关
        return si[d->idx].writers == 0 && gen_.simd_slot_unaddressed(d->idx);
    }
    if (d->op == IrOp::LoadGlobal) return true;
    if (d->op == IrOp::Mov) return list_base_ok(d->a);
    return gen_.simd_outside(lv, cond_bi, body_bi, incr_bi);
}

int VectPlanner::Loop::list_elem_float(VReg lv) {
    // 返回 0=float 1=int -1=其它。list vreg 必须是不变量（跨块/稳定槽）。
    TypePtr ty = gen_.ty_of(lv);
    if (!ty || ty->kind != TyKind::List || ty->sub.empty()) return -1;
    if (!list_base_ok(lv)) return -1;
    if (!AsmGen::simd_scratch_safe(list_base_mop(lv))) return -1;
    TypePtr et = ty->sub[0];
    if (!et) return -1;
    if (et->kind == TyKind::Float) return 0;
    if (et->kind == TyKind::Int) return 1;
    return -1;
}

// R19（PYADAMAS_VECT_SQRTNONNEG，默认开；开关在发射点读）：体块内「可静态证明
// 不 < 0」的 float 值集合（key = resolve_src 后的规范 vreg）。分析是单趟前向、
// 只用两条 IEEE 语义恒等式，不含任何循环形状/基准判据：
//   1) x*x（resolve_src 后两侧同一 vreg）：积的符号位恒 0 —— 同号相乘得 +0 或正数，
//      ±inf 得 +inf，NaN 得 NaN（NaN 也不 < 0）；
//   2) a+b 且 a、b 都不 < 0：和也不 < 0（NaN 参与 → NaN）。
// 用途：2-lane sqrt 的 7 条负数/NaN 守卫只为保住「x<0 抛 ValueError」的标量语义；
// 输入已证不 < 0 时标量路径不会抛，而 packed sqrtpd 与标量 sqrtsd 逐位一致
// （NaN 两边都是 NaN）→ 守卫可以整段省掉。
void VectPlanner::Loop::compute_nonneg() {
    nonneg.clear();
    if (!has_sqrt) return;                 // 循环里没有 sqrt，白算
    auto is_float = [&](VReg v) {
        TypePtr t = gen_.ty_of(v);
        return t && t->kind == TyKind::Float;
    };
    for (const Inst& in : BI) {
        if (in.op == IrOp::Mov) {
            if (nonneg.count(resolve_src(in.a)) != 0) nonneg.insert(resolve_src(in.dst));
            continue;
        }
        if (in.op != IrOp::Bin || !is_float(in.dst)) continue;
        if (in.bop == BinKind::Mul) {
            const VReg a = resolve_src(in.a), b = resolve_src(in.b);
            if (a != kNoReg && a == b) nonneg.insert(resolve_src(in.dst));   // x*x
        } else if (in.bop == BinKind::Add) {
            if (nonneg.count(resolve_src(in.a)) != 0 &&
                nonneg.count(resolve_src(in.b)) != 0)
                nonneg.insert(resolve_src(in.dst));                       // 非负 + 非负
        }
    }
}

}  // namespace pyadamas
