// lower/borrow.cpp —— 只读借用槽细化（0.338，borrow1 分支）
//
// 门控 PYADAMAS_BORROW_OPT=0/1，**默认 0**；flag-off 不跑本遍，IR/asm 逐字节
// 不变。设计/安全论证见 docs/borrow-loop-design.md。
//
// 目标形态（R3 取证定位的 RC 密集循环 churn）：
//     for i in range(n):
//         s = xs[0]          # 每轮 inc(index.get) / dec(load.slot s 旧值)
//         total += len(s)    # s 只被读取
// 槽 s 每轮「inc 新值 + dec 旧值」是所有权转移记账，但 s 其实只作借用：
// 容器 xs 持有元素的那份引用贯穿循环。把 s 识别为 borrow 后整段去掉每轮
// inc/dec（以及出口 release），计数守恒：
//   基线：首轮 inc → C+1，随后每轮 inc/dec 净零，出口 dec → C；
//   借用：恒 C（容器那份引用始终在）。对象在两条路径下同样存活，
//   析构时机不变（循环期间计数恒 ≥1，谁都不会降到 0）。
//
// **不需要跨迭代值 identity**：即使每轮借的是不同元素（s = xs[i]），
// 容器对每个元素的引用都贯穿函数体，借用同样守恒。R3 所说的 identity
// 分析是「外提 retain」的前置，不是 borrow 的前置。
//
// 判定（全部满足才改，任何一条不确定 → 整槽跳过，fail-closed）：
//  1. s 是已知堆类型槽（非 unknown、非形参、!slot_unknown、不取址）。
//  2. s 的**每一条** StoreSlot 要么精确匹配 retain 形状
//     [RcInc(v); old=LoadSlot s; StoreSlot s,v; RcDec(old)]（v 经 Mov 链
//     溯源到 IndexLoad/IndexLoadUnchecked —— list/tuple 借用读，运行时不
//     产生新引用；容器溯源到同一根 r），要么是 release_slots 的出口清零
//     （load s; dec; store s,0 三连的第三条）。del s 的 load/store0/dec
//     顺序不同、s=s 的源不是 IndexLoad、s=None 没有 inc —— 都匹配不上 →
//     整槽跳过。形状不符（move_fresh/temp_take、unknown retain……）同跳。
//  3. 根 r 稳定：
//     - PARAM：形参槽，函数体内从不覆盖（出口清零除外）、不取址。
//       实参由调用方持有，调用期间存活。
//     - GLOBAL：全局，本函数内从不写、不取址（模块顶层赋值在入口函数里，
//       入口的全局根因此保守不命中——见设计文档「剩余」）。
//     - FRESHLOCAL：本地槽，唯一一条实写来自新分配（MakeList/MakeTuple/
//       ListNew），分配值只用于该 store 的 temp/take/store，LoadSlot(r)
//       只作 IndexLoad 容器（不逃逸：不传参/不存别处/不返回/不取址/
//       不被方法调用）。新分配对象不可能与任何既有对象别名。
//  4. 全函数扫描：
//     - 生成器/协程/async/vthread/chan 整类跳过（挂起期容器可能被外部改）。
//     - 任何 Class 类型值（含嵌套元素类型）→ 跳过（析构/__str__ 等用户
//       代码时机不可控）。
//     - extern/ptr/GlobalAddr/ObjNew/ClassAddr/Gen* op → 跳过。
//     - 用户调用（Call/CallDirect/VCall*/CallPtr/ImportModule）：
//       PARAM/GLOBAL 根 → 跳过（外部别名可改容器）；FRESHLOCAL 根 → 允许
//       （容器不逃逸，用户代码够不着）。CallExtern 一律跳过。
//     - list 修改类运行时调用（append/set/sort/del/extend/shuffle…）与
//       IndexStore/FieldStore：接收者必须可证不与根别名——
//       PARAM/GLOBAL 根：接收者必须是新分配（或唯一实写为新分配的本地槽）；
//       FRESHLOCAL 根：接收者不得溯源到根本身（其余来源都够不着根）。
//       dict/set/deque/file 的修改不在此列：它们改的是 dict/set/deque/file
//       对象，不可能别名 list/tuple 根；往 dict 里存根/借元素只是 retain，
//       替换/弹出只是 dec，根槽那份引用保证对象存活。
//     - CallRt 白名单：Pure（纯计算/只读容器查询/RC 记账/EH 簿记）恒允许；
//       Dispatch（unknown 域分派/repr/哈希等可能跑用户代码）仅 FRESHLOCAL
//       根允许；其余未知编号 → 跳过（fail-closed，新增 RtFn 默认落 Bad）。
//       defaultdict 工厂（DictSetDefaultFactory）落 Bad → 整函数跳过
//       （DictGet 会调工厂，rt_dict.c）。
//  5. s 的每条 LoadSlot 结果（经 Mov 传播）只被借用安全地消费：
//     纯运算/Len/IndexLoad 容器/分支/Return（own_return_value 先 inc）/
//     存入别处（store_slot/store_global/容器写入都先 retain）/白名单 CallRt/
//     用户调用实参（仅 FRESHLOCAL；被调方 inc_params 自留引用）。
//     出现 RcDec/RcTemp*/SlotAddr(s)/未知消费 → 跳过。
//  6. 出口 release 形状 [LoadSlot s; RcDec; StoreSlot s,0] 必须逐条匹配；
//     任何其它 load+dec 形态 → 跳过（防漏删释放点 → 多 dec → UAF）。
//
// 改写：删 store 形状的 inc/old-load/dec 与出口 load/dec（**保留清零 store**，
// 内联重映射后槽有落点，清零无害且避免陈旧指针），置 slot_owned[s]=false。
// 协同：
//  - 帧释放清单（codegen_block frame_.owned）按 slot_owned 构建 → 异常展开
//    （setjmp longjmp / 零开销 _Unwind）不再 dec 借用槽；容器才是 owner。
//  - GC：借元素经容器根可达（形参根由调用方帧持有；本地根 owned 进帧记录/
//    寄存器扫描；全局根进根表），借用槽本身不被扫描也不影响可达性。
//  - 内联：slot_owned=false 随槽搬进调用方（opt_inline），内联入口对借用槽
//    只清零不释放；根槽的所有权记账原样保留。
//  - 本遍在降级完成后、opt 之前跑（与 finalize_param_borrows 同位置），
//    看到的是原始形状；内联把优化后的身体搬进调用方，收益自动传播。
#include "lower/impl.h"
#include "lower/borrow_internal.h"

#include <algorithm>
#include <unordered_map>
#include <unordered_set>
#include <cstdio>
#include <cstdlib>
#include <functional>
#include "typecheck/types.h"

