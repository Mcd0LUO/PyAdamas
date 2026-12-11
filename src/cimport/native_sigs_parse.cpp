// cimport/native_sigs_parse.cpp —— 声明式原生签名加载器的解析 TU（R39 拆自 native_sigs.cpp）
//
// 职责：读 .pysig（Python 语法）→ 词法/语法（复用 cimport/pydecl.h）→
// DeclParser 白名单解析 → ModuleSig（含运行期符号反查）→ thread_local 解析缓存。
// 这是本模块唯一依赖 pydecl / syntax/parser / typecheck/annotation / filesystem
// 的 TU；对外 API 与类型映射在 cimport/native_sigs.cpp（只依赖数据模型头）。
//
// 拆 TU 的目标是**增量编译**：改解析/诊断只重编本 TU；改 declared_class_type
// 或对外接口只重编轻量的 native_sigs.cpp。语义（缓存、错误路径、输出）与
// R38b 单 TU 版逐字相同。
//
// R42：sigs 目录不再有「相对 cwd 的 stdlib」回退，改为与模块表/导入解析同源的
// pyadamas::stdlib_dir()（原因见 sigs_dir() 的注释）。
#include "cimport/native_sigs_impl.h"

#include <cctype>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <filesystem>
#include <map>
#include <memory>
#include <set>
#include <string>
#include <string_view>
#include <unordered_map>
#include <utility>
#include <vector>

#include "common/type.h"
#include "cimport/pydecl.h"
#include "driver/util.h"
#include "ir/ops.h"
#include "syntax/parser.h"
#include "typecheck/annotation.h"
#include "typecheck/types.h"

