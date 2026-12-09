// typecheck/tc_query.cpp —— TcQuery 的 out-of-line 转发定义（P1-C1）
//
// 每个函数一行、逐字转发到 TypeChecker 的同名方法；这里不加任何语义/缓存/
// 特殊分支。新增查询见 tc_query.h 顶部说明。
#include "typecheck/tc_query.h"

#include "typecheck/typecheck.h"

namespace pyadamas {

TypePtr TcQuery::type_of(const Expr* e) const { return tc_.type_of(e); }
const Scope* TcQuery::module_scope() const { return tc_.module_scope(); }
const Scope* TcQuery::scope_of(const Stmt* fn) const { return tc_.scope_of(fn); }
FuncInfoPtr TcQuery::func_info(const Stmt* fn) const { return tc_.func_info(fn); }
const FunctionDef* TcQuery::signature_def(const FuncInfo* fn) const {
    return tc_.signature_def(fn);
}
std::shared_ptr<PartialPlan> TcQuery::partial_plan(const Call* c) const {
    return tc_.partial_plan(c);
}
const std::unordered_map<std::string, ClassInfoPtr>& TcQuery::classes() const {
    return tc_.classes();
}
StructInfo* TcQuery::struct_info(const std::string& n) const { return tc_.struct_info(n); }
const std::unordered_map<std::string, TypePtr>* TcQuery::match_captures(
    const Match* m) const {
    return tc_.match_captures(m);
}
int TcQuery::method_slot_count() const { return tc_.method_slot_count(); }
const std::unordered_set<std::string>& TcQuery::free_refs(const Stmt* fn) const {
    return tc_.free_refs(fn);
}
const CImportDecl* TcQuery::cmodule(const std::string& bind) const {
    return tc_.cmodule(bind);
}

bool TcQuery::is_exception_type(const std::string& n) {
    return TypeChecker::is_exception_type(n);
}
bool TcQuery::is_type_name(const std::string& n) { return TypeChecker::is_type_name(n); }
bool TcQuery::is_builtin_name(const std::string& n) {
    return TypeChecker::is_builtin_name(n);
}
bool TcQuery::type_has_member(const TypePtr& t, const std::string& m) {
    return TypeChecker::type_has_member(t, m);
}
bool TcQuery::type_has_method(const TypePtr& t, const std::string& m) {
    return TypeChecker::type_has_method(t, m);
}

}  // namespace pyadamas
