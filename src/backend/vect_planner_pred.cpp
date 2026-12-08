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

namespace pyadamas {

// vect_planner_pred.cpp —— 不变量判定/分类/寄存器选择（0.807 从 vect_planner.cpp 拆出）

bool VectPlanner::Loop::inv_int_ok(VReg v) {
    TypePtr ty = gen_.ty_of(v);
    if (!ty || ty->kind != TyKind::Int) return false;
    const Inst* d = gen_.simd_def(v);
    if (!d) return false;
    if (d->op != IrOp::LoadSlot) return cross_block(v);
    if (cross_block(v)) return true;
    auto it = si.find(d->idx);
    return (it == si.end() || it->second.writers == 0) && gen_.simd_slot_unaddressed(d->idx);
}

std::function<bool(VReg)> VectPlanner::Loop::inv_int_pred() {
    return [this](VReg v) { return inv_int_ok(v); };
}

void VectPlanner::Loop::pshufd(int64_t imm, MReg r) const {
    MInstr ins; ins.op = MOp::kPshufd;
    ins.ops.push_back(AsmGen::op_imm(imm));
    ins.ops.push_back(AsmGen::op_reg(r));
    ins.ops.push_back(AsmGen::op_reg(r));
    gen_.emit_instr(std::move(ins));
}