namespace pyadamas {

// 0.845 B1：定义在 lower/str_iadd.cpp。
void str_iadd_refine(IRFunction& fn, bool enabled);
void list_suffix_refine(IRFunction& fn, bool enabled);
void str_join_own_refine(IRFunction& fn, bool enabled, bool builder,
                         const std::vector<IRStringLit>* strings);
namespace {

struct BorrowPass {
    IRFunction& fn;
    const std::vector<IRGlobal>& globals;
    const IRModule& mod;
    const bool is_entry;
    std::vector<char> private_g;   // 入口模块私有全局（仅入口函数非空）
    std::unordered_map<VReg, const Inst*> def;
    std::unordered_map<VReg, int> nuses;
    std::unordered_set<VReg> multidef;
    std::unordered_set<int> param_slots;
    std::unordered_set<int> addr_taken;
    bool has_global_addr = false;
    bool has_user_call = false;
    bool has_hard_bad = false;
    bool has_susp_rt = false;
    bool has_dispatch_rt = false;
    bool class_free = true;
    // 修改类操作的接收者。append_only：ListAppend/ListExtend（只增不删）。
    // 对「入口私有、未逃逸」的容器根，append 之后容器与既有元素都还活着，
    // 借用成立（路线图 2.1 的 append-only 根）；其余修改一律按别名风险拒绝。
    struct MutOp {
        VReg recv;
        bool append_only;
        // R20：ListSelfSuffix（B2 原地后缀收缩）。它会释放根前缀/后缀的元素，
        // 借用槽不持引用 → 收缩之后必须先重新赋值才能再读（shrink liveness）。
        bool shrink = false;
        int blk = -1;
        size_t pos = 0;
    };
    std::vector<MutOp> mut_recv;
    std::unordered_map<long long, Root> root_cache;

    BorrowPass(IRFunction& f, const IRModule& m)
        : fn(f), globals(m.globals), mod(m), is_entry(f.name == "__pa_main") {}

    void build() {
        // 入口函数的全局根只可能来自本模块；私有性必须按**全模块**判定
        // （除 __pa_main 外无人引用 + 全模块未取址）。
        if (is_entry) private_g = entry_private_globals_of(mod);
        for (auto& p : fn.params)
            if (p.slot >= 0) param_slots.insert(p.slot);
        for (size_t bi = 0; bi < fn.blocks.size(); ++bi) {
            auto& bb = fn.blocks[bi];
            for (size_t ii = 0; ii < bb.insts.size(); ++ii) {
                const Inst& in = bb.insts[ii];
                if (in.dst != kNoReg) {
                    if (def.count(in.dst)) multidef.insert(in.dst);
                    def[in.dst] = &in;
                }
                auto touch = [&](VReg v) { if (v != kNoReg) ++nuses[v]; };
                touch(in.a); touch(in.b); touch(in.c);
                for (VReg r : in.args) touch(r);
                switch (in.op) {
                    case IrOp::SlotAddr:
                        if (in.idx >= 0) addr_taken.insert(static_cast<int>(in.idx));
                        break;
                    case IrOp::GlobalAddr: has_global_addr = true; break;
                    case IrOp::Call: case IrOp::CallDirect: case IrOp::VCall:
                    case IrOp::VCallStatic: case IrOp::SuperVCall: case IrOp::CallPtr:
                    case IrOp::ImportModule:
                        has_user_call = true; break;
                    // ObjNew / ClassAddr 不进硬拒清单（0.474）：前者只是分配
                    // 一个**新**对象（不可能与既有容器别名），后者只取类对象
                    // 地址、不写内存。真正危险的是任意外部写（extern/ptr）与
                    // 挂起（Gen*），它们继续整函数拒绝。
                    case IrOp::CallExtern: case IrOp::LoadExtern: case IrOp::StoreExtern:
                    case IrOp::PtrLoad: case IrOp::PtrStore:
                    case IrOp::GenNew: case IrOp::GenSetSlot: case IrOp::GenGetState:
                    case IrOp::GenClosing: case IrOp::GenSent: case IrOp::GenYield:
                    case IrOp::GenAwait: case IrOp::GenGetExc: case IrOp::GenTakeExc:
                    case IrOp::GenRethrow: case IrOp::GenDone:
                        has_hard_bad = true; break;
                    case IrOp::IndexStore: case IrOp::IndexStoreUnchecked:
                    case IrOp::FieldStore:
                        mut_recv.push_back({in.a, false}); break;
                    case IrOp::CallRt: {
                        int recv = 0;
                        RtClass c = classify_rt(static_cast<RtFn>(in.imm), recv);
                        if (c == RtClass::Susp) has_susp_rt = true;
                        else if (c == RtClass::Bad) {
                            if (std::getenv("PYADAMAS_BORROW_DBG"))
                                std::fprintf(stderr, "[borrow-dbg] bad rt in %s: %d\n",
                                             fn.name.c_str(), static_cast<int>(in.imm));
                            has_hard_bad = true;
                        }
                        else if (c == RtClass::Dispatch) has_dispatch_rt = true;
                        else if (c == RtClass::ListMut) {
                            if (recv < static_cast<int>(in.args.size())) {
                                RtFn f = static_cast<RtFn>(in.imm);
                                bool app = f == RtFn::ListAppend || f == RtFn::ListExtend;
                                MutOp mo{in.args[static_cast<size_t>(recv)], app};
                                if (f == RtFn::ListSelfSuffix) {
                                    mo.shrink = true;
                                    mo.blk = static_cast<int>(bi);
                                    mo.pos = ii;
                                }
                                mut_recv.push_back(mo);
                            } else has_hard_bad = true;
                        }
                        // Sync（print 锁/flush 等无对象实参的屏障）不改变
                        // 借用集：无实参可捕获、不分配、不跑用户代码。
                        break;
                    }
                    default: break;
                }
            }
        }
        for (auto& t : fn.slot_ty) if (contains_class(t)) class_free = false;
        for (auto& t : fn.vreg_ty) if (contains_class(t)) class_free = false;
        for (auto& p : fn.params) if (contains_class(p.ty)) class_free = false;
        if (contains_class(fn.ret)) class_free = false;
    }

    // Mov 链溯源；多定义/无定义/链过长 → nullptr（保守）。
    const Inst* trace(VReg v) const {
        for (int depth = 0; v != kNoReg && depth < 32; ++depth) {
            if (multidef.count(v)) return nullptr;
            auto it = def.find(v);
            if (it == def.end()) return nullptr;
            const Inst* in = it->second;
            if (in->op != IrOp::Mov) return in;
            v = in->a;
        }
        return nullptr;
    }

    bool is_zero(const Inst* in) const {
        return in && in->op == IrOp::ConstInt && in->imm == 0;
    }

    // release_slots 出口形状：load.slot s; rc_dec(r); [const.int 0]; store.slot s, 0。
    // 清零常量在第一个被释放的槽处才物化，可能夹在 dec 与 store 之间，也可能
    // 早已定义（共用）——两种都要认。del s 是 load/store0/dec（顺序不同），
    // 不会误匹配。
    bool is_exit_zero_store(const std::vector<Inst>& ins, size_t i, int s) const {
        if (i >= ins.size()) return false;
        if (ins[i].op != IrOp::StoreSlot || ins[i].idx != s || !is_zero(trace(ins[i].a)))
            return false;
        size_t j = i;
        while (j > 0 && ins[j - 1].op == IrOp::ConstInt && ins[j - 1].imm == 0) --j;
        if (j < 2) return false;
        const Inst& dec = ins[j - 1];
        const Inst& ld = ins[j - 2];
        return ld.op == IrOp::LoadSlot && ld.idx == s && ld.dst != kNoReg &&
               dec.op == IrOp::CallRt && static_cast<RtFn>(dec.imm) == RtFn::RcDec &&
               dec.args.size() == 1 && dec.args[0] == ld.dst;
    }

