// backend/param_pin.cpp —— R36：形参「入口 ABI 寄存器直通」判定
//
// 背景（docs/arch/85-r36-fib.md）：fib 这类自递归双调用函数里，形参 n 会被
// 提升进 callee-saved（%rbx），每次调用付出 push/pop + 形参落位 mov；把它的
// 全部读取都安排在「任何会破坏实参寄存器的指令之前」后，形参可以全程留在
// 入口 ABI 实参寄存器里：不落实参、不参与提升、load.slot 直接读寄存器。
// 实测 fib 循环口径墙钟 −10%。
//
// 判据（纯 IR 结构，不看函数名/基准名）：
//   1. 形参是 int/bool（纯机器整数，无 RC/GC/浮点语义），ABI 位置是整型
//      实参寄存器（非浮点、非栈传递）；
//   2. 该槽全函数只读：没有 StoreSlot / SlotAddr / 运行时直写槽
//      （CallRt DictTryGet）——否则提前读会读到不同值；
//   3. 「入口到该点沿途没有任何会破坏实参寄存器的指令」是必须性分析：
//      白名单之外的指令一律保守当作破坏点（调用族、以及内部会发调用的
//      MakeList/Str/Convert 等）。这样程序点上实参寄存器的值一定还是形参原值；
//   4. 每次 LoadSlot 产生的 vreg 单定义，且它的**全部使用**都在同一个块里、
//      且在该块第一个破坏点之前（保证发射期「整条 load 别名到实参寄存器」
//      或「在破坏点前搬一次 mov」都是安全的）。
//
// 只看 IR 结构 + ABI 分类，不依赖寄存器分配结果。emit_function 在
// assign_slot_regs 之前调用；命中后该槽禁止提升，prologue 不落实参。
// 开关 PYADAMAS_ARG_HOIST（默认开，=0 逐字节回退）与 opt/arg_hoist.cpp
// 的实参纯计算上提是同一个开关：上提把形参读取搬到调用之前，本判定才命中。
#include <charconv>

#include "backend/impl.h"

#include <cstdlib>
#include <unordered_map>
#include <vector>

