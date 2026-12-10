// driver/build.cpp —— 多模块解析、增量缓存、汇编与链接
#include "driver/build.h"
#include "driver/build_units.h"  // front 阶段（P1-C2 从本文件拆出）
#include "driver/build_parallel.h"  // 并行调度与单模块三段实现（P4 拆分）
#include "driver/build_merge.h"  // P2-S2：全局 needs_dict 需求合并
#include "driver/build_mode.h"   // P2-S2：PYADAMAS_JOBS_EMIT 模式解析
#include "driver/link_win64.h"
#include "driver/build_cache.h"
#include "driver/build_manifest.h"
#include "driver/progcache.h"
#include "driver/util.h"
#include "common/target_abi.h"

#include <algorithm>
#include <atomic>
#include <unistd.h>
#include <cctype>
#include <chrono>
#include <condition_variable>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <deque>
#include <expected>
#include <string_view>
#include <filesystem>
#include <fstream>
#include <functional>
#include <map>
#include <memory>
#include <mutex>
#include <optional>
#include <set>
#include <sstream>
#include <string>
#include <string_view>
#include <sys/stat.h>
#include <thread>
#include <vector>

#include "common/ast.h"
#include "backend/codegen.h"
#include "syntax/desugar.h"
#include "driver/link.h"
#include "driver/modules.h"
#include "ir/ir.h"
#include "syntax/lexer.h"
#include "lower/lower.h"
#include "ir/module.h"
#include "syntax/parser.h"
#include "typecheck/typecheck.h"
#include "typecheck/contract.h"
#include "typecheck/dict_demand.h"  // P2-S2：needs_dict 写点统一入口
#include "common/pa_format.h"
#include <ranges>

#ifndef PYADAMAS_RT_OBJ
#define PYADAMAS_RT_OBJ "build/dev/rt.o"
#endif
#ifndef PYADAMAS_RT_DEBUG_OBJ
#define PYADAMAS_RT_DEBUG_OBJ "build/dev/rt_allocdbg.o"
#endif
#ifndef PYADAMAS_MODCACHE_DIR
#define PYADAMAS_MODCACHE_DIR "build/dev/modcache"
#endif

