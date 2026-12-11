// cimport/native_sigs.cpp —— 声明式原生签名的编译器侧 TU（R39 拆自同名单 TU）
//
// 职责：ModuleSig（数据模型，见 cimport/native_sigs_impl.h）→ 编译器视图：
//   * declared_class_type：声明类 → TyKind（这一层只能留在 C++，见下）；
//   * make_func_info：一条声明 → FuncInfo；
//   * 对外接口：class_info / class_has_method / module_info / func_rtfn /
//     find_const / is_declared / describe（接口声明见 cimport/native_sigs.h）。
//
// 本 TU 只依赖数据模型头（typecheck/types.h / ir/ops.h / model/module_info.h /
// common/type.h），不依赖 pydecl / syntax / annotation：改这里的映射/接口时
// 不需要重编解析 TU（R38b 的 inline 链下沉收益保持）。load() 在
// native_sigs_parse.cpp，跨 TU 调用（外部符号，不再内联进每个调用点）。
#include "cimport/native_sigs.h"

#include <map>
#include <memory>
#include <optional>
#include <string>
#include <utility>
#include <vector>

#include "common/type.h"
#include "cimport/native_sigs_impl.h"
#include "model/module_info.h"

namespace pyadamas {
namespace nativesig {

namespace {

// ── 原生类：声明 → 编译器类型 / FuncInfo 表 ───────────────────────────
//
// 声明类没法表达「对象类型种类」：random.Random 的对象在编译器里是
// TyKind::Random（和 t_int/t_list 一样是内建类型）。这一层映射属于编译器，
// 在这里登记；声明负责方法表与构造签名。新增原生类时在这里加一行。
TypePtr declared_class_type(const std::string& module, const std::string& cls) {
    if (module == "random" && cls == "Random") return t_random();
    if (module == "re" && cls == "Pattern") return t_regex();
    if (module == "re" && cls == "Match") return t_match();
    // datetime.date / datetime.datetime 共用 TyKind::DateTime（见 TyKind 枚举注释）。
    if (module == "datetime" && (cls == "date" || cls == "datetime")) return new_ty(TyKind::DateTime);
    if (module == "datetime" && cls == "timedelta") return new_ty(TyKind::TimeDelta);
    if (module == "collections" && cls == "deque") return new_ty(TyKind::Deque);
    if (module == "pathlib" && cls == "Path") return new_ty(TyKind::Path);
    return t_unknown();
}

// .pysig 的一条声明 → FuncInfo（函数/方法/构造器共用）。
FuncInfoPtr make_func_info(const SigFunc& f, const std::string& qname) {
    auto fi = std::make_shared<FuncInfo>();
    fi->name = qname;
    fi->native_sig = true;  // R16：check 模式缺信息时按 unknown 放行的依据
    auto add = [&](const SigParam& p, bool kwonly) {
        Param pp;
        pp.name = p.name;
        pp.ty = p.ty;
        pp.has_default = p.has_default;
        if (p.has_default) pp.default_lit = p.def;
        pp.kwonly = kwonly;
        return pp;
    };
    for (auto& p : f.pos) fi->pos.push_back(add(p, false));
    for (auto& p : f.kwonly) fi->kwonly.push_back(add(p, true));
    fi->varargs = f.varargs;
    fi->vararg_name = f.vararg_name;
    fi->vararg_ty = f.vararg_ty;
    fi->kwargs = f.kwargs;
    fi->kwarg_name = f.kwarg_name;
    fi->kwarg_ty = f.kwarg_ty;
    // @ret_specialized：ret 固定 unknown、ret_known=false（与硬编码路径逐字段一致）。
    fi->ret = f.ret_specialized ? new_ty(TyKind::Unknown) : f.ret;
    fi->ret_known = !f.ret_specialized;
    fi->ret_specialized = f.ret_specialized;
    return fi;
}

}  // namespace

// 声明类的完整信息（构造器 + 方法表）。没有该类的声明返回 nullptr。
const NativeClass* class_info(const std::string& module, const std::string& cls) {
    // P1-C2：纯缓存，线程私有（返回的 NativeClass* 只在当次调用/同线程内用）。
    static thread_local std::map<std::string, std::unique_ptr<NativeClass>> cache;
    const std::string key = module + "." + cls;
    if (auto it = cache.find(key); it != cache.end()) return it->second.get();
    const ModuleSig* ms = load(module);
    if (!ms) return nullptr;
    const SigClass* sc = nullptr;
    for (auto& c : ms->classes)
        if (c.name == cls) {
            sc = &c;
            break;
        }
    if (!sc) return nullptr;
    auto out = std::make_unique<NativeClass>();
    out->module = module;
    out->name = cls;
    if (sc->has_init) out->init = make_func_info(sc->init, key);
    for (auto& m : sc->methods) out->methods[m.name] = make_func_info(m, key + "." + m.name);
    auto* raw = out.get();
    cache[key] = std::move(out);
    return raw;
}

bool class_has_method(const std::string& module, const std::string& cls,
                             const std::string& method) {
    const NativeClass* c = class_info(module, cls);
    return c && c->methods.count(method) > 0;
}

// 声明 → ModuleInfo（签名表）。没有声明文件返回 nullptr，调用方退回硬编码。
// 返回的对象被缓存，与 builtin_module 的旧缓存语义一致（同一 ModuleInfoPtr）。
ModuleInfoPtr module_info(const std::string& module) {
    // P1-C2：线程私有签名缓存。与 builtin_module 的线程私有缓存配套使用：
    // 同一线程里生成的 ModuleInfo 只引用该线程解析出的 Type/FuncInfo。
    static thread_local std::map<std::string, ModuleInfoPtr> cache;
    auto it = cache.find(module);
    if (it != cache.end()) return it->second;
    const ModuleSig* ms = load(module);
    if (!ms) return nullptr;
    auto info = std::make_shared<ModuleInfo>();
    info->name = ms->module;
    info->builtin = true;
    for (auto& f : ms->funcs) {
        if (!f.reject_msg.empty()) {
            info->rejects[f.name] = f.reject_msg;
            continue;
        }
        // 名字按硬编码惯例带模块前缀（"random.choice"）：typecheck 的
        // check_args 对 random./itertools./operator./collections./json. 前缀的
        // 函数有「返回类型随实参特化」的专用分派；不带前缀会退化成 unknown。
        auto fi = make_func_info(f, module + "." + f.name);
        auto t = new_ty(TyKind::Func);
        t->fn = std::move(fi);
        info->globals[f.name] = std::move(t);
    }
    for (auto& c : ms->consts) info->globals[c.name] = c.ty;
    // 原生类：类名作为构造器函数进 globals（random.Random(42)），
    // 返回类型由编译器按类名映射（declared_class_type）；方法表由
    // class_info() 提供，供 typecheck 的方法分派使用。
    for (auto& c : ms->classes) {
        FuncInfoPtr ctor;
        if (c.has_init) {
            ctor = make_func_info(c.init, module + "." + c.name);
        } else {
            ctor = std::make_shared<FuncInfo>();
            ctor->name = module + "." + c.name;
        }
        ctor->ret = declared_class_type(module, c.name);
        ctor->ret_known = true;
        auto t = new_ty(TyKind::Func);
        t->fn = std::move(ctor);
        info->globals[c.name] = std::move(t);
    }
    cache[module] = info;
    return info;
}
// 模块成员 → RtFn。没有声明 / 没有这个成员返回 nullopt（调用方继续走硬编码）。
// 类名也算成员：取它的构造器符号（random.Random → pa_random_new）。
std::optional<RtFn> func_rtfn(const std::string& module, const std::string& member) {
    const ModuleSig* ms = load(module);
    if (!ms) return std::nullopt;
    if (const SigFunc* f = ms->find_func(member)) return f->fn;
    if (const SigClass* c = ms->find_class(member); c && c->has_init) return c->init.fn;
    return std::nullopt;
}

// 声明的模块常量（值 + 类型）。没有则 nullptr。
const SigConst* find_const(const std::string& module, const std::string& member) {
    const ModuleSig* ms = load(module);
    if (!ms) return nullptr;
    return ms->find_const(member);
}

// 这个模块是否由声明文件驱动（已迁移 / 新模块）。诊断与文档用。
bool is_declared(const std::string& module) { return load(module) != nullptr; }

// 人类可读的转储（自测与调试用；不进编译主路径）。
std::string describe(const ModuleSig& ms) {
    std::string out = "module " + ms.module + " (" + ms.path + ")\n";
    for (auto& f : ms.funcs)
        out += "  def " + f.name + " -> " + f.rt_symbol + " (" + std::to_string(f.pos.size()) +
               " pos) -> ret\n";
    for (auto& c : ms.consts) out += "  const " + c.name + "\n";
    return out;
}

}  // namespace nativesig
}  // namespace pyadamas
