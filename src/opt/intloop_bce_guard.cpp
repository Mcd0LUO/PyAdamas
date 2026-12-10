// opt/intloop_bce_guard.cpp —— ILV 守卫特化克隆（GUARD_SPEC/_ENTRY）
//
// R34 从 intloop_bce.cpp 的 version_bounds_affine_loop 尾部纯搬移：
//   * ilv_guard_spec_compute：插入守卫块之前分析「哪些检查跨递归调用不变」；
//   * ilv_guard_spec_emit：守卫/克隆块插入之后生成克隆体或第二入口。
// 语义与拆分前逐指令相同（12 基准 + realistic 的 asm 逐字节一致）。
#include "opt/intloop_bce_detail.h"

#include <algorithm>
#include "common/target_abi.h"
#include <functional>
#include <memory>
#include <unordered_map>
#include <unordered_set>
#include <utility>

namespace pyadamas {
namespace optdetail {
namespace {


// PYADAMAS_GUARD_SPEC_ENTRY：第二入口守卫副本只允许「纯、不抛、不读内存数组」
// 的取值指令 —— 副本会被无条件执行（哪怕原路径上它只在某个分支里），
// 所以不能复制可能抛异常 / 可能越界 / 有副作用 / 依赖 RC 的指令。
// 不满足就整条放弃第二入口（保守回退到原守卫）。
bool alt_copyable(const Inst& in) {
    switch (in.op) {
        case IrOp::ConstInt:
        case IrOp::ConstFloat:
        case IrOp::ConstNone:
        case IrOp::Mov:
        case IrOp::LoadSlot:
        case IrOp::Len:
        case IrOp::FieldLoad:
        case IrOp::Un:
            return true;
        case IrOp::Bin: {
            TypePtr t = in.ty;
            if (!t) return false;
            if (ir_is_float(t)) return bin_is_safe_float(in.bop);
            if (t->kind != TyKind::Int && !is_fixed_int(t)) return false;
            return bin_is_safe_int(in.bop);
        }
        default:
            return false;
    }
}
}  // namespace

IlvGuardSpec ilv_guard_spec_compute(const IRFunction& fn, int nb, bool ext, int self_fn,
                                    const std::vector<char>* shape_inert,
                                    const std::vector<Check>& checks,
                                    const std::vector<IlDef>& defs,
                                    const std::vector<int>& ndefs, size_t nv,
                                    const std::vector<char>& body,
                                    const std::vector<Inst>& gcompute,
                                    const std::vector<GuardCloneReq>* clone_reqs) {
    const auto in_loop = [&](int b) { return body[static_cast<size_t>(b)] != 0; };
    IlvGuardSpec gspec;

    if (clone_reqs != nullptr && self_fn >= 0 && !ext &&
        (guard_spec_on() || guard_spec_entry_on()) && shape_inert &&
        static_cast<size_t>(self_fn) < shape_inert->size() &&
        (*shape_inert)[static_cast<size_t>(self_fn)] && !checks.empty()) {
        std::unordered_map<int, int> param_of_slot;
        for (size_t p = 0; p < fn.params.size(); ++p)
            if (fn.params[p].slot >= 0)
                param_of_slot[fn.params[p].slot] = static_cast<int>(p);
        std::unordered_set<int> stored_slots;
        for (const auto& bb : fn.blocks)
            for (const auto& in : bb.insts)
                if (in.op == IrOp::StoreSlot && in.idx >= 0) stored_slots.insert(in.idx);
        const size_t np = fn.params.size();
        // ① 第一个自调用点决定「哪些形参按原槽透传」。
        std::vector<char> passthru(np, 0);
        int fb = -1, fp = -1;
        for (int b = 0; b < nb && fb < 0; ++b) {
            if (!in_loop(b)) continue;
            const auto& insts = fn.blocks[static_cast<size_t>(b)].insts;
            for (size_t k = 0; k < insts.size(); ++k) {
                const Inst& in = insts[k];
                if (in.op != IrOp::CallDirect || in.idx != self_fn) continue;
                if (in.args.size() != np) continue;
                fb = b;
                fp = static_cast<int>(k);
                break;
            }
        }
        if (fb >= 0) {
            const Inst& site = fn.blocks[static_cast<size_t>(fb)]
                                   .insts[static_cast<size_t>(fp)];
            for (size_t p = 0; p < np; ++p) {
                const int s = fn.params[p].slot;
                const VReg av = site.args[p];
                if (s < 0 || av == kNoReg || av >= nv || ndefs[av] != 1) continue;
                const IlDef& d = defs[av];
                if (d.in && d.in->op == IrOp::LoadSlot && d.in->idx == s &&
                    !stored_slots.contains(s))
                    passthru[p] = 1;
            }
            // ② gcompute 里新建的 vreg 也要能找到定义。
            std::unordered_map<VReg, int> gidx;
            for (int i = 0; i < static_cast<int>(gcompute.size()); ++i) {
                const Inst& gi = gcompute[static_cast<size_t>(i)];
                if (gi.dst != kNoReg && gi.dst >= nv) gidx.emplace(gi.dst, i);
            }
            auto def_inst = [&](VReg v) -> const Inst* {
                if (v == kNoReg) return nullptr;
                if (v >= nv) {
                    auto it = gidx.find(v);
                    return it == gidx.end() ? nullptr : &gcompute[static_cast<size_t>(it->second)];
                }
                if (v >= ndefs.size() || ndefs[v] != 1 || !defs[v].in) return nullptr;
                return defs[v].in;
            };
            std::vector<signed char> memo(fn.vreg_ty.size(), -1);
            std::function<bool(VReg)> inv = [&](VReg v) -> bool {
                if (v == kNoReg) return false;
                if (v < memo.size() && memo[v] >= 0) return memo[v] == 1;
                bool r = false;
                if (const Inst* d = def_inst(v)) {
                    switch (d->op) {
                        case IrOp::ConstInt:
                        case IrOp::ConstFloat:
                            r = true;
                            break;
                        case IrOp::LoadSlot: {
                            auto it = param_of_slot.find(d->idx);
                            r = it != param_of_slot.end() &&
                                passthru[static_cast<size_t>(it->second)] &&
                                !stored_slots.contains(d->idx);
                            break;
                        }
                        case IrOp::Len:
                        case IrOp::FieldLoad:
                            r = inv(d->a);
                            break;
                        case IrOp::Bin:
                            r = inv(d->a) && inv(d->b);
                            break;
                        case IrOp::Un:
                            r = inv(d->a);
                            break;
                        default:
                            break;
                    }
                }
                if (v < memo.size()) memo[v] = r ? 1 : 0;
                return r;
            };
            gspec.check_inv.assign(checks.size(), 0);
            for (size_t i = 0; i < checks.size(); ++i) {
                gspec.check_inv[i] =
                    (inv(checks[i].a) && inv(checks[i].b)) ? 1 : 0;
                gspec.n_inv += gspec.check_inv[i];
            }
            if (gspec.n_inv > 0) {
                // ③ 不变检查依赖的形参槽：所有候选调用点都要按原槽透传。
                std::unordered_set<int> need_slots;
                std::function<void(VReg)> walk = [&](VReg v) {
                    const Inst* d = def_inst(v);
                    if (!d) return;
                    if (d->op == IrOp::LoadSlot) {
                        need_slots.insert(d->idx);
                        return;
                    }
                    walk(d->a);
                    walk(d->b);
                };
                for (size_t i = 0; i < checks.size(); ++i)
                    if (gspec.check_inv[i]) {
                        walk(checks[i].a);
                        walk(checks[i].b);
                    }
                for (int b = 0; b < nb; ++b) {
                    if (!in_loop(b)) continue;
                    const auto& insts = fn.blocks[static_cast<size_t>(b)].insts;
                    for (size_t k = 0; k < insts.size(); ++k) {
                        const Inst& in = insts[k];
                        if (in.op != IrOp::CallDirect || in.idx != self_fn) continue;
                        if (in.args.size() != np) continue;
                        bool ok = true;
                        for (size_t p = 0; p < np && ok; ++p) {
                            const int s = fn.params[p].slot;
                            if (s < 0 || !need_slots.contains(s)) continue;
                            const VReg av = in.args[p];
                            ok = av != kNoReg && av < nv && ndefs[av] == 1 &&
                                 defs[av].in && defs[av].in->op == IrOp::LoadSlot &&
                                 defs[av].in->idx == s && !stored_slots.contains(s);
                        }
                        if (!ok) continue;
                        gspec.site_blocks.push_back(b);
                        gspec.site_pos.push_back(static_cast<int>(k));
                    }
                }
                gspec.active = !gspec.site_blocks.empty();
            }
        }
    }

    return gspec;
}

void ilv_guard_spec_emit(IRFunction& fn, int h, int check_base, int guard_idx,
                         const std::vector<Check>& checks,
                         std::unordered_map<int, int>& block_map,
                         const IlvGuardSpec& gspec, int self_fn,
                         std::vector<GuardCloneReq>* clone_reqs) {
    if (!gspec.active || clone_reqs == nullptr) return;
    auto alloc_v = [&](TypePtr t, uint8_t nn) {
        VReg v = static_cast<VReg>(fn.vreg_ty.size());
        fn.vreg_ty.push_back(t ? t : t_unknown());
        fn.vreg_nonneg.push_back(nn);
        return v;
    };
    const int n_checks = static_cast<int>(checks.size());

            if (guard_spec_entry_on()) {
                // ── 守卫第二入口（PYADAMAS_GUARD_SPEC_ENTRY）──────────────
                // 与 R16 克隆体的区别：热循环体只保留一份。第二入口 = 后端
                // 发射的 prologue 副本 + 「入口→守卫」前导区的逐块重放 +
                // 精简守卫（保留检查所需计算 + 保留检查链），随后落入既有
                // 版本化循环体。
                // 前导区（循环预置、基准情形 return、IV 初值等）必须重放：
                // 版本化循环体读的是它的槽/vreg 状态。重放块沿用**原 vreg**
                // —— 后端对「同一 vreg 多次定义」给全函数独占槽（regalloc.cpp
                // 的 def_count > 1 分支），两个入口写同一位置，共享的循环体
                // 读到的值一致；前导区里已算过的值也不用再进精简守卫。
                const int nb2 = static_cast<int>(fn.blocks.size());
                std::vector<int> kept;
                for (int i = 0; i < n_checks; ++i)
                    if (!gspec.check_inv[static_cast<size_t>(i)]) kept.push_back(i);
                bool ok = true;
                // ① 前导区 = 从入口可达、且不经过守卫的全部块（守卫是进入
                //    循环的唯一入口：循环外前驱已改指守卫）。
                std::vector<int> region;
                {
                    std::vector<char> seen(static_cast<size_t>(nb2), 0);
                    std::vector<int> work{0};
                    seen[0] = 1;
                    while (!work.empty() && ok) {
                        const int b = work.back();
                        work.pop_back();
                        region.push_back(b);
                        const Block& blk = fn.blocks[static_cast<size_t>(b)];
                        if (!blk.terminated()) { ok = false; break; }
                        const Inst& t = blk.insts.back();
                        if (t.op != IrOp::Jump && t.op != IrOp::Branch) continue;
                        const int tg[2] = {t.target, t.op == IrOp::Branch ? t.target2 : -1};
                        for (int sb : tg) {
                            if (sb < 0) continue;
                            if (sb >= nb2) { ok = false; break; }
                            if (sb == guard_idx) continue;
                            if (seen[static_cast<size_t>(sb)]) continue;
                            seen[static_cast<size_t>(sb)] = 1;
                            work.push_back(sb);
                        }
                    }
                    std::sort(region.begin(), region.end());
                    size_t ninst = 0;
                    for (int b : region)
                        ninst += fn.blocks[static_cast<size_t>(b)].insts.size();
                    // 前导区太大就不做（代码体积/收益比失控）。
                    if (region.empty() || ninst > 400) ok = false;
                }
                std::unordered_map<int, int> rpos;  // 原块号 → region 内位置
                for (size_t k = 0; k < region.size(); ++k)
                    rpos[region[k]] = static_cast<int>(k);
                const int rbase = nb2;
                const int nregion = static_cast<int>(region.size());
                // kept 为空时整段守卫（含计算块）都不需要，直接进版本化循环体。
                const int guard_target = kept.empty() ? block_map[h] : rbase + nregion;
                std::vector<Block> alt;
                // ② 前导区逐块重放：指令逐字节复制（沿用原 vreg），只把
                //    块目标重定向到副本；指向守卫的边改指精简守卫入口。
                for (int k = 0; k < nregion && ok; ++k) {
                    const Block& src =
                        fn.blocks[static_cast<size_t>(region[static_cast<size_t>(k)])];
                    Block nbk;
                    nbk.name = "ilv.alt." + src.name;
                    for (const Inst& in : src.insts) {
                        Inst out = in;
                        out.id = 0;
                        if (out.op == IrOp::Jump || out.op == IrOp::Branch) {
                            auto fix = [&](int& t) {
                                if (t == guard_idx) { t = guard_target; return true; }
                                auto it = rpos.find(t);
                                if (it == rpos.end()) return false;
                                t = rbase + it->second;
                                return true;
                            };
                            if (!fix(out.target)) { ok = false; break; }
                            if (out.op == IrOp::Branch && !fix(out.target2)) { ok = false; break; }
                        }
                        nbk.insts.push_back(std::move(out));
                    }
                    if (!ok) break;
                    alt.push_back(std::move(nbk));
                }
                // ③ 精简守卫：保留检查操作数的定义闭包；前导区已重放的定义
                //    直接可用，其余只允许来自守卫计算块（纯取值指令）。
                std::vector<Inst> altg;
                if (ok && !kept.empty()) {
                    std::unordered_map<VReg, std::pair<int, int>> defpos;
                    std::unordered_set<VReg> multi;
                    for (int b = 0; b < nb2; ++b) {
                        const auto& ins_b = fn.blocks[static_cast<size_t>(b)].insts;
                        for (int k = 0; k < static_cast<int>(ins_b.size()); ++k) {
                            const VReg d = ins_b[static_cast<size_t>(k)].dst;
                            if (d == kNoReg) continue;
                            if (!defpos.emplace(d, std::make_pair(b, k)).second)
                                multi.insert(d);
                        }
                    }
                    std::unordered_set<VReg> need;
                    std::vector<VReg> work;
                    auto push = [&](VReg v) {
                        if (v == kNoReg || need.contains(v)) return;
                        need.insert(v);
                        work.push_back(v);
                    };
                    for (int i : kept) {
                        push(checks[static_cast<size_t>(i)].a);
                        push(checks[static_cast<size_t>(i)].b);
                    }
                    while (!work.empty() && ok) {
                        const VReg v = work.back();
                        work.pop_back();
                        auto it = defpos.find(v);
                        if (it == defpos.end() || multi.contains(v)) { ok = false; break; }
                        const int db = it->second.first;
                        if (rpos.contains(db)) continue;   // 前导区已重放
                        if (db != guard_idx) { ok = false; break; }
                        const Inst& d = fn.blocks[static_cast<size_t>(db)]
                                            .insts[static_cast<size_t>(it->second.second)];
                        if (!alt_copyable(d)) { ok = false; break; }
                        push(d.a);
                        push(d.b);
                        push(d.c);
                        for (VReg r : d.args) push(r);
                    }
                    if (ok) {
                        for (const Inst& d : fn.blocks[static_cast<size_t>(guard_idx)].insts) {
                            if (d.dst == kNoReg || !need.contains(d.dst)) continue;
                            Inst out = d;
                            out.id = 0;
                            altg.push_back(std::move(out));
                        }
                    }
                }
                // ④ 组装：前导区副本 + [精简守卫块 + 保留检查链]。
                if (ok) {
                    const int gidx = rbase + nregion;
                    if (!kept.empty()) {
                        Block gb;
                        gb.name = "ilv.altguard";
                        gb.insts = std::move(altg);
                        Inst j;
                        j.op = IrOp::Jump;
                        j.target = gidx + 1;
                        gb.insts.push_back(std::move(j));
                        alt.push_back(std::move(gb));
                        for (size_t jj = 0; jj < kept.size(); ++jj) {
                            const auto& ck = checks[static_cast<size_t>(kept[jj])];
                            Block cb;
                            cb.name = "ilv.altchk";
                            const VReg cv = alloc_v(t_bool(), 0);
                            Inst cm;
                            cm.op = IrOp::Cmp;
                            cm.cop = ck.cop;
                            cm.a = ck.a;
                            cm.b = ck.b;
                            cm.dst = cv;
                            cm.ty = t_bool();
                            cb.insts.push_back(std::move(cm));
                            Inst brn;
                            brn.op = IrOp::Branch;
                            brn.a = cv;
                            brn.target = (jj + 1 < kept.size())
                                            ? gidx + 1 + static_cast<int>(jj) + 1
                                            : block_map[h];
                            brn.target2 = h;
                            cb.insts.push_back(std::move(brn));
                            alt.push_back(std::move(cb));
                        }
                    }
                    const size_t base = fn.blocks.size();
                    for (auto& bb : alt) fn.blocks.push_back(std::move(bb));
                    fn.rebuild_use_def();
                    fn.alt_entry_block = fn.blocks[base].id;
                    // 版本化循环体（热副本）里已证的自调用点改调第二入口。
                    for (size_t i = 0; i < gspec.site_blocks.size(); ++i) {
                        const int clb = block_map[static_cast<size_t>(gspec.site_blocks[i])];
                        if (clb < 0 || clb >= static_cast<int>(fn.blocks.size())) continue;
                        const int pos = gspec.site_pos[i];
                        auto& insts = fn.blocks[static_cast<size_t>(clb)].insts;
                        if (pos < 0 || pos >= static_cast<int>(insts.size())) continue;
                        Inst& in = insts[static_cast<size_t>(pos)];
                        if (in.op == IrOp::CallDirect && in.idx == self_fn) in.imm = 1;
                    }
                }
            } else {
            const int nb2 = static_cast<int>(fn.blocks.size());
            std::vector<char> removed(static_cast<size_t>(nb2), 0);
            for (int i = 0; i < n_checks; ++i)
                if (gspec.check_inv[static_cast<size_t>(i)])
                    removed[static_cast<size_t>(check_base + i)] = 1;
            std::vector<int> redirect(static_cast<size_t>(nb2), -1);
            for (int i = 0; i < n_checks; ++i) {
                if (!gspec.check_inv[static_cast<size_t>(i)]) continue;
                int nxt = block_map[h];
                for (int j = i + 1; j < n_checks; ++j)
                    if (!gspec.check_inv[static_cast<size_t>(j)]) {
                        nxt = check_base + j;
                        break;
                    }
                redirect[static_cast<size_t>(check_base + i)] = nxt;
            }
            std::unique_ptr<IRFunction> cl(new IRFunction(fn));
            std::vector<int> newidx(static_cast<size_t>(nb2), -1);
            std::vector<Block> nbs;
            nbs.reserve(static_cast<size_t>(nb2));
            for (int b = 0; b < nb2; ++b) {
                if (removed[static_cast<size_t>(b)]) continue;
                newidx[static_cast<size_t>(b)] = static_cast<int>(nbs.size());
                nbs.push_back(std::move(cl->blocks[static_cast<size_t>(b)]));
            }
            for (auto& blk : nbs) {
                if (blk.insts.empty()) continue;
                Inst& last = blk.insts.back();
                auto fix = [&](int& t) {
                    if (t < 0 || t >= nb2) return;
                    if (removed[static_cast<size_t>(t)]) {
                        const int r = redirect[static_cast<size_t>(t)];
                        t = (r >= 0 && newidx[static_cast<size_t>(r)] >= 0)
                                ? newidx[static_cast<size_t>(r)]
                                : -1;
                    } else {
                        t = newidx[static_cast<size_t>(t)];
                    }
                };
                if (last.op == IrOp::Jump) {
                    fix(last.target);
                } else if (last.op == IrOp::Branch) {
                    fix(last.target);
                    fix(last.target2);
                }
            }
            cl->blocks = std::move(nbs);
            cl->name = fn.name + "$ng";  // 显示名口径与原名一致（debug_display_name 在 '$' 处截断）
            cl->can_inline = false;
            cl->rebuild_use_def();
            GuardCloneReq req;
            req.src = &fn;
            req.self_idx = self_fn;
            for (size_t i = 0; i < gspec.site_blocks.size(); ++i) {
                const int clb = block_map[static_cast<size_t>(gspec.site_blocks[i])];
                req.sites.emplace_back(fn.blocks[static_cast<size_t>(clb)].id,
                                       gspec.site_pos[i]);
            }
            req.fn = std::move(cl);
            clone_reqs->push_back(std::move(req));
            }

}

}  // namespace optdetail
}  // namespace pyadamas
