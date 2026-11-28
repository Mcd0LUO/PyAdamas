// driver/link_win64.h —— Win64 目标链接（0.739）
#pragma once

#include <string>

namespace pyadamas {

struct Program;

// 交叉 gcc + rt_win_min.o 链接 PE32+；失败返回 false（错误已打印）。
bool link_win64_program(Program& p, const std::string& output);

}  // namespace pyadamas
