// lower/list_suffix.cpp —— B2（0.849）：`rest = []; copy_range(rest, src, lo, hi); src = rest`
// 的唯一持有者原地后缀收缩。
//
// 门控 PYADAMAS_LIST_SUFFIX（R14 起 **-O2 默认开**；=0 关，关掉时 IR/asm 逐字节不变）。
// R14：prologue（`%m = list.new{}` + 成对 temp push/take + load/store/dec）连带删除 ——
// 否则每轮一次空表分配/销毁（~280 Ir）会吃掉大半收益。queue_sim Ir −33.4%
// （1.531B → 1.020B，callgrind，-O2）。删 prologue 的 fail-closed 条件见下方注释。
//
// 匹配 lower_copy_range_idiom 的两条边：非空区间先写 k=hi-1，空区间
// 直接汇合到 src=rest。只有 k 不可观察、两个列表均无别名、且可以证明
// lo>=0、hi<=len(src) 时才绕过它们。lo>hi 是空循环，后缀助手也清空。
// 其它形状保留原 copy_range，尤其不能把逐项负下标和 IndexError 当切片。
#include "lower/impl.h"
#include <cstdlib>
#include <optional>
#include "typecheck/types.h"

namespace pyadamas {
namespace {

const Inst* def_of(const IRFunction& fn, VReg v) {
    if (v == kNoReg) return nullptr;
    for (const auto& bb : fn.blocks)
        for (const auto& in : bb.insts)
            if (in.dst == v) return &in;
    return nullptr;
}

bool is_list_slot(const IRFunction& fn, int idx) {
    if (idx < 0 || idx >= static_cast<int>(fn.slot_ty.size())) return false;
    const TypePtr& t = fn.slot_ty[static_cast<size_t>(idx)];
    return t && t->kind == TyKind::List;
}

bool unary_rt(const Inst& in, RtFn f, VReg v) {
    return in.op == IrOp::CallRt && static_cast<RtFn>(in.imm) == f &&
           in.args.size() == 1 && in.args[0] == v;
}

bool loads(const Inst& in, int slot) {
    return in.op == IrOp::LoadSlot && in.idx.value == slot && in.dst != kNoReg;
}

// 只在看到候选时建立。按操作数计数，不能漏掉跨块消费、a/b/c、或同一调用
// 的其它实参（例如 keep.append(src) 不是 src.append(value)）。
struct SuffixProof {
    const IRFunction& fn;
    struct Use {
        size_t count = 0;
        const Inst* user = nullptr;
        size_t block = 0;
    };
    std::vector<Use> uses;
    std::vector<std::vector<size_t>> pred;

    explicit SuffixProof(const IRFunction& f) : fn(f), uses(f.vreg_ty.size()), pred(f.blocks.size()) {
        for (size_t b = 0; b < fn.blocks.size(); ++b) {
            for (const auto& in : fn.blocks[b].insts) {
                auto add = [&](VReg v) {
                    if (v != kNoReg) uses[v] = {uses[v].count + 1, &in, b};
                };
                add(in.a);
                add(in.b);
                add(in.c);
                for (VReg v : in.args) add(v);
                if (in.op == IrOp::Branch || in.op == IrOp::Jump)
                    pred[static_cast<size_t>(in.target)].push_back(b);
                if (in.op == IrOp::Branch) pred[static_cast<size_t>(in.target2)].push_back(b);
            }
        }
    }

    bool local_list(int slot) const {
        if (!is_list_slot(fn, slot)) return false;
        for (const auto& p : fn.params)
            if (p.slot == slot) return false;
        const auto n = static_cast<size_t>(slot);
        return n < fn.slot_owned.size() && fn.slot_owned[n] &&
               (n >= fn.slot_unknown.size() || !fn.slot_unknown[n]);
    }

    // 两端都必须直接接收新表。除了成对的临时栈记账，只允许这一条 store
    // 消费新表；这样也能排除同一次求值绑定多个名字的情况。
    bool fresh(const std::vector<Inst>& v, size_t st, int64_t heap, bool empty, size_t& mk) const {
        if (st < 2 || st + 1 >= v.size()) return false;
        const Inst& old = v[st - 1];
        if (!loads(old, v[st].idx.value) || uses[old.dst].count != 1 ||
            !unary_rt(v[st + 1], RtFn::RcDec, old.dst)) return false;
        VReg m = v[st].a;
        mk = st - 2;
        if (mk >= 2 && unary_rt(v[mk], RtFn::RcTempTake, m) &&
            unary_rt(v[mk - 1], RtFn::RcTemp, m)) mk -= 2;
        return v[mk].op == IrOp::MakeList && v[mk].dst == m && v[mk].imm == heap &&
               (!empty || v[mk].args.empty()) && uses[m].count == st - mk - 1;
    }

