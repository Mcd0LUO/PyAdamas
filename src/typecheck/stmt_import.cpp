// typecheck/stmt_forms.cpp —— stmt 按语句形态拆分
#include "typecheck/builtin_sigs.h"
#include "typecheck/typecheck.h"

#include <algorithm>
#include <filesystem>
#include <set>

#include "model/module_info.h"
#include "common/pa_format.h"
#include <optional>
#include <unordered_map>
#include <climits>

namespace pyadamas {

void TypeChecker::stmt_import(Import& im) {
        for (auto& al : im.names) {
            std::string bind = al.asname.empty() ? al.name : al.asname;
            if (auto pos = bind.find('.'); pos != std::string::npos) bind = bind.substr(0, pos);
            if (!module_lookup_) {
                // 单文件 check：import 没建模，保持前端宽松。
                declare(bind, t_unknown(), im.line);
                unsupported.push_back("import");
                continue;
            }
            if (al.name.find('.') != std::string::npos && al.asname.empty()) {
                if (lenient_imports_) {
                    declare(bind, t_unknown(), im.line);
                    unsupported.push_back("import");
                    continue;
                }
                err(im.line, im.col,
                    "dotted import needs 'as name' (or use from ... import)");
                continue;
            }
            if (al.name == "python" || al.name.starts_with("python.")) {
                err(im.line, im.col,
                    "use 'from python import <module>' instead of 'import python'");
                continue;
            }
            ModuleInfoPtr info = module_lookup_(al.name);
            if (info) {
                cur_->modules[bind] = std::move(info);
            } else {
                declare(bind, t_unknown(), im.line);
                unsupported.push_back("import");
            }
        }
        return;
    }

void TypeChecker::stmt_cimport(CImport& ci) {
        std::string dir = std::filesystem::path(file_).parent_path().string();
        for (auto& al : ci.names) {
            std::string bind = al.asname;
            if (bind.empty()) {
                auto dot = al.name.rfind('.');
                bind = dot == std::string::npos ? al.name : al.name.substr(dot + 1);
            }
            if (lookup(bind)) {
                err(ci.line, ci.col,
                    pa_format("name '{}' is already defined in this module", bind));
                continue;
            }
            if (cmodules_.count(bind)) {
                err(ci.line, ci.col,
                    pa_format("cimport name '{}' is already defined", bind));
                continue;
            }
            std::string load_err;
            auto decl = load_cpya(al.name, dir, cinclude_dirs_, load_err);
            if (!decl) {
                err(ci.line, ci.col, load_err);
                continue;
            }
            auto shared = std::make_shared<CImportDecl>(std::move(*decl));
            std::unordered_map<std::string, StructInfo*> cmap;
            for (auto& cs : shared->structs) {
                auto it = structs_.find(cs.name);
                if (it != structs_.end()) {
                    // 同名 struct 必须来自另一个 cimport 且布局一致；
                    // 与 .pya struct 冲突时不能悄悄用错布局。
                    if (!it->second->c_struct || it->second->size != cs.size ||
                        it->second->align != cs.align) {
                        err(ci.line, ci.col,
                            pa_format("struct '{}' is already defined", cs.name));
                    }
                    cmap[cs.name] = it->second;
                    continue;
                }
                StructInfo* st = build_cstruct(cs);
                structs_[cs.name] = st;
                // 允许在 PyAdamas 里按字段构造 C 结构体（DivT(7, 3)）；
                // 已有同名符号时不覆盖。
                if (!lookup(cs.name))
                    module_->vars[cs.name] = Symbol{mk_struct(st), ci.line, true, false};
                cmap[cs.name] = st;
            }
            auto cty = [&](CKind k, const std::string& sname) -> TypePtr {
                if (!sname.empty()) {
                    auto it = cmap.find(sname);
                    if (it != cmap.end()) {
                        if (k == CKind::Ptr) return mk_optional(mk_struct_ptr(it->second));
                        if (k == CKind::Struct) return mk_struct(it->second);
                    }
                }
                return ckind_type(k);
            };
            for (auto& ex : shared->externs) {
                auto fi = std::make_shared<FuncInfo>();
                fi->name = ex.py_name;
                fi->is_extern = true;
                fi->ret_declared = true;
                fi->ret_known = true;
                fi->ret = cty(ex.ret, ex.ret_struct);
                if (ex.ret == CKind::Ptr && ex.ret_elem != CKind::None && fi->ret)
                    fi->ret->celem = ex.ret_elem;
                if (ex.varargs) {
                    fi->varargs = true;
                    fi->vararg_ty = t_unknown();
                }
                for (auto& p : ex.params) {
                    Param pm;
                    pm.name = p.name;
                    pm.ty = cty(p.kind, p.ptr_struct);
                    if (p.kind == CKind::Ptr && p.ptr_elem != CKind::None && pm.ty)
                        pm.ty->celem = p.ptr_elem;
                    if (p.kind == CKind::Ptr) {
                        pm.cptr = true;
                        pm.cptr_elem = p.ptr_elem;
                        // 所有结构体指针都不接受 list/bytes 缓冲区。
                        pm.cptr_opaque = p.opaque || !p.ptr_struct.empty();
                    }
                    fi->pos.push_back(std::move(pm));
                }
                extern_by_fn_[fi.get()] = &ex;
                extern_fns_[&ex] = std::move(fi);
            }
            cmodules_[bind] = std::move(shared);
        }
        return;
    }

void TypeChecker::stmt_import_from(ImportFrom& im) {
        // from c import X：免写直调。X 绑定成「惰性 C 函数」——没有 .cpya
        // 声明，参数编组由调用点实参类型推断，返回类型按推断/标注，符号
        // 在运行期经 dlsym(RTLD_DEFAULT) 解析。调用方对 ABI 负责。
        if (im.level == 0 && im.module == "c") {
            for (auto& al : im.names) {
                if (al.name == "*") {
                    err(im.line, im.col,
                        "'from c import *' is not supported; import C symbols explicitly");
                    continue;
                }
                std::string bind = al.asname.empty() ? al.name : al.asname;
                // 名字可能已被 hoist_module_bindings 预绑定成 unknown 占位，
                // 与普通 from-import 一样直接 declare 覆盖。
                auto fi = std::make_shared<FuncInfo>();
                fi->name = bind;
                fi->c_lazy = true;
                fi->c_symbol = al.name;
                fi->is_extern = true;
                fi->varargs = true;  // 参数个数/种类由调用点决定
                fi->vararg_ty = t_unknown();
                fi->ret_known = false;
                auto ft = new_ty(TyKind::Func);
                ft->fn = fi;
                declare(bind, ft, im.line);
            }
            return;
        }
        if (!module_lookup_) {
            for (auto& al : im.names) {
                std::string bind = al.asname.empty() ? al.name : al.asname;
                if (bind == "*") {
                    star_import_ = true;
                    continue;
                }
                declare(bind, t_unknown(), im.line);
            }
            unsupported.push_back("import");
            return;
        }
        if (im.level != 0 || im.module.empty()) {
            // 相对导入在 check 模式下没有包上下文；lenient 时声明成
            // unknown 放过，交给 build 阶段的完整 import 图。
            if (lenient_imports_) {
                for (auto& al : im.names) {
                    std::string bind = al.asname.empty() ? al.name : al.asname;
                    if (bind == "*") { star_import_ = true; continue; }
                    declare(bind, t_unknown(), im.line);
                }
                unsupported.push_back("relative import");
                return;
            }
            err(im.line, im.col, "relative imports are not supported yet");
            return;
        }
        if (im.names.size() == 1 && im.names[0].name == "*") {
            ModuleInfoPtr info = module_lookup_(im.module);
            if (info && info->cpy_proxy) {
                err(im.line, im.col, "from python import * is not supported");
                return;
            }
            if (!info) {
                star_import_ = true;
                unsupported.push_back("import");
                return;
            }
            for (auto& [n, ty] : info->globals)
                if (!n.empty() && n[0] != '_') declare(n, ty, im.line);
            for (auto& [n, ic] : info->classes) {
                if (n.empty() || n[0] == '_') continue;
                declare(n, mk_class(ic.cls.get()), im.line);
                class_obj_names_.insert(n);
            }
            return;
        }
        ModuleInfoPtr info = module_lookup_(im.module);
        if (info && info->cpy_proxy) {
            // from python import <module> [as alias]：绑定 CPython 模块代理。
            // 代理没有签名表，属性/调用按 unknown 放行（expr / call_forms）。
            for (auto& al : im.names) {
                std::string bind = al.asname.empty() ? al.name : al.asname;
                ModuleInfoPtr child = module_lookup_(im.module + "." + al.name);
                if (!child) {
                    err(im.line, im.col,
                        pa_format("cannot resolve CPython module '{}'", al.name));
                    continue;
                }
                cur_->modules[bind] = std::move(child);
            }
            return;
        }
        for (auto& al : im.names) {
            std::string bind = al.asname.empty() ? al.name : al.asname;
            if (!info) {
                declare(bind, t_unknown(), im.line);
                unsupported.push_back("import");
                continue;
            }
            if (auto ci = info->classes.find(al.name); ci != info->classes.end()) {
                declare(bind, mk_class(ci->second.cls.get()), im.line);
                class_obj_names_.insert(bind);
                continue;
            }
            auto it = info->globals.find(al.name);
            if (it == info->globals.end()) {
                if (auto child = module_lookup_(im.module + "." + al.name)) {
                    cur_->modules[bind] = std::move(child);
                    continue;
                }
                if (!reject_message(im.module, al.name).empty()) {
                    err_member(im.module, al.name, im.line, im.col);
                } else if (lenient_imports_) {
                    unsupported.push_back("import attribute");
                } else {
                    err_member(im.module, al.name, im.line, im.col);
                }
                declare(bind, t_unknown(), im.line);
                continue;
            }
            if (info->builtin && info->name == "asyncio")
                native_aliases_[bind] = NativeAlias{info->name, al.name, it->second};
            declare(bind, it->second, im.line);
        }
        return;
    }


}  // namespace pyadamas