namespace pyadamas {

namespace {

bool param_pin_on() {
    static const bool on = [] {
        /* R36 收尾：默认改回 opt-in（=1 开）。R36 合并后全量 difftest 出现 27 例
           不一致（127_bound_method 等 O2 输出垃圾值/24_async invalid temp mark），
           二分确认由本开关引入（关闭即 0 不一致）；疑似 hoist 判据未覆盖「槽被
           闭包/取址捕获后经调用被改写」的情形，待修判据后再翻默认。 */
        const char* v = std::getenv("PYADAMAS_ARG_HOIST");
        return (v != nullptr && v[0] == '1' && v[1] == '\0');
    }();
    return on;
}

// 这条指令是否「可能破坏整型 ABI 实参寄存器」：它自己写实参寄存器，或内部
// 会发调用（被调方会破坏）。白名单之外一律返回 true（保守；少命中不误判）。
bool clobbers_arg_regs(const Inst& in, const IRFunction& f) {
    switch (in.op) {
        case IrOp::ConstInt:
        case IrOp::ConstFloat:
        case IrOp::ConstNone:
        case IrOp::ConstStr:
        case IrOp::LoadSlot:
        case IrOp::LoadGlobal:
        case IrOp::Mov:
        case IrOp::GlobalAddr:
        case IrOp::ClassAddr:
        case IrOp::PtrLoad:
        case IrOp::PtrStore:
        case IrOp::FieldLoad:
        case IrOp::FieldStore:
        case IrOp::Branch:
        case IrOp::Jump:
            return false;
        case IrOp::Bin:
            // 字符串/复数运算走运行时；除零/取模/幂可能抛（可能发慢路径调用）。
            if (in.ty && (in.ty->kind == TyKind::Str || in.ty->kind == TyKind::Complex))
                return true;
            return in.bop == BinKind::Div || in.bop == BinKind::Mod ||
                   in.bop == BinKind::FloorDiv || in.bop == BinKind::Pow;
        case IrOp::Un:
            return !(in.ty && (in.ty->kind == TyKind::Int || in.ty->kind == TyKind::Bool ||
                               ir_is_float(in.ty)));
        case IrOp::Cmp: {
            auto scalar = [&](VReg v) {
                TypePtr t = (v != kNoReg && static_cast<size_t>(v) < f.vreg_ty.size())
                                ? f.vreg_ty[static_cast<size_t>(v)]
                                : nullptr;
                return !t || t->kind == TyKind::Int || t->kind == TyKind::Bool ||
                       ir_is_float(t);
            };
            return !(scalar(in.a) && scalar(in.b));
        }
        default:
            return true;
    }
}

}  // namespace

void AsmGen::compute_param_entry_regs(const IRFunction& f) {
    slot_entry_reg_.assign(f.slot_ty.size(), nullptr);
    if (!param_pin_on() || opt_ < 2) return;
    if (gen_ || f.is_generator || f.has_handlers || !f.eh_regions.empty()) return;
    if (f.alt_entry_block != 0) return;
    if (!m_->is_entry && fi_ == m_->entry) return;  // 导入模块入口序言里发 pa_gc_add_roots 调用
    if (tag_.tags_enabled) return;                 // tag 双入口/侧信道会写实参寄存器
    const int ns = static_cast<int>(f.slot_ty.size());
    const int nb = static_cast<int>(f.blocks.size());
    if (ns == 0 || nb == 0 || f.params.empty()) return;

    // ── 1. 块内是否存在「可能破坏实参寄存器」的指令 ──
    std::vector<char> has_clobber(static_cast<size_t>(nb), 0);
    for (int b = 0; b < nb; ++b)
        for (const auto& in : f.blocks[static_cast<size_t>(b)].insts)
            if (clobbers_arg_regs(in, f)) {
                has_clobber[static_cast<size_t>(b)] = 1;
                break;
            }

    // ── 2. 入口到各块「沿途没有破坏点」的必须性分析（AND over preds）──
    std::vector<std::vector<int>> preds(static_cast<size_t>(nb));
    for (int b = 0; b < nb; ++b) {
        const auto& insts = f.blocks[static_cast<size_t>(b)].insts;
        auto add = [&](int t) {
            if (t >= 0 && t < nb) preds[static_cast<size_t>(t)].push_back(b);
        };
        if (insts.empty()) {
            add(b + 1);
            continue;
        }
        const Inst& last = insts.back();
        switch (last.op) {
            case IrOp::Jump: add(last.target); break;
            case IrOp::Branch: add(last.target); add(last.target2); break;
            case IrOp::Return:
            case IrOp::GenYield:
            case IrOp::GenAwait:
            case IrOp::GenRethrow:
            case IrOp::GenDone:
                break;
            default: add(b + 1); break;
        }
    }
    std::vector<char> in(static_cast<size_t>(nb), 0);
    std::vector<char> out(static_cast<size_t>(nb), 0);
    if (nb > 0) in[0] = 1;
    bool changed = true;
    int guard = 0;
    while (changed && guard++ < 2000) {
        changed = false;
        for (int b = 0; b < nb; ++b) {
            char nin;
            if (b == 0) {
                nin = 1;
            } else if (preds[static_cast<size_t>(b)].empty()) {
                nin = 0;  // 不可达块：保守当作已破坏
            } else {
                nin = 1;
                for (int p : preds[static_cast<size_t>(b)])
                    if (!out[static_cast<size_t>(p)]) { nin = 0; break; }
            }
            const char nout = nin && !has_clobber[static_cast<size_t>(b)];
            if (nin != in[static_cast<size_t>(b)] || nout != out[static_cast<size_t>(b)]) {
                in[static_cast<size_t>(b)] = nin;
                out[static_cast<size_t>(b)] = nout;
                changed = true;
            }
        }
    }

    // ── 3. 只读性：写过的槽 / 取过地址 / 运行时直写的一律出局 ──
    std::vector<char> written(static_cast<size_t>(ns), 0);
    for (const auto& b : f.blocks)
        for (const auto& x : b.insts) {
            if (x.idx < 0 || x.idx >= ns) continue;
            if (x.op == IrOp::StoreSlot || x.op == IrOp::SlotAddr ||
                (x.op == IrOp::CallRt &&
                 x.imm == static_cast<int64_t>(RtFn::DictTryGet)))
                written[static_cast<size_t>(x.idx)] = 1;
        }

    // vreg 定义次数（多重定义的 vreg 不能别名）。
    std::vector<int> def_cnt(f.vreg_ty.size(), 0);
    for (const auto& b : f.blocks)
        for (const auto& x : b.insts)
            if (x.dst != kNoReg && static_cast<size_t>(x.dst) < def_cnt.size())
                ++def_cnt[static_cast<size_t>(x.dst)];

    std::vector<TypePtr> ptypes;
    ptypes.reserve(f.params.size());
    for (const auto& p : f.params) ptypes.push_back(p.ty);
    const auto locs = classify(ptypes);

    for (size_t pi = 0; pi < f.params.size() && pi < locs.size(); ++pi) {
        const IRParam& p = f.params[pi];
        const auto& l = locs[pi];
        const int s = p.slot;
        if (s < 0 || s >= ns || l.fp || l.stack_off >= 0 || l.reg < 0) continue;
        TypePtr ty = p.ty;
        if (!ty || (ty->kind != TyKind::Int && ty->kind != TyKind::Bool)) continue;
        if (s < static_cast<int>(f.slot_unknown.size()) && f.slot_unknown[static_cast<size_t>(s)])
            continue;
        if (written[static_cast<size_t>(s)]) continue;

        // 收集该槽的全部 load：位置、所在块第一个破坏点、dst vreg。
        struct LoadRec {
            int blk = 0;
            int limit = -1;  // 块内第一个破坏点位置；-1 = 本块无破坏点
            bool ok = true;
        };
        std::vector<LoadRec> recs;
        std::unordered_map<VReg, std::vector<int>> users;
        bool ok = true;
        for (int b = 0; b < nb && ok; ++b) {
            int first_clob = -1;
            int pos = 0;
            for (const auto& x : f.blocks[static_cast<size_t>(b)].insts) {
                if (first_clob < 0 && clobbers_arg_regs(x, f)) first_clob = pos;
                if (x.op == IrOp::LoadSlot && x.idx == s) {
                    if (!in[static_cast<size_t>(b)]) { ok = false; break; }
                    if (first_clob >= 0 && pos >= first_clob) { ok = false; break; }
                    const VReg d = x.dst;
                    if (d == kNoReg || static_cast<size_t>(d) >= def_cnt.size() ||
                        def_cnt[static_cast<size_t>(d)] != 1) {
                        ok = false;
                        break;
                    }
                    const int ri = static_cast<int>(recs.size());
                    recs.push_back(LoadRec{b, first_clob, true});
                    users[d].push_back(ri);
                }
                ++pos;
            }
        }
        if (!ok || recs.empty()) continue;
        // 每个 load 的 dst vreg：全部使用必须同块、且在块内第一个破坏点之前。
        for (int b = 0; b < nb && ok; ++b) {
            const int limit_blk = b;
            int pos = 0;
            for (const auto& x : f.blocks[static_cast<size_t>(b)].insts) {
                auto touch = [&](VReg v) {
                    if (!ok || v == kNoReg) return;
                    auto it = users.find(v);
                    if (it == users.end()) return;
                    for (int ri : it->second) {
                        const LoadRec& r = recs[static_cast<size_t>(ri)];
                        if (r.blk != limit_blk || (r.limit >= 0 && pos >= r.limit))
                            recs[static_cast<size_t>(ri)].ok = false;
                    }
                };
                touch(x.a);
                touch(x.b);
                touch(x.c);
                for (VReg v : x.args) touch(v);
                ++pos;
            }
        }
        for (const auto& r : recs)
            if (!r.ok) { ok = false; break; }
        if (!ok) continue;
        slot_entry_reg_[static_cast<size_t>(s)] = arg_reg_i(l.reg);
    }
}

}  // namespace pyadamas
