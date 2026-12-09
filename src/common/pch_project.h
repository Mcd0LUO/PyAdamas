// common/pch_project.h —— PCH 二级方案：标准库头 + 高扇入项目头
//
// 由 CMake option PYADAMAS_PCH_PROJECT（需 PYADAMAS_PCH=ON）控制；默认关。
// 依据 R9/R10 头文件扇入统计（218 个 .cpp 传递闭包）：
//   207 common/pa_format.h、191 common/type.h、185 common/ast.h、185 common/token.h、
//   172 typecheck/{types,join,promote,query}.h、170 cimport/cimport.h、
//   160 model/module_info.h、155 ir/{rtfn,rtfn_names,ops}.h、152 ir/types.h、150 ir/ir.h、
//   134 ir/module.h、111 typecheck/tc_state.h。
// 把这一组的解析/半实例化结果预编译一次，218 个 TU 各复用一次。
//
// 实测（build/lead 的 -g -O3 flags，-fsyntax-only，218 TU）：
//   单 TU 中位 −23.4%；折算全量 clean build ≈ −7%（含 ~24s 的 PCH 构建成本）。
// 代价：任何项目头（含下面列出的头所包含的头）一改，PCH 整份失效重编；
// 且 PCH 编译对 ccache 100% uncacheable → 只在冷构建/CI 显式开，日常保持 OFF。
// 数据与复现命令见 docs/compile-speed.md §15。
#pragma once

#include "common/pch_std.h"

#include "common/pa_format.h"
#include "common/token.h"
#include "common/ast.h"
#include "common/type.h"
#include "cimport/cimport.h"
#include "model/module_info.h"
#include "typecheck/types.h"
#include "typecheck/join.h"
#include "typecheck/promote.h"
#include "typecheck/query.h"
#include "typecheck/tc_state.h"
#include "ir/rtfn.h"
#include "ir/ops.h"
#include "ir/types.h"
#include "ir/ir.h"
#include "ir/module.h"