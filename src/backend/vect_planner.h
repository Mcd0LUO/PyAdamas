// backend/vect_planner.h —— 向量化器协作对象（阶段 3 第一块，逐方法搬）
#pragma once

#include <cstddef>
#include <cstdint>
#include <functional>
#include <string>
#include <map>
#include <unordered_map>
#include <unordered_set>
#include <vector>

#include "backend/emit_sink.h"
#include "ir/ir.h"
#include "backend/mach_instr.h"
#include "backend/slot_query.h"
#include "backend/value_query.h"
#include "backend/vect_rules.h"

namespace pyadamas {

// AsmGen 只在这里前向声明：Loop 持有它的引用，方法体定义在 backend/vect_planner.cpp
// （那里已 include backend/impl.h，AsmGen 完整）。
class AsmGen;

struct AffIdx {
    bool ok = false;
    int64_t coef = 1;
    VReg inv = kNoReg;
    int64_t off = 0;
};
constexpr int64_t kAffMaxCoef = int64_t{1} << 24;
constexpr int64_t kAffMaxOff = int64_t{1} << 24;
struct AffBase {
    std::string key;
    VReg inv = kNoReg;
    MOperand inv_src;
    MReg reg = kMRegNone;
    int64_t coef = 1;
    int64_t off_max = 0;
    int64_t off_min = 0;
    // 同一基址键下 coef==0（循环内不变下标）访问的 off 上界；-1 = 没有这类
    // 访问。coef>0 的上界守卫要乘 (n-1)，不能把 coef==0 的 off 也算进去（那会
    // 产生恒失败的静态守卫：i 展开后 b[i*7+6] 的常量 13 与 b[j*7+*] 合并后
    // 要求 len>41，而实际只需 >34）。
    int64_t off_max_c0 = -1;
};
struct AffEq {
    VReg x = kNoReg;
    VReg y = kNoReg;
    MOperand xm;
    MOperand ym;
};
// 跨组（不同 coef）地址区间不相交守卫的请求：写组 w 的偏移 {wmin..wmax}、
// 读组 r 的偏移 {rmin..rmax}。发射期算运行期区间
//   [inv + coef*j + off_min, inv + coef*(n-1) + off_max]
// 两区间不相交（足够条件：所有 lane 的地址互不相同）才允许向量化。
struct VDisjointGuard {
    AffBase w, r;
    int64_t wmin = 0, wmax = 0, rmin = 0, rmax = 0;
};

// 守卫 prologue 的块内可用值缓存（R8，PYADAMAS_VECT_GUARD_PROV 门控）。
//
// 背景：向量循环入口的「守卫 + setup」是每个外层迭代重发一次的直线段，其中
// 同一 list 对象指针、同一 inv 来源会被多个守卫/基址发射点反复从槽装进
// %rax/%rcx（nbody 的 j 入口每 20 万次进入：obj 装 5 次、inv 装 6 次）。
//
// 做法：段内第一次用到某个**内存操作数**时，把它装进一个段内专用 scratch
// （pool = ABI 的 caller-saved scratch 里第 3/4 个，SysV/Win64 都是 %r10/%r11，
// 不进槽分配/跨块提升池）并记账；后续使用点直接拿该寄存器当操作数。
// 安全性（构造性）：
//   * 该直线段内没有任何发射器写 %r10/%r11 —— 守卫/基址/广播/计数器只用
//     rax/rcx/rdx 与 gpr_pool 里的基址寄存器；槽寄存器与跨块提升都在
//     callee-saved 段或 %r8/%r9 块内临时池。
//   * 段内无回边；所有分支目标都在「首次装载」之后（被支配），因此缓存
//     寄存器在任何目标处都持有该值。
//   * 段内没有任何 StoreSlot / 间接写存 —— 被缓存的内存操作数不会被改写；
//     段内也没有调用（否则 caller-saved 会被破坏）。
//   * 缓存只在「守卫 + setup」段内查询：向量体、标量尾、kinit 之后不再查。
// 容量满 / 操作数不是内存操作数 / 开关关闭 → 返回 false，调用方走原序列；
// 于是 =0 时发射序列与改动前逐字节相同。
struct VGuardProv {
    static constexpr int kCap = 2;
    bool on = false;
    int n = 0;
    MReg pool[kCap] = {kMRegNone, kMRegNone};
    MReg reg[kCap] = {kMRegNone, kMRegNone};
    std::string key[kCap];
    // 已缓存值（未命中返回 kMRegNone）。
    MReg find(const std::string& k) const {
        for (int i = 0; i < n; ++i)
            if (key[i] == k) return reg[i];
        return kMRegNone;
    }
};

// 向量值分类（try_vect_loop 的分析结果）。原为 AsmGen 的内嵌类型，阶段 3
// 第 6 步随常量归并方法搬到 VectPlanner：backend/vect_jvec.cpp 的寄存器规划
// （同值常量归并 / 归纳变量生命周期 / 临时值线性扫描）要读同一份分类，判据
// 只有一处。backend/vect.h 里留别名，类内 VClass 写法不变。
// InvF/InvI 是循环不变量（setup 广播）；J 是归纳变量；Affine 是 j+常量
//（只用于下标位移）；VecF/VecI 是逐 lane 计算的 2-lane 值；Acc 是
// reduction 累加器旧值；Fail 不可向量化。
// 分类枚举与判据的唯一出处在 backend/vect_rules.h（具名 + 编译期真值表）。
struct VClass {
    vect::VK kind = vect::VK::Fail;
    int64_t off = 0;          // Affine：j+off；Convert j_src：[j+off, j+off+1]
    VReg list = kNoReg;       // VecF/VecI 来自 IndexLoad 时的 list vreg
    bool is_load = false;     // VecF/VecI 是内存装载（vs 算术）
    VReg mov_src = kNoReg;    // Mov 透明别名 / 同值常量归并的规范 vreg
    bool j_src = false;       // Convert 输入是归纳变量 j（或 j+常量）
};

// 槽的循环内写/读统计（原 try_vect_loop 的局部 struct，阶段 A4 第 2 步搬到
// 这里：Loop::si 字段要被多个 Loop 方法读）。
struct SlotInfo {
    int writers = 0;
    int store_pos = -1;
    VReg store_val = kNoReg;
    bool read_before_store = false;
    int loads = 0;
    bool outside_read = false;
    int min_load_pos = 1 << 30;
};

// 体块一条指令在向量循环里的角色（阶段 A4 第 1 步从 AsmGen 类体搬来：
// Loop 要按它发射，backend/vect.h 里留别名，类内写法不变）。
enum class VRole : uint8_t { Skip, Load, Bin, MapStore, RedStore, AccStore, Fail };

// 重复地址的原地累加写（coef==0 的 `acc[k] += e` / `acc[k] -= e`）：两个 lane
// 的地址相同，不能按 map 存储（后一 lane 覆盖前一 lane，丢一次累加）。识别
// `store(addr, Add/Sub(load(addr), e))`（e 的 dst 无其它使用者、load 的 dst 只被
// 这条 Add/Sub 使用）后折叠成有序合并：
//   t = load addr; t ±= lane0(e); t ±= lane1(e); store t
// 每条都是单条标量 FP 运算、顺序与标量逐位一致（保序）。
struct VAccStore {
    int store_pos = -1;   // 体块内 store 指令位置
    int load_pos = -1;    // 配对的 IndexLoad 指令位置
    int bin_pos = -1;     // 被折叠的 Add/Sub 位置（角色改 Skip，不发射）
    VReg load = kNoReg;   // 配对的 IndexLoad 结果（广播寄存器 [t, t]）
    VReg expr = kNoReg;   // 逐 lane 的增量 e
    bool is_sub = false;  // 累减还是累加
};

// 一条下标访问的仿射描述（coef*j + inv + off）。
struct VAccess {
    VReg list = kNoReg;
    int64_t off = 0;
    int64_t coef = 1;
    VReg inv = kNoReg;
    bool write = false;
    int pos = 0;              // 体块内指令序号（读在写前判定）
    int bidx = -1;            // 基址键下标（AffBase）
};

// 一个 reduction 累加器（int 走 4-lane 时 IACC 当 ymm 用）。
struct VRed {
    int slot = -1;
    VReg acc = kNoReg, expr = kNoReg, add = kNoReg;
    int store_pos = -1;
    bool is_float = false;
    // float 归约的减号形态（s = s - expr）：发射期按 lane 顺序 subsd，保序。
    bool is_sub = false;
    MOperand loc{};                 // 槽位置
    bool acc_stack = false;         // float acc 在栈（scratch+每轮写回）
    MReg XT = kMRegNone;            // float acc 寄存器
    MReg IACC = kMRegNone;          // int acc 寄存器
};

// 4-lane 发射上下文：全部是 try_vect_loop 已定死的分析/分配结果（只读）。
struct VAvx2Ctx {
    const std::vector<Inst>* body = nullptr;
    const std::vector<VRole>* role = nullptr;
    const std::vector<VAccess>* acc = nullptr;
    const std::vector<int>* acc_at = nullptr;
    const std::vector<AffBase>* bases = nullptr;
    const std::vector<VRed>* reds = nullptr;
    const std::function<MReg(VReg)>* xmm_of = nullptr;
    const std::vector<VReg>* uniq_inv = nullptr;
    const std::unordered_map<VReg, MReg>* inv_reg = nullptr;
    const std::vector<int64_t>* kcoefs = nullptr;
    const std::unordered_map<int64_t, MReg>* kreg = nullptr;
    // R13：发射时刻仍空闲的 xmm 池（planner 借用 xmm8-15 扩展后的整份 free
    // list）。展开归约循环要额外的长时间累加器：候选必须是「池里还有 + 不在
    // 本段步骤任何位置使用」的寄存器，二者缺一都不动（见 vect_avx2.cpp）。
    const std::vector<MReg>* xmm_pool = nullptr;
    MReg jreg = kMRegNone;
    bool j_stack = false;
    MOperand jloc;
    MOperand n_op;
    MReg gscr = kMRegNone;    // coef>1 装载的打包 scratch（VPINSRQ 用）
    MReg seq1 = kMRegNone;    // int 乘 pmuludq 重建 scratch
    MReg seq2 = kMRegNone;
    MReg hscr = kMRegNone;    // int reduction 水平求和 scratch（折叠也用）
    // 归纳变量物化寄存器（P5b，2-lane 侧由 vect_jvec2 物化 [j, j+1]）：
    // 4-lane 循环自己把它扩成 [j, j+1, j+2, j+3]（低 128 位 + vpinsrq
    // 拼高 128 位）。jvec == kMRegNone → 体块里没有 j 参与算术。
    MReg jvec = kMRegNone;
    bool has_j = false;
    // 不变量步长（q += p）形状的 4-lane 散射写（R12，PYADAMAS_AVX2_SCATTER）：
    // 体块只有一条跨步下标写，4 lane 的真实下标是 q、q+p、q+2p、q+3p。2-lane
    // 侧由 stride_loop_prologue 把 q+p（j1）与 2p（s2）放进 GPR，且该 prologue
    // 在 4-lane 段之前发射（派发失败跳 2-lane 入口时 J1/S2 已就绪）。4-lane 段
    // 只支持「写出值是 imm32 编译期整型常量」的形态：4 个逐 lane 标量 store，
    // 不发任何 VEX 指令，因此不做 pa_cpu_avx2 运行时派发。
    bool has_stride = false;
    MReg j1 = kMRegNone;          // q + p（2-lane 第二 lane 的下标；4-lane 段复用为 q+3p）
    MReg s2 = kMRegNone;          // 2p（每轮 2 lane 的推进量）
    int stride_slot = -1;         // 步长 p 的槽（退出时把 JREG 还原成 q）
    const std::string* vec = nullptr;   // SSE2 2-lane 循环标签（回退目标）
    bool int_ok = false;      // 体块全是 int 值（无任何 VecF/InvF/float acc）
    // ── R18：AVX2 4-lane 浮点（backend/vect_avx2.cpp 的 vect_avx2f_emit）──
    // 浮点体块里的整数中间值走 4-lane i64；intfast 集合（32 位守卫快路径）
    // 命中时用单条 vpmuludq / vpsrlq / pshufd+vcvtdq2pd（与 SSE2 2-lane
    // 同一份判据，只是宽度从 2 变 4），未命中回退通用 i64 重建序列。
    // 集合按 resolve_src 后的规范 vreg 记录，故经 resolve 回调查。
    const std::unordered_set<VReg>* intfast_mul = nullptr;
    const std::unordered_set<VReg>* intfast_div = nullptr;
    const std::unordered_set<VReg>* intfast_conv = nullptr;
    const std::function<VReg(VReg)>* resolve = nullptr;
    MReg two32 = kMRegNone;   // 通用 Convert 折算常量 2^32（setup 已铺 2 lane）
    bool fastfloat = false;   // 浮点 packed 累加（不保序）→ 4-lane 不接管
};

class VectPlanner {
public:
    // 一次 try_vect_loop 调用的全部局部状态 + 原 21 个捕获 lambda 变成的
    // 成员方法（阶段 A4 第 1/2 步）。来源：src/backend/vect.cpp 的
    // try_vect_loop；方法体在 backend/vect_planner.cpp。
    struct Loop {
        // 一次调用的上下文：owner_ 提供 VectPlanner 的接口，gen_ 提供 AsmGen
        // 的分析/发射辅助（P0-3 起是 AsmGen 的公开协作面，不再是 friend），
        // BI 是体块指令表。构造于 try_vect_loop 入口。
        Loop(VectPlanner& owner, AsmGen& gen, const std::vector<Inst>& insts)
            : owner_(owner), gen_(gen), BI(insts) {
            // 4-lane 发射器（backend/vect_avx2.cpp）经 VAvx2Ctx 的
            // std::function 回调查寄存器；xmm_of 现在是方法，这里存绑定 this
            // 的适配器（跨文件接口 VAvx2Ctx 保持不变）。
            xmm_of_fn = [this](VReg v) { return xmm_of(v); };
            resolve_fn = [this](VReg v) { return resolve_src(v); };
        }
        // 方法体里沿用的类型别名（与 backend/vect.cpp 的局部别名同义）。
        using Red = VRed;
        using Access = VAccess;
        using Role = VRole;
        using VK = vect::VK;

