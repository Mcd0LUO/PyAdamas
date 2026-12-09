// typecheck/tc_query.h —— 降级层只读查询视图（P1-C1）
//
// 背景：lower 的 54 个 TU 只需要 TypeChecker 的十几个只读查询/静态判定，不需要
// TypeChecker 的完整定义。本头把它们收成一个窄接口 TcQuery：持有 TypeChecker&，
// 同名同签名转发；实现集中在 tc_query.cpp。这样改 TypeChecker 类体不再放大到
// 整个 lower（typecheck.h 传递扇入 94 → 44，P1-C1；P2-3 把 .pysig 注解解析
// 抽成 typecheck/annotation.h 窄接口后全局 39/213，lower 已无经 cimport/
// native_sigs.h 的 typecheck.h 传递依赖）。
//
// 新增查询时：先在 TypeChecker 加方法，再在这里加同签名声明 + tc_query.cpp 加
// 一行转发；不要把 TypeChecker 的完整定义重新暴露给 lower。
#pragma once

#include <memory>
#include <string>
#include <unordered_map>
#include <unordered_set>

#include "typecheck/types.h"
#include "typecheck/tc_state.h"

namespace pyadamas {

class TypeChecker;
struct CImportDecl;

// 降级层的只读类型检查视图。语义与 TypeChecker 同名方法逐字等价（纯转发，
// 不缓存、不加分支、不新增虚函数）。
class TcQuery {
public:
    explicit TcQuery(TypeChecker& tc) : tc_(tc) {}

    // ── 实例查询（一一转发 TypeChecker 的同名 const 方法）──
    TypePtr type_of(const Expr* e) const;
    const Scope* module_scope() const;
    const Scope* scope_of(const Stmt* fn) const;
    FuncInfoPtr func_info(const Stmt* fn) const;
    const FunctionDef* signature_def(const FuncInfo* fn) const;
    std::shared_ptr<PartialPlan> partial_plan(const Call* c) const;
    const std::unordered_map<std::string, ClassInfoPtr>& classes() const;
    StructInfo* struct_info(const std::string& n) const;
    const std::unordered_map<std::string, TypePtr>* match_captures(const Match* m) const;
    int method_slot_count() const;
    const std::unordered_set<std::string>& free_refs(const Stmt* fn) const;
    const CImportDecl* cmodule(const std::string& bind) const;

    // ── 静态判定（一一转发 TypeChecker 的同名 static）──
    static bool is_exception_type(const std::string& n);
    static bool is_type_name(const std::string& n);
    static bool is_builtin_name(const std::string& n);
    static bool type_has_member(const TypePtr& t, const std::string& m);
    static bool type_has_method(const TypePtr& t, const std::string& m);

private:
    TypeChecker& tc_;
};

}  // namespace pyadamas
