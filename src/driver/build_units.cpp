// driver/build_units.cpp —— 单模块构建的 front 阶段
//
// 从 driver/build.cpp 拆出（文件规模闸门；纯代码移动，行为不变）：
//   * program_module：模块接口查找（Program 单元 / 内建表 / 原生声明）；
//   * build_unit_front：类型检查 + 模块接口定稿（早期接口字节 + hash）。
#include "driver/build_units.h"

#include <cstdio>
#include <cstdlib>
#include <memory>
#include <set>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

#include "common/pa_format.h"
#include "driver/build_merge.h"
#include "driver/modules.h"
#include "driver/util.h"
#include "ir/module.h"
#include "ir/module_io.h"  // encode/decode_module_interface（R10 头拆分）
#include "typecheck/contract.h"
#include "typecheck/builtin_sigs.h"  // builtin_module（R52：build.h 不再传递包含它）
#include "typecheck/dict_demand.h"
#include "typecheck/typecheck.h"

namespace pyadamas {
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

UnitStage build_unit_front(Program& p, ModuleUnit& u, bool emit_object, bool entry_ir,
                           bool early_iface, std::string* early_iface_bytes, UnitTiming& tm) {
    const UnitTimeNs t0 = unit_now_ns();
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
    const UnitTimeNs t1 = unit_now_ns();
    tm.t0 = t0;
    tm.t1 = t1;
    // P4-S2b：第二轮 front 的预置需求集（全局合并后的最终 needs_dict）。在
    // 诊断判定之前把「本模块定义、但由别模块 front/lower 提出」的需求置位，
    // 这样本轮 typecheck 的读点（expr_attr / stmt / builtin 的 needs_dict 门）
    // 与最终布局一致，不会因第一轮尚未合并而误报 E2001。
    if (const DictDemandSet* preset = dict_demand::preset(); preset != nullptr) {
        for (const auto& [dmod, dname] : *preset) {
            if (dmod != u.name) continue;
            auto cit = tc->classes().find(dname);
            if (cit == tc->classes().end() || !cit->second || cit->second->imported())
                continue;
            cit->second->needs_dict = true;
        }
    }
    if (!tc->diags().empty()) {
        for (auto& d : tc->diags()) report(u.path, u.source, d.line, d.col, d.msg, d.code);
        // --json-diagnostics：stderr 只允许诊断 JSON 行，计数摘要不输出。
        if (!pyadamas::json_diagnostics())
            pyadamas::diag_write(pa_format("{} error{} in {}\n", tc->diags().size(),
                                           tc->diags().size() == 1 ? "" : "s", u.path));
        return UnitStage::kError;
    }
    // 0.868（M1）：静态边界契约（opt-in：PYADAMAS_STRICT_CONTRACT=1）。
    // 0.870：入口模块没有导出面，契约只检查库模块。
    if (!u.is_entry && pyadamas::contract_mode() &&
        !(pyadamas::path_under_stdlib(u.path) &&
          !std::getenv("PYADAMAS_STRICT_CONTRACT_DEPS"))) {
        auto contract_errors = pyadamas::check_module_contract(*tc, u.ast.get());
        if (!contract_errors.empty()) {
            for (const auto& m : contract_errors) report(u.path, u.source, 0, 0, m, "E4002");
            if (!pyadamas::json_diagnostics())
                pyadamas::diag_write(pa_format("{} error{} in {}\n", contract_errors.size(),
                                               contract_errors.size() == 1 ? "" : "s", u.path));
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
                // P4（dynattr）：CPython 动态属性协议的解析槽必须跟着接口走，
                // 否则导入方只能看到「方法名」而拿不到子类继承来的实现槽。
                flat->getattr_slot = cls->getattr_slot;
                flat->getattribute_slot = cls->getattribute_slot;
                flat->getattr_ret_float = cls->getattr_ret_float;
                flat->getattribute_ret_float = cls->getattribute_ret_float;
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
                                                   slot, name, sit->second, key),
                                        "E5001");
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
                   pa_format("cannot encode module interface: {}", bytes.error()), "E4004");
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
                   pa_format("cannot decode module interface: {}", norm.error()), "E4004");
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
                   pa_format("cannot export module interface: {}", bytes.error()), "E4004");
            return UnitStage::kError;
        }
        info->interface_hash = pyadamas::hex64(pyadamas::fnv1a64(*bytes));
        *early_iface_bytes = std::move(*bytes);
    }
    if (!emit_object && !entry_ir) return UnitStage::kDone;
    if (entry_ir && !u.is_entry) return UnitStage::kDone;
    return UnitStage::kEmit;
}

// ── P2-S2：全局 needs_dict 需求合并（方案 A 第一版，从 build.cpp 拆出）──
//
// 串行默认路径的可见性规则是「p.order 中更早模块的 front/lower 写，对更晚模块
// 可见」；p.order 是依赖后序（定义模块在导入方之前），所以导入方 front 的写
// 永远回传不到定义模块的 lower 布局（docs/arch/16-parallel-design.md §2c）。
// 本函数把各模块 front/lower 阶段收集到的需求（typecheck/dict_demand.h）做一次全局
// 单调合并：
//   1) 定义模块的本地 ClassInfo 置位 —— 决定它 lower 时 collect_classes 的
//      dict_off（这是串行路径拿不到的那部分）；
//   2) 所有模块接口里 origin 匹配的 flat 记录置位 —— 定义模块自己 + 二段导入
//      的再导出副本；定义模块 finish 阶段会用置位后的 info 重新编码接口字节。
// 只做 false→true；遍历 std::set（按 (模块, 类名) 排序），与模块调度无关。
void collect_dict_demands(Program& p, DictDemandSet& out) {
    for (ModuleUnit* u : p.order) {
        for (const auto& k : u->front_dict_demands) out.insert(k);
        u->front_dict_demands.clear();
        for (const auto& k : u->lower_dict_demands) out.insert(k);
        u->lower_dict_demands.clear();
    }
}

bool merge_dict_demands(Program& p) {
    DictDemandSet demands;
    collect_dict_demands(p, demands);
    return merge_dict_demands(p, demands);
}

bool merge_dict_demands(Program& p, const DictDemandSet& demands) {
    size_t local_hits = 0;
    size_t unmerged = 0;
    for (const auto& [dmod, dname] : demands) {
        auto it = p.units.find(dmod);
        if (it == p.units.end() || !it->second || !it->second->tc) {
            // 定义模块不在本程序（原生/内建接口）：没有本地布局可回传。
            ++unmerged;
            continue;
        }
        const auto& classes = it->second->tc->classes();
        auto cit = classes.find(dname);
        if (cit == classes.end() || !cit->second || cit->second->imported()) {
            // 导出名与定义名不同（别名导出）等情况：无法定位本地布局，保持
            // 串行语义（不置位），只计数。
            ++unmerged;
            continue;
        }
        cit->second->needs_dict = true;
        ++local_hits;
    }
    size_t flat_hits = 0;
    for (ModuleUnit* u : p.order) {
        if (u->is_entry || !u->info) continue;
        for (auto& [bind, ic] : u->info->classes) {
            (void)bind;
            if (!ic.cls || !ic.cls->imported()) continue;
            for (const auto& [dmod, dname] : demands) {
                if (ic.cls->origin_module != dmod || ic.cls->external_name() != dname)
                    continue;
                if (!ic.cls->needs_dict) {
                    ic.cls->needs_dict = true;
                    ++flat_hits;
                }
                break;
            }
        }
    }
    if (p.verbose)
        std::fprintf(stderr,
                     "note: dict merge: %zu demands, %zu local layouts, %zu flat records, "
                     "%zu unmerged\n",
                     demands.size(), local_hits, flat_hits, unmerged);
    return true;
}

}  // namespace pyadamas
