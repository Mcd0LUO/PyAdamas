// opt/loop_ptr.cpp —— list data 指针提升（R26，docs/arch/66-r25-results.md §3）
//
// 从 opt/loop.cpp 拆出（文件行数硬限 1200）。pass 语义见下方注释；本文件只
// 承载这一个 pass，避免 loop.cpp 继续膨胀。
#include "opt/detail.h"
#include "opt/loop_cfg.h"

#include <algorithm>
#include <cstdlib>
#include <vector>

namespace pyadamas {
namespace optdetail {

using namespace loopcfg;

// ── list data 指针提升（R26）────────────────────────────────────
//
// 问题（docs/arch/66-r25-results.md §3 的定量）：nqueens 每次 cols[c] 访问
// 都走「load 基址槽（list 对象指针）→ 从对象 +16 取 data 指针 → 元素」，
// 两级依赖链；Go 的 slice data 指针常驻 callee-saved，一次访问只有一级。
// 同一循环里同一 list 的多次访问共享同一个 data 指针，可以提到循环外。
//
// 形态：自然循环 L 里用同一堆槽 s 的下标访问点**全部**是 unchecked、且元素
// 确定是标量（int/bool，无 tag/RC 歧义）时：
//   1) 循环前置块：%P = load.slot s; %D = field.get %P+16; store.slot t, %D
//      （t = 新建槽，内容是 data 指针，不是引用 —— 无 RC/GC 语义）
//   2) 每个访问点前插一条 load.slot t（单次使用 → 后端别名成槽寄存器），
//      访问点的 a 改指它并打 Inst::raw_data_base，后端跳过 +16 那一级装载。
//   3) 循环体内每条调用之后重新执行 (1) 的三条：被调方可能 append 到同一个
//      list 对象（原地扩容会让 data 指针变）。这是唯一的失效点 —— 下标写入
//      不改变 data 指针（不扩容），load.slot s 在循环内不被写，GC 不移动
//      list 存储（runtime 的非移动 GC）。
// 正确性依据：任何路径上「t 的值」要么来自进入循环前的前置块，要么来自紧
// 跟调用的重载；两者都在任何使用之前，且调用之外没有别的东西能改 data 指针。
// 缓存槽由后端寄存器分配**优先**放进 callee-saved（IRFunction::slot_data_cache），
// 否则每次访问仍多一条栈装载，收益减半。
//
// flag：PYADAMAS_LIST_PTR（默认开，=0 逐字节回退；参与 modcache 指纹）。
// 结构判据（不做基准特判）：可改写访问 ≥ 2 且 ≥ 循环内调用数 + 1；每循环至多
// 3 个槽；同一槽只由最内层循环缓存一次。

namespace {

bool lp_is_call_op(IrOp op) {
    switch (op) {
        case IrOp::Call:
        case IrOp::CallRt:
        case IrOp::CallExtern:
        case IrOp::CallPtr:
        case IrOp::CallDirect:
        case IrOp::VCall:
        case IrOp::VCallStatic:
        case IrOp::SuperVCall:
        case IrOp::Setjmp:
            return true;
        default:
            return false;
    }
}

// 可以安全缓存的元素/值类型：确定是 int/bool —— 机器表示不可能是指针
//（无 GC/RC 语义），静态已知 → 无 unknown tag、无 float 位模式歧义。
bool lp_scalar_int_ty(const TypePtr& t) {
    return t && (t->kind == TyKind::Int || t->kind == TyKind::Bool);
}

// 这条调用能不能改任何 list 的存储（进而改 data 指针）？
// 判据复用模块级 shape_inert 分析（opt/intloop_bce.cpp）：一个函数被标
// inert ⇔ 它可达的代码里没有 list/dict/set 变更运行时调用、没有非直接
// 调用/外部调用/StoreGlobal/setjmp、没有堆值下标写入。这正好是「被调方
// 不可能 append/扩容任何 list」的保守充分条件 —— 满足时缓存值跨该调用
// 仍然有效，不需要重载。非直接调用（可能走到任意代码）一律按会失效处理。
bool lp_call_shapes_inert(const Inst& in, const std::vector<char>& inert) {
    if (in.op != IrOp::CallDirect) return false;
    if (in.idx < 0 || in.idx >= static_cast<int64_t>(inert.size())) return false;
    return inert[static_cast<size_t>(in.idx)] != 0;
}

// PYADAMAS_LIST_PTR_DIRECT（默认开；=0 逐字节回退）：循环体完全无调用时，
// data 指针直接产出跨块 vreg（而非 R26 的缓存槽），访问点 0 条装载。
bool list_ptr_direct_on() {
    static const bool on = [] {
        const char* v = std::getenv("PYADAMAS_LIST_PTR_DIRECT");
        return v != nullptr && v[0] == '1' && v[1] == '\0';
    }();
    return on;
}

}  // namespace

bool list_data_ptr_loop(IRFunction& fn, int h, const std::vector<char>& body,
                        const std::vector<char>& addr_taken,
                        const std::vector<int>& def_cnt,
                        const std::vector<char>& shape_inert,
                        std::vector<char>& handled, int& cache_budget) {
    const int nb = static_cast<int>(fn.blocks.size());
    const int ns = static_cast<int>(fn.slot_ty.size());
    // 唯一循环外前驱（前置块）；没有或有多个就放弃（插入点不唯一）。
    int pre = -1;
    int n_out = 0;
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
            ++n_out;
        }
    }
    if (pre < 0 || n_out != 1) return false;

