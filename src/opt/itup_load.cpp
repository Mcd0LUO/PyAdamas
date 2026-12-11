// opt/itup_load.cpp —— R39 E2：内联元组元素定偏移读（PYADAMAS_ITUP_LOAD，默认关，opt-in）
//
// 问题（docs/arch/85-r36-qsim12.md 的 E2 探针）：tuple 元素读今天走
//   movq 16(%tuple), %rdx   ; data 指针
//   movq 0(%rdx), %rax      ; 元素 0
//   addq 8(%rdx), %rax      ; 元素 1
// 定长小元组的 data 缓冲**内联在对象里**（PyAdamasList 之后，tuple 值指针
// +48 起；runtime/rt_internal.h 的 list_inline_at（内联缓冲 8 槽）），
// 所以元素地址可以固定偏移算，省掉 data 指针那一级装载与依赖链。
//
// 为什么需要 provenance：tuple 不总是内联 —— len>8 的元组/由 list 转换来的
// 元组 data 可能指向外部缓冲。这里只认「函数内可证内联」的值：
//   a) 本函数里由 tuple.new 且元素数 <= 8 构造（backend 的填充/通用路径都
//      走 pa_list_new(<=8) → 内联缓冲，append 不会扩容）；
//   b) 经 Mov / 槽位往返传播的内联元组；
//   c) 从本函数内构建的本地 list 槽读出、且该槽**所有**元素写入点都是内联
//      元组（append 的第二实参可证）、没有其它注入口（IndexStore/ListPrep/
//      任意调用/逃逸）的元组。b/c 的槽位/容器判据是流不敏感的「全称」，
//      只会少证不会错证；清空槽（store 0）不算注入。
// 满足后给 IndexLoadUnchecked 打 Inst::inline_tuple_base，后端按
// base+48+8*const_idx 直接寻址。
//
// flag：PYADAMAS_ITUP_LOAD（默认关，opt-in；=1 开；参与 modcache 指纹）。默认关的判定见 R39 报告：墙钟 −1.0~1.2%（3 窗）、18 例里只有 queue_sim asm 变化，已达到默认开门槛，但按 lead 时间盒的收尾口径先 opt-in，翻默认只需改这一行 + registry 的 default 列。
#include "opt/detail.h"

#include <cstdlib>
#include <unordered_map>
#include <vector>