        // ── 循环结构 ──
        int body_bi = -1;         // 体块块号（cur_block_）
        int incr_bi = -1;         // 增量块块号
        int cond_bi = -1;         // 条件块块号
        int sJ = -1;              // 归纳变量槽
        int end_bi = -1;          // cond 分支目标块（simd_incr_cond_ok 出参）
        int jupd_pos = -1;        // while 形状：体块尾部增量的起始指令位置
        VReg n = kNoReg;          // 循环上界 vreg
        MOperand n_op;            // 上界的入口可读操作数
        bool failed = false;      // 角色判定失败标志
        // 不变量步长模式（q = q + p，p 是循环不变 int 槽）：两 lane 为 q / q+p。
        bool has_stride = false;
        int stride_slot = -1;
        int step_slot_hint = -1;  // 形状识别出的步长槽（stride_loop_check 消费）
        MReg J1REG = kMRegNone;   // q + p（第二 lane 的下标）
        MReg S2REG = kMRegNone;   // 2p（每轮两个 lane 的推进量）

        // ── 槽 / 表达式 / 访问 / 归约（原被多个 lambda 共享，A4 第 2 步搬来）──
        std::unordered_map<int, SlotInfo> si;   // 槽 → 循环内读写统计
        std::vector<int> jalias;                // j-alias 槽
        std::vector<VRed> reds;                 // reduction 累加器
        std::vector<int> temp_slots;            // 体局部临时槽
        std::unordered_map<VReg, VClass> cls;   // 表达式 DAG 分类
        std::vector<VAccess> accesses;          // 下标访问描述
        std::vector<int> acc_at;                // 体块位置 → accesses 下标
        std::vector<VReg> inv_floats;           // 需要广播的不变量 float
        std::vector<VReg> inv_ints;             // 需要广播的不变量 int
        bool has_int_mul = false;               // int 乘 → pmuludq 重建需序列 scratch
        bool has_convert = false;               // int→float Convert → cvtdq2pd 折算
        bool has_intdiv = false;                // int // 2^m → 算术右移合成
        bool has_j_operand = false;             // 归纳变量 j 参与整数算术
        bool has_cmp = false;                   // 整数 Eq/Ne 比较 -> pcmpeqd 序列需 SEQ1
        std::unordered_set<VReg> visiting;      // classify 递归环检测
        std::vector<MReg> xmm_pool{kXmm0, kXmm1, kXmm2, kXmm3,
                                   kXmm4, kXmm5, kXmm6, kXmm7};
        std::unordered_map<VReg, MReg> inv_reg; // 不变量广播 → xmm
        MReg JVEC = kMRegNone;                  // 归纳变量物化寄存器
        std::unordered_map<VReg, MReg> tmp_reg; // 临时值 → xmm
        std::function<MReg(VReg)> xmm_of_fn;    // xmm_of 的跨文件适配器（见构造）
        // resolve_src 的跨文件适配器（R18：AVX2 4-lane 浮点按规范 vreg 查
        // intfast 集合）。
        std::function<VReg(VReg)> resolve_fn;

