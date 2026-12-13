// backend/ops.cpp —— 指令选择：算术/比较/转换
#include <charconv>
#include "backend/impl.h"
#include <cstring>
#include "backend/div.h"
#include "common/pa_format.h"
#include <algorithm>
#include <cstdlib>
#include <climits>

namespace pyadamas {

namespace {

// R31：内存操作数是否把 r 当作基址/变址寄存器（gen_bin_int 的 CALL_LEA 快路径
// 在算之前就把结果写进目标寄存器 d；d 如果是某个操作数的地址寄存器会毁掉它）。
bool mop_uses_reg(const MOperand& o, MReg r) {
    if (o.kind != MOperandKind::Mem || r == kMRegNone) return false;
    return o.reg == r || (o.index != kMRegNone && o.index == r);
}
// 测上界用：PYADAMAS_NO_BOUNDS=1 时所有索引访问都走无检查版本。
// 只用于测量「边界检查全消掉能快多少」，不检查下标是否真的在范围内，
// 因此绝不能用在正常编译里。
bool no_bounds_probe() {
    static const bool v = std::getenv("PYADAMAS_NO_BOUNDS") != nullptr;
    return v;
}

// PYADAMAS_INT_INPLACE_DIV：默认开；=0 关闭「目标位置就是左操作数寄存器时
// 2 的幂除数/取模就地算」这条指令选择（产物逐字节回到旧行为）。开关只在编译
// 期读一次，不进热路径。
bool int_inplace_div_on() {
    static const bool on = [] {
        const char* v = std::getenv("PYADAMAS_INT_INPLACE_DIV");
        return !(v != nullptr && v[0] == '0' && v[1] == '\0');
    }();
    return on;
}
}  // namespace


// ── 指令 ────────────────────────────────────────────────────
void AsmGen::set_loc(int line, int origin) {
    if (line <= 0 || !m_ || m_->source_path.empty()) return;
    const int fi = (origin >= 0 && static_cast<size_t>(origin) < m_->funcs.size())
                       ? origin
                       : fi_;
    if (line == cur_loc_line_ && !dbg_entries_.empty() && dbg_entries_.back().fi == fi)
        return;
    cur_loc_line_ = line;
    // 行变化处放一个本地标签，运行时表把 PC 映射回 (函数, 行)。
    // to_chars 直写：每行两次 std::format 临时串免掉。
    char buf[24];
    auto r = std::to_chars(buf, buf + sizeof buf, dbg_seq_++);
    std::string lab = ".Ldbg";
    lab.append(buf, r.ptr);
    emit_.out += lab;
    emit_.out += ":\n";
    emit_.line_buf = "\t.loc 1 ";
    auto r2 = std::to_chars(buf, buf + sizeof buf, line);
    emit_.line_buf.append(buf, r2.ptr);
    emit_.line_buf += '\n';
    emit_raw(emit_.line_buf);
    dbg_entries_.push_back({lab, fi, line});
}

void AsmGen::gen_inst(const Inst& in) {
        set_loc(in.line, in.debug_origin);
        comment_inst(in);
        switch (in.op) {
            case IrOp::ConstInt: gen_const_int(in); break;
            case IrOp::ConstFloat: gen_const_float(in); break;
            case IrOp::ConstBig: gen_const_big(in); break;
            case IrOp::ConstStr:
                // 单字节 ASCII 的 str 字面量直接用驻留表里的对象。
                //
                // 字符串不可变，内容相同的单字节 str 在语义上无法区分，所以
                // 共享对象是安全的；而一旦共享，`s[i] == "0"` 这种最常见的
                // 逐字符比较就变成「两个指针相等」，pa_str_eq 的第一行直接
                // 命中，连长度检查和 memcmp 都省了。CPython 对 latin1 也有
                // 同样的驻留。bytes 字面量不参与（pub 语义不同）。
                if (char_tab_literal(in.idx) >= 0) {
                    emit2(MOp::kMovq,
                          op_mem_sym("pa_char_tab+" + std::to_string(char_tab_literal(in.idx) * 8), "%rip"),
                          kRax);
                } else {
                    char b[24];
                    auto rr = std::to_chars(b, b + sizeof b, in.idx);
                    std::string sym = ".Lstr";
                    sym.append(b, rr.ptr);
                    emit2(MOp::kLeaq, op_mem_sym(std::move(sym), "%rip"), kRax);
                }
                move_to(dst_mop(in.dst), mreg_operand(kRax));
                emit_tag_imm(in.dst, kTagStr);
                break;
            case IrOp::ConstNone:
                move_to(dst_op(in.dst), "$0");
                // None 在 unknown 域仍是裸 0（0.324 边界）。P2（tag_.type_tags）
                // 给它专 tag，使 isinstance(x, type(None))/repr 能区分；
                // 门控关时沿用 INT（与 0 不可分，旧行为）。
                emit_tag_imm(in.dst, tag_.type_tags ? kTagNone : kTagInt);
                break;
            case IrOp::FuncAddr: {
                char b[24];
                auto rr = std::to_chars(b, b + sizeof b, in.imm);
                std::string sym = ".Lclos";
                sym.append(b, rr.ptr);
                emit2(MOp::kLeaq, op_mem_sym(std::move(sym), "%rip"), kRax);
                move_to(dst_mop(in.dst), mreg_operand(kRax));
                break;
            }
            case IrOp::FuncCode: {
                // **堆闭包的 +0 也必须是 shim，不能是函数本体。**
                //
                // 间接调用一律按统一约定装填实参、从 %rax 取返回值（见
                // ir/types.h 的 closure_needs_shim）；函数本体用的是真实
                // SysV ABI（浮点返回值在 %xmm0）。静态闭包表（backend/codegen.cpp）
                // 早就按 closure_needs_shim 填 shim 了，这里漏了 —— 于是有
                // 捕获的嵌套函数（走 ClosureNew 堆闭包）被间接调用时，浮点
                // 返回值从 %rax 读到垃圾：0.383 的 A（`total += f(...)` 只剩
                // 最后一项、`print(g(4))` 打出 5e-323）。
                const int fi = static_cast<int>(in.imm);
                const bool need_shim =
                    m_ && fi >= 0 && static_cast<size_t>(fi) < m_->funcs.size() &&
                    closure_needs_shim(*m_->funcs[static_cast<size_t>(fi)]);
                emit2(MOp::kLeaq,
                      op_mem_sym(need_shim ? shim_label(fi) : entry_ref(fi), "%rip"), kRax);
                move_to(dst_mop(in.dst), mreg_operand(kRax));
                break;
            }
            case IrOp::Mov:
                move_to(dst_mop(in.dst), src_mop(in.a));
                // P3：unknown dst 的搬运同时搬 tag（tag 跟值走，设计 §3.3）。
                if (vreg_tagged(in.dst)) move_to(tag_mop(in.dst), MOperand(tag_src(in.a)));
                break;
            case IrOp::Bin: gen_bin(in); break;
            case IrOp::Un: gen_un(in); break;
            case IrOp::Cmp: gen_cmp(in); break;
            case IrOp::Convert: gen_convert(in); break;
            case IrOp::LoadSlot: gen_load_slot(in); break;
            case IrOp::StoreSlot: {
                // **split 模式：写寄存器后同步写回栈。**
                //
                // 为什么必须双写：split 的块入口无条件 reload（见
                // backend/block.cpp），前提是**栈里永远是最新值**。
                // 如果只写寄存器、靠块出口批量 spill，那么：
                //   - 块中间有分支跳出时，出口 spill 走不到；
                //   - 部分块提升时，未提升块的读写直接看栈，读到旧值。
                //
                // 0.262 曾给**所有**槽双写，spectral_norm 从 573ms 涨到
                // 1006ms（+76%），所以回退了。但那次是所有槽都双写；
                // 这里只对**本块确实用 split 寄存器**的槽双写 —— 那些槽
                // 本来就已经有 reload 开销，多一条 mov 换正确性是划算的。
                store_slot_checked(in);
                // P3：unknown 槽写入同时写 tag 字。
                if (slot_tagged(in.idx)) move_to(slot_tag_mop(in.idx), MOperand(tag_src(in.a)));
                invalidate_slot(in.idx);
                break;
            }            case IrOp::LoadGlobal:
                emit2(MOp::kMovq, global_mop(in.idx), kRax);
                move_to(dst_mop(in.dst), mreg_operand(kRax));
                // P3：unknown 全局装载同时装 tag；无 tag 字的全局（外部/
                // 非入口导出）落 UNK 回退探针。
                if (vreg_tagged(in.dst)) {
                    if (global_tag_eligible(in.idx)) {
                        emit2(MOp::kMovq, global_tag_mop(in.idx), kRax);
                        move_to(tag_mop(in.dst), mreg_operand(kRax));
                    } else {
                        emit_tag_imm(in.dst, kTagUnk);
                    }
                }
                break;
            case IrOp::StoreGlobal:
                // R26 STG_FWD：源已经是 %rax（生产者结果留在 %rax、不落
                // vreg 栈槽）时不必自搬一条；move_to 对 dst==src 直接跳过。
                // 其余情形与旧发射逐字节相同（move_to 内部分支一致）。
                move_to(mreg_operand(kRax), src_mop(in.a));
                emit2(MOp::kMovq, kRax, global_mop(in.idx));
                // P3：unknown 全局写入同时写 tag 字（仅 eligible 全局）。
                if (tag_.tags_enabled && in.idx >= 0 &&
                    in.idx < static_cast<int>(m_->globals.size()) &&
                    is_unk_ty(m_->globals[static_cast<size_t>(in.idx)].ty) &&
                    global_tag_eligible(in.idx)) {
                    // 历史路径：含 '$' 的 mangled tag 符号 parse_operand 拒绝 →
                    // emit2 文本兜底列 0 Raw。转换构造复刻该兜底，不能用缓存单元。
                    move_to(MOperand(global_tag_label(in.idx) + "(%rip)"), MOperand(tag_src(in.a)));
                }
                break;
            case IrOp::GlobalAddr:
                emit2(MOp::kLeaq, global_mop(in.idx), kRax);
                move_to(dst_mop(in.dst), mreg_operand(kRax));
                break;
            case IrOp::ClassAddr: {
                char b[24];
                auto rr = std::to_chars(b, b + sizeof b, in.imm);
                std::string sym = ".Lvt";
                sym.append(b, rr.ptr);
                emit2(MOp::kLeaq, op_mem_sym(std::move(sym), "%rip"), kRax);
                move_to(dst_mop(in.dst), mreg_operand(kRax));
                break;
            }
            case IrOp::MakeList: gen_make_list(in); break;
            case IrOp::MakeTuple: gen_make_list(in); break;
            case IrOp::IndexLoad:
                if (no_bounds_probe()) gen_index_unchecked_load(in);
                else gen_index_load(in);
                break;
            case IrOp::IndexLoadUnchecked: gen_index_unchecked_load(in); break;
            case IrOp::IndexStore:
                if (no_bounds_probe()) gen_index_store_unchecked(in);
                else gen_index_store(in);
                break;
            case IrOp::IndexStoreUnchecked: gen_index_store_unchecked(in); break;
            case IrOp::Len: {
                // 静态类型是 unknown 时必须走运行时探针（pa_any_len）。
                // 原来是无条件 `movq a; movq (%rax)` —— 直接按 list 布局读 +0，
                // 于是 `def h(x): return len(x)` 被 list 和 int 各调一次时，
                // 第二个调用点把整数当指针解引用（ASan: SEGV on 0x7），
                // **进程段错误**且不可捕获。0.476/0.558/0.924/0.951 全部复现。
                // 同族的 x[0] / x+1 早已走 pa_any_index / 算术探针并正确抛
                // TypeError，只有 Len 这条漏了。
                TypePtr lt = ty_of(in.a);
                if (lt && lt->kind == TyKind::Unknown) {
                    emit2(MOp::kMovq, src_mop(in.a), arg_reg_i(0));
                    line("call pa_any_len");
                    emit2(MOp::kMovq, kRax, kRax);
                    move_to(dst_mop(in.dst), mreg_operand(kRax));
                } else {
                    // R40 qsim17（PYADAMAS_LEN_DIRECT，默认开；=0 回退）：
                    // 基址已在寄存器且不带 tag 时直接寻址 —— 目标寄存器
                    // 一条 mov，目标内存两条（旧序列固定先搬 %rax 共 3 条）。
                    static const bool len_direct = [] {
                        const char* v = std::getenv("PYADAMAS_LEN_DIRECT");
                        return v != nullptr && v[0] == '1' && v[1] == '\0';
                    }();
                    const MOperand& bop = src_mop(in.a);
                    if (len_direct && bop.kind == MOperandKind::Reg &&
                        bop.reg != kMRegNone && !vreg_tagged(in.dst)) {
                        const MOperand& dop = dst_mop(in.dst);
                        if (dop.kind == MOperandKind::Reg) {
                            emit2(MOp::kMovq, op_mem(bop.reg), dop.reg);
                        } else {
                            emit2(MOp::kMovq, op_mem(bop.reg), kRax);
                            move_to(dop, mreg_operand(kRax));
                        }
                    } else {
                        emit2(MOp::kMovq, src_mop(in.a), kRax);
                        emit2(MOp::kMovq, op_mem(kRax), kRax);
                        move_to(dst_mop(in.dst), mreg_operand(kRax));
                    }
                }
                break;
            }
            case IrOp::ObjNew: gen_obj_new(in); break;
            case IrOp::StructNew: gen_struct_new(in); break;
            case IrOp::StructCopy: gen_struct_copy(in); break;
            case IrOp::FieldLoad: gen_field_load(in); break;
            case IrOp::FieldStore: gen_field_store(in); break;
            case IrOp::PtrLoad: gen_ptr_load(in); break;
            case IrOp::PtrStore: gen_ptr_store(in); break;
            case IrOp::VCall:
                // 2 路守卫直调（P8，PYADAMAS_DEVIRT_GUARD，IR 级标注）：优先用
                // inline 路径（叶子内联/INLINE_OPT P2 守卫直调更彻底），没命中
                // 再看 IR 级静态候选，最后回退原 vcall。标注为空时
                // gen_guarded_vcall_ir 一次分支即返回，默认路径不变。
                if (gen_guarded_vcall(in)) break;
                if (gen_guarded_vcall_ir(in)) break;
                gen_vcall(in);
                break;
            case IrOp::VCallStatic: gen_vcall_static(in); break;
            case IrOp::SuperVCall: gen_super_vcall(in); break;
            case IrOp::CallDirect: gen_call_direct(in); break;
            case IrOp::CallPtr: gen_call_ptr(in); break;
            case IrOp::Call: gen_call(in); break;
            case IrOp::CallRt: gen_call_rt(in); break;
            case IrOp::CallExtern: gen_call_extern(in); break;
            case IrOp::LoadExtern: gen_load_extern(in); break;
            case IrOp::StoreExtern: gen_store_extern(in); break;
            case IrOp::Setjmp: gen_setjmp(in); break;
            case IrOp::EhBegin: gen_eh_begin(); break;
            case IrOp::EhEnd: gen_eh_end(); break;
            case IrOp::EhLandingPad: gen_eh_landing_pad(); break;
            case IrOp::ImportModule: {
                const std::string& name = m_->imports[static_cast<size_t>(in.imm)];
                line(pa_format("leaq {}(%rip), {}", module_ready_symbol(name), arg_reg_i(0)));
                line(pa_format("leaq {}(%rip), {}", module_init_symbol(name), arg_reg_i(1)));
                spill_fp_slots();
                line("call pa_import_module");
                reload_fp_slots();
                break;
            }
            case IrOp::Jump:
                if (!(opt_ >= 2 && layout_next_is(in.target)))
                    emit_jmp("jmp", block_label(in.target));
                break;
            case IrOp::Branch: gen_branch(in); break;
            case IrOp::Return: gen_return(in); break;
            case IrOp::SlotAddr: {
                int slot = in.idx;
                emit2(MOp::kLeaq, gen_ ? gen_smem_mop(slot) : smem_mop(slot), kRax);
                move_to(dst_mop(in.dst), mreg_operand(kRax));
                break;
            }
            case IrOp::GenNew: {
                const auto& g = m_->generators[static_cast<size_t>(in.imm)];
                // 四个实参按 ABI 位置走：n_slots / resume / gcrel / frame_kind。
                // Win64 只有 4 个整型实参寄存器，这里正好用满；第 4 个在
                // SysV 是 %rcx，在 Win64 是 %r9。
                emit_imm_op("movq", g.n_slots, arg_reg_i(0));
                line(pa_format("leaq {}(%rip), {}", entry_ref(g.resume), arg_reg_i(1)));
                line(pa_format("leaq .Lgengcrel{}(%rip), {}", in.imm, arg_reg_i(2)));
                emit_imm_op("movq", g.frame_kind, arg_reg_i(3));
                line("call pa_gen_new");
                move_to(dst_op(in.dst), "%rax");
                break;
            }
            case IrOp::GenSetSlot:
                // 基址 %rax + 值暂存：值不能借实参寄存器（Win64 下 arg_reg_i(3)
                // 是 %r9，而这里根本没有调用），走 ABI 的 scratch_field。
                emit2(MOp::kMovq, src_mop(in.args[0]), kRax);
                emit2(MOp::kMovq, src_mop(in.args[1]), target_abi().scratch_field);
                emit2(MOp::kMovq, target_abi().scratch_field, op_mem(kRax, 8 * (10 + in.idx)));
                break;
            case IrOp::GenGetState:
                line("movq 0(%r15), %rax");
                move_to(dst_op(in.dst), "%rax");
                break;
            case IrOp::GenClosing:
                line("movq 40(%r15), %rax");
                move_to(dst_op(in.dst), "%rax");
                break;
            case IrOp::GenGetExc:
                line("movq 64(%r15), %rax");
                move_to(dst_op(in.dst), "%rax");
                break;
            case IrOp::GenTakeExc:
                line("movq 64(%r15), %rax");
                line("movq $0, 64(%r15)");
                move_to(dst_op(in.dst), "%rax");
                break;
            case IrOp::GenSent:
                line("movq 16(%r15), %rax");
                move_to(dst_op(in.dst), "%rax");
                // P3-1b：send 边界无 tag 来源 → UNK 探针回退（不写会残留
                // 上一轮的陈旧 tag）。
                emit_tag_imm(in.dst, kTagUnk);
                break;
            case IrOp::GenYield:
                if (in.a != kNoReg) emit2(MOp::kMovq, src_mop(in.a), kRax);
                else emit2(MOp::kXorl, kEax, kEax);
                emit2(MOp::kMovq, kRax, op_mem(kR15, 24));
                emit_imm(MOp::kMovq, in.imm, op_mem(kR15, 0));
                emit2(MOp::kXorl, kEax, kEax);
                emit_epilogue();
                break;
            case IrOp::GenAwait:
                if (in.a != kNoReg) emit2(MOp::kMovq, src_mop(in.a), kRax);
                else emit2(MOp::kXorl, kEax, kEax);
                emit2(MOp::kMovq, kRax, op_mem(kR15, 24));
                emit_imm(MOp::kMovq, in.imm, op_mem(kR15, 0));
                line("movq $3, 8(%r15)");
                line("xorl %eax, %eax");
                emit_epilogue();
                break;
            case IrOp::GenRethrow:
                emit2(MOp::kMovq, kR15, arg_reg_i(0));
                line("call pa_coro_rethrow");
                line("ud2");
                break;
            case IrOp::GenDone:
                if (in.a != kNoReg) {
                    emit2(MOp::kMovq, src_mop(in.a), kRax);
                    emit2(MOp::kMovq, kRax, op_mem(kR15, 24));
                }
                line("movq $1, 8(%r15)");
                line("xorl %eax, %eax");
                emit_epilogue();
                break;
        }
    }

// x = y 这种加载能不能省掉，看两件事：
    //   1. 变量 x 在寄存器里（否则读出来就得写回一个栈槽，省不了）
    //   2. 这个临时值只被读一次，且读的时候中间没有对 x 的赋值
    // 都满足时，临时值直接指向 x 的寄存器，整条指令消失。
void AsmGen::gen_load_slot(const Inst& in) {
        // P3：unknown 槽不走别名优化（别名只搬 payload 会丢 tag），
        // 老老实实搬 payload + tag 两个字。冷路径，正确性优先。
        if (slot_tagged(in.idx)) {
            // R22：本条真的发指令时作废「上一条 unchecked 下标 data 指针」复用
            // 状态（两种优化相邻但语义无关，保守失效最省事）。
            idx_fast_flags_ &= ~kIdxUncheckedPrevOk;
            move_to(dst_mop(in.dst), slot_mop(in.idx));
            if (vreg_tagged(in.dst))
                move_to(tag_mop(in.dst), slot_tag_mop(in.idx));
            else
                emit_tag_imm(in.dst, kTagUnk);
            return;
        }
        // R36（PYADAMAS_ARG_HOIST）：形参入口 ABI 寄存器直通。判定（见
        // backend/param_pin.cpp）已保证本 load 在任何会破坏实参寄存器的指令
        // 之前，且 dst vreg 的全部使用都在同一块、也在破坏点之前 —— 所以整条
        // load 可以别名到入口实参寄存器（单次使用），否则在此搬一次真 mov
        // （值已安全离开该寄存器，后续使用任意）。
        if (in.idx >= 0 && static_cast<size_t>(in.idx) < slot_entry_reg_.size() &&
            slot_entry_reg_[static_cast<size_t>(in.idx)] != nullptr) {
            const MOperand& er = mreg_operand(
                mreg_from_name(slot_entry_reg_[static_cast<size_t>(in.idx)]));
            if (dst_loc_.empty() && in.dst != kNoReg && in.dst < use_count_.size() &&
                use_count_[in.dst] == 1 && !cross_block_[in.dst]) {
                alias_[in.dst] = er;
                return;
            }
            idx_fast_flags_ &= ~kIdxUncheckedPrevOk;
            move_to(dst_mop(in.dst), er);
            return;
        }
        const MOperand& sop = slot_mop(in.idx);
        // 融合目标非空时**必须**真的写过去，不能走别名——别名只是
        // 让 %v 指向变量的位置，而 `store.slot s, %v` 已经被吞掉，
        // 变量的位置不会有任何变化，值就悄悄丢了。
        if (dst_loc_.empty() && in.dst != kNoReg &&
            in.dst < use_count_.size() &&
            use_count_[in.dst] == 1 && !cross_block_[in.dst] &&
            (opt_ >= 1 || sop.kind == MOperandKind::Reg)) {
            // 读之后、第一次真正使用之前不能有对该变量的赋值。
            bool clobbered = false;
            auto stv = block_stores_.find(in.idx);
            const int us = block_use_.first_use(in.dst);
            if (stv != block_stores_.end() && us >= 0) {
                auto it = std::upper_bound(stv->second.begin(), stv->second.end(), cur_pos_);
                if (it != stv->second.end() && *it < us) clobbered = true;
            }
            if (!clobbered) {
                alias_[in.dst] = sop;
                return;
            }
        }
        idx_fast_flags_ &= ~kIdxUncheckedPrevOk;
        move_to(dst_mop(in.dst), sop);
    }

void AsmGen::gen_const_int(const Inst& in) {
        const MOperand& d = dst_mop(in.dst);
        // P2：bool 常量（True/False 降级成 const.int ty=bool）发 BOOL tag。
        TypePtr ct = ty_of(in.dst);
        emit_tag_imm(in.dst, (tag_.type_tags && ct && ct->kind == TyKind::Bool)
                                 ? kTagBool : kTagInt);
        if (in.imm >= INT32_MIN && in.imm <= INT32_MAX) {
            // 目的被分到 xmm（float 槽/临时值）时不能直接发「立即数→xmm」：
            // x86 没有这个编码（as 报 operand type mismatch）。过一下 %rax，
            // 与 store_slot_checked 对「xmm 槽 + 立即数」的处理一致。
            if (d.kind == MOperandKind::Reg && d.reg >= kXmm0 && d.reg <= kXmm15) {
                emit_imm(MOp::kMovq, in.imm, kRax);
                emit2(MOp::kMovq, kRax, d);
            } else {
                emit_imm(MOp::kMovq, in.imm, d);
            }
        } else {
            emit_imm_hex(MOp::kMovabsq, static_cast<uint64_t>(in.imm), kRax);
            emit2(MOp::kMovq, kRax, d);
        }
    }

void AsmGen::gen_const_float(const Inst& in) {
        uint64_t bits = 0;
        std::memcpy(&bits, &in.fimm, sizeof(bits));
        emit_imm_hex(MOp::kMovabsq, bits, kRax);
        emit2(MOp::kMovq, kRax, kXmm0);
        move_fp(dst_mop(in.dst), mreg_operand(kXmm0));
    }

void AsmGen::gen_bin(const Inst& in) {
        TypePtr ty = in.ty;
        if (ty && (ty->kind == TyKind::Str || ty->kind == TyKind::Bytes)) {
            if (in.bop != BinKind::Add) {
                line("# unsupported string operator");
                return;
            }
            emit2(MOp::kMovq, src_mop(in.a), arg_reg_i(0));
            emit2(MOp::kMovq, src_mop(in.b), arg_reg_i(1));
            spill_fp_slots();
            // str 的 pub 相加、bytes 的 pub = 字节数，两个入口分开
            line(ty->kind == TyKind::Bytes ? "call pa_bytes_concat" : "call pa_str_concat");
            reload_fp_slots();
            move_to(dst_mop(in.dst), mreg_operand(kRax));
            return;
        }
        if (ir_is_float(ty)) {
            gen_bin_fp(in);
        } else {
            gen_bin_int(in);
        }
    }


void AsmGen::gen_bin_int(const Inst& in) {
        // 定宽整数（P1）走独立的宽度/符号路径；默认 int 的代码路径逐字不变。
        if (in.ty && is_fixed_int(in.ty)) {
            gen_bin_int_fixed(in);
            return;
        }
        // 结构化操作数直取（缓存单元引用，免字符串拷贝与回解析）。
        const MOperand& sa = src_mop(in.a);
        const MOperand& sb = src_mop(in.b);
        const MOperand& d = dst_mop(in.dst);
        // PYADAMAS_CALL_LEA：目标位置就是紧邻调用的整型实参寄存器（block 的
        // 融合把 dst_loc_ 指到这里）→ add/sub 直接算进目标：sa 在寄存器且
        // sb 是立即数时用一条 lea，其余 mov+op 两条；省掉经 %rax 的第三条。
        if (d.kind == MOperandKind::Reg && !dst_loc_.empty()) {
            bool is_arg_reg = false;
            for (int ai = 0; ai < kMaxIntArgs(); ++ai)
                if (d.reg == mreg_from_name(arg_reg_i(ai))) { is_arg_reg = true; break; }
            if (is_arg_reg && (in.bop == BinKind::Add || in.bop == BinKind::Sub)) {
                if (sa.kind == MOperandKind::Reg && sb.kind == MOperandKind::Imm) {
                    int64_t disp = in.bop == BinKind::Add ? sb.imm : -sb.imm;
                    if (sb.imm != INT64_MIN && disp >= INT32_MIN && disp <= INT32_MAX) {
                        emit2(MOp::kLeaq, op_mem(sa.reg, disp), d);
                        return;
                    }
                } else if (sa.text != d.text && sb.text != d.text &&
                           !mop_uses_reg(sa, d.reg) && !mop_uses_reg(sb, d.reg)) {
                    // sb 也是目标寄存器时不能先写 d（会毁掉右操作数），退回通用路径。
                    // R31：目标寄存器 d 若是某个内存操作数的基址/变址寄存器（例如
                    // 第 3 个整型实参寄存器就是 scratch_ptr %rdx，而 R31 的下标
                    // 双装载融合把元素别名成 (%rdx)/(%rdx,8)），先写 d 会毁掉
                    // 地址 —— 这类也退回通用路径（%rax 中转，最后才写 d）。
                    emit2(MOp::kMovq, sa, d);
                    emit2(in.bop == BinKind::Add ? MOp::kAddq : MOp::kSubq, sb, d);
                    return;
                }
            }
        }

        // 目标位置恰好装着左操作数时，可以就地算：`x = x + y` 变成
        // 一条 `addq y, x`。这是变量提升之后最常见的形状，省掉
        // 「搬到 rax、算、搬回去」两条指令。
        if (d.kind == MOperandKind::Reg && sa.text == d.text) {
            switch (in.bop) {
                case BinKind::Add: emit2(MOp::kAddq, sb, d); return;
                case BinKind::Sub: emit2(MOp::kSubq, sb, d); return;
                case BinKind::Mul: emit2(MOp::kImulq, sb, d); return;
                case BinKind::BitAnd: emit2(MOp::kAndq, sb, d); return;
                case BinKind::BitOr: emit2(MOp::kOrq, sb, d); return;
                case BinKind::BitXor: emit2(MOp::kXorq, sb, d); return;
                // 移位量必须落在 %cl（x86 硬性要求），不能按实参位置装填：
                // Win64 的 arg_reg_i(3) 是 %r9。SysV 下两者同为 %rcx。
                case BinKind::Shl:
                    emit2(MOp::kMovq, sb, kRcx);
                    emit2(MOp::kShlq, kCl, d);
                    return;
                case BinKind::Shr:
                    emit2(MOp::kMovq, sb, kRcx);
                    emit2(MOp::kSarq, kCl, d);
                    return;
                // 2 的幂除数 / 取模：gen_div_const 的幂快路径本来就是在同一个
                // 寄存器上发一条 AND / SAR —— `x % 2^k` == `x & (2^k-1)`、
                // `x // 2^k` == 算术右移，补码下对负数与 INT64_MIN 都成立
                // （证明见 div_const.cpp 的幂快路径注释）。目标位置就是左操作数
                // 所在寄存器时可以直接就地算：`n = n // 2` 从
                // `mov n,rax; sar $1,rax; mov rax,n` 三条变一条
                // （collatz 内层循环每轮一次，约占该例 10% 指令数）。
                // 只接 >1 的正 2 的幂；负数/非幂除数继续走 gen_div_const 通用路径。
                case BinKind::FloorDiv:
                case BinKind::Mod:
                    if (opt_ >= 2 && int_inplace_div_on()) {
                        const int64_t divisor = sb.kind == MOperandKind::Imm ? sb.imm : 0;
                        // R35 DIVPOW2WIDE：2^31 的掩码仍是 imm32（INT32_MAX），
                        // 与 gen_div_const 的幂快路径同口径放宽（=0 回退）。
                        const int64_t max_div =
                            div_pow2_wide_on() ? (INT64_C(1) << 31) : INT32_MAX;
                        if (divisor > 1 && divisor <= max_div &&
                            (divisor & (divisor - 1)) == 0) {
                            const int pl = pow2_log2(divisor);
                            if (in.bop == BinKind::Mod) {
                                emit_imm(MOp::kAndq, divisor - 1, d);
                            } else {
                                emit_imm(MOp::kSarq, pl, d);
                            }
                            return;
                        }
                    }
                    break;
                default: break;  // / 与 ** 要用 rax/rdx，走通用路径
            }
        }

        // 右操作数已经在 %rax（紧邻的 CallDirect 返回值经 alias 传进来）：
        // 交换律 Bin 把两个操作数换过来就地算，省掉「返回值落临时槽 + 装左
        // 操作数」两条（`movq %rax,槽` + `movq sa,%rax` + `op 槽,%rax`
        // → `op sa,%rax`）。非交换律不会出现这种形态：融合判据
        // can_fuse_call_result_bin() 只对交换律放行，这里不做换序。
        // R36：目标在内存（栈槽）、左操作数在**整数 ABI 实参寄存器**、右操作数
        // 是 imm32 的 add/sub → `leaq disp(实参寄存器), %rax` + 存一次（2 条），
        // 省掉通用路径的 `mov 实参寄存器,%rax; op imm,%rax` 里的那条 mov（3→2）。
        // 典型来源：形参寄存器直通后，`n-2` 这类派生值是跨第一个调用保存的。
        // 只在左操作数是实参寄存器时生效，控制生成码影响面。
        if (d.kind == MOperandKind::Mem && sa.kind == MOperandKind::Reg &&
            sb.kind == MOperandKind::Imm &&
            (in.bop == BinKind::Add || in.bop == BinKind::Sub)) {
            bool sa_is_arg = false;
            for (int ai = 0; ai < kMaxIntArgs(); ++ai)
                if (sa.reg == mreg_from_name(arg_reg_i(ai))) {
                    sa_is_arg = true;
                    break;
                }
            const int64_t disp = in.bop == BinKind::Add ? sb.imm : -sb.imm;
            if (sa_is_arg && sa.reg != kRax && sb.imm != INT64_MIN &&
                disp >= INT32_MIN && disp <= INT32_MAX) {
                emit2(MOp::kLeaq, op_mem(sa.reg, disp), kRax);
                move_to(d, mreg_operand(kRax));
                return;
            }
        }
        if (sb.text == mreg_operand(kRax).text && sa.text != mreg_operand(kRax).text &&
            bin_commutative(in.bop)) {
            switch (in.bop) {
                case BinKind::Add: emit2(MOp::kAddq, sa, kRax); break;
                case BinKind::Mul: emit2(MOp::kImulq, sa, kRax); break;
                case BinKind::BitAnd: emit2(MOp::kAndq, sa, kRax); break;
                case BinKind::BitOr: emit2(MOp::kOrq, sa, kRax); break;
                case BinKind::BitXor: emit2(MOp::kXorq, sa, kRax); break;
                default: break;  // bin_commutative() 只列了上面五种
            }
            move_to(d, mreg_operand(kRax));
            return;
        }

        // 左操作数已经在 %rax（前一条指令的结果通过 alias 传进来）时
        // 不要发 movq %rax,%rax —— 纯冗余指令，在整数循环里每轮一条。
        if (sa.text != mreg_operand(kRax).text) emit2(MOp::kMovq, sa, kRax);
        switch (in.bop) {
            case BinKind::Add: emit2(MOp::kAddq, sb, kRax); break;
            case BinKind::Sub: emit2(MOp::kSubq, sb, kRax); break;
            case BinKind::Mul: emit2(MOp::kImulq, sb, kRax); break;
            case BinKind::BitAnd: emit2(MOp::kAndq, sb, kRax); break;
            case BinKind::BitOr: emit2(MOp::kOrq, sb, kRax); break;
            case BinKind::BitXor: emit2(MOp::kXorq, sb, kRax); break;
            case BinKind::Shl:
                emit2(MOp::kMovq, sb, kRcx);
                emit2(MOp::kShlq, kCl, kRax);
                break;
            case BinKind::Shr:
                emit2(MOp::kMovq, sb, kRcx);
                emit2(MOp::kSarq, kCl, kRax);
                break;
            case BinKind::Div:
                if (gen_div_const(in, kDivModeTrunc)) break;
                emit2(MOp::kMovq, sb, div_reg());
                gen_div_guard();
                emit0(MOp::kCqto);
                if (!target_abi().gnu_cfi) emit2(MOp::kMovq, kR10, kRcx);
                emit1(MOp::kIdivq, kRcx);
                break;
            case BinKind::Mod: gen_mod(in); break;
            case BinKind::FloorDiv: gen_floordiv(in); break;
            case BinKind::Pow:
                emit2(MOp::kMovq, sa, arg_reg_i(0));
                emit2(MOp::kMovq, sb, arg_reg_i(1));
                spill_fp_slots();
                line("call pa_pow_i64");
                reload_fp_slots();
                break;
        }
        move_to(d, mreg_operand(kRax));
    }

// x86 的 idiv 向零取整，Python 的 // 向下取整，余数符号也不同。
    // 差 1 的修正必须做对，否则负数的 // 和 % 全是错的。
void AsmGen::gen_floordiv(const Inst& in) {
        if (gen_div_const(in, kDivModeFloor)) return;
        std::string done = fresh_label("fdiv");
        emit2(MOp::kMovq, src_mop(in.b), mreg_from_name(div_reg()));
        gen_div_guard();
        line("cqto");
        if (!target_abi().gnu_cfi) line("movq %r10, %rcx");
        line("idivq %rcx");
        line("testq %rdx, %rdx");
        emit_jmp("je", done);
        line("movq %rdx, %r8");
        line("xorq %rcx, %r8");
        emit_jmp("jns", done);
        line("decq %rax");
        label(done);
    }

// Python 的 % 结果与除数同号（-7 % 3 == 2），x86 的余数与被除数同号，
    // 差一个除数，需要补回来。
void AsmGen::gen_mod(const Inst& in) {
        if (gen_div_const(in, kDivModeMod)) return;
        std::string done = fresh_label("mod");
        emit2(MOp::kMovq, src_mop(in.b), mreg_from_name(div_reg()));
        gen_div_guard();
        line("cqto");
        if (!target_abi().gnu_cfi) line("movq %r10, %rcx");
        line("idivq %rcx");
        line("testq %rdx, %rdx");
        emit_jmp("je", done);
        line("movq %rdx, %r8");
        line("xorq %rcx, %r8");
        emit_jmp("jns", done);
        line("addq %rcx, %rdx");
        label(done);
        line("movq %rdx, %rax");
    }

void AsmGen::gen_bin_fp(const Inst& in) {
        const MOperand& d = dst_mop(in.dst);
        bool simple = in.bop == BinKind::Add || in.bop == BinKind::Sub ||
                      in.bop == BinKind::Mul || in.bop == BinKind::Div;
        // 结果直接落在提升过的浮点寄存器时，把左操作数装进目标寄存器
        // 就地算。累加 `s = s + ...` 因此只剩一条 addsd。
        if (opt_ >= 1 && simple && d.kind == MOperandKind::Reg &&
            d.reg >= kXmm0 && d.reg <= kXmm15) {
            const MOperand& sa = src_mop(in.a);
            const MOperand& sb = src_mop(in.b);
            // 就地算的前提：装左操作数不能覆盖右操作数的**当前值**。
            // 右操作数恰好是提升在 d 里的槽值时（`s = a[j] - s`：累加器槽 s
            // 提升到 dst，a[j] 在栈上），先 movsd a -> d 会毁掉旧 s，随后
            // `subsd d, d` 恒为 0（旧误编译）。这种形状退回下面的 kXmm0 通用
            // 路径：先装 xmm0，算完再落到 d，与 -O0 结果一致。
            // 左操作数就是 d 时无覆盖问题（`s = s - a[j]` 仍是单条 subsd）。
            if (sb.text != d.text || sa.text == d.text) {
                if (sa.text != d.text) move_fp(d, sa);
                switch (in.bop) {
                    case BinKind::Add: emit2(MOp::kAddsd, sb, d); break;
                    case BinKind::Sub: emit2(MOp::kSubsd, sb, d); break;
                    case BinKind::Mul: emit2(MOp::kMulsd, sb, d); break;
                    case BinKind::Div: emit2(MOp::kDivsd, sb, d); break;
                    default: break;
                }
                return;
            }
        }
        move_fp(mreg_operand(kXmm0), src_mop(in.a));
        switch (in.bop) {
            case BinKind::Add: emit2(MOp::kAddsd, src_mop(in.b), kXmm0); break;
            case BinKind::Sub: emit2(MOp::kSubsd, src_mop(in.b), kXmm0); break;
            case BinKind::Mul: emit2(MOp::kMulsd, src_mop(in.b), kXmm0); break;
            case BinKind::Div: emit2(MOp::kDivsd, src_mop(in.b), kXmm0); break;
            case BinKind::FloorDiv:
                // floor(a / b)：先除再向下取整。roundsd 要 SSE4.1，
                // 为了兼容性走 libm。
                emit2(MOp::kDivsd, src_mop(in.b), kXmm0);
                spill_fp_slots();
                line("call floor");
                reload_fp_slots();
                break;
            case BinKind::Mod: {
                // C 的 fmod 余数与被除数同号，Python 的 % 与除数同号，
                // 两者在异号时差一个 |b|，这里补上。xmm1 是调用者保存的，
                // fmod 回来必须重新装 b。余数为 0 时 Python 取除数的符号，
                // 所以 -0.0 % 3.0 是 0.0 而不是 -0.0。
                std::string done = fresh_label("fmod");
                std::string nz = fresh_label("fmodnz");
                emit2(MOp::kMovsd, src_mop(in.b), kXmm1);
                spill_fp_slots();
                line("call fmod");
                reload_fp_slots();
                emit2(MOp::kMovsd, src_mop(in.b), kXmm1);
                line("xorpd %xmm2, %xmm2");
                line("ucomisd %xmm2, %xmm0");
                emit_jmp(MOp::kJp, done);  // NaN 原样返回
                emit_jmp(MOp::kJne, nz);
                line("movq %xmm1, %rdx");
                line("movabsq $0x8000000000000000, %rax");
                line("andq %rdx, %rax");
                line("movq %rax, %xmm0");  // ±0.0，符号跟除数
                emit_jmp("jmp", done);
                label(nz);
                line("movq %xmm0, %rax");
                line("movq %xmm1, %rdx");
                line("xorq %rdx, %rax");
                emit_jmp(MOp::kJns, done);  // 同号，无需修正
                line("addsd %xmm1, %xmm0");
                label(done);
                break;
            }
            case BinKind::Pow:
                emit2(MOp::kMovsd, src_mop(in.b), kXmm1);
                spill_fp_slots();
                line("call pow");
                reload_fp_slots();
                break;
            default:
                line("# unsupported float operator");
                break;
        }
        move_fp(dst_mop(in.dst), mreg_operand(kXmm0));
    }

// xmm3-7 浮点临时值只被「会正常返回的调用」和「使用 xmm3-7 的指令」
// 破坏。与 GPR 临时池（r8-r11）的判定独立：整数 div/mod/floordiv 的
// 魔数/idiv 序列只用 GPR scratch（panic 调用不返回），不碰 xmm ——
// spectral_norm 的 eval_a 内联后含 //2，旧判定把整块踢出临时分配，
// 所有浮点中间值被迫走栈往返。浮点 FloorDiv/Mod/Pow 调 floor/fmod/pow
// 会正常返回 → 不安全；列表 IndexLoad 的越界慢路径不返回 → 安全，
// 字符串 IndexLoad 调 pa_str_char_at 会返回 → 不安全。
void AsmGen::gen_eh_begin() {
    // 保护区起点：标签地址 = 紧随其后的第一条指令。
    //
    // 同时标记「进入表驱动展开区」：C 运行时抛的异常（IndexError /
    // ZeroDivisionError 等）走的是 exc_longjmp，它据此改走 _Unwind，
    // 否则 setjmp 路径的 handler 栈抓不到这些异常。
    if (tag_.eh_begin_seq < tag_.eh_begin_labels.size())
        label(tag_.eh_begin_labels[tag_.eh_begin_seq++]);
    line("call pa_eh_enter");
}

void AsmGen::gen_eh_end() {
    // 保护区终点。先退标记再落标签：标签之后的代码已不在保护区里。
    line("call pa_eh_leave");
    if (tag_.eh_end_seq < tag_.eh_end_labels.size())
        label(tag_.eh_end_labels[tag_.eh_end_seq++]);
}

void AsmGen::gen_eh_landing_pad() {
    // landing pad 入口：%rax 是展开包装指针（personality 的 GR0）；紧随其后的
    // CallRt EhLand 会把它作为第一个实参传给 pa_eh_land。
    if (tag_.eh_lp_seq < tag_.eh_lp_labels.size()) label(tag_.eh_lp_labels[tag_.eh_lp_seq++]);
    // P2（type_tags）：异常展开落点清 tag 侧信道 —— 抛异常的调用可能没被
    // 被调读走（被调无 tag 形参），stale 值不能被之后的回调误读。
    if (tag_.type_tags) {
        line("movq $0, " + tls_sym("pa_ptag_in"));
        line("movq $0, " + tls_sym("pa_ptag_len"));
    }
}

}  // namespace pyadamas
