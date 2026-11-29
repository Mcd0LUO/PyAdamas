// typecheck/contract.h —— 静态边界契约（0.868，M1）
//
// 目标（见 docs/static-boundary-contract.md）：跨模块/导出的签名必须完整，
// 不允许「隐式 unknown」。本文件只在 PYADAMAS_STRICT_CONTRACT=1 时由驱动调用，
// 默认不改变任何现有行为；等 stdlib/测试语料完成标注后默认打开。
#pragma once

#include <string>
#include <vector>

namespace pyadamas {

class TypeChecker;

// 契约检查：检查该模块的导出面（模块级函数/全局/类的方法与字段）。
// 返回人类可读的错误列表（空 = 通过）。
std::vector<std::string> check_module_contract(const TypeChecker& tc);

}  // namespace pyadamas
