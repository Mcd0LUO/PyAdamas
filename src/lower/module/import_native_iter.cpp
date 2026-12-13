// lower/import_native.cpp —— 标准库原生调用：random/popen/itertools
#include "lower/impl.h"

#include "common/re_groups.h"
#include "common/pa_format.h"
#include <cstdio>
#include "typecheck/tc_query.h"

namespace pyadamas {

// import_native_iter.cpp —— itertools/itemgetter 内建降级（0.821 从 import_native.cpp 拆出）

VReg Lowerer::lower_itertools(const std::string& member, Call& c) {
    // 0.952：只有 product 接受 repeat=N（其余成员仍明确拒绝关键字）。
    int64_t repeat_n = 1;
    Expr* fill_expr = nullptr;
    if (!c.keywords.empty()) {
        for (auto& kw : c.keywords) {
            if (member == "zip_longest" && kw.arg == "fillvalue") {
                fill_expr = kw.value.get();
                continue;
            }
            if (member == "product" && kw.arg == "repeat") {
                auto* con = dynamic_cast<Constant*>(kw.value.get());
                if (!con || con->ck != Constant::CK::Int || con->i < 0) {
                    err(kw.value->line, kw.value->col,
                        "itertools.product() repeat must be a non-negative integer literal");
                } else {
                    repeat_n = con->i;
                }
                continue;
            }
            err(kw.value->line, kw.value->col,
                pa_format("itertools.{}() got an unexpected keyword '{}'",
                            member, kw.arg));
            expr(*kw.value);
        }
    }
    // 把若干个列表实参装进一个临时 kind 0 列表，交给运行时的变参辅助函数。
    // kind 0 表示不持有元素引用：临时列表销毁时不会去 dec 源列表。
    //
    // R24：append 的 heap 参数必须传 0（不能传 2）。打包表是**借用表**——
    // 元素引用仍归原主（槽/临时栈），这里不 retain；而 0.303 的
    // pa_list_append 会做种类维护：kind0 表 append 堆值（heap=1，或 heap=2
    // 探针命中）会升级成 kind2，销毁遂按注册表 dec 借来的引用 → 过度释放。
    // 传 0 使 kind == heap，跳过升级、保持 kind0 借用语义（运行时辅助函数
    // 直接读 data，与 elem_kind 无关）。与 lower/cpy.cpp 的打包表同口径；
    // cpy 的注释里「itertools pack_seqs 传 heap=2 无恙」的前提（这些模块
    // 走 index_readonly、探针恒 0）在 unknown 索引开启的模块（如本条测试
    // 的 -O0 输出）不成立，于是 R23 的 kind0 list untracked 默认开时在
    // itertools_zip_longest_fill / 142_itertools / 511_stdlib2 /
    // itertools_product_repeat 上暴露出过度释放。
    auto pack_seqs = [&](size_t from, size_t to) {
        VReg seqs = call_runtime(RtFn::ListNew, mk_list(t_unknown()),
                                 {const_int(0), const_int(0)});
        push_temp(seqs);
        for (size_t i = from; i < to; ++i) {
            VReg v = expr(*c.args[i]);
            call_void(RtFn::ListAppend, {seqs, v, const_int(0)});
        }
        return seqs;
    };
    // 结果列表的元素是元组：外层列表类别固定为 1，这里算的是元组内部的
    // 元素类别（list_kind 对 Tuple 类型会按各字段合并）。
    auto tuple_elem_kind = [&](const TypePtr& rt) {
        if (rt && rt->kind == TyKind::List && !rt->sub.empty())
            return list_kind_filled(rt->sub[0]);
        return 2;
    };
    // CPython 的 r / islice 边界是运行期 ValueError。这里只在**推不出非负**
    // 时发检查：常量非负直接跳过，保证与自举 lower 的 IR/asm 逐字节口径不变
    // （tools/selfhost_asm_diff.sh --canonical 对常量的 permutations/islice
    // 用例逐字节对拍）。常量负数和动态值才插入比较 + 抛错块。
    auto const_nonneg = [](Expr* e) {
        auto* con = dynamic_cast<Constant*>(e);
        return con && con->ck == Constant::CK::Int && con->i >= 0;
    };
    auto check_nonneg = [&](VReg v, const char* msg) {
        Inst cmpi;
        cmpi.op = IrOp::Cmp;
        cmpi.cop = CmpKind::Lt;
        cmpi.a = v;
        cmpi.b = const_int(0);
        VReg neg = def(t_bool(), std::move(cmpi));
        int bad = new_block("iter.negative");
        int ok = new_block("iter.nonneg");
        Inst br;
        br.op = IrOp::Branch;
        br.a = neg;
        br.target = bad;
        br.target2 = ok;
        emit(std::move(br));
        switch_to(bad);
        call_void(raise_rt(RtFn::Raise), {const_str("ValueError"), const_str(msg)});
        Inst j;
        j.op = IrOp::Jump;
        j.target = ok;
        emit(std::move(j));
        switch_to(ok);
    };
    if (member == "chain") {
        // 0.952：变长 —— 逐对折叠 IterChain（实参求值顺序保持从左到右）。
        if (c.args.size() < 2) {
            err(c.line, c.col,
                pa_format("itertools.chain() expects at least 2 arguments, got {}",
                            c.args.size()));
            return const_none();
        }
        TypePtr rt = tc_.type_of(&c);
        TypePtr lt = (rt && rt->kind == TyKind::List) ? rt : mk_list(t_unknown());
        const int kind = list_kind_filled(lt);
        VReg acc = expr(*c.args[0]);
        for (size_t i = 1; i < c.args.size(); ++i) {
            VReg b = expr(*c.args[i]);
            acc = call_runtime(RtFn::IterChain, lt, {acc, b, const_int(kind)});
            push_temp(acc);
        }
        return acc;
    }
    if (member == "islice") {
        if (c.args.size() != 2 && c.args.size() != 3) {
            err(c.line, c.col,
                pa_format("itertools.islice() expects 2 or 3 arguments, got {}",
                            c.args.size()));
            return const_none();
        }
        // 0.952：非 list 的可迭代先物化成 list（range/tuple/str/dict/set/generator）。
        TypePtr elem_out;
        VReg x = seq_as_list(c.args[0].get(), elem_out);
        VReg start = const_int(0);
        VReg stop = const_int(0);
        if (c.args.size() == 2) {
            stop = coerce(expr(*c.args[1]), tc_.type_of(c.args[1].get()), t_int());
            if (!const_nonneg(c.args[1].get()))
                check_nonneg(stop,
                             "Indices for islice() must be None or an integer: "
                             "0 <= x <= sys.maxsize.");
        } else {
            start = coerce(expr(*c.args[1]), tc_.type_of(c.args[1].get()), t_int());
            stop = coerce(expr(*c.args[2]), tc_.type_of(c.args[2].get()), t_int());
            if (!const_nonneg(c.args[1].get()))
                check_nonneg(start,
                             "Indices for islice() must be None or an integer: "
                             "0 <= x <= sys.maxsize.");
            if (!const_nonneg(c.args[2].get()))
                check_nonneg(stop,
                             "Indices for islice() must be None or an integer: "
                             "0 <= x <= sys.maxsize.");
        }
        TypePtr rt = tc_.type_of(&c);
        VReg v = call_runtime(RtFn::ListSlice, rt, {x, start, stop, const_int(1)});
        push_temp(v);
        return v;
    }
    if (member == "repeat") {
        if (c.args.size() != 2) {
            err(c.line, c.col,
                pa_format("itertools.repeat() expects 2 arguments, got {}", c.args.size()));
            return const_none();
        }
        TypePtr rt = tc_.type_of(&c);
        VReg v = expr(*c.args[0]);
        VReg n = coerce(expr(*c.args[1]), tc_.type_of(c.args[1].get()), t_int());
        VReg out = call_runtime(RtFn::IterRepeat, rt, {v, n, const_int(list_kind_filled(rt))});
        push_temp(out);
        return out;
    }
    if (member == "product") {
        TypePtr rt = tc_.type_of(&c);
        VReg seqs = pack_seqs(0, c.args.size());
        VReg out = call_runtime(RtFn::IterProduct, rt,
                                {seqs, const_int(tuple_elem_kind(rt)), const_int(repeat_n)});
        push_temp(out);
        return out;
    }
    if (member == "permutations" || member == "combinations" ||
        member == "combinations_with_replacement") {
        bool ok = member == "permutations" ? (c.args.size() == 1 || c.args.size() == 2)
                                           : c.args.size() == 2;
        if (!ok) {
            err(c.line, c.col,
                pa_format("itertools.{}() expects {} arguments, got {}", member,
                            member == "permutations" ? "1 or 2" : "2", c.args.size()));
            return const_none();
        }
        TypePtr rt = tc_.type_of(&c);
        VReg pool = expr(*c.args[0]);
        VReg r = const_int(-1);
        if (c.args.size() > 1) {
            r = coerce(expr(*c.args[1]), tc_.type_of(c.args[1].get()), t_int());
            // permutations 用 -1 表示省略 r，运行期无法区分显式 -1；只在
            // stage0 入口按表达式形态补检查（combinations 族由运行时校验）。
            if (member == "permutations" && !const_nonneg(c.args[1].get()))
                check_nonneg(r, "r must be non-negative");
        }
        RtFn fn = member == "permutations"          ? RtFn::IterPermutations
                  : member == "combinations"        ? RtFn::IterCombinations
                                                    : RtFn::IterCombinationsWR;
        VReg out = call_runtime(fn, rt, {pool, r, const_int(tuple_elem_kind(rt))});
        push_temp(out);
        return out;
    }
    if (member == "zip_longest") {
        if (c.args.empty()) {
            err(c.line, c.col, "itertools.zip_longest() expects at least 1 argument");
            return const_none();
        }
        TypePtr rt = tc_.type_of(&c);
        VReg seqs = pack_seqs(0, c.args.size());
        VReg out = fill_expr != nullptr
                       ? call_runtime(RtFn::IterZipLongestFill, rt,
                                      {seqs, const_int(tuple_elem_kind(rt)), expr(*fill_expr)})
                       : call_runtime(RtFn::IterZipLongest, rt,
                                      {seqs, const_int(tuple_elem_kind(rt))});
        push_temp(out);
        return out;
    }
    if (member == "accumulate") {
        if (c.args.size() != 1) {
            err(c.line, c.col,
                pa_format("itertools.accumulate() expects 1 argument, got {}",
                            c.args.size()));
            return const_none();
        }
        TypePtr rt = tc_.type_of(&c);
        TypePtr et = rt && rt->kind == TyKind::List && !rt->sub.empty() ? rt->sub[0]
                                                                        : t_unknown();
        VReg xs = expr(*c.args[0]);
        VReg out = call_runtime(RtFn::IterAccumulate, rt,
                                {xs, const_int(et && et->kind == TyKind::Float ? 1 : 0)});
        push_temp(out);
        return out;
    }
    err(c.line, c.col, pa_format("itertools.{} is not supported", member), "E3001");
    return const_none();
}

VReg Lowerer::build_itemgetter(Call& c, TypePtr fty) {
    std::vector<VReg> keys;
    std::vector<TypePtr> keytys;
    keys.reserve(c.args.size());
    keytys.reserve(c.args.size());
    for (auto& a : c.args) {
        TypePtr kt = tc_.type_of(a.get());
        keys.push_back(expr(*a));
        keytys.push_back(kt ? kt : t_unknown());
    }
    int nkey = static_cast<int>(keys.size());
    if (nkey == 0) {
        err(c.line, c.col, "operator.itemgetter() expects at least 1 argument");
        return const_none();
    }

    // 合成 getter 函数：obj 是 unknown 参数，key 从闭包 env 的 cell 里读。
    std::string label = pa_format("__pa_itemgetter_{}", mod_.funcs.size());
    IRFunction* wf = mod_.add_func(label);
    int widx = static_cast<int>(mod_.funcs.size()) - 1;
    wf->ret = t_unknown();
    push_frame(wf, nullptr);
    int entry = new_block("entry");
    switch_to(entry);
    st_->fn_mark = rc_mark_at(st_->fn_mark_block, st_->fn_mark_pos);
    int oslot = wf->new_slot(t_unknown());
    wf->params.push_back(IRParam{"obj", t_unknown(), oslot});
    int es = wf->new_slot(t_unknown());
    st_->env_slot = es;
    wf->env_slot = es;
    st_->borrow_slots.insert(es);
    inc_params();

    VReg env = load_slot(es, t_unknown());
    VReg obj = load_slot(oslot, t_unknown());
    std::vector<VReg> vals;
    vals.reserve(static_cast<size_t>(nkey));
    for (int i = 0; i < nkey; ++i) {
        VReg cell = field_load(env, 16 + 8 * i, mk_list(t_unknown()));
        Inst ik;
        ik.op = IrOp::IndexLoad;
        ik.a = cell;
        ik.b = const_int(0);
        VReg key = def(t_unknown(), std::move(ik));
        Inst ld;
        ld.op = IrOp::IndexLoad;
        ld.a = obj;
        ld.b = key;
        vals.push_back(def(t_unknown(), std::move(ld)));
    }
    VReg out;
    if (nkey == 1) {
        out = vals[0];
    } else {
        // 多键返回元组；元素是容器内部的借用引用，入元组前 retain。
        for (auto& v : vals) retain_elem(v, 2);
        Inst mk;
        mk.op = IrOp::MakeTuple;
        mk.imm = 2;
        mk.args = std::move(vals);
        out = def_heap(t_unknown(), std::move(mk));
        // 新元组是堆对象但静态类型 unknown：def_heap 的堆分支不登记，
        // 这里补临时栈（与 push_temp_any_heap 同口径），否则调用方那份
        // 引用泄漏（P3-1b 所有权洞同族）。
        push_temp_any_heap(out);
    }
    emit_return(out, t_unknown());
    pop_frame();

    Inst fc;
    fc.op = IrOp::FuncCode;
    fc.imm = widx;
    VReg code = def(t_int(), std::move(fc));
    VReg closure = call_runtime(RtFn::ClosureNew, fty, {code, const_int(nkey)});
    push_temp(closure);
    for (int i = 0; i < nkey; ++i) {
        VReg cell = make_cell_value(keys[static_cast<size_t>(i)],
                                    keytys[static_cast<size_t>(i)]);
        rc_inc(cell);
        field_store(closure, 16 + 8 * i, cell);
    }
    return closure;
}

}  // namespace pyadamas
