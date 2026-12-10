// opt/affine_ptr.cpp —— 仿射下标强度削减（R33）
//
// 问题（R32 结论，docs/arch/77-r32-nqueens-and-fuse.md）：nqueens 的检查链
// `cols[c] == 0 and d1[row+c] == 0 and d2[row-c+n] == 0` 里，`row+c` /
// `row-c+n` 每次迭代都重算（n = 12 时内层循环约 1010 万轮）。list_data_ptr
// 已经把 d1/d2 的 data 指针提到 callee-saved 缓存槽（raw_data_base），但
// 下标本身仍是「基址 + 每轮 5 条整数运算」，且这些下标 vreg 跨块被成功块
//（写回）使用 → 每轮还要占寄存器/落栈。手写 asm 版把它们降成「data +
// 不变量整数字段 * 8」，循环内的访问变成 1 条内存寻址（−52.8% 墙钟）。
//
// 变换（通用判据，fail-closed）——只对 list_data_ptr 已缓存 data 指针的
// raw_data_base 访问生效，把「缓存槽里存 data 指针」升级成「存派生指针」：
//   下标 = coef * iv + C，其中 coef 是 ±1、iv 是循环归纳变量（槽值每轮
//   `iv += K` 且循环内唯一一次写、写块支配回边块）、C 是循环不变量表达式
//   （由循环外定义的值与常量构成）。则：
//     coef = +1：缓存槽改存  P = data + C*8（循环前置块算一次，循环内不变）；
//                访问改写为  P[iv]           —— 寻址 1 条，iv 本来就在寄存器。
//     coef = -1：缓存槽改存  P = data + C*8 - iv*8（前置块按入口 iv 求值）；
//                在 iv 的写块里每轮 P -= K*8，访问改写为 P[0]。
//   改写后下标的整数运算与跨块 vreg 全部消失；原 index vreg 若只在被改写
//   的访问点使用，由末尾 fold_dce 清掉。
//
// 安全性：
//  * 只在该循环里该缓存槽**没有被重载**（循环内无 StoreSlot）时做 ——
//    data 指针在循环内不变，派生指针的前置初始值一直成立；
//  * 该缓存槽在循环内的**全部** raw 访问都必须能解析成同一个仿射式（否则
//    整组放弃，不做部分改写）；
//  * 归纳变量：循环内恰好一次写、该写是 `iv ± K`、写块支配唯一回边源块
//    ⇒ 每轮恰好执行一次；指针更新与 iv 写紧邻，二者同步；
//  * 不变量 C 的所有 vreg 定义块都支配循环前置块；
//  * 带异常 handler / 生成器的函数整段不做；循环必须有唯一前置块与唯一回边。
//
// flag：PYADAMAS_AFFINE_PTR（默认开，=0 逐字节回退；参与 modcache 指纹）。
#include "opt/detail.h"
#include "opt/loop_cfg.h"

#include <algorithm>
#include <cstdlib>
#include <unordered_map>
#include <vector>