namespace pyadamas {
namespace nativesig {

namespace detail {

// ── 诊断与文件 ────────────────────────────────────────────────────────

[[noreturn]] inline void fatal(const std::string& path, int line, const std::string& msg) {
    std::fprintf(stderr, "error: %s:%d: %s\n", path.c_str(), line, msg.c_str());
    std::exit(1);
}

// ── 模块名 ↔ 路径 ────────────────────────────────────────────────────
// 模块名 = 相对 stdlib/sigs/ 的路径：os.path → sigs/os/path.pysig。
// 每一段必须是合法标识符，禁止空段 / .. / 绝对路径（路径穿越防护）。
inline bool valid_module_name(std::string_view name) {
    if (name.empty() || name.size() > 128) return false;
    bool start = true;
    for (char c : name) {
        if (c == '.') {
            if (start) return false;
            start = true;
            continue;
        }
        const unsigned char u = static_cast<unsigned char>(c);
        if (start) {
            if (!std::isalpha(u) && c != '_') return false;
            start = false;
        } else if (!std::isalnum(u) && c != '_') {
            return false;
        }
    }
    return !start;
}

// 签名目录 = <stdlib 根>/sigs，根目录定位口径与模块表/导入解析完全同源：
// pyadamas::stdlib_dir()（PYADAMAS_STDLIB 环境变量 → 编译期路径 → 可执行文件
// 旁的发布布局，见 driver/util.cpp）。
//
// R42 修复（R41 附带发现的 R38b 回归）：这里原先回退到相对路径 "stdlib"。
// R38b 把 PYADAMAS_STDLIB_DIR 从 -D 宏收进生成 TU 后，该宏在本 TU 已不存在，
// 于是 sigs 查找实际解析成 <cwd>/stdlib/sigs：从 /tmp 编译 `import time` 找不到
// 签名（time.perf_counter → module 'time' has no attribute）；cwd 下恰好有旧的
// stdlib/sigs 时则会静默改变类型检查/产物。绝不回退到 cwd（fail-closed）。
inline std::filesystem::path sigs_dir() {
    return std::filesystem::path(pyadamas::stdlib_dir()) / "sigs";
}

// 相对 sigs/ 的路径（os.path → os/path.pysig）。
inline std::string sig_rel_path(const std::string& module) {
    std::string rel;
    for (char c : module) rel.push_back(c == '.' ? '/' : c);
    rel += ".pysig";
    return rel;
}

inline std::string sig_path(const std::string& module) {
    return (sigs_dir() / std::filesystem::path(sig_rel_path(module))).string();
}

// ── AST 白名单解析（前端复用 src/cimport/pydecl.h，与 .cpya 加载器同一份）───────
// 顶层只认四种语句：模块 docstring、def（body 只有 pass / docstring+pass）、
// 带注解的常量（NAME: T = 字面量）。其它一律报错并给行号。

// 注解 → 类型。走 typecheck 的窄接口（DeclAnnotationParser → parse_annotation），
// 所以类型语法与函数标注/变量标注完全同一份实现。
inline TypePtr resolve_type(DeclAnnotationParser& ap, Expr* e, int line,
                            const std::string& what) {
    if (!e) pydecl::fail(line, what + " needs a type annotation");
    TypePtr t = ap.parse(e, line);
    if (!t) pydecl::fail(line, what + ": cannot parse the type annotation");
    // 联合类型也是 kind==Unknown（成员表在 sub 里），它是**合法**注解，不能按
    // 「解析失败」处理：int | str 这类声明要能写进 .pysig。
    if (t->kind == TyKind::Unknown && !is_union_ty(t)) {
        // 只有显式写 unknown/Any/object 才允许留在 unknown 域。其它名字
        // （拼错、Protocol、未登记的类）一律报错：native 签名静默退化成
        // unknown 会让调用点不再 coerce，运行期按错的 ABI 传参。
        const std::string base = pydecl::annotation_base_name(e);
        if (base != "unknown" && base != "Any" && base != "object")
            pydecl::fail(line, what + ": '" + base +
                                   "' is not a supported native signature type "
                                   "(write 'unknown' explicitly if that is intended)");
    }
    return t;
}

// 约定：pa_<模块名，点变下划线>_<函数名>。os.path.join → pa_os_path_join。
inline std::string default_symbol(const std::string& module, const std::string& name) {
    std::string s = "pa_";
    for (char c : module) s.push_back(c == '.' ? '_' : c);
    s.push_back('_');
    s += name;
    return s;
}

// pydecl::Literal → 接口里的 LiteralValue（.pysig 默认值/常量字面量）。
inline LiteralValue to_literal_value(const pydecl::Literal& l) {
    LiteralValue v;
    switch (l.kind) {
        case pydecl::Literal::Kind::Bool: v.kind = LiteralValue::Kind::Bool; v.b = l.b; break;
        case pydecl::Literal::Kind::Int:
            v.kind = LiteralValue::Kind::Int;
            v.i = l.i;
            v.u64 = l.u64;
            break;
        case pydecl::Literal::Kind::Float: v.kind = LiteralValue::Kind::Float; v.f = l.f; break;
        case pydecl::Literal::Kind::Str: v.kind = LiteralValue::Kind::Str; v.s = l.s; break;
        case pydecl::Literal::Kind::None: v.kind = LiteralValue::Kind::None; break;
    }
    return v;
}

// 声明文件 → ModuleSig。
class DeclParser {
  public:
    DeclParser(std::string path, DeclAnnotationParser& ap) : path_(std::move(path)), ap_(ap) {}

