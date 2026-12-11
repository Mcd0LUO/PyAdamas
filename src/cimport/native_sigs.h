// cimport/native_sigs.h —— 声明式原生模块签名（P0：签名从 C++ 挪进数据）
//
// 声明文件是 **Python 语法**的 stub（stdlib/sigs/<模块路径>.pysig）。实现按
// 编译成本拆成两个 TU（R39；R38b 时是单个 native_sigs.cpp）：
//   * cimport/native_sigs_parse.cpp —— 读文件 + pydecl 解析 + DeclParser +
//     thread_local 缓存 + 运行期符号反查（重 TU，只依赖声明文件格式）；
//   * cimport/native_sigs.cpp       —— declared_class_type / FuncInfo / 对外接口
//     （轻 TU，改原生类映射或接口不重编解析）。
// 本头只有数据模型 + 对外声明：调用 class_info/class_has_method/module_info
// 的 TU 不再内联展开整条加载链（R38b：那会让单个调用点多出 5–8 s 的
// per-function 优化成本）。
//
// 设计要点见 docs/native-stdlib-cookbook.md；新增原生类时在
// cimport/native_sigs.cpp 的 declared_class_type 里登记一行。
#pragma once

#include <map>
#include <memory>
#include <optional>
#include <string>

#include "ir/ops.h"        // RtFn
#include "typecheck/types.h"  // TypePtr/FuncInfoPtr/LiteralValue（模型，必要）

namespace pyadamas {

struct ModuleInfo;  // model/module_info.h（module_info() 的返回类型，指针语义即可）

namespace nativesig {

// 声明的模块常量（值 + 类型）。find_const() 的返回类型，调用方会读字段。
struct SigConst {
    std::string name;
    TypePtr ty;
    LiteralValue val;
    int line = 0;
};

// 已解析的原生类：构造器 + 方法（每个都是 FuncInfo），供 typecheck 的方法
// 分派/绑定与 import 绑定使用。懒构建 + 缓存（与 ModuleSig / ModuleInfo 同口径）。
struct NativeClass {
    std::string module;
    std::string name;
    FuncInfoPtr init;  // nullptr = 没有 __init__
    std::map<std::string, FuncInfoPtr> methods;
};

// ── 对外接口（实现见 cimport/native_sigs.cpp）──────────────────────────
// 没有声明文件时一律返回 nullptr/空值，调用方退回硬编码（语义与旧内联版本逐字相同）。
const NativeClass* class_info(const std::string& module, const std::string& cls);
bool class_has_method(const std::string& module, const std::string& cls,
                      const std::string& method);
std::shared_ptr<ModuleInfo> module_info(const std::string& module);
std::optional<RtFn> func_rtfn(const std::string& module, const std::string& member);
const SigConst* find_const(const std::string& module, const std::string& member);
bool is_declared(const std::string& module);

}  // namespace nativesig
}  // namespace pyadamas