        // ── 分析结果（角色 / 逻辑数组 / 守卫 / 基址）──
        std::unordered_map<VReg, char> nonindex_use;   // 非下标使用点（P5b）
        std::vector<VRole> role;                       // 体块指令角色
        std::vector<VAccStore> acc_stores;             // 重复地址原地累加写
        std::unordered_map<int, int> acc_store_at;     // store 位置 → acc_stores 下标
        std::map<std::string, std::vector<int>> by_list;  // 数组键 → 访问下标（有序：迭代顺序决定后续处理顺序）
        std::unordered_map<std::string, VReg> list_rep;             // 数组键 → 代表 vreg
        std::vector<std::string> lists;                // 数组键（确定性顺序）
        std::vector<AffEq> inv_eq;                     // 入口 inv 判等守卫
        std::vector<VDisjointGuard> dj_guards;         // 跨组地址区间不相交守卫
        // 32 位守卫快路径（0.418，实现在 backend/vect_planner_intfast.cpp）：int64 索引
        // 算术在运行期守卫（n<=K、inv>=0、inv+n<=K）下 < 2^31 时，用 pmuludq
        // 单条乘 + psrlq 除 2^m + pshufd/cvtdq2pd 单条折算；守卫失败跳标量尾。
        bool intfast = false;
        int64_t intfast_k = 0;
        std::vector<VReg> intfast_invs;
        std::unordered_set<VReg> intfast_mul, intfast_div, intfast_conv;
        std::vector<AffBase> bases;                    // 基址键
        std::vector<int64_t> kcoefs;                   // coef>1 的跨步计数器系数

