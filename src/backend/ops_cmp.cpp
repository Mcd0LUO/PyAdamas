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

bool AsmGen::fp_temp_op_ok(const Inst& in) const {
        switch (in.op) {
            case IrOp::Bin: {
                TypePtr t = in.ty;
                if (t && t->kind == TyKind::Str) return false;
                bool fp = t && ir_is_float(t);
                switch (in.bop) {
                    case BinKind::Add:
                    case BinKind::Sub:
                    case BinKind::Mul:
                    case BinKind::BitAnd:
                    case BinKind::BitOr:
                    case BinKind::BitXor:
                    case BinKind::Shl:
                    case BinKind::Shr:
                        return true;
                    case BinKind::Div:
                        return true;   // 浮点只用 xmm0；整数 GPR + 不返回的 panic
                    case BinKind::Mod:
                    case BinKind::FloorDiv:
                        return !fp;    // 浮点调 fmod/floor（会返回）
                    default:
                        return false;  // Pow 调 pow/pa_pow_i64
                }
            }
            case IrOp::IndexLoad: {
                TypePtr bt = ty_of(in.a);
                return !(bt && bt->kind == TyKind::Str);
            }
            case IrOp::Un:
            case IrOp::Cmp:
            case IrOp::Convert:
                return true;   // 只用 xmm0/xmm1 或 GPR
            default:
                return temp_reg_op_ok(in);
        }
    }

void AsmGen::gen_un(const Inst& in) {
        TypePtr ty = ty_of(in.a);
        if (in.uop == UnKind::Not) {
            emit_truth(in.a, "%al");
            emit_imm(MOp::kXorb, 1, kAl);
            emit2(MOp::kMovzbq, kAl, kRax);
            emit2(MOp::kMovq, kRax, dst_mop(in.dst));
            return;
        }
        if (ir_is_float(ty)) {
            if (in.uop == UnKind::Neg) {
                move_fp(mreg_operand(kXmm0), src_mop(in.a));
                line("movabsq $0x8000000000000000, %rax");
                line("movq %rax, %xmm1");
                line("xorpd %xmm1, %xmm0");
                move_fp(dst_mop(in.dst), mreg_operand(kXmm0));
            }
            return;
        }
        emit2(MOp::kMovq, src_mop(in.a), kRax);
        switch (in.uop) {
            case UnKind::Neg: emit1(MOp::kNegq, kRax); break;
            case UnKind::BitNot: emit1(MOp::kNotq, kRax); break;
            default: break;
        }
        // 定宽：取负/取反后按宽度回绕（-(-128) → -128，~u8 200 → 55）。
        if (in.ty && is_fixed_int(in.ty) &&
            (in.uop == UnKind::Neg || in.uop == UnKind::BitNot))
            norm_int_rax(in.ty);
        emit2(MOp::kMovq, kRax, dst_mop(in.dst));
    }

// 把一个值算成 0/1 放进 %al。浮点的 NaN 视为真（Python 语义），
    // 所以用 setne + setp 的组合。
void AsmGen::emit_truth(VReg r, const char* byte_reg) {
        (void)byte_reg;
        TypePtr ty = ty_of(r);
        if (ir_is_float(ty)) {
            move_fp(mreg_operand(kXmm0), src_mop(r));
            line("xorpd %xmm1, %xmm1");
            line("ucomisd %xmm1, %xmm0");
            line("setne %al");
            line("setp %cl");
            line("orb %cl, %al");
            return;
        }
        if (ty && (ty->kind == TyKind::Str || ty->kind == TyKind::List ||
                   ty->kind == TyKind::Tuple || ty->kind == TyKind::Dict ||
                   ty->kind == TyKind::Set)) {
            emit2(MOp::kMovq, src_mop(r), kRax);
            emit_imm(MOp::kCmpq, 0, op_mem(kRax));
            emit1(MOp::kSetne, kAl);
            return;
        }
        if (ty && ty->kind == TyKind::Complex) {
            emit2(MOp::kMovq, src_mop(r), kRax);
            emit2(MOp::kXorpd, kXmm1, kXmm1);
            emit2(MOp::kUcomisd, op_mem(kRax, 8), kXmm1);
            emit1(MOp::kSetne, kAl);
            emit2(MOp::kUcomisd, op_mem(kRax, 16), kXmm1);
            line("setne %cl");
            line("orb %cl, %al");
            return;
        }
        if (ty && ty->kind == TyKind::Complex) {
            emit2(MOp::kMovq, src_mop(r), kRax);
            emit2(MOp::kXorpd, kXmm1, kXmm1);
            emit2(MOp::kUcomisd, op_mem(kRax, 8), kXmm1);
            emit1(MOp::kSetne, kAl);
            emit2(MOp::kUcomisd, op_mem(kRax, 16), kXmm1);
            line("setne %cl");
            line("orb %cl, %al");
            return;
        }
        // 静态类型 unknown：可能是整数、空串、空容器、None —— 必须按
        // Python 真值判断（0/0.0/空串/空容器为假）。按整数比较会把
        // 空串（非空指针）当成真，filter(None, 异构列表) 因此保留空串。
        if (!ty || ty->kind == TyKind::Unknown) {
            emit2(MOp::kMovq, src_mop(r), arg_reg_i(0));
            spill_fp_slots();
            line("call pa_truth_unknown");
            reload_fp_slots();
            line("testq %rax, %rax");
            line("setne %al");
            return;
        }
        const MOperand* s = &src_mop(r);
        // 立即数不能直接进 cmpq 的源位置：先落 %rax。常量条件一般会被
        // 分支折叠吃掉，这里只兜底（如 bool(x) 的 x 是常量）。
        if (s->kind == MOperandKind::Imm) {
            emit2(MOp::kMovq, *s, kRax);
            s = &mreg_operand(kRax);
        }
        emit_imm(MOp::kCmpq, 0, *s);
        emit1(MOp::kSetne, kAl);
    }

