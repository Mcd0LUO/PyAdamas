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

// 计算 f 的基本块发射顺序（f.blocks 下标的一个排列）。
// 返回空 vector = 回退到 IR 原序；否则返回 size == f.blocks.size() 的排列。
std::vector<int> compute_block_layout(const IRFunction& f);

}  // namespace pyadamas
