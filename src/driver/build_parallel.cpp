// driver/build.cpp —— 多模块解析、增量缓存、汇编与链接
#include "driver/build.h"
#include "driver/build_units.h"  // front 阶段（P1-C2 从本文件拆出）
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

#include "driver/build_parallel.h"

namespace pyadamas {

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
    // 单调 OR（只 false→true，无回退），用 store 即可；原子只为并发写有定义。
    if (u.needs_unknown_index) p.needs_unknown_index.store(true, std::memory_order_relaxed);
    u.uses_c_sym_default = m->c_sym_default;
    if (u.uses_c_sym_default) p.uses_c_sym_default.store(true, std::memory_order_relaxed);
    u.from_cache = true;
    return true;
}


// ── 并行模块构建（PYADAMAS_JOBS>1）──────────────────────────────────
// build_unit 拆成三段：front（类型检查+模块接口）/ emit（lower+opt+codegen）/
// finish（as + 接口/manifest 落盘）。
//   * PYADAMAS_JOBS（默认）：只把 finish 放 worker（as 是每模块 2–5ms 的进程
//     启动税）；front/emit 严格串行、按 p.order：接口何时可见、lower 写导入类
//     needs_dict 的可见顺序都是串行语义的一部分。
//   * PYADAMAS_JOBS_EMIT=1：把「无 import 的自包含模块」整段放 worker —— 它们
//     不读别人的接口、不写导入类接口，彼此没有可见性依赖（见 build_parallel）。
//   * PYADAMAS_JOBS_EMIT=2：P2-C1 S1 / P4-S1p 流水 —— front 仍按 p.order 串行，
//     随后冻结 ClassInfo::needs_dict，lower → codegen/as 按模块流水（一个模块
//     lower 完立刻投 codegen/as，不等其它模块），见 build_parallel_emit2。
//   * PYADAMAS_JOBS_CODEGEN=1：两阶段流水 —— lower 仍按 p.order 串行，已 lower
//     完的模块把 codegen+as 丢给 worker，与后续模块的 lower 重叠（见
//     build_parallel_codegen）。
// 所有模式生成物都与 JOBS=1 逐字节相同（同一份 IR/asm/as 命令/接口字节）；
// 失败都先 join 全部 worker 再返回。JOBS=1 时三段紧邻执行，行为同拆分前。

// 模块缓存 manifest 写入串行化：write_manifest 内部的淘汰记账（.cache_gc
// 读-改-写 + atexit 注册）是进程级共享状态，不是设计成多线程的。
std::mutex g_manifest_mutex;


// ── emit 段（lower + codegen）────────────────────────────────────────
// 拆成两半是为了 PYADAMAS_JOBS_EMIT：lower 有跨模块共享可变状态，codegen 没有。
//   * lower：会写导入类接口上的 needs_dict（builtin_reflect / expr_assign），
//     后续模块的 typecheck/lower 能看到这次写；可见顺序是串行语义的一部分，
//     所以 lower 必须串行、按 p.order（与默认路径的可见顺序一致）。
//   * codegen：只读本模块 IR + 只读整程序选项，不碰跨模块可变状态，可以在
//     worker 上并行。入口读 needs_unknown_index，调用方保证它在所有 lower
//     完成后才跑（入口在 p.order 末位）。
bool build_unit_lower(Program& p, ModuleUnit& u, bool entry_ir, UnitTiming& tm) {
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
    if (u.needs_unknown_index) p.needs_unknown_index.store(true, std::memory_order_relaxed);
    u.uses_c_sym_default = pyadamas::ir_module_uses_c_sym_default(lr.mod);
    if (u.uses_c_sym_default) p.uses_c_sym_default.store(true, std::memory_order_relaxed);
    u.ir = std::move(lr.mod);
    tm.t2 = t2;
    if (entry_ir && timing) {
        auto ms = [](auto a, auto b) {
            return std::chrono::duration<double, std::milli>(b - a).count();
        };
        std::fprintf(stderr, "[timing] %s check=%.1f lower=%.1f ms\n", u.name.c_str(),
                     ms(t0, t1), ms(t1, t2));
    }
    return true;
}

// 方案 C：编译器能证明本模块不做「反查这个字是不是堆对象」时，索引维护是纯
// 开销（实测 bench_rc_gen 省 22ms）。needs_unknown_index 回答「索引要不要建」，
// 这里回答「建了有没有人查」：模块可能既需要索引（有裸 unknown 槽）又从不查询
//（那些 unknown 只在容器里流转）—— 此时维护索引纯属浪费。
bool build_unit_codegen(const Program& p, ModuleUnit& u, UnitTiming& tm) {
    const bool skip_idx = u.is_entry && pyadamas::ir_module_can_skip_index_maint(*u.ir);
    u.asm_text = pyadamas::generate_asm(*u.ir, u.is_entry && !p.needs_unknown_index,
                                        p.zero_cost_exc, skip_idx, p.ra_opt, p.inline_opt,
                                        p.type_tags, p.vect, p.needs_dynamic_big,
                                        p.vect_fastfloat);
    tm.t3 = std::chrono::steady_clock::now();
    return true;
}