    ModuleSig parse(Module& mod, const std::string& module) {
        ModuleSig ms;
        ms.module = module;
        ms.path = path_;
        for (auto& st : mod.body) {
            if (pydecl::is_docstring(*st)) continue;  // 模块 docstring：允许
            switch (st->kind) {
                case StmtKind::FunctionDef: {
                    auto& fd = static_cast<FunctionDef&>(*st);
                    ms.funcs.push_back(parse_func(fd, module));
                    break;
                }
                case StmtKind::ClassDef:
                    ms.classes.push_back(parse_class(static_cast<ClassDef&>(*st), module));
                    break;
                case StmtKind::AnnAssign:
                    ms.consts.push_back(parse_const(static_cast<AnnAssign&>(*st)));
                    break;
                case StmtKind::Assign: {
                    auto& as = static_cast<Assign&>(*st);
                    std::string name;
                    if (!as.targets.empty())
                        if (const auto* n = dynamic_cast<const Name*>(as.targets[0].get()))
                            name = n->id;
                    pydecl::fail(as.line, "constant '" + name +
                                              "' needs a type annotation (write '" + name +
                                              ": T = <literal>')");
                }
                default:
                    pydecl::fail(st->line, std::string("only 'def f(...) -> T: pass' and "
                                                       "'NAME: T = <literal>' are allowed in a "
                                                       "signature file; found ") +
                                               pydecl::stmt_kind_name(st->kind));
            }
        }
        // 重名检查：函数与常量共用模块命名空间。
        std::set<std::string> seen;
        for (auto& f : ms.funcs)
            if (!seen.insert(f.name).second)
                pydecl::fail(f.line, "duplicate declaration '" + f.name + "'");
        for (auto& c : ms.consts)
            if (!seen.insert(c.name).second)
                pydecl::fail(c.line, "duplicate declaration '" + c.name + "'");
        for (auto& c : ms.classes)
            if (!seen.insert(c.name).second)
                pydecl::fail(c.line, "duplicate declaration '" + c.name + "'");
        return ms;
    }

  private:
    // 函数/方法的公共部分：装饰器、形参（含默认值）、返回类型。
    // is_method = true 时要求首参是未标注的 self 并从签名里去掉（接收者单独传）。
    void parse_sig_common(FunctionDef& fd, const std::string& module, SigFunc& f,
                          bool is_method) {
        f.line = fd.line;
        f.name = fd.name;
        if (fd.is_async) pydecl::fail(fd.line, "async def is not allowed in a signature file");
        for (auto& d : fd.decorators) {
            if (!d) continue;
            const auto dec = pydecl::decorator_of(*d, fd.name);
            if (dec.name == "ret_specialized") {
                if (dec.has_string_arg)
                    pydecl::fail(dec.line, "@ret_specialized takes no arguments");
                if (f.ret_specialized)
                    pydecl::fail(dec.line, "duplicate @ret_specialized on '" + fd.name + "'");
                f.ret_specialized = true;
                continue;
            }
            if (dec.name == "reject") {
                if (!dec.has_string_arg)
                    pydecl::fail(dec.line, "@reject needs a message string argument");
                if (!f.reject_msg.empty())
                    pydecl::fail(dec.line, "duplicate @reject on '" + fd.name + "'");
                f.reject_msg = dec.arg;
                continue;
            }
            if (dec.name != "native")
                pydecl::fail(dec.line, "unknown decorator on '" + fd.name +
                                           "' (only @native(\"pa_symbol\") and "
                                           "@ret_specialized are allowed in a signature file)");
            if (!dec.has_string_arg)
                pydecl::fail(dec.line, "@native needs a runtime symbol: @native(\"pa_xxx\")");
            if (!f.rt_symbol.empty())
                pydecl::fail(dec.line, "duplicate decorator on '" + fd.name + "'");
            f.rt_symbol = dec.arg;
        }
        if (f.rt_symbol.empty()) f.rt_symbol = default_symbol(module, fd.name);
        pydecl::check_pass_body(fd);

        // 位置参数 + 默认值（Python 的 defaults 对齐到最后 ndef 个位置参数）。
        std::vector<Arg*> ordered;
        for (auto& a : fd.args.posonly) ordered.push_back(&a);
        for (auto& a : fd.args.args) ordered.push_back(&a);
        const size_t ndef = fd.args.defaults.size();
        if (ndef > ordered.size())
            pydecl::fail(fd.line, "function '" + fd.name + "': default value without a parameter");
        const size_t first_def = ordered.size() - ndef;
        if (is_method) {
            if (ordered.empty() || ordered[0]->name != "self" || ordered[0]->annotation)
                pydecl::fail(fd.line, "method '" + fd.name +
                                          "' of a native class must start with an unannotated "
                                          "'self' parameter");
            if (first_def == 0)
                pydecl::fail(fd.line, "method '" + fd.name + "': 'self' cannot have a default");
        }
        for (size_t i = 0; i < ordered.size(); ++i) {
            Arg& a = *ordered[i];
            if (is_method && i == 0) continue;  // self：接收者，不进签名
            SigParam p;
            p.name = a.name;
            const std::string what = "parameter '" + a.name + "' of '" + fd.name + "'";
            p.ty = resolve_type(ap_, a.annotation.get(), fd.line, what);
            if (i >= first_def) {
                const Expr* dv = fd.args.defaults[i - first_def].get();
                auto lit = pydecl::literal_of(dv);
                if (!lit)
                    pydecl::fail(dv ? dv->line : fd.line,
                                 "default value of parameter '" + a.name +
                                     "' must be a literal (int / float / str / bool / None)");
                p.has_default = true;
                p.def = to_literal_value(*lit);
            }
            f.pos.push_back(std::move(p));
        }
        if (fd.args.vararg) {
            f.varargs = true;
            f.vararg_name = fd.args.vararg->name;
            f.vararg_ty = resolve_type(ap_, fd.args.vararg->annotation.get(), fd.line,
                                       "*" + fd.args.vararg->name + " of '" + fd.name + "'");
        }
        for (size_t i = 0; i < fd.args.kwonly.size(); ++i) {
            Arg& a = fd.args.kwonly[i];
            SigParam p;
            p.kwonly = true;
            p.name = a.name;
            p.ty = resolve_type(ap_, a.annotation.get(), fd.line,
                                "parameter '" + a.name + "' of '" + fd.name + "'");
            if (i < fd.args.kw_defaults.size() && fd.args.kw_defaults[i]) {
                const Expr* dv = fd.args.kw_defaults[i].get();
                auto lit = pydecl::literal_of(dv);
                if (!lit)
                    pydecl::fail(dv ? dv->line : fd.line,
                                 "default value of parameter '" + a.name + "' must be a literal");
                p.has_default = true;
                p.def = to_literal_value(*lit);
            }
            f.kwonly.push_back(std::move(p));
        }
        if (fd.args.kwarg) {
            f.kwargs = true;
            f.kwarg_name = fd.args.kwarg->name;
            f.kwarg_ty = resolve_type(ap_, fd.args.kwarg->annotation.get(), fd.line,
                                      "**" + fd.args.kwarg->name + " of '" + fd.name + "'");
        }
        // 返回类型：必须写（native 签名不写返回值等于让调用点猜）。
        f.ret = resolve_type(ap_, fd.returns.get(), fd.line, "return type of '" + fd.name + "'");
    }