namespace pyadamas {

// 给 `cc` 传的额外编译/链接选项，由环境变量提供。
//
// 用途：
//   * `PYADAMAS_CC_FLAGS='-fsanitize=address -g'` —— 用 ASan 跑生成的程序，
//     定位 RC/GC 这类「堆被写坏」的问题（编译器的 IR 层面看不出错误，
//     只有内存检查器能抓到第一现场）；
//   * `-fsanitize=undefined`、`-fno-omit-frame-pointer` 等。
//
// 编译和链接都要带同一套 flag（ASan 需要运行时库参与链接），所以两处
// 共用这一个函数。
// --asan 时改用插桩版运行时（rt_asan.o）。
//
// 默认的 rt.o 不带 sanitizer 插桩，**运行时内部**（RC/GC/列表/字典的指针
// 操作）的内存错误 ASan 看不到 —— 只有生成代码那一侧被检查。
// 由 main.cpp 在解析 --asan 时置位。
static bool g_use_asan_runtime = false;
void set_asan_runtime(bool on) { g_use_asan_runtime = on; }

// PYADAMAS_CANARY / PYADAMAS_GUARD：链接分配器调试版运行时（canary /
// guard page），用来抓生成代码的堆越界（ASan 只插桩运行时不覆盖生成代码）。
// 默认 rt.o 里这些钩子展开成裸 malloc/free，**零开销**；这里显式选择时
// 才换 rt_allocdbg.o。走链接期选对象而不是运行期 if，是为了让开关关掉时
// 生成程序的 instructions:u 逐项与基线相同（见 docs/memory-debug.md）。
// 环境变量在进程内只读一次（同一进程内所有链接共用同一个选择）。


namespace {

// 模块缓存写入必须原子：多个进程可能同时编译同一个模块（并行测试/构建），
// 直接写最终文件会让另一个进程读到截断的 mod.s/mod.o/manifest。



// AVX2 4-lane 的编译期开关（PYADAMAS_AVX2=0 只发 SSE2）。它直接改代码生成
// 结果但不在 Program 里，所以必须进清单 —— 否则「切了开关仍命中旧产物」，
// A/B 两条路径拿到同一个 mod.s（与已删除的 rc_split 同一类坑，实测踩到）。

// 文件内容摘要：识别「编译器/运行时换了」。不用 mtime —— 拷贝、解包、
// checkout 之后 mtime 都会变（不可信），跨机器也无法比较。
// 实现在 driver/progcache.cpp（按 8 字节字混合；逐字节 FNV 对 151MB 的
// /proc/self/exe 要 25–30ms，而热构建总共才 23ms）。

// 编译器/运行时的构建指纹。源码没变但换了编译器时不能复用旧对象：
// 代码生成和运行时的行为不进源码哈希，旧清单必须失效。
//
// 旧实现用 exe/rt.o 的 size+mtime：拷贝/解包后 mtime 不可信，且**跨机器
// 无法比较** → 共享缓存在不同机器上要么永远 miss，要么在「拷来一份旧
// mtime」时误命中（用别的编译器编出的 mod.o）。改成**内容摘要**：只依赖
// 二进制内容 + 接口格式/ABI 版本。
// 覆盖口：PYADAMAS_TOOLCHAIN_ID（CI/自制工具链标识；设了就整体替换）。

// 缓存根目录：默认仍是配置期写死的路径（不破坏既有行为），
// 可用 PYADAMAS_CACHE_DIR 覆盖（跨项目共享 store / CI 隔离 / 测试）。



// 解析一个 import：显式模块映射优先，未命中回落现有路径搜索。
//
// 原生（builtin）模块在调用点就被短路了，映射不能覆盖它们 —— 它们没有源
// 文件，语义由 builtin_sigs 决定。
static std::optional<ResolvedModule> resolve_import(Program& p, const std::string& importer,
                                                    const std::string& full_name) {
    if (p.module_map) {
        auto it = p.module_map->paths.find(full_name);
        if (it != p.module_map->paths.end()) {
            const std::string& path = it->second;
            const bool is_pkg = path.ends_with("/__init__.py") || path.ends_with("\\__init__.py");
            return ResolvedModule{path, is_pkg};
        }
    }
    return resolve_import_source(importer, full_name, p.include_dirs);
}

bool visit_unit(Program& p, ModuleUnit& u, std::vector<ModuleUnit*>& stack) {
    if (u.state == 2) return true;
    if (u.state == 1) {
        std::string chain;
        for (auto* x : stack) chain += x->name + " -> ";
        chain += u.name;
        report_file_error(u.path, pa_format("circular import: {}", chain), "E4001");
        return false;
    }
    u.state = 1;
    stack.push_back(&u);

    std::vector<ImportReq> reqs;
    std::vector<ImportIssue> issues;
    scan_imports_body(u.ast->body, reqs, issues, unit_package(u));
    // P1-C2：自包含模块（无 import）不读别人的接口，是 JOBS_EMIT 的并行单元。
    u.has_imports = !reqs.empty();
    if (!issues.empty()) {
        for (auto& i : issues) report(u.path, u.source, i.line, i.col, i.msg, "E4001");
        return false;
    }

    // cimport 的 .cpya 声明文件不属于模块依赖图，只收集链接参数。
    {
        std::string dir = std::filesystem::path(u.path).parent_path().string();
        for (auto& s : u.ast->body) {
            if (s->kind != StmtKind::CImport) continue;
            auto& ci = static_cast<CImport&>(*s);
            for (auto& a : ci.names) {
                std::string err;
                auto decl = load_cpya(a.name, dir, p.include_dirs, err);
                if (!decl) {
                    report(u.path, u.source, s->line, s->col, err, "E4006");
                    return false;
                }
                for (auto& l : decl->links) {
                    if (std::find(p.link_args.begin(), p.link_args.end(), l) == p.link_args.end())
                        p.link_args.push_back(l);
                }
            }
        }
    }

    // 合并同名依赖，保留 ImportFrom 的子模块候选名。
    std::map<std::string, ImportReq> merged;
    for (auto& r : reqs) {
        auto it = merged.find(r.name);
        if (it == merged.end()) merged[r.name] = r;
        else
            // A4（0.649）：同一个子模块被写两遍（`from pkg import a` ×2，或
            // `import pkg.a` + `from pkg import a`）时，from_names 会重复，
            // 进而让 pkg.a 入队两次、u.deps 出现两条同名项——manifest 读回
            // 却是 std::map（只剩一条），deps.size() 永远对不上 → 入口永久重编。
            for (auto& n : r.from_names)
                if (std::find(it->second.from_names.begin(), it->second.from_names.end(),
                              n) == it->second.from_names.end())
                    it->second.from_names.push_back(n);
    }
    std::vector<ImportReq> queue;
    for (auto& [n, r] : merged) queue.push_back(r);

    for (size_t qi = 0; qi < queue.size(); ++qi) {
        ImportReq req = queue[qi];
        // `from . import mod`（包 __init__.py 里）：相对解析后 req.name 等于
        // 当前单元自身。只要所有 from_names 都能解析成子模块，这是「导入子模块」
        // 而不是循环导入 —— 跳过自身依赖、只把子模块排进队列（否则标准包写法
        // `from . import mod` 在 __init__.py 里必然报 circular import）。
        if (req.name == u.name && !req.from_names.empty()) {
            bool all_sub = true;
            for (auto& n : req.from_names)
                if (!resolve_import(p, u.path, req.name + "." + n)) {
                    all_sub = false;
                    break;
                }
            if (all_sub) {
                for (auto& n : req.from_names) {
                    std::string child = req.name + "." + n;
                    if (!p.units.count(child)) queue.push_back({child, req.line, req.col, {}});
                }
                continue;
            }
        }
        bool dotted = req.name.find('.') != std::string::npos;
        bool name_ok = dotted ? [&] {
            size_t s = 0;
            while (s <= req.name.size()) {
                size_t d = req.name.find('.', s);
                std::string part = req.name.substr(s, d == std::string::npos ? std::string::npos
                                                                             : d - s);
                if (!valid_module_name(part)) return false;
                if (d == std::string::npos) break;
                s = d + 1;
            }
            return true;
        }()
                              : valid_module_name(req.name);
        if (!name_ok) {
            report(u.path, u.source, req.line, req.col, "invalid module name", "E4001");
            return false;
        }
        if (req.name == "__entry__") {
            report(u.path, u.source, req.line, req.col,
                   "'__entry__' is reserved for the entry module", "E4001");
            return false;
        }
        // 纯原生模块没有源文件/对象，只提供编译期接口；原生 + stdlib
        // 扩展源的模块（functools）仍要按普通模块编译扩展源。
        const ModuleEntry* entry = find_module_entry(req.name);
        if (is_native_module(entry)) continue;
        auto found = resolve_import(p, u.path, req.name);
        if (!found) {
            // 0.559：`import x` 但旁边只有 x.cpya —— 报清楚要改用 cimport。
            std::error_code cec;
            auto has_cpya = [&](const std::filesystem::path& dir) {
                return std::filesystem::is_regular_file(dir / (req.name + ".cpya"), cec);
            };
            bool cpya_nearby = has_cpya(std::filesystem::path(u.path).parent_path());
            for (auto& d : p.include_dirs)
                if (!cpya_nearby) cpya_nearby = has_cpya(d);
            if (cpya_nearby) {
                report(u.path, u.source, req.line, req.col,
                       pa_format("'{}' is a C declaration file (.cpya): use "
                                   "'cimport {}' instead of 'import {}'",
                                   req.name, req.name, req.name),
                       "E4001");
                return false;
            }
            report(u.path, u.source, req.line, req.col,
                   pa_format("cannot find module '{}'", req.name), "E4001");
            return false;
        }
        std::string canonical = canonical_path(found->path);
        // 单一数据源：随编译器分发的 stdlib 源必须在模块表里登记。
        if (!entry && path_under_stdlib(canonical)) {
            report(u.path, u.source, req.line, req.col,
                   pa_format("stdlib module '{}' is not registered in the builtin module table",
                               req.name),
                   "E4001");
            return false;
        }
        auto it = p.units.find(req.name);
        ModuleUnit* dep = nullptr;
        if (it != p.units.end()) {
            if (it->second->path != canonical) {
                report(u.path, u.source, req.line, req.col,
                       pa_format("module '{}' resolves to two different files", req.name),
                       "E4001");
                return false;
            }
            dep = it->second.get();
        } else {
            auto unit = std::make_unique<ModuleUnit>();
            unit->key = req.name;
            unit->name = req.name;
            unit->runtime_name = req.name;
            unit->path = canonical;
            unit->is_package = found->is_package;
            auto dot = req.name.rfind('.');
            if (dot != std::string::npos) unit->parent_name = req.name.substr(0, dot);
            auto src = read_file(canonical);
            if (!src) {
                report(u.path, u.source, req.line, req.col, src.error(), "E4005");
                return false;
            }
            unit->source = std::move(*src);
            set_cache_paths(*unit);
            if (!parse_unit(*unit)) return false;
            dep = unit.get();
            p.units[req.name] = std::move(unit);
        }
        if (!visit_unit(p, *dep, stack)) return false;
        // 同名依赖只记一条：manifest 是 map 语义，重复项会让缓存键恒不相等。
        if (std::find(u.deps.begin(), u.deps.end(), req.name) == u.deps.end())
            u.deps.push_back(req.name);
        // from pkg import mod：mod 可能是子模块，按完整名加载一份接口。
        for (auto& n : req.from_names) {
            std::string child = req.name + "." + n;
            if (p.units.count(child)) continue;
            if (resolve_import(p, u.path, child))
                queue.push_back({child, req.line, req.col, {}});
        }
    }

    stack.pop_back();
    u.state = 2;
    p.order.push_back(&u);
    return true;
}


}  // namespace

// 给 progcache.cpp 的导出壳：cache_root() 在匿名命名空间里，外部链接不到。
std::string prog_cache_root() { return cache_root(); }

bool load_program(const std::string& entry_path, const std::vector<std::string>& include_dirs,
                  Program& p) {
    if (!validate_module_table()) return false;
    const bool timing = std::getenv("PYADAMAS_TIMING") != nullptr;
    const auto t_load_begin = std::chrono::steady_clock::now();
    p.include_dirs = include_dirs;
    // 随编译器分发的标准库源码目录：导入方同目录与用户 -I 优先，最后落这里。
    p.include_dirs.emplace_back(pyadamas::stdlib_dir());
    auto unit = std::make_unique<ModuleUnit>();
    unit->key = "@entry";
    unit->name = "__entry__";
    unit->runtime_name = "__main__";
    unit->path = canonical_path(entry_path);
    unit->is_entry = true;
    auto src = read_file(unit->path);
    if (!src) {
        report_error(src.error(), "E4005");
        return false;
    }
    unit->source = std::move(*src);
    set_cache_paths(*unit);
    if (!parse_unit(*unit)) return false;
    p.entry = unit.get();
    p.units["@entry"] = std::move(unit);
    std::vector<ModuleUnit*> stack;
    if (!visit_unit(p, *p.entry, stack)) return false;
    // 所有依赖都已解析（包括可能命中缓存的模块），先定全图模式再开始 lowering。
    p.needs_dynamic_big = std::ranges::any_of(p.order, [](const ModuleUnit* u) {
        return u->mentions_big;
    });
    if (timing) {
        size_t parsed = 0;
        for (auto* u : p.order) parsed += u->ast ? 1 : 0;
        const auto ms = std::chrono::duration<double, std::milli>(
                            std::chrono::steady_clock::now() - t_load_begin)
                            .count();
        std::fprintf(stderr, "[timing] load=%.1f ms modules=%zu parsed=%zu\n", ms,
                     p.order.size(), parsed);
    }
    return true;
}

bool prepare_program(Program& p, bool emit_objects, bool entry_ir) {
    const bool timing = std::getenv("PYADAMAS_TIMING") != nullptr;
    const auto t_prep_begin = std::chrono::steady_clock::now();
    // 0.921（NaN-boxing 实验）：nanbox 模式强制关掉 P3 tag ABI，先验证
    // unknown 域表示本身（tag 通道的裸字流动与 nanbox 编码尚未打通）。
    const char* nb_env = std::getenv("PYADAMAS_NANBOX");
    const bool nanbox_mode = nb_env != nullptr && nb_env[0] != '0';
    const bool nanbox_tags = std::getenv("PYADAMAS_NANBOX_TAGS") != nullptr;
    if (program_wants_lang_gaps(p)) {
        p.lang_gaps = true;
        if (!nanbox_mode || nanbox_tags) p.type_tags = true;  // P4 的 CLASS tag 是 dataclass 展开的表示基础
    }
    // 0.931：默认表示=legacy 时与默认路径完全对齐（不干预 type_tags）；
    // int-tag 实验模式（PYADAMAS_NANBOX_INT_TAG=1）才关 tag 通道。
    if (program_wants_type_tags(p)) p.type_tags = true;
    // 动态 big 模式下的 unknown 探针（AnyBigBinary/AnyInvert 与 key_kind 9）
    // 都靠堆注册表确认「这个机器字确实是堆对象」。任一模块需要就整程序建表：
    // 索引一旦关闭，探针恒假，等值 BigInt 会被当成两个不同指针。
    if (p.needs_dynamic_big) p.needs_unknown_index.store(true);
    // P1-4 / P2-B1 / P2-C1 / P2-S2：多模块构建并行（默认关）。只在产对象的
    // build/run 路径生效：
    //   * PYADAMAS_JOBS_EMIT=3 → 全局确定性 needs_dict 合并（build_parallel_merge），
    //     与 JOBS 解耦；
    //   * PYADAMAS_JOBS_EMIT=2 → front 串行 + lower/codegen/as 流水（build_parallel_emit2）；
    if (emit_parallel_mode() == 3 && emit_objects && !entry_ir && p.order.size() > 1)
        return build_parallel_merge(p);
    //   * PYADAMAS_JOBS_CODEGEN=1 → lower 串行 + codegen/as 并行的两阶段流水
    //     （build_parallel_codegen）；
    //   * 否则 P1-4 安全子集：front/emit 串行，仅 as+落盘并行（JOBS_EMIT=1
    //     额外放行自包含模块整段并行），见 build_parallel。
    const int jobs = env_parallel_jobs();
    if (jobs > 1 && emit_objects && !entry_ir && p.order.size() > 1) {
        const int emit_mode = env_emit_mode();
        if (emit_mode == 2) return build_parallel_emit2(p, jobs);
        if (env_codegen_parallel()) return build_parallel_codegen(p, jobs);
        return build_parallel(p, jobs, emit_mode == 1);
    }
    for (auto* u : p.order) {
        if (emit_objects && try_cache(p, *u)) {
            if (emit_objects && p.verbose)
                std::fprintf(stderr, "note: cached module %s\n", u->name.c_str());
            continue;
        }
        if (emit_objects && p.verbose)
            std::fprintf(stderr, "note: building module %s\n", u->name.c_str());
        if (!build_unit(p, *u, emit_objects, entry_ir)) return false;
    }
    if (timing) {
        const auto ms = std::chrono::duration<double, std::milli>(
                            std::chrono::steady_clock::now() - t_prep_begin)
                            .count();
        std::fprintf(stderr, "[timing] prepare=%.1f ms\n", ms);
    }
    return true;
}


bool link_program(Program& p, const std::string& output) {
    // 0.739：Win64 链接单独成 TU（driver/link_win64.cpp）。
    if (std::string_view(target_abi().name) != "x86_64-sysv") {
        return link_win64_program(p, output);
    }
    // --eh-frame-hdr：运行时 traceback 用 _Unwind_Backtrace 找 FDE，
    // 可执行文件必须带 .eh_frame_hdr 索引。多数发行版默认就开，这里显式
    // 写死，免得换个链接器就退化成「只能打异常、打不出回溯」。
    //
    // 链接有两条路（见 driver/link.cpp）：配置期成功复刻出 gcc 的 ld 命令行
    // 时直接 exec ld，省掉 gcc 驱动 + collect2 的 11 ms 固定开销；否则回退
    // 到 cc。两条路生成的二进制逐字节相同（--build-id 由输入决定）。
    std::vector<std::string> obj_paths;
    obj_paths.reserve(p.order.size() + 1);
    for (auto* u : p.order) obj_paths.push_back(u->obj_path);
    // 运行时变体三选一（符号集合相同，链接期只取一个）：
    //   --asan            → rt_asan.o（运行时代码插桩）
    //   PYADAMAS_CANARY/GUARD → rt_allocdbg.o（分配器 canary / guard page）
    //   默认              → rt.o（零开销；钩子宏是裸 malloc/free）
    // 注意 --asan 与 canary/guard 同时给时 asan 优先（两者分配器改造
    // 互斥，文档里写清）。
    bool dbg_rt = false;
    if (!g_use_asan_runtime && debug_alloc_runtime_enabled()) {
        if (file_digest(PYADAMAS_RT_DEBUG_OBJ) == 0) {
            report_error(pa_format("PYADAMAS_CANARY/PYADAMAS_GUARD 需要分配器调试版运行时\n"
                                   "       （{} 不存在；先重新构建，或取消该环境变量）",
                                   PYADAMAS_RT_DEBUG_OBJ),
                         "E4005");
            return false;
        }
        dbg_rt = true;
    }
    const std::string rt_obj = g_use_asan_runtime
                                  ? PYADAMAS_RT_ASAN_OBJ
                                  : (dbg_rt ? PYADAMAS_RT_DEBUG_OBJ : PYADAMAS_RT_OBJ);
    // 运行时侧另有 PYADAMAS_HUGEPAGE（runtime/rt_list.c：大块列表 data 缓冲的
    // 透明大页提示，运行期读 env），不影响编译产物、不进缓存键。
    obj_paths.push_back(rt_obj);
    std::string objs;
    for (const auto& o : obj_paths) objs += " " + shell_quote(o);
    // -ldl：rt_cffi 的 dlopen/dlsym（glibc 2.34+ 已并入 libc，-ldl 是空壳，
    // 旧 glibc 仍需要）。Win64 目前只做交叉汇编验证，不走这条链接路径。
    // R32 启动开销：-lm 从对象列表里挪走（见下面 direct-ld 的两遍链接）。
    // cc 回退路径仍然显式带 -lm：那里不追求短命进程的启动时间，行为与以前
    // 逐字节一致。
    objs += " -ldl";
    for (auto& l : p.link_args) objs += " " + shell_quote(l);
    const std::string libm_arg = " -lm";
    const bool elf_target = std::string_view(target_abi().name) == "x86_64-sysv";
    // --gc-sections（slim 轮）：剥掉用户程序未引用的运行时函数/数据段。
    // PYADAMAS_GC_SECTIONS=1 开启（默认关，灰度）；direct-ld 与 cc 回退两条
    // 路等价附加，保持「direct-ld == cc 逐字节」不变量。
    // from c import（dlsym RTLD_DEFAULT）的程序可能运行期查找任何运行时符号，
    // 静态可达性覆盖不到 —— 整程序保守关 gc（uses_c_sym_default，见 ir/ir.cpp）。
    const bool gc = elf_target && gc_sections_enabled() && !p.uses_c_sym_default;
    const std::string gc_ld = gc ? " --gc-sections" : "";
    const std::string gc_cc = gc ? " -Wl,--gc-sections" : "";
    // ── 整程序产物缓存（0.478）──
    // 键由**真实链接输入**推导：每个 .o（含运行时）的内容摘要 + target +
    // toolchain + gc/asan/cc 额外 flags + cimport 链接参数。任一变化键就变。
    // 不从命令行选项名单猜，避免「漏一项 = 静默用错二进制」。
    std::string key;
    const bool cache_on = progcache_enabled() && !p.rebuild && elf_target;
    if (cache_on) {
        std::string extra = pa_format("target={}|toolchain={}|gc={}|asan={}|cc={}|args=",
                                        target_abi().name, toolchain_id(), gc ? 1 : 0,
                                        g_use_asan_runtime ? 1 : 0, cc_extra_flags());
        for (auto& l : p.link_args) extra += l + "\x1f";
        key = progcache_key(obj_paths, extra);
        if (!key.empty() && progcache_fetch(key, output)) {
            if (p.verbose)
                std::fprintf(stderr, "note: program cache hit %s\n", key.c_str());
            return true;
        }
    }
    auto store = [&]() {
        if (cache_on && !key.empty()) progcache_store(key, output);
    };
    if (elf_target && direct_ld_available() && direct_ld_args_ok(p.link_args)) {
        std::string ld_cmd = direct_ld_prefix() + gc_ld + " -o " + shell_quote(output) + objs + " " +
                             direct_ld_tail();
        // R32（启动开销）：**先不带 -lm 试链**。glibc 2.34+ 把常用数学符号
        // （ldexp/frexp/fmod/…）并进了 libc，但 `-lm` 排在 `-lc` 之前会先把它们
        // 解析给 libm，于是每个生成程序都多一个 libm.so NEEDED —— 短命进程
        // 实测多 ~0.05ms 启动（.so 装载 + 重定位 + 页缺）。不带 -lm 能链上的
        // 程序（默认路径上的绝大多数）就少这一个依赖；链不上（老 glibc，或
        // 程序真的用了 math 模块 → 符号只在 libm）再补 -lm 重试一次。
        if (std::system((ld_cmd + " 2>/dev/null").c_str()) == 0) {
            store();
            return true;
        }
        if (std::system((ld_cmd + libm_arg).c_str()) == 0) {
            store();
            return true;
        }
        // ld 直接链接失败（环境差异）：不报错，回退 cc 再试一次。
    }
    std::string cmd = "cc -o " + shell_quote(output) + " -Wl,--eh-frame-hdr" + gc_cc + cc_extra_flags() + objs +
                      libm_arg;
    if (std::system(cmd.c_str()) != 0) {
        report_error(pa_format("link failed\n       command: {}", cmd), "E4005");
        return false;
    }
    store();
    return true;
}

}  // namespace pyadamas