// 默认（串行）路径：lower 与 codegen 紧邻执行，行为与拆分前等价。
bool build_unit_emit(Program& p, ModuleUnit& u, bool emit_object, bool entry_ir,
                     UnitTiming& tm) {
    if (!build_unit_lower(p, u, entry_ir, tm)) return false;
    if (entry_ir) return true;  // IR 留给调用方（pyadamas ir）
    if (!emit_object) {
        u.ir.reset();
        return true;
    }
    build_unit_codegen(p, u, tm);
    u.ir.reset();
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
        report_file_error(u.path, err, "E4005");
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
                       pa_format("cannot export module interface: {}", enc.error()), "E4004");
                return false;
            }
            u.info->interface_hash = pyadamas::hex64(pyadamas::fnv1a64(*enc));
            encoded = std::move(*enc);
            bytes = &encoded;
        }
        std::error_code ec;
        std::filesystem::create_directories(u.cache_dir, ec);
        if (!write_atomic(u.iface_path, *bytes)) {
            report(u.path, u.source, 1, 1, "cannot write module interface", "E4004");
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
// PYADAMAS_JOBS_EMIT（默认 0）：仅当 JOBS>1 时生效，见下方三个并行实现。
int env_parallel_jobs() {
    const char* v = std::getenv("PYADAMAS_JOBS");
    if (v == nullptr || *v == '\0') return 1;
    char* end = nullptr;
    const long n = std::strtol(v, &end, 10);
    if (end == v || n <= 1) return 1;
    return static_cast<int>(std::min<long>(n, 8));
}

// PYADAMAS_JOBS_EMIT（实验，默认 0）：只在 PYADAMAS_JOBS>1 时生效；语义见
// driver/build_mode.h（0 关 / 1 自包含模块整段并行 / 2 S1 流水 / 3 S2 合并）。
int env_emit_mode() {
    return emit_parallel_mode();
}

// PYADAMAS_JOBS_CODEGEN（实验，默认 0）：只在 PYADAMAS_JOBS>1 时生效。=1 时走
// 「lower 主线程串行 + codegen/as worker 并行」的两阶段流水，见
// build_parallel_codegen。只改调度，不改生成物。
bool env_codegen_parallel() {
    const char* v = std::getenv("PYADAMAS_JOBS_CODEGEN");
    return v != nullptr && *v != '\0' && *v != '0';
}

// 并行构建（P1-4 / P1-C2）：
//   * PYADAMAS_JOBS_EMIT=1：自包含模块（无 import、无 deps）整段并行 —— 它们不读
//     别人的接口、不写导入类接口，彼此没有可见性依赖；front/lower/codegen/as+
//     落盘都可上 worker（flat128 的主要收益）。
//   * 其余模块仍按 p.order 串行 front+lower+codegen（ClassInfo 可见性，见
//     build_unit_lower），只把 finish（as + 落盘）放 worker（P1-4 安全子集）。
// 生成物与串行路径逐字节相同（同一份汇编、同一条 as 命令）；worker 诊断按
// p.order 缓冲、join 后顺序输出；失败干净 join。
bool build_parallel(Program& p, int jobs, bool emit_parallel) {
    const size_t n = p.order.size();
    std::vector<size_t> ready;  // 阶段 0 候选（p.order 下标，顺序一致）
    std::vector<char> done(n, 0);
    if (emit_parallel)
        for (size_t i = 0; i < n; ++i)
            if (!p.order[i]->is_entry && !p.order[i]->has_imports && p.order[i]->deps.empty())
                ready.push_back(i);

    // 阶段 0a：串行 try_cache；miss 的进 0b 整段并行。
    std::vector<size_t> miss;
    for (size_t i : ready) {
        ModuleUnit* u = p.order[i];
        if (try_cache(p, *u)) {
            if (p.verbose) std::fprintf(stderr, "note: cached module %s\n", u->name.c_str());
            done[i] = 1;
        } else {
            if (p.verbose) std::fprintf(stderr, "note: building module %s\n", u->name.c_str());
            miss.push_back(i);
        }
    }
    // 阶段 0b：自包含模块整段并行（front+lower+codegen+finish）。这些模块互相
    // 不共享可变状态，故整段可并行；接口在 front 里定稿，供后面串行的依赖方读。
    if (!miss.empty()) {
        std::vector<char> ok(n, 1);
        std::vector<std::string> diag(n);
        std::atomic<size_t> next{0};
        std::atomic<bool> failed{false};
        const int nthreads =
            static_cast<int>(std::min<size_t>(static_cast<size_t>(jobs), miss.size()));
        std::vector<std::thread> workers;
        workers.reserve(static_cast<size_t>(nthreads));
        for (int t = 0; t < nthreads; ++t) {
            workers.emplace_back([&] {
                for (;;) {
                    const size_t k = next.fetch_add(1, std::memory_order_relaxed);
                    if (k >= miss.size() || failed.load(std::memory_order_relaxed)) break;
                    const size_t i = miss[k];
                    ModuleUnit& u = *p.order[i];
                    UnitTiming tm;
                    std::string bytes;
                    pyadamas::diag_capture_begin(&diag[i]);
                    const UnitStage stage = build_unit_front(p, u, true, false, true, &bytes, tm);
                    bool good = stage != UnitStage::kError;
                    if (good && stage == UnitStage::kEmit) {
                        good = build_unit_lower(p, u, false, tm) && build_unit_codegen(p, u, tm);
                        u.ir.reset();
                        good = good && build_unit_finish(p, u, true, &bytes, tm, true);
                    }
                    pyadamas::diag_capture_end();
                    if (good) continue;
                    ok[i] = 0;
                    failed.store(true, std::memory_order_relaxed);
                }
            });
        }
        for (auto& th : workers) th.join();
        bool any_failed = false;
        for (size_t i : ready) {
            if (!diag[i].empty()) pyadamas::diag_write(diag[i]);
            if (ok[i] == 0) any_failed = true;
            done[i] = 1;
        }
        if (any_failed) return false;
    }

    // 阶段 1：其余模块串行（try_cache + front + emit），顺序与默认路径完全相同。
    std::vector<ModuleUnit*> tasks;  // 需要 finish 的模块（与 p.order 同序）
    std::vector<UnitTiming> timings;
    std::vector<std::string> iface_bytes;
    tasks.reserve(n);
    timings.reserve(n);
    iface_bytes.reserve(n);
    for (size_t i = 0; i < n; ++i) {
        if (done[i]) continue;
        ModuleUnit* u = p.order[i];
        if (try_cache(p, *u)) {
            if (p.verbose) std::fprintf(stderr, "note: cached module %s\n", u->name.c_str());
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

// ── P2-S2（PYADAMAS_JOBS_EMIT=3）：方案 A 第一版 ────────────────────
// 串行默认路径里 ClassInfo::needs_dict 是跨模块共享可变状态：定义模块的布局
// （lower 的 collect_classes）只能看到它自己 front/lower 之前的写，导入方 front
// 的写永远回传不到定义模块 → 跨模块 setattr 运行期 panic（设计 §2c）。本模式
// 把流水线改成：所有模块 front（收集 (定义模块, 类名) 需求）→ 一次全局单调
// 合并（回传定义模块本地 ClassInfo + 所有导出的 flat 记录）→ 所有 lower/codegen
// → finish。front/lower 仍按 p.order 串行，无并行调度，因此同一输入两次运行
// 逐字节一致。与默认串行的差异只出现在「导入方 front 对 needs_dict 的写会改变
// 定义模块布局」的顺序敏感程序上（设计允许：更好但不相同）。
// 本版 lower 的写点仍保持串行可见性（lower 未并行化），其需求只记录不合并。
bool build_parallel_merge(Program& p) {
    const size_t n = p.order.size();
    std::vector<UnitTiming> tms(n);
    // 1) front：串行 p.order；导入类的写额外记进本模块需求集。
    for (size_t i = 0; i < n; ++i) {
        ModuleUnit& u = *p.order[i];
        dict_demand::install(&u.front_dict_demands);
        const UnitStage stage = build_unit_front(p, u, true, false, false, nullptr, tms[i]);
        dict_demand::install(nullptr);
        if (stage == UnitStage::kError) return false;
    }
    // 2) 一次全局单调合并（方案 A 的最小不动点求值）。
    if (!merge_dict_demands(p)) return false;
    // 3) lower + codegen：串行 p.order，needs_dict 此后只读（lower 写仅记录）。
    for (size_t i = 0; i < n; ++i) {
        ModuleUnit& u = *p.order[i];
        dict_demand::install(&u.lower_dict_demands);
        const bool ok = build_unit_lower(p, u, false, tms[i]);
        dict_demand::install(nullptr);
        if (!ok) return false;
        build_unit_codegen(p, u, tms[i]);
        u.ir.reset();
    }
    // lower 阶段对导入类 flat 记录的写只记录不合并（定义模块 layout 已定型）：
    // 本版不改产物可见性，但把规模报出来，供两轮 front 的后续版本对照。
    size_t lower_demands = 0;
    for (ModuleUnit* u : p.order) lower_demands += u->lower_dict_demands.size();
    if (p.verbose)
        std::fprintf(stderr, "note: dict merge: %zu lower demands deferred\n", lower_demands);
    // 4) finish：串行 as + 接口/manifest 落盘。接口在合并后的 info 上重新编码。
    for (size_t i = 0; i < n; ++i)
        if (!build_unit_finish(p, *p.order[i], false, nullptr, tms[i], false)) return false;
    return true;
}

// P2-B1：模块级 codegen 并行 —— 「lower 主线程串行 + codegen/as worker」两阶段流水。
//
//   主线程（阶段 1）：按 p.order 逐个 try_cache → front → lower。可见顺序与串行
//                     路径完全一致：lower 仍可能写导入类接口上的 needs_dict，后续
//                     模块的 front/lower 必须看到它（串行语义的一部分）。
//   worker（阶段 2）：已 lower 完的模块 = codegen（只读本模块 IR + 只读 Program
//                     选项 + thread_local 缓存）+ as + 接口落盘。worker 不写
//                     Program、不写 manifest。入口模块的 codegen 读
//                     p.needs_unknown_index；入口在 p.order 末位（依赖后序），
//                     被投递时所有 lower 已完成。
//   join 后（阶段 3）：主线程按 p.order 输出缓冲诊断、写 manifest（write_manifest
//                     的淘汰记账是进程级共享状态，必须串行）。
//
// 生成物与 JOBS=1 / JOBS=8 逐字节相同：同一份 IR、同一份 asm、同一条 as 命令、
// 同一份接口字节（front 里 early_iface 定稿）。在飞任务数有界（jobs*2），避免
// 整个程序的 IR 同时驻留。
bool build_parallel_codegen(Program& p, int jobs) {
    const size_t n = p.order.size();
    const bool timing = std::getenv("PYADAMAS_TIMING") != nullptr;
    struct Task {
        ModuleUnit* unit = nullptr;
        UnitTiming tm;
        std::chrono::steady_clock::time_point t_as{};  // as 结束（PYADAMAS_TIMING）
        std::string iface_bytes;                       // front 定稿的接口字节
        std::string diag;                              // worker 诊断缓冲
        bool ok = true;
    };
    std::vector<Task> tasks(n);

    // worker 池 + 有界任务队列。
    std::mutex mtx;
    std::condition_variable work_cv;  // 有新任务 / 主线程停止投递
    std::condition_variable slot_cv;  // 在飞任务完成（腾出名额）
    std::vector<size_t> queue;        // 待取走的任务（p.order 下标）
    size_t qhead = 0;
    size_t in_flight = 0;
    bool dispatch_done = false;
    std::atomic<bool> failed{false};
    const size_t max_outstanding = static_cast<size_t>(jobs) * 2;

    auto worker = [&] {
        for (;;) {
            size_t idx = 0;
            {
                std::unique_lock<std::mutex> lk(mtx);
                work_cv.wait(lk, [&] { return qhead < queue.size() || dispatch_done; });
                if (qhead >= queue.size()) return;  // 队列排空且不再投递
                idx = queue[qhead++];
                ++in_flight;
            }
            Task& t = tasks[idx];
            ModuleUnit& u = *t.unit;
            pyadamas::diag_capture_begin(&t.diag);
            bool good = true;
            try {
                good = build_unit_codegen(p, u, t.tm);
                if (good) {
                    u.ir.reset();  // IR 生命周期止于 codegen
                    std::string err;
                    if (!assemble_object(u, err)) {
                        report_file_error(u.path, err, "E4005");
                        good = false;
                    } else {
                        t.t_as = std::chrono::steady_clock::now();
                        if (!u.is_entry) {
                            std::error_code ec;
                            std::filesystem::create_directories(u.cache_dir, ec);
                            if (!write_atomic(u.iface_path, t.iface_bytes)) {
                                report(u.path, u.source, 1, 1,
                                       "cannot write module interface", "E4004");
                                good = false;
                            }
                        }
                    }
                }
            } catch (const std::exception& e) {
                // 串行路径里这类异常由 main 统一转成 E5001；worker 里必须自己接住，
                // 否则 std::terminate。
                report_internal_error(u.path, e.what());
                good = false;
            } catch (...) {
                report_internal_error(u.path, "unknown exception in codegen worker");
                good = false;
            }
            pyadamas::diag_capture_end();
            {
                std::lock_guard<std::mutex> lk(mtx);
                t.ok = good;
                --in_flight;
            }
            if (!good) failed.store(true, std::memory_order_relaxed);
            slot_cv.notify_one();
        }
    };

    const int nthreads = static_cast<int>(std::min<size_t>(static_cast<size_t>(jobs), n));
    std::vector<std::thread> workers;
    workers.reserve(static_cast<size_t>(nthreads));
    for (int t = 0; t < nthreads; ++t) workers.emplace_back(worker);

    // 阶段 1（主线程）：try_cache → front → lower → 投递 codegen 任务。
    std::vector<size_t> dispatched;
    dispatched.reserve(n);
    bool stopped = false;
    for (size_t i = 0; i < n; ++i) {
        if (failed.load(std::memory_order_relaxed)) {
            stopped = true;
            break;
        }
        ModuleUnit* u = p.order[i];
        if (try_cache(p, *u)) {
            if (p.verbose) std::fprintf(stderr, "note: cached module %s\n", u->name.c_str());
            continue;
        }
        if (p.verbose) std::fprintf(stderr, "note: building module %s\n", u->name.c_str());
        Task& t = tasks[i];
        t.unit = u;
        const auto stage = build_unit_front(p, *u, true, false, true, &t.iface_bytes, t.tm);
        if (stage == UnitStage::kError) {
            stopped = true;
            break;
        }
        if (stage != UnitStage::kEmit) continue;  // emit_object=true 时不会发生
        if (!build_unit_lower(p, *u, false, t.tm)) {
            stopped = true;
            break;
        }
        bool room = false;
        {
            std::unique_lock<std::mutex> lk(mtx);
            slot_cv.wait(lk, [&] {
                return in_flight + (queue.size() - qhead) < max_outstanding ||
                       failed.load(std::memory_order_relaxed);
            });
            room = !failed.load(std::memory_order_relaxed);
            if (room) {
                queue.push_back(i);
                dispatched.push_back(i);
            }
        }
        if (!room) {
            stopped = true;
            break;
        }
        work_cv.notify_one();
    }
    {
        std::lock_guard<std::mutex> lk(mtx);
        dispatch_done = true;
    }
    work_cv.notify_all();
    for (auto& th : workers) th.join();  // 失败也 join 全部 worker，干净退出

    // 阶段 3（主线程）：按 p.order 输出诊断、写 manifest。worker 已把 as/接口落盘。
    bool any_failed = stopped || failed.load(std::memory_order_relaxed);
    for (size_t i : dispatched) {
        Task& t = tasks[i];
        if (!t.diag.empty()) pyadamas::diag_write(t.diag);
        if (timing) {
            auto ms = [](auto a, auto b) {
                return std::chrono::duration<double, std::milli>(b - a).count();
            };
            std::fprintf(stderr, "[timing] %s check=%.1f lower=%.1f asm=%.1f cc=%.1f ms\n",
                         t.unit->name.c_str(), ms(t.tm.t0, t.tm.t1), ms(t.tm.t1, t.tm.t2),
                         ms(t.tm.t2, t.tm.t3), ms(t.tm.t3, t.t_as));
        }
        if (!t.ok) {
            any_failed = true;
            continue;
        }
        write_manifest(p, *t.unit);
    }
    return !any_failed;
}

// P2-C1（S1）：两阶段模式（PYADAMAS_JOBS_EMIT=2）的可检测回退。
//
// 触发条件（任一）：
//   * phase 1 的 front 在 **imported flat ClassInfo** 上写了 needs_dict —— 串行
//     语义下这次写只对「更晚的 front/lower」可见；两阶段先把所有 front 跑完，
//     会让更早模块的 lower 也看到它（S0 审计只覆盖「lower⊆front 写」，不覆盖
//     这种前向可见性），可能改变布局 → 整程序回退；
//   * 冻结期 lower 写点遇到「旧值仍为 false」——S0 审计的反例（如
//     tests/modules/xmod_getattr 的 lower:expr:attr-read-fallback），冻结后跳过
//     会改变后续模块 lower 的布局 → 整程序回退；
//   * phase 1/2 里出现任何真实错误（front/lower/codegen/as）——回退到串行路径
//     让诊断与默认路径逐字相同。
//
// 回退 = 丢弃 phase 1/2 的全部派生状态（tc/info/ir/ast），重新解析后走
// build_parallel(emit_parallel=false)：front/emit 严格按 p.order 串行、只并行
// as/落盘，与 JOBS=1 的产物逐字节相同（P1-4 既有性质）。重解析是为了避免
// 重跑时看到 phase 1 已污染的共享 ClassInfo（needs_dict 只增不减）。
bool emit2_fallback_serial(Program& p, int jobs) {
    if (p.verbose)
        std::fprintf(stderr, "note: PYADAMAS_JOBS_EMIT=2 fallback to serial front/emit\n");
    dict_layout::reset();
    // 流水线可能已经用「冻结后缺失写」的状态写过部分模块的 obj/asm；磁盘上
    // 上一版的 manifest 仍能通过缓存校验（source/toolchain/deps 都没变），
    // 串行重降会误把这份可疑产物当缓存命中。删掉待重降模块的 manifest，
    // 强制串行路径重新生成权威产物（只在回退路径发生，命中缓存的模块不动）。
    std::error_code ec;
    for (ModuleUnit* u : p.order)
        if (!u->from_cache) std::filesystem::remove(u->manifest_path, ec);
    for (ModuleUnit* u : p.order) {
        u->tc.reset();
        u->info.reset();
        u->ir.reset();
        u->asm_text.clear();
        u->from_cache = false;
        u->ast.reset();
    }
    for (auto& [key, unit] : p.units) {
        (void)key;
        if (!parse_unit(*unit)) return false;
    }
    p.needs_dynamic_big = std::ranges::any_of(p.order, [](const ModuleUnit* u) {
        return u->mentions_big;
    });
    p.needs_unknown_index.store(false, std::memory_order_relaxed);
    p.uses_c_sym_default.store(false, std::memory_order_relaxed);
    if (p.needs_dynamic_big) p.needs_unknown_index.store(true, std::memory_order_relaxed);
    return build_parallel(p, jobs, false);
}

// P2-C1（S1）/ P4-S1p：PYADAMAS_JOBS_EMIT=2 ——「front 与 lower/codegen/as 重叠流水」。
//
//   主线程按 p.order 串行 try_cache → front；**每个模块 front 完立刻把它的
//   lower 投进任务队列**，不等其它 front。worker 做完 lower 立刻投该模块的
//   codegen/as，不等其它模块 lower。在飞（已投 lower、未完成 codegen）模块数
//   上限 2*jobs，限制 IR 峰值；「front 完但还没投 lower」的模块只占 tc/info/AST
//   （load 时已全部解析），不占 IR，因此 front 可以跑在前面。front 全部完成后
//   主线程加入工人循环（总并行度 jobs+1，与 JOBS_CODEGEN 的「主线程 + jobs
//   worker」对齐）。
//
//   正确性（串行语义 = 更晚模块 front 的 needs_dict 写对更早模块的 lower 不可
//   见）：重叠期把 front 对 imported flat 记录的写改成**延迟写** —— 只记
//   imported_write_seen、不落盘；检测到任何真实置位就整程序回退串行
//   （emit2_fallback_serial）。本模块本地类的写立即生效（只影响本模块
//   lower/接口；本模块 lower 在其 front 完成后才投递）。lower 仍在冻结态，
//   写点转 violation → 回退。接受路径（无回退）产物与 JOBS=1 逐字节相同。
//
//   唯一的门：入口 codegen 读 p.needs_unknown_index（全部 lower 的 OR），入口在
//   p.order 末位，因此入口 codegen 等全部 lower 完成才投递。
//
//   阶段 3（主线程，按 p.order）：输出缓冲诊断 + 计时行。接口字节/manifest 在
//   codegen worker 里落盘（manifest 走 g_manifest_mutex，与 build_parallel 的
//   finish 并行写法一致）。
bool build_parallel_emit2(Program& p, int jobs) {
    using clock = std::chrono::steady_clock;
    auto now = [] { return clock::now(); };
    auto ms = [](auto a, auto b) {
        return std::chrono::duration<double, std::milli>(b - a).count();
    };
    const auto t_begin = now();
    const size_t n = p.order.size();
    const bool timing = std::getenv("PYADAMAS_TIMING") != nullptr;
    struct Task {
        ModuleUnit* unit = nullptr;
        UnitTiming tm;
        clock::time_point t_as{};  // as 结束（PYADAMAS_TIMING）
        std::string iface_bytes;   // front 定稿的接口字节
        std::string diag;          // 本模块诊断缓冲（front + worker）
        bool pending = false;      // 需要 lower/codegen/as
        bool ok = true;
    };
    std::vector<Task> tasks(n);

    // 入口在 p.order 的下标（缓存命中 → 不 pending，无门）。
    size_t entry_i = n;
    for (size_t i = 0; i < n; ++i)
        if (p.order[i]->is_entry) { entry_i = i; break; }

    dict_layout::reset();
    dict_layout::set_frozen(true);         // lower worker：写点转可检测回退
    dict_layout::set_front_overlap(true);  // 主线程 front：imported 写延迟

    std::mutex mtx;
    std::condition_variable cv;       // 工人：有活 / 失败
    std::condition_variable slot_cv;  // 主线程：在飞名额
    std::deque<size_t> lower_queue;   // 待 lower 的 p.order 下标（p.order 序）
    std::deque<size_t> cg_queue;      // 已 lower 完、待 codegen+as 的任务
    size_t in_flight = 0;             // 已投 lower、尚未 codegen 完成
    size_t lower_active = 0;          // 已出队、正在 lower
    size_t cg_active = 0;             // 已出队、正在 codegen+as
    size_t lower_done = 0;            // 已完成 lower
    size_t lower_total = 0;           // 已投 lower 的任务数（dispatch_done 后为常量）
    bool dispatch_done = false;       // front 阶段结束、不会再投 lower
    bool entry_hold = false;          // 入口 lower 已完成，等全部 lower 后再投 codegen
    std::atomic<bool> failed{false};  // 真实错误 / 冻结反例 / 延迟写冲突 → 回退
    const size_t max_outstanding = static_cast<size_t>(std::max(jobs, 1)) * 2;

    auto worker = [&] {
        for (;;) {
            size_t i = 0;
            bool is_lower = false;
            {
                std::unique_lock<std::mutex> lk(mtx);
                cv.wait(lk, [&] {
                    if (failed.load(std::memory_order_relaxed)) return true;
                    if (!cg_queue.empty()) return true;
                    if (!lower_queue.empty()) return true;
                    // 不再投活、队列排空、没有在跑的任务 → 收工。
                    return dispatch_done && lower_active == 0 && cg_active == 0;
                });
                if (failed.load(std::memory_order_relaxed)) return;
                if (!cg_queue.empty()) {
                    i = cg_queue.front();
                    cg_queue.pop_front();
                    ++cg_active;
                } else if (!lower_queue.empty()) {
                    i = lower_queue.front();
                    lower_queue.pop_front();
                    ++lower_active;
                    is_lower = true;
                } else {
                    cv.notify_all();  // 唤醒其它等待者一起收工
                    return;
                }
            }
            Task& tk = tasks[i];
            if (is_lower) {
                pyadamas::diag_capture_begin(&tk.diag);
                bool good = true;
                try {
                    good = build_unit_lower(p, *tk.unit, false, tk.tm);
                } catch (const std::exception& e) {
                    // 串行路径里这类异常由 main 统一转成 E5001；worker 里
                    // 必须自己接住，否则 std::terminate。
                    report_internal_error(tk.unit->path, e.what());
                    good = false;
                } catch (...) {
                    report_internal_error(tk.unit->path,
                                          "unknown exception in lower worker");
                    good = false;
                }
                pyadamas::diag_capture_end();
                {
                    std::lock_guard<std::mutex> lk(mtx);
                    ++lower_done;
                    --lower_active;
                    tk.ok = good;
                    if (!good || dict_layout::violation()) {
                        failed.store(true, std::memory_order_relaxed);
                        cv.notify_all();
                        slot_cv.notify_all();
                        return;
                    }
                    // 入口 codegen 必须等全部 lower（needs_unknown_index 的 OR）。
                    if (tk.unit->is_entry && !(dispatch_done && lower_done == lower_total)) {
                        entry_hold = true;
                    } else {
                        cg_queue.push_back(i);
                    }
                    if (entry_hold && dispatch_done && lower_done == lower_total) {
                        entry_hold = false;
                        cg_queue.push_back(entry_i);
                    }
                    cv.notify_all();
                }
                continue;
            }
            // codegen + as + 接口/manifest 落盘：只碰本模块 IR/文件与
            // g_manifest_mutex，可与其它模块的 lower 任意重叠。
            pyadamas::diag_capture_begin(&tk.diag);
            bool good = true;
            try {
                good = build_unit_codegen(p, *tk.unit, tk.tm);
                if (good) {
                    tk.unit->ir.reset();  // IR 生命周期止于 codegen
                    std::string err;
                    if (!assemble_object(*tk.unit, err)) {
                        report_file_error(tk.unit->path, err, "E4005");
                        good = false;
                    } else {
                        tk.t_as = now();
                        if (!tk.unit->is_entry) {
                            std::error_code ec;
                            std::filesystem::create_directories(tk.unit->cache_dir, ec);
                            if (!write_atomic(tk.unit->iface_path, tk.iface_bytes)) {
                                report(tk.unit->path, tk.unit->source, 1, 1,
                                       "cannot write module interface", "E4004");
                                good = false;
                            }
                        }
                    }
                    if (good) {
                        std::lock_guard<std::mutex> lock(g_manifest_mutex);
                        write_manifest(p, *tk.unit);
                    }
                }
            } catch (const std::exception& e) {
                report_internal_error(tk.unit->path, e.what());
                good = false;
            } catch (...) {
                report_internal_error(tk.unit->path,
                                      "unknown exception in codegen worker");
                good = false;
            }
            pyadamas::diag_capture_end();
            {
                std::lock_guard<std::mutex> lk(mtx);
                --cg_active;
                --in_flight;
                tk.ok = good;
                if (!good) failed.store(true, std::memory_order_relaxed);
                slot_cv.notify_all();
                cv.notify_all();
            }
            if (!good) return;
        }
    };

    const auto t_pipe_start = now();
    const int nthreads = std::max(jobs, 1);
    std::vector<std::thread> workers;
    workers.reserve(static_cast<size_t>(nthreads));
    for (int t = 0; t < nthreads; ++t) workers.emplace_back(worker);

    // ── 阶段 1+2：front（主线程）与 lower/codegen（worker）重叠 ─────────
    std::deque<size_t> fronted;  // 已 front 完、待投 lower（主线程私有）
    const auto t_front_start = now();
    for (size_t i = 0; i < n; ++i) {
        if (failed.load(std::memory_order_relaxed) || dict_layout::imported_write_seen())
            break;
        ModuleUnit* u = p.order[i];
        if (try_cache(p, *u)) {
            if (p.verbose) std::fprintf(stderr, "note: cached module %s\n", u->name.c_str());
            continue;
        }
        if (p.verbose) std::fprintf(stderr, "note: building module %s\n", u->name.c_str());
        Task& tk = tasks[i];
        tk.unit = u;
        pyadamas::diag_capture_begin(&tk.diag);
        const auto stage = build_unit_front(p, *u, true, false, true, &tk.iface_bytes, tk.tm);
        pyadamas::diag_capture_end();
        if (stage == UnitStage::kError) {
            failed.store(true, std::memory_order_relaxed);
            break;
        }
        if (stage != UnitStage::kEmit) continue;  // emit_object=true 时不会发生
        tk.pending = true;
        fronted.push_back(i);
        // 非阻塞投递：有在飞名额就立刻投，让 lower 尽早跑起来（front 继续）。
        while (!fronted.empty()) {
            std::unique_lock<std::mutex> lk(mtx);
            if (failed.load(std::memory_order_relaxed) || in_flight >= max_outstanding) break;
            const size_t j = fronted.front();
            fronted.pop_front();
            lower_queue.push_back(j);
            ++in_flight;
            ++lower_total;
            lk.unlock();
            cv.notify_one();
        }
    }
    dict_layout::set_front_overlap(false);
    const auto t_fronts_end = now();
    // imported flat 记录上发生过 front 真实写 → 全 front 状态比串行前缀更激进，回退。
    if (dict_layout::imported_write_seen()) failed.store(true, std::memory_order_relaxed);
    if (failed.load(std::memory_order_relaxed)) {
        std::lock_guard<std::mutex> lk(mtx);
        dispatch_done = true;
        cv.notify_all();
        slot_cv.notify_all();
    } else {
        // 阻塞投完剩余 front 任务（名额由 codegen 完成释放）。
        while (!fronted.empty()) {
            size_t j = 0;
            {
                std::unique_lock<std::mutex> lk(mtx);
                slot_cv.wait(lk, [&] {
                    return in_flight < max_outstanding || failed.load(std::memory_order_relaxed);
                });
                if (failed.load(std::memory_order_relaxed)) break;
                j = fronted.front();
                fronted.pop_front();
                lower_queue.push_back(j);
                ++in_flight;
                ++lower_total;
            }
            cv.notify_one();
        }
        {
            std::lock_guard<std::mutex> lk(mtx);
            dispatch_done = true;
            if (!failed.load(std::memory_order_relaxed) && entry_hold &&
                lower_done == lower_total) {
                entry_hold = false;  // 入口 lower 已提前完成，补投 codegen
                cg_queue.push_back(entry_i);
            }
            cv.notify_all();
            slot_cv.notify_all();
        }
        if (!failed.load(std::memory_order_relaxed)) worker();  // 主线程也进工人循环
    }
    const auto t_self_end = now();
    for (auto& th : workers) th.join();  // 失败也 join 全部 worker，干净退出
    const auto t_joined = now();
    dict_layout::set_frozen(false);
    dict_layout::reset();

    // 阶段 3（主线程）：按 p.order 输出缓冲诊断与计时（落盘已在 worker 完成）。
    double sum_lower = 0, sum_codegen = 0, sum_as = 0;
    if (!failed.load(std::memory_order_relaxed)) {
        for (size_t i = 0; i < n; ++i) {
            Task& tk = tasks[i];
            if (!tk.pending) continue;
            if (!tk.diag.empty()) pyadamas::diag_write(tk.diag);
            sum_lower += ms(tk.tm.t1, tk.tm.t2);
            sum_codegen += ms(tk.tm.t2, tk.tm.t3);
            sum_as += ms(tk.tm.t3, tk.t_as);
            if (timing) {
                std::fprintf(stderr, "[timing] %s check=%.1f lower=%.1f asm=%.1f cc=%.1f ms\n",
                             tk.unit->name.c_str(), ms(tk.tm.t0, tk.tm.t1),
                             ms(tk.tm.t1, tk.tm.t2), ms(tk.tm.t2, tk.tm.t3),
                             ms(tk.tm.t3, tk.t_as));
            }
        }
    }
    if (failed.load(std::memory_order_relaxed)) return emit2_fallback_serial(p, jobs);
    if (timing) {
        // 阶段分解（S1p）：front = 串行 front 墙钟（含非阻塞投递）；lower/codegen/as
        // = 各任务服务时间和；pipe = worker 启动到全部收工；slack = pipe -
        // 服务时间和/(jobs+1)（工人空转）；join = 主线程收工后 join 等待；
        // tail = 阶段 3（诊断）；total = 整个函数墙钟。
        const auto t_end = now();
        const double pipe = ms(t_pipe_start, t_joined);
        const double busy = sum_lower + sum_codegen + sum_as;
        const double par = static_cast<double>(std::max(jobs, 1)) + 1.0;
        std::fprintf(stderr,
                     "[timing] emit2 front=%.1f lower=%.1f codegen=%.1f as=%.1f "
                     "pipe=%.1f slack=%.1f join=%.1f tail=%.1f total=%.1f ms\n",
                     ms(t_front_start, t_fronts_end), sum_lower, sum_codegen, sum_as,
                     pipe, pipe - busy / par, ms(t_self_end, t_joined),
                     ms(t_joined, t_end), ms(t_begin, t_end));
    }
    return true;
}


}  // namespace pyadamas
