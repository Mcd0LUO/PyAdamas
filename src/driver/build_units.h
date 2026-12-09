// driver/build_units.h —— 单模块构建的 front 阶段（内部接口）
//
// 从 driver/build.cpp 拆出（文件规模闸门；纯代码移动，行为不变）：
// front = 类型检查 + 模块接口定稿（interface_hash），是并行构建的第一段。
#pragma once

#include <chrono>
#include <string>

#include "driver/build.h"

namespace pyadamas {

// 并行构建的三段共用计时；JOBS=1 时也填（PYADAMAS_TIMING 用）。
struct UnitTiming {
    std::chrono::steady_clock::time_point t0{};  // front 开始
    std::chrono::steady_clock::time_point t1{};  // check 结束
    std::chrono::steady_clock::time_point t2{};  // lower 结束
    std::chrono::steady_clock::time_point t3{};  // generate_asm 结束
};
enum class UnitStage { kError, kDone, kEmit };

// 模块接口查找：Program 内已建单元 + 内建模块表 / 声明式原生模块。
ModuleInfoPtr program_module(Program& p, const std::string& name);

// front 阶段：类型检查 + 模块接口（含 interface_hash 定稿）。
// emit_object/entry_ir 决定后续阶段是否还需要本模块（见 UnitStage）。
UnitStage build_unit_front(Program& p, ModuleUnit& u, bool emit_object, bool entry_ir,
                           bool early_iface, std::string* early_iface_bytes, UnitTiming& tm);

}  // namespace pyadamas
