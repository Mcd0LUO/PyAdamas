// backend/vect_planner_loop.cpp —— 通用循环向量化的入口 VectPlanner::try_loop
//
// 阶段 A4 第 3 步：从 AsmGen::try_vect_loop（原 src/backend/vect.cpp）整体搬来。
#include <charconv>
#include "backend/vect_planner.h"

#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <unordered_set>

#include "backend/impl.h"   // AsmGen 完整定义（gen_ 的成员访问）
#include <unordered_map>
#include <climits>

namespace pyadamas {

// 定义在 vect_avx2.cpp（R9 整数 Eq/Ne 4-lane 开关；R12 步长 4-lane 散射写开关）。
bool vect_avx2_cmp_on();
bool vect_avx2_scatter_on();
bool vect_avx2f_on();   // R18：AVX2 4-lane 浮点开关

namespace {

// double 的位模式（与 backend/vect_jvec.cpp 的同名 helper 同口径）。
uint64_t f64_bits(double x) {
    uint64_t u;
    std::memcpy(&u, &x, 8);
    return u;
}

// PYADAMAS_VECT_FLOAT_LIST（默认关）：修浮点 list 的向量路径回归。
//
// 0.903（A1）把静态 list[float] 的运行期 elem_kind 从 0 改成了 4（全 double），
// 但通用向量化的入口 kind 守卫一直只认 0（见本文件下方「每 list：kind==0」），
// 于是**所有浮点 list 循环的向量路径从 A1 起整段是死代码**：每次进入循环都在
// 第 4 条守卫（kind）处跳出、整段退回标量尾。nbody 的内层 j 循环（stride-7
// AoS，trip 4/3/2/1）与 spectral_norm 的 mul_ata/mul_a 内层（float 归约）都
// 受影响；属于「静默失去优化」而非「变慢」（死守卫代价 ~3M Ir）。
//
// 打开后：浮点 list 的守卫改认 elem_kind ∈ {0,4}（0 = A1 前旧口径，4 = A1 后
// 全 float），int list 不变（仍只认 0）。kind 4 与 0 都是「非堆 8 字节元素」，
// 向量装载的 raw 位模式、向量写出的 raw movsd 与标量 index.get/set 的
// kind∈{0,4} 内联快路径（backend/index.cpp）逐位等价，且存储不改变种类。
// 默认开（2026-12-09 R3 修复）：这是「静默失去优化」的回归修复，不是新能力；
// PYADAMAS_VECT_FLOAT_LIST=0 可回退到旧守卫（用于 A/B 与应急）。
bool vect_float_list_on() {
    static const bool on = [] {
        const char* e = std::getenv("PYADAMAS_VECT_FLOAT_LIST");
        return !(e != nullptr && std::strcmp(e, "0") == 0);
    }();
    return on;
}

// PYADAMAS_VECT_TEMP_DEAD（默认开）：循环出口死值判定。
//
// lowering 的临时槽是**函数级**复用的：兄弟循环（如 nbody advance 的中层 i
// 循环与末尾 for i in range(5) 更新循环）会共用同一个槽号。旧判据见到
// 「循环内写、循环外读」就整段拒绝向量化，但其中绝大多数是死值：读它的兄弟
// 循环在读到之前会先重写该槽。打开后该条件改由 simd_slot_dead_after_loop
// 判定（从循环出口出发、读到之前是否必先写），死值才跳过该 store。
// 默认开（通用改进）；=0 回退到旧判据（产物与改动前逐字节相同）。
bool vect_temp_dead_on() {
    static const bool on = [] {
        const char* e = std::getenv("PYADAMAS_VECT_TEMP_DEAD");
        return !(e != nullptr && std::strcmp(e, "0") == 0);
    }();
    return on;
}

// PYADAMAS_VECT_TAIL_FAST（默认开）：2-lane 向量循环的尾处理泛化。
//
// 问题：SSE2 2-lane 循环只覆盖偶数个元素；退出时若余 1 个元素，原实现经 cond
// 回体块、入口守卫失败后跳标量尾——那是一条「逐元素全检查」的路径（每个下标
// 取/存都要 kind+len+负索引检查，且代码是 lowering 的栈式标量体）。对 trip 很小
// 的循环，这条尾在总指令数里占大头。
//
// 修法（纯通用，无基准名/形状特判）：把向量循环体按「hi-only」模式再发一次——
// 两个 lane 按 [n-2, n-1] 计算，lane0（n-2）是上一对已处理过的元素、只作垃圾
// 丢弃，只保留 lane1（n-1，真正的余数）的写。前提复用入口已经证完的
// len/kind/负索引/别名/不交叠守卫结论：index(j) 对 0<=j<=n-1 在界内且非负
//（affine 守卫对上界取 j=n-1、下界取 inv+off_min，coef>=0 单调），所以 lane n-2
// 也在界内；lane0 的读不改内存，lane0 的写被屏蔽 → 逐位结果与标量尾相同。
// 两条来路都进同一条 hi 尾：入口 trip==1（j+1==n）与成对循环退出时 j==n-1。
// 关闭：PYADAMAS_VECT_TAIL_FAST=0 产出的 asm 与改动前逐字节相同（所有新发射点
// 都在 if (L.tf) 里，判据失败零字节）。
bool vect_tail_fast_on() {
    static const bool on = [] {
        const char* e = std::getenv("PYADAMAS_VECT_TAIL_FAST");
        return !(e != nullptr && std::strcmp(e, "0") == 0);
    }();
    return on;
}

// PYADAMAS_VECT_BODY_CLEAN（默认开）：向量循环体的通用清理（R6）。
//
// 两项都是「判据只有 IR 使用关系/仿射下标，无基准名/形状特判」的纯值优化：
//  1) 死值消除扩展到所有向量循环（原来只对含 coef==0 广播装载的循环生效）：
//     下标中间量被保守标成「非下标用途」后会发射成向量整数运算（如 `i*7`
//     被物化成 [i,i+1]*7 的 i64 乘法重建），但它的全部使用者都是折叠进寻址
//     的仿射下标 → 结果是死值。删掉后 has_int_mul/has_convert/has_j_operand
//     跟着缩，省 JVEC/SEQ1/SEQ2 与广播寄存器。
//  2) 重复装载合并：同一次向量循环内同一仿射下标（同 list 键、coef、inv、off）
//     的多次 IndexLoad 逐 lane 指向同一元素，合并到首个装载（后续改 Skip，
//     dst 经 mov_src 接到首个 dst，xmm_of/resolve_src 自然复用同一寄存器）。
// 默认开；=0 时两处都回到旧行为（死值消除仍只覆盖 has_bcast 循环、不做装载
// 合并），产物与改动前逐字节相同。
bool vect_body_clean_on() {
    static const bool on = [] {
        const char* e = std::getenv("PYADAMAS_VECT_BODY_CLEAN");
        return !(e != nullptr && std::strcmp(e, "0") == 0);
    }();
    return on;
}

// PYADAMAS_VECT_PRO_CLEAN（默认开，R7）：本轮两处通用清理，判据只有 IR 使用
// 关系与入口已证的守卫结论，无基准名/循环形状特判：
//  1) 不变量广播清单按**死值消除后**的存活集合过滤：classify 在角色判定阶段
//     就把 InvI/InvF 操作数记进 inv_floats/inv_ints（早于 DCE），于是「只被
//     死值指令使用」的常量/槽广播逃过 R6 的存活过滤，白占一个 xmm 和 3 条
//     setup 指令（nbody 内层 j 体的常量 7 广播即此）。
//  2) 跨组「地址区间不相交」守卫证明后的重复装载合并（实现见
//     backend/vect_planner_alias.cpp 的 load_cse_disjoint）。
// 默认开；=0 时两处都不做，产物与 R6 逐字节相同。
bool vect_pro_clean_on() {
    static const bool on = [] {
        const char* e = std::getenv("PYADAMAS_VECT_PRO_CLEAN");
        return !(e != nullptr && std::strcmp(e, "0") == 0);
    }();
    return on;
}

}  // namespace

// R5 尾快路径的形状/寄存器可行性判定（分析全部完成后调用；判据只有 IR 结构与
// 寄存器分配结果，无基准名/循环形状特判）。AVX 相关收紧在 try_loop 发射点做
//（那里才有 L.avx_int 的结论）。
bool VectPlanner::Loop::tf_ok() const {
    if (!vect_tail_fast_on()) return false;
    // 1) 不变量步长（lane 是 q / q+p）的退出条件是 J1 < n，尾部语义不同。
    if (has_stride) return false;
    // 2) packed 浮点累加（PYADAMAS_VECT_FASTFLOAT）没有「只加高 lane」的形态。
    if (gen_.vect_fastfloat())
        for (const Red& r : reds) if (r.is_float) return false;
    // 3) hi-only 体的写只要涉及 map 写就要抽高 lane 的 scratch（SCATMP；正常
    // 路径在散射写/累加写时才分配它）。没有写的循环（纯归约）不需要。
    bool any_write = false;
    for (const Access& a : accesses) if (a.write) any_write = true;
    if (any_write && SCATMP == kMRegNone) return false;
    // 4) int 归约的 hi-only 累加用 HSCR 当 scratch（出口水平求和之前是死值）。
    for (const Red& r : reds)
        if (!r.is_float && HSCR == kMRegNone) return false;
    // 5) float 归约的 hi-only 提取在 expr 被共享时要 FSCR 副本。
    for (const Red& r : reds) {
        if (!r.is_float) continue;
        auto lu = last_use.find(resolve_src(r.expr));
        if (lu != last_use.end() && lu->second > r.store_pos && FSCR == kMRegNone) return false;
    }
    return true;
}

bool VectPlanner::try_loop(const Block& b) {
    if (!gen_.vect_func_ok()) return false;
    // 阶段 A4 第 1/2 步：本次调用的全部局部状态收进 VectPlanner::Loop。
    Loop L(*this, gen_, b.insts);
    // 寄存器池扩展：xmm0-7 之外，再借本函数**没有**用于「浮点槽 / 跨块 vreg 提升」
    // 的 xmm8-15。追加在池尾：池前段没被用尽的循环分配顺序不变（产物逐字节
    // 相同）；用尽前段的循环会按 FIFO 复用追加寄存器（寄存器编号可能重排，
    {
        const MReg hi[8] = {kXmm8, kXmm9, kXmm10, kXmm11,
                            kXmm12, kXmm13, kXmm14, kXmm15};
        for (MReg r : hi)
            if (gen_.xmm_high_free(r)) L.xmm_pool.push_back(r);
    }
    L.body_bi = gen_.cur_block();
    if (L.body_bi < 0 || L.body_bi >= static_cast<int>(gen_.cur_func()->blocks.size())) return false;
    // 体块规模上限（保守）：128 条 IR 指令。原 64 条把「访问多但形状规整」的
    // 循环挡在门外（nbody advance 的内层 j 循环 113 条），而规模本身不是正确性
    // 问题 —— 后面的角色/别名/守卫/寄存器分析才是。放宽只会多尝试，失败仍拒绝。
    if (L.BI.size() < 4 || L.BI.size() > 128) return false;
    if (L.BI.back().op != IrOp::Jump) return false;

    // ── 循环结构 ────────────────────────────────────────────────────
    // 两种形状（0.387 起都认）：
    //   for  ：cond / body / incr 三块，体块跳 incr、incr 跳 cond；
    //   while：cond / body 两块，体块直接跳回 cond，增量在体块尾部三条
    //          （load sJ / add 1 / store sJ）。手写的 `while i < n: …; i += 1`
    //          降成后者，以前整段被跳过 —— 而它是最常见的手写形式。
    L.incr_bi = L.BI.back().target;
    if (L.incr_bi < 0 || L.incr_bi >= static_cast<int>(gen_.cur_func()->blocks.size()) || L.incr_bi == L.body_bi)
        return false;
    int step_slot = -1;
    {
        const auto& INC = gen_.cur_func()->blocks[static_cast<size_t>(L.incr_bi)].insts;
        bool shaped = false;
        if (!INC.empty() && INC[0].op == IrOp::LoadSlot) {
            L.sJ = INC[0].idx;
            shaped = gen_.simd_incr_cond_ok(L.incr_bi, L.body_bi, L.sJ, L.cond_bi, L.end_bi, L.n);
        }
        if (!shaped && gen_.simd_while_shape_ok(L.incr_bi, L.body_bi, L.sJ, L.end_bi, L.n,
                                               L.jupd_pos, step_slot)) {
            // while：增量在体块里，后续「循环三块」检查用体块顶上（重复访问无害）。
            L.cond_bi = L.incr_bi;
            L.incr_bi = L.body_bi;
            shaped = true;
        }
        if (!shaped) return false;
    }
    if (!gen_.simd_outside(L.n, L.cond_bi, L.body_bi, L.incr_bi) ||
        !gen_.simd_slot_stable(L.n, L.cond_bi, L.body_bi, L.incr_bi)) return false;
    L.has_stride = step_slot >= 0;
    L.step_slot_hint = step_slot;
    if (L.has_stride && !stride_loop_check(L)) return false;
    if (L.sJ < 0 || L.sJ >= static_cast<int>(gen_.cur_func()->slot_ty.size())) return false;
    { TypePtr tj = gen_.cur_func()->slot_ty[static_cast<size_t>(L.sJ)];
      if (!tj || tj->kind != TyKind::Int) return false; }
    if (!gen_.simd_slot_unaddressed(L.sJ)) return false;
    // 循环三块 op 白名单：除 math.sqrt 外无调用/全局写/取地址（下标读写放行，
    // 位置另判）。sqrt 的发射序列见下面 CallRt 分支（负数守卫跳标量尾）。
    if (!gen_.simd_loop_ops_ok(L.cond_bi, L.body_bi, L.incr_bi, true, true)) return false;

    L.n_op = gen_.src_mop(L.n);
    if (!AsmGen::simd_scratch_safe(L.n_op)) return false;

    // ── 槽分析：j-alias / reduction / 体局部临时 / 其余写一律拒绝 ─────────
    // 收集三块内所有槽写/读位置。
    for (int bi = 0; bi < static_cast<int>(gen_.cur_func()->blocks.size()); ++bi)
        for (const Inst& in : gen_.cur_func()->blocks[static_cast<size_t>(bi)].insts) {
            if (in.op == IrOp::SlotAddr) {
                // 任何被取地址的槽都不能跟踪（间接读写）→ 若涉及本循环槽则拒绝。
                L.si[in.idx].outside_read = true;           // 保守标记
            }
            if (in.op == IrOp::StoreSlot) {
                auto& s = L.si[in.idx];
                if (L.in_loop(bi)) { ++s.writers; if (bi == L.body_bi) { s.store_pos = static_cast<int>(&in - L.BI.data()); s.store_val = in.a; } }
            }
            if (in.op == IrOp::LoadSlot) {
                auto& s = L.si[in.idx];
                if (L.in_loop(bi)) {
                    ++s.loads;
                    if (bi == L.body_bi)
                        s.min_load_pos = std::min(s.min_load_pos, static_cast<int>(&in - L.BI.data()));
                } else {
                    s.outside_read = true;
                }
            }
        }
    // 读在写前判定须在完整扫描后做（store_pos 此时才齐全）：任何体块装载
    // 早于该槽的唯一存储 → read_before_store（否则误判临时槽 → classify 自环）。
    for (auto& [slot, info] : L.si)
        info.read_before_store = (info.store_pos >= 0 && info.min_load_pos < info.store_pos);
    // ── 循环出口死值（PYADAMAS_VECT_TEMP_DEAD，默认开）─────────────────
    // outside_read 不再是临时槽/j-alias 槽的硬拒绝条件：只有「循环出口之后
    // 还能读到本循环写的值」才是真依赖。simd_slot_dead_after_loop 从出口块
    // end_bi 出发判定「读到之前必先重写」；成立 → 循环内的最后一次写是死值，
    // 可以跳过 store（标量尾照常写，见角色判定的 Skip 分支）。
    // 缓存按槽号：同一次 try_loop 里 j-alias/临时槽两轮判定都会问。
    const bool dead_relax = vect_temp_dead_on();
    std::unordered_map<int, bool> dead_after_cache;
    auto temp_dead_ok = [&](int slot) {
        auto it = dead_after_cache.find(slot);
        if (it != dead_after_cache.end()) return it->second;
        const auto& sinfo = L.si[slot];
        bool ok;
        if (!dead_relax)
            ok = !sinfo.outside_read;          // =0：旧判据（逐字节回退）
        else if (sinfo.writers == 0 || !sinfo.outside_read)
            ok = true;
        else
            ok = gen_.simd_slot_dead_after_loop(slot, L.end_bi);
        dead_after_cache.emplace(slot, ok);
        return ok;
    };
    // sJ：只被 incr 写一次。
    if (L.si[L.sJ].writers != 1) return false;

    // j-alias 槽：sJ 自身 + 「体块内单写、写值来自 j-alias 装载、读全在写后、
    // 无外部读、不取地址」的副本槽。副本槽存储跳过（外部无读 → 死值）。
    L.jalias = {L.sJ};
    // 迭代到不动点（副本链通常只有一层）。
    for (bool changed = true; changed;) {
        changed = false;
        for (auto& [slot, info] : L.si) {
            if (slot == L.sJ) continue;
            bool already = false;
            for (int s : L.jalias) if (s == slot) already = true;
            if (already) continue;
            if (info.writers != 1 || info.store_pos < 0 || !temp_dead_ok(slot) ||
                info.read_before_store || !gen_.simd_slot_unaddressed(slot)) continue;
            if (!L.is_jalias_load(info.store_val)) continue;
            TypePtr ty = slot < static_cast<int>(gen_.cur_func()->slot_ty.size())
                             ? gen_.cur_func()->slot_ty[static_cast<size_t>(slot)] : nullptr;
            if (!ty || ty->kind != TyKind::Int) continue;
            L.jalias.push_back(slot);
            changed = true;
        }
    }

    // reduction 槽（可多个并行）：体块内恰一写一读，写值 = 读值 ± expr，读在写前；
    // 各累加器独立向量寄存器，出口各自写回（float 保序或 packed，int paddq 水平求和）。
    // expr 含另一 acc 的读 → loads!=1 或 classify Acc → 保守拒绝（跨累加器依赖不证）。
    using Red = VRed;                   // 定义在 backend/vect_planner.h（4-lane 也要读）
    using Access = VAccess;             // 同上：下标访问描述只有一份
    for (auto& [slot, info] : L.si) {
        if (L.slot_is_jalias(slot) || slot == L.sJ) continue;
        if (info.writers != 1 || info.store_pos < 0 || info.loads != 1) continue;
        // acc 槽的读**必须**在写前（读旧值→写新值）；loads==1 保证无其它循环内读。
        // 注意与临时槽判据相反：临时槽要求读全在写后（!read_before_store）。
        if (!info.read_before_store || !gen_.simd_slot_unaddressed(slot)) continue;
        TypePtr ty = slot < static_cast<int>(gen_.cur_func()->slot_ty.size())
                         ? gen_.cur_func()->slot_ty[static_cast<size_t>(slot)] : nullptr;
        if (!ty || (ty->kind != TyKind::Float && ty->kind != TyKind::Int)) continue;
        if (ir_is_heap(ty)) continue;
        // 找体块内的 load（acc 旧值）与 store。
        VReg acc = kNoReg; const Inst* st = nullptr;
        for (const Inst& in : L.BI) {
            if (in.op == IrOp::LoadSlot && in.idx == slot) acc = in.dst;
            if (in.op == IrOp::StoreSlot && in.idx == slot) st = &in;
        }
        if (acc == kNoReg || !st) continue;
        // 归约算符：s += expr（expr 在任一侧）或 s -= expr（只支持 float，
        // 且必须是「acc - expr」方向；发射期按 lane 顺序 subsd，与标量逐位一致）。
        // int 的 Sub 不做：paddq 那条线只覆盖加，neg 还要额外 scratch，保守留给标量。
        const Inst* add = gen_.simd_def(st->a);
        if (!add || add->op != IrOp::Bin) continue;
        const bool is_sub =
            add->bop == BinKind::Sub && ty->kind == TyKind::Float && add->a == acc;
        if (!is_sub && add->bop != BinKind::Add) continue;
        VReg expr = kNoReg;
        if (is_sub) expr = add->b;
        else if (add->a == acc) expr = add->b;
        else if (add->b == acc) expr = add->a;
        else continue;
        if (expr == kNoReg || expr == acc) continue;
        Red rd;
        rd.slot = slot; rd.acc = acc; rd.expr = expr; rd.add = st->a;
        rd.store_pos = static_cast<int>(st - L.BI.data());
        rd.is_float = ty->kind == TyKind::Float;
        rd.is_sub = is_sub;
        L.reds.push_back(rd);
    }
    // 确定性顺序（unordered_map 遍历序不影响正确性，但稳定 asm 便于比对）。
    std::sort(L.reds.begin(), L.reds.end(), [](const Red& x, const Red& y) { return x.slot < y.slot; });

    // 体局部临时槽：单写、读全在写后、无外部读、非堆、不取地址 → 跳过存储，
    // 其 load 替换为所存值。其余有循环内写的槽 → 拒绝（无法维护）。
    for (auto& [slot, info] : L.si) {
        if (slot == L.sJ || L.slot_is_jalias(slot) || L.slot_is_red(slot)) continue;
        if (info.writers == 0) continue;                  // 只读槽：不变量候选
        if (info.writers == 1 && info.store_pos >= 0 && temp_dead_ok(slot) &&
            !info.read_before_store && gen_.simd_slot_unaddressed(slot)) {
            TypePtr ty = slot < static_cast<int>(gen_.cur_func()->slot_ty.size())
                             ? gen_.cur_func()->slot_ty[static_cast<size_t>(slot)] : nullptr;
            if (ty && !ir_is_heap(ty) &&
                (ty->kind == TyKind::Float || ty->kind == TyKind::Int)) {
                L.temp_slots.push_back(slot);
                continue;
            }
        }
        return false;                                     // 未处理的槽写 → 保守跳过
    }
    // 临时槽的 store_val（替换用）。

    // ── 表达式 DAG 分类（ memoized 递归）─────────────────────────────────
    L.acc_at.assign(L.BI.size(), -1);                    // 体块位置 → accesses 下标

    // 下标仿射偏移：j → 0；j+c（c>=0 常量）→ c；否则 -1。
    // 规范化数组基址：body 内 load.slot/load.global/Mov 解析到稳定来源；
    // 同一槽/全局/跨块值的不同 vreg 归并为同一逻辑数组（非内联函数体内装载）。
    // 跨块装载的值在装载时刻冻结：槽/全局其后可能被改写（内联 RC move-from
    // 把槽清 0 是真实形态——mov 链解析到槽现值会取到 NULL → 段错误）。跨块
    // 一律取 vreg 自己的 home（分配器保证使用点值在 home）；循环内装载的 dst
    // 此刻尚未发射，只能取槽/全局现值（循环内无写 → 循环期间稳定）。
    // 逻辑数组身份：循环内装载同槽/全局 ≡ 同一数组（循环期间稳定）；跨块
    // 装载按 vreg 身份（同槽不同时刻的装载可能不同值，不得归并免别名守卫）。

    // 仿射下标的「不变量」候选：循环不变 int 值。跨块值（外层次计算/LICM
    // 外提）与「体内不写、不取地址」的槽装载都算。体局部临时槽的值每轮都变
    // （循环携带），不算 —— 否则基址会被固定成入口那一轮的值。


    // 使用点分类（P5b）：仿射式折叠进寻址的前提是「只当下标用」。
    gen_.vect_mark_nonindex_uses(&L.nonindex_use);
    // 体块指令角色判定 + 分类。任何非结构指令必须可向量化或可跳过。
    // 角色定义在 backend/vect.h：AVX2 4-lane 发射器按同一张表逐条重放。
    using Role = VRole;
    L.role.assign(L.BI.size(), Role::Skip);
    // 使用次数：识别「重复地址原地累加写」的形态（load 的 dst 只被这条
    // Add/Sub 使用、Add/Sub 的 dst 只被这条 store 使用）。按原始 vreg 计数。
    std::unordered_map<VReg, int> use_cnt;
    for (const Inst& in : L.BI) {
        const VReg ops[3] = {in.a, in.b, in.c};
        for (VReg op : ops) if (op != kNoReg) ++use_cnt[op];
        for (VReg op : in.args) if (op != kNoReg) ++use_cnt[op];
    }
    bool saw_map_store = false;   // sqrt 之前不允许有 map 写（见 CallRt 分支）
    for (size_t i = 0; i < L.BI.size(); ++i) {
        const Inst& in = L.BI[i];
        // while 形状：体块尾部三条是归纳变量的增量，由向量循环自己维护 j，
        // 不参与逐元素计算（不跳过的话 `add` 会落进 classify 的 Fail）。
        if (L.jupd_pos >= 0 && i >= static_cast<size_t>(L.jupd_pos) &&
            i < static_cast<size_t>(L.jupd_pos) + 3) {
            L.role[i] = Role::Skip;
            continue;
        }
        switch (in.op) {
            case IrOp::ConstInt: case IrOp::ConstFloat: case IrOp::Jump:
                L.role[i] = Role::Skip; break;
            case IrOp::StoreSlot:
                if (L.slot_is_jalias(in.idx) || L.slot_is_temp(in.idx)) L.role[i] = Role::Skip;
                else if (L.slot_is_red(in.idx)) L.role[i] = Role::RedStore;
                else L.role[i] = Role::Fail;
                break;
            case IrOp::LoadSlot: {
                // j-alias/临时/不变量/acc 装载都是透明引用，不单独发射。
                vect::VK k = L.classify(in.dst);
                L.role[i] = (k == vect::VK::Fail) ? Role::Fail : Role::Skip;
                break;
            }
            case IrOp::Mov: {
                vect::VK k = L.classify(in.dst);
                L.role[i] = (k == vect::VK::Fail) ? Role::Fail : Role::Skip;
                break;
            }
            case IrOp::LoadGlobal: {
                vect::VK k = L.classify(in.dst);
                L.role[i] = (k == vect::VK::Fail) ? Role::Fail : Role::Skip;
                break;
            }
            case IrOp::IndexLoad: case IrOp::IndexLoadUnchecked: {
                vect::VK k = L.classify(in.dst);
                L.role[i] = (k == vect::VK::VecF || k == vect::VK::VecI) ? Role::Load : Role::Fail;
                break;
            }
            case IrOp::Cmp: {                vect::VK k = L.classify(in.dst);                L.role[i] = (k == vect::VK::VecI) ? Role::Bin : Role::Fail;                break;            }            case IrOp::Bin: {
                if (L.is_red_add(in.dst)) { L.role[i] = Role::Skip; break; }  // reduction add 折叠进 RedStore
                // 仿射下标计算（j+c / coef*j+inv+off）折叠进寻址位移/基址，不发射。
                // 两个前提：coef>0（真的含 j；coef==0 的仿射式是不变量，可能被
                // 别的算式使用，必须照常 classify/发射），且**全部使用点都是
                // 下标**（P5b：j 参与算术后，i+j 这类值可能既当下标又当算术语；
                // 折叠掉却仍被算术引用 → 发射期查不到寄存器 → 半截 asm）。
                { AffIdx af = vect_affine_index(in.dst, L.jalias, L.inv_int_pred());
                  if (af.ok && af.coef > 0 &&
                      L.nonindex_use.find(in.dst) == L.nonindex_use.end()) {
                      L.role[i] = Role::Skip; break;
                  } }
                vect::VK k = L.classify(in.dst);
                L.role[i] = (k == vect::VK::VecF || k == vect::VK::VecI) ? Role::Bin : Role::Fail;
                break;
            }
            case IrOp::Convert: {
                vect::VK k = L.classify(in.dst);
                L.role[i] = (k == vect::VK::VecF) ? Role::Bin : Role::Fail;  // 发射按 op 分支
                break;
            }
            case IrOp::IndexStore: case IrOp::IndexStoreUnchecked: {
                int ek = L.list_elem_float(in.a);
                AffIdx af = vect_affine_index(in.b, L.jalias, L.inv_int_pred());
                vect::VK kc = L.classify(in.c);
                // ── 重复地址原地累加写（coef==0）────────────────────────────
                // 形如 `acc[k] += e` / `acc[k] -= e`（k 不随 j 变）：两个 lane 写
                // **同一个地址**，不能按 map 存储（lane1 会覆盖 lane0，丢一次累加）。
                // 识别 `store(addr0, Add/Sub(load(addr0), e))`：
                //   * load 是同一个 coef==0 下标读、dst 只被这条 Add/Sub 使用；
                //   * Add/Sub 的 dst 只被这条 store 使用（累加值不外流）；
                //   * 累加器在左侧（a-e / a+e；e-a 的顺序不同，不收）；
                //   * e 是 VecF/InvF（逐 lane 各自算好）。
                // 通过后角色改 AccStore，发射有序合并（t ±= lane0(e); t ±= lane1(e)），
                // 与标量逐位一致；被折叠的 Add/Sub 改 Skip。
                if (ek == 0 && af.ok && af.coef == 0 && af.off >= 0 &&
                    af.off <= kAffMaxOff) {
                    const Inst* sd = gen_.simd_def(in.c);
                    if (sd != nullptr && sd->op == IrOp::Bin && sd->a != kNoReg &&
                        (sd->bop == BinKind::Add || sd->bop == BinKind::Sub)) {
                        const Inst* ld = gen_.simd_def(sd->a);
                        const bool load_ok =
                            ld != nullptr &&
                            (ld->op == IrOp::IndexLoad || ld->op == IrOp::IndexLoadUnchecked) &&
                            ld->dst != kNoReg && use_cnt[ld->dst] == 1 &&
                            use_cnt[sd->dst] == 1 &&
                            gen_.ty_of(sd->dst) != nullptr && ir_is_float(gen_.ty_of(sd->dst));
                        AffIdx laf;
                        if (load_ok) laf = vect_affine_index(ld->b, L.jalias, L.inv_int_pred());
                        if (load_ok && laf.ok && laf.coef == 0 && laf.off == af.off &&
                            laf.inv == af.inv && L.list_key(ld->a) == L.list_key(in.a) &&
                            L.classify(ld->dst) == vect::VK::VecF &&
                            (L.classify(sd->b) == vect::VK::VecF ||
                             L.classify(sd->b) == vect::VK::InvF)) {
                            int bin_pos = -1, load_pos = -1;
                            for (size_t k = 0; k < i; ++k) {
                                if (L.BI[k].dst == sd->dst) bin_pos = static_cast<int>(k);
                                if (L.BI[k].dst == ld->dst) load_pos = static_cast<int>(k);
                            }
                            if (bin_pos >= 0 && load_pos >= 0 &&
                                L.role[static_cast<size_t>(bin_pos)] == Role::Bin &&
                                L.role[static_cast<size_t>(load_pos)] == Role::Load) {
                                L.role[i] = Role::AccStore;
                                Access ac;
                                ac.list = in.a; ac.off = af.off; ac.coef = 0;
                                ac.inv = af.inv; ac.write = true;
                                ac.pos = static_cast<int>(i);
                                L.acc_at[i] = static_cast<int>(L.accesses.size());
                                L.accesses.push_back(ac);
                                VAccStore as;
                                as.store_pos = static_cast<int>(i);
                                as.load_pos = load_pos;
                                as.bin_pos = bin_pos;
                                as.load = ld->dst;
                                as.expr = sd->b;
                                as.is_sub = (sd->bop == BinKind::Sub);
                                L.acc_store_at[i] = static_cast<int>(L.acc_stores.size());
                                L.acc_stores.push_back(as);
                                L.role[static_cast<size_t>(bin_pos)] = Role::Skip;
                                saw_map_store = true;
                                break;
                            }
                        }
                    }
                }
                // 其余写出：coef==1 用 movupd 整存两 lane；coef>1 是 scatter（x86
                // 没有 packed scatter）→ 逐 lane 发两条 movsd（低 lane 直接存、
                // 高 lane 先 movhlps 抽到 scratch 再存）。计算与装载仍然被向量化，
                // 写退化成 2 条标量 —— 这是通用做法，不是基准特化。
                // coef==0 的写出只有上面的「重复地址累加」一种安全形态（其余拒绝）。
                bool ok = ek >= 0 && af.ok && (af.coef == 1 || af.coef > 1) &&
                          af.off >= 0 && af.off <= kAffMaxOff &&
                          ((ek == 0 && (kc == vect::VK::VecF || kc == vect::VK::InvF)) ||
                           (ek == 1 && (kc == vect::VK::VecI || kc == vect::VK::InvI)));
                if (!ok) { L.role[i] = Role::Fail; break; }
                // 存储值类型须与元素类型一致。
                if (ek == 0 && !ir_is_float(gen_.ty_of(in.c))) { L.role[i] = Role::Fail; break; }
                if (ek == 1 && (!gen_.ty_of(in.c) || gen_.ty_of(in.c)->kind != TyKind::Int)) { L.role[i] = Role::Fail; break; }
                L.role[i] = Role::MapStore;
                Access ac;
                ac.list = in.a; ac.off = af.off; ac.coef = af.coef; ac.inv = af.inv;
                ac.write = true; ac.pos = static_cast<int>(i);
                L.acc_at[i] = static_cast<int>(L.accesses.size());
                L.accesses.push_back(ac);
                break;
            }
            case IrOp::CallRt: {
                // math.sqrt：只允许出现在所有 reduction 写与所有 map 写之前。
                // 负数守卫会跳标量尾重放本轮：本轮若已有 RedStore 会重复累加
                //（int reduction 的历史值还在向量累加器里、未写回槽，退出会丢）；
                // 本轮若已有 map 写，向量循环已把相邻 lane（j+1）也写了，而标量
                // 重放可能在本轮抛 ValueError → 那一 lane 的写泄漏（语义不同）。
                // 临时槽/ja-alias 槽的写在标量重放时幂等且不可观测，不受限。
                bool pos_ok = !saw_map_store;
                for (const Red& rr : L.reds)
                    if (!rr.is_float || rr.store_pos <= static_cast<int>(i)) pos_ok = false;
                vect::VK k = L.classify(in.dst);
                L.role[i] = (pos_ok && k == vect::VK::VecF) ? Role::Bin : Role::Fail;
                break;
            }
            default:
                L.role[i] = Role::Fail;
        }
        if (L.role[i] == Role::Fail) { L.failed = true; break; }
        if (L.role[i] == Role::MapStore) saw_map_store = true;
    }
    if (L.failed) return false;
    // 重复地址累加写：地址 X 在体内必须只有「配对 load + 累加 store」两次访问。
    // 若还有别的 load（后续读会读到已合并的值，而标量 lane1 只应看到 lane0 的
    // 更新）或别的写（与合并写交错），语义就不等价 → 保守拒绝整段。
    for (const VAccStore& as : L.acc_stores) {
        const Access& aw = L.accesses[static_cast<size_t>(L.acc_at[as.store_pos])];
        const std::string lk = L.list_key(aw.list);
        int cnt = 0;
        for (const Access& a : L.accesses)
            if (a.coef == aw.coef && a.inv == aw.inv && a.off == aw.off &&
                L.list_key(a.list) == lk)
                ++cnt;
        if (cnt != 2) return false;
    }
    // 每个 reduction expr 必须可向量化且不含 acc（Acc 分类不在允许集 →
    // 跨累加器依赖保守拒绝）。
    for (const Red& r : L.reds) {
        vect::VK ke = L.classify(r.expr);
        bool ok = r.is_float ? (ke == vect::VK::VecF || ke == vect::VK::InvF)
                             : (ke == vect::VK::VecI || ke == vect::VK::InvI);
        if (!ok) return false;
    }
    // 至少要有一个 map 存储或 reduction（否则循环没有可向量化副作用）。
    bool has_side = !L.reds.empty() || !L.acc_stores.empty();
    for (Role r : L.role) if (r == Role::MapStore) has_side = true;
    if (!has_side) return false;
    // ── 死值消除（PYADAMAS_VECT_BODY_CLEAN 默认开；=0 时只覆盖 has_bcast）──
    // 循环里常见「下标中间量被保守标记为非下标用途 → 发射成向量整数运算」的
    // 死值（如 `i*7` 只被折叠的仿射下标使用，却要物化 [i,i+1]*7 的 i64 乘法
    // 加 JVEC/SEQ1/SEQ2 三个 xmm）。它们会把 dry-run 的临时寄存器池挤爆，
    // 让整个循环退回标量。这里按 IR 使用关系做一次纯值消除（判据只有 IR
    // 使用关系，与循环形状/基准无关）：
    //   * 只删无副作用且不会抛异常的 Bin/Mov/Convert；除法/取模/幂可能抛
    //     ZeroDivisionError、sqrt 有 ValueError 语义 → 一律保留；
    //   * 删完重算 has_int_mul/has_convert/has_intdiv/has_j_operand，让序列
    //     scratch/JVEC 的分配跟着缩；
    //   * 只删「结果不被任何发射指令使用」的纯值，语义逐位不变。
    bool has_bcast = false;
    for (const Access& a : L.accesses) if (a.coef == 0) has_bcast = true;
    const bool body_clean = vect_body_clean_on();
    const bool pro_clean = vect_pro_clean_on();
    const bool dead_all = has_bcast || body_clean;   // =0：旧判据（逐字节回退）
    std::unordered_set<VReg> needed;
    if (dead_all) {
        auto collect_needed = [&]() {
            needed.clear();
            for (size_t i = 0; i < L.BI.size(); ++i) {
                if (L.role[i] == Role::Skip) continue;
                const Inst& in = L.BI[i];
                const bool index_op = in.op == IrOp::IndexLoad ||
                                      in.op == IrOp::IndexLoadUnchecked ||
                                      in.op == IrOp::IndexStore ||
                                      in.op == IrOp::IndexStoreUnchecked;
                const VReg ops[3] = {in.a, in.b, in.c};
                for (int k = 0; k < 3; ++k) {
                    if (ops[k] == kNoReg) continue;
                    if (index_op && k == 1) continue;   // 下标操作数折进寻址，不占寄存器
                    needed.insert(L.resolve_src(ops[k]));
                }
                for (VReg op : in.args) if (op != kNoReg) needed.insert(L.resolve_src(op));
            }
            for (const Red& r : L.reds)
                if (r.expr != kNoReg) needed.insert(L.resolve_src(r.expr));
            // 被折叠成 AccStore 的 Add/Sub 是 Skip，但它的两个操作数仍需发射。
            for (const VAccStore& as : L.acc_stores) {
                needed.insert(L.resolve_src(as.load));
                needed.insert(L.resolve_src(as.expr));
            }
        };
        collect_needed();
        bool changed = true;
        while (changed) {
            changed = false;
            for (size_t i = 0; i < L.BI.size(); ++i) {
                if (L.role[i] != Role::Bin) continue;
                const Inst& in = L.BI[i];
                if (in.dst == kNoReg) continue;
                if (in.op == IrOp::Bin) {
                    // 只删无副作用、不会抛异常的算符；除法/取模/幂/移位可能抛
                    // 异常或语义敏感（Python 负移位/负除数值语义），一律保留。
                    switch (in.bop) {
                        case BinKind::Add: case BinKind::Sub: case BinKind::Mul:
                        case BinKind::BitAnd: case BinKind::BitOr: case BinKind::BitXor:
                            break;
                        default: continue;
                    }
                } else if (in.op != IrOp::Mov && in.op != IrOp::Convert) {
                    continue;                                  // 其余（含 CallRt/sqrt）不动
                }
                if (needed.count(L.resolve_src(in.dst))) continue;
                L.role[i] = Role::Skip;
                collect_needed();
                changed = true;
            }
        }
        // 序列 scratch / JVEC 的分配 flag 按存活指令重算（死值不再占寄存器）。
        L.has_int_mul = L.has_convert = L.has_intdiv = false;
        L.has_j_operand = false;
        for (size_t i = 0; i < L.BI.size(); ++i) {
            if (L.role[i] != Role::Bin) continue;
            const Inst& in = L.BI[i];
            if (in.op == IrOp::Convert) { L.has_convert = true; continue; }
            if (in.op != IrOp::Bin) continue;
            TypePtr t = gen_.ty_of(in.dst);
            if (!t || t->kind != TyKind::Int) continue;
            if (in.bop == BinKind::Mul) L.has_int_mul = true;
            if (in.bop == BinKind::FloorDiv || in.bop == BinKind::Mod) L.has_intdiv = true;
            if (L.classify(in.a) == vect::VK::J || L.classify(in.b) == vect::VK::J)
                L.has_j_operand = true;
        }
    }
    // ── 不变量广播清单按存活集合过滤（PYADAMAS_VECT_PRO_CLEAN）──────────
    // classify 在角色判定阶段（死值消除之前）就把 InvI/InvF 操作数记进了
    // inv_floats/inv_ints，R6 的存活过滤只作用于后面从 cls 补收的那一遍，
    // 于是「只被死值指令使用」的广播仍在清单里 → 白发 2-3 条 setup（还占一个
    // xmm）。这里在死值消除之后按同一份 needed 集合把两份清单直接过滤。
    if (pro_clean && dead_all) {
        auto live = [&](VReg v) { return needed.count(L.resolve_src(v)) != 0; };
        auto drop = [&](std::vector<VReg>& vs) {
            vs.erase(std::remove_if(vs.begin(), vs.end(),
                                    [&](VReg v) { return !live(v); }),
                     vs.end());
        };
        drop(L.inv_floats);
        drop(L.inv_ints);
    }
    // 不变量广播清单补全：classify 只在 float 常量/float 槽/int Bin 操作数处
    // 收集，但 ConstInt 还可直接出现在 map 存储值（c[i]=1）或 reduction expr
    // （s+=1）——这些 InvI 同样要广播。漏收 → 发射期 xmm_of 查无寄存器 →
    // 前奏已发却 return false → 悬空 tail 标签（链接失败）。统一扫 cls 补全，
    // uniq_inv 去重；发射期寄存器查询从此不可能失败（dry-run 完备）。
    for (auto& [v, c] : L.cls) {
        // 死值不占广播寄存器（上面的死值消除已经算出存活集合）。
        if (dead_all && !needed.count(L.resolve_src(v))) continue;
        if (c.kind == vect::VK::InvF) L.inv_floats.push_back(v);
        else if (c.kind == vect::VK::InvI) L.inv_ints.push_back(v);
    }

    // ── 重复装载合并（同一仿射下标的多次装载；BODY_CLEAN 默认开）──────────
    // 同一次向量循环内，同一仿射下标（同 list 键、coef、inv、off）的多次
    // IndexLoad 逐 lane 指向同一元素（如 `b[j*7+6]` 在循环体里被写 3 次）。
    // 合并到首个装载：后续装载改 Skip，dst 经 mov_src 接到首个装载的 dst，
    // 发射期 xmm_of/resolve_src 自然复用同一 xmm（不占额外寄存器）。
    // 安全性只依赖「两次装载之间没有能命中该元素的写」：
    //   * 写不同 list 键：入口别名守卫已证明两对象不等（相等则走标量尾）；
    //   * 写同 list 且 (coef, inv) 相同：逐 lane 地址只差 off，off 不同即不同元素；
    //   * 其余（同 list 不同组 / off 相同）：保守不合并。
    // 判据只有 IR 结构 + 已证守卫，无基准名/循环形状特判。
    if (body_clean) {
        std::map<std::string, int> first;    // 键 → 首个装载的体块位置
        auto key_of = [&](const Access& a) {
            std::string k = L.list_key(a.list);
            k += '\x1f'; k += std::to_string(a.coef);
            k += '\x1f'; k += std::to_string(static_cast<long long>(a.inv));
            k += '\x1f'; k += std::to_string(static_cast<long long>(a.off));
            return k;
        };
        for (size_t i = 0; i < L.BI.size(); ++i) {
            if (L.role[i] != Role::Load) continue;
            const Inst& in = L.BI[i];
            if (in.op != IrOp::IndexLoad && in.op != IrOp::IndexLoadUnchecked) continue;
            const int pos = static_cast<int>(i);
            const Access& a = L.accesses[static_cast<size_t>(L.acc_at[i])];
            const std::string k = key_of(a);
            auto it = first.find(k);
            if (it == first.end()) { first.emplace(k, pos); continue; }
            const int p1 = it->second;
            bool ok = true;
            for (int p = p1 + 1; p < pos && ok; ++p) {
                if (L.role[static_cast<size_t>(p)] != Role::MapStore &&
                    L.role[static_cast<size_t>(p)] != Role::AccStore) continue;
                const Access& w = L.accesses[static_cast<size_t>(L.acc_at[static_cast<size_t>(p)])];
                if (L.list_key(w.list) != L.list_key(a.list)) continue;
                if (w.coef == a.coef && w.inv == a.inv && w.off != a.off) continue;
                ok = false;
            }
            if (!ok) continue;
            const VReg d = L.resolve_src(L.BI[static_cast<size_t>(p1)].dst);
            auto ci = L.cls.find(in.dst);
            if (ci == L.cls.end() || ci->second.kind == vect::VK::Fail) continue;
            L.role[i] = Role::Skip;
            L.cls[in.dst].mov_src = d;
        }
    }

    if (!plan_aliases(L)) return false;

    // ── 跨组不交叠守卫证明后的重复装载合并（PYADAMAS_VECT_PRO_CLEAN）─────
    if (pro_clean) L.load_cse_disjoint();

    // ── 寄存器分配可行性（发射前 dry-run）────────────────────────────────
    // GPR：j（提升 GPR 或 rsi 工作）；data 指针每 list 一个；rax 循环临时。
    const MOperand& jloc = gen_.slot_mop(L.sJ);
    L.j_stack = jloc.kind != MOperandKind::Reg;
    if (!L.j_stack && (jloc.reg < kRax || jloc.reg > kR15)) return false;
    L.JREG = L.j_stack ? kRsi : jloc.reg;
    // GPR 池：rdi/rdx/rcx +（rsi 若 j 提升）。rax 留作循环临时。基址键与
    // 跨步计数器都从这里取；放不下 → 保守跳过（不溢出到 r8-r15：那些可能
    // 是跨块 vreg 的 home）。
    if (!L.j_stack) L.gpr_pool.push_back(kRsi);
    if (L.bases.size() + L.kcoefs.size() + (L.has_stride ? 2 : 0) >
        L.gpr_pool.size()) return false;
    for (AffBase& bb : L.bases) bb.reg = L.gpr_pool[L.gpr_used++];
    for (int64_t c : L.kcoefs) L.kreg[c] = L.gpr_pool[L.gpr_used++];
    if (L.has_stride) {
        L.J1REG = L.gpr_pool[L.gpr_used++];
        L.S2REG = L.gpr_pool[L.gpr_used++];
    }
    // inv 的运行期来源必须能在入口被安全读取：不能落在我们要覆写的池寄存器
    // 或 rax 上（simd_scratch_safe 恰好排掉 rax/rcx/rdx/rsi/rdi + xmm0-7）。
    for (const AffBase& bb : L.bases) {
        if (bb.inv == kNoReg) continue;
        if (!AsmGen::simd_scratch_safe(bb.inv_src)) return false;
        if (bb.inv_src.kind == MOperandKind::Reg && bb.inv_src.reg == L.JREG) return false;
    }
    for (const AffEq& eq : L.inv_eq) {
        if (eq.x != kNoReg && !AsmGen::simd_scratch_safe(eq.xm)) return false;
        if (eq.y != kNoReg && !AsmGen::simd_scratch_safe(eq.ym)) return false;
    }
    // 跨组不相交守卫的运行期前提：inv 来源可安全读、系数/偏移在可发射范围。
    for (const VDisjointGuard& dg : L.dj_guards) {
        for (const AffBase* g : {&dg.w, &dg.r}) {
            if (g->coef < 0 || g->coef > kAffMaxCoef) return false;
            if (g->coef * 16 > INT32_MAX) return false;
            if (g->inv != kNoReg && !AsmGen::simd_scratch_safe(g->inv_src)) return false;
        }
        for (int64_t o : {dg.wmin, dg.wmax, dg.rmin, dg.rmax})
            if (o < INT32_MIN || o > INT32_MAX) return false;
    }

    // 各 reduction acc 位置：float 提升 xmm8-15 原地累加，否则 scratch+每轮
    // 写回；int 一律 2-lane xmm scratch + 出口水平求和写回槽。
    for (Red& r : L.reds) {
        r.loc = gen_.slot_mop(r.slot);
        if (r.is_float) {
            r.acc_stack = r.loc.kind != MOperandKind::Reg;
            if (!r.acc_stack) {
                if (r.loc.reg < kXmm8 || r.loc.reg > kXmm15) return false;
                r.XT = r.loc.reg;
            }
        } else {
            L.any_int_red = true;
            if (r.loc.kind == MOperandKind::Reg &&
                (r.loc.reg < kRax || r.loc.reg > kR15)) return false;
        }
    }

    // xmm 池：xmm0-7。先分配持久不变量广播 + acc，再给临时值线性扫描。
    // int 乘 pmuludq 重建 / Convert cvtdq2pd 折算的 2 个序列 scratch：序列在
    // 单条 Bin 发射内原子完成，跨指令不 live（两序列可共用），先占使不变量/
    // acc/临时值线性扫描不会占用。放不下保守跳过。
    // 归纳变量物化（P5b）也要 SEQ1 当第二条 lane 的临时落点。
    if (L.has_int_mul || L.has_convert || L.has_intdiv || L.has_j_operand || L.has_cmp) {
        L.SEQ1 = L.take(kMRegNone);
        if (L.SEQ1 == kMRegNone) return false;
        // 只有乘/Convert 要第二条（两序列在同一条 Bin 里成对使用）。
        if (L.has_int_mul || L.has_convert) {
            L.SEQ2 = L.take(kMRegNone);
            if (L.SEQ2 == kMRegNone) return false;
        }
    }
    // Convert 折算常量 2^32（double 广播，见发射处推导）。
    if (L.has_convert) {
        L.TWO32 = L.take(kMRegNone);
        if (L.TWO32 == kMRegNone) return false;
    }
    // coef>1 的 gather 打包 scratch（两次 movsd + unpcklpd 的第二源，跨指令
    // 不 live；先占避免被临时值线性扫描挤掉）。
    if (!L.kcoefs.empty()) {
        L.GSCR = L.take(kMRegNone);
        if (L.GSCR == kMRegNone) return false;
    }
    // math.sqrt：高 lane 打包临时 + 负数守卫的 0.0（循环前清零，跨指令不 live
    // 的部分只有单条 sqrt 内部的打包序列；放不下保守跳过）。
    if (L.has_sqrt) {
        // 高 lane 打包临时 + 0.0 比较量都只在**单条指令**的 sqrt 序列里原子使用，
        // 可以借用其它序列 scratch（SEQ1/SEQ2/GSCR 同样"单条指令内原子使用、
        // 跨指令不 live"）：这样 sqrt 不再占专用寄存器（nbody energy 内层原来
        // 正好差这 1~2 个 xmm）。借不到才从池里独占分配。
        L.SQRTMP = L.SEQ1 != kMRegNone ? L.SEQ1 : L.take(kMRegNone);
        if (L.SQRTMP == kMRegNone) return false;
        if (L.SEQ2 != kMRegNone && L.SEQ2 != L.SQRTMP) L.SQRZ = L.SEQ2;
        else if (L.GSCR != kMRegNone && L.GSCR != L.SQRTMP) L.SQRZ = L.GSCR;
        else if (L.SQRZ = L.take(kMRegNone), L.SQRZ == kMRegNone) return false;
    }
    // 去重不变量 float（Mov/临时槽别名解析到同一生产者）。
    // 同值常量归并（实现见 backend/vect_jvec.cpp）：广播寄存器只占一个。
    vect_merge_const_invs(&L.cls);
    for (VReg v : L.inv_floats) {
        VReg r = L.resolve_src(v);
        bool dup = false;
        for (VReg u : L.uniq_inv) if (u == r) dup = true;
        if (!dup) L.uniq_inv.push_back(r);
    }
    for (VReg v : L.inv_ints) {
        VReg r = L.resolve_src(v);
        bool dup = false;
        for (VReg u : L.uniq_inv) if (u == r) dup = true;
        if (!dup) L.uniq_inv.push_back(r);
    }
    for (VReg v : L.uniq_inv) {
        if (!AsmGen::simd_scratch_safe(L.list_base_mop(v))) return false;  // 不变量来源不能落在 scratch
        MReg r = L.take(kMRegNone);
        if (r == kMRegNone) return false;
        L.inv_reg[v] = r;
    }
    for (Red& r : L.reds) {
        if (r.is_float) {
            if (r.acc_stack) { r.XT = L.take(kXmm7); if (r.XT == kMRegNone) return false; }
        } else {
            r.IACC = L.take(kXmm7); if (r.IACC == kMRegNone) return false;
        }
    }
    // int reduction 出口水平求和 scratch：先占保证不与任何 IACC 冲突
    //（多 int acc 时旧 xmm0/1 择一可能撞上另一个 IACC）。
    // 浮点 packed 累加在入口清高 lane、出口水平求和也要 scratch（与 int 共用）。
    bool any_float_red = false;
    for (const Red& r : L.reds) if (r.is_float) any_float_red = true;
    if (L.any_int_red || (gen_.vect_fastfloat() && any_float_red)) {
        L.HSCR = L.take(kMRegNone); if (L.HSCR == kMRegNone) return false;
    }

    // 临时值线性扫描：按体块顺序，VecF/VecI 生产者分配 xmm，操作数末次使用后释放。
    for (size_t i = 0; i < L.BI.size(); ++i) {
        const Inst& in = L.BI[i];
        VReg ops[3] = {in.a, in.b, in.c};
        for (VReg op : ops) if (op != kNoReg) L.last_use[L.resolve_src(op)] = static_cast<int>(i);
        // CallRt（sqrt）的实参也是使用点：不记录会让源寄存器提前还池。
        for (VReg op : in.args) if (op != kNoReg) L.last_use[L.resolve_src(op)] = static_cast<int>(i);
    }
    // reduction expr 的末次使用在 RedStore（add 已折叠，不算独立使用点）；
    // 多 reduction 共享同一 expr 时取最晚的 store 位置。
    for (const Red& r : L.reds) {
        VReg er = L.resolve_src(r.expr);
        auto lu = L.last_use.find(er);
        int pos = (lu == L.last_use.end()) ? r.store_pos : std::max(lu->second, r.store_pos);
        L.last_use[er] = pos;
    }
    // 重复地址累加写：load/expr 的临时寄存器要活到 store 位置（发射在 store
    // 处才取用它们），否则线性扫描会提前还池、被别的临时值覆盖。
    for (const VAccStore& as : L.acc_stores) {
        for (VReg v : {as.load, as.expr}) {
            VReg r = L.resolve_src(v);
            auto lu = L.last_use.find(r);
            if (lu == L.last_use.end() || lu->second < as.store_pos)
                L.last_use[r] = as.store_pos;
        }
    }
    // 归纳变量物化寄存器（P5b）：生命周期只由算术使用点决定（纯下标用的 j
    // 不需要它）。分配/释放见 vect_alloc_temps。
    gen_.vect_j_span(L.BI, L.role, L.cls, &L.j_first, &L.j_last);
    // 32 位守卫快路径分析（可选，失败不影响向量化）：索引算术里的 i64 乘 /
    // 除 2^m / 转 double 在运行期守卫下可缩成单指令序列，见
    // backend/vect_planner_intfast.cpp。
    L.int_fast_plan();
    // float 保序提取会 movhlps 破坏 expr 寄存器：expr 末次使用晚于本 RedStore
    //（被另一 reduction/map 存储共享）时必须用 scratch 副本提取。先占 FSCR。
    for (const Red& r : L.reds) {
        if (!r.is_float) continue;
        auto lu = L.last_use.find(L.resolve_src(r.expr));
        if (lu != L.last_use.end() && lu->second > r.store_pos) {
            L.FSCR = L.take(kMRegNone);
            if (L.FSCR == kMRegNone) return false;
            break;
        }
    }
    // 累加写 / 散射写的高 lane 抽取 scratch（阶段 B5 阶段 2/3）：两者从不同时
    // 使用，共用一个；且优先借用「单条指令内原子使用、跨指令不 live」的序列
    // scratch（与 sqrt 的借用同一思路）—— nbody advance 内层就是这样才够寄存器。
    bool has_scatter = L.has_stride;
    for (const Access& a : L.accesses)
        if (a.write && a.coef > 1) has_scatter = true;
    if (!L.acc_stores.empty() || has_scatter) {
        if (L.GSCR != kMRegNone && !L.acc_stores.empty()) L.ACCTMP = L.GSCR;
        else if (L.GSCR != kMRegNone) L.ACCTMP = L.GSCR;
        else if (L.SEQ1 != kMRegNone) L.ACCTMP = L.SEQ1;
        else L.ACCTMP = L.take(kMRegNone);
        if (L.ACCTMP == kMRegNone) return false;
        L.SCATMP = L.ACCTMP;
    }
    // 临时值线性扫描（含归纳变量物化寄存器的分配/释放），见 vect_alloc_temps。
    {
        AsmGen::VTempPlan plan;
        plan.body = &L.BI; plan.role = &L.role; plan.last_use = &L.last_use; plan.cls = &L.cls;
        plan.pool = &L.xmm_pool; plan.tmp_reg = &L.tmp_reg;
        plan.jvec = L.JVEC; plan.j_first = L.j_first; plan.j_last = L.j_last;
        plan.acc_stores = &L.acc_stores;
        if (!gen_.vect_alloc_temps(&plan)) return false;
        L.JVEC = plan.jvec;
    }

    // ── AVX2 4-lane（整数路径，运行时派发）──────────────────────────────
    // 体块里只要出现浮点值（VecF/InvF）或浮点累加器，就整段留给 SSE2 2-lane：
    // 浮点 reduction 必须保序（逐位一致），4-lane 拿不到收益（文档 §P3）。
    // 判据只有 IR 结构（分类结果），没有任何基准名/基准字面量。
    for (auto& [v, cc] : L.cls)
        if (cc.kind == vect::VK::VecF || cc.kind == vect::VK::InvF) L.avx_int = false;
    for (const Red& r : L.reds) if (r.is_float) L.avx_int = false;
    // coef==0 的不变量下标元素装载只在 SSE2 2-lane 里做了广播；4-lane 发射器
    // 没有这条路径 → 含这类访问的循环整段留给 SSE2。
    for (const Access& a : L.accesses) if (a.coef == 0) L.avx_int = false;
    // 重复地址累加写只有 SSE2 序列（4-lane 发射器不认这个角色）→ 也留给 SSE2。
    for (Role r : L.role) if (r == Role::AccStore) L.avx_int = false;
    // R9：整数 Eq/Ne 比较（`count += (a[i] == c)` 这类 predicate 归约）已有
    // 4-lane 序列（vect_avx2.cpp 的 Cmp 步骤：vpcmpeqq 逐 64 位 lane + >>63）。
    // 证不出来的形态（有序比较 / 指针判等 / 寄存器不够）由发射器在计划阶段
    // 整段返回 false，回退 SSE2。
    // 回退判据：PYADAMAS_AVX2_CMP=0（新开关，默认开）或 PYADAMAS_AVX2=0 时
    // 恢复基线判据（含 Cmp 的循环整段留给 SSE2，tf 尾快路径与改动前一致）。
    if (L.has_cmp && !vect_avx2_cmp_on()) L.avx_int = false;
    // 跨组地址区间不相交守卫只有 SSE2 序列（4-lane 发射器不认）→ 留给 SSE2。
    if (!L.dj_guards.empty()) L.avx_int = false;
    // 不变量步长（两 lane 是 q / q+p 的散射访问）：SSE2 2-lane 有专门的散射写
    // 序列；R12 起 4-lane 也能做（4 个逐 lane 标量 store，写值限 imm32 常量，
    // 见 backend/vect_avx2.cpp 的 vect_avx2_scatter_emit）。开关关闭 → 回到
    // 基线：步长循环整段留给 SSE2（产物逐字节相同）。
    if (L.has_stride && !vect_avx2_scatter_on()) L.avx_int = false;

    // ── 全部分析通过 → 发射向量前奏 ──────────────────────────────────────
    VGuardProv prov = make_prov();   // R8 守卫 prologue 值缓存（见 VGuardProv）
    L.tail = gen_.fresh_label("vecttail");
    L.vec = gen_.fresh_label("vectvec");
    // R5 尾处理（PYADAMAS_VECT_TAIL_FAST，默认开；=0 逐字节回退）：2-lane 覆盖不到
    // 的奇余数（恰 1 个元素）不再走「逐元素全检查」的标量体。判据 tf_ok() 只看本循环
    // 的形状/寄存器可行性（无 AVX 4/8-lane 段、无步长形状、无 packed 浮点累加、有
    // hi-only 写所需的 scratch），与基准名/循环形状无关。
    // 含 AVX 4/8-lane 发射段的循环不启用：它们的退出/余数约定与本路径不同（余数
    // 仍走标量），判据是发射器结构（avx_int / avx512f 尝试条件），不是基准形状。
    // AVX-512F 纯浮点 map 段只在 pa_cpu_avx512 非 0 时进入，否则先跳 2-lane 循环
    // （见 backend/vect_avx512.cpp 的入口分派），所以它与尾快路径可共存：AVX-512
    // 段自己的退出按 8 的倍数取整后跳标量尾，不会与这里的 hi 尾交错。
    L.tf = L.tf_ok() && !L.avx_int;
    if (L.tf) {
        L.tf_odd = gen_.fresh_label("vecttfodd");
        L.tf_redo = gen_.fresh_label("vecttfrd");
        L.tf_red = gen_.fresh_label("vecttfrd0");
    }
    if (std::getenv("PYADAMAS_VECT_DBG"))
        std::fprintf(stderr, "[vect] vectorize loop body bb%d (sJ=%d reds=%zu lists=%zu inv=%zu)\n",
                     L.body_bi, L.sJ, L.reds.size(), L.lists.size(), L.uniq_inv.size());
    gen_.comment("VECT generic loop (PYADAMAS_VECT): SSE2 2-lane map/reduction");
    if (L.j_stack) gen_.emit2(MOp::kMovq, jloc, L.JREG);

    // 守卫：j+1<n、j>=0。
    gen_.emit2(MOp::kLeaq, AsmGen::op_mem(L.JREG, 1), kRax);
    gen_.emit2(MOp::kCmpq, L.n_op, kRax);
    // 尾快路径：j+1 == n（恰余 1 个元素）也要跑完守卫+setup，再由入口分派进 hi-only
    // 尾；j+1 > n（trip<=0，cond 已排除）才直接标量。非尾快路径与改动前逐字节相同。
    gen_.emit_jmp(L.tf ? MOp::kJg : MOp::kJge, L.tail);
    gen_.emit2(MOp::kTestq, L.JREG, L.JREG);
    gen_.emit_jmp(MOp::kJs, L.tail);

    // 每 list：kind==0（发射见 VectPlanner::emit_kind_guards；向量路径不做
    // 逐元素检查，元素类型/kind 必须在入口一次证完）。
    if (!emit_kind_guards(L, prov, vect_float_list_on())) return false;
    // 每基址键：0 <= coef*(n-1)+inv+off < len（逐步 jo 溢出检查 → 跳标量）。
    for (const AffBase& bb : L.bases)
        if (!vect_affine_guard(L.list_base_mop(L.list_rep[bb.key]), bb, L.n_op, L.tail, &prov))
            return false;
    // 同对象读写的 inv 判等守卫（循环版本化：证不出相等就走标量）。
    for (const AffEq& eq : L.inv_eq) vect_affine_inv_eq(eq, L.tail, &prov);
    // 跨组地址区间不相交守卫（阶段 B5 阶段 4）：证不出无跨 lane 依赖 → 标量。
    for (const VDisjointGuard& dg : L.dj_guards)
        if (!vect_affine_disjoint(dg.w, dg.wmin, dg.wmax, dg.r, dg.rmin, dg.rmax,
                                  L.JREG, L.n_op, L.tail, &prov)) return false;
    // 32 位守卫快路径（0.418）：证明索引算术的 i64 值 < 2^31；失败回标量尾。
    L.emit_int_fast_guards();
    // 基址常驻寄存器：base = data + inv*8。
    for (const AffBase& bb : L.bases)
        vect_affine_base(L.list_base_mop(L.list_rep[bb.key]), bb, bb.reg, &prov);
    // 别名守卫：不同 list 对象两两判等。
    for (size_t i = 0; i < L.lists.size(); ++i)
        for (size_t j = i + 1; j < L.lists.size(); ++j) {
            const MReg a = prov_load(prov, L.list_base_mop(L.list_rep[L.lists[i]]), kRax);
            gen_.emit2(MOp::kCmpq, L.list_base_mop(L.list_rep[L.lists[j]]), mreg_operand(a));
            // 相等 → 不同 vreg 可能持同一对象，无法静态证明偏移安全 → 保守标量。
            gen_.emit_jmp(MOp::kJe, L.tail);
        }
    // setup：不变量广播（float 用 movsd/位模式，int 用 movq）。
    for (VReg v : L.uniq_inv) {
        MReg rr = L.inv_reg[v];
        const Inst* d = gen_.simd_def(v);
        if (d && d->op == IrOp::ConstFloat) {
            gen_.emit_imm_hex(MOp::kMovq, f64_bits(d->fimm), kRax);
            gen_.emit2(MOp::kMovq, kRax, rr);
        } else if (d && d->op == IrOp::ConstInt) {
            gen_.emit_imm(MOp::kMovq, d->imm, kRax);
            gen_.emit2(MOp::kMovq, kRax, rr);
        } else if (ir_is_float(gen_.ty_of(v))) {
            gen_.emit2(MOp::kMovsd, L.list_base_mop(v), rr);
        } else {
            gen_.emit2(MOp::kMovq, L.list_base_mop(v), rr);
        }
        gen_.emit2(MOp::kMovlhps, rr, rr);
    }
    if (L.has_convert) {
        gen_.emit_imm_hex(MOp::kMovq, f64_bits(4294967296.0), kRax);  // 2^32
        gen_.emit2(MOp::kMovq, kRax, L.TWO32);
        gen_.emit2(MOp::kMovlhps, L.TWO32, L.TWO32);
    }
    // sqrt 的 0.0 比较量在每次 sqrt 序列里现清（借用其它 scratch，不能假设
    // 循环期间保持不变），见发射处的 CallRt 分支。
    for (const Red& r : L.reds) {
        if (r.is_float) {
            if (r.acc_stack) gen_.emit2(MOp::kMovsd, r.loc, r.XT);  // 内存装载清零高 lane
            else if (gen_.vect_fastfloat()) {                       // 寄存器 acc：显式清高 lane
                gen_.emit2(MOp::kPxor, L.HSCR, L.HSCR);
                gen_.emit2(MOp::kMovsd, r.XT, L.HSCR);
                gen_.emit2(MOp::kMovapd, L.HSCR, r.XT);
            }
        } else {
            // int acc 必须装载槽的**当前值**进低 lane（高 lane 自动清 0）：
            // 循环前累加器可能非 0（t=49; for...: t+=n）。pxor 清 0 + 出口覆盖写
            // 会丢前值（静默算错）。出口水平求和 = 前值 + 向量和（模 2^64 结合律
            // 精确），写回槽后标量尾续加。
            gen_.emit2(MOp::kMovq, r.loc, r.IACC);
        }
    }
    // 跨步计数器初始化：K = coef*8*j（j 已从栈提到 JREG）。
    for (int64_t c : L.kcoefs) vect_affine_kinit(L.kreg[c], L.JREG, c);

    // ── R5 尾快路径：入口分派 ──────────────────────────────────────────
    if (L.tf) {
        // 入口分派：trip==1（j+1 == n，恰 1 个元素）→ hi-only 尾；否则成对路径。
        // 两条路径共用上面已证完的 kind/len/别名/不交叠守卫结论。
        const std::string pair_entry = gen_.fresh_label("vecttfp");
        gen_.emit2(MOp::kLeaq, AsmGen::op_mem(L.JREG, 1), kRax);
        gen_.emit2(MOp::kCmpq, L.n_op, kRax);
        gen_.emit_jmp(MOp::kJl, pair_entry);
        gen_.emit2(MOp::kTestq, L.JREG, L.JREG);
        gen_.emit_jmp(MOp::kJe, L.tail);   // j==0（n==1）：无 lane j-1，回标量
        gen_.emit_jmp(MOp::kJmp, L.tf_odd);
        gen_.label(pair_entry);
    }
    L.avx.body = &L.BI; L.avx.role = &L.role; L.avx.acc = &L.accesses; L.avx.acc_at = &L.acc_at;
    L.avx.bases = &L.bases; L.avx.reds = &L.reds; L.avx.xmm_of = &L.xmm_of_fn;
    L.avx.uniq_inv = &L.uniq_inv; L.avx.inv_reg = &L.inv_reg;
    L.avx.kcoefs = &L.kcoefs; L.avx.kreg = &L.kreg; L.avx.xmm_pool = &L.xmm_pool;
    L.avx.jreg = L.JREG; L.avx.j_stack = L.j_stack; L.avx.jloc = jloc; L.avx.n_op = L.n_op;
    L.avx.gscr = L.GSCR; L.avx.seq1 = L.SEQ1; L.avx.seq2 = L.SEQ2; L.avx.hscr = L.HSCR;
    L.avx.jvec = L.JVEC; L.avx.has_j = (L.JVEC != kMRegNone);
    L.avx.has_stride = L.has_stride; L.avx.j1 = L.J1REG; L.avx.s2 = L.S2REG;
    L.avx.stride_slot = L.stride_slot;
    L.avx.vec = &L.vec; L.avx.int_ok = L.avx_int;
    // R18：AVX2 4-lane 浮点（PYADAMAS_AVX2F，默认开）的上下文。
    L.avx.intfast_mul = &L.intfast_mul;
    L.avx.intfast_div = &L.intfast_div;
    L.avx.intfast_conv = &L.intfast_conv;
    L.avx.resolve = &L.resolve_fn;
    L.avx.two32 = L.TWO32;
    L.avx.fastfloat = gen_.vect_fastfloat();
    // 不变量步长的入口守卫与推进量（J1 = q+p、S2 = 2p）必须在 4-lane 段之前：
    // 4-lane 派发失败时跳 SSE2 循环入口，那里需要 J1/S2 已就绪。对 has_stride
    // 且 avx_int=false 的老路径，这一段与基线逐字节相同（原位置到这中间没有任何
    // 非零字节发射：tf 对步长形状必为 false，avx512/avx2 在 int_ok=false 时零字节）。
    if (L.has_stride) stride_loop_prologue(L);
    if (L.avx_int) {
        // AVX-512 8-lane 先发；无 AVX512 或形状不支持时跳 AVX2 4-lane 入口。
        const std::string avx2_entry = gen_.fresh_label("vect4e");
        L.avx512 = gen_.vect_avx512_emit(L.avx, &L.vexit512, avx2_entry);
        if (L.avx512) gen_.label(avx2_entry);
        L.avx2 = gen_.vect_avx2_emit(L.avx, &L.vexit);
    } else if (!vect_avx2f_on()) {
        // PYADAMAS_AVX2F=0：浮点体块与基线完全一致（不消耗 fresh_label，
        // AVX-512F 的派发失败目标仍是 SSE2 2-lane，产物逐字节回退）。
        if (L.reds.empty() && !L.has_cmp && L.dj_guards.empty() && !L.has_stride)
            L.avx512f = gen_.vect_avx512f_emit(L.avx, &L.vexitf);
    } else {
        // R18：浮点体块的 4-lane（PYADAMAS_AVX2F，默认开）。纯浮点 map 先试
        // AVX-512F 8-lane（更快），派发失败跳 4-lane 入口；4-lane 自己失败时
        // 零字节返回、由它的入口代码直接跳回 SSE2 2-lane（fallback 标签只
        // 在 AVX-512F 成功时存在，失败时空发射器不会引用它）。
        const std::string f4_entry = gen_.fresh_label("vect4f");
        if (L.reds.empty() && !L.has_cmp && L.dj_guards.empty() && !L.has_stride) {
            L.avx512f = gen_.vect_avx512f_emit(L.avx, &L.vexitf, f4_entry);
            if (L.avx512f) gen_.label(f4_entry);
        }
        L.avx2f = gen_.vect_avx2f_emit(L.avx, &L.vexit);
    }

    // pshufd 三操作数形式（本 GAS 不接受两操作数写法，同 backend/simd.cpp）。
    // 向量循环体。
    gen_.label(L.vec);
    // ── 向量循环体（SSE2 2-lane 常规成对发射；实现在 backend/vect_planner_body.cpp）──
    if (!L.emit_body(false)) return false;
    // 跨步计数器推进：一条向量迭代消费 2 个 lane，各跨 coef 个元素。
    for (int64_t c : L.kcoefs) vect_affine_step(L.kreg[c], c);
    if (L.has_stride) {
        // 不变步长：q += 2p，J1 = q + p 同步推进；下一对 lane 有效 ⇔ J1 < n。
        gen_.emit2(MOp::kAddq, L.S2REG, L.JREG);
        gen_.emit2(MOp::kAddq, L.S2REG, L.J1REG);
        if (L.j_stack) gen_.emit2(MOp::kMovq, L.JREG, jloc);
        gen_.emit2(MOp::kCmpq, L.n_op, L.J1REG);
        gen_.emit_jmp(MOp::kJl, L.vec);
    } else {
    // j += 2（+ 写回栈）。
    gen_.emit_imm(MOp::kAddq, 2, L.JREG);
    if (L.j_stack) gen_.emit2(MOp::kMovq, L.JREG, jloc);
    // 循环条件：j+1<n。
    gen_.emit2(MOp::kLeaq, AsmGen::op_mem(L.JREG, 1), kRax);
    gen_.emit2(MOp::kCmpq, L.n_op, kRax);
    gen_.emit_jmp(MOp::kJl, L.vec);
    }
    // R5：成对循环退出时 j == n（偶数，无余数）或 j == n-1（奇余 1）。后者进 hi-only
    // 尾（与入口 trip==1 分派同一条 tf_odd 路径：两处的 JREG 都恰是 n-1）。
    if (L.tf) {
        gen_.emit2(MOp::kLeaq, AsmGen::op_mem(L.JREG, 1), kRax);
        gen_.emit2(MOp::kCmpq, L.n_op, kRax);
        gen_.emit_jmp(MOp::kJe, L.tf_odd);
    }
    if (L.avx2 || L.avx2f) gen_.label(L.vexit); // AVX2 段与 SSE2 段在此汇合
    if (L.avx512) gen_.label(L.vexit512);       // AVX-512 段出口（同址）
    if (L.avx512f) gen_.label(L.vexitf);        // AVX-512F 浮点 map 段出口（同址）
    // R5：归约出口。hi-only 尾体（与 AVX 出口）都跳到这里，再做水平求和。
    if (L.tf) gen_.label(L.tf_red);
    // 出口：各 int reduction 水平求和写回槽（标量尾/cond/end 读最新）。
    // HSCR 先占且不与任何 IACC 冲突；逐个求和写回，相互独立。
    for (const Red& r : L.reds) {
        if (r.is_float) {
            if (gen_.vect_fastfloat()) {  // packed 出口：acc.lo += acc.hi
                gen_.emit2(MOp::kMovhlps, r.XT, L.HSCR);
                gen_.emit2(MOp::kAddsd, L.HSCR, r.XT);
                if (r.acc_stack) gen_.emit2(MOp::kMovsd, r.XT, r.loc);
            }
            continue;
        }
        gen_.emit2(MOp::kMovhlps, r.IACC, L.HSCR);
        gen_.emit2(MOp::kPaddq, L.HSCR, r.IACC);
        gen_.emit2(MOp::kMovq, r.IACC, kRax);
        gen_.emit2(MOp::kMovq, kRax, r.loc);
    }
    // jmp cond：j==n 精确退出；j==n-1 经 cond 回体块走标量尾（入口守卫失败）。
    gen_.emit_jmp(MOp::kJmp, gen_.block_label(L.cond_bi));
    // ── R5 hi-only 尾（PHA：PYADAMAS_VECT_TAIL_FAST，默认开；=0 零字节发射）──────
    // 两条来路都保证 JREG == n-1、K == coef*8*(n-1)（入口 trip==1 时 setup 已按
    // j=n-1 初始化；成对循环退出时 j 正是 n-1）。hi 体按 lanes [n-2, n-1] 计算，     // 只保留 lane1（= 尚未处理的 n-1）的写；lane0 是上一对已处理的元素。
    // 地址合法性：入口守卫已证明 index(j) 对任意 0<=j<=n-1 在界内且非负（affine
    // 守卫对 j=n-1 取上界、对 inv+off_min 取下界，coef>=0 → 单调），lane n-2 在界内。
    if (L.tf) {
        gen_.label(L.tf_odd);
        gen_.emit2(MOp::kLeaq, AsmGen::op_mem(L.JREG, -1), L.JREG);   // JREG = n-2
        if (L.j_stack) gen_.emit2(MOp::kMovq, L.JREG, jloc);
        for (int64_t c : L.kcoefs) gen_.emit_imm(MOp::kSubq, c * 8, L.kreg[c]);
        if (!L.emit_body(true)) return false;                        // hi-only 体
        gen_.emit_imm(MOp::kAddq, 2, L.JREG);                        // JREG = n
        if (L.j_stack) gen_.emit2(MOp::kMovq, L.JREG, jloc);
        gen_.emit_jmp(MOp::kJmp, L.tf_red);
        // hi 体内部的 sqrt 负数守卫回退：lane1 的值域与它上次被处理时相同，实际不会
        // 触发；真触发时把 JREG 恢复成 n-1 再交原标量尾（语义原样）。
        gen_.label(L.tf_redo);
        gen_.emit_imm(MOp::kAddq, 1, L.JREG);
        if (L.j_stack) gen_.emit2(MOp::kMovq, L.JREG, jloc);
        gen_.emit_jmp(MOp::kJmp, L.tail);
    }
    gen_.label(L.tail);                                          // 其后 gen_block 照常发标量体
    return true;
}
}  // namespace pyadamas
