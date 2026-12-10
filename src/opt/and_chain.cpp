// opt/and_chain.cpp —— 短路 and 链的急切求值融合（R32，opt-in：PYADAMAS_AND_FUSE=1 开）
//
// 问题（R25/R31 nqueens 画像）：Python 的 if a == 0 and b == 0 and c == 0:
// 被降级成「比较 → 分支 → 比较 → 分支 → 比较 → 分支」的链。每个比较分支都是
// 数据相关的，在 nqueens 里三个分支各以 30%/41%/41% 的概率误预测（callgrind：
// 检查行占全程序误预测 4.90M/5.84M = 83.85%），墙钟被杀掉一半。
//
// 变换：把链上所有「只依赖纯且不抛指令」的条件急切求值、OR 合并成一个值，
// 只留一个分支。条件形态限定为 x == 0（x 是 int 类 vreg）：把 x1..xk 用
// bit-or 串起来后与 0 比较，语义恰好是 x1==0 && x2==0 && ...（x 是 0/非 0
// 的整数值，OR 结果非 0 ⇔ 至少一个非 0）。代价是链上后置条件的 load 变成
// 无条件执行；安全性由「可提前求值」判据保证（纯 + opt_may_raise 为假，
// 即 unchecked 下标读 / 局部槽读 / 算术，不会抛、无副作用）。
//
// 判据（全部满足才变换；任一条不满足保持原 CFG，产物逐字节不变）：
//   1. 头块以 Branch 结尾，条件 %c0 定义为 cmp.eq (x0, 0)，x0 是 int 类；
//   2. 真边指向的块 T1 是「测试块」：恰好 1 个前驱、除终止符外全部可提前求值、
//      终止符 Branch 条件为 cmp.eq (xi, 0)、假边与头块假边同一个块 F；
//   3. 沿真边走到第一个非测试块 = body，body 必须恰好 1 个前驱（保证头块
//      支配 body，被搬动的定义在 body 里仍合法）；链长 <= 6；
//   4. 被搬动指令的 dst 的全部使用点必须落在「链块自身 ∪ body」里（不许被
//      F 或链外块使用 —— 头块不保证支配 F）；
//   5. 带异常 handler / 生成器的函数整段不做（CFG 与 landing pad 复杂）。
//
// 结论（R32 实测，见 docs/arch/77-r32-nqueens-and-fuse.md）：**默认关**。
// 只做「合并分支」不做配套的仿射下标强度削减时，nqueens 误预测从 5.84M
// 降到 1.84M，但循环体每轮 10.8 → 21 条指令（急切下标计算 + OR 中间值
// 落栈），Ir 171M → 约 272M，墙钟 73.1 → 93-98ms（+28~34%）。墙钟收益的
// 充分条件是同时把 data[row+c] / data[row-c+n] 的地址计算降成
// 「基址+固定步长指针」（手写 asm 版：73.29 → 34.56ms，−52.8%）。
// 开关保留为实验基础设施，等强度削减落地后再默认开。
//
// 不变式：被搬动指令与头块原有指令之间没有 store/调用，因此把 load 提前到
// 分支之前不改变内存访问的相对顺序；条件链内无副作用，提前求值不可观测。
#include "opt/detail.h"

#include <algorithm>
#include <unordered_map>
#include <unordered_set>
#include <vector>

