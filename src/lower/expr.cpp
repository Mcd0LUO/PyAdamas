// lower/expr.cpp —— 表达式降级：容器提升与公共入口
#include "lower/impl.h"
#include "common/pa_format.h"
#include "typecheck/types.h"

namespace pyadamas {


bool Lowerer::bad_elem(const TypePtr& from, const TypePtr& to) {
    // 元素跨数值域的容器（list[int] → list[float] 等）要逐元素转换并重新分配，
    // 现在没做。宁可报错，也不要让 double 槽里躺整数位模式。
    if (!from || !to || from->kind != to->kind) return false;
    auto diff = [](const TypePtr& a, const TypePtr& b) {
        if (!a || !b || a->kind == TyKind::Unknown || b->kind == TyKind::Unknown)
            return false;
        // float 与 big 都是「槽里表示的域」不同：int 位模式搬过去会被重新解释。
        return ((a->kind == TyKind::Float) != (b->kind == TyKind::Float)) ||
               ((a->kind == TyKind::Big) != (b->kind == TyKind::Big));
    };
    // 元组：元素类型不一致时由 convert_to 的重建分支逐元素转换（0.359）。
    // 走下面的 promote_container 拷贝循环会把 int 位模式原样搬进 float/big
    // 槽里（`def f() -> tuple[float, float]: return 1, 2` 曾打印
    // (5e-324, 1e-323)）。
    if (from->kind == TyKind::Tuple && !to->variadic) return false;
    if (from->kind == TyKind::List || from->kind == TyKind::Tuple) {
        if (from->sub.empty() || to->sub.empty()) return false;
        // 递归（0.629）：list[list[int]] → list[list[float]] 只比最外层会放行，
        // 内层整数位模式被当成浮点读（实测 f([[[1, 2]]]) 打印 5e-324）。
        if (diff(from->sub[0], to->sub[0])) return true;
        const TypePtr& fa = from->sub[0];
        const TypePtr& ta = to->sub[0];
        if (fa && ta && (fa->kind == TyKind::List || fa->kind == TyKind::Tuple) &&
            fa->kind == ta->kind)
            return bad_elem(fa, ta);
        return false;
    }
    if (from->kind == TyKind::Dict) {
        if (from->sub.size() < 2 || to->sub.size() < 2) return false;
        // 键也要看：dict[int,str] 赋给 dict[big,str] 时键不做转换，运行期按
        // big 哈希查 raw 键永远查不到（静默 False）。这里让它明确报错。
        return diff(from->sub[0], to->sub[0]) || diff(from->sub[1], to->sub[1]);
    }
    if (from->kind == TyKind::Set) {
        if (from->sub.empty() || to->sub.empty()) return false;
        return diff(from->sub[0], to->sub[0]);
    }
    return false;
}

VReg Lowerer::local_class_object(const std::string& name) {
    auto it = class_state_.classes_.find(name);
    if (it == class_state_.classes_.end()) {
        err(0, 0, pa_format("class '{}' is not available here", name));
        return const_none();
    }
    TypePtr obj_ty = mk_class_obj(mk_class(it->second.get()));
    int gi = global_idx_as("__pyadamas$class$" + name, obj_ty);
    return load_global(gi, obj_ty);
}

VReg Lowerer::imported_class_object(const ImportedClass& ic) {
    TypePtr obj_ty = mk_class_obj(mk_class(ic.cls.get()));
    TypePtr fty = new_ty(TyKind::Func);
    fty->fn = ic.ctor_sig;
    int cgi = extern_global(ic.ctor_symbol, ic.ctor_symbol, fty);
    VReg ctor = load_global(cgi, fty);
    std::string qual = !ic.qualname.empty()
                           ? ic.qualname
                           : (ic.module.empty() ? ic.cls->name : ic.module + "." + ic.cls->name);
    VReg vtable = const_int(0);
    if (ic.cls->imported()) {
        std::string sym = module_class_vtable_symbol(ic.cls->origin_module,
                                                     ic.cls->external_name());
        int gi = extern_global(sym, sym, t_int());
        Inst ga;
        ga.op = IrOp::GlobalAddr;
        ga.idx = Operand::global(gi);
        vtable = def(t_int(), std::move(ga));
    }
    // 类对象必须**单例**（0.630）：每次求值都 ClassNew 会让 `mod.Cls is mod.Cls` 为 False，
    // 循环里引用导入类还会每轮分配。按构造符号做模块级懒初始化缓存。
    int cache = global_idx_as("__pyadamas$implcls$" + ic.ctor_symbol, obj_ty);
    VReg cached = load_global(cache, obj_ty);
    int have = new_block("implcls.have");
    int make = new_block("implcls.make");
    int done = new_block("implcls.end");
    int out = new_temp_slot(obj_ty);
    {
        Inst ne;
        ne.op = IrOp::Cmp;
        ne.cop = CmpKind::Ne;
        ne.a = cached;
        ne.b = const_int(0);
        Inst br;
        br.op = IrOp::Branch;
        br.a = def(t_bool(), std::move(ne));
        br.target = have;
        br.target2 = make;
        emit(std::move(br));
    }
    switch_to(have);
    store_slot(out, load_global(cache, obj_ty));
    {
        Inst j;
        j.op = IrOp::Jump;
        j.target = done;
        emit(std::move(j));
    }
    switch_to(make);
    VReg obj = call_runtime(RtFn::ClassNew, obj_ty,
                            {const_int(-1), ctor, vtable, const_str(qual)});
    push_temp(obj);
    store_global(cache, obj);
    store_slot(out, load_global(cache, obj_ty));
    {
        Inst j;
        j.op = IrOp::Jump;
        j.target = done;
        emit(std::move(j));
    }
    switch_to(done);
    return load_slot(out, obj_ty);
    return obj;
}

}  // namespace pyadamas
