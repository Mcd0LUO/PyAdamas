// typecheck/annotation.h —— 声明式签名文件（.pysig）的注解解析窄接口（P2-3）
//
// 背景：cimport/native_sigs.h 要把 `.pysig` 里的注解表达式解析成 TypePtr，
// 复用 typecheck 的注解语法（「类型语法全项目只有一份」）。以前它直接
// include typecheck/typecheck.h 并内联构造 TypeChecker，于是 5 个 lower TU 与
// driver/modules.cpp 透过 native_sigs.h 传递依赖 typecheck.h（扇入 45/213）。
//
// 本头只暴露「一个文件一个解析上下文 + 解析一个注解」；TypeChecker 的完整
// 定义与它拖进来的 AST/parser/cimport 模型留在 typecheck 内部，实现集中在
// annotation.cpp（语义 = TypeChecker::parse_annotation_for_decl，逐字转发）。
#pragma once

#include <memory>
#include <string>

#include "typecheck/types.h"  // TypePtr（模型头；本头不碰 TypeChecker 定义）

namespace pyadamas {

class TypeChecker;

// .pysig 注解解析器：构造时建一个只用于解析注解的 TypeChecker（不跑 check），
// 生命周期与旧用法一致（解析一个声明文件共用一个上下文）。
class DeclAnnotationParser {
  public:
    explicit DeclAnnotationParser(std::string file);
    ~DeclAnnotationParser();
    DeclAnnotationParser(const DeclAnnotationParser&) = delete;
    DeclAnnotationParser& operator=(const DeclAnnotationParser&) = delete;

    // 注解 AST → TypePtr；与 TypeChecker::parse_annotation_for_decl 完全等价。
    TypePtr parse(Expr* e, int line);

  private:
    std::unique_ptr<TypeChecker> tc_;
};

}  // namespace pyadamas