namespace pyadamas {
namespace optdetail {
namespace {

bool and_fuse_on() {
    static const bool on = [] {
        const char* v = std::getenv("PYADAMAS_AND_FUSE");
        return v && v[0] == '1' && v[1] == '\0';
    }();
    return on;
}

VReg alloc_and_vreg(IRFunction& fn, TypePtr ty) {
    VReg v = static_cast<VReg>(fn.vreg_ty.size());
    fn.vreg_ty.push_back(std::move(ty));
    if (fn.vreg_nonneg.size() < fn.vreg_ty.size()) fn.vreg_nonneg.push_back(0);
    return v;
}

// 可以提前到分支之前求值的指令白名单。
//
// 关键教训（R32 difftest 39_match_advanced 抓到）：Short-circuit 链的前置条件
// 经常是后置 load 的**空指针守卫**（例如 if xs and xs[0] == 0: 的 and 链里，
// 后一条 FieldLoad 只在 xs 非空时执行）。把这类「可能空指针解引用」的指令
// 提前会段错误/错值，而 opt_may_raise 不把 FieldLoad 当可能抛（正常路径上
// 它由别的守卫保护）。因此只放行：
//   - 不触内存的算术/常量/槽读/比较；
//   - unchecked 下标装载**且基址已是 list_data_ptr 提升后的裸 data 指针**
//     （raw_data_base：其边界证明保证 len>0 ⇒ data 非空；普通 IndexLoad /
//     IndexLoadUnchecked 的基址可能是空 list 对象，不放行）。
// FieldLoad / PtrLoad / Len / LoadGlobal / LoadExtern 一律不动（保守；nqueens
// 形态用不到，未来要用必须补「基址非空」证明）。
bool inst_speculatable(const Inst& in, const IRFunction& fn) {
    switch (in.op) {
        case IrOp::ConstInt:
        case IrOp::ConstFloat:
        case IrOp::ConstNone:
        case IrOp::ConstBig:
        case IrOp::ConstStr:
        case IrOp::FuncAddr:
        case IrOp::FuncCode:
        case IrOp::Mov:
        case IrOp::LoadSlot:
        case IrOp::Un:
        case IrOp::Cmp:
        case IrOp::Bin:
            break;
        case IrOp::IndexLoadUnchecked:
            if (!in.raw_data_base) return false;
            break;
        case IrOp::Convert:
            if (opt_may_raise(in, &fn)) return false;
            break;
        default:
            return false;
    }
    return inst_is_pure(in) && !opt_may_raise(in, &fn);
}

using DefMap = std::unordered_map<VReg, const Inst*>;

void collect_defs(const IRFunction& fn, DefMap& def) {
    for (const Block& b : fn.blocks)
        for (const Inst& in : b.insts)
            if (in.dst != kNoReg) def[in.dst] = &in;
}

// cmp.eq (x, 0) 里的 x；不是该形态（或 x 不是 int 类）返回 kNoReg。
VReg eq_zero_value(const IRFunction& fn, VReg cond, const DefMap& def) {
    auto it = def.find(cond);
    if (it == def.end()) return kNoReg;
    const Inst& c = *it->second;
    if (c.op != IrOp::Cmp || c.cop != CmpKind::Eq) return kNoReg;
    auto is_zero = [&](VReg v) {
        auto d = def.find(v);
        return d != def.end() && d->second->op == IrOp::ConstInt && d->second->imm == 0;
    };
    VReg x = kNoReg;
    if (is_zero(c.b)) x = c.a;
    else if (is_zero(c.a)) x = c.b;
    if (x == kNoReg || static_cast<size_t>(x) >= fn.vreg_ty.size()) return kNoReg;
    TypePtr t = fn.vreg_ty[x];
    if (t && (t->kind == TyKind::None || t->kind == TyKind::Optional)) return kNoReg;
    if (t && !ir_is_int_like(t)) return kNoReg;
    return x;
}

struct Chain {
    int head = -1;
    int body = -1;
    int else_blk = -1;
    std::vector<int> tests;
    std::vector<VReg> vals;
    TypePtr cond_ty;  // 原分支条件（bool）的类型，给新 cmp 用
};

bool try_match(const IRFunction& fn, int bi, const DefMap& def,
               const std::vector<int>& npred, Chain* out) {
    const Block& hb = fn.blocks[static_cast<size_t>(bi)];
    if (hb.insts.size() < 2) return false;
    const Inst& t0 = hb.insts.back();
    if (t0.op != IrOp::Branch) return false;
    const VReg v0 = eq_zero_value(fn, t0.a, def);
    if (v0 == kNoReg) return false;
    const int els = t0.target2;
    int t = t0.target;
    if (els < 0 || t < 0 || t >= static_cast<int>(fn.blocks.size()) || t == els) return false;
    out->head = bi;
    out->else_blk = els;
    out->tests.clear();
    out->vals.assign(1, v0);
    auto cit = def.find(t0.a);
    out->cond_ty = cit != def.end() ? cit->second->ty : nullptr;
    if (!out->cond_ty && static_cast<size_t>(t0.a) < fn.vreg_ty.size())
        out->cond_ty = fn.vreg_ty[static_cast<size_t>(t0.a)];
    std::vector<char> seen(fn.blocks.size(), 0);
    seen[static_cast<size_t>(bi)] = 1;
    for (int depth = 0; depth < 6; ++depth) {
        const size_t ti = static_cast<size_t>(t);
        if (seen[ti]) return false;
        seen[ti] = 1;
        const Block& tb = fn.blocks[ti];
        if (npred[ti] != 1) break;
        if (tb.insts.size() < 2 || tb.insts.back().op != IrOp::Branch) break;
        const Inst& term = tb.insts.back();
        if (term.target2 != els) break;
        const VReg cv = eq_zero_value(fn, term.a, def);
        if (cv == kNoReg) break;
        bool ok = true;
        for (size_t i = 0; i + 1 < tb.insts.size(); ++i)
            if (!inst_speculatable(tb.insts[i], fn)) { ok = false; break; }
        if (!ok) break;
        out->tests.push_back(t);
        out->vals.push_back(cv);
        const int nt = term.target;
        if (nt < 0 || nt >= static_cast<int>(fn.blocks.size()) || nt == els) {
            out->tests.clear();
            return false;
        }
        t = nt;
    }
    if (out->tests.empty()) return false;
    out->body = t;
    if (out->body == els) return false;
    if (npred[static_cast<size_t>(out->body)] != 1) return false;
    return true;
}

// 被搬动的 dst 是否只被「链块自身 ∪ body」使用（否则头块不保证支配使用点）。
bool moved_uses_ok(const IRFunction& fn, const Chain& c) {
    std::unordered_set<VReg> moved;
    for (int ti : c.tests) {
        const Block& tb = fn.blocks[static_cast<size_t>(ti)];
        for (size_t i = 0; i + 1 < tb.insts.size(); ++i)
            if (tb.insts[i].dst != kNoReg) moved.insert(tb.insts[i].dst);
    }
    if (moved.empty()) return true;
    auto is_chain_block = [&](int bi) {
        if (bi == c.body) return true;
        return std::find(c.tests.begin(), c.tests.end(), bi) != c.tests.end();
    };
    for (int bi = 0; bi < static_cast<int>(fn.blocks.size()); ++bi) {
        const bool allowed = is_chain_block(bi);
        for (const Inst& in : fn.blocks[static_cast<size_t>(bi)].insts) {
            auto check = [&](VReg r) {
                if (r == kNoReg || !moved.count(r)) return true;
                return allowed;
            };
            if (!check(in.a) || !check(in.b) || !check(in.c)) return false;
            for (VReg r : in.args)
                if (!check(r)) return false;
        }
    }
    return true;
}

void apply_chain(IRFunction& fn, const Chain& c) {
    std::vector<Inst> moved;
    for (int ti : c.tests) {
        Block& tb = fn.blocks[static_cast<size_t>(ti)];
        for (size_t i = 0; i + 1 < tb.insts.size(); ++i)
            moved.push_back(std::move(tb.insts[i]));
        const int32_t line = tb.insts.empty() ? 0 : tb.insts.back().line;
        tb.insts.clear();
        Inst j;
        j.op = IrOp::Jump;
        j.target = c.else_blk;
        j.line = line;
        tb.insts.push_back(std::move(j));
    }
    Block& hb = fn.blocks[static_cast<size_t>(c.head)];
    Inst term = std::move(hb.insts.back());
    hb.insts.pop_back();
    for (Inst& m : moved) hb.insts.push_back(std::move(m));
    TypePtr it = fn.vreg_ty[static_cast<size_t>(c.vals[0])];
    VReg acc = c.vals[0];
    for (size_t i = 1; i < c.vals.size(); ++i) {
        const VReg nv = alloc_and_vreg(fn, it);
        Inst ori;
        ori.op = IrOp::Bin;
        ori.bop = BinKind::BitOr;
        ori.dst = nv;
        ori.a = acc;
        ori.b = c.vals[i];
        ori.ty = it;
        hb.insts.push_back(std::move(ori));
        acc = nv;
    }
    VReg zero = kNoReg;
    for (const Inst& in : hb.insts)
        if (in.op == IrOp::ConstInt && in.imm == 0 && in.dst != kNoReg) { zero = in.dst; break; }
    if (zero == kNoReg) {
        zero = alloc_and_vreg(fn, t_int());
        Inst zi;
        zi.op = IrOp::ConstInt;
        zi.imm = 0;
        zi.dst = zero;
        zi.ty = t_int();
        hb.insts.push_back(std::move(zi));
    }
    const VReg cv = alloc_and_vreg(fn, c.cond_ty);
    Inst ci;
    ci.op = IrOp::Cmp;
    ci.cop = CmpKind::Eq;
    ci.dst = cv;
    ci.a = acc;
    ci.b = zero;
    ci.ty = c.cond_ty;
    hb.insts.push_back(std::move(ci));
    term.a = cv;
    hb.insts.push_back(std::move(term));
}

// 删不可达块（本遍之后链块只剩 jump F，无前驱）。块 id 不变，只重排下标。
void prune_blocks(IRFunction& fn) {
    const size_t nb = fn.blocks.size();
    std::vector<char> reach(nb, 0);
    std::vector<int> work{0};
    reach[0] = 1;
    while (!work.empty()) {
        const int bi = work.back();
        work.pop_back();
        const auto& insts = fn.blocks[static_cast<size_t>(bi)].insts;
        if (insts.empty()) continue;
        const Inst& last = insts.back();
        auto visit = [&](int t) {
            if (t >= 0 && t < static_cast<int>(nb) && !reach[static_cast<size_t>(t)]) {
                reach[static_cast<size_t>(t)] = 1;
                work.push_back(t);
            }
        };
        if (last.op == IrOp::Jump) visit(last.target);
        else if (last.op == IrOp::Branch) { visit(last.target); visit(last.target2); }
    }
    if (std::all_of(reach.begin(), reach.end(), [](char v) { return v != 0; })) return;
    std::vector<int> remap(nb, -1);
    std::vector<Block> kept;
    for (size_t i = 0; i < nb; ++i) {
        if (!reach[i]) continue;
        remap[i] = static_cast<int>(kept.size());
        kept.push_back(std::move(fn.blocks[i]));
    }
    fn.blocks = std::move(kept);
    for (auto& b : fn.blocks)
        for (auto& in : b.insts) {
            if (in.target >= 0 && in.target < static_cast<int>(nb))
                in.target = remap[static_cast<size_t>(in.target)];
            if (in.target2 >= 0 && in.target2 < static_cast<int>(nb))
                in.target2 = remap[static_cast<size_t>(in.target2)];
        }
}

}  // namespace

bool and_chain_function(IRFunction& fn) {
    if (!and_fuse_on()) return false;
    if (fn.blocks.size() < 3 || fn.vreg_ty.empty()) return false;
    if (fn.is_generator || fn.has_handlers) return false;
    for (const Block& b : fn.blocks)
        for (const Inst& in : b.insts)
            if (in.op == IrOp::EhBegin || in.op == IrOp::EhEnd || in.op == IrOp::EhLandingPad)
                return false;
    bool changed = false;
    for (int round = 0; round < 64; ++round) {
        DefMap defs;
        collect_defs(fn, defs);
        const int nb = static_cast<int>(fn.blocks.size());
        std::vector<int> npred(static_cast<size_t>(nb), 0);
        for (const Block& b : fn.blocks) {
            if (b.insts.empty()) continue;
            const Inst& last = b.insts.back();
            auto add = [&](int t) {
                if (t >= 0 && t < nb) ++npred[static_cast<size_t>(t)];
            };
            if (last.op == IrOp::Jump) add(last.target);
            else if (last.op == IrOp::Branch) { add(last.target); add(last.target2); }
        }
        bool did = false;
        for (int bi = 0; bi < nb && !did; ++bi) {
            Chain c;
            if (!try_match(fn, bi, defs, npred, &c)) continue;
            if (!moved_uses_ok(fn, c)) continue;
            apply_chain(fn, c);
            did = true;
        }
        if (!did) break;
        prune_blocks(fn);
        fn.rebuild_use_def();
        changed = true;
    }
    return changed;
}

}  // namespace optdetail
}  // namespace pyadamas
