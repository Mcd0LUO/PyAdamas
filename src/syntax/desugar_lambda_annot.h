// syntax/desugar_lambda_annot.h —— M4：lambda 按期望类型推断形参（0.911 拆出）
//
// 脱糖发生在类型检查之前，所以只能做**语法层**的期望类型提取：从
//   * `Callable[[P...], R]` / `func(P...) -> R` 标注，
//   * 容器标注 `list[Callable[...]]` / `tuple[func(...) -> R, ...]` 的元素类型，
//   * 已知本地函数形参的 Callable 标注
// 里克隆出 P... 的类型 AST，挂到合成 lambda 的形参注解上，交给类型检查。
#pragma once

#include <string>
#include <unordered_map>
#include <vector>

#include "common/ast.h"

namespace pyadamas {
namespace desugar_annot {

void collect_defs(const std::vector<StmtPtr>& body,
                  std::unordered_map<std::string, FunctionDef*>& defs);

// `Callable[[P...], R]` → P... 的类型表达式克隆；不是该形态返回空。
std::vector<ExprPtr> callable_param_clones(const Expr* ann);

// 容器标注（list/set/tuple）里的元素类型表达式；不是该形态返回 nullptr。
Expr* container_elem_annotation(const Expr* ann);

// 本地函数第 i 个位置形参的标注表达式（posonly+args 顺序）。
Expr* callee_param_annotation(const FunctionDef* fd, size_t i);

}  // namespace desugar_annot
}  // namespace pyadamas