    bool is_exit_load(const std::vector<Inst>& ins, size_t i, int s) const {
        if (i + 1 >= ins.size()) return false;
        if (ins[i].op != IrOp::LoadSlot || ins[i].idx != s || ins[i].dst == kNoReg) return false;
        const Inst& dec = ins[i + 1];
        if (dec.op != IrOp::CallRt || static_cast<RtFn>(dec.imm) != RtFn::RcDec ||
            dec.args.size() != 1 || dec.args[0] != ins[i].dst) return false;
        size_t j = i + 2;
        while (j < ins.size() && ins[j].op == IrOp::ConstInt && ins[j].imm == 0) ++j;
        return j < ins.size() && ins[j].op == IrOp::StoreSlot && ins[j].idx == s &&
               is_zero(trace(ins[j].a));
    }

    // ── 惰性索引（0.614）─────────────────────────────────────────────
    //
    // 这个 pass 是纯分析：fn 在 build() 期间不被修改，所以指令指针稳定。
    // 之前 walk_uses 每弹出一个 vreg 就重扫全函数 → 候选多的大函数上退化成
    // O(候选 × 消费 × 指令)。这里一次性建 VReg → 消费指令表，之后是查表。
    mutable std::unordered_map<VReg, std::vector<const Inst*>> uses_index_;
    mutable bool uses_index_ready_ = false;

    void build_uses_index() const {
        uses_index_ready_ = true;
        for (auto& bb : fn.blocks) {
            for (auto& in : bb.insts) {
                auto add = [&](VReg v) {
                    if (v == kNoReg) return;
                    auto& vec = uses_index_[v];
                    // 同一条指令里同一个 vreg 出现多次只记一次（与原扫描口径一致）
                    if (!vec.empty() && vec.back() == &in) return;
                    vec.push_back(&in);
                };
                add(in.a);
                add(in.b);
                add(in.c);
                for (VReg r : in.args) add(r);
            }
        }
    }

    const std::vector<const Inst*>* uses_of(VReg v) const {
        if (!uses_index_ready_) build_uses_index();
        auto it = uses_index_.find(v);
        return it == uses_index_.end() ? nullptr : &it->second;
    }

    // ── 控制流分析（0.614）───────────────────────────────────────────
    //
    // FreshLocal / PrivateGlobal 的存活论证依赖「那条唯一的写只执行一次，且
    // 支配所有读点」。原来只数了静态条数：写在循环体里的话，每轮都会重新
    // 分配并把旧容器 rc_dec 掉，而借用槽不持引用 → 悬垂指针。
    mutable std::vector<std::vector<int>> succs_;
    mutable std::vector<char> in_cycle_;
    mutable std::vector<std::vector<uint64_t>> dom_;  // dom_[b] 的位 d 表示 d 支配 b
    mutable bool graph_ready_ = false;

    void build_graph() const {
        graph_ready_ = true;
        size_t nb = fn.blocks.size();
        succs_.assign(nb, {});
        for (size_t b = 0; b < nb; ++b) {
            auto& ins = fn.blocks[b].insts;
            for (auto& in : ins) {
                if (in.op == IrOp::Jump && in.target >= 0)
                    succs_[b].push_back(in.target);
                else if (in.op == IrOp::Branch) {
                    if (in.target >= 0) succs_[b].push_back(in.target);
                    if (in.target2 >= 0) succs_[b].push_back(in.target2);
                }
            }
        }
        // SCC（迭代 Tarjan）：只关心「块是否在环里」。
        in_cycle_.assign(nb, 0);
        std::vector<int> index(nb, -1), low(nb, 0), stk;
        std::vector<char> onstk(nb, 0);
        int counter = 0;
        struct Frame { int v; size_t ei; };
        std::vector<Frame> stack;
        for (size_t s0 = 0; s0 < nb; ++s0) {
            if (index[s0] != -1) continue;
            stack.push_back({static_cast<int>(s0), 0});
            index[s0] = low[s0] = counter++;
            stk.push_back(static_cast<int>(s0));
            onstk[s0] = 1;
            while (!stack.empty()) {
                Frame& f = stack.back();
                auto& ss = succs_[static_cast<size_t>(f.v)];
                if (f.ei < ss.size()) {
                    int w = ss[f.ei++];
                    if (w < 0 || static_cast<size_t>(w) >= nb) continue;
                    if (index[w] == -1) {
                        index[w] = low[w] = counter++;
                        stk.push_back(w);
                        onstk[w] = 1;
                        stack.push_back({w, 0});
                    } else if (onstk[w]) {
                        low[f.v] = std::min(low[f.v], index[w]);
                    }
                } else {
                    int v = f.v;
                    stack.pop_back();
                    if (!stack.empty())
                        low[stack.back().v] = std::min(low[stack.back().v], low[v]);
                    if (low[v] == index[v]) {
                        std::vector<int> comp;
                        int w;
                        do {
                            w = stk.back();
                            stk.pop_back();
                            onstk[w] = 0;
                            comp.push_back(w);
                        } while (w != v);
                        bool self_loop = false;
                        for (int u : succs_[static_cast<size_t>(v)])
                            if (u == v) self_loop = true;
                        if (comp.size() > 1 || self_loop)
                            for (int u : comp) in_cycle_[static_cast<size_t>(u)] = 1;
                    }
                }
            }
        }
        // 支配集（迭代到位）：dom[0] = {0}，其余先全 1 再求交。
        // R20：只让入口可达块参与。B2 列表收缩改写留下的死块（原 copyrange.end）
        // 只有异常/无前驱，若把它们算进交集会把可达块的正确支配集污染成错误
        // 不动点（死块 dom 缩到 {自己} → 可达块交集变空 → 一路丢 {入口}）。
        // 可达性口径与 opt 的 prune_unreachable 一致。
        if (!reach_ready_) build_reach();
        size_t words = (nb + 63) / 64;
        dom_.assign(nb, std::vector<uint64_t>(words, 0));
        for (size_t b = 0; b < nb; ++b)
            if (reach_[b]) dom_[b].assign(words, ~0ull);
        if (nb && reach_[0]) dom_[0].assign(words, 0), dom_[0][0] = 1ull;
        auto bit = [](size_t b) { return std::make_pair(b / 64, 1ull << (b % 64)); };
        std::vector<std::vector<int>> preds(nb);
        for (size_t b = 0; b < nb; ++b) {
            if (!reach_[b]) continue;
            for (int t : succs_[b])
                if (t >= 0 && static_cast<size_t>(t) < nb && reach_[static_cast<size_t>(t)])
                    preds[static_cast<size_t>(t)].push_back(static_cast<int>(b));
        }
        bool changed = true;
        while (changed) {
            changed = false;
            for (size_t b = 1; b < nb; ++b) {
                if (!reach_[b]) continue;
                std::vector<uint64_t> acc(words, ~0ull);
                bool any = false;
                for (int p : preds[b]) {
                    any = true;
                    for (size_t w = 0; w < words; ++w) acc[w] &= dom_[static_cast<size_t>(p)][w];
                }
                if (!any) acc.assign(words, 0);
                auto [wi, mask] = bit(b);
                acc[wi] |= mask;
                if (acc != dom_[b]) { dom_[b] = std::move(acc); changed = true; }
            }
        }
    }

    bool block_in_cycle(int b) const {
        if (!graph_ready_) build_graph();
        return b >= 0 && static_cast<size_t>(b) < in_cycle_.size() && in_cycle_[static_cast<size_t>(b)];
    }