namespace pyadamas {
namespace optdetail {
namespace {

using namespace loopcfg;

bool affine_ptr_on() {
    static const bool on = [] {
        const char* v = std::getenv("PYADAMAS_AFFINE_PTR");
        return !(v != nullptr && v[0] == '0' && v[1] == '\0');
    }();
    return on;
}

VReg alloc_v(IRFunction& fn, TypePtr ty) {
    VReg v = static_cast<VReg>(fn.vreg_ty.size());
    fn.vreg_ty.push_back(ty ? std::move(ty) : t_unknown());
    if (fn.vreg_nonneg.size() < fn.vreg_ty.size()) fn.vreg_nonneg.push_back(0);
    return v;
}

struct Term {
    int sign = 1;      // +1 / -1
    VReg v = kNoReg;   // 循环不变 vreg（cst 为 true 时无效）
    bool cst = false;
    int64_t imm = 0;
};

struct Aff {
    int coef = 0;               // iv 的系数：±1
    std::vector<Term> terms;    // 不变量部分（顺序敏感，用于结构相同判断）
};

bool same_aff(const Aff& x, const Aff& y) {
    if (x.coef != y.coef || x.terms.size() != y.terms.size()) return false;
    for (size_t i = 0; i < x.terms.size(); ++i) {
        const Term& a = x.terms[i];
        const Term& b = y.terms[i];
        if (a.sign != b.sign || a.cst != b.cst) return false;
        if (a.cst ? a.imm != b.imm : a.v != b.v) return false;
    }
    return true;
}

struct DefInfo {
    const Inst* inst = nullptr;
    int block = -1;
    int count = 0;
};

// 把 v 解析成 coef*iv + 不变量项。失败返回 false（该访问组整组放弃）。
bool parse_into(VReg v, int sign, const std::vector<DefInfo>& defs,
                const std::vector<char>& in_loop, int iv_slot, Aff* out, int depth) {
    if (depth > 8 || v == kNoReg || v >= defs.size()) return false;
    const DefInfo& d = defs[v];
    if (d.count != 1) return false;
    const Inst& in = *d.inst;
    if (in.op == IrOp::ConstInt) {
        out->terms.push_back(Term{sign, kNoReg, true, in.imm});
        return true;
    }
    if (in.op == IrOp::LoadSlot && in.idx == iv_slot) {
        out->coef += sign;
        return true;
    }
    if (in.op == IrOp::Bin && in.ty && !ir_is_float(in.ty) &&
        (in.bop == BinKind::Add || in.bop == BinKind::Sub)) {
        if (!parse_into(in.a, sign, defs, in_loop, iv_slot, out, depth + 1)) return false;
        return parse_into(in.b, in.bop == BinKind::Sub ? -sign : sign, defs, in_loop,
                          iv_slot, out, depth + 1);
    }
    // 循环不变量：定义在循环外的 vreg（循环内没有重新定义）。
    if (d.block >= 0 && !in_loop[static_cast<size_t>(d.block)]) {
        out->terms.push_back(Term{sign, v, false, 0});
        return true;
    }
    return false;
}

struct Access {
    int blk = -1;
    size_t idx = 0;
    Aff aff;
};

// 一次循环变换的全部编辑：块内「某位置之前插入」与「替换该位置指令」。
struct Edits {
    std::unordered_map<long long, std::vector<Inst>> before;
    std::unordered_map<long long, Inst> repl;
    static long long key(int blk, size_t pos) {
        return static_cast<long long>(blk) * 1000000LL + static_cast<long long>(pos);
    }
    void add_before(int blk, size_t pos, Inst in) {
        before[key(blk, pos)].push_back(std::move(in));
    }
};

Inst mk_load_slot(int slot, VReg dst) {
    Inst i;
    i.op = IrOp::LoadSlot;
    i.idx = slot;
    i.dst = dst;
    i.ty = t_int();
    return i;
}

Inst mk_const(int64_t imm, VReg dst) {
    Inst i;
    i.op = IrOp::ConstInt;
    i.imm = imm;
    i.dst = dst;
    i.ty = t_int();
    return i;
}

Inst mk_bin(BinKind op, VReg a, VReg b, VReg dst) {
    Inst i;
    i.op = IrOp::Bin;
    i.bop = op;
    i.a = a;
    i.b = b;
    i.dst = dst;
    i.ty = t_int();
    return i;
}

Inst mk_store_slot(int slot, VReg v) {
    Inst i;
    i.op = IrOp::StoreSlot;
    i.idx = slot;
    i.a = v;
    return i;
}

bool apply_edits(IRFunction& fn, Edits& e) {
    if (e.before.empty() && e.repl.empty()) return false;
    for (int b = 0; b < static_cast<int>(fn.blocks.size()); ++b) {
        auto& insts = fn.blocks[static_cast<size_t>(b)].insts;
        std::vector<Inst> nin;
        nin.reserve(insts.size() + 8);
        for (size_t i = 0; i < insts.size(); ++i) {
            const long long k = Edits::key(b, i);
            auto bit = e.before.find(k);
            if (bit != e.before.end())
                for (Inst& x : bit->second) nin.push_back(std::move(x));
            auto rit = e.repl.find(k);
            if (rit != e.repl.end()) nin.push_back(std::move(rit->second));
            else nin.push_back(std::move(insts[i]));
        }
        insts = std::move(nin);
    }
    return true;
}

// 对单个自然循环做仿射指针变换。pure 分析 + 编辑；成功返回 true。
bool transform_loop(IRFunction& fn, int h, const std::vector<char>& body, const Cfg& g,
                    const std::vector<DomSet>& dom, const std::vector<DefInfo>& defs) {
    const int nb = static_cast<int>(fn.blocks.size());
    const int ns = static_cast<int>(fn.slot_ty.size());
    // ── 唯一前置块 / 唯一回边 ──
    int pre = -1;
    int npre = 0;
    for (int b = 0; b < nb; ++b) {
        if (body[static_cast<size_t>(b)]) continue;
        const auto& insts = fn.blocks[static_cast<size_t>(b)].insts;
        if (insts.empty()) continue;
        const Inst& last = insts.back();
        const bool to_h = (last.op == IrOp::Jump && last.target == h) ||
                          (last.op == IrOp::Branch &&
                           (last.target == h || last.target2 == h));
        if (to_h) {
            pre = b;
            ++npre;
        }
    }
    if (pre < 0 || npre != 1) return false;
    int latch = -1;
    int nback = 0;
    for (int b = 0; b < nb; ++b) {
        if (!body[static_cast<size_t>(b)] || b == h) continue;
        const auto& insts = fn.blocks[static_cast<size_t>(b)].insts;
        if (insts.empty()) continue;
        const Inst& last = insts.back();
        const bool to_h = (last.op == IrOp::Jump && last.target == h) ||
                          (last.op == IrOp::Branch &&
                           (last.target == h || last.target2 == h));
        if (to_h) {
            latch = b;
            ++nback;
        }
    }
    if (nback != 1) return false;
    // 头块恰好两条入边（pre → h、latch → h）。
    if (g.pred[static_cast<size_t>(h)].size() != 2) return false;

    // ── 归纳变量：循环内唯一写 + 形如 iv ± K + 写块支配回边块 ──
    std::unordered_map<int, std::pair<int, size_t>> store_at;
    std::unordered_map<int, int> store_cnt;
    for (int b = 0; b < nb; ++b) {
        if (!body[static_cast<size_t>(b)]) continue;
        const auto& insts = fn.blocks[static_cast<size_t>(b)].insts;
        for (size_t i = 0; i < insts.size(); ++i) {
            const Inst& in = insts[i];
            if (in.op != IrOp::StoreSlot || in.idx < 0 || in.idx >= ns) continue;
            ++store_cnt[in.idx];
            store_at[in.idx] = {b, i};
        }
    }
    int iv = -1;
    int64_t step = 0;
    int iv_store_blk = -1;
    size_t iv_store_idx = 0;
    auto is_int_ty = [](const TypePtr& t) {
        return t && (t->kind == TyKind::Int || t->kind == TyKind::Bool);
    };
    for (const auto& [slot, cnt] : store_cnt) {
        if (cnt != 1) continue;
        if (slot < 0 || slot >= ns || !is_int_ty(fn.slot_ty[static_cast<size_t>(slot)])) continue;
        const auto [sb, si] = store_at[slot];
        const Inst& st = fn.blocks[static_cast<size_t>(sb)].insts[si];
        const VReg v = st.a;
        if (v == kNoReg || v >= defs.size() || defs[v].count != 1) continue;
        const Inst& bin = *defs[v].inst;
        if (bin.op != IrOp::Bin || !is_int_ty(bin.ty)) continue;
        auto iv_load = [&](VReg x) {
            if (x == kNoReg || x >= defs.size() || defs[x].count != 1) return false;
            const Inst& ld = *defs[x].inst;
            return ld.op == IrOp::LoadSlot && ld.idx == slot;
        };
        auto const_val = [&](VReg x, int64_t* k) {
            if (x == kNoReg || x >= defs.size() || defs[x].count != 1) return false;
            const Inst& c = *defs[x].inst;
            if (c.op != IrOp::ConstInt) return false;
            *k = c.imm;
            return true;
        };
        int64_t k = 0;
        bool ok = false;
        if (bin.bop == BinKind::Add || bin.bop == BinKind::Sub) {
            int64_t c = 0;
            if (iv_load(bin.a) && const_val(bin.b, &c)) {
                k = bin.bop == BinKind::Add ? c : -c;
                ok = true;
            } else if (bin.bop == BinKind::Add && iv_load(bin.b) && const_val(bin.a, &c)) {
                k = c;
                ok = true;
            }
        }
        if (!ok || k == 0) continue;
        // dom_has(dom, x, y) = 「y 支配 x」；要求 iv 写块支配唯一回边源块。
        if (!dom_has(dom, latch, sb)) continue;
        iv = slot;
        step = k;
        iv_store_blk = sb;
        iv_store_idx = si;
        break;
    }
    if (iv < 0) return false;

    // ── raw 访问分组：按 data 缓存槽 ──
    std::unordered_map<int, std::vector<Access>> groups;
    std::unordered_map<int, bool> bad;
    for (int b = 0; b < nb; ++b) {
        if (!body[static_cast<size_t>(b)]) continue;
        for (const Inst& in : fn.blocks[static_cast<size_t>(b)].insts)
            if (in.op == IrOp::StoreSlot && in.idx >= 0 && in.idx < ns &&
                static_cast<size_t>(in.idx) < fn.slot_data_cache.size() &&
                fn.slot_data_cache[static_cast<size_t>(in.idx)] != 0)
                bad[in.idx] = true;  // 循环内重载 ⇒ 派生指针失效
    }
    for (int b = 0; b < nb; ++b) {
        if (!body[static_cast<size_t>(b)]) continue;
        const auto& insts = fn.blocks[static_cast<size_t>(b)].insts;
        for (size_t i = 0; i < insts.size(); ++i) {
            const Inst& in = insts[i];
            if ((in.op != IrOp::IndexLoadUnchecked && in.op != IrOp::IndexStoreUnchecked) ||
                !in.raw_data_base)
                continue;
            int s = -1;
            if (in.a != kNoReg && in.a < defs.size() && defs[in.a].count == 1) {
                const Inst& ld = *defs[in.a].inst;
                if (ld.op == IrOp::LoadSlot && ld.idx >= 0 && ld.idx < ns &&
                    static_cast<size_t>(ld.idx) < fn.slot_data_cache.size() &&
                    fn.slot_data_cache[static_cast<size_t>(ld.idx)] != 0 &&
                    body[static_cast<size_t>(defs[in.a].block)])
                    s = ld.idx;
            }
            if (s < 0) continue;
            Aff aff;
            if (!parse_into(in.b, 1, defs, body, iv, &aff, 0) ||
                (aff.coef != 1 && aff.coef != -1) || aff.terms.size() > 4) {
                bad[s] = true;
                continue;
            }
            Access a;
            a.blk = b;
            a.idx = i;
            a.aff = std::move(aff);
            groups[s].push_back(std::move(a));
        }
    }
    if (groups.empty()) return false;

    Edits e;
    bool changed = false;
    for (auto& [s, accs] : groups) {
        if (bad.count(s) || accs.empty()) continue;
        const Aff& aff = accs.front().aff;
        bool same = true;
        for (const Access& a : accs)
            if (!same_aff(a.aff, aff)) same = false;
        if (!same) continue;
        // coef=+1 且无不变量项：data 指针本身，已是 1 条寻址 —— 不改。
        if (aff.coef == 1 && aff.terms.empty()) continue;
        // 不变量项的定义必须支配前置块。
        bool terms_ok = true;
        for (const Term& t : aff.terms) {
            if (t.cst) continue;
            if (t.v == kNoReg || t.v >= defs.size() || defs[t.v].count != 1 ||
                defs[t.v].block < 0 || !dom_has(dom, pre, defs[t.v].block)) {
                terms_ok = false;
                break;
            }
            // iv 自己出现在不变量项里 = 解析出错，保守拒绝。
            if (static_cast<int>(t.v) == iv) terms_ok = false;
        }
        if (!terms_ok) continue;
        // 前置块里该缓存槽恰好一次 StoreSlot（data 指针），且循环内没有其它写。
        int pre_store = -1;
        int pre_store_cnt = 0;
        {
            const auto& insts = fn.blocks[static_cast<size_t>(pre)].insts;
            for (int i = 0; i < static_cast<int>(insts.size()); ++i) {
                const Inst& in = insts[static_cast<size_t>(i)];
                if (in.op == IrOp::StoreSlot && in.idx == s) {
                    pre_store = i;
                    ++pre_store_cnt;
                }
            }
        }
        if (pre_store_cnt != 1) continue;
        const Inst& data_store = fn.blocks[static_cast<size_t>(pre)].insts
                                     [static_cast<size_t>(pre_store)];
        const VReg data_vreg = data_store.a;
        if (data_vreg == kNoReg) continue;
        // 指针位移（= coef * step * 8）必须落在 imm32 内。
        const int64_t delta = static_cast<int64_t>(aff.coef) * step * 8;
        if (delta < INT32_MIN || delta > INT32_MAX) continue;

        // ── 前置块：初始化派生指针 ──
        std::vector<Inst> init;
        VReg acc = kNoReg;
        for (const Term& t : aff.terms) {
            VReg v = t.v;
            if (t.cst) {
                v = alloc_v(fn, t_int());
                init.push_back(mk_const(t.imm, v));
            }
            if (acc == kNoReg) {
                if (t.sign > 0) {
                    acc = v;
                } else {
                    VReg z = alloc_v(fn, t_int());
                    init.push_back(mk_const(0, z));
                    VReg nv = alloc_v(fn, t_int());
                    init.push_back(mk_bin(BinKind::Sub, z, v, nv));
                    acc = nv;
                }
            } else {
                VReg nv = alloc_v(fn, t_int());
                init.push_back(mk_bin(t.sign > 0 ? BinKind::Add : BinKind::Sub, acc, v, nv));
                acc = nv;
            }
        }
        VReg off = kNoReg;
        if (acc != kNoReg) {
            VReg eight = alloc_v(fn, t_int());
            init.push_back(mk_const(8, eight));
            off = alloc_v(fn, t_int());
            init.push_back(mk_bin(BinKind::Mul, acc, eight, off));
        }
        VReg ptr = data_vreg;
        if (off != kNoReg) {
            VReg nv = alloc_v(fn, t_int());
            init.push_back(mk_bin(BinKind::Add, ptr, off, nv));
            ptr = nv;
        }
        if (aff.coef == -1) {
            VReg ivv = alloc_v(fn, t_int());
            init.push_back(mk_load_slot(iv, ivv));
            VReg eight = alloc_v(fn, t_int());
            init.push_back(mk_const(8, eight));
            VReg ivb = alloc_v(fn, t_int());
            init.push_back(mk_bin(BinKind::Mul, ivv, eight, ivb));
            VReg nv = alloc_v(fn, t_int());
            init.push_back(mk_bin(BinKind::Sub, ptr, ivb, nv));
            ptr = nv;
        }
        init.push_back(mk_store_slot(s, ptr));
        for (Inst& x : init) e.add_before(pre, static_cast<size_t>(pre_store) + 1, std::move(x));

        // ── 访问点改写 ──
        for (const Access& a : accs) {
            const Inst& old = fn.blocks[static_cast<size_t>(a.blk)].insts[a.idx];
            VReg pv = alloc_v(fn, t_int());
            e.add_before(a.blk, a.idx, mk_load_slot(s, pv));
            Inst repl = old;
            repl.a = pv;
            repl.raw_data_base = true;
            if (aff.coef == 1) {
                VReg ivv = alloc_v(fn, t_int());
                e.add_before(a.blk, a.idx, mk_load_slot(iv, ivv));
                repl.b = ivv;
            } else {
                VReg z = alloc_v(fn, t_int());
                e.add_before(a.blk, a.idx, mk_const(0, z));
                repl.b = z;
            }
            e.repl[Edits::key(a.blk, a.idx)] = std::move(repl);
        }

        // ── coef = -1：在 iv 写块里每轮推进指针 ──
        if (aff.coef == -1) {
            VReg t = alloc_v(fn, t_int());
            e.add_before(iv_store_blk, iv_store_idx + 1, mk_load_slot(s, t));
            VReg d = alloc_v(fn, t_int());
            e.add_before(iv_store_blk, iv_store_idx + 1, mk_const(delta, d));
            VReg nv = alloc_v(fn, t_int());
            e.add_before(iv_store_blk, iv_store_idx + 1, mk_bin(BinKind::Add, t, d, nv));
            e.add_before(iv_store_blk, iv_store_idx + 1, mk_store_slot(s, nv));
        }
        changed = true;
    }
    if (!changed) return false;
    return apply_edits(fn, e);
}

}  // namespace

bool affine_ptr_function(IRFunction& fn) {
    if (!affine_ptr_on()) return false;
    if (fn.has_handlers || fn.is_generator) return false;
    const int nb0 = static_cast<int>(fn.blocks.size());
    if (nb0 < 3 || fn.slot_ty.empty()) return false;
    bool any = false;
    // 每轮只改一个循环，改完重算 CFG/支配/定义表（循环数很少）。
    for (int round = 0; round < 8; ++round) {
        const int nb = static_cast<int>(fn.blocks.size());
        const Cfg g = build_cfg(fn);
        const std::vector<DomSet> dom = compute_dom(g);
        std::vector<DefInfo> defs(fn.vreg_ty.size());
        for (int b = 0; b < nb; ++b)
            for (const Inst& in : fn.blocks[static_cast<size_t>(b)].insts)
                if (in.dst != kNoReg && in.dst < defs.size()) {
                    DefInfo& d = defs[in.dst];
                    d.inst = &in;
                    d.block = b;
                    ++d.count;
                }
        struct Loop {
            int h = -1;
            std::vector<char> body;
        };
        std::vector<Loop> loops;
        std::vector<char> seen(static_cast<size_t>(nb), 0);
        for (int n = 0; n < nb; ++n) {
            if (!g.reach[static_cast<size_t>(n)]) continue;
            for (int h : g.succ[static_cast<size_t>(n)]) {
                if (h < 0 || h >= nb || !dom_has(dom, n, h)) continue;
                if (seen[static_cast<size_t>(h)]) continue;
                seen[static_cast<size_t>(h)] = 1;
                Loop L;
                L.h = h;
                L.body.assign(static_cast<size_t>(nb), 0);
                L.body[static_cast<size_t>(h)] = 1;
                std::vector<int> work{n};
                while (!work.empty()) {
                    const int x = work.back();
                    work.pop_back();
                    if (x == h || L.body[static_cast<size_t>(x)]) continue;
                    L.body[static_cast<size_t>(x)] = 1;
                    for (int p : g.pred[static_cast<size_t>(x)]) work.push_back(p);
                }
                loops.push_back(std::move(L));
            }
        }
        if (loops.empty()) break;
        std::stable_sort(loops.begin(), loops.end(), [](const Loop& a, const Loop& b) {
            size_t ca = 0;
            size_t cb = 0;
            for (char c : a.body) ca += c ? 1u : 0u;
            for (char c : b.body) cb += c ? 1u : 0u;
            return ca != cb ? ca < cb : a.h < b.h;
        });
        bool did = false;
        for (const Loop& L : loops) {
            if (transform_loop(fn, L.h, L.body, g, dom, defs)) {
                did = true;
                break;
            }
        }
        if (!did) break;
        any = true;
    }
    if (any) fn.rebuild_use_def();
    return any;
}

}  // namespace optdetail
}  // namespace pyadamas