// lower/builtin_seq.cpp —— 内置函数：序列与迭代
#include "lower/impl.h"
#include "common/pa_format.h"
#include "typecheck/tc_query.h"

namespace pyadamas {

VReg Lowerer::lower_builtin_seq(const std::string& name, Call& c) {
    if (name == "len") {
        if (c.args.size() != 1) {
            err(c.line, c.col, "len() takes exactly one argument");
            return const_int(0);
        }
        TypePtr t = tc_.type_of(c.args[0].get());
        // A8-4：enum 类对象 len(Color) = 成员个数。类名/类对象属性没有副作用，
        // 不必求值（也不引入一次类对象单例的引用）。
        if (t && t->kind == TyKind::ClassObj && !t->sub.empty() && t->sub[0] &&
            t->sub[0]->kind == TyKind::Class && t->sub[0]->cls &&
            t->sub[0]->cls->is_enum)
            return const_int(static_cast<int64_t>(t->sub[0]->cls->enum_members.size()));
        VReg v = expr(*c.args[0]);
        VReg ln = dunder_len(v, t);
        if (ln != kNoReg) return ln;
        if (t && t->kind == TyKind::Range) {
            // range 的长度按边界算，不物化
            return call_runtime(RtFn::RangeLen, t_int(), {v});
        }
        if (t && t->kind == TyKind::Deque) {
            return call_runtime(RtFn::DequeLen, t_int(), {v});
        }
        if (t && t->kind == TyKind::Buffer) {  // 0.536：元素个数
            return call_runtime(RtFn::BufferLen, t_int(), {v});
        }
        if (t && t->kind == TyKind::Class) {
            err(c.line, c.col,
                pa_format("len() of '{}' which has no __len__",
                            t->cls ? t->cls->name : "object"));
            return const_int(0);
        }
        // 0.952（P0 崩溃，docs/next-round-plan.md 2.1 节）：接收者类型未知时不能
        // 直接发 IrOp::Len —— 那个指令把操作数当堆对象解引用，未标注形参收到
        // 标量时会读地址 0x7 段错误（h(7) 实测 rc=139）。
        // 运行期已有 pa_any_len：先探堆标记，非堆/无 __len__ 的类型抛 TypeError，
        // 是 Python 语义而不是崩溃。
        if (!t || t->kind == TyKind::Unknown)
            return call_runtime(RtFn::AnyLen, t_int(), {v});
        Inst in;
        in.op = IrOp::Len;
        in.a = v;
        return def(t_int(), std::move(in));
    }

    if (name == "len_bytes") {
        // 字节长度出口：读 PyAdamasStr 的 +8（字节数），O(1)。
        if (c.args.size() != 1) {
            err(c.line, c.col, "len_bytes() takes exactly one argument");
            return const_int(0);
        }
        VReg v = expr(*c.args[0]);
        return call_runtime(RtFn::StrLenBytes, t_int(), {v});
    }

    if (name == "next") {
        if (c.args.size() != 1) {
            err(c.line, c.col, "next() takes exactly one argument");
            return const_none();
        }
        TypePtr gt = tc_.type_of(c.args[0].get());
        if (gt && gt->kind == TyKind::File) {
            // next(f)：读一行，EOF 抛 StopIteration。
            VReg f = expr(*c.args[0]);
            VReg line = call_runtime(RtFn::FileReadLine, t_str(), {f, const_int(-1)});
            push_temp(line);
            Inst ln;
            ln.op = IrOp::Len;
            ln.a = line;
            VReg n = def(t_int(), std::move(ln));
            Inst c0;
            c0.op = IrOp::Cmp;
            c0.cop = CmpKind::Eq;
            c0.a = n;
            c0.b = const_int(0);
            VReg empty = def(t_bool(), std::move(c0));
            int ok = new_block("next.ok");
            int stop = new_block("next.stop");
            Inst br;
            br.op = IrOp::Branch;
            br.a = empty;
            br.target = stop;
            br.target2 = ok;
            emit(std::move(br));
            switch_to(stop);
            call_void(raise_rt(RtFn::Raise), {const_str("StopIteration"), const_str("")});
            Inst j;
            j.op = IrOp::Jump;
            j.target = ok;
            emit(std::move(j));
            switch_to(ok);
            return line;
        }
        // 0.952：**用户类迭代器**（含 `__next__` 的类）—— 直接调它的 `__next__`，
        // StopIteration 自然向外传播（与 CPython 一致）。
        if (gt && gt->kind == TyKind::Class && gt->cls) {
            const MethodInfo* ne = gt->cls->method("__next__");
            if (!ne || ne->slot < 0 || ne->decorated ||
                (ne->call_sig && (!ne->call_sig->pos.empty() || ne->call_sig->varargs ||
                                  ne->call_sig->kwargs))) {
                err(c.line, c.col,
                    pa_format("next() requires a generator or a class with a usable "
                                "'__next__', got '{}'",
                                type_name(gt)));
                return const_none();
            }
            TypePtr et = ne->call_sig ? ne->call_sig->ret : nullptr;
            if (!et) et = t_unknown();
            VReg obj = expr(*c.args[0]);
            Inst vc;
            vc.op = IrOp::VCall;
            vc.a = obj;
            vc.imm = ne->slot;
            VReg v = def(et, std::move(vc));
            if (ir_is_heap(et)) push_temp(v);
            return v;
        }        if (!gt || gt->kind != TyKind::Generator) {
            err(c.line, c.col, pa_format("next() requires a generator, got '{}'", type_name(gt)));
            return const_none();
        }
        TypePtr et = gt->sub.empty() ? t_unknown() : gt->sub[0];
        VReg g = expr(*c.args[0]);
        Inst in;
        in.op = IrOp::CallRt;
        in.imm = static_cast<int64_t>(RtFn::GenNext);
        in.args = {g};
        // 运行时按位返回（浮点也是整数寄存器），vreg 类型记为 unknown；
        // 堆元素入临时栈；unknown 元素同样要登记（yield 为消费方保留的
        // 那份引用靠它释放，P3-1b）。
        VReg v = def(t_unknown(), std::move(in));
        v = retype(v, et);
        if (ir_is_heap(et)) push_temp(v);
        else if (is_unknown(et)) push_temp_unknown(v);
        return v;
    }

    if (name == "iter") {
        if (c.args.size() != 1) {
            err(c.line, c.col, "iter() takes exactly one argument");
            return const_none();
        }
        TypePtr it = tc_.type_of(c.args[0].get());
        if (it && (it->kind == TyKind::File || it->kind == TyKind::List ||
                   it->kind == TyKind::Tuple || it->kind == TyKind::Str ||
                   it->kind == TyKind::Bytes || it->kind == TyKind::Dict ||
                   it->kind == TyKind::Set || it->kind == TyKind::Range ||
                   it->kind == TyKind::Generator)) {
            return expr(*c.args[0]);
        }
        if (it && it->kind == TyKind::Class) {
            VReg seq = expr(*c.args[0]);
            VReg r = dunder_call(seq, it, "__iter__", {}, nullptr);
            if (r != kNoReg) return r;
            err(c.args[0]->line, c.args[0]->col,
                pa_format("iter() of '{}' which has no usable __iter__",
                            type_name(it)));
            return const_none();
        }
        if (!it || it->kind == TyKind::Unknown) return expr(*c.args[0]);
        err(c.line, c.col,
            pa_format("iter() of '{}' is not supported by the code generator yet",
                        type_name(it)),
            "E3001");
        return const_none();
    }

    // 0.536：连续内存缓冲区。`buffer(n)` = float64，`buffer_i32/f32(n)` = 32 位。
    if (name == "buffer" || name == "buffer_i32" || name == "buffer_f32") {
        if (c.args.size() != 1 || !c.keywords.empty()) {
            err(c.line, c.col, pa_format("{}() takes exactly 1 argument", name));
            return const_none();
        }
        VReg n = expr(*c.args[0]);
        int64_t kind = name == "buffer_i32" ? 1 : (name == "buffer_f32" ? 2 : 0);
        TypePtr bt = mk_buffer(name == "buffer_i32" ? t_int() : t_float());
        // 0.537（f32 方案①）：静态元素宽度记在 celem 上，32 位 buffer 只能传给
        // 裸 `ptr`（不能冒充 ptr[float]/ptr[int]，否则按 8 字节步长读会越界）。
        bt->celem = name == "buffer" ? CKind::Float
                    : (name == "buffer_f32" ? CKind::Float32 : CKind::Int32);
        return call_runtime(RtFn::BufferNew, bt, {n, const_int(kind)});
    }
    if (name == "range") {
        if (c.args.empty() || c.args.size() > 3) {
            err(c.line, c.col, "range() takes 1 to 3 arguments");
            return const_none();
        }
        auto arg = [&](size_t i) {
            VReg v = expr(*c.args[i]);
            return coerce(v, tc_.type_of(c.args[i].get()), t_int());
        };
        VReg start = const_int(0);
        VReg stop = arg(0);
        VReg step = const_int(1);
        if (c.args.size() >= 2) {
            start = stop;
            stop = arg(1);
        }
        if (c.args.size() == 3) step = arg(2);
        VReg v = call_runtime(RtFn::RangeNew, mk_range(t_int()), {start, stop, step});
        push_temp(v);
        return v;
    }

    if (name == "sorted" || name == "reversed") {
        if (c.args.size() != 1) {
            err(c.line, c.col, pa_format("{}() takes exactly one argument", name));
            return const_none();
        }
        TypePtr xt = tc_.type_of(c.args[0].get());
        if (name == "reversed" && xt && xt->kind == TyKind::Class && xt->cls &&
            xt->cls->method("__reversed__")) {
            const MethodInfo* m = xt->cls->method("__reversed__");
            TypePtr rt = m->call_sig ? m->call_sig->ret : nullptr;
            if (m->decorated && m->decorated_ty && m->decorated_ty->kind == TyKind::Func &&
                m->decorated_ty->fn)
                rt = m->decorated_ty->fn->ret;
            VReg v = expr(*c.args[0]);
            VReg r = dunder_call(v, xt, "__reversed__", {}, nullptr);
            if (r == kNoReg) {
                err(c.line, c.col,
                    pa_format("__reversed__ on '{}' must be a normal method",
                                xt->cls->name));
                return const_none();
            }
            TypePtr elem = t_unknown();
            return value_as_list(r, rt, elem);
        }
        if (xt && xt->kind == TyKind::Deque) {
            VReg d = expr(*c.args[0]);
            VReg xs = call_runtime(RtFn::DequeToList, mk_list(t_int()), {d});
            push_temp(xs);
            return xs;
        }
        // 0.952：用户类可迭代对象（__iter__ 返回生成器）——先试物化，成功就跳过
        // 下面的内建容器白名单检查。helper 对不匹配的类型不产生任何代码。
        TypePtr uet_pre = t_unknown();
        VReg ul_pre = user_iter_to_list(c.args[0].get(), xt, uet_pre);
        if (ul_pre == kNoReg &&
            (!xt || (xt->kind != TyKind::List && xt->kind != TyKind::Tuple &&
                     xt->kind != TyKind::Str && xt->kind != TyKind::Bytes &&
                     xt->kind != TyKind::Dict &&
                     xt->kind != TyKind::Set && xt->kind != TyKind::File &&
                     xt->kind != TyKind::Range && xt->kind != TyKind::Generator))) {
            err(c.args[0]->line, c.args[0]->col,
                pa_format("{}() cannot iterate over '{}'", name, type_name(xt)));
            return const_none();
        }
        TypePtr se = uet_pre;
        VReg x = ul_pre != kNoReg ? ul_pre : seq_as_list(c.args[0].get(), se);
        TypePtr ty = tc_.type_of(&c);
        if (!ty || ty->kind != TyKind::List) ty = mk_list(se);

        // sorted(xs, key=f)：先算出每个元素的键，再按键排。
        // 之前 key= 被静默忽略——按 key 排和不按 key 排结果不同。
        Expr* key_expr = nullptr;
        for (auto& kw : c.keywords)
            if (kw.arg == "key") key_expr = kw.value.get();
        bool reverse = false;
        if (name == "sorted") {
            for (auto& kw : c.keywords) {
                if (kw.arg == "key") continue;
                if (kw.arg != "reverse") {
                    err(kw.value->line, kw.value->col,
                        pa_format("sorted() does not support the '{}' argument", kw.arg));
                    return const_none();
                }
                auto cv = as_const(kw.value.get());
                if (!cv) {
                    err(kw.value->line, kw.value->col,
                        "sorted() 'reverse' must be a literal True/False");
                    return const_none();
                }
                reverse = cv->i != 0;
            }
        }

        // big 元素已支持：排序描述符里用 'b'，运行时 pa_big_cmp 按值比。
        VReg l;
        if (key_expr) {
            TypePtr kret;
            VReg keys = build_sort_keys(c, x, se, key_expr, kret);
            Inst in2;
            in2.op = IrOp::CallRt;
            in2.imm = static_cast<int64_t>(RtFn::ListSortedBy);
            // 负数 ~kind 表示按键降序；相等键仍按原下标升序。
            int kind = sort_kind(kret);
            in2.args = {x, keys, const_int(reverse ? ~kind : kind), const_str(sort_desc(kret))};
            in2.ty = ty;
            l = def(ty, std::move(in2));
            push_temp(l);
        } else {
            Inst in;
            in.op = IrOp::CallRt;
            in.imm = static_cast<int64_t>(name == "sorted" ? RtFn::SortedList
                                                           : RtFn::ListReversed);
            in.args = {x};
            if (name == "sorted") {
                in.args.push_back(const_int(sort_kind(se)));
                in.args.push_back(const_str(sort_desc(se)));
            }
            in.ty = ty;
            l = def(ty, std::move(in));
            push_temp(l);
        }
        if (reverse && !key_expr) call_void(RtFn::ListReverse, {l});
        return l;
    }

    if (name == "enumerate") {
        // 0.952：支持 `enumerate(xs, start)`（原来只收单参）。
        if (c.args.empty() || c.args.size() > 2) {
            err(c.line, c.col, "enumerate() takes 1 or 2 arguments");
            return const_none();
        }
        VReg estart = const_int(0);
        if (c.args.size() == 2) {
            TypePtr st = tc_.type_of(c.args[1].get());
            VReg sv = expr(*c.args[1]);
            if (!st || (st->kind != TyKind::Int && st->kind != TyKind::Bool))
                err(c.args[1]->line, c.args[1]->col,
                    pa_format("enumerate() start must be an int, got '{}'",
                                type_name(st)));
            estart = coerce(sv, st, t_int());
        }
        TypePtr xt = tc_.type_of(c.args[0].get());
        if (xt && xt->kind == TyKind::Deque) {
            VReg d = expr(*c.args[0]);
            VReg xs = call_runtime(RtFn::DequeToList, mk_list(t_int()), {d});
            push_temp(xs);
            return xs;
        }
        if (!xt || (xt->kind != TyKind::List && xt->kind != TyKind::Tuple &&
                    xt->kind != TyKind::Str && xt->kind != TyKind::Bytes &&
                    xt->kind != TyKind::Dict &&
                    xt->kind != TyKind::Set && xt->kind != TyKind::File &&
                    xt->kind != TyKind::Range && xt->kind != TyKind::Generator)) {
            err(c.args[0]->line, c.args[0]->col,
                pa_format("enumerate() cannot iterate over '{}'", type_name(xt)));
            return const_none();
        }
        TypePtr se = t_unknown();
        VReg x;
        {
            TypePtr uet = t_unknown();
            VReg ul = user_iter_to_list(c.args[0].get(), xt, uet);
            if (ul != kNoReg) { x = ul; se = uet; }
            else x = seq_as_list(c.args[0].get(), se);
        }
        TypePtr ty = tc_.type_of(&c);
        if (!ty || ty->kind != TyKind::List) ty = mk_list(mk_tuple({t_int(), se}));
        Inst in;
        in.op = IrOp::CallRt;
        if (c.args.size() == 2) {
            in.imm = static_cast<int64_t>(RtFn::EnumerateListStart);
            in.args = {x, estart};
        } else {
            in.imm = static_cast<int64_t>(RtFn::EnumerateList);
            in.args = {x};
        }
        in.ty = ty;
        VReg l = def(ty, std::move(in));
        push_temp(l);
        return l;
    }

    if (name == "zip") {
        /* 0.954：zip(*rows) —— 单 Starred 实参走动态物化（逐元素 pa_any_as_list → pa_zipn_list）。
           星号展开后的参数个数编译期未知，无法走静态多参路径。 */
        if (c.args.size() == 1 && c.args[0]->kind == ExprKind::Starred) {
            Expr& inner = *static_cast<Starred&>(*c.args[0]).value;
            VReg outer = expr(inner);
            /* 星号展开后元素个数/类型未知：结果按 list[unknown] 标注，索引走动态路径。 */
            TypePtr ty = mk_list(t_unknown());
            VReg out = call_runtime(RtFn::ZipStar, ty, {outer});
            push_temp(out);
            return out;
        }
        if (c.args.size() < 2) {
            err(c.line, c.col, "zip() expects at least two iterables");
            return const_none();
        }
        // 0.952：**3+ 参形式**。把每个实参物化成 list 再交给运行期的 pa_zipn_list。
        if (c.args.size() > 2) {
            for (auto& arg : c.args) {
                TypePtr xt = tc_.type_of(arg.get());
                if (!xt ||
                    (xt->kind != TyKind::List && xt->kind != TyKind::Tuple &&
                     xt->kind != TyKind::Str && xt->kind != TyKind::Bytes &&
                     xt->kind != TyKind::Dict && xt->kind != TyKind::Set &&
                     xt->kind != TyKind::File && xt->kind != TyKind::Range &&
                     xt->kind != TyKind::Generator)) {
                    err(arg->line, arg->col,
                        pa_format("zip() cannot iterate over '{}'", type_name(xt)));
                    return const_none();
                }
            }
            TypePtr rows_ty = mk_list(mk_list(t_unknown()));
            VReg rows = call_runtime(RtFn::ListNew, rows_ty,
                                     {const_int(static_cast<int64_t>(c.args.size())),
                                      const_int(list_kind_filled(rows_ty))});
            push_temp(rows);
            std::vector<TypePtr> elems;
            for (auto& arg : c.args) {
                TypePtr se = t_unknown();
                VReg col = seq_as_list(arg.get(), se);
                elems.push_back(se);
                retain_elem(col, 1);
                call_void(RtFn::ListAppend, {rows, col, const_int(1)});
            }
            TypePtr ty = tc_.type_of(&c);
            if (!ty || ty->kind != TyKind::List) ty = mk_list(mk_tuple(elems));
            return call_runtime(RtFn::ZipNList, ty, {rows});
        }
        // 0.952（P0 崩溃）：**参数必须是可迭代的内建容器**。
        //
        // 原来这里没有任何类型校验：`seq_as_list` 对类实例落到
        // `value_as_list` 的 `default: return x`（call_list_adapt.cpp:68-69），
        // 把类指针原样当 list 传给运行期的 `pa_zip2_list` —— **编译通过、运行期
        // SIGSEGV**（实测 `zip(Box(), [3, 4])` 是 exit 139）。
        //
        // `functools.reduce`（import_misc.cpp）是同一个洞，见文档 §2.7。
        // 这里照 `enumerate()` 的口径加白名单；根治要等 `value_as_list` 支持
        // 用户类迭代（docs 里有方案 A 的施工图）。
        for (auto* arg : {c.args[0].get(), c.args[1].get()}) {
            TypePtr xt = tc_.type_of(arg);
            if (!xt ||
                (xt->kind != TyKind::List && xt->kind != TyKind::Tuple &&
                 xt->kind != TyKind::Str && xt->kind != TyKind::Bytes &&
                 xt->kind != TyKind::Dict && xt->kind != TyKind::Set &&
                 xt->kind != TyKind::File && xt->kind != TyKind::Range &&
                 xt->kind != TyKind::Generator)) {
                err(arg->line, arg->col,
                    pa_format("zip() cannot iterate over '{}'", type_name(xt)));
                return const_none();
            }
        }
        TypePtr se1 = t_unknown(), se2 = t_unknown();
        VReg a = seq_as_list(c.args[0].get(), se1);
        VReg b = seq_as_list(c.args[1].get(), se2);
        TypePtr ty = tc_.type_of(&c);
        if (!ty || ty->kind != TyKind::List) ty = mk_list(mk_tuple({se1, se2}));
        Inst in;
        in.op = IrOp::CallRt;
        in.imm = static_cast<int64_t>(RtFn::Zip2List);
        in.args = {a, b};
        in.ty = ty;
        VReg l = def(ty, std::move(in));
        push_temp(l);
        return l;
    }

    if (name == "bytes") {
        if (c.args.size() > 2) {
            err(c.line, c.col, "bytes() expects at most 2 arguments");
            return const_none();
        }
        TypePtr ty = t_bytes();
        if (c.args.empty()) return retype(const_str(""), ty);
        // 第二参是编码/错误（str/None）：只改变语义，忽略。
        TypePtr at = tc_.type_of(c.args[0].get());
        VReg v = expr(*c.args[0]);
        if (at && at->kind == TyKind::Bytes) return v;
        if (at && at->kind == TyKind::Int) {
            VReg b = call_runtime(RtFn::BytesZeros, ty, {v});
            push_temp(b);
            return b;
        }
        // list/tuple/生成器/range 的 int 元素 → 物化成字节序列
        if (at && (at->kind == TyKind::List || at->kind == TyKind::Tuple ||
                   at->kind == TyKind::Generator)) {
            TypePtr se = t_int();
            VReg item = seq_as_list(c.args[0].get(), se);
            VReg b = call_runtime(RtFn::BytesFromList, ty, {item});
            push_temp(b);
            return b;
        }
        if (at && (at->kind == TyKind::Unknown || at->kind == TyKind::None)) {
            // unknown / None：按空字节保守处理（调用方若真传非空会在
            // 别处按类型检查兜底）。
            return retype(const_str(""), ty);
        }
        err(c.args[0]->line, c.args[0]->col,
            pa_format("bytes() argument must be a bytes-like or iterable of int, got '{}'",
                        type_name(at)));
        return const_none();
    }

    return kNoReg;
}

VReg Lowerer::build_sort_keys(Call& c, VReg seq, TypePtr se, Expr* key_expr,
                              TypePtr& kret_out) {
    // 0.952：`key=str.lower` 这类「类型名上的绑定方法」——按元素类型生成
    // StrOp 调用（与 str 方法本身同一条运行期路径）。
    int key_str_op = -1;
    if (auto* kat = dynamic_cast<Attribute*>(key_expr)) {
        if (auto* kn = dynamic_cast<Name*>(kat->value.get());
            kn && kn->id == "str" && se && se->kind == TyKind::Str) {
            const std::string& m = kat->attr;
            if (m == "lower") key_str_op = static_cast<int>(StrOp::Lower);
            else if (m == "upper") key_str_op = static_cast<int>(StrOp::Upper);
            else if (m == "strip") key_str_op = static_cast<int>(StrOp::Strip);
            else if (m == "lstrip") key_str_op = static_cast<int>(StrOp::LStrip);
            else if (m == "rstrip") key_str_op = static_cast<int>(StrOp::RStrip);
            else if (m == "capitalize") key_str_op = static_cast<int>(StrOp::Capitalize);
            else if (m == "title") key_str_op = static_cast<int>(StrOp::Title);
            else if (m == "swapcase") key_str_op = static_cast<int>(StrOp::SwapCase);
        }
    }
    bool key_builtin = false;
    bool key_is_len = false;
    bool key_is_abs = false;
    TypePtr pty = t_unknown();
    VReg fn = kNoReg;
    TypePtr kt0;
    if (key_str_op >= 0) {
        kret_out = t_str();
        pty = t_str();
    } else {
        kt0 = tc_.type_of(key_expr);
        if (!kt0 || kt0->kind != TyKind::Func || !kt0->fn) {
            err(key_expr->line, key_expr->col,
                "sorted() 'key' must be a function taking one argument");
            return const_none();
        }
        // 内建函数没有闭包对象，不能按用户函数那样调用。len 特判成取长度，
        // 其它内建函数明确报错——宁可报错，也不要静默排错。
        key_builtin = kt0->fn->unchecked;
        key_is_len = key_builtin && kt0->fn->name == "len";
        // 0.952：`key=abs` 也特判（与 key=len 同一模式）——内建函数没有闭包
        // 对象，不能按用户函数那样调用。
        key_is_abs = key_builtin && kt0->fn->name == "abs";
        if (key_builtin && !key_is_len && !key_is_abs) {
            err(key_expr->line, key_expr->col,
                pa_format("sorted() 'key' does not support the builtin '{}'",
                            kt0->fn->name));
            return const_none();
        }
        if (!key_builtin && kt0->fn->pos.size() != 1 && !kt0->fn->varargs) {
            err(key_expr->line, key_expr->col,
                "sorted() 'key' must be a function taking one argument");
            return const_none();
        }
        kret_out = (kt0->fn->ret_known && kt0->fn->ret) ? kt0->fn->ret
                                                             : t_unknown();
        // key=len 的键恒为 int；内建 len 的 signature ret 可能是 unknown，
        // 那会让 kind 退 3（min/max(key=len) 走不支持域）。
        if (key_is_len) kret_out = t_int();
        // key=abs 的键类型跟随**元素**类型：float 元素要按浮点比较，不能退 i64。
        if (key_is_abs) kret_out = (se && se->kind == TyKind::Float) ? t_float() : t_int();
        // key 是恒等函数（lambda seq: seq / def k(seq): return seq，lambda 已
        // 脱糖成合成 def）且元素是 u64：键域跟随元素类型走无符号比较。
        // 无标注函数的返回类型推不出来，退机器字有符号比较会把 ≥2^63
        // 的 u64 键排错（P1 收尾）。只对 u64 元素开这个口子——其它类型
        // 的既有路径逐字不动。
        if (is_unknown(kret_out) && se && se->kind == TyKind::U64 && !key_builtin) {
            const FuncInfo* ksig = kt0->fn->outer ? kt0->fn->outer : kt0->fn.get();
            const FunctionDef* kd = tc_.signature_def(ksig);
            if (kd && kd->decorators.empty() && !kd->is_async &&
                kd->body.size() == 1 && kd->body[0]->kind == StmtKind::Return &&
                kt0->fn->pos.size() == 1 && !kt0->fn->varargs) {
                const auto& ret = static_cast<const Return&>(*kd->body[0]);
                if (ret.value && ret.value->kind == ExprKind::Name &&
                    static_cast<const Name&>(*ret.value).id == kt0->fn->pos[0].name)
                    kret_out = se;
            }
        }
        if (has_big_value(kret_out)) {
            err(c.line, c.col, "sorting big keys is not supported", "E3001");
            return const_none();
        }
        pty = kt0->fn->pos.empty() ? t_unknown() : kt0->fn->pos[0].ty;
        // key=abs 的形参类型按**元素**类型走：内建 abs 的签名是 int，
        // 用它 coerce float 元素会把键截断成整数（排序结果静默错）。
        if (key_is_abs && se) pty = se;

        fn = expr(*key_expr);
    }
    // 键表按「元素静态种类」建：kret_out 可能是 unknown（返回类型没
    // 标注/推断不出来），而实际返回的是堆 str 时，unknown 表销毁
    // 走注册表是安全的；反过来标的堆类型也一致。历史上这里传的是
    // own_kind(kret_out) 且列表 append 之后没有 take，堆键每轮被
    // 双重释放（N18：sorted(key=返回 str) 规模化 rc 崩）。
    // A1（0.903）：键表种类必须与写入点的 heap 参数（heap_arg 4）一致，
    // 否则 float 键会把键表降级成 kind2、销毁时对 double 位模式做探针。
    VReg keys = call_runtime(RtFn::ListNew, mk_list(kret_out),
                              {const_int(0), const_int(list_kind_filled(mk_list(kret_out)))});
    push_temp(keys);

    // keys = [f(e) for e in vals]
    int idx = new_temp_slot(t_int());
    store_slot(idx, const_int(0));
    Inst ln;
    ln.op = IrOp::Len;
    ln.a = seq;
    VReg n = def(t_int(), std::move(ln));
    int cond = new_block("sortkey.cond");
    int body = new_block("sortkey.body");
    int end = new_block("sortkey.end");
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
    br.target = body;
    br.target2 = end;
    emit(std::move(br));
    switch_to(body);
    Inst get;
    get.op = IrOp::IndexLoad;
    get.a = seq;
    get.b = load_slot(idx, t_int());
    VReg ev = def(se, std::move(get));
    ev = coerce(ev, se, pty);
    VReg kv;
    if (key_str_op >= 0) {
        // key=str.lower 等：直接走 str 方法的运行期入口。
        kv = call_runtime(RtFn::StrMethod, t_str(),
                          {ev, const_int(key_str_op), const_int(0), const_int(0),
                           const_int(0)});
    } else if (key_is_len) {
        // key=len：直接取长度，不走闭包调用
        Inst ln2;
        ln2.op = IrOp::Len;
        ln2.a = ev;
        kv = def(t_int(), std::move(ln2));
    } else if (key_is_abs) {
        // key=abs：整数走 AbsI64，浮点走 MathFabs（结果类型与 kret_out 一致）
        if (kret_out && kret_out->kind == TyKind::Float)
            kv = call_runtime(RtFn::MathFabs, t_float(), {ev});
        else
            kv = call_runtime(RtFn::AbsI64, t_int(), {ev});
    } else {
        Inst call;
        call.op = IrOp::Call;
        call.a = fn;
        call.args = {ev};
        kv = def_heap(kret_out, std::move(call));
    }
    // 键表的元素所有权：和普通容器写入同一条纪律（先 take/prep
    // 再 append），不能只 append —— 键表销毁时会按元素种类 dec，
    // 少了这次 retain 就是「双重释放」（N18）。kret_out 是 unknown
    // 时 store_list_elem 走运行时探针定型。
    TypePtr keys_ty = mk_list(kret_out);
    bool kowned = move_fresh(kv, kret_out);
    store_list_elem(keys, keys_ty, kv, kowned);
    call_void(RtFn::ListAppend, {keys, kv, heap_arg(kret_out)});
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
    return keys;
}

}  // namespace pyadamas
