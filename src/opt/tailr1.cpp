// opt/tailr1.cpp —— INLINE_OPT P4（R54）：尾递归模加法（tail recursion modulo
// addition，TRMA）。判据/变换/层数语义见下方长注释与 docs/arch/117。
//
// 与 self_unroll（inline.cpp 的 P3）的关系：P3 只复制调用点，两个递归调用都还是
// 真调用；本遍做算法级变形。放在 PASS-ORDER #4（inline#2 之后、self_unroll 之前）。
// PYADAMAS_TAILR1 门控、默认 0=关 —— R54 实测 fib 上判负（pa 的调用开销低于
// 累加器循环开销，见 docs/arch/117），默认路径产物逐字节回退。
#include "opt/detail.h"

#include <cstdio>
#include <cstdlib>
#include <functional>
#include <unordered_map>
#include <utility>
#include <vector>

namespace pyadamas {
namespace optdetail {

// ─────────────────────────────────────────────────────────────────────────────
// INLINE_OPT P4（R54）：尾递归模加法（tail recursion modulo addition，TRMA）。
//
// 动机：g++ 15.2 -O2 的 tailr1 把 `fib(n-1)+fib(n-2)` 变成「单递归 + 累加器
// 循环」；fib 基准上 C++ 的条件误预测只有 pa 的一半（R52 归因）。pa 的
// self_unroll 只是复制调用点，两个递归调用都还是真调用，所以补一个算法级
// 变换：把「加法树上的一支自递归」折成累加器循环里的迭代。
//
// 判据（全结构，不认函数名/基准名）：
//  * 纯标量自递归：单 int 形参、int 返回；无捕获/handler/生成器/EH 区域；
//    全部槽 int；函数恰好 3 块（入口条件块 → {递归块, 基例块}，两块各以
//    Return 结束），指令数 <=64；函数体内不允许任何 StoreSlot/SlotAddr ——
//    只接纯表达式形状（fib 形态没有临时槽），避免多个逻辑递归层共享槽
//    引入的写后读歧义；
//  * 指令白名单：纯算术（Add/Sub/Mul/位运算）+ 槽读 + 常量 + 全局读 + Mov/
//    Convert（int/bool 之间）；任何可能抛异常的指令（Div/Mod/Pow、浮点转换、
//    容器/调用/运行时调用）整函数拒绝 —— 重排与延迟执行会改变异常时序；
//  * 入口条件必须是「参数槽 < / <= 常量 K」且真边去基例块：沿 k 递减一定
//    落到基例、不会跳过（k>=1，K 离 INT64 两端各留半区防 n-k 溢出）；
//  * 递归块恰好 2 个自调用（call.direct 到自身），两个返回值都只用于返回值
//    的加法树（Bin.Add 组成的树，Mov 透明）；尾调用结果在函数里只被用一次；
//  * 其中一个自调用的实参 = `参数槽 - k`（k 为正整数常量）→ 「尾模」调用；
//    两个都满足时取 k 大的（循环次数少）。
//
// 变换：f(n) = A(n) + f(n-k)（A(n) = 递归块其余部分，含另一个自调用）→
//   f(n): acc = 0
//         loop: if n < K: return acc + base(n)
//               A(n) 照原样算（含另一个自调用）；加法树里的 f(n-k) 换成 acc
//               acc = A(n) + acc; n = n - k; goto loop
// int64 加法回绕下加法满足结合/交换律（docs/language.md「整数宽度、溢出与位
// 运算」：溢出回绕），故重排后结果逐位相同；白名单保证函数不可能抛 Python
// 异常，异常时序无差。唯一可观测差异是栈深度（一次调用覆盖 ~n/k 层逻辑
// 递归），与 self_unroll 同类（见 docs/arch/112 §2.1）。
//
// levels >= 2：在变换后的唯一自调用点上把整个函数体再内联 levels-1 层（循环
// 套循环、调用数继续下降）。g++ 的「tailr1 + 递归内联」是同一方向；R54 的
// 层级 A/B 与默认值见 docs/arch/117 与 opt.cpp 的 tailr1_levels()。
namespace {

bool trma_int(const TypePtr& t) { return t && t->kind == TyKind::Int; }

bool trma_scalar(const TypePtr& t) {
    return t && (t->kind == TyKind::Int || t->kind == TyKind::Bool);
}

// 沿 Mov 链解析到真正的定义值（深度受限，防御环/坏 IR）。
VReg trma_resolve(const std::unordered_map<VReg, std::pair<int, int>>& def,
                  const IRFunction& fn, VReg r) {
    for (int depth = 0; depth < 8 && r != kNoReg; ++depth) {
        auto it = def.find(r);
        if (it == def.end()) return r;
        const Inst& in = fn.blocks[static_cast<size_t>(it->second.first)]
                             .insts[static_cast<size_t>(it->second.second)];
        if (in.op != IrOp::Mov) return r;
        r = in.a;
    }
    return r;
}

// 变换前整函数的指令白名单：任何可能抛异常的指令都拒绝（重排/延迟会改异常
// 时序）。返回 false = 整个函数不动。
bool trma_inst_ok(const Inst& in, const IRFunction& fn) {
    switch (in.op) {
        case IrOp::LoadSlot: case IrOp::ConstInt:
        case IrOp::Bin: case IrOp::Un: case IrOp::Cmp: case IrOp::Convert:
        case IrOp::Mov: case IrOp::LoadGlobal: case IrOp::FuncAddr:
        case IrOp::CallDirect:  // 只允许自调用：下面单独校验 idx==fi、恰好 2 个
        case IrOp::Branch: case IrOp::Jump: case IrOp::Return:
            break;
        default:
            return false;
    }
    if (in.op == IrOp::Bin) {
        switch (in.bop) {
            case BinKind::Add: case BinKind::Sub: case BinKind::Mul:
            case BinKind::BitAnd: case BinKind::BitOr: case BinKind::BitXor:
            case BinKind::Shl: case BinKind::Shr:
                break;
            default:  // Div/FloorDiv/Mod/Pow 可能抛 ZeroDivisionError
                return false;
        }
    }
    if (in.op == IrOp::Convert) {
        if (!trma_scalar(in.ty)) return false;
        const TypePtr from = in.a < static_cast<VReg>(fn.vreg_ty.size())
                                 ? fn.vreg_ty[in.a]
                                 : TypePtr();
        if (!trma_scalar(from)) return false;  // float->int 可能抛 ValueError/OverflowError
    }
    return true;
}

}  // namespace

bool tailr1_function(IRFunction& fn, int fi, int levels) {
    if (levels < 1) return false;
    // ── 函数级判据：纯标量、单参数、无异常面 ─────────────────────────────
    if (fn.is_generator || fn.env_slot >= 0 || fn.has_handlers || !fn.eh_regions.empty())
        return false;
    if (fn.params.size() != 1 || !trma_int(fn.ret) || !trma_int(fn.params[0].ty))
        return false;
    const int pslot = fn.params[0].slot;
    if (pslot < 0 || pslot >= static_cast<int>(fn.slot_ty.size())) return false;
    for (const auto& t : fn.slot_ty)
        if (!trma_int(t)) return false;
    // 只校验「被指令引用到的」vreg：DCE 后 vreg_ty 里可能残留已删指令的类型洞
    //（nullptr/unknown），它们不影响生成码，不能据此整函数拒绝。
    std::vector<char> vused(fn.vreg_ty.size(), 0);
    for (const auto& b : fn.blocks)
        for (const auto& in : b.insts) {
            auto mark = [&](VReg r) {
                if (r != kNoReg && r < vused.size()) vused[static_cast<size_t>(r)] = 1;
            };
            mark(in.dst);
            mark(in.a);
            mark(in.b);
            mark(in.c);
            for (VReg r : in.args) mark(r);
        }
    for (size_t v = 0; v < fn.vreg_ty.size(); ++v)
        if (vused[v] && !trma_scalar(fn.vreg_ty[v])) return false;
    if (fn.blocks.size() != 3) return false;
    int ninst = 0;
    for (const auto& b : fn.blocks) {
        if (b.cold || b.insts.empty()) return false;
        ninst += static_cast<int>(b.insts.size());
    }
    if (ninst > 64) return false;
    // ── vreg 唯一定义表 + 指令白名单 ─────────────────────────────────────
    std::unordered_map<VReg, std::pair<int, int>> def;
    for (int b = 0; b < 3; ++b)
        for (int i = 0; i < static_cast<int>(fn.blocks[static_cast<size_t>(b)].insts.size());
             ++i) {
            const Inst& in = fn.blocks[static_cast<size_t>(b)].insts[static_cast<size_t>(i)];
            if (!trma_inst_ok(in, fn)) return false;
            if (in.op == IrOp::StoreSlot || in.op == IrOp::SlotAddr) return false;
            if (in.dst == kNoReg) continue;
            if (!def.emplace(in.dst, std::make_pair(b, i)).second) return false;
        }
    auto inst_at = [&](const std::pair<int, int>& p) -> const Inst& {
        return fn.blocks[static_cast<size_t>(p.first)].insts[static_cast<size_t>(p.second)];
    };
    auto resolve = [&](VReg r) { return trma_resolve(def, fn, r); };
    // ── 入口块：branch 真边=基例、假边=递归块；条件 = 参数槽 < / <= 常量 ──
    const Inst& entry_br = fn.blocks[0].insts.back();
    if (entry_br.op != IrOp::Branch) return false;
    const int base = entry_br.target;
    const int body = entry_br.target2;
    if (base < 1 || base > 2 || body < 1 || body > 2 || base == body) return false;
    auto cit = def.find(resolve(entry_br.a));
    if (cit == def.end()) return false;
    const Inst& entry_cmp = inst_at(cit->second);
    if (entry_cmp.op != IrOp::Cmp ||
        (entry_cmp.cop != CmpKind::Lt && entry_cmp.cop != CmpKind::Le))
        return false;
    auto lit = def.find(resolve(entry_cmp.a));
    auto kit = def.find(resolve(entry_cmp.b));
    if (lit == def.end() || kit == def.end()) return false;
    const Inst& nload = inst_at(lit->second);
    const Inst& kc = inst_at(kit->second);
    if (nload.op != IrOp::LoadSlot || nload.idx != pslot) return false;
    if (kc.op != IrOp::ConstInt) return false;
    if (kc.imm < INT64_MIN / 2 || kc.imm > INT64_MAX / 2) return false;
    // 两块都以 Return 结束（3 块 + 入口 branch 保证只有这些边）。
    for (const auto& in : fn.blocks[0].insts)
        if (in.op == IrOp::CallDirect) return false;  // 入口块只允许条件检查
    if (fn.blocks[static_cast<size_t>(body)].insts.back().op != IrOp::Return) return false;
    if (fn.blocks[static_cast<size_t>(base)].insts.back().op != IrOp::Return) return false;
    // ── 递归块：恰好 2 个自调用 ─────────────────────────────────────────
    std::vector<std::pair<int, int>> calls;
    for (int i = 0; i < static_cast<int>(fn.blocks[static_cast<size_t>(body)].insts.size());
         ++i) {
        const Inst& in = fn.blocks[static_cast<size_t>(body)].insts[static_cast<size_t>(i)];
        if (in.op != IrOp::CallDirect) continue;
        if (in.idx != fi) return false;  // 白名单已拒绝其它调用，这里只做保险
        if (in.dst == kNoReg || in.args.size() != fn.params.size()) return false;
        calls.push_back(std::make_pair(body, i));
    }
    if (calls.size() != 2) return false;
    // ── 返回值的加法树：两个自调用结果都必须是叶子 ──────────────────────
    const VReg rv = fn.blocks[static_cast<size_t>(body)].insts.back().a;
    if (rv == kNoReg) return false;
    std::vector<VReg> leaves;
    std::vector<std::pair<int, int>> add_nodes;
    bool tree_ok = true;
    std::function<void(VReg, int)> walk = [&](VReg r, int depth) {
        if (!tree_ok) return;
        if (depth > 24) {
            tree_ok = false;
            return;
        }
        const VReg rr = resolve(r);
        auto it = def.find(rr);
        if (it == def.end()) {
            leaves.push_back(rr);
            return;
        }
        const Inst& in = inst_at(it->second);
        if (in.op == IrOp::Bin && in.bop == BinKind::Add) {
            if (!trma_int(in.ty)) {  // 只认 int 加法（回绕可重排）
                tree_ok = false;
                return;
            }
            add_nodes.push_back(it->second);
            walk(in.a, depth + 1);
            walk(in.b, depth + 1);
            return;
        }
        leaves.push_back(rr);
    };
    walk(rv, 0);
    if (!tree_ok || add_nodes.empty()) return false;
    const VReg call_dst0 = resolve(inst_at(calls[0]).dst);
    const VReg call_dst1 = resolve(inst_at(calls[1]).dst);
    bool has0 = false, has1 = false;
    for (VReg l : leaves) {
        if (l == call_dst0) has0 = true;
        if (l == call_dst1) has1 = true;
    }
    if (!has0 || !has1) return false;
    // ── 使用次数：尾调用结果必须只被加法树用一次 ────────────────────────
    std::unordered_map<VReg, int> uses;
    for (const auto& blk : fn.blocks)
        for (const auto& in : blk.insts) {
            if (in.a != kNoReg) ++uses[resolve(in.a)];
            if (in.b != kNoReg) ++uses[resolve(in.b)];
            if (in.c != kNoReg) ++uses[resolve(in.c)];
            for (VReg r : in.args) ++uses[resolve(r)];
        }
    // ── 找「尾模」调用：实参 = 参数槽 - k ───────────────────────────────
    int64_t kk[2] = {0, 0};
    bool qualifies[2] = {false, false};
    for (int c = 0; c < 2; ++c) {
        const VReg arg = inst_at(calls[c]).args[0];
        auto ar = def.find(resolve(arg));
        if (ar == def.end()) continue;
        const Inst& sub = inst_at(ar->second);
        if (sub.op != IrOp::Bin || sub.bop != BinKind::Sub) continue;
        auto sa = def.find(resolve(sub.a));
        auto sb = def.find(resolve(sub.b));
        if (sa == def.end() || sb == def.end()) continue;
        const Inst& la = inst_at(sa->second);
        const Inst& kb = inst_at(sb->second);
        if (la.op != IrOp::LoadSlot || la.idx != pslot) continue;
        if (kb.op != IrOp::ConstInt) continue;
        if (kb.imm < 1 || kb.imm > (int64_t(1) << 20)) continue;
        qualifies[c] = true;
        kk[c] = kb.imm;
    }
    int tail = -1;
    if (qualifies[0] && qualifies[1])
        tail = kk[0] >= kk[1] ? 0 : 1;
    else if (qualifies[0])
        tail = 0;
    else if (qualifies[1])
        tail = 1;
    if (tail < 0) return false;
    const int64_t step = kk[tail];
    const std::pair<int, int> tail_loc = calls[static_cast<size_t>(tail)];
    const Inst& tail_call = inst_at(tail_loc);
    const VReg tail_dst = resolve(tail_call.dst);
    const VReg tail_arg = tail_call.args[0];
    if (uses[tail_dst] != 1) return false;
    // 尾调用结果的唯一使用点必须在加法树里；替换那个操作数。
    int repl_add_ii = -1;
    bool repl_is_a = true;
    for (const auto& loc : add_nodes) {
        if (loc.first != body) return false;
        const Inst& node = inst_at(loc);
        if (resolve(node.a) == tail_dst) {
            if (repl_add_ii >= 0) return false;
            repl_add_ii = loc.second;
            repl_is_a = true;
        }
        if (resolve(node.b) == tail_dst) {
            if (repl_add_ii >= 0) return false;
            repl_add_ii = loc.second;
            repl_is_a = false;
        }
    }
    if (repl_add_ii < 0) return false;
    // ── 变换 ─────────────────────────────────────────────────────────────
    auto new_int_vreg = [&]() {
        fn.vreg_ty.push_back(t_int());
        return static_cast<VReg>(fn.vreg_ty.size() - 1);
    };
    const int acc_slot = fn.new_slot(t_int());
    const VReg zero = new_int_vreg();
    const VReg acc_body = new_int_vreg();
    const VReg acc_base = new_int_vreg();
    const VReg sum_base = new_int_vreg();
    // 新块序：[0]=preheader、[1]=loop head，旧 body/base 顺次后移（1→2、2→3）。
    const int new_body = body == 1 ? 2 : 3;
    const int new_base = base == 1 ? 2 : 3;
    std::vector<Block> nblk(4);
    nblk[0].name = "trma.pre";
    nblk[1].name = "trma.loop";
    nblk[static_cast<size_t>(new_body)].name = fn.blocks[static_cast<size_t>(body)].name;
    nblk[static_cast<size_t>(new_base)].name = fn.blocks[static_cast<size_t>(base)].name;
    nblk[0].id = fn.blocks[0].id;  // 入口块 id 沿用
    nblk[static_cast<size_t>(new_body)].id = fn.blocks[static_cast<size_t>(body)].id;
    nblk[static_cast<size_t>(new_base)].id = fn.blocks[static_cast<size_t>(base)].id;
    {
        Inst zc;
        zc.op = IrOp::ConstInt;
        zc.imm = 0;
        zc.dst = zero;
        zc.ty = t_int();
        Inst st;
        st.op = IrOp::StoreSlot;
        st.idx = acc_slot;
        st.a = zero;
        Inst jm;
        jm.op = IrOp::Jump;
        jm.target = 1;
        nblk[0].insts.push_back(std::move(zc));
        nblk[0].insts.push_back(std::move(st));
        nblk[0].insts.push_back(std::move(jm));
    }
    // loop head：搬入口块除末条 branch 外的指令，再放重映射后的 branch。
    {
        const auto& src = fn.blocks[0].insts;
        for (size_t i = 0; i + 1 < src.size(); ++i) nblk[1].insts.push_back(src[i]);
        Inst br = src.back();
        br.target = new_base;
        br.target2 = new_body;
        nblk[1].insts.push_back(std::move(br));
    }
    // body：前置 acc 读；删掉尾调用本身；替换加法树里的尾调用结果；末尾
    // 写回 acc、写回参数、跳回 loop head。
    {
        Inst ld;
        ld.op = IrOp::LoadSlot;
        ld.idx = acc_slot;
        ld.dst = acc_body;
        ld.ty = t_int();
        nblk[static_cast<size_t>(new_body)].insts.push_back(std::move(ld));
        const auto& src = fn.blocks[static_cast<size_t>(body)].insts;
        for (int i = 0; i < static_cast<int>(src.size()); ++i) {
            if (i == tail_loc.second) continue;
            Inst in = src[static_cast<size_t>(i)];
            if (i == repl_add_ii) {
                if (repl_is_a)
                    in.a = acc_body;
                else
                    in.b = acc_body;
            }
            if (in.op == IrOp::Return) continue;  // 换成回边
            nblk[static_cast<size_t>(new_body)].insts.push_back(std::move(in));
        }
        Inst stp;
        stp.op = IrOp::StoreSlot;
        stp.idx = pslot;
        stp.a = tail_arg;
        Inst sta;
        sta.op = IrOp::StoreSlot;
        sta.idx = acc_slot;
        sta.a = rv;
        Inst jm;
        jm.op = IrOp::Jump;
        jm.target = 1;
        nblk[static_cast<size_t>(new_body)].insts.push_back(std::move(stp));
        nblk[static_cast<size_t>(new_body)].insts.push_back(std::move(sta));
        nblk[static_cast<size_t>(new_body)].insts.push_back(std::move(jm));
    }
    // base：返回前把 acc 加上基例值。
    {
        const auto& src = fn.blocks[static_cast<size_t>(base)].insts;
        for (size_t i = 0; i + 1 < src.size(); ++i)
            nblk[static_cast<size_t>(new_base)].insts.push_back(src[i]);
        const Inst& ret = src.back();
        if (ret.a == kNoReg) return false;
        if (!trma_int(ret.a < static_cast<VReg>(fn.vreg_ty.size())
                          ? fn.vreg_ty[ret.a]
                          : TypePtr()))
            return false;  // 基例返回值必须是 int，acc + base 才是 int 加法
        Inst ld;
        ld.op = IrOp::LoadSlot;
        ld.idx = acc_slot;
        ld.dst = acc_base;
        ld.ty = t_int();
        Inst ad;
        ad.op = IrOp::Bin;
        ad.bop = BinKind::Add;
        ad.a = acc_base;
        ad.b = ret.a;
        ad.dst = sum_base;
        ad.ty = t_int();
        Inst re;
        re.op = IrOp::Return;
        re.a = sum_base;
        nblk[static_cast<size_t>(new_base)].insts.push_back(std::move(ld));
        nblk[static_cast<size_t>(new_base)].insts.push_back(std::move(ad));
        nblk[static_cast<size_t>(new_base)].insts.push_back(std::move(re));
    }
    fn.blocks = std::move(nblk);
    fn.ensure_block_id(fn.blocks[1]);
    fn.rebuild_use_def();
    static const bool dbg = std::getenv("PYADAMAS_TAILR1_DBG") != nullptr;
    if (dbg)
        std::fprintf(stderr, "[tailr1] %s step=%lld levels=%d\n", fn.name.c_str(),
                     static_cast<long long>(step), levels);
    // ── levels>=2：在唯一自调用点上再内联（循环套循环） ──────────────────
    // 关键：每一层都用**原始的 4 块 TRMA 体**做内联源（不是已膨胀的当前函数），
    // 这样每层只多 ~5 块 / ~23 条指令（线性增长）；用当前函数当快照会让块数
    // 每层翻倍（4→9→19→39→79），fib 实测 asm 2426 行、I-cache 反噬。
    IRFunction trma_snap = fn;
    InlineFacts trma_facts = analyze_callee(trma_snap);
    for (int lvl = 2; lvl <= levels; ++lvl) {
        int bi = -1, ii = -1, cnt = 0, total = 0;
        for (int b = 0; b < static_cast<int>(fn.blocks.size()); ++b) {
            total += static_cast<int>(fn.blocks[static_cast<size_t>(b)].insts.size());
            for (int i = 0;
                 i < static_cast<int>(fn.blocks[static_cast<size_t>(b)].insts.size()); ++i) {
                const Inst& in =
                    fn.blocks[static_cast<size_t>(b)].insts[static_cast<size_t>(i)];
                if (in.op == IrOp::CallDirect && in.idx == fi) {
                    ++cnt;
                    bi = b;
                    ii = i;
                }
            }
        }
        if (cnt != 1 || total > 700) break;
        const Inst call = fn.blocks[static_cast<size_t>(bi)].insts[static_cast<size_t>(ii)];
        if (call.args.size() != trma_snap.params.size()) break;
        if (dbg)
            std::fprintf(stderr, "[tailr1] %s inline layer=%d blocks=%d insts=%d\n",
                         fn.name.c_str(), lvl, static_cast<int>(trma_snap.blocks.size()), total);
        inline_at(fn, static_cast<size_t>(bi), static_cast<size_t>(ii), trma_snap, call,
                  trma_facts);
    }
    return true;
}

}  // namespace optdetail
}  // namespace pyadamas