void AsmGen::gen_cmp(const Inst& in) {
        TypePtr ty = ty_of(in.a);
        if (ty && (ty->kind == TyKind::Str || ty->kind == TyKind::Bytes)) {
            if (in.cop == CmpKind::Eq || in.cop == CmpKind::Ne) {
                // 同一对象的快路径：字符串不可变，指针相等必然内容相等。
                // 单字节字面量已经被接到运行时的驻留表上，所以
                // `s[i] == "0"` 这类逐字符比较直接命中这里，完全不必进
                // pa_str_eq（那种比较在 str_build 里每轮内层循环 60 次）。
                const MReg da = mreg_from_name(arg_reg_i(0));
                const MReg db = mreg_from_name(arg_reg_i(1));
                const std::string same = fresh_label("streq");
                const std::string done = fresh_label("streqd");
                emit2(MOp::kMovq, src_mop(in.a), da);
                emit2(MOp::kMovq, src_mop(in.b), db);
                emit2(MOp::kCmpq, db, da);
                emit_jmp(MOp::kJe, same);
                // 0.288：单字节内容快路径。指针不等之后，双方 len==1 就
                // 直接比 data[0]。str_build 的 c=="0" 有 9/10 是不等的
                // 数字字符，原来每次都要为一个字节比较走完整 pa_str_eq
                // 调用（占该用例 8.4%）。len 在 +8、data 在 +24，str/bytes
                // 同布局；scratch 用 r10/r11 避开 Win64 实参寄存器。
                const std::string slow = fresh_label("strslow");
                emit_imm(MOp::kCmpq, 1, op_mem(da, 8));
                emit_jmp(MOp::kJne, slow);
                emit_imm(MOp::kCmpq, 1, op_mem(db, 8));
                emit_jmp(MOp::kJne, slow);
                emit2(MOp::kMovq, op_mem(da, 24), kR10);
                emit2(MOp::kMovq, op_mem(db, 24), kR11);
                line("movzbq (%r10), %rax");
                line("cmpb (%r11), %al");
                emit_jmp(MOp::kJe, same);
                line(in.cop == CmpKind::Eq ? "movq $0, %rax" : "movq $1, %rax");
                emit_jmp(MOp::kJmp, done);
                label(slow);
                spill_fp_slots();
                line("call pa_str_eq");
                reload_fp_slots();
                // != 是 == 的取反。**慢路径也要取反** —— 曾经只改了「指针
                // 相等」那条快路径，非等指针的 != 直接返回了 == 的结果。
                if (in.cop == CmpKind::Ne) emit_imm(MOp::kXorq, 1, kRax);
                emit_jmp(MOp::kJmp, done);
                label(same);
                line(in.cop == CmpKind::Eq ? "movq $1, %rax" : "movq $0, %rax");
                label(done);
                emit2(MOp::kMovq, kRax, dst_mop(in.dst));
                return;
            }
            // 大小比较走三路比较。早先这里只留了一句注释、什么都不生成，
            // 于是 a < b 静默拿到槽里的残留值——恒为 False。
            emit2(MOp::kMovq, src_mop(in.a), arg_reg_i(0));
            emit2(MOp::kMovq, src_mop(in.b), arg_reg_i(1));
            spill_fp_slots();
            line("call pa_str_cmp");
            reload_fp_slots();
            line("cmpq $0, %rax");
            switch (in.cop) {
                case CmpKind::Lt: line("setl %al"); break;
                case CmpKind::Le: line("setle %al"); break;
                case CmpKind::Gt: line("setg %al"); break;
                case CmpKind::Ge: line("setge %al"); break;
                default: break;
            }
            emit2(MOp::kMovzbq, kAl, kRax);
            emit2(MOp::kMovq, kRax, dst_mop(in.dst));
            return;
        }
        if (ir_is_float(ty)) {
            gen_cmp_fp(in);
            return;
        }
        // cmp 不写坏操作数，所以左操作数已经在寄存器/栈上时不必先搬进
        // rax。但有两个限制：cmp 不能两个操作数都在内存；立即数只能
        // 放在第一操作数，直接写会把减法方向搞反。
        const MOperand& sa = src_mop(in.a);
        const MOperand& sb = src_mop(in.b);
        bool sa_mem = is_mem_mop(sa);
        bool sb_mem = is_mem_mop(sb);
        if (sa_mem && sb_mem) {
            emit2(MOp::kMovq, sa, kRax);
            emit2(MOp::kCmpq, sb, kRax);
        } else if (sa_mem || sa.kind == MOperandKind::Reg) {
            emit2(MOp::kCmpq, sb, sa);
        } else {
            emit2(MOp::kMovq, sa, kRax);
            emit2(MOp::kCmpq, sb, kRax);
        }
        // 有符号 vs 无符号比较：只有 u64 需要换指令。宽度 < 64 的无符号值
        // 在槽里零扩展、恒非负，jl/jg 与 jb/ja 结果逐例相同（不变量见
        // docs/numeric-types-landing.md §3）。混宽/混符号的运算两侧在降级期
        // 已按 §1.2 提升到同一类型，这里只看提升后的类型。
        const bool uns = ty && ty->kind == TyKind::U64;
        switch (in.cop) {
            case CmpKind::Lt: line(uns ? "setb %al" : "setl %al"); break;
            case CmpKind::Le: line(uns ? "setbe %al" : "setle %al"); break;
            case CmpKind::Gt: line(uns ? "seta %al" : "setg %al"); break;
            case CmpKind::Ge: line(uns ? "setae %al" : "setge %al"); break;
            case CmpKind::Eq: line("sete %al"); break;
            case CmpKind::Ne: line("setne %al"); break;
        }
        emit2(MOp::kMovzbq, kAl, kRax);
        move_to(dst_mop(in.dst), mreg_operand(kRax));
    }

