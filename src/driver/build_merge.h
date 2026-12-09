// driver/build_merge.h —— 全局 needs_dict 需求合并（P2-S2 方案 A 第一版）
#pragma once

#include "driver/build.h"

namespace pyadamas {

// 把各模块 front 收集到的 (定义模块, 类名) 需求一次全局单调合并：回传定义
// 模块本地 ClassInfo（决定其 lower 布局），并给所有接口里 origin 匹配的 flat
// 记录置位（决定重新编码后的接口字节）。只做 false→true，与模块顺序无关。
// 调用点保证：所有模块 front 完成后调用，此后 lower/codegen 只读 needs_dict。
bool merge_dict_demands(Program& p);

}  // namespace pyadamas