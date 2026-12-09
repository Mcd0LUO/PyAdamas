// opt/dict_fuse.cpp —— `if k in d: ... d[k] ...` 融合（0.284）
//
// contains+get 对同一个 key 做两次哈希+探测。运行时末次查找缓存实测
// +8.8% 已撤（0.283：缓存字段让相邻查找形成循环携带 store->load 依赖，
// STLF 串行化）。这版在 IR 层融合：一次查找，found 直接进分支寄存器，
// 值经帧槽中转（同一迭代内一写一读，无跨迭代依赖链）。
//
// 模式（跨块）：
//   B: %c = call.rt DictContains(d, k); <纯尾部>; branch %c, T, F
//   T: <纯前缀>; %v = call.rt DictGet(d2, k2); ...
// 守卫：d/d2、k/k2 同槽；T 的唯一前驱是 B 且 F!=T（否则别的路径进 T
// 会读到未写的值槽）；contains 之后到分支、T 入口到 get 之间都是纯
// 指令（不得有调用/存储改变 dict）；get 的值只在 T 内用（SSA 保证）。
// 改写：
//   B: %c = call.rt DictTryGet(d, k)，idx=新槽 S（运行时写借用值）
//   T: %v = load.slot S
// S 标记非 owned（借用，出口清理不得 dec）；堆类型槽天然不参与寄存器
// 提升，整型槽无 StoreSlot 定义 → 活跃分析视为入口 live-in → T 入口
// 从栈重载（运行时刚写的值），两条路都正确。
#include "opt/detail.h"

