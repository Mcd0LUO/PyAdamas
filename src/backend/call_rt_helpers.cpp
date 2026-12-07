// backend/call_rt.cpp —— 运行期调用的实参装填
//
// gen_call_rt 的 case 按实参形态（整数/浮点/混合）分组后搬到这里：
// 每个 gen_rt_* 只负责把实参搬进对应寄存器，调用序列和返回值落盘
// 仍由 backend/call.cpp 的 gen_call_rt 负责。
#include <charconv>
#include "backend/impl.h"

namespace pyadamas {

// call_rt_helpers.cpp —— RtFn 调用的实参放置/小包装发射（0.778 从 call_rt.cpp 拆出）

void AsmGen::gen_rt_none(const Inst& in) {
        (void)in;
    }

// 按实参个数装填 SysV 整数寄存器。分组表（gen_rt_args）里同一个
// gen_rt_iN 会承接不同参数个数的 RtFn（例如 Raise 只有 2 个实参，却和
// 4 参的 RtFn 同组）。以前无条件读 args[0..N-1] 会越界读 vector ——
// ASan 一跑就炸。这里按 args.size() 发射，多余寄存器不写。

void AsmGen::gen_rt_args_n(const Inst& in, int n) {
    const int m = static_cast<int>(in.args.size());
    const int k = m < n ? m : n;
    for (int i = 0; i < k; ++i) emit_arg(i, false, i, src_mop(in.args[i]));
}

void AsmGen::gen_rt_i1(const Inst& in) { gen_rt_args_n(in, 1); }

// ── int-tag 实验：unknown↔int / 堆 边界的行内化（0.945）────────────
//
// int-tag 表示让每个 unknown↔int 边界都要调一次运行时（pa_nanbox_int_lenient /
// pa_any_encode_int / pa_any_encode_heap），Any 密集负载实测 +5%~+92%。这里把
// 热路径整段发成 3~8 条指令，慢路径（堆探测/装箱）仍落回原运行时函数，语义逐条对齐：
//
//   AnyEncodeHeap  : 恒等（堆指针在 unknown 域就是裸指针）
//   AnyUntagValue  : 高 16 位 == 0xFFF9 → 符号扩展低 48 位，否则原样
//   AnyIntLenient  : 同上，但先查 pa_nanbox_int_tag（运行期开关）
//   AnyEncodeInt   : v==0 → 0；-2^47<=v<2^47 → 0xFFF9|v；否则 call 慢路径
//                    （慢路径覆盖堆值/big 与超 48 位值）
//
// 返回 true 表示这条指令已经发完，gen_call_rt 不要再补 call。
bool AsmGen::gen_nanbox_inline(const Inst& in, RtFn fn) {
    if (in.args.size() != 1) return false;
    const std::string src = src_op(in.args[0]);
    const auto store_rax = [&] {
        if (!dst_unused(in)) emit2(MOp::kMovq, kRax, dst_mop(in.dst));
    };
    if (fn == RtFn::AnyEncodeHeap) {
        line("movq " + src + ", %rax");
        store_rax();
        return true;
    }
    if (fn == RtFn::AnyUntagValue || fn == RtFn::AnyIntLenient) {
        const std::string done = fresh_label("nbu");
        line("movq " + src + ", %rax");
        line("movq %rax, %rcx");
        line("shrq $48, %rcx");
        line("cmpq $0xFFF9, %rcx");
        emit_jmp(MOp::kJne, done);
        if (fn == RtFn::AnyIntLenient) {
            line("cmpl $0, pa_nanbox_int_tag(%rip)");
            emit_jmp(MOp::kJe, done);
        }
        line("shlq $16, %rax");
        line("sarq $16, %rax");
        label(done);
        store_rax();
        return true;
    }
    if (fn == RtFn::AnyEncodeInt) {
        // 快路径只覆盖「绝不可能是指针」的值域：负数（符号位 1）与小于 2^44 的
        // 正数。堆指针都落在高正数区间，必须走慢路径的 is_heap 探测，否则会被
        // 当整数打 tag（实测 206/122 把字符串指针打成数字）。
        const std::string done = fresh_label("nbei");
        const std::string fits = fresh_label("nbeif");
        const std::string slow = fresh_label("nbeis");
        const std::string neg = fresh_label("nbein");
        line("movq " + src + ", %rax");
        line("testq %rax, %rax");
        emit_jmp(MOp::kJe, done);              /* 0 保持 0（None/0 哨兵） */
        line("cmpl $0, pa_nanbox_int_tag(%rip)");
        emit_jmp(MOp::kJe, done);              /* 开关关：原样透传 */
        line("testq %rax, %rax");
        emit_jmp(MOp::kJs, neg);               /* 负数：走负数范围检查 */
        line("movabsq $0x100000000000, %rcx");  /* 2^44 */
        line("cmpq %rcx, %rax");
        emit_jmp(MOp::kJae, slow);
        emit_jmp(MOp::kJmp, fits);
        label(neg);
        line("movq %rax, %rcx");
        line("negq %rcx");
        line("movabsq $0x800000000000, %rdx");  /* 2^47 */
        line("cmpq %rdx, %rcx");
        emit_jmp(MOp::kJae, slow);
        label(fits);
        line("movabsq $0xFFF9000000000000, %rcx");
        line("orq %rcx, %rax");
        emit_jmp(MOp::kJmp, done);
        label(slow);
        spill_fp_slots();
        emit_int_arg_copy(0, mreg_operand(kRax));
        line("call pa_any_encode_int");
        reload_fp_slots();
        label(done);
        store_rax();
        return true;
    }
    return false;
}


void AsmGen::gen_rt_i2(const Inst& in) { gen_rt_args_n(in, 2); }

void AsmGen::gen_rt_i3(const Inst& in) { gen_rt_args_n(in, 3); }

void AsmGen::gen_rt_i4(const Inst& in) { gen_rt_args_n(in, 4); }

void AsmGen::gen_rt_i5(const Inst& in) { gen_rt_args_n(in, 5); }

void AsmGen::gen_rt_i6(const Inst& in) { gen_rt_args_n(in, 6); }

void AsmGen::emit_arg(int pos, bool is_fp, int cls_idx, const MOperand& v) {
    const TargetABI& abi = target_abi();
    if (abi.positional_args) {
        // Win64：第 pos 个实参固定占第 pos 个槽，与类型无关；超过 4 个落栈。
        if (pos < 4) {
            if (is_fp) emit2(MOp::kMovsd, v, abi.arg_fp[pos]);
            else emit2(MOp::kMovq, v, abi.arg_int[pos]);
            return;
        }
        const int off = out_base() + 8 * (pos - 4);
        if (is_fp) {
            emit2(MOp::kMovsd, v, op_mem(kRsp, off));
        } else if (v.kind == MOperandKind::Mem) {
            /* 栈传实参的源操作数可能在内存里（mem-to-mem 非法）：借
               Win64 的 caller-saved scratch %r10 中转。实参寄存器只到
               %r9，%r10 不会和已装填的实参冲突。 */
            emit2(MOp::kMovq, v, kR10);
            emit2(MOp::kMovq, kR10, op_mem(kRsp, off));
        } else {
            emit2(MOp::kMovq, v, op_mem(kRsp, off));
        }
        return;
    }
    // SysV：整型与浮点各一套独立计数器；该类寄存器用完后落栈。
    if (is_fp) {
        if (cls_idx < abi.n_arg_fp) { emit2(MOp::kMovsd, v, abi.arg_fp[cls_idx]); return; }
        emit2(MOp::kMovsd, v, op_mem(kRsp, out_base() + 8 * cls_idx));
        return;
    }
    if (cls_idx < abi.n_arg_int) { emit2(MOp::kMovq, v, abi.arg_int[cls_idx]); return; }
    emit2(MOp::kMovq, v, op_mem(kRsp, out_base() + 8 * cls_idx));
}

void AsmGen::gen_rt_f1(const Inst& in) { emit_arg(0, true, 0, src_mop(in.args[0])); }

void AsmGen::gen_rt_f2(const Inst& in) {
        emit_arg(0, true, 0, src_mop(in.args[0]));
        emit_arg(1, true, 1, src_mop(in.args[1]));
    }

void AsmGen::gen_rt_f3(const Inst& in) {
        emit_arg(0, true, 0, src_mop(in.args[0]));
        emit_arg(1, true, 1, src_mop(in.args[1]));
        emit_arg(2, true, 2, src_mop(in.args[2]));
    }

void AsmGen::gen_rt_f4(const Inst& in) {
        emit_arg(0, true, 0, src_mop(in.args[0]));
        emit_arg(1, true, 1, src_mop(in.args[1]));
        emit_arg(2, true, 2, src_mop(in.args[2]));
        emit_arg(3, true, 3, src_mop(in.args[3]));
    }

void AsmGen::gen_rt_i1f1(const Inst& in) {
        emit_arg(0, false, 0, src_mop(in.args[0]));
        emit_arg(1, true, 0, src_mop(in.args[1]));
    }

// (int, int, double)：0.537 buffer 写入用 —— 前两个走整型寄存器，第三个走 xmm0。
void AsmGen::gen_rt_i2f1(const Inst& in) {
        emit_arg(0, false, 0, src_mop(in.args[0]));
        emit_arg(1, false, 1, src_mop(in.args[1]));
        emit_arg(2, true, 0, src_mop(in.args[2]));
    }

void AsmGen::gen_rt_i1f2(const Inst& in) {
        emit_arg(0, false, 0, src_mop(in.args[0]));
        emit_arg(1, true, 0, src_mop(in.args[1]));
        emit_arg(2, true, 1, src_mop(in.args[2]));
    }

void AsmGen::gen_rt_i1f3(const Inst& in) {
        emit_arg(0, false, 0, src_mop(in.args[0]));
        emit_arg(1, true, 0, src_mop(in.args[1]));
        emit_arg(2, true, 1, src_mop(in.args[2]));
        emit_arg(3, true, 2, src_mop(in.args[3]));
    }

void AsmGen::gen_rt_f1i1(const Inst& in) {
        emit_arg(0, true, 0, src_mop(in.args[0]));
        emit_arg(1, false, 0, src_mop(in.args[1]));
    }

void AsmGen::gen_rt_i4opt5(const Inst& in) {
        emit_arg(0, false, 0, src_mop(in.args[0]));
        emit_arg(1, false, 1, src_mop(in.args[1]));
        emit_arg(2, false, 2, src_mop(in.args[2]));
        emit_arg(3, false, 3, src_mop(in.args[3]));
        if (in.args.size() > 4)
            emit_arg(4, false, 4, src_mop(in.args[4]));
    }

void AsmGen::gen_rt_reduce_f(const Inst& in) {
        emit_arg(0, false, 0, src_mop(in.args[0]));
        emit_arg(1, false, 1, src_mop(in.args[1]));
        emit_arg(2, true, 0, src_mop(in.args[2]));
        emit_arg(3, false, 2, src_mop(in.args[3]));
    }

void AsmGen::gen_rt_subprocess_run(const Inst& in) {
        emit_arg(0, false, 0, src_mop(in.args[0]));
        emit_arg(1, false, 1, src_mop(in.args[1]));
        emit_arg(2, false, 2, src_mop(in.args[2]));
        emit_arg(3, true, 0, src_mop(in.args[3]));
        emit_arg(4, false, 3, src_mop(in.args[4]));
        emit_arg(5, false, 4, src_mop(in.args[5]));
        emit_arg(6, false, 5, src_mop(in.args[6]));
    }

}  // namespace pyadamas
