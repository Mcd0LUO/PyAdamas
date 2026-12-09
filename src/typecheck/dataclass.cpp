// typecheck/dataclass.cpp —— P4 块4（lang_gaps，0.346）：@dataclass 编译期展开
//
// 设计：docs/lang-gaps-landing.md §8 块4。类体字段收集完后（classdef_impl
// 里调用），按字段注解合成 __init__/__repr__/__eq__ 的 FunctionDef AST 注入
// ClassDef.body，之后的方法签名登记/槽分配/方法体检查/降级/跨模块接口编码
// 全部复用既有机制——不是运行期反射。
//
// v1 范围（保守）：单类（无基类）、字面量默认值、标量/str/bytes/容器字段。
// 继承 dataclass / field() / frozen / order / kw_only / 非字面量默认 /
// 可变字面量默认 / 默认参序违规 → 编译期明确报错（门控开才报；门控关时
// 这些程序本来就编不过或构造不工作，行为逐字不变）。
// v2（bootstrap 轮）：field(default=...) / field(default_factory=...) 落地。
// 工厂字段合成为 Optional[T] + None 默认参 + `if x is None: self.x = <factory>`
// 分支（默认参数目前只能收字面量，见 typecheck_sig.cpp 的 literal_of），
// 因此每个实例拿到独立的空容器/工厂返回值，不共享可变默认值。
// v3（R14 selfhost3）：frozen=True 接受（接受标记、不静态强制不可变，与
// __slots__ 同口径）；默认值放宽到编译期可折叠的常量表达式（1 << 62、
// 2 ** 10、-1、模块级字面量常量）；裸容器/Any 字段（元素动态域）接受。
//
// CPython 口径：用户已定义的 __init__/__repr__/__eq__ 不覆盖（逐方法判）；
// 定义 __eq__ 无 __hash__ → unhashable（lower_builtin_reflect 既有规则自动
// 生效）；__eq__ 只与同类实例比（isinstance 守卫），异类返回 False。
#include "typecheck/typecheck.h"
#include "common/pa_format.h"