    // 循环内堆槽 LoadSlot → vreg 的槽号。
    std::unordered_map<VReg, int> vreg_slot;
    for (int b = 0; b < nb; ++b) {
        if (!body[static_cast<size_t>(b)]) continue;
        for (const auto& in : fn.blocks[static_cast<size_t>(b)].insts) {
            if (in.op != IrOp::LoadSlot || in.dst == kNoReg) continue;
            // 多定义 vreg 的「这次」值不一定是这个 LoadSlot，不能按槽号改写。
            if (in.dst < static_cast<VReg>(def_cnt.size()) && def_cnt[in.dst] != 1) continue;
            if (in.idx < 0 || in.idx >= ns) continue;
            if (!ir_is_heap(fn.slot_ty[static_cast<size_t>(in.idx)])) continue;
            if (addr_taken[static_cast<size_t>(in.idx)]) continue;
            vreg_slot[in.dst] = in.idx;
        }
    }
    if (vreg_slot.empty()) return false;

    // 循环内的写槽 / 调用。
    std::vector<char> slot_written(static_cast<size_t>(ns), 0);
    std::vector<int> call_blocks;
    int n_calls = 0;
    for (int b = 0; b < nb; ++b) {
        if (!body[static_cast<size_t>(b)]) continue;
        bool has_call = false;
        for (const auto& in : fn.blocks[static_cast<size_t>(b)].insts) {
            if (in.op == IrOp::StoreSlot && in.idx >= 0 && in.idx < ns)
                slot_written[static_cast<size_t>(in.idx)] = 1;
            // 只有「可能改 list 存储」的调用才是缓存失效点（见
            // lp_call_shapes_inert）；形状惰性的直接调用不产生重载。
            if (lp_is_call_op(in.op) && !lp_call_shapes_inert(in, shape_inert)) {
                has_call = true;
                ++n_calls;
            }
        }
        if (has_call) call_blocks.push_back(b);
    }

    // 可改写访问点（块内指令下标）。
    std::vector<std::vector<std::pair<size_t, int>>> rewrites(static_cast<size_t>(nb));
    std::unordered_map<int, int> cand_cnt;
    for (int b = 0; b < nb; ++b) {
        if (!body[static_cast<size_t>(b)]) continue;
        const auto& insts = fn.blocks[static_cast<size_t>(b)].insts;
        for (size_t i = 0; i < insts.size(); ++i) {
            const Inst& in = insts[i];
            if (in.op != IrOp::IndexLoadUnchecked && in.op != IrOp::IndexStoreUnchecked)
                continue;
            if (in.a == kNoReg) continue;
            auto it = vreg_slot.find(in.a);
            if (it == vreg_slot.end()) continue;
            const int s = it->second;
            if (slot_written[static_cast<size_t>(s)]) continue;
            if (in.op == IrOp::IndexLoadUnchecked) {
                if (!lp_scalar_int_ty(in.ty)) continue;
            } else {
                // 只改「kind0 已证」的纯 mov 存储快路径（imm==1）：
                // 通用 unchecked 存储要读 list 对象的 kind 元数据，裸 data
                // 指针拿不到对象。
                if (in.imm != 1) continue;
                TypePtr vt = in.c < fn.vreg_ty.size() ? fn.vreg_ty[in.c] : nullptr;
                if (!lp_scalar_int_ty(vt)) continue;
            }
            rewrites[static_cast<size_t>(b)].push_back({i, s});
            ++cand_cnt[s];
        }
    }

