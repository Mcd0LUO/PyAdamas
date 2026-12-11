// lower/list_suffix.cpp —— B2（0.849）：`rest = []; copy_range(rest, src, lo, hi); src = rest`
// 的唯一持有者原地后缀收缩。
//
// 门控 PYADAMAS_LIST_SUFFIX（R14 起 **-O2 默认开**；=0 关，关掉时 IR/asm 逐字节不变）。
// R14：prologue（`%m = list.new{}` + 成对 temp push/take + load/store/dec）连带删除 ——
// 否则每轮一次空表分配/销毁（~280 Ir）会吃掉大半收益。queue_sim Ir −33.4%
// （1.531B → 1.020B，callgrind，-O2）。删 prologue 的 fail-closed 条件见下方注释。
//
// 降级后的形状（queue_sim 实测，跨两个块）：
//   %m   = list.new{}                 ; rest = []（每轮新分配）
//   %old = load.slot d
//          store.slot d, %m
//          call.rt pa_rc_dec(%old)
//   %lo  = load.slot ..               ; 区间下界
//   %hi  = load.slot ..               ; 区间上界
//   %dr  = load.slot d
//   %sr  = load.slot s
//          call.rt pa_list_copy_range(%dr, %sr, %lo, %hi, ...)
//          cmp.lt %lo, %hi; branch -> 两个目标都汇聚到 T
//   T:   %a = load.slot d; call.rt pa_rc_inc(%a); %b = load.slot s;
//        store.slot s, %a; call.rt pa_rc_dec(%b); jump T2
// 改写：块 b 截断到 copy_range 之前，追加
//   %sa = slot.addr s; call.rt pa_list_self_suffix(%sa, %lo, %hi); jump T2
// 原 T 块变成不可达（保留原指令不影响语义，后续 DCE 清理）。
//
// 安全条件（fail-closed）：d 是 local owned list 槽，只在上述窗口内被读写；
// s 是 local owned list 槽，全函数只有两条实写（新分配 + 上面那条自赋值），
// 且所有 LoadSlot(s) 的消费都在只读白名单里（不得逃逸到别的槽/全局/容器/用户调用）。
#include "lower/impl.h"
#include <cstdlib>
#include <cstdio>
#include <unordered_set>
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
}  // namespace

