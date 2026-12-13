// backend/guard_fuse.cpp —— 守卫链融合发射（PYADAMAS_GUARD_CHAIN，opt-in 默认关）
//
// 动机：ILV 版本化守卫在 IR 里是「一个纯计算前导块 + N 个 [Cmp,Branch] 检查块」
// 的直线链。跨块值只能走栈槽：前导块的 10 个值各 1 条 store，检查块再 1 条 load，
// nqueens 的入口守卫因此 51 条/次调用（R15 §3 实测）。
//
// 本 pass 不改 IR/CFG，只在发射期把「前导块 + 检查链」当成一个虚拟块重新调度：
//   * 单次使用的值就地算进 %rax，紧邻 Cmp 消费，免掉 store+load；
//   * 多次使用的值按检查序做 2 寄存器（%r8/%r9）线性扫描，只留寄存器；
//   * LoadSlot 直接别名到变量位置（守卫区无写，等价）；
//   * 检查仍是原来的 CmpKind/操作数、失败跳到同一个 fail 块，语义逐条等价。
//
// 触发判据是纯结构（块名 ilv.guard/ilv.chk 由自带优化遍产生 + 形状校验），
// 不含任何程序/名字/常量特判。校验不过、或有任一前提不成立时返回 false，
// 整条链走原发射路径（asm 与基线逐字节相同）。
//
// 默认关（opt-in）：nqueens Ir −8.74% 但墙钟 +14%（代码地址/DSB 布局效应，
// 同 R14/R16/R17 记录），见 docs/arch/56-r18-guard-chain.md。
#include <algorithm>
#include <charconv>
#include <climits>
#include <cstdint>
#include <cstdlib>
#include <functional>
#include <unordered_map>
#include <vector>
#include "backend/impl.h"