    // 资格：(a) 未被别的（更内层）循环缓存过；(b) 可改写访问 ≥ 2；
    // (c) 收益摊得平调用后的重载：访问数 ≥ 调用数 + 1。
    std::vector<int> cands;
    for (const auto& [s, c] : cand_cnt) {
        if (s >= static_cast<int>(handled.size()) || handled[static_cast<size_t>(s)])
            continue;
        if (c < 2 || c < n_calls + 1) continue;
        cands.push_back(s);
    }
    if (cands.empty()) return false;
    std::sort(cands.begin(), cands.end(), [&](int a, int b) {
        const int ca = cand_cnt[a];
        const int cb = cand_cnt[b];
        return ca != cb ? ca > cb : a < b;
    });
    constexpr int kMaxPerLoop = 3;
    if (static_cast<int>(cands.size()) > kMaxPerLoop) cands.resize(kMaxPerLoop);
    if (static_cast<int>(cands.size()) > cache_budget)
        cands.resize(static_cast<size_t>(cache_budget));
    if (cands.empty()) return false;
    cache_budget -= static_cast<int>(cands.size());

    std::unordered_map<int, int> t_of;  // 原槽 → data 指针缓存槽
    for (int s : cands) {
        const int t = fn.new_slot(t_int());
        fn.slot_data_cache.resize(fn.slot_ty.size(), 0);
        fn.slot_data_cache[static_cast<size_t>(t)] = 1;
        t_of[s] = t;
    }
    for (auto& rw : rewrites)
        std::erase_if(rw, [&](const auto& p) { return !t_of.contains(p.second); });

    auto alloc_v = [&](TypePtr ty) {
        VReg v = static_cast<VReg>(fn.vreg_ty.size());
        fn.vreg_ty.push_back(ty ? ty : t_unknown());
        if (fn.vreg_nonneg.size() < fn.vreg_ty.size()) fn.vreg_nonneg.push_back(0);
        return v;
    };
    // 「取一次 data 指针并写进缓存槽 t」的三条。
    auto cache_seq = [&](int s) {
        std::vector<Inst> out;
        VReg p = alloc_v(fn.slot_ty[static_cast<size_t>(s)]);
        Inst ld;
        ld.op = IrOp::LoadSlot;
        ld.idx = s;
        ld.dst = p;
        ld.ty = fn.slot_ty[static_cast<size_t>(s)];
        out.push_back(std::move(ld));
        VReg d = alloc_v(t_int());
        Inst fl;
        fl.op = IrOp::FieldLoad;
        fl.a = p;
        fl.imm = 16;
        fl.fwidth = 8;
        fl.dst = d;
        fl.ty = t_int();
        out.push_back(std::move(fl));
        Inst st;
        st.op = IrOp::StoreSlot;
        st.idx = t_of[s];
        st.a = d;
        out.push_back(std::move(st));
        return out;
    };

    // ── 1) 访问点改写（先做，按原始下标；后面插重载不依赖下标） ──
    for (int b = 0; b < nb; ++b) {
        if (rewrites[static_cast<size_t>(b)].empty()) continue;
        auto& insts = fn.blocks[static_cast<size_t>(b)].insts;
        auto& rw = rewrites[static_cast<size_t>(b)];
        std::vector<Inst> nin;
        nin.reserve(insts.size() + rw.size());
        size_t ri = 0;
        for (size_t i = 0; i < insts.size(); ++i) {
            if (ri < rw.size() && rw[ri].first == i) {
                const int t = t_of[rw[ri].second];
                VReg tv = alloc_v(t_int());
                Inst ld;
                ld.op = IrOp::LoadSlot;
                ld.idx = t;
                ld.dst = tv;
                ld.ty = t_int();
                nin.push_back(std::move(ld));
                Inst op = insts[i];
                op.a = tv;
                op.raw_data_base = true;
                nin.push_back(std::move(op));
                ++ri;
            } else {
                nin.push_back(insts[i]);
            }
        }
        insts = std::move(nin);
    }

