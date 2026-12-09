// lower/method.cpp —— 方法与 super 调用降级
#include "lower/impl.h"
#include <cstdio>

#include "cimport/native_sigs.h"  // 子模块属性链（os.path.*）的声明式签名
#include "common/pa_format.h"
#include "lower/method/method_internal.h"
#include "typecheck/tc_query.h"

namespace pyadamas {

// method_value.cpp —— 方法值/接收者校验（0.814 从 method.cpp 拆出）

bool Lowerer::bm_receiver_ok(const TypePtr& t) {
    TypePtr r = strip_optional(t);
    if (!r) return false;
    switch (r->kind) {
        case TyKind::List:
        case TyKind::Dict:
        case TyKind::Set:
        case TyKind::Str:
        case TyKind::Class: return true;
        default: return false;
    }
}

VReg Lowerer::lower_method_value(Attribute& at) {
    ++side_effect_seq_;

    TypePtr out_ty = tc_.type_of(&at);
    FuncInfoPtr sig = (out_ty && out_ty->kind == TyKind::Func) ? out_ty->fn : nullptr;
    if (!sig) {
        err(at.line, at.col, pa_format("method '{}' has no known signature", at.attr));
        return const_none();
    }

    bool class_recv = class_lower_.is_class_receiver(at);
    const ClassInfo* cls = nullptr;
    VReg recv = kNoReg;
    TypePtr recv_ty = nullptr;
    if (class_recv) {
        cls = class_lower_.class_receiver_cls(at, strip_optional(tc_.type_of(at.value.get())));
        if (!cls) {
            err(at.line, at.col,
                pa_format("method value '{}.{}' is not available here", at.attr, at.attr));
            return const_none();
        }
    } else {
        TypePtr raw = tc_.type_of(at.value.get());
        recv_ty = strip_optional(raw);
        if (!recv_ty || recv_ty->kind != TyKind::Class || !recv_ty->cls) {
            err(at.line, at.col,
                pa_format("method value '{}' requires a class instance", at.attr));
            return const_none();
        }
        cls = recv_ty->cls;
        recv = expr(*at.value);
        if (recv_ty != raw) recv = guard_not_none(recv, pa_format("method '{}'", at.attr));
    }
    const MethodInfo* m = cls->method(at.attr);
    if (!m) {
        err(at.line, at.col, pa_format("'{}' has no method '{}'", cls->name, at.attr));
        return const_none();
    }
    if (m->kind == MethodKind::ClassMethod && (!opts_.is_entry || !m->def)) {
        err(at.line, at.col,
            "method value of a cross-module/dynamic classmethod is not supported yet", "E3001");
        return const_none();
    }
    bool decorated = m->kind == MethodKind::Normal && m->decorated;
    if (class_recv && m->kind == MethodKind::Normal) {
        err(at.line, at.col,
            pa_format("'{}.{}' is an instance method; take the value on an instance",
                        cls->name, at.attr));
        return const_none();
    }
    const ClassAttrInfo* ca = decorated ? cls->class_attr(at.attr) : nullptr;
    if (decorated && !ca) {
        err(at.line, at.col,
            pa_format("decorated method '{}.{}' is not available here", cls->name, at.attr));
        return const_none();
    }

    // 类接收者直接派发到该类 vtable 的最终实现；槽缺失说明没编到。
    int direct = -1;
    int cls_id = -1;
    if (class_recv) {
        auto cid = class_state_.class_ids_.find(cls);
        if (cid == class_state_.class_ids_.end() || m->slot < 0) {
            err(at.line, at.col,
                pa_format("method value '{}.{}' is not available here", cls->name, at.attr));
            return const_none();
        }
        const auto& vt = mod_.classes[static_cast<size_t>(cid->second)].vtable;
        if (m->slot >= static_cast<int>(vt.size()) || vt[static_cast<size_t>(m->slot)] < 0) {
            err(at.line, at.col,
                pa_format("method '{}.{}' was not compiled", cls->name, at.attr));
            return const_none();
        }
        direct = vt[static_cast<size_t>(m->slot)];
        cls_id = cid->second;
    }

    int ncap = class_recv ? 0 : 1;
    TypePtr rty = sig->ret ? sig->ret : t_unknown();
    IRFunction* wf = mod_.add_func(pa_format("__pa_bound_{}_{}", m->name, mod_.funcs.size()));
    int widx = static_cast<int>(mod_.funcs.size()) - 1;
    wf->ret = rty;
    push_frame(wf, nullptr);
    int entry = new_block("entry");
    switch_to(entry);
    st_->fn_mark = rc_mark_at(st_->fn_mark_block, st_->fn_mark_pos);

    std::vector<std::pair<int, TypePtr>> ps;
    for (auto& p : sig->pos) {
        TypePtr T = p.ty ? p.ty : t_unknown();
        int s = wf->new_slot(T);
        wf->params.push_back(IRParam{p.name, T, s});
        ps.emplace_back(s, T);
    }
    for (auto& p : sig->kwonly) {
        TypePtr T = p.ty ? p.ty : t_unknown();
        int s = wf->new_slot(T);
        wf->params.push_back(IRParam{p.name, T, s});
        ps.emplace_back(s, T);
    }
    int es = -1;
    if (ncap) {
        es = wf->new_slot(t_unknown());
        st_->env_slot = es;
        wf->env_slot = es;
        st_->borrow_slots.insert(es);
    }
    inc_params();

    VReg self = kNoReg;
    if (ncap) {
        // 环境槽 16 起是捕获值：每个捕获是一个单元素 cell。
        TypePtr cell_ty = mk_list(recv_ty);
        VReg env = load_slot(es, t_unknown());
        VReg cell = field_load(env, 16, cell_ty);
        Inst in;
        in.op = IrOp::IndexLoad;
        in.a = cell;
        in.b = const_int(0);
        self = def(recv_ty, std::move(in));
    }

    std::vector<VReg> args;
    for (auto& [s, T] : ps) args.push_back(load_slot(s, T));

    VReg r = kNoReg;
    if (decorated) {
        VReg fv = class_lower_.class_attr_load_dyn(self, cls, ca);
        Inst in;
        in.op = IrOp::Call;
        in.a = fv;
        in.args.push_back(self);
        for (VReg a : args) in.args.push_back(a);
        r = def_heap(rty, std::move(in));
    } else if (m->kind != MethodKind::Normal) {
        std::vector<VReg> all;
        if (m->kind == MethodKind::ClassMethod) {
            if (class_recv) {
                all.push_back(const_int(cls_id));
            } else {
                auto cid = class_state_.class_ids_.find(cls);
                all.push_back(const_int(cid == class_state_.class_ids_.end() ? 0 : cid->second));
            }
        }
        for (VReg a : args) all.push_back(a);
        if (class_recv) {
            Inst cd;
            cd.op = IrOp::CallDirect;
            cd.idx = Operand::func(direct);
            cd.args = std::move(all);
            r = def_heap(rty, std::move(cd));
        } else {
            Inst vc;
            vc.op = IrOp::VCallStatic;
            vc.a = self;
            vc.imm = m->slot;
            vc.args = std::move(all);
            r = def_heap(rty, std::move(vc));
        }
    } else {
        Inst vc;
        vc.op = IrOp::VCall;
        vc.a = self;
        vc.imm = m->slot;
        vc.args = std::move(args);
        r = def_heap(rty, std::move(vc));
    }
    emit_return(r, rty);
    pop_frame();

    Inst fc;
    fc.op = IrOp::FuncCode;
    fc.imm = widx;
    VReg code = def(t_int(), std::move(fc));
    VReg closure = call_runtime(RtFn::ClosureNew, out_ty, {code, const_int(ncap)});
    push_temp(closure);
    if (ncap) {
        VReg cell = make_cell_value(recv, recv_ty);
        rc_inc(cell);
        field_store(closure, 16, cell);
    }
    return closure;
}

}  // namespace pyadamas
