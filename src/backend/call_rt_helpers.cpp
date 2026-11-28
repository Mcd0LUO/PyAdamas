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
