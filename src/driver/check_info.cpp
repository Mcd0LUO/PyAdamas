// driver/check_info.cpp —— check 模式的模块接口拍平（R53：从 check.cpp 拆出）
//
// 纯代码移动（函数体逐字节不变）：check_build_info 只依赖 TypeChecker 的
// 检查结果与接口数据模型，不需要词法/语法/契约/编解码链，单独成 TU 后
// 编辑接口拍平逻辑的单编成本远低于原来的整个 check.cpp。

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

#include "common/pa_format.h"
#include "ir/module.h"
#include "typecheck/typecheck.h"

namespace pyadamas {
namespace check_detail {


// 把某个模块的类型检查结果压成扁平 ModuleInfo（类方法/字段按 MRO 拍平），
// 和 build_unit 的接口导出逻辑保持一致，但不做编解码归一。
pyadamas::ModuleInfoPtr check_build_info(pyadamas::TypeChecker& tc,
                                          const std::string& runtime_name) {
    auto info = std::make_shared<pyadamas::ModuleInfo>();
    auto* sc = tc.module_scope();
    if (!sc) return info;
    for (auto& [name, sym] : sc->vars) {
        if (sym.ty && sym.ty->kind == pyadamas::TyKind::Class && sym.ty->cls) {
            const pyadamas::ClassInfo* cls = sym.ty->cls;
            if (cls->imported()) {
                pyadamas::ImportedClass ic;
                ic.cls = std::shared_ptr<pyadamas::ClassInfo>(const_cast<pyadamas::ClassInfo*>(cls), [](pyadamas::ClassInfo*){});
                ic.module = cls->origin_module;
                ic.qualname = cls->origin_qualname;
                info->classes[name] = std::move(ic);
                continue;
            }
            // 扁平类：字段按根→派生拍平，方法按最终槽位。
            std::vector<const pyadamas::ClassInfo*> chain;
            for (auto* cp = cls; cp; cp = cp->base) chain.push_back(cp);
            auto flat = std::make_shared<pyadamas::ClassInfo>();
            flat->name = name;
            flat->complete = true;
            flat->has_init = cls->has_init;
            flat->open = cls->is_open();
            flat->is_exception_class = cls->is_exception_class;
            flat->is_rich_exception = cls->is_rich_exception;
            flat->exc_parent = cls->exc_parent;
            // A8-4：enum 标记与成员表（与 build.cpp 的扁平导出口径一致）。
            flat->is_enum = cls->is_enum;
            flat->enum_members = cls->enum_members;
            // 动态属性槽（setattr/vars 开出来的运行期 dict）：接口必须一起带过去，
            // 否则 check 会比 build 更严 —— argparse.Namespace 这类「成员在运行期
            // 才存在」的类会误报 "'Namespace' object has no attribute 'input'"
            // （0.484 pya-lsp 缺口 2 的误杀，3 个 tests/run 用例回归）。
            flat->needs_dict = cls->needs_dict;
            // P4（dynattr）：CPython 动态属性协议（解析槽 + float 返回位）。
            // check 侧接口要和 build 侧同口径，否则 check --imports 与 build
            // 对同一个类会看到不同的成员面。
            flat->getattr_slot = cls->getattr_slot;
            flat->getattribute_slot = cls->getattribute_slot;
            flat->getattr_ret_float = cls->getattr_ret_float;
            flat->getattribute_ret_float = cls->getattribute_ret_float;
            for (auto it = chain.rbegin(); it != chain.rend(); ++it)
                for (auto& f : (*it)->fields) flat->fields.push_back(f);
            if (const auto* ma = cls->match_args_of()) flat->match_args = *ma;
            else flat->match_args = cls->match_args;
            std::map<std::string, pyadamas::MethodInfo> by_key;
            std::map<std::string, std::vector<int>> key_slots;
            std::vector<const pyadamas::ClassInfo*> mro(cls->mro.begin(), cls->mro.end());
            if (mro.empty()) mro.push_back(cls);
            // A8-3：类属性（与 build.cpp 的扁平导出同一口径，check 侧也不能少，
            // 否则 check 比 build 严：mod.C.X 在 check --imports 下误报）。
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
                        a.external_symbol = ca.external_symbol;
                    } else {
                        std::string decl_mod = k->imported() ? k->origin_module : runtime_name;
                        std::string decl_cls = k->imported() ? k->external_name() : k->name;
                        a.external_symbol = pyadamas::module_global_symbol(
                            decl_mod, pa_format("__pa_cattr_{}_{}", decl_cls, ca.name));
                    }
                    flat->class_attrs.push_back(std::move(a));
                }
            }
            for (const pyadamas::ClassInfo* k : mro) {
                if (!k) continue;
                for (auto& m : k->methods) {
                    if (!m.call_sig) continue;
                    std::string key = pyadamas::method_slot_key(m.name, m.kind);
                    auto& v = key_slots[key];
                    if (std::find(v.begin(), v.end(), m.slot) == v.end()) v.push_back(m.slot);
                    for (int a : m.aliases)
                        if (std::find(v.begin(), v.end(), a) == v.end()) v.push_back(a);
                    if (!by_key.count(key)) by_key[key] = m;
                }
            }
            for (auto& [key, m] : by_key) {
                pyadamas::MethodInfo nm;
                nm.name = m.name;
                nm.kind = m.kind;
                nm.slot = m.slot;
                for (int slot : key_slots[key])
                    if (slot != m.slot) nm.aliases.push_back(slot);
                nm.call_sig = m.call_sig;
                nm.sig = m.call_sig;
                // 0.536：装饰标记（check 侧接口也要带，否则 check 会放行、build 才报）。
                nm.decorated = m.decorated;
                flat->methods.push_back(std::move(nm));
            }
            for (size_t mi = 0; mi < flat->methods.size(); ++mi) {
                pyadamas::MethodInfo& m = flat->methods[mi];
                if (!m.is_accessor()) continue;
                auto& pi = flat->properties[m.name];
                pi.owner = flat.get();
                switch (m.kind) {
                    case pyadamas::MethodKind::PropertyGetter: pi.getter = static_cast<int>(mi); break;
                    case pyadamas::MethodKind::PropertySetter: pi.setter = static_cast<int>(mi); break;
                    case pyadamas::MethodKind::PropertyDeleter: pi.deleter = static_cast<int>(mi); break;
                    default: break;
                }
            }
            flat->origin_module = runtime_name;
            flat->origin_qualname = runtime_name + "." + name;
            // 祖先链：本地类按 C3 MRO 拍平，导入类沿用它的 origin。
            for (const pyadamas::ClassInfo* k : cls->mro) {
                if (!k || k == cls) continue;
                pyadamas::ClassAncestor a;
                if (k->imported()) { a.module = k->origin_module; a.name = k->external_name(); a.qualname = k->origin_qualname; }
                else { a.module = runtime_name; a.name = k->name; a.qualname = runtime_name + "." + k->name; }
                bool dup = false;
                for (auto& e : flat->ext_ancestors)
                    if (e.module == a.module && e.name == a.name) { dup = true; break; }
                if (!dup) flat->ext_ancestors.push_back(std::move(a));
            }
            pyadamas::ImportedClass ic;
            if (auto* im = flat->method("__init__"); im && im->call_sig) ic.ctor_sig = im->call_sig;
            if (!ic.ctor_sig) ic.ctor_sig = std::make_shared<pyadamas::FuncInfo>();
            ic.cls = flat;
            ic.module = runtime_name;
            ic.qualname = flat->origin_qualname;
            info->classes[name] = std::move(ic);
            continue;
        }
        info->globals[name] = sym.ty;
    }
    info->globals["__name__"] = pyadamas::t_str();
    info->globals["__file__"] = pyadamas::t_str();
    return info;
}

}  // namespace check_detail
}  // namespace pyadamas