    // lo 是非负常量，或唯一前驱刚验证过 head > 0。
    bool lower_bound(size_t b, const Inst& lo) const {
        if (lo.op == IrOp::ConstInt) return lo.imm >= 0;
        if (!b || lo.op != IrOp::LoadSlot || pred[b].size() != 1) return false;
        const auto& p = fn.blocks[pred[b][0]].insts;
        if (p.size() < 4) return false;
        const auto& x = p[p.size() - 4];
        const auto& zero = p[p.size() - 3];
        const auto& cmp = p[p.size() - 2];
        const auto& br = p.back();
        if (!loads(x, lo.idx.value) || !x.ty || x.ty->kind != TyKind::Int ||
            zero.op != IrOp::ConstInt || zero.imm != 0 || cmp.op != IrOp::Cmp ||
            (cmp.cop != CmpKind::Gt && cmp.cop != CmpKind::Ge) ||
            cmp.a != x.dst || cmp.b != zero.dst || br.op != IrOp::Branch ||
            br.a != cmp.dst || br.target != static_cast<int>(b)) return false;
        for (const auto& in : fn.blocks[b].insts) {
            if (&in == &lo) break;
            if (in.op == IrOp::StoreSlot && in.idx.value == lo.idx.value) return false;
        }
        return true;
    }

    // 对每条入边反向找 n = len(src)。中间只允许追加，若碰到 src 的
    // 重新绑定（包括上轮的 src=rest），则旧长度不再安全。
    bool upper_bound(size_t b, size_t pos, int s) const {
        const Inst& hi = fn.blocks[b].insts[pos];
        if (hi.op != IrOp::LoadSlot) return false;
        std::vector<size_t> work{b};
        std::vector<bool> seen(fn.blocks.size());
        while (!work.empty()) {
            size_t cur = work.back();
            work.pop_back();
            if (seen[cur]) continue;
            seen[cur] = true;
            const auto& v = fn.blocks[cur].insts;
            bool found = false;
            for (size_t j = cur == b ? pos : v.size(); j-- > 0;) {
                if (v[j].op != IrOp::StoreSlot) continue;
                if (v[j].idx.value == s) return false;
                if (v[j].idx.value != hi.idx.value) continue;
                if (j < 2 || !loads(v[j - 2], s) || v[j - 1].op != IrOp::Len ||
                    v[j - 1].a != v[j - 2].dst || v[j].a != v[j - 1].dst) return false;
                found = true;
                break;
            }
            if (found) continue;
            if (!cur || pred[cur].empty()) return false;
            for (size_t p : pred[cur]) work.push_back(p);
        }
        return true;
    }

    // 只跳过精确的 kfinal → end / end 菱形，且没有别的边能进来。
    bool diamond(size_t b, size_t i, int d, int s, size_t& end, int& k) const {
        const auto& v = fn.blocks[b].insts;
        if (i + 3 != v.size()) return false;
        const auto& cmp = v[i + 1];
        const auto& br = v[i + 2];
        if (cmp.op != IrOp::Cmp || cmp.cop != CmpKind::Lt || cmp.a != v[i].args[2] ||
            cmp.b != v[i].args[3] || br.op != IrOp::Branch || br.a != cmp.dst ||
            uses[cmp.dst].count != 1) return false;
        const auto set = static_cast<size_t>(br.target);
        end = static_cast<size_t>(br.target2);
        if (!set || !end || set == end || pred[set].size() != 1 || pred[end].size() != 2)
            return false;
        const auto& a = fn.blocks[set].insts;
        if (a.size() != 4 || a[0].op != IrOp::ConstInt || a[0].imm != 1 ||
            a[1].op != IrOp::Bin || a[1].bop != BinKind::Sub || a[1].a != cmp.b ||
            a[1].b != a[0].dst || a[2].op != IrOp::StoreSlot || a[2].a != a[1].dst ||
            a[3].op != IrOp::Jump || a[3].target != br.target2 ||
            uses[a[0].dst].count != 1 || uses[a[1].dst].count != 1) return false;
        k = a[2].idx.value;
        const auto& kt = fn.slot_ty[static_cast<size_t>(k)];
        if (!kt || kt->kind != TyKind::Int) return false;
        const auto& t = fn.blocks[end].insts;
        return t.size() == 6 && loads(t[0], d) && uses[t[0].dst].count == 2 &&
               unary_rt(t[1], RtFn::RcInc, t[0].dst) && loads(t[2], s) &&
               uses[t[2].dst].count == 1 && t[3].op == IrOp::StoreSlot && t[3].idx.value == s &&
               t[3].a == t[0].dst && unary_rt(t[4], RtFn::RcDec, t[2].dst) &&
               t[5].op == IrOp::Jump;
    }