namespace pyadamas {
namespace optdetail {
namespace {

// 元素装载走固定偏移 movq：浮点要 movsd、unknown 可能有 tag、定宽整数
// 有自己打包宽度 —— 这些都不在 E2 的范围里。
bool itup_elem_ty_ok(const TypePtr& t) {
    return t && t->kind != TyKind::Float && t->kind != TyKind::Unknown &&
           !is_fixed_int(t);
}

}  // namespace

bool inline_tuple_load_function_impl(IRFunction& fn) {
    if (!itup_load_on()) return false;
    if (fn.has_handlers || fn.is_generator || !fn.eh_regions.empty()) return false;
    const size_t nv = fn.vreg_ty.size();
    if (nv == 0) return false;
    const int ns = static_cast<int>(fn.slot_ty.size());

    // ── def 唯一性 / 使用点 / 槽写入源 ──
    std::vector<int> def_cnt(nv, 0);
    std::vector<const Inst*> def(nv, nullptr);
    std::vector<std::vector<const Inst*>> uses(nv);
    std::vector<std::vector<VReg>> slot_store_src(static_cast<size_t>(ns));
    std::vector<std::vector<VReg>> slot_load_dst(static_cast<size_t>(ns));
    std::vector<char> slot_addr(static_cast<size_t>(ns), 0);
    for (const auto& b : fn.blocks) {
        for (const auto& in : b.insts) {
            auto add_use = [&](VReg v) {
                if (v != kNoReg && v < nv) uses[v].push_back(&in);
            };
            add_use(in.a);
            add_use(in.b);
            add_use(in.c);
            for (VReg v : in.args) add_use(v);
            if (in.dst != kNoReg && in.dst < nv) {
                ++def_cnt[in.dst];
                def[in.dst] = &in;
            }
            if (in.op == IrOp::StoreSlot && in.idx >= 0 && in.idx < ns)
                slot_store_src[static_cast<size_t>(in.idx)].push_back(in.a);
            else if (in.op == IrOp::LoadSlot && in.idx >= 0 && in.idx < ns &&
                     in.dst != kNoReg)
                slot_load_dst[static_cast<size_t>(in.idx)].push_back(in.dst);
            else if (in.op == IrOp::SlotAddr && in.idx >= 0 && in.idx < ns)
                slot_addr[static_cast<size_t>(in.idx)] = 1;
        }
    }

    auto const_int = [&](VReg v, int64_t& out) -> bool {
        if (v >= nv || def_cnt[v] != 1 || def[v] == nullptr) return false;
        const Inst& d = *def[v];
        if (d.op != IrOp::ConstInt) return false;
        out = d.imm;
        return true;
    };
    auto is_zero_clear = [&](VReg v) -> bool {
        if (v >= nv || def_cnt[v] != 1 || def[v] == nullptr) return false;
        const Inst& d = *def[v];
        if (d.op == IrOp::ConstNone) return true;
        return d.op == IrOp::ConstInt && d.imm == 0;
    };

    // 内联元组事实 / 「只装内联元组的本地 list」槽事实，两者互相依赖，
    // 用同一个小不动点求。判据都是全称（所有创建/写入点），流不敏感安全。
    std::vector<char> itup(nv, 0);          // vreg 的值是内联元组
    std::vector<char> slot_itup(static_cast<size_t>(ns), 0);   // 槽里只放内联元组
    std::vector<char> slot_tlist(static_cast<size_t>(ns), 0);  // 槽是「元组全内联」的 list

    // tuple.new 且元素数 <= 8：两条 codegen 路径（填充/iTUP 池与通用
    // pa_list_new+append）都落在内联缓冲上（cap 8/4，append 不扩容）。
    auto make_tuple_inline = [&](const Inst& in) {
        return in.op == IrOp::MakeTuple && in.args.size() <= 8;
    };
    // 槽的初始化：空 list.new（或元素全是可证内联元组的 list.new）。
    auto make_list_ok = [&](const Inst& in) {
        if (in.op != IrOp::MakeList) return false;
        for (VReg v : in.args) {
            if (v >= nv || !itup[v]) return false;
        }
        return true;
    };

    auto slot_is_tuple_list = [&](int s) -> bool {
        if (s < 0 || s >= ns) return false;
        if (slot_addr[static_cast<size_t>(s)]) return false;
        TypePtr st = fn.slot_ty[static_cast<size_t>(s)];
        if (!st || st->kind != TyKind::List) return false;
        const auto& stores = slot_store_src[static_cast<size_t>(s)];
        if (stores.empty()) return false;
        bool inited = false;
        for (VReg src : stores) {
            if (src >= nv || def_cnt[src] != 1 || def[src] == nullptr) return false;
            const Inst& d = *def[src];
            if (make_list_ok(d)) {
                inited = true;
                continue;
            }
            // 出口清槽（`pending = None` / store 0）不是元素注入。
            if (is_zero_clear(src)) continue;
            return false;
        }
        if (!inited) return false;
        // 该槽的每个读值：只允许 下标读/len/append(内联元组)/后缀收缩/RC 记账，
        // 其它任何去向都视为逃逸（可能被注入非内联元组）。
        for (VReg lv : slot_load_dst[static_cast<size_t>(s)]) {
            if (lv >= nv || def_cnt[lv] != 1) return false;
            for (const Inst* u : uses[lv]) {
                switch (u->op) {
                    case IrOp::IndexLoad:
                    case IrOp::IndexLoadUnchecked:
                    case IrOp::Len:
                        if (u->a != lv) return false;
                        if (u->b == lv || u->c == lv) return false;
                        break;
                    case IrOp::StoreSlot:
                        if (u->idx != s || u->a != lv) return false;
                        break;
                    case IrOp::CallRt: {
                        const RtFn f = static_cast<RtFn>(u->imm);
                        if (u->args.empty() || u->args[0] != lv) return false;
                        if (u->a == lv || u->b == lv || u->c == lv) return false;
                        for (size_t k = 1; k < u->args.size(); ++k)
                            if (u->args[k] == lv) return false;
                        switch (f) {
                            case RtFn::ListAppend: {
                                // append(list, elem, heap)：elem 必须是可证内联元组。
                                if (u->args.size() < 2) return false;
                                const VReg ev = u->args[1];
                                if (ev >= nv || !itup[ev]) return false;
                                break;
                            }
                            case RtFn::ListSelfSuffix:
                                break;
                            case RtFn::RcInc:
                            case RtFn::RcDec:
                            case RtFn::RcDecExit:
                            case RtFn::RcTemp:
                            case RtFn::RcTempTake:
                            case RtFn::RcMark:
                                break;
                            default:
                                return false;
                        }
                        break;
                    }
                    default:
                        return false;
                }
            }
        }
        return true;
    };

    bool changed = true;
    while (changed) {
        changed = false;
        for (int s = 0; s < ns; ++s) {
            if (slot_tlist[static_cast<size_t>(s)]) continue;
            if (slot_is_tuple_list(s)) {
                slot_tlist[static_cast<size_t>(s)] = 1;
                changed = true;
            }
        }
        for (int s = 0; s < ns; ++s) {
            if (slot_itup[static_cast<size_t>(s)]) continue;
            const auto& stores = slot_store_src[static_cast<size_t>(s)];
            bool all = true;
            bool any = false;
            for (VReg src : stores) {
                if (is_zero_clear(src)) continue;
                any = true;
                if (src >= nv || !itup[src]) {
                    all = false;
                    break;
                }
            }
            if (any && all) {
                slot_itup[static_cast<size_t>(s)] = 1;
                changed = true;
            }
        }
        for (VReg v = 0; v < nv; ++v) {
            if (itup[v] || def_cnt[v] != 1 || def[v] == nullptr) continue;
            const Inst& d = *def[v];
            bool t = make_tuple_inline(d);
            if (!t && d.op == IrOp::Mov) t = d.a < nv && itup[d.a];
            if (!t && d.op == IrOp::LoadSlot && d.idx >= 0 && d.idx < ns)
                t = slot_itup[static_cast<size_t>(d.idx)];
            if (!t && d.op == IrOp::IndexLoadUnchecked) {
                const Inst* bd = d.a < nv ? def[d.a] : nullptr;
                if (bd != nullptr && def_cnt[d.a] == 1 && bd->op == IrOp::LoadSlot &&
                    bd->idx >= 0 && bd->idx < ns &&
                    slot_tlist[static_cast<size_t>(bd->idx)])
                    t = true;
            }
            if (t) {
                itup[v] = 1;
                changed = true;
            }
        }
    }

    // ── 打标：base 可证内联元组 + 常量下标 + 元素类型可裸 movq ──
    bool any = false;
    for (auto& b : fn.blocks) {
        for (auto& in : b.insts) {
            if (in.op != IrOp::IndexLoadUnchecked || in.raw_data_base) continue;
            if (in.a >= nv || !itup[in.a]) continue;
            if (!itup_elem_ty_ok(in.ty)) continue;
            int64_t ci = 0;
            if (!const_int(in.b, ci)) continue;
            if (ci < -(int64_t{1} << 28) || ci > (int64_t{1} << 28)) continue;
            in.inline_tuple_base = true;
            any = true;
        }
    }
    return any;
}

}  // namespace optdetail

bool inline_tuple_load_function(IRFunction& fn) {
    return optdetail::inline_tuple_load_function_impl(fn);
}

bool itup_load_on() {
    static const bool on = [] {
        const char* v = std::getenv("PYADAMAS_ITUP_LOAD");
        return v != nullptr && v[0] == '1' && v[1] == '\0';
    }();
    return on;
}

}  // namespace pyadamas