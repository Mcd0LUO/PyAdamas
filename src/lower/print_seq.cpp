// lower/print.cpp —— print 与值输出降级
#include "lower/impl.h"
#include "common/pa_format.h"
#include <functional>
#include "typecheck/types.h"

namespace pyadamas {

// print_seq.cpp —— 序列/字典/集合打印（0.819 从 print.cpp 拆出）

void Lowerer::print_seq(VReg v, TypePtr ty, bool tuple, bool to_file, int line, int col) {
    auto write = [&](const std::string& s) { print_write(s, to_file); };
    write(tuple ? "(" : "[");

    // 定长 tuple 的元素类型可以逐个不同（d.items() 返回 (str, int) 这种）。
    // 循环体里只能用一个静态类型；类型不一致就按常量下标展开，每个元素用
    // 自己的类型打印。否则 int 会被当成 str 交给 repr，直接段错误。
    if (tuple && !ty->variadic && ty->sub.size() > 1) {
        bool same = true;
        for (size_t i = 1; i < ty->sub.size(); ++i)
            if (!type_eq(ty->sub[0], ty->sub[i])) {
                same = false;
                break;
            }
        if (!same) {
            for (size_t i = 0; i < ty->sub.size(); ++i) {
                if (i) write(", ");
                Inst get;
                get.op = IrOp::IndexLoad;
                get.a = v;
                get.b = const_int(static_cast<int64_t>(i));
                VReg ev = def(ty->sub[i], std::move(get));
                if (ty->sub[i] && ty->sub[i]->kind == TyKind::Str) {
                    Inst rp;
                    rp.op = IrOp::CallRt;
                    rp.imm = static_cast<int64_t>(RtFn::ReprStr);
                    rp.args = {ev};
                    VReg rs = def_heap(t_str(), std::move(rp));
                    if (to_file)
                        call_void(RtFn::FileWrite,
                                  {load_slot(print_file_slot_, t_file()), rs});
                    else
                        call_void(RtFn::PrintStr, {rs});
                } else if (to_file) {
                    print_value_to_file(ev, ty->sub[i], line, col);
                } else {
                    print_value(ev, ty->sub[i], line, col);
                }
            }
            // 单元素元组在 CPython 里带尾逗号：(1,) 不是 (1)
            if (tuple && ty->sub.size() == 1) write(",");
            write(")");
            return;
        }
    }

    TypePtr et = ty->sub.empty() ? t_unknown() : ty->sub[0];
    print_each(v, et, to_file, [&](VReg ev, VReg) {
        print_elem(ev, et, to_file, line, col);
    });
    if (tuple) {
        // 单元素元组在 CPython 里带尾逗号：(1,) 不是 (1)
        if (!ty->variadic && ty->sub.size() == 1) {
            write(",");
        } else if (ty->variadic) {
            // 变长元组的长度运行期才知道
            Inst ln;
            ln.op = IrOp::Len;
            ln.a = v;
            VReg n = def(t_int(), std::move(ln));
            Inst cmp;
            cmp.op = IrOp::Cmp;
            cmp.cop = CmpKind::Eq;
            cmp.a = n;
            cmp.b = const_int(1);
            VReg is_one = def(t_bool(), std::move(cmp));
            int one_b = new_block("print.tuple1");
            int done_b = new_block("print.tuple.end");
            Inst br;
            br.op = IrOp::Branch;
            br.a = is_one;
            br.target = one_b;
            br.target2 = done_b;
            emit(std::move(br));
            switch_to(one_b);
            write(",");
            Inst j;
            j.op = IrOp::Jump;
            j.target = done_b;
            emit(std::move(j));
            switch_to(done_b);
        }
    }
    write(tuple ? ")" : "]");
}

// 往 stdout 或 print(..., file=f) 写一段字面量。
void Lowerer::print_write(const std::string& s, bool to_file) {
    if (to_file)
        call_void(RtFn::FileWrite, {load_slot(print_file_slot_, t_file()), const_str(s)});
    else
        call_void(RtFn::PrintStr, {const_str(s)});
}

// 容器里的元素按 repr 语义打印（CPython 打印 list/tuple/dict 用元素 repr）：
// 字符串带引号，类实例走 __repr__，其余按值打印。
void Lowerer::print_elem(VReg ev, TypePtr et, bool to_file, int line, int col) {
    if (et && et->kind == TyKind::Str) {
        // 容器内部的字符串按 repr 打印（带引号），和 CPython 一致。
        Inst rp;
        rp.op = IrOp::CallRt;
        rp.imm = static_cast<int64_t>(RtFn::ReprStr);
        rp.args = {ev};
        VReg rs = def_heap(t_str(), std::move(rp));
        if (to_file)
            call_void(RtFn::FileWrite, {load_slot(print_file_slot_, t_file()), rs});
        else
            call_void(RtFn::PrintStr, {rs});
    } else if (et && et->kind == TyKind::Class) {
        // 容器内部同样用 repr 语义（CPython 打印 list/tuple 用元素 repr）。
        VReg cs = dunder_str(ev, et, true);
        if (cs == kNoReg) cs = class_default_str(et, ev);
        if (to_file)
            call_void(RtFn::FileWrite, {load_slot(print_file_slot_, t_file()), cs});
        else
            call_void(RtFn::PrintStr, {cs});
    } else if (!et || et->kind == TyKind::Unknown) {
        // unknown 元素按 repr 语义打印：字符串要带引号（CPython 打印
        // 容器用元素 repr）。原来落到 pa_print_any 的「str 原样输出」，
        // 于是 [1, "a"] 打成 [1, a]。
        if (to_file) {
            // Unknown 元素：stdout 走 PrintAnyRepr（字符串带引号），文件侧必须同样用 repr，
            // 否则 print([1, "a"], file=f) 会写成 [1, a]。
            if (!et || et->kind == TyKind::Unknown) {
                VReg s = call_runtime(RtFn::ReprAny, t_str(), {ev});
                push_temp(s);
                call_void(RtFn::FileWrite, {load_slot(print_file_slot_, t_file()), s});
            } else {
                print_value_to_file(ev, et, line, col);
            }
        } else {
            call_void(RtFn::PrintAnyRepr, {ev});
        }
    } else if (to_file) {
        print_value_to_file(ev, et, line, col);
    } else {
        print_value(ev, et, line, col);
    }
}

// 遍历一个列表逐元素打印，元素之间用 ", " 分隔。回调拿到元素和下标。
void Lowerer::print_each(VReg list, TypePtr et, bool to_file,
                         const std::function<void(VReg, VReg)>& body) {
    int idx = new_temp_slot(t_int());
    store_slot(idx, const_int(0));
    Inst ln;
    ln.op = IrOp::Len;
    ln.a = list;
    VReg n = def(t_int(), std::move(ln));

    int cond = new_block("print.each.cond");
    int bodyb = new_block("print.each.body");
    int comma = new_block("print.each.comma");
    int elem = new_block("print.each.elem");
    int end = new_block("print.each.end");

    Inst j;
    j.op = IrOp::Jump;
    j.target = cond;
    emit(std::move(j));

    switch_to(cond);
    Inst more;
    more.op = IrOp::Cmp;
    more.cop = CmpKind::Lt;
    more.a = load_slot(idx, t_int());
    more.b = n;
    VReg more_v = def(t_bool(), std::move(more));
    Inst br;
    br.op = IrOp::Branch;
    br.a = more_v;
    br.target = bodyb;
    br.target2 = end;
    emit(std::move(br));

    switch_to(bodyb);
    Inst nz;
    nz.op = IrOp::Cmp;
    nz.cop = CmpKind::Gt;
    nz.a = load_slot(idx, t_int());
    nz.b = const_int(0);
    VReg nz_v = def(t_bool(), std::move(nz));
    Inst need_sep;
    need_sep.op = IrOp::Branch;
    need_sep.a = nz_v;
    need_sep.target = comma;
    need_sep.target2 = elem;
    emit(std::move(need_sep));

    switch_to(comma);
    print_write(", ", to_file);
    {
        Inst jj;
        jj.op = IrOp::Jump;
        jj.target = elem;
        emit(std::move(jj));
    }

    switch_to(elem);
    Inst get;
    get.op = IrOp::IndexLoad;
    get.a = list;
    get.b = load_slot(idx, t_int());
    VReg ev = def(et, std::move(get));
    body(ev, load_slot(idx, t_int()));

    Inst inc;
    inc.op = IrOp::Bin;
    inc.bop = BinKind::Add;
    inc.a = load_slot(idx, t_int());
    inc.b = const_int(1);
    store_slot(idx, def(t_int(), std::move(inc)));
    {
        Inst jj;
        jj.op = IrOp::Jump;
        jj.target = cond;
        emit(std::move(jj));
    }

    switch_to(end);
}

// 空容器打印 empty_text；非空但内容看不清时打印 placeholder。
void Lowerer::print_empty_or_placeholder(VReg v, const std::string& empty_text,
                                         const std::string& placeholder, bool to_file) {
    Inst ln;
    ln.op = IrOp::Len;
    ln.a = v;
    VReg n = def(t_int(), std::move(ln));

    int empty = new_block("print.empty");
    int nonempty = new_block("print.nonempty");
    int end = new_block("print.empty.end");
    Inst c;
    c.op = IrOp::Cmp;
    c.cop = CmpKind::Eq;
    c.a = n;
    c.b = const_int(0);
    VReg cv = def(t_bool(), std::move(c));
    Inst br;
    br.op = IrOp::Branch;
    br.a = cv;
    br.target = empty;
    br.target2 = nonempty;
    emit(std::move(br));

    switch_to(empty);
    print_write(empty_text, to_file);
    {
        Inst jj;
        jj.op = IrOp::Jump;
        jj.target = end;
        emit(std::move(jj));
    }

    switch_to(nonempty);
    print_write(placeholder, to_file);
    {
        Inst jj;
        jj.op = IrOp::Jump;
        jj.target = end;
        emit(std::move(jj));
    }

    switch_to(end);
}

// dict 打印：{key: value, ...}。键和值都按 repr 语义（和 CPython 一致）。
void Lowerer::print_dict(VReg v, TypePtr ty, bool to_file, int line, int col) {
    if (!ty) ty = t_unknown();
    TypePtr kt = ty->sub.empty() ? t_unknown() : ty->sub[0];
    TypePtr vt = ty->sub.size() > 1 ? ty->sub[1] : t_unknown();
    // 元素类型未知（异构容器）：交给运行时的通用 repr（堆探针分派）。
    // int/str 混合能正确打印（0.322 修 `<dict object>`）；unknown 里分不开
    // int/float，float 值仍按位模式打印——项目既有的类型标签边界。
    if (kt->kind == TyKind::Unknown || vt->kind == TyKind::Unknown) {
        VReg s = call_runtime(RtFn::ReprDictAny, t_str(), {v});
        push_temp(s);
        if (to_file)
            call_void(RtFn::FileWrite, {load_slot(print_file_slot_, t_file()), s});
        else
            call_void(RtFn::PrintStr, {s});
        return;
    }
    print_write("{", to_file);
    VReg keys = call_runtime(RtFn::DictKeys, mk_list(kt), {v});
    push_temp(keys);
    VReg vals = call_runtime(RtFn::DictValues, mk_list(vt), {v});
    push_temp(vals);
    print_each(keys, kt, to_file, [&](VReg k, VReg i) {
        print_elem(k, kt, to_file, line, col);
        print_write(": ", to_file);
        Inst gv;
        gv.op = IrOp::IndexLoad;
        gv.a = vals;
        gv.b = i;
        VReg vv = def(vt, std::move(gv));
        print_elem(vv, vt, to_file, line, col);
    });
    print_write("}", to_file);
}

// set 打印：{elem, ...}。空集打印成 set()——{} 在 Python 里是空字典。
void Lowerer::print_set(VReg v, TypePtr ty, bool to_file, int line, int col) {
    if (!ty) ty = t_unknown();
    TypePtr kt = ty->sub.empty() ? t_unknown() : ty->sub[0];
    if (kt->kind == TyKind::Unknown) {
        print_empty_or_placeholder(v, "set()", "<set object>", to_file);
        return;
    }
    VReg keys = call_runtime(RtFn::DictKeys, mk_list(kt), {v});
    push_temp(keys);

    Inst ln;
    ln.op = IrOp::Len;
    ln.a = keys;
    VReg n = def(t_int(), std::move(ln));

    int empty = new_block("print.set.empty");
    int nonempty = new_block("print.set.nonempty");
    int end = new_block("print.set.end");
    Inst c;
    c.op = IrOp::Cmp;
    c.cop = CmpKind::Eq;
    c.a = n;
    c.b = const_int(0);
    VReg cv = def(t_bool(), std::move(c));
    Inst br;
    br.op = IrOp::Branch;
    br.a = cv;
    br.target = empty;
    br.target2 = nonempty;
    emit(std::move(br));

    switch_to(empty);
    print_write("set()", to_file);
    {
        Inst jj;
        jj.op = IrOp::Jump;
        jj.target = end;
        emit(std::move(jj));
    }

    switch_to(nonempty);
    print_write("{", to_file);
    print_each(keys, kt, to_file, [&](VReg k, VReg) {
        print_elem(k, kt, to_file, line, col);
    });
    print_write("}", to_file);
    {
        // end 块建在循环块之前，回落会落进 LICM 的 preheader，必须显式跳。
        Inst jj;
        jj.op = IrOp::Jump;
        jj.target = end;
        emit(std::move(jj));
    }

    switch_to(end);
}

}  // namespace pyadamas
