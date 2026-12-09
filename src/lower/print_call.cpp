// lower/print.cpp —— print 与值输出降级
#include "lower/impl.h"
#include "common/pa_format.h"
#include <functional>
#include "typecheck/typecheck.h"

namespace pyadamas {

// print_call.cpp —— print() 调用降级（0.800 从 print.cpp 拆出）

VReg Lowerer::lower_print(Call& c) {
    // 0.899：整条 print 语句持输出锁（去 GIL 下多段输出不交错）。
    call_void(RtFn::PrintLock, {});
    // print 没有对应的运行时函数，在降级期就地展开成一串输出调用。
    // sep / end 是字符串值，直接交给 PrintStr 原样写出，不再经过格式化。
    Keyword* kw_sep = nullptr;
    Keyword* kw_end = nullptr;
    Keyword* kw_file = nullptr;
    Keyword* kw_flush = nullptr;
    for (auto& kw : c.keywords) {
        if (kw.arg.empty()) {
            err(kw.value->line, kw.value->col, "print() does not take '**kwargs'");
            continue;
        }
        if (kw.arg == "file") {
            kw_file = &kw;
            continue;
        }
        if (kw.arg == "flush") {
            kw_flush = &kw;
            continue;
        }
        if (kw.arg != "sep" && kw.arg != "end") {
            err(kw.value->line, kw.value->col,
                pa_format("print() got an unexpected keyword argument '{}'", kw.arg));
            continue;
        }
        TypePtr kt = tc_.type_of(kw.value.get());
        if (kt && kt->kind != TyKind::Str && kt->kind != TyKind::Unknown) {
            err(kw.value->line, kw.value->col,
                pa_format("print() '{}' must be a string, got '{}'", kw.arg, type_name(kt)));
            continue;
        }
        (kw.arg == "sep" ? kw_sep : kw_end) = &kw;
    }

    // file=：求值一次落槽，之后的输出都写到它上面。
    int file_slot = -1;
    if (kw_file) {
        TypePtr ft = tc_.type_of(kw_file->value.get());
        // P4（lang_gaps）：print(file=...) 收 FileLike（read/write 方法面
        // 的类实例，io.StringIO 等）；运行期 pa_file_write/flush 按值分派。
        bool filelike = opts_.lang_gaps && ft && ft->kind == TyKind::Class &&
                        ft->cls && ft->cls->method("read") && ft->cls->method("write");
        if (!ft || (ft->kind != TyKind::File && !filelike)) {
            err(kw_file->value->line, kw_file->value->col,
                "print() file must be an open file object");
        } else {
            VReg fv = expr(*kw_file->value);
            file_slot = new_temp_slot(t_file());
            store_slot(file_slot, fv);
        }
    }
    int saved_file_slot = print_file_slot_;
    print_file_slot_ = file_slot;

    // sep 在参数前求值一次并落槽；end 在参数都输出完才求值。
    int sep_slot = -1;
    if (kw_sep) {
        VReg s = expr(*kw_sep->value);
        sep_slot = new_temp_slot(t_str());
        store_slot(sep_slot, s);
    }
    int first = new_temp_slot(t_int());
    store_slot(first, const_int(1));

    auto before_item = [&]() {
        int need = new_block("print.sep");
        int done = new_block("print.item");
        Inst br;
        br.op = IrOp::Branch;
        br.a = load_slot(first, t_int());
        br.target = done;
        br.target2 = need;
        emit(std::move(br));
        switch_to(need);
        if (file_slot >= 0) {
            VReg f = load_slot(file_slot, t_file());
            if (kw_sep)
                call_void(RtFn::FileWrite, {f, load_slot(sep_slot, t_str())});
            else
                call_void(RtFn::FileWrite, {f, const_str(" ")});
        } else if (kw_sep) {
            call_void(RtFn::PrintStr, {load_slot(sep_slot, t_str())});
        } else {
            call_void(RtFn::PrintSep, {});
        }
        Inst j;
        j.op = IrOp::Jump;
        j.target = done;
        emit(std::move(j));
        switch_to(done);
    };
    auto after_item = [&]() { store_slot(first, const_int(0)); };

    for (auto& arg : c.args) {
        if (arg->kind == ExprKind::Starred) {
            auto& st = static_cast<Starred&>(*arg);
            TypePtr sty = tc_.type_of(st.value.get());
            bool ok = sty && (sty->kind == TyKind::List || sty->kind == TyKind::Tuple ||
                              sty->kind == TyKind::Str || sty->kind == TyKind::Dict ||
                              sty->kind == TyKind::Set);
            if (!ok) {
                err(arg->line, arg->col,
                    pa_format("cannot expand '{}' in print()", type_name(sty)));
                continue;
            }
            TypePtr ety = t_unknown();
            if (sty->kind == TyKind::Str) ety = t_str();
            else if (!sty->sub.empty()) ety = sty->sub[0];

            VReg seq = expr(*st.value);
            int seq_slot = new_temp_slot(sty);
            store_slot(seq_slot, seq);
            Inst ln;
            ln.op = IrOp::Len;
            ln.a = seq;
            VReg n = def(t_int(), std::move(ln));
            int n_slot = new_temp_slot(t_int());
            store_slot(n_slot, n);
            int idx = new_temp_slot(t_int());
            store_slot(idx, const_int(0));
            int str_cur = sty->kind == TyKind::Str ? new_str_cursor() : -1;

            int cond = new_block("print.star.cond");
            int body = new_block("print.star.body");
            int end = new_block("print.star.end");
            Inst j;
            j.op = IrOp::Jump;
            j.target = cond;
            emit(std::move(j));

            switch_to(cond);
            Inst cmp;
            cmp.op = IrOp::Cmp;
            cmp.cop = CmpKind::Lt;
            cmp.a = load_slot(idx, t_int());
            cmp.b = load_slot(n_slot, t_int());
            VReg cc = def(t_bool(), std::move(cmp));
            Inst br;
            br.op = IrOp::Branch;
            br.a = cc;
            br.target = body;
            br.target2 = end;
            emit(std::move(br));

            switch_to(body);
            before_item();
            VReg sv = load_slot(seq_slot, sty);
            VReg iv = load_slot(idx, t_int());
            VReg ev;
            if (sty->kind == TyKind::Dict || sty->kind == TyKind::Set) {
                ev = call_runtime(RtFn::DictKeyAt, ety, {sv, iv});
            } else if (sty->kind == TyKind::Str) {
                ev = str_char_at(sv, iv, str_cur);
            } else {
                Inst get;
                get.op = (opts_.opt_level >= 1 &&
                          (sty->kind == TyKind::List || sty->kind == TyKind::Tuple))
                             ? IrOp::IndexLoadUnchecked
                             : IrOp::IndexLoad;
                get.a = sv;
                get.b = iv;
                ev = def(ety, std::move(get));
            }
            print_value(ev, ety, arg->line, arg->col);
            after_item();
            Inst add;
            add.op = IrOp::Bin;
            add.bop = BinKind::Add;
            add.a = load_slot(idx, t_int());
            add.b = const_int(1);
            store_slot(idx, def(t_int(), std::move(add)));
            Inst jb;
            jb.op = IrOp::Jump;
            jb.target = cond;
            emit(std::move(jb));
            switch_to(end);
            continue;
        }
        before_item();
        TypePtr at = tc_.type_of(arg.get());
        VReg v = expr(*arg);
        print_value(v, at, arg->line, arg->col);
        after_item();
    }
    if (file_slot >= 0) {
        VReg f = load_slot(file_slot, t_file());
        if (kw_end) {
            call_void(RtFn::FileWrite, {f, expr(*kw_end->value)});
        } else {
            call_void(RtFn::FileWrite, {f, const_str("\n")});
        }
        if (kw_flush) {
            expr(*kw_flush->value);  // 求值保留副作用；按字面量决定是否 flush
            bool skip = false;
            if (kw_flush->value->kind == ExprKind::Constant) {
                const auto& cc = static_cast<const Constant&>(*kw_flush->value);
                if (cc.ck == Constant::CK::Bool && !cc.b) skip = true;
            }
            if (!skip) call_void(RtFn::FileFlush, {f});
        }
    } else if (kw_end) {
        call_void(RtFn::PrintStr, {expr(*kw_end->value)});
    } else {
        call_void(RtFn::PrintEnd, {});
    }
    // stdout 的 flush：之前只在 file 分支处理，print(".", end="", flush=True) 会被行缓冲卡住。
    if (file_slot < 0 && kw_flush) {
        expr(*kw_flush->value);
        bool skip = false;
        if (kw_flush->value->kind == ExprKind::Constant) {
            const auto& cc = static_cast<const Constant&>(*kw_flush->value);
            if (cc.ck == Constant::CK::Bool && !cc.b) skip = true;
        }
        if (!skip) call_void(RtFn::PrintFlush, {});
    }
    print_file_slot_ = saved_file_slot;
    call_void(RtFn::PrintUnlock, {});
    return const_none();
}

}  // namespace pyadamas
