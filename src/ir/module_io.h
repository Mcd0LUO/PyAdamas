// ir/module_io.h —— 跨模块接口的二进制编解码（encode/decode_module_interface）
//
// 从 ir/module.h 拆出（R10 compspeed）：这两个声明需要 <expected> 与 <functional>
//（libstdc++ 里 <functional> 闭包还拖着 <format>/<sstream> 等重模板头）。
// 但模块接口的**数据模型**与**符号命名**（module.h 的其余部分）不需要它们，
// 而 module.h 经 driver/build.h、driver/modules.h、backend/impl.h、lower/impl.h
// 传递扇入 134 个 TU —— 把 std 依赖收敛到真正做编解码的 4 个 TU。
//
// 用法：需要 encode/decode 的 .cpp 显式 include 本文件；只做符号命名/数据模型
// 的代码继续 include ir/module.h 即可。行为零变化（纯可见性拆分）。
#pragma once

#include <expected>
#include <functional>
#include <string>

#include "model/module_info.h"

namespace pyadamas {

std::expected<std::string, std::string> encode_module_interface(const ModuleInfo& info);

// loader：按模块名取接口（0.540 跨模块类引用 tag 29 用）。为空时只解析本模块类表。
std::expected<ModuleInfoPtr, std::string> decode_module_interface(
    const std::string& bytes, const std::string& source_path,
    std::function<ModuleInfoPtr(const std::string&)> loader = nullptr);

}  // namespace pyadamas