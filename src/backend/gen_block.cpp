// backend/gen_block.cpp —— 基本块发射（含融合/分支/命中补丁）
//
// 从 backend/block.cpp 拆出（R27，block.cpp 因四项 peephole 超过 1200 行硬限）。
// 语义逐字未改。
#include <charconv>

#include "backend/impl.h"
#include "backend/layout.h"

#include <algorithm>
#include <cctype>
#include <climits>
#include <cstdio>
#include <cstdlib>
#include <cstring>

namespace pyadamas {

// R31 PYADAMAS_IDX_BIN_MEM（默认开，=0 逐字节回退）：相邻两条 unchecked
// 下标访问（同一基址、常量下标，如元组字段对 `item[0] + item[1]`）的结果都只被
// 紧随的整数 Bin 读 → 两条元素装载都不发。第一条只发「基址 → data 指针」的
// 取址，两条都别名到各自元素的内存操作数，Bin 直接
// `movq m0,%rax; opq m1,%rax`（两条装载 + 结果落 vreg 槽 + 搬回 + 加 →
// 两条），同时去掉「store → load 转发」依赖链。判据只看 IR 结构，无程序/
// 名字/常量特判；见 docs/experiment-switches.md。
static bool idx_bin_mem_on() {
    static const bool on = [] {
        const char* v = std::getenv("PYADAMAS_IDX_BIN_MEM");
        return !(v != nullptr && v[0] == '0' && v[1] == '\0');
    }();
    return on;
}

// R33 PYADAMAS_LOAD_BIN_MEM（默认开，=0 逐字节回退）：单次使用的 unchecked
// 下标装载直接作为紧随整数 Bin 的内存操作数（判据是 gen_block 里的局部 lambda，
// 不占 AsmGen 方法预算）。见 docs/arch/79-r33-affine-ptr.md。
static bool load_bin_mem_on() {
    static const bool on = [] {
        const char* v = std::getenv("PYADAMAS_LOAD_BIN_MEM");
        return !(v != nullptr && v[0] == '0' && v[1] == '\0');
    }();
    return on;
}

void AsmGen::gen_block(const Block& b) {
        alias_.clear();
        const_val_.clear();

        // 向量化前奏（PYADAMAS_VECT 门控，默认开；0.480 起只剩通用路径）：
        // 匹配到可数循环的 map/reduction → 发「守卫 + 向量循环 + 跳标量尾」，
        // 随后照常发射原标量指令作尾循环/fallback；masked divergence 形状由
        // try_vect_loop 内部转到 backend/masked.cpp。不匹配零字节。
        try_vect_loop(b);

        // 预扫描：每个变量槽在本块内被 store 的位置，以及每个 vreg
        // 第一次被读的位置。LoadSlot 的别名只在「读之后、第一次赋值之前」
        // 成立；第一次赋值之后别名会读到新值。
        block_stores_.clear();
        block_use_.reset_first_use();
        for (int i = 0; i < static_cast<int>(b.insts.size()); ++i) {
            const Inst& in = b.insts[i];
            if (in.op == IrOp::StoreSlot) block_stores_[in.idx].push_back(i);
            VReg ops[3] = {in.a, in.b, in.c};
            for (VReg r : ops) block_use_.mark_first_use(r, i);
            for (VReg r : in.args) block_use_.mark_first_use(r, i);
        }

        // 每条指令执行后仍存活的浮点提升槽（live-after），调用点只保存
        // 这些槽。从块末尾倒推，遇到 store 清位、load 置位。
        //
        // **别名 load 的 use 点也是槽寄存器的一次读。**
        //
        // gen_load_slot 对「单次使用 + 块内 + 读后无赋值」的 load 不发
        // 指令，直接把 vreg 别名到槽寄存器。于是这个值在寄存器里一直活到
        // vreg 的**使用点**，而槽级活跃性只看见 load 那一点：s = s + f(x)
        // 的 load 在调用前、真正 readsd 在调用后，调用点掩码因此漏掉累加器，
        // 被调用者（自己也用 xmm8-15 提升）踩掉 —— 0.314 的 N19a：
        // det4(单位阵) 静默算成 0.0。这里把别名 vreg 的使用点补成一次读，
        // 位在「使用点之前、最近一次 store 之后」整段置位（store 仍清位，
        // 因为 store 会重写寄存器）。块内没有别名的 load 不置位。
        std::vector<uint8_t> fp_after;
        if (!ra_.fp_promoted_slots.empty() && !ra_.fp_live_off &&
            cur_block_ >= 0 && static_cast<size_t>(cur_block_) < ra_.fp_live_out.size()) {
            const size_t kf = ra_.fp_promoted_slots.size();
            fp_after.assign(b.insts.size() * kf, 0);
            std::vector<uint8_t> fp_alias_use(b.insts.size() * kf, 0);
            for (int k = 0; k < static_cast<int>(b.insts.size()); ++k) {
                const Inst& x = b.insts[static_cast<size_t>(k)];
                if (x.op != IrOp::LoadSlot || x.dst == kNoReg) continue;
                if (x.idx < 0 || x.idx >= static_cast<int>(ra_.slot_fpidx.size()))
                    continue;
                const int fi = ra_.slot_fpidx[static_cast<size_t>(x.idx)];
                if (fi < 0 || static_cast<size_t>(fi) >= kf) continue;
                // 别名只发生在单次使用上；跨块值/多次使用的值，load
                // 会真的写寄存器或内存，寄存器此后无人读。
                if (x.dst >= use_count_.size() || use_count_[x.dst] != 1 ||
                    cross_block_[x.dst])
                    continue;
                const int us = block_use_.first_use(x.dst);
                if (us < 0 || us <= k) continue;
                // 使用点前有对该槽的赋值 → gen_load_slot 判定 clobbered，
                // 不会别名（真的发了一次 mov），寄存器此后无人读。
                auto stv = block_stores_.find(x.idx);
                if (stv != block_stores_.end()) {
                    auto it = std::upper_bound(stv->second.begin(),
                                               stv->second.end(), k);
                    if (it != stv->second.end() && *it < us) continue;
                }
                fp_alias_use[static_cast<size_t>(us) * kf +
                             static_cast<size_t>(fi)] = 1;
            }
            std::vector<uint8_t> cur = ra_.fp_live_out[static_cast<size_t>(cur_block_)];
            for (int k = static_cast<int>(b.insts.size()) - 1; k >= 0; --k) {
                const size_t row = static_cast<size_t>(k) * kf;
                std::memcpy(&fp_after[row], cur.data(), kf);
                for (size_t j = 0; j < kf; ++j)
                    if (fp_alias_use[row + j]) cur[j] = 1;
                const Inst& x = b.insts[static_cast<size_t>(k)];
                if (x.idx >= 0 && x.idx < static_cast<int>(ra_.slot_fpidx.size())) {
                    int fi = ra_.slot_fpidx[static_cast<size_t>(x.idx)];
                    if (fi >= 0 && static_cast<size_t>(fi) < kf) {
                        if (x.op == IrOp::StoreSlot)
                            cur[static_cast<size_t>(fi)] = 0;
                        else if (x.op == IrOp::LoadSlot)
                            cur[static_cast<size_t>(fi)] = 1;
                    }
                }
            }
        }

        size_t forwarded_load = b.insts.size();
        bool forward_to_receiver = false;
        // R27 SLOT_FWD(2)：本块内要转发掉的那个 load.slot 的指令下标
        // （由融合掉 store 的那次迭代设置，下一次迭代消费）。
        size_t fwd_load_at = b.insts.size();
        // R33（PYADAMAS_LOAD_BIN_MEM，默认开；=0 逐字节回退）：单次使用的
        // unchecked 下标装载只被紧随的整数 Bin 读 → 元素装载整条不发，别名
        // 到元素内存操作数（`orq (base,idx,8), %rax`）。写成块内局部 lambda
        // 不占 AsmGen 方法预算；判据见 docs/arch/79-r33-affine-ptr.md。
        // 用纯 IR 结构判据：中间只允许「发射 0 条」的槽读/常量，以及同组的
        // 其它 unchecked 装载（它们自己也会命中本判据、同样不发射）；raw
        // 装载要求基址已在寄存器、索引是寄存器/立即数（否则会经 scratch，
        // 两个装载的 scratch 会互相覆盖）；非 raw 的 data 指针走 scratch，
        // 只允许与消费者紧邻。
        auto fuse_load_bin_mem = [&](size_t li, size_t* j) -> bool {
            if (opt_ < 2 || !idx_fast_on() || !load_bin_mem_on()) return false;
            if (li + 1 >= b.insts.size()) return false;
            const Inst& ld = b.insts[li];
            if (ld.op != IrOp::IndexLoadUnchecked) return false;
            if (ld.dst == kNoReg || ld.dst >= use_count_.size()) return false;
            if (use_count_[ld.dst] != 1 || cross_block_[ld.dst]) return false;
            if (tag_.tags_enabled && vreg_tagged(ld.dst)) return false;
            TypePtr lt = ty_of(ld.dst);
            if (!lt || (lt->kind != TyKind::Int && lt->kind != TyKind::Bool))
                return false;
            if (is_fixed_int(lt)) return false;
            if (ld.raw_data_base) {
                if (src_mop(ld.a).kind != MOperandKind::Reg) return false;
                const MOperand& ix = src_mop(ld.b);
                if (ix.kind != MOperandKind::Reg && ix.kind != MOperandKind::Imm)
                    return false;
            }
            size_t jj = li + 1;
            int scanned = 0;
            while (jj < b.insts.size() && scanned < 4) {
                const Inst& x = b.insts[jj];
                if (x.op == IrOp::Bin && (x.a == ld.dst || x.b == ld.dst)) break;
                if (inst_emits_nothing_at(b, jj)) {
                    ++jj;
                    ++scanned;
                    continue;
                }
                if (x.op == IrOp::IndexLoadUnchecked && x.dst != kNoReg &&
                    x.dst < use_count_.size() && use_count_[x.dst] == 1 &&
                    !cross_block_[x.dst] && x.raw_data_base &&
                    src_mop(x.a).kind == MOperandKind::Reg) {
                    ++jj;
                    ++scanned;
                    continue;
                }
                return false;
            }
            if (jj >= b.insts.size()) return false;
            const Inst& nx = b.insts[jj];
            if (nx.op != IrOp::Bin || nx.dst == kNoReg || !nx.ty) return false;
            if (ir_is_float(nx.ty) || is_fixed_int(nx.ty)) return false;
            if (nx.ty->kind != TyKind::Int && nx.ty->kind != TyKind::Bool) return false;
            if (tag_.tags_enabled && is_unk_ty(ty_of(nx.dst))) return false;
            if (nx.a != ld.dst) {
                if (nx.b != ld.dst) return false;
                if (!bin_commutative(nx.bop) && nx.bop != BinKind::Sub) return false;
            }
            for (size_t k = li + 1; k < jj; ++k) {
                const Inst& x = b.insts[k];
                if (x.op != IrOp::IndexLoadUnchecked) continue;
                if (x.dst == kNoReg || x.dst >= use_count_.size()) return false;
                if (use_count_[x.dst] != 1 || cross_block_[x.dst]) return false;
                if (block_use_.first_use(x.dst) != static_cast<int>(jj)) return false;
            }
            if (!ld.raw_data_base && jj != li + 1) return false;
            *j = jj;
            return true;
        };

        size_t i = 0;
        while (i < b.insts.size()) {
            const Inst& in = b.insts[i];
            dst_loc_.clear();

            // R27 SLOT_FWD(2)：上一条 store.slot 的值仍在 %rax（见下面
            // fused_slot 的设置条件），紧跟的 load.slot 同槽 → 别名到 %rax，
            // 省掉一次槽装载。值的唯一使用点是紧邻的 Cmp（已在校验时确认）。
            if (i == fwd_load_at) {
                set_loc(in.line, in.debug_origin);
                comment_inst(in);
                alias_[in.dst] = "%rax";
                ++i;
                continue;
            }

            cur_pos_ = static_cast<int>(i);
            if (i == forwarded_load) {
                set_loc(in.line, in.debug_origin);
                comment_inst(in);
                if (forward_to_receiver) alias_[in.dst] = arg_reg_i(0);
                ++i;
                continue;
            }

            // R31 PYADAMAS_IDX_BIN_MEM（默认开）：见文件头开关注释。相邻两条
            // unchecked 下标（同一基址、常量下标）都只被紧随的整数 Bin 读时，
            // 两条元素装载都不发，别名到各自元素的内存操作数。
            if (idx_bin_mem_on() && idx_fast_on() && opt_ >= 2 &&
                i + 2 < b.insts.size()) {
                const Inst& l0 = b.insts[i];
                const Inst& l1 = b.insts[i + 1];
                const Inst& bn = b.insts[i + 2];
                auto pair_load_ok = [&](const Inst& x) {
                    if (x.op != IrOp::IndexLoadUnchecked || x.raw_data_base) return false;
                    if (x.dst == kNoReg ||
                        x.dst >= static_cast<VReg>(use_count_.size()) ||
                        x.dst >= static_cast<VReg>(cross_block_.size()))
                        return false;
                    if (use_count_[x.dst] != 1 || cross_block_[x.dst]) return false;
                    if (block_use_.first_use(x.dst) != static_cast<int>(i + 2)) return false;
                    if (tag_.tags_enabled && vreg_tagged(x.dst)) return false;
                    TypePtr t = ty_of(x.dst);
                    if (!t || (t->kind != TyKind::Int && t->kind != TyKind::Bool))
                        return false;
                    const MOperand& iop = src_mop(x.b);
                    return iop.kind == MOperandKind::Imm &&
                           iop.imm >= -(int64_t{1} << 28) &&
                           iop.imm <= (int64_t{1} << 28);
                };
                bool bin_ok = bn.op == IrOp::Bin && bn.dst != kNoReg && bn.ty &&
                              !ir_is_float(bn.ty) && !is_fixed_int(bn.ty);
                if (bin_ok) {
                    switch (bn.bop) {
                        case BinKind::Add:
                        case BinKind::Mul:
                        case BinKind::BitAnd:
                        case BinKind::BitOr:
                        case BinKind::BitXor:
                            break;
                        case BinKind::Sub:
                            if (!(bn.a == l0.dst && bn.b == l1.dst)) bin_ok = false;
                            break;
                        default:
                            bin_ok = false;
                            break;
                    }
                }
                if (bin_ok) {
                    const bool direct = bn.a == l0.dst && bn.b == l1.dst;
                    const bool swapped = bn.a == l1.dst && bn.b == l0.dst;
                    bin_ok = direct || (swapped && bin_commutative(bn.bop));
                }
                const MOperand& b0 = src_mop(l0.a);
                const MOperand& b1 = src_mop(l1.a);
                const bool base_ok =
                    (b0.kind == MOperandKind::Reg || b0.kind == MOperandKind::Mem) &&
                    (b1.kind == MOperandKind::Reg || b1.kind == MOperandKind::Mem) &&
                    b0.text == b1.text;
                if (bin_ok && base_ok && pair_load_ok(l0) && pair_load_ok(l1)) {
                    set_loc(l0.line, l0.debug_origin);
                    comment_inst(l0);
                    comment("idx bin pair -> mem operands (fused)");
                    // 第一条：只发「基址 → data 指针」取址，元素装载不发
                    //（gen_index_unchecked_load 的 kIdxMemCmpPending 早退路径）。
                    idx_fast_flags_ |= kIdxMemCmpPending;
                    gen_inst(l0);
                    const MOperand m0 = idx_mem_alias_;
                    // 第二条：复用第一条留在 scratch_ptr 的 data 指针（相邻、
                    // 同基址、常量下标 ⇒ 取址阶段不再发任何指令），元素装载不发。
                    idx_mem_alias_ = b0;
                    idx_fast_flags_ |=
                        kIdxMemCmpPending | kIdxUncheckedPrevOk | kIdxUncheckedReuse;
                    gen_inst(l1);
                    const MOperand m1 = idx_mem_alias_;
                    idx_fast_flags_ &=
                        ~(kIdxMemCmpPending | kIdxUncheckedPrevOk | kIdxUncheckedReuse);
                    idx_mem_alias_.clear();
                    alias_[l0.dst] = m0;
                    alias_[l1.dst] = m1;
                    i += 2;
                    continue;
                }
            }

            // R33（PYADAMAS_LOAD_BIN_MEM，默认开）：单次使用的 unchecked 下标装载
            // 只被紧随（中间只隔着不发射指令/同组装载）的整数 Bin 读 → 元素
            // 装载整条不发，别名到元素内存操作数（`orq (base,idx,8), %rax`）。
            if (i + 1 < b.insts.size()) {
                size_t lb_j = 0;
                if (fuse_load_bin_mem(i, &lb_j)) {
                    set_loc(in.line, in.debug_origin);
                    comment_inst(in);
                    comment("idx load -> bin mem operand (fused)");
                    idx_fast_flags_ |= kIdxMemBinPending;
                    gen_inst(in);
                    idx_fast_flags_ &= ~kIdxMemBinPending;
                    alias_[in.dst] =
                        idx_mem_alias_.empty() ? MOperand("%rax") : idx_mem_alias_;
                    idx_mem_alias_.clear();
                    ++i;
                    continue;
                }
            }

            // R26 PYADAMAS_LEN_CMP（默认开）：len(x) 结果只被紧邻 Cmp 读 →
            // 整条 Len 不发，vreg 别名到长度自己的内存操作数 (%base)，Cmp
            // 直接 cmpq (%base), reg（省掉「装机 + 读长度 + 落 vreg 槽」三条）。
            if (i + 1 < b.insts.size() && try_emit_len_cmp_fwd(in, b.insts[i + 1])) {
                ++i;
                continue;
            }

            // PYADAMAS_INT_TESTFUSE（默认开）：`x & M` / `x % 2^k` 的零值判定，
            // 或 R21 的 `(x % d) == 0`（d>1 奇数、x 可证非负）整除判定：Bin、
            // Cmp、Branch 三条合成「testq / 乘模逆 + 条件跳转」。判据与两种形态
            // 的数学依据见 fuse.cpp 的 zero_test_plan。整组在同一次循环里消费，
            // 不跨迭代留状态。
            {
                VReg zt_src = kNoReg;
                int64_t zt_mask = 0;
                uint64_t zt_inv = 0, zt_bound = 0;
                const int zt_kind =
                    (i + 2 < b.insts.size() &&
                     can_fuse_branch(b.insts[i + 1], b.insts[i + 2]))
                        ? zero_test_plan(in, b.insts[i + 1], &zt_src, &zt_mask, &zt_inv,
                                         &zt_bound)
                        : 0;
                if (zt_kind != 0) {
                    const Inst& cmp = b.insts[i + 1];
                    const Inst& br = b.insts[i + 2];
                    set_loc(in.line, in.debug_origin);
                    comment_inst(in);
                    const bool eq = cmp.cop == CmpKind::Eq;
                    MOp jcc = MOp::kJe, inv_jcc = MOp::kJne;
                    if (zt_kind == 1) {
                        comment(pa_format("{} -> testq zero-test (fused)", cmp.text()));
                        emit_imm(MOp::kTestq, zt_mask, src_mop(zt_src));
                        jcc = eq ? MOp::kJe : MOp::kJne;
                        inv_jcc = eq ? MOp::kJne : MOp::kJe;
                    } else {
                        comment(pa_format("{} -> mul-inverse divisibility test (fused)",
                                          cmp.text()));
                        const MOperand& xm = src_mop(zt_src);
                        if (xm.text != mreg_operand(kRax).text)
                            emit2(MOp::kMovq, xm, kRax);
                        // R26（PYADAMAS_DIVMEM，默认开）：两个 64 位魔数改放
                        // .rodata，以内存操作数直接参与 imulq/cmpq —— 循环里
                        // 从 4 条（movabsq×2 + imul + cmp）缩到 2 条，且不再
                        // 破坏 %rcx。COFF 回退旧形态。
                        if (div_mem_on() && gnu_cfi()) {
                            line("imulq " + emit_ro_const64(zt_inv, "zinv") +
                                 "(%rip), %rax");
                            line("cmpq " + emit_ro_const64(zt_bound, "zbnd") +
                                 "(%rip), %rax");
                        } else {
                            emit_imm_hex(MOp::kMovabsq, zt_inv, kRcx);
                            emit2(MOp::kImulq, kRcx, kRax);
                            emit_imm_hex(MOp::kMovabsq, zt_bound, kRcx);
                            emit2(MOp::kCmpq, kRcx, kRax);
                        }
                        // 乘积（模 2^64）<= bound（无符号）即整除。
                        jcc = eq ? MOp::kJbe : MOp::kJa;
                        inv_jcc = eq ? MOp::kJa : MOp::kJbe;
                    }
                    if (opt_ >= 2 && layout_next_is(br.target)) {
                        emit_jmp(inv_jcc, block_label(br.target2));
                    } else if (opt_ >= 2 && layout_next_is(br.target2)) {
                        emit_jmp(jcc, block_label(br.target));
                    } else {
                        emit_jmp(jcc, block_label(br.target));
                        emit_jmp(MOp::kJmp, block_label(br.target2));
                    }
                    i += 3;
                    continue;
                }
            }

            // 比较 + 分支连在一起时不需要把布尔值真的算出来
            if (i + 1 < b.insts.size() && can_fuse_branch(in, b.insts[i + 1])) {
                dst_loc_.clear();
                gen_cmp_branch(in, b.insts[i + 1]);
                i += 2;
                continue;
            }

            int fused_slot = -1;
            int fused_global = -1;
            bool fp_temp = false;
            bool bin_cmp_branch = false;
            bool int_bin_temp = false;
            bool bin_value_use = false;
            bool call_rax_temp = false;
            bool str_conv_arg = false;
            size_t stg_second_use = 0;
            MOperand bin_arg_tgt;  // PYADAMAS_CALL_LEA：可直入的整型实参寄存器
            // PYADAMAS_FWD_TEMP（默认开）：取值类指令结果免落临时槽。
            bool idx_load_cmp = false;   // IndexLoad 结果留在 %rax 供紧邻 Cmp
            // PYADAMAS_IDX_FAST：unchecked 下标元素只被紧邻 Cmp 读 → 整条装载免发。
            bool idx_load_mem_cmp = false;
            // 拷贝合并：目标值和左操作数被分到同一个临时寄存器时，直接原地
            // 算就行，不必再借 %xmm1 中转（否则还要多一条 movsd）。
            bool dst_coalesced =
                in.dst != kNoReg && in.a != kNoReg &&
                in.dst < static_cast<VReg>(vreg_reg_.size()) &&
                in.a < static_cast<VReg>(vreg_reg_.size()) &&
                !vreg_reg_[in.dst].empty() && vreg_reg_[in.dst] == vreg_reg_[in.a];
            if (i + 2 < b.insts.size() &&
                can_fuse_bin_cmp_branch(in, b.insts[i + 1], b.insts[i + 2])) {
                // Bin 结果留给紧随的 Cmp+Branch 直接用 %rax 比较。
                dst_loc_ = "%rax";
                bin_cmp_branch = true;
            } else if (i + 1 < b.insts.size() &&
                       can_fuse_int_bin_temp(in, b.insts[i + 1])) {
                // 整数 Bin 结果只被下一条 Bin 用：留在 %rax。
                dst_loc_ = "%rax";
                int_bin_temp = true;
            } else if (i + 1 < b.insts.size() &&
                       can_fuse_bin_value_use(in, b.insts[i + 1], &bin_arg_tgt)) {
                // 整数 Bin 结果只被紧邻的直接调用实参 / return 用：留在 %rax（R23：
                // 可直入整型实参寄存器），省掉「临时槽 store → 立刻 load」的往返。
                if (bin_arg_tgt.empty()) dst_loc_ = "%rax";
                else dst_loc_ = bin_arg_tgt;
                bin_value_use = true;
            } else if (i + 1 < b.insts.size() &&
                       can_fuse_str_convert_arg(in, b.insts[i + 1])) {
                // R15：str(int) 结果只被紧邻调用的实参用：留在 %rax。
                dst_loc_ = "%rax";
                str_conv_arg = true;
            } else if (can_fuse_call_result_bin(b, i)) {
                // 直接调用的单字整数返回只被后面的 Bin 用：返回值留在 %rax，
                // 跳过「返回值落临时槽 → Bin 再 load 回来」（fib 每调用 2 条）。
                dst_loc_ = "%rax";
                call_rax_temp = true;
            } else if (can_fuse_def_store_global_use(b, i, &stg_second_use)) {
                // R26 STG_FWD（默认开，见 fuse.cpp）：值留在 %rax、不落 vreg 栈槽。
                dst_loc_ = "%rax";
            } else if (i + 1 < b.insts.size() && can_fuse_global(in, b.insts[i + 1])) {
                fused_global = b.insts[i + 1].idx;
                dst_loc_ = "%rax";
            } else if (i + 1 < b.insts.size() && can_fuse(in, b.insts[i + 1])) {
                fused_slot = b.insts[i + 1].idx;
                // 提升到寄存器的槽直接写寄存器；没提升的槽也可以把
                // 结果直接落到变量内存，省掉「临时 vreg 槽 → 变量槽」。
                dst_loc_ = ra_.slot_reg[fused_slot].empty() ? slot_mop(fused_slot)
                                                         : ra_.slot_reg[fused_slot];
                // R27 SLOT_FWD(2)：store.slot s; load.slot s; <唯一读者>。
                // 生产者（str 下标取值）最后一步把 %rax 直接写进槽内存，
                // %rax 里仍是同一个值；紧跟的 load 若只被紧邻 Cmp 读，
                // 就可以别名到 %rax，省掉那次 mov 槽→寄存器。
                if (slot_fwd_on() && fused_slot >= 0 && i + 3 < b.insts.size() &&
                    ra_.slot_reg[fused_slot].empty() &&
                    (in.op == IrOp::IndexLoad) &&
                    b.insts[i + 2].op == IrOp::LoadSlot &&
                    b.insts[i + 2].idx == fused_slot &&
                    b.insts[i + 2].dst != kNoReg &&
                    static_cast<size_t>(b.insts[i + 2].dst) < use_count_.size() &&
                    use_count_[b.insts[i + 2].dst] == 1 &&
                    !cross_block_[b.insts[i + 2].dst] &&
                    block_use_.first_use(b.insts[i + 2].dst) ==
                        static_cast<int>(i + 3) &&
                    b.insts[i + 3].op == IrOp::Cmp &&
                    b.insts[i + 3].a == b.insts[i + 2].dst)
                    fwd_load_at = i + 2;
            } else if (!dst_coalesced && i + 2 < b.insts.size() &&
                       can_fuse_fp_temp(in, b.insts[i + 1]) &&
                       !can_fuse_fp_temp(b.insts[i + 1], b.insts[i + 2])) {
                // 下一条自己也要当临时结果时不能共用 %xmm1。
                dst_loc_ = "%xmm1";
                fp_temp = true;
            } else if (temp_fwd_on() && idx_fast_on() && idx_memcmp_on() &&
                       i + 1 < b.insts.size() &&
                       can_fuse_index_load_cmp_mem(in, b.insts[i + 1])) {
                // PYADAMAS_IDX_FAST：unchecked 下标（无调用、地址计算只写
                // ABI scratch）的元素只被紧邻 Cmp 读 → 元素装载整条不发，
                // 别名到元素自己的内存操作数，Cmp 直接比较该内存。
                // 地址计算与 Cmp 之间相隔 0 条指令，scratch 不会被改写。
                //
                // R25：本支必须排在下面 FWD_TEMP(1) 之前 —— 它的判据是
                // FWD_TEMP(1) 的真子集（多要求 op==IndexLoadUnchecked），
                // 而 FWD_TEMP(1) 也接受 IndexLoadUnchecked。R9 起次序颠倒，
                // 导致 unchecked 元素永远走「留 %rax」而 mem-cmp 从不生效。
                // PYADAMAS_IDX_MEMCMP=0 回到旧次序（A/B 与逐字节回退用）。
                dst_loc_ = "%rax";
                idx_load_mem_cmp = true;
                idx_fast_flags_ |= kIdxMemCmpPending;
            } else if (temp_fwd_on() && i + 1 < b.insts.size() &&
                       can_fuse_index_load_cmp(in, b.insts[i + 1])) {
                // PYADAMAS_FWD_TEMP(1)：a[i] 的元素值只被紧邻的 Cmp 读
                // （if a[i] == k 形态）。两条路径都把值落在 %rax，别名给
                // Cmp 后直接 cmpq，省掉「结果 -> vreg 槽 -> 槽读回」两条。
                dst_loc_ = "%rax";
                idx_load_cmp = true;
            }

            // PYADAMAS_FWD_TEMP(2)：单次使用的 load.global 只被紧邻的下一条
            // 指令读 -> 整条 load 不发，vreg 别名到全局自己的内存操作数
            // （xs.append(1) 这类每轮一次的「load 全局 -> 装实参」往返）。
            // 值只在相邻两条指令之间活着，消费者读到的是全局本身。
            if (fused_slot < 0 && fused_global < 0 && dst_loc_.empty() && fwd_global_on() &&
                i + 1 < b.insts.size() && can_fuse_load_global_direct(in, b.insts[i + 1])) {
                set_loc(in.line, in.debug_origin);
                comment_inst(in);
                comment("load.global -> direct operand (fwd)");
                alias_[in.dst] = global_mop(in.idx);
                ++i;
                continue;
            }

            // 常量干脆不生成指令，让使用者把它当立即数。`s += 1` 因此
            // 是 `addq $1, %rbx`，而不是「先 movq $1 到栈上再读回来」。
            // 只处理 32 位范围内的整数：x86 的 movq 立即数只有
            // 符号扩展的 32 位，更大的必须走 movabsq。跨块常量由
            // assign_global_vreg_regs 记进 global_imm_，整函数范围生效。
            if (fused_slot < 0 && is_deferable_const(in) &&
                (single_use_in_block(in.dst) || global_imm_.contains(in.dst))) {
                const_val_[in.dst] = op_imm(in.imm);
                ++i;
                continue;
            }

            if (!fp_after.empty()) {
                ra_.fp_spill_mask.assign(ra_.fp_promoted_slots.size(), 0);
                const size_t row = i * ra_.fp_promoted_slots.size();
                for (size_t j = 0; j < ra_.fp_spill_mask.size(); ++j)
                    ra_.fp_spill_mask[j] = static_cast<char>(fp_after[row + j]);
                ra_.fp_mask_valid = true;
            }
            // R22：相邻两条 unchecked 下标访问同一基址（`a[0] + a[1]`）时，
            // 第二条复用第一条留在 scratch_ptr 里的 data 指针（省 2 条/对）。
            // 相邻性就在这里保证：只认 i-1 是 IndexLoadUnchecked 且基址
            // vreg 相同；是否真能复用由 gen_index_unchecked_load 用
            // idx_unchecked_prev_ok_ 再确认（目标写 scratch 时自动放弃）。
            idx_fast_flags_ &= ~kIdxUncheckedReuse;
            if (idx_fast_on() && in.op == IrOp::IndexLoadUnchecked && i > 0) {
                // 向前跳过「别名转发、发射 0 条」的单次使用 load.slot（IR 里
                // 中间的 `%49 = load.slot s8` 就是这种），看前一条发射的指令
                // 是否也是 unchecked 下标。真正发射了指令的 load.slot 会把
                // idx_unchecked_prev_ok_ 清掉，由 gen_index_unchecked_load 兜底。
                size_t j = i - 1;
                while (j > 0 && b.insts[j].op == IrOp::LoadSlot &&
                       b.insts[j].dst != kNoReg &&
                       b.insts[j].dst < static_cast<VReg>(use_count_.size()) &&
                       use_count_[b.insts[j].dst] == 1 && !cross_block_[b.insts[j].dst]) {
                    --j;
                }
                if (b.insts[j].op == IrOp::IndexLoadUnchecked)
                    idx_fast_flags_ |= kIdxUncheckedReuse;
            }
            const bool fused_vcall_add = try_fuse_guarded_vcall_add(b, i);
            const bool fused_ord_idx = !fused_vcall_add && try_fuse_ord_index(b, i);
            if (!fused_vcall_add && !fused_ord_idx &&
                !try_forward_global_across_rc(b, i, forwarded_load, forward_to_receiver))
                gen_inst(in);
            idx_fast_flags_ &= ~kIdxUncheckedReuse;
            if (forward_to_receiver && i == forwarded_load + 1) {
                alias_.erase(b.insts[forwarded_load].dst);
                forward_to_receiver = false;
            }
            ra_.fp_mask_valid = false;
            dst_loc_.clear();
            if (fused_ord_idx) {
                i += 2;
                continue;
            }
            if (fused_vcall_add) {
                i += 3;
                continue;
            }
            if (fp_temp) alias_[in.dst] = "%xmm1";
            if (bin_cmp_branch) {
                // Bin 结果留在 %rax：让紧随的 Cmp（与 Branch 融合）直接
                // 从 %rax 取操作数，跳过临时槽的 store/load。
                alias_[in.dst] = "%rax";
            }
            if (idx_load_cmp) {
                // IndexLoad 结果留在 %rax：紧随的 Cmp 直接 cmpq %rax。
                alias_[in.dst] = "%rax";
            }
            if (idx_load_mem_cmp) {
                // 元素内存操作数由 gen_index_unchecked_load 填好（地址 scratch
                // 在紧邻的 Cmp 之前不变）；退化路径（未填）则回 %rax。
                alias_[in.dst] = idx_mem_alias_.empty() ? MOperand("%rax") : idx_mem_alias_;
                idx_mem_alias_.clear();
                idx_fast_flags_ &= ~kIdxMemCmpPending;
            }
            if (int_bin_temp) {
                // 整数 Bin 结果留在 %rax 供下一条 Bin 直接使用。
                alias_[in.dst] = "%rax";
            }
            if (bin_value_use) {
                // 同上：下一条（CallDirect 实参装载 / Return）从该位置取。
                alias_[in.dst] = bin_arg_tgt.empty() ? MOperand("%rax") : bin_arg_tgt;
            }
            if (call_rax_temp) {
                // 返回值已经在 %rax：紧邻的 Bin 直接把它当操作数（见 gen_bin_int）。
                alias_[in.dst] = "%rax";
            }
            if (str_conv_arg) {
                // 同上：紧邻调用的实参装载直接从 %rax 取。
                alias_[in.dst] = "%rax";
            }
            if (stg_second_use != 0) alias_[in.dst] = "%rax";  // R26 STG_FWD

            if (fused_slot >= 0) {
                // 融合掉的 store.slot 仍然改了变量，指向它的别名要失效
                invalidate_slot(fused_slot);
                ++i;
            }
            if (fused_global >= 0) {
                emit2(MOp::kMovq, kRax, global_mop(fused_global));
                ++i;
            }
            ++i;
        }
    }

}  // namespace pyadamas