namespace pyadamas {

namespace {

// 注解 AST 深克隆（只覆盖 v1 允许的标注形态；其它形态返回 nullptr →
// 调用方按「不支持的标注」报错）。
ExprPtr clone_annotation(const Expr* e) {
    if (!e) return nullptr;
    switch (e->kind) {
        case ExprKind::Name: {
            auto n = std::make_unique<Name>(static_cast<const Name*>(e)->id);
            n->line = e->line; n->col = e->col;
            return n;
        }
        case ExprKind::Attribute: {
            auto& a = *static_cast<const Attribute*>(e);
            auto v = clone_annotation(a.value.get());
            if (!v) return nullptr;
            auto n = std::make_unique<Attribute>();
            n->value = std::move(v);
            n->attr = a.attr;
            n->line = e->line; n->col = e->col;
            return n;
        }
        case ExprKind::Subscript: {
            auto& s = *static_cast<const Subscript*>(e);
            auto v = clone_annotation(s.value.get());
            auto sl = clone_annotation(s.slice.get());
            if (!v || !sl) return nullptr;
            auto n = std::make_unique<Subscript>();
            n->value = std::move(v);
            n->slice = std::move(sl);
            n->line = e->line; n->col = e->col;
            return n;
        }
        case ExprKind::Constant: {
            auto& c = *static_cast<const Constant*>(e);
            auto n = std::make_unique<Constant>();
            n->ck = c.ck; n->b = c.b; n->i = c.i; n->f = c.f; n->im = c.im; n->s = c.s;
            n->line = e->line; n->col = e->col;
            return n;
        }
        case ExprKind::Tuple: {
            auto& t = *static_cast<const TupleExpr*>(e);
            auto n = std::make_unique<TupleExpr>();
            for (auto& el : t.elts) {
                auto c = clone_annotation(el.get());
                if (!c) return nullptr;
                n->elts.push_back(std::move(c));
            }
            n->line = e->line; n->col = e->col;
            return n;
        }
        // v3：常量表达式默认值（1 << 62 / 2 ** 10 / -1）要能克隆进合成
        // __init__ 的默认参位置；可折叠性由调用方 const_fold_expr 判定。
        case ExprKind::BinOp: {
            auto& b = *static_cast<const BinOp*>(e);
            auto l = clone_annotation(b.left.get());
            auto r = clone_annotation(b.right.get());
            if (!l || !r) return nullptr;
            auto n = std::make_unique<BinOp>(b.op, std::move(l), std::move(r));
            n->line = e->line; n->col = e->col;
            return n;
        }
        case ExprKind::UnaryOp: {
            auto& u = *static_cast<const UnaryOp*>(e);
            auto v = clone_annotation(u.operand.get());
            if (!v) return nullptr;
            auto n = std::make_unique<UnaryOp>(u.op, std::move(v));
            n->line = e->line; n->col = e->col;
            return n;
        }
        default:
            return nullptr;
    }
}

ExprPtr mk_name(const std::string& id, int line, int col) {
    auto n = std::make_unique<Name>(id);
    n->line = line; n->col = col;
    return n;
}

ExprPtr mk_attr(ExprPtr base, const std::string& attr, int line, int col) {
    auto n = std::make_unique<Attribute>();
    n->value = std::move(base);
    n->attr = attr;
    n->line = line; n->col = col;
    return n;
}

ExprPtr mk_str(const std::string& s, int line, int col) {
    auto n = std::make_unique<Constant>();
    n->ck = Constant::CK::Str;
    n->s = s;
    n->line = line; n->col = col;
    return n;
}

ExprPtr mk_add(ExprPtr l, ExprPtr r, int line, int col) {
    auto n = std::make_unique<BinOp>(Tok::PLUS, std::move(l), std::move(r));
    n->line = line; n->col = col;
    return n;
}

ExprPtr mk_none(int line, int col) {
    auto n = std::make_unique<Constant>();
    n->ck = Constant::CK::None;
    n->line = line; n->col = col;
    return n;
}

// Optional[T] 标注：注解解析器按名字识别 Optional（不要求真的 import typing）。
ExprPtr mk_optional(ExprPtr inner, int line, int col) {
    auto n = std::make_unique<Subscript>();
    n->value = mk_name("Optional", line, col);
    n->slice = std::move(inner);
    n->line = line; n->col = col;
    return n;
}

// 内建空容器工厂 → 字面量默认值。set 返回 nullptr：空集合字面量在
// 解析层不存在（`{}` 是 dict），统一回落成零参调用 set()。
ExprPtr mk_empty_container(const std::string& factory, int line, int col) {
    if (factory == "list") {
        auto n = std::make_unique<ListExpr>();
        n->line = line; n->col = col;
        return n;
    }
    if (factory == "dict") {
        auto n = std::make_unique<DictExpr>();
        n->line = line; n->col = col;
        return n;
    }
    if (factory == "str") return mk_str("", line, col);
    if (factory == "bytes") {
        auto n = std::make_unique<Constant>();
        n->ck = Constant::CK::Bytes;
        n->line = line; n->col = col;
        return n;
    }
    return nullptr;
}

ExprPtr mk_zero_arg_call(const std::string& fn, int line, int col) {
    auto n = std::make_unique<Call>();
    n->func = mk_name(fn, line, col);
    n->line = line; n->col = col;
    return n;
}

// 字段初值是不是 dataclasses.field(...)（裸 field / dataclasses.field）。
bool field_callee(const Expr* e) {
    if (!e) return false;
    if (e->kind == ExprKind::Name)
        return static_cast<const Name*>(e)->id == "field";
    if (e->kind == ExprKind::Attribute) {
        auto& a = *static_cast<const Attribute*>(e);
        return a.attr == "field" && a.value && a.value->kind == ExprKind::Name &&
               static_cast<const Name*>(a.value.get())->id == "dataclasses";
    }
    return false;
}

// 字段初值形态：普通字面量 / field(default=X) / field(default_factory=F)。
struct DcFieldDefault {
    enum class Kind : uint8_t { Literal, FieldLit, Factory } kind = Kind::Literal;
    const Expr* lit = nullptr;  // FieldLit：field(default=X) 里的 X
    std::string factory;        // Factory：工厂名
};

// 字段类型是否在 v1 允许集合里（容器递归查元素）。
bool dc_field_type_ok(const TypePtr& t, int depth = 0) {
    if (!t || depth > 8) return false;
    switch (t->kind) {
        case TyKind::Int: case TyKind::Float: case TyKind::Bool:
        case TyKind::Str: case TyKind::Bytes:
            return true;
        // v3：裸容器元素 / 显式 Any 字段 → 动态域（repr 走 ReprAny 探针，
        // == 逐元素动态比较）。类类型字段仍不在 v1 范围。
        case TyKind::Unknown:
            return true;
        case TyKind::List: case TyKind::Set:
            return !t->sub.empty() && dc_field_type_ok(t->sub[0], depth + 1);
        case TyKind::Dict:
            return t->sub.size() >= 2 && dc_field_type_ok(t->sub[0], depth + 1) &&
                   dc_field_type_ok(t->sub[1], depth + 1);
        case TyKind::Tuple:
            if (t->variadic)
                return !t->sub.empty() && dc_field_type_ok(t->sub[0], depth + 1);
            for (auto& s : t->sub)
                if (!dc_field_type_ok(s, depth + 1)) return false;
            return !t->sub.empty();
        default:
            return false;
    }
}

bool body_has_method(const ClassDef& c, const std::string& name) {
    for (auto& s : c.body)
        if (s->kind == StmtKind::FunctionDef &&
            static_cast<FunctionDef&>(*s).name == name)
            return true;
    return false;
}

}  // namespace

void TypeChecker::expand_dataclass(ClassDef& c, ClassInfoPtr& cls) {
    // result-hint 重查（typecheck/infer.cpp：collect_result_hints 会新建
    // TypeChecker 对同一份 Module AST 再跑 check_once）时，合成方法已经
    // 在 c.body 里、类体初值也已改写。展开只做一次，重查轮复用既有产物。
    if (c.dc_expanded) return;
    c.dc_expanded = true;
    const int line = c.line, col = c.col;
    auto reject = [&](const std::string& msg) {
        err(line, col, pa_format("dataclass '{}': {} (lang-gaps v1)", c.name, msg));
    };

    // ── 装饰器形态：单个 @dataclass / @dataclasses.dataclass / @dataclass(...) ──
    if (c.decorators.size() != 1) {
        reject("multiple decorators are not supported");
        return;
    }
    const Expr* dec = c.decorators[0].get();
    const Expr* head = dec;
    const Call* dcall = nullptr;
    if (dec->kind == ExprKind::Call) {
        dcall = static_cast<const Call*>(dec);
        head = dcall->func.get();
    }
    bool name_ok = false;
    if (head->kind == ExprKind::Name)
        name_ok = static_cast<const Name*>(head)->id == "dataclass";
    else if (head->kind == ExprKind::Attribute) {
        auto& a = *static_cast<const Attribute*>(head);
        name_ok = a.attr == "dataclass" && a.value->kind == ExprKind::Name &&
                  static_cast<const Name*>(a.value.get())->id == "dataclasses";
    }
    if (!name_ok) {
        reject("unrecognized dataclass decorator form");
        return;
    }
    if (dcall) {
        if (!dcall->args.empty()) {
            reject("positional decorator arguments are not supported");
            return;
        }
        for (auto& kw : dcall->keywords) {
            const bool is_bool = kw.value->kind == ExprKind::Constant &&
                static_cast<const Constant*>(kw.value.get())->ck == Constant::CK::Bool;
            // v3：frozen=True 接受。pa 的 dataclass 是编译期展开，不可变性
            // 不做静态强制（与 __slots__ 同口径：接受标记、不建模语义）；
            // CPython 的 FrozenInstanceError 不复刻，见 docs/lang-gaps-landing.md。
            if (kw.arg == "frozen") {
                if (!is_bool) {
                    reject("decorator option 'frozen' must be a bool literal");
                    return;
                }
                continue;
            }
            bool ok = is_bool &&
                      (kw.arg == "init" || kw.arg == "repr" || kw.arg == "eq") &&
                      static_cast<const Constant*>(kw.value.get())->b;
            if (!ok) {
                reject("decorator option '" + kw.arg + "' is not supported "
                            "(order/kw_only/slots/unsafe_hash/init=False/repr=False/eq=False)");
                return;
            }
        }
    }

    // ── v1 只支持单类（无基类）──
    if (!c.bases.empty()) {
        reject("dataclass inheritance is not supported");
        return;
    }

    // ── 字段检查 ──
    bool seen_default = false;
    std::vector<DcFieldDefault> fd(cls->fields.size());
    for (size_t fi = 0; fi < cls->fields.size(); ++fi) {
        auto& f = cls->fields[fi];
        if (f.name == "self" || f.name == "other" || f.name == "__pa_dc_o") {
            reject("field name '" + f.name + "' collides with synthesized method locals");
            return;
        }
        if (!dc_field_type_ok(f.ty)) {
            reject("field '" + f.name + "' has an unsupported annotation "
                        "(v1: int/float/bool/str/bytes/list/dict/tuple/set)");
            return;
        }
        if (!f.has_default) {
            if (seen_default) {
                reject("non-default argument '" + f.name + "' follows default argument");
                return;
            }
            continue;
        }
        {
            seen_default = true;
            const Expr* d = f.default_expr;
            if (!d) {
                reject("field '" + f.name + "' has no literal default");
                return;
            }
            if (d->kind == ExprKind::List || d->kind == ExprKind::Dict ||
                d->kind == ExprKind::Set) {
                reject("mutable default for field '" + f.name +
                            "' (use dataclasses.field(default_factory=...))");
                return;
            }
            if (d->kind == ExprKind::Call) {
                // v2：dataclasses.field(default=...) / field(default_factory=...)
                const auto& call = *static_cast<const Call*>(d);
                if (!field_callee(call.func.get())) {
                    reject("call default for field '" + f.name +
                                "' is not a dataclasses.field(...) descriptor");
                    return;
                }
                if (!call.args.empty()) {
                    reject("dataclasses.field() positional arguments are not supported");
                    return;
                }
                const Expr* lit = nullptr;
                const Expr* fac = nullptr;
                for (auto& kw : call.keywords) {
                    if (kw.arg.empty()) {
                        reject("dataclasses.field(**kwargs) is not supported");
                        return;
                    }
                    if (kw.arg == "default") lit = kw.value.get();
                    else if (kw.arg == "default_factory") fac = kw.value.get();
                    else {
                        reject("dataclasses.field() option '" + kw.arg +
                                    "' is not supported in v1");
                        return;
                    }
                }
                if (lit && fac) {
                    reject("dataclasses.field() cannot specify both default and default_factory");
                    return;
                }
                if (!lit && !fac) {
                    reject("dataclasses.field() requires default or default_factory in v1");
                    return;
                }
                if (fac) {
                    if (fac->kind != ExprKind::Name) {
                        reject("default_factory must be a plain name in v1");
                        return;
                    }
                    const std::string& fname = static_cast<const Name*>(fac)->id;
                    // 内建工厂与字段类型必须匹配；其它名字按零参函数处理，
                    // 赋值处由正常类型检查兜底。
                    bool builtin = true;
                    TyKind want = TyKind::Int;
                    if (fname == "list") want = TyKind::List;
                    else if (fname == "dict") want = TyKind::Dict;
                    else if (fname == "set") want = TyKind::Set;
                    else if (fname == "str") want = TyKind::Str;
                    else if (fname == "bytes") want = TyKind::Bytes;
                    else if (fname == "tuple" || fname == "frozenset") {
                        reject("default_factory=" + fname + " is not supported in v1");
                        return;
                    } else {
                        builtin = false;
                    }
                    if (builtin && f.ty->kind != want) {
                        reject("default_factory=" + fname + " does not match field '" +
                                    f.name + "' type");
                        return;
                    }
                    fd[fi].kind = DcFieldDefault::Kind::Factory;
                    fd[fi].factory = fname;
                } else {
                    // v3：常量表达式（含 1 << 62、模块级字面量常量）折叠成
                    // 接口可表示的字面量；真正的非字面量仍拒绝。
                    if (lit->kind != ExprKind::Constant && !const_fold_expr(lit)) {
                        reject("dataclasses.field(default=...) must be a literal constant in v1");
                        return;
                    }
                    fd[fi].kind = DcFieldDefault::Kind::FieldLit;
                    fd[fi].lit = lit;
                }
            }
            // field(...) 已在上面分支校验并登记；其余能编译期折叠成字面量的
            // 常量表达式（v3）放行，依赖运行期的形态一律拒绝。
            if (d->kind != ExprKind::Constant && d->kind != ExprKind::Call) {
                if (!const_fold_expr(d)) {
                    reject("non-literal default for field '" + f.name + "'");
                    return;
                }
            }
        }
    }

    // ── field() 描述符落地：工厂字段清空类体初值（改由 __init__ 分支生成），
    //    field(default=X) 把类体初值换成 X 的字面量副本（保留类属性口径）──
    for (size_t fi = 0; fi < cls->fields.size(); ++fi) {
        auto& f = cls->fields[fi];
        if (!f.has_default || fd[fi].kind == DcFieldDefault::Kind::Literal) continue;
        const bool is_factory = fd[fi].kind == DcFieldDefault::Kind::Factory;
        for (auto& s : c.body) {
            if (s->kind != StmtKind::AnnAssign) continue;
            auto& as = static_cast<AnnAssign&>(*s);
            if (as.target->kind != ExprKind::Name ||
                static_cast<Name&>(*as.target).id != f.name) continue;
            if (is_factory) {
                as.value.reset();
                f.has_default = false;
                f.default_expr = nullptr;
                f.default_lit.reset();
            } else {
                ExprPtr v = clone_annotation(fd[fi].lit);
                if (!v) {
                    reject("field '" + f.name + "' default form is not supported");
                    return;
                }
                as.value = std::move(v);
                f.default_expr = as.value.get();
                f.default_lit = const_fold_expr(as.value.get());
            }
            break;
        }
    }

    // ── 合成 __init__：逐字段赋值 + 字面量默认参 ──
    if (!body_has_method(c, "__init__")) {
        auto fn = std::make_unique<FunctionDef>();
        fn->name = "__init__";
        fn->line = line; fn->col = col;
        Arg self; self.name = "self";
        fn->args.args.push_back(std::move(self));
        for (size_t fi = 0; fi < cls->fields.size(); ++fi) {
            auto& f = cls->fields[fi];
            Arg a;
            a.name = f.name;
            // 标注从字段 AnnAssign 克隆（类型已检查过，形态必在克隆器覆盖内）。
            const Expr* ann = nullptr;
            for (auto& s : c.body) {
                if (s->kind != StmtKind::AnnAssign) continue;
                auto& as = static_cast<AnnAssign&>(*s);
                if (as.target->kind == ExprKind::Name &&
                    static_cast<Name&>(*as.target).id == f.name) {
                    ann = as.annotation.get();
                    break;
                }
            }
            a.annotation = clone_annotation(ann);
            if (!a.annotation) {
                reject("field '" + f.name + "' annotation form is not supported");
                return;
            }
            const bool factory = fd[fi].kind == DcFieldDefault::Kind::Factory;
            // 工厂字段的默认参必须是可序列化字面量（默认参数只收字面量），
            // 所以形参放宽成 Optional[T] = None，实例化在函数体内做。
            if (factory) a.annotation = mk_optional(std::move(a.annotation), line, col);
            fn->args.args.push_back(std::move(a));
            if (factory)
                fn->args.defaults.push_back(mk_none(line, col));
            else if (f.has_default)
                fn->args.defaults.push_back(clone_annotation(f.default_expr));
        }
        fn->returns = mk_name("None", line, col);
        for (size_t fi = 0; fi < cls->fields.size(); ++fi) {
            auto& f = cls->fields[fi];
            if (fd[fi].kind == DcFieldDefault::Kind::Factory) {
                // if f is None: self.f = <factory>  else: self.f = f
                ExprPtr made = mk_empty_container(fd[fi].factory, line, col);
                if (!made) made = mk_zero_arg_call(fd[fi].factory, line, col);
                auto cond = std::make_unique<Compare>();
                cond->left = mk_name(f.name, line, col);
                cond->ops.push_back(CmpOp::Is);
                cond->comparators.push_back(mk_none(line, col));
                cond->line = line; cond->col = col;
                If::Branch br;
                br.cond = std::move(cond);
                auto as = std::make_unique<Assign>();
                as->line = line; as->col = col;
                as->targets.push_back(mk_attr(mk_name("self", line, col), f.name, line, col));
                as->value = std::move(made);
                br.body.push_back(std::move(as));
                auto ifstmt = std::make_unique<If>();
                ifstmt->line = line; ifstmt->col = col;
                ifstmt->branches.push_back(std::move(br));
                auto as2 = std::make_unique<Assign>();
                as2->line = line; as2->col = col;
                as2->targets.push_back(mk_attr(mk_name("self", line, col), f.name, line, col));
                as2->value = mk_name(f.name, line, col);
                ifstmt->orelse.push_back(std::move(as2));
                fn->body.push_back(std::move(ifstmt));
                continue;
            }
            auto as = std::make_unique<Assign>();
            as->line = line; as->col = col;
            as->targets.push_back(mk_attr(mk_name("self", line, col), f.name, line, col));
            as->value = mk_name(f.name, line, col);
            fn->body.push_back(std::move(as));
        }
        if (fn->body.empty()) {
            auto p = std::make_unique<Pass>();
            p->line = line; p->col = col;
            fn->body.push_back(std::move(p));
        }
        c.body.push_back(std::move(fn));
    }

    // ── 合成 __repr__："Name(f=repr(self.f), ...)" ──
    if (!body_has_method(c, "__repr__")) {
        auto fn = std::make_unique<FunctionDef>();
        fn->name = "__repr__";
        fn->line = line; fn->col = col;
        Arg self; self.name = "self";
        fn->args.args.push_back(std::move(self));
        fn->returns = mk_name("str", line, col);
        // CPython 的 dataclass repr 用 __qualname__：函数内定义的类是
        // func.<locals>.Cls（单层嵌套；更深层嵌套的完整链不在 v1 范围）。
        std::string qual = cur_fn_def_ ? cur_fn_def_->name + ".<locals>." + c.name
                                       : c.name;
        ExprPtr acc = mk_str(qual + "(", line, col);
        bool first = true;
        for (auto& f : cls->fields) {
            if (!first) acc = mk_add(std::move(acc), mk_str(", ", line, col), line, col);
            first = false;
            acc = mk_add(std::move(acc), mk_str(f.name + "=", line, col), line, col);
            auto repr_call = std::make_unique<Call>();
            repr_call->func = mk_name("repr", line, col);
            repr_call->args.push_back(mk_attr(mk_name("self", line, col), f.name, line, col));
            repr_call->line = line; repr_call->col = col;
            acc = mk_add(std::move(acc), std::move(repr_call), line, col);
        }
        acc = mk_add(std::move(acc), mk_str(")", line, col), line, col);
        auto ret = std::make_unique<Return>();
        ret->value = std::move(acc);
        ret->line = line; ret->col = col;
        fn->body.push_back(std::move(ret));
        c.body.push_back(std::move(fn));
    }

    // ── 合成 __eq__：isinstance 守卫 + 逐字段比较（异类 False）──
    if (!body_has_method(c, "__eq__")) {
        auto fn = std::make_unique<FunctionDef>();
        fn->name = "__eq__";
        fn->line = line; fn->col = col;
        Arg self; self.name = "self";
        fn->args.args.push_back(std::move(self));
        Arg other; other.name = "other";  // 不标注：unknown 域，isinstance 走运行期探针
        fn->args.args.push_back(std::move(other));
        fn->returns = mk_name("bool", line, col);

        auto guard = std::make_unique<Call>();
        guard->func = mk_name("isinstance", line, col);
        guard->args.push_back(mk_name("other", line, col));
        guard->args.push_back(mk_name(c.name, line, col));
        guard->line = line; guard->col = col;

        auto ifstmt = std::make_unique<If>();
        ifstmt->line = line; ifstmt->col = col;
        If::Branch br;
        br.cond = std::move(guard);
        // 守卫内把 other 绑成静态类类型，字段访问/容器逐元素比较才有静态路径
        // （unknown 域没有属性面，容器 == 会退化成指针比较）。
        auto bind = std::make_unique<AnnAssign>();
        bind->target = mk_name("__pa_dc_o", line, col);
        bind->annotation = mk_name(c.name, line, col);
        bind->value = mk_name("other", line, col);
        bind->line = line; bind->col = col;
        br.body.push_back(std::move(bind));
        auto ret = std::make_unique<Return>();
        ret->line = line; ret->col = col;
        if (cls->fields.empty()) {
            auto t = std::make_unique<Constant>();
            t->ck = Constant::CK::Bool; t->b = true;
            t->line = line; t->col = col;
            ret->value = std::move(t);
        } else {
            auto conj = std::make_unique<BoolOp>();
            conj->op = Tok::KW_AND;
            conj->line = line; conj->col = col;
            for (auto& f : cls->fields) {
                auto cmp = std::make_unique<Compare>();
                cmp->left = mk_attr(mk_name("self", line, col), f.name, line, col);
                cmp->ops.push_back(CmpOp::Eq);
                cmp->comparators.push_back(
                    mk_attr(mk_name("__pa_dc_o", line, col), f.name, line, col));
                cmp->line = line; cmp->col = col;
                conj->values.push_back(std::move(cmp));
            }
            ret->value = std::move(conj);
        }
        br.body.push_back(std::move(ret));
        ifstmt->branches.push_back(std::move(br));
        auto ret_false = std::make_unique<Return>();
        auto fc = std::make_unique<Constant>();
        fc->ck = Constant::CK::Bool; fc->b = false;
        fc->line = line; fc->col = col;
        ret_false->value = std::move(fc);
        ret_false->line = line; ret_false->col = col;
        ifstmt->orelse.push_back(std::move(ret_false));
        fn->body.push_back(std::move(ifstmt));
        c.body.push_back(std::move(fn));
    }
}

}  // namespace pyadamas
