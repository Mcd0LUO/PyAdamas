// driver/check_load.cpp —— check 模式的依赖模块加载（R53：从 check.cpp 拆出）
//
// 纯代码移动（函数体逐字节不变）：入口预扫描 / check_load_file / check_load
// 以及依赖侧硬错误计数。本 TU 承担 check 模式的词法/语法/反糖/类型检查/接口
// 编解码/契约检查链，是拆分后仍偏重的那个 TU（见 docs/arch/114-r53-checkcpp.md）。

#include <algorithm>
#include <cstdlib>
#include <map>
#include <memory>
#include <set>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

#include "driver/check_internal.h"
#include "driver/modules.h"
#include "driver/util.h"

#include "common/ast.h"
#include "ir/module.h"
#include "ir/module_io.h"  // encode/decode_module_interface（R10 头拆分）
#include "syntax/desugar.h"
#include "syntax/lexer.h"
#include "syntax/parser.h"
#include "typecheck/builtin_sigs.h"  // builtin_module（R52：build.h 不再传递包含它）
#include "typecheck/contract.h"
#include "typecheck/typecheck.h"

namespace pyadamas {
namespace check_detail {

int g_check_hard_errors = 0;

CheckCtx::~CheckCtx() = default;

// 入口模块的 import 预扫描（原 load_check_lookup 的内联块，纯代码移动）。
void check_preload(const std::string& entry,
                   const std::function<ModuleInfoPtr(const std::string&)>& lookup) {
    auto src = read_file(entry);
    if (src) {
        pyadamas::Lexer lexer(*src);
        pyadamas::Parser parser(lexer.run());
        auto mod = parser.parse();
        if (mod) {
            std::vector<ImportReq> reqs;
            std::vector<ImportIssue> issues;
            scan_imports_body(mod->body, reqs, issues, std::string());
            for (auto& r : reqs) lookup(r.name);
        }
    }
}


// 按文件解析一个模块、建出接口；ctx.loading 负责环检测。失败时记
// missing 并返回 nullptr（调用方按 unknown 处理）。
pyadamas::ModuleInfoPtr check_load_file(CheckCtx& ctx, const std::string& name,
                                        const std::string& path) {
    auto src = read_file(path);
    if (!src) {
        ctx.loading.erase(name);
        ctx.missing.push_back(name);
        return nullptr;
    }
    try {
        pyadamas::Lexer lexer(*src);
        pyadamas::Parser parser(lexer.run());
        auto mod = parser.parse();
        pyadamas::desugar_lambdas(*mod);
        auto tc = std::make_shared<pyadamas::TypeChecker>(path);
        std::string cap_name = name;
        tc->set_module_lookup([&ctx, path, cap_name](const std::string& dep) {
            return check_load(ctx, path, dep);
        });
        tc->set_lenient_imports(true);
        tc->set_strict_native(ctx.strict_all);  // R16：--imports 仍严格报缺成员
        // 0.555：与 build 同口径 —— 源码出现 dataclass 时按需打开（=0 强制关）。
        const char* lg_env = std::getenv("PYADAMAS_LANG_GAPS");
        const bool lg_forced_off = lg_env && std::string_view(lg_env) == "0";
        const bool lg_env_on = lg_env && std::string_view(lg_env) != "0";
        // 只对项目文件自动开（标准库/CPython Lib 保持原口径，见 build.cpp 同一段注释）。
        const bool project_file = path.find("/python3.") == std::string::npos &&
                                  !path_under_stdlib(path);
        tc->set_lang_gaps(lg_env_on ||
                          (!lg_forced_off && project_file &&
                           src->find("dataclass") != std::string::npos));
        tc->check(*mod);
        // 0.869（M1b）：严格契约模式也检查依赖模块的导出面。
        // CPython 标准库（/usr/lib/python3.*）与编译器自带 stdlib 都是「外部代码」，
        // 默认不检查其导出面（迁移用 PYADAMAS_STRICT_CONTRACT_DEPS=1 打开）。
        const bool sys_module = path_under_stdlib(path) ||
                                path.find("/python3.") != std::string::npos;
        if (pyadamas::contract_mode() &&
            !(sys_module && !std::getenv("PYADAMAS_STRICT_CONTRACT_DEPS"))) {
            auto contract_errors = pyadamas::check_module_contract(*tc, mod.get());
            for (const auto& m : contract_errors)
                report_no_snippet(path, 0, 0, m, "E4002");
            g_check_hard_errors += static_cast<int>(contract_errors.size());
        }
        ctx.keep_alive.push_back(tc);
        auto info = check_build_info(tc->module_scope(), name);
        info->name = name;
        info->source_path = path;
        // 与 build 端同口径：接口做一次 encode→decode 归一。检查模式此前直接
        // 用 TypeChecker 里的指针，annotation 解析（classes 表）与函数签名里的
        // ClassInfo* 是不同对象；assignable 用 is_subclass_of 的指针比较，于是
        // 跨模块 `p: a.Point = a.make(...)` 在 check --imports 下误报
        // 「annotated as Point but assigned Point」。解码后类表/签名统一到
        // 同一批 ClassInfo，与 build 行为一致。
        if (auto bytes = pyadamas::encode_module_interface(*info)) {
            // 0.541：跨模块类引用（tag 29）要按模块名取别的模块的接口 —— 与 build 端
            // 同口径（build 用 Program::units + builtin_module）。这里用 check 自己的
            // 加载器，避免 check --imports 把跨模块类引用退化成 unknown。
            auto iface_loader = [&ctx, path](const std::string& dep) -> pyadamas::ModuleInfoPtr {
                return check_load(ctx, path, dep);
            };
            if (auto dec = pyadamas::decode_module_interface(*bytes, path, iface_loader))
                info = *dec;
        }
        ctx.loading.erase(name);
        return info;
    } catch (const pyadamas::ParseError& e) {
        // 0.665：依赖的语法错以前被 catch(...) 吞成「模块缺失」，于是 check 报
        // ok、build 才报错。这里显式打出来并计入硬错误，由 main 决定退出码。
        ctx.loading.erase(name);
        report_no_snippet(path, e.line, e.col, e.what(), e.code);
        ++g_check_hard_errors;
        return nullptr;
    } catch (const pyadamas::LexError& e) {
        ctx.loading.erase(name);
        report_no_snippet(path, e.line, e.col, e.what(), e.code);
        ++g_check_hard_errors;
        return nullptr;
    } catch (...) {
        ctx.loading.erase(name);
        ctx.missing.push_back(name);
        return nullptr;
    }
}

pyadamas::ModuleInfoPtr check_load(CheckCtx& ctx, const std::string& importer,
                                    const std::string& name) {
    if (auto it = ctx.loaded.find(name); it != ctx.loaded.end()) return it->second;
    // 0.552：**请求方是不是项目代码**。编译器自带的 stdlib（stdlib/*.py，我们自己写的、
    // 接口完整）在「项目代码导入它」时按完整接口解析；**标准库扫描**（626 文件那套，
    // 请求方也在标准库里）仍保持 unknown —— 那条红线是 0.523 实测 499 → 223 换来的。
    const bool importer_is_project = [] (const std::string& p) {
        if (p.empty() || p.find("/python3.") != std::string::npos || path_under_stdlib(p)) return false;
        return true;
    }(importer);
    // CPython 桥子代理：与 build 端 program_module 同口径。
    if (name.starts_with("python.")) {
        auto m = pyadamas::builtin_module(name);
        ctx.loaded[name] = m;
        return m;
    }
    const ModuleEntry* entry = find_module_entry(name);
    if (is_native_module(entry)) {
        // 默认（非 --imports）：原生模块保持 unknown —— 0.486 的教训是签名表不全
        // 时严格解析会在真实代码上误杀。
        // R16（PYADAMAS_CHECK_NATIVE_SIGS，默认开）：**项目代码**导入原生模块时
        // 按声明式签名表解析接口（与 build 同口径），让 check 的跨模块契约拿到
        // 真实类型；签名表缺成员/关键字时由类型检查按 unknown 放行（前端宽、
        // 后端严），缺失不会被当成硬错误。=0 回退到 R15 行为（一律 unknown）。
        if (!ctx.strict_all) {
            static const bool native_sigs = [] {
                const char* v = std::getenv("PYADAMAS_CHECK_NATIVE_SIGS");
                return !(v && std::string_view(v) == "0");
            }();
            if (!native_sigs || !importer_is_project) return nullptr;
        }
        auto m = pyadamas::builtin_module(name);
        ctx.loaded[name] = m;
        return m;
    }
    // 系统标准库（编译器自带 stdlib 或 CPython 的 Lib 目录）里的模块：默认不解析。
    // 我们的接口对我们的 stdlib 是完整的，但对 CPython 3.14 的整个 Lib 不完整；
    // 强制解析会在真实代码上大面积误杀（0.523 实测：626 文件默认口径 499 → 223）。
    if (!ctx.strict_all && entry) {
        std::string src = std::string(entry->source);
        const std::string stdlib_dir = pyadamas::stdlib_dir();
        const bool in_compiler_stdlib =
            src == stdlib_dir ||
            (src.size() > stdlib_dir.size() && src.compare(0, stdlib_dir.size(), stdlib_dir) == 0 &&
             src[stdlib_dir.size()] == '/');
        const bool in_python_lib = src.find("/python3.") != std::string::npos;
        // CPython 的 Lib 永远不解析（接口不完整，会大面积误杀）。
        if (in_python_lib) return nullptr;
        // 编译器自己的 stdlib：项目代码导入时按完整接口解析（contextlib/io 这类
        // 纯 pya 模块的类才拿得到），标准库扫描时仍按 unknown。
        if (in_compiler_stdlib && !importer_is_project) return nullptr;
    }
    if (entry && entry->kind == ModuleKind::NativePython) {
        // 我们自己的 stdlib 扩展模块（functools 等）接口还不完整（`partial`、
        // `itertools.count` 这类未建模）：非 --imports 时保持 unknown，避免误杀。
        if (!ctx.strict_all) return nullptr;
        // 原生 + stdlib 扩展源：接口 = 原生接口 + 扩展新增名字。
        std::string path = module_source_path(*entry);
        if (!is_regular_file(path) || ctx.loading.count(name)) {
            ctx.missing.push_back(name);
            ctx.loaded[name] = nullptr;
            return nullptr;
        }
        ctx.loading.insert(name);
        auto ext = check_load_file(ctx, name, path);
        if (!ext) {
            ctx.loaded[name] = nullptr;
            return nullptr;
        }
        auto info = merge_extension_module(pyadamas::builtin_module(name), ext);
        info->name = name;
        info->source_path = path;
        ctx.loaded[name] = info;
        return info;
    }
    if (ctx.loading.count(name)) return nullptr;  // 环：按 unknown
    auto found = resolve_import_source(importer, name, ctx.include_dirs);
    if (!found) {
        ctx.missing.push_back(name);
        ctx.loaded[name] = nullptr;
        return nullptr;
    }
    std::string path = canonical_path(found->path);
    // 非 --imports：**CPython 标准库**（/usr/lib/python3.x、dist-packages）里的模块按
    // unknown 处理——我们的接口对自己的 stdlib 完整，对 CPython 整个 Lib 不完整，
    // 严格解析会大面积误杀（实测 626 文件默认口径 499 → 223）。本项目自己的模块
    // 始终严格解析（跨模块调用不再退化成 unknown）。
    if (!ctx.strict_all && (path.find("/python3.") != std::string::npos ||
                            (path_under_stdlib(path) && !importer_is_project))) {
        ctx.loaded[name] = nullptr;
        return nullptr;
    }
    // 单一数据源：stdlib 目录里的 Python 源必须在模块表里登记。
    if (!entry && path_under_stdlib(path)) {
        ctx.missing.push_back(name);
        ctx.loaded[name] = nullptr;
        return nullptr;
    }
    ctx.loading.insert(name);
    auto info = check_load_file(ctx, name, path);
    ctx.loaded[name] = info;
    return info;
}

}  // namespace check_detail
}  // namespace pyadamas