void list_suffix_refine(IRFunction& fn, bool enabled) {
    if (!enabled) return;
    for (size_t b = 0; b < fn.blocks.size(); ++b) {
        auto& ins = fn.blocks[b].insts;
        for (size_t i = 0; i < ins.size(); ++i) {
            if (ins[i].op != IrOp::CallRt) continue;
            if (static_cast<RtFn>(ins[i].imm) != RtFn::ListCopyRange) continue;
            if (ins[i].args.size() != 5) continue;
            const VReg dst_load = ins[i].args[0], src_load = ins[i].args[1];
            const VReg lo = ins[i].args[2], hi = ins[i].args[3];
            int d = -1, s = -1;
            for (size_t j = 0; j < i; ++j) {
                if (ins[j].op != IrOp::LoadSlot || ins[j].dst == kNoReg) continue;
                if (ins[j].dst == dst_load) d = ins[j].idx.value;
                if (ins[j].dst == src_load) s = ins[j].idx.value;
            }
            if (d < 0 || s < 0 || d == s) continue;
            if (!is_list_slot(fn, d) || !is_list_slot(fn, s)) continue;
            if (d >= static_cast<int>(fn.slot_owned.size()) || !fn.slot_owned[static_cast<size_t>(d)])
                continue;
            if (s >= static_cast<int>(fn.slot_owned.size()) || !fn.slot_owned[static_cast<size_t>(s)])
                continue;
            // d 的窗口：store.slot d, %m（%m = 空 list.new），前后配 old load/dec。
            bool d_prologue = false;
            size_t store_pos = 0;
            for (size_t k = i; k-- > 0;) {
                if (ins[k].op != IrOp::StoreSlot || ins[k].idx.value != d) continue;
                const Inst* m = def_of(fn, ins[k].a);
                if (!m || m->op != IrOp::MakeList || !m->args.empty()) continue;
                if (k < 1 || k < 2) continue;
                if (ins[k - 1].op != IrOp::LoadSlot || ins[k - 1].idx.value != d) continue;
                if (k + 1 >= ins.size() || ins[k + 1].op != IrOp::CallRt) continue;
                {
                    const RtFn df = static_cast<RtFn>(ins[k + 1].imm);
                    if ((df != RtFn::RcDec && df != RtFn::RcDecUnknown) ||
                        ins[k + 1].args.size() != 1 || ins[k + 1].args[0] != ins[k - 1].dst)
                        continue;
                }
                d_prologue = true;
                store_pos = k;
                break;
            }
            if (!d_prologue) continue;
            (void)store_pos;
            // s 的唯一性：全函数两条实写（新分配 + T 块自赋值）。
            std::vector<int64_t> s_stores;
            for (const auto& bb : fn.blocks)
                for (const auto& in : bb.insts)
                    if (in.op == IrOp::StoreSlot && in.idx.value == s) {
                        const Inst* z = def_of(fn, in.a);
                        const bool exit_zero = z && z->op == IrOp::ConstInt && z->imm == 0;
                        if (!exit_zero) s_stores.push_back(in.a);
                    }
            if (s_stores.size() != 2) continue;
            bool s_fresh = false, s_self = false;
            for (VReg v : s_stores) {
                const Inst* df = def_of(fn, v);
                if (!df) continue;
                if (df->op == IrOp::MakeList ||
                    (df->op == IrOp::CallRt && static_cast<RtFn>(df->imm) == RtFn::ListNew))
                    s_fresh = true;
                else
                    s_self = true;  // 自赋值那条来自 load.slot d 的 inc，下面用 T 块形状确认
            }
            if (!s_fresh || !s_self) continue;
            // s 不得取地址、不得逃逸。
            bool s_ok = true;
            for (const auto& bb : fn.blocks) {
                for (const auto& in : bb.insts) {
                    if (in.op == IrOp::SlotAddr && in.idx.value == s) s_ok = false;
                    if (in.op == IrOp::StoreSlot && in.idx.value == s) continue;
                    if (in.op == IrOp::LoadSlot && in.idx.value == s) {
                        const VReg v = in.dst;
                        if (v == kNoReg) { s_ok = false; continue; }
                        for (const auto& u : bb.insts) {
                            bool uses = (u.a == v || u.b == v || u.c == v);
                            for (VReg r : u.args) uses = uses || (r == v);
                            if (!uses) continue;
                            switch (u.op) {
                                case IrOp::IndexLoad:
                                case IrOp::IndexLoadUnchecked:
                                case IrOp::Len:
                                case IrOp::Mov:
                                    break;
                                case IrOp::CallRt: {
                                    const RtFn f = static_cast<RtFn>(u.imm);
                                    if (f == RtFn::ListAppend || f == RtFn::ListExtend ||
                                        f == RtFn::ListContains || f == RtFn::ListCount ||
                                        f == RtFn::ListGet || f == RtFn::ListSumI64 ||
                                        f == RtFn::ListSumF64 || f == RtFn::ListCopyRange ||
                                        f == RtFn::RcInc || f == RtFn::RcDec)
                                        break;
                                    s_ok = false;
                                    break;
                                }
                                default:
                                    s_ok = false;
                                    break;
                            }
                        }
                    }
                }
            }
            if (!s_ok) continue;
            // copy_range 之后的控制流：Jump 或 Branch 两目标汇聚到同一 T。
            size_t nxt = i + 1;
            while (nxt < ins.size() && ins[nxt].op == IrOp::Cmp) ++nxt;
            if (nxt >= ins.size()) continue;
            std::vector<int> cands;
            auto push_cand = [&](int t) {
                if (t < 0 || t >= static_cast<int>(fn.blocks.size())) return;
                const auto& bi = fn.blocks[static_cast<size_t>(t)].insts;
                if (bi.size() == 1 && bi[0].op == IrOp::Jump) cands.push_back(bi[0].target);
                else cands.push_back(t);
            };
            if (ins[nxt].op == IrOp::Jump) {
                push_cand(ins[nxt].target);
            } else if (ins[nxt].op == IrOp::Branch) {
                push_cand(ins[nxt].target);
                push_cand(ins[nxt].target2);
            } else {
                continue;
            }
            int T = -1, T2 = -1;
            for (int cand : cands) {
                if (cand < 0 || cand >= static_cast<int>(fn.blocks.size())) continue;
                auto& ti = fn.blocks[static_cast<size_t>(cand)].insts;
                if (ti.size() < 6) continue;
                if (ti[0].op != IrOp::LoadSlot || ti[0].idx.value != d || ti[0].dst == kNoReg)
                    continue;
                const VReg a = ti[0].dst;
                if (ti[1].op != IrOp::CallRt || static_cast<RtFn>(ti[1].imm) != RtFn::RcInc ||
                    ti[1].args.size() != 1 || ti[1].args[0] != a)
                    continue;
                if (ti[2].op != IrOp::LoadSlot || ti[2].idx.value != s || ti[2].dst == kNoReg)
                    continue;
                const VReg bv = ti[2].dst;
                if (ti[3].op != IrOp::StoreSlot || ti[3].idx.value != s || ti[3].a != a) continue;
                if (ti[4].op != IrOp::CallRt || static_cast<RtFn>(ti[4].imm) != RtFn::RcDec ||
                    ti[4].args.size() != 1 || ti[4].args[0] != bv)
                    continue;
                if (ti[5].op != IrOp::Jump) continue;
                T = cand;
                T2 = ti[5].target;
                break;
            }
            if (T < 0 || T2 < 0 || T2 >= static_cast<int>(fn.blocks.size())) continue;
            // d 的其余使用必须在窗口内（b 块 copy_range 之前 / T 块 / 出口清零）。
            bool d_ok = true;
            for (size_t bb = 0; bb < fn.blocks.size() && d_ok; ++bb) {
                for (size_t k = 0; k < fn.blocks[bb].insts.size() && d_ok; ++k) {
                    const Inst& q = fn.blocks[bb].insts[k];
                    if (q.op == IrOp::SlotAddr && q.idx.value == d) { d_ok = false; break; }
                    const bool touches = ((q.op == IrOp::LoadSlot || q.op == IrOp::StoreSlot) &&
                                          q.idx.value == d);
                    if (!touches) continue;
                    const bool in_b = (bb == b && k < i);
                    const bool in_T = (bb == static_cast<size_t>(T));
                    if (!in_b && !in_T) {
                        // 出口清理：store.slot d, 0 或 load.slot d 只喂给 dec/dec_unknown。
                        if (q.op == IrOp::StoreSlot) {
                            const Inst* z = def_of(fn, q.a);
                            if (z && z->op == IrOp::ConstInt && z->imm == 0) continue;
                        } else {
                            bool only_dec = q.dst != kNoReg;
                            for (const auto& u : fn.blocks[bb].insts) {
                                bool uses = (u.args.size() == 1 && u.args[0] == q.dst);
                                if (!uses) continue;
                                const RtFn df = static_cast<RtFn>(u.imm);
                                if (u.op != IrOp::CallRt ||
                                    (df != RtFn::RcDec && df != RtFn::RcDecUnknown))
                                    only_dec = false;
                            }
                            if (only_dec) continue;
                        }
                        d_ok = false;
                        break;
                    }
                }
            }
            if (!d_ok) continue;
            // d 的 prologue（`%m = list.new{}` + load/store/dec）在改写后成为纯开销：
            // T 块被跳过、d 只在出口 dec。满足以下条件时连同 prologue 一起删掉
            // （fail-closed，任一不满足就保留原 prologue，至少不劣化）：
            //   1) 位置紧邻：MakeList, load d, store d, dec(old) 四条连续；
            //   2) %m 只被这条 store 使用（删掉后无悬空 def）；
            //   3) old 只被紧邻的 dec 使用；
            //   4) d 全函数只有两类写：本 prologue、出口 store 常量 0；
            //   5) 出口清理含 `load.slot d → rc_dec`（d 的最终值仍被释放）。
            // 满足时 d 从入口保持 slot 初值 0，出口 dec(0) 无副作用。
            // prologue 形态（可删；其余形态 fail-closed 不删）：
            //   普通：MakeList, load d, store d, dec(old)                    （4 条）
            //   早期降级：MakeList, rc_temp(%m), rc_temp_take(%m), load d,
            //             store d, dec(old)                                 （6 条）
            //   rc_temp/rc_temp_take 是表达式临时栈的成对 push/take（净作用为零）。
            size_t mk = 0;
            bool mk_found = false;
            bool erase_prologue = false;
            if (store_pos >= 2) {
                const VReg mv = ins[store_pos].a;
                for (size_t q = store_pos; q-- > 0;)
                    if (ins[q].dst == mv) { mk = q; mk_found = true; break; }
                if (mk_found && mk < store_pos - 1) {
                    const VReg ov = ins[store_pos - 1].dst;
                    int64_t temp_push = 0, temp_take = 0;
                    bool span_ok = ins[mk].op == IrOp::MakeList && ins[mk].args.empty();
                    for (size_t q = mk + 1; q <= store_pos + 1 && span_ok; ++q) {
                        const Inst& t = ins[q];
                        if (q == store_pos - 1) {
                            span_ok = t.op == IrOp::LoadSlot && t.idx.value == d;
                        } else if (q == store_pos) {
                            span_ok = t.op == IrOp::StoreSlot && t.idx.value == d && t.a == mv;
                        } else if (q == store_pos + 1) {
                            span_ok = t.op == IrOp::CallRt && t.args.size() == 1 &&
                                      t.args[0] == ov &&
                                      (static_cast<RtFn>(t.imm) == RtFn::RcDec ||
                                       static_cast<RtFn>(t.imm) == RtFn::RcDecUnknown);
                        } else if (t.op == IrOp::CallRt && t.args.size() == 1 &&
                                   t.args[0] == mv) {
                            if (static_cast<RtFn>(t.imm) == RtFn::RcTemp) ++temp_push;
                            else if (static_cast<RtFn>(t.imm) == RtFn::RcTempTake) ++temp_take;
                            else span_ok = false;
                        } else {
                            span_ok = false;
                        }
                    }
                    span_ok = span_ok && temp_push == temp_take && temp_push <= 2;
                    if (span_ok) {
                        auto count_uses = [&](VReg v) {
                            int64_t n = 0;
                            for (const auto& bb : fn.blocks)
                                for (const auto& in : bb.insts) {
                                    bool uses = (in.a == v || in.b == v || in.c == v);
                                    for (VReg r : in.args) uses = uses || (r == v);
                                    if (uses) ++n;
                                }
                            return n;
                        };
                        /// mv：每条 temp 调用一次 + store 一次；ov：只有末尾 dec 一次。
                        span_ok = count_uses(mv) == temp_push + temp_take + 1 &&
                                  count_uses(ov) == 1;
                    }
                    erase_prologue = span_ok;
                }
            }
            if (erase_prologue) {
                // 删 prologue 后 d 在整个循环里恒为 slot 初值 0，所以除以下读取外
                // 不允许 d 的任何读取（否则会读到错误值）：
                //   - prologue 自己的旧值读取（k == store_pos-1，随 prologue 一起删）；
                //   - copy_range 的 dst 实参读取（随 copy_range 一起被截断）；
                //   - T 块（改写后不可达）；
                //   - 出口清理 `load.slot d → rc_dec`（释放 d 的最终值恒为 0）。
                // 写必须只有本 prologue + 出口 store 常量 0。
                int64_t d_stores = 0;
                bool exit_dec = false;
                for (size_t bb = 0; bb < fn.blocks.size(); ++bb) {
                    const auto& bi = fn.blocks[bb].insts;
                    for (size_t k = 0; k < bi.size(); ++k) {
                        const Inst& q = bi[k];
                        if (q.op == IrOp::StoreSlot && q.idx.value == d) {
                            ++d_stores;
                            if (bb == b && k == store_pos) continue;
                            const Inst* z = def_of(fn, q.a);
                            if (!(z && z->op == IrOp::ConstInt && z->imm == 0))
                                erase_prologue = false;
                        } else if (q.op == IrOp::LoadSlot && q.idx.value == d &&
                                   q.dst != kNoReg) {
                            if (bb == static_cast<size_t>(T)) continue;
                            if (bb == b && k == store_pos - 1) continue;
                            if (bb == b && k < i && q.dst == dst_load) continue;
                            if (bb != b) {
                                bool only_dec = true;
                                for (const auto& u : bi) {
                                    bool uses = (u.args.size() == 1 && u.args[0] == q.dst);
                                    if (!uses) continue;
                                    if (u.op != IrOp::CallRt ||
                                        (static_cast<RtFn>(u.imm) != RtFn::RcDec &&
                                         static_cast<RtFn>(u.imm) != RtFn::RcDecUnknown))
                                        only_dec = false;
                                }
                                if (only_dec) exit_dec = true;
                                else erase_prologue = false;
                                continue;
                            }
                            erase_prologue = false;
                        }
                    }
                }
                if (d_stores != 2 || !exit_dec) erase_prologue = false;
            }
            size_t cut = i;
            if (erase_prologue) {
                const size_t erased = store_pos - mk + 2;
                ins.erase(ins.begin() + static_cast<std::ptrdiff_t>(mk),
                          ins.begin() + static_cast<std::ptrdiff_t>(store_pos + 2));
                cut = i - erased;
            }
            // 改写。
            ins.resize(cut);
            VReg rv = static_cast<VReg>(fn.vreg_ty.size());
            fn.vreg_ty.push_back(fn.slot_ty[static_cast<size_t>(s)]);
            fn.vreg_nonneg.push_back(0);
            Inst call;
            call.op = IrOp::CallRt;
            call.imm = static_cast<int64_t>(RtFn::ListSelfSuffix);
            call.args = {src_load, lo, hi};
            call.dst = rv;
            Inst jmp;
            jmp.op = IrOp::Jump;
            jmp.target = T2;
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
