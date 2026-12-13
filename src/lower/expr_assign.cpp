// lower/expr_assign.cpp —— 赋值目标与表达式主分派
#include <cstdio>
#include "lower/impl.h"
#include "typecheck/dict_audit.h"
#include "typecheck/dict_demand.h"
#include "common/pa_format.h"
#include <limits>
#include <unordered_map>
#include <cstdlib>
#include "cimport/cimport.h"
#include "typecheck/tc_query.h"

namespace pyadamas {

// ── P5（dynattr）收尾：动态属性协议的降级入口 ─────────────────────
//
// P3 已实现 __getattr__ / __getattribute__ 的方法槽派发；这里补 CPython 的
// 「实例 dict 优先 + 方法调用点派发」。实现放在本文件是因为原来 P3 的
// dynattr_attr_call 是 expr() 里的 lambda（只此一处用它），现在 method.cpp
// 的方法调用点也要复用。

// 构造 obj.<dunder>(name) 的一次 VCall。返回类型：拿得到 MethodInfo 就按
// 声明签名（float 走 xmm、堆值登记临时栈）；只有跨模块接口位时按 float 位 /
// unknown 保守解释。
VReg Lowerer::dynattr_attr_call(VReg obj, const ClassInfo* cls, const char* dunder,
                                int slot, bool ret_float, const std::string& name,
                                TypePtr* ret_out) {
    TypePtr rt = nullptr;
    if (const MethodInfo* m = cls->method(dunder))
        if (m->call_sig && m->call_sig->ret) rt = m->call_sig->ret;
    if (!rt) rt = ret_float ? t_float() : t_unknown();
    if (ret_out) *ret_out = rt;
    Inst vc;
    vc.op = IrOp::VCall;
    vc.a = obj;
    vc.imm = slot;
    vc.args.push_back(const_str(name));
    return def_heap(rt, std::move(vc));
}

// 静态成员查不到时的实例属性读取。
//   * __getattribute__ 存在 → 覆盖所有读（CPython 语义），直接 VCall；
//   * 否则类声明了 __getattr__：类开动态 dict 槽时先查实例 dict，未命中再调
//     __getattr__（运行期入口 pa_dyn_attr_get[_f]）；没有 dict 槽时保持 P3 的
//     直调 VCall（产物逐字节不变）；
//   * 没有可派发的 dunder → kNoReg，调用方回落旧的动态属性路径。
VReg Lowerer::lower_dynattr_get_attr(VReg obj, const ClassInfo* cls, const std::string& name,
                                     TypePtr* ret_out) {
    if (cls->getattribute_slot >= 0)
        return dynattr_attr_call(obj, cls, "__getattribute__", cls->getattribute_slot,
                                 cls->getattribute_ret_float, name, ret_out);
    if (cls->getattr_slot < 0) return kNoReg;
    TypePtr rt = nullptr;
    bool ret_float = cls->getattr_ret_float;
    if (const MethodInfo* m = cls->method("__getattr__")) {
        if (m->call_sig && m->call_sig->ret) {
            rt = m->call_sig->ret;
            ret_float = rt->kind == TyKind::Float;
        }
    }
    // 没有动态 dict 槽：与 P3 一样直调 __getattr__（产物逐字节不变）。
    if (!cls->needs_dict)
        return dynattr_attr_call(obj, cls, "__getattr__", cls->getattr_slot, ret_float, name,
                                 ret_out);
    if (ret_out) *ret_out = ret_float ? t_float() : (rt ? rt : t_unknown());
    if (!ret_float) {
        if (!rt) rt = t_unknown();
        Inst in;
        in.op = IrOp::CallRt;
        in.imm = static_cast<int64_t>(RtFn::DynAttrGet);
        in.args = {obj, const_str(name), const_int(cls->getattr_slot)};
        VReg v = def_heap(rt, std::move(in));
        // 运行期入口返回**拥有引用**（dict 命中先 inc；未命中是 __getattr__ 的
        // 返回值）。CallRt 的 unknown 结果默认按「借用」处理，这里显式登记到
        // 临时栈，语句边界统一释放。
        if (is_unknown(rt)) push_temp_unknown(v);
        return v;
    }
    Inst in;
    in.op = IrOp::CallRt;
    in.imm = static_cast<int64_t>(RtFn::DynAttrGetF);
    in.args = {obj, const_str(name), const_int(cls->getattr_slot)};
    return def(t_float(), std::move(in));
}

VReg Lowerer::expr(Expr& e) {
    if (e.line > 0) cur_line_ = e.line;
    switch (e.kind) {
        case ExprKind::Constant: return lower_constant(static_cast<Constant&>(e));
        case ExprKind::Name: {
            auto& n = static_cast<Name&>(e);
            // 存储类型与 use-site 类型可能不一致：`try` 里首次赋值的变量，
            // except 分支可能看到「未赋值/旧值」，类型检查器把它的静态类型
            // 并成 unknown（见 TypeChecker::stmt_try）。于是槽/闭包按 unknown
            // 存（float 要装箱成 CPYFLOAT），而 try 体内的使用点仍按具体类型
            // （如 float）降级。读出来必须按存储类型解盒，否则装箱字被当成
            // double 直接参与运算/打印（静默错值：打印出 5e-310 的垃圾）。
            TypePtr ty = name_ty(n.id);
            auto load_typed = [&](VReg v) {
                TypePtr use_ty = tc_.type_of(&e);
                if (ty && ty->kind == TyKind::Unknown && use_ty &&
                    use_ty->kind != TyKind::Unknown && !type_eq(ty, use_ty))
                    v = coerce(v, ty, use_ty);
                return v;
            };
            // @classmethod 的 cls：编译期就绑定成所属类。运行时不需要真值
            // （调用点传的类 id 只是占位），直接给常量再改标类型——这样既
            // 不会按堆类型做 rc，也避开了被内层闭包捕获时的 cell 问题。
            if (!st_->class_self_name.empty() && n.id == st_->class_self_name &&
                st_->class_self_ty) {
                if (st_->class_self_dynamic) {
                    int slot = st_->slots.count(n.id) ? st_->slots[n.id] : -1;
                    VReg raw = slot >= 0 ? load_slot(slot, t_int()) : const_int(0);
                    return retype(raw, mk_class_obj(
                                          mk_class(const_cast<ClassInfo*>(st_->class_self_ty))));
                }
                auto cid = class_state_.class_ids_.find(st_->class_self_ty);
                VReg raw = const_int(cid == class_state_.class_ids_.end() ? 0 : cid->second);
                return retype(raw, mk_class(const_cast<ClassInfo*>(st_->class_self_ty)));
            }
            // 0.578：类体求值表（栈顶那层）——带标注的类体赋值是字段，
            // 不在 class_body_attrs 里，必须先在这里命中。
            if (!st_->class_body_vals.empty()) {
                auto& top = st_->class_body_vals.back();
                if (auto it = top.find(n.id); it != top.end()) {
                    if (ir_is_heap(vreg_ty(it->second))) rc_inc(it->second);
                    return it->second;
                }
            }
            if (int cs = comp_slot(n.id); cs >= 0)
                return load_slot(cs, st_->fn->slot_ty[cs]);
            // 类体命名空间：前面几行定义的类属性
            if (auto it = st_->class_body_attrs.find(n.id); it != st_->class_body_attrs.end())
                return load_global(it->second, mod_.globals[static_cast<size_t>(it->second)].ty);
            // 嵌套函数直接引用自己：取当前闭包，而不是外层绑定。
            if (st_->self_def && n.id == st_->self_def->name && !is_cell(n.id) &&
                !is_env(n.id) && !st_->slots.count(n.id)) {
                if (st_->env_slot >= 0) return load_slot(st_->env_slot, st_->self_type);
                Inst fa;
                fa.op = IrOp::FuncAddr;
                fa.imm = st_->self_idx;
                return def(st_->self_type, std::move(fa));
            }
            if (is_cell(n.id)) return load_typed(read_cell(n.id));
            if (is_env(n.id)) return load_typed(read_env(n.id));
            if (auto it = mod_state_.imported_classes_.find(n.id); it != mod_state_.imported_classes_.end())
                return imported_class_object(it->second);
            if (mod_state_.native_aliases_.count(n.id)) {
                // R22：原生类构造器作值（type=Path / f = Path）→ 合成包装闭包。
                auto nit = mod_state_.native_aliases_.find(n.id);
                VReg nv = lower_pathlib(nit->second, tc_.type_of(&e));
                if (nv != kNoReg) return nv;
                err(e.line, e.col,
                    pa_format("native function '{}' cannot be used as a value", n.id));
                return const_none();
            }
            if (resolve_module_alias(n.id)) {
                err(e.line, e.col, pa_format("module '{}' cannot be used as a value", n.id));
                return const_none();
            }
            // 类名在值位置：取类定义点写好的运行期类对象单例。
            if (!is_local(n.id) && class_state_.classes_.count(n.id)) return local_class_object(n.id);
            // P4（lang_gaps）：内建异常类在值位置 → 运行期类对象单例。
            // 以前这里落到 LoadGlobal 读一个不存在的空槽（值退化成 0，
            // contextlib.suppress 的同一性/比较全丢）。现在发 ExcClassObj：
            // 运行期按名字缓存单例（+1 引用），静态类型 ClassObj 带 CLASS tag。
            if (TcQuery::is_exception_type(n.id) && !is_local(n.id) &&
                !st_->globals_decl.count(n.id) &&
                !(st_->scope && st_->scope->vars.count(n.id)) &&
                !(tc_.module_scope() && tc_.module_scope()->vars.count(n.id))) {
                TypePtr tt = tc_.type_of(&e);
                if (!tt || tt->kind != TyKind::ClassObj)
                    tt = mk_class_obj(mk_exception(n.id));
                VReg obj = call_runtime(RtFn::ExcClassObj, tt, {const_str(n.id)});
                push_temp(obj);
                return obj;
            }
            // 类型名在值位置：机器表示是类型名字符串（与 type(x) 同口径），
            // 不能 LoadGlobal 读一个不存在的空槽（那会让 int/float 值全为 0，
            // `t is int` 恒真）。用户自定义的同名绑定优先。
            if (TcQuery::is_type_name(n.id) && !is_local(n.id) &&
                !st_->globals_decl.count(n.id) &&
                !(st_->scope && st_->scope->vars.count(n.id)) &&
                !(tc_.module_scope() && tc_.module_scope()->vars.count(n.id))) {
                TypePtr tt = tc_.type_of(&e);
                if (!tt || tt->kind != TyKind::TypeObj) tt = mk_typeobj(nullptr);
                return retype(const_str(n.id), tt);
            }
            if (st_->globals_decl.count(n.id) || !is_local(n.id)) {
                Inst in;
                in.op = IrOp::LoadGlobal;
                in.idx = Operand::global(global_idx(n.id));
                in.ty = ty;
                return load_typed(def(ty, std::move(in)));
            }
            return load_typed(load_slot(st_->slots[n.id], ty));
        }
        case ExprKind::BinOp: return lower_binop(static_cast<BinOp&>(e));
        case ExprKind::UnaryOp: return lower_unary(static_cast<UnaryOp&>(e));
        case ExprKind::BoolOp: return lower_boolop(static_cast<BoolOp&>(e));
        case ExprKind::Compare: return lower_compare(static_cast<Compare&>(e));
        case ExprKind::Call: return lower_call(static_cast<Call&>(e));
        case ExprKind::Subscript: return lower_subscript(static_cast<Subscript&>(e));
        case ExprKind::List: {
            auto& l = static_cast<ListExpr&>(e);
            return lower_list_like(l.elts, tc_.type_of(&e), false);
        }
        case ExprKind::Tuple: {
            auto& t = static_cast<TupleExpr&>(e);
            return lower_list_like(t.elts, tc_.type_of(&e), true);
        }
        case ExprKind::Set:
            return lower_set(static_cast<SetExpr&>(e), tc_.type_of(&e));
        case ExprKind::Dict:
            return lower_dict(static_cast<DictExpr&>(e), tc_.type_of(&e));
        case ExprKind::ListComp:
        case ExprKind::SetComp:
        case ExprKind::DictComp:
        case ExprKind::GeneratorExp:
            return lower_comp(e);
        case ExprKind::IfExp: return lower_ifexp(static_cast<IfExp&>(e));
        case ExprKind::JoinedStr: return lower_joined(static_cast<JoinedStr&>(e));
        case ExprKind::NamedExpr: {
            auto& n = static_cast<NamedExpr&>(e);
            VReg v = expr(*n.value);
            assign_to(*n.target, v, tc_.type_of(n.value.get()));
            return v;
        }
        case ExprKind::Yield: return lower_yield(e);
        case ExprKind::Await: return lower_await(e);
        case ExprKind::Go: return lower_go(e);
        case ExprKind::YieldFrom:
            return lower_yield_from(static_cast<YieldFrom&>(e));
        case ExprKind::FormattedValue: {
            // 顶层 FormattedValue 只会出现在 f-string 内部，单独出现说明
            // 上游构造有问题；按表达式处理即可。
            auto& fv = static_cast<FormattedValue&>(e);
            return convert_to(expr(*fv.value), tc_.type_of(fv.value.get()), t_str());
        }
        case ExprKind::Attribute: {
            auto& a = static_cast<Attribute&>(e);
            // P4（dynattr）：CPython 动态属性协议派发。__getattribute__ 覆盖
            // **所有**实例属性读；__getattr__ 只在静态成员全缺失时兜底。
            // 两者都是普通方法槽，VCall 按对象 vtable 分派（子类覆写同槽生效，
            // 跨模块导入的类槽号由定义模块的接口带过来）。
            // 返回类型：拿得到 MethodInfo 就按声明签名解释（float 走 xmm、堆值
            // 登记临时栈）；只有跨模块继承拿不到签名时按接口里的 float 位 /
            // unknown 域解释。
            // P5：派发实现挪到 dynattr_attr_call()/lower_dynattr_get_attr()
            // （method.cpp 的方法调用点也要复用，见本文件头）。
            if (auto* n = dynamic_cast<Name*>(a.value.get())) {
                if (const CImportDecl* cd = tc_.cmodule(n->id)) {
                    for (auto& k : cd->consts) {
                        if (k.name != a.attr) continue;
                        switch (k.kind) {
                            case CKind::Float: return const_float(k.f);
                            case CKind::Bool: return const_bool(k.b);
                            case CKind::Str: return const_str(k.s);
                            case CKind::Int8:
                            case CKind::Int16:
                            case CKind::UInt8:
                            case CKind::UInt16:
                            case CKind::UInt64:
                                // 定宽常量带自己的类型（u64 大字面量存位模式），
                                // 与 ckind_type 的静态类型一致。
                                return const_int_ty(k.i, ckind_type(k.kind));
                            default: return const_int(k.i);
                        }
                    }
                    for (auto& v : cd->vars) {
                        if (v.py_name != a.attr) continue;
                        int vidx = extern_var_idx(v);
                        TypePtr vt = cvar_type(v);
                        Inst in;
                        in.op = IrOp::LoadExtern;
                        in.idx = Operand::ext(vidx);
                        in.imm = v.addr_of ? 1 : 0;  // 0.562：数组变量取符号地址
                        in.ty = vt;
                        return def_heap(vt, std::move(in));
                    }
                    for (auto& x : cd->externs)
                        if (x.py_name == a.attr) {
                            err(e.line, e.col,
                                pa_format("extern function '{}.{}' must be called", n->id,
                                            a.attr));
                            return const_none();
                        }
                    err(e.line, e.col,
                        pa_format("cimport '{}' has no member '{}'", n->id, a.attr));
                    return const_none();
                }
            }
            if (auto* n = dynamic_cast<Name*>(a.value.get())) {
                if (auto mod = resolve_module_alias(n->id); mod && mod->builtin) {
                    VReg bv;
                    TypePtr bty;
                    if (builtin_value(mod->name, a.attr, bv, bty)) return bv;
                    if (!mod->source_globals.count(a.attr)) {
                        err(e.line, e.col,
                            pa_format("native function '{}.{}' must be called", n->id, a.attr));
                        return const_none();
                    }
                    // stdlib 扩展的全局：继续走下面的外部全局加载。
                }
            }
            if (auto* n = dynamic_cast<Name*>(a.value.get())) {
                if (auto mod = resolve_module_alias(n->id)) {
                    if (auto ci = mod->classes.find(a.attr); ci != mod->classes.end())
                        return imported_class_object(ci->second);
                }
            }
            if (auto gi = module_member(a))
                return load_global(*gi, mod_.globals[*gi].ty);
            TypePtr raw = tc_.type_of(a.value.get());
            TypePtr ot = strip_optional(raw);
            bool opt = ot != raw;
            // P2：接收者是**类对象**（mod.C / 类名当值）时，下面走的虽然也是
            // Class 分支，但属性解析不到不能落到运行期 AttrGet —— 类对象没有
            // 属性字典，AttrGet 只会给出 0（静默错值），而单文件路径在类接收者
            // 分支是编译期报错的。记下这个事实，兜底处按同样口径报错。
            bool from_class_obj = false;
            if (ot && ot->kind == TyKind::ClassObj) {
                if (a.attr == "__name__") {
                    /* 0.954：cls / 类值运行期有两种表示（类 id 或类对象指针），
                       统一走 pa_class_name_any 按形态分派。静态类名常量会让继承
                       调用拿到父类名（第 203 轮 ASan 发现）。 */
                    VReg cv = expr(*a.value);
                    VReg s = call_runtime(RtFn::ClassNameAny, t_str(), {cv});
                    push_temp(s);
                    return s;
                }
                if (!ot->sub.empty()) {
                    ot = ot->sub[0];
                    from_class_obj = true;
                }
            }
            // P4（lang_gaps）：自定义异常类静态类型仍是 Class（名字机制），
            // 值是类对象单例；__name__ 走运行期类名。
            if (opts_.lang_gaps && ot && ot->kind == TyKind::Class && ot->cls &&
                ot->cls->is_exception_class && a.attr == "__name__") {
                VReg cv = expr(*a.value);
                VReg s = call_runtime(RtFn::ClassName, t_str(), {cv});
                push_temp(s);
                return s;
            }
            if (ot && (ot->kind == TyKind::Struct || ot->kind == TyKind::StructPtr)) {
                const StructInfo* s = ot->st;
                if (!s) {
                    err(e.line, e.col, pa_format("struct has no field '{}'", a.attr));
                    return const_none();
                }
                const StructFieldInfo* f = s->field(a.attr);
                if (!f) {
                    err(e.line, e.col,
                        pa_format("struct '{}' has no field '{}'", s->name, a.attr));
                    return const_none();
                }
                VReg obj = expr(*a.value);
                if (opt) obj = guard_not_none(obj, pa_format("attribute '{}'", a.attr));
                // .cpya 定长数组字段：读属性得到元素地址（不读元素值），
                // 后续 p.buf[i] / p.grid[i][j] / 把 p.buf 当 ptr 传给 C 都从
                // 这个地址出发。
                if (f->is_array()) return retype(field_addr(obj, f->offset), c_array_view_type(*f));
                // 按值嵌套的 struct/union 字段：返回字段地址（不读 8 字节当指针）。
                if (f->ty && f->ty->kind == TyKind::Struct && f->ty->st)
                    return retype(field_addr(obj, f->offset),
                                  mk_optional(mk_struct_ptr(f->ty->st)));
                return field_load(obj, static_cast<int>(f->offset), f->ty,
                                  static_cast<uint8_t>(f->size), f->c_unsigned);
            }
            if (ot && ot->kind == TyKind::Exception) {
                VReg ev = expr(*a.value);
                if (a.attr == "args")
                    return call_runtime(RtFn::ExcValueArgs, mk_tuple_rest(t_str()), {ev});
                if (a.attr == "__cause__")
                    return call_runtime(RtFn::ExcValueCause,
                                        mk_optional(mk_exception("Exception")), {ev});
                // 异常值只有 args / __cause__ 两个真属性。其它属性以前一律
                // retype 成 unknown 放行，降级后把异常对象指针当值用（实测
                // print(e.__traceback__) 打出 99498760223040），是静默算错。
                // 现在明确拒绝：__traceback__/__context__ 在 CPython 里是
                // 真属性但本项目没实现，消息写「未实现」；其余名字按不存在报。
                if (a.attr == "__traceback__" || a.attr == "__context__" ||
                    a.attr == "__suppress_context__")
                    err(e.line, e.col,
                        pa_format("exception attribute '{}' is not implemented yet", a.attr));
                else
                    err(e.line, e.col,
                        pa_format("'{}' object has no attribute '{}'", type_name(ot), a.attr));
                return const_none();
            }
            if (ot && ot->kind == TyKind::TypeObj) {
                VReg tv = expr(*a.value);  // interned 类型名
                if (a.attr == "__name__") return retype(tv, t_str());
                err(e.line, e.col,
                    pa_format("'type' object has no attribute '{}'", a.attr));
                return const_none();
            }
            // 0.567：PEP 750 的 Template / Interpolation 属性。
            if (ot && ot->kind == TyKind::Template) {
                VReg tv = expr(*a.value);
                if (a.attr == "strings")
                    return call_runtime(RtFn::TemplateStrings, mk_list(t_str()), {tv});
                if (a.attr == "interpolations")
                    return call_runtime(RtFn::TemplateInterps, mk_list(t_template()), {tv});
                if (a.attr == "values")
                    return call_runtime(RtFn::TemplateValues, mk_list(t_unknown()), {tv});
                if (a.attr == "value")
                    return call_runtime(RtFn::InterpValue, t_unknown(), {tv});
                if (a.attr == "expression")
                    return call_runtime(RtFn::InterpExpr, t_str(), {tv});
                if (a.attr == "conversion")
                    return call_runtime(RtFn::InterpConv, t_str(), {tv});
                if (a.attr == "format_spec")
                    return call_runtime(RtFn::InterpFmt, t_str(), {tv});
                err(e.line, e.col,
                    pa_format("'Template' object has no attribute '{}'", a.attr));
                return const_none();
            }
            if (ot && ot->kind == TyKind::File) {
                VReg fv = expr(*a.value);
                if (opt) fv = guard_not_none(fv, pa_format("attribute '{}'", a.attr));
                if (a.attr == "closed")
                    return call_runtime(RtFn::FileClosed, t_bool(), {fv});
                if (a.attr == "name" || a.attr == "mode" || a.attr == "encoding" ||
                    a.attr == "errors") {
                    RtFn fn = a.attr == "name"     ? RtFn::FileName
                              : a.attr == "mode"   ? RtFn::FileMode
                              : a.attr == "encoding" ? RtFn::FileEncoding
                                                     : RtFn::FileErrors;
                    VReg s = call_runtime(fn, t_str(), {fv});
                    push_temp(s);
                    return s;
                }
                err(e.line, e.col,
                    pa_format("'file' object has no attribute '{}'", a.attr));
                return const_none();
            }
            if (ot && ot->kind == TyKind::DateTime) {
                VReg dv = expr(*a.value);
                if (opt) dv = guard_not_none(dv, pa_format("attribute '{}'", a.attr));
                static const std::unordered_map<std::string, int64_t> kDtFields = {
                    {"year", 0}, {"month", 1}, {"day", 2},
                    {"hour", 3}, {"minute", 4}, {"second", 5},
                };
                if (auto it = kDtFields.find(a.attr); it != kDtFields.end())
                    return call_runtime(RtFn::DateTimeField, t_int(), {dv, const_int(it->second)});
                err(e.line, e.col,
                    pa_format("'datetime' object has no attribute '{}'", a.attr));
                return const_none();
            }
            if (ot && ot->kind == TyKind::Complex) {  // C3（0.534）：real / imag
                VReg zv = expr(*a.value);
                if (opt) zv = guard_not_none(zv, pa_format("attribute '{}'", a.attr));
                if (a.attr == "real") return call_runtime(RtFn::ComplexReal, t_float(), {zv});
                if (a.attr == "imag") return call_runtime(RtFn::ComplexImag, t_float(), {zv});
                err(e.line, e.col,
                    pa_format("'complex' object has no attribute '{}'", a.attr));
                return const_none();
            }
            if (ot && ot->kind == TyKind::TimeDelta) {
                VReg tv = expr(*a.value);
                if (opt) tv = guard_not_none(tv, pa_format("attribute '{}'", a.attr));
                static const std::unordered_map<std::string, int64_t> kTdFields = {
                    {"days", 0}, {"seconds", 1}, {"microseconds", 2},
                };
                if (auto it = kTdFields.find(a.attr); it != kTdFields.end())
                    return call_runtime(RtFn::TimeDeltaField, t_int(),
                                        {tv, const_int(it->second)});
                err(e.line, e.col,
                    pa_format("'timedelta' object has no attribute '{}'", a.attr));
                return const_none();
            }
            if (ot && ot->kind == TyKind::Path) {
                VReg pv = expr(*a.value);
                if (opt) pv = guard_not_none(pv, pa_format("attribute '{}'", a.attr));
                if (a.attr == "name" || a.attr == "stem" || a.attr == "suffix") {
                    RtFn fn = a.attr == "name"    ? RtFn::PathName
                              : a.attr == "stem"  ? RtFn::PathStem
                                                  : RtFn::PathSuffix;
                    VReg s = call_runtime(fn, t_str(), {pv});
                    push_temp(s);
                    return s;
                }
                if (a.attr == "parent") {
                    VReg s = call_runtime(RtFn::PathParent, new_ty(TyKind::Path), {pv});
                    push_temp(s);
                    return s;
                }
                if (a.attr == "parts") {
                    TypePtr lt = mk_tuple_rest(t_str());
                    VReg v = call_runtime(RtFn::PathParts, lt, {pv});
                    push_temp(v);
                    return v;
                }
                err(e.line, e.col,
                    pa_format("'pathlib.Path' object has no attribute '{}'", a.attr));
                return const_none();
            }
            if (ot && ot->kind == TyKind::Deque) {
                VReg dv = expr(*a.value);
                if (opt) dv = guard_not_none(dv, pa_format("attribute '{}'", a.attr));
                if (a.attr == "maxlen")
                    return call_runtime(RtFn::DequeMaxlen, t_int(), {dv});
                err(e.line, e.col,
                    pa_format("'collections.deque' object has no attribute '{}'", a.attr));
                return const_none();
            }
            if (ot && ot->kind == TyKind::CompletedProcess) {
                VReg pv = expr(*a.value);
                if (opt)
                    pv = guard_not_none(pv, pa_format("attribute '{}'", a.attr));
                if (a.attr == "returncode")
                    return call_runtime(RtFn::SubprocessReturnCode, t_int(), {pv});
                if (a.attr == "stdout" || a.attr == "stderr") {
                    RtFn fn = a.attr == "stdout" ? RtFn::SubprocessStdout
                                                 : RtFn::SubprocessStderr;
                    VReg s = call_runtime(fn, t_str(), {pv});
                    push_temp(s);
                    return s;
                }
                err(e.line, e.col,
                    pa_format("'CompletedProcess' object has no attribute '{}'", a.attr));
                return const_none();
            }
            if (ot && ot->kind == TyKind::FloatInfo) {
                (void)expr(*a.value);
                // 三个 float 属性是编译期常量（<float.h> 的 DBL_*，与 CPython 同 libc，
                // 十进制字面量就是它们的最短往返表示）——直接发常量，避免 f64 返回值的
                // 运行期调用编组（实测那条路在 asm 里 movsd 操作数不匹配）。
                if (a.attr == "epsilon") return const_float(2.220446049250313e-16);
                if (a.attr == "max") return const_float(1.7976931348623157e+308);
                if (a.attr == "min") return const_float(2.2250738585072014e-308);
                static const char* kFI[] = {"dig",     "mant_dig",   "max_exp", "max_10_exp",
                                            "min_exp", "min_10_exp", "radix",   "rounds"};
                for (int i = 0; i < 8; ++i)
                    if (a.attr == kFI[i])
                        return call_runtime(RtFn::SysFloatInfoI, t_int(), {const_int(i)});
                err(e.line, e.col,
                    pa_format("'sys.float_info' object has no attribute '{}'", a.attr));
                return const_none();
            }
            if (ot && ot->kind == TyKind::SysFlags) {
                (void)expr(*a.value);
                static const char* kFL[] = {"debug",         "inspect",       "interactive",
                                            "optimize",      "dont_write_bytecode",
                                            "no_user_site", "no_site",       "ignore_environment",
                                            "verbose",      "bytes_warning", "quiet",
                                            "hash_randomization", "isolated",  "dev_mode",
                                            "utf8_mode"};
                for (int i = 0; i < 15; ++i)
                    if (a.attr == kFL[i])
                        return call_runtime(RtFn::SysFlagField, t_int(), {const_int(i)});
                err(e.line, e.col,
                    pa_format("'sys.flags' object has no attribute '{}'", a.attr));
                return const_none();
            }
            if (ot && ot->kind == TyKind::UnameInfo) {
                VReg uv = expr(*a.value);
                if (opt) uv = guard_not_none(uv, pa_format("attribute '{}'", a.attr));
                static const char* kUnameFields[] = {"sysname", "nodename", "release",
                                                    "version", "machine"};
                (void)uv;
                for (int i = 0; i < 5; ++i) {
                    if (a.attr == kUnameFields[i]) {
                        VReg s = call_runtime(RtFn::OsUnameField, t_str(), {const_int(i)});
                        push_temp(s);
                        return s;
                    }
                }
                err(e.line, e.col,
                    pa_format("'posix.uname_result' object has no attribute '{}'", a.attr));
                return const_none();
            }
            if (ot && ot->kind == TyKind::StructTime) {
                VReg tv = expr(*a.value);
                if (opt) tv = guard_not_none(tv, pa_format("attribute '{}'", a.attr));
                static const char* kTmFields[] = {"tm_year", "tm_mon",  "tm_mday", "tm_hour",
                                                 "tm_min",  "tm_sec",  "tm_wday", "tm_yday",
                                                 "tm_isdst"};
                for (int i = 0; i < 9; ++i) {
                    if (a.attr == kTmFields[i])
                        return call_runtime(RtFn::ListGet, t_int(), {tv, const_int(i)});
                }
                err(e.line, e.col,
                    pa_format("'time.struct_time' object has no attribute '{}'", a.attr));
                return const_none();
            }
            if (ot && ot->kind == TyKind::StatResult) {
                VReg sv = expr(*a.value);
                if (opt) sv = guard_not_none(sv, pa_format("attribute '{}'", a.attr));
                static const char* kStatFields[] = {"st_mode",  "st_ino",  "st_dev",   "st_nlink",
                                                    "st_uid",   "st_gid",  "st_size",  "st_atime",
                                                    "st_mtime", "st_ctime"};
                for (int i = 0; i < 10; ++i) {
                    if (a.attr == kStatFields[i])
                        return call_runtime(RtFn::ListGet, t_int(), {sv, const_int(i)});
                }
                err(e.line, e.col,
                    pa_format("'os.stat_result' object has no attribute '{}'", a.attr));
                return const_none();
            }
            if (ot && ot->kind == TyKind::Popen) {
                VReg pv = expr(*a.value);
                if (opt) pv = guard_not_none(pv, pa_format("attribute '{}'", a.attr));
                if (a.attr == "pid") return call_runtime(RtFn::PopenPid, t_int(), {pv});
                if (a.attr == "returncode")
                    return call_runtime(RtFn::PopenReturnCode, t_int(), {pv});
                if (a.attr == "stdout" || a.attr == "stderr" || a.attr == "stdin") {
                    RtFn fn = a.attr == "stdout"   ? RtFn::PopenStdout
                              : a.attr == "stderr" ? RtFn::PopenStderr
                                                   : RtFn::PopenStdin;
                    VReg f = call_runtime(fn, t_file(), {pv});
                    push_temp(f);
                    return f;
                }
                err(e.line, e.col,
                    pa_format("'Popen' object has no attribute '{}'", a.attr));
                return const_none();
            }
            if (ot && ot->kind == TyKind::Regex) {
                VReg rv = expr(*a.value);
                if (opt) rv = guard_not_none(rv, pa_format("attribute '{}'", a.attr));
                if (a.attr == "groups")
                    return call_runtime(RtFn::RegexPatternGroups, t_int(), {rv});
                if (a.attr == "flags")
                    return call_runtime(RtFn::RegexPatternFlags, t_int(), {rv});
                if (a.attr == "pattern") {
                    VReg s = call_runtime(RtFn::RegexPatternStr, t_str(), {rv});
                    push_temp(s);
                    return s;
                }
                err(e.line, e.col, pa_format("re.Pattern has no attribute '{}'", a.attr));
                return const_none();
            }
            if (ot && ot->kind == TyKind::Match) {
                VReg mv = expr(*a.value);
                if (opt) mv = guard_not_none(mv, pa_format("attribute '{}'", a.attr));
                if (a.attr == "lastindex")
                    return call_runtime(RtFn::RegexLastIndex, t_int(), {mv});
                if (a.attr == "lastgroup") {
                    VReg s = call_runtime(RtFn::RegexLastGroup, t_str(), {mv});
                    push_temp(s);
                    return s;
                }
                err(e.line, e.col, pa_format("re.Match has no attribute '{}'", a.attr));
                return const_none();
            }
            if (ot && ot->kind == TyKind::Class && ot->cls) {
                // 类接收者：`C.x` / `cls.x` 读的是类属性那份共享存储，
                // 接收者本身不是可求值的值，不能走下面的实例路径。
                if (class_lower_.is_class_receiver(a)) {
                    const ClassInfo* rcls = class_lower_.class_receiver_cls(a, ot);
                    if (rcls) {
                        if (const ClassAttrInfo* ca = rcls->class_attr(a.attr))
                            return class_lower_.class_attr_load(rcls, ca);
                        if (rcls->method(a.attr)) return lower_method_value(a);
                        if (rcls->field(a.attr))
                            err(e.line, e.col,
                                pa_format("'{}.{}' is an instance field, not a class attribute",
                                            rcls->name, a.attr));
                        else
                            err(e.line, e.col,
                                pa_format("class '{}' has no attribute '{}'", rcls->name,
                                            a.attr));
                        return const_none();
                    }
                }
                // P4（dynattr）：__getattribute__ 覆盖所有实例属性读（含静态命中
                // 的字段/方法/property/类属性）。类对象接收者（C.x / mod.C.x）
                // 读的是类对象/元类属性，不走实例协议。
                if (!from_class_obj && ot->cls->getattribute_slot >= 0) {
                    VReg obj = expr(*a.value);
                    if (opt) obj = guard_not_none(obj, pa_format("attribute '{}'", a.attr));
                    return dynattr_attr_call(obj, ot->cls, "__getattribute__",
                                             ot->cls->getattribute_slot,
                                             ot->cls->getattribute_ret_float, a.attr);
                }
                // P2 附带：类对象上读 @property（mod.K.p）会把类对象当 self 传给
                // getter，读实例字段时直接段错误（改动前实测 exit 139）。单文件
                // 的类接收者分支对 property 名是编译期报错的，这里对齐。
                // 只影响类对象接收者；实例上的 property 读取不变。
                if (from_class_obj && ot->cls->property(a.attr)) {
                    err(e.line, e.col,
                        pa_format("class '{}' has no attribute '{}'", ot->cls->name,
                                    a.attr));
                    return const_none();
                }
                if (const PropertyInfo* p = ot->cls->property(a.attr)) {
                    ++side_effect_seq_;  // getter 可能改动容器
                    if (!p->owner || p->getter < 0 ||
                        p->getter >= static_cast<int>(p->owner->methods.size())) {
                        err(e.line, e.col,
                            pa_format("property '{}' has no getter", a.attr));
                        return const_none();
                    }
                    const MethodInfo& gm = p->owner->methods[p->getter];
                    VReg obj = expr(*a.value);
                    if (opt) obj = guard_not_none(obj, pa_format("property '{}'", a.attr));
                    Inst vc;
                    vc.op = IrOp::VCall;
                    vc.a = obj;
                    vc.imm = gm.slot;
                    TypePtr rt = gm.call_sig && gm.call_sig->ret ? gm.call_sig->ret
                                                                 : t_unknown();
                    return def_heap(rt, std::move(vc));
                }
                if (auto* f = ot->cls->field(a.attr)) {
                    VReg obj = expr(*a.value);
                    if (opt) obj = guard_not_none(obj, pa_format("attribute '{}'", a.attr));
                    int off = static_cast<int>(8 * (1 + ot->cls->field_index(a.attr)));
                    return field_load(obj, off, f->ty);
                }
                // 实例字段没有，回退到类属性（Python 的实例查找顺序）。
                // 装饰方法在类属性里也有包装函数，但方法值要绑定接收者，
                // 必须按方法处理。
                if (ot->cls->method(a.attr)) return lower_method_value(a);
                if (const ClassAttrInfo* ca = ot->cls->class_attr(a.attr)) {
                    VReg obj = expr(*a.value);
                    if (opt) obj = guard_not_none(obj, pa_format("attribute '{}'", a.attr));
                    return class_lower_.class_attr_load_dyn(obj, ot->cls, ca);
                }
                // 类对象接收者解析不到属性：与单文件（类接收者）分支同口径，
                // 编译期报错。运行期 AttrGet 对类对象只会返回 0（没有属性字典），
                // 那样 mod.Color.__members__ / mod.C.运行时类属性 会静默给 0。
                if (from_class_obj) {
                    err(e.line, e.col,
                        pa_format("class '{}' has no attribute '{}'", ot->cls->name,
                                    a.attr));
                    return const_none();
                }
                // P4/P5（dynattr）：静态查不到，但类（或 MRO）声明了 __getattr__ →
                // 运行期按方法槽调用（CPython 语义）。不再降级成「动态 dict
                // 读缺省 0」——那会把 __getattr__ 的返回值静默吞掉。
                // P5 补 CPython 的实例 dict 优先：类开了动态 dict 槽（needs_dict）
                // 时先查 dict，未命中再调 __getattr__；没开槽时走 P3 的直调 VCall
                // （产物逐字节不变）。
                if (ot->cls->getattr_slot >= 0) {
                    VReg obj = expr(*a.value);
                    if (opt) obj = guard_not_none(obj, pa_format("attribute '{}'", a.attr));
                    return lower_dynattr_get_attr(obj, ot->cls, a.attr);
                }
                // 静态没有这个属性：查运行期动态属性表。
                dict_audit::write("lower", mod_.source_path, ot->cls,
                                  "lower:expr:attr-read-fallback");
                dict_demand::mark(ot->cls);
                VReg obj2 = expr(*a.value);
                if (opt) obj2 = guard_not_none(obj2, pa_format("attribute '{}'", a.attr));
                return call_runtime(RtFn::AttrGet, t_unknown(),
                                   {obj2, const_str(a.attr), const_int(0)});
            }
            // 0.877（M3）：unknown/联合接收者的普通字段读走动态车道（运行期按名字
            // 沿 MRO 链查字段表）。属性/property/动态 dict 暂不支持 → 运行期 AttributeError。
            if (!ot || ot->kind == TyKind::Unknown || is_union_ty(ot)) {
                VReg obj = expr(*a.value);
                if (opt) obj = guard_not_none(obj, pa_format("attribute '{}'", a.attr));
                // P6：动态字段表此时才需要类型位（codegen 按此门控元数据格式）。
                mod_.dyn_attr_meta = true;
                VReg v = call_runtime(RtFn::DynGetAttr, t_unknown(), {obj, const_str(a.attr)});
                // pa_dyn_get_attr 返回**拥有引用**（dict/字段命中先 inc；P6 起方法
                // 命中还会新造绑定方法值闭包）。CallRt 的 unknown 结果默认按借用
                // 处理，这里登记到临时栈，语句边界统一释放（与 P5 的
                // DynAttrGet/DynGetAttrNeed 同口径；此前漏登记，堆字段读会漏一份）。
                push_temp_unknown(v);
                return v;
            }
            {
                TypePtr rt = tc_.type_of(a.value.get());
                if (rt && rt->kind == TyKind::Range) {
                    if (a.attr == "start" || a.attr == "stop" || a.attr == "step") {
                        VReg r = expr(*a.value);
                        RtFn fn = a.attr == "start"   ? RtFn::RangeFirst
                                  : a.attr == "stop"  ? RtFn::RangeStop
                                                      : RtFn::RangeStep;
                        return call_runtime(fn, t_int(), {r});
                    }
                    err(e.line, e.col,
                        pa_format("'range' object has no attribute '{}'", a.attr));
                    return const_none();
                }
            }
            err(e.line, e.col, "attribute access is only supported as a method call");
            return const_none();
        }
        case ExprKind::Starred: {
            err(e.line, e.col, "starred expression is not allowed here");
            return const_none();
        }
        case ExprKind::Slice:
            err(e.line, e.col, "slice is not supported by the code generator yet", "E3001");
            return const_none();
        case ExprKind::Lambda:
            err(e.line, e.col,
                "lambda in a class-body value is not supported by the code generator yet", "E3001");
            return const_none();
        default:
            err(e.line, e.col, pa_format("expression kind {} is not supported by the code generator",
                                          static_cast<int>(e.kind)), "E3001");
            return const_none();
    }
}


}  // namespace pyadamas