    // ── 2) 前置块初始化 ──
    {
        auto& insts = fn.blocks[static_cast<size_t>(pre)].insts;
        std::vector<Inst> add;
        for (int s : cands) {
            auto seq = cache_seq(s);
            add.insert(add.end(), seq.begin(), seq.end());
        }
        const auto pos = insts.end() - 1;  // 终止指令之前
        insts.insert(pos, add.begin(), add.end());
    }

    // ── 3) 循环内每条调用之后重载（失效点） ──
    for (int b : call_blocks) {
        const auto& src = fn.blocks[static_cast<size_t>(b)].insts;
        std::vector<Inst> nin;
        nin.reserve(src.size() + static_cast<size_t>(cands.size()) * 3 * 2);
        for (const auto& in : src) {
            nin.push_back(in);
            if (!lp_is_call_op(in.op)) continue;
            if (is_terminator(in)) continue;  // 不返回的调用：后面没有使用者
            if (lp_call_shapes_inert(in, shape_inert)) continue;  // 形状惰性：data 指针不变
            for (int s : cands) {
                auto seq = cache_seq(s);
                nin.insert(nin.end(), seq.begin(), seq.end());
            }
        }
        fn.blocks[static_cast<size_t>(b)].insts = std::move(nin);
    }

    for (int s : cands) handled[static_cast<size_t>(s)] = 1;
    return true;
}