    // ── 方法：表达式 DAG 分类（阶段 A4 第 2 步）──
VectPlanner::Loop::VK VectPlanner::Loop::classify(VReg v) {
    if (v == kNoReg) return VK::Fail;
    auto it = cls.find(v);
    if (it != cls.end()) return it->second.kind;
    if (!visiting.insert(v).second) return VK::Fail;  // 环 → 保守失败（防栈溢出）
    VClass c;
    const Inst* d = gen_.simd_def(v);
    if (!d) { cls[v] = c; return VK::Fail; }
    // 跨块值（LICM 外提的 Convert/Bin 等）按类型统一归不变量，不做逐 lane
    // 结构分类：外提值不在体块发射，若误判 VecF/VecI 则无临时寄存器分配
    // → 发射期查无寄存器（悬空 tail）。跨块值不依赖 j（循环携带值经槽
    // LoadSlot 进来，另路处理），按不变量广播是完备且保守的。
    if (gen_.simd_outside(v, cond_bi, body_bi, incr_bi)) {
        TypePtr ty = gen_.ty_of(v);
        if (ir_is_float(ty)) { c.kind = VK::InvF; inv_floats.push_back(v); }
        else if (ty && ty->kind == TyKind::Int) c.kind = VK::InvI;
        else if (ty && ty->kind == TyKind::List) c.kind = VK::InvPtr;
        else c.kind = VK::Fail;
        cls[v] = c;
        return c.kind;
    }
    switch (d->op) {
        case IrOp::ConstFloat:
            c.kind = VK::InvF;
            inv_floats.push_back(v);
            break;
        case IrOp::ConstInt:
            c.kind = VK::InvI;
            break;
        case IrOp::Mov:
            c.kind = classify(d->a);
            c.mov_src = d->a;
            break;
        case IrOp::LoadSlot: {
            if (slot_is_jalias(d->idx)) { c.kind = VK::J; break; }
            { bool is_acc = false;
              for (const Red& r : reds) if (d->idx == r.slot && v == r.acc) is_acc = true;
              if (is_acc) { c.kind = VK::Acc; break; } }
            if (slot_is_temp(d->idx)) {
                VReg sv = temp_store_val(d->idx);
                c.kind = classify(sv);
                c.mov_src = sv;
                break;
            }
            // 不变量槽：循环内无写、不取地址。
            if (si[d->idx].writers != 0 || !gen_.simd_slot_unaddressed(d->idx)) { c.kind = VK::Fail; break; }
            TypePtr ty = gen_.ty_of(v);
            if (ir_is_float(ty)) { c.kind = VK::InvF; inv_floats.push_back(v); }
            else if (ty && ty->kind == TyKind::Int) c.kind = VK::InvI;
            else if (ty && ty->kind == TyKind::List) c.kind = VK::InvPtr;  // 透明不变量基址
            else c.kind = VK::Fail;
            break;
        }
        case IrOp::LoadGlobal: {
            TypePtr ty = gen_.ty_of(v);
            if (ir_is_float(ty)) { c.kind = VK::InvF; inv_floats.push_back(v); }
            else if (ty && ty->kind == TyKind::Int) c.kind = VK::InvI;
            else if (ty && ty->kind == TyKind::List) c.kind = VK::InvPtr;  // 透明不变量基址
            else c.kind = VK::Fail;
            break;
        }
        case IrOp::Cmp: {
            // 整数等值比较（Eq/Ne）-> 0/1 的 VecI lane（与标量 setcc 一致）。
            // 有序比较在 SSE2 2-lane 下要合成 64 位有符号比较，成本高于收益 -> Fail。
            if (d->cop != CmpKind::Eq && d->cop != CmpKind::Ne) { c.kind = VK::Fail; break; }
            auto int_like = [](const TypePtr& t) {
                return t && (t->kind == TyKind::Int || t->kind == TyKind::Bool);
            };
            if (!int_like(gen_.ty_of(d->a)) || !int_like(gen_.ty_of(d->b))) { c.kind = VK::Fail; break; }
            VK ca = classify(d->a);
            VK cb = classify(d->b);
            if (!vect::int_operand_ok(ca) || !vect::int_operand_ok(cb)) { c.kind = VK::Fail; break; }
            if (ca == VK::InvI) inv_ints.push_back(d->a);
            if (cb == VK::InvI) inv_ints.push_back(d->b);
            c.kind = VK::VecI;
            has_cmp = true;
            break;
        }
        case IrOp::Bin: {
            // P5：// 与 % 的除数是编译期正的 2 的幂常量时，它们和 Add/Sub/
            // Mul 一样是**通用的**逐元素整数操作（标量那边早就降成一条
            // sarq / andq；LLVM InstCombine、GCC tree-vect 同口径）。判据
            // 只有「除数是不是 2 的幂常量」，没有任何形状/程序特判。
            // 除数 vreg 不参与分类（不用广播它的值），只取移位量。
            int dsh = -1;
            const bool intdiv2 =
                (d->bop == BinKind::FloorDiv || d->bop == BinKind::Mod) &&
                owner_.vect_div_pow2(d->b, &dsh);
            VK ka = classify(d->a);
            VK kb = intdiv2 ? VK::InvI : classify(d->b);
            bool fa = ir_is_float(gen_.ty_of(d->a)), fb = ir_is_float(gen_.ty_of(d->b));
            // 判据的唯一出处在 backend/vect_rules.h（具名、带注释、带编译期真值表）。
            // 归纳变量 J 算 VecI：发射期物化成 [j, j+1]，见 backend/vect_jvec.cpp。
            using vect::float_operand_ok;
            using vect::int_operand_ok;
            // bool 在机器上就是 i64 的 0/1：允许它参与整数 Add/Sub（count += cond 归约）。
            auto int_operand_ty = [](const TypePtr& t) {
                return t && (t->kind == TyKind::Int || t->kind == TyKind::Bool);
            };
            bool ia = int_operand_ty(gen_.ty_of(d->a));
            bool ib = int_operand_ty(gen_.ty_of(d->b));
            if (fa && fb && float_operand_ok(ka) && float_operand_ok(kb)) {
                switch (d->bop) {
                    case BinKind::Add: case BinKind::Sub:
                    case BinKind::Mul: case BinKind::Div:
                        c.kind = VK::VecF; break;
                    default: c.kind = VK::Fail;
                }
            } else if (ia && ib && int_operand_ok(ka) && int_operand_ok(kb) &&
                       (d->bop == BinKind::Add || d->bop == BinKind::Sub ||
                        d->bop == BinKind::Mul || intdiv2)) {
                // int 逐元素加/减：paddq/psubq 模 2^64 与标量 addq/subq 逐位一致。
                // int 乘：pmuludq 奇偶 lane 组合全 i64 重建（无需值域守卫，
                // 任意 i64 逐位等于 imulq 低 64 位，推导见发射处注释）。
                // int // 与 %（除数为 2 的幂常量）：移位合成 / 取低位，见
                // codegen_vect_intdiv.cpp（floor 的 packed 合成要 SEQ1）。
                // 其余 int 除/位运算 → 保守跳过。
                c.kind = VK::VecI;
                if (d->bop == BinKind::Mul) has_int_mul = true;
                if (ka == VK::J || kb == VK::J) has_j_operand = true;
                // 除数常量不进不变量广播：发射期只用编译期移位量。
                if (intdiv2 && d->bop == BinKind::FloorDiv && dsh > 0) has_intdiv = true;
                if (ka == VK::InvI) inv_ints.push_back(d->a);
                if (!intdiv2 && kb == VK::InvI) inv_ints.push_back(d->b);
            } else {
                c.kind = VK::Fail;
            }
            break;
        }
        case IrOp::IndexLoad: case IrOp::IndexLoadUnchecked: {
            // coef == 0 是**循环内不变的下标**元素装载（b[i*7+1] / b[3]）：
            // 每个 lane 读同一个元素 → 发射时一次装载 + 广播成 [v, v]
            // （见 vect_affine_load / vect_affine_guard 的 coef==0 分支）。
            int ek = list_elem_float(d->a);
            AffIdx af = owner_.vect_affine_index(d->b, jalias, inv_int_pred());
            if (ek < 0 || !af.ok || af.coef < 0 || af.coef > kAffMaxCoef ||
                af.off < 0 || af.off > kAffMaxOff) { c.kind = VK::Fail; break; }
            if (!ir_is_float(gen_.ty_of(v)) && ek == 0) { c.kind = VK::Fail; break; }
            c.kind = ek == 0 ? VK::VecF : VK::VecI;
            c.list = d->a; c.off = af.off; c.is_load = true;
            Access ac;
            ac.list = d->a; ac.off = af.off; ac.coef = af.coef; ac.inv = af.inv;
            ac.write = false; ac.pos = static_cast<int>(d - BI.data());
            acc_at[static_cast<size_t>(ac.pos)] = static_cast<int>(accesses.size());
            accesses.push_back(ac);
            break;
        }
        case IrOp::Convert: {
            // 只支持 plain i64 → float（标量发 cvtsi2sdq）。定宽/unsigned
            // 源走不同标量路径（norm/u64 绕道），float→int 需截断+溢出语义
            // → 一律保守跳过。
            TypePtr from = gen_.ty_of(d->a), to = d->ty;
            if (!to || to->kind != TyKind::Float || !from || from->kind != TyKind::Int) {
                c.kind = VK::Fail; break;
            }
            // 输入是 j / j+常量：先按仿射下标解析（避免 classify 把下标
            // 常量误收进不变量广播），发射期构造 [j+off, j+off+1] 向量。
            // 只有 off 能编进 leaq 的 disp32 才走这条快速路径（vect_jvec2 直接
            // 发 leaq off(j) / off+1(j)）；更大的常量交给下面的通用 VecI 折算
            // （不变量广播 + paddq + cvtdq2pd），否则会生成超范围位移、汇编失败。
            int64_t io = index_off(d->a);
            if (io >= 0 && io <= kAffMaxOff) {
                c.kind = VK::VecF; c.j_src = true; c.off = io;
                has_convert = true; break;
            }
            VK ka = classify(d->a);
            if (ka == VK::J) {
                c.kind = VK::VecF; c.j_src = true; c.off = 0;
                has_convert = true;
            } else if (ka == VK::VecI || ka == VK::InvI) {
                c.kind = VK::VecF;                    // 向量/不变量 i64 折算
                has_convert = true;
            } else {
                c.kind = VK::Fail;
            }
            break;
        }
        case IrOp::CallRt: {
            // 只支持 math.sqrt(x)（1 参 float→float）：标量侧是 sqrtsd 内联
            // fast path（x<0 抛 ValueError）；向量侧发 2-lane sqrtsd + 负数/NaN
            // 守卫跳标量尾，异常语义与时机不变。其余运行时调用可能碰容器/GC
            // → 一律拒绝。
            if (static_cast<RtFn>(d->imm) != RtFn::MathSqrt || d->args.size() != 1 ||
                !ir_is_float(d->ty)) {
                c.kind = VK::Fail; break;
            }
            VK ka = classify(d->args[0]);
            if (ka != VK::VecF && ka != VK::InvF) { c.kind = VK::Fail; break; }
            c.kind = VK::VecF;
            has_sqrt = true;
            break;
        }
        default:
            c.kind = VK::Fail;
    }
    cls[v] = c;
    return c.kind;
}

MReg VectPlanner::Loop::xmm_of(VReg v) const {
    VReg r = resolve_src(v);
    auto it = cls.find(r);
    if (it == cls.end()) return kMRegNone;
    if (it->second.kind == VK::InvF || it->second.kind == VK::InvI) {
        auto ir = inv_reg.find(r);
        return ir == inv_reg.end() ? kMRegNone : ir->second;
    }
    if (it->second.kind == VK::J) return JVEC;      // 归纳变量物化值
    auto tr = tmp_reg.find(r);
    return tr == tmp_reg.end() ? kMRegNone : tr->second;
}

}  // namespace pyadamas
