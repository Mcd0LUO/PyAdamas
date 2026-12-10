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

// R15：`str == 编译期字面量` 的长度/立即数字节特化（默认开；=0 回退到既有的
// 「双 len 检查 + 双 data 装载」快路径）。字面量那侧的长度与 UTF-8 字节在编译
// 期已知，长度检查和逐字节比较都能直接吃立即数，省掉常量侧的两条 len 检查、
// 一次 data 指针装载与常量寄存器的搬运；非等值形态照旧落回 pa_str_eq。
bool cmp_strconst_on() {
    static const bool on = [] {
        const char* v = std::getenv("PYADAMAS_CMP_STRCONST");
        return !(v != nullptr && v[0] == '0' && v[1] == '\0');
    }();
    return on;
}

}  // namespace

// R15：str(int) 的个位数内联快路径（默认开；=0 逐字节回退到 pa_str_from_i64
// 调用）。0 <= v < 10 时结果就是 pa_char_tab['0'+v]（运行时 pa_str_from_i64 的
// 个位数分支返回同一个驻留对象：零分配、永生、rc_inc/dec 空操作），所以内联
// 只省掉调用与参数搬运，语义逐位不变。负数和 >=10 一律落回运行时。
// 同一个开关也门控「整数 Bin 结果直接喂 str(int)」的 %rax 融合（fuse.cpp），
// 关掉时产物逐字节回到基线。
bool AsmGen::str_int_inline_on() {
    static const bool on = [] {
        const char* v = std::getenv("PYADAMAS_STR_INT_INLINE");
        return !(v != nullptr && v[0] == '0' && v[1] == '\0');
    }();
    return on;
}

// R15：识别「比较一侧是编译期 str 字面量（<=8 字节）」的形态。成功时返回
// 字面量，*xv 是另一侧 vreg，*cv 是字面量侧 vreg；否则 nullptr。
// 只认 str：bytes 字面量没有 char_tab 驻留、静态字节布局与 str 不同，先不混。
// 语义依据：UTF-8 编码是单射，字节串相等 ⟺ 字符串相等；+8 是字节长度 len。
const IRStringLit* AsmGen::cmp_strconst_operand(const Inst& in, VReg* xv,
                                                VReg* cv) const {
    if (!cmp_strconst_on()) return nullptr;
    auto cstr_of = [&](VReg v) -> int32_t {
        return static_cast<size_t>(v) < vreg_const_str_.size()
                   ? vreg_const_str_[static_cast<size_t>(v)]
                   : -1;
    };
    const int32_t cib = cstr_of(in.b);
    const int32_t cia = cstr_of(in.a);
    const int32_t ci = cib >= 0 ? cib : cia;
    if (ci < 0 || !m_ || ci >= static_cast<int32_t>(m_->strings.size())) return nullptr;
    const IRStringLit* lit = &m_->strings[static_cast<size_t>(ci)];
    if (lit->is_bytes || lit->text.size() > 8) return nullptr;
    if (cib >= 0) {
        *xv = in.a;
        *cv = in.b;
    } else {
        *xv = in.b;
        *cv = in.a;
    }
    return lit;
}

