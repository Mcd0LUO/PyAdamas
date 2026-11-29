// typecheck/contract.h —— 静态边界契约（0.868，M1）
//
// 目标（见 docs/static-boundary-contract.md）：跨模块/导出的签名必须完整，
// 不允许「隐式 unknown」。本文件只在 PYADAMAS_STRICT_CONTRACT=1 时由驱动调用，
// 默认不改变任何现有行为；等 stdlib/测试语料完成标注后默认打开。
#pragma once

#include <string>
#include <vector>

namespace pyadamas {

struct Expr;
class TypeChecker;
struct Module;

// 0.869：严格契约模式（env）与「注解是否显式 Any」判定。
bool contract_mode();
// 显式开启严格契约（=1/ENTRY/DEPS 任一），此时关闭调用点回填。
bool contract_forced();
bool annotation_spells_any(const Expr* e);

// 契约检查：检查该模块的导出面（模块级函数/全局/类的方法与字段）。
// 返回人类可读的错误列表（空 = 通过）。
std::vector<std::string> check_module_contract(const TypeChecker& tc,
                                             const Module* mod = nullptr);

}  // namespace pyadamas