    // R20：从入口可达的块。B2 的列表后缀收缩改写会把原 copyrange.end 块变成
    // 死块（保留原指令，DCE 之后才清）；死块里的 store/load 永远不会执行，
    // 不参与借用判据（否则根稳定性会被一条永不执行的 store 破坏）。可达性
    // 口径与 opt 的 prune_unreachable 一致：EH landing pad / EH end 块按标记
    // 保留；只认块末 Jump/Branch 的后继（不遗漏比多算更危险，这里沿用既有
    // 口径——prune 也是按同一后继集删块的）。
    mutable std::vector<char> reach_;
    mutable bool reach_ready_ = false;

    void build_reach() const {
        reach_ready_ = true;
        const size_t nb = fn.blocks.size();
        reach_.assign(nb, 0);
        if (nb == 0) return;
        std::vector<int> work;
        reach_[0] = 1;
        work.push_back(0);
        for (int b = 0; b < static_cast<int>(nb); ++b)
            for (const auto& in : fn.blocks[static_cast<size_t>(b)].insts)
                if (in.op == IrOp::EhLandingPad || in.op == IrOp::EhEnd) {
                    if (!reach_[static_cast<size_t>(b)]) {
                        reach_[static_cast<size_t>(b)] = 1;
                        work.push_back(b);
                    }
                    break;
                }
        while (!work.empty()) {
            int bi = work.back();
            work.pop_back();
            auto visit = [&](int t) {
                if (t >= 0 && static_cast<size_t>(t) < nb && !reach_[static_cast<size_t>(t)]) {
                    reach_[static_cast<size_t>(t)] = 1;
                    work.push_back(t);
                }
            };
            // 与 build_graph 的 succs_ 同口径（扫块内所有 Jump/Branch）：宁可多算
            // 可达也不能少算——少算会把真可达的块当死块跳过存储/读，破坏借用判据。
            for (const auto& in : fn.blocks[static_cast<size_t>(bi)].insts) {
                if (in.op == IrOp::Jump && in.target >= 0) visit(in.target);
                else if (in.op == IrOp::Branch) { visit(in.target); visit(in.target2); }
            }
        }
    }

    bool reachable(size_t b) const {
        if (!reach_ready_) build_reach();
        return b < reach_.size() && reach_[b];
    }

    // d 是否支配 b
    bool dominates(int d, int b) const {
        if (!graph_ready_) build_graph();
        if (d < 0 || b < 0) return false;
        if (static_cast<size_t>(d) >= dom_.size() || static_cast<size_t>(b) >= dom_.size()) return false;
        return (dom_[static_cast<size_t>(b)][static_cast<size_t>(d) / 64] >> (d % 64)) & 1ull;
    }

    // 唯一实写是否可以安全地被当作「全函数唯一、只执行一次」的初始化：
    // 不在环里 + 支配每一个读点（同块时要求读点在写之后）。
    bool single_store_reaches(int sb, size_t si, int lb, size_t li) const {
        if (block_in_cycle(sb)) return false;
        if (sb == lb) return li > si;
        return dominates(sb, lb);
    }

    // 访问 v 的全部消费点（Mov 传播）。visit 返回 false 即失败。
    bool walk_uses(VReg v, const std::function<bool(const Inst&, VReg)>& visit) const {
        std::vector<VReg> work{v};
        std::unordered_set<VReg> seen;
        while (!work.empty()) {
            VReg x = work.back(); work.pop_back();
            if (!seen.insert(x).second) continue;
            const std::vector<const Inst*>* list = uses_of(x);
            if (!list) continue;
            for (const Inst* ip : *list) {
                const Inst& in = *ip;
                if (in.op == IrOp::Mov && in.dst != kNoReg) { work.push_back(in.dst); continue; }
                if (!visit(in, x)) return false;
            }
        }
        return true;
    }

    Root validate_slot_root(int p, int s) {
        // 根不能是候选槽自身（先于缓存判定：缓存键不含 s）。
        if (p == s) return Root{};
        long long key = (static_cast<long long>(p) << 1) | 0;
        auto it = root_cache.find(key);
        if (it != root_cache.end()) return it->second;
        Root r; r.idx = p;
        root_cache[key] = r;
        if (p < 0 || p >= static_cast<int>(fn.slot_ty.size())) return r;
        if (addr_taken.count(p)) return r;
        if (!is_container_ty(fn.slot_ty[static_cast<size_t>(p)])) return r;
        // 实写 = 非出口清零的 store（del/覆盖写都算实写 → 根不稳定）。
        std::vector<std::pair<int, size_t>> real;
        for (size_t b = 0; b < fn.blocks.size(); ++b) {
            if (!reachable(b)) continue;  // 死块里的 store 永不执行
            auto& ins = fn.blocks[b].insts;
            for (size_t i = 0; i < ins.size(); ++i) {
                if (ins[i].op != IrOp::StoreSlot || ins[i].idx != p) continue;
                if (is_exit_zero_store(ins, i, p)) continue;
                real.push_back({static_cast<int>(b), i});
            }
        }
        if (param_slots.count(p)) {
            if (real.empty()) { r.kind = Root::Param; root_cache[key] = r; }
            return r;
        }
        if (real.size() != 1) return r;
        auto [b0, i0] = real[0];
        const Inst& st = fn.blocks[static_cast<size_t>(b0)].insts[i0];
        const Inst* al = trace(st.a);
        if (!al || !(al->op == IrOp::MakeList || al->op == IrOp::MakeTuple ||
                     (al->op == IrOp::CallRt && static_cast<RtFn>(al->imm) == RtFn::ListNew)))
            return r;
        // 分配值只用于 temp/take/存入 p（不逃逸）。
        if (!walk_uses(al->dst, [&](const Inst& in, VReg x) {
                if (in.op == IrOp::StoreSlot && in.idx == p && in.a == x) return true;
                if (in.op == IrOp::CallRt && in.args.size() == 1 && in.args[0] == x) {
                    RtFn f = static_cast<RtFn>(in.imm);
                    return f == RtFn::RcTemp || f == RtFn::RcTempTake || f == RtFn::RcTempUnknown;
                }
                return false;
            }))
            return r;
        // LoadSlot(p) 只作 IndexLoad 容器或 Len 实参（都是纯读，不逃逸；
        // store 旧值装载与出口释放除外）。`xs[i % len(xs)]` 是日常语料常见形态。
        for (size_t b = 0; b < fn.blocks.size(); ++b) {
            if (!reachable(b)) continue;  // 死块里的读永不执行
            auto& ins = fn.blocks[b].insts;
            for (size_t i = 0; i < ins.size(); ++i) {
                if (ins[i].op != IrOp::LoadSlot || ins[i].idx != p || ins[i].dst == kNoReg) continue;
                if (i + 1 < ins.size() && ins[i + 1].op == IrOp::StoreSlot && ins[i + 1].idx == p &&
                    i + 2 < ins.size() && ins[i + 2].op == IrOp::CallRt &&
                    static_cast<RtFn>(ins[i + 2].imm) == RtFn::RcDec &&
                    ins[i + 2].args.size() == 1 && ins[i + 2].args[0] == ins[i].dst)
                    continue;  // store 旧值装载
                if (is_exit_load(ins, i, p)) continue;
                // 与 PrivateGlobal 同一条件：唯一写要「至多执行一次」且支配读点。
                if (!single_store_reaches(b0, i0, static_cast<int>(b), i)) return r;
                if (!walk_uses(ins[i].dst, [&](const Inst& in, VReg x) {
                        if (in.op == IrOp::Len && in.a == x) return true;
                        if ((in.op == IrOp::IndexLoad || in.op == IrOp::IndexLoadUnchecked) &&
                            in.a == x)
                            return true;
                        // R20：根自身的只增/原地收缩。append/extend 只加元素；
                        // 收缩释放的元素由候选槽的 shrink liveness 检查兜住。
                        // 二者都不改变根对象的身份/存活。
                        if (in.op == IrOp::CallRt && !in.args.empty() && in.args[0] == x) {
                            RtFn f = static_cast<RtFn>(in.imm);
                            return f == RtFn::ListAppend || f == RtFn::ListExtend ||
                                   f == RtFn::ListSelfSuffix;
                        }
                        return false;
                    }))
                    return r;
            }
        }
        r.kind = Root::FreshLocal; r.alloc = al;
        root_cache[key] = r;
        return r;
    }

