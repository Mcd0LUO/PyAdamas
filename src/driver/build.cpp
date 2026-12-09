// driver/build.cpp —— 多模块解析、增量缓存、汇编与链接
#include "driver/build.h"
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
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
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


bool parse_unit(ModuleUnit& u) {
    try {
        pyadamas::Lexer lexer(u.source);
        pyadamas::Parser parser(lexer.run());
        u.ast = parser.parse();
        u.mentions_big = parser.mentions_big();
        pyadamas::desugar_lambdas(*u.ast);
        return true;
    } catch (const pyadamas::LexError& e) {
        report(u.path, u.source, e.line, e.col, e.what(), e.code);
    } catch (const pyadamas::ParseError& e) {
        report(u.path, u.source, e.line, e.col, e.what(), e.code);
    }
    return false;
}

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
        std::fprintf(stderr, "%s: error: circular import: %s\n", u.path.c_str(), chain.c_str());
        return false;
    }
    u.state = 1;
    stack.push_back(&u);

    std::vector<ImportReq> reqs;
    std::vector<ImportIssue> issues;
    scan_imports_body(u.ast->body, reqs, issues, unit_package(u));
    if (!issues.empty()) {
        for (auto& i : issues) report(u.path, u.source, i.line, i.col, i.msg);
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
                    report(u.path, u.source, s->line, s->col, err);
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
                report(u.path, u.source, req.line, req.col, src.error());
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

bool assemble_object(const ModuleUnit& u, std::string& err) {
    std::error_code ec;
    std::filesystem::create_directories(u.cache_dir, ec);
    std::string tmp_asm = cache_temp_path(u.asm_path, ".s");
    std::string tmp_obj = cache_temp_path(u.obj_path);
    {
        std::ofstream out(tmp_asm, std::ios::binary);
        if (!out) {
            err = pa_format("cannot write '{}'", u.asm_path);
            return false;
        }
        out << u.asm_text;
        if (!out) {
            out.close();
            std::filesystem::remove(tmp_asm, ec);
            err = pa_format("cannot write '{}'", u.asm_path);
            return false;
        }
    }
    // 汇编走 as_prefix()：配置期拿到 as 路径时直接 exec as（省 gcc 驱动的
    // 一次进程链），否则仍是 "cc -c"。目标 ABI 为 Win64 时生成的是 COFF
    // 汇编，必须交给 gcc 交叉汇编器，不能直调 as。
    const bool elf_target = std::string_view(target_abi().name) == "x86_64-sysv";
    // 带额外 flag（--asan 的 -fsanitize=... 等）时必须继续走 cc：那些不是
    // 汇编器选项，直调 as 会直接失败。
    const char* extra = std::getenv("PYADAMAS_CC_FLAGS");
    const bool plain = (extra == nullptr || *extra == '\0');
    std::string cmd;
    if (elf_target) {
        cmd = pa_format("{} -o {} {}{}", plain ? as_prefix() : "cc -c",
                        shell_quote(tmp_obj), shell_quote(tmp_asm), cc_extra_flags());
    } else {
        // 非 ELF 目标（Win64）：汇编是 COFF 语法，宿主 as 不认识，必须交给
        // 交叉工具链。默认找 x86_64-w64-mingw32-gcc；PYADAMAS_CROSS_CC 可覆盖。
        const char* env = std::getenv("PYADAMAS_CROSS_CC");
#if defined(PYADAMAS_WIN64_CC)
        std::string cross = (env != nullptr && *env != '\0') ? std::string(env)
                                                              : std::string(PYADAMAS_WIN64_CC);
#else
        std::string cross = (env != nullptr && *env != '\0') ? std::string(env)
                                                              : std::string("x86_64-w64-mingw32-gcc");
#endif
        cmd = pa_format("{} -c -o {} {}{}", cross, shell_quote(tmp_obj),
                        shell_quote(tmp_asm), cc_extra_flags());
    }
    if (std::system(cmd.c_str()) != 0) {
        std::filesystem::remove(tmp_obj, ec);
        std::filesystem::remove(tmp_asm, ec);
        err = pa_format("assembler failed (target {}{})", target_abi().name,
                        elf_target ? "" : "; Win64 需要 x86_64-w64-mingw32-gcc（或 PYADAMAS_CROSS_CC）");
        return false;
    }
    std::filesystem::rename(tmp_obj, u.obj_path, ec);
    if (ec) {
        std::filesystem::remove(tmp_obj, ec);
        std::filesystem::remove(tmp_asm, ec);
        err = pa_format("cannot write '{}'", u.obj_path);
        return false;
    }
    std::filesystem::rename(tmp_asm, u.asm_path, ec);
    if (ec) std::filesystem::remove(tmp_asm, ec);
    return true;
}

bool try_cache(Program& p, ModuleUnit& u) {
    if (p.rebuild) return false;
    auto m = read_manifest(u);
    if (!m) return false;
    if (m->source_hash != pyadamas::fnv1a64(u.source)) return false;
    if (m->target != std::string(target_abi().name)) return false;  // 换了目标 ABI
    if (m->module_version != sanitize_symbol(pyadamas::module_version()))
        return false;  // 换了模块版本坐标（符号会变）
    if (m->toolchain != toolchain_id()) return false;  // 换了编译器/运行时
    if (m->opt != p.opt) return false;
    if (m->fast_math != (p.fast_math ? 1 : 0)) return false;
    if (m->zero_cost_exc != (p.zero_cost_exc ? 1 : 0)) return false;
    if (m->ra_opt != (p.ra_opt ? 1 : 0)) return false;
    if (m->vect != (p.vect ? 1 : 0)) return false;
    if (m->vect_fastfloat != (p.vect_fastfloat ? 1 : 0)) return false;
    if (m->avx2 != avx2_emit_tag()) return false;
    if (m->loop_opt != p.loop_opt) return false;
    if (m->inline_opt != (p.inline_opt ? 1 : 0)) return false;
    if (m->borrow_opt != (p.borrow_opt ? 1 : 0)) return false;
    if (m->str_iadd != (p.str_iadd ? 1 : 0)) return false;
    if (m->list_suffix != (p.list_suffix ? 1 : 0)) return false;
    if (m->type_tags != (p.type_tags ? 1 : 0)) return false;
    if (m->dynamic_big != (p.needs_dynamic_big ? 1 : 0)) return false;
    if (m->lang_gaps != (p.lang_gaps ? 1 : 0)) return false;
    if (m->deps.size() != u.deps.size()) return false;
    for (auto& d : u.deps) {
        auto it = m->deps.find(d);
        if (it == m->deps.end()) return false;
        auto unit_it = p.units.find(d);
        if (unit_it == p.units.end() || !unit_it->second->info) return false;
        if (it->second != unit_it->second->info->interface_hash) return false;
    }
    std::error_code ec;
    if (!std::filesystem::is_regular_file(u.obj_path, ec)) return false;
    if (!u.is_entry) {
        auto bytes = read_file(u.iface_path);
        if (!bytes) return false;
        // 0.540：跨模块类引用（tag 29）需要按模块名取别的模块的接口。
        auto iface_loader = [&p](const std::string& name) -> pyadamas::ModuleInfoPtr {
            auto it = p.units.find(name);
            if (it != p.units.end() && it->second && it->second->info) return it->second->info;
            if (auto b = pyadamas::builtin_module(name)) return b;
            return nullptr;
        };
        auto info = pyadamas::decode_module_interface(*bytes, u.path, iface_loader);
        if (!info || (*info)->name != u.name) return false;
        (*info)->interface_hash = pyadamas::hex64(pyadamas::fnv1a64(*bytes));
        u.info = *info;
    }
    u.needs_unknown_index = m->unknown_index;
    p.needs_unknown_index |= u.needs_unknown_index;
    u.uses_c_sym_default = m->c_sym_default;
    p.uses_c_sym_default |= u.uses_c_sym_default;
    u.from_cache = true;
    return true;
}

pyadamas::ModuleInfoPtr program_module(Program& p, const std::string& name) {
    auto unit_info = [&p, &name]() -> pyadamas::ModuleInfoPtr {
        auto it = p.units.find(name);
        return it == p.units.end() ? nullptr : it->second->info;
    };
    // CPython 桥子代理（python.<module>）是开集，不进模块表，按需生成。
    if (name.starts_with("python.")) return builtin_module(name);
    const ModuleEntry* e = find_module_entry(name);
    if (!e) return unit_info();  // 未登记：用户模块 / 包内子模块
    switch (e->kind) {
        case ModuleKind::Native:
            return builtin_module(name);
        case ModuleKind::Python:
            return unit_info();
        case ModuleKind::NativePython: {
            auto base = builtin_module(name);
            if (auto ext = unit_info()) return merge_extension_module(base, ext);
            // 扩展源还没建出接口（理论上不会出现在正常构建序里）：退回原生，
            // 让类型检查按原生接口跑，别静默丢接口。
            return base;
        }
    }
    return unit_info();
}

// ── 并行模块构建（P1-4，PYADAMAS_JOBS>1）────────────────────────────
// build_unit 拆成三段：
//   front ：类型检查 + 模块接口（含 interface_hash 定稿）；
//   emit  ：lower + opt + codegen（生成 u.asm_text）；
//   finish：as 汇编 + 接口/manifest 落盘。
// 并行构建只把 finish 放到 worker 线程（as 是每模块 2–5ms 的进程启动税，
// 在 flat128 上占 --rebuild 的大头），front/emit 严格串行、按 p.order 执行：
//   * TypeChecker 通过 program_module 读依赖模块 info，「接口何时可见」是
//     串行语义的一部分；
//   * lower 会写导入类接口上的 needs_dict（builtin_reflect 等），这是跨模块
//     共享可变状态，串行才能保持与默认路径一致的可见顺序。
// 因此 JOBS>1 与 JOBS=1 的 asm/产物逐字节相同，唯一变化是 as+落盘并发。
// 默认 JOBS=1 时 build_unit() 连续调用 front/emit/finish，行为与拆分前相同。
struct UnitTiming {
    std::chrono::steady_clock::time_point t0{};  // front 开始
    std::chrono::steady_clock::time_point t1{};  // check 结束
    std::chrono::steady_clock::time_point t2{};  // lower 结束
    std::chrono::steady_clock::time_point t3{};  // generate_asm 结束
};
enum class UnitStage { kError, kDone, kEmit };

// 模块缓存 manifest 写入串行化：write_manifest 内部的淘汰记账（.cache_gc
// 读-改-写 + atexit 注册）是进程级共享状态，不是设计成多线程的。
std::mutex g_manifest_mutex;

UnitStage build_unit_front(Program& p, ModuleUnit& u, bool emit_object, bool entry_ir,
                           bool early_iface, std::string* early_iface_bytes, UnitTiming& tm) {
    auto now = [] { return std::chrono::steady_clock::now(); };
    auto t0 = now();
    auto tc = std::make_shared<pyadamas::TypeChecker>(u.path);
    tc->set_module_lookup([&p](const std::string& name) -> pyadamas::ModuleInfoPtr {
        return program_module(p, name);
    });
    tc->set_cinclude_dirs(p.include_dirs);
    // build/run 会把模块编成机器码：模块级未定义名字必须当错误报，
    // 否则降级成初值 0 的全局，运行期静默算错。
    tc->set_strict_module_names(true);
    tc->set_lang_gaps(p.lang_gaps);
    tc->check(*u.ast);
    auto t1 = now();
    tm.t0 = t0;
    tm.t1 = t1;
    if (!tc->diags().empty()) {
        for (auto& d : tc->diags()) report(u.path, u.source, d.line, d.col, d.msg, d.code);
        // --json-diagnostics：stderr 只允许诊断 JSON 行，计数摘要不输出。
        if (!pyadamas::json_diagnostics())
            std::fprintf(stderr, "%zu error%s in %s\n", tc->diags().size(),
                         tc->diags().size() == 1 ? "" : "s", u.path.c_str());
        return UnitStage::kError;
    }
    // 0.868（M1）：静态边界契约（opt-in：PYADAMAS_STRICT_CONTRACT=1）。
    // 0.870：入口模块没有导出面，契约只检查库模块。
    if (!u.is_entry && pyadamas::contract_mode() &&
        !(pyadamas::path_under_stdlib(u.path) &&
          !std::getenv("PYADAMAS_STRICT_CONTRACT_DEPS"))) {
        auto contract_errors = pyadamas::check_module_contract(*tc, u.ast.get());
        if (!contract_errors.empty()) {
            for (const auto& m : contract_errors)
                report(u.path, u.source, 0, 0, m, "E4002");
            if (!pyadamas::json_diagnostics())
                std::fprintf(stderr, "%zu error%s in %s\n", contract_errors.size(),
                             contract_errors.size() == 1 ? "" : "s", u.path.c_str());
            return UnitStage::kError;
        }
    }
    u.tc = tc;

    auto info = std::make_shared<pyadamas::ModuleInfo>();
    info->name = u.name;
    info->version = pyadamas::module_version();
    info->source_path = u.path;
    // 导出类的完整祖先链：本地类按 C3 MRO 拍平，导入类直接沿用接口里
    // 已展开的链。mirror 元数据靠 module/name/qualname 生成。
    auto ancestors_of = [&](const pyadamas::ClassInfo* cls) {
        std::vector<pyadamas::ClassAncestor> out;
        auto add = [&](const pyadamas::ClassAncestor& a) {
            for (auto& e : out)
                if (e.module == a.module && e.name == a.name) return;
            out.push_back(a);
        };
        if (cls->imported()) return cls->ext_ancestors;
        for (const pyadamas::ClassInfo* k : cls->mro) {
            if (!k || k == cls) continue;
            if (k->imported()) {
                add({k->origin_module, k->external_name(), k->origin_qualname});
                for (auto& a : k->ext_ancestors) add(a);
            } else {
                add({u.name, k->name, u.runtime_name + "." + k->name});
            }
        }
        return out;
    };
    if (auto* sc = tc->module_scope()) {
        for (auto& [name, sym] : sc->vars) {
            if (!u.is_entry && sym.ty && sym.ty->kind == pyadamas::TyKind::Class && sym.ty->cls) {
                // 扁平类接口：字段按根→派生顺序拍平，方法按最终槽位覆盖。
                const pyadamas::ClassInfo* cls = sym.ty->cls;
                std::vector<const pyadamas::ClassInfo*> chain;
                for (auto* cp = cls; cp; cp = cp->base) chain.push_back(cp);
                auto flat = std::make_shared<pyadamas::ClassInfo>();
                flat->name = name;
                flat->complete = true;
                flat->has_init = cls->has_init;
                flat->has_field_defaults = cls->has_field_defaults;
                flat->open = cls->is_open();
                // 动态属性槽标记跟着接口走：导入方才能放行 args.x 直读/
                // 直写/getattr（运行期 dict_off 在定义模块的 vtable 上）。
                for (const pyadamas::ClassInfo* k = cls; k; k = k->base)
                    if (k->needs_dict) { flat->needs_dict = true; break; }
                // 异常类标记要跟着接口走，导入方才能放行 except/raise 名字。
                flat->is_exception_class = cls->is_exception_class;
                flat->is_rich_exception = cls->is_rich_exception;
                flat->exc_parent = cls->exc_parent;
                // A8-4：enum 标记与成员表要跟接口走，导入方才能做
                // mod.Color(1) 按值反查 / for m in mod.Color / list / len。
                flat->is_enum = cls->is_enum;
                flat->enum_members = cls->enum_members;
                for (auto it = chain.rbegin(); it != chain.rend(); ++it)
                    for (auto& f : (*it)->fields) flat->fields.push_back(f);
                // __match_args__ 决定位置类模式的字段顺序，要跟着接口走。
                if (const auto* ma = cls->match_args_of())
                    flat->match_args = *ma;
                else
                    flat->match_args = cls->match_args;
                // 完整槽表：按 C3 MRO 收集所有 (name, kind)，同名不同槽
                // 作为 aliases 一起导出；不同名同槽是真正的冲突。
                std::map<std::string, pyadamas::MethodInfo> by_key;
                std::map<std::string, std::vector<int>> key_slots;
                std::map<int, std::string> slot_owner;
                bool conflict = false;
                std::vector<const pyadamas::ClassInfo*> mro;
                for (auto* k : cls->mro) mro.push_back(k);
                if (mro.empty()) mro.push_back(cls);
                // A8-3：类属性（类体里不带动画的赋值）。导入方要能读
                // mod.C.X / c.X，而值真实存放在**定义模块**的隐藏全局里，
                // 所以这里把解析好的符号名一起导出；跨模块只读（writable=0）。
                // 同名方法优先（读路径先查方法表），不导出成类属性。
                for (const pyadamas::ClassInfo* k : mro) {
                    for (auto& ca : k->class_attrs) {
                        if (flat->class_attr(ca.name)) continue;  // 最近声明者胜出
                        bool is_method = false;
                        for (const pyadamas::ClassInfo* mk : mro)
                            if (mk && mk->own_method(ca.name)) { is_method = true; break; }
                        if (is_method) continue;
                        pyadamas::ClassAttrInfo a;
                        a.name = ca.name;
                        a.ty = ca.ty;
                        a.owner = flat.get();
                        a.writable = false;
                        if (!ca.external_symbol.empty()) {
                            // 二段导入（本模块把导入类的接口再导出）：符号已解析。
                            a.external_symbol = ca.external_symbol;
                        } else {
                            std::string decl_mod = k->imported() ? k->origin_module : u.name;
                            std::string decl_cls = k->imported() ? k->external_name() : k->name;
                            a.external_symbol = pyadamas::module_global_symbol(
                                decl_mod,
                                pa_format("__pa_cattr_{}_{}", decl_cls, ca.name));
                        }
                        flat->class_attrs.push_back(std::move(a));
                    }
                }

                for (const pyadamas::ClassInfo* k : mro) {
                    if (!k) continue;
                    for (auto& m : k->methods) {
                        if (!m.call_sig) continue;
                        std::string key = pyadamas::method_slot_key(m.name, m.kind);
                        auto add_slot = [&](int slot) -> bool {
                            auto sit = slot_owner.find(slot);
                            if (sit != slot_owner.end() && sit->second != key) {
                                report(u.path, u.source, 0, 0,
                                       pa_format("method slot {} of '{}' is used by both "
                                                   "'{}' and '{}' (cross-module slot conflict)",
                                                   slot, name, sit->second, key));
                                conflict = true;
                                return false;
                            }
                            slot_owner[slot] = key;
                            auto& v = key_slots[key];
                            if (std::find(v.begin(), v.end(), slot) == v.end()) v.push_back(slot);
                            return true;
                        };
                        if (!add_slot(m.slot)) break;
                        for (int a : m.aliases)
                            if (!add_slot(a)) break;
                        if (conflict) break;
                        if (!by_key.count(key)) by_key[key] = m;
                    }
                    if (conflict) break;
                }
                if (conflict) return UnitStage::kError;
                for (auto& [key, m] : by_key) {
                    pyadamas::MethodInfo nm;
                    nm.name = m.name;
                    nm.kind = m.kind;
                    nm.slot = m.slot;
                    for (int slot : key_slots[key])
                        if (slot != m.slot) nm.aliases.push_back(slot);
                    nm.call_sig = m.call_sig;
                    nm.sig = m.call_sig;
                    // 0.536：装饰过的方法必须把标记带过接口（temp-proj 的 J2：
                    // 跨模块调用被装饰方法会按 vtable 走空槽 → 段错误）。
                    nm.decorated = m.decorated;
                    flat->methods.push_back(std::move(nm));
                }
                // 属性描述符按方法索引重建，导入方才能识别 @property。
                for (size_t mi = 0; mi < flat->methods.size(); ++mi) {
                    pyadamas::MethodInfo& m = flat->methods[mi];
                    if (!m.is_accessor()) continue;
                    auto& pi = flat->properties[m.name];
                    pi.owner = flat.get();
                    switch (m.kind) {
                        case pyadamas::MethodKind::PropertyGetter:
                            pi.getter = static_cast<int>(mi);
                            break;
                        case pyadamas::MethodKind::PropertySetter:
                            pi.setter = static_cast<int>(mi);
                            break;
                        case pyadamas::MethodKind::PropertyDeleter:
                            pi.deleter = static_cast<int>(mi);
                            break;
                        default: break;
                    }
                }
                flat->origin_module = cls->imported() ? cls->origin_module : u.name;
                flat->origin_qualname =
                    cls->imported() ? cls->origin_qualname : u.runtime_name + "." + name;
                flat->ext_ancestors = ancestors_of(cls);
                pyadamas::ImportedClass ic;
                ic.cls = flat;
                ic.ctor_symbol = pyadamas::module_class_new_symbol(
                    flat->origin_module, cls->imported() ? cls->external_name() : name);
                ic.module = flat->origin_module;
                ic.qualname = flat->origin_qualname;
                if (auto* im = flat->method("__init__"); im && im->call_sig)
                    ic.ctor_sig = im->call_sig;
                if (!ic.ctor_sig) ic.ctor_sig = std::make_shared<pyadamas::FuncInfo>();
                info->classes[name] = std::move(ic);
                continue;
            }
            info->globals[name] = sym.ty;
        }
    }
    // 0.543：导出用户 struct（.cpya 的 c_struct 不导出，布局由 C 头决定）。
    // **拷贝**一份：导入方的 Type::st 指向 ModuleInfo 持有的对象，不借用定义模块 TypeChecker 的所有权。
    for (auto& [sname, sp] : tc->local_structs())
        if (sp && !sp->c_struct) info->structs[sname] = std::make_shared<pyadamas::StructInfo>(*sp);
    info->globals["__name__"] = pyadamas::t_str();
    info->globals["__file__"] = pyadamas::t_str();
    // 新构建的模块也走一遍接口编解码：导出签名里的类类型必须指向扁平
    // ClassInfo（带 origin_module），不能泄漏本模块内部的 ClassInfo 指针。
    if (!u.is_entry) {
        auto bytes = pyadamas::encode_module_interface(*info);
        if (!bytes) {
            report(u.path, u.source, 0, 0,
                   pa_format("cannot encode module interface: {}", bytes.error()));
            return UnitStage::kError;
        }
        auto iface_loader = [&p](const std::string& name) -> pyadamas::ModuleInfoPtr {
            auto it = p.units.find(name);
            if (it != p.units.end() && it->second && it->second->info) return it->second->info;
            if (auto b = pyadamas::builtin_module(name)) return b;
            return nullptr;
        };
        auto norm = pyadamas::decode_module_interface(*bytes, u.path, iface_loader);
        if (!norm) {
            report(u.path, u.source, 0, 0,
                   pa_format("cannot decode module interface: {}", norm.error()));
            return UnitStage::kError;
        }
        (*norm)->interface_hash = pyadamas::hex64(pyadamas::fnv1a64(*bytes));
        info = *norm;
    }
    u.info = info;

    // 并行前段：接口二进制与 interface_hash 在此定稿。依赖方的 try_cache /
    // manifest 在前段就要读到它（串行路径里它们在后段的 asm 之后才设置，
    // 但前段串行执行时不会被任何模块读到 —— 见 prepare_program 的说明）。
    if (early_iface && !u.is_entry) {
        auto bytes = pyadamas::encode_module_interface(*info);
        if (!bytes) {
            report(u.path, u.source, 0, 0,
                   pa_format("cannot export module interface: {}", bytes.error()));
            return UnitStage::kError;
        }
        info->interface_hash = pyadamas::hex64(pyadamas::fnv1a64(*bytes));
        *early_iface_bytes = std::move(*bytes);
    }
    if (!emit_object && !entry_ir) return UnitStage::kDone;
    if (entry_ir && !u.is_entry) return UnitStage::kDone;
    return UnitStage::kEmit;
}

// 后端阶段 1（emit）：lower + opt + codegen，产出 u.asm_text。
// 串行执行（并行模式下同样在前段串行跑）：lower 会写导入类接口上的
// needs_dict（builtin_reflect / expr_assign 等），这是跨模块共享可变状态，
// 串行才能与默认路径的可见顺序一致。
bool build_unit_emit(Program& p, ModuleUnit& u, bool emit_object, bool entry_ir,
                     UnitTiming& tm) {
    auto now = [] { return std::chrono::steady_clock::now(); };
    const bool timing = std::getenv("PYADAMAS_TIMING") != nullptr;
    const auto t0 = tm.t0;
    const auto t1 = tm.t1;

    pyadamas::LowerOptions opt;
    opt.module_symbol = u.name;
    opt.runtime_name = u.runtime_name;
    opt.source_path = u.path;
    opt.is_entry = u.is_entry;
    opt.opt_level = p.opt;
    opt.loop_opt = p.loop_opt;
    opt.inline_opt = p.inline_opt;
    opt.borrow_opt = p.borrow_opt;
    opt.str_iadd = p.str_iadd;
    opt.list_suffix = p.list_suffix;
    opt.type_tags = p.type_tags;
    opt.needs_dynamic_big = p.needs_dynamic_big;
    opt.lang_gaps = p.lang_gaps;
    opt.fast_math = p.fast_math;
    opt.zero_cost_exc = p.zero_cost_exc;
    opt.module_lookup = [&p](const std::string& name) -> pyadamas::ModuleInfoPtr {
        return program_module(p, name);
    };
    auto lr = pyadamas::lower_module(*u.ast, *u.tc, u.path, opt);
    const auto t2 = now();
    if (!lr.errors.empty()) {
        for (auto& e : lr.errors) report(u.path, u.source, e.line, e.col, e.msg, e.code);
        if (!pyadamas::json_diagnostics())
            pyadamas::diag_write(pa_format("{} error{} in code generation ({})\n",
                                           lr.errors.size(),
                                           lr.errors.size() == 1 ? "" : "s", u.path));
        return false;
    }
    u.needs_unknown_index = pyadamas::ir_module_needs_unknown_index(lr.mod);
    // A/B 诊断：强制保留存活堆索引（对照「关闭」带来的收益）。
    if (std::getenv("PYADAMAS_FORCE_UNKNOWN_INDEX")) u.needs_unknown_index = true;
    p.needs_unknown_index |= u.needs_unknown_index;
    u.uses_c_sym_default = pyadamas::ir_module_uses_c_sym_default(lr.mod);
    p.uses_c_sym_default |= u.uses_c_sym_default;
    if (entry_ir) {
        u.ir = std::move(lr.mod);
        if (timing) {
            auto ms = [](auto a, auto b) {
                return std::chrono::duration<double, std::milli>(b - a).count();
            };
            std::fprintf(stderr, "[timing] %s check=%.1f lower=%.1f ms\n", u.name.c_str(),
                         ms(t0, t1), ms(t1, t2));
        }
        return true;
    }
    if (!emit_object) return true;

    // 方案 C：编译器能证明本模块不做「反查这个字是不是堆对象」时，索引
    // 维护是纯开销，关掉它（实测 bench_rc_gen 省 22ms）。
    // 方案 C：独立于 needs_unknown_index 判断。
    //
    // needs_unknown_index 回答「索引要不要建」，而这里回答「建了有没有人查」。
    // 一个模块可能既需要索引（有裸 unknown 槽）又从不查询（那些 unknown 只在
    // 容器里流转）—— 此时维护索引纯属浪费。实测 bench_rc_gen 属于这种：
    // needs=1，但关闭索引维护后输出完全正确、快 22ms。
    bool skip_idx = u.is_entry && pyadamas::ir_module_can_skip_index_maint(lr.mod);
    u.asm_text = pyadamas::generate_asm(lr.mod, u.is_entry && !p.needs_unknown_index,
                                        p.zero_cost_exc, skip_idx,
                                        p.ra_opt, p.inline_opt,
                                        p.type_tags, p.vect, p.needs_dynamic_big,
                                        p.vect_fastfloat);
    tm.t2 = t2;
    tm.t3 = now();
    return true;
}

// 后端阶段 2（finish）：as 汇编 + 接口/manifest 落盘。
// 并行模式下由 worker 线程执行：只碰本模块的文件（路径互不相同）、进程级
// 原子的临时文件名，以及需要互斥的 manifest 缓存记账；不写 Program。
bool build_unit_finish(Program& p, ModuleUnit& u, bool early_iface,
                       const std::string* early_iface_bytes, const UnitTiming& tm,
                       bool parallel) {
    const bool timing = std::getenv("PYADAMAS_TIMING") != nullptr;
    std::string err;
    if (!assemble_object(u, err)) {
        pyadamas::diag_write(pa_format("{}: error: {}\n", u.path, err));
        return false;
    }
    const auto t4 = std::chrono::steady_clock::now();
    if (timing) {
        auto ms = [](auto a, auto b) {
            return std::chrono::duration<double, std::milli>(b - a).count();
        };
        std::fprintf(stderr, "[timing] %s check=%.1f lower=%.1f asm=%.1f cc=%.1f ms\n",
                     u.name.c_str(), ms(tm.t0, tm.t1), ms(tm.t1, tm.t2), ms(tm.t2, tm.t3),
                     ms(tm.t3, t4));
    }
    if (!u.is_entry) {
        std::string encoded;
        const std::string* bytes = nullptr;
        if (early_iface && early_iface_bytes != nullptr) {
            // 前段已经编码并算好 interface_hash：写出同一份字节（与串行路径
            // 里「asm 之后重新编码」得到的字节相同 —— 都是 *u.info 的编码）。
            bytes = early_iface_bytes;
        } else {
            auto enc = pyadamas::encode_module_interface(*u.info);
            if (!enc) {
                report(u.path, u.source, 1, 1,
                       pa_format("cannot export module interface: {}", enc.error()));
                return false;
            }
            u.info->interface_hash = pyadamas::hex64(pyadamas::fnv1a64(*enc));
            encoded = std::move(*enc);
            bytes = &encoded;
        }
        std::error_code ec;
        std::filesystem::create_directories(u.cache_dir, ec);
        if (!write_atomic(u.iface_path, *bytes)) {
            report(u.path, u.source, 1, 1, "cannot write module interface");
            return false;
        }
    }
    if (parallel) {
        std::lock_guard<std::mutex> lock(g_manifest_mutex);
        write_manifest(p, u);
    } else {
        write_manifest(p, u);
    }
    return true;
}

// 默认（串行）路径：三段紧邻执行，行为与拆分前等价。
bool build_unit(Program& p, ModuleUnit& u, bool emit_object, bool entry_ir) {
    UnitTiming tm;
    std::string iface_bytes;
    auto stage = build_unit_front(p, u, emit_object, entry_ir, false, &iface_bytes, tm);
    if (stage == UnitStage::kError) return false;
    if (stage == UnitStage::kDone) return true;
    if (!build_unit_emit(p, u, emit_object, entry_ir, tm)) return false;
    if (entry_ir || !emit_object) return true;
    return build_unit_finish(p, u, false, nullptr, tm, false);
}

// PYADAMAS_JOBS：0/1/未设 → 串行（默认，与原行为逐字节一致）；上限 8。
int env_parallel_jobs() {
    const char* v = std::getenv("PYADAMAS_JOBS");
    if (v == nullptr || *v == '\0') return 1;
    char* end = nullptr;
    const long n = std::strtol(v, &end, 10);
    if (end == v || n <= 1) return 1;
    return static_cast<int>(std::min<long>(n, 8));
}

// 并行构建（P1-4，安全子集）：front/emit 严格串行，只有 finish（as + 落盘）
// 并行 —— as 是每模块一次 ~2–5ms 的外部进程，flat128 上占 --rebuild 大头，
// 而它只读本模块的 asm_text/路径，不碰任何跨模块共享状态。
//   * 生成物（mod.s/mod.o/接口）与串行路径逐字节相同（同一份汇编、同一条
//     as 命令），JOBS 只改 as 的并发度；
//   * 缓存写仍是原有原子写 + flock；manifest 的进程级淘汰记账加互斥；
//   * worker 的诊断按 p.order 缓冲、join 后顺序输出；失败时干净 join。
bool build_parallel(Program& p, int jobs) {
    std::vector<ModuleUnit*> tasks;  // 需要 finish 的模块（与 p.order 同序）
    std::vector<UnitTiming> timings;
    std::vector<std::string> iface_bytes;
    tasks.reserve(p.order.size());
    timings.reserve(p.order.size());
    iface_bytes.reserve(p.order.size());

    // 阶段 1：串行（try_cache + front + emit），顺序与默认路径完全相同。
    for (auto* u : p.order) {
        if (try_cache(p, *u)) {
            if (p.verbose)
                std::fprintf(stderr, "note: cached module %s\n", u->name.c_str());
            continue;
        }
        if (p.verbose) std::fprintf(stderr, "note: building module %s\n", u->name.c_str());
        UnitTiming tm;
        std::string bytes;
        const auto stage = build_unit_front(p, *u, true, false, true, &bytes, tm);
        if (stage == UnitStage::kError) return false;
        if (stage != UnitStage::kEmit) continue;  // emit_object=true 时不会发生
        if (!build_unit_emit(p, *u, true, false, tm)) return false;
        tasks.push_back(u);
        timings.push_back(tm);
        iface_bytes.push_back(std::move(bytes));
    }
    if (tasks.empty()) return true;

    // 阶段 2：并行 as + 落盘（所有模块一视同仁：asm 已在串行阶段定型）。
    const size_t count = tasks.size();
    std::vector<std::string> diag(count);
    std::vector<char> ok(count, 1);
    std::atomic<size_t> next{0};
    std::atomic<bool> failed{false};
    const int nthreads = static_cast<int>(std::min<size_t>(static_cast<size_t>(jobs), count));
    std::vector<std::thread> workers;
    workers.reserve(static_cast<size_t>(nthreads));
    for (int t = 0; t < nthreads; ++t) {
        workers.emplace_back([&] {
            for (;;) {
                const size_t i = next.fetch_add(1, std::memory_order_relaxed);
                if (i >= count || failed.load(std::memory_order_relaxed)) break;
                pyadamas::diag_capture_begin(&diag[i]);
                const bool good = build_unit_finish(p, *tasks[i], true, &iface_bytes[i],
                                                    timings[i], true);
                pyadamas::diag_capture_end();
                if (good) continue;
                ok[i] = 0;
                failed.store(true, std::memory_order_relaxed);
            }
        });
    }
    for (auto& th : workers) th.join();  // 失败也先 join 全部 worker，干净退出
    bool any_failed = false;
    for (size_t i = 0; i < count; ++i) {
        if (!diag[i].empty()) pyadamas::diag_write(diag[i]);
        if (ok[i] == 0) any_failed = true;
    }
    return !any_failed;
}

}  // namespace

