// common/build_config.h —— 构建期路径配置（R38b：路径宏局部化）
//
// 背景：这些路径原先以 7 个 -D 宏（PYADAMAS_RT_OBJ / PYADAMAS_RT_ASAN_OBJ /
// PYADAMAS_RT_DEBUG_OBJ / PYADAMAS_RT_WIN64_FULL_OBJ / PYADAMAS_RT_WIN64_MIN_OBJ /
// PYADAMAS_MODCACHE_DIR / PYADAMAS_STDLIB_DIR）的形式出现在**每个** TU 的编译
// 命令里。宏值是 build 目录/仓库根的绝对路径，两个同内容 worktree 必然不同，
// ccache direct 模式的命令哈希因此不同：只有真正内嵌这些路径的 12 个 TU 退回
// 预处理模式（docs/compile-speed.md §25）。R38b 把这些值收敛到 1 个生成 TU
// （build/pyadamas_build_config.cpp，由 CMake configure_file 从
// cmake/pyadamas_build_config.cpp.in 生成），其余 TU 经本头访问器读取：
//
//   * 本头内容与路径无关 → 包含它的 TU 预处理输出跨 worktree 逐字节相同；
//   * 绝对路径只出现在生成 TU 里 → 跨 worktree 时只有这 1 个 TU 必须重编
//     （fail-closed：别的树不会拿到本树路径的旧对象）。
//
// 语义与旧宏逐点等价：值仍是 configure 时的绝对路径，访问器返回进程生命周期
// 内不变的引用；调用点全部在 main 之后，静态初始化顺序没有依赖。
#pragma once

#include <string>

namespace pyadamas {
namespace build_config {

// `pyadamas build` 链接进生成程序的运行期对象（rt.o）。
const std::string& rt_obj_path();
// `--asan` 用的 ASan 插桩版运行期对象。
const std::string& rt_asan_obj_path();
// PYADAMAS_CANARY/PYADAMAS_GUARD 用的分配器调试版运行期对象。
const std::string& rt_debug_obj_path();
// 模块缓存默认根目录。
const std::string& modcache_dir();
// 编译期 stdlib 路径（stdlib_dir() 的最后一级回退，见 driver/util.cpp）。
const std::string& stdlib_dir();

// Win64 目标：配置期是否探到 mingw 交叉工具链（旧 `#if defined(...)` 的语义）。
// 没探到时下面的路径访问器返回空串，link_win64 保持原来的 E4005 报错路径。
bool has_win64_rt();
const std::string& rt_win64_min_obj_path();
const std::string& rt_win64_full_obj_path();
// 探到的交叉 gcc 绝对路径（原 PYADAMAS_WIN64_CC -D 宏）；没探到为空串
// （调用方回退 x86_64-w64-mingw32-gcc）。
const std::string& win64_cross_cc();

}  // namespace build_config
}  // namespace pyadamas