    // 根的原地后缀收缩（ListSelfSuffix）会释放被丢弃区间的元素引用。借用槽
    // s 不持引用：若收缩之后在重新赋值之前读到 s，读到的是已释放元素 → UAF。
    // 从收缩调用点做 CFG 可达性检查（fail-closed）：任一路径先碰到 LoadSlot s
    // 就拒绝；先碰到 StoreSlot s（新值覆盖，旧值不再使用）则该路径安全。
    // 出口释放 load/dec 与 borrow store 的旧值装载会被借用改写删掉 → 豁免。
    bool shrink_liveness_ok(int s, const MutOp& m) const {
        // 异常边不在 build_graph 的 CFG 里，带 handler 的函数保守拒绝。
        if (fn.has_handlers) return false;
        if (!graph_ready_) build_graph();
        const size_t nb = fn.blocks.size();
        if (m.blk < 0 || static_cast<size_t>(m.blk) >= nb) return false;
        // -1 不安全 / 0 未覆盖（继续后继）/ 1 旧值已被覆盖（该路径结束）。
        auto scan = [&](int b, size_t start) -> int {
            const auto& ins = fn.blocks[static_cast<size_t>(b)].insts;
            for (size_t i = start; i < ins.size(); ++i) {
                const Inst& q = ins[i];
                if (q.op == IrOp::StoreSlot && q.idx == s) return 1;
                if (q.op != IrOp::LoadSlot || q.idx != s) continue;
                if (is_exit_load(ins, i, s)) continue;
                // borrow store 的旧值装载：紧邻的 store 覆盖它，唯一消费是与
                // 之成对的 RcDec；两者都在借用改写里删除。
                if (i + 2 < ins.size() && ins[i + 1].op == IrOp::StoreSlot &&
                    ins[i + 1].idx == s && ins[i + 2].op == IrOp::CallRt &&
                    static_cast<RtFn>(ins[i + 2].imm) == RtFn::RcDec &&
                    ins[i + 2].args.size() == 1 && ins[i + 2].args[0] == q.dst) {
                    auto nu = nuses.find(q.dst);
                    if (nu != nuses.end() && nu->second == 1) continue;
                }
                return -1;
            }
            return 0;
        };
        std::vector<char> seen(nb, 0);
        std::vector<std::pair<int, size_t>> work;
        int r0 = scan(m.blk, m.pos + 1);
        if (r0 < 0) return false;
        if (r0 == 0)
            for (int nxt : succs_[static_cast<size_t>(m.blk)])
                if (nxt >= 0 && static_cast<size_t>(nxt) < nb) work.push_back({nxt, 0});
        while (!work.empty()) {
            auto [bb2, st2] = work.back();
            work.pop_back();
            if (seen[static_cast<size_t>(bb2)]) continue;
            seen[static_cast<size_t>(bb2)] = 1;
            int rr = scan(bb2, st2);
            if (rr < 0) return false;
            if (rr == 0)
                for (int nxt : succs_[static_cast<size_t>(bb2)])
                    if (nxt >= 0 && static_cast<size_t>(nxt) < nb) work.push_back({nxt, 0});
        }
        return true;
    }

    // 出口释放块：release_globals 与 GcShutdown/RcShutdown 同块发射
    // （lower/impl_slots.cpp emit_return）。用来把「load.global g; rc_dec」
    // 的出口释放和普通读区分开 —— 不靠「只被 dec 消费」这种可伪造的形状。
    bool in_shutdown_block(int b) const {
        for (const auto& in : fn.blocks[static_cast<size_t>(b)].insts)
            if (in.op == IrOp::CallRt &&
                (static_cast<RtFn>(in.imm) == RtFn::GcShutdown ||
                 static_cast<RtFn>(in.imm) == RtFn::RcShutdown))
                return true;
        return false;
    }

    // R33：全局出口释放有两种发射形态 —— 默认的 RcDec，以及
    // PYADAMAS_EXIT_DEC_ELIDE 的 RcDecExit（实例交给 gc_shutdown 整链释放）。
    // 借用分析必须两种都认：只认 RcDec 时，退出释放装载会被当成「普通读」
    // 消费（walk_uses 拒绝），而不是「出口释放」，于是候选全局整体失效、
    // 循环里的 borrow store 退回逐次 inc/dec —— obj_dispatch 实测 Ir +141%。
    // 两种形态在这里语义相同：都是「读出全局值然后放弃这份引用，随后清零全局」，
    // 借用改写对该装载/释放对的处理也一样（删 del、换成 store 0）。
    static bool is_global_release_dec(const Inst& d) {
        if (d.op != IrOp::CallRt) return false;
        const RtFn f = static_cast<RtFn>(d.imm);
        return f == RtFn::RcDec || f == RtFn::RcDecExit;
    }

    bool is_global_exit_load(const std::vector<Inst>& ins, size_t i, int g, int b) const {
        if (i + 1 >= ins.size()) return false;
        if (ins[i].op != IrOp::LoadGlobal || ins[i].idx != g || ins[i].dst == kNoReg)
            return false;
        const Inst& d = ins[i + 1];
        if (!is_global_release_dec(d) ||
            d.args.size() != 1 || d.args[0] != ins[i].dst)
            return false;
        return in_shutdown_block(b);
    }