        // ── 寄存器分配（dry-run）──
        bool j_stack = false;         // 归纳变量在栈（否则在 JREG）
        MReg JREG = kMRegNone;        // 归纳变量工作寄存器
        std::vector<MReg> gpr_pool{kRdi, kRdx, kRcx};
        std::size_t gpr_used = 0;
        std::unordered_map<int64_t, MReg> kreg;        // coef → 跨步计数器寄存器
        bool any_int_red = false;
        MReg SEQ1 = kMRegNone, SEQ2 = kMRegNone;
        MReg TWO32 = kMRegNone;
        MReg GSCR = kMRegNone;
        std::vector<VReg> uniq_inv;                    // 去重后的不变量广播清单
        std::unordered_map<VReg, int> last_use;        // 临时值末次使用位置
        int j_first = -1, j_last = -1;                 // 归纳变量算术使用区间
        MReg FSCR = kMRegNone;
        MReg HSCR = kMRegNone;
        MReg ACCTMP = kMRegNone;      // 累加写合并的 lane1 抽取 scratch
        MReg SCATMP = kMRegNone;      // 散射写的高 lane 抽取 scratch
        // math.sqrt（CallRt MathSqrt）的 2-lane 发射：SQRZ = 循环前清零的 0.0
        // （负数守卫比较用），SQRTMP = 打包高 lane 的临时。has_sqrt 由 classify 置位。
        bool has_sqrt = false;
        MReg SQRZ = kMRegNone;
        MReg SQRTMP = kMRegNone;
        // R19（PYADAMAS_VECT_SQRTNONNEG，默认开）：体块内可静态证明「不 < 0」的
        // float 值（resolve_src 后的规范 vreg）。sqrt 的输入命中时负数守卫整段
        // 省掉（证明见 compute_nonneg 注释；NaN 也落在「不 < 0」里，packed
        // sqrtpd 与标量 sqrtsd 对它结果同为 NaN）。开关关闭 → 集合恒空、发射
        // 序列与改动前逐字节相同。
        std::unordered_set<VReg> nonneg;