    bool safe(size_t b, size_t i, size_t& mk, int& next) const {
        // 限定复制参数窗口：lo、n、dst、src、heap。它们都是无副作用的
        // 直接读取；更复杂的表达式不做猜测。
        const auto& v = fn.blocks[b].insts;
        if (i < 7 || v[i].args.size() != 5) return false;
        const auto& lo = v[i - 5];
        const auto& hi = v[i - 4];
        const auto& dst = v[i - 3];
        const auto& src = v[i - 2];
        const auto& heap = v[i - 1];
        if (lo.dst != v[i].args[2] || hi.dst != v[i].args[3] || dst.dst != v[i].args[0] ||
            src.dst != v[i].args[1] || heap.dst != v[i].args[4] ||
            dst.op != IrOp::LoadSlot || src.op != IrOp::LoadSlot || heap.op != IrOp::ConstInt ||
            (heap.imm != 0 && heap.imm != 1 && heap.imm != 4)) return false;
        const int d = dst.idx.value, s = src.idx.value;
        if (s == d || !local_list(s) || !local_list(d) || !type_eq(src.ty, dst.ty)) return false;
        const size_t st = i - 7;
        if (v[st].op != IrOp::StoreSlot || v[st].idx.value != d ||
            !fresh(v, st, heap.imm, true, mk)) return false;
        size_t end;
        int k;
        if (!diamond(b, i, d, s, end, k) || !lower_bound(b, lo) || !upper_bound(b, i - 4, s))
            return false;
        next = fn.blocks[end].insts.back().target;

        // src 只能由入口的新表和上面的赋值写入；dst 除本次分配、复制、
        // 赋值与出口清理外不能读写。不能证明时连同 prologue 一起保留。
        bool initialized = false;
        for (size_t bb = 0; bb < fn.blocks.size(); ++bb) {
            if (bb == end) continue;  // 整块已精确检查
            const auto& ins = fn.blocks[bb].insts;
            for (size_t j = 0; j < ins.size(); ++j) {
                const auto& q = ins[j];
                const int slot = q.idx.value;
                if (q.op == IrOp::SlotAddr && (slot == s || slot == d || slot == k ||
                    slot == hi.idx.value || (lo.op == IrOp::LoadSlot && slot == lo.idx.value)))
                    return false;
                if (q.op == IrOp::LoadSlot && slot == k) return false;  // k 末值可见
                if (slot != s && slot != d) continue;
                if (q.op == IrOp::StoreSlot) {
                    if (&q == &v[st]) continue;
                    const auto* z = def_of(fn, q.a);
                    if (ins.back().op == IrOp::Return && z && z->op == IrOp::ConstInt && !z->imm)
                        continue;
                    size_t init;
                    if (slot != s || bb != 0 || initialized || !fresh(ins, j, heap.imm, false, init))
                        return false;
                    initialized = true;
                }
                if (q.op != IrOp::LoadSlot) continue;
                const auto& use = uses[q.dst];
                if (use.count != 1 || use.block != bb) return false;
                const Inst& u = *use.user;
                if (unary_rt(u, RtFn::RcDec, q.dst)) continue;
                if (&q == &dst || &q == &src) continue;
                if (slot != s) return false;
                if ((u.op == IrOp::Len || u.op == IrOp::IndexLoad ||
                     u.op == IrOp::IndexLoadUnchecked) && u.a == q.dst) continue;
                if (u.op == IrOp::CallRt && static_cast<RtFn>(u.imm) == RtFn::ListAppend &&
                    u.args.size() == 3 && u.args[0] == q.dst) {
                    const Inst* kind = def_of(fn, u.args[2]);
                    if (kind && kind->op == IrOp::ConstInt && kind->imm == heap.imm) continue;
                }
                return false;
            }
        }
        return initialized;
    }
};
}  // namespace

void list_suffix_refine(IRFunction& fn, bool enabled) {
    // 只在显式跳转能覆盖全部入边的普通函数上证明区间。
    if (!enabled || fn.has_handlers || !fn.eh_regions.empty() || fn.is_generator) return;
    std::optional<SuffixProof> proof;
    for (size_t b = 0; b < fn.blocks.size(); ++b) {
        auto& ins = fn.blocks[b].insts;
        for (size_t i = 0; i < ins.size(); ++i) {
            if (ins[i].op != IrOp::CallRt || static_cast<RtFn>(ins[i].imm) != RtFn::ListCopyRange)
                continue;
            if (!proof) proof.emplace(fn);
            size_t mk;
            int next;
            if (!proof->safe(b, i, mk, next)) continue;
            const auto& args = ins[i].args;
            VReg rv = static_cast<VReg>(fn.vreg_ty.size());
            fn.vreg_ty.push_back(fn.slot_ty[static_cast<size_t>(ins[i - 2].idx.value)]);
            fn.vreg_nonneg.push_back(0);
            Inst call;
            call.op = IrOp::CallRt;
            call.imm = static_cast<int64_t>(RtFn::ListSelfSuffix);
            call.args = {args[1], args[2], args[3]};
            call.dst = rv;
            Inst jmp;
            jmp.op = IrOp::Jump;
            jmp.target = next;
            ins.resize(i);
            ins.erase(ins.begin() + static_cast<std::ptrdiff_t>(mk), ins.end() - 5);
            ins.push_back(call);
            ins.push_back(jmp);
            fn.rebuild_use_def();
            return;
        }
    }
}

// ── R26：join/append 所有权融合 ──────────────────────────────────────
//
// 形态（build_line / transform 这类「列表做字符串 builder」的公共骨架）：
//   槽 L 全函数只有两次写：L = list.new{} 与出口 store.slot L, 0；
//   所有 load.slot L 的消费只有三类：pa_list_append 的接收者、
//   一次 "".join(load.slot L)、紧随 join 的 rc_dec(load.slot L)。
// 此时列表引用只属于本函数的 L 槽，join 之后马上要销毁；把 op 从
// Join(10) 改成 JoinOwn(44)、删掉出口的 load+dec：运行期在 JoinOwn 里
// 做「填充 + 元素释放」一趟，再按空表销毁 —— 省掉第二趟逐元素扫描和
// 一次 pa_rc_dec 调用。语义与「join + dec」逐位一致；运行期仍以
// rc==1 / 元素驻留兜底，不满足就退回通用路径 + 普通 dec。
//
// 门控 PYADAMAS_STR_JOIN_OWN（-O2 起默认开；=0 时直接返回，产物与
// 融合前逐字节一致）。
//
// R30：在同样的形状上再叠一层 builder 形态融合（PYADAMAS_STR_BUILDER，
// -O2 起默认开；=0 回到 R26 的 JoinOwn）。当列表元素静态类型全是 str、
// 分隔符是编译期空串时：列表创建改 kind 0（未跟踪、data 当字节缓冲）、
// 所有 append 改发 pa_sb_append、join 改发 StrMethod op 45（SbFinish）。
// 运行期一遍把元素字节攒进缓冲、收尾一次分配成 str —— 省掉「先存指针、
// join 再第二趟读指针拷字节」以及列表的元素释放趟。fail-closed：元素
// 不是 str / 分隔符非空 / 创建点不唯一 / 有任何非白名单消费都退回 R26。
//
// 安全条件（fail-closed）：
//   * L 是 owned local list 槽；
//   * L 全函数恰好两次 StoreSlot（初始化 + 出口清零），且初始化在
//     join 的 load 之前、清零在释放之后；
//   * join 实参来自同块 load.slot L，join 到释放之间没有 StoreSlot L；
//   * 所有 load.slot L 的消费都在白名单里（append 接收者 / 本次 join /
//     本次释放 dec），列表不可能逃逸 → 运行期 rc==1 成立；
//   * join 的 op 常量 vreg 只被这一次调用使用（原地改成 44 不会影响别处）。
// R35 PYADAMAS_SB_PUBDELTA（默认开；=0 逐字节回退）：builder 的 pub（码点数）
// 不再由快路径逐字符累加，而是由运行期按「码点-字节差」增量累计 ——
// 全 ASCII 负载下差值恒为 0（fast path 少一条 incq），多字节元素由
// pa_sb_append2 记负差、pa_sb_finish2 用 字节+差 还原码点数。
// 与 src/backend/inline_containers.cpp 的同名开关必须同值（同一个 env，
// 同一进程内读一次；=0 时两边都回退 R30 形态，产物逐字节相同）。
static bool sb_pubdelta_on() {
    static const bool on = [] {
        const char* v = std::getenv("PYADAMAS_SB_PUBDELTA");
        return !(v != nullptr && v[0] == '0' && v[1] == '\0');
    }();
    return on;
}

void str_join_own_refine(IRFunction& fn, bool enabled, bool builder,
                         const std::vector<IRStringLit>* strings) {
    if (!enabled) return;
    const int64_t kJoin = static_cast<int64_t>(StrOp::Join);
    const int64_t kJoinOwn = static_cast<int64_t>(StrOp::JoinOwn);
    const int64_t kSbFinish = static_cast<int64_t>(StrOp::SbFinish);
    // R35：SbFinishP 只在 pubdelta 开时使用（=0 回退 kSbFinish，IR 逐字节相同）。
    const int64_t kSbFinishSel =
        sb_pubdelta_on() ? static_cast<int64_t>(StrOp::SbFinishP) : kSbFinish;
    bool again = true;
    while (again) {
        again = false;
        for (size_t b = 0; b < fn.blocks.size() && !again; ++b) {
            auto& ins = fn.blocks[b].insts;
            for (size_t i = 0; i < ins.size() && !again; ++i) {
                Inst& call = ins[i];
                if (call.op != IrOp::CallRt) continue;
                if (static_cast<RtFn>(call.imm) != RtFn::StrMethod) continue;
                if (call.args.size() != 5) continue;
                // bytes.join() 也借道 StrMethod：结果类型必须是 str。
                if (!call.ty || call.ty->kind != TyKind::Str) continue;
                const Inst* opdef = def_of(fn, call.args[1]);
                if (!opdef || opdef->op != IrOp::ConstInt || opdef->imm != kJoin) continue;
                // op 常量只被这次调用使用，才能原地改 imm。
                size_t op_uses = 0;
                for (const auto& bb : fn.blocks)
                    for (const auto& in : bb.insts) {
                        if (in.a == call.args[1]) ++op_uses;
                        if (in.b == call.args[1]) ++op_uses;
                        if (in.c == call.args[1]) ++op_uses;
                        for (VReg r : in.args)
                            if (r == call.args[1]) ++op_uses;
                    }
                if (op_uses != 1) continue;
                const Inst* ld = def_of(fn, call.args[2]);
                if (!ld || ld->op != IrOp::LoadSlot || ld->dst == kNoReg) continue;
                const int L = ld->idx.value;
                if (!is_list_slot(fn, L)) continue;
                if (L < 0 || L >= static_cast<int>(fn.slot_owned.size()) ||
                    !fn.slot_owned[static_cast<size_t>(L)])
                    continue;
                size_t ldpos = SIZE_MAX;
                for (size_t j = 0; j < i; ++j)
                    if (ins[j].dst == ld->dst) {
                        ldpos = j;
                        break;
                    }
                if (ldpos == SIZE_MAX) continue;
                // 释放形状：load.slot L; rc_dec —— join 之后的第一处。
                size_t rel = SIZE_MAX;
                for (size_t j = i + 1; j + 1 < ins.size(); ++j) {
                    if (ins[j].op != IrOp::LoadSlot || ins[j].idx.value != L ||
                        ins[j].dst == kNoReg)
                        continue;
                    const Inst& d = ins[j + 1];
                    if (d.op == IrOp::CallRt && static_cast<RtFn>(d.imm) == RtFn::RcDec &&
                        d.args.size() == 1 && d.args[0] == ins[j].dst) {
                        rel = j;
                        break;
                    }
                }
                if (rel == SIZE_MAX) continue;
                // 窗口 [ldpos, rel+1] 内不得写 L：join 看到的必须就是被释放的值。
                bool window_ok = true;
                for (size_t j = ldpos; j <= rel + 1; ++j)
                    if (ins[j].op == IrOp::StoreSlot && ins[j].idx.value == L) {
                        window_ok = false;
                        break;
                    }
                if (!window_ok) continue;
                // L 全函数恰好两次写：初始化（在 join 的 load 之前）+ 出口清零
                // （在释放之后）。初始化之前读的是槽旧值（入口恒 0），不属于本次
                // builder，不参与白名单检查。
                int nstore = 0;
                size_t init_bb = fn.blocks.size(), init_i = 0;
                size_t clear_bb = fn.blocks.size();
                for (size_t bb2 = 0; bb2 < fn.blocks.size(); ++bb2) {
                    auto& v = fn.blocks[bb2].insts;
                    for (size_t j = 0; j < v.size(); ++j) {
                        if (v[j].op != IrOp::StoreSlot || v[j].idx.value != L) continue;
                        ++nstore;
                        if (bb2 < b || (bb2 == b && j < ldpos)) {
                            init_bb = bb2;
                            init_i = j;
                        }
                        if (bb2 > b || (bb2 == b && j > rel + 1)) clear_bb = bb2;
                    }
                }
                if (nstore != 2 || init_bb == fn.blocks.size() ||
                    clear_bb == fn.blocks.size())
                    continue;
                // 初始化之后所有 load.slot L 的消费白名单：append 接收者 /
                // 本次 join / 本次释放 dec。命中不了就放弃（列表可能逃逸）。
                std::vector<VReg> lds;
                for (size_t bb2 = 0; bb2 < fn.blocks.size(); ++bb2) {
                    const auto& v = fn.blocks[bb2].insts;
                    for (size_t j = 0; j < v.size(); ++j) {
                        const Inst& q = v[j];
                        if (q.op != IrOp::LoadSlot || q.idx.value != L || q.dst == kNoReg)
                            continue;
                        if (bb2 < init_bb || (bb2 == init_bb && j < init_i)) continue;
                        lds.push_back(q.dst);
                    }
                }
                auto is_ld = [&](VReg v) {
                    for (VReg l : lds)
                        if (l == v) return true;
                    return false;
                };
                bool bad_use = false;
                for (size_t bb2 = 0; bb2 < fn.blocks.size() && !bad_use; ++bb2) {
                    auto& v = fn.blocks[bb2].insts;
                    for (size_t j = 0; j < v.size() && !bad_use; ++j) {
                        Inst& in = v[j];
                        auto chk = [&](VReg vv) {
                            if (!is_ld(vv)) return;
                            if (in.op == IrOp::CallRt &&
                                static_cast<RtFn>(in.imm) == RtFn::ListAppend &&
                                in.args.size() == 3 && in.args[0] == vv)
                                return;
                            if (&in == &call && in.args.size() == 5 && in.args[2] == vv)
                                return;
                            if (in.op == IrOp::CallRt &&
                                static_cast<RtFn>(in.imm) == RtFn::RcDec &&
                                in.args.size() == 1 && in.args[0] == vv &&
                                &in == &ins[rel + 1])
                                return;
                            bad_use = true;
                        };
                        chk(in.a);
                        chk(in.b);
                        chk(in.c);
                        for (VReg r : in.args) chk(r);
                    }
                }
                if (bad_use) continue;
                // ── R30：builder 形态融合（可选，fail-closed）──
                // 可选条件（任一不满足就退回 R26 的 JoinOwn）：
                //   * 槽的静态类型是 list[str]（元素只有 str ⇒ 列表不可能成环，
                //     kind 0 未跟踪分配对 GC 安全）；
                //   * join 分隔符是编译期空串（builder 不处理分隔符）；
                //   * 创建点是空列表字面量 list.new{} 且结果只被初始化 store
                //     消费（不逃逸）；
                //   * 每个 append 的值静态类型是 str，且至少一个 append。
                bool builder_ok = builder && strings != nullptr;
                const Inst* mk = nullptr;
                if (builder_ok) {
                    const TypePtr& lt = fn.slot_ty[static_cast<size_t>(L)];
                    if (!lt || lt->kind != TyKind::List || lt->sub.empty() ||
                        !lt->sub[0] || lt->sub[0]->kind != TyKind::Str)
                        builder_ok = false;
                }
                if (builder_ok) {
                    const Inst* sep = def_of(fn, call.args[0]);
                    if (!sep || sep->op != IrOp::ConstStr || sep->idx.value < 0 ||
                        static_cast<size_t>(sep->idx.value) >= strings->size() ||
                        (*strings)[static_cast<size_t>(sep->idx.value)].is_bytes ||
                        !(*strings)[static_cast<size_t>(sep->idx.value)].text.empty())
                        builder_ok = false;
                }
                if (builder_ok) {
                    const Inst& st0 = fn.blocks[init_bb].insts[init_i];
                    if (st0.op != IrOp::StoreSlot || st0.a == kNoReg) {
                        builder_ok = false;
                    } else {
                        mk = def_of(fn, st0.a);
                        if (!mk || mk->op != IrOp::MakeList || !mk->args.empty() ||
                            mk->imm != 1)
                            builder_ok = false;
                    }
                }
                if (builder_ok) {
                    size_t mk_uses = 0;
                    bool mk_uses_ok = true;
                    for (const auto& bb2 : fn.blocks)
                        for (const auto& in2 : bb2.insts) {
                            auto chk = [&](VReg v) {
                                if (v != mk->dst) return;
                                ++mk_uses;
                                // 创建结果只允许被「初始化 store」与临时栈记账
                                // （pa_rc_temp / rc_temp_take，净空操作）消费；
                                // 任何别的消费都意味着列表逃逸，退回 R26。
                                if (in2.op == IrOp::StoreSlot) return;
                                if (in2.op == IrOp::CallRt) {
                                    const RtFn f = static_cast<RtFn>(in2.imm);
                                    if (f == RtFn::RcTemp || f == RtFn::RcTempTake)
                                        return;
                                }
                                mk_uses_ok = false;
                            };
                            chk(in2.a);
                            chk(in2.b);
                            chk(in2.c);
                            for (VReg r : in2.args) chk(r);
                        }
                    if (!mk_uses_ok || mk_uses < 1) builder_ok = false;
                }
                if (builder_ok) {
                    size_t napp = 0;
                    for (const auto& bb2 : fn.blocks) {
                        for (const auto& in2 : bb2.insts) {
                            if (in2.op != IrOp::CallRt ||
                                static_cast<RtFn>(in2.imm) != RtFn::ListAppend ||
                                in2.args.size() != 3 || !is_ld(in2.args[0]))
                                continue;
                            ++napp;
                            TypePtr vt = in2.args[1] < fn.vreg_ty.size()
                                             ? fn.vreg_ty[in2.args[1]]
                                             : nullptr;
                            if (!vt || vt->kind != TyKind::Str) builder_ok = false;
                        }
                    }
                    if (napp == 0) builder_ok = false;
                }
                // ── 改写：op 常量 10 → 44（或 45），删除出口的 load + dec ──
                for (auto& bb2 : fn.blocks)
                    for (auto& in : bb2.insts)
                        if (in.dst == call.args[1] && in.op == IrOp::ConstInt)
                            in.imm = builder_ok ? kSbFinishSel : kJoinOwn;
                if (builder_ok) {
                    // 列表创建改 kind 0（未跟踪、data 按字节缓冲用）；append 全改
                    // 发 pa_sb_append（实参编组同为 i3，保留 3 个实参）。
                    for (auto& bb2 : fn.blocks)
                        for (auto& in : bb2.insts)
                            if (&in == mk) in.imm = 0;
                    for (auto& bb2 : fn.blocks)
                        for (auto& in : bb2.insts)
                            if (in.op == IrOp::CallRt &&
                                static_cast<RtFn>(in.imm) == RtFn::ListAppend &&
                                in.args.size() == 3 && is_ld(in.args[0]))
                                in.imm = static_cast<int64_t>(RtFn::SbAppend);
                }
                ins.erase(ins.begin() + static_cast<std::ptrdiff_t>(rel + 1));
                ins.erase(ins.begin() + static_cast<std::ptrdiff_t>(rel));
                again = true;
            }
        }
    }
}

}  // namespace pyadamas
