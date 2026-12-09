// backend/mir.cpp —— IR→MIR 转换、活跃性、线性扫描分配、verifier（P-A 原型）
//
// 本文件不依赖 AsmGen：MIR 层可以独立单测/独立替换（设计目标之一）。
// 发射在 backend/mir_emit.cpp（AsmGen 成员函数）。
#include "backend/mir.h"

#include <algorithm>
#include <cstring>
#include <utility>

#include "common/target_abi.h"

namespace pyadamas {
namespace mir {

const char* op_name(Op op) {
    switch (op) {
        case Op::ConstInt: return "const.int";
        case Op::ConstFloat: return "const.float";
        case Op::ConstNone: return "const.none";
        case Op::Mov: return "mov";
        case Op::FMov: return "fmov";
        case Op::Add: return "add";
        case Op::Sub: return "sub";
        case Op::Mul: return "mul";
        case Op::BitAnd: return "and";
        case Op::BitOr: return "or";
        case Op::BitXor: return "xor";
        case Op::Shl: return "shl";
        case Op::Shr: return "shr";
        case Op::FAdd: return "fadd";
        case Op::FSub: return "fsub";
        case Op::FMul: return "fmul";
        case Op::FDiv: return "fdiv";
        case Op::Cmp: return "cmp";
        case Op::FCmp: return "fcmp";
        case Op::Neg: return "neg";
        case Op::BitNot: return "bitnot";
        case Op::Not: return "not";
        case Op::LoadSlot: return "load.slot";
        case Op::StoreSlot: return "store.slot";
        case Op::Branch: return "branch";
        case Op::Jump: return "jump";
        case Op::Return: return "return";
        case Op::Fallback: return "fallback";
    }
    return "?";
}

namespace {

inline bool is_gpr_kind(TyKind k) { return k == TyKind::Int || k == TyKind::Bool; }
inline bool is_fpr_kind(TyKind k) { return k == TyKind::Float; }

inline Class class_of(const TypePtr& t) {
    if (t && is_fpr_kind(t->kind)) return Class::Fpr;
    if (t && is_gpr_kind(t->kind)) return Class::Gpr;
    return Class::Mem;
}

inline bool is_fp_slot(const IRFunction& f, int slot) {
    return slot >= 0 && slot < static_cast<int>(f.slot_ty.size()) && f.slot_ty[slot] &&
           f.slot_ty[slot]->kind == TyKind::Float;
}

// 原生发射的整型 bin 子集（div/mod/floordiv/pow 有运行时语义，走 fallback）。
inline bool native_int_bin(BinKind k, Op* out) {
    switch (k) {
        case BinKind::Add: *out = Op::Add; return true;
        case BinKind::Sub: *out = Op::Sub; return true;
        case BinKind::Mul: *out = Op::Mul; return true;
        case BinKind::BitAnd: *out = Op::BitAnd; return true;
        case BinKind::BitOr: *out = Op::BitOr; return true;
        case BinKind::BitXor: *out = Op::BitXor; return true;
        case BinKind::Shl: *out = Op::Shl; return true;
        case BinKind::Shr: *out = Op::Shr; return true;
        default: return false;
    }
}

inline bool native_fp_bin(BinKind k, Op* out) {
    switch (k) {
        case BinKind::Add: *out = Op::FAdd; return true;
        case BinKind::Sub: *out = Op::FSub; return true;
        case BinKind::Mul: *out = Op::FMul; return true;
        case BinKind::Div: *out = Op::FDiv; return true;
        default: return false;
    }
}

inline bool is_eh_or_gen(IrOp op) {
    switch (op) {
        case IrOp::EhBegin:
        case IrOp::EhEnd:
        case IrOp::EhLandingPad:
        case IrOp::Setjmp:
        case IrOp::GenNew:
        case IrOp::GenSetSlot:
        case IrOp::GenGetState:
        case IrOp::GenClosing:
        case IrOp::GenGetExc:
        case IrOp::GenTakeExc:
        case IrOp::GenSent:
        case IrOp::GenYield:
        case IrOp::GenAwait:
        case IrOp::GenRethrow:
        case IrOp::GenDone:
            return true;
        default: return false;
    }
}

inline void push_use(std::vector<int32_t>& uses, VReg r) {
    if (r != kNoReg) uses.push_back(static_cast<int32_t>(r));
}

}  // namespace

Function ir_to_mir(const IRFunction& f) {
    Function fn;
    fn.ir = &f;
    auto fail = [&fn](const char* why) {
        fn.supported = false;
        fn.reason = why;
        return fn;
    };
    if (f.is_generator) return fail("generator");
    if (f.has_handlers) return fail("has_handlers");
    if (!f.eh_regions.empty()) return fail("eh_regions");

    const size_t nv = f.vreg_ty.size();
    fn.klass.resize(nv);
    fn.def_count.assign(nv, 0);
    fn.def_block.assign(nv, -1);
    fn.def_pos.assign(nv, -1);
    for (size_t v = 0; v < nv; ++v) fn.klass[v] = static_cast<uint8_t>(class_of(f.vreg_ty[v]));

    int pos = 0;
    for (const auto& b : f.blocks) pos += static_cast<int>(b.insts.size());
    fn.n_pos = pos;
    fn.ir_insts.assign(static_cast<size_t>(pos), nullptr);

    pos = 0;
    fn.blocks.resize(f.blocks.size());
    for (size_t bi = 0; bi < f.blocks.size(); ++bi) {
        const pyadamas::Block& b = f.blocks[bi];
        mir::Block& mb = fn.blocks[bi];
        mb.first_pos = pos;
        for (size_t ii = 0; ii < b.insts.size(); ++ii, ++pos) {
            const pyadamas::Inst& in = b.insts[ii];
            fn.ir_insts[static_cast<size_t>(pos)] = &in;
            Inst m;
            m.line = in.line;
            m.ir_pos = pos;
            const Class dst_cls =
                in.dst != kNoReg && static_cast<size_t>(in.dst) < nv
                    ? static_cast<Class>(fn.klass[static_cast<size_t>(in.dst)])
                    : Class::Mem;
            const Class a_cls =
                in.a != kNoReg && static_cast<size_t>(in.a) < nv
                    ? static_cast<Class>(fn.klass[static_cast<size_t>(in.a)])
                    : Class::Mem;
            const Class b_cls =
                in.b != kNoReg && static_cast<size_t>(in.b) < nv
                    ? static_cast<Class>(fn.klass[static_cast<size_t>(in.b)])
                    : Class::Mem;
            if (is_eh_or_gen(in.op)) return fail("eh/generator instruction");
            switch (in.op) {
                case IrOp::ConstInt:
                    if (dst_cls != Class::Gpr) return fail("const.int dst not gpr");
                    m.op = Op::ConstInt;
                    m.dst = in.dst;
                    m.imm = in.imm;
                    break;
                case IrOp::ConstFloat:
                    if (dst_cls != Class::Fpr) return fail("const.float dst not fpr");
                    m.op = Op::ConstFloat;
                    m.dst = in.dst;
                    m.fimm = in.fimm;
                    break;
                case IrOp::ConstNone:
                    m.op = Op::ConstNone;
                    m.dst = in.dst;
                    break;
                case IrOp::Mov:
                    m.op = dst_cls == Class::Fpr ? Op::FMov : Op::Mov;
                    m.dst = in.dst;
                    m.a = in.a;
                    push_use(m.uses, in.a);
                    break;
                case IrOp::Bin: {
                    Op nop;
                    if (dst_cls == Class::Gpr && a_cls == Class::Gpr && b_cls == Class::Gpr) {
                        if (!native_int_bin(in.bop, &nop)) {
                            m.op = Op::Fallback;  // div/mod/floordiv/pow 有运行时语义
                        } else {
                            m.op = nop;
                            m.dst = in.dst;
                            m.a = in.a;
                            m.b = in.b;
                            m.sub = static_cast<uint8_t>(in.bop);
                            push_use(m.uses, in.a);
                            push_use(m.uses, in.b);
                        }
                    } else if (dst_cls == Class::Fpr && a_cls == Class::Fpr &&
                               b_cls == Class::Fpr) {
                        if (!native_fp_bin(in.bop, &nop)) {
                            m.op = Op::Fallback;  // 浮点 floordiv/mod/pow 调 libm
                        } else {
                            m.op = nop;
                            m.dst = in.dst;
                            m.a = in.a;
                            m.b = in.b;
                            m.sub = static_cast<uint8_t>(in.bop);
                            push_use(m.uses, in.a);
                            push_use(m.uses, in.b);
                        }
                    } else {
                        m.op = Op::Fallback;
                    }
                    break;
                }
                case IrOp::Un:
                    if (dst_cls == Class::Gpr && a_cls == Class::Gpr &&
                        (in.uop == UnKind::Neg || in.uop == UnKind::BitNot ||
                         in.uop == UnKind::Not)) {
                        m.op = in.uop == UnKind::Neg
                                   ? Op::Neg
                                   : (in.uop == UnKind::BitNot ? Op::BitNot : Op::Not);
                        m.dst = in.dst;
                        m.a = in.a;
                        m.sub = static_cast<uint8_t>(in.uop);
                        push_use(m.uses, in.a);
                    } else {
                        m.op = Op::Fallback;
                    }
                    break;
                case IrOp::Cmp:
                    if (dst_cls == Class::Gpr && a_cls == Class::Gpr && b_cls == Class::Gpr) {
                        m.op = Op::Cmp;
                        m.dst = in.dst;
                        m.a = in.a;
                        m.b = in.b;
                        m.sub = static_cast<uint8_t>(in.cop);
                        push_use(m.uses, in.a);
                        push_use(m.uses, in.b);
                    } else if (dst_cls == Class::Gpr && a_cls == Class::Fpr &&
                               b_cls == Class::Fpr) {
                        m.op = Op::FCmp;
                        m.dst = in.dst;
                        m.a = in.a;
                        m.b = in.b;
                        m.sub = static_cast<uint8_t>(in.cop);
                        push_use(m.uses, in.a);
                        push_use(m.uses, in.b);
                    } else {
                        m.op = Op::Fallback;
                    }
                    break;
                case IrOp::LoadSlot:
                    m.op = Op::LoadSlot;
                    m.dst = in.dst;
                    m.slot = in.idx.value;
                    break;
                case IrOp::StoreSlot:
                    m.op = Op::StoreSlot;
                    m.slot = in.idx.value;
                    m.a = in.a;
                    push_use(m.uses, in.a);
                    break;
                case IrOp::Branch:
                    if (a_cls != Class::Gpr) {
                        m.op = Op::Fallback;  // 浮点/容器真值回退旧 gen_branch
                    } else {
                        m.op = Op::Branch;
                        m.a = in.a;
                        m.target = in.target;
                        m.target2 = in.target2;
                        push_use(m.uses, in.a);
                    }
                    break;
                case IrOp::Jump:
                    m.op = Op::Jump;
                    m.target = in.target;
                    break;
                case IrOp::Return:
                    m.op = Op::Return;
                    m.a = in.a;
                    push_use(m.uses, in.a);
                    break;
                default:
                    m.op = Op::Fallback;
                    break;
            }
            if (m.op == Op::Fallback) {
                // 全部操作数进 uses：活跃性与「fallback 前物化」都靠它。
                m.dst = in.dst != kNoReg ? static_cast<int32_t>(in.dst) : -1;
                m.uses.clear();
                push_use(m.uses, in.a);
                push_use(m.uses, in.b);
                push_use(m.uses, in.c);
                for (VReg r : in.args) push_use(m.uses, r);
            }
            // 原生行为了省一次分支不再逐 op 校验：这里统一兜住「需要 dst 的
            // 原生指令缺 dst / dst 越界」，避免发射期索引 -1（UB）。
            if (m.op != Op::Fallback && m.op != Op::Jump && m.op != Op::Branch &&
                m.op != Op::Return && m.op != Op::StoreSlot) {
                if (m.dst < 0 || static_cast<size_t>(m.dst) >= nv)
                    return fail("native op missing/invalid dst");
            }
            if (m.dst >= 0) {
                if (static_cast<size_t>(m.dst) >= nv) return fail("dst out of range");
                fn.def_count[static_cast<size_t>(m.dst)]++;
                fn.def_block[static_cast<size_t>(m.dst)] = static_cast<int32_t>(bi);
                fn.def_pos[static_cast<size_t>(m.dst)] = pos;
            }
            mb.insts.push_back(std::move(m));
        }
    }
    for (size_t v = 0; v < nv; ++v)
        if (fn.def_count[v] > 1) return fail("vreg multi-def (generator shape)");
    // 立即数折叠（对齐旧路径的 global_imm_ 收益，见设计文档 §5）：int32 内的
    // ConstInt 不占寄存器、不发射定义，使用点直接用 $imm。常量语义与执行路径
    // 无关，跨块使用也是正确的。
    fn.immable.assign(nv, 0);
    fn.imm_val.assign(nv, 0);
    for (const mir::Block& b : fn.blocks)
        for (const mir::Inst& in : b.insts)
            if (in.op == Op::ConstInt && in.dst >= 0 && in.imm >= INT32_MIN &&
                in.imm <= INT32_MAX) {
                const size_t d = static_cast<size_t>(in.dst);
                fn.immable[d] = 1;
                fn.imm_val[d] = in.imm;
            }
    fn.supported = true;
    return fn;
}

Liveness build_liveness(const Function& fn) {
    const size_t nb = fn.blocks.size();
    const size_t nv = fn.klass.size();
    const size_t words = (nv + 63) / 64;
    Liveness lv;
    lv.live_in.assign(nb, std::vector<uint64_t>(words, 0));
    lv.live_out.assign(nb, std::vector<uint64_t>(words, 0));
    if (nb == 0 || words == 0) return lv;
    auto set_bit = [nv, words](std::vector<uint64_t>& bm, int32_t v) {
        if (v >= 0 && static_cast<size_t>(v) < nv) bm[static_cast<size_t>(v) / 64] |=
            1ull << (static_cast<size_t>(v) % 64);
    };
    std::vector<std::vector<uint64_t>> use(nb, std::vector<uint64_t>(words, 0));
    std::vector<std::vector<uint64_t>> def(nb, std::vector<uint64_t>(words, 0));
    std::vector<std::vector<int>> succ(nb);
    for (size_t b = 0; b < nb; ++b) {
        const Block& blk = fn.blocks[b];
        for (const Inst& in : blk.insts) {
            for (int32_t r : in.uses) set_bit(use[b], r);
            if (in.dst >= 0) set_bit(def[b], in.dst);
        }
        if (!blk.insts.empty()) {
            const Inst& t = blk.insts.back();
            if (t.op == Op::Jump) {
                if (t.target >= 0) succ[b].push_back(t.target);
            } else if (t.op == Op::Branch) {
                if (t.target >= 0) succ[b].push_back(t.target);
                if (t.target2 >= 0) succ[b].push_back(t.target2);
            } else if (t.op == Op::Fallback) {
                // 非 Gpr 条件的 branch 降级成 Fallback：边必须从原始 IR 指令取，
                // 否则活跃性会认为该块无后继（循环变量的区间被切碎 → 错值）。
                const pyadamas::Inst* ir =
                    t.ir_pos >= 0 && static_cast<size_t>(t.ir_pos) < fn.ir_insts.size()
                        ? fn.ir_insts[static_cast<size_t>(t.ir_pos)]
                        : nullptr;
                if (ir && ir->op == IrOp::Jump) {
                    if (ir->target >= 0) succ[b].push_back(ir->target);
                } else if (ir && ir->op == IrOp::Branch) {
                    if (ir->target >= 0) succ[b].push_back(ir->target);
                    if (ir->target2 >= 0) succ[b].push_back(ir->target2);
                } else if (b + 1 < nb) {
                    succ[b].push_back(static_cast<int>(b + 1));
                }
            }
        } else if (b + 1 < nb) {
            succ[b].push_back(static_cast<int>(b + 1));
        }
    }
    bool changed = true;
    while (changed) {
        changed = false;
        for (size_t b = nb; b-- > 0;) {
            std::vector<uint64_t> out(words, 0);
            for (int s : succ[b]) {
                if (s < 0 || static_cast<size_t>(s) >= nb) continue;
                for (size_t w = 0; w < words; ++w) out[w] |= lv.live_in[static_cast<size_t>(s)][w];
            }
            std::vector<uint64_t> in = use[b];
            for (size_t w = 0; w < words; ++w) in[w] |= out[w] & ~def[b][w];
            if (out != lv.live_out[b] || in != lv.live_in[b]) {
                lv.live_out[b] = std::move(out);
                lv.live_in[b] = std::move(in);
                changed = true;
            }
        }
    }
    return lv;
}

std::vector<LiveInterval> build_live_intervals(const Function& fn, const Liveness& lv) {
    std::vector<LiveInterval> out;
    const size_t nv = fn.klass.size();
    const size_t nb = fn.blocks.size();
    const size_t words = nb == 0 ? 0 : lv.live_in[0].size();
    auto test_bit = [nv](const std::vector<uint64_t>& bm, int32_t v) {
        return v >= 0 && static_cast<size_t>(v) < nv && bm.size() > static_cast<size_t>(v) / 64 &&
               ((bm[static_cast<size_t>(v) / 64] >> (static_cast<size_t>(v) % 64)) & 1ull) != 0;
    };
    // fallback 位置表：跨 fallback 的浮点区间必须留内存。
    std::vector<int32_t> fb_pos;
    for (const Block& b : fn.blocks)
        for (const Inst& in : b.insts)
            if (in.op == Op::Fallback) fb_pos.push_back(in.ir_pos);
    std::sort(fb_pos.begin(), fb_pos.end());
    for (size_t v = 0; v < nv; ++v) {
        if (static_cast<Class>(fn.klass[v]) == Class::Mem) continue;
        if (v < fn.immable.size() && fn.immable[v]) continue;  // 折叠成立即数，不占寄存器
        const int32_t dv = fn.def_pos[v];
        if (dv < 0) continue;  // 无定义的值（形参走槽位，不在 MIR 值域）
        int32_t start = dv;
        int32_t end = dv + 1;
        for (size_t b = 0; b < nb; ++b) {
            if (words == 0) break;
            if (test_bit(lv.live_in[b], static_cast<int32_t>(v)))
                start = std::min(start, fn.blocks[b].first_pos);
            if (test_bit(lv.live_out[b], static_cast<int32_t>(v)))
                end = std::max(end, fn.blocks[b].first_pos +
                                        static_cast<int32_t>(fn.blocks[b].insts.size()));
        }
        for (const Block& b : fn.blocks)
            for (const Inst& in : b.insts) {
                for (int32_t r : in.uses)
                    if (r == static_cast<int32_t>(v)) end = std::max(end, in.ir_pos + 1);
                if (in.dst == static_cast<int32_t>(v)) end = std::max(end, in.ir_pos + 1);
            }
        LiveInterval li;
        li.value = static_cast<int32_t>(v);
        li.start = start;
        li.end = end;
        li.klass = fn.klass[v];
        // 区间内出现 fallback 即「跨调用」。**唯一例外是定义该值的那条 fallback
        // 自身**（p == dv，emit 完会把结果写回槽/寄存器，安全）。不能只查
        // p > dv：循环回边会让 fallback 落在定义点之前（body 定义、header 调用），
        // 那种 xmm 值同样会被 call 打掉，漏判就是静默错值。
        auto it = std::lower_bound(fb_pos.begin(), fb_pos.end(), start);
        for (; it != fb_pos.end() && *it < end; ++it)
            if (*it != dv) {
                li.crosses_fallback = true;
                break;
            }
        out.push_back(li);
    }
    return out;
}

Allocation linear_scan_allocate(const Function& fn, const std::vector<LiveInterval>& li) {
    (void)fn;
    Allocation alloc;
    const size_t nv = fn.klass.size();
    alloc.gpr.assign(nv, -1);
    alloc.xmm.assign(nv, -1);
    int n_gpr_pool = target_abi().n_callee_pool;
    if (n_gpr_pool < 0) n_gpr_pool = 0;
    constexpr int kXmmPool = 5;  // xmm3..xmm7，见 backend/mir_emit.cpp
    std::vector<int> order(li.size());
    for (size_t i = 0; i < order.size(); ++i) order[i] = static_cast<int>(i);
    std::sort(order.begin(), order.end(), [&](int x, int y) {
        if (li[static_cast<size_t>(x)].start != li[static_cast<size_t>(y)].start)
            return li[static_cast<size_t>(x)].start < li[static_cast<size_t>(y)].start;
        return li[static_cast<size_t>(x)].end < li[static_cast<size_t>(y)].end;
    });
    std::vector<int> gpr_end(static_cast<size_t>(n_gpr_pool), -1);
    std::vector<int> xmm_end(kXmmPool, -1);
    for (int oi : order) {
        const LiveInterval& r = li[static_cast<size_t>(oi)];
        const bool fpr = static_cast<Class>(r.klass) == Class::Fpr;
        if (fpr && r.crosses_fallback) {
            ++alloc.spills;  // 浮点跨调用：强制留内存（xmm 全是 caller-saved）
            continue;
        }
        std::vector<int>& ends = fpr ? xmm_end : gpr_end;
        int slot = -1;
        for (size_t i = 0; i < ends.size(); ++i) {
            if (ends[i] <= r.start) {
                slot = static_cast<int>(i);
                break;
            }
        }
        if (slot < 0) {
            ++alloc.spills;
            continue;
        }
        ends[static_cast<size_t>(slot)] = r.end;
        if (fpr)
            alloc.xmm[static_cast<size_t>(r.value)] = static_cast<int8_t>(slot);
        else
            alloc.gpr[static_cast<size_t>(r.value)] = static_cast<int8_t>(slot);
    }
    int used_g = 0, used_x = 0;
    for (int8_t g : alloc.gpr) used_g = std::max(used_g, static_cast<int>(g) + 1);
    for (int8_t x : alloc.xmm) used_x = std::max(used_x, static_cast<int>(x) + 1);
    alloc.n_gpr = used_g;
    alloc.n_xmm = used_x;
    return alloc;
}

bool verify_mir(const Function& fn, const std::vector<LiveInterval>& li,
                const Allocation& alloc, std::string* err) {
    auto bad = [err](const std::string& m) {
        if (err) *err = m;
        return false;
    };
    const size_t nv = fn.klass.size();
    const size_t nb = fn.blocks.size();
    if (fn.blocks.empty()) return bad("no blocks");
    for (size_t b = 0; b < nb; ++b) {
        const Block& blk = fn.blocks[b];
        for (const Inst& in : blk.insts) {
            auto chk = [&](int32_t v) {
                if (v == -1) return true;
                if (v < 0 || static_cast<size_t>(v) >= nv) return false;
                return true;
            };
            if (!chk(in.dst) || !chk(in.a) || !chk(in.b))
                return bad("operand value out of range");
            for (int32_t u : in.uses)
                if (!chk(u)) return bad("use value out of range");
            switch (in.op) {
                case Op::Jump:
                case Op::Branch:
                    if (in.target < 0 || static_cast<size_t>(in.target) >= nb)
                        return bad("jump target out of range");
                    if (in.op == Op::Branch && (in.target2 < 0 ||
                                                static_cast<size_t>(in.target2) >= nb))
                        return bad("branch target2 out of range");
                    break;
                case Op::LoadSlot:
                case Op::StoreSlot:
                    if (in.slot < 0 ||
                        !fn.ir || in.slot >= static_cast<int>(fn.ir->slot_ty.size()))
                        return bad("slot out of range");
                    break;
                case Op::Fallback:
                    if (in.ir_pos < 0 || in.ir_pos >= fn.n_pos || !fn.ir_insts[static_cast<size_t>(in.ir_pos)])
                        return bad("fallback has no IR instruction");
                    break;
                case Op::ConstInt:
                case Op::ConstFloat:
                case Op::ConstNone:
                case Op::Mov:
                case Op::FMov:
                case Op::Add:
                case Op::Sub:
                case Op::Mul:
                case Op::BitAnd:
                case Op::BitOr:
                case Op::BitXor:
                case Op::Shl:
                case Op::Shr:
                case Op::FAdd:
                case Op::FSub:
                case Op::FMul:
                case Op::FDiv:
                case Op::Cmp:
                case Op::FCmp:
                case Op::Neg:
                case Op::BitNot:
                case Op::Not:
                case Op::Return:
                    break;
            }
        }
    }
    // def/use：每个被使用的值必须恰好有一条 MIR 定义。
    std::vector<uint32_t> defs(nv, 0);
    for (const Block& blk : fn.blocks)
        for (const Inst& in : blk.insts)
            if (in.dst >= 0) defs[static_cast<size_t>(in.dst)]++;
    for (size_t v = 0; v < nv; ++v) if (defs[v] > 1) return bad("value defined twice");
    for (const Block& blk : fn.blocks)
        for (const Inst& in : blk.insts)
            for (int32_t u : in.uses)
                if (defs[static_cast<size_t>(u)] != 1) return bad("use of undefined value");
    // RA 不变量：池下标范围 + 同池不重叠 + 浮点跨 fallback 必须留内存。
    const int n_gpr_pool = target_abi().n_callee_pool;
    constexpr int kXmmPool = 5;
    std::vector<std::vector<const LiveInterval*>> by_gpr(static_cast<size_t>(std::max(n_gpr_pool, 0)));
    std::vector<std::vector<const LiveInterval*>> by_xmm(kXmmPool);
    for (const LiveInterval& r : li) {
        const int gi = alloc.gpr[static_cast<size_t>(r.value)];
        const int xi = alloc.xmm[static_cast<size_t>(r.value)];
        if (gi >= n_gpr_pool) return bad("gpr index out of pool");
        if (xi >= kXmmPool) return bad("xmm index out of pool");
        if (gi >= 0 && xi >= 0) return bad("value in two register classes");
        if (static_cast<Class>(r.klass) == Class::Fpr) {
            if (r.crosses_fallback && xi >= 0)
                return bad("float value live across fallback in xmm");
            if (xi >= 0) by_xmm[static_cast<size_t>(xi)].push_back(&r);
        } else if (gi >= 0) {
            by_gpr[static_cast<size_t>(gi)].push_back(&r);
        }
    }
    auto check_overlap = [&bad](const std::vector<const LiveInterval*>& v, const char* what) {
        std::vector<const LiveInterval*> s = v;
        std::sort(s.begin(), s.end(), [](const LiveInterval* a, const LiveInterval* b) {
            return a->start < b->start;
        });
        for (size_t i = 1; i < s.size(); ++i)
            if (s[i]->start < s[i - 1]->end)
                return bad(std::string("live intervals overlap in ") + what);
        return true;
    };
    for (auto& v : by_gpr) if (!check_overlap(v, "gpr")) return false;
    for (auto& v : by_xmm) if (!check_overlap(v, "xmm")) return false;
    return true;
}

bool build_plan(const IRFunction& f, Plan* out, std::string* err) {
    Function fn = ir_to_mir(f);
    if (!fn.supported) {
        if (err) *err = fn.reason;
        return false;
    }
    Liveness lv = build_liveness(fn);
    std::vector<LiveInterval> li = build_live_intervals(fn, lv);
    Allocation alloc = linear_scan_allocate(fn, li);
    std::string verr;
    if (!verify_mir(fn, li, alloc, &verr)) {
        if (err) *err = "verifier: " + verr;
        return false;
    }
    out->fn = std::move(fn);
    out->lv = std::move(lv);
    out->intervals = std::move(li);
    out->alloc = std::move(alloc);
    out->live_after_fallback.assign(static_cast<size_t>(out->fn.n_pos), {});
    for (const Block& b : out->fn.blocks)
        for (const Inst& in : b.insts)
            if (in.op == Op::Fallback) out->fallback_count++;
    // P10：块级混合发射的块分类。含任意 Fallback 的块整块交给旧发射器；
    // 纯原生块继续走 MIR。MIR 发射器按 block_old 分派（见 mir_emit.cpp）。
    out->block_old.assign(out->fn.blocks.size(), 0);
    for (size_t bi = 0; bi < out->fn.blocks.size(); ++bi) {
        const Block& b = out->fn.blocks[bi];
        bool old = false;
        for (const Inst& in : b.insts) {
            if (in.op == Op::Fallback) {
                old = true;
                break;
            }
        }
        out->block_old[bi] = old ? 1 : 0;
        if (old) {
            ++out->n_old_blocks;
            out->n_old_insts += static_cast<int>(b.insts.size());
        } else {
            ++out->n_native_blocks;
            out->n_native_insts += static_cast<int>(b.insts.size());
        }
    }
    int64_t saved = 0;
    // alloc 已在上面 move 进 out->alloc：这里必须读 out->alloc（moved-from vector 为空）。
    for (const LiveInterval& r : out->intervals)
        if (out->alloc.gpr[static_cast<size_t>(r.value)] >= 0 ||
            out->alloc.xmm[static_cast<size_t>(r.value)] >= 0)
            saved += (r.end - r.start);
    out->saved_positions = saved;
    return true;
}

// verifier 自检：构造一份最小 MIR，先验证合法，再逐项破坏并断言被拒绝。
// 由 PYADAMAS_MIR_SELFTEST=1 触发（见 backend/mir_emit.cpp）。
bool selftest(std::string* err) {
    Function fn;
    fn.klass = {0, 0};  // 两个 Gpr 值
    fn.def_count.assign(2, 1);
    fn.def_block.assign(2, 0);
    fn.def_pos = {0, 1};
    Block b;
    b.first_pos = 0;
    {
        Inst c;
        c.op = Op::ConstInt;
        c.dst = 0;
        c.imm = 7;
        c.ir_pos = 0;
        b.insts.push_back(c);
    }
    {
        Inst r;
        r.op = Op::Return;
        r.a = 0;
        r.ir_pos = 1;
        r.uses = {0};
        b.insts.push_back(r);
    }
    fn.blocks.push_back(std::move(b));
    fn.n_pos = 2;
    fn.ir_insts.assign(2, nullptr);
    fn.supported = true;
    Liveness lv;
    lv.live_in.assign(1, std::vector<uint64_t>(1, 0));
    lv.live_out.assign(1, std::vector<uint64_t>(1, 0));
    std::vector<LiveInterval> li = build_live_intervals(fn, lv);
    Allocation alloc = linear_scan_allocate(fn, li);
    std::string e;
    if (!verify_mir(fn, li, alloc, &e)) {
        if (err) *err = "valid MIR rejected: " + e;
        return false;
    }
    // 破坏 1：值编号越界。
    Function bad1 = fn;
    bad1.blocks[0].insts[1].a = 99;
    if (verify_mir(bad1, li, alloc, &e)) {
        if (err) *err = "verifier accepted out-of-range operand";
        return false;
    }
    // 破坏 2：跳转目标越界。
    Function bad2 = fn;
    bad2.blocks[0].insts[1].op = Op::Jump;
    bad2.blocks[0].insts[1].target = 5;
    bad2.blocks[0].insts[1].a = -1;
    bad2.blocks[0].insts[1].uses.clear();
    if (verify_mir(bad2, li, alloc, &e)) {
        if (err) *err = "verifier accepted bad branch target";
        return false;
    }
    // 破坏 3：使用未定义的值。
    Function bad3 = fn;
    bad3.blocks[0].insts[1].a = 1;
    bad3.blocks[0].insts[1].uses = {1};
    if (verify_mir(bad3, li, alloc, &e)) {
        if (err) *err = "verifier accepted use of undefined value";
        return false;
    }
    return true;
}

}  // namespace mir
}  // namespace pyadamas
