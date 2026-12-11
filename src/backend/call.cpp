// backend/call.cpp —— 调用、对象、字段与分支/返回
//
// C 互操作边界编组（gen_call_extern / gen_load_extern / gen_store_extern /
// gen_ptr_load / gen_ptr_store）在 backend/cffi.cpp（P1 收尾拆分，纯移动）。
#include <charconv>
#include "backend/impl.h"
#include "common/pa_format.h"

namespace pyadamas {

void AsmGen::gen_make_list(const Inst& in) {
        // **定长小元组的快路径。**
        //
        // `tuple.new{a, b}` 原本编译成 pa_list_new + N 次 pa_list_append：
        // N+1 次函数调用，每次 append 还要走容量检查 + 位图维护。实测
        // queue_sim 每次元组分配 265ns，函数调用开销占大头。
        //
        // 这里对「元素个数 <= 4 且全是不含浮点的整型机器字」的构造走一次
        // 调用：pa_list_new_filled(n, kind, a, b, c, d)。条件不满足就退回
        // 原路径 —— 浮点元素要走 xmm 寄存器、堆引用要逐元素传堆标记，都
        // 不适合这个固定签名的入口。
        //
        // 正确性要点：
        //   - 只在 elem_kind 是 0（全非堆）或 1（全堆）时走快路径；
        //     kind 2（unknown）需要逐元素堆标记，保持原路径；
        //   - 元素的类型必须全部是「非浮点的标量或堆指针」，浮点元素会
        //     被 move 到 xmm，混进整型实参寄存器会算错；
        //   - 所有权语义与 pa_list_append 一致：调用方已把引用转交给容器。
        // 0.738：Win64 只有 4 个整型实参寄存器，pa_list_new_filled 的 n/kind
        // 占前 2 个，元素最多只能塞 2 个寄存器；元素更多的元组退回通用路径。
        const size_t kFilledArgMax = static_cast<size_t>(kMaxIntArgs() - 2);
        if (in.op == IrOp::MakeTuple && !in.args.empty() &&
            in.args.size() <= kFilledArgMax && in.args.size() <= 4 &&
            (in.imm == 0 || in.imm == 1)) {
            bool all_word = true;
            for (VReg a : in.args) {
                TypePtr t = ty_of(a);
                if (!t || ir_is_float(t)) {
                    all_word = false;
                    break;
                }
            }
            if (all_word) {
                // kind-0 元组内联快路径（定义在 backend/call_rt.cpp）。
                if (in.op == IrOp::MakeTuple && in.imm == 0) {
                    gen_tuple_inline(in);
                    return;
                }
                emit_imm(MOp::kMovq, static_cast<int64_t>(in.args.size()), arg_reg_i(0));
                emit_imm(MOp::kMovq, in.imm, arg_reg_i(1));
                for (size_t ai = 0; ai < 4; ++ai) {
                    if (ai < in.args.size()) emit_int_arg_copy(2 + static_cast<int>(ai), src_mop(in.args[ai]));
                    else emit_int_arg_imm(2 + static_cast<int>(ai), 0);
                }
                spill_fp_slots();
                // 全堆元素的定长列表仍走运行时（tracked，需要 rc_link）。
                line("call pa_list_new_filled");
                reload_fp_slots();
                emit2(MOp::kMovq, kRax, dst_mop(in.dst));
                return;
            }
        }
        // imm 是元素所有权类别（0 非堆 / 1 堆 / 2 unknown 或混合），
        // 由降级器按容器类型算好，运行时据此决定覆盖和销毁时是否 dec。
        emit_imm(MOp::kMovq, static_cast<int64_t>(in.args.size()), arg_reg_i(0));
        emit_imm(MOp::kMovq, in.imm, arg_reg_i(1));
        spill_fp_slots();
        line("call pa_list_new");
        reload_fp_slots();
        emit2(MOp::kMovq, kRax, dst_mop(in.dst));
        // 第三个参数是**逐元素**的堆标记（0 非堆 / 1 堆 / 2 unknown），
        // 运行时用它维护列表的 heap_bits 位图，销毁时按位图 dec，
        // 不必再查全局 rc_index（实测省掉 bench_rc_gen 一半的 dec 成本）。
        //
        // in.imm 是容器整体的所有权类别，元素级别要按各自静态类型算：
        //   - imm==0（全非堆）：每个元素都是 0；
        //   - imm==1（全堆）：每个元素都是 1；
        //   - imm==4（全 float）：float 元素是 4（非堆 double），unknown 退回 2；
        //   - 其余（混合/unknown）：逐元素看 vreg_ty，拿不到就退回 2。
        for (size_t ai = 0; ai < in.args.size(); ++ai) {
            VReg a = in.args[ai];
            int64_t hk = 2;
            if (in.imm == 0) hk = 0;
            else if (in.imm == 1) hk = 1;
            else {
                TypePtr et = ty_of(a);
                if (et && et->kind != TyKind::Unknown)
                    hk = et->kind == TyKind::Float ? 4 : (ir_is_heap(et) ? 1 : 0);
            }
            emit2(MOp::kMovq, dst_mop(in.dst), arg_reg_i(0));
            emit2(MOp::kMovq, src_mop(a), arg_reg_i(1));
            // P3：unknown 元素带 tag 时堆标志从 tag 导出（保住位图）。
            if (tag_.tags_enabled && hk == 2 && vreg_tagged(a))
                emit_heap_from_tag(a, arg_reg_i(2));
            else
                emit_imm(MOp::kMovq, hk, arg_reg_i(2));
            spill_fp_slots();
            line("call pa_list_append");
            reload_fp_slots();
        }
    }

void AsmGen::gen_index_load(const Inst& in) {
        TypePtr ot = ty_of(in.a);
        if (ot && ot->kind == TyKind::Str) {
            // ── str 下标 ASCII 快路径内联（0.287）──────────────────
            // 0 <= i < pub 且 pub==len（全 ASCII 不变量）且字节 <0x80
            // 时直接查 pa_char_tab 驻留表（main 序言已初始化），省两层
            // call（char_at + char_str）。负索引/越界/非 ASCII 落回运行
            // 时（归一化、IndexError、UTF-8 码点路径语义不变）。
            if (opt_ >= 1) {
                gen_str_index_inline(in);
                return;
            }
            emit2(MOp::kMovq, src_mop(in.a), arg_reg_i(0));
            emit2(MOp::kMovq, src_mop(in.b), arg_reg_i(1));
            spill_fp_slots();
            line("call pa_str_char_at");
            reload_fp_slots();
            emit2(MOp::kMovq, kRax, dst_mop(in.dst));
            return;
        }
        if (opt_ < 1) {
            emit2(MOp::kMovq, src_mop(in.a), arg_reg_i(0));
            emit2(MOp::kMovq, src_mop(in.b), arg_reg_i(1));
            line("call pa_list_get");
            emit2(MOp::kMovq, kRax, dst_mop(in.dst));
            return;
        }
        // list/tuple 共用 PyAdamasList 布局：+0 len，+16 data。
        // 实参一律走 ABI 寄存器；中间值用 ABI 提供的 scratch（必须避开
        // 实参寄存器，Win64 下 rcx/rdx/r8/r9 正好是前四个实参）。
        //
        // **热路径只留一次无符号比较。**
        //
        // 原实现每次索引访问 19 条指令：热路径 cmp+jb，然后 testq+js 判负，
        // 负路径 addq+cmp+jb，两个分支各自 `call pa_list_get` + `ud2`。
        // 而 pa_list_get 本身就完整处理了负索引和越界：
        //     if (i < 0) i += l->len;
        //     if (i < 0 || i >= l->len) pa_raise_c("IndexError", ...);
        //     return l->data[i];
        // 也就是说内联的热路径只是它的快速副本，慢路径完全可以整段交给它。
        //
        // 改成：`cmpq len, idx; jb fast` —— 无符号比较，`jb` 成立等价于
        // `0 <= idx < len`（负数按无符号看是极大值，必然不成立）。
        // 成立走 4 条内联取址；不成立直接 `call pa_list_get`，负索引、越界
        // 全部由它处理。
        //
        // **两条路径都要按类型落位**：pa_list_get 返回 int64（浮点元素的
        // 位模式在 %rax），热路径读的是 double 位模式。第一版只在热路径
        // 做了浮点落位，冷路径直接落到 done —— 浮点列表走负索引时读到
        // 垃圾（15_slice 打出 94858846548000，43_indexing SIGSEGV）。
        const MReg r0 = mreg_from_name(arg_reg_i(0)), r1 = mreg_from_name(arg_reg_i(1));
        const MReg sl = mreg_from_name(target_abi().scratch_len);
        const MReg sp = mreg_from_name(target_abi().scratch_ptr);
        std::string fast = fresh_label("idxfast");
        std::string done = fresh_label("idxdone");
        emit2(MOp::kMovq, src_mop(in.a), r0);
        emit2(MOp::kMovq, src_mop(in.b), r1);
        emit2(MOp::kMovq, op_mem(r0, 0), sl);
        emit2(MOp::kCmpq, sl, r1);
        emit_jmp(MOp::kJb, fast);
        // 冷路径：负索引 / 越界 / 类型不确定，全交给运行时。
        line("call pa_list_get");
        if (ir_is_float(in.ty)) {
            emit2(MOp::kMovq, kRax, kXmm0);
            move_fp(dst_mop(in.dst), mreg_operand(kXmm0));
        } else {
            move_to(dst_mop(in.dst), mreg_operand(kRax));
        }
        gen_index_load_tag(in, false);
        emit_jmp(MOp::kJmp, done);
        label(fast);
        emit2(MOp::kMovq, op_mem(r0, 16), sp);
        if (ir_is_float(in.ty)) {
            emit2(MOp::kMovsd, op_mem(sp, r1, 8), kXmm0);
            move_fp(dst_mop(in.dst), mreg_operand(kXmm0));
        } else {
            emit2(MOp::kMovq, op_mem(sp, r1, 8), kRax);
            move_to(dst_mop(in.dst), mreg_operand(kRax));
        }
        gen_index_load_tag(in, true);
        label(done);
    }

void AsmGen::gen_index_unchecked_load(const Inst& in) {
        // R26：裸 data 指针基址（opt/loop.cpp 的外提缓存）：没有「基址→data」
        // 那一级，一条索引装载直接寻址。
        if (in.raw_data_base) {
            gen_index_unchecked_load_raw(in);
            return;
        }
        // R39 E2（PYADAMAS_ITUP_LOAD）：可证内联元组（data 缓冲就在对象里），
        // 常量下标的元素读直接用 base+48+8*idx，省掉「+16 取 data 指针」一级。
        // tagged 模式（unknown 值可能带 tag）与定宽整数不适用 —— 优化遍已经
        // 排除，这里再兜一次底，避免别的来源误设 flag 时静默错值。
        if (in.inline_tuple_base && idx_fast_on() && !tag_.tags_enabled &&
            !is_fixed_int(in.ty) && !ir_is_float(in.ty) &&
            src_mop(in.b).kind == MOperandKind::Imm) {
            gen_index_unchecked_load_itup(in);
            return;
        }
        // 调用方（for / 推导式 / sum 等）已经证明 0 <= idx < len，
        // 这里只做一次 data 取址和元素装载。
        //
        // PYADAMAS_IDX_FAST（默认开）：这条序列是**无调用**的（unchecked），
        // 不需要把 base/index 搬进 ABI 实参寄存器。按操作数当前位置直接
        // 寻址：base/index 已在寄存器里就直接用；元素只被紧邻 Cmp 读时
        // 整条装载不发（别名到元素内存操作数，见 idx_mem_cmp_pending_）。
        // tagged/浮点走原路径（tag 推导依赖 r0/r1 里的 base/index）。
        const bool tagged = tag_.tags_enabled && vreg_tagged(in.dst);
        if (idx_fast_on() && !tagged && !ir_is_float(in.ty)) {
            // R22：相邻两条 unchecked 下标访问同一基址（`a[0] + a[1]`）——
            // 第二条直接复用第一条留在 scratch_ptr 的 data 指针，跳过
            // 「装基址 + 装 data」两条。相邻性由 block 循环保证；这里再比
            // **基址操作数文本**（同一局部槽 → 同一个内存操作数文本）并要求
            // 上一条以寄存器收尾（prev_ok_）：两条之间因此没有任何 store，
            // 基址与 data 指针都不会变。
            // R27：基址也可以已经是寄存器（如 `item = pending[head]` 之后
            // `item[0] + item[1]`：转发掉 item 的槽往返后基址 vreg 留在寄存器），
            // 文本相同 == 同一个寄存器，相邻两条之间没有发射任何指令，复用同样成立。
            const MOperand& bop = src_mop(in.a);
            const MOperand& iop = src_mop(in.b);
            const MReg sp = mreg_from_name(target_abi().scratch_ptr);
            const MReg r0 = mreg_from_name(arg_reg_i(0));
            const MReg r1 = mreg_from_name(arg_reg_i(1));
            const bool reuse_prev = (idx_fast_flags_ & kIdxUncheckedReuse) != 0 &&
                                    (idx_fast_flags_ & kIdxUncheckedPrevOk) != 0 &&
                                    (bop.kind == MOperandKind::Mem ||
                                     bop.kind == MOperandKind::Reg) &&
                                    idx_mem_alias_.text == bop.text;
            idx_fast_flags_ &= ~kIdxUncheckedPrevOk;
            idx_mem_alias_.clear();
            MReg breg = kMRegNone;
            if (!reuse_prev) {
                breg = bop.kind == MOperandKind::Reg ? bop.reg : kMRegNone;
                if (breg == kMRegNone || breg == sp) {
                    emit2(MOp::kMovq, bop, r0);
                    breg = r0;
                }
                emit2(MOp::kMovq, op_mem(breg, 16), sp);
            }
            // 常量下标：直接折成基址位移，省掉「立即数装进下标寄存器」一条。
            // 位移要落在 int32（imm32 符号扩展）内；留 2 位余量给 *8。
            const bool idx_imm_disp =
                iop.kind == MOperandKind::Imm && iop.imm >= -(int64_t{1} << 28) &&
                iop.imm <= (int64_t{1} << 28);
            MReg ireg = kMRegNone;
            if (!idx_imm_disp) {
                ireg = iop.kind == MOperandKind::Reg ? iop.reg : kMRegNone;
                if (ireg == kMRegNone || ireg == sp || ireg == breg) {
                    emit2(MOp::kMovq, iop, r1);
                    ireg = r1;
                }
            }
            const MOperand mem = idx_imm_disp ? op_mem(sp, iop.imm * 8) : op_mem(sp, ireg, 8);
            if (idx_fast_flags_ & (kIdxMemCmpPending | kIdxMemBinPending)) {
                // 元素只被紧邻的 Cmp / Bin 读：别名到元素内存操作数，装载不发。
                // 地址计算与本条之间没有第三条指令，scratch 不会被改写。
                idx_mem_alias_ = mem;
                return;
            }
            const MOperand& dop = dst_mop(in.dst);
            if (dop.kind == MOperandKind::Reg && dop.reg != sp && dop.reg != ireg &&
                dop.reg != breg) {
                emit2(MOp::kMovq, mem, dop.reg);
            } else {
                emit2(MOp::kMovq, mem, kRax);
                move_to(dop, mreg_operand(kRax));
            }
            // 本条结束后 scratch_ptr 仍是 data 指针、且两条之间没有 store：
            // 只有目标落在寄存器（且不是 scratch_ptr 本身）时成立 —— 写内存
            // 目标可能覆盖基址槽，写 scratch_ptr 则覆盖 data 指针。
            if (dop.kind == MOperandKind::Reg && dop.reg != sp) {
                idx_fast_flags_ |= kIdxUncheckedPrevOk;
                if (!reuse_prev) idx_mem_alias_ = bop;
            }
            return;
        }
        idx_fast_flags_ &= ~kIdxUncheckedPrevOk;
        const MReg r0 = mreg_from_name(arg_reg_i(0)), r1 = mreg_from_name(arg_reg_i(1));
        const MReg sp = mreg_from_name(target_abi().scratch_ptr);
        emit2(MOp::kMovq, src_mop(in.a), r0);
        emit2(MOp::kMovq, src_mop(in.b), r1);
        emit2(MOp::kMovq, op_mem(r0, 16), sp);
        if (ir_is_float(in.ty)) {
            emit2(MOp::kMovsd, op_mem(sp, r1, 8), kXmm0);
            move_fp(dst_mop(in.dst), mreg_operand(kXmm0));
        } else {
            emit2(MOp::kMovq, op_mem(sp, r1, 8), kRax);
            move_to(dst_mop(in.dst), mreg_operand(kRax));
        }
        gen_index_load_tag(in, true);
    }

// R26：裸 data 指针基址的 unchecked 下标装载（opt/loop.cpp 的 list data 指针
// 提升）。a 操作数已经是 list 的 data 指针（元素起始地址），b 是下标：
//   data 在寄存器 → 直接 (base, idx, 8) 寻址，一条 mov；
//   data 在栈槽（缓存槽没抢到 callee-saved）→ 先装进 scratch_ptr 再寻址。
// 不参与 R22 的「相邻两条复用 data 指针」——这里本来就没有 data 装载。
// R33（PYADAMAS_AFFINE_PTR，默认开；=0 逐字节回退）：裸 data 指针访问的常量
// 下标折成基址位移 —— 仿射指针变换后 d2 的访问就是 P[0]。
static bool affine_raw_disp_on() {
    static const bool on = [] {
        const char* v = std::getenv("PYADAMAS_AFFINE_PTR");
        return !(v != nullptr && v[0] == '0' && v[1] == '\0');
    }();
    return on;
}

void AsmGen::gen_index_unchecked_load_raw(const Inst& in) {
    idx_fast_flags_ &= ~kIdxUncheckedPrevOk;
    idx_mem_alias_.clear();
    const MReg r1 = mreg_from_name(arg_reg_i(1));
    const MReg sp = mreg_from_name(target_abi().scratch_ptr);
    const MOperand& bop = src_mop(in.a);
    MReg breg = bop.kind == MOperandKind::Reg ? bop.reg : kMRegNone;
    if (breg == kMRegNone) {
        emit2(MOp::kMovq, bop, sp);
        breg = sp;
    }
    const MOperand& iop = src_mop(in.b);
    // R33（PYADAMAS_AFFINE_PTR 的配套）：常量下标直接折成基址位移，省掉
    //「立即数装进下标寄存器」一条。仿射指针变换后 d2 的访问就是 P[0]。
    const bool idx_imm_disp =
        affine_raw_disp_on() && iop.kind == MOperandKind::Imm &&
        iop.imm >= -(int64_t{1} << 28) && iop.imm <= (int64_t{1} << 28);
    MOperand mem;
    MReg ireg = kMRegNone;
    if (idx_imm_disp) {
        mem = op_mem(breg, iop.imm * 8);
    } else {
        ireg = iop.kind == MOperandKind::Reg ? iop.reg : kMRegNone;
        if (ireg == kMRegNone || ireg == breg) {
            emit2(MOp::kMovq, iop, r1);
            ireg = r1;
        }
        mem = op_mem(breg, ireg, 8);
    }
    if (idx_fast_flags_ & kIdxMemBinPending) {
        // R33：元素只被紧随的整数 Bin 读 → 装载不发，别名到元素内存操作数。
        idx_mem_alias_ = mem;
        return;
    }
    if (ir_is_float(in.ty)) {
        emit2(MOp::kMovsd, mem, kXmm0);
        move_fp(dst_mop(in.dst), mreg_operand(kXmm0));
        return;
    }
    const MOperand& dop = dst_mop(in.dst);
    if (dop.kind == MOperandKind::Reg && dop.reg != breg && dop.reg != ireg) {
        emit2(MOp::kMovq, mem, dop.reg);
    } else {
        emit2(MOp::kMovq, mem, kRax);
        move_to(dop, mreg_operand(kRax));
    }
}

// R39 E2（PYADAMAS_ITUP_LOAD）：可证内联元组的元素定偏移读。
// 元组与 list 共用 PyAdamasList 头：+0 len、+16 data；内联元素缓冲紧跟在
// 结构体之后，即 tuple 值指针 + 48（runtime/rt_internal.h 的 list_inline_at）。
// 元素地址 = base + 48 + 8*idx。只接常量下标（优化遍只对这一形态打标；
// 调用点已经确认 src_mop(in.b) 是立即数）。
void AsmGen::gen_index_unchecked_load_itup(const Inst& in) {
    idx_fast_flags_ &= ~kIdxUncheckedPrevOk;
    idx_mem_alias_.clear();
    const MReg sp = mreg_from_name(target_abi().scratch_ptr);
    const MOperand& bop = src_mop(in.a);
    MReg breg = bop.kind == MOperandKind::Reg ? bop.reg : kMRegNone;
    if (breg == kMRegNone) {
        emit2(MOp::kMovq, bop, sp);
        breg = sp;
    }
    const MOperand& iop = src_mop(in.b);
    const MOperand mem = op_mem(breg, 48 + iop.imm * 8);
    if (idx_fast_flags_ & (kIdxMemCmpPending | kIdxMemBinPending)) {
        // 元素只被紧邻的 Cmp / Bin 读：装载不发，别名到元素内存操作数。
        idx_mem_alias_ = mem;
        return;
    }
    const MOperand& dop = dst_mop(in.dst);
    if (dop.kind == MOperandKind::Reg && dop.reg != breg) {
        emit2(MOp::kMovq, mem, dop.reg);
    } else {
        emit2(MOp::kMovq, mem, kRax);
        move_to(dop, mreg_operand(kRax));
    }
}

