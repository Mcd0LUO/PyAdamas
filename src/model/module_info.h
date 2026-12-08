// model/module_info.h —— 跨模块接口的数据模型（ModuleInfo / ImportedClass）
//
// 从 ir/module.h 拆出（P1-1a）。这些结构只描述「别的模块暴露了什么」，
// typecheck / lower / driver 都要用；放在 ir 下面会让 typecheck 为了模型
// 反向依赖 IR 编码层。本文件是纯数据头（无 .cpp、无实现），ir/module.h
// 只保留接口编解码与符号命名。
//
// 注意：StructInfo / ClassInfo / FuncInfo / Type 仍在 typecheck/types.h，
// 这里只持有它们的指针（shared_ptr / 裸指针），不重复定义。
#pragma once

#include <map>
#include <memory>
#include <set>
#include <string>
#include <unordered_map>
#include <vector>

// typecheck/types.h 里的 CKind（Type/ClassInfo 字段）由 cimport 定义，须先包含。
#include "cimport/cimport.h"
#include "typecheck/types.h"

namespace pyadamas {

struct ImportedClass {
    ClassInfoPtr cls;
    FuncInfoPtr ctor_sig;
    std::string ctor_symbol;
    std::string module;  // 定义类的模块名（类对象限定名用）
    std::string qualname;  // 定义模块发出的运行期限定名
};

struct ModuleInfo {
    std::string name;
    std::string source_path;
    bool builtin = false;
    // 原生模块带 stdlib Python 扩展源（当前是 functools）：导入时必须跑
    // 扩展模块的 init，把扩展全局初始化出来。
    bool source_init = false;
    // 扩展源补进来的（原生没有的）全局名：降级时这些名字按普通外部全局
    // 处理，其余名字继续走原生降级路径。原生名字优先，扩展不覆盖。
    std::set<std::string> source_globals;
    // CPython 桥模块代理（from python import <module>）：没有编译期签名表，
    // 任意属性/调用都放行成 unknown，降级成 rt_cpy 的子进程 IPC 调用。
    // 名字是 "python"（根，只用于 from-import 解析）或 "python.<module>"。
    bool cpy_proxy = false;
    // 成员级编译期拒绝（@reject("msg") 或 C++ 侧注册）：成员**存在但不可用**，
    // 使用时报出给定原因，而不是「没有这个属性」。用于语义无法静态建模、
    // 或运行期行为会静默错的地方。
    std::unordered_map<std::string, std::string> rejects;
    // 模块的版本坐标（P0：全局常量，默认 "0"）。进 mangling 也进接口，
    // 保证「同包不同版本 → 不同符号」。真正的每包版本在 P2 才接入。
    std::string version;
    std::string interface_hash;  // 二进制接口的 FNV-1a 64（hex）
    // 模块顶层名字 → 类型。函数本身就是 Func 类型的全局。
    // 类名单独放在 classes 里，不重复出现在 globals。
    std::map<std::string, TypePtr> globals;
    std::map<std::string, ImportedClass> classes;
    // 0.543：跨模块导出的**用户** struct 定义（.cpya 的 c_struct 不导出）。
    // 导入方持有这些 StructInfo（拷贝），类型里的 Type::st 指向它们。
    std::map<std::string, std::shared_ptr<StructInfo>> structs;
    // 0.644：跨模块类引用（tag 29）解析时，Type::cls 指向**别的模块**的
    // ClassInfo。那个 ModuleInfo 目前由 Program 的 unit 持有，代价是一条没写
    // 下来的隐含约定。这里显式持有解码期间取到的所有外部接口，保证
    // Type::cls 的生命周期不依赖调用方。
    std::vector<std::shared_ptr<ModuleInfo>> imported_refs;
};

}  // namespace pyadamas