void AsmGen::gen_cmp_fp(const Inst& in) {
        move_fp(mreg_operand(kXmm0), src_mop(in.a));
        emit2(MOp::kUcomisd, src_mop(in.b), kXmm0);
        switch (in.cop) {
            case CmpKind::Lt:
                line("setb %al");
                line("setnp %cl");
                line("andb %cl, %al");
                break;
            case CmpKind::Le:
                line("setbe %al");
                line("setnp %cl");
                line("andb %cl, %al");
                break;
            case CmpKind::Gt:
                line("seta %al");
                break;
            case CmpKind::Ge:
                line("setae %al");
                break;
            case CmpKind::Eq:
                line("sete %al");
                line("setnp %cl");
                line("andb %cl, %al");
                break;
            case CmpKind::Ne:
                line("setne %al");
                line("setp %cl");
                line("orb %cl, %al");
                break;
        }
        emit2(MOp::kMovzbq, kAl, kRax);
        emit2(MOp::kMovq, kRax, dst_mop(in.dst));
    }

void AsmGen::gen_convert(const Inst& in) {
        TypePtr from = ty_of(in.a);
        TypePtr to = in.ty;
        if (!to) return;
        if (to->kind == TyKind::Bool) {
            emit_truth(in.a, "%al");
            emit2(MOp::kMovzbq, kAl, kRax);
            emit2(MOp::kMovq, kRax, dst_mop(in.dst));
            return;
        }
        if (to->kind == TyKind::Float) {
            if (ir_is_float(from)) {
                // 已经是 double，只搬一次
                move_fp(dst_mop(in.dst), src_mop(in.a));
                return;
            }
            // cvtsi2sd 的源必须是寄存器或内存，立即数不能直接转
            const MOperand* sa = &src_mop(in.a);
            if (sa->kind == MOperandKind::Imm) {
                emit2(MOp::kMovq, *sa, kRax);
                sa = &mreg_operand(kRax);
            }
            // u64 → f64：cvtsi2sdq 按**有符号**解释源，≥ 2^63 的 u64 会被
            // 转成负数。按 gcc 的经典做法绕开：x >= 2^63 时先
            // (x>>1)|(x&1) 再转换、最后乘 2，结果仍是正确舍入的双精度。
            if (is_unsigned_int(from) && int_info_of(from)->width == 64) {
                emit2(MOp::kMovq, *sa, kRax);
                std::string small = fresh_label("u2dsm");
                std::string done = fresh_label("u2dend");
                emit2(MOp::kTestq, kRax, kRax);
                emit_jmp(MOp::kJs, small);
                emit2(MOp::kCvtsi2sdq, mreg_operand(kRax), kXmm0);
                emit_jmp(MOp::kJmp, done);
                label(small);
                emit2(MOp::kMovq, kRax, kRcx);
                emit_imm(MOp::kShrq, 1, kRax);
                emit_imm(MOp::kAndq, 1, kRcx);
                emit2(MOp::kOrq, kRcx, kRax);
                emit2(MOp::kCvtsi2sdq, mreg_operand(kRax), kXmm0);
                emit2(MOp::kAddsd, mreg_operand(kXmm0), kXmm0);
                label(done);
                move_fp(dst_mop(in.dst), mreg_operand(kXmm0));
                return;
            }
            emit2(MOp::kCvtsi2sdq, *sa, kXmm0);
            move_fp(dst_mop(in.dst), mreg_operand(kXmm0));
            return;
        }
        // 定宽整数目标的转换（P1）：截断到宽度 + 按符号/零扩展。
        // 这条路径是「宽→窄」的唯一落地点：字面量已在类型检查期验值域，
        // cast_* 显式转换则按 C 语义回绕（结果确定，不是 UB）。
        if (is_fixed_int(to)) {
            if (ir_is_float(from)) {
                emit2(MOp::kCvttsd2siq, src_mop(in.a), kRax);
            } else {
                emit2(MOp::kMovq, src_mop(in.a), kRax);
            }
            norm_int_rax(to);
            emit2(MOp::kMovq, kRax, dst_mop(in.dst));
            return;
        }
        if (to->kind == TyKind::Int) {
            if (ir_is_float(from)) {
                emit2(MOp::kCvttsd2siq, src_mop(in.a), kRax);
                // cvttsd2siq 对 NaN / 超出 int64 的值返回哨兵 INT64_MIN；但 -2^63
                // 本身是合法结果（int(-9223372036854775808.0) == MIN），所以：
                //   快路径 3 条：比哨兵，不等于就走；
                //   慢路径（撞哨兵才走）：确认输入是否真的等于 -2^63，不是则抛
                //   ValueError（NaN）/ OverflowError（±inf / 有限越界）。
                std::string ok = fresh_label("f2iok");
                line("movabsq $0x8000000000000000, %rcx");
                line("cmpq %rcx, %rax");
                emit_jmp("jne", ok);
                move_fp(mreg_operand(kXmm0), src_mop(in.a));
                line("cvtsi2sdq %rcx, %xmm1");
                emit2(MOp::kUcomisd, kXmm1, kXmm0);
                std::string nanp = fresh_label("f2inan");
                emit_jmp("jp", nanp);            // 无序 = NaN（jp 必须先于 je：
                emit_jmp("je", ok);              // 无序时 ZF=1，je 会误判成相等）
                label(nanp);
                spill_fp_slots();
                line("call pa_int_from_f64_check");
                reload_fp_slots();               // 不会返回（raise 走 longjmp），配对而已
                label(ok);
                emit2(MOp::kMovq, kRax, dst_mop(in.dst));
            } else {
                emit2(MOp::kMovq, src_mop(in.a), kRax);
                emit2(MOp::kMovq, kRax, dst_mop(in.dst));
            }
            return;
        }
        if (to->kind == TyKind::Str) {
            // 源类型已经是 str：什么都不用做，只补一条搬运
            if (from && from->kind == TyKind::Str) {
                emit2(MOp::kMovq, src_mop(in.a), kRax);
                emit2(MOp::kMovq, kRax, dst_mop(in.dst));
                return;
            }
            if (ir_is_float(from)) {
                move_fp(mreg_operand(kXmm0), src_mop(in.a));
                spill_fp_slots();
                line("call pa_str_from_f64");
                reload_fp_slots();
            } else if (from && from->kind == TyKind::Bool) {
                emit2(MOp::kMovq, src_mop(in.a), arg_reg_i(0));
                spill_fp_slots();
                line("call pa_str_from_bool");
                reload_fp_slots();
            } else if (from && from->kind == TyKind::None) {
                spill_fp_slots();
                line("call pa_str_from_none");
                reload_fp_slots();
            } else {
                emit2(MOp::kMovq, src_mop(in.a), arg_reg_i(0));
                spill_fp_slots();
                // u64 的十进制要按无符号打印（≥ 2^63 的值用有符号版本会带负号）。
                line(is_unsigned_int(from) && int_info_of(from)->width == 64
                         ? "call pa_str_from_u64"
                         : "call pa_str_from_i64");
                reload_fp_slots();
            }
            emit2(MOp::kMovq, kRax, dst_mop(in.dst));
            return;
        }
    }


// ── 零开销异常（Z2-b2）：保护区 / landing pad 标记的发射 ─────────────

}  // namespace pyadamas
