// lower/stmt.cpp —— 语句降级：控制流与 for 的各种形态
#include "lower/impl.h"
#include "lower/idiom.h"
#include "typecheck/tc_query.h"
#include <cstdlib>

namespace pyadamas {


// for 的解构目标能否拆成 n 个独立的 Name：`for i, v in ...` 可以，
// `for i, (a, b) in ...` 或带下标的就不行（退回物化路径）。


// ────────────────────────── 语句 ──────────────────────────

namespace {
// R54：条件读值复用（定义在下方 copy_range 惯用法附近的匿名命名空间）。
bool same_simple_elem_read(const Expr& a, const Expr& b);
}  // namespace

void Lowerer::stmt(Stmt& s) {
    cur_line_ = s.line;
    // 每条语句一个临时值栈水位：表达式产生的堆值在语句结束时统一释放。
    // 赋值/传参/返回已经各 retain 了一份，所以清理不会影响仍然存活的值。
    // 语句完全没产生临时堆值时，把 mark/cleanup 一起删掉（纯整数代码
    // 不该为 RC 付出任何运行时开销）。
    int mark_block = -1;
    size_t mark_pos = 0;
    VReg stmt_mark = st_->is_generator ? kNoReg : rc_mark_at(mark_block, mark_pos);
    size_t pushes_before = st_->rc_pushes;
    auto mark_comp = [&](Expr* v) {
        if (v && (v->kind == ExprKind::ListComp || v->kind == ExprKind::SetComp ||
                  v->kind == ExprKind::DictComp || v->kind == ExprKind::GeneratorExp))
            gen_state_.comp_ctx_node_ = v;
    };
    switch (s.kind) {
        case StmtKind::Expr: {
            auto& es = static_cast<ExprStmt&>(s);
            mark_comp(es.value.get());
            expr(*es.value);
            gen_state_.comp_ctx_node_ = nullptr;
            break;
        }
        case StmtKind::Assign: {
            auto& a = static_cast<Assign&>(s);
            mark_comp(a.value.get());
            // B1-min：`name = <recv>.<method>`（接收者静态类型已知、方法唯一解析）
            // 记成编译期绑定，不产生值；调用点再还原成方法调用。
            if (a.targets.size() == 1 && a.value->kind == ExprKind::Attribute) {
                auto* tn = dynamic_cast<Name*>(a.targets[0].get());
                auto& at = static_cast<Attribute&>(*a.value);
                if (tn && tc_.type_of(a.value.get()) &&
                    tc_.type_of(a.value.get())->kind == TyKind::BoundMethod &&
                    bm_receiver_ok(tc_.type_of(at.value.get()))) {
                    // 接收者的写版本号：调用点比对，变了就不重放（静默错值防线）。
                    std::string recv_key;
                    if (auto* rn = dynamic_cast<Name*>(at.value.get())) recv_key = rn->id;
                    else if (auto* ra = dynamic_cast<Attribute*>(at.value.get()))
                        if (auto* bn = dynamic_cast<Name*>(ra->value.get()))
                            recv_key = bn->id + "." + ra->attr;
                    // 接收者既不是名字也不是 x.y（例如 f = get().method）：既然
                    // 认不出用于版本比对的接收者，就**不要**走 B1-min，退回普通赋值。
                    // 这里原来是 break —— 会直接跳出外层 switch，把整个赋值语句
                    // （包括接收者求值的副作用和 f 的写入）一并吞掉。
                    bool bm_ok = !recv_key.empty();
                    if (bm_ok) {
                        FuncCtx::BmBinding b;
                        b.at = &at;
                        b.recv = recv_key;
                        b.version = st_->name_version[recv_key];
                        st_->bm_names[tn->id] = b;
                        break;
                    }
                }
            }
            if (a.targets.size() == 1)
                if (auto* tn = dynamic_cast<Name*>(a.targets[0].get())) st_->bm_names.erase(tn->id);
            // 0.908（C1）：单目标且目标静态类型 float 时，若 RHS 是 unknown 返回值的
            // 调用，提示调用点直接要 double（省掉返回装箱/解盒）。
            bool f64_hint = false;
            if (a.targets.size() == 1) {
                TypePtr want = assign_target_float_ty(*a.targets[0]);
                TypePtr rt = tc_.type_of(a.value.get());
                if (want && a.value->kind == ExprKind::Call &&
                    (!rt || rt->kind == TyKind::Unknown)) {
                    want_f64_ret_ = true;
                    f64_hint = true;
                }
            }
            // R54：while 条件块已经算过同一个下标读值时（`while xs[K] != C:
            // x = xs[K]`），直接复用那个 vreg，不再重读一次。
            if (st_->pending_cond_elem != kNoReg && st_->pending_cond_elem_ast &&
                a.targets.size() == 1 &&
                same_simple_elem_read(*a.value, *st_->pending_cond_elem_ast)) {
                VReg pv = st_->pending_cond_elem;
                TypePtr pt = tc_.type_of(a.value.get());
                for (auto& t : a.targets) assign_to(*t, pv, pt);
                break;
            }
            VReg v = expr(*a.value);
            want_f64_ret_ = false;
            gen_state_.comp_ctx_node_ = nullptr;
            TypePtr vt = tc_.type_of(a.value.get());
            if (f64_hint && vreg_ty(v) && vreg_ty(v)->kind == TyKind::Float) vt = vreg_ty(v);
            for (auto& t : a.targets) assign_to(*t, v, vt);
            break;
        }
        case StmtKind::AugAssign:
            lower_aug_assign(static_cast<AugAssign&>(s)); break;
        case StmtKind::AnnAssign: {
            auto& a = static_cast<AnnAssign&>(s);
            mark_ann_unknown_slot(a);  // P3-1b：object/Any 标注槽禁升级
            if (!a.value) {
                // 纯声明：槽本来就是 0（None）。但 struct 的 0 是空指针：
                // 只声明 Point 后再写字段会写到地址 0（段错误）。值类型 struct
                // 的局部变量在声明处分配零填充 payload，语义与标量一致（未初始化
                // = 零），字段读写不再崩。
                TypePtr want0;
                if (a.target->kind == ExprKind::Name)
                    want0 = storage_ty(static_cast<Name&>(*a.target).id);
                if (want0 && want0->kind == TyKind::Struct && want0->st && !want0->st->c_struct) {
                    VReg obj = struct_new(want0->st);
                    assign_to(*a.target, obj, want0);
                }
                break;
            }
            TypePtr vt = tc_.type_of(a.value.get());
            // `x: list[float] = [1, 2]`：字面量必须按标注的元素类型构造。
            // 照字面量自己的 list[int] 构造，槽会被当成 list[float] 读，
            // 每个元素都是整数位模式冒充 double。
            TypePtr want;
            if (a.target->kind == ExprKind::Name)
                want = storage_ty(static_cast<Name&>(*a.target).id);
            VReg v;
            bool typed_literal = want && vt && want->kind == vt->kind &&
                                 (want->kind == TyKind::List || want->kind == TyKind::Tuple ||
                                  want->kind == TyKind::Dict || want->kind == TyKind::Set);
            // `q: asyncio.Queue[float] = asyncio.Queue()`：构造调用本身只
            // 推出 Queue[unknown]，把标注的目标类型交给 lower_asyncio。
            // `s: set[str] = set()` / `d: dict[str, int] = dict()`：空构造
            // 调用自己推不出元素类型，把标注挂给 lower_builtin_container。
            // （容器的字面量形态已由下面的 typed_literal 处理。）
            if (want && a.value->kind == ExprKind::Call &&
                (want->kind == TyKind::Set || want->kind == TyKind::Dict ||
                 want->kind == TyKind::List)) {
                auto& call0 = static_cast<Call&>(*a.value);
                bool bare = call0.func->kind == ExprKind::Name;
                if (bare) {
                    const std::string& cn = static_cast<Name&>(*call0.func).id;
                    bool same = (want->kind == TyKind::Set &&
                                 (cn == "set" || cn == "frozenset")) ||
                                (want->kind == TyKind::Dict && cn == "dict") ||
                                (want->kind == TyKind::List && cn == "list");
                    if (same && call0.args.empty()) pending_ctor_ty_ = want;
                }
            }
            if (want && want->kind == TyKind::AsyncQueue &&
                a.value->kind == ExprKind::Call) {
                auto& call = static_cast<Call&>(*a.value);
                bool is_queue = false;
                if (call.func->kind == ExprKind::Name) {
                    auto it = mod_state_.native_aliases_.find(static_cast<Name&>(*call.func).id);
                    is_queue = it != mod_state_.native_aliases_.end() &&
                               it->second.module == "asyncio" &&
                               it->second.member == "Queue";
                } else if (call.func->kind == ExprKind::Attribute) {
                    auto& at = static_cast<Attribute&>(*call.func);
                    is_queue = at.value->kind == ExprKind::Name &&
                               static_cast<Name&>(*at.value).id == "asyncio" &&
                               at.attr == "Queue";
                }
                if (is_queue) pending_queue_ty_ = want;
            }
            mark_comp(a.value.get());
            if (typed_literal && a.value->kind == ExprKind::List)
                v = lower_list_like(static_cast<ListExpr&>(*a.value).elts, want, false);
            else if (typed_literal && a.value->kind == ExprKind::Tuple)
                v = lower_list_like(static_cast<TupleExpr&>(*a.value).elts, want, true);
            // `d: dict[str, int] = {}`：空字面量自己推不出 key 类型，
            // 必须按标注构造，否则运行时 key_kind 是「按机器字比较」，
            // 动态 str key 查不回来。set 同理（元素可能要补转换）。
            else if (typed_literal && a.value->kind == ExprKind::Dict)
                v = lower_dict(static_cast<DictExpr&>(*a.value), want);
            else if (typed_literal && a.value->kind == ExprKind::Set)
                v = lower_set(static_cast<SetExpr&>(*a.value), want);
            else
                v = expr(*a.value);
            pending_queue_ty_ = nullptr;
            pending_ctor_ty_ = nullptr;
            gen_state_.comp_ctx_node_ = nullptr;
            // RHS 静态类型是 unknown 时按**源类型**走转换：标注 float 的
            // 目标要把 unknown 域里的 CPYFLOAT 盒解出来（unknown → float 的
            // 约定就是盒，见 convert_to / 247_unknown_float_tag）。把标注类型
            // 当源类型传给 assign_to 会跳过解盒，直接把盒指针存进 float 槽
            // —— 打印出来是 5e-310 这类位模式垃圾（A1 同族）。
            TypePtr asty = (vt && vt->kind == TyKind::Unknown)
                               ? vt
                               : (want && want->kind != TyKind::Big ? want : vt);
            assign_to(*a.target, v, asty);
            break;
        }
        case StmtKind::Return: {
            auto& r = static_cast<Return&>(s);
            if (st_->is_generator) {
                mark_comp(r.value.get());
                VReg v = r.value ? expr(*r.value) : kNoReg;
                gen_state_.comp_ctx_node_ = nullptr;
                if (!st_->is_async_generator && (st_->is_coroutine || !st_->cleanups.empty())) {
                    // 协程的返回值要送到 await 处（或 asyncio.run）。
                    if (v != kNoReg && st_->async_result)
                        v = coerce(v, vreg_ty(v), st_->async_result);
                    // 清理可能挂起，也可能释放返回值的属主（except as e: return e）。
                    // 帧槽先接管，交给 await 或 yield from 时再由 gen_finish 取走。
                    int ret_slot = -1;
                    TypePtr rty = v != kNoReg ? vreg_ty(v) : nullptr;
                    if (v != kNoReg) {
                        ret_slot = new_temp_slot(rty);
                        store_slot(ret_slot, v);
                    }
                    emit_cleanup_exits(0);
                    if (ret_slot >= 0) v = load_slot(ret_slot, rty);
                    gen_finish(v, rty);
                    break;
                }
                // 生成器的 return 值由外层 `yield from` 取走（CPython 语义）；
                // 异步生成器没有消费者，返回值丢弃。
                emit_cleanup_exits(0);
                if (!st_->is_async_generator && v != kNoReg)
                    gen_finish(v, vreg_ty(v));
                else
                    gen_finish();
                break;
            }
            // 0.908（C1）：float 返回函数里 `return f(...)`（f 签名未知）直接要 double。
            if (r.value && st_->fn->ret && strip_optional(st_->fn->ret) &&
                strip_optional(st_->fn->ret)->kind == TyKind::Float &&
                r.value->kind == ExprKind::Call) {
                TypePtr rt = tc_.type_of(r.value.get());
                if (!rt || rt->kind == TyKind::Unknown) {
                    want_f64_ret_ = true;
                }
            }
            VReg v = r.value ? expr(*r.value) : kNoReg;
            want_f64_ret_ = false;
            // `def f() -> float: return 1` 要在返回处转成 double
            if (v != kNoReg && st_->fn->ret) v = coerce(v, vreg_ty(v), st_->fn->ret);
            // **先接管返回值，再跑清理。**
            //
            // 清理（emit_cleanup_exits / rc_cleanup）会把临时栈上方的值全部
            // 释放 —— 而 return 值本身常常就是其中之一：
            //     def f(s: str) -> str:
            //         try: return s + "!"
            //         except ValueError: return "x"
            // `s + "!"` 是新堆值且在临时栈上，先清理再 take，取到的是已经
            // 释放的对象：caller 一 dec 就 panic "refcount decrement on a
            // freed object"（try 里 return 任何拼接/调用结果都会踩）。
            // 借用值同理：清理可能释放它的属主，先 inc 才是安全的。
            TypePtr rt = v != kNoReg ? vreg_ty(v) : nullptr;
            v = own_return_value(v, rt);
            emit_cleanup_exits(0);
            emit_return(v, rt, v != kNoReg);
            break;
        }
        case StmtKind::Break: {
            if (st_->loops.empty()) {
                unsupported(s, "'break'");
                break;
            }
            emit_cleanup_exits(st_->loop_cleanup_depth.back());
            Inst in;
            in.op = IrOp::Jump;
            in.target = st_->loops.back().first;
            emit(std::move(in));
            break;
        }
        case StmtKind::Continue: {
            if (st_->loops.empty()) {
                unsupported(s, "'continue'");
                break;
            }
            emit_cleanup_exits(st_->loop_cleanup_depth.back());
            Inst in;
            in.op = IrOp::Jump;
            in.target = st_->loops.back().second;
            emit(std::move(in));
            break;
        }
        case StmtKind::Pass:
            break;
        case StmtKind::If: lower_if(static_cast<If&>(s)); break;
        case StmtKind::While: lower_while(static_cast<While&>(s)); break;
        case StmtKind::For: lower_for(static_cast<For&>(s)); break;
        case StmtKind::FunctionDef: lower_funcdef(static_cast<FunctionDef&>(s)); break;
        case StmtKind::Assert: lower_assert(static_cast<Assert&>(s)); break;
        case StmtKind::Try: lower_try(static_cast<Try&>(s)); break;
        case StmtKind::Delete: lower_delete(static_cast<Delete&>(s)); break;
        case StmtKind::Match: lower_match(static_cast<Match&>(s)); break;
        case StmtKind::Raise: lower_raise(static_cast<Raise&>(s)); break;
        case StmtKind::With: lower_with(static_cast<With&>(s)); break;
        case StmtKind::ClassDef: class_lower_.lower_classdef(static_cast<ClassDef&>(s)); break;
        case StmtKind::StructDef: break;  // 纯编译期声明，不生成代码
        case StmtKind::Import: lower_import(static_cast<Import&>(s)); break;
        case StmtKind::CImport:
        // cimport 只在编译期生效，不产生运行时对象。
        break;
    case StmtKind::ImportFrom: lower_import_from(static_cast<ImportFrom&>(s)); break;
        case StmtKind::Global: {
            for (auto& n : static_cast<Global&>(s).names) st_->globals_decl.insert(n);
            break;
        }
        case StmtKind::Nonlocal: break;  // 名字解析已经由 cell/env 接管
    }
    if (st_->rc_pushes != pushes_before) {
        if (!terminated()) {
            if (st_->is_generator) cleanup_gen_mark();
            else rc_cleanup(stmt_mark);
        }
    } else if (!st_->is_generator) {
        if (!terminated() && !cur().insts.empty()) {
            const Inst& last = cur().insts.back();
            if (last.op == IrOp::CallRt && static_cast<RtFn>(last.imm) == RtFn::RcCleanup &&
                last.args.size() == 1 && last.args[0] == stmt_mark)
                cur().insts.pop_back();
        }
        erase_mark(mark_block, mark_pos, stmt_mark);
    }
}

void Lowerer::lower_if(If& f) {
    int end = new_block("if.end");

    for (size_t i = 0; i < f.branches.size(); ++i) {
        auto& br = f.branches[i];
        VReg c = expr(*br.cond);
        c = truth_bool(c, tc_.type_of(br.cond.get()));
        int then_b = new_block("if.then");
        int next_b;
        if (i + 1 < f.branches.size())
            next_b = new_block("if.next");
        else
            next_b = f.orelse.empty() ? end : new_block("if.else");

        Inst j;
        j.op = IrOp::Branch;
        j.a = c;
        j.target = then_b;
        j.target2 = next_b;
        emit(std::move(j));

        switch_to(then_b);
        stmts(br.body);
        if (!terminated()) {
            Inst jj;
            jj.op = IrOp::Jump;
            jj.target = end;
            emit(std::move(jj));
        }
        switch_to(next_b);
    }

    if (!f.orelse.empty()) {
        stmts(f.orelse);
        if (!terminated()) {
            Inst jj;
            jj.op = IrOp::Jump;
            jj.target = end;
            emit(std::move(jj));
        }
    }
    switch_to(end);
}

namespace {

// append 填充惯用法开关（默认开；PYADAMAS_APPEND_FILL=0 时降级器不识别，
// 生成码与基线逐字节一致）。
bool append_fill_enabled() {
    static const bool on = [] {
        const char* v = std::getenv("PYADAMAS_APPEND_FILL");
        return !(v != nullptr && v[0] == '0' && v[1] == '\0');
    }();
    return on;
}

// 堆元素泛化开关（R12，默认开；PYADAMAS_APPEND_FILL_HEAP=0 时判据退回 R11 的
// 非堆标量/全 float 范围，生成码与 R11 逐字节一致）。
bool append_fill_heap_enabled() {
    static const bool on = [] {
        const char* v = std::getenv("PYADAMAS_APPEND_FILL_HEAP");
        return !(v != nullptr && v[0] == '0' && v[1] == '\0');
    }();
    return on;
}

// 堆元素的填充值必须「不分配新对象」：常量字面量（str/bytes/big 是模块内
// 永生对象）与名字加载（借用已有对象）都满足 —— 逐轮 append 写入的就是同一个
// 对象，批量填充 n 个副本与逐轮求值在对象身份上完全等价。
// 反例：`l.append(a + b)`（str 拼接）每轮新建对象，批量化会把 n 个元素变成
// 同一对象（`l[0] is l[1]` 从 False 变 True），因此不匹配。
bool fill_heap_value_noalloc(const Expr& e) {
    return e.kind == ExprKind::Constant || e.kind == ExprKind::Name;
}

// 纯表达式白名单：常量 / 名字 / 一元 / 二元 / 比较 / 布尔运算的递归组合。
// 这些东西不含调用、属性读、yield/await，每轮求值结果只取决于名字，而循环
// 体除了循环变量之外不改任何名字 —— 所以「只求值一次」与逐轮求值等价。
bool fill_pure_expr(const Expr& e) {
    switch (e.kind) {
        case ExprKind::Constant:
        case ExprKind::Name:
            return true;
        case ExprKind::UnaryOp:
            return fill_pure_expr(*static_cast<const UnaryOp&>(e).operand);
        case ExprKind::BinOp: {
            const auto& b = static_cast<const BinOp&>(e);
            return fill_pure_expr(*b.left) && fill_pure_expr(*b.right);
        }
        case ExprKind::Compare: {
            const auto& c = static_cast<const Compare&>(e);
            if (!fill_pure_expr(*c.left)) return false;
            for (const auto& r : c.comparators)
                if (!fill_pure_expr(*r)) return false;
            return true;
        }
        case ExprKind::BoolOp: {
            const auto& b = static_cast<const BoolOp&>(e);
            for (const auto& v : b.values)
                if (!fill_pure_expr(*v)) return false;
            return true;
        }
        default:
            return false;
    }
}

// e 是否引用名字 name。保守：白名单之外的节点一律当作引用（调用方因此拒绝）。
bool fill_refs_name(const Expr& e, const std::string& name) {
    switch (e.kind) {
        case ExprKind::Constant:
            return false;
        case ExprKind::Name:
            return static_cast<const Name&>(e).id == name;
        case ExprKind::UnaryOp:
            return fill_refs_name(*static_cast<const UnaryOp&>(e).operand, name);
        case ExprKind::BinOp: {
            const auto& b = static_cast<const BinOp&>(e);
            return fill_refs_name(*b.left, name) || fill_refs_name(*b.right, name);
        }
        case ExprKind::Compare: {
            const auto& c = static_cast<const Compare&>(e);
            if (fill_refs_name(*c.left, name)) return true;
            for (const auto& r : c.comparators)
                if (fill_refs_name(*r, name)) return true;
            return false;
        }
        case ExprKind::BoolOp: {
            const auto& b = static_cast<const BoolOp&>(e);
            for (const auto& v : b.values)
                if (fill_refs_name(*v, name)) return true;
            return false;
        }
        default:
            return true;
    }
}

// 匹配循环体里的自增语句 i = i + 1 / i = 1 + i / i += 1，返回变量名；
// 不匹配返回空串。只认整型常量 1（其它步长的 trip count 不同）。
std::string fill_inc_name(const Stmt& s) {
    auto is_one = [](const Expr* e) {
        auto c = as_const(e);
        return c && c->ty && c->ty->kind == TyKind::Int && c->i == 1;
    };
    if (s.kind == StmtKind::Assign) {
        const auto& a = static_cast<const Assign&>(s);
        if (a.targets.size() != 1 || !a.targets[0] || a.targets[0]->kind != ExprKind::Name)
            return {};
        if (!a.value || a.value->kind != ExprKind::BinOp) return {};
        const auto& b = static_cast<const BinOp&>(*a.value);
        if (b.op != Tok::PLUS || !b.left || !b.right) return {};
        const auto& n = static_cast<const Name&>(*a.targets[0]);
        if (b.left->kind == ExprKind::Name && static_cast<const Name&>(*b.left).id == n.id &&
            is_one(b.right.get()))
            return n.id;
        if (b.right->kind == ExprKind::Name && static_cast<const Name&>(*b.right).id == n.id &&
            is_one(b.left.get()))
            return n.id;
        return {};
    }
    if (s.kind == StmtKind::AugAssign) {
        const auto& a = static_cast<const AugAssign&>(s);
        if (!a.target || a.target->kind != ExprKind::Name) return {};
        if (a.op != Tok::PLUSEQUAL) return {};
        if (!is_one(a.value.get())) return {};
        return static_cast<const Name&>(*a.target).id;
    }
    return {};
}

}  // namespace

// ── append 填充惯用法（R11）──────────────────────────────────────
//
// 形态（while 循环体恰好两条语句，顺序任意）：
//
//     while i < N:                 # i 是静态 int 循环变量，N 是不含 i 的纯表达式
//         xs.append(v)             # xs 静态 list[T]，v 是纯且不含 i 的表达式
//         i = i + 1                # 或 i += 1 / i = 1 + i
//
// 条件 i < N + 每轮 i += 1 ⇒ 迭代次数恰好 n = N - i0（i0 是进入循环时的
// i），结束时 i == N。于是整个循环可以换成一次 pa_list_fill：容量一次到位、
// 批量写元素、len 一次更新（sieve 的 flags.append(1) 循环 14 条/轮 →
// 一次调用 + AVX2 批量写）。
//
// 安全护栏（全部先于任何 IR 发射，失败不留痕迹）：
//   1. 循环体只有「一条 append + 一条 i 自增」⇒ 两次容量检查之间没有代码
//      能改 xs 的长度/容量，n 的算式成立；
//   2. append 的值与终止边界 N 是纯表达式（常量/名字/一元/二元/比较/布尔
//      的递归组合）且不引用 i ⇒ 每轮求值结果相同，可以只求值一次；调用、
//      属性读（property 可能跑用户代码）、推导式等一律不算纯；
//   3. 静态元素类型非堆（int/bool/None/定宽整数）或全 float（R11），或确定
//      是堆对象且填充值不分配对象（R12：list[str]/对象列表，堆元素逐元素
//      rc_inc 由运行时批量完成，len 最后发布保证 GC 看不到中间态）；
//   4. 当前不在 try/with/finally 里（cleanups 空）：批量版赶上 OOM 时
//      「已填部分」与逐元素版的进度不同，这种差异只在异常展开路径上可见，
//      与既有切片拷贝惯用法（lower_copy_range_idiom）同一口径；
//   5. i 不是 cell/env/推导式槽（这些名字在异常时对外层可见）；
//   6. i 与 N 的静态类型都是 int（float/unknown/定宽整数的回绕/转换语义
//      不同，且 trip count 算式不成立）。
//
// 溢出边界：n = N - i0 在 IR 里是有符号回绕减法。真值超出 int64 时
// （i0 < 0 且 N - i0 > INT64_MAX）回绕成负数 → 走慢路径 = 原循环的通用
// 降级（原循环此时会跑 2^63 级迭代）。n <= 0 的正常情形（i0 >= N）慢路径
// 一次也不迭代。
bool Lowerer::lower_append_fill_idiom(While& f) {
    if (!append_fill_enabled()) return false;
    if (!f.orelse.empty() || !f.cond) return false;
    if (f.cond->kind != ExprKind::Compare) return false;
    if (!st_->cleanups.empty()) return false;
    if (f.body.size() != 2) return false;

    // ── 结构匹配 ─────────────────────────────────────────────
    auto& cmp = static_cast<Compare&>(*f.cond);
    if (cmp.ops.size() != 1 || cmp.ops[0] != CmpOp::Lt) return false;
    if (cmp.comparators.size() != 1 || !cmp.left) return false;
    if (cmp.left->kind != ExprKind::Name) return false;
    const std::string loop_var = static_cast<Name&>(*cmp.left).id;
    Expr& bound = *cmp.comparators[0];

    const ExprStmt* app_stmt = nullptr;
    const Call* app = nullptr;
    std::string inc_name;
    for (const auto& sp : f.body) {
        if (!sp) return false;
        if (sp->kind == StmtKind::Expr) {
            const auto& es = static_cast<const ExprStmt&>(*sp);
            if (app != nullptr || !es.value || es.value->kind != ExprKind::Call) return false;
            app_stmt = &es;
            app = static_cast<const Call*>(es.value.get());
            continue;
        }
        if (!inc_name.empty()) return false;
        inc_name = fill_inc_name(*sp);
        if (inc_name.empty()) return false;
    }
    if (!app || app_stmt == nullptr || inc_name != loop_var) return false;
    if (!app->func || app->func->kind != ExprKind::Attribute) return false;
    auto& at = static_cast<Attribute&>(*app->func);
    if (at.attr != "append" || !at.value || at.value->kind != ExprKind::Name) return false;
    if (!app->keywords.empty() || app->args.size() != 1 || !app->args[0]) return false;
    auto& recv = static_cast<Name&>(*at.value);
    if (recv.id == loop_var) return false;
    Expr& value = *app->args[0];

    // ── 类型与语义护栏 ───────────────────────────────────────
    TypePtr ity = tc_.type_of(cmp.left.get());
    TypePtr bty = tc_.type_of(&bound);
    if (!ity || ity->kind != TyKind::Int) return false;
    if (!bty || bty->kind != TyKind::Int) return false;
    TypePtr lt = tc_.type_of(at.value.get());
    if (!lt || lt->kind != TyKind::List || lt->sub.empty() || !lt->sub[0]) return false;
    TypePtr et = lt->sub[0];
    const int heap = write_kind(et);  // 与 append 的 heap 实参同口径（4 = float）
    if (heap == 1) {
        // R12：堆元素泛化（list[str] / 对象列表 / list[bytes]…）。额外护栏：
        //  ① Optional/None 元素拒绝：逐元素 append 时 None（0 字）会经
        //     pa_list_prep 把容器降级成 kind2，批量快路径不复制这条降级；
        //  ② 值的静态种类必须确定是堆且与容器静态种类一致（unknown 值在
        //     逐元素路径要过 prep，批量路径没有）；
        //  ③ 值表达式不分配对象（常量/名字）：批量填充写入同一个对象 n 次，
        //     与逐轮 append 同一对象的身份语义一致；每轮新建对象的表达式
        //     （如 str 拼接）会把 n 个元素变成同一对象，必须拒绝。
        if (!append_fill_heap_enabled()) return false;
        if (et->kind == TyKind::Optional || et->kind == TyKind::None) return false;
        TypePtr vty = tc_.type_of(&value);
        if (!vty || vty->kind == TyKind::Optional || vty->kind == TyKind::Unknown) return false;
        if (write_kind(vty) != 1 || list_kind(lt) != 1) return false;
        if (!fill_heap_value_noalloc(value)) return false;
    } else if (heap != 0 && heap != 4) {
        return false;
    }
    if (!fill_pure_expr(bound) || fill_refs_name(bound, loop_var)) return false;
    if (!fill_pure_expr(value) || fill_refs_name(value, loop_var)) return false;
    if (is_cell(loop_var) || is_env(loop_var) || comp_slot(loop_var) >= 0) return false;

    // ── 发射 ─────────────────────────────────────────────────
    cur_line_ = f.line;
    // 求值顺序与首轮一致：cond 里的 i / N，然后体的接收者 / 值。i0/N 必须
    // 在快慢路径之外求值（零迭代时也不能碰体的名字 —— 原循环不会求值它们，
    // 未定义名字在零迭代下不能变成 NameError）。
    VReg i0 = expr(*cmp.left);
    VReg nv = expr(bound);
    Inst sub;
    sub.op = IrOp::Bin;
    sub.bop = BinKind::Sub;
    sub.a = nv;
    sub.b = i0;
    VReg n = def(t_int(), std::move(sub));
    Inst c;
    c.op = IrOp::Cmp;
    c.cop = CmpKind::Gt;
    c.a = n;
    c.b = const_int(0);
    VReg cc = def(t_bool(), std::move(c));

    const int fast = new_block("fill.fast");
    const int slow = new_block("fill.slow");
    const int end = new_block("fill.end");
    Inst br;
    br.op = IrOp::Branch;
    br.a = cc;
    br.target = fast;
    br.target2 = slow;
    emit(std::move(br));

    switch_to(fast);
    cur_line_ = app_stmt->line;
    VReg lv = expr(*at.value);
    VReg vv = expr(value);
    vv = coerce(vv, tc_.type_of(&value), et);
    ++side_effect_seq_;  // 列表长度改变（与通用 append 调用的记账一致）
    call_void(RtFn::ListFill, {lv, vv, n, const_int(heap)});
    assign_to(*cmp.left, nv, ity);  // 循环正常结束：i == N
    Inst jf;
    jf.op = IrOp::Jump;
    jf.target = end;
    emit(std::move(jf));

    // 慢路径：n <= 0 时原循环一次也不迭代（通用降级会直接跳过）；唯一会
    // 真正跑起来的是减法溢出（i0 < 0 且 N - i0 超 int64）—— 按原循环的
    // 通用降级执行，语义与基线一致。
    switch_to(slow);
    const int scond = new_block("fill.cond");
    const int sbody = new_block("fill.body");
    Inst js;
    js.op = IrOp::Jump;
    js.target = scond;
    emit(std::move(js));
    switch_to(scond);
    cur_line_ = f.line;
    VReg c2 = expr(*f.cond);
    c2 = truth_bool(c2, tc_.type_of(f.cond.get()));
    Inst br2;
    br2.op = IrOp::Branch;
    br2.a = c2;
    br2.target = sbody;
    br2.target2 = end;
    emit(std::move(br2));
    switch_to(sbody);
    stmts(f.body);
    if (!terminated()) {
        Inst jb;
        jb.op = IrOp::Jump;
        jb.target = scond;
        emit(std::move(jb));
    }
    switch_to(end);
    return true;
}

namespace {

// R54：`while xs[K] <cmp> C: x = xs[K]`（K 整型常量）—— 条件块算出的下标读
// 值被循环体第一条语句原样重读，复用它省一次 bounds 检查 + 装载。判据：
// 两边都是「同一 Name 的同一整型常量下标」，元素静态类型 int/bool
// （非堆值，无 RC 生命周期问题）。
bool same_simple_elem_read(const Expr& a, const Expr& b) {
    if (a.kind != ExprKind::Subscript || b.kind != ExprKind::Subscript) return false;
    const auto& sa = static_cast<const Subscript&>(a);
    const auto& sb = static_cast<const Subscript&>(b);
    if (!sa.value || !sb.value || !sa.slice || !sb.slice) return false;
    if (sa.value->kind != ExprKind::Name || sb.value->kind != ExprKind::Name) return false;
    if (static_cast<const Name&>(*sa.value).id != static_cast<const Name&>(*sb.value).id)
        return false;
    auto ca = as_const(sa.slice.get());
    auto cb = as_const(sb.slice.get());
    if (!ca || !cb || !ca->ty || !cb->ty) return false;
    if (ca->ty->kind != TyKind::Int || cb->ty->kind != TyKind::Int) return false;
    return ca->i == cb->i;
}

// while 形态切片拷贝惯用法开关（默认开；PYADAMAS_COPY_RANGE_WHILE=0 时降级器
// 不识别，生成码与基线逐字节一致）。
bool copy_range_while_enabled() {
    static const bool on = [] {
        const char* v = std::getenv("PYADAMAS_COPY_RANGE_WHILE");
        return !(v != nullptr && v[0] == '0' && v[1] == '\0');
    }();
    return on;
}

// R54：`dst = []` prologue + copy_range 的运行时复用融合开关（默认开；
// PYADAMAS_FRESH_SLICE=0 时不融合，IR/asm 回到只发 copy_range 的 R32 形态）。
bool fresh_slice_enabled() {
    static const bool on = [] {
        const char* v = std::getenv("PYADAMAS_FRESH_SLICE");
        return !(v != nullptr && v[0] == '0' && v[1] == '\0');
    }();
    return on;
}

// `dst = []` 的 prologue 在 IR 里的形状（assign_to 的 owned list 槽赋值）：
//   %m  = list.new{}        ; MakeList，空 args（空表字面量）
//   rc_temp(%m) / rc_temp_take(%m)   ; 所有权簿记的成对调用（净零，可一并删）
//   %o  = load.slot dst
//   store.slot dst, %m
//   rc_dec(%o)
struct FreshPrologue {
    size_t mk = size_t(-1), st = size_t(-1), dec = size_t(-1);
};

// 在当前块（ins）里找 dst 槽**最后一次**写入是否是上面这个 prologue。
// fail-closed：形状有任何一处不符、%m/%o 除本 prologue 外还有消费、
// prologue 之后本块里再读写 dst 槽，都返回 false。
bool find_fresh_list_prologue(const IRFunction& fn, const std::vector<Inst>& ins,
                              int slot, FreshPrologue& out) {
    size_t st = size_t(-1);
    for (size_t i = ins.size(); i-- > 0;)
        if (ins[i].op == IrOp::StoreSlot && ins[i].idx.value == slot) {
            st = i;
            break;
        }
    if (st == size_t(-1) || st < 1 || st + 1 >= ins.size()) return false;
    const Inst& ld = ins[st - 1];
    const Inst& dec = ins[st + 1];
    if (ld.op != IrOp::LoadSlot || ld.idx.value != slot || ld.dst == kNoReg) return false;
    // 从 LoadSlot 往前是「%m = list.new{}」+ 若干 rc_temp/rc_temp_take 簿记对。
    size_t mk_pos = size_t(-1);
    for (size_t k = st - 1; k-- > 0;) {
        const Inst& q = ins[k];
        if (q.op == IrOp::CallRt) {
            const RtFn f = static_cast<RtFn>(q.imm);
            if ((f == RtFn::RcTemp || f == RtFn::RcTempTake) && q.args.size() == 1) continue;
        }
        if (q.op == IrOp::MakeList && q.args.empty() && q.dst != kNoReg) mk_pos = k;
        break;
    }
    if (mk_pos == size_t(-1)) return false;
    const Inst& mk = ins[mk_pos];
    for (size_t k = mk_pos + 1; k < st - 1; ++k) {
        const Inst& q = ins[k];
        if (q.op != IrOp::CallRt || q.args.size() != 1 || q.args[0] != mk.dst) return false;
        const RtFn f = static_cast<RtFn>(q.imm);
        if (f != RtFn::RcTemp && f != RtFn::RcTempTake) return false;
    }
    if (ins[st].a != mk.dst) return false;
    if (dec.op != IrOp::CallRt || static_cast<RtFn>(dec.imm) != RtFn::RcDec ||
        dec.args.size() != 1 || dec.args[0] != ld.dst)
        return false;
    // prologue 之后到当前块尾不能再有 dst 槽的读写（中间只允许 i = 0 这类
    // 无关语句；有任何一项说明旧表在这个窗口里被观察过，不能就地复用）。
    for (size_t i = st + 2; i < ins.size(); ++i)
        if ((ins[i].op == IrOp::LoadSlot || ins[i].op == IrOp::StoreSlot) &&
            ins[i].idx.value == slot)
            return false;
    // %m / %o 的消费各恰好一次（store / dec）：删除 prologue 后不留悬空 vreg。
    auto uses_of = [&](VReg v, bool skip_book) {
        int n = 0;
        for (const auto& bb : fn.blocks)
            for (const auto& in : bb.insts) {
                if (skip_book && in.op == IrOp::CallRt) {
                    const RtFn f = static_cast<RtFn>(in.imm);
                    if (f == RtFn::RcTemp || f == RtFn::RcTempTake) continue;
                }
                if (in.a == v) ++n;
                if (in.b == v) ++n;
                if (in.c == v) ++n;
                for (VReg r : in.args)
                    if (r == v) ++n;
            }
        return n;
    };
    if (uses_of(mk.dst, true) != 1 || uses_of(ld.dst, true) != 1) return false;
    out.mk = mk_pos;
    out.st = st;
    out.dec = st + 1;
    return true;
}

}  // namespace

// ── while 形态切片拷贝惯用法（R32）─────────────────────────────────
//
// 形态（与 lower_copy_range_idiom 的 for 形态同义，只是把 range 迭代写成 while）：
//
//     while i < N:                 # i 是静态 int 局部变量，N 是不含 i 的纯表达式
//         dst.append(src[i])       # dst/src 静态 list[T]，两侧元素类型相同
//         i = i + 1                # 或 i += 1 / i = 1 + i（循环体恰好两条语句）
//
// 语义上是 dst.extend(src[i0:N])：迭代次数恰好 max(0, N - i0)，正常结束时
// i == N。逐元素 append 循环 → 一次 pa_list_copy_range（快路径一次扩容 +
// memcpy + 批量 retain；慢路径逐元素 pa_list_get + prep + append，异常行为
// 与原循环逐位一致）。fannkuch 每轮排列的 temp 拷贝是这种形态：省掉每轮的
// 长度检查/容量检查/元素逐个 append 的分支。
//
// 安全护栏（全部先于任何 IR 发射，失败不留痕迹）：
//   1. 循环体只有「一条 append + 一条 i 自增」，且 append 在前（值引用 i，
//      先自增再 append 的语义不同，必须拒绝），条件恰好 i < N；N 是纯表达式
//      且不引用 i（每轮求值结果相同；i 每轮 +1 ⇒ 迭代次数恰为 max(0, N-i0)）；
//   2. i 是普通局部槽（不是 global / cell / env / 推导式槽）。批量版只在正常
//      结束时把 i 置为 N；中途异常时 i 的中间进度与原循环不同，这种分叉不
//      可观测需要这些前提（与 for 形态同一口径）；
//   3. 下标必须恰好是 src[i]；dst/src 静态元素类型相同（同一种机器表示、append
//      无需元素级转换 —— int→float 这类跨类型转换必须拒绝，否则批量版会按源
//      种类直接 memcpy/写元素）；
//   4. 元素类型不是 unknown / Optional / None（unknown 写入要过 prep 定型、
//      None 会让容器降级种类，批量快路径不复制这些运行时行为；这些形态退回
//      原循环，宁可少优化）；
//   5. 当前不在 try/with/finally 里（cleanups 空）。
bool lower_copy_range_while_idiom(Lowerer& L, While& f) {
    if (!copy_range_while_enabled()) return false;
    if (!f.orelse.empty() || !f.cond) return false;
    if (f.cond->kind != ExprKind::Compare) return false;
    if (!L.st_->cleanups.empty()) return false;
    if (f.body.size() != 2) return false;

    // ── 结构匹配：条件 i < N ───────────────────────────────────
    auto& cmp = static_cast<Compare&>(*f.cond);
    if (cmp.ops.size() != 1 || cmp.ops[0] != CmpOp::Lt) return false;
    if (cmp.comparators.size() != 1 || !cmp.left) return false;
    if (cmp.left->kind != ExprKind::Name) return false;
    const std::string loop_var = static_cast<Name&>(*cmp.left).id;
    Expr& bound = *cmp.comparators[0];

    // ── 结构匹配：体 = dst.append(src[i]) 然后 i 自增（顺序固定）────────────
    // 顺序必须固定：值里引用了循环变量 i，先自增再 append 的语义是
    // 「追加 src[i+1]」，与批量版「复制 [i0,N)」不同，必须拒绝。
    if (!f.body[0] || f.body[0]->kind != StmtKind::Expr) return false;
    const auto& app_es = static_cast<const ExprStmt&>(*f.body[0]);
    if (!app_es.value || app_es.value->kind != ExprKind::Call) return false;
    const ExprStmt* app_stmt = &app_es;
    const Call* app = static_cast<const Call*>(app_es.value.get());
    if (!f.body[1]) return false;
    if (fill_inc_name(*f.body[1]) != loop_var) return false;
    if (!app->func || app->func->kind != ExprKind::Attribute) return false;
    auto& at = static_cast<Attribute&>(*app->func);
    if (at.attr != "append" || !at.value || at.value->kind != ExprKind::Name) return false;
    if (!app->keywords.empty() || app->args.size() != 1 || !app->args[0]) return false;
    auto& recv = static_cast<Name&>(*at.value);
    if (recv.id == loop_var) return false;
    Expr& value = *app->args[0];
    if (value.kind != ExprKind::Subscript) return false;
    auto& sub = static_cast<Subscript&>(value);
    if (!sub.value || sub.value->kind != ExprKind::Name) return false;
    if (!sub.slice || sub.slice->kind != ExprKind::Name) return false;
    auto& src = static_cast<Name&>(*sub.value);
    if (static_cast<Name&>(*sub.slice).id != loop_var) return false;
    if (src.id == loop_var) return false;

    // ── 类型护栏 ─────────────────────────────────────────────
    TypePtr ity = L.tc_.type_of(cmp.left.get());
    TypePtr bty = L.tc_.type_of(&bound);
    if (!ity || ity->kind != TyKind::Int) return false;
    if (!bty || bty->kind != TyKind::Int) return false;
    TypePtr lt = L.tc_.type_of(at.value.get());   // dst
    TypePtr st = L.tc_.type_of(sub.value.get());  // src
    if (!lt || lt->kind != TyKind::List || lt->sub.empty() || !lt->sub[0]) return false;
    if (!st || st->kind != TyKind::List || st->sub.empty() || !st->sub[0]) return false;
    TypePtr et = st->sub[0];
    TypePtr dt = lt->sub[0];
    if (et->kind == TyKind::Unknown || dt->kind == TyKind::Unknown) return false;
    if (et->kind == TyKind::Optional || dt->kind == TyKind::Optional) return false;
    if (et->kind == TyKind::None || dt->kind == TyKind::None) return false;
    if (et->kind != dt->kind) return false;
    if (!fill_pure_expr(bound) || fill_refs_name(bound, loop_var)) return false;
    if (L.st_->globals_decl.count(loop_var) || !L.is_local(loop_var)) return false;
    if (L.is_cell(loop_var) || L.is_env(loop_var) || L.comp_slot(loop_var) >= 0) return false;

    // ── R54：与同块紧邻的 `dst = []` prologue 融合（可选，fail-closed）──
    //
    // 形态：外层循环里每轮 `dst = []` 后紧跟本惯用法（fannkuch 的 temp）。
    // 每轮的 list.new + copy_range + rc_dec 三次运行时调用合成一次调用：
    // 旧表唯一持有（rc==1）时直接复用它的 data 缓冲做 memcpy，否则走原分配
    // 路径。判据全部静态（同块相邻 prologue + 在循环里），运行期由
    // pa_list_slice_reuse_do 一次调用兜底判定 + 拷贝（R55：R54 的两入口合并）。
    bool fused = false;
    FreshPrologue fp;
    if (fresh_slice_enabled() && !L.st_->loops.empty() && !L.st_->is_generator &&
        recv.id != src.id) {
        auto it = L.st_->slots.find(recv.id);
        if (it != L.st_->slots.end()) {
            const int slot = it->second;
            const size_t si = static_cast<size_t>(slot);
            if (L.is_local(recv.id) && !L.is_cell(recv.id) && !L.is_env(recv.id) &&
                L.comp_slot(recv.id) < 0 && slot >= 0 &&
                si < L.st_->fn->slot_owned.size() && L.st_->fn->slot_owned[si] &&
                si < L.st_->fn->slot_ty.size() && L.st_->fn->slot_ty[si] &&
                L.st_->fn->slot_ty[si]->kind == TyKind::List &&
                find_fresh_list_prologue(*L.st_->fn, L.cur().insts, slot, fp)) {
                fused = true;
            }
        }
    }

    // ── 发射 ─────────────────────────────────────────────────
    // 求值顺序与原循环一致：先条件（i、N），零迭代时不得求值体的名字。
    L.cur_line_ = f.line;
    if (fused) {
        // 把 prologue 的四条指令整体搬到 alloc 块（顺序/所有权与基线逐位一致），
        // 当前块里删掉：旧表不再立即释放，交给复用调用处置。
        std::vector<Inst> prologue;
        prologue.reserve(4);
        {
            auto& ins = L.cur().insts;
            for (size_t k = fp.mk; k <= fp.dec; ++k) prologue.push_back(ins[k]);
            ins.erase(ins.begin() + static_cast<std::ptrdiff_t>(fp.mk),
                      ins.begin() + static_cast<std::ptrdiff_t>(fp.dec + 1));
        }
        VReg i0 = L.expr(*cmp.left);
        VReg nv = L.expr(bound);
        VReg sv = L.expr(*sub.value);
        VReg oldv = L.expr(*at.value);
        const int heap = L.write_kind(et);
        VReg heapv = L.const_int(heap);
        // R55：单次调用完成「判定 + 就地 memcpy」；返回旧表指针（非 0）表示
        // 已复用（此时改写的就是 oldv 本身），返回 0 表示走原分配块。
        VReg ok = L.call_runtime(RtFn::ListSliceReuseDo, t_bool(), {oldv, sv, i0, nv, heapv});
        const int reuse_blk = L.new_block("freshslice.reuse");
        const int alloc_blk = L.new_block("freshslice.alloc");
        const int fast = L.new_block("copyrange.fast");
        const int end = L.new_block("copyrange.end");
        Inst br;
        br.op = IrOp::Branch;
        br.a = ok;
        br.target = reuse_blk;
        br.target2 = alloc_blk;
        L.emit(std::move(br));
        // 复用路径：调用已就地 memcpy 进旧表（同一对象），而槽里本来指向的
        // 就是这张表 —— 没有任何写回动作（store 会白改一次并让旧表 vreg
        // 多活过调用；R55 实测那会让热 flip 循环多出寄存器溢出）。只写循环
        // 变量终值。
        L.switch_to(reuse_blk);
        L.cur_line_ = app_stmt->line;
        L.assign_to(*cmp.left, nv, ity);
        Inst jr;
        jr.op = IrOp::Jump;
        jr.target = end;
        L.emit(std::move(jr));
        // 分配路径：原 prologue（新空表 + 释放旧表）+ 原条件分支 + copy_range。
        // 注意 Lowerer::emit 会把 dst 清成 kNoReg（它服务无结果指令），带结果的
        // 指令必须走 def 重新分配 vreg，并把 prologue 内部对旧 vreg 的引用重映射。
        L.switch_to(alloc_blk);
        std::unordered_map<VReg, VReg> remap;
        for (auto& pi : prologue) {
            auto fix = [&](VReg& r) {
                auto it = remap.find(r);
                if (it != remap.end()) r = it->second;
            };
            fix(pi.a);
            fix(pi.b);
            fix(pi.c);
            for (auto& r : pi.args) fix(r);
            if (pi.dst != kNoReg) {
                const VReg old = pi.dst;
                const VReg nw = L.def(pi.ty, std::move(pi));
                remap[old] = nw;
            } else {
                L.emit(std::move(pi));
            }
        }
        Inst c;
        c.op = IrOp::Cmp;
        c.cop = CmpKind::Lt;
        c.a = i0;
        c.b = nv;
        VReg cc = L.def(t_bool(), std::move(c));
        Inst br2;
        br2.op = IrOp::Branch;
        br2.a = cc;
        br2.target = fast;
        br2.target2 = end;
        L.emit(std::move(br2));
        L.switch_to(fast);
        L.cur_line_ = app_stmt->line;
        VReg dv = L.expr(*at.value);
        VReg sv2 = L.expr(*sub.value);
        L.call_void(RtFn::ListCopyRange, {dv, sv2, i0, nv, heapv});
        L.assign_to(*cmp.left, nv, ity);
        Inst jf;
        jf.op = IrOp::Jump;
        jf.target = end;
        L.emit(std::move(jf));
        L.switch_to(end);
        return true;
    }
    VReg i0 = L.expr(*cmp.left);
    VReg nv = L.expr(bound);
    Inst c;
    c.op = IrOp::Cmp;
    c.cop = CmpKind::Lt;
    c.a = i0;
    c.b = nv;
    VReg cc = L.def(t_bool(), std::move(c));
    const int fast = L.new_block("copyrange.fast");
    const int end = L.new_block("copyrange.end");
    Inst br;
    br.op = IrOp::Branch;
    br.a = cc;
    br.target = fast;
    br.target2 = end;
    L.emit(std::move(br));

    L.switch_to(fast);
    L.cur_line_ = app_stmt->line;
    VReg dv = L.expr(*at.value);
    VReg sv = L.expr(*sub.value);
    const int heap = L.write_kind(et);  // 与 append 的 heap 实参同口径（4 = float）
    L.call_void(RtFn::ListCopyRange, {dv, sv, i0, nv, L.const_int(heap)});
    // 正常结束：i == N（N <= i0 的零迭代路径保持原值）。
    L.assign_to(*cmp.left, nv, ity);
    Inst jf;
    jf.op = IrOp::Jump;
    jf.target = end;
    L.emit(std::move(jf));
    L.switch_to(end);
    return true;
}

void Lowerer::lower_while(While& f) {
    // append 填充惯用法（R11）：while i < N: xs.append(v); i = i + 1
    // → 一次 pa_list_fill。匹配失败不留任何 IR，退回通用循环降级。
    if (lower_append_fill_idiom(f)) return;
    // while 形态切片拷贝惯用法（R32）：while i < N: dst.append(src[i]); i += 1
    // → 一次 pa_list_copy_range。匹配失败不留任何 IR，退回通用循环降级。
    if (lower_copy_range_while_idiom(*this, f)) return;
    int cond = new_block("while.cond");
    int body = new_block("while.body");
    int end = new_block("while.end");
    int orelse = f.orelse.empty() ? end : new_block("while.else");

    // 条件表达式每轮都会产生临时值；在 body 入口和退出路径清理到
    // 循环水位，长循环的 RSS 才不会随迭代数增长。条件不产生堆值时
    // 整条脚手架会被删掉。
    int loop_mark_block = -1;
    size_t loop_mark_pos = 0;
    VReg loop_mark = st_->is_generator ? kNoReg : rc_mark_at(loop_mark_block, loop_mark_pos);
    auto clean = [&]() {
        if (st_->is_generator) cleanup_gen_mark();
        else rc_cleanup(loop_mark);
    };

    Inst j;
    j.op = IrOp::Jump;
    j.target = cond;
    emit(std::move(j));

    switch_to(cond);
    size_t pushes_before_cond = st_->rc_pushes;
    // R54：条件 `xs[K] <cmp> C` 的下标读值若被循环体第一条语句原样重读，
    // 复用条件块算出的 vreg（fannkuch 的 `while temp[0] != 0: m = temp[0]`）。
    Compare* cond_cmp = nullptr;
    if (f.cond && f.cond->kind == ExprKind::Compare) {
        auto& cx = static_cast<Compare&>(*f.cond);
        if (cx.ops.size() == 1 && cx.comparators.size() == 1 && cx.left &&
            cx.comparators[0] &&
            (cx.ops[0] == CmpOp::Eq || cx.ops[0] == CmpOp::Ne) &&
            cx.left->kind == ExprKind::Subscript) {
            auto& ss = static_cast<Subscript&>(*cx.left);
            TypePtr et = tc_.type_of(cx.left.get());
            TypePtr rt = tc_.type_of(cx.comparators[0].get());
            if (et && (et->kind == TyKind::Int || et->kind == TyKind::Bool) && rt &&
                (rt->kind == TyKind::Int || rt->kind == TyKind::Bool) && ss.value &&
                ss.value->kind == ExprKind::Name && ss.slice && as_const(ss.slice.get()))
                cond_cmp = &cx;
        }
    }
    VReg cond_elem = kNoReg;
    VReg c;
    if (cond_cmp) {
        cond_elem = expr(*cond_cmp->left);
        VReg rv = expr(*cond_cmp->comparators[0]);
        c = lower_cmp_single(cond_elem, tc_.type_of(cond_cmp->left.get()), rv,
                             tc_.type_of(cond_cmp->comparators[0].get()),
                             cond_cmp->ops[0], cond_cmp->line, cond_cmp->col);
    } else {
        c = expr(*f.cond);
    }
    c = truth_bool(c, tc_.type_of(f.cond.get()));
    Inst br;
    br.op = IrOp::Branch;
    br.a = c;
    br.target = body;
    br.target2 = orelse;
    emit(std::move(br));

    switch_to(body);
    clean();
    st_->loops.push_back({end, cond});
    st_->loop_cleanup_depth.push_back(st_->cleanups.size());
    // 条件读值只对紧随其后的第一条语句有效；第一条语句落下后立即失效。
    if (cond_cmp && cond_elem != kNoReg && !f.body.empty() &&
        f.body[0]->kind == StmtKind::Assign) {
        st_->pending_cond_elem = cond_elem;
        st_->pending_cond_elem_ast = cond_cmp->left.get();
        stmt(*f.body[0]);
        st_->pending_cond_elem = kNoReg;
        st_->pending_cond_elem_ast = nullptr;
        for (size_t bi = 1; bi < f.body.size(); ++bi) stmt(*f.body[bi]);
    } else {
        stmts(f.body);
    }
    st_->loops.pop_back();
    st_->loop_cleanup_depth.pop_back();
    if (!terminated()) {
        Inst jj;
        jj.op = IrOp::Jump;
        jj.target = cond;
        emit(std::move(jj));
    }

    switch_to(orelse);
    clean();
    if (!f.orelse.empty()) {
        stmts(f.orelse);
        if (!terminated()) {
            Inst jj;
            jj.op = IrOp::Jump;
            jj.target = end;
            emit(std::move(jj));
        }
    }
    switch_to(end);
    // 循环内（条件或循环体）完全没有临时堆值时，把循环水位整条删掉。
    // 注意不能只看条件：`continue`/`break` 会跳过语句级清理，循环体里
    // 的临时值要靠循环水位兜底。
    if (!st_->is_generator && st_->rc_pushes == pushes_before_cond) {
        erase_cleanup(body, loop_mark);
        erase_cleanup(orelse, loop_mark);
        erase_cleanup(end, loop_mark);
        erase_mark(loop_mark_block, loop_mark_pos, loop_mark);
    }
}


}  // namespace pyadamas
