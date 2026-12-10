// driver/build_unit.cpp —— 单模块三段实现（front 之后的 lower / codegen / finish）与缓存/汇编辅助
//
// P4 从 driver/build_parallel.cpp 拆出（文件规模闸门；纯移动，行为不变）。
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
#include "ir/module_io.h"  // encode/decode_module_interface（R10 头拆分）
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
    if (m->str_join_own != (p.str_join_own ? 1 : 0)) return false;
    if (m->str_builder != (p.str_builder ? 1 : 0)) return false;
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
    opt.str_join_own = p.str_join_own;
    opt.str_builder = p.str_builder;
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
                                        p.vect_fastfloat, p.inline_strdict, p.mir);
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

}  // namespace pyadamas