    Root validate_global_root(int g) {
        long long key = (static_cast<long long>(g) << 1) | 1;
        auto it = root_cache.find(key);
        if (it != root_cache.end()) return it->second;
        Root r; r.idx = g;
        root_cache[key] = r;
        if (g < 0 || g >= static_cast<int>(globals.size())) return r;
        if (!is_container_ty(globals[static_cast<size_t>(g)].ty)) return r;
        if (has_global_addr) return r;
        // ── 旧口径：本函数内从不写（模块顶层赋值在入口函数里，因此入口的
        //    稳定全局根本命中不了 —— 0.474 之前就是这样）──
        int nstores = 0;
        for (size_t bi = 0; bi < fn.blocks.size(); ++bi) {
            if (!reachable(bi)) continue;  // 死块里的写永不执行
            for (auto& in : fn.blocks[bi].insts) {
                if (in.op == IrOp::GlobalAddr && in.idx == g) return r;
                if (in.op == IrOp::StoreGlobal && in.idx == g) ++nstores;
            }
        }
        if (nstores == 0) {
            r.kind = Root::Global;
            root_cache[key] = r;
            return r;
        }
        // ── 新口径（0.474）：入口私有 + 唯一实写来自新分配 + 只增不删 ──
        //
        // 存活论证：私有 ⇒ 除本函数外无人能命名它（被调函数也读不到）；
        // 唯一实写是新分配 ⇒ 容器对象在函数内自始唯一、不会被替换/释放；
        // 只允许 append/extend 修改 ⇒ 既有元素的那份容器引用一直有效。
        // 因此借用元素的存活期覆盖整个函数，出口释放（release_globals）不变。
        if (!is_entry) return r;
        if (private_g.size() != globals.size() || !private_g[static_cast<size_t>(g)])
            return r;
        if (nstores != 1) return r;
        const Inst* alloc = nullptr;
        int store_b = -1;
        size_t store_i = 0;
        for (size_t b = 0; b < fn.blocks.size(); ++b) {
            if (!reachable(b)) continue;
            auto& ins = fn.blocks[b].insts;
            for (size_t i = 0; i < ins.size(); ++i) {
                if (ins[i].op == IrOp::StoreGlobal && ins[i].idx == g) {
                    alloc = trace(ins[i].a);
                    store_b = static_cast<int>(b);
                    store_i = i;
                }
            }
        }
        if (!alloc || !is_fresh_alloc(alloc)) return r;
        // 新分配值不逃逸：只允许 RC 临时栈记账 / 存回该全局。
        if (!walk_uses(alloc->dst, [&](const Inst& in, VReg x) {
                if (in.op == IrOp::StoreGlobal && in.idx == g && in.a == x) return true;
                if (in.op == IrOp::CallRt && in.args.size() == 1 && in.args[0] == x) {
                    RtFn f = static_cast<RtFn>(in.imm);
                    return f == RtFn::RcTemp || f == RtFn::RcTempTake ||
                           f == RtFn::RcTempUnknown;
                }
                return false;
            }))
            return r;
        // 容器值的每条消费都必须是「不逃逸的只读用法」：Len / IndexLoad 容器 /
        // append 接收者 / store 旧值装载 / 出口释放。传参、存别处、返回、
        // 任何其它调用 → 拒绝。
        for (size_t b = 0; b < fn.blocks.size(); ++b) {
            if (!reachable(b)) continue;  // 死块里的读永不执行
            auto& ins = fn.blocks[b].insts;
            for (size_t i = 0; i < ins.size(); ++i) {
                if (ins[i].op != IrOp::LoadGlobal || ins[i].idx != g ||
                    ins[i].dst == kNoReg)
                    continue;
                if (i + 1 < ins.size() && ins[i + 1].op == IrOp::StoreGlobal &&
                    ins[i + 1].idx == g)
                    continue;  // store 旧值装载
                if (is_global_exit_load(ins, i, g, static_cast<int>(b))) continue;
                // 唯一的写必须支配这个读点，且不在环里（否则读到的可能是上一轮的旧
                // 容器，而它已经被新的一轮 rc_dec 释放 → 借用槽悬垂）。
                if (!single_store_reaches(store_b, store_i, static_cast<int>(b), i)) return r;
                if (!walk_uses(ins[i].dst, [&](const Inst& in, VReg x) {
                        if (in.op == IrOp::Len && in.a == x) return true;
                        if ((in.op == IrOp::IndexLoad || in.op == IrOp::IndexLoadUnchecked) &&
                            in.a == x)
                            return true;
                        if (in.op == IrOp::CallRt && !in.args.empty() && in.args[0] == x) {
                            RtFn f = static_cast<RtFn>(in.imm);
                            if (f == RtFn::ListAppend || f == RtFn::ListExtend) return true;
                            // 迭代源持有：for x in g 会 rc_inc + push_temp 容器
                            // （lower_for_seq）。两者都只增加引用，不会让它被改/
                            // 被释放；容器本身由全局根（或根槽）持有到函数结束。
                            if (f == RtFn::RcInc || f == RtFn::RcTemp ||
                                f == RtFn::RcTempTake || f == RtFn::RcTempUnknown)
                                return true;
                        }
                        return false;
                    }))
                    return r;
            }
        }
        r.kind = Root::PrivateGlobal;
        r.alloc = alloc;
        root_cache[key] = r;
        return r;
    }

    // 修改类操作的接收者不得与根别名（append_only 只对私有全局/新分配的
    // 根有意义：append/extend 只增不删，既有元素的那份引用一直有效）。
    bool receiver_ok(VReg recv, const Root& root, bool append_only) const {
        const Inst* src = trace(recv);
        if (!src) return false;
        if (root.kind == Root::FreshLocal) {
            if (src->op == IrOp::LoadSlot && src->idx == root.idx) return append_only;
            if (src == root.alloc) return append_only;
            return true;  // 根不逃逸：其余来源不可能持有根对象
        }
        if (root.kind == Root::PrivateGlobal) {
            if (src->op == IrOp::LoadGlobal && src->idx == root.idx) return append_only;
            if (src == root.alloc) return append_only;
            return true;  // 同上：私有且未逃逸，其余来源够不着根
        }
        if (is_fresh_alloc(src)) return true;
        if (src->op == IrOp::LoadSlot && src->idx >= 0 &&
            src->idx < static_cast<int>(fn.slot_ty.size()) && !param_slots.count(src->idx)) {
            int q = static_cast<int>(src->idx);
            if (addr_taken.count(q)) return false;
            int count = 0;
            const Inst* al = nullptr;
            for (size_t b = 0; b < fn.blocks.size(); ++b) {
                auto& ins = fn.blocks[b].insts;
                for (size_t i = 0; i < ins.size(); ++i) {
                    if (ins[i].op != IrOp::StoreSlot || ins[i].idx != q) continue;
                    if (is_exit_zero_store(ins, i, q)) continue;
                    ++count;
                    al = trace(ins[i].a);
                }
            }
            if (count == 1 && is_fresh_alloc(al)) return true;
        }
        return false;
    }

    bool use_ok(const Inst& in, VReg x, int s, const Root& root) const {
        switch (in.op) {
            case IrOp::Bin: case IrOp::Un: case IrOp::Cmp: case IrOp::Convert: case IrOp::Len:
                return true;
            case IrOp::IndexLoad: case IrOp::IndexLoadUnchecked: case IrOp::FieldLoad:
            case IrOp::Branch: case IrOp::Return:
                return in.a == x;
            case IrOp::StoreSlot:
                return in.idx != s && in.a == x;
            case IrOp::StoreGlobal:
                return in.a == x;
            case IrOp::IndexStore: case IrOp::IndexStoreUnchecked:
                return in.c == x;
            case IrOp::FieldStore:
                return in.b == x;
            case IrOp::MakeList: case IrOp::MakeTuple:
                return true;
            case IrOp::CallRt: {
                RtFn f = static_cast<RtFn>(in.imm);
                // 释放/临时栈记账消费借用值 → 绝不允许多 dec/误 take。
                // RcDecExit 与 RcDec 同口径：它也是「放弃一份引用」的消费点，
                // 借用值身上没有可放弃的引用（容器持有那份）。
                if (f == RtFn::RcDec || f == RtFn::RcDecExit ||
                    f == RtFn::RcDecUnknown || f == RtFn::RcTempTake ||
                    f == RtFn::RcTemp || f == RtFn::RcTempUnknown || f == RtFn::RcCleanup)
                    return false;
                int recv = 0;
                RtClass c = classify_rt(f, recv);
                // Sync 入口没有对象实参，正常不会出现在借用值的消费点；
                // 与 Pure 同列纯属口径一致（消费白名单不允许「未知类别」）。
                if (c == RtClass::Pure || c == RtClass::Sync ||
                    c == RtClass::ListMut)
                    return true;
                // 私有全局根与 FRESHLOCAL 同理：容器不可达，用户代码改不了它。
                if (c == RtClass::Dispatch)
                    return root.kind == Root::FreshLocal ||
                           root.kind == Root::PrivateGlobal;
                return false;
            }
            case IrOp::Call: case IrOp::CallDirect: case IrOp::VCall:
            case IrOp::VCallStatic: case IrOp::SuperVCall: case IrOp::CallPtr:
                return root.kind == Root::FreshLocal ||
                       root.kind == Root::PrivateGlobal;
            default:
                return false;
        }
    }

