// driver/build_check.h —— check 模式的 import 图接口（从 driver/build.h 拆出）
//
// check.cpp 只实现这些入口、main.cpp 只调用它们，都不需要 Program/ModuleUnit 的
// 完整定义。拆成轻头后，check.cpp 不再被迫经 build.h 吃进
// ir/ir.h、ir/module.h、<functional> 等重头链（R52 编译速度：check.cpp 单编 −9~11%）。
#pragma once

#include <functional>
#include <string>
#include <vector>

#include "typecheck/types.h"  // ModuleInfoPtr

namespace pyadamas {

// check 模式用的 import 图解析：加载依赖模块的接口（不生成代码），
// 返回一个 module_lookup 闭包给 TypeChecker。无法解析的依赖返回 nullptr
// （调用方按 unknown 处理）。diagnostics 里收集真正解析失败的模块。
using CheckLookup = std::function<ModuleInfoPtr(const std::string&)>;
// 依赖侧**硬错误**计数（语法/词法错误）。0 表示所有依赖都至少能解析。
// check 模式用它决定退出码：依赖都解析不了时，「ok」是假绿。
int check_hard_errors();

CheckLookup load_check_lookup(const std::string& entry_path,
                               const std::vector<std::string>& include_dirs,
                               std::vector<std::string>& missing,
                               bool strict_native = false);

}  // namespace pyadamas
