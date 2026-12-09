// ir/module.h —— 跨模块接口的编码/解码与符号命名
//
// 分模块编译时，导入方只依赖接口，不读对方的 AST。接口用二进制编码：
// 头 + 模块名/源路径 + 全局名与类型，尾部 FNV-1a 校验。类型里暂时只
// 支持 0.14a 需要的标量、容器、Func；Class 等 0.14b 再接。
//
// 接口的**数据模型**（ModuleInfo / ImportedClass）已拆到
// model/module_info.h（P1-1a）：typecheck 只需要模型，不该为了模型反向
// 依赖 IR。本文件只留编码/解码与符号命名。
#pragma once

#include <cstdint>
#include <expected>
#include <functional>
#include <memory>
#include <string>

#include "model/module_info.h"

namespace pyadamas {

// 11：类记录追加 is_exception_class / is_rich_exception / exc_parent。
// 跨模块的 except/raise 名字位置要靠它判断「这个导入类是不是异常类」，
// 否则只能在导入方报 except requires an exception name。
// 12：类记录追加 needs_dict（动态属性槽是否开启）；签名形参追加
// ann_unknown（显式 object/Any 标注）。导入方据此放行 args.x 直读/
// 直写/getattr，并保持 object 形参的 unknown 域（float 实参装箱）。
// 13：接口不再编码绝对 source_path（只影响诊断的字段不该进 interface_hash，
//     否则换目录/换机器即哈希变化、可复现性不成立）。旧 .pya 在新编译器下
//     会因 fmt 不匹配判失效并重编。
// 14：模块版本坐标进 mangling 与接口（P0：版本恒为 module_version()，默认
//     "0"；编码路径已就位，P2 再接真实版本）。旧 .pya/旧缓存必须失效，
//     否则会链接到不带版本段的符号。
// 编译器版本串（CMake 从 CHANGELOG 首条版本推导；定义在 ir/version.cpp）。
// 这里只放 extern 声明：版本宏只让那一个 TU 依赖生成头，改版本号不触发
// 全量重编（以前是 -DPYADAMAS_VERSION 进全部 TU 的编译命令）。
extern const char* const kCompilerVersion;

// 21：类记录追加 __getattr__/__getattribute__ 的解析槽与 float 返回位
//     （P4 dynattr：动态属性协议跨模块一致）。旧 .pya 判失效并重编。
inline constexpr uint16_t kModuleFormatVersion = 21;  // 20=A8-4：is_enum + enum_members
inline constexpr uint16_t kModuleAbiVersion = 2;  // 0.693：类元数据 8→10 字（rc 头压缩）

std::expected<std::string, std::string> encode_module_interface(const ModuleInfo& info);

// loader：按模块名取接口（0.540 跨模块类引用 tag 29 用）。为空时只解析本模块类表。
std::expected<ModuleInfoPtr, std::string> decode_module_interface(
    const std::string& bytes, const std::string& source_path,
    std::function<ModuleInfoPtr(const std::string&)> loader = nullptr);

uint64_t fnv1a64(const void* data, size_t n);
inline uint64_t fnv1a64(const std::string& s) { return fnv1a64(s.data(), s.size()); }
std::string hex64(uint64_t v);
// 模块名 → 符号片段的**单射**编码（不含版本；缓存目录名也用它）。
std::string mangle_component(const std::string& s);
// 当前模块版本坐标。P0 恒为 "0"；PYADAMAS_MODULE_VERSION 覆盖（CI/单测用，
// 也用于验证「不同版本 → 不同符号」这条编码路径）。返回值非空。
std::string module_version();
// 符号前缀：pyadamas$<enc(module)>$v$<enc(version)>。
std::string module_symbol_prefix(const std::string& module);
std::string module_global_symbol(const std::string& module, const std::string& name);
std::string module_ready_symbol(const std::string& module);
std::string module_init_symbol(const std::string& module);
std::string module_roots_symbol(const std::string& module);
std::string module_class_new_symbol(const std::string& module, const std::string& cls);
// 导出类的静态 vtable 与本类声明的槽表地址。跨模块继承时导入方用它们
// 填子类 vtable / super 查找。
std::string module_class_vtable_symbol(const std::string& module, const std::string& cls);
std::string module_class_own_slots_symbol(const std::string& module, const std::string& cls);
std::string module_class_method_symbol(const std::string& module, const std::string& cls,
                                       int slot);

}  // namespace pyadamas
