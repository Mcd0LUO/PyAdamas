// backend/mir_emit.cpp —— MIR → x86-64 asm 发射（AsmGen 成员实现）
//
// 这是 MIR 唯一依赖发射器的文件。支持子集内的指令原生发射；其余指令走
// Fallback：先把该指令的操作数物化回各自 vreg 栈槽，再调用旧 AsmGen::gen_inst，
// 最后把 dst 从栈槽装回 RA 给它的寄存器。语义零重复实现，是「分批迁移、
// 其余回退旧路径」的接缝（设计文档 §5）。
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <memory>
#include <charconv>
#include <algorithm>
#include <climits>
#include <vector>

#include "backend/impl.h"

namespace pyadamas {

namespace {
constexpr int kMirXmmPool = 5;  // 与 mir.cpp 的 linear_scan_allocate 对齐
bool mir_debug_env() {
    const char* e = std::getenv("PYADAMAS_MIR_DEBUG");
    return e && e[0] != '\0' && std::string_view(e) != "0";
}

// P-A2 实验开关（默认关）：关闭「MIR 必慢」函数门槛，回到首版「支持子集
// 就接 MIR」。只在继续优化 fallback/向量化接线时用；默认安全模式见
// mir_profit_gate()。会改变生成代码，因此参与模块缓存键。
bool mir_aggressive_env() {
    const char* e = std::getenv("PYADAMAS_MIR_AGGRESSIVE");
    return e && e[0] != '\0' && std::string_view(e) != "0";
}

// P10 实验开关（默认关；只在 PYADAMAS_MIR=1 时有效）：块级混合发射。
// =1 时「含不支持指令的基本块」整块交给旧发射器（gen_block），进入前把该块
// live-in 的 RA 寄存器值物化回各自 vreg 栈槽，块末（终止指令之前）再把
// live-out 值装回 RA 寄存器；纯原生块继续走 MIR。默认关 → PYADAMAS_MIR=1
// 的产物与 P-A2 逐字节相同（回归口径）。会改变生成代码，因此参与缓存键。
bool mir_block_env() {
    const char* e = std::getenv("PYADAMAS_MIR_BLOCK");
    return e && e[0] != '\0' && std::string_view(e) != "0";
}

// 安全模式门槛：返回非空 = 该函数默认不走 MIR（整函数回退旧发射器）。
//
// 首版（P6）实测 nbody +42%、spectral +75% 的指令数，根因不是「MIR 不进
// 向量化」一句话，而是两条结构性损失：
//   1) MIR 函数不经过 gen_block，所以 try_vect_loop 不执行 —— 默认向量化
//      （-O2 默认开）能覆盖的热循环整段丢失。spectral 的 mul_ata/mul_a 内层
//      归约被默认路径编成 SSE2 2-lane 且把 eval_a 公式内联，MIR 路径退回
//      标量 + 真调用（eval_a 7.2M 次，43.6% 的总 Ir）。
//   2) 每条 Fallback 必须把寄存器操作数写回 vreg 栈槽（旧发射器只读栈槽），
//      且清空 const_val_/global_imm_ 后旧发射器看不到 MIR 的立即数折叠 ——
//      eval_a 里的 `// 2` 从一条 sarq 退化成带除零/溢出检查的通用 idiv 序列。
//      循环内的 fallback 代价按行程数放大（nbody advance 内层每轮 10 次
//      list 访问 + 1 次 sqrt 调用）。
// 这两项在「有回边的函数 + fallback 落在循环里」时是结构性亏损，靠 RA 的
// 寄存器收益补不回来；门槛把它们挡在 MIR 之外，保证 PYADAMAS_MIR=1 不慢于
// 默认。收益侧留给 P-A2 后续（fallback 物化改造 / 槽提升 / 向量化接线）。
const char* mir_profit_gate(const IRFunction& f, const mir::Plan& plan) {
    const int nb = static_cast<int>(f.blocks.size());
    // 回边：块末尾跳转目标 ≤ 当前块号。IR 块按支配序/源序排列，反向跳即回边。
    // 用 [target, bi] 区间保守近似循环体（不做支配分析，只会多判，安全）。
    std::vector<int> loop_lo(static_cast<size_t>(nb), INT_MAX);
    bool has_back_edge = false;
    for (int bi = 0; bi < nb; ++bi) {
        const Block& b = f.blocks[static_cast<size_t>(bi)];
        if (b.insts.empty()) continue;
        const Inst& t = b.insts.back();
        auto mark = [&](int32_t target) {
            if (target < 0 || target >= nb || target > bi) return;
            has_back_edge = true;
            int& lo = loop_lo[static_cast<size_t>(bi)];
            lo = std::min(lo, static_cast<int>(target));
        };
        if (t.op == IrOp::Jump) {
            mark(t.target);
        } else if (t.op == IrOp::Branch) {
            mark(t.target);
            mark(t.target2);
        }
    }
    std::vector<char> in_loop(static_cast<size_t>(nb), 0);
    for (int bi = 0; bi < nb; ++bi) {
        const int lo = loop_lo[static_cast<size_t>(bi)];
        if (lo == INT_MAX) continue;
        for (int k = lo; k <= bi; ++k) in_loop[static_cast<size_t>(k)] = 1;
    }
    // 门槛 A：循环内出现 Fallback（每条 fallback 的物化/常量识别损失乘行程
    // 数）；或 fallback 密度 > 5%（每 20 条 IR 指令至少 1 条 fallback）。
    for (size_t bi = 0; bi < plan.fn.blocks.size(); ++bi) {
        if (bi < in_loop.size() && in_loop[bi] == 0) continue;
        for (const mir::Inst& in : plan.fn.blocks[bi].insts)
            if (in.op == mir::Op::Fallback) return "fallback in loop";
    }
    if (plan.fallback_count > 0 && plan.fallback_count * 20 > plan.fn.n_pos)
        return "fallback density > 5%";
    // 门槛 B：可向量化热循环（回边 + 浮点数组访问）。默认向量化只挂在旧
    // gen_block 上；MIR 接不到就是净损失。
    if (has_back_edge) {
        for (const Block& b : f.blocks) {
            for (const Inst& in : b.insts) {
                switch (in.op) {
                    case IrOp::IndexLoad:
                    case IrOp::IndexLoadUnchecked:
                    case IrOp::IndexStore:
                    case IrOp::IndexStoreUnchecked:
                        if (in.ty && in.ty->kind == TyKind::Float)
                            return "vectorizable fp array loop";
                        break;
                    default:
                        break;
                }
            }
        }
    }
    return nullptr;
}

// ── P10：块级混合发射的门槛 ──────────────────────────────────
//
// 思路：P-A2 的「门槛 A」（循环内 fallback / fallback 密度 > 5% → 整函数回退）
// 改成按块回退——含 Fallback 的块整块交给旧发射器，纯原生块继续走 MIR。
// 但「向量化保护」保留：MIR 路径不经过 gen_block，接不到 try_vect_loop，
// 默认路径能向量化的循环一旦被混合块拆掉就是净亏损。
//
// 本轮口径（保守）：**有回边的函数整段回退**。通用向量化（vect_planner）与
// 掩码向量化（masked）都挂在循环上；要逐循环证明「这个循环不会被向量化」
// 需要复刻两套 matcher 的判据，漏一个就是静默的性能回退。所以块级混合先
// 只用于无回边函数（分支/递归/直线代码），nbody/spectral 这类循环基准因此
// 与默认 asm 逐字节相同。下一步若要覆盖循环，走「按块标记 VECT + 把
// try_vect_loop 接进混合旧块」，见 docs/arch/26-mir-design.md。
const char* mir_gate_vect_whole(const IRFunction& f, bool has_back_edge) {
    if (!has_back_edge) return nullptr;
    for (const Block& b : f.blocks) {
        for (const Inst& in : b.insts) {
            switch (in.op) {
                case IrOp::IndexLoad:
                case IrOp::IndexLoadUnchecked:
                case IrOp::IndexStore:
                case IrOp::IndexStoreUnchecked:
                    if (in.ty && in.ty->kind == TyKind::Float)
                        return "vectorizable fp array loop";
                    break;
                default:
                    break;
            }
        }
    }
    return nullptr;
}

const char* mir_hybrid_gate(const IRFunction& f, const mir::Plan& plan) {
    const int nb = static_cast<int>(f.blocks.size());
    bool has_back_edge = false;
    for (int bi = 0; bi < nb && !has_back_edge; ++bi) {
        const Block& b = f.blocks[static_cast<size_t>(bi)];
        if (b.insts.empty()) continue;
        const Inst& t = b.insts.back();
        auto mark = [&](int32_t target) {
            if (target >= 0 && target < nb && target <= bi) has_back_edge = true;
        };
        if (t.op == IrOp::Jump) {
            mark(t.target);
        } else if (t.op == IrOp::Branch) {
            mark(t.target);
            mark(t.target2);
        }
    }
    if (const char* why = mir_gate_vect_whole(f, has_back_edge)) return why;
    // 向量化保护（保守口径）：有回边的函数整段回退。
    if (has_back_edge) return "hybrid: function has loop (SIMD protection)";
    // 至少一旧一原，才谈得上「混合」。
    if (plan.n_old_blocks == 0) return "hybrid: no fallback block";
    if (plan.n_native_blocks == 0) return "hybrid: all blocks need old emitter";
    return nullptr;
}
}  // namespace

void AsmGen::set_mir(bool v) { ra_.mir_enabled = v; }

// 值 v 的当前机器位置：RA 分配的寄存器优先，否则它自己的 vreg 栈槽。
MOperand AsmGen::mir_mop(int32_t v) const {
    const mir::Allocation& al = ra_.mir_plan->alloc;
    if (v >= 0 && static_cast<size_t>(v) < al.gpr.size()) {
        if (al.gpr[static_cast<size_t>(v)] >= 0)
            return mreg_operand(mreg_from_name(kSlotRegs()[al.gpr[static_cast<size_t>(v)]]));
        if (al.xmm[static_cast<size_t>(v)] >= 0)
            return mreg_operand(mreg_from_name(kFpTempRegs[al.xmm[static_cast<size_t>(v)]]));
    }
    return vreg_mem_[static_cast<size_t>(v)];
}

// MIR 前置条件：没有 tag / EH / 生成器侧信道，且函数在支持子集内。
bool AsmGen::prepare_mir(const IRFunction& f) {
    ra_.mir_plan.reset();
    if (!ra_.mir_enabled) return false;
    if (f.is_generator || f.has_handlers || !f.eh_regions.empty()) return false;
    // tag 侧信道：MIR 原生指令不维护 tag 字/直调 tag ABI，一律回退旧路径。
    if (tag_.tags_enabled || tag_.n_tag_words != 0) return false;
    if (func_ptag_words() != 0) return false;
    auto plan = std::make_unique<mir::Plan>();
    std::string err;
    if (!mir::build_plan(f, plan.get(), &err)) {
        if (mir_debug_env())
            std::fprintf(stderr, "[mir] skip %s: %s\n", f.name.c_str(), err.c_str());
        return false;
    }
    // P-A2：默认安全模式只让「MIR 不会比旧路径慢」的函数走 MIR。
    if (!mir_aggressive_env()) {
        if (const char* why = mir_profit_gate(f, *plan)) {
            // P10：块级混合发射。门槛 A 失败的函数不再整段回退，而是按块
            // 混合（含 Fallback 的块走旧发射器、纯原生块走 MIR）；门槛 B 与
            // 混合模式的向量化风险保护由 mir_hybrid_gate 把守。
            if (!mir_block_env()) {
                if (mir_debug_env())
                    std::fprintf(stderr, "[mir] skip %s: profit gate: %s\n",
                                 f.name.c_str(), why);
                return false;
            }
            if (const char* hwhy = mir_hybrid_gate(f, *plan)) {
                if (mir_debug_env())
                    std::fprintf(stderr, "[mir] skip %s: %s\n", f.name.c_str(), hwhy);
                return false;
            }
            plan->hybrid = true;  // 按块混合发射（见 emit_mir_body）
        }
    }
    n_saved_regs_ = plan->alloc.n_gpr;
    if (mir_debug_env())
        std::fprintf(stderr,
                     "[mir] %s: %s mode=%s blocks=%d(native=%d old=%d) insts=%d, "
                     "%d fallback, gpr=%d xmm=%d spills=%d saved_pos=%lld\n",
                     f.name.c_str(), plan->fn.supported ? "ok" : "no",
                     plan->hybrid ? "hybrid" : "mirstrict",
                     static_cast<int>(plan->fn.blocks.size()), plan->n_native_blocks,
                     plan->n_old_blocks, plan->fn.n_pos, plan->fallback_count,
                     plan->alloc.n_gpr, plan->alloc.n_xmm, plan->alloc.spills,
                     static_cast<long long>(plan->saved_positions));
    ra_.mir_plan = std::move(plan);
    return true;
}

void AsmGen::emit_mir_inst(const mir::Inst& in) {
    const mir::Allocation& al = ra_.mir_plan->alloc;
    auto gpr_loc = [&](int32_t v) -> const MOperand* {
        if (v < 0 || static_cast<size_t>(v) >= al.gpr.size()) return nullptr;
        if (al.gpr[static_cast<size_t>(v)] < 0) return nullptr;
        return &mreg_operand(mreg_from_name(kSlotRegs()[al.gpr[static_cast<size_t>(v)]]));
    };
    auto xmm_loc = [&](int32_t v) -> const MOperand* {
        if (v < 0 || static_cast<size_t>(v) >= al.xmm.size()) return nullptr;
        if (al.xmm[static_cast<size_t>(v)] < 0) return nullptr;
        return &mreg_operand(mreg_from_name(kFpTempRegs[al.xmm[static_cast<size_t>(v)]]));
    };
    auto cur = [&](int32_t v) { return mir_mop(v); };
    const IRFunction& f = *f_;
    const mir::Function& mfn = ra_.mir_plan->fn;
    auto is_imm = [&](int32_t v) {
        return v >= 0 && static_cast<size_t>(v) < mfn.immable.size() && mfn.immable[v] != 0;
    };
    auto cur_src = [&](int32_t v) -> MOperand {
        if (is_imm(v)) return op_imm(mfn.imm_val[static_cast<size_t>(v)]);
        return mir_mop(v);
    };
    if (in.line > 0) set_loc(in.line);
    switch (in.op) {
        case mir::Op::ConstInt: {
            if (is_imm(in.dst)) return;  // 折叠成 $imm：不发射定义
            MOperand d = cur(in.dst);
            if (in.imm >= INT32_MIN && in.imm <= INT32_MAX) {
                emit_imm(MOp::kMovq, in.imm, d);
            } else {
                emit_imm_hex(MOp::kMovabsq, static_cast<uint64_t>(in.imm), kRax);
                emit2(MOp::kMovq, kRax, d);
            }
            return;
        }
        case mir::Op::ConstFloat: {
            uint64_t bits = 0;
            std::memcpy(&bits, &in.fimm, sizeof(bits));
            emit_imm_hex(MOp::kMovabsq, bits, kRax);
            emit2(MOp::kMovq, kRax, cur(in.dst));
            return;
        }
        case mir::Op::ConstNone: {
            MOperand d = cur(in.dst);
            if (d.kind == MOperandKind::Reg) {
                emit2(MOp::kXorl, kEax, kEax);
                if (d.text != mreg_operand(kRax).text) emit2(MOp::kMovq, kRax, d);
            } else {
                emit_imm(MOp::kMovq, 0, d);
            }
            return;
        }
        case mir::Op::Mov:
            move_to(cur(in.dst), cur_src(in.a));
            return;
        case mir::Op::FMov:
            move_fp(cur(in.dst), cur(in.a));
            return;
        case mir::Op::Add:
        case mir::Op::Sub:
        case mir::Op::Mul:
        case mir::Op::BitAnd:
        case mir::Op::BitOr:
        case mir::Op::BitXor: {
            MOperand d = cur(in.dst);
            MOperand sa = cur_src(in.a);
            MOperand sb = cur_src(in.b);
            MOperand op = sa;
            if (d.kind != MOperandKind::Reg) {
                emit2(MOp::kMovq, sa, kRax);
                op = mreg_operand(kRax);
            } else {
                // 目标/左操作数都在寄存器：先抄左操作数（相等则免），运算落 d。
                // **op 必须跟随 d**——留在 sa 会把结果写进左操作数寄存器/内存，
                // 内存左操作数时更会生成 `addq mem, mem` 非法指令。
                if (d.text != sa.text) emit2(MOp::kMovq, sa, d);
                op = d;
            }
            const MOp mop = in.op == mir::Op::Add     ? MOp::kAddq
                            : in.op == mir::Op::Sub   ? MOp::kSubq
                            : in.op == mir::Op::Mul   ? MOp::kImulq
                            : in.op == mir::Op::BitAnd ? MOp::kAndq
                            : in.op == mir::Op::BitOr ? MOp::kOrq
                                                        : MOp::kXorq;
            // x86 没有 `imulq $imm, %reg` 两操作数形态：立即数经 %rcx 中转。
            if (in.op == mir::Op::Mul && sb.kind == MOperandKind::Imm) {
                emit2(MOp::kMovq, sb, kRcx);
                emit2(MOp::kImulq, kRcx, op);
            } else {
                emit2(mop, sb, op);
            }
            if (d.kind != MOperandKind::Reg) emit2(MOp::kMovq, kRax, d);
            return;
        }
        case mir::Op::Shl:
        case mir::Op::Shr: {
            MOperand d = cur(in.dst);
            MOperand sa = cur_src(in.a);
            MOperand sb = cur_src(in.b);
            MOperand op = sa;
            if (d.kind != MOperandKind::Reg) {
                emit2(MOp::kMovq, sa, kRax);
                op = mreg_operand(kRax);
            } else {
                if (d.text != sa.text) emit2(MOp::kMovq, sa, d);
                op = d;
            }
            emit2(MOp::kMovq, sb, kRcx);
            emit2(in.op == mir::Op::Shl ? MOp::kShlq : MOp::kSarq, kCl, op);
            if (d.kind != MOperandKind::Reg) emit2(MOp::kMovq, kRax, d);
            return;
        }
        case mir::Op::FAdd:
        case mir::Op::FSub:
        case mir::Op::FMul:
        case mir::Op::FDiv: {
            MOperand d = cur(in.dst);
            MOperand sa = cur(in.a);
            MOperand sb = cur(in.b);
            MOperand op = sa;
            if (d.kind != MOperandKind::Reg) {
                emit2(MOp::kMovsd, sa, kXmm0);
                op = mreg_operand(kXmm0);
            } else {
                if (d.text != sa.text) emit2(MOp::kMovsd, sa, d);
                op = d;
            }
            const MOp mop = in.op == mir::Op::FAdd   ? MOp::kAddsd
                            : in.op == mir::Op::FSub ? MOp::kSubsd
                            : in.op == mir::Op::FMul ? MOp::kMulsd
                                                      : MOp::kDivsd;
            emit2(mop, sb, op);
            if (d.kind != MOperandKind::Reg) emit2(MOp::kMovsd, kXmm0, d);
            return;
        }
        case mir::Op::Cmp: {
            MOperand sa = cur_src(in.a);
            MOperand sb = cur_src(in.b);
            const bool a_imm = sa.kind == MOperandKind::Imm;
            const bool a_mem = !a_imm && sa.kind != MOperandKind::Reg;
            const bool b_mem = sb.kind != MOperandKind::Reg &&
                              sb.kind != MOperandKind::Imm;
            if (a_imm) {
                emit2(MOp::kMovq, sa, kRax);
                emit2(MOp::kCmpq, sb, kRax);
            } else if (a_mem && b_mem) {
                emit2(MOp::kMovq, sa, kRax);
                emit2(MOp::kCmpq, sb, kRax);
            } else {
                emit2(MOp::kCmpq, sb, sa);
            }
            const auto cop = static_cast<CmpKind>(in.sub);
            const MOp setop = cop == CmpKind::Lt   ? MOp::kSetl
                              : cop == CmpKind::Le ? MOp::kSetle
                              : cop == CmpKind::Gt ? MOp::kSetg
                              : cop == CmpKind::Ge ? MOp::kSetge
                              : cop == CmpKind::Eq ? MOp::kSete
                                                    : MOp::kSetne;
            emit1(setop, kAl);
            emit2(MOp::kMovzbq, kAl, kRax);
            move_to(cur(in.dst), mreg_operand(kRax));
            return;
        }
        case mir::Op::FCmp: {
            MOperand sa = cur(in.a);
            MOperand sb = cur(in.b);
            if (sa.kind == MOperandKind::Reg) {
                emit2(MOp::kUcomisd, sb, sa);
            } else {
                emit2(MOp::kMovsd, sa, kXmm0);
                emit2(MOp::kUcomisd, sb, kXmm0);
            }
            const auto cop = static_cast<CmpKind>(in.sub);
            switch (cop) {
                case CmpKind::Lt:
                    emit1(MOp::kSetb, kAl);
                    emit1(MOp::kSetnp, kCl);
                    emit2(MOp::kAndb, kCl, kAl);
                    break;
                case CmpKind::Le:
                    emit1(MOp::kSetbe, kAl);
                    emit1(MOp::kSetnp, kCl);
                    emit2(MOp::kAndb, kCl, kAl);
                    break;
                case CmpKind::Gt: emit1(MOp::kSeta, kAl); break;
                case CmpKind::Ge: emit1(MOp::kSetae, kAl); break;
                case CmpKind::Eq:
                    emit1(MOp::kSete, kAl);
                    emit1(MOp::kSetnp, kCl);
                    emit2(MOp::kAndb, kCl, kAl);
                    break;
                case CmpKind::Ne:
                    emit1(MOp::kSetne, kAl);
                    emit1(MOp::kSetp, kCl);
                    emit2(MOp::kOrb, kCl, kAl);
                    break;
            }
            emit2(MOp::kMovzbq, kAl, kRax);
            move_to(cur(in.dst), mreg_operand(kRax));
            return;
        }
        case mir::Op::Neg:
        case mir::Op::BitNot: {
            MOperand d = cur(in.dst);
            MOperand sa = cur_src(in.a);
            MOperand op = sa;
            if (d.kind != MOperandKind::Reg) {
                emit2(MOp::kMovq, sa, kRax);
                op = mreg_operand(kRax);
            } else {
                if (d.text != sa.text) emit2(MOp::kMovq, sa, d);
                op = d;
            }
            emit1(in.op == mir::Op::Neg ? MOp::kNegq : MOp::kNotq, op);
            if (d.kind != MOperandKind::Reg) emit2(MOp::kMovq, kRax, d);
            return;
        }
        case mir::Op::Not: {
            MOperand sa = cur_src(in.a);
            if (sa.kind == MOperandKind::Imm) {
                emit_imm(MOp::kMovq, sa.imm == 0 ? 1 : 0, cur(in.dst));
                return;
            }
            emit_imm(MOp::kCmpq, 0, sa);
            emit1(MOp::kSete, kAl);
            emit2(MOp::kMovzbq, kAl, kRax);
            move_to(cur(in.dst), mreg_operand(kRax));
            return;
        }
        case mir::Op::LoadSlot: {
            const MOperand& s = slot_mop(in.slot);
            const bool fp = in.slot >= 0 &&
                            static_cast<size_t>(in.slot) < f.slot_ty.size() &&
                            f.slot_ty[static_cast<size_t>(in.slot)] &&
                            f.slot_ty[static_cast<size_t>(in.slot)]->kind == TyKind::Float;
            MOperand d = cur(in.dst);
            if (fp) {
                if (d.kind != MOperandKind::Reg && s.kind != MOperandKind::Reg) {
                    emit2(MOp::kMovsd, s, kXmm0);
                    emit2(MOp::kMovsd, kXmm0, d);
                } else {
                    move_fp(d, s);
                }
            } else if (d.kind != MOperandKind::Reg && s.kind != MOperandKind::Reg) {
                emit2(MOp::kMovq, s, kRax);
                emit2(MOp::kMovq, kRax, d);
            } else {
                move_to(d, s);
            }
            return;
        }
        case mir::Op::StoreSlot: {
            const MOperand& s = slot_mop(in.slot);
            const bool fp = in.slot >= 0 &&
                            static_cast<size_t>(in.slot) < f.slot_ty.size() &&
                            f.slot_ty[static_cast<size_t>(in.slot)] &&
                            f.slot_ty[static_cast<size_t>(in.slot)]->kind == TyKind::Float;
            MOperand v = cur_src(in.a);
            if (v.kind == MOperandKind::Imm) {
                emit_imm(MOp::kMovq, v.imm, s);
                return;
            }
            if (fp) {
                if (v.kind != MOperandKind::Reg && s.kind != MOperandKind::Reg) {
                    emit2(MOp::kMovsd, v, kXmm0);
                    emit2(MOp::kMovsd, kXmm0, s);
                } else {
                    move_fp(s, v);
                }
            } else {
                move_to(s, v);
            }
            return;
        }
        case mir::Op::Branch: {
            MOperand c = cur_src(in.a);
            if (c.kind == MOperandKind::Imm) {
                const int32_t t = c.imm != 0 ? in.target : in.target2;
                if (t != cur_block_ + 1) emit_jmp(MOp::kJmp, block_label(t));
                return;
            }
            emit_imm(MOp::kCmpq, 0, c);
            if (in.target2 == cur_block_ + 1) {
                emit_jmp(MOp::kJne, block_label(in.target));
            } else if (in.target == cur_block_ + 1) {
                emit_jmp(MOp::kJe, block_label(in.target2));
            } else {
                emit_jmp(MOp::kJne, block_label(in.target));
                emit_jmp(MOp::kJmp, block_label(in.target2));
            }
            return;
        }
        case mir::Op::Jump:
            if (in.target != cur_block_ + 1) emit_jmp(MOp::kJmp, block_label(in.target));
            return;
        case mir::Op::Return: {
            if (in.a < 0) {
                emit2(MOp::kXorl, kEax, kEax);
            } else {
                const bool fp = static_cast<size_t>(in.a) < f.vreg_ty.size() &&
                                f.vreg_ty[static_cast<size_t>(in.a)] &&
                                f.vreg_ty[static_cast<size_t>(in.a)]->kind == TyKind::Float;
                MOperand s = cur_src(in.a);
                if (s.kind == MOperandKind::Imm) {
                    emit_imm(MOp::kMovq, s.imm, kRax);
                } else if (fp) {
                    if (s.text != mreg_operand(kXmm0).text) emit2(MOp::kMovsd, s, kXmm0);
                } else if (s.text != mreg_operand(kRax).text) {
                    emit2(MOp::kMovq, s, kRax);
                }
            }
            emit_epilogue();
            return;
        }
        case mir::Op::Fallback: {
            const bool fp_dst =
                in.dst >= 0 && static_cast<size_t>(in.dst) < f.vreg_ty.size() &&
                f.vreg_ty[static_cast<size_t>(in.dst)] &&
                f.vreg_ty[static_cast<size_t>(in.dst)]->kind == TyKind::Float;
            // 立即数折叠的值没有定义指令：先物化回自己的栈槽，旧发射器才读得到。
            for (int32_t v : in.uses)
                if (is_imm(v))
                    emit_imm(MOp::kMovq, mfn.imm_val[static_cast<size_t>(v)],
                             vreg_mem_[static_cast<size_t>(v)]);
            // 1) 操作数物化：寄存器里的操作数写回自己的栈槽（避免 stale）。
            for (int32_t v : in.uses) {
                if (const MOperand* g = gpr_loc(v))
                    emit2(MOp::kMovq, *g, vreg_mem_[static_cast<size_t>(v)]);
                else if (const MOperand* x = xmm_loc(v))
                    emit2(MOp::kMovsd, *x, vreg_mem_[static_cast<size_t>(v)]);
            }
            // 2) 清块内别名/常量/融合状态，保证旧发射器走保守路径。
            alias_.clear();
            const_val_.clear();
            dst_loc_.clear();
            block_stores_.clear();
            block_use_.reset_first_use();
            // 浮点 dst 的 fallback：旧发射器有路径假定 dst_mop 是可写的 xmm 寄存器
            // （如 gen_bin_fp 快路径 `move_fp(d, sa); emit2(kMulsd, sb, d)`）。MIR 下
            // dst 默认是 vreg 栈槽（内存），两步都会生成 SSE 非法编码。这里借一个
            // xmm 临时候选作 dst_loc_，emit 后把结果写回 vreg 栈槽。
            // 用 xmm3（fp 临时池首项）而非 xmm0-2：旧发射器把 xmm0-2 当固定 scratch。
            // 安全性：MIR 只给「区间内部不跨 fallback」的浮点值分 xmm，因此本指令位置
            // 不会有活着的 MIR 浮点寄存器值被借用的 xmm3 覆盖。
            if (fp_dst) dst_loc_ = mreg_operand(mreg_from_name(kFpTempRegs[0]));
            // 3) 交给旧发射器（唯一次语义实现）。
            gen_inst(*ra_.mir_plan->fn.ir_insts[static_cast<size_t>(in.ir_pos)]);
            if (fp_dst) {
                emit2(MOp::kMovsd, mreg_operand(mreg_from_name(kFpTempRegs[0])),
                      vreg_mem_[static_cast<size_t>(in.dst)]);
                dst_loc_.clear();
            }
            // 4) dst 在寄存器 → 从栈槽装回。
            if (in.dst >= 0) {
                if (const MOperand* g = gpr_loc(in.dst))
                    emit2(MOp::kMovq, vreg_mem_[static_cast<size_t>(in.dst)], *g);
                else if (const MOperand* x = xmm_loc(in.dst))
                    emit2(MOp::kMovsd, vreg_mem_[static_cast<size_t>(in.dst)], *x);
            }
            return;
        }
    }
}

void AsmGen::emit_mir_body() {
    const mir::Function& fn = ra_.mir_plan->fn;
    alias_.clear();
    const_val_.clear();
    global_imm_.clear();
    vreg_reg_.clear();
    dst_loc_.clear();
    // P-A2：把 MIR 的立即数折叠结果重新登记成旧发射器的整函数立即数表。
    // Fallback 仍会把操作数物化回栈槽（保守路径，行为不变），但旧发射器的
    // 常量识别（src_mop → global_imm_）恢复：`x // 2` 等常数除/取模重新走
    // 强度削减，而不是每条 fallback 都退化成通用 idiv 序列。
    for (size_t v = 0; v < fn.immable.size(); ++v)
        if (fn.immable[v] != 0)
            global_imm_[static_cast<VReg>(v)] = op_imm(fn.imm_val[v]);
    for (size_t bi = 0; bi < fn.blocks.size(); ++bi) {
        cur_block_ = static_cast<int>(bi);
        label(block_label(static_cast<int>(bi)));
        // P10 块级混合：含 Fallback 的块整块交给旧发射器，其余块走 MIR。
        if (ra_.mir_plan->hybrid && ra_.mir_plan->block_old[bi]) {
            emit_mir_old_block(bi);
        } else {
            for (const mir::Inst& in : fn.blocks[bi].insts) emit_mir_inst(in);
        }
    }
}

// ── P10：块级混合发射 ────────────────────────────────────────
//
// MIR 值的权威位置是 RA 分配的寄存器（区间内）；旧发射器只认 vreg 栈槽 与
// global_imm_。所以跨进/跨出旧块时要做一次位置转换：
//   进入旧块前：live-in 的寄存器值写成各自 vreg 栈槽（Mem 类值栈槽本来就是
//               权威位置，不动；立即数折叠值没有定义指令，也补写一次）。
//   离开旧块前（终止指令之前）：vreg 栈槽装回 RA 寄存器。
// 旧块内部由 gen_block 按旧路径重建块内状态，不依赖任何 MIR 状态。
void AsmGen::mir_transfer_live(const std::vector<uint64_t>& bm, bool to_slot) {
    const mir::Plan& plan = *ra_.mir_plan;
    const mir::Function& mfn = plan.fn;
    const mir::Allocation& al = plan.alloc;
    const size_t nv = mfn.klass.size();
    for (size_t w = 0; w < bm.size(); ++w) {
        uint64_t bits = bm[w];
        while (bits != 0) {
            const unsigned bit = static_cast<unsigned>(__builtin_ctzll(bits));
            bits &= bits - 1;
            const size_t v = w * 64 + bit;
            if (v >= nv) break;
            const bool imm = v < mfn.immable.size() && mfn.immable[v] != 0;
            if (to_slot) {
                if (imm) {
                    emit_imm(MOp::kMovq, mfn.imm_val[v], vreg_mem_[v]);
                    continue;
                }
                if (al.gpr[v] >= 0)
                    emit2(MOp::kMovq,
                          mreg_operand(mreg_from_name(
                              kSlotRegs()[static_cast<size_t>(al.gpr[v])])),
                          vreg_mem_[v]);
                else if (al.xmm[v] >= 0)
                    emit2(MOp::kMovsd,
                          mreg_operand(mreg_from_name(
                              kFpTempRegs[static_cast<size_t>(al.xmm[v])])),
                          vreg_mem_[v]);
            } else {
                if (imm) continue;
                if (al.gpr[v] >= 0)
                    emit2(MOp::kMovq, vreg_mem_[v],
                          mreg_operand(mreg_from_name(
                              kSlotRegs()[static_cast<size_t>(al.gpr[v])])));
                else if (al.xmm[v] >= 0)
                    emit2(MOp::kMovsd, vreg_mem_[v],
                          mreg_operand(mreg_from_name(
                              kFpTempRegs[static_cast<size_t>(al.xmm[v])])));
            }
        }
    }
}

// 含 Fallback 的块整块交给旧发射器。进入前物化 live-in、块末（终止指令前）
// 装回 live-out；块主体是去掉终止指令的旧 Block 副本，终止指令单独 gen_inst。
void AsmGen::emit_mir_old_block(size_t bi) {
    const mir::Plan& plan = *ra_.mir_plan;
    const IRFunction& f = *f_;
    const Block& blk = f.blocks[bi];
    const size_t n = blk.insts.size();
    if (n == 0) return;
    alias_.clear();
    const_val_.clear();
    dst_loc_.clear();
    // 1) live-in 物化。
    mir_transfer_live(plan.lv.live_in[bi], true);
    // 2) 块主体按旧路径整块发射：gen_block 重建 alias_/const_val_/
    //    block_stores_/block_use_ 等块内状态并做旧路径融合。向量化显式关闭：
    //    混合函数的可向量化循环已在 prepare_mir 被整函数门槛挡住，混合块
    //    再跑 try_vect_loop 只会把 MIR 状态和向量化状态搅在一起。
    //    终止指令若与它前面一条构成旧路径的 Cmp;Branch 融合对，把 cmp 也排除
    //    在块主体外，后面用 gen_cmp_branch 一起发——分支密集函数（if/elif 链、
    //    递归基例判断）在旧路径里几乎都是这种形态，丢了融合会明显多指令。
    size_t body_n = n;
    bool fuse_cmp_branch = false;
    if (n >= 2 && can_fuse_branch(blk.insts[n - 2], blk.insts[n - 1])) {
        body_n = n - 2;
        fuse_cmp_branch = true;
    }
    if (n > 1 && body_n > 0) {
        Block body;
        body.id = blk.id;
        body.name = blk.name;
        body.insts.assign(blk.insts.begin(),
                          blk.insts.begin() + static_cast<std::ptrdiff_t>(body_n));
        alias_.clear();
        const_val_.clear();
        dst_loc_.clear();
        skip_vect_one_block_ = true;
        gen_block(body);
        skip_vect_one_block_ = false;
        // alias_/const_val_ 必须留给终止指令：与旧路径一致，块内最后一条
        // 指令可能把结果留在寄存器/立即数里（不写栈槽），紧随的 branch/return
        // 要靠这些块内状态读到正确值。只有 dst_loc_ 属于「下一条指令的落点」，
        // 必须清掉。
        dst_loc_.clear();
    }
    // 3) live-out 装回 RA 寄存器：必须在终止指令之前，终止指令可能是
    //    jump/branch，装回代码放在它后面就不可达了。
    mir_transfer_live(plan.lv.live_out[bi], false);
    // 4) 终止指令仍按旧路径发射（它可能是 fallback 形态的 branch）。
    if (fuse_cmp_branch) {
        cur_pos_ = static_cast<int>(n) - 2;
        dst_loc_.clear();
        set_loc(blk.insts[n - 2].line);
        gen_cmp_branch(blk.insts[n - 2], blk.insts[n - 1]);
    } else {
        cur_pos_ = static_cast<int>(n) - 1;
        dst_loc_.clear();
        gen_inst(blk.insts.back());
    }
    // 块边界清空块内状态（与旧路径 gen_block 的块边界语义一致）。
    alias_.clear();
    const_val_.clear();
    dst_loc_.clear();
}

}  // namespace pyadamas