// 给 progcache.cpp 的导出壳：cache_root() 在匿名命名空间里，外部链接不到。
std::string prog_cache_root() { return cache_root(); }

bool load_program(const std::string& entry_path, const std::vector<std::string>& include_dirs,
                  Program& p) {
    if (!validate_module_table()) return false;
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
        std::fprintf(stderr, "error: %s\n", src.error().c_str());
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
    return true;
}

bool prepare_program(Program& p, bool emit_objects, bool entry_ir) {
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
    if (p.needs_dynamic_big) p.needs_unknown_index = true;
    // P1-4：多模块构建并行（默认关）。只在产对象的 build/run 路径生效；
    // 实现是安全子集（front/emit 串行，仅 as+落盘并行），见 build_parallel。
    const int jobs = env_parallel_jobs();
    if (jobs > 1 && emit_objects && !entry_ir && p.order.size() > 1)
        return build_parallel(p, jobs);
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
            std::fprintf(stderr,
                         "error: PYADAMAS_CANARY/PYADAMAS_GUARD 需要分配器调试版运行时\n"
                         "       （%s 不存在；先重新构建，或取消该环境变量）\n",
                         PYADAMAS_RT_DEBUG_OBJ);
            return false;
        }
        dbg_rt = true;
    }
    const std::string rt_obj = g_use_asan_runtime
                                  ? PYADAMAS_RT_ASAN_OBJ
                                  : (dbg_rt ? PYADAMAS_RT_DEBUG_OBJ : PYADAMAS_RT_OBJ);
    obj_paths.push_back(rt_obj);
    std::string objs;
    for (const auto& o : obj_paths) objs += " " + shell_quote(o);
    // -ldl：rt_cffi 的 dlopen/dlsym（glibc 2.34+ 已并入 libc，-ldl 是空壳，
    // 旧 glibc 仍需要）。Win64 目前只做交叉汇编验证，不走这条链接路径。
    objs += " -lm -ldl";
    for (auto& l : p.link_args) objs += " " + shell_quote(l);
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
        if (std::system(ld_cmd.c_str()) == 0) {
            store();
            return true;
        }
        // ld 直接链接失败（环境差异）：不报错，回退 cc 再试一次。
    }
    std::string cmd = "cc -o " + shell_quote(output) + " -Wl,--eh-frame-hdr" + gc_cc + cc_extra_flags() + objs;
    if (std::system(cmd.c_str()) != 0) {
        std::fprintf(stderr, "error: link failed\n       command: %s\n", cmd.c_str());
        return false;
    }
    store();
    return true;
}

}  // namespace pyadamas
