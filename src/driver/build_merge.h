// driver/build_merge.h —— 全局 needs_dict 需求合并（P2-S2 方案 A 第一版）
#pragma once

#include <set>
#include <string>
#include <utility>

#include "driver/build.h"

namespace pyadamas {

// needs_dict 需求键：(定义模块名, 该模块接口里的导出类名)。
using DictDemandSet = std::set<std::pair<std::string, std::string>>;

// 收集各模块 front/lower 阶段记录的需求（并清空模块集合）。只收集、不置位。
void collect_dict_demands(Program& p, DictDemandSet& out);

// 把各模块 front/lower 收集到的 (定义模块, 类名) 需求一次全局单调合并：回传定义
// 模块本地 ClassInfo（决定其 lower 布局），并给所有接口里 origin 匹配的 flat
// 记录置位（决定重新编码后的接口字节）。只做 false→true，与模块顺序无关。
// 调用点保证：所有模块 front 完成后调用，此后 lower/codegen 只读 needs_dict。
bool merge_dict_demands(Program& p, const DictDemandSet& demands);

// 兼容入口：收集各模块 front_dict_demands 后按上面的语义合并（单轮版本）。
bool merge_dict_demands(Program& p);

}  // namespace pyadamas
