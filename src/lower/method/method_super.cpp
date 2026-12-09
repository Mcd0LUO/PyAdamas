// lower/method_super.cpp —— super() 调用降级（0.754 从 method.cpp 拆出）
#include "lower/impl.h"
#include "lower/method/method_internal.h"

#include "common/pa_format.h"
#include "typecheck/types.h"

namespace pyadamas {

VReg Lowerer::lower_super_call(Attribute& at, Call& c) {
    auto fit = class_state_.fn_owner_class_.find(st_->fn);
    const ClassInfo* owner = fit == class_state_.fn_owner_class_.end() ? nullptr : fit->second;
    if (!owner) {
        err(c.line, c.col, "super() is only supported directly inside a method body");
        return const_none();
    }
    if (st_->fn->params.empty()) {
        err(c.line, c.col, "super() requires a method receiver");
        return const_none();
    }
    // 富异常类的 super().__init__(msg)：基异常没有真实方法表。这里只求值
    // 实参（保持副作用）并记录为消息；字段已由 lower_construct 初始化。
    if (owner->is_exception_class && at.attr == "__init__") {
        VReg self = load_slot(st_->fn->params.front().slot,
                            st_->fn->params.front().ty);
        if (!c.args.empty()) expr(*c.args[0]);
        for (auto& kw : c.keywords) expr(*kw.value);
        (void)self;
        return const_none();
    }
    const MethodInfo* m = nullptr;
    const ClassInfo* declaring = nullptr;
    bool after = false;
    for (const ClassInfo* k : owner->mro) {
        if (!after) {
            if (k == owner) after = true;
            continue;
        }
        if (auto* km = k->own_method(at.attr)) {
            m = km;
            declaring = k;
            break;
        }
    }
    if (!m) {
        err(c.line, c.col,
            pa_format("super() has no method '{}' after class '{}'", at.attr, owner->name));
        return const_none();
    }
    if (m->kind == MethodKind::Normal && m->decorated) {
        // 装饰方法的实现是声明类类属性里的包装函数：显式补上 self。
        const ClassAttrInfo* ca = declaring ? declaring->class_attr(at.attr) : nullptr;
        FuncInfoPtr winfo =
            (ca && ca->ty && ca->ty->kind == TyKind::Func) ? ca->ty->fn : nullptr;
        if (!ca || !winfo || !m->call_sig) {
            err(c.line, c.col,
                pa_format("decorated method '{}.{}' is not available here",
                            declaring ? declaring->name : owner->name, at.attr));
            return const_none();
        }
        VReg fv = class_lower_.class_attr_load(declaring, ca);
        std::vector<VReg> args = bind_args(c, m->call_sig, nullptr);
        const IRParam& selfp = st_->fn->params.front();
        args.insert(args.begin(), load_slot(selfp.slot, selfp.ty));
        Inst in;
        in.op = IrOp::Call;
        in.a = fv;
        in.args = std::move(args);
        TypePtr rt = winfo->ret ? winfo->ret : t_unknown();
        return def_heap(rt, std::move(in));
    }
    if (m->kind != MethodKind::Normal || m->decorated) {
        err(c.line, c.col,
            pa_format("super().{} is not a plain method", at.attr));
        return const_none();
    }
    if (!m->call_sig) {
        err(c.line, c.col, pa_format("super().{} has no known signature", at.attr));
        return const_none();
    }
    auto cid = class_state_.class_ids_.find(owner);
    if (cid == class_state_.class_ids_.end()) {
        err(c.line, c.col, "super() is not available for this class");
        return const_none();
    }
    std::vector<VReg> args = bind_args(c, m->call_sig, m->def);
    const IRParam& selfp = st_->fn->params.front();
    VReg self = load_slot(selfp.slot, selfp.ty);
    // 多继承（0.510，方案 2）：super 的静态解法。declaring 是 MRO 里「owner 之后
    // 第一个定义该方法的类」，编译期就能定；若它是带字段的非 layout 基类（块偏移
    // > 0），直接在调用点把 self 挪到该块起点再**直调**它的真实实现。
    // 不能走「先挪 self 再 SuperVCall」：运行期分派用 self 指针查对象所属类。
    if (declaring && declaring != owner) {
        int block = mi_block_offset(owner, declaring);
        auto dcid = class_state_.class_ids_.find(declaring);
        if (block > 0 && dcid != class_state_.class_ids_.end() && m->slot >= 0 &&
            m->slot < static_cast<int>(mod_.classes[static_cast<size_t>(dcid->second)].vtable.size())) {
            int tfidx = mod_.classes[static_cast<size_t>(dcid->second)].vtable[static_cast<size_t>(m->slot)];
            if (tfidx >= 0 && tfidx < static_cast<int>(mod_.funcs.size()) &&
                !mod_.funcs[static_cast<size_t>(tfidx)]->mi_thunk &&
                mod_.funcs[static_cast<size_t>(tfidx)]->env_slot < 0) {
                Inst ad;
                ad.op = IrOp::Bin;
                ad.bop = BinKind::Add;
                ad.a = self;
                ad.b = const_int(8 * block);
                VReg adj = def(t_int(), std::move(ad));
                Inst cd;
                cd.op = IrOp::CallDirect;
                cd.idx = Operand::func(tfidx);
                cd.args.push_back(adj);
                for (VReg av : args) cd.args.push_back(av);
                TypePtr srt = m->call_sig->ret ? m->call_sig->ret : t_none();
                return def_heap(srt, std::move(cd));
            }
        }
    }
    Inst sv;
    sv.op = IrOp::SuperVCall;
    sv.a = self;
    // 类编号只在模块内唯一；after 类按运行期限定名定位，跨模块继承
    // （基类方法在对象上执行 super()）才能找对位置。
    sv.c = const_str(owner->origin_qualname.empty()
                         ? mod_.runtime_name + "." + owner->name
                         : owner->origin_qualname);
    sv.idx = cid->second;
    sv.imm = m->slot;
    sv.b = const_str(at.attr);
    sv.args = std::move(args);
    TypePtr rt = m->call_sig->ret ? m->call_sig->ret : t_none();
    return def_heap(rt, std::move(sv));
}

}  // namespace pyadamas
