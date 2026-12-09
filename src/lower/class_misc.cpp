// lower/class.cpp —— 类属性、类定义与构造包装
#include "lower/impl.h"
#include <algorithm>
#include <cstdio>

#include "common/pa_format.h"
#include <unordered_map>
#include <map>
#include "typecheck/types.h"

namespace pyadamas {

// class_misc.cpp —— 枚举成员表/构造器包装等类辅助（0.799 从 class.cpp 拆出）

VReg Lowerer::enum_member_list(const ClassInfo* cls) {
    TypePtr elem_ty = mk_class(const_cast<ClassInfo*>(cls));
    TypePtr lt = mk_list(elem_ty);
    VReg l = call_runtime(RtFn::ListNew, lt,
                          {const_int(static_cast<int64_t>(cls->enum_members.size())),
                           const_int(list_kind_filled(lt))});
    push_temp(l);
    for (auto& em : cls->enum_members) {
        const ClassAttrInfo* ca = cls->class_attr(em.name);
        if (!ca) continue;
        VReg mobj = class_attr_load(cls, ca);
        retain_elem(mobj, 1);
        call_void(RtFn::ListAppend, {l, mobj, const_int(1)});
    }
    return l;
}
int Lowerer::compile_ctor_wrapper(ClassDef& clsdef, const ClassInfoPtr& ci, int cid) {
    (void)clsdef;
    const MethodInfo* init = ci->method("__init__");
    FuncInfoPtr sig;
    if (init && init->call_sig) sig = init->call_sig;
    auto ctor = std::make_shared<FuncInfo>();
    ctor->name = "__new_" + ci->name;
    if (sig) {
        ctor->pos = sig->pos;
        ctor->n_posonly = sig->n_posonly;
        ctor->kwonly = sig->kwonly;
        ctor->varargs = sig->varargs;
        ctor->vararg_name = sig->vararg_name;
        ctor->vararg_ty = sig->vararg_ty;
        ctor->kwargs = sig->kwargs;
        ctor->kwarg_name = sig->kwarg_name;
        ctor->kwarg_ty = sig->kwarg_ty;
    }
    TypePtr cls_ty = mk_class(ci.get());
    TypePtr fty = new_ty(TyKind::Func);
    fty->fn = ctor;

    std::string label = pa_format("__pa_new_{}_{}", ci->name, mod_.funcs.size());
    IRFunction* wf = mod_.add_func(label);
    int widx = static_cast<int>(mod_.funcs.size()) - 1;
    wf->ret = cls_ty;
    push_frame(wf, nullptr);
    int entry = new_block("entry");
    switch_to(entry);
    st_->fn_mark = rc_mark_at(st_->fn_mark_block, st_->fn_mark_pos);

    std::vector<int> arg_slots;
    auto add_param = [&](const Param& p) {
        TypePtr T = p.ty ? p.ty : t_unknown();
        int s = wf->new_slot(T);
        wf->params.push_back(IRParam{p.name, T, s});
        st_->slots[p.name] = s;
        arg_slots.push_back(s);
    };
    if (sig) {
        for (auto& p : sig->pos) add_param(p);
        for (auto& p : sig->kwonly) add_param(p);
        // *args/**kwargs 在 ABI 上是额外的 list/dict 形参，导入方
        // bind_args 已经把它们物化好，包装层只负责原样转发。
        if (sig->varargs) {
            Param p;
            p.name = sig->vararg_name.empty() ? "__args" : sig->vararg_name;
            p.ty = mk_list(sig->vararg_ty ? sig->vararg_ty : t_unknown());
            add_param(p);
        }
        if (sig->kwargs) {
            Param p;
            p.name = sig->kwarg_name.empty() ? "__kwargs" : sig->kwarg_name;
            p.ty = mk_dict(t_str(), sig->kwarg_ty ? sig->kwarg_ty : t_unknown());
            add_param(p);
        }
    }
    inc_params();

    Inst on;
    on.op = IrOp::ObjNew;
    on.imm = cid;
    VReg obj = def_heap(cls_ty, std::move(on));

    std::vector<const ClassInfo*> chain;
    for (auto* p = ci.get(); p; p = p->base) chain.push_back(p);
    for (auto it = chain.rbegin(); it != chain.rend(); ++it) {
        for (auto& f : (*it)->fields) {
            if (!f.has_default) continue;
            VReg v;
            if (f.default_lit)
                v = const_literal(*f.default_lit);
            else if (f.default_expr) {
                // 全局名要用**声明这个字段的基类**（(*it)）而不是派生类：
                // 基类在类体求值时写的是 __pyadamas$cbv$<Base>$<field>。
                std::string gname = "__pyadamas$cbv$" + (*it)->name + "$" + f.name;
                if (st_->class_body_globals.count(gname)) {
                    int gi = global_idx(gname);
                    v = load_global(gi, mod_.globals[static_cast<size_t>(gi)].ty);
                } else {
                    v = expr(*f.default_expr);
                }
            }
            else {
                err(clsdef.line, clsdef.col,
                    pa_format("non-literal default of imported field '{}' is not supported yet",
                                f.name), "E3001");
                continue;
            }
            v = coerce(v, vreg_ty(v), f.ty);
            int off = static_cast<int>(8 * (1 + ci->field_index(f.name)));
            store_field(f.ty, obj, off, v);
        }
    }

    if (sig && init->slot >= 0) {
        std::vector<VReg> args;
        for (int s : arg_slots) args.push_back(load_slot(s, wf->slot_ty[s]));
        TypePtr rt = sig->ret ? sig->ret : t_none();
        if (init->decorated) {
            // 装饰后的 __init__ 存在类属性里：走与普通构造一致的分派。
            VReg r = dunder_call(obj, cls_ty, "__init__", std::move(args), rt);
            if (r == kNoReg) {
                // 构造包装函数没有源码位置，错误挂到类定义处。
                err(clsdef.line, clsdef.col,
                    pa_format("decorated __init__ of '{}' has an incompatible signature",
                                ci->name));
            }
        } else {
            Inst vc;
            vc.op = IrOp::VCall;
            vc.a = obj;
            vc.imm = init->slot;
            vc.args = std::move(args);
            VReg r = def_heap(rt, std::move(vc));
            (void)r;
        }
    }
    emit_return(obj, cls_ty);
    finalize_param_borrows();
    finalize_borrow_slots();
    if (st_->rc_pushes == 0)
        erase_mark(st_->fn_mark_block, st_->fn_mark_pos, st_->fn_mark);
    pop_frame();

    // 模块顶层绑定隐藏全局：导入方按 ctor_symbol 加载闭包。
    IRGlobal g;
    g.name = "__pyadamas$new$" + ci->name;
    g.symbol = module_class_new_symbol(opts_.module_symbol, ci->name);
    g.ty = fty;
    int gi = static_cast<int>(mod_.globals.size());
    mod_.globals.push_back(std::move(g));
    mod_state_.global_ids_["__pyadamas$new$" + ci->name] = gi;
    Inst fa;
    fa.op = IrOp::FuncAddr;
    fa.imm = widx;
    VReg fv = def(fty, std::move(fa));
    store_global(gi, fv);
    return widx;
}

// 从 call.cpp 拆出（文件规模闸门；纯移动，行为不变）：枚举按值构造。
VReg Lowerer::lower_enum_by_value(Call& c, const ClassInfo* cls) {
    // Color(1)：按值线性反查成员（CPython EnumMeta.__call__）。
    if (c.args.size() != 1 || !c.keywords.empty()) {
        err(c.line, c.col, pa_format("enum '{}' takes exactly one value argument",
                                       cls->name));
        return const_none();
    }
    const FieldInfo* vfl = cls->field("value");
    TypePtr inst_ty = mk_class(const_cast<ClassInfo*>(cls));
    if (!vfl || !vfl->ty || vfl->ty->kind != TyKind::Int) {
        err(c.line, c.col,
            "enum construction of str-valued enums is not supported yet", "E3001");
        return const_none();
    }
    VReg arg = expr(*c.args[0]);
    arg = coerce(arg, tc_.type_of(c.args[0].get()), t_int());
    int tmp = new_borrow_slot(inst_ty);
    int end = new_block("enum.end");
    int off = static_cast<int>(8 * (1 + cls->field_index("value")));
    for (auto& em : cls->enum_members) {
        const ClassAttrInfo* ca = cls->class_attr(em.name);
        if (!ca) continue;
        VReg mobj = class_attr_load(cls, ca);
        VReg mv = field_load(mobj, off, t_int());
        Inst cmp;
        cmp.op = IrOp::Cmp;
        cmp.cop = CmpKind::Eq;
        cmp.a = arg;
        cmp.b = mv;
        VReg eq = def(t_bool(), std::move(cmp));
        int hit = new_block("enum.hit");
        int next = new_block("enum.next");
        Inst br;
        br.op = IrOp::Branch;
        br.a = eq;
        br.target = hit;
        br.target2 = next;
        emit(std::move(br));
        switch_to(hit);
        store_borrow_slot(tmp, mobj);
        Inst j;
        j.op = IrOp::Jump;
        j.target = end;
        emit(std::move(j));
        switch_to(next);
    }
    call_void(RtFn::Raise,
              {const_str("ValueError"), const_str("enum value is not a valid member")});
    // Raise 是 noreturn：不能发 Jump 到 end（那条假边还会让 tmp 在未初始化
    // 的路径上汇入 load_slot）。
    end_unreachable();
    switch_to(end);
    return load_slot(tmp, inst_ty);
}


}  // namespace pyadamas
