// typecheck/call_forms.cpp —— call 按被调表达式形态拆分
#include "typecheck/typecheck.h"
#include <cstdio>

#include "common/re_groups.h"

#include "model/module_info.h"
#include "common/pa_format.h"

namespace pyadamas {

TypePtr TypeChecker::call_name(Name& n, Call& c) {
        if (n.id == "super" && !lookup("super")) {
            if (!cur_class_) {
                // 类方法上下文丢失（常见于导入基类的类体被延迟/分片检查）
                // 时，super() 静态无法解析；conservative 求值实参后放行。
                for (auto& arg : c.args) expr(*arg);
                for (auto& kw : c.keywords) expr(*kw.value);
                return t_unknown();
            }
            if (c.keywords.empty() && c.args.size() == 2) {
                // super(Cls, self)：Cls 是当前类时等价于零参 super()。
                // 只接受当前类的名字作第一参，展开后按零参 super 处理。
                Expr* fst = c.args[0].get();
                const std::string* cname = nullptr;
                if (fst->kind == ExprKind::Name)
                    cname = &static_cast<Name*>(fst)->id;
                else if (fst->kind == ExprKind::Constant) {
                    auto& cc = static_cast<Constant&>(*fst);
                    if (cc.ck == Constant::CK::Str) cname = &cc.s;
                }
                if (cname && *cname == cur_class_->name) {
                    expr(*c.args[1]);  // 求值 self，保留副作用
                    return t_unknown();
                }
                err(c.line, c.col,
                    "two-argument super() is only supported for the current class");
                for (auto& arg : c.args) expr(*arg);
                return t_unknown();
            }
            if (!c.args.empty() || !c.keywords.empty()) {
                err(c.line, c.col,
                    "only zero-argument super() is supported inside a method");
                for (auto& arg : c.args) expr(*arg);
                for (auto& kw : c.keywords) expr(*kw.value);
                return t_unknown();
            }
            return t_unknown();
        }
        if (!lookup(n.id) && is_exception_name(n.id)) {
            // 内置异常构造：CPython 允许任意多个位置参（生成 args 元组）
            // 和关键字参。这里只负责求值全部实参并返回异常类型。
            for (auto& arg : c.args) expr(*arg);
            for (auto& kw : c.keywords) expr(*kw.value);
            return mk_exception(n.id);
        }
        if (auto* sym = lookup(n.id);
            sym && sym->ty && sym->ty->kind == TyKind::Class && sym->ty->cls &&
            sym->ty->cls->is_exception_class) {
            const ClassInfo* cls = sym->ty->cls;
            if (const MethodInfo* init = cls->method("__init__"); init && init->call_sig) {
                for (auto& arg : c.args) expr(*arg);
                check_args(init->call_sig, c);
                return mk_class(const_cast<ClassInfo*>(cls));
            }
            for (auto& arg : c.args) expr(*arg);
            for (auto& kw : c.keywords) expr(*kw.value);
            return mk_class(const_cast<ClassInfo*>(cls));
        }
        if (!lookup(n.id) && is_builtin_callable(n.id)) return builtin_call(n.id, c);
        // from asyncio import gather/run/...：别名仍按 asyncio 的调用规则
        // 推断，否则 gather 会退回泛型签名，结果变成 list[unknown]。
        if (auto it = native_aliases_.find(n.id); it != native_aliases_.end()) {
            if (auto* sym = lookup(n.id); sym && sym->ty == it->second.sig &&
                it->second.module == "asyncio")
                if (auto r = asyncio_call(it->second.member, c)) return *r;
        }
        // sizeof / addr 是值类型 struct 的特殊形式：前者是编译期常量，
        // 后者把结构体值变成 ptr[T]，可以交给 C 函数。
        if (!lookup(n.id) && (n.id == "sizeof" || n.id == "addr")) {
            if (!c.keywords.empty()) {
                err(c.line, c.col, pa_format("{}() takes no keyword arguments", n.id), "E2003");
                for (auto& kw : c.keywords) expr(*kw.value);
            }
            if (c.args.size() != 1) {
                err(c.line, c.col, pa_format("{}() takes exactly one argument", n.id), "E2003");
                for (auto& arg : c.args) expr(*arg);
                return n.id == "sizeof" ? t_int() : t_unknown();
            }
            // 0.560：sizeof 也接受 C 类型名（sizeof(int32) / sizeof(ptr[float])），
            // 让「传给 C 的字节数」不用写死魔法数字。
            if (n.id == "sizeof") {
                Expr* arg0 = c.args[0].get();
                if (arg0->kind == ExprKind::Name) {
                    auto& nm = static_cast<Name&>(*arg0);
                    bool found = false;
                    c_type_size(nm.id, &found);
                    if (found) return t_int();
                }
                // ptr[T] 在类型系统里是 8 字节指针
                if (arg0->kind == ExprKind::Subscript) {
                    auto& sub = static_cast<Subscript&>(*arg0);
                    if (auto* bn = dynamic_cast<Name*>(sub.value.get()); bn && bn->id == "ptr")
                        return t_int();
                }
            }
            TypePtr at = expr(*c.args[0]);
            if (n.id == "sizeof") {
                if (!at || at->kind != TyKind::Struct)
                    err(c.args[0]->line, c.args[0]->col,
                        pa_format("sizeof() expects a struct type or value, got '{}'",
                                    type_name(at)));
                return t_int();
            }
            if (at && at->kind == TyKind::Struct) return mk_struct_ptr(at->st);
            if (at && at->kind == TyKind::StructPtr) return at;
            err(c.args[0]->line, c.args[0]->col,
                pa_format("addr() expects a struct value, got '{}'", type_name(at)));
            return t_unknown();
        }
        // 其余名字按普通函数值处理。
        return call_value(c);
    }

TypePtr TypeChecker::call_attr(Attribute& a, Call& c) {
        // 0.484（pya-lsp 缺口 2）：子模块属性链。os.path.join(...) 里的 os.path 是
        // 独立模块（ModuleKind::Native "os.path"），不是 os 的成员；把链展开成完整
        // 模块名，命中就按 from os.path import join 同口径检查（1 个簇，不是特例）。
        {
            Expr* base = a.value.get();
            std::vector<std::string> chain;
            while (auto* ba = dynamic_cast<Attribute*>(base)) {
                chain.push_back(ba->attr);
                base = ba->value.get();
            }
            auto* bn = dynamic_cast<Name*>(base);
            if (bn && !chain.empty()) {
                if (auto mod = lookup_module_alias(bn->id); mod && !mod->cpy_proxy) {
                    std::string full = mod->name;
                    for (auto rit = chain.rbegin(); rit != chain.rend(); ++rit)
                        full += "." + *rit;
                    auto sub = lookup_module_alias(full);
                    if (!sub && module_lookup_) sub = module_lookup_(full);
                    if (sub) {
                        auto sit = sub->globals.find(a.attr);
                        if (sit != sub->globals.end()) {
                            auto st = sit->second;
                            if (st && st->kind == TyKind::Func)
                                return check_args(st->fn, c);
                            TypePtr rt = st ? st : t_unknown();
                            for (auto& arg : c.args) expr(*arg);
                            for (auto& kw : c.keywords) expr(*kw.value);
                            return rt;
                        }
                        // R16：原生子模块签名表未覆盖的成员在 check 模式按
                        // unknown 放行（前端宽、后端严）；实参照常求值。
                        if (sub->builtin && lenient_native()) {
                            for (auto& arg : c.args) expr(*arg);
                            for (auto& kw : c.keywords) expr(*kw.value);
                            return t_unknown();
                        }
                        err_member(full, a.attr, c.line, c.col);
                        return t_unknown();
                    }
                }
            }
        }
        if (auto* vn = dynamic_cast<Name*>(a.value.get())) {
            if (const CImportDecl* cd = cmodule(vn->id)) {
                for (auto& x : cd->externs) {
                    if (x.py_name != a.attr) continue;
                    auto it = extern_fns_.find(&x);
                    if (it == extern_fns_.end()) break;
                    auto ft = new_ty(TyKind::Func);
                    ft->fn = it->second;
                    TypePtr rt = check_args(ft->fn, c);
                    // str 参数在 C 侧是 char*，Optional[str] 可能是 NULL，
                    // 不能隐式收窄成 str。
                    auto check_str_arg = [&](Expr* arg, size_t pi) {
                        if (pi >= ft->fn->pos.size()) return;
                        const TypePtr& pt = ft->fn->pos[pi].ty;
                        TypePtr at = type_of(arg);
                        if (pt && pt->kind == TyKind::Str && at &&
                            at->kind == TyKind::Optional) {
                            err(arg->line, arg->col,
                                pa_format("argument '{}' may be None; declare it as "
                                            "Optional[str] to accept NULL",
                                            ft->fn->pos[pi].name));
                        }
                    };
                    for (size_t i = 0; i < c.args.size(); ++i)
                        check_str_arg(c.args[i].get(), i);
                    for (auto& kw : c.keywords) {
                        for (size_t i = 0; i < ft->fn->pos.size(); ++i)
                            if (ft->fn->pos[i].name == kw.arg) {
                                check_str_arg(kw.value.get(), i);
                                break;
                            }
                    }
                    // 回调参数：实参必须是 PyAdamas 函数，签名按 .cpya 声明校验。
                    auto cb_arg_ty = [](CKind k) -> TypePtr {
                        switch (k) {
                            case CKind::Float: return t_float();
                            case CKind::Bool: return t_bool();
                            case CKind::Int8: return t_i8();
                            case CKind::Int16: return t_i16();
                            case CKind::UInt8: return t_u8();
                            case CKind::UInt16: return t_u16();
                            case CKind::UInt64: return t_u64();
                            default: return t_int();
                        }
                    };
                    auto check_cb = [&](Expr* arg, const CParam& cp) {
                        TypePtr at = type_of(arg);
                        if (!at || at->kind != TyKind::Func || !at->fn) {
                            err(arg->line, arg->col,
                                pa_format("callback '{}' expects a function", cp.name));
                            return;
                        }
                        const FuncInfo& fn = *at->fn;
                        // 0.558：lambda 的形参没有类型，体内 `a[0]` 会按 unknown 降级成通用
                        // 索引（把裸指针当 list 读）→ 段错误。命名函数（含捕获闭包）是正确的，
                        // 所以这里明确拒绝 lambda，给出可执行的替代方案。
                        // lambda 被脱糖成 __pyadamas$lambda_N（形参没有标注，也无从标注）。
                        if (fn.name.rfind("__pyadamas$lambda", 0) == 0) {
                            err(arg->line, arg->col,
                                "lambda cannot be used as a C callback: its parameters have "
                                "no types, so pointer indexing inside it would be "
                                "miscompiled; define a named function with ptr[T] parameters");
                            return;
                        }
                        if (fn.varargs || fn.pos.size() != cp.cb_params.size()) {
                            err(arg->line, arg->col,
                                pa_format("callback '{}' expects {} parameter(s)", cp.name,
                                            cp.cb_params.size()));
                            return;
                        }
                        for (size_t j = 0; j < cp.cb_params.size(); ++j) {
                            TypePtr want = cb_arg_ty(cp.cb_params[j]);
                            TypePtr got = fn.pos[j].ty;
                            if (got && got->kind != TyKind::Unknown && !assignable(want, got)) {
                                err(arg->line, arg->col,
                                    pa_format("callback '{}' parameter {} has type '{}', "
                                                "expected '{}'",
                                                cp.name, j + 1, type_name(got),
                                                type_name(want)));
                                return;
                            }
                        }
                        if (cp.cb_ret != CKind::None && fn.ret &&
                            fn.ret->kind != TyKind::Unknown &&
                            !assignable(cb_arg_ty(cp.cb_ret), fn.ret)) {
                            err(arg->line, arg->col,
                                pa_format("callback '{}' returns '{}', expected '{}'",
                                            cp.name, type_name(fn.ret),
                                            type_name(cb_arg_ty(cp.cb_ret))));
                        }
                    };
                    for (size_t i = 0; i < c.args.size() && i < x.params.size(); ++i)
                        if (x.params[i].kind == CKind::Callback)
                            check_cb(c.args[i].get(), x.params[i]);
                    for (auto& kw : c.keywords)
                        for (size_t i = 0; i < x.params.size(); ++i)
                            if (x.params[i].name == kw.arg &&
                                x.params[i].kind == CKind::Callback)
                                check_cb(kw.value.get(), x.params[i]);
                    return rt;
                }
                // 0.562：.cpya 的 C struct 构造：c.pair() / c.pair(1.0, 2.0)。
                for (auto& cs : cd->structs) {
                    if (cs.name != a.attr) continue;
                    StructInfo* st = struct_info(cs.name);
                    if (!st) break;
                    for (size_t i = 0; i < c.args.size() && i < st->fields.size(); ++i) {
                        // 先类型检查实参（否则 type_of 全是 unknown，降级会走通用的
                        // pa_any_to_f64，把 double 的位模式当整数换成 4.6e18）。
                        TypePtr at = expr(*c.args[i]);
                        if (at && at->kind != TyKind::Unknown &&
                            st->fields[i].ty && st->fields[i].ty->kind != TyKind::Unknown &&
                            !assignable(st->fields[i].ty, at))
                            err(c.args[i]->line, c.args[i]->col,
                                pa_format("field '{}' of C struct '{}' expects '{}', got '{}'",
                                            st->fields[i].name, st->name,
                                            type_name(st->fields[i].ty), type_name(at)));
                    }
                    for (size_t i = st->fields.size(); i < c.args.size(); ++i) expr(*c.args[i]);
                    for (auto& kw : c.keywords) expr(*kw.value);
                    return mk_struct(st);
                }
                err(c.line, c.col,
                    pa_format("cimport '{}' has no function '{}'", vn->id, a.attr));
                for (auto& arg : c.args) expr(*arg);
                for (auto& kw : c.keywords) expr(*kw.value);
                return t_unknown();
            }
            if (auto mod = lookup_module_alias(vn->id)) {
                if (mod->cpy_proxy) {
                    // CPython 桥调用：签名编译期不可知，实参照常求值，
                    // 结果 unknown。关键字参数先验阶段不支持（marshalling
                    // 协议只带位置参数；见 docs/cpybridge-design.md）。
                    for (auto& arg : c.args) expr(*arg);
                    if (!c.keywords.empty())
                        err(c.line, c.col,
                            pa_format("CPython bridge call '{}.{}()' does not support "
                                        "keyword arguments yet", vn->id, a.attr));
                    for (auto& kw : c.keywords) expr(*kw.value);
                    return t_unknown();
                }
                if (mod->builtin && mod->name == "asyncio") {
                    if (auto r = asyncio_call(a.attr, c)) return *r;
                }
                if (mod->builtin && mod->name == "itertools") {
                    if (auto r = itertools_call(a.attr, c)) return *r;
                }
                if (mod->builtin && mod->name == "operator") {
                    if (auto r = operator_call(a.attr, c)) return *r;
                }
                if (mod->builtin && mod->name == "collections") {
                    if (auto r = collections_call(a.attr, c)) return *r;
                }
                if (mod->builtin && mod->name == "json") {
                    if (auto r = json_call(a.attr, c)) return *r;
                }
                if (mod->builtin && mod->name == "functools") {
                    if (auto r = functools_call(a.attr, c)) return *r;
                }
                if (auto ci = mod->classes.find(a.attr); ci != mod->classes.end()) {
                    auto cls = ci->second.cls;
                    // 跨模块异常类构造：CPython 允许任意位置参（生成 args），
                    // 与 from m import E 的 cname 分支口径一致。
                    if (cls->is_exception_class) {
                        for (auto& arg : c.args) expr(*arg);
                        for (auto& kw : c.keywords) expr(*kw.value);
                        return mk_class(cls.get());
                    }
                    // A8-4：导入的 enum 类按值反查成员（kenum.Color(1)），
                    // 不能走「没有 __init__ 就不收实参」的判断。
                    // P1：实参形状与值类型由 check_enum_call 统一校验。
                    if (cls->is_enum) {
                        check_enum_call(cls.get(), c);
                        return mk_class(cls.get());
                    }
                    if (cls->has_init && ci->second.ctor_sig) {
                        check_args(ci->second.ctor_sig, c);
                    } else if (!c.args.empty() || !c.keywords.empty()) {
                        err(c.line, c.col,
                            pa_format("'{}' takes no arguments", cls->name), "E2003");
                        for (auto& arg : c.args) expr(*arg);
                        for (auto& kw : c.keywords) expr(*kw.value);
                    }
                    return mk_class(cls.get());
                }
                auto it = mod->globals.find(a.attr);
                if (it == mod->globals.end()) {
                    // R16：原生模块未覆盖的成员在 check 模式按 unknown 放行。
                    if (mod->builtin && lenient_native()) {
                        for (auto& arg : c.args) expr(*arg);
                        for (auto& kw : c.keywords) expr(*kw.value);
                        return t_unknown();
                    }
                    err_member(vn->id, a.attr, c.line, c.col);
                    return t_unknown();
                }
                auto mt = it->second;
                if (mt && mt->kind == TyKind::Func) {
                    // re.findall：字面量模式有 >= 2 个捕获组时返回
                    // list[tuple[str, ...]]（CPython 口径）。参数检查照走。
                    if (mod->builtin && mod->name == "re" && a.attr == "findall" &&
                        !c.args.empty()) {
                        int ng = re_literal_group_count(c.args[0].get());
                        if (ng >= 2) {
                            check_args(mt->fn, c);
                            std::vector<TypePtr> elems;
                            elems.reserve(static_cast<size_t>(ng));
                            for (int k = 0; k < ng; ++k) elems.push_back(t_str());
                            return mk_list(mk_tuple(std::move(elems)));
                        }
                    }
                    // 0.952：**copy.copy / copy.deepcopy 按实参静态类型特化返回类型**。
                    //
                    // 原来返回 `Any`，于是 `b = copy.copy([1,2,3]); b.append(4)` 走
                    // 动态方法分派，而那条车道只认用户类实例（内建容器整条没实现，
                    // 因为 tuple/list、set/dict、bytes/str 运行期共用 RC kind，分不清
                    // 就会静默错值 —— 见 docs/next-round-plan.md §2.7）。
                    //
                    // copy 的语义本身是「按类型分派」：list→`xs[:]`（元素类型不变）、
                    // dict→`d.copy()`、set→`set(s)`、其余原值返回。实参静态类型已知时
                    // 运行期必然走对应分支，返回类型等于实参类型是正确的。
                    // 只特化值语义容器/标量；Class/Struct/Unknown/空 仍返回 Any。
                    if (mod->name == "copy" && !c.args.empty() &&
                        (a.attr == "copy" || a.attr == "deepcopy")) {
                        TypePtr r = check_args(mt->fn, c);
                        TypePtr at = type_of(c.args[0].get());
                        if (at && !is_unknown(at) &&
                            (at->kind == TyKind::List || at->kind == TyKind::Dict ||
                             at->kind == TyKind::Set || at->kind == TyKind::Tuple ||
                             at->kind == TyKind::Str || at->kind == TyKind::Bytes ||
                             is_int_kind(at->kind) || at->kind == TyKind::Bool ||
                             at->kind == TyKind::Float))
                            return at;
                        return r;
                    }
                    return check_args(mt->fn, c);
                }
                for (auto& arg : c.args) expr(*arg);
                for (auto& kw : c.keywords) expr(*kw.value);
                err(c.line, c.col, "module attribute is not callable");
                return t_unknown();
            }
        }
        // cpyos.path.basename(...)：CPython 代理 + 点子模块链。整条链
        // 编译期拼成模块名（os.path），调用口径与单层代理一致。裸读
        // 中间属性（cpyos.path 当值用）仍在 expr 里拒绝。
        {
            Expr* base = a.value.get();
            std::vector<std::string> chain;
            while (auto* ba = dynamic_cast<Attribute*>(base)) {
                chain.push_back(ba->attr);
                base = ba->value.get();
            }
            auto* bn = dynamic_cast<Name*>(base);
            if (bn && !chain.empty()) {
                if (auto mod = lookup_module_alias(bn->id); mod && mod->cpy_proxy) {
                    for (auto& arg : c.args) expr(*arg);
                    if (!c.keywords.empty())
                        err(c.line, c.col,
                            "CPython bridge call does not support keyword arguments yet");
                    for (auto& kw : c.keywords) expr(*kw.value);
                    return t_unknown();
                }
            }
        }
        // super().m(...)：按定义类的 MRO 找下一实现，至少能检查签名。
        if (auto* sc = dynamic_cast<Call*>(a.value.get())) {
            if (auto* sn = dynamic_cast<Name*>(sc->func.get());
                sn && sn->id == "super" && !lookup("super") && sc->args.empty() &&
                sc->keywords.empty()) {
                if (!cur_class_) {
                    // 类上下文丢失（导入基类等方法分片）时保守放行。
                    for (auto& arg : c.args) expr(*arg);
                    for (auto& kw : c.keywords) expr(*kw.value);
                    return t_unknown();
                }
                // 富异常类的 super().__init__(msg)：基异常把消息存进 args。

                // 没有真实方法表，直接接受（build 端把它降级成记录消息）。

                if (cur_class_->is_exception_class && a.attr == "__init__") {

                    for (auto& arg : c.args) expr(*arg);

                    for (auto& kw : c.keywords) expr(*kw.value);

                    return t_none();

                }

                const MethodInfo* m = super_method(a.attr);

                if (!m) {
                    // 协议 dunder（__new__/__init_subclass__/__setattr__ 等）
                    // 常由 object/基类提供，静态找不到是正常的，保守放行。
                    if (a.attr.size() > 4 && a.attr.starts_with("__") &&
                        a.attr.ends_with("__")) {
                        for (auto& arg : c.args) expr(*arg);
                        for (auto& kw : c.keywords) expr(*kw.value);
                        return t_unknown();
                    }
                    // 定义类的 MRO 里有导入基类时，这个方法的实现可能在
                    // 另一份接口里，check 阶段看不见。这不是错误——build
                    // 会沿运行期 MRO 找。只在纯本地继承链都找不到时报错。
                    if (cur_class_->is_open() || imported_base_in_mro(cur_class_)) {
                        for (auto& arg : c.args) expr(*arg);
                        for (auto& kw : c.keywords) expr(*kw.value);
                        return t_unknown();
                    }
                    err(c.line, c.col,
                        pa_format("super() has no method '{}' after class '{}'",
                                    a.attr, cur_class_->name));
                    for (auto& arg : c.args) expr(*arg);
                    for (auto& kw : c.keywords) expr(*kw.value);
                    return t_unknown();
                }
                if (m->kind != MethodKind::Normal || !m->call_sig) {
                    err(c.line, c.col,
                        pa_format("super().{} is not a plain method", a.attr));
                    for (auto& arg : c.args) expr(*arg);
                    for (auto& kw : c.keywords) expr(*kw.value);
                    return t_unknown();
                }
                return check_args(m->call_sig, c);
            }
        }
        // int.bit_length / type.__new__ 这类「类型上的未绑定方法」：
        // 接收者不是值，没有可检查的方法表
        if (auto* vn = dynamic_cast<Name*>(a.value.get()); vn && is_type_name(vn->id)) {
        // 0.952：`int.from_bytes` / `float.fromhex` / `bytes.fromhex` 这些
        // 「类型名上的构造器」—— 与 dict.fromkeys 同一处理位置。
        if (vn->id == "int" && a.attr == "from_bytes") {
            if (c.args.size() < 1 || c.args.size() > 2)
                err(c.line, c.col, "int.from_bytes() takes 1 or 2 arguments", "E2003");
            for (auto& arg : c.args) expr(*arg);
            for (auto& kw : c.keywords) expr(*kw.value);
            return t_int();
        }
        if (vn->id == "float" && a.attr == "fromhex") {
            if (c.args.size() != 1)
                err(c.line, c.col, "float.fromhex() takes 1 argument");
            for (auto& arg : c.args) expr(*arg);
            for (auto& kw : c.keywords) expr(*kw.value);
            return t_float();
        }
        if (vn->id == "bytes" && a.attr == "fromhex") {
            if (c.args.size() != 1)
                err(c.line, c.col, "bytes.fromhex() takes 1 argument");
            for (auto& arg : c.args) expr(*arg);
            for (auto& kw : c.keywords) expr(*kw.value);
            return t_bytes();
        }
        // 0.952: dict.fromkeys(iterable[, value]) -> dict[key_type, value_type]
        if (vn->id == "dict" && a.attr == "fromkeys") {
            TypePtr kt = t_unknown();
            if (!c.args.empty()) {
                TypePtr at = expr(*c.args[0]);
                kt = iter_elem(at, c.line, c.col);
            }
            TypePtr vt = t_none();
            if (c.args.size() >= 2) vt = expr(*c.args[1]);
            for (auto& kw : c.keywords) {
                if (kw.arg != "value") {
                    err(kw.value->line, kw.value->col,
                        pa_format("dict.fromkeys() got an unexpected keyword '{}'", kw.arg));
                    continue;
                }
                vt = expr(*kw.value);
            }
            if (c.args.size() > 2)
                err(c.line, c.col, "dict.fromkeys() takes at most 2 arguments", "E2003");
            return mk_dict(kt ? kt : t_unknown(), vt ? vt : t_unknown());
        }
            for (auto& arg : c.args) expr(*arg);
            for (auto& kw : c.keywords) expr(*kw.value);
            return t_unknown();
        }
        auto ot = expr(*a.value);
        // dylib 句柄的属性调用：lib.sym(...) 免写直调，符号经 dlsym(句柄) 解析。
        if (ot && ot->kind == TyKind::DYLIB) return check_c_lazy(c, a.attr);
        if (ot && ot->kind == TyKind::TypeObj) {
            // type(self).method(...)：类型对象上的动态方法调用（__lt__ 等），
            // 静态没有方法表，conservative 返回 unknown。
            for (auto& arg : c.args) expr(*arg);
            for (auto& kw : c.keywords) expr(*kw.value);
            return t_unknown();
        }
        if (is_unknown(ot)) {
            for (auto& arg : c.args) expr(*arg);
            for (auto& kw : c.keywords) expr(*kw.value);
            return t_unknown();
        }
        // 0.648：跨模块的类对象 `mod.K` 不是裸 Name，`is_class_receiver` 认不出，
        // 于是 `mod.K.cm()` / `mod.K.sm()` 全部落到「实例方法」分支报
        // 「'type[K]' object has no method 'cm'」（审计 A8-2）。类对象类型本身就是
        // 判据：接收者静态类型是 ClassObj 且写法是属性链，就按类接收者处理。
        const bool cls_recv = is_class_receiver(a) ||
                              (ot && ot->kind == TyKind::ClassObj &&
                               a.value && a.value->kind == ExprKind::Attribute);
        // 类接收者 + 装饰方法：类属性里存的是包装函数，self 显式传。
        if (cls_recv && ot && ot->kind == TyKind::ClassObj && !ot->sub.empty())
            ot = ot->sub[0];
        if (cls_recv && ot->kind == TyKind::Class && ot->cls) {
            const MethodInfo* m = ot->cls->method(a.attr);
            if (m && m->decorated) {
                if (!m->decorated_ty || m->decorated_ty->kind != TyKind::Func ||
                    !m->decorated_ty->fn) {
                    // 装饰器返回类型未知：没有签名可检查，实参仍要
                    // 求值，调用结果按 unknown 处理。
                    for (auto& arg : c.args) expr(*arg);
                    for (auto& kw : c.keywords) expr(*kw.value);
                    return t_unknown();
                }
                return check_args(m->decorated_ty->fn, c);
            }
        }
        // 类接收者的普通方法：C.m(obj, ...) 显式传 self，按含 self 的签名检查。
        if (cls_recv && ot->kind == TyKind::Class && ot->cls) {
            const MethodInfo* m = ot->cls->method(a.attr);
            if (m && m->kind == MethodKind::Normal && !m->decorated && m->sig)
                return check_args(m->sig, c);
        }
        // M4（0.912）：实例字段是函数值（`cb: Callable[...]` / `func(...) -> R`）时
        // 不是方法调用：按函数值签名检查实参，并把属性表达式类型记成 Func，
        // 降级层据此走普通间接调用（类字段函数值调用）。
        if (!cls_recv && ot && ot->kind == TyKind::Class && ot->cls) {
            if (auto* f = ot->cls->field(a.attr); f && f->ty &&
                f->ty->kind == TyKind::Func && f->ty->fn) {
                expr_types_[&a] = f->ty;
                check_args(f->ty->fn, c);
                return f->ty->fn->ret ? f->ty->fn->ret : t_unknown();
            }
        }
        // 0.954：类名接收者的 @classmethod 调用会传运行期类对象，需保证类对象全局存在。
        if (cls_recv && ot && ot->kind == TyKind::Class && ot->cls) {
            const MethodInfo* cm = ot->cls->method(a.attr);
            if (cm && cm->kind == MethodKind::ClassMethod) ot->cls->value_used = true;
        }
        return method_call(ot, a.attr, c, is_self_attr(a));
    }

}  // namespace pyadamas