        // ── 发射 ──
        std::string tail;             // 标量尾标签
        std::string vec;              // 向量循环标签
        // R5 尾处理（PYADAMAS_VECT_TAIL_FAST，默认开）：2-lane 覆盖不到的「余 1
        // 个元素」不再走逐元素全检查的标量体，而是用 hi-only 向量体补一次
        // （lane0 = 已处理过的元素，只保 lane1 的写）。三个标签：
        //   tf_odd  = hi-only 尾入口（JREG == n-1，两条来路：入口 trip==1 分派、
        //             成对循环退出后 j+1==n）；
        //   tf_redo = hi 体内部的 sqrt 负数守卫回退（先恢复 JREG 再跳标记量尾）；
        //   tf_red  = 归约出口（hi 体与 AVX 出口共用）。
        bool tf = false;              // 本次循环是否启用尾快路径
        std::string tf_odd, tf_redo, tf_red;
        // R20（PYADAMAS_VECT_TAIL_SCALAR，默认开）：奇余元素改用「单 lane 标量
        // 体」发射——入口守卫已经证完 len/tag/界内，标量体按原始 IR 顺序逐条发
        // movsd/算术（不再像 hi-only 2-lane 尾那样把已处理过的 lane0 白算一遍）。
        // 判据只有体块角色/类型（见 tf_scalar_ok），与基准名/形状无关；=0 时
        // tf_scalar 恒 false，发射序列与改动前逐字节相同。
        bool tf_scalar = false;
        bool tf_scalar_ok();
        // R20：单 lane 标量奇尾体的发射（实现在 backend/vect_planner_body.cpp）。
        // 进入时 JREG == n-1、K == coef*8*(n-1)、入口守卫已全部通过；只处理
        // 元素 n-1，发完由调用方把 JREG 推进到 n。
        bool emit_body_scalar();
        // ── R21：组件轴 SLP（PYADAMAS_VECT_SLP，默认开）──────────────────
        // 循环体的 K 条语句结构完全相同、只有元素偏移差 1（`b[i*7+k] += dt*b[i*7+3+k]`，
        // k=0,1,2）：lane 轴从「循环迭代」换成「组件偏移」，相邻两条语句合成一条
        // 2-lane packed 操作（contiguous movupd 装载/写出）。只在 trip 与起始值都是
        // 编译期常量时启用，并把循环整体展开；判据全是 IR 结构（见 slp_plan）。
        // =0 时 slp 恒 false，发射序列与改动前逐字节相同。
        bool slp = false;
        int64_t slp_lo = 0;            // 展开起点（归纳槽在循环外的唯一写入常量）
        int64_t slp_hi = 0;            // 循环上界（n_op 立即数）
        int slp_iters = 0;             // 展开份数 = hi - lo
        int64_t slp_coef = 0;          // 下标族步长 coef（>1）
        int64_t slp_disp = 0;          // 当前展开迭代相对基址的字节位移
        std::unordered_map<int, int> slp_packed;   // lane0 体块位置 → lane1 位置
        bool slp_plan();               // 分析与判据（实现在 vect_planner_slp.cpp）
        bool emit_body_slp();          // 展开发射（实现在 vect_planner_body.cpp）
        bool emit_slp_entry();         // 展开入口守卫 j==LO（vect_planner_slp.cpp）
        bool emit_slp_exit();          // 展开出口 JREG=HI（同上）
        // 单条「标量体」指令发射（R20 奇尾与 R21 SLP 余数共用；地址按 slp 模式
        // 用 slp_disp 展开位移，否则走 JREG/K 计数器）。
        bool emit_scalar_instr(size_t i);
        bool avx_int = true;          // 体块纯整数 → 可走 4-lane
        VAvx2Ctx avx;                 // AVX2 发射上下文
        std::string vexit;            // 两条循环的公共出口标签
        std::string vexit512;         // AVX-512 段的出口标签（与 vexit 同址）
        std::string vexitf;          // AVX-512F 浮点 map 段出口标签（与 vexit 同址）
        bool avx2 = false;            // 是否发了 AVX2 4-lane 段
        bool avx2f = false;           // R18：是否发了 AVX2 4-lane 浮点段
        bool avx512 = false;          // 是否发了 AVX-512 8-lane 段
        bool avx512f = false;         // 是否发了 AVX-512F 8-lane 浮点 map 段