    SigFunc parse_func(FunctionDef& fd, const std::string& module) {
        SigFunc f;
        parse_sig_common(fd, module, f, false);
        return f;
    }

    SigClass parse_class(ClassDef& cd, const std::string& module) {
        SigClass c;
        c.line = cd.line;
        c.name = cd.name;
        if (!cd.bases.empty())
            pydecl::fail(cd.line, "native class '" + cd.name +
                                      "' cannot inherit: declared native classes have no bases");
        if (!cd.keywords.empty())
            pydecl::fail(cd.line, "native class '" + cd.name +
                                      "' cannot take class keywords (e.g. metaclass)");
        for (auto& d : cd.decorators)
            if (d)
                pydecl::fail(d->line,
                             "native class '" + cd.name + "' cannot have decorators");
        for (auto& st : cd.body) {
            if (pydecl::is_docstring(*st)) continue;
            if (st->kind != StmtKind::FunctionDef) {
                std::string extra;
                if (st->kind == StmtKind::AnnAssign)
                    extra = " (fields are .cpya struct semantics; a native class only has "
                            "methods)";
                pydecl::fail(st->line, "native class '" + cd.name +
                                           "' body may only contain methods (def); found " +
                                           pydecl::stmt_kind_name(st->kind) + extra);
            }
            auto& fd = static_cast<FunctionDef&>(*st);
            if (fd.name == "__init__") {
                if (c.has_init)
                    pydecl::fail(fd.line, "duplicate method '__init__' in native class '" +
                                              cd.name + "'");
                parse_sig_common(fd, module, c.init, true);
                c.has_init = true;
                continue;
            }
            if (c.find_method(fd.name))
                pydecl::fail(fd.line, "duplicate method '" + fd.name +
                                          "' in native class '" + cd.name + "'");
            SigFunc m;
            parse_sig_common(fd, module, m, true);
            c.methods.push_back(std::move(m));
        }
        return c;
    }

