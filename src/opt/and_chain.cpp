// opt/and_chain.cpp —— 短路 and 链的急切求值融合（R32 引入，R33 起默认开：PYADAMAS_AND_FUSE=0 回退）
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
// 结论（R33 实测，见 docs/arch/79-r33-affine-ptr.md）：**默认开**。
// R32 把本 pass 默认关掉的依据有两处问题，R33 都已定位并修掉：
//   1. R32 的 apply_chain 漏了 `term.target = body`：合并后的唯一分支真边
//      仍指向链上第一个测试块（变换后它只剩 jump else），链的真分支体因此
//      不可达、被 prune 删掉。nqueens 的 ILV 守卫链被这样打死后，实际跑的是
//      fallback（带边界检查）循环 —— R32 测到的 +28~34% 是 fallback 的代价，
//      不是合并形态的代价；那个 21 条/轮的循环只存在于未被调用的克隆里。
//   2. 缺配套的两块通用优化（R33 落地）：opt/affine_ptr.cpp 的仿射下标强度
//      削减（data[iv±C] → 派生指针）与后端 LOAD_BIN_MEM（装载→Bin 内存操作数）。
// 三块合起来 nqueens：循环 10 条/轮、墙钟 73.2→39.6ms（−45.9%）、pin
// 1.138→0.612、Bcm 5.84M→1.84M（−68.5%）；代价是 91.7% 的失败迭代上多读两个
// 数组（Ir +12.2%），端到端墙钟仍是大幅正收益。
// 另外：链块指令搬进头块时按「搬一块测试块 → 立刻发它的 OR」交错（保证每个
// load 紧邻消费它的 Bin，后端才能做内存操作数融合），并跳过随后失效的旧 cmp。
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
        return !(v != nullptr && v[0] == '0' && v[1] == '\0');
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

// 被搬到头块的指令（跳过随后失效的旧比较）。
void apply_chain(IRFunction& fn, const Chain& c,
                 const std::unordered_map<VReg, int>& uses) {
    std::vector<std::vector<Inst>> moved(c.tests.size());
    for (size_t k = 0; k < c.tests.size(); ++k) {
        Block& tb = fn.blocks[static_cast<size_t>(c.tests[k])];
        const VReg tc = tb.insts.back().a;  // 该测试块的旧分支条件
        for (size_t i = 0; i + 1 < tb.insts.size(); ++i) {
            // 旧比较只为旧分支服务（单次使用）→ 不搬，否则会挡在新
            // 「load → OR」相邻对之间，让后端的装载→内存操作数融合失配。
            if (tb.insts[i].dst == tc && tb.insts[i].op == IrOp::Cmp &&
                uses.count(tc) && uses.at(tc) == 1)
                continue;
            moved[k].push_back(std::move(tb.insts[i]));
        }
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
    TypePtr it = fn.vreg_ty[static_cast<size_t>(c.vals[0])];
    VReg acc = c.vals[0];
    // 按链的顺序「搬一块测试块的指令 + 立刻发出它的 OR」：这样每个条件
    // 值的生产者（load）紧邻消费者（OR），后端才能把元素装载折成内存操作数
    //（R33：nqueens 热路径 3 条 load 全部并进 orq 的内存操作数）。
    for (size_t k = 0; k < c.tests.size(); ++k) {
        for (Inst& m : moved[k]) hb.insts.push_back(std::move(m));
        const VReg nv = alloc_and_vreg(fn, it);
        Inst ori;
        ori.op = IrOp::Bin;
        ori.bop = BinKind::BitOr;
        ori.dst = nv;
        ori.a = acc;
        ori.b = c.vals[k + 1];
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
    // R33 修正：原真边指向链上第一个测试块（变换后它只剩 jump else）。合并后
    // 的唯一分支必须直接指向 body —— R32 漏了这一步，body 整块因此不可达、
    // 被 prune 删掉（and 链的真分支体被静默丢弃，opt-in 路径的语义是错的）。
    term.target = c.body;
    term.target2 = c.else_blk;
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
        // vreg 使用次数：apply_chain 用它判断旧比较是否随旧分支一起失效。
        std::unordered_map<VReg, int> uses;
        for (const Block& b : fn.blocks)
            for (const Inst& in : b.insts) {
                auto add = [&](VReg r) {
                    if (r != kNoReg) ++uses[r];
                };
                add(in.a);
                add(in.b);
                add(in.c);
                for (VReg r : in.args) add(r);
            }
        bool did = false;
        for (int bi = 0; bi < nb && !did; ++bi) {
            Chain c;
            if (!try_match(fn, bi, defs, npred, &c)) continue;
            if (!moved_uses_ok(fn, c)) continue;
            apply_chain(fn, c, uses);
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