        // ── 方法（阶段 A4 第 2 步：原捕获 lambda）──
        bool in_loop(int bi) const;
        // R5：SSE2 2-lane 向量循环体的发射（实现在 backend/vect_planner_body.cpp）。
        // hi_only=false 是常规成对发射；hi_only=true 只保留高 lane 的写，供尾处理
        // 复用同一份发射代码（判据只有这一个布尔量，无基准名/形状特判）。
        bool emit_body(bool hi_only);
        // R19：体块内非负值集合（只有 has_sqrt 时计算，见 vect_planner.cpp）。
        void compute_nonneg();
        // R5：尾快路径的形状/寄存器可行性判定（分析全部完成后、发射前调用）。
        bool tf_ok() const;
        bool slot_is_jalias(int slot) const;
        bool slot_is_red(int slot) const;
        Red* red_of_slot(int slot);
        bool is_red_add(VReg v) const;
        bool slot_is_temp(int slot) const;
        VReg temp_store_val(int slot) const;
        bool vect_alias_plan();   // 别名 / 跨 lane 依赖分析（阶段 B5，实现在 backend/vect_planner.cpp）
        // R7：跨组「地址区间不相交」守卫证明后的重复装载合并（实现在
        // backend/vect_planner_alias.cpp；调用点 plan_aliases 之后）。
        void load_cse_disjoint();
        // 32 位守卫快路径（0.418）：分析与守卫发射见 backend/vect_planner_intfast.cpp。
        bool int_fast_plan();
        bool int_fast_bound(VReg v, int64_t K, int64_t* ub,
                            std::unordered_set<VReg>* invs, bool* has_mul);
        void int_fast_mark(VReg v, std::unordered_set<VReg>& invs);
        void emit_int_fast_guards();
        MReg take(MReg prefer);
        VReg resolve_src(VReg v) const;

        bool is_jalias_load(VReg v) const;
        int64_t index_off(VReg v) const;
        bool cross_block(VReg v) const;
        void pshufd(int64_t imm, MReg r) const;
        std::string list_key(VReg lv) const;
        MOperand list_base_mop(VReg lv) const;
        bool list_base_ok(VReg lv);
        bool inv_int_ok(VReg v);
        // inv_int_ok 作为 std::function 回调传给 vect_affine_index 的适配器。
        std::function<bool(VReg)> inv_int_pred();
        int list_elem_float(VReg lv);

        VK classify(VReg v);
        // vreg → 发射期 xmm（不变量广播 / 归纳变量物化 / 临时值）。
        MReg xmm_of(VReg v) const;

        // ── 上下文引用（构造参数；声明在最后，初始化顺序与构造列表一致）──
        VectPlanner& owner_;
        AsmGen& gen_;
        const std::vector<Inst>& BI;
    };

    VectPlanner(EmitSink& e, ValueQuery& v, SlotQuery& s, AsmGen& g)
        : emit_(e), val_(v), slot_(s), gen_(g) {}

    // ── 通用循环向量化入口（阶段 A4 第 3 步：从 AsmGen::try_vect_loop 搬来）──
    // 识别可数 for + 逐元素 map/reduction，匹配成功发「守卫 + SSE2 向量循环 +
    // jmp cond」，返回 true；不匹配返回 false，一个字节不发。实现见
    // backend/vect_planner_loop.cpp（AsmGen::try_vect_loop 留一行转发）。
    bool plan_aliases(Loop& L);  // 0.587：别名/依赖规划
    bool try_loop(const Block& b);
    // 不变量步长（q += p）的形状校验 / 入口守卫与推进量发射，见
    // backend/vect_planner_stride.cpp。
    bool stride_loop_check(Loop& L);
    void stride_loop_prologue(Loop& L);

    // 除数是不是正的 2 的幂常量；是则写回移位量 sh。
    bool vect_div_pow2(VReg b, int* sh) const;
    // // 与 %（除数为 2 的幂常量）的 2-lane packed 发射：rd 已持有被除数，原地写回。
    void vect_intdiv2(MReg rd, MReg tmp, bool is_mod, int sh);