    SigConst parse_const(AnnAssign& aa) {
        SigConst c;
        c.line = aa.line;
        const auto* n = dynamic_cast<const Name*>(aa.target.get());
        if (!n) pydecl::fail(aa.line, "constant target must be a simple name");
        c.name = n->id;
        if (!aa.annotation)
            pydecl::fail(aa.line, "constant '" + c.name + "' needs a type annotation");
        c.ty = resolve_type(ap_, aa.annotation.get(), aa.line, "constant '" + c.name + "'");
        if (!aa.value) pydecl::fail(aa.line, "constant '" + c.name + "' needs a value");
        auto lit = pydecl::literal_of(aa.value.get());
        if (!lit)
            pydecl::fail(aa.value->line, "constant '" + c.name +
                                             "' initializer must be a literal "
                                             "(int / float / str / bool / None)");
        c.val = to_literal_value(*lit);
        // 字面量种类与声明类型必须一致（否则运行期按错宽度取值）。
        const TyKind want = c.ty ? c.ty->kind : TyKind::Unknown;
        bool ok = true;
        switch (c.val.kind) {
            case LiteralValue::Kind::Int:
                ok = want == TyKind::Int || want == TyKind::Bool ||
                     (want >= TyKind::I8 && want <= TyKind::U64);
                break;
            case LiteralValue::Kind::Float: ok = want == TyKind::Float; break;
            case LiteralValue::Kind::Bool: ok = want == TyKind::Bool || want == TyKind::Int; break;
            case LiteralValue::Kind::Str: ok = want == TyKind::Str; break;
            case LiteralValue::Kind::None: ok = want == TyKind::Unknown || want == TyKind::None; break;
            default: ok = false; break;
        }
        if (!ok)
            pydecl::fail(c.line,
                         "constant '" + c.name + "': initializer does not match the declared type");
        return c;
    }

