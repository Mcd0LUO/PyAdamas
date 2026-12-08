// typecheck/builtin_sigs.h —— 内建模块签名表 / 成员级拒绝的声明
//
// 声明从 driver/build.h 拆出（P1-1a）：实现一直在 typecheck/builtin_sigs.cpp，
// 把声明留在 driver 会让 typecheck 为了两个函数反向依赖驱动层。现在
// driver 反过来 include 本头（driver/build.h），方向统一为 driver → typecheck。
#pragma once

#include <string>

#include "model/module_info.h"

namespace pyadamas {

// 内建模块（math/os/json/...）的签名表，实现在 typecheck/builtin_sigs.cpp。
ModuleInfoPtr builtin_module(const std::string& name);
// 成员级编译期拒绝：成员存在但不可用（@reject("why") 或 C++ 侧注册）。
// 返回空串表示没有注册；非空时调用点应直接报这个原因，而不是「没有这个属性」。
std::string reject_message(const std::string& module, const std::string& name);

}  // namespace pyadamas
