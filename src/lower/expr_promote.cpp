// lower/expr.cpp —— 表达式降级：容器提升与公共入口
#include "lower/impl.h"
#include "common/pa_format.h"
#include "typecheck/types.h"

namespace pyadamas {

// expr_promote.cpp —— 容器提升/元素类型校验（0.830 从 expr.cpp 拆出）

VReg Lowerer::promote_container(VReg v, TypePtr from, TypePtr to) {
    if (!from || !to || from->kind != to->kind) return kNoReg;
    if (from->sub.empty() || to->sub.empty()) return kNoReg;

    if (from->kind == TyKind::Dict) {
        if (from->sub.size() < 2 || to->sub.size() < 2) return kNoReg;
        TypePtr kt = to->sub[0];
        TypePtr sval = from->sub[1];
        TypePtr dval = to->sub[1];
        if (!kt || !sval || !dval) return kNoReg;
        if (dval->kind != TyKind::Float) return kNoReg;
        if (sval->kind != TyKind::Int && sval->kind != TyKind::Bool) return kNoReg;
        if (kt->kind != TyKind::Str) return kNoReg;  // 键不做转换，只处理字符串键
        TypePtr keys_ty = mk_list(kt);
        int kk = key_kind(kt);
        int ko = own_kind(kt);
        int vo = own_kind(dval);
        auto [hslot, eslot] = dunder_key_slots(kt);
        VReg out = call_runtime(RtFn::DictNew, to,
                                {const_int(kk), const_int(ko), const_int(vo),
                                 const_int(hslot), const_int(eslot)});
        push_temp(out);
        int out_slot = new_temp_slot(to);
        store_slot(out_slot, out);
        int src_slot = new_temp_slot(from);
        store_slot(src_slot, v);
        VReg keys = call_runtime(RtFn::DictKeys, keys_ty, {load_slot(src_slot, from)});
        push_temp(keys);
        int keys_slot = new_temp_slot(keys_ty);
        store_slot(keys_slot, keys);
        int n_slot = new_temp_slot(t_int());
        {
            Inst ln;
            ln.op = IrOp::Len;
            ln.a = load_slot(keys_slot, keys_ty);
            store_slot(n_slot, def(t_int(), std::move(ln)));
        }
        int i_slot = new_temp_slot(t_int());
        store_slot(i_slot, const_int(0));

        int cond = new_block("promote.cond");
        int body = new_block("promote.body");
        int end = new_block("promote.end");
        Inst j;
        j.op = IrOp::Jump;
        j.target = cond;
        emit(std::move(j));
        switch_to(cond);
        Inst cmp;
        cmp.op = IrOp::Cmp;
        cmp.cop = CmpKind::Lt;
        cmp.a = load_slot(i_slot, t_int());
        cmp.b = load_slot(n_slot, t_int());
        Inst br;
        br.op = IrOp::Branch;
        br.a = def(t_bool(), std::move(cmp));
        br.target = body;
        br.target2 = end;
        emit(std::move(br));
        switch_to(body);
        Inst getk;
        getk.op = IrOp::IndexLoad;
        getk.a = load_slot(keys_slot, keys_ty);
        getk.b = load_slot(i_slot, t_int());
        VReg key = def(kt, std::move(getk));
        Inst getv;
        getv.op = IrOp::CallRt;
        getv.imm = static_cast<int64_t>(RtFn::DictGet);
        getv.args = {load_slot(src_slot, from), key};
        VReg oldv = def(sval, std::move(getv));
        VReg newv = convert_to(oldv, sval, dval);
        retain_elem(newv, vo);
        call_void(RtFn::DictSet, {load_slot(out_slot, to), key, newv});
        Inst inc;
        inc.op = IrOp::Bin;
        inc.bop = BinKind::Add;
        inc.a = load_slot(i_slot, t_int());
        inc.b = const_int(1);
        store_slot(i_slot, def(t_int(), std::move(inc)));
        Inst jb;
        jb.op = IrOp::Jump;
        jb.target = cond;
        emit(std::move(jb));
        switch_to(end);
        return load_slot(out_slot, to);
    }

    // ── list 元素级加宽（int/float/str → big）──────────────────────
    // 类型检查允许 list[int] 赋给 list[big]，但列表长度是动态的，不能像元组
    // 那样按常量下标重建 —— 这里发一个拷贝循环：新建 list[big]，逐元素
    // convert_to 后 append。不做的话元素仍是原始 int，读取时被当 big 指针
    // 解引用（实测段错误）。
    if (from->kind == TyKind::List && !to->sub.empty() && to->sub[0] &&
        to->sub[0]->kind == TyKind::Big) {
        TypePtr se = from->sub[0];
        TypePtr de = to->sub[0];
        if (!se) return kNoReg;
        if (!(se->kind == TyKind::Int || se->kind == TyKind::Bool ||
              se->kind == TyKind::Float || se->kind == TyKind::Str))
            return kNoReg;
        // 运行时签名是 pa_list_new(cap, elem_kind)：漏了 kind 会 panic
        // 「invalid list element kind」。elem_kind 用堆种类（big 是堆元素）。
        VReg out = call_runtime(RtFn::ListNew, to,
                                {const_int(0), const_int(list_kind(to))});
        push_temp(out);
        int out_slot = new_temp_slot(to);
        store_slot(out_slot, out);
        int src_slot = new_temp_slot(from);
        store_slot(src_slot, v);
        int n_slot = new_temp_slot(t_int());
        {
            Inst ln;
            ln.op = IrOp::Len;
            ln.a = load_slot(src_slot, from);
            store_slot(n_slot, def(t_int(), std::move(ln)));
        }
        int i_slot = new_temp_slot(t_int());
        store_slot(i_slot, const_int(0));
        int cond = new_block("promote.list.cond");
        int body = new_block("promote.list.body");
        int end = new_block("promote.list.end");
        Inst j;
        j.op = IrOp::Jump;
        j.target = cond;
        emit(std::move(j));
        switch_to(cond);
        Inst cmp;
        cmp.op = IrOp::Cmp;
        cmp.cop = CmpKind::Lt;
        cmp.a = load_slot(i_slot, t_int());
        cmp.b = load_slot(n_slot, t_int());
        Inst br;
        br.op = IrOp::Branch;
        br.a = def(t_bool(), std::move(cmp));
        br.target = body;
        br.target2 = end;
        emit(std::move(br));
        switch_to(body);
        Inst get;
        get.op = IrOp::IndexLoad;
        get.a = load_slot(src_slot, from);
        get.b = load_slot(i_slot, t_int());
        VReg elem = def(se, std::move(get));
        VReg conv = convert_to(elem, se, de);
        retain_elem(conv, own_kind(de));
        call_void(RtFn::ListAppend,
                  {load_slot(out_slot, to), conv, const_int(own_kind(de))});
        Inst inc;
        inc.op = IrOp::Bin;
        inc.bop = BinKind::Add;
        inc.a = load_slot(i_slot, t_int());
        inc.b = const_int(1);
        store_slot(i_slot, def(t_int(), std::move(inc)));
        Inst jb;
        jb.op = IrOp::Jump;
        jb.target = cond;
        emit(std::move(jb));
        switch_to(end);
        return load_slot(out_slot, to);
    }
    // ── set 元素级加宽（int/float/str → big）──────────────────────
    if (from->kind == TyKind::Set && !to->sub.empty() && to->sub[0] &&
        to->sub[0]->kind == TyKind::Big) {
        TypePtr se = from->sub[0];
        TypePtr de = to->sub[0];
        if (se && (se->kind == TyKind::Int || se->kind == TyKind::Bool ||
                   se->kind == TyKind::Float || se->kind == TyKind::Str)) {
            int kk = hash_key_kind(de);
            int ko = own_kind(de);
            auto [hslot, eslot] = dunder_key_slots(de);
            VReg out = call_runtime(RtFn::DictNew, to,
                                    {const_int(kk), const_int(ko), const_int(0),
                                     const_int(hslot), const_int(eslot)});
            push_temp(out);
            int out_slot = new_temp_slot(to);
            store_slot(out_slot, out);
            int src_slot = new_temp_slot(from);
            store_slot(src_slot, v);
            TypePtr keys_ty = mk_list(se);
            VReg keys = call_runtime(RtFn::DictKeys, keys_ty, {load_slot(src_slot, from)});
            push_temp(keys);
            int keys_slot = new_temp_slot(keys_ty);
            store_slot(keys_slot, keys);
            int n_slot = new_temp_slot(t_int());
            {
                Inst ln;
                ln.op = IrOp::Len;
                ln.a = load_slot(keys_slot, keys_ty);
                store_slot(n_slot, def(t_int(), std::move(ln)));
            }
            int i_slot = new_temp_slot(t_int());
            store_slot(i_slot, const_int(0));
            int cond = new_block("promote.set.cond");
            int body = new_block("promote.set.body");
            int end = new_block("promote.set.end");
            Inst j;
            j.op = IrOp::Jump;
            j.target = cond;
            emit(std::move(j));
            switch_to(cond);
            Inst cmp;
            cmp.op = IrOp::Cmp;
            cmp.cop = CmpKind::Lt;
            cmp.a = load_slot(i_slot, t_int());
            cmp.b = load_slot(n_slot, t_int());
            Inst br;
            br.op = IrOp::Branch;
            br.a = def(t_bool(), std::move(cmp));
            br.target = body;
            br.target2 = end;
            emit(std::move(br));
            switch_to(body);
            Inst getk;
            getk.op = IrOp::IndexLoad;
            getk.a = load_slot(keys_slot, keys_ty);
            getk.b = load_slot(i_slot, t_int());
            VReg key = def(se, std::move(getk));
            VReg nk = convert_to(key, se, de);
            retain_elem(nk, ko);
            call_void(RtFn::DictSet, {load_slot(out_slot, to), nk, const_int(0)});
            Inst inc;
            inc.op = IrOp::Bin;
            inc.bop = BinKind::Add;
            inc.a = load_slot(i_slot, t_int());
            inc.b = const_int(1);
            store_slot(i_slot, def(t_int(), std::move(inc)));
            Inst jb;
            jb.op = IrOp::Jump;
            jb.target = cond;
            emit(std::move(jb));
            switch_to(end);
            return load_slot(out_slot, to);
        }
    }
    if (from->kind == TyKind::Set) {
        TypePtr se = from->sub[0];
        TypePtr de = to->sub[0];
        if (!se || !de) return kNoReg;
        if (de->kind != TyKind::Float) return kNoReg;
        if (se->kind != TyKind::Int && se->kind != TyKind::Bool) return kNoReg;
        // set 复用 dict 的键集合，值固定为 0。
        int kk = key_kind(de);
        int ko = own_kind(de);
        auto [hslot, eslot] = dunder_key_slots(de);
        VReg out = call_runtime(RtFn::DictNew, to,
                                {const_int(kk), const_int(ko), const_int(0),
                                 const_int(hslot), const_int(eslot)});
        push_temp(out);
        int out_slot = new_temp_slot(to);
        store_slot(out_slot, out);
        int src_slot = new_temp_slot(from);
        store_slot(src_slot, v);
        TypePtr keys_ty = mk_list(se);
        VReg keys = call_runtime(RtFn::DictKeys, keys_ty, {load_slot(src_slot, from)});
        push_temp(keys);
        int keys_slot = new_temp_slot(keys_ty);
        store_slot(keys_slot, keys);
        int n_slot = new_temp_slot(t_int());
        {
            Inst ln;
            ln.op = IrOp::Len;
            ln.a = load_slot(keys_slot, keys_ty);
            store_slot(n_slot, def(t_int(), std::move(ln)));
        }
        int i_slot = new_temp_slot(t_int());
        store_slot(i_slot, const_int(0));

        int cond = new_block("promote.cond");
        int body = new_block("promote.body");
        int end = new_block("promote.end");
        Inst j;
        j.op = IrOp::Jump;
        j.target = cond;
        emit(std::move(j));
        switch_to(cond);
        Inst cmp;
        cmp.op = IrOp::Cmp;
        cmp.cop = CmpKind::Lt;
        cmp.a = load_slot(i_slot, t_int());
        cmp.b = load_slot(n_slot, t_int());
        Inst br;
        br.op = IrOp::Branch;
        br.a = def(t_bool(), std::move(cmp));
        br.target = body;
        br.target2 = end;
        emit(std::move(br));
        switch_to(body);
        Inst getk;
        getk.op = IrOp::IndexLoad;
        getk.a = load_slot(keys_slot, keys_ty);
        getk.b = load_slot(i_slot, t_int());
        VReg key = def(se, std::move(getk));
        VReg newv = convert_to(key, se, de);
        call_void(RtFn::DictSet, {load_slot(out_slot, to), newv, const_int(0)});
        Inst inc;
        inc.op = IrOp::Bin;
        inc.bop = BinKind::Add;
        inc.a = load_slot(i_slot, t_int());
        inc.b = const_int(1);
        store_slot(i_slot, def(t_int(), std::move(inc)));
        Inst jb;
        jb.op = IrOp::Jump;
        jb.target = cond;
        emit(std::move(jb));
        switch_to(end);
        return load_slot(out_slot, to);
    }

    if (from->kind != TyKind::List && from->kind != TyKind::Tuple) return kNoReg;
    TypePtr se = from->sub[0];
    TypePtr de = to->sub[0];
    if (!se || !de) return kNoReg;
    // 隐式数值提升只有 int/bool → float 一个方向。
    if (de->kind != TyKind::Float) return kNoReg;
    if (se->kind != TyKind::Int && se->kind != TyKind::Bool) return kNoReg;

    TypePtr lt = mk_list(de);
    int ko = list_kind(lt);
    VReg out = call_runtime(RtFn::ListNew, lt, {const_int(0), const_int(ko)});
    push_temp(out);
    int out_slot = new_temp_slot(lt);
    store_slot(out_slot, out);
    int src_slot = new_temp_slot(from);
    store_slot(src_slot, v);
    int n_slot = new_temp_slot(t_int());
    {
        Inst ln;
        ln.op = IrOp::Len;
        ln.a = load_slot(src_slot, from);
        store_slot(n_slot, def(t_int(), std::move(ln)));
    }
    int i_slot = new_temp_slot(t_int());
    store_slot(i_slot, const_int(0));

    int cond = new_block("promote.cond");
    int body = new_block("promote.body");
    int end = new_block("promote.end");
    Inst j;
    j.op = IrOp::Jump;
    j.target = cond;
    emit(std::move(j));

    switch_to(cond);
    Inst cmp;
    cmp.op = IrOp::Cmp;
    cmp.cop = CmpKind::Lt;
    cmp.a = load_slot(i_slot, t_int());
    cmp.b = load_slot(n_slot, t_int());
    VReg less = def(t_bool(), std::move(cmp));
    Inst br;
    br.op = IrOp::Branch;
    br.a = less;
    br.target = body;
    br.target2 = end;
    emit(std::move(br));

    switch_to(body);
    Inst get;
    get.op = IrOp::IndexLoad;
    get.a = load_slot(src_slot, from);
    get.b = load_slot(i_slot, t_int());
    VReg ev = def(se, std::move(get));
    VReg ce = convert_to(ev, se, de);
    call_void(RtFn::ListAppend, {load_slot(out_slot, lt), ce, heap_arg(de)});
    Inst inc;
    inc.op = IrOp::Bin;
    inc.bop = BinKind::Add;
    inc.a = load_slot(i_slot, t_int());
    inc.b = const_int(1);
    store_slot(i_slot, def(t_int(), std::move(inc)));
    Inst jb;
    jb.op = IrOp::Jump;
    jb.target = cond;
    emit(std::move(jb));

    switch_to(end);
    return load_slot(out_slot, lt);
}

}  // namespace pyadamas
