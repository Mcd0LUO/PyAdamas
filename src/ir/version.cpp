// ir/version.cpp —— 编译器版本串的唯一落点
//
// CMake 在 configure 阶段从 CHANGELOG 顶格版本生成 pyadamas_version.h。
// 生成的宏只在本 TU 展开：版本号一变只重编 1 个 TU + 重链，而不是全量重编
//（旧方案把 -DPYADAMAS_VERSION=... 写进全部 TU 的编译命令，每次发版都要
// 158 个 TU 的 ccache 全失效）。头文件本身仍由 CMake 的 configure_file 生成，
// CHANGELOG 已登记为 CMAKE_CONFIGURE_DEPENDS，改版本号会触发重新 configure。
#include "ir/module.h"

#if __has_include("pyadamas_version.h")
#include "pyadamas_version.h"
#else
// 非 CMake 构建（编辑器/单文件工具）退化为 dev。
#define PYADAMAS_VERSION "dev"
#endif

namespace pyadamas {

const char* const kCompilerVersion = PYADAMAS_VERSION;

}  // namespace pyadamas
