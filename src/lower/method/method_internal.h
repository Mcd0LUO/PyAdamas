#pragma once
// lower/method_internal.h —— method*.cpp 之间共享的内部 helper（0.754）
#include "lower/impl.h"

namespace pyadamas {

class ClassInfo;

// 多继承：target 的字段块在 cls 布局里的起始下标（无则 -1）。
int mi_block_offset(const ClassInfo* cls, const ClassInfo* target);

}  // namespace pyadamas
