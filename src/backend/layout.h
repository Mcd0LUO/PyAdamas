// backend/layout.h —— 基本块发射顺序（block layout）pass 的接口。
//
// PYADAMAS_BLOCK_LAYOUT（默认开，=0 回退）：按 CFG 重排基本块的**发射顺序**，
// 让热点后继块紧跟在源块之后，从而把「无条件 jmp」和「条件分支 + 无条件 jmp」
// 的第二条 jmp 变成 fall-through（布局级优化，不改 IR 语义、只改块的先后）。
//
// 输入是 IR 函数（只读），输出是块的排列；返回空 vector 表示「保持 IR 原序」。
// 判据纯 IR 结构（CFG + 支配关系 + 静态分支概率启发式），不看程序名/基准名。
#pragma once

#include <vector>

#include "ir/ir.h"

namespace pyadamas {

// PYADAMAS_ALIGN_HOTLOOP（默认开，=0 回退）：融合函数内热循环头 64B 对齐开关
// （定义在 layout.cpp；R19）。
bool align_hotloop_on();
// PYADAMAS_GUARD_COLD（默认开，=0 回退）：递归栈守卫改「安全 fall-through +
// 越界跳函数末尾冷块」的发射形态（定义在 layout.cpp；R27）。
bool guard_cold_on();
bool fn_align_on();          // PYADAMAS_FN_ALIGN：.LfN 标签排在 .p2align 之前还是之后
// R26：热循环尾块（自然回边源块）地址稳定化对齐的 log2（0=关，5=32B，6=64B）。
int align_tail_level();
bool align_cond_on();        // PYADAMAS_ALIGN_COND：循环头对齐只给条件分支结尾的候选块
// R36：最热顶层自然循环的**循环头** 16B 对齐（PYADAMAS_ALIGN_LOOPBODY，默认开，=0 回退）。
// 动机：queue_sim 的 for 体入口块地址落在 0x…7b（非 64B 边界）时墙钟比边界
// 对齐版本慢 4.5%（k5/p4b2 探针，31 轮 pin-min 配对中位 0.955，quartile
// 0.950–0.965；=0 时产物逐字节回退）。只对每个函数**最热的一层顶层循环**
// 的体入口做，避免填充叠层改变其它块地址（两份都对齐实测 +15%）。
bool align_loopbody_on();

// R42：depth>=2 热自然循环的「死区 padding」δ（PYADAMAS_INNERLOOP_PAD，opt-in）。
// 返回 0 = 关闭 / 非法值 / 越界（fail-closed：非法环境值一律不发任何填充，
// 产物与关闭时逐字节相同）。>0 = 在「最热的一个深度>=2 自然循环」的第一个
// 被发射块之前插入 δ 字节 0x90；该位置由布局计划保证「上一发射块以无条件
// 跳转/返回结束、顺序不会落入」，因此填充字节不在执行路径上（零指令成本），
// 只改变该循环及其后代码的绝对地址。
//
// 背景（R42/qsim18）：queue_sim 的 simulate 内层 while 循环（depth=2）整体
// 平移 0..63B 的族实测墙钟 0.988–1.316（两个独立窗口逐点 r=0.999），Ir/Bc/Bcm
// 完全不变 —— 纯前端地址效应；且自然的 16B/32B/64B 对齐点多数落在慢带
// （对齐 32B 实测 +25%）。因此本机制不猜对齐，只暴露「固定 δ」接口，由
// tools/innerloop_pad.py 做两遍地址反馈选择；默认关。
int innerloop_pad_delta();

// compute_block_layout 的附加布局信息（不改变发射顺序本身，只给发射器提供
// 「地址稳定化」所需的提示）。背景：基本块重排+守卫链融合会改变热循环的
// 起始地址，本机 nqueens 实测同一段热循环代码挪十几字节墙钟就差 10%+（地址/
// DSB 布局效应，见 docs/arch/56-r18-guard-chain.md）；把真自然循环头对齐到
// 64B 边界可以让热循环地址与前面代码的尺寸波动解耦。
struct BlockLayoutPlan {
    // 块的发射顺序（f.blocks 下标的一个排列）；空 = 保持 IR 原序。
    std::vector<int> order;
    // 按静态频率挑出的「真自然循环头」（=自然回边的目标块，且目标支配源）。
    // 与「IR 块号回退」的廉价近似不同：continue/for.incr 这类只被前向分支
    // 命中的块不会被标成循环头（否则对齐填充会落在每轮都执行的路径上）。
    std::vector<char> hot_loop_header;
    // 该块的终止跳转里含自然回边（循环 latch）。发射器用来判断「上一块顺序
    // 落入循环头」的那个 fall-through 是否就是回边本身 —— 是的话对齐填充会
    // 变成每轮执行，必须放弃对齐（保住布局省下的那条 jmp）。
    std::vector<char> backedge_src;
    // R36：每函数至多一个「最热顶层循环的循环头」——发射器在它前面发
    // .p2align 4（16B）。空 = 不启用。
    std::vector<char> hot_loop_body;

    // R42：δ>0 时标记「深度>=2 热自然循环的第一个被发射块」——发射器在它的
    // 标签前发 `.space δ,0x90`。空 = 不启用。
    std::vector<char> innerloop_pad_before;
};

// 计算 f 的基本块发射顺序与对齐提示。order 为空 = 回退 IR 原序。
BlockLayoutPlan compute_block_layout_plan(const IRFunction& f);

}  // namespace pyadamas