// R15：`if 字符串 ==/!= 编译期字面量` 的 Cmp+Branch 融合（can_fuse_branch 放行后
// 由 gen_cmp_branch 调进来）。与非分支版同一套判据：长度立即数 + 逐字节立即数，
// 首个不等字节直接跳目标块；长度不符走 pa_str_eq 慢路。不做 layout_next 省跳：
// 快速路与慢路各有多个到达点，省不掉。
void AsmGen::gen_cmp_strconst_branch(const Inst& in, const Inst& br) {
    VReg x = kNoReg;
    VReg c = kNoReg;
    const IRStringLit* lit = cmp_strconst_operand(in, &x, &c);
    const MReg da = mreg_from_name(arg_reg_i(0));
    const bool eq = in.cop == CmpKind::Eq;
    const int tgt_t = br.target;
    const int tgt_f = br.target2;
    if (!lit) {
        // 判据与 can_fuse_branch 同源，正常不会到这里。兜底走完整 pa_str_eq，
        // 绝不能用指针比较（内容相等而对象不同会静默错值）。
        emit2(MOp::kMovq, src_mop(in.a), da);
        emit2(MOp::kMovq, src_mop(in.b), arg_reg_i(1));
        spill_fp_slots();
        line("call pa_str_eq");
        reload_fp_slots();
        line("testq %rax, %rax");
        emit_jmp(eq ? MOp::kJne : MOp::kJe, block_label(tgt_t));
        emit_jmp(MOp::kJmp, block_label(tgt_f));
        return;
    }
    const std::string slow = fresh_label("scbslow");
    const size_t n = lit->text.size();
    // R27：x 已经在寄存器里（典型：str 下标取值留在 %rax）时直接拿它当
    // 长度/data 的基址，省掉「搬进 %rdi」那条；慢路再按原约定搬回 da。
    const MOperand& xm = src_mop(x);
    MReg xb = da;
    if (xm.kind == MOperandKind::Reg && xm.reg != kMRegNone) xb = xm.reg;
    else emit2(MOp::kMovq, xm, da);
    emit_imm(MOp::kCmpq, static_cast<int64_t>(n), op_mem(xb, 8));
    emit_jmp(MOp::kJne, slow);
    if (n > 0) {
        emit2(MOp::kMovq, op_mem(xb, 24), kR10);
        // 首个不等字节直接去「不等于」的目标块。
        const std::string& ne_tgt = block_label(eq ? tgt_f : tgt_t);
        for (size_t k = 0; k < n; ++k) {
            unsigned b = static_cast<unsigned char>(lit->text[k]);
            line("cmpb $" + std::to_string(b) + ", " + std::to_string(k) + "(%r10)");
            emit_jmp(MOp::kJne, ne_tgt);
        }
    }
    // 全部字节相等（或 n==0）：去「等于」的目标块。
    emit_jmp(MOp::kJmp, block_label(eq ? tgt_t : tgt_f));
    label(slow);
    // 慢路：x 必须在 da(=%rdi)，补常量侧后调用（pa_str_eq 对称）。非零 = 相等。
    if (xb != da) emit2(MOp::kMovq, mreg_operand(xb), da);
    emit2(MOp::kMovq, src_mop(c), arg_reg_i(1));
    spill_fp_slots();
    line("call pa_str_eq");
    reload_fp_slots();
    line("testq %rax, %rax");
    if (opt_ >= 2 && layout_next_is(tgt_t)) {
        emit_jmp(eq ? MOp::kJe : MOp::kJne, block_label(tgt_f));
    } else if (opt_ >= 2 && layout_next_is(tgt_f)) {
        emit_jmp(eq ? MOp::kJne : MOp::kJe, block_label(tgt_t));
    } else {
        emit_jmp(eq ? MOp::kJne : MOp::kJe, block_label(tgt_t));
        emit_jmp(MOp::kJmp, block_label(tgt_f));
    }
}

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
                // R15（PYADAMAS_CMP_STRCONST，默认开）：一侧是编译期 str 字面量
                // 时，常量侧长度/字节已知 —— 直接和立即数比（长度 + 逐字节立即数
                // + setcc 直接出 0/1）。不被字面量特化时退回下面的通用快路径。
                VReg sc_x = kNoReg;
                VReg sc_c = kNoReg;
                if (const IRStringLit* lit = cmp_strconst_operand(in, &sc_x, &sc_c)) {
                    const std::string sc_done = fresh_label("scdone");
                    const std::string sc_slow = fresh_label("scslow");
                    const std::string sc_ne = fresh_label("scne");
                    const size_t n = lit->text.size();
                    emit2(MOp::kMovq, src_mop(sc_x), da);
                    emit_imm(MOp::kCmpq, static_cast<int64_t>(n), op_mem(da, 8));
                    emit_jmp(MOp::kJne, sc_slow);
                    if (n > 0) {
                        emit2(MOp::kMovq, op_mem(da, 24), kR10);
                        for (size_t k = 0; k + 1 < n; ++k) {
                            unsigned b = static_cast<unsigned char>(lit->text[k]);
                            line("cmpb $" + std::to_string(b) + ", " +
                                 std::to_string(k) + "(%r10)");
                            emit_jmp(MOp::kJne, sc_ne);
                        }
                        unsigned bl = static_cast<unsigned char>(lit->text[n - 1]);
                        line("cmpb $" + std::to_string(bl) + ", " +
                             std::to_string(n - 1) + "(%r10)");
                        line(in.cop == CmpKind::Eq ? "sete %al" : "setne %al");
                        emit2(MOp::kMovzbq, kAl, kRax);
                        emit_jmp(MOp::kJmp, sc_done);
                        label(sc_ne);
                        line(in.cop == CmpKind::Eq ? "movq $0, %rax" : "movq $1, %rax");
                        emit_jmp(MOp::kJmp, sc_done);
                    } else {
                        line(in.cop == CmpKind::Eq ? "movq $1, %rax" : "movq $0, %rax");
                        emit_jmp(MOp::kJmp, sc_done);
                    }
                    label(sc_slow);
                    // 慢路：x 已在 da(=%rdi)，只需补常量侧；pa_str_eq 对称。
                    emit2(MOp::kMovq, src_mop(sc_c), arg_reg_i(1));
                    spill_fp_slots();
                    line("call pa_str_eq");
                    reload_fp_slots();
                    if (in.cop == CmpKind::Ne) emit_imm(MOp::kXorq, 1, kRax);
                    label(sc_done);
                    emit2(MOp::kMovq, kRax, dst_mop(in.dst));
                    return;
                }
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
                // R27 PYADAMAS_I2S_RANGE：源 vreg 是 x % C（C 为 1..10 的
                // 编译期正常量）时，Python 的 % 结果恒在 [0, C) ⊂ [0, 10)，
                // str(int) 内联的「0..9 范围检查 + 慢路径」永远走不到 ——
                // 直接查驻留表，省掉 cmp/jae/mov/jmp（还有一次实参寄存器搬运）。
                const bool small_mod = str_int_inline_on() && i2s_range_on() &&
                                       mod_result_lt10(in.a);
                if (small_mod) {
                    move_to(mreg_operand(kRax), src_mop(in.a));
                    line("leaq pa_char_tab+384(%rip), %r10");
                    line("movq (%r10,%rax,8), %rax");
                } else {
                emit2(MOp::kMovq, src_mop(in.a), arg_reg_i(0));
                if (str_int_inline_on()) {
                    // 快路径（无调用，故不落浮点槽）：无符号比较同时挡负数和
                    // >=10；命中直接取驻留单字节串。
                    std::string slow = fresh_label("i2sslow");
                    std::string done = fresh_label("i2sdone");
                    emit_imm(MOp::kCmpq, 10, arg_reg_i(0));
                    emit_jmp(MOp::kJae, slow);
                    line("leaq pa_char_tab+384(%rip), %r10");
                    line(std::string("movq (%r10,") + arg_reg_i(0) + ",8), %rax");
                    emit_jmp(MOp::kJmp, done);
                    label(slow);
                    spill_fp_slots();
                    // u64 的十进制要按无符号打印（≥ 2^63 的值用有符号版本会带负号）。
                    line(is_unsigned_int(from) && int_info_of(from)->width == 64
                             ? "call pa_str_from_u64"
                             : "call pa_str_from_i64");
                    reload_fp_slots();
                    label(done);
                } else {
                    spill_fp_slots();
                    // u64 的十进制要按无符号打印（≥ 2^63 的值用有符号版本会带负号）。
                    line(is_unsigned_int(from) && int_info_of(from)->width == 64
                             ? "call pa_str_from_u64"
                             : "call pa_str_from_i64");
                    reload_fp_slots();
                }
                }
            }
            // dst 已经别名为 %rax（R15 的 str(int) 结果直供调用实参融合）时
            // 这条搬运是自赋值，跳过。
            if (dst_mop(in.dst).text != "%rax")
                emit2(MOp::kMovq, kRax, dst_mop(in.dst));
            return;
        }
    }


// ── 零开销异常（Z2-b2）：保护区 / landing pad 标记的发射 ─────────────

}  // namespace pyadamas
