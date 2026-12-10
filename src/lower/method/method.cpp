// lower/method.cpp —— 方法与 super 调用降级
#include "lower/impl.h"
#include <cstdio>

#include "cimport/native_sigs.h"  // 子模块属性链（os.path.*）的声明式签名
#include "common/pa_format.h"
#include "lower/method/method_internal.h"
#include "typecheck/tc_query.h"

namespace pyadamas {

// 多继承（0.510）：target 的字段块在 cls 的布局里从哪个下标开始？
// 子类（单继承 layout base）没有自己的 block 表，但它的布局前缀就是 layout base
// 的布局 → 沿 layout_base 链往下找，偏移对子类同样成立。
int mi_block_offset(const ClassInfo* cls, const ClassInfo* target) {
    for (const ClassInfo* k = cls; k; k = k->layout_base) {
        auto it = k->base_field_offsets.find(target);
        if (it != k->base_field_offsets.end() && it->second > 0) return it->second;
    }
    return -1;
}

// 显式直调 C.m(obj, ...) 里 self 实参的静态类型：位置实参优先，其次同名的
// self= 关键字。*解包或没有实参时返回 nullptr（拿不到布局起点，保持旧行为）。
// 这个类型决定 self 现在是哪一套字段布局。
static TypePtr explicit_self_type(const Call& c, const FuncInfo& sig,
                                  const TcQuery& tc) {
    if (sig.pos.empty()) return nullptr;
    const Expr* se = nullptr;
    if (!c.args.empty() && c.args[0] && c.args[0]->kind != ExprKind::Starred)
        se = c.args[0].get();
    else
        for (auto& k : c.keywords)
            if (!k.arg.empty() && k.arg == sig.pos[0].name && k.value) {
                se = k.value.get();
                break;
            }
    if (!se) return nullptr;
    TypePtr t = tc.type_of(se);
    // Optional[T] 的表示就是同一根指针，剥掉外壳再按类布局算。
    if (t && t->kind == TyKind::Optional && !t->sub.empty()) t = t->sub[0];
    return t;
}

VReg Lowerer::lower_method_call(Attribute& at, Call& c) {
    ++side_effect_seq_;
    // C3（0.534）：complex.conjugate() -> 新 complex（无参数）。
    {
        TypePtr rt0 = tc_.type_of(at.value.get());
        if (rt0 && rt0->kind == TyKind::Complex && at.attr == "conjugate") {
            if (!c.args.empty() || !c.keywords.empty()) {
                err(c.line, c.col, "conjugate() takes no arguments");
                return const_none();
            }
            VReg zv = expr(*at.value);
            VReg r = call_runtime(RtFn::ComplexConj, t_complex(), {zv});
            return r;
        }
    }
    // super().m(...)：沿运行期 MRO 找下一个实现。
    if (auto* sup = dynamic_cast<Call*>(at.value.get())) {
        if (auto* sn = dynamic_cast<Name*>(sup->func.get());
            sn && sn->id == "super" && !is_bound_here("super")) {
            if (!sup->args.empty() || !sup->keywords.empty()) {
                err(c.line, c.col, "only zero-argument super() is supported");
                return const_none();
            }
            return lower_super_call(at, c);
        }
    }
    // dylib 句柄的属性调用：lib.sym(...) 免写直调，符号经 dlsym(句柄) 解析。
    if (TypePtr vt = tc_.type_of(at.value.get()); vt && vt->kind == TyKind::DYLIB) {
        VReg h = expr(*at.value);
        return lower_c_lazy_call(c, at.attr, h);
    }
    // cimport 外部函数：alias.fname(...) 直接生成 CallExtern。
    if (auto* n = dynamic_cast<Name*>(at.value.get())) {
        if (tc_.cmodule(n->id)) return lower_cimport_call(at, c);
    }
    // cpyos.path.basename(...)：CPython 代理 + 点子模块链，编译期拼成
    // 完整模块名（python.os.path），与单层代理同一条 IPC 降级路径。
    {
        Expr* base = at.value.get();
        std::vector<std::string> chain;
        while (auto* ba = dynamic_cast<Attribute*>(base)) {
            chain.push_back(ba->attr);
            base = ba->value.get();
        }
        auto* bn = dynamic_cast<Name*>(base);
        if (bn && !chain.empty()) {
            if (auto mod = resolve_module_alias(bn->id); mod && mod->cpy_proxy) {
                std::string name = mod->name;
                for (auto it = chain.rbegin(); it != chain.rend(); ++it)
                    name += "." + *it;
                return lower_cpy_call(name, at.attr, c);
            }
        }
    }
    // 子模块属性链（0.484，pya-lsp 缺口 2）：os.path.join(...) 里的 os.path 是
    // 独立原生模块。把链展开成完整模块名，命中就按 from os.path import join 同
    // 口径降级（native_fn 里已有声明式签名的 (module, member) 映射）。
    {
        Expr* base = at.value.get();
        std::vector<std::string> chain;
        while (auto* ba = dynamic_cast<Attribute*>(base)) {
            chain.push_back(ba->attr);
            base = ba->value.get();
        }
        auto* bn = dynamic_cast<Name*>(base);
        if (bn && !chain.empty()) {
            if (auto mod = resolve_module_alias(bn->id); mod && !mod->cpy_proxy) {
                std::string full = mod->name;
                for (auto rit = chain.rbegin(); rit != chain.rend(); ++rit)
                    full += "." + *rit;
                auto sub = pyadamas::nativesig::module_info(full);
                if (sub) {
                    auto it = sub->globals.find(at.attr);
                    if (it != sub->globals.end() && it->second &&
                        it->second->kind == TyKind::Func)
                        return call_native(full, at.attr, c, it->second->fn);
                }
            }
        }
    }
    // 内置模块的原生函数/常量。stdlib 扩展补进来的名字不在原生名单里，
    // 跳过这段，落到下面按普通外部全局函数调用。
    if (auto* n = dynamic_cast<Name*>(at.value.get())) {
        if (auto mod = resolve_module_alias(n->id);
            mod && mod->builtin && !mod->source_globals.count(at.attr)) {
            if (mod->cpy_proxy) return lower_cpy_call(mod->name, at.attr, c);
            if (mod->name == "asyncio") return lower_asyncio(at.attr, c);
            if (mod->name == "itertools") return lower_itertools(at.attr, c);
            if (mod->name == "operator") return lower_operator(at.attr, c);
            if (mod->name == "collections") return lower_collections(at.attr, c);
            if (mod->name == "functools") return lower_functools(at.attr, c);
            if (mod->name == "datetime") return lower_datetime(at.attr, c);
            if (mod->name == "pathlib") return lower_pathlib(at.attr, c);
            if (mod->name == "json") return lower_json(at.attr, c);
            auto it = mod->globals.find(at.attr);
            if (it != mod->globals.end() && it->second && it->second->kind == TyKind::Func)
                return call_native(mod->name, at.attr, c, it->second->fn);
            err(c.line, c.col,
                pa_format("module attribute '{}.{}' is not callable", n->id, at.attr));
            return const_none();
        }
    }
    // m.C()：导入类的构造包装。
    if (auto* n = dynamic_cast<Name*>(at.value.get())) {
        if (auto mod = resolve_module_alias(n->id)) {
            if (auto ci = mod->classes.find(at.attr); ci != mod->classes.end())
                return construct_imported(ci->second, c, mk_class(ci->second.cls.get()));
        }
    }
    // m.f()：外部全局里存的是函数闭包，加载后按普通 call 调用。
    // dataclasses.asdict(...)：编译期字段展开（与 from-import 同一入口）。
    if (auto* n = dynamic_cast<Name*>(at.value.get())) {
        if (auto mod = resolve_module_alias(n->id);
            mod && mod->name == "dataclasses" && at.attr == "asdict") {
            TypePtr a0 = c.args.empty() ? nullptr : tc_.type_of(c.args[0].get());
            if (c.args.size() != 1 || !c.keywords.empty() || !a0 ||
                a0->kind != TyKind::Class || !a0->cls || !a0->cls->is_dataclass) {
                err(c.line, c.col,
                    "dataclasses.asdict() needs one argument whose @dataclass "
                    "type is statically known");
                for (auto& a : c.args) expr(*a);
                for (auto& kw : c.keywords) expr(*kw.value);
                return const_none();
            }
            // 复用内置 vars() 的降级：静态字段表 → dict[str, unknown]。
            return lower_builtin_call("vars", c);
        }
    }
    if (auto gi = module_member(at)) {
        TypePtr ft = mod_.globals[*gi].ty;
        FuncInfoPtr info = (ft && ft->kind == TyKind::Func) ? ft->fn : nullptr;
        if (!info) {
            err(c.line, c.col, "module attribute is not callable");
            return const_none();
        }
        VReg callee = load_global(*gi, ft);
        std::vector<VReg> args = bind_args(c, info, nullptr);
        Inst in;
        in.op = IrOp::Call;
        in.a = callee;
        in.args = std::move(args);
        TypePtr rt = info->ret ? info->ret : t_unknown();
        return def_heap(rt, std::move(in));
    }
    // 非入口模块编译的 classmethod 把 cls 当运行期类对象：入口模块仍用
    // 静态类 id 直调；导入方法 / 非入口模块方法走类对象 vtable。
    auto cmethod_dynamic = [&](const MethodInfo* m) {
        return m->kind == MethodKind::ClassMethod && (!opts_.is_entry || !m->def);
    };
    auto class_object_for = [&](const ClassInfo* klass) -> VReg {
        if (st_->class_self_dynamic && st_->class_self_ty == klass &&
            !st_->class_self_name.empty()) {
            int slot =
                st_->slots.count(st_->class_self_name) ? st_->slots[st_->class_self_name] : -1;
            return slot >= 0 ? load_slot(slot, t_int()) : const_int(0);
        }
        if (class_state_.class_ids_.count(klass)) return local_class_object(klass->name);
        for (auto& [alias, ic] : mod_state_.imported_classes_)
            if (ic.cls.get() == klass) return imported_class_object(ic);
        for (auto& [alias, mod] : st_->modules)
            for (auto& ce : mod->classes)
                if (ce.second.cls.get() == klass) return imported_class_object(ce.second);
        for (auto& [alias, mod] : mod_state_.module_aliases_)
            for (auto& ce : mod->classes)
                if (ce.second.cls.get() == klass) return imported_class_object(ce.second);
        err(at.line, at.col,
            pa_format("class '{}' is not available for method dispatch", klass->name));
        return const_none();
    };
    auto emit_dynamic_method = [&](VReg cls_obj, const MethodInfo* m, bool pass_cls,
                                   std::vector<VReg> args) -> VReg {
        if (!m->call_sig || m->slot < 0) return const_none();
        VReg fn = call_runtime(RtFn::ClassMethod, t_int(),
                               {cls_obj, const_int(m->slot)});
        if (pass_cls) args.insert(args.begin(), cls_obj);
        Inst cp;
        cp.op = IrOp::CallPtr;
        cp.a = fn;
        cp.args = std::move(args);
        TypePtr rt = m->call_sig->ret ? m->call_sig->ret : t_none();
        return def_heap(rt, std::move(cp));
    };

    // C.f(...) / cls.f(...)：类接收者的静态方法、类方法直接调用；
    // 普通方法需要实例。@classmethod 里的 cls 编译期就绑定成所属类，
    // 和写类名完全等价。
    const ClassInfo* class_recv = nullptr;
    if (auto* n = dynamic_cast<Name*>(at.value.get())) {
        if (!st_->class_self_name.empty() && n->id == st_->class_self_name &&
            st_->class_self_ty) {
            class_recv = st_->class_self_ty;
        } else if (!is_bound_here(n->id) && !mod_state_.imported_classes_.count(n->id)) {
            auto cit = class_state_.classes_.find(n->id);
            if (cit != class_state_.classes_.end() && cit->second && !cit->second->is_exception_class)
                class_recv = cit->second.get();
        }
    } else if (at.value && at.value->kind == ExprKind::Attribute) {
        // 0.648：跨模块类对象 `mod.K` 不是裸 Name，静态类型就是 ClassObj[K]。
        // 不认它的话 `mod.K.cm()` / `mod.K.sm()` 会一路掉到「方法不支持」
        // （审计 A8-2）。类接收者的类从这里取，后面的分派逻辑完全复用。
        TypePtr vt = strip_optional(tc_.type_of(at.value.get()));
        if (vt && vt->kind == TyKind::ClassObj && !vt->sub.empty() && vt->sub[0] &&
            vt->sub[0]->kind == TyKind::Class && vt->sub[0]->cls)
            class_recv = vt->sub[0]->cls;
    }
    if (class_recv) {
        {
            const ClassInfo* cls = class_recv;
            const MethodInfo* m = cls->method(at.attr);
            if (!m) {
                err(c.line, c.col,
                    pa_format("'{}' has no method '{}'", cls->name, at.attr));
                return const_none();
            }
            if (m->decorated) {
                // 装饰器链的结果存在类属性里，签名是包装函数的（含 self）。
                const ClassAttrInfo* ca = cls->class_attr(at.attr);
                FuncInfoPtr winfo =
                    (ca && ca->ty && ca->ty->kind == TyKind::Func) ? ca->ty->fn : nullptr;
                if (!ca) {
                    err(c.line, c.col,
                        pa_format("decorated method '{}.{}' is not available here",
                                    cls->name, at.attr));
                    return const_none();
                }
                VReg fv = class_lower_.class_attr_load(cls, ca);
                std::vector<VReg> args;
                TypePtr rt = t_unknown();
                if (winfo) {
                    std::vector<VReg> bound = bind_args(c, winfo, nullptr);
                    args.insert(args.end(), bound.begin(), bound.end());
                    rt = winfo->ret ? winfo->ret : t_unknown();
                } else {
                    if (!c.keywords.empty()) {
                        err(c.line, c.col,
                            "decorated method with unknown signature does not take keyword arguments");
                        return const_none();
                    }
                    for (auto& a : c.args) args.push_back(expr(*a));
                }
                Inst in;
                in.op = IrOp::Call;
                in.a = fv;
                in.args = std::move(args);
                return def_heap(rt, std::move(in));
            }
            if (m->kind == MethodKind::Normal) {
                // C.m(obj, ...)：self 由调用方显式传入，直调最终实现。
                if (!m->sig) return const_none();
                auto ncid = class_state_.class_ids_.find(cls);
                if (ncid == class_state_.class_ids_.end()) {
                    err(c.line, c.col,
                        pa_format("method '{}.{}' is not available here", cls->name,
                                    at.attr));
                    return const_none();
                }
                const auto& nvt = mod_.classes[static_cast<size_t>(ncid->second)].vtable;
                if (m->slot < 0 || m->slot >= static_cast<int>(nvt.size()) ||
                    nvt[static_cast<size_t>(m->slot)] < 0) {
                    err(c.line, c.col,
                        pa_format("method '{}.{}' was not compiled", cls->name, at.attr));
                    return const_none();
                }
                std::vector<VReg> args = bind_args(c, m->sig, m->def);
                // 多继承字段块平移（BUG-1）：显式传 self 的直调同样要挪。被调
                // 实现按**声明类**的布局算 self.<字段> 偏移；实参的静态类若把
                // 那个类当非主基类、把它的字段块追加到了别处
                // （base_field_offsets），self 必须先挪到块起点。
                // 走 thunk 时被调的位移是相对**接收者类 cls**的（thunk 装在它的
                // vtable 里），所以起点用 cls 而不是 m->owner。
                // 以前这条路只做 bind_args，于是
                //   class C(A, B): __init__: A.__init__(self); B.__init__(self)
                // 里 B 的字段写到了 A 的槽上（静默错值）。
                {
                    const IRFunction* callee =
                        mod_.funcs[static_cast<size_t>(nvt[static_cast<size_t>(m->slot)])].get();
                    const ClassInfo* want = (callee && callee->mi_thunk) ? cls : m->owner;
                    TypePtr self_ty = explicit_self_type(c, *m->sig, tc_);
                    if (want && !args.empty() && self_ty && self_ty->kind == TyKind::Class &&
                        self_ty->cls && self_ty->cls != want) {
                        int block = mi_block_offset(self_ty->cls, want);
                        if (block > 0) {
                            Inst ad;
                            ad.op = IrOp::Bin;
                            ad.bop = BinKind::Add;
                            ad.a = args[0];
                            ad.b = const_int(8 * block);
                            args[0] = def(t_int(), std::move(ad));
                        }
                    }
                }
                Inst cd;
                cd.op = IrOp::CallDirect;
                cd.idx = Operand::func(nvt[static_cast<size_t>(m->slot)]);
                for (VReg a : args) cd.args.push_back(a);
                TypePtr rt = m->sig->ret ? m->sig->ret : t_none();
                return def_heap(rt, std::move(cd));
            }
            if (m->kind == MethodKind::ClassMethod && cmethod_dynamic(m)) {
                std::vector<VReg> args = bind_args(c, m->call_sig, m->def);
                VReg obj = class_object_for(cls);
                return emit_dynamic_method(obj, m, true, std::move(args));
            }
            if (m->kind == MethodKind::Static && (!opts_.is_entry || !m->def)) {
                std::vector<VReg> args = bind_args(c, m->call_sig, m->def);
                VReg obj = class_object_for(cls);
                return emit_dynamic_method(obj, m, false, std::move(args));
            }
            if (m->kind != MethodKind::Static && m->kind != MethodKind::ClassMethod) {
                err(c.line, c.col,
                    pa_format("'{}.{}' is an instance method; call it on an instance",
                                cls->name, at.attr));
                return const_none();
            }
            if (!m->call_sig) return const_none();
            // 用接收者类的 vtable：类方法在子类里会重新编一份，槽位指向
            // 子类特化的实现；静态方法继承时也应当按 MRO 解析到最终覆盖。
            auto cid = class_state_.class_ids_.find(cls);
            if (cid == class_state_.class_ids_.end()) {
                err(c.line, c.col,
                    pa_format("static method '{}.{}' is not available here", cls->name,
                                at.attr));
                return const_none();
            }
            const auto& vt = mod_.classes[cid->second].vtable;
            if (m->slot < 0 || m->slot >= static_cast<int>(vt.size()) || vt[m->slot] < 0) {
                err(c.line, c.col,
                    pa_format("static method '{}.{}' was not compiled", cls->name, at.attr));
                return const_none();
            }
            std::vector<VReg> args = bind_args(c, m->call_sig, m->def);
            Inst cd;
            cd.op = IrOp::CallDirect;
            cd.idx = Operand::func(vt[m->slot]);
            // 类方法的 cls 占第一个实参位：传所属类的 id，纯整数不参与 rc
            if (m->kind == MethodKind::ClassMethod) {
                /* 0.954：cls 传**实际类对象**（继承调用时是接收者类）。 */
                cd.args.push_back(class_object_for(cls));
            }
            for (VReg a : args) cd.args.push_back(a);
            TypePtr rt = m->call_sig->ret ? m->call_sig->ret : t_none();
            return def_heap(rt, std::move(cd));
        }
    }
    // from m import C 后 C.method(...)：导入类的类接收者。
    if (auto* n = dynamic_cast<Name*>(at.value.get())) {
        auto iit = mod_state_.imported_classes_.find(n->id);
        if (iit != mod_state_.imported_classes_.end()) {
            const ImportedClass& ic = iit->second;
            const MethodInfo* m = ic.cls->method(at.attr);
            if (!m) {
                err(c.line, c.col,
                    pa_format("'{}' has no method '{}'", ic.cls->name, at.attr));
                return const_none();
            }
            if (m->kind == MethodKind::Normal) {
                err(c.line, c.col,
                    pa_format("'{}.{}' is an instance method; call it on an instance",
                                ic.cls->name, at.attr));
                return const_none();
            }
            std::vector<VReg> args = bind_args(c, m->call_sig, nullptr);
            VReg obj = imported_class_object(ic);
            return emit_dynamic_method(obj, m, m->kind == MethodKind::ClassMethod,
                                       std::move(args));
        }
    }
    TypePtr raw = tc_.type_of(at.value.get());
    TypePtr recv_ty = strip_optional(raw);
    bool opt = recv_ty != raw;
    VReg recv = expr(*at.value);
    // 0.907（B2）：tc_ 的表达式类型可能在「同函数重复声明同名变量/分支合并」后
    // 退化成 unknown，但槽的存储类型是确定的；接收者的 vreg 类型优先，
    // 否则会从静态 append 掉进动态方法车道（运行期 receiver 类型不匹配）。
    if (!recv_ty || recv_ty->kind == TyKind::Unknown) {
        TypePtr vt = vreg_ty(recv);
        if (vt && vt->kind != TyKind::Unknown && !is_union_ty(vt)) {
            recv_ty = vt;
            opt = false;
        }
    }
    // 联合接收者（0.529 P0-D；0.680 收紧）：类型检查已按成员表放行
    // （`if isinstance(o, int): return` 之后的 o 是 str），但降级只看到声明的
    // `int | str`。**降级层只有在「非 None 成员恰好一个」时才静态选型** ——
    // 那正是 Optional[T]/None 的形态（运行期 guard_not_none 兜底，表示一致）。
    //
    // 真·多类联合（≥2 个非 None 成员）一律不选、保持联合类型，最后由本函数
    // 末尾报「method not supported by the code generator yet」：
    //   * 只有部分成员有该方法 → 选中有方法的那个会给另一类的实例直调它的
    //     实现（0.679 前静默错值：读错字段偏移、越界读）；
    //   * 即使所有成员都有该方法，静态选第一个仍然错——各成员的实现按各自
    //     布局/返回类型编译（实测 r11/r12：返回类型不同时打出垃圾值，字段
    //     偏移不同时读到错字段）。多类联合要支持得靠运行期按 tag 分派。
    //
    // 旧判据 `hits == 1`：多类联合里选唯一命中者（r13/r15 静默错值）；0.678
    // 类型检查侧已收紧，这里漏改，0.680 补齐。
    if (recv_ty && recv_ty->kind == TyKind::Unknown && !recv_ty->sub.empty()) {
        TypePtr pick;
        int hits = 0;
        int classes = 0;   // 非 None 的成员数
        for (auto& m : recv_ty->sub) {
            if (!m || m->kind == TyKind::None) continue;
            ++classes;
            const bool ok = m->kind == TyKind::Class ? (m->cls && m->cls->method(at.attr))
                                                    : TcQuery::type_has_method(m, at.attr);
            if (ok) { pick = m; ++hits; }
        }
        if (classes == 1 && hits == 1) recv_ty = pick;
    }

    // 用户类的方法调用：从对象的 vtable 里取函数地址。槽号在编译期
    // 就定了，运行时只有一次间接跳转，不需要按名字查表。
    if (recv_ty && recv_ty->kind == TyKind::Class && recv_ty->cls) {
        if (opt) recv = guard_not_none(recv, pa_format("method '{}'", at.attr));
        auto* m = recv_ty->cls->method(at.attr);
        if (!m) {
            // P5（dynattr）：CPython 的 `obj.m(...)` 就是「取属性 → 调用属性值」。
            // 类声明了 __getattr__ / __getattribute__ 时缺方法不是错误：实例 dict
            // 或 dunder 的返回值可能是可调用对象，走动态派发。
            if (recv_ty->cls->getattr_slot >= 0 ||
                recv_ty->cls->getattribute_slot >= 0)
                return lower_dynattr_method_call(at, c, recv, recv_ty->cls);
            err(c.line, c.col,
                pa_format("'{}' object has no method '{}'", recv_ty->cls->name, at.attr));
            return const_none();
        }
        if (m->decorated) {
            // 装饰后的方法值存在类属性里：加载出来，把 self 作为第一个
            // 实参传进去（装饰器按普通函数值被调用）。
            const ClassAttrInfo* ca = recv_ty->cls->class_attr(at.attr);
            if (!ca) {
                err(c.line, c.col,
                    pa_format("decorated method '{}' is not available here", at.attr));
                return const_none();
            }
            VReg fv = class_lower_.class_attr_load_dyn(recv, recv_ty->cls, ca);
            std::vector<VReg> args;
            args.push_back(recv);
            TypePtr rt = t_unknown();
            if (m->call_sig) {
                std::vector<VReg> bound = bind_args(c, m->call_sig, nullptr);
                args.insert(args.end(), bound.begin(), bound.end());
                rt = m->call_sig->ret ? m->call_sig->ret : t_none();
            } else {
                // 装饰器返回类型未知：没有签名可重排，只接受纯位置实参，
                // 求值后按机器字原样转发，结果也按 unknown 处理。
                if (!c.keywords.empty()) {
                    err(c.line, c.col,
                        "decorated method with unknown signature does not take keyword arguments");
                    return const_none();
                }
                for (auto& a : c.args) args.push_back(expr(*a));
            }
            Inst in;
            in.op = IrOp::Call;
            in.a = fv;
            in.args = std::move(args);
            return def_heap(rt, std::move(in));
        }
        if (!m->call_sig) return const_none();
        std::vector<VReg> args = bind_args(c, m->call_sig, m->def);
        if (m->kind == MethodKind::ClassMethod && cmethod_dynamic(m)) {
            VReg obj = class_object_for(recv_ty->cls);
            return emit_dynamic_method(obj, m, true, std::move(args));
        }
        // 0.954：类方法在实例上调用时，cls 仍占第一个实参位；传**类对象**
        // （与类接收者路径一致），cls.__name__ / cls() 才能拿到实际类。
        if (m->kind == MethodKind::ClassMethod) {
            args.insert(args.begin(), class_object_for(recv_ty->cls));
        }
        // 终态类（本模块没有任何类继承它）：vtable 槽在编译期就能解析成
        // 具体实现，直接调用，省掉两次查表和间接跳转，也让内联器能接上。
        if ((m->kind == MethodKind::Normal || m->kind == MethodKind::Static ||
             m->kind == MethodKind::ClassMethod) &&
            class_state_.sealed_classes_.count(recv_ty->cls)) {
            auto cid = class_state_.class_ids_.find(recv_ty->cls);
            if (cid != class_state_.class_ids_.end() && m->slot >= 0) {
                const auto& vt = mod_.classes[static_cast<size_t>(cid->second)].vtable;
                if (m->slot < static_cast<int>(vt.size())) {
                    int fidx = vt[static_cast<size_t>(m->slot)];
                    const IRFunction* callee =
                        (fidx >= 0 && fidx < static_cast<int>(mod_.funcs.size()))
                            ? mod_.funcs[static_cast<size_t>(fidx)].get()
                            : nullptr;
                    if (callee && callee->env_slot < 0) {
                        Inst cd;
                        cd.op = IrOp::CallDirect;
                        cd.idx = Operand::func(fidx);
                        // 只有普通方法传 self；静态方法和类方法都不占这个位置。
                        // 多继承（0.508）：目标方法声明类不是接收者静态类时，self 要
                        // 先挪到那个基类的字段块起点（调用点 delta，thunk 的直调形态）。
                        if (m->kind == MethodKind::Normal) {
                            VReg self = recv;
                            if (m->owner && m->owner != recv_ty->cls && !callee->mi_thunk) {
                                int block = mi_block_offset(recv_ty->cls, m->owner);
                                if (block > 0) {
                                    Inst ad;
                                    ad.op = IrOp::Bin;
                                    ad.bop = BinKind::Add;
                                    ad.a = recv;
                                    // 位移 = 8 * 块起始下标（字段下标到字节偏移的
                                    // 换算是「下标差」，不是绝对偏移）。
                                    ad.b = const_int(8 * block);
                                    self = def(t_int(), std::move(ad));
                                }
                            }
                            cd.args.push_back(self);
                        }
                        for (VReg a : args) cd.args.push_back(a);
                        TypePtr rt = m->call_sig->ret ? m->call_sig->ret : t_none();
                        return def_heap(rt, std::move(cd));
                    }
                }
            }
        }
        Inst vc;
        vc.op = (m->kind == MethodKind::Static || m->kind == MethodKind::ClassMethod)
                    ? IrOp::VCallStatic
                    : IrOp::VCall;
        vc.a = recv;
        vc.imm = m->slot;
        vc.args = std::move(args);
        TypePtr rt = m->call_sig->ret ? m->call_sig->ret : t_none();
        return def_heap(rt, std::move(vc));
    }

    if (recv_ty && (recv_ty->kind == TyKind::AsyncEvent ||
                    recv_ty->kind == TyKind::AsyncLock ||
                    recv_ty->kind == TyKind::AsyncQueue ||
                    recv_ty->kind == TyKind::AsyncTimeout ||
                    recv_ty->kind == TyKind::AsyncTaskGroup ||
                    recv_ty->kind == TyKind::AsyncSemaphore ||
                    recv_ty->kind == TyKind::DateTime ||
                    recv_ty->kind == TyKind::TimeDelta ||
                    recv_ty->kind == TyKind::Path ||
                    recv_ty->kind == TyKind::Popen ||
                    recv_ty->kind == TyKind::Deque))
        return lower_method_native(at, c, recv, recv_ty, opt);

    // 内置类型的方法表是静态的，Optional 上没有；走到这里说明没做
    // None 检查。报错比让 pa_list_append 拿到 0 更可查。
    if (opt) {
        err(c.line, c.col,
            pa_format("method '{}' called on a maybe-None value; add a None check first",
                        at.attr));
        return const_none();
    }

    if (recv_ty && recv_ty->kind == TyKind::Generator) return lower_method_generator(at, c, recv, recv_ty);

    if (recv_ty && recv_ty->kind == TyKind::AsyncGenerator) return lower_method_async_generator(at, c, recv, recv_ty);

    if (recv_ty && recv_ty->kind == TyKind::Task) return lower_method_task(at, c, recv, recv_ty);

    if (recv_ty && recv_ty->kind == TyKind::Future) return lower_method_future(at, c, recv, recv_ty);

    if (recv_ty && recv_ty->kind == TyKind::Chan) return lower_method_chan(at, c, recv, recv_ty);

    if (recv_ty && recv_ty->kind == TyKind::Dict) return lower_method_dict(at, c, recv, recv_ty);

    if (recv_ty && recv_ty->kind == TyKind::Set) return lower_method_set(at, c, recv, recv_ty);

    if (recv_ty && recv_ty->kind == TyKind::Random) return lower_method_random(at, c, recv);

    if (recv_ty && recv_ty->kind == TyKind::Regex) return lower_method_regex(at, c, recv);

    if (recv_ty && recv_ty->kind == TyKind::Match) return lower_method_match(at, c, recv);

    if (recv_ty && recv_ty->kind == TyKind::File) return lower_method_file(at, c, recv);

    if (recv_ty && recv_ty->kind == TyKind::Bytes) return lower_method_bytes(at, c, recv);
    if (recv_ty && recv_ty->kind == TyKind::Str) return lower_method_str(at, c, recv);

    if (recv_ty && (recv_ty->kind == TyKind::List || recv_ty->kind == TyKind::Tuple)) return lower_method_seq(at, c, recv, recv_ty);

    // 0.952：float / int 的若干方法。此前 typecheck 放行但降级走到末尾兜底的
    // `const_none()` —— 静默返回 0（如 `2.0.is_integer()` 打印 0 而非 True）。
    if (recv_ty && recv_ty->kind == TyKind::Float && at.attr == "is_integer") {
        if (!c.args.empty()) {
            err(c.line, c.col, "is_integer() takes no arguments");
            return const_none();
        }
        return call_runtime(RtFn::FloatIsInteger, t_bool(), {recv});
    }
    if (recv_ty && at.attr == "conjugate") {
        if (!c.args.empty()) {
            err(c.line, c.col, "conjugate() takes no arguments");
            return const_none();
        }
        return recv;
    }
    if (recv_ty && recv_ty->kind == TyKind::Float && at.attr == "as_integer_ratio") {
        if (!c.args.empty()) {
            err(c.line, c.col, "as_integer_ratio() takes no arguments");
            return const_none();
        }
        return call_runtime(RtFn::FloatAsRatio, mk_tuple({t_int(), t_int()}), {recv});
    }
    if (recv_ty && is_int_like(recv_ty) && at.attr == "as_integer_ratio") {
        if (!c.args.empty()) {
            err(c.line, c.col, "as_integer_ratio() takes no arguments");
            return const_none();
        }
        return call_runtime(RtFn::IntAsRatio, mk_tuple({t_int(), t_int()}), {recv});
    }
    if (recv_ty && recv_ty->kind == TyKind::Float && at.attr == "hex") {
        if (!c.args.empty()) {
            err(c.line, c.col, "hex() takes no arguments");
            return const_none();
        }
        return call_runtime(RtFn::FloatHex, t_str(), {recv});
    }
    if (recv_ty && (is_int_like(recv_ty) || recv_ty->kind == TyKind::Bool) &&
        at.attr == "is_integer") {
        for (auto& a : c.args) expr(*a);
        if (!c.args.empty()) {
            err(c.line, c.col, "is_integer() takes no arguments");
            return const_none();
        }
        return const_bool(true);
    }
    if (recv_ty && is_int_like(recv_ty) && at.attr == "to_bytes") {
        if (c.args.empty() || c.args.size() > 2) {
            err(c.line, c.col, "to_bytes() takes 1 or 2 arguments");
            for (auto& a : c.args) expr(*a);
            return const_none();
        }
        VReg n = coerce(expr(*c.args[0]), tc_.type_of(c.args[0].get()), t_int());
        VReg little = const_int(0);
        if (c.args.size() == 2) {
            auto* sarg = dynamic_cast<Constant*>(c.args[1].get());
            const std::string* order = nullptr;
            std::string order_buf;
            if (sarg && sarg->ck == Constant::CK::Str) { order = &sarg->s; }
            else if (auto* nm = dynamic_cast<Name*>(c.args[1].get())) {
                order_buf = nm->id;
                order = &order_buf;
            }
            if (!order || (*order != "big" && *order != "little")) {
                err(c.args[1]->line, c.args[1]->col,
                    "to_bytes() byteorder must be a literal 'big' or 'little'");
                return const_none();
            }
            little = const_int(*order == "little" ? 1 : 0);
        }
        return call_runtime(RtFn::IntToBytes, t_str(), {recv, n, little});
    }
    if (recv_ty && is_int_like(recv_ty) && at.attr == "bit_length") return lower_method_int(c, recv);
    if (recv_ty && is_int_like(recv_ty) && at.attr == "bit_count") {
        if (!c.args.empty()) {
            err(c.line, c.col, "bit_count() takes no arguments");
            return const_none();
        }
        return call_runtime(RtFn::IntBitCount, t_int(), {recv});
    }

    // 0.875（M3）：接收者类型不可用（unknown / 联合）时走动态车道：运行期按名字
    // 解析方法并带单态缓存。真实 ABI 与统一调用约定不兼容的签名（float/varargs/
    // kwonly/kwargs）由运行期抛 TypeError（宁报错不静默错值），见 docs/m3-dynamic-call-plan.md。
    if (!recv_ty || recv_ty->kind == TyKind::Unknown || is_union_ty(recv_ty))
        return lower_dynamic_method_call(at, c);
    // 0.952：**这里必须报错**。原来直接 `return const_none()`，而 typecheck 已经
    // 按真实签名放行（例如 float.is_integer 返回 bool）——于是运行期拿到 0，
    // 是典型的「编译通过、结果静默错值」。宁报错不静默。
    err(c.line, c.col,
        pa_format("'{}' has no lowering for method '{}' yet",
                    type_name(recv_ty), at.attr));
    for (auto& a : c.args) expr(*a);
    return const_none();
}

// P5（dynattr）：方法调用点派发。`obj.m(...)` 静态缺方法、但类声明了
// __getattr__ / __getattribute__ 时，CPython 的语义是「取属性 obj.m → 调用取到的
// 值」：先走实例 dict / dunder（与属性读同一条 lower_dynattr_get_attr 入口），
// 再按统一调用约定间接调用。返回值类型：dunder 的返回注解是函数类型时按该签名
// 绑定实参/取返回；否则按 Any（unknown 域）。
VReg Lowerer::lower_dynattr_method_call(Attribute& at, Call& c, VReg recv,
                                        const ClassInfo* cls) {
    ++side_effect_seq_;
    TypePtr cty = nullptr;
    VReg callee = lower_dynattr_get_attr(recv, cls, at.attr, &cty);
    if (callee == kNoReg) {
        err(c.line, c.col, pa_format("'{}' object has no method '{}'", cls->name, at.attr));
        for (auto& a : c.args) expr(*a);
        for (auto& kw : c.keywords) expr(*kw.value);
        return const_none();
    }
    std::vector<VReg> args;
    bool boxed = false;
    TypePtr rt = t_unknown();
    if (cty && cty->kind == TyKind::Func && cty->fn) {
        const FuncInfoPtr& fn = cty->fn;
        if (fn->varargs || fn->kwargs || !fn->kwonly.empty()) {
            err(c.line, c.col,
                pa_format("dynamic method call '{}' through the attribute hook has a "
                          "signature that cannot be called yet", at.attr));
            return const_none();
        }
        args = bind_args(c, fn, nullptr);
        rt = fn->ret ? fn->ret : t_unknown();
    } else if (!cty || cty->kind == TyKind::Unknown) {
        if (!c.keywords.empty()) {
            err(c.line, c.col,
                pa_format("dynamic method call '{}' through the attribute hook does not "
                          "support keyword arguments yet", at.attr));
            for (auto& kw : c.keywords) expr(*kw.value);
            return const_none();
        }
        // 求值顺序：接收者的属性先取（上面已取），再从左到右求实参。
        for (auto& a : c.args) {
            TypePtr aty = tc_.type_of(a.get());
            VReg av = expr(*a);
            // 被调者签名未知：float 实参按 unknown 域装箱，由 shim 解盒。
            if (ir_is_float(aty)) {
                av = coerce(av, aty, t_unknown());
                boxed = true;
            }
            args.push_back(av);
        }
    } else {
        // 取到的值静态类型不是函数：CPython 运行期 TypeError；这里是编译期报错，
        // 绝不把整数/字符串当闭包指针调用（静默崩溃）。
        err(c.line, c.col,
            pa_format("'{}' object has no method '{}': the dynamic attribute hook "
                      "returns a non-callable '{}' value",
                      cls->name, at.attr, type_name(cty)));
        for (auto& a : c.args) expr(*a);
        for (auto& kw : c.keywords) expr(*kw.value);
        return const_none();
    }
    Inst in;
    in.op = IrOp::Call;
    in.a = callee;
    in.args = std::move(args);
    in.ty = rt;
    in.dyn_boxed_args = boxed;
    in.line = c.line;
    return def_heap(rt, std::move(in));
}

VReg Lowerer::lower_dynamic_method_call(Attribute& at, Call& c) {
    if (!c.keywords.empty()) {
        // R22：unknown 接收者上的动态方法调用**带关键字实参**。
        //
        // 编译期不知道会命中哪个方法（接收者类型 unknown），关键字无法在
        // 降级层按形参名重排。这里把「位置实参在前、关键字值在后」装进一个
        // list[unknown]，关键字名拼成 0x1f 分隔的常量串，交给运行期
        // pa_dyn_call_kw：它按原生方法的形参名表绑定后直调（见
        // runtime/rt_dyn.c）。用户类方法在运行期名字表里没有形参名，运行期
        // 按清晰 TypeError 拒绝 —— 这类程序在本轮之前是编译期错误，没有行为
        // 回退。
        //
        // Python 求值顺序：接收者先求值，然后位置实参、关键字实参从左到右。
        VReg self = expr(*at.value);
        std::vector<VReg> vals;
        std::vector<TypePtr> tys;
        vals.reserve(c.args.size() + c.keywords.size());
        tys.reserve(c.args.size() + c.keywords.size());
        for (auto& a : c.args) {
            vals.push_back(expr(*a));
            tys.push_back(tc_.type_of(a.get()));
        }
        std::string kwnames;
        for (auto& kw : c.keywords) {
            vals.push_back(expr(*kw.value));
            tys.push_back(tc_.type_of(kw.value.get()));
            if (!kwnames.empty()) kwnames.push_back('\x1f');
            kwnames += kw.arg;
        }
        const int64_t npos = static_cast<int64_t>(c.args.size());
        const int64_t nkw = static_cast<int64_t>(c.keywords.size());
        // 实参统一本地化到 unknown 域（float 在这里装箱），运行期按值种类分派。
        VReg lst =
            build_seq_vregs(std::move(vals), std::move(tys), mk_list(t_unknown()), false);
        VReg r = call_runtime(RtFn::DynCallKw, t_unknown(),
                              {self, const_str(at.attr), const_int(npos), const_int(nkw),
                               lst, const_str(kwnames)});
        // 运行期入口按「拥有引用」返回（str 结果如 read_text 是新串；int 结果
        // 在 RcTempUnknown 下是空操作），与 DynGetAttr 同口径登记临时栈。
        push_temp_unknown(r);
        return r;
    }
    // 实参先求值（Python 求值顺序：接收者在前，然后从左到右）。
    VReg self = expr(*at.value);
    std::vector<VReg> args;
    args.reserve(c.args.size());
    bool boxed = false;
    for (auto& a : c.args) {
        TypePtr aty = tc_.type_of(a.get());
        if (!aty || aty->kind == TyKind::Unknown) {
            err(a->line, a->col,
                pa_format("dynamic method call '{}' needs a statically-known argument type; "
                            "annotate the argument or narrow it first",
                            at.attr));
            return const_none();
        }
        VReg av = expr(*a);
        // float 实参按 unknown 域装箱（包装器负责解盒）；其余按字直接传。
        if (ir_is_float(aty)) {
            av = coerce(av, aty, t_unknown());
            boxed = true;
        }
        args.push_back(av);
    }
    const int64_t site = next_dyn_site_++;
    VReg name = const_str(at.attr);
    // P5 收尾：名字表失配时运行期还会尝试「实例 dict / __getattr__ → 可调用值」。
    // 那种值已经是绑定好的（只收调用实参），与站点「self 排第 0」的约定差一个
    // 实参；按 argc 生成一个静态适配器，运行期把目标闭包装进它的 cell。
    const int argc = static_cast<int>(args.size());
    // 适配器形参要装下 self + argc（统一约定 6 个整型寄存器）：超过就传 0，
    // 运行期兜底路径报清晰 TypeError（方法路径不受影响）。
    VReg adapter = const_int(0);
    if (argc <= 5) {
        Inst fc;
        fc.op = IrOp::FuncCode;
        fc.imm = dyn_bound_adapter(argc);
        adapter = def(t_int(), std::move(fc));
        // P6 ②：兜底适配器会把调用实参转给「签名未知的可调用值」。运行期
        // 需要一张「代码地址 → 位置形参数」表才能做 arity 检查（CPython 对
        // 参数不符抛 TypeError）；有适配器才有这条路径，因此在此置位。
        mod_.dyn_call_arity = true;
    }
    VReg clos = call_runtime(RtFn::DynResolveSite, t_unknown(),
                             {const_int(site), self, name, const_int(argc), adapter});
    // 复用间接调用的统一约定：self 是第 0 个实参，其余按位置进整型寄存器。
    Inst in;
    in.op = IrOp::Call;
    in.a = clos;
    in.args.push_back(self);
    for (VReg a : args) in.args.push_back(a);
    in.ty = t_unknown();
    in.dyn_boxed_args = boxed;
    in.line = c.line;
    return def_heap(t_unknown(), std::move(in));
}


// P5 收尾：动态方法调用点的兜底适配器。
//
// 站点统一约定把 self 排在第 0 个实参（未绑定方法体需要它）；但实例 dict /
// __getattr__ 取到的可调用值是**绑定好的闭包**（只收调用实参）。运行期没有
// 签名信息，无法在 C 里重排实参，所以按站点实参数生成一个静态转发函数：
//   __pa_dynbound_<argc>(self, a0, ..., a_{argc-1}) {
//       target = <cell[0]>;              // 运行期填进来的目标闭包
//       return target(a0, ..., a_{argc-1});
//   }
// 它的形参全部按 unknown 机器字收（与统一约定逐位一致），内部按同样的统一
// 约定间接调用目标闭包；float 实参由调用点装箱、由被调 shim 解盒。
int Lowerer::dyn_bound_adapter(int argc) {
    // 按 argc 复用：函数名带 argc，直接查模块函数表（不额外占类成员预算）。
    const std::string adname = pa_format("__pa_dynbound_{}", argc);
    for (size_t i = 0; i < mod_.funcs.size(); ++i)
        if (mod_.funcs[i]->name == adname) return static_cast<int>(i);
    TypePtr ut = t_unknown();
    IRFunction* wf = mod_.add_func(adname);
    const int widx = static_cast<int>(mod_.funcs.size()) - 1;
    wf->ret = ut;
    push_frame(wf, nullptr);
    int entry = new_block("entry");
    switch_to(entry);
    st_->fn_mark = rc_mark_at(st_->fn_mark_block, st_->fn_mark_pos);
    // 环境槽：%r10 = 运行期造的适配器闭包，+16 起第一个 capture 是 cell。
    int es = wf->new_slot(ut);
    st_->env_slot = es;
    wf->env_slot = es;
    st_->borrow_slots.insert(es);
    // 形参：self（丢弃）+ argc 个转发实参。
    int self_slot = wf->new_slot(ut);
    wf->params.push_back(IRParam{"self", ut, self_slot});
    std::vector<int> arg_slots;
    for (int i = 0; i < argc; ++i) {
        int s = wf->new_slot(ut);
        wf->params.push_back(IRParam{pa_format("a{}", i), ut, s});
        arg_slots.push_back(s);
    }
    inc_params();
    // 闭包捕获的 cell（单元素 list[unknown]）里是目标可调用值。
    VReg env = load_slot(es, ut);
    VReg cell = field_load(env, 16, mk_list(ut));
    Inst ix;
    ix.op = IrOp::IndexLoad;
    ix.a = cell;
    ix.b = const_int(0);
    ix.ty = ut;
    VReg target = def(ut, std::move(ix));
    std::vector<VReg> fargs;
    for (int s : arg_slots) fargs.push_back(load_slot(s, ut));
    Inst call;
    call.op = IrOp::Call;
    call.a = target;
    call.args = std::move(fargs);
    call.ty = ut;
    // 调用点的 float 实参已按 unknown 域装箱：通知目标 shim 先解盒。
    call.dyn_boxed_args = true;
    VReg r = def_heap(ut, std::move(call));
    emit_return(r, ut);
    pop_frame();
    return widx;
}

// SysV x86-64 聚合分类：每个 8 字节 chunk 只含 double 字段时走 SSE，
// 否则走整数寄存器。C 结构体字段都是自然对齐的定宽标量，double 不会
// 跨 chunk，因此按 chunk 求并集就够。
}  // namespace pyadamas
