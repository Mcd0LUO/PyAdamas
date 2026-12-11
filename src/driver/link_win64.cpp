// driver/link_win64.cpp —— Win64 目标链接（0.739，从 build.cpp 拆出）
//
// 非 SysV 目标（x86-64 Win64）的链接：交叉 gcc + 最小 Windows 运行期
// （rt_win_min.o）。ELF 链接路径（direct ld / cc）不适用于 PE/COFF，所以
// 单独成 TU；缺运行期对象时明确报错，不回退到 ELF 链接器。
#include "driver/link_win64.h"

#include <cstdio>
#include <cstdlib>
#include <filesystem>
#include <string>
#include <vector>

#include "common/pa_format.h"
#include "common/target_abi.h"
#include "driver/build.h"
#include "driver/util.h"
#include "common/build_config.h"  // R38b：win64 运行期路径（生成 TU 单点定义）

namespace pyadamas {

bool link_win64_program(Program& p, const std::string& output) {
    std::vector<std::string> objs;
    objs.reserve(p.order.size() + 1);
    for (auto* u : p.order) objs.push_back(u->obj_path);

    const char* env_rt = std::getenv("PYADAMAS_WIN64_RT");
    std::string rt_obj;
    if (env_rt != nullptr && *env_rt != '\0') {
        rt_obj = env_rt;
    } else if (build_config::has_win64_rt()) {
        // 0.742：优先全运行期静态库；不存在时退回最小运行期对象。
        if (std::filesystem::exists(build_config::rt_win64_full_obj_path())) {
            rt_obj = build_config::rt_win64_full_obj_path();
        } else {
            rt_obj = build_config::rt_win64_min_obj_path();
        }
    }
    if (rt_obj.empty() || !std::filesystem::exists(rt_obj)) {
        report_error(pa_format("target '{}' 缺少 Win64 运行期对象；\n"
                               "       先构建 rt_win_min.o（需要 x86_64-w64-mingw32-gcc），\n"
                               "       或设 PYADAMAS_WIN64_RT 指向它。",
                               target_abi().name),
                     "E4005");
        return false;
    }

    const char* env_cc = std::getenv("PYADAMAS_CROSS_CC");
    std::string cc;
    if (env_cc != nullptr && *env_cc != '\0') {
        cc = env_cc;
    } else if (!build_config::win64_cross_cc().empty()) {
        cc = build_config::win64_cross_cc();
    } else {
        cc = "x86_64-w64-mingw32-gcc";
    }

    std::string cmd = pa_format("{} -o {}", cc, shell_quote(output));
    for (const auto& o : objs) cmd += " " + shell_quote(o);
    // 全运行期是静态库：用 -u pa_win32_init 强制拉入控制台初始化对象
    //（构造函数本身不被任何代码引用，静态库默认不会拉；whole-archive 会
    // 连带拉入未移植的 rt_time/rt_os 等，所以用 -u 精确拉取）。
    const bool rt_is_archive = rt_obj.size() > 2 && rt_obj.compare(rt_obj.size() - 2, 2, ".a") == 0;
    if (rt_is_archive) {
        cmd += " -u pa_win32_init " + shell_quote(rt_obj);
    } else {
        cmd += " " + shell_quote(rt_obj);
    }
    // 全运行期含 net/fd 的 Winsock 调用。
    cmd += " -lws2_32 -ladvapi32";
    for (auto& l : p.link_args) cmd += " " + shell_quote(l);
    if (std::system(cmd.c_str()) != 0) {
        report_error(pa_format("win64 link failed\n       command: {}", cmd), "E4005");
        return false;
    }
    return true;
}

}  // namespace pyadamas
