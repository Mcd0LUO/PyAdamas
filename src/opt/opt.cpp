// opt/opt.cpp —— O1/O2 优化驱动
//
// 折叠/DCE 见 opt/fold.cpp，内联与直接调用见 opt/inline.cpp，
// LICM 与下标版本化见 opt/loop.cpp；这里只按顺序调度。
#include "opt/detail.h"
#include "opt/stats.h"
#include <cstdlib>
#include <unordered_map>

namespace pyadamas {

using namespace optdetail;

namespace {

// R51 生产性能 A/B 逃生门（默认关）：PYADAMAS_NO_INLINE=1 时 -O2/-O3 跳过
// inline#1 → rewrite_direct_calls → inline#2 三段（其余 pass 顺序/行为不变）。
// 仅用于隔离量化「内联链在生产 -O2 的真实收益」；未设或非 "1" 时走原路径，
// 生成物与改动前逐字节相同。已进缓存键（src/driver/build_cache.cpp）。
bool no_inline_chain_on() {
    static const bool on = [] {
        const char* e = std::getenv("PYADAMAS_NO_INLINE");
        return e != nullptr && e[0] == '1' && e[1] == '\0';
    }();
    return on;
}

// self_unroll 层数（PYADAMAS_SELF_UNROLL_LAYERS）。R53 起默认 2：layer=1 先按原
// 严格界展开一层，命中的函数再按放宽界展开第二层；只有「已被 layer=1 命中的纯标量
// 自递归函数」会被展开，不会引入新的函数类别（layer=1 未命中则直接返回）。
// 显式 =1 回到 R52 之前的单层行为（产物与 master 默认逐字节相同），是唯一的逃生门。
// 12 基准里层 2 只有 fib 命中；层数影响栈深度可观测面（见 docs/arch/112-r53-unroll.md）。
int self_unroll_layers() {
    static const int layers = [] {
        const char* e = std::getenv("PYADAMAS_SELF_UNROLL_LAYERS");
        if (e == nullptr || e[0] == '\0') return 2;
        const int v = e[0] - '0';
        if (v < 1) return 1;
        return v > 2 ? 2 : v;
    }();
    return layers;
}

// R54 INLINE_OPT P4 尾递归模加法（TRMA）层数（PYADAMAS_TAILR1）。
// 未设/0 = 关；1 = 只做 TRMA（累加器循环 + 单自调用）；2..8 = 再在自调用点
// 内联 1..7 层（循环套循环，每层用原始 4 块体做内联源、代码线性增长）。12 基准
// 里只有 fib 命中该形状；R54 实测判负（见 docs/arch/117），默认关。产物 A/B 时
// 配合独立 modcache（--rebuild）使用。
int tailr1_levels() {
    static const int levels = [] {
        const char* e = std::getenv("PYADAMAS_TAILR1");
        if (e == nullptr || e[0] == '\0') return 0;
        const int v = e[0] - '0';
        if (v < 1) return 0;
        return v > 8 ? 8 : v;
    }();
    return levels;
}

}  // namespace

// ─────────────────────────────────────────────────────────────────────────────
// PASS ORDER CONTRACT —— O1/O2 的固定 pass 顺序（tools/check_pass_order.py 校验）
//
// R24 起 29 个 opt_stats_run 的静态顺序即本表顺序；23 个不同变换，6 处重复调度
// （inline×2、forward_slot_loads×2、fuse_dict_tryget×2、if_convert_accumulators×2、
// cse×2、rotate_loops×2；fold×2 走 opt_stats_observe 未注册，见「注 1」）。
// 顺序硬编码在 optimize_ir() 里是刻意的：pass 之间有真实的次序依赖，不是可扩展框架。
// 改动规则：改顺序 / 新增 pass 必须同时更新本表 + tools/check_pass_order.py 的 EXPECTED；
// 新增 pass 还要同步 tools/check_doc_numbers.py 校验的 pass 计数（docs/arch/00-overview.md「26 个 pass」）。
//
//  序号  pass 名                     依赖的前序 pass        为什么在这里 / 为什么重复
// PASS-ORDER-BEGIN
//   1  inline#1                    fold_dce              首轮 fold 清常量/DCE 后第一轮内联静态小函数（内联会引入新的常量操作数）
//   2  rewrite_direct_calls        inline#1              内联后把剩余静态调用改成直接调用（调用图不变，只是边的种类变了）
//   3  inline#2                    rewrite_direct_calls  直接化产生新的 call.direct：静态可解析的闭包调用现在也是直接下标，给第二轮内联机会
//   4  tailr1                     inline#2             R54 INLINE_OPT P4 尾递归模加法（TRMA，PYADAMAS_TAILR1 门控，默认关）：纯标量双自递归 f(n)=A(n)+f(n-k) 折成「累加器循环 + 单自调用」（g++ tailr1 同类变换）；放大：常规内联后递归体已定型，且变换后 4 块超出 self_unroll 单层界（≤3 块），两者不叠加
//   5  self_unroll                 inline#2              纯标量自递归单层展开（fib 形态）；放常规内联后：递归 callee 常规内联本就跳过，克隆体里的自调用不会再命中
//   6  exc_direct                  inline#2              跨函数 raise 内联后才知道自己在保护区里；且必须早于 LICM/ifconv——它用块布局下标区间判保护区，依赖 fn.blocks 顺序=布局顺序
//   7  licm                        exc_direct            内联/直接化后的 CFG 再做循环不变量外提
//   8  forward_slot_loads#1        licm                  短路布尔经临时槽往返：转发+分支线程化，让 cmp+branch 融合
//   9  unroll_const_loops          forward_slot_loads#1  常量 trip count 循环全展开（PYADAMAS_UNROLL_CONST，默认开）：range 的 LO/HI/STEP 全是编译期常量、trip 小（≤8）时把循环体复制成直线代码，每轮归纳变量代入常量，由它派生的下标重算/守卫交给后续 fold；放槽位转发之后（循环变量读已归一到私有计数器槽，起始常量可证）、内层循环优化之前（展开出的内层循环还能吃 BCE/旋转/向量化）
//   10  forward_global_loads        forward_slot_loads#1  全局赋值后立即读回（模块级循环变量当 self）：转发掉 load.global
//  11  fuse_dict_bump              forward_global_loads  字典计数器融合 d[k]=d.get(k,def)+delta；放内联后（可能带进新形态）、CSE 前
//  12  fuse_dict_tryget            fuse_dict_bump        contains+get 双查找融合；放内联后、bump 后（两类形态互不重叠）
//  13  if_convert_accumulators#1   fuse_dict_tryget      简单菱形 if 压成单块；放全局寄存器化之前：先简化 CFG，让提升看到单块循环体（向量化器的第一道门）
//  14  promote_globals_in_loops    if_convert_accumulators#1 循环内全局标量寄存器化；入口模块私有标量全局允许循环体有用户调用（实测全局访问慢 8.7 倍）
//  15  fuse_dict_tryget#2          promote_globals_in_loops 提升把 global 变 slot 后 same_slot 判据才可能满足（融合器只认 load.slot）；再跑纯结构融合
//  16  if_convert_accumulators#2   fuse_dict_tryget#2    提升把模块级累加器变成槽后，之前因「累加器是全局」被拒的菱形此刻满足「槽累加器 ±1」判据；判据/变换与 #11 完全相同
//  17  version_bounds_function     if_convert_accumulators#2 循环内不变量的检查型下标：入口检一次边界，通过则走无检查的循环副本
//  18  rotate_loops_function#1     version_bounds_function 旧形状循环旋转：头块分支直接指向回边块（单块循环体 while），体块回边改走条件 latch
//  19  forward_slot_loads#2        rotate_loops_function#1 旋转后 CFG 变了，再收一次新的 load+branch 形态（#7 的补充轮）
//  20  cse#1                       forward_slot_loads#2  跨块 CSE：条件块算过的纯表达式（如循环条件里的 zr*zr）在体块里复用
//  21  dedup_block_loads           cse#1                 LOOP_OPT&4 门控：循环体块去重；loop_opt 链路顺序为 去重→CSE→线程化→仿射 BCE
//  22  cse#2                       dedup_block_loads     LOOP_OPT&4 门控：去重合并块后暴露的公共表达式再收一遍（与 cse#1 同判据，输入形态不同）
//  23  thread_jump_blocks          cse#2                 LOOP_OPT&1 门控：跳转线程化，消掉串联的空块跳转
//  24  version_bounds_affine       thread_jump_blocks    LOOP_OPT&2 门控：仿射 BCE；要求循环体调用的函数保证 list len/elem_kind 不变（shape_inert 分析）
//  25  loop_bound_bce              version_bounds_affine R22 while 形态「循环条件即下标上界」BCE（PYADAMAS_WHILE_BCE，默认开）：不版本化不加守卫，直接复用 while 头块已有的 iv<bound 比较；同一调用点内还有 R33 双 IV 对消循环的**版本化** BCE（PYADAMAS_DUAL_IV_BCE，默认开：while i<m 且 i 每轮 +1、m 每轮 -1，入口守卫 m0<len 后走 unchecked 克隆）与 R53 单 IV 左移复制循环的版本化 BCE（PYADAMAS_SHIFT_BCE，默认开：while j<i: a[j]=a[j+1]; j+=1，入口守卫 i<len(a)+elem_kind==0 后走 unchecked 克隆，等价于 C++ 侧 g++ 的 memmove 变换但无调用开销）；放 ILV 之后（ILV 克隆会改写循环形状），旋转之前（旋转改回边位置会让循环识别失败）
//  26  rotate_loops_function#2     loop_bound_bce        PYADAMAS_LOOP_ROTATE 门控的通用形状旋转：头块 branch 后继不必是回边块（for/continue 多块循环体）。必须晚于 BCE/ILV——旋转改变自然循环回边位置，先旋转会让 BCE 匹配不到（nqueens 实测 −31M Ir）
//  27  rc_redundant_pairs          rotate_loops_function#2 所有 CFG 变换之后：内联/旋转产生新的相邻 temp/temp_take 对，再消除 RC 冗余
//  28  parity_fuse                rc_redundant_pairs    R55 奇偶分派循环的「奇数臂 + 后续偶数步」融合（PYADAMAS_PARITY_FUSE 默认开，=0 逐字节回退）：奇数臂算出的值奇偶性可证为偶时，把偶数臂的 //2 与计数 +1 融进奇数臂（跳过这一次的退出/奇偶检查与一次迭代）；判据为纯 IR 形状 + 局部奇偶格，无源码特判。必须放在所有 CFG 变换之后（旋转/BCE 会改循环形状；本遍只改块内指令与一条 jump 目标，不改块数）
//  29  rc_unknown_specialize       rc_redundant_pairs    静态类型已知的堆值不走 unknown 注册表查询（槽从 unknown 升级后残留的 dec_unknown）；
//  30  rc_immortal_elide           rc_unknown_specialize RC 惰性值消除（PYADAMAS_RC_IMMORTAL 默认开）：数据流证明 vreg/槽恒为 immortal 对象或 NULL 时删掉其 inc/dec/temp（本来就是空操作）；放所有 CFG/类型变换之后，不改所有权语义
//  31  inline_tuple_load           rc_immortal_elide    内联元组元素定偏移读（PYADAMAS_ITUP_LOAD opt-in，默认关）：本函数内可证内联的元组值（tuple.new <=8 元素、或本地「只 append 内联元组」的 list 槽读出）的 unchecked 常量下标读打 Inst::inline_tuple_base，后端用 base+48+8*idx 直接寻址（省掉 +16 取 data 指针一级）。必须排在 list_data_ptr **之前**：后者把 list 下标访问的 a 换成裸 data 指针，会切断元组值的 provenance 链；本遍只打标记、不改 CFG/不新建 vreg
//  32  list_data_ptr               inline_tuple_load   热循环 list data 指针提升（PYADAMAS_LIST_PTR 默认开，=0 回退）：同一堆槽的多次 unchecked 下标访问共享 data 指针，提到前置块（并在每次调用后重载）；新建缓存槽由后端优先放 callee-saved。必须是最后一个「改 CFG/访问形态」的变换
//  33  and_chain                   list_data_ptr       短路 and 链急切求值融合（PYADAMAS_AND_FUSE **默认开**，=0 回退）：把 cmp.eq(x_i,0) 的链式分支改写成「急切算完所有条件 + OR 成一个值 + 单分支」，消掉数据相关分支；被搬动指令必须纯且不抛（unchecked 下标读/槽读/算术），链长 <=6，body 单前驱。必须晚于 list_data_ptr（先合并会把 data 指针提升打散）。R33：修正合并后真边丢失 body 的 bug，并让 OR 与装载交错；配合 affine_ptr（#29 内的收尾）+ LOAD_BIN_MEM 后 nqueens 循环 21→10 条/轮、墙钟 −45.9%、pin 1.138→0.612（docs/arch/79）
//  34  arg_hoist                   and_chain            调用实参纯计算上提（PYADAMAS_ARG_HOIST **默认开**，=0 回退）：把「第二个调用实参的纯计算链」提到块内第一个调用之前；只搬不抛、只读 int/bool 形参槽的链，其它操作数必须已在目标点前定义。必须最后跑（读最终指令形态，只做块内重排、不改 CFG），后端据此做形参入口寄存器直通。fib 循环口径墙钟 −10%（docs/arch/85）
// PASS-ORDER-END
//
// 注 1：fold_dce 不用 opt_stats_run 注册（走 opt_stats_observe），在首尾各跑一次：
//       开头给内联/融合前清常量与死块；结尾折叠内联带进来的实参常量、清失效 load.global/func.addr。
// 注 2：#19/#20 仅 LOOP_OPT&4、#21 仅 LOOP_OPT&1、#22 仅 LOOP_OPT&2 执行；静态源码顺序即本表顺序，
//       运行时由门控决定（flag-off 不进入，opt_stats 也不会统计）。
// 注 3：devirt_vcall（PYADAMAS_DEVIRT_VCALL 门控）同样走 opt_stats_observe、不进上面
//       25 点顺序表：它是**模块级**分析（要一次看全模块的 vtable），固定排在所有
//       per-function pass 之前，没有可变的相对顺序。

void optimize_ir(IRModule& m, int opt_level, int loop_opt, bool inline_opt) {
    if (opt_level < 2) return;

    // 虚调用去虚拟化（opt/devirt.cpp 的 devirt_vcall_module，PYADAMAS_DEVIRT_VCALL
    // 门控，默认关）：必须排在所有 pass 之前 —— 后面的内联只认 call.direct，
    // 晚改就吃不到内联机会。模块级分析，不注册进 24 点顺序契约（见注 3）。
    // flag-off 不进入，opt_stats 也不统计它（与 #19-#22 同一口径）。
    if (devirt_vcall_on()) {
        const bool stats = opt_stats_on();
        std::vector<uint64_t> before;
        if (stats) {
            before.reserve(m.funcs.size());
            for (auto& fptr : m.funcs) before.push_back(opt_fp(*fptr));
        }
        devirt_vcall_module(m);
        if (stats)
            for (size_t i = 0; i < m.funcs.size(); ++i)
                opt_stats_observe("devirt_vcall", opt_fp(*m.funcs[i]) != before[i]);
    }

    // 2 路守卫直调（opt/devirt.cpp 的 devirt_guard_module，PYADAMAS_DEVIRT_GUARD
    // 门控，默认关）：多实现 VCall 的调用点静态候选 ≤2 时标注 Inst::guard_fn*，
    // 后端发射「比较实现指针 → 命中直调 / 未命中回退原 vcall」。必须与
    // devirt_vcall 同点（内联之前：内联只认 call.direct，看不见 VCall）。
    // 开这个门控时 A/B 规则一并执行（单实现仍然直调）；两个开关都开时
    // devirt_vcall 先跑，本 pass 只补 A/B 的剩余点（枚举/标注是幂等的）。
    if (devirt_guard_on()) {
        const bool stats = opt_stats_on();
        std::vector<uint64_t> before;
        if (stats) {
            before.reserve(m.funcs.size());
            for (auto& fptr : m.funcs) before.push_back(opt_fp(*fptr));
        }
        devirt_guard_module(m);
        if (stats)
            for (size_t i = 0; i < m.funcs.size(); ++i)
                opt_stats_observe("devirt_guard", opt_fp(*m.funcs[i]) != before[i]);
    }

    // 常量折叠 + 常量分支化简 + DCE。内联会引入新的常量操作数，
    // 所以在内联前后各跑一遍。
    auto fold_all = [&]() {
    for (auto& fptr : m.funcs) {
        IRFunction& fn = *fptr;

        // 扫描一遍常量定义，建立 vreg → 常量值。常量值是静态的，
        // 不依赖定义块是否执行，折叠不会改变控制流语义。
        std::unordered_map<VReg, CVal> consts;
        for (const auto& b : fn.blocks)
            for (const auto& in : b.insts) {
                if (in.dst == kNoReg) continue;
                if (in.op == IrOp::ConstInt) consts[in.dst] = CVal{false, in.imm, 0.0};
                else if (in.op == IrOp::ConstFloat)
                    consts[in.dst] = CVal{true, 0, in.fimm};
            }
        if (consts.empty()) {
            dce_function(fn);
            continue;
        }

        auto as_double = [&](VReg r, double& out) {
            auto it = consts.find(r);
            if (it == consts.end()) return false;
            out = it->second.is_float ? it->second.f : static_cast<double>(it->second.i);
            return true;
        };
        (void)as_double;

        for (auto& b : fn.blocks) {
            for (auto& in : b.insts) {
                // 常量条件分支 → jump
                if (in.op == IrOp::Branch) {
                    auto it = consts.find(in.a);
                    if (it == consts.end()) continue;
                    bool truth = it->second.is_float ? (it->second.f != 0.0 || it->second.f != it->second.f)
                                                     : (it->second.i != 0);
                    in.op = IrOp::Jump;
                    in.target = truth ? in.target : in.target2;
                    in.target2 = -1;
                    in.a = kNoReg;
                    continue;
                }

                auto ca = consts.find(in.a);
                auto cb = consts.find(in.b);
                bool has_a = ca != consts.end();
                bool has_b = cb != consts.end();

                if (in.op == IrOp::Bin && has_a && has_b) {
                    TypePtr t = in.ty;
                    if (!ir_is_float(t) && (ca->second.is_float || cb->second.is_float))
                        continue;  // 混合数值应已由 Convert 显式化，不猜
                    if (ir_is_float(t)) {
                        if (!bin_is_safe_float(in.bop)) continue;
                        double x = ca->second.is_float ? ca->second.f
                                                       : static_cast<double>(ca->second.i);
                        double y = cb->second.is_float ? cb->second.f
                                                       : static_cast<double>(cb->second.i);
                        double v = 0.0;
                        if (in.bop == BinKind::Add) v = x + y;
                        else if (in.bop == BinKind::Sub) v = x - y;
                        else v = x * y;
                        set_const_float(in, v);
                        consts[in.dst] = CVal{true, 0, v};
                    } else {
                        if (!bin_is_safe_int(in.bop)) continue;
                        uint64_t x = static_cast<uint64_t>(ca->second.is_float
                                                               ? static_cast<int64_t>(ca->second.f)
                                                               : ca->second.i);
                        uint64_t y = static_cast<uint64_t>(cb->second.is_float
                                                               ? static_cast<int64_t>(cb->second.f)
                                                               : cb->second.i);
                        uint64_t v = 0;
                        switch (in.bop) {
                            case BinKind::Add: v = x + y; break;
                            case BinKind::Sub: v = x - y; break;
                            case BinKind::Mul: v = x * y; break;
                            case BinKind::BitAnd: v = x & y; break;
                            case BinKind::BitOr: v = x | y; break;
                            case BinKind::BitXor: v = x ^ y; break;
                            default: break;
                        }
                        // 定宽整数（P1）：折叠结果必须按结果类型回绕到规范值。
                        // 否则 u8 的 250+10 会被折叠成 260 存进 u8 槽，
                        // 后面的读取（print/比较）就拿到越界值——静默算错。
                        int64_t fv = in.ty && is_fixed_int(in.ty)
                                         ? int_narrow_value(in.ty, v)
                                         : static_cast<int64_t>(v);
                        set_const_int(in, fv);
                        consts[in.dst] = CVal{false, fv, 0.0};
                    }
                    continue;
                }

                if (in.op == IrOp::Un && has_a) {
                    if (ir_is_float(in.ty)) {
                        if (in.uop != UnKind::Neg) continue;
                        double x = ca->second.is_float ? ca->second.f
                                                       : static_cast<double>(ca->second.i);
                        set_const_float(in, -x);
                        consts[in.dst] = CVal{true, 0, -x};
                    } else if (in.uop == UnKind::Neg) {
                        uint64_t x = static_cast<uint64_t>(ca->second.i);
                        uint64_t v = uint64_t(0) - x;
                        if (in.ty && is_fixed_int(in.ty)) v = static_cast<uint64_t>(int_narrow_value(in.ty, v));
                        set_const_int(in, static_cast<int64_t>(v));
                        consts[in.dst] = CVal{false, static_cast<int64_t>(v), 0.0};
                    } else if (in.uop == UnKind::BitNot) {
                        uint64_t v = static_cast<uint64_t>(~ca->second.i);
                        if (in.ty && is_fixed_int(in.ty)) v = static_cast<uint64_t>(int_narrow_value(in.ty, v));
                        set_const_int(in, static_cast<int64_t>(v));
                        consts[in.dst] = CVal{false, static_cast<int64_t>(v), 0.0};
                    } else if (in.uop == UnKind::Not) {
                        bool x = ca->second.is_float ? (ca->second.f != 0.0) : (ca->second.i != 0);
                        set_const_int(in, x ? 0 : 1);
                        consts[in.dst] = CVal{false, x ? 0 : 1, 0.0};
                    }
                    continue;
                }

                if (in.op == IrOp::Convert && has_a) {
                    TypePtr to = in.ty;
                    if (!to) continue;
                    if (to->kind == TyKind::Bool) {
                        bool x = ca->second.is_float ? (ca->second.f != 0.0)
                                                     : (ca->second.i != 0);
                        set_const_int(in, x ? 1 : 0);
                        consts[in.dst] = CVal{false, x ? 1 : 0, 0.0};
                    } else if (to->kind == TyKind::Int) {
                        int64_t v;
                        if (ca->second.is_float) {
                            double d = ca->second.f;
                            // cvttsd2si 越界是未定义的；只在安全范围折叠。
                            if (!(d >= -9.2e18 && d <= 9.2e18)) continue;
                            v = static_cast<int64_t>(d);
                        } else {
                            v = ca->second.i;
                        }
                        set_const_int(in, v);
                        consts[in.dst] = CVal{false, v, 0.0};
                    } else if (is_fixed_int(to)) {
                        // 定宽目标：先截断回绕（与 codegen 的 movsbq/movzbq 同语义）。
                        uint64_t raw;
                        if (ca->second.is_float) {
                            double d = ca->second.f;
                            if (!(d >= -9.2e18 && d <= 9.2e18)) continue;
                            raw = static_cast<uint64_t>(static_cast<int64_t>(d));
                        } else {
                            raw = static_cast<uint64_t>(ca->second.i);
                        }
                        int64_t v = int_narrow_value(to, raw);
                        set_const_int(in, v);
                        consts[in.dst] = CVal{false, v, 0.0};
                    } else if (to->kind == TyKind::Float) {
                        // u64 → double 必须按无符号折叠（≥ 2^63 的有符号解释是错的）。
                        TypePtr from_ty = in.a < fn.vreg_ty.size() ? fn.vreg_ty[in.a] : nullptr;
                        double v = ca->second.is_float
                                       ? ca->second.f
                                       : (from_ty && from_ty->kind == TyKind::U64
                                              ? static_cast<double>(static_cast<uint64_t>(
                                                    ca->second.i))
                                              : static_cast<double>(ca->second.i));
                        set_const_float(in, v);
                        consts[in.dst] = CVal{true, 0, v};
                    }
                    continue;
                }

                if (in.op == IrOp::Cmp && has_a && has_b) {
                    bool ok = true;
                    bool res = false;
                    if (ca->second.is_float || cb->second.is_float) {
                        double x = ca->second.is_float ? ca->second.f
                                                       : static_cast<double>(ca->second.i);
                        double y = cb->second.is_float ? cb->second.f
                                                       : static_cast<double>(cb->second.i);
                        switch (in.cop) {
                            case CmpKind::Lt: res = x < y; break;
                            case CmpKind::Le: res = x <= y; break;
                            case CmpKind::Gt: res = x > y; break;
                            case CmpKind::Ge: res = x >= y; break;
                            case CmpKind::Eq: res = x == y; break;
                            case CmpKind::Ne: res = x != y; break;
                        }
                    } else {
                        int64_t x = ca->second.i;
                        int64_t y = cb->second.i;
                        // u64（P1）：按无符号比，否则 ≥ 2^63 的常量会被当负数。
                        const bool uns = in.a < fn.vreg_ty.size() && fn.vreg_ty[in.a] &&
                                         fn.vreg_ty[in.a]->kind == TyKind::U64;
                        const uint64_t ux = static_cast<uint64_t>(x);
                        const uint64_t uy = static_cast<uint64_t>(y);
                        switch (in.cop) {
                            case CmpKind::Lt: res = uns ? ux < uy : x < y; break;
                            case CmpKind::Le: res = uns ? ux <= uy : x <= y; break;
                            case CmpKind::Gt: res = uns ? ux > uy : x > y; break;
                            case CmpKind::Ge: res = uns ? ux >= uy : x >= y; break;
                            case CmpKind::Eq: res = x == y; break;
                            case CmpKind::Ne: res = x != y; break;
                        }
                    }
                    if (!ok) continue;
                    set_const_int(in, res ? 1 : 0);
                    consts[in.dst] = CVal{false, res ? 1 : 0, 0.0};
                    continue;
                }
            }
        }
        dce_function(fn);
    }
    };

    // 统计：pass 前后按函数取 IR 指纹（仅 PYADAMAS_OPT_STATS 开启时）。
    auto fold_stats = [&]() {
        if (!opt_stats_on()) {
            fold_all();
            return;
        }
        std::vector<uint64_t> before;
        before.reserve(m.funcs.size());
        for (auto& fptr : m.funcs) before.push_back(opt_fp(*fptr));
        fold_all();
        for (size_t i = 0; i < m.funcs.size(); ++i)
            opt_stats_observe("fold_dce", opt_fp(*m.funcs[i]) != before[i]);
    };

    fold_stats();

    // 再内联静态小函数，然后把剩余静态调用改成直接调用。
    // R51：PYADAMAS_NO_INLINE=1 时整段跳过（只摘掉三段内联/直接化，其余 pass
    // 顺序不变；仅供生产性能 A/B，默认关）。
    if (!no_inline_chain_on()) {
        auto gfunc = collect_static_func_globals(m);
        auto recursive = recursive_functions(m, gfunc);
        for (size_t i = 0; i < m.funcs.size(); ++i)
            opt_stats_run("inline#1", *m.funcs[i], [&] {
                inline_calls_in_function(m, *m.funcs[i], static_cast<int>(i), gfunc, recursive,
                                         inline_opt);
            });
        for (auto& fptr : m.funcs)
            opt_stats_run("rewrite_direct_calls", *fptr, [&] { rewrite_direct_calls(m, *fptr, gfunc); });
        // 直接化新产生的 call.direct 再给一轮内联机会：静态可解析的闭包调用
        // 现在也是直接下标了。调用图没变（只是边的种类变了），复用 recursive。
        for (size_t i = 0; i < m.funcs.size(); ++i)
            opt_stats_run("inline#2", *m.funcs[i], [&] {
                inline_calls_in_function(m, *m.funcs[i], static_cast<int>(i), gfunc, recursive,
                                         inline_opt);
            });
    }

    // INLINE_OPT P3：纯标量自递归单层展开（fib 形态）。放在两轮常规内联
    // 之后、LICM 之前：展开只此一遍，克隆体里的自调用保留为 call，不会再
    // 次命中（常规内联对递归 callee 本就跳过）。
    // R53：默认（PYADAMAS_SELF_UNROLL_LAYERS 未设）= 2，对 layer=1 命中的函数再做
    // 一层展开（更少调用、更多代码）；显式 =1 = 原单层行为逐字节不变。
    if (inline_opt) {
        // INLINE_OPT P4（R54）：尾递归模加法（TRMA，PYADAMAS_TAILR1 门控，默认
        // 关）。放常规内联之后、self_unroll 之前：变换后函数有 4 块，超出
        // self_unroll 单层的 ≤3 块界，所以两者不会叠加（层数由本开关控制）。
        const int trma_levels = tailr1_levels();
        if (trma_levels > 0)
            for (size_t i = 0; i < m.funcs.size(); ++i)
                opt_stats_run("tailr1", *m.funcs[i], [&] {
                    tailr1_function(*m.funcs[i], static_cast<int>(i), trma_levels);
                });
        const int layers = self_unroll_layers();
        for (size_t i = 0; i < m.funcs.size(); ++i)
            opt_stats_run("self_unroll", *m.funcs[i], [&] {
                if (!self_unroll_function(m, *m.funcs[i], static_cast<int>(i), 1))
                    return;
                for (int layer = 2; layer <= layers; ++layer)
                    if (!self_unroll_function(m, *m.funcs[i], static_cast<int>(i), layer))
                        break;
            });
    }

    // 方案 A 第二步：同一帧零开销 try 里的 raise 直接跳 land_direct。
    // 必须排在内联之后（跨函数 raise 内联后才知道自己在保护区里），
    // 且排在 LICM/ifconv 之前 —— 本 pass 用「块布局下标区间」判保护区，
    // 依赖此刻 fn.blocks 的顺序就是布局顺序（后续 pass 可能重排/合并块）。
    for (auto& fptr : m.funcs)
        opt_stats_run("exc_direct", *fptr, [&] { exc_direct_function(*fptr); });

    // 内联/直接化后的 CFG 再做循环不变量外提。
    for (auto& fptr : m.funcs)
        opt_stats_run("licm", *fptr, [&] { licm_function(*fptr, m.globals.size()); });

    // 短路布尔值经临时槽往返的形态：转发 + 分支线程化，让 cmp+branch 融合。
    for (auto& fptr : m.funcs)
        opt_stats_run("forward_slot_loads#1", *fptr, [&] { forward_slot_loads(*fptr); });

    // R18：常量 trip count 循环全展开（PYADAMAS_UNROLL_CONST，默认开；=0 逐字节
    // 回退）。放槽位转发之后：循环变量（for 的私有计数器槽）的读已归一到计数器，
    // 起始常量才可证；放内层优化之前：展开出来的内层循环还能吃 BCE/旋转/向量化。
    for (auto& fptr : m.funcs)
        opt_stats_run("unroll_const_loops", *fptr, [&] { unroll_const_loops(*fptr); });

    // 全局赋值后立即读回（模块级循环变量当 self 等）：转发掉 load.global。
    for (auto& fptr : m.funcs)
        opt_stats_run("forward_global_loads", *fptr, [&] { forward_global_loads(*fptr); });

    // 字典计数器模式融合：`d[k] = d.get(k, def) + delta` 一次搞定。
    // 放在内联之后（内联可能带进新形态）、CSE 之前。
    for (auto& fptr : m.funcs)
        opt_stats_run("fuse_dict_bump", *fptr, [&] { fuse_dict_bump(*fptr); });

    // contains+get 双查找融合：一次查找，found 进寄存器、值经帧槽。
    // 放在内联之后（形态可能来自内联体）、bump 之后（互不重叠）。
    for (auto& fptr : m.funcs)
        opt_stats_run("fuse_dict_tryget", *fptr, [&] { fuse_dict_tryget(*fptr); });

    // 简单菱形 if-conversion：`if cond: acc += 1` 压成单块（向量化器要求单块循环体；
    // 实测 sieve 计数循环等 5 个基准的第一道门就是「体块以 Branch 结尾」）。放在全局
    // 寄存器化之前：先简化 CFG，再让提升/promote 看到单块体。
    for (auto& fptr : m.funcs)
        opt_stats_run("if_convert_accumulators#1", *fptr, [&] { if_convert_accumulators(*fptr); });

    // 循环内全局变量寄存器化：入口模块里「模块私有」的标量全局（除
    // __pa_main 外无人引用、未取址）允许循环体有用户调用；其它函数仍要求
    // 无调用。全局缓存到局部槽，循环出口写回。实测全局访问比局部慢 8.7 倍。
    for (auto& fptr : m.funcs)
        opt_stats_run("promote_globals_in_loops", *fptr, [&] { promote_globals_in_loops(*fptr, m); });

    // 全局提升把 global 变成 slot 后，contains+get 融合的 same_slot 判据
    // 才可能满足（之前 key/容器都是 load.global，融合器只认 load.slot）。
    // 再跑一次纯结构融合，不依赖源码特征。
    for (auto& fptr : m.funcs)
        opt_stats_run("fuse_dict_tryget#2", *fptr, [&] { fuse_dict_tryget(*fptr); });

    // 全局提升把模块级累加器变成了槽 —— 之前因「累加器是全局」而被 if-conversion
    // 拒掉的简单菱形，此刻才满足「槽累加器 +-1」判据。再跑一遍（判据/变换完全
    // 相同，纯结构），让 while i<N: if flags[i]==1: count+=1; i+=1 的循环体变单块，
    // 向量化器的「单块直线体」要求才可能满足。
    for (auto& fptr : m.funcs)
        opt_stats_run("if_convert_accumulators#2", *fptr, [&] { if_convert_accumulators(*fptr); });

    // 循环内不变量的检查型下标：入口检一次边界，通过则走无检查的循环副本。
    for (auto& fptr : m.funcs)
        opt_stats_run("version_bounds_function", *fptr, [&] { version_bounds_function(*fptr); });

    // 旧形状循环旋转：头块分支直接指向回边块（单块循环体 while），体块回边
    // 改走条件 latch，消掉每轮的无条件跳转。位置与改动前一致（BCE 之前）。
    for (auto& fptr : m.funcs)
        opt_stats_run("rotate_loops_function#1", *fptr, [&] { rotate_loops_function(*fptr); });

    // 旋转后 CFG 变了，再跑一次槽位转发，收掉新的 load+branch 形态。
    for (auto& fptr : m.funcs)
        opt_stats_run("forward_slot_loads#2", *fptr, [&] { forward_slot_loads(*fptr); });

    // 跨块 CSE：条件块算过的纯表达式（如循环条件里的 zr*zr）在体块里复用。
    for (auto& fptr : m.funcs)
        opt_stats_run("cse#1", *fptr, [&] { cse_function(*fptr); });

    // 整数循环优化（PYADAMAS_LOOP_OPT 门控，默认 0 全关，flag-off 不进入）。
    // 顺序：去重 → CSE 收合并后暴露的公共表达式 → 线程化 → 仿射 BCE。
    if (loop_opt & 4) {
        for (auto& fptr : m.funcs)
            opt_stats_run("dedup_block_loads", *fptr, [&] { dedup_block_loads(*fptr); });
        for (auto& fptr : m.funcs)
            opt_stats_run("cse#2", *fptr, [&] { cse_function(*fptr); });
    }
    if (loop_opt & 1) {
        for (auto& fptr : m.funcs)
            opt_stats_run("thread_jump_blocks", *fptr, [&] { thread_jump_blocks(*fptr); });
    }
    if (loop_opt & 2) {
        // 形状不变分析：循环体里调用的函数必须保证列表 len/elem_kind 不变，
        // 否则入口守卫的边界/种类证明在后续迭代失效。
        std::vector<char> shape_inert = shape_inert_functions(m);
        // 守卫特化克隆（PYADAMAS_GUARD_SPEC，R23 起默认开；=0 时 clones 恒为空、
        // 产物逐字节回退）：函数里「已证」的递归自调用点改调克隆体。克隆体
        // 只能在遍历结束后 append —— 遍历中改 m.funcs 会让迭代器失效。
        // PYADAMAS_GUARD_SPEC_ENTRY 模式不 append 函数（同函数第二入口），
        // 但共用同一份分析，所以两个开关只要有一个开就传 clones（entry 模式
        // 下 clones 恒为空）。
        const bool gs_any = guard_spec_on() || guard_spec_entry_on();
        const size_t nf0 = m.funcs.size();
        std::vector<GuardCloneReq> clones;
        for (size_t i = 0; i < nf0; ++i)
            opt_stats_run("version_bounds_affine", *m.funcs[i], [&] {
                version_bounds_affine_function(*m.funcs[i], &shape_inert,
                                               static_cast<int>(i),
                                               gs_any ? &clones : nullptr);
            });
        // 回填克隆体下标：克隆体自身与源函数热副本里的调用点都改指向它。
        for (auto& req : clones) {
            const int new_idx = static_cast<int>(m.funcs.size());
            IRFunction* cl = req.fn.get();
            m.funcs.push_back(std::move(req.fn));
            for (const auto& site : req.sites) {
                for (IRFunction* f : {req.src, cl}) {
                    const int bi = f->block_index(site.first);
                    if (bi < 0 || bi >= static_cast<int>(f->blocks.size())) continue;
                    auto& insts = f->blocks[static_cast<size_t>(bi)].insts;
                    if (site.second < 0 ||
                        site.second >= static_cast<int>(insts.size()))
                        continue;
                    Inst& in = insts[static_cast<size_t>(site.second)];
                    if (in.op == IrOp::CallDirect && in.idx == req.self_idx)
                        in.idx = new_idx;
                }
            }
        }
        // R22：while 形态「循环条件即下标上界」BCE（PYADAMAS_WHILE_BCE，默认开）。
        // R33（PYADAMAS_DUAL_IV_BCE，默认开）：同一遍里再处理双 IV 对消循环
        // （while i<m、i+=1、m-=1）——m 是递减边界而不是 len，头块条件不足
        // 以证明上界，必须加一次入口守卫（m0<len + kind0）再走 unchecked 克隆。
        // 不版本化、不加守卫：直接利用 while 头块已有的 `iv < bound` 比较，
        // 只把体内 `base[iv]` 的边界检查降成 unchecked。放在 ILV 之后 ——
        // ILV 的克隆会改写循环形状，这里只处理 ILV 没接住的 while 形态。
        for (size_t i = 0; i < nf0; ++i)
            opt_stats_run("loop_bound_bce", *m.funcs[i],
                          [&] {
                              loop_bound_bce_function(*m.funcs[i], &shape_inert);
                              dual_iv_bce_function(*m.funcs[i], &shape_inert);
                              shift_bce_function(*m.funcs[i], &shape_inert);
                          });
    }

    // 通用形状循环旋转（PYADAMAS_LOOP_ROTATE 默认开）：for 的 cond→body→incr
    // 回边、带 continue 的多块循环体也能旋转 —— 头块条件克隆成 latch 插在回边
    // 块之后，回边 jmp 变成 fall-through，每轮省一条无条件跳转。**必须晚于
    // BCE/ILV**：旋转改变自然循环的回边位置，先旋转会让 BCE 的循环识别失败
    // （实测 nqueens BCE 的 unchecked 版本化收益 −31M Ir 全部丢失，净 +12.9%）。
    for (auto& fptr : m.funcs)
        opt_stats_run("rotate_loops_function#2", *fptr,
                      [&] { rotate_loops_relaxed_function(*fptr); });

    // RC 冗余消除：降低器为异常安全发射的 temp/temp_take 有些会互相抵消。
    // 放在所有 CFG 变换之后 —— 前面的内联/旋转会产生新的相邻形态。
    for (auto& fptr : m.funcs)
        opt_stats_run("rc_redundant_pairs", *fptr, [&] { rc_redundant_pairs(*fptr); });

    // R55：奇偶分派循环的「奇数臂 + 后续偶数步」融合（PYADAMAS_PARITY_FUSE
    // 默认开，=0 逐字节回退）。放在循环旋转之后：需要看到最终的循环形状
    // （非旋转/旋转两种形态都匹配）；只改块内指令与一条 jump 的目标。
    for (auto& fptr : m.funcs)
        opt_stats_run("parity_fuse", *fptr, [&] { parity_fuse_function(*fptr); });

    // 静态类型已知的堆值不用走 unknown 注册表查询（槽从 unknown 升级后
    // 残留的 dec_unknown）。IR 结构判据：vreg 类型 ir_is_heap。
    for (auto& fptr : m.funcs)
        opt_stats_run("rc_unknown_specialize", *fptr, [&] { rc_unknown_specialize(*fptr); });

    // RC 惰性值消除（R24，PYADAMAS_RC_IMMORTAL 默认开；=0 逐字节回退）：
    // 值恒为 immortal 对象 / NULL 的 inc/dec/temp 是空操作，整条删掉。
    for (auto& fptr : m.funcs)
        opt_stats_run("rc_immortal_elide", *fptr,
                      [&] { rc_immortal_elide(*fptr, m); });

    // R39 E2：内联元组元素定偏移读（PYADAMAS_ITUP_LOAD opt-in，默认关）。
    // 必须排在 list_data_ptr 之前：list_data_ptr 会把 list 下标访问的 a 换成
    // 裸 data 指针（raw_data_base），那之后元组值的 provenance 链就断了。
    // 本遍只打 Inst::inline_tuple_base，不改 CFG/不新建 vreg。
    if (itup_load_on()) {
        for (auto& fptr : m.funcs)
            opt_stats_run("inline_tuple_load", *fptr,
                          [&] { inline_tuple_load_function(*fptr); });
    }

    // R26：热循环 list data 指针提升（PYADAMAS_LIST_PTR 默认开，=0 逐字节
    // 回退）。排在这里的理由见契约表 #29：CFG 必须已定型（重载点插在调用
    // 之后，依赖块结构不再变化），且它新建槽/vreg 后只有后端会读。
    if (list_data_ptr_on()) {
        // 形状惰性分析（被调方是否可能改 list 存储）：用于判断调用后的
        // data 指针重载能不能省。在**所有函数都创建完之后**算一次 ——
        // GUARD_SPEC 克隆体是上面 version_bounds_affine 追加的，早算会
        // 让克隆体的自调用落在范围外、被保守判成会失效。
        const std::vector<char> shape_inert_final = shape_inert_functions(m);
        for (size_t i = 0; i < m.funcs.size(); ++i)
            opt_stats_run("list_data_ptr", *m.funcs[i], [&] {
                list_data_ptr_function(*m.funcs[i], shape_inert_final);
                // R33：把缓存槽进一步升级成仿射派生指针（同一遍的收尾，
                // 只改 raw 访问的下标形态，不再改 CFG）。
                affine_ptr_function(*m.funcs[i]);
            });
    }

    // R32：短路 and 链急切求值融合（PYADAMAS_AND_FUSE 默认开，=0 回退）。
    // 放在 list_data_ptr 之后：data 指针已经提升成缓存槽，合并后的三条件块
    // 直接消费这些缓存值，不会把指针提升重新打散（先合并会让提升失效，
    // 实测 nqueens 墙钟 +34%）。此后只有后端读 IR。
    for (auto& fptr : m.funcs)
        opt_stats_run("and_chain", *fptr, [&] { and_chain_function(*fptr); });

    // 内联带进来的实参常量继续折；顺带清掉失效的 load.global / func.addr。
    fold_stats();

    // R36：调用实参纯计算上提（PYADAMAS_ARG_HOIST 默认开，=0 回退）。排在
    // 最后：只做块内纯指令重排、不改 CFG；后端（backend/param_pin.cpp）在同
    // 一开关下把「全部读取都在破坏点之前」的只读 int/bool 形参留在入口 ABI
    // 实参寄存器里。
    for (auto& fptr : m.funcs)
        opt_stats_run("arg_hoist", *fptr, [&] { arg_hoist_function(*fptr); });
}

}  // namespace pyadamas