    // 属性访问因此是一条固定偏移的 movq，没有查表、没有哈希。
void AsmGen::gen_obj_new(const Inst& in) {
        const IRClass& c = m_->classes[static_cast<size_t>(in.imm)];
        // 动态属性槽挂在字段之后，跟着类走（派生类的偏移不同）。
        emit_imm_op("movq", 8 * (c.n_fields + 1) + (c.dict_off ? 8 : 0), arg_reg_i(0));
        // 实参按 ABI 位置装填：SysV 是 rdi/rsi/rdx，Win64 是 rcx/rdx/r8。
        // 写死 %rsi/%rdx 会让 Win64 的 dtor 收成 gcrel、release 收到垃圾。
        // 0.694：dtor/gcrel 移到类元数据（meta[8]/[9]），分配点不再传。
        line(pa_format("xorl {}, {}", reg32(arg_reg_i(1)), reg32(arg_reg_i(1))));
        line(pa_format("xorl {}, {}", reg32(arg_reg_i(2)), reg32(arg_reg_i(2))));
        spill_fp_slots();
        line("call pa_obj_new");
        reload_fp_slots();
        line(pa_format("leaq .Lvt{}(%rip), %rcx", in.imm));
        line("movq %rcx, (%rax)");
        move_to(dst_op(in.dst), "%rax");
    }

void AsmGen::gen_field_load(const Inst& in) {
        // R40 qsim17（PYADAMAS_FIELD_LOAD_DIRECT，默认开；=0 回退旧序列）：
        // 基址已经在寄存器、且是 8 字节整型/指针字段（不带 tag 探针）时，
        // 直接按「基址寄存器 + 位移」寻址：目标在寄存器就是 1 条 mov；
        // 目标在内存是 2 条（省掉一条「基址搬 %rax」）。
        // 旧序列固定先搬 %rax：movq a,%rax; movq imm(%rax),%rax; move_to dst。
        static const bool fld_direct = [] {
            const char* v = std::getenv("PYADAMAS_FIELD_LOAD_DIRECT");
            return v != nullptr && v[0] == '1' && v[1] == '\0';
        }();
        if (fld_direct && in.fwidth == 8 && !vreg_tagged(in.dst)) {
            const MOperand& bop = src_mop(in.a);
            if (bop.kind == MOperandKind::Reg && bop.reg != kMRegNone) {
                const MOperand& dop = dst_mop(in.dst);
                if (dop.kind == MOperandKind::Reg) {
                    emit2(MOp::kMovq, op_mem(bop.reg, in.imm), dop.reg);
                    return;
                }
                emit2(MOp::kMovq, op_mem(bop.reg, in.imm), kRax);
                move_to(dop, mreg_operand(kRax));
                return;
            }
        }
        emit2(MOp::kMovq, src_mop(in.a), kRax);
        if (ir_is_float(in.ty) && in.fwidth == 4) {
            // C float 字段：单精度装载后提升成 double（与 ptr[float32] 同口径）。
            line(pa_format("movss {}(%rax), %xmm0", in.imm));
            line("cvtss2sd %xmm0, %xmm0");
            emit2("movsd", "%xmm0", dst_op(in.dst));
            return;
        }
        if (in.fwidth == 1) {
            // signed char 字段符号扩展；Bool/无符号仍零扩展（旧行为）。
            if (in.ty && in.ty->kind == TyKind::I8)
                emit2(MOp::kMovsbq, op_mem(kRax, in.imm), kRax);
            else
                emit2(MOp::kMovzbq, op_mem(kRax, in.imm), kRax);
        } else if (in.fwidth == 2) {
            // MReg 表没有 16 位寄存器名，裸发射（与 ptr load 同口径）。
            if (in.ty && in.ty->kind == TyKind::I16)
                line(pa_format("movswq {}(%rax), %rax", in.imm));
            else
                line(pa_format("movzwq {}(%rax), %rax", in.imm));
        } else if (in.fwidth == 4 && in.funsigned)
            emit2(MOp::kMovl, op_mem(kRax, in.imm), kEax);
        else if (in.fwidth == 4)
            emit2(MOp::kMovslq, op_mem(kRax, in.imm), kRax);
        else
            emit2(MOp::kMovq, op_mem(kRax, in.imm), kRax);
        move_to(dst_mop(in.dst), mreg_operand(kRax));
        // P3-1b：unknown 字段装载一次探针导 tag（窄字段是 C 结构体 typed）。
        if (vreg_tagged(in.dst)) emit_tag_probe(dst_op(in.dst), tag_mem(in.dst));
    }

void AsmGen::gen_field_store(const Inst& in) {
        // 基址固定用 %rax；值另借一个 ABI 给定的 scratch（SysV 是 %rcx，
        // Win64 是 %r10 —— %rcx 在 Win64 是第 1 个实参，不能当暂存）。
        const TargetABI& abi = target_abi();
        emit2(MOp::kMovq, src_mop(in.a), kRax);
        if (ir_is_float(in.ty) && in.fwidth == 4) {
            // C float 字段：double 先降成单精度再按 4 字节写回。
            emit2("movsd", src_op(in.b), "%xmm0");
            line("cvtsd2ss %xmm0, %xmm0");
            line(pa_format("movss %xmm0, {}(%rax)", in.imm));
            return;
        }
        emit2(MOp::kMovq, src_mop(in.b), abi.scratch_field);
        const MReg v = mreg_from_name(abi.scratch_field);
        if (in.fwidth == 1)
            emit2(MOp::kMovb, mreg_from_name(reg8(abi.scratch_field)), op_mem(kRax, in.imm));
        else if (in.fwidth == 2) {
            // 16 位寄存器名按 32 位名推导：%ecx -> %cx，%r10d -> %r10w。
            std::string r32 = reg32(abi.scratch_field);
            std::string w16 = r32[1] == 'e' ? "%" + r32.substr(2)
                                            : r32.substr(0, r32.size() - 1) + "w";
            line(pa_format("movw {}, {}(%rax)", w16, in.imm));
        } else if (in.fwidth == 4)
            emit2(MOp::kMovl, mreg_from_name(reg32(abi.scratch_field)), op_mem(kRax, in.imm));
        else
            emit2(MOp::kMovq, v, op_mem(kRax, in.imm));
    }

// 值类型：payload 前有隐藏的 RC 头，返回的指针就是 payload 地址。
void AsmGen::gen_struct_new(const Inst& in) {
        emit_imm(MOp::kMovq, in.imm, arg_reg_i(0));
        spill_fp_slots();
        line("call pa_struct_new");
        reload_fp_slots();
        move_to(dst_mop(in.dst), mreg_operand(kRax));
    }

void AsmGen::gen_struct_copy(const Inst& in) {
        emit2(MOp::kMovq, src_mop(in.a), arg_reg_i(0));
        emit_imm(MOp::kMovq, in.imm, arg_reg_i(1));
        spill_fp_slots();
        line("call pa_struct_copy");
        reload_fp_slots();
        move_to(dst_mop(in.dst), mreg_operand(kRax));
    }

void AsmGen::gen_call_direct(const Inst& in) {
        std::vector<TypePtr> types;
        types.reserve(in.args.size());
        for (VReg a : in.args) types.push_back(ty_of(a));
        auto locs = classify(types);
        // P3-1b：门控内直调本地非生成器且形参对齐 → tag ABI（>0 才启用）。
        const int ptag_words = call_ptag_words(in);

        for (size_t i = 0; i < in.args.size(); ++i) {
            const auto& l = locs[i];
            if (l.stack_off < 0) continue;
            emit2(MOp::kMovq, src_mop(in.args[i]), kR10);
            emit2(MOp::kMovq, kR10, op_mem(kRsp, l.stack_off));
        }
        // P3-1b：unknown 形参的平行 tag 数组（栈实参之后、出参区内）。
        int ptag_base = -1;
        if (ptag_words > 0) ptag_base = emit_ptag_array(in, locs);
        for (size_t i = 0; i < in.args.size(); ++i) {
            const auto& l = locs[i];
            if (l.stack_off >= 0) continue;
            if (l.fp) {
                emit2(MOp::kMovsd, src_mop(in.args[i]), static_cast<MReg>(kXmm0 + l.reg));
            } else if (src_mop(in.args[i]).text != arg_reg_i(l.reg)) {
                // 值已经在目标实参寄存器里（PYADAMAS_CALL_LEA 直入 / 别名转发）
                // 时不再发 mov %reg, %reg。
                emit2(MOp::kMovq, src_mop(in.args[i]), arg_reg_i(l.reg));
            }
        }
        // 不读闭包环境的 callee 不需要 %r10；有 env 槽的才清零占位。
        const IRFunction* callee =
            (in.idx >= 0 && in.idx < static_cast<int>(m_->funcs.size()))
                ? m_->funcs[static_cast<size_t>(in.idx)].get()
                : nullptr;
        if (!callee || callee->env_slot >= 0) line("xorl %r10d, %r10d");
        if (opt_ < 2) line("xorl %eax, %eax");
        // P2（type_tags）：tag 数组走 pa_ptag_in 侧信道（被调序言读走并清零），
        // 不再占用 %r11 —— 与跨模块/间接调用共用同一套机制。门控关时仍是
        // 0.328 的 %r11 + $pt 入口，逐字旧路径。
        if (tag_.type_tags && ptag_words > 0) {
            emit2(MOp::kLeaq, op_mem(kRsp, ptag_base), kR10);
            line("movq %r10, " + tls_sym("pa_ptag_in"));
            emit_imm(MOp::kMovq, ptag_words, tls_sym("pa_ptag_len"));
        } else if (tag_.type_tags) {
            line("movq $0, " + tls_sym("pa_ptag_in"));
            line("movq $0, " + tls_sym("pa_ptag_len"));
        }
        spill_fp_slots();
        if (tag_.type_tags) {
            emit_jmp(MOp::kCall, entry_ref(in.idx));
            reload_fp_slots();
            line("movq $0, " + tls_sym("pa_ptag_in"));
            line("movq $0, " + tls_sym("pa_ptag_len"));
        } else {
            // PYADAMAS_GUARD_SPEC_ENTRY：IR 里标了 imm=1 的已证自调用点改调
            // 本函数的第二入口（opt/intloop_bce.cpp 标记，emit_function 末尾
            // 发射 .LgsN；判据与那边保持一致）。
            bool alt_call = false;
            if (in.imm == 1 && in.idx == fi_ && f_->alt_entry_block != 0 && !gen_) {
                for (const auto& bb : f_->blocks)
                    if (bb.id == f_->alt_entry_block) {
                        alt_call = true;
                        break;
                    }
            }
            if (ptag_words > 0) {
                // tag 数组指针最后装填（此前所有指令都不碰 %r11），call tag 入口。
                emit2(MOp::kLeaq, op_mem(kRsp, ptag_base), kR11);
                emit_jmp(MOp::kCall, ptag_label(in.idx));
            } else if (alt_call) {
                emit_jmp(MOp::kCall, num_label(".Lgs", in.idx));
            } else {
                emit_jmp(MOp::kCall, entry_ref(in.idx));
            }
            reload_fp_slots();
        }
        if (!dst_unused(in)) {
            if (ir_is_float(in.ty)) move_fp(dst_mop(in.dst), mreg_operand(kXmm0));
            else if (dst_mop(in.dst).text != mreg_operand(kRax).text) {
                // 值已在 %rax（can_fuse_call_result_bin 把返回留在那）→ 跳过
                // `movq %rax, %rax`；其余情况照原样把返回值落到目标。
                emit2(MOp::kMovq, kRax, dst_mop(in.dst));
            }
            // P3-1b：unknown 返回的 tag 在 %rdx（被调 gen_return 发射；
            // 旧入口调用也发，读到的一定是有效 tag 或 UNK）。
            if (vreg_tagged(in.dst) && is_unk_ty(in.ty) && callee &&
                func_ret_tag(*callee))
                emit2(MOp::kMovq, kRdx, tag_mop(in.dst));
        }
    }

void AsmGen::gen_branch(const Inst& in) {
        TypePtr ty = ty_of(in.a);
        if (ir_is_float(ty)) {
            emit2(MOp::kMovsd, src_mop(in.a), kXmm0);
            emit2(MOp::kXorpd, kXmm1, kXmm1);
            emit2(MOp::kUcomisd, kXmm1, kXmm0);
            // PYADAMAS_BLOCK_LAYOUT：真/假分支块有一个是发射顺序的下一块时，
            // 省掉无条件跳（等价化简）：
            //   假块在下一块 -> 只要 jne target（非零/NaN 走真分支，零落假块）；
            //   真块在下一块 -> 只要 je target2（零走假分支，其余落真块）。
            if (opt_ >= 2 && layout_next_is(in.target2)) {
                emit_jmp(MOp::kJne, block_label(in.target));
            } else if (opt_ >= 2 && layout_next_is(in.target)) {
                emit_jmp(MOp::kJe, block_label(in.target2));
            } else {
                emit_jmp(MOp::kJne, block_label(in.target));
                emit_jmp(MOp::kJp, block_label(in.target));
                emit_jmp(MOp::kJmp, block_label(in.target2));
            }
            return;
        }
        if (ty && (ty->kind == TyKind::Str || ty->kind == TyKind::List ||
                   ty->kind == TyKind::Tuple || ty->kind == TyKind::Dict ||
                   ty->kind == TyKind::Set)) {
            emit2(MOp::kMovq, src_mop(in.a), kRax);
            emit_imm(MOp::kCmpq, 0, op_mem(kRax));
            if (opt_ >= 2 && layout_next_is(in.target2)) {
                emit_jmp(MOp::kJne, block_label(in.target));
            } else if (opt_ >= 2 && layout_next_is(in.target)) {
                emit_jmp(MOp::kJe, block_label(in.target2));
            } else {
                emit_jmp(MOp::kJne, block_label(in.target));
                emit_jmp(MOp::kJmp, block_label(in.target2));
            }
            return;
        }
        if (ty && ty->kind == TyKind::Complex) {
            emit2(MOp::kMovq, src_mop(in.a), kRax);
            emit2(MOp::kXorpd, kXmm1, kXmm1);
            emit2(MOp::kUcomisd, op_mem(kRax, 8), kXmm1);
            emit_jmp(MOp::kJne, block_label(in.target));
            emit2(MOp::kUcomisd, op_mem(kRax, 16), kXmm1);
            emit_jmp(MOp::kJne, block_label(in.target));
            emit_jmp(MOp::kJmp, block_label(in.target2));
            return;
        }
        const MOperand& sa = src_mop(in.a);
        // 被折叠成常量的条件（如 while True 的 1）不能进 cmpq 的立即数位置。
        if (sa.kind == MOperandKind::Imm) {
            long long v = static_cast<long long>(sa.imm);
            int tgt = v ? in.target : in.target2;
            if (!(opt_ >= 2 && layout_next_is(tgt)))
                emit_jmp(MOp::kJmp, block_label(tgt));
            return;
        }
        emit_imm(MOp::kCmpq, 0, sa);
        if (opt_ >= 2 && layout_next_is(in.target2)) {
            emit_jmp(MOp::kJne, block_label(in.target));
        } else if (opt_ >= 2 && layout_next_is(in.target)) {
            emit_jmp(MOp::kJe, block_label(in.target2));
        } else {
            emit_jmp(MOp::kJne, block_label(in.target));
            emit_jmp(MOp::kJmp, block_label(in.target2));
        }
    }

void AsmGen::gen_return(const Inst& in) {
        if (in.a == kNoReg) {
            emit2(MOp::kXorl, kEax, kEax);
        } else if (is_fp(in.a)) {
            emit2(MOp::kMovsd, src_mop(in.a), kXmm0);
        } else if (src_mop(in.a).text != "%rax") {
            // 值已经在 %rax（can_fuse_bin_value_use 把 Bin 结果留在那）→ 跳过
            // `movq %rax, %rax`；其余情况照原样搬进返回寄存器。
            emit2(MOp::kMovq, src_mop(in.a), kRax);
        }
        // P3-1b：unknown 返回经 %rdx 带 tag（门控关/生成器空操作）。
        emit_ret_tag(in);
        emit_epilogue();
    }

// ── 调用 ────────────────────────────────────────────────────
}  // namespace pyadamas