    // 改写动作：Del = 删指令；ConstZero / StoreZero = 原地改写成
    // 「const.int 0 / store.global g, 0」（全局候选的出口释放替换成清零，
    // 避免全局根表在 GcShutdown 时还指着一个借来的指针）。
    struct Edit {
        int blk;
        size_t pos;
        enum Kind { Del, ConstZero, StoreZero } kind;
        int g;
    };

    void dbg(const char* why, int idx) const {
        if (std::getenv("PYADAMAS_BORROW_DBG"))
            std::fprintf(stderr, "[borrow-dbg] %s: %s idx=%d\n", fn.name.c_str(), why, idx);
    }

    bool analyze_candidate(bool is_g, int idx, std::vector<Edit>& edits) {
        if (is_g) {
            // 入口私有全局候选：红线条数比槽候选更多。
            if (!is_entry || fn.has_handlers) return false;
            if (idx < 0 || idx >= static_cast<int>(globals.size())) return false;
            const IRGlobal& G = globals[static_cast<size_t>(idx)];
            if (!ir_is_heap(G.ty) || G.ty->kind == TyKind::Unknown) return false;
            if (private_g.size() != globals.size() ||
                !private_g[static_cast<size_t>(idx)])
                return false;
        } else {
            if (idx < 0 || idx >= static_cast<int>(fn.slot_ty.size())) return false;
            TypePtr ty = fn.slot_ty[static_cast<size_t>(idx)];
            if (!ir_is_heap(ty) || ty->kind == TyKind::Unknown) return false;
            if (idx < static_cast<int>(fn.slot_unknown.size()) &&
                fn.slot_unknown[static_cast<size_t>(idx)])
                return false;
            if (param_slots.count(idx) || addr_taken.count(idx)) return false;
        }
        auto is_store = [&](const Inst& in) {
            return is_g ? (in.op == IrOp::StoreGlobal && in.idx == idx)
                        : (in.op == IrOp::StoreSlot && in.idx == idx);
        };
        auto is_load = [&](const Inst& in) {
            return is_g ? (in.op == IrOp::LoadGlobal && in.idx == idx)
                        : (in.op == IrOp::LoadSlot && in.idx == idx);
        };

        Root root;
        bool root_set = false;
        std::unordered_set<long long> store_pos;  // 已验证的 borrow store 位置
        bool any_store = false;
        for (size_t b = 0; b < fn.blocks.size(); ++b) {
            if (!reachable(b)) continue;  // 死块里的写永不执行
            auto& ins = fn.blocks[b].insts;
            for (size_t i = 0; i < ins.size(); ++i) {
                if (!is_store(ins[i])) continue;
                // 出口清零（release_slots 出口形状的 store）豁免。
                if (!is_g && is_exit_zero_store(ins, i, idx)) continue;
                any_store = true;
                if (i < 2 || i + 1 >= ins.size()) return false;
                const Inst& inc = ins[i - 2];
                const Inst& ld = ins[i - 1];
                const Inst& dec = ins[i + 1];
                VReg v = ins[i].a;
                if (inc.op != IrOp::CallRt || static_cast<RtFn>(inc.imm) != RtFn::RcInc ||
                    inc.args.size() != 1 || inc.args[0] != v) return false;
                if (!is_load(ld) || ld.dst == kNoReg) return false;
                auto nu = nuses.find(ld.dst);
                if (nu == nuses.end() || nu->second != 1) return false;
                if (dec.op != IrOp::CallRt || static_cast<RtFn>(dec.imm) != RtFn::RcDec ||
                    dec.args.size() != 1 || dec.args[0] != ld.dst) return false;
                const Inst* il = trace(v);
                if (!il || (il->op != IrOp::IndexLoad && il->op != IrOp::IndexLoadUnchecked))
                    return false;
                if (!ir_is_heap(il->ty) || il->ty->kind == TyKind::Unknown) return false;
                const Inst* csrc = trace(il->a);
                if (!csrc) return false;
                Root rr;
                if (csrc->op == IrOp::LoadSlot && csrc->idx >= 0)
                    rr = validate_slot_root(static_cast<int>(csrc->idx), idx);
                else if (csrc->op == IrOp::LoadGlobal && csrc->idx >= 0)
                    rr = validate_global_root(static_cast<int>(csrc->idx));
                else return false;
                if (rr.kind == Root::Bad) return false;
                if (!root_set) { root = rr; root_set = true; }
                else if (root.kind != rr.kind || root.idx != rr.idx) return false;
                store_pos.insert((static_cast<long long>(b) << 32) | static_cast<long long>(i));
            }
        }
        if (is_g) dbg("stores-done", idx);
        if (!any_store || !root_set) { dbg("no-store-or-root", idx); return false; }
        if (is_g) dbg(root.kind == Root::PrivateGlobal ? "root=privglobal" :
                      root.kind == Root::FreshLocal ? "root=freshlocal" :
                      root.kind == Root::Global ? "root=global" : "root=other", idx);
        // 容器不可达（新分配 / 入口私有）→ 循环体里的用户调用不构成拒绝理由。
        const bool contained = root.kind == Root::FreshLocal ||
                               root.kind == Root::PrivateGlobal;
        if (!contained && (has_user_call || has_dispatch_rt)) return false;
        // Class 值（析构/__str__ 时机不可控）只在「容器不可达」的根上放行：
        // 被调用户代码拿不到容器，无法在借用区间内让元素的计数归零，
        // __del__ 的触发时机与基线逐点相同（借用只删掉本槽那份 +1）。
        if (!class_free && !contained) { dbg("class-values", idx); return false; }
        // 根的原地后缀收缩（ListSelfSuffix）：接收者是根本身时不能按普通突变
        // 拒绝（B2 的队列前进就是要收缩它），改由借用槽的 liveness 检查兜住：
        // 收缩释放的元素在槽重新赋值前不得再读。全局候选/全局根不放行（全局
        // 存活面跨调用，无法在此证明）。
        std::vector<const MutOp*> root_shrinks;
        for (const MutOp& m : mut_recv) {
            if (m.shrink) {
                if (!reachable(static_cast<size_t>(m.blk))) continue;
                const Inst* src = trace(m.recv);
                const bool recv_root =
                    src && ((root.kind == Root::FreshLocal && src->op == IrOp::LoadSlot &&
                             src->idx == root.idx) ||
                            (root.kind == Root::PrivateGlobal && src->op == IrOp::LoadGlobal &&
                             src->idx == root.idx));
                if (recv_root) {
                    if (is_g || root.kind != Root::FreshLocal) {
                        dbg("shrink-root-global", idx);
                        return false;
                    }
                    root_shrinks.push_back(&m);
                    continue;
                }
            }
            if (!receiver_ok(m.recv, root, m.append_only)) {
                dbg("mut-receiver", idx);
                return false;
            }
        }
        for (const MutOp* m : root_shrinks)
            if (!shrink_liveness_ok(idx, *m)) {
                dbg("shrink-liveness", idx);
                return false;
            }

        // 装载点分类：store 旧值（豁免）/ 出口释放（删或替换）/ 普通读（use 分析）。
        for (size_t b = 0; b < fn.blocks.size(); ++b) {
            if (!reachable(b)) continue;  // 死块里的读永不执行
            auto& ins = fn.blocks[b].insts;
            for (size_t i = 0; i < ins.size(); ++i) {
                if (!is_load(ins[i]) || ins[i].dst == kNoReg) continue;
                if (i + 1 < ins.size() &&
                    store_pos.count((static_cast<long long>(b) << 32) | static_cast<long long>(i + 1)))
                    continue;  // 已验证 borrow store 的旧值装载
                auto nu = nuses.find(ins[i].dst);
                if (is_g ? is_global_exit_load(ins, i, idx, static_cast<int>(b))
                         : is_exit_load(ins, i, idx)) {
                    if (nu == nuses.end() || nu->second != 1) {
                        dbg("exit-release-multiuse", idx);
                        return false;
                    }
                    if (is_g) {
                        // 全局没有 release_slots 的清零 store：把 [load; dec]
                        // 原地换成 [const 0; store.global g, 0]。
                        edits.push_back({static_cast<int>(b), i, Edit::ConstZero, idx});
                        edits.push_back({static_cast<int>(b), i + 1, Edit::StoreZero, idx});
                    } else {
                        edits.push_back({static_cast<int>(b), i, Edit::Del, -1});
                        edits.push_back({static_cast<int>(b), i + 1, Edit::Del, -1});
                    }
                    continue;
                }
                if (!walk_uses(ins[i].dst, [&](const Inst& in, VReg x) {
                        return use_ok(in, x, idx, root);
                    })) {
                    dbg("use-not-ok", idx);
                    return false;
                }
            }
        }
        // 记录 store 形状的 inc/old-load/dec 删除点。
        for (long long pos : store_pos) {
            int b = static_cast<int>(pos >> 32);
            size_t i = static_cast<size_t>(pos & 0xFFFFFFFFll);
            edits.push_back({b, i - 2, Edit::Del, -1});
            edits.push_back({b, i - 1, Edit::Del, -1});
            edits.push_back({b, i + 1, Edit::Del, -1});
        }
        return true;
    }
};

void borrow_readonly_slots(IRFunction& fn, const IRModule& mod) {
    if (fn.is_generator || fn.blocks.empty()) return;
    BorrowPass pass(fn, mod);
    pass.build();
    if (std::getenv("PYADAMAS_BORROW_DBG"))
        std::fprintf(stderr,
                     "[borrow-dbg] enter %s entry=%d susp=%d bad=%d classfree=%d "
                     "globals=%zu priv=%zu user_call=%d\n",
                     fn.name.c_str(), static_cast<int>(pass.is_entry),
                     static_cast<int>(pass.has_susp_rt), static_cast<int>(pass.has_hard_bad),
                     static_cast<int>(pass.class_free), mod.globals.size(),
                     pass.private_g.size(), static_cast<int>(pass.has_user_call));
    if (pass.has_susp_rt || pass.has_hard_bad) return;
    std::vector<BorrowPass::Edit> edits;
    std::vector<int> borrowed;
    // 槽候选（0.338 起的口径，行为不变）。
    for (size_t s = 0; s < fn.slot_ty.size(); ++s) {
        std::vector<BorrowPass::Edit> local;
        if (pass.analyze_candidate(false, static_cast<int>(s), local)) {
            edits.insert(edits.end(), local.begin(), local.end());
            borrowed.push_back(static_cast<int>(s));
        }
    }
    // 入口私有全局候选（0.474，路线图 2.1）。只有入口函数有意义：
    // 其它模块的全局对 import 方可见，私有性证明不成立。
    int borrowed_globals = 0;
    if (pass.is_entry) {
        for (size_t g = 0; g < mod.globals.size(); ++g) {
            std::vector<BorrowPass::Edit> local;
            if (pass.analyze_candidate(true, static_cast<int>(g), local)) {
                edits.insert(edits.end(), local.begin(), local.end());
                ++borrowed_globals;
            }
        }
    }
    if (borrowed.empty() && borrowed_globals == 0) return;
    for (int s : borrowed)
        if (static_cast<size_t>(s) < fn.slot_owned.size()) fn.slot_owned[static_cast<size_t>(s)] = false;
    // 位置从大到小应用：删除会左移，改写（原地）不移动。同一位置可能同时
    // 出现 Del 与改写（不同候选互不相交，实际不会），Del 排在前面。
    std::sort(edits.begin(), edits.end(), [](const auto& a, const auto& b) {
        if (a.blk != b.blk) return a.blk > b.blk;
        if (a.pos != b.pos) return a.pos > b.pos;
        return static_cast<int>(a.kind) > static_cast<int>(b.kind);
    });
    edits.erase(std::unique(edits.begin(), edits.end(), [](const auto& a, const auto& b) {
                    return a.blk == b.blk && a.pos == b.pos && a.kind == b.kind &&
                           a.g == b.g;
                }),
                edits.end());
    for (auto& e : edits) {
        auto& ins = fn.blocks[static_cast<size_t>(e.blk)].insts;
        if (e.pos >= ins.size()) continue;
        Inst& in = ins[e.pos];
        if (e.kind == BorrowPass::Edit::Del) {
            ins.erase(ins.begin() + static_cast<std::ptrdiff_t>(e.pos));
            continue;
        }
        if (e.kind == BorrowPass::Edit::ConstZero) {
            in.op = IrOp::ConstInt;
            in.imm = 0;
            in.idx = 0;
            in.a = in.b = in.c = kNoReg;
            in.args.clear();
            if (in.dst != kNoReg && static_cast<size_t>(in.dst) < fn.vreg_ty.size())
                fn.vreg_ty[static_cast<size_t>(in.dst)] = t_int();
            in.ty = t_int();
            continue;
        }
        // StoreZero：把出口释放的 rc_dec 改成「store.global g, 0」，用的
        // 就是刚被改成常量的那个 vreg（原 dec 的唯一实参）。
        VReg z = in.args.size() == 1 ? in.args[0] : kNoReg;
        in.op = IrOp::StoreGlobal;
        in.idx = e.g;
        in.a = z;
        in.b = in.c = kNoReg;
        in.dst = kNoReg;
        in.args.clear();
        TypePtr gt = mod.globals[static_cast<size_t>(e.g)].ty;
        in.ty = gt ? gt : t_int();
    }
    if (std::getenv("PYADAMAS_BORROW_OPT_STATS"))
        std::fprintf(stderr,
                     "[borrowopt] %s: %zu slots borrowed, %d globals borrowed, %zu edits\n",
                     fn.name.c_str(), borrowed.size(), borrowed_globals, edits.size());
}

}  // namespace

void Lowerer::finalize_borrow_slots() {
    // R26 join/append 所有权融合；R30 在同样形状上叠 builder 形态融合。
    str_join_own_refine(*st_->fn, opts_.str_join_own, opts_.str_builder,
                        &mod_.strings);
    str_iadd_refine(*st_->fn, opts_.str_iadd);   // B1：-O3 / PYADAMAS_STR_IADD=1
    list_suffix_refine(*st_->fn, opts_.list_suffix);   // B2：-O2 起默认开 / PYADAMAS_LIST_SUFFIX=0 关
    if (!opts_.borrow_opt) return;
    borrow_readonly_slots(*st_->fn, mod_);
}

}  // namespace pyadamas
