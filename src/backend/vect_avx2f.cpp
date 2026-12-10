// backend/vect_avx2f.cpp —— 通用循环向量化的 AVX2 4-lane 浮点（R18）
//
// 从 vect_avx2.cpp 拆出（文件行数硬限 1200）。设计同 docs/experiment-switches.md
// 的 PYADAMAS_AVX2F：浮点 map 用 4-lane ymm；浮点归约**保序**——表达式 4 lane
// 并行算，累加仍按 lane 0..3 顺序逐条 vaddsd/vsubsd 进标量 acc，与标量/SSE2
// 2-lane 逐位一致。判据只有 IR 结构（角色/coef==1/类型/寄存器），无基准名。
#include <charconv>

#include "backend/impl.h"
#include "backend/vect_avx2_util.h"

#include <climits>
#include <cstdio>
#include <algorithm>
#include <cstdlib>
#include <cstring>

namespace pyadamas {

bool AsmGen::vect_avx2f_emit(const VAvx2Ctx& c, std::string* vexit) {
    if (vexit == nullptr || !avx2_compile_on() || !vect_avx2f_on()) return false;
    if (c.int_ok || c.fastfloat || c.has_stride) return false;
    if (c.body == nullptr || c.role == nullptr || c.acc == nullptr ||
        c.acc_at == nullptr || c.bases == nullptr || c.reds == nullptr ||
        c.xmm_of == nullptr || c.uniq_inv == nullptr || c.inv_reg == nullptr ||
        c.kcoefs == nullptr || c.kreg == nullptr || c.vec == nullptr ||
        c.resolve == nullptr)
        return false;
    if (!gpr_scratch_ok(c.jreg) || c.jreg == kRax) return false;
    // 4-lane 只做连续下标（coef==1）；跨步装载/散射写留给 SSE2。
    for (int64_t co : *c.kcoefs)
        if (co != 1) return false;
    if (c.has_j && (!in_xmm_pool(c.jvec) || c.jvec == c.seq1 || c.jvec == c.seq2))
        return false;

    struct FStep {
        enum Kind : uint8_t { Load, IAdd, ISub, IMul, IDiv, IMod, Conv,
                              FAdd, FSub, FMul, FDiv, Store, Red } kind = Load;
        MReg dst = kMRegNone, a = kMRegNone, b = kMRegNone;
        MReg src = kMRegNone, expr = kMRegNone, base = kMRegNone;
        int64_t off = 0;
        int sh = 0;
        bool fast = false;     // IMul/IDiv/IMod/Conv 的 intfast 单指令快路径
        bool is_sub = false;   // Red 的减号形态（s = s - e）
    };
    std::vector<FStep> steps;
    std::vector<MReg> raccs;              // 浮点归约累加器（沿用的 XT）
    bool need_seq1 = false, need_seq2 = false, need_two32 = false;
    bool need_scratch = false;            // 归约 lane 抽取 / Convert 打包
    for (size_t i = 0; i < c.body->size(); ++i) {
        const Inst& in = (*c.body)[i];
        const int at = (*c.acc_at)[i];
        FStep s;
        switch ((*c.role)[i]) {
            case VRole::Skip:
                continue;
            case VRole::Load: {
                if (at < 0 || static_cast<size_t>(at) >= c.acc->size()) return false;
                const VAccess& a = (*c.acc)[static_cast<size_t>(at)];
                if (a.coef != 1 || a.off < 0 || a.off > kAffMaxOff) return false;
                if (a.bidx < 0 || static_cast<size_t>(a.bidx) >= c.bases->size())
                    return false;
                TypePtr t = ty_of(in.dst);
                if (!t || t->kind != TyKind::Float) return false;  // int 装载留给 SSE2
                s.kind = FStep::Load;
                s.base = (*c.bases)[static_cast<size_t>(a.bidx)].reg;
                s.off = a.off;
                s.dst = (*c.xmm_of)(in.dst);
                if (!gpr_scratch_ok(s.base) || !in_xmm_pool(s.dst)) return false;
                break;
            }
            case VRole::Bin: {
                if (in.op == IrOp::Cmp || in.op == IrOp::CallRt) return false;
                TypePtr td = ty_of(in.dst);
                TypePtr ta = ty_of(in.a);
                TypePtr tb = ty_of(in.b);
                if (!td || !ta) return false;
                if (in.op == IrOp::Convert) {
                    // int→float：intfast 单条折算；否则走与 SSE2 同一份通用
                    // 拆高低 32 位折算（中间量全精确，末次单次舍入）。
                    if (td->kind != TyKind::Float || ta->kind != TyKind::Int) return false;
                    s.kind = FStep::Conv;
                    s.dst = (*c.xmm_of)(in.dst);
                    s.a = (*c.xmm_of)(in.a);
                    if (!in_xmm_pool(s.dst) || !in_xmm_pool(s.a)) return false;
                    const VReg rv = (*c.resolve)(in.dst);
                    s.fast = c.intfast_conv != nullptr && c.intfast_conv->count(rv) != 0;
                    need_scratch = true;                 // 打包 dword 用 1 个 scratch
                    if (!s.fast) {
                        if (!in_xmm_pool(c.seq1) || !in_xmm_pool(c.seq2) ||
                            !in_xmm_pool(c.two32))
                            return false;
                        need_seq1 = need_seq2 = need_two32 = true;
                    }
                    break;
                }
                if (td->kind == TyKind::Int) {
                    if (ta->kind != TyKind::Int) return false;
                    int dsh = -1;
                    const bool intdiv2 =
                        (in.bop == BinKind::FloorDiv || in.bop == BinKind::Mod) &&
                        vect_div_pow2(in.b, &dsh);
                    switch (in.bop) {
                        case BinKind::Add: s.kind = FStep::IAdd; break;
                        case BinKind::Sub: s.kind = FStep::ISub; break;
                        case BinKind::Mul:
                            s.kind = FStep::IMul;
                            s.fast = c.intfast_mul != nullptr &&
                                     c.intfast_mul->count((*c.resolve)(in.dst)) != 0;
                            if (!s.fast) {
                                if (!in_xmm_pool(c.seq1) || !in_xmm_pool(c.seq2))
                                    return false;
                                need_seq1 = need_seq2 = true;
                            }
                            break;
                        case BinKind::FloorDiv:
                        case BinKind::Mod:
                            if (!intdiv2) return false;   // 非 2 的幂除数：留给 SSE2
                            s.kind = (in.bop == BinKind::Mod) ? FStep::IMod : FStep::IDiv;
                            s.sh = dsh;
                            s.fast = c.intfast_div != nullptr &&
                                     c.intfast_div->count((*c.resolve)(in.dst)) != 0;
                            if (!s.fast && dsh > 0) {
                                if (!in_xmm_pool(c.seq1)) return false;
                                need_seq1 = true;
                            }
                            break;
                        default: return false;
                    }
                    s.dst = (*c.xmm_of)(in.dst);
                    s.a = (*c.xmm_of)(in.a);
                    if (!in_xmm_pool(s.dst) || !in_xmm_pool(s.a)) return false;
                    if (s.kind != FStep::IDiv && s.kind != FStep::IMod) {
                        if (!tb || tb->kind != TyKind::Int) return false;
                        s.b = (*c.xmm_of)(in.b);
                        if (!in_xmm_pool(s.b)) return false;
                    }
                    break;
                }
                if (td->kind != TyKind::Float) return false;
                if (!tb || ta->kind != TyKind::Float || tb->kind != TyKind::Float)
                    return false;
                switch (in.bop) {
                    case BinKind::Add: s.kind = FStep::FAdd; break;
                    case BinKind::Sub: s.kind = FStep::FSub; break;
                    case BinKind::Mul: s.kind = FStep::FMul; break;
                    case BinKind::Div: s.kind = FStep::FDiv; break;
                    default: return false;
                }
                s.dst = (*c.xmm_of)(in.dst);
                s.a = (*c.xmm_of)(in.a);
                s.b = (*c.xmm_of)(in.b);
                if (!in_xmm_pool(s.dst) || !in_xmm_pool(s.a) || !in_xmm_pool(s.b))
                    return false;
                break;
            }
            case VRole::MapStore: {
                if (at < 0 || static_cast<size_t>(at) >= c.acc->size()) return false;
                const VAccess& a = (*c.acc)[static_cast<size_t>(at)];
                if (a.coef != 1 || a.off < 0 || a.off > kAffMaxOff) return false;
                if (a.bidx < 0 || static_cast<size_t>(a.bidx) >= c.bases->size())
                    return false;
                TypePtr tc = ty_of(in.c);
                if (!tc || tc->kind != TyKind::Float) return false;
                s.kind = FStep::Store;
                s.src = (*c.xmm_of)(in.c);
                s.base = (*c.bases)[static_cast<size_t>(a.bidx)].reg;
                s.off = a.off;
                if (!gpr_scratch_ok(s.base) || !in_xmm_pool(s.src)) return false;
                break;
            }
            case VRole::RedStore: {
                const VRed* r = nullptr;
                for (const VRed& x : *c.reds)
                    if (x.slot == in.idx) r = &x;
                // 整型归约交给整数 4-lane / SSE2；栈上浮点累加器每轮写回的
                // 形态留给 SSE2（本发射器不接管）。
                if (r == nullptr || !r->is_float) return false;
                if (r->acc_stack || !in_xmm_pool(r->XT)) return false;
                s.kind = FStep::Red;
                s.src = r->XT;
                s.expr = (*c.xmm_of)(r->expr);
                s.is_sub = r->is_sub;
                if (!in_xmm_pool(s.expr)) return false;
                need_scratch = true;                   // lane 抽取用 1 个 scratch
                if (std::find(raccs.begin(), raccs.end(), r->XT) == raccs.end())
                    raccs.push_back(r->XT);
                break;
            }
            default:
                return false;                          // AccStore / Fail：留给 SSE2
        }
        steps.push_back(s);
    }
    if (steps.empty()) return false;
    // jvec 由本循环增量维护 [j..j+3]：不允许任何步骤把它当写出目标。
    if (c.has_j)
        for (const FStep& s : steps)
            if (s.dst == c.jvec) return false;

    // 不变量广播：float → vpbroadcastsd，int → vpbroadcastq（setup 已把值铺在
    // 低 64 位；广播到 4 lane）。
    std::vector<MReg> fbc, ibc;
    for (VReg v : *c.uniq_inv) {
        auto it = c.inv_reg->find(v);
        if (it == c.inv_reg->end() || !in_xmm_pool(it->second)) return false;
        TypePtr t = ty_of(v);
        if (!t) return false;
        if (t->kind == TyKind::Float) fbc.push_back(it->second);
        else if (t->kind == TyKind::Int) ibc.push_back(it->second);
        else return false;
        if (it->second == c.jvec) return false;
    }
    for (MReg r : raccs)
        if (r == c.jvec) return false;

    // scratch（归约 lane 抽取 / Convert 打包用）：必须是「本段任何步骤/广播/
    // 累加器/序列 scratch 都不使用」的寄存器；优先借 planner 的跨指令不 live
    // scratch（hscr/gscr/seq2/seq1），不够再从空闲池取。一个都没有 → 交给 SSE2。
    MReg fscr = kMRegNone;
    if (need_scratch) {
        std::vector<MReg> used;
        auto mark = [&](MReg r) {
            if (in_xmm_pool(r)) used.push_back(r);
        };
        for (const FStep& s : steps) {
            mark(s.dst); mark(s.a); mark(s.b); mark(s.src); mark(s.expr);
        }
        for (MReg r : fbc) mark(r);
        for (MReg r : ibc) mark(r);
        for (MReg r : raccs) mark(r);
        mark(c.jvec);
        if (need_seq1) mark(c.seq1);
        if (need_seq2) mark(c.seq2);
        if (need_two32) mark(c.two32);
        auto reg_free = [&](MReg r) {
            return in_xmm_pool(r) &&
                   std::find(used.begin(), used.end(), r) == used.end();
        };
        for (MReg cand : {c.hscr, c.gscr, c.seq2, c.seq1})
            if (reg_free(cand)) { fscr = cand; break; }
        if (fscr == kMRegNone && c.xmm_pool != nullptr)
            for (MReg cand : *c.xmm_pool)
                if (reg_free(cand)) { fscr = cand; break; }
        if (fscr == kMRegNone) return false;
    }

    // ── 发射（计划已完备，以下不再失败）────────────────────────────────
    const std::string v4 = fresh_label("vect4f");
    *vexit = fresh_label("vectexitf2");
    if (std::getenv("PYADAMAS_VECT_DBG"))
        std::fprintf(stderr, "[vect] avx2f 4-lane float (steps=%zu reds=%zu inv=%zu)\n",
                     steps.size(), raccs.size(), fbc.size() + ibc.size());
    comment("VECT AVX2 4-lane: float map/reduction (保序), 运行时派发 pa_cpu_avx2");
    line("cmpl $0, pa_cpu_avx2(%rip)");
    emit_jmp(MOp::kJe, *c.vec);
    emit2(MOp::kLeaq, op_mem(c.jreg, 3), kRax);   // 不足 4 个元素 → SSE2 2-lane
    emit2(MOp::kCmpq, c.n_op, kRax);
    emit_jmp(MOp::kJge, *c.vec);
    // [j..j+3] 的增量常量（.rodata；本发射段只在 x86_64-sysv 目标上发）。
    std::string k0123, k4444;
    if (c.has_j) {
        k0123 = fresh_label("v4f0123");
        k4444 = fresh_label("v4f4444");
        line(".pushsection .rodata");
        line(".align 32");
        label(k0123);
        line(".quad 0");
        line(".quad 1");
        line(".quad 2");
        line(".quad 3");
        label(k4444);
        line(".quad 4");
        line(".quad 4");
        line(".quad 4");
        line(".quad 4");
        line(".popsection");
    }
    // 注意：本仓 GAS 只接受 VBROADCASTSD 形式（vpbroadcastsd 报无此指令）。
    for (MReg r : fbc) line("vbroadcastsd " + xr(r) + ", " + yr(r));
    for (MReg r : ibc) line("vpbroadcastq " + xr(r) + ", " + yr(r));
    if (need_two32) line("vbroadcastsd " + xr(c.two32) + ", " + yr(c.two32));
    if (c.has_j) {
        // jvec = [j, j+1, j+2, j+3]；之后每轮 += 4（j 是任意 i64，逐 lane
        // 与 2-lane 的 [j,j+1] 物化同值）。
        emit2(MOp::kLeaq, op_mem(c.jreg, 0), kRax);
        line("vmovq %rax, " + xr(c.jvec));
        line("vpbroadcastq " + xr(c.jvec) + ", " + yr(c.jvec));
        line("vpaddq " + k0123 + "(%rip), " + yr(c.jvec) + ", " + yr(c.jvec));
    }
    label(v4);
    for (const FStep& s : steps) {
        switch (s.kind) {
            case FStep::Load:
                line("vmovupd " + mem_op(s.off * 8, s.base, c.jreg, 8) + ", " +
                     yr(s.dst));
                break;
            case FStep::IAdd:
                line("vpaddq " + yr(s.b) + ", " + yr(s.a) + ", " + yr(s.dst));
                break;
            case FStep::ISub:
                line("vpsubq " + yr(s.b) + ", " + yr(s.a) + ", " + yr(s.dst));
                break;
            case FStep::IMul:
                if (s.fast) {
                    // intfast：两操作数非负且 < 2^32，vpmuludq 逐 64 位 lane
                    // 取低 32 位无符号乘 = 精确积（与标量 imulq 低 64 位同值）。
                    line("vpmuludq " + yr(s.b) + ", " + yr(s.a) + ", " + yr(s.dst));
                    break;
                }
                // 全 i64 乘重建（与 SSE2/整数 4-lane 同一推导，任意 i64）。
                line("vmovdqa " + yr(s.b) + ", " + yr(c.seq1));
                line("vpsrlq $32, " + yr(c.seq1) + ", " + yr(c.seq1));
                line("vpmuludq " + yr(s.a) + ", " + yr(c.seq1) + ", " + yr(c.seq1));
                line("vmovdqa " + yr(s.a) + ", " + yr(c.seq2));
                line("vpsrlq $32, " + yr(c.seq2) + ", " + yr(c.seq2));
                line("vpmuludq " + yr(s.b) + ", " + yr(c.seq2) + ", " + yr(c.seq2));
                line("vpaddq " + yr(c.seq2) + ", " + yr(c.seq1) + ", " + yr(c.seq1));
                line("vpsllq $32, " + yr(c.seq1) + ", " + yr(c.seq1));
                line("vpmuludq " + yr(s.b) + ", " + yr(s.a) + ", " + yr(s.dst));
                line("vpaddq " + yr(c.seq1) + ", " + yr(s.dst) + ", " + yr(s.dst));
                break;
            case FStep::IDiv:
                if (s.kind == FStep::IDiv && s.fast) {
                    if (s.sh == 0) line("vmovdqa " + yr(s.a) + ", " + yr(s.dst));
                    else line("vpsrlq $" + std::to_string(s.sh) + ", " + yr(s.a) +
                              ", " + yr(s.dst));
                    break;
                }
                if (s.sh == 0) {
                    line("vmovdqa " + yr(s.a) + ", " + yr(s.dst));
                    break;
                }
                // floor(x / 2^m)：按 2 的补码恒等式合成（AVX2 无 64 位算术右移）。
                line("vpsrad $31, " + yr(s.a) + ", " + yr(c.seq1));
                line("vpshufd $245, " + yr(c.seq1) + ", " + yr(c.seq1));
                line("vpsllq $" + std::to_string(64 - s.sh) + ", " + yr(c.seq1) + ", " +
                     yr(c.seq1));
                line("vpsrlq $" + std::to_string(s.sh) + ", " + yr(s.a) + ", " + yr(s.dst));
                line("vpor " + yr(c.seq1) + ", " + yr(s.dst) + ", " + yr(s.dst));
                break;
            case FStep::IMod:
                if (s.sh == 0) {
                    line("vpxor " + yr(s.dst) + ", " + yr(s.dst) + ", " + yr(s.dst));
                    break;
                }
                line("vpsllq $" + std::to_string(64 - s.sh) + ", " + yr(s.a) + ", " +
                     yr(s.dst));
                line("vpsrlq $" + std::to_string(64 - s.sh) + ", " + yr(s.dst) + ", " +
                     yr(s.dst));
                break;
            case FStep::Conv:
                if (s.fast) {
                    // intfast：4 个 i64 lane 的低 32 位（dword 0/2/4/6）聚成 4 个
                    // i32 后一次 cvtdq2pd（非负且 < 2^31，精确）。
                    line("vpshufd $136, " + yr(s.a) + ", " + yr(s.dst));
                    line("vextracti128 $1, " + yr(s.dst) + ", " + xr(fscr));
                    line("vpunpcklqdq " + xr(fscr) + ", " + xr(s.dst) + ", " + xr(fscr));
                    line("vcvtdq2pd " + xr(fscr) + ", " + yr(s.dst));
                    break;
                }
                // 通用折算：hi_s*2^32 + lo_u，中间量全精确、末条单次舍入 =
                // cvtsi2sdq（与 SSE2 同一推导，任意 i64 含 INT64_MIN）。
                line("vpshufd $221, " + yr(s.a) + ", " + yr(c.seq2));
                line("vextracti128 $1, " + yr(c.seq2) + ", " + xr(fscr));
                line("vpunpcklqdq " + xr(fscr) + ", " + xr(c.seq2) + ", " + xr(c.seq2));
                line("vcvtdq2pd " + xr(c.seq2) + ", " + yr(c.seq2));
                line("vmulpd " + yr(c.two32) + ", " + yr(c.seq2) + ", " + yr(c.seq2));
                line("vpsrad $31, " + yr(s.a) + ", " + yr(c.seq1));
                line("vpshufd $136, " + yr(c.seq1) + ", " + yr(c.seq1));
                line("vextracti128 $1, " + yr(c.seq1) + ", " + xr(fscr));
                line("vpunpcklqdq " + xr(fscr) + ", " + xr(c.seq1) + ", " + xr(fscr));
                line("vcvtdq2pd " + xr(fscr) + ", " + yr(c.seq1));
                line("vmulpd " + yr(c.two32) + ", " + yr(c.seq1) + ", " + yr(c.seq1));
                line("vpshufd $136, " + yr(s.a) + ", " + yr(s.dst));
                line("vextracti128 $1, " + yr(s.dst) + ", " + xr(fscr));
                line("vpunpcklqdq " + xr(fscr) + ", " + xr(s.dst) + ", " + xr(fscr));
                line("vcvtdq2pd " + xr(fscr) + ", " + yr(s.dst));
                line("vsubpd " + yr(c.seq1) + ", " + yr(s.dst) + ", " + yr(s.dst));
                line("vaddpd " + yr(c.seq2) + ", " + yr(s.dst) + ", " + yr(s.dst));
                break;
            case FStep::FAdd:
                line("vaddpd " + yr(s.b) + ", " + yr(s.a) + ", " + yr(s.dst));
                break;
            case FStep::FSub:
                line("vsubpd " + yr(s.b) + ", " + yr(s.a) + ", " + yr(s.dst));
                break;
            case FStep::FMul:
                line("vmulpd " + yr(s.b) + ", " + yr(s.a) + ", " + yr(s.dst));
                break;
            case FStep::FDiv:
                line("vdivpd " + yr(s.b) + ", " + yr(s.a) + ", " + yr(s.dst));
                break;
            case FStep::Store:
                line("vmovupd " + yr(s.src) + ", " +
                     mem_op(s.off * 8, s.base, c.jreg, 8));
                break;
            case FStep::Red: {
                // 保序提取累加：acc OP= e0; acc OP= e1; acc OP= e2; acc OP= e3。
                // 每条都是单条标量 IEEE 运算、顺序与标量/2-lane 逐位一致。
                const std::string acc = xr(s.src);
                const std::string fop = s.is_sub ? "vsubsd " : "vaddsd ";
                line(fop + xr(s.expr) + ", " + acc + ", " + acc);
                line("vunpckhpd " + xr(s.expr) + ", " + xr(s.expr) + ", " + xr(fscr));
                line(fop + xr(fscr) + ", " + acc + ", " + acc);
                line("vextractf128 $1, " + yr(s.expr) + ", " + xr(fscr));
                line(fop + xr(fscr) + ", " + acc + ", " + acc);
                line("vunpckhpd " + xr(fscr) + ", " + xr(fscr) + ", " + xr(fscr));
                line(fop + xr(fscr) + ", " + acc + ", " + acc);
                break;
            }
        }
    }
    if (c.has_j)
        line("vpaddq " + k4444 + "(%rip), " + yr(c.jvec) + ", " + yr(c.jvec));
    emit_imm(MOp::kAddq, 4, c.jreg);                    // j += 4
    if (c.j_stack) emit2(MOp::kMovq, c.jreg, c.jloc);
    emit2(MOp::kLeaq, op_mem(c.jreg, 3), kRax);
    emit2(MOp::kCmpq, c.n_op, kRax);
    emit_jmp(MOp::kJl, v4);
    line("vzeroupper");
    emit_jmp(MOp::kJmp, *vexit);
    return true;
}

}  // namespace pyadamas
