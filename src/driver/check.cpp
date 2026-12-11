// driver/check.cpp —— check 模式的 import 图入口（R53：按功能从单文件拆出）
//
// 原 check.cpp（422 行，单编 ~7.5–8.8 s）按 R52 §7.4 的纯代码移动法拆成 3 个 TU：
//   check.cpp      本文件：入口 load_check_lookup / check_hard_errors（只建上下文/闭包）
//   check_load.cpp 依赖模块加载（check_preload/check_load_file/check_load）
//   check_info.cpp 接口拍平（check_build_info）
// 函数体、诊断文本、调用顺序逐字节不变；三个 TU 共用的状态见 driver/check_internal.h。
#include "driver/build_check.h"
#include "driver/check_internal.h"
#include "driver/modules.h"
#include "driver/util.h"

#include <memory>
#include <string>
#include <vector>

namespace pyadamas {

using check_detail::CheckCtx;
using check_detail::check_load;
using check_detail::check_preload;

int check_hard_errors() { return check_detail::g_check_hard_errors; }

CheckLookup load_check_lookup(const std::string& entry_path,
                               const std::vector<std::string>& include_dirs,
                               std::vector<std::string>& missing, bool strict_all) {
    auto ctx = std::make_shared<CheckCtx>();
    ctx->strict_all = strict_all;
    ctx->include_dirs = include_dirs;
    ctx->include_dirs.emplace_back(pyadamas::stdlib_dir());
    std::string entry = canonical_path(entry_path);
    auto lookup = [ctx, entry](const std::string& name) -> ModuleInfoPtr {
        return check_load(*ctx, entry, name);
    };
    // 预加载一次，收集 missing（R53：扫描/解析实现随词法链移到 check_load.cpp）。
    check_preload(entry, lookup);
    missing = ctx->missing;
    return lookup;
}

}  // namespace pyadamas