namespace pyadamas {
namespace optdetail {

namespace {

bool is_rt(const Inst& in, RtFn f) {
    return in.op == IrOp::CallRt && in.imm == static_cast<int64_t>(f);
}

bool same_slot(const IRFunction& fn, VReg x, VReg y) {
    if (x == y) return true;
    auto slot_of = [&](VReg v) -> int {
        if (v == kNoReg) return -1;
        for (const auto& b : fn.blocks)
            for (const auto& in : b.insts)
                if (in.dst == v && in.op == IrOp::LoadSlot) return static_cast<int>(in.idx);
        return -1;
    };
    auto global_of = [&](VReg v) -> int {
        if (v == kNoReg) return -1;
        for (const auto& b : fn.blocks)
            for (const auto& in : b.insts)
                if (in.dst == v && in.op == IrOp::LoadGlobal) return static_cast<int>(in.idx);
        return -1;
    };
    const int a = slot_of(x);
    const int c = slot_of(y);
    if (a >= 0 && a == c) return true;
    // 同理：两次 load.global 同一索引，且中间没有 store.global 该索引
    // （融合守卫里 contains→分支→T 入口→get 全是纯指令，不含 StoreGlobal）。
    const int ga = global_of(x);
    const int gc = global_of(y);
    return ga >= 0 && ga == gc;
}

bool pure_op(const Inst& in) {
    switch (in.op) {
        case IrOp::LoadSlot:
        case IrOp::LoadGlobal:
        case IrOp::ConstInt:
        case IrOp::ConstFloat:
        case IrOp::ConstStr:
        case IrOp::ConstNone:
        case IrOp::Mov:
        case IrOp::Bin:
        case IrOp::Un:
        case IrOp::Cmp:
        case IrOp::Convert:
        case IrOp::Len:
            return true;
        default:
            return false;
    }
}

// ── R13：计数惯用法 \`if k in d: d[k] = d[k] + delta else: d[k] = def\` ──
//
// dict_fuse 之后这段在 IR 里是「一次 try_get + 菱形两支各一次 dict_set」：
// 命中支的 set 会对同一个 key 再做一次哈希+探测，未命中支同样。整段与
// \`d[k] = d.get(k, def) + delta\` 等价（bump 的语义），可以只做一次探测。
//
// 模式（dict_fuse 的输出）：
//   C: %c = call.rt DictTryGet(%d, %k) idx=S; branch %c, T, F
//   T: <纯前缀 / 可选 RcInc(key)>; %old = load.slot S; %v = bin.add %old, $delta;
//      <纯前缀 / 可选 RcInc(key)>; call.rt DictSet(d2, k2, %v); jump M
//   F: <纯前缀 / 可选 RcInc(key)>; call.rt DictSet(d3, k3, $def); jump M
// 改写：
//   C: ... %pre = const.int($def - $delta); %dl = const.int($delta);
//      call.rt DictBump(%d, %k, %pre, %dl); jump M
//   T/F 清空（不可达；bump 一次查找完成「命中加 / 未命中插」）。
//
// 判据（全部是结构性的，不认源码/名字）：
//   * T/F 唯一前驱 C、同跳 M（M != C/T/F，M==C 会把循环体变成自环）；
//   * 两支的 DictSet 的 dict/key 与 try_get 的同一位置（槽或全局）；
//   * 字符值静态类型 int（add 按 i64 回绕，bump 同样是 i64 加法）；键静态
//     类型 str/int/bool（内建哈希/相等，无用户 dunder 副作用）；
//   * 菱形内除唯一 DictSet 外只允许纯指令与对**键**的 RcInc（bump 借键、
//     不消费引用，成对的 RcInc 必须一起删）；不碰堆值（int 值无 RC）；
//   * try_get 结果 / 值槽 S 没有菱形之外的读者（删掉 try_get 后不得有人
//     再读那个借用槽）；
//   * 两支内定义的 vreg 不得在块外被使用（块会被清空）。
//
// 语义等价：命中 -> old+delta（同 bin.add 的 i64 回绕）；未命中 -> pre+delta
// = def（按 2^64 回绕算 pre，逐位相等）。引用计数：原序列 RcInc(key)+set
// 在命中时 set 会 dec 掉那份多给的引用（净 0）、未命中时 dict 持有它；
// bump 命中不碰引用计数、未命中自己 own_inc。两边净效果一致。

struct CountArm {
    bool ok = false;
    int set_i = -1;
    VReg key_load = kNoReg;   // 臂内对键的 load（可为 kNoReg：键 vreg 定义在 C）
    int64_t cval = 0;         // then: delta；else: 插入的常量值
    bool has_old = false;     // then：值 = load.slot S + delta
};

// 收集函数内所有 ConstInt：dst -> imm（常量可能被 LICM 外提到循环前置块）。
std::unordered_map<VReg, int64_t> count_int_consts(const IRFunction& fn) {
    std::unordered_map<VReg, int64_t> m;
    for (const Block& b : fn.blocks)
        for (const Inst& in : b.insts)
            if (in.op == IrOp::ConstInt && in.dst != kNoReg) m[in.dst] = in.imm;
    return m;
}

bool vreg_used_outside_block(const IRFunction& fn, VReg v, int bi) {
    if (v == kNoReg) return false;
    for (int i = 0; i < static_cast<int>(fn.blocks.size()); ++i) {
        if (i == bi) continue;
        for (const Inst& in : fn.blocks[static_cast<size_t>(i)].insts) {
            if (in.a == v || in.b == v || in.c == v) return true;
            for (VReg r : in.args)
                if (r == v) return true;
        }
    }
    return false;
}

// 解析一个臂（T 或 F）。is_then=true 时要求形状 load.slot S + bin.add；
// 否则要求值是整型常量。调用方已确认块以 jump 结尾。
CountArm parse_count_arm(const IRFunction& fn, const Block& arm, int S,
                         const std::unordered_map<VReg, int64_t>& consts, bool is_then,
                         const Block& other) {
    CountArm r;
    const size_t n = arm.insts.size();
    if (n < 2) return r;
    const Inst& set = arm.insts[n - 2];
    if (set.op != IrOp::CallRt || set.imm != static_cast<int64_t>(RtFn::DictSet) ||
        set.args.size() != 3)
        return r;
    // 值静态类型必须是 i64 int（bump 命中用 i64 加法）。
    if (set.args[2] >= fn.vreg_ty.size()) return r;
    const TypePtr& vt = fn.vreg_ty[static_cast<size_t>(set.args[2])];
    if (!vt || vt->kind != TyKind::Int) return r;
    // 前缀：只允许纯指令 / 对键的 RcInc。
    VReg old_load = kNoReg;
    VReg add_v = kNoReg;
    for (size_t i = 0; i < n - 2; ++i) {
        const Inst& in = arm.insts[i];
        if (in.op == IrOp::CallRt && in.imm == static_cast<int64_t>(RtFn::RcInc) &&
            in.args.size() == 1) {
            // 只允许对键的 RcInc（键 load 可能在臂内，也可能在 C）。
            const VReg a = in.args[0];
            bool key_ok = (a == r.key_load);
            if (!key_ok) {
                for (size_t j = 0; j < i; ++j)
                    if (arm.insts[j].dst == a) {
                        key_ok = true;
                        break;
                    }
            }
            if (!key_ok) return r;
            continue;
        }
        // 只允许「纯加载/常量/RC」前缀：臂会被整块删掉，任何可能抛异常
        // 的指令删掉都会改变异常行为，一律拒绝。
        switch (in.op) {
            case IrOp::LoadSlot:
            case IrOp::LoadGlobal:
            case IrOp::ConstInt:
            case IrOp::ConstFloat:
            case IrOp::ConstStr:
            case IrOp::ConstNone:
            case IrOp::Mov:
                break;
            case IrOp::Bin:
                // then 臂唯一的 Bin：值 = 旧值 + 常量（下面再校验形状）。
                if (!is_then || in.dst != set.args[2]) return r;
                break;
            default:
                return r;
        }
        if (is_then && in.op == IrOp::LoadSlot && in.idx == S) {
            if (old_load != kNoReg) return r;
            old_load = in.dst;
        }
        if (is_then && in.op == IrOp::Bin && in.dst == set.args[2]) {
            if (add_v != kNoReg) return r;
            add_v = in.dst;
        }
    }
    if (is_then) {
        if (old_load == kNoReg || add_v == kNoReg) return r;
        // add 必须是 old_load + 常量。
        int ai = -1;
        for (int i = 0; i + 2 < static_cast<int>(n); ++i)
            if (arm.insts[static_cast<size_t>(i)].dst == add_v) { ai = i; break; }
        if (ai < 0) return r;
        const Inst& add = arm.insts[static_cast<size_t>(ai)];
        if (add.op != IrOp::Bin || add.bop != BinKind::Add) return r;
        if (!add.ty || add.ty->kind != TyKind::Int) return r;
        VReg cst = kNoReg;
        if (add.a == old_load) cst = add.b;
        else if (add.b == old_load) cst = add.a;
        else return r;
        auto it = consts.find(cst);
        if (it == consts.end()) return r;
        r.cval = it->second;
        r.has_old = true;
        r.key_load = kNoReg;  // 由调用方按 DictSet 的 key 再核对
    } else {
        auto it = consts.find(set.args[2]);
        if (it == consts.end()) return r;
        r.cval = it->second;
    }
    (void)other;
    r.set_i = static_cast<int>(n) - 2;
    r.ok = true;
    return r;
}

bool fuse_dict_count(IRFunction& fn) {
    if (fn.has_handlers) return false;
    const int nb = static_cast<int>(fn.blocks.size());
    if (nb < 4) return false;
    std::vector<int> preds(static_cast<size_t>(nb), 0);
    for (const auto& b : fn.blocks) {
        if (b.insts.empty()) continue;
        const Inst& t = b.insts.back();
        if (t.op == IrOp::Jump) {
            if (t.target >= 0 && t.target < nb) ++preds[static_cast<size_t>(t.target)];
        } else if (t.op == IrOp::Branch) {
            if (t.target >= 0 && t.target < nb) ++preds[static_cast<size_t>(t.target)];
            if (t.target2 >= 0 && t.target2 < nb) ++preds[static_cast<size_t>(t.target2)];
        }
    }
    const auto consts = count_int_consts(fn);
    bool changed = false;
    for (int ci = 0; ci < nb; ++ci) {
        Block& C = fn.blocks[static_cast<size_t>(ci)];
        const size_t cn = C.insts.size();
        if (cn < 3) continue;
        Inst& br = C.insts.back();
        if (br.op != IrOp::Branch) continue;
        const VReg cond = br.a;
        const int T = br.target;
        const int F = br.target2;
        if (T < 0 || F < 0 || T >= nb || F >= nb) continue;
        if (T == F || T == ci || F == ci) continue;
        if (preds[static_cast<size_t>(T)] != 1 || preds[static_cast<size_t>(F)] != 1) continue;
        // try_get 必须是 branch 前一条，且结果只给 branch 用。
        const Inst& call = C.insts[cn - 2];
        if (call.op != IrOp::CallRt || call.imm != static_cast<int64_t>(RtFn::DictTryGet) ||
            call.dst != cond || call.args.size() != 2 || call.idx < 0)
            continue;
        const int S = call.idx;
        if (cond >= fn.vreg_ty.size()) continue;
        const TypePtr& dty = fn.vreg_ty[static_cast<size_t>(call.args[0])];
        if (!dty || dty->kind != TyKind::Dict || dty->sub.size() < 2 || !dty->sub[1] ||
            dty->sub[1]->kind != TyKind::Int)
            continue;
        // 键类型：内建原语（str/int/bool），无用户 dunder 副作用。
        if (call.args[1] >= fn.vreg_ty.size()) continue;
        const TypePtr& kty = fn.vreg_ty[static_cast<size_t>(call.args[1])];
        if (!kty) continue;
        if (kty->kind != TyKind::Str && kty->kind != TyKind::Int &&
            kty->kind != TyKind::Bool)
            continue;
        // cond 只被 branch 使用。
        if (vreg_used_outside_block(fn, cond, ci)) continue;
        // 值槽 S 不得在别处读写（删掉 try_get 后不能再有人读那个借用槽）。
        bool slot_ok = true;
        for (int i = 0; i < nb && slot_ok; ++i) {
            const Block& b = fn.blocks[static_cast<size_t>(i)];
            for (const Inst& in : b.insts) {
                if ((in.op == IrOp::LoadSlot || in.op == IrOp::StoreSlot) && in.idx == S) {
                    // 允许 T 臂里那一条 load.slot S。
                    const bool in_t = (i == T);
                    if (!in_t || in.op != IrOp::LoadSlot) { slot_ok = false; break; }
                }
            }
        }
        if (!slot_ok) continue;
        Block& TB = fn.blocks[static_cast<size_t>(T)];
        Block& FB = fn.blocks[static_cast<size_t>(F)];
        if (TB.insts.size() < 2 || FB.insts.size() < 2) continue;
        const Inst& tterm = TB.insts.back();
        const Inst& fterm = FB.insts.back();
        if (tterm.op != IrOp::Jump || fterm.op != IrOp::Jump) continue;
        if (tterm.target != fterm.target) continue;
        const int M = tterm.target;
        if (M < 0 || M >= nb || M == ci || M == T || M == F) continue;
        CountArm ta = parse_count_arm(fn, TB, S, consts, true, FB);
        CountArm fa = parse_count_arm(fn, FB, S, consts, false, TB);
        if (!ta.ok || !fa.ok) continue;
        // 两支里的 RcInc 只允许对键（bump 借键、不消费引用；对别的堆值
        // 删掉 RcInc 会破坏引用计数）。
        bool rc_ok = true;
        for (int pass = 0; pass < 2 && rc_ok; ++pass) {
            const Block& arm = pass == 0 ? TB : FB;
            for (size_t i = 0; i + 1 < arm.insts.size(); ++i) {
                const Inst& in = arm.insts[i];
                if (in.op == IrOp::CallRt && in.imm == static_cast<int64_t>(RtFn::RcInc) &&
                    in.args.size() == 1) {
                    if (!same_slot(fn, in.args[0], call.args[1])) { rc_ok = false; break; }
                }
            }
        }
        if (!rc_ok) continue;
        const Inst& tset = TB.insts[static_cast<size_t>(ta.set_i)];
        const Inst& fset = FB.insts[static_cast<size_t>(fa.set_i)];
        // 两支的 dict/key 必须是 try_get 的同一位置（槽或全局）。
        if (!same_slot(fn, tset.args[0], call.args[0]) ||
            !same_slot(fn, tset.args[1], call.args[1]) ||
            !same_slot(fn, fset.args[0], call.args[0]) ||
            !same_slot(fn, fset.args[1], call.args[1]))
            continue;
        // 两支里定义的 vreg 不得在块外使用（块会被清空）。
        bool defs_ok = true;
        for (int pass = 0; pass < 2 && defs_ok; ++pass) {
            const Block& arm = pass == 0 ? TB : FB;
            const int bi = pass == 0 ? T : F;
            for (size_t i = 0; i + 1 < arm.insts.size(); ++i) {
                const VReg v = arm.insts[i].dst;
                if (v != kNoReg && vreg_used_outside_block(fn, v, bi)) { defs_ok = false; break; }
            }
        }
        if (!defs_ok) continue;
        // 变换。pre = def - delta（按 2^64 回绕：bump 未命中插入 pre+delta = def）。
        const int64_t pre = static_cast<int64_t>(static_cast<uint64_t>(fa.cval) -
                                                static_cast<uint64_t>(ta.cval));
        VReg vpre = static_cast<VReg>(fn.vreg_ty.size());
        fn.vreg_ty.push_back(t_int());
        if (fn.vreg_nonneg.size() < fn.vreg_ty.size()) fn.vreg_nonneg.push_back(0);
        Inst cpre;
        cpre.op = IrOp::ConstInt;
        cpre.imm = pre;
        cpre.dst = vpre;
        cpre.ty = t_int();
        VReg vdel = static_cast<VReg>(fn.vreg_ty.size());
        fn.vreg_ty.push_back(t_int());
        if (fn.vreg_nonneg.size() < fn.vreg_ty.size()) fn.vreg_nonneg.push_back(0);
        Inst cdel;
        cdel.op = IrOp::ConstInt;
        cdel.imm = ta.cval;
        cdel.dst = vdel;
        cdel.ty = t_int();
        Inst bump;
        bump.op = IrOp::CallRt;
        bump.imm = static_cast<int64_t>(RtFn::DictBump);
        bump.args = {call.args[0], call.args[1], vpre, vdel};
        Inst jmp;
        jmp.op = IrOp::Jump;
        jmp.target = M;
        C.insts.pop_back();  // branch
        C.insts.pop_back();  // try_get
        C.insts.push_back(cpre);
        C.insts.push_back(cdel);
        C.insts.push_back(bump);
        C.insts.push_back(jmp);
        TB.insts.clear();
        FB.insts.clear();
        --preds[static_cast<size_t>(T)];
        --preds[static_cast<size_t>(F)];
        --preds[static_cast<size_t>(M)];
        changed = true;
    }
    if (changed) fn.rebuild_use_def();
    return changed;
}

}  // namespace

bool fuse_dict_tryget(IRFunction& fn) {
    const int nb = static_cast<int>(fn.blocks.size());
    if (nb == 0) return false;
    std::vector<int> preds(static_cast<size_t>(nb), 0);
    for (const auto& b : fn.blocks) {
        if (b.insts.empty()) continue;
        const Inst& t = b.insts.back();
        if (t.op == IrOp::Jump) {
            if (t.target >= 0 && t.target < nb) preds[static_cast<size_t>(t.target)]++;
        } else if (t.op == IrOp::Branch) {
            if (t.target >= 0 && t.target < nb) preds[static_cast<size_t>(t.target)]++;
            if (t.target2 >= 0 && t.target2 < nb) preds[static_cast<size_t>(t.target2)]++;
        }
    }
    bool changed = false;
    for (int bi = 0; bi < nb; ++bi) {
        auto& ins = fn.blocks[static_cast<size_t>(bi)].insts;
        if (ins.size() < 2) continue;
        Inst& br = ins.back();
        if (br.op != IrOp::Branch) continue;
        const int T = br.target;
        if (T < 0 || T >= nb || T == bi || T == br.target2) continue;
        if (preds[static_cast<size_t>(T)] != 1) continue;
        int ci = -1;
        for (int i = static_cast<int>(ins.size()) - 2; i >= 0; --i) {
            if (ins[static_cast<size_t>(i)].dst == br.a &&
                is_rt(ins[static_cast<size_t>(i)], RtFn::DictContains) &&
                ins[static_cast<size_t>(i)].args.size() == 2) {
                ci = i;
                break;
            }
        }
        if (ci < 0) continue;
        bool tail_pure = true;
        for (int i = ci + 1; i + 1 < static_cast<int>(ins.size()); ++i)
            if (!pure_op(ins[static_cast<size_t>(i)])) { tail_pure = false; break; }
        if (!tail_pure) continue;
        auto& tins = fn.blocks[static_cast<size_t>(T)].insts;
        int gi = -1;
        for (int i = 0; i < static_cast<int>(tins.size()); ++i) {
            if (is_rt(tins[static_cast<size_t>(i)], RtFn::DictGet) &&
                tins[static_cast<size_t>(i)].args.size() == 2) {
                gi = i;
                break;
            }
            if (!pure_op(tins[static_cast<size_t>(i)])) break;
        }
        if (gi < 0) continue;
        Inst& cont = ins[static_cast<size_t>(ci)];
        Inst& get = tins[static_cast<size_t>(gi)];
        if (!same_slot(fn, cont.args[0], get.args[0]) ||
            !same_slot(fn, cont.args[1], get.args[1])) continue;
        const int S = fn.new_slot(get.ty);
        fn.slot_owned[static_cast<size_t>(S)] = false;
        cont.imm = static_cast<int64_t>(RtFn::DictTryGet);
        cont.idx = S;
        get.op = IrOp::LoadSlot;
        get.idx = S;
        get.args.clear();
        get.imm = 0;
        changed = true;
    }
    // R13：dict_fuse 刚生成的菱形 try_get 再合成一次 DictBump。
    if (fuse_dict_count(fn)) changed = true;
    return changed;
}

}  // namespace optdetail
}  // namespace pyadamas