// ── list data 指针直接提升（R40 qsim17；E1 的 RA 协同版）────────────
//
// R26 的缓存槽模式每次访问仍有一条「load.slot 缓存槽」，且访问数 <2 的
// 循环不覆盖。本模式对**循环体内完全没有调用**的热循环：data 指针不会
// 在循环内失效，不需要缓存槽 —— 直接在前置块产出跨块 data 指针 vreg，
// 访问点拿它当裸基址（0 条装载）；前置块复用已有的同槽 load.slot，只多
// 一条 field.load。新 vreg 依赖 PYADAMAS_RA_CALLER 放进 caller-saved
//（循环无调用 ⇒ 活跃区段无破坏点）；若落栈，前置块 store/reload 会把
// 收益吃光（R39 E1 判负的根因）。
//
// 资格：循环体零调用；槽未写、未取地址；该槽在循环内的**全部**访问都可
// 改写；前置块已有同槽 load.slot（复用它，避免前置块新增装载）且不写该
// 槽；每循环 <=2、每函数 <=2（caller 池大小）。R26 缓存槽命中的槽跳过。
bool list_data_ptr_direct_loop(IRFunction& fn, int h, const std::vector<char>& body,
                               const std::vector<char>& addr_taken,
                               const std::vector<char>& reach,
                               std::vector<int>& def_cnt,
                               std::vector<char>& handled, int& direct_budget) {
    const int nb = static_cast<int>(fn.blocks.size());
    const int ns = static_cast<int>(fn.slot_ty.size());
    int pre = -1;
    int n_out = 0;
    for (int b = 0; b < nb; ++b) {
        if (body[static_cast<size_t>(b)]) continue;
        // 只数**可达**的循环外前驱：降级器会留下不可达的死块，它们也有
        // 指向循环头的边，但不参与执行（否则前置块永远不唯一）。
        if (b >= static_cast<int>(reach.size()) || !reach[static_cast<size_t>(b)])
            continue;
        const auto& insts = fn.blocks[static_cast<size_t>(b)].insts;
        if (insts.empty()) continue;
        const Inst& last = insts.back();
        const bool to_h = (last.op == IrOp::Jump && last.target == h) ||
                          (last.op == IrOp::Branch &&
                           (last.target == h || last.target2 == h));
        if (to_h) {
            pre = b;
            ++n_out;
        }
    }
    if (pre < 0 || n_out != 1) return false;

    // 循环体内必须完全没有调用：caller-saved 变量池只在无调用区域有效。
    for (int b = 0; b < nb; ++b) {
        if (!body[static_cast<size_t>(b)]) continue;
        for (const auto& in : fn.blocks[static_cast<size_t>(b)].insts)
            if (lp_is_call_op(in.op)) return false;
    }

    // 循环内 load.slot → 槽号（同 list_data_ptr_loop 判据）。
    std::unordered_map<VReg, int> vreg_slot;
    for (int b = 0; b < nb; ++b) {
        if (!body[static_cast<size_t>(b)]) continue;
        for (const auto& in : fn.blocks[static_cast<size_t>(b)].insts) {
            if (in.op != IrOp::LoadSlot || in.dst == kNoReg) continue;
            if (in.dst < static_cast<VReg>(def_cnt.size()) && def_cnt[in.dst] != 1)
                continue;
            if (in.idx < 0 || in.idx >= ns) continue;
            if (!ir_is_heap(fn.slot_ty[static_cast<size_t>(in.idx)])) continue;
            if (addr_taken[static_cast<size_t>(in.idx)]) continue;
            vreg_slot[in.dst] = in.idx;
        }
    }
    if (vreg_slot.empty()) return false;

    std::vector<char> slot_written(static_cast<size_t>(ns), 0);
    for (int b = 0; b < nb; ++b) {
        if (!body[static_cast<size_t>(b)]) continue;
        for (const auto& in : fn.blocks[static_cast<size_t>(b)].insts)
            if (in.op == IrOp::StoreSlot && in.idx >= 0 && in.idx < ns)
                slot_written[static_cast<size_t>(in.idx)] = 1;
    }

    // 元素类型放宽：元素装载本身语义不变（基址换裸 data），只需排除机器
    // 表示有歧义的类型（float 位模式 / unknown tag / optional / 窄定宽整数）。
    auto elem_ok = [](const TypePtr& t) {
        if (!t) return false;
        switch (t->kind) {
            case TyKind::Float:
            case TyKind::Unknown:
            case TyKind::Optional:
            case TyKind::I8:
            case TyKind::I16:
            case TyKind::I32:
            case TyKind::U8:
            case TyKind::U16:
            case TyKind::U32:
                return false;
            default:
                return true;
        }
    };

    std::vector<std::vector<std::pair<size_t, int>>> rewrites(
        static_cast<size_t>(nb));
    std::unordered_map<int, int> cand_cnt;
    std::unordered_map<int, int> access_cnt;
    for (int b = 0; b < nb; ++b) {
        if (!body[static_cast<size_t>(b)]) continue;
        const auto& insts = fn.blocks[static_cast<size_t>(b)].insts;
        for (size_t i = 0; i < insts.size(); ++i) {
            const Inst& in = insts[i];
            if (in.op != IrOp::IndexLoadUnchecked && in.op != IrOp::IndexStoreUnchecked)
                continue;
            if (in.a == kNoReg) continue;
            auto it = vreg_slot.find(in.a);
            if (it == vreg_slot.end()) continue;
            const int s = it->second;
            ++access_cnt[s];
            if (slot_written[static_cast<size_t>(s)]) continue;
            if (in.op == IrOp::IndexLoadUnchecked) {
                if (!elem_ok(in.ty)) continue;
            } else if (in.imm != 1) {
                continue;
            } else {
                TypePtr vt = in.c < fn.vreg_ty.size() ? fn.vreg_ty[in.c] : nullptr;
                if (!lp_scalar_int_ty(vt)) continue;
            }
            rewrites[static_cast<size_t>(b)].push_back({i, s});
            ++cand_cnt[s];
        }
    }
    if (cand_cnt.empty()) return false;

    // 前置块：同槽已有 load.slot 才做（复用它当 field.load 的基址）。
    std::vector<VReg> pre_base(static_cast<size_t>(ns), kNoReg);
    std::vector<char> pre_store(static_cast<size_t>(ns), 0);
    {
        const auto& insts = fn.blocks[static_cast<size_t>(pre)].insts;
        for (const auto& in : insts)
            if (in.op == IrOp::StoreSlot && in.idx >= 0 && in.idx < ns)
                pre_store[static_cast<size_t>(in.idx)] = 1;
        for (size_t i = insts.size(); i-- > 0;) {
            const Inst& in = insts[i];
            if (in.op != IrOp::LoadSlot || in.dst == kNoReg) continue;
            if (in.idx < 0 || in.idx >= ns) continue;
            if (in.dst >= static_cast<VReg>(def_cnt.size()) || def_cnt[in.dst] != 1)
                continue;
            pre_base[static_cast<size_t>(in.idx)] = in.dst;
        }
    }

    std::vector<int> cands;
    for (const auto& [s, c] : cand_cnt) {
        (void)c;
        if (s < 0 || s >= ns) continue;
        if (handled[static_cast<size_t>(s)]) continue;
        if (access_cnt[s] != cand_cnt[s]) continue;  // 存在不可改写的访问
        if (slot_written[static_cast<size_t>(s)]) continue;
        if (pre_store[static_cast<size_t>(s)]) continue;
        if (pre_base[static_cast<size_t>(s)] == kNoReg) continue;
        cands.push_back(s);
    }
    if (cands.empty()) return false;
    std::sort(cands.begin(), cands.end(), [&](int a, int b) {
        const int ca = cand_cnt[a];
        const int cb = cand_cnt[b];
        return ca != cb ? ca > cb : a < b;
    });
    constexpr int kMaxDirectPerLoop = 2;
    if (static_cast<int>(cands.size()) > kMaxDirectPerLoop)
        cands.resize(kMaxDirectPerLoop);
    if (static_cast<int>(cands.size()) > direct_budget)
        cands.resize(static_cast<size_t>(direct_budget));
    if (cands.empty()) return false;
    direct_budget -= static_cast<int>(cands.size());

    auto alloc_v = [&](TypePtr ty) {
        VReg v = static_cast<VReg>(fn.vreg_ty.size());
        fn.vreg_ty.push_back(ty ? ty : t_unknown());
        if (fn.vreg_nonneg.size() < fn.vreg_ty.size()) fn.vreg_nonneg.push_back(0);
        def_cnt.push_back(1);
        return v;
    };

    // 1) 前置块：%D = field.load %base+16（data 指针，裸整数）。
    std::vector<Inst> add;
    std::unordered_map<int, VReg> d_of;
    for (int s : cands) {
        const VReg d = alloc_v(t_int());
        Inst fl;
        fl.op = IrOp::FieldLoad;
        fl.a = pre_base[static_cast<size_t>(s)];
        fl.imm = 16;
        fl.fwidth = 8;
        fl.dst = d;
        fl.ty = t_int();
        add.push_back(std::move(fl));
        d_of[s] = d;
    }
    {
        auto& insts = fn.blocks[static_cast<size_t>(pre)].insts;
        insts.insert(insts.end() - 1, add.begin(), add.end());
    }

    // 2) 访问点改写：a 换成 D，打 raw_data_base，0 条装载。
    std::vector<VReg> body_bases;
    for (int b = 0; b < nb; ++b) {
        if (rewrites[static_cast<size_t>(b)].empty()) continue;
        auto& insts = fn.blocks[static_cast<size_t>(b)].insts;
        for (const auto& [i, s] : rewrites[static_cast<size_t>(b)]) {
            Inst& op = insts[i];
            body_bases.push_back(op.a);
            op.a = d_of[s];
            op.raw_data_base = true;
        }
    }

    // 3) 原 base 的 load.slot 若已无使用者就删掉（省掉每轮一条装载）。
    std::unordered_map<VReg, int> remain;
    for (VReg v : body_bases) remain.emplace(v, 0);
    for (const auto& blk : fn.blocks) {
        auto bump = [&](VReg r) {
            if (r == kNoReg) return;
            auto it = remain.find(r);
            if (it != remain.end()) ++it->second;
        };
        for (const auto& in : blk.insts) {
            bump(in.a);
            bump(in.b);
            bump(in.c);
            for (VReg r : in.args) bump(r);
        }
    }
    for (auto& blk : fn.blocks)
        std::erase_if(blk.insts, [&](const Inst& in) {
            if (in.op != IrOp::LoadSlot || in.dst == kNoReg) return false;
            auto it = remain.find(in.dst);
            return it != remain.end() && it->second == 0;
        });

    for (int s : cands) handled[static_cast<size_t>(s)] = 1;
    return true;
}


