// lower/method_containers.cpp —— dict / set / list / tuple 的方法调用降级
#include "lower/impl.h"
#include <limits>
#include "common/pa_format.h"
#include "typecheck/tc_query.h"

namespace pyadamas {

VReg Lowerer::lower_method_dict(Attribute& at, Call& c, VReg recv, TypePtr recv_ty) {
    TypePtr kt = recv_ty->sub.empty() ? t_unknown() : recv_ty->sub[0];
    TypePtr vt = recv_ty->sub.size() > 1 ? recv_ty->sub[1] : t_unknown();
    if (at.attr == "get") {
        if (!c.keywords.empty()) {
            err(c.line, c.col, "dict.get() does not take keyword arguments");
            return const_none();
        }
        if (c.args.size() != 1 && c.args.size() != 2) {
            err(c.line, c.col, "dict.get() takes 1 or 2 arguments");
            return const_none();
        }
        VReg key = expr(*c.args[0]);
        key = coerce(key, tc_.type_of(c.args[0].get()), kt);
        if (c.args.size() == 1)
            // 缺失时返回 None（PyAdamas 里 None 就是 0）
            return call_runtime(RtFn::DictGetOpt, mk_optional(vt), {recv, key});
        VReg def = expr(*c.args[1]);
        def = coerce(def, tc_.type_of(c.args[1].get()), vt);
        return call_runtime(RtFn::DictGetOr, vt, {recv, key, def});
    }
    if (!c.keywords.empty() && at.attr != "update") {
        err(c.line, c.col,
            pa_format("dict.{}() does not take keyword arguments", at.attr));
        return const_none();
    }
    if (at.attr == "most_common") {
        if (c.args.size() > 1) {
            err(c.line, c.col, "dict.most_common() takes at most one argument");
            return const_none();
        }
        VReg n = const_int(-1);
        if (c.args.size() == 1)
            n = coerce(expr(*c.args[0]), tc_.type_of(c.args[0].get()), t_int());
        TypePtr rt = mk_list(mk_tuple({kt, t_int()}));
        VReg v = call_runtime(RtFn::CollMostCommon, rt, {recv, n});
        push_temp(v);
        return v;
    }
    if (at.attr == "keys" || at.attr == "values" || at.attr == "items") {
        if (!c.args.empty()) {
            err(c.line, c.col, pa_format("dict.{}() takes no arguments", at.attr));
            return const_none();
        }
        TypePtr rt = tc_.type_of(&c);
        if (!rt || rt->kind != TyKind::List) {
            rt = at.attr == "keys" ? mk_list(kt)
                 : at.attr == "values" ? mk_list(vt)
                                       : mk_list(mk_tuple({kt, vt}));
        }
        RtFn fn = at.attr == "keys" ? RtFn::DictKeys
                  : at.attr == "values" ? RtFn::DictValues
                                        : RtFn::DictItems;
        VReg v = call_runtime(fn, rt, {recv});
        push_temp(v);
        return v;
    }
    if (at.attr == "update") {
        // 0.952：支持 `d.update(a=1, b=2)` 的关键字形式（原来只收一个位置参数）。
        if (c.args.size() > 1) {
            err(c.line, c.col, "dict.update() takes at most one positional argument");
            return const_none();
        }
        if (!c.args.empty()) {
            VReg other = expr(*c.args[0]);
            TypePtr ot = tc_.type_of(c.args[0].get());
            if (!ot || (ot->kind != TyKind::Dict && ot->kind != TyKind::Unknown)) {
                err(c.args[0]->line, c.args[0]->col,
                    "dict.update() expects a dict argument");
                return const_none();
            }
            call_void(RtFn::DictUpdate, {recv, other});
        }
        // 关键字形式：逐个 DictSet（所有权与字面量同口径）。
        for (auto& kw : c.keywords) {
            int ko = own_kind(kt);
            int vo = own_kind(vt);
            VReg k = const_str(kw.arg);
            if (!move_fresh(k, kt)) retain_elem(k, ko);
            VReg v = expr(*kw.value);
            v = coerce(v, tc_.type_of(kw.value.get()), vt);
            if (!move_fresh(v, vt)) retain_elem(v, vo);
            call_void(RtFn::DictSet, {recv, k, v});
        }
        return const_none();
    }
    if (at.attr == "pop") {
        if (c.args.size() != 1 && c.args.size() != 2) {
            err(c.line, c.col, "dict.pop() takes 1 or 2 arguments");
            return const_none();
        }
        VReg key = expr(*c.args[0]);
        key = coerce(key, tc_.type_of(c.args[0].get()), kt);
        VReg has = const_int(0);
        VReg def = const_int(0);
        if (c.args.size() == 2) {
            has = const_int(1);
            def = expr(*c.args[1]);
            def = coerce(def, tc_.type_of(c.args[1].get()), vt);
            // 运行时把默认值原样返回；补一份引用，让返回值统一按
            // 「新引用」进临时栈。
            retain_elem(def, own_kind(vt));
        }
        VReg v = call_runtime(RtFn::DictPop, vt, {recv, key, has, def});
        if (ir_is_heap(vt)) push_temp(v);
        return v;
    }
    if (at.attr == "popitem") {
        if (!c.args.empty()) {
            err(c.line, c.col, "dict.popitem() takes no arguments");
            return const_none();
        }
        TypePtr rt = tc_.type_of(&c);
        if (!rt || rt->kind != TyKind::Tuple) rt = mk_tuple({kt, vt});
        VReg v = call_runtime(RtFn::DictPopItem, rt, {recv});
        push_temp(v);
        return v;
    }
    if (at.attr == "clear") {
        if (!c.args.empty()) {
            err(c.line, c.col, "dict.clear() takes no arguments");
            return const_none();
        }
        call_void(RtFn::DictClear, {recv});
        return const_none();
    }
    if (at.attr == "setdefault") {
        if (c.args.size() != 2) {
            err(c.line, c.col, "dict.setdefault() takes exactly two arguments");
            return const_none();
        }
        VReg key = expr(*c.args[0]);
        key = coerce(key, tc_.type_of(c.args[0].get()), kt);
        VReg dflt = expr(*c.args[1]);
        dflt = coerce(dflt, tc_.type_of(c.args[1].get()), vt);
        // 0.315：改成「一次查找 + 命中标记」——原来先 DictContains 再
        // 到最后再 DictGet，一共探三次，而且**调用了两次用户 key 的
        // __hash__/__eq__**（CPython 只调用一次）。pa_dict_try_get 命中
        // 时把值写进 out 槽并返回 1；未命中才插入默认值。
        //
        // RC 纪律：默认值 def 是表达式结果（新引用仍在临时栈里），插入
        // 前补一份引用给 dict；未命中时返回的也是 def 本身（同一个对象），
        // 再补一份给调用方的新引用（调用点负责入临时栈/落槽）。
        // DictTryGet 的值出口用指令的 idx（帧槽），与 0.284 的 contains+get
        // 融合同一条通路：运行时 movq 直写槽，不经过 vreg/RC。
        //
        // 命中时槽里是 dict 持有的**借用**引用，只供本语句内读用，不参与
        // RC——所以用完必须显式 dec（借用变持有）或归还，不能留着让帧的
        // slot_owned 在出口再 dec 一次（那正是 0.315 之前的双重释放）。
        int out_slot = new_temp_slot(vt);
        Inst tg;
        tg.op = IrOp::CallRt;
        tg.imm = static_cast<int64_t>(RtFn::DictTryGet);
        tg.args = {recv, key};
        tg.idx = out_slot;
        VReg hit = def(t_bool(), std::move(tg));
        int add_b = new_block("dict.setdefault.add");
        int done_b = new_block("dict.setdefault.done");
        Inst br;
        br.op = IrOp::Branch;
        br.a = hit;
        br.target = done_b;
        br.target2 = add_b;
        emit(std::move(br));
        switch_to(add_b);
        retain_elem(key, own_kind(kt));
        retain_elem(dflt, own_kind(vt));
        call_void(RtFn::DictSet, {recv, key, dflt});
        // 命中路径由运行时写值槽；未命中路径自己写，两边汇合后统一读。
        store_slot_raw(out_slot, dflt);
        Inst j;
        j.op = IrOp::Jump;
        j.target = done_b;
        emit(std::move(j));
        switch_to(done_b);
        VReg v = load_slot(out_slot, vt);
        store_slot_raw(out_slot, const_int(0));
        if (ir_is_heap(vt)) {
            // 交出「新引用」的惯用形态（同 def_heap）：调用方按 fresh 值
            // 处理（move_fresh 直接接手，或 retain 后由语句水位释放）。
            rc_inc(v);
            push_temp(v);
            st_->fresh_vregs.insert(v);
        }
        return v;
    }
    if (at.attr == "copy") {
        if (!c.args.empty()) {
            err(c.line, c.col, "dict.copy() takes no arguments");
            return const_none();
        }
        VReg v = call_runtime(RtFn::DictCopy, recv_ty, {recv});
        push_temp(v);
        return v;
    }
    err(c.line, c.col,
        pa_format("dict method '{}' is not supported by the code generator yet", at.attr), "E3001");
    return const_none();
}

VReg Lowerer::lower_method_set(Attribute& at, Call& c, VReg recv, TypePtr recv_ty) {
    TypePtr et = recv_ty->sub.empty() ? t_unknown() : recv_ty->sub[0];
    if (!c.keywords.empty()) {
        err(c.line, c.col,
            pa_format("set.{}() does not take keyword arguments", at.attr));
        return const_none();
    }
    if (at.attr == "add") {
        if (c.args.size() != 1) {
            err(c.line, c.col, "set.add() takes exactly one argument");
            return const_none();
        }
        VReg v = expr(*c.args[0]);
        v = coerce(v, tc_.type_of(c.args[0].get()), et);
        retain_elem(v, own_kind(et));
        call_void(RtFn::DictSet, {recv, v, const_int(0)});
        return const_none();
    }
    if (at.attr == "update") {
        if (c.args.empty()) return const_none();
        if (c.args.size() != 1) {
            err(c.line, c.col, "set.update() takes at most one argument");
            return const_none();
        }
        VReg other = expr(*c.args[0]);
        TypePtr ot = tc_.type_of(c.args[0].get());
        if (!ot || (ot->kind != TyKind::Set && ot->kind != TyKind::Unknown)) {
            err(c.args[0]->line, c.args[0]->col, "set.update() expects a set argument");
            return const_none();
        }
        call_void(RtFn::DictUpdate, {recv, other});
        return const_none();
    }
    if (at.attr == "remove" || at.attr == "discard") {
        if (c.args.size() != 1) {
            err(c.line, c.col,
                pa_format("set.{}() takes exactly one argument", at.attr));
            return const_none();
        }
        VReg v = expr(*c.args[0]);
        v = coerce(v, tc_.type_of(c.args[0].get()), et);
        call_void(RtFn::DictRemove,
                  {recv, v, const_int(at.attr == "discard" ? 1 : 0)});
        return const_none();
    }
    if (at.attr == "pop") {
        if (!c.args.empty()) {
            err(c.line, c.col, "set.pop() takes no arguments");
            return const_none();
        }
        VReg v = call_runtime(RtFn::DictPopLast, et, {recv});
        // 0.952（修内存泄漏，同 deque pop/popleft）：返回值是转移引用，未标注 set
        // 的元素类型是 unknown（`ir_is_heap(unknown)==false`），原来从不登记释放。
        if (et && et->kind == TyKind::Unknown) push_temp_unknown(v);
        else if (ir_is_heap(et)) push_temp(v);
        return v;
    }
    if (at.attr == "clear") {
        if (!c.args.empty()) {
            err(c.line, c.col, "set.clear() takes no arguments");
            return const_none();
        }
        call_void(RtFn::DictClear, {recv});
        return const_none();
    }
    if (at.attr == "copy") {
        if (!c.args.empty()) {
            err(c.line, c.col, "set.copy() takes no arguments");
            return const_none();
        }
        VReg v = call_runtime(RtFn::DictCopy, recv_ty, {recv});
        push_temp(v);
        return v;
    }
    // 0.952：**集合运算方法**（`s.union(t)` 等）脱糖到已有的集合运算符。
    //
    // 运行期的 `pa_set_union/intersection/difference/symdiff` 早就有了（`| & - ^`
    // 在用），但方法形态一直报「not supported by the code generator」。
    // 类型检查层是放行的，所以用户在 `.format` 之外最常踩的就是这几个。
    if (at.attr == "union" || at.attr == "intersection" || at.attr == "difference" ||
        at.attr == "symmetric_difference") {
        if (c.args.size() != 1) {
            err(c.line, c.col,
                pa_format("set.{}() takes exactly one argument", at.attr));
            return const_none();
        }
        RtFn fn = at.attr == "union"              ? RtFn::SetUnion
                  : at.attr == "intersection"     ? RtFn::SetIntersect
                  : at.attr == "difference"       ? RtFn::SetDifference
                                                  : RtFn::SetSymDiff;
        VReg l = recv;
        VReg r = expr(*c.args[0]);
        TypePtr ot = tc_.type_of(c.args[0].get());
        if (!ot || (ot->kind != TyKind::Set && ot->kind != TyKind::Unknown)) {
            err(c.args[0]->line, c.args[0]->col,
                pa_format("set.{}() expects a set argument", at.attr));
            return const_none();
        }
        // 结果元素类型：两侧已知时取左（集合元素类型一致）；否则 unknown
        TypePtr rt = (ot && ot->kind == TyKind::Set && !ot->sub.empty())
                         ? mk_set(join(et, ot->sub[0]))
                         : mk_set(et);
        VReg v = call_runtime(fn, rt, {l, r});
        push_temp(v);
        st_->fresh_vregs.insert(v);
        return v;
    }
    // 0.952：集合更新方法（difference_update 等）—— 运行期早有对应入口。
    if (at.attr == "difference_update" || at.attr == "intersection_update" ||
        at.attr == "symmetric_difference_update") {
        if (c.args.size() != 1) {
            err(c.line, c.col,
                pa_format("set.{}() takes exactly one argument", at.attr));
            return const_none();
        }
        VReg r = expr(*c.args[0]);
        TypePtr ot = tc_.type_of(c.args[0].get());
        if (!ot || (ot->kind != TyKind::Set && ot->kind != TyKind::Unknown)) {
            err(c.args[0]->line, c.args[0]->col,
                pa_format("set.{}() expects a set argument", at.attr));
            return const_none();
        }
        RtFn fn = at.attr == "difference_update"            ? RtFn::SetDifferenceUpdate
                  : at.attr == "intersection_update"        ? RtFn::SetIntersectUpdate
                                                            : RtFn::SetSymdiffUpdate;
        call_void(fn, {recv, r});
        return const_none();
    }
    // 0.952：**集合谓词**（issubset / issuperset / isdisjoint）。
    //
    // 没有独立的 len 入口，用已有的 SetEq 表达（各自只多分配 1–2 个临时 set，
    // 谓词调用本来就不在热循环里）：
    //   a.issubset(b)   ⟺ (a | b) == b
    //   a.issuperset(b) ⟺ (a | b) == a
    //   a.isdisjoint(b) ⟺ (a & b) 为空 ⟺ (a & b) == (a - a)
    if (at.attr == "issubset" || at.attr == "issuperset" || at.attr == "isdisjoint") {
        if (c.args.size() != 1) {
            err(c.line, c.col, pa_format("set.{}() takes exactly one argument", at.attr));
            return const_none();
        }
        VReg r = expr(*c.args[0]);
        TypePtr ot = tc_.type_of(c.args[0].get());
        if (!ot || (ot->kind != TyKind::Set && ot->kind != TyKind::Unknown)) {
            err(c.args[0]->line, c.args[0]->col,
                pa_format("set.{}() expects a set argument", at.attr));
            return const_none();
        }
        TypePtr st = recv_ty;
        VReg lhs;
        VReg rhs;
        if (at.attr == "isdisjoint") {
            VReg inter = call_runtime(RtFn::SetIntersect, st, {recv, r});
            push_temp(inter);
            VReg empty = call_runtime(RtFn::SetDifference, st, {recv, recv});
            push_temp(empty);
            lhs = inter;
            rhs = empty;
        } else {
            VReg u = call_runtime(RtFn::SetUnion, st, {recv, r});
            push_temp(u);
            lhs = u;
            rhs = at.attr == "issubset" ? r : recv;
        }
        return call_runtime(RtFn::SetEq, t_bool(), {lhs, rhs});
    }
    err(c.line, c.col,
        pa_format("set method '{}' is not supported by the code generator yet", at.attr), "E3001");
    return const_none();
}

VReg Lowerer::lower_method_seq(Attribute& at, Call& c, VReg recv, TypePtr recv_ty) {
    TypePtr et = recv_ty->sub.empty() ? t_unknown() : recv_ty->sub[0];
    // big 元素在 in/index/count/remove/sort 里都按值比较：查找走
    // key_kind 4，排序走描述符 'b'（见 rt_list.c 的 list_value_eq /
    // sort_desc_cmp）。
    int ek = key_kind(et);        // in/index/count 的比较种类
    int lk = list_kind(recv_ty);  // 容器元素的堆种类
    bool is_list = recv_ty->kind == TyKind::List;
    // 0.952：`list.sort(reverse=...)` 支持，其它方法仍不接受关键字。
    if (!c.keywords.empty() && !(at.attr == "sort" && is_list)) {
        err(c.line, c.col,
            pa_format("{}.{}() does not take keyword arguments",
                        is_list ? "list" : "tuple", at.attr));
        return const_none();
    }
    auto elem_arg = [&](size_t i) {
        VReg v = expr(*c.args[i]);
        return coerce(v, tc_.type_of(c.args[i].get()), et);
    };
    if (at.attr == "append" && is_list) {
        if (c.args.size() != 1) {
            err(c.line, c.col, "list.append() takes exactly one argument");
            return const_none();
        }
        // 运行时不再做隐式 retain：容器元素的所有权由降级器按静态类型决定。
        // 实参要按元素类型做数值域转换（空列表推断成 list[float] 后
        // append(1) 必须把 1 变成 1.0；float 进 unknown 元素要装箱）。
        VReg v = expr(*c.args[0]);
        v = coerce(v, tc_.type_of(c.args[0].get()), et);
        bool owned = move_fresh(v, et);
        store_list_elem(recv, recv_ty, v, owned);
        call_void(RtFn::ListAppend, {recv, v, heap_arg(et)});
        return const_none();
    }
    if (at.attr == "extend" && is_list) {
        if (c.args.size() != 1) {
            err(c.line, c.col, "list.extend() takes exactly one argument");
            return const_none();
        }
        VReg other = expr(*c.args[0]);
        TypePtr ot = tc_.type_of(c.args[0].get());
        if (ot && (ot->kind == TyKind::List || ot->kind == TyKind::Tuple)) {
            call_void(RtFn::ListExtend, {recv, other});
            return const_none();
        }
        // R17（selfhost6）：CPython 的 list.extend() 接受**任意 iterable**，
        // 最常见的是生成器表达式（tools/check_pass_order.py 的
        // errors.extend('契约表：' + e for e in ...)）。类型检查早就按
        // iter_elem 放行了，降级层原来只认 list/tuple，于是 build 报
        // 「list.extend() expects a list」。这里复用 list()/sum() 的既有
        // 物化路径：str/bytes/dict(键)/set/range/file/generator 先物化成
        // list（value_as_list），再走同一个 ListExtend；unknown 走运行期
        // 动态物化，元素类型不参与静态转换。
        if (ot) {
            switch (ot->kind) {
                case TyKind::Str:
                case TyKind::Bytes:
                case TyKind::Dict:
                case TyKind::Set:
                case TyKind::Range:
                case TyKind::File:
                case TyKind::Generator:
                case TyKind::Unknown: {
                    TypePtr et2 = t_unknown();
                    VReg materialized = value_as_list(other, ot, et2);
                    if (materialized != kNoReg) {
                        call_void(RtFn::ListExtend, {recv, materialized});
                        return const_none();
                    }
                    break;
                }
                case TyKind::Class: {
                    TypePtr uet = t_unknown();
                    VReg materialized = user_iter_to_list_v(other, ot, uet);
                    if (materialized != kNoReg) {
                        call_void(RtFn::ListExtend, {recv, materialized});
                        return const_none();
                    }
                    break;
                }
                default: break;
            }
        }
        err(c.args[0]->line, c.args[0]->col,
            pa_format("list.extend() expects an iterable, got '{}'",
                        ot ? type_name(ot) : "unknown"));
        return const_none();
    }
    if (at.attr == "insert" && is_list) {
        if (c.args.size() != 2) {
            err(c.line, c.col, "list.insert() takes exactly two arguments");
            return const_none();
        }
        VReg idx = coerce(expr(*c.args[0]), tc_.type_of(c.args[0].get()), t_int());
        VReg v = elem_arg(1);
        bool owned = move_fresh(v, et);
        store_list_elem(recv, recv_ty, v, owned);
        // 0.303：heap 参数让运行时维护种类/位图（静态 unknown 容器不 prep）。
        call_void(RtFn::ListInsert, {recv, idx, v, heap_arg(et)});
        return const_none();
    }
    if (at.attr == "remove" && is_list) {
        if (c.args.size() != 1) {
            err(c.line, c.col, "list.remove() takes exactly one argument");
            return const_none();
        }
        VReg v = elem_arg(0);
        VReg idx = call_runtime(RtFn::ListIndex, t_int(),
                                 {recv, v, const_int(ek), const_int(0),
                                  const_int(std::numeric_limits<int64_t>::max())});
        call_void(RtFn::ListDelIndex, {recv, idx});
        return const_none();
    }
    if (at.attr == "pop" && is_list) {
        if (c.args.size() > 1) {
            err(c.line, c.col, "list.pop() takes at most one argument");
            return const_none();
        }
        VReg idx;
        if (c.args.empty()) {
            Inst len;
            len.op = IrOp::Len;
            len.a = recv;
            VReg n = def(t_int(), std::move(len));
            Inst sub;
            sub.op = IrOp::Bin;
            sub.bop = BinKind::Sub;
            sub.a = n;
            sub.b = const_int(1);
            idx = def(t_int(), std::move(sub));
        } else {
            idx = coerce(expr(*c.args[0]), tc_.type_of(c.args[0].get()), t_int());
        }
        Inst get;
        get.op = IrOp::IndexLoad;
        get.a = recv;
        get.b = idx;
        VReg v = def(et, std::move(get));
        // kind 1/2/3 的列表都持有元素引用，删除时会 dec；把返回值领
        // 出来，否则返回值会随删除变成悬空指针（3 由运行期定型，也要领）。
        if (lk != 0 && ir_is_heap(et)) {
            rc_inc(v);
            push_temp(v);
        } else if (lk != 0 && (!et || et->kind == TyKind::Unknown)) {
            rc_inc_unknown(v);
            call_void(RtFn::RcTempUnknown, {v});
        }
        call_void(RtFn::ListDelIndex, {recv, idx});
        return v;
    }
    if (at.attr == "clear" && is_list) {
        if (!c.args.empty()) {
            err(c.line, c.col, "list.clear() takes no arguments");
            return const_none();
        }
        call_void(RtFn::ListSetLen, {recv, const_int(0)});
        return const_none();
    }
    if (at.attr == "index") {
        // 0.952：支持 list.index(x[, start[, end]])（CPython 语义，负下标归一）。
        if (c.args.empty() || c.args.size() > 3) {
            err(c.line, c.col, "index() takes 1 to 3 arguments");
            return const_none();
        }
        VReg v = elem_arg(0);
        VReg start = c.args.size() >= 2
                         ? coerce(expr(*c.args[1]), tc_.type_of(c.args[1].get()), t_int())
                         : const_int(0);
        VReg stop = c.args.size() >= 3
                        ? coerce(expr(*c.args[2]), tc_.type_of(c.args[2].get()), t_int())
                        : const_int(std::numeric_limits<int64_t>::max());
        return call_runtime(RtFn::ListIndex, t_int(),
                            {recv, v, const_int(ek), start, stop});
    }
    if (at.attr == "count") {
        if (c.args.size() != 1) {
            err(c.line, c.col, "count() takes exactly one argument");
            return const_none();
        }
        VReg v = elem_arg(0);
        return call_runtime(RtFn::ListCount, t_int(), {recv, v, const_int(ek)});
    }
    if (at.attr == "copy" && is_list) {
        if (!c.args.empty()) {
            err(c.line, c.col, "list.copy() takes no arguments");
            return const_none();
        }
        VReg v = call_runtime(RtFn::ListCopy, recv_ty, {recv});
        push_temp(v);
        return v;
    }
    if (at.attr == "reverse" && is_list) {
        if (!c.args.empty()) {
            err(c.line, c.col, "list.reverse() takes no arguments");
            return const_none();
        }
        call_void(RtFn::ListReverse, {recv});
        return const_none();
    }
    if (at.attr == "sort" && is_list) {
        if (!c.args.empty()) {
            err(c.line, c.col, "list.sort() takes no positional arguments");
            return const_none();
        }
        // 0.952：reverse= 只接受字面量 True/False；key= 复用 sorted 的键表
        // 构建（build_sort_keys），再用 pa_list_sort_by_inplace 原地重排。
        bool reverse = false;
        Expr* key_expr = nullptr;
        for (auto& kw : c.keywords) {
            if (kw.arg == "reverse") {
                auto* lit = dynamic_cast<Constant*>(kw.value.get());
                if (lit && lit->ck == Constant::CK::Bool) {
                    reverse = lit->b;
                } else {
                    err(kw.value->line, kw.value->col,
                        "list.sort(reverse=...) requires a literal True/False");
                }
            } else if (kw.arg == "key") {
                key_expr = kw.value.get();
            } else {
                err(kw.value->line, kw.value->col,
                    pa_format("list.sort() got an unexpected keyword '{}'", kw.arg));
            }
        }
        if (key_expr) {
            TypePtr kret;
            VReg keys = build_sort_keys(c, recv, et, key_expr, kret);
            int kind = sort_kind(kret);  // 与 sorted(key=...) 的 ~kind 约定一致
            call_void(RtFn::ListSortByInplace,
                      {recv, keys, const_int(reverse ? ~kind : kind), const_str(sort_desc(kret))});
        } else {
            call_void(RtFn::ListSort, {recv, const_int(sort_kind(et)), const_str(sort_desc(et))});
            if (reverse) call_void(RtFn::ListReverse, {recv});
        }
        return const_none();
    }
    err(c.line, c.col, pa_format("method '{}' is not supported by the code generator yet",
                                   at.attr), "E3001");
    return const_none();
}

}  // namespace pyadamas