    std::string path_;
    DeclAnnotationParser& ap_;
};

// ── 运行期符号 → RtFn 反查表 ─────────────────────────────────────────
// RtFn 没有 Count 哨兵，rt_name() 对未定义编号返回 "?"。RtFn 底层类型是
// uint16_t（固定底层类型 → 整个值域合法），所以扫 0..0xFFFF 能拿到全表。
// 只在第一次用到声明式模块时构建一次（637 个入口，实测 ~0.1ms）。
inline const std::map<std::string, RtFn>& rtfn_by_symbol() {
    static const std::map<std::string, RtFn> table = [] {
        std::map<std::string, RtFn> out;
        for (uint32_t i = 0; i <= 0xFFFFu; ++i) {
            const char* n = rt_name(static_cast<RtFn>(i));
            if (n && std::strcmp(n, "?") != 0) out.emplace(n, static_cast<RtFn>(i));
        }
        return out;
    }();
    return table;
}

// 运行期符号 → RtFn：只允许反查到**已经存在**的运行期入口，所以声明文件
// 不可能凭空造出一个后端不会生成调用的编号。
//
// 一次扫描只为「这个文件需要的符号」找编号（time 的 8 个符号都在 RtFn 表
// 前半段，扫到即停，实测 ~2us）；扫完仍有没找到的就硬失败并报声明行号。
// 全表扫描（637 个入口）只在「写错符号名」这条错误路径上发生。
inline void resolve_rt_symbols(ModuleSig& ms) {
    // 模块函数 + 原生类的构造器/方法都要做符号反查（同一个 RtFn 表）。
    std::vector<SigFunc*> all;
    all.reserve(ms.funcs.size());
    // @reject 的成员没有运行期实现，不参与符号反查。
    for (auto& f : ms.funcs)
        if (f.reject_msg.empty()) all.push_back(&f);
    for (auto& c : ms.classes) {
        if (c.has_init) all.push_back(&c.init);
        for (auto& m : c.methods) all.push_back(&m);
    }
    std::unordered_map<std::string, std::vector<size_t>> want;
    for (size_t i = 0; i < all.size(); ++i) want[all[i]->rt_symbol].push_back(i);
    if (want.empty()) return;
    size_t remaining = want.size();
    for (uint32_t i = 0; i <= 0xFFFFu && remaining; ++i) {
        const char* n = rt_name(static_cast<RtFn>(i));
        if (!n || n[0] == '?' || n[0] == 0) continue;
        auto it = want.find(n);
        if (it == want.end()) continue;
        for (size_t k : it->second) all[k]->fn = static_cast<RtFn>(i);
        want.erase(it);
        --remaining;
    }
    if (remaining == 0) return;
    // 报第一个没解析成功的声明（把「文件:行 + 符号名」都带上）。
    for (auto& [sym, idxs] : want) {
        if (idxs.empty()) continue;
        fatal(ms.path, all[idxs[0]]->line,
              "runtime symbol '" + sym +
                  "' is not in the RtFn table (add the runtime entry + src/ir_rtfn*.h first, "
                  "or fix @native(\\\"...\\\"))");
    }
}
}  // namespace detail


// ── 对外接口（解析部分）──────────────────────────────────────────────
// 只有 load() 在这里：它需要完整的 pydecl 解析链；其余对外函数在
// native_sigs.cpp（数据模型 → 编译器视图）。

// ── 对外接口 ──────────────────────────────────────────────────────────

// 读并解析 <stdlib>/sigs/<模块路径>.pysig（Python 语法）。没有声明文件返回
// nullptr（调用方退回硬编码）。有文件但内容不合法 → 打印 <文件>:<行>: <msg>
// 后退出（绝不静默跳过）。
const ModuleSig* load(const std::string& module) {
    struct Cache {
        std::map<std::string, std::unique_ptr<ModuleSig>> hit;
        std::set<std::string> miss;
    };
    // P1-C2：纯解析缓存（.pysig → ModuleSig），改线程私有。返回值指针只
    // 在线程内使用；每个线程各自解析同一批声明文件，签名内容逐字段相同。
    static thread_local Cache cache;
    if (auto it = cache.hit.find(module); it != cache.hit.end()) return it->second.get();
    if (cache.miss.count(module)) return nullptr;
    // 模块名即路径：非法名字（空段 / .. / 绝对路径 / 非法字符）直接报错。
    if (!detail::valid_module_name(module))
        detail::fatal(detail::sigs_dir().string(), 0,
                      "invalid module name '" + module +
                          "' (a signature module's name is its path under stdlib/sigs/, "
                          "e.g. os.path → os/path.pysig)");
    const std::string path = detail::sig_path(module);
    std::error_code ec;
    if (!std::filesystem::is_regular_file(path, ec)) {
        cache.miss.insert(module);
        return nullptr;
    }
    // 路径防护（纵深防御）：解析出的真实路径必须仍在 stdlib/sigs/ 下，
    // 防止符号链接把声明目录指到别处（名字校验已经挡了 .. 穿越）。
    {
        auto root = std::filesystem::weakly_canonical(detail::sigs_dir(), ec);
        auto real = std::filesystem::weakly_canonical(path, ec);
        if (ec || root.empty() || real.string().rfind(root.string() + "/", 0) != 0)
            detail::fatal(path, 0, "declaration file resolves outside stdlib/sigs/ (module '" +
                                       module + "')");
    }
    std::unique_ptr<Module> ast;
    ModuleSig ms;
    try {
        ast = pydecl::parse_file(path);
        DeclAnnotationParser ap(path);  // 只用来解析注解，不跑 check
        detail::DeclParser dp(path, ap);
        ms = dp.parse(*ast, module);
    } catch (const pydecl::Error& e) {
        detail::fatal(path, e.line, e.msg);
    }
    detail::resolve_rt_symbols(ms);
    auto out = std::make_unique<ModuleSig>(std::move(ms));
    auto* raw = out.get();
    cache.hit[module] = std::move(out);
    return raw;
}

}  // namespace nativesig
}  // namespace pyadamas