    // ── 仿射下标的发射（阶段 3 第 3 步：纯发射，无捕获状态）──────────
    // K = coef*8*j：进循环前算一次，循环里每轮 += coef*16。
    void vect_affine_kinit(MReg k, MReg jreg, int64_t coef);
    void vect_affine_step(MReg k, int64_t coef);
    // coef==1 用 movupd 整装；coef>1 逐 lane movsd + unpcklpd（SSE2 无 gather）。
    void vect_affine_load(MReg base, MReg j, MReg k, int64_t coef, int64_t off,
                          MReg dst, MReg scratch);
    // 写出只支持 coef==1（scatter 在角色判定处就拒绝）。
    void vect_affine_store(MReg base, MReg j, int64_t off, MReg src);

    // ── 归纳变量物化（阶段 3 第 4 步）──
    // dst = [j+off, j+off+1]：与 Convert 的 j_src 分支逐字节同一序列。
    void vect_jvec2(MReg jreg, int64_t off, MReg dst, MReg scr);

    // ── 仿射下标解析（阶段 3 第 6 步：纯分析，无捕获状态）──
    // 递归解析下标表达式；depth 仅防病态深链。成功 = 可折进寻址的仿射式。
    AffIdx vect_affine_index(VReg v, const std::vector<int>& jalias,
                             const std::function<bool(VReg)>& inv_ok,
                             int depth = 0) const;
    // 规划期校验（发射前）：常量编不进 imm32/disp32 → 整段保守跳过。
    bool vect_affine_plan_ok(const std::vector<AffBase>& bases) const;

    // ── 同值常量归并（阶段 3 第 6 步）──
    // 按值把重复的 InvI/InvF 常量 vreg 接到首个 vreg 的 mov_src 上（广播
    // 寄存器只占一个）。语义等价，只为省寄存器。
    void vect_merge_const_invs(std::unordered_map<VReg, VClass>* cls);

    // ── 仿射守卫与基址（阶段 3 第 5 步）──
    // 跨组地址区间不相交守卫：lo_W > hi_R 或 hi_W < lo_R 时安全，否则跳
    // tail（保守标量）。参数越界/来源不可安全读 → 返回 false（拒绝整段）。
    bool vect_affine_disjoint(const AffBase& w, int64_t wmin, int64_t wmax,
                              const AffBase& r, int64_t rmin, int64_t rmax,
                              MReg jreg, const MOperand& n_op, const std::string& tail,
                              VGuardProv* P = nullptr);
    bool vect_affine_guard(const MOperand& list_obj, const AffBase& b,
                           const MOperand& n_op, const std::string& tail,
                           VGuardProv* P = nullptr);
    // coef==0（循环内不变下标）的一次性区间守卫 0 <= inv + off < len。
    bool vect_affine_guard_c0(const MOperand& list_obj, VReg inv, MOperand inv_src,
                              int64_t off, const std::string& tail, VGuardProv* P);
    void vect_affine_base(const MOperand& list_obj, const AffBase& b, MReg reg,
                          VGuardProv* P = nullptr);
    void vect_affine_inv_eq(const AffEq& eq, const std::string& tail,
                            VGuardProv* P = nullptr);
    // 守卫 prologue 值缓存（R8，见 VGuardProv）：把 src 装进段内 scratch 并
    // 返回；已缓存直接返回同一寄存器（零指令）。返回 false = 不可用（开关关/
    // 非内存操作数/容量满），调用方走原装载序列。
    bool prov_reg(VGuardProv& P, const MOperand& src, MReg* out);
    // 按目标 ABI 初始化缓存（开关关 / scratch 不足 → P.on=false，零改动）。
    VGuardProv make_prov() const;
    // 返回 src 的寄存器形式：命中缓存 → 缓存寄存器（零指令）；否则发
    // movq src→dflt 并返回 dflt（=0 时与原发射序列逐字节相同）。
    MReg prov_load(VGuardProv& P, const MOperand& src, MReg dflt);
    // 入口 kind 守卫（每 list 一次：elem_kind 必须在入口一次证完，向量路径
    // 不做逐元素检查）。从 try_loop 搬出，实现见 backend/vect_planner.cpp。
    bool emit_kind_guards(Loop& L, VGuardProv& P, bool float_list);

private:
    EmitSink& emit_;
    ValueQuery& val_;
    SlotQuery& slot_;
    // try_loop 里原样保留的 AsmGen 辅助/成员访问走这个引用（同模块公开面）。
    AsmGen& gen_;
};

}  // namespace pyadamas