namespace pyadamas {

namespace {
bool guard_chain_on() {
    // **R19 起默认开**：R18 时因代码地址/DSB 布局效应墙钟 +14% 而保持 opt-in；
    // R19 的 ALIGN_HOTLOOP（融合函数内热循环 64B 对齐 + 跳板）把地址效应消掉后
    // nqueens 79.6→77.5ms（−2.6%），Ir 同时 −8.7%。其余 11 个 12 基准不命中
    // guard chain（产物逐字节不变）。=0 逐字节回退到 R18 行为。
    static const bool on = [] {
        const char* e = std::getenv("PYADAMAS_GUARD_CHAIN");
        return !(e != nullptr && e[0] == '0' && e[1] == '\0');
    }();
    return on;
}

bool is_guard_int_type(TyKind k) { return k == TyKind::Int || k == TyKind::Bool; }
}  // namespace

bool AsmGen::plan_guard_chain(const IRFunction& f, const std::vector<int>& emit_order,
                              GuardChainPlan* out) {
    if (!guard_chain_on()) return false;
    if (opt_ < 2 || gen_ || tag_.tags_enabled || ra_.mir_plan) return false;
    if (f.has_handlers || f.alt_entry_block != 0) return false;
    const int nb = static_cast<int>(f.blocks.size());
    if (nb <= 1) return false;

    // ── 1. 定位「纯计算前导块 + 连续检查块链」 ─────────────────────────
    int g = -1;
    for (int bi = 0; bi < nb && g < 0; ++bi) {
        const Block& b = f.blocks[static_cast<size_t>(bi)];
        if (b.name != "ilv.guard" || b.insts.size() < 2) continue;
        const Inst& t = b.insts.back();
        if (t.op != IrOp::Jump) continue;
        int first = t.target;
        if (first < 0 || first >= nb) continue;
        if (f.blocks[static_cast<size_t>(first)].name != "ilv.chk") continue;
        g = bi;
    }
    if (g < 0) return false;
    const Block& gb = f.blocks[static_cast<size_t>(g)];
    GuardChainPlan plan;
    plan.guard = g;
    plan.skip.assign(static_cast<size_t>(nb), 0);
    int fail = -1;
    int cur = gb.insts.back().target;
    while (cur >= 0 && cur < nb && f.blocks[static_cast<size_t>(cur)].name == "ilv.chk") {
        const Block& cb = f.blocks[static_cast<size_t>(cur)];
        if (cb.insts.size() != 2) return false;
        const Inst& cm = cb.insts[0];
        const Inst& br = cb.insts[1];
        if (cm.op != IrOp::Cmp || br.op != IrOp::Branch) return false;
        if (cm.dst == kNoReg || br.a != cm.dst) return false;
        if (br.target2 < 0 || br.target2 >= nb) return false;
        if (fail < 0) fail = br.target2;
        if (br.target2 != fail) return false;
        plan.checks.push_back(cur);
        plan.skip[static_cast<size_t>(cur)] = 1;
        cur = br.target;
    }
    if (plan.checks.empty() || fail < 0) return false;
    if (fail == g || plan.skip[static_cast<size_t>(fail)] != 0) return false;
    plan.fail = fail;
    if (cur < 0 || cur >= nb) return false;
    if (cur == g || plan.skip[static_cast<size_t>(cur)] != 0) return false;
    plan.tail = cur;

    // ── 2. 结构校验：检查块唯一前驱、前导块纯计算 ─────────────────────
    std::vector<int> pred(static_cast<size_t>(nb), 0);
    for (int bi = 0; bi < nb; ++bi) {
        const Block& b = f.blocks[static_cast<size_t>(bi)];
        if (b.insts.empty()) continue;
        const Inst& t = b.insts.back();
        if (t.op == IrOp::Jump) {
            if (t.target >= 0 && t.target < nb) ++pred[static_cast<size_t>(t.target)];
        } else if (t.op == IrOp::Branch) {
            if (t.target >= 0 && t.target < nb) ++pred[static_cast<size_t>(t.target)];
            if (t.target2 >= 0 && t.target2 < nb) ++pred[static_cast<size_t>(t.target2)];
        }
    }
    for (int c : plan.checks)
        if (pred[static_cast<size_t>(c)] != 1) return false;

    // 前导块：除末尾 Jump 外全是纯计算（无调用、无内存写、无 tag/浮点）。
    for (size_t k = 0; k + 1 < gb.insts.size(); ++k) {
        const Inst& in = gb.insts[k];
        if (in.dst == kNoReg) return false;
        if (vreg_tagged(in.dst)) return false;
        if (!temp_reg_op_ok(in)) return false;
        // LoadSlot 可以是任意非 tag 类型（典型：列表基址指针，供 Len/field 用）；
        // 其余算子产出的值必须确定是 int/bool。
        if (in.op != IrOp::LoadSlot) {
            TypePtr dt = ty_of(in.dst);
            if (!dt || !is_guard_int_type(dt->kind)) return false;
        }
        switch (in.op) {
            case IrOp::ConstInt:
                if (in.imm < INT32_MIN || in.imm > INT32_MAX) return false;
                if (in.dst >= static_cast<VReg>(f.vreg_ty.size())) return false;
                break;
            case IrOp::LoadSlot:
                if (in.idx < 0 || in.idx >= static_cast<int>(f.slot_ty.size())) return false;
                if (slot_tagged(in.idx)) return false;
                break;
            case IrOp::Len: {
                TypePtr at = ty_of(in.a);
                if (!at || at->kind == TyKind::Unknown) return false;
                break;
            }
            case IrOp::FieldLoad: {
                if (ir_is_float(in.ty) || in.fwidth != 8 || in.funsigned) return false;
                if (in.imm < INT32_MIN || in.imm > INT32_MAX) return false;
                TypePtr at = ty_of(in.a);
                if (!at || at->kind == TyKind::Unknown) return false;
                break;
            }
            case IrOp::Bin: {
                TypePtr bt = in.ty;
                if (!bt || !is_guard_int_type(bt->kind)) return false;
                switch (in.bop) {
                    case BinKind::Add: case BinKind::Sub: case BinKind::Mul:
                    case BinKind::BitAnd: case BinKind::BitOr: case BinKind::BitXor:
                    case BinKind::Shl: case BinKind::Shr:
                        break;
                    default: return false;
                }
                break;
            }
            default: return false;
        }
        plan.defs.push_back(in.dst);
        plan.def_pos.push_back(static_cast<int32_t>(k));
    }
    if (plan.defs.empty()) return false;
    const size_t nd = plan.defs.size();
    std::unordered_map<VReg, int> def_idx;
    def_idx.reserve(nd * 2);
    for (size_t i = 0; i < nd; ++i) def_idx.emplace(plan.defs[i], static_cast<int>(i));

    // ── 3. 使用分析：所有 def 的使用必须在本链内 ──────────────────────
    // external use 扫描：链外的任何指令读这些 vreg 都判不可融合。
    std::vector<int> use_count(nd, 0);
    std::vector<int> first_need(nd, 1 << 30), last_need(nd, -1);
    std::vector<std::vector<int>> def_users(nd);  // def 被哪些 def 使用
    std::vector<char> used_in_cmp(nd, 0);
    std::vector<int> cmp_transient_ok(nd, 1);
    std::vector<std::vector<int>> cmp_defs(plan.checks.size());  // 每个检查引用的 def 下标
    // def-use：前导块内「被后续 def 读取」的边。def 定义序在前，用 insts 下标
    // 作为用户标识（该指令的 dst 必是 defs 之一）。
    for (size_t k = 0; k + 1 < gb.insts.size(); ++k) {
        const Inst& in = gb.insts[k];
        VReg ops[3] = {in.a, in.b, in.c};
        for (VReg r : ops) {
            auto it = def_idx.find(r);
            if (it == def_idx.end()) continue;
            int di = it->second;
            if (static_cast<size_t>(di) >= k) return false;  // 只能引用更早的定义
            ++use_count[static_cast<size_t>(di)];
            def_users[static_cast<size_t>(di)].push_back(static_cast<int>(k));
            cmp_transient_ok[static_cast<size_t>(di)] = 0;  // 被别的 def 用 → 不是瞬态
        }
    }
    for (size_t ci = 0; ci < plan.checks.size(); ++ci) {
        const Inst& cm = f.blocks[static_cast<size_t>(plan.checks[ci])].insts[0];
        for (VReg v : {cm.a, cm.b}) {
            TypePtr vt = ty_of(v);
            if (vt && (ir_is_float(vt) || vt->kind == TyKind::Str ||
                       vt->kind == TyKind::Bytes))
                return false;
        }
        VReg ops[2] = {cm.a, cm.b};
        for (VReg r : ops) {
            auto it = def_idx.find(r);
            if (it == def_idx.end()) continue;
            int di = it->second;
            ++use_count[static_cast<size_t>(di)];
            cmp_defs[ci].push_back(di);
            used_in_cmp[static_cast<size_t>(di)] = 1;
        }
    }
    // 链外使用扫描
    for (int bi = 0; bi < nb; ++bi) {
        if (bi == g || plan.skip[static_cast<size_t>(bi)]) continue;
        for (const Inst& in : f.blocks[static_cast<size_t>(bi)].insts) {
            VReg ops[3] = {in.a, in.b, in.c};
            for (VReg r : ops)
                if (def_idx.contains(r)) return false;
            for (VReg r : in.args)
                if (def_idx.contains(r)) return false;
        }
    }
    for (size_t i = 0; i < nd; ++i)
        if (use_count[i] == 0) return false;

    // ── 4. 位置估计 + 寄存器分配（瞬态=%rax，持久值走 %r8/%r9） ──────
    // first/last need 以「检查序号」为坐标；被后续 def 使用的值，其 need 也
    // 包含该 def 的 need。def 定义序在前，逆序处理即可。
    for (size_t ci = 0; ci < plan.checks.size(); ++ci)
        for (int di : cmp_defs[ci]) {
            first_need[static_cast<size_t>(di)] = std::min(first_need[static_cast<size_t>(di)], static_cast<int>(ci));
            last_need[static_cast<size_t>(di)] = std::max(last_need[static_cast<size_t>(di)], static_cast<int>(ci));
        }
    for (size_t i = nd; i-- > 0;) {
        for (int user_pos : def_users[i]) {
            // user_pos 是前导块内 insts 下标（dst 即 defs[user_pos]）。
            auto uit = def_idx.find(static_cast<VReg>(gb.insts[static_cast<size_t>(user_pos)].dst));
            if (uit == def_idx.end()) return false;
            size_t u = static_cast<size_t>(uit->second);
            if (u <= i) return false;
            if (first_need[u] == (1 << 30)) return false;
            first_need[i] = std::min(first_need[i], first_need[u]);
            last_need[i] = std::max(last_need[i], last_need[u]);
        }
    }
    plan.reg_of.assign(nd, -1);
    struct Range { int lo, hi; int idx; };
    std::vector<Range> ranges;
    for (size_t i = 0; i < nd; ++i) {
        if (first_need[i] == (1 << 30) || last_need[i] < 0) return false;
        const bool transient = cmp_transient_ok[i] != 0 && def_users[i].empty() && use_count[i] == 1;
        if (transient) { plan.reg_of[i] = -1; continue; }
        // 常量走 const_val_、LoadSlot 走变量位置别名 —— 都不占寄存器。
        const IrOp dop = gb.insts[static_cast<size_t>(plan.def_pos[i])].op;
        if (dop == IrOp::ConstInt || dop == IrOp::LoadSlot) { plan.reg_of[i] = -2; continue; }
        ranges.push_back(Range{first_need[i], last_need[i], static_cast<int>(i)});
    }
    std::stable_sort(ranges.begin(), ranges.end(), [](const Range& x, const Range& y) {
        return x.lo != y.lo ? x.lo < y.lo : x.hi < y.hi;
    });
    {
        int until[2] = {-1, -1};
        for (const Range& r : ranges) {
            int pick = -1;
            for (int p = 0; p < 2; ++p)
                if (until[p] < r.lo) { pick = p; break; }
            if (pick < 0) return false;  // 超过 2 个同时在活 → 不融合
            plan.reg_of[static_cast<size_t>(r.idx)] = static_cast<int8_t>(pick);
            until[pick] = std::max(until[pick], r.hi);
        }
    }
    // 每个检查最多一个瞬态操作数（瞬态统一进 %rax）。
    for (size_t ci = 0; ci < plan.checks.size(); ++ci) {
        int n_transient = 0;
        for (int di : cmp_defs[ci])
            if (plan.reg_of[static_cast<size_t>(di)] == -1) ++n_transient;
        if (n_transient > 1) return false;
    }

    // ── 5. 发射顺序下行：下一个非链块（末尾跳转的 fall-through 判据） ─
    int next_real = -1;
    bool after_g = false;
    for (int b : emit_order) {
        if (b == g) { after_g = true; continue; }
        if (!after_g || plan.skip[static_cast<size_t>(b)]) continue;
        next_real = b;
        break;
    }
    plan.next_real = next_real;
    plan.valid = true;
    *out = std::move(plan);
    return true;
}

void AsmGen::emit_guard_chain(const IRFunction& f, const GuardChainPlan& p) {
    const Block& gb = f.blocks[static_cast<size_t>(p.guard)];
    const size_t nd = p.defs.size();
    std::unordered_map<VReg, int> def_idx;
    def_idx.reserve(nd * 2);
    for (size_t i = 0; i < nd; ++i) def_idx.emplace(p.defs[i], static_cast<int>(i));
    std::vector<char> emitted(nd, 0);
    alias_.clear();
    const_val_.clear();
    dst_loc_.clear();
    cur_block_ = p.guard;

    auto loc_of = [&](int di) -> MOperand {
        int8_t r = p.reg_of[static_cast<size_t>(di)];
        if (r < 0) return mreg_operand(kRax);
        return mreg_operand(r == 0 ? kR8 : kR9);
    };
    std::function<void(int)> materialize = [&](int di) {
        if (emitted[static_cast<size_t>(di)]) return;
        emitted[static_cast<size_t>(di)] = 1;
        const Inst& in = gb.insts[static_cast<size_t>(p.def_pos[static_cast<size_t>(di)])];
        // 依赖先就位。
        VReg ops[3] = {in.a, in.b, in.c};
        for (VReg r : ops) {
            auto it = def_idx.find(r);
            if (it != def_idx.end()) materialize(it->second);
        }
        set_loc(in.line, in.debug_origin);
        const MOperand loc = loc_of(di);
        switch (in.op) {
            case IrOp::ConstInt:
                const_val_[in.dst] = op_imm(in.imm);
                return;
            case IrOp::LoadSlot:
                // 守卫区无 store，变量位置在整条链内不变 → 直接别名。
                alias_[in.dst] = slot_mop(in.idx);
                return;
            case IrOp::Len:
            case IrOp::FieldLoad: {
                // 瞬态 Len/field 直接别名到「元素自己的内存操作数」：
                //   Len   : 基址在寄存器 → (%reg)；否则 mov 基址,%rax 后 (%rax)
                //   field : 同理，位移进内存操作数
                // 紧邻的 Cmp 直接拿它当操作数，装载那一条就不发了。
                const MOperand& base = src_mop(in.a);
                if (p.reg_of[static_cast<size_t>(di)] == -1 &&
                    base.text != mreg_operand(kRax).text) {
                    MReg br = base.kind == MOperandKind::Reg ? mreg_from_name(base.text) : kMRegNone;
                    if (br != kMRegNone) {
                        alias_[in.dst] = in.op == IrOp::Len ? op_mem(br) : op_mem(br, in.imm);
                        return;
                    }
                    if (base.kind == MOperandKind::Mem) {
                        emit2(MOp::kMovq, base, kRax);
                        alias_[in.dst] = in.op == IrOp::Len ? op_mem(kRax) : op_mem(kRax, in.imm);
                        return;
                    }
                }
                cur_block_ = p.guard;
                dst_loc_ = loc;
                gen_inst(in);
                dst_loc_.clear();
                alias_[in.dst] = loc;
                return;
            }
            case IrOp::Bin: {
                // LEA 折叠（只在本融合发射器内生效，不动全局代码生成）：
                // add/sub 的操作数都在寄存器/立即数时，直接变成一条 lea，
                // 省掉 mov→rax 与回写。仅当目标确实是寄存器时可用。
                const MOperand& sa = src_mop(in.a);
                const MOperand& sb = src_mop(in.b);
                const bool dreg = loc.kind == MOperandKind::Reg;
                const bool areg = sa.kind == MOperandKind::Reg;
                const bool breg = sb.kind == MOperandKind::Reg;
                const bool aimm = sa.kind == MOperandKind::Imm;
                const bool bimm = sb.kind == MOperandKind::Imm;
                const MReg dr = dreg ? mreg_from_name(loc.text) : kMRegNone;
                const MReg ar = areg ? mreg_from_name(sa.text) : kMRegNone;
                const MReg br2 = breg ? mreg_from_name(sb.text) : kMRegNone;
                const int64_t disp_ok = (1LL << 31) - 1;
                bool done_lea = false;
                if (dreg && dr != kMRegNone) {
                    if (sa.text == loc.text) {
                        // 就地算：x = x ± y
                        if (in.bop == BinKind::Add) { emit2(MOp::kAddq, sb, loc); done_lea = true; }
                        else if (in.bop == BinKind::Sub) { emit2(MOp::kSubq, sb, loc); done_lea = true; }
                    } else if (in.bop == BinKind::Add) {
                        if (ar != kMRegNone && bimm && sb.imm >= -disp_ok && sb.imm <= disp_ok) {
                            emit2(MOp::kLeaq, op_mem(ar, sb.imm), loc); done_lea = true;
                        } else if (aimm && br2 != kMRegNone && sa.imm >= -disp_ok && sa.imm <= disp_ok) {
                            emit2(MOp::kLeaq, op_mem(br2, sa.imm), loc); done_lea = true;
                        } else if (ar != kMRegNone && br2 != kMRegNone) {
                            emit2(MOp::kLeaq, op_mem(ar, br2), loc); done_lea = true;
                        }
                    } else if (in.bop == BinKind::Sub && ar != kMRegNone && bimm &&
                               sb.imm >= -disp_ok && sb.imm <= disp_ok && sb.imm != INT64_MIN) {
                        emit2(MOp::kLeaq, op_mem(ar, -sb.imm), loc); done_lea = true;
                    }
                }
                if (!done_lea) {
                    cur_block_ = p.guard;
                    dst_loc_ = loc;
                    gen_inst(in);
                    dst_loc_.clear();
                }
                alias_[in.dst] = loc;
                return;
            }
            default: {
                cur_block_ = p.guard;
                dst_loc_ = loc;
                gen_inst(in);
                dst_loc_.clear();
                alias_[in.dst] = loc;
                return;
            }
        }
    };

    for (size_t ci = 0; ci < p.checks.size(); ++ci) {
        const Block& cb = f.blocks[static_cast<size_t>(p.checks[ci])];
        const Inst& cm = cb.insts[0];
        cur_block_ = p.checks[ci];
        set_loc(cm.line, cm.debug_origin);
        // 先物化持久值（可能内部用掉 %rax），再物化唯一的瞬态操作数。
        for (int pass = 0; pass < 2; ++pass) {
            VReg ops[2] = {cm.a, cm.b};
            for (VReg r : ops) {
                auto it = def_idx.find(r);
                if (it == def_idx.end()) continue;
                const bool transient = p.reg_of[static_cast<size_t>(it->second)] < 0;
                if ((pass == 0 && transient) || (pass == 1 && !transient)) continue;
                materialize(it->second);
            }
        }
        const MOperand& sa = src_mop(cm.a);
        const MOperand& sb = src_mop(cm.b);
        const bool sa_mem = is_mem_mop(sa);
        const bool sb_mem = is_mem_mop(sb);
        if (sa_mem && sb_mem) {
            emit2(MOp::kMovq, sa, kRax);
            emit2(MOp::kCmpq, sb, kRax);
        } else if (sa_mem || sa.kind == MOperandKind::Reg) {
            emit2(MOp::kCmpq, sb, sa);
        } else {
            emit2(MOp::kMovq, sa, kRax);
            emit2(MOp::kCmpq, sb, kRax);
        }
        TypePtr at = ty_of(cm.a);
        const bool uns = at && at->kind == TyKind::U64;
        MOp jump_fail = MOp::kJne;
        switch (cm.cop) {
            case CmpKind::Lt: jump_fail = uns ? MOp::kJae : MOp::kJge; break;
            case CmpKind::Le: jump_fail = uns ? MOp::kJa : MOp::kJg; break;
            case CmpKind::Gt: jump_fail = uns ? MOp::kJbe : MOp::kJle; break;
            case CmpKind::Ge: jump_fail = uns ? MOp::kJb : MOp::kJl; break;
            case CmpKind::Eq: jump_fail = MOp::kJne; break;
            case CmpKind::Ne: jump_fail = MOp::kJe; break;
        }
        emit_jmp(jump_fail, block_label(p.fail));
    }
    if (p.next_real != p.tail)
        emit_jmp(MOp::kJmp, block_label(p.tail));
    alias_.clear();
    const_val_.clear();
    dst_loc_.clear();
}

}  // namespace pyadamas