bool list_data_ptr_function_impl(IRFunction& fn, const std::vector<char>& shape_inert) {
    if (fn.has_handlers || fn.is_generator) return false;
    const int nb0 = static_cast<int>(fn.blocks.size());
    const int ns0 = static_cast<int>(fn.slot_ty.size());
    if (nb0 < 3 || ns0 <= 0) return false;
    // 槽地址被取过 → 可能被间接写，不缓存。
    std::vector<char> addr_taken(static_cast<size_t>(ns0), 0);
    for (const auto& b : fn.blocks)
        for (const auto& in : b.insts)
            if (in.op == IrOp::SlotAddr && in.idx >= 0 && in.idx < ns0)
                addr_taken[static_cast<size_t>(in.idx)] = 1;

    const Cfg g = build_cfg(fn);
    const std::vector<DomSet> dom = compute_dom(g);

    // 自然循环：对每条「n → h 且 h 支配 n」的边，body = h + n 的反向可达。
    struct LoopInfo {
        int h = -1;
        std::vector<char> body;
    };
    std::vector<LoopInfo> loops;
    std::vector<char> seen(static_cast<size_t>(nb0), 0);
    for (int n = 0; n < nb0; ++n) {
        if (!g.reach[static_cast<size_t>(n)]) continue;
        for (int h : g.succ[static_cast<size_t>(n)]) {
            if (h < 0 || h >= nb0 || !dom_has(dom, n, h)) continue;
            if (seen[static_cast<size_t>(h)]) continue;
            seen[static_cast<size_t>(h)] = 1;
            LoopInfo li;
            li.h = h;
            li.body.assign(static_cast<size_t>(nb0), 0);
            li.body[static_cast<size_t>(h)] = 1;
            std::vector<int> work{n};
            while (!work.empty()) {
                const int x = work.back();
                work.pop_back();
                if (x == h || li.body[static_cast<size_t>(x)]) continue;
                li.body[static_cast<size_t>(x)] = 1;
                for (int p : g.pred[static_cast<size_t>(x)]) work.push_back(p);
            }
            loops.push_back(std::move(li));
        }
    }
    if (loops.empty()) return false;
    // 最内层（体最小）先处理：同一槽只由最内层循环缓存一次。
    std::stable_sort(loops.begin(), loops.end(), [](const LoopInfo& a, const LoopInfo& b) {
        size_t ca = 0;
        size_t cb = 0;
        for (char c : a.body) ca += c ? 1u : 0u;
        for (char c : b.body) cb += c ? 1u : 0u;
        return ca != cb ? ca < cb : a.h < b.h;
    });

    std::vector<char> handled(static_cast<size_t>(ns0), 0);
    // 单定义才安全改写（多定义 vreg 在不同点可能是别的值）。
    std::vector<int> def_cnt(fn.vreg_ty.size(), 0);
    for (const auto& b : fn.blocks)
        for (const auto& in : b.insts)
            if (in.dst != kNoReg && in.dst < static_cast<VReg>(def_cnt.size()))
                ++def_cnt[static_cast<size_t>(in.dst)];
    // 每函数最多 4 个缓存槽：留给其它变量至少 2 个 callee-saved。
    int cache_budget = 4;
    bool any = false;
    for (const auto& li : loops) {
        if (list_data_ptr_loop(fn, li.h, li.body, addr_taken, def_cnt, shape_inert,
                               handled, cache_budget))
            any = true;
    }
    // R40 qsim17：无调用循环的 data 指针直接提升（E1 的 RA 协同版）。
    // 跑在缓存槽模式之后：已被缓存槽覆盖的槽（handled）不重复做。
    if (list_ptr_direct_on()) {
        int direct_budget = 2;
        for (const auto& li : loops) {
            if (direct_budget <= 0) break;
            if (list_data_ptr_direct_loop(fn, li.h, li.body, addr_taken, g.reach,
                                          def_cnt, handled, direct_budget))
                any = true;
        }
    }
    return any;
}


}  // namespace optdetail

bool list_data_ptr_on() {
    static const bool on = [] {
        const char* v = std::getenv("PYADAMAS_LIST_PTR");
        return !(v != nullptr && v[0] == '0' && v[1] == '\0');
    }();
    return on;
}

bool list_data_ptr_function(IRFunction& fn, const std::vector<char>& shape_inert) {
    return optdetail::list_data_ptr_function_impl(fn, shape_inert);
}


}  // namespace pyadamas
