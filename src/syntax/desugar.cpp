// syntax/desugar.cpp —— 把 lambda 和生成器表达式展开成合成的嵌套函数
//
// lambda 是表达式，但闭包/捕获/引用计数都建立在 FunctionDef 上。这里在
// 类型检查之前把它改写成：
//
//     __pyadamas$lambda_N = def (...) -> ...: return <body>
//     ... __pyadamas$lambda_N ...
//
// 生成器表达式同理，展开成生成器函数 + 一次调用，让惰性语义落在已有的
// 生成器状态机上：
//
//     def __pyadamas$gen_N(it):
//         for x in it: ... yield elt
//     __pyadamas$gen_N(<最外层 iterable>)
//
// 合成函数插在包含该表达式的那条语句之前，所以循环体里的 lambda 仍然
// 每次执行都创建新的闭包。类体里的 `f = lambda self, ...: ...` 在脱糖阶段
// 改写成方法定义；类体字段默认值里的 lambda 与类体生成器表达式仍不展开
// （后者按 list 构造）。
#include <unordered_set>
#include <unordered_map>
#include <algorithm>
#include "syntax/desugar_fold.h"
#include "syntax/desugar.h"
#include "syntax/desugar_scan.h"
#include "syntax/desugar_lambda_annot.h"

#include <memory>
#include <utility>
#include <vector>
#include "common/pa_format.h"

namespace pyadamas {

namespace {
class Desugarer {
public:
    void run(Module& m) {
        desugar_annot::collect_defs(m.body, defs_);
        allow_map_ = !body_binds(m.body, "map");
        allow_filter_ = !body_binds(m.body, "filter");
        allow_range_ = !body_binds(m.body, "range");
        allow_slice_ = !body_binds(m.body, "slice");
        desugar_body(m.body, false);
    }

private:
    int lambda_id_ = 0;
    int gen_id_ = 0;
    // M4（0.910）：lambda 按期望类型做参数推断。脱糖发生在类型检查之前，
    // 所以这里从「Callable[[...], R] 标注」里把形参类型克隆成 AST 注解，
    // 挂到合成 FunctionDef 的形参上，交给类型检查。
    std::unordered_map<std::string, FunctionDef*> defs_;
    std::vector<ExprPtr> pending_lambda_ann_;
    // 当前正在脱糖的函数栈：`return lambda ...` 用函数自身返回标注推断。
    std::vector<FunctionDef*> fn_stack_;
    // 当前类体的字段标注（class C: cb: Callable[...]）：方法体里
    // `self.cb = lambda ...` 用字段标注推断。
    std::vector<std::unordered_map<std::string, const Expr*>> class_fields_;
    int map_arg_id_ = 0;
    bool allow_map_ = true;
    bool allow_filter_ = true;
    bool allow_slice_ = true;
    // range 被用户绑定过就不做惰性改写（宁可少改写也不误改）。
    bool allow_range_ = true;

    // 当前方法的 self 形参名（脱糖后的类方法第一个位置形参）。
    std::string current_self_name() const {
        if (fn_stack_.empty()) return {};
        const FunctionDef* fd = fn_stack_.back();
        if (!fd) return {};
        if (!fd->args.posonly.empty()) return fd->args.posonly[0].name;
        if (!fd->args.args.empty()) return fd->args.args[0].name;
        return {};
    }

    const Expr* current_class_field_ann(const std::string& field) const {
        if (class_fields_.empty()) return nullptr;
        auto it = class_fields_.back().find(field);
        return it == class_fields_.back().end() ? nullptr : it->second;
    }

    void desugar_call_args(Call& c, std::vector<StmtPtr>& pre) {
        FunctionDef* fd = nullptr;
        if (auto* nm = dynamic_cast<Name*>(c.func.get())) {
            auto it = defs_.find(nm->id);
            if (it != defs_.end()) fd = it->second;
        }
        for (size_t i = 0; i < c.args.size(); ++i) {
            if (fd && c.args[i] && c.args[i]->kind == ExprKind::Lambda) {
                Expr* ann = desugar_annot::callee_param_annotation(fd, i);
                if (ann) pending_lambda_ann_ = desugar_annot::callable_param_clones(ann);
            }
            desugar_expr(c.args[i], pre);
            pending_lambda_ann_.clear();
        }
    }

    // class A: f = lambda self, ...: ... 在 CPython 里就是类字典里的函数，
    // 通过实例访问时绑定 self。这里直接改写成方法定义，复用方法注册/编译。
    bool class_body_lambda(StmtPtr& s) {
        if (s->kind != StmtKind::Assign) return false;
        auto& a = static_cast<Assign&>(*s);
        if (a.targets.size() != 1 || !a.value ||
            a.value->kind != ExprKind::Lambda)
            return false;
        auto* nm = dynamic_cast<Name*>(a.targets[0].get());
        if (!nm) return false;
        auto& lam = static_cast<Lambda&>(*a.value);
        // 没有形参的 lambda 不是合法方法（CPython 里调用时也会多传 self）。
        if (lam.args.posonly.empty() && lam.args.args.empty()) return false;
        auto fd = std::make_unique<FunctionDef>();
        fd->line = s->line;
        fd->col = s->col;
        fd->name = nm->id;
        fd->args = std::move(lam.args);
        auto ret = std::make_unique<Return>();
        ret->line = lam.line;
        ret->col = lam.col;
        ret->value = std::move(lam.body);
        fd->body.push_back(std::move(ret));
        s = std::move(fd);
        return true;
    }

    int dec_tmp_seq_ = 0;  // 0.575：装饰器临时名序号
    void desugar_body(std::vector<StmtPtr>& body, bool class_body) {
        std::vector<StmtPtr> out;
        out.reserve(body.size());
        for (auto& s : body) {
            if (class_body) class_body_lambda(s);
            std::vector<StmtPtr> pre;
            desugar_stmt(*s, pre, class_body);
            for (auto& d : pre) out.push_back(std::move(d));
            // 0.574：@global_enum 脱糖 —— 把类体里的成员名提升成模块级别名。
            // 纯语法改写（不需要枚举知识）：class Day(Enum): MONDAY = 0 之后补一条
            // MONDAY = Day.MONDAY，类型检查与降级都按普通赋值处理。
            std::vector<StmtPtr> aliases;
            // 0.575：未知装饰器脱糖成 `f = deco(f)`，**从下往上**（源码顺序的逆序）。
            // 参数化装饰器先求值到临时名，保证表达式只求值一次。
            if (!class_body && s->kind == StmtKind::FunctionDef) {
                auto& fd = static_cast<FunctionDef&>(*s);
                static const std::unordered_set<std::string> known = {
                    "staticmethod", "classmethod",  "property",      "setter",
                    "getter",       "deleter",      "dataclass",     "abstractmethod",
                    "override",     "final",        "global_enum",   "global_str",
                    "member",       "unique",       "wraps",         "lru_cache",
                    "cache",        "contextmanager", "cached_property",
                    "total_ordering", "no_type_check", "flag",       "nonmember",
                    "overload",      "runtime_checkable", "singledispatch",
                    "singledispatchmethod", "dataclass_transform", "deprecated",
                    "type_check_only", "sealed",      "coroutine",     "enum",
                };
                // 0.638：只有当**整栈**都是「未知简单名字装饰器」时才搬到 aliases。
                // 混着属性/带参/已知装饰器时，留在 fd.decorators 上的那些会先执行，
                // 而搬走的这些在 aliases 里后执行 —— 颠倒 Python 自底向上的应用顺序
                // （实测 @m.outer + @deco 得到 11，CPython 是 20）。
                bool all_unknown = true;
                size_t ndec = 0;
                for (auto& d : fd.decorators) {
                    if (!d) continue;
                    ++ndec;
                    if (d->kind != ExprKind::Name) {
                        all_unknown = false;
                        continue;
                    }
                    std::string dn = static_cast<Name&>(*d).id;
                    if (dn.empty() || known.count(dn)) all_unknown = false;
                }
                if (ndec == 0) all_unknown = false;
                if (all_unknown) {
                    std::vector<ExprPtr> unknown_decs;
                for (auto& d : fd.decorators) {
                    // 只对**简单名字**装饰器（@deco）脱糖：带参/属性形式维持既有行为，
                    // 避免把 @functools.xxx(...) 这类表达式从装饰器位置挪走。
                    if (d->kind != ExprKind::Name) {
                        if (d->kind == ExprKind::Attribute) {
                            std::string an = static_cast<Attribute&>(*d).attr;
                            if (!an.empty() && known.count(an)) continue;
                        }
                        continue;
                    }
                    std::string dn = static_cast<Name&>(*d).id;
                    if (!dn.empty() && known.count(dn)) continue;
                    unknown_decs.push_back(std::move(d));
                }
                fd.decorators.erase(
                    std::remove(fd.decorators.begin(), fd.decorators.end(), nullptr),
                    fd.decorators.end());
                for (auto rit = unknown_decs.rbegin(); rit != unknown_decs.rend(); ++rit) {
                    auto lhs = std::make_unique<Name>(fd.name);
                    lhs->line = fd.line;
                    lhs->col = fd.col;
                    auto arg = std::make_unique<Name>(fd.name);
                    arg->line = fd.line;
                    arg->col = fd.col;
                    // 0.952：**简单名字装饰器（`@deco`）直接用名字当调用目标**，
                    // 不经 `__pyadamas$dec_N` 临时变量。
                    //
                    // 临时变量会把装饰器的 Func 类型丢掉（赋值给一个新名字后，
                    // 调用点看到的是 unknown），于是 `add = tmp(add)` 的 RHS 是
                    // unknown，`add` 保留原签名 —— 调用点按原签名装配实参，
                    // `*args` 包装器把第一个实参当列表指针解引用，段错误。
                    // 临时变量只对「需要保证只求值一次的复杂装饰器表达式」有意义，
                    // 而简单 Name 求值一次本来就没有副作用。
                    ExprPtr fn = std::move(*rit);
                    if (!fn || fn->kind != ExprKind::Name) {
                        auto tmpname = "__pyadamas$dec_" + std::to_string(dec_tmp_seq_++);
                        auto tmp_lhs = std::make_unique<Name>(tmpname);
                        tmp_lhs->line = fd.line;
                        tmp_lhs->col = fd.col;
                        auto tmp_as = std::make_unique<Assign>();
                        tmp_as->targets.push_back(std::move(tmp_lhs));
                        tmp_as->value = std::move(fn);
                        tmp_as->line = fd.line;
                        tmp_as->col = fd.col;
                        aliases.push_back(std::move(tmp_as));
                        fn = std::make_unique<Name>(tmpname);
                        fn->line = fd.line;
                        fn->col = fd.col;
                    }
                    auto call = std::make_unique<Call>();
                    call->func = std::move(fn);
                    call->args.push_back(std::move(arg));
                    call->line = fd.line;
                    call->col = fd.col;
                    auto as = std::make_unique<Assign>();
                    as->targets.push_back(std::move(lhs));
                    as->value = std::move(call);
                    as->line = fd.line;
                    as->col = fd.col;
                    aliases.push_back(std::move(as));
                    }
                }
            }
            if (s->kind == StmtKind::ClassDef) {
                auto& cd = static_cast<ClassDef&>(*s);
                bool ge = false;
                for (auto& d : cd.decorators) {
                    std::string dn;
                    if (auto* nm = dynamic_cast<Name*>(d.get())) dn = nm->id;
                    else if (auto* at = dynamic_cast<Attribute*>(d.get())) dn = at->attr;
                    if (dn == "global_enum") ge = true;
                }
                if (ge) {
                    for (auto& bs : cd.body) {
                        if (bs->kind != StmtKind::Assign) continue;
                        auto& as = static_cast<Assign&>(*bs);
                        if (as.targets.size() != 1 || as.targets[0]->kind != ExprKind::Name)
                            continue;
                        auto& nm = static_cast<Name&>(*as.targets[0]);
                        if (nm.id.starts_with("__")) continue;
                        auto lhs = std::make_unique<Name>(nm.id);
                        lhs->line = as.line;
                        lhs->col = as.col;
                        auto rhs_cls = std::make_unique<Name>(cd.name);
                        rhs_cls->line = as.line;
                        rhs_cls->col = as.col;
                        auto attr = std::make_unique<Attribute>();
                        attr->value = std::move(rhs_cls);
                        attr->attr = nm.id;
                        attr->line = as.line;
                        attr->col = as.col;
                        auto stmt = std::make_unique<Assign>();
                        stmt->targets.push_back(std::move(lhs));
                        stmt->value = std::move(attr);
                        stmt->line = as.line;
                        stmt->col = as.col;
                        aliases.push_back(std::move(stmt));
                    }
                }
            }
            out.push_back(std::move(s));
            for (auto& a : aliases) out.push_back(std::move(a));
        }
        body = std::move(out);
    }

    void desugar_arguments(Arguments& a, std::vector<StmtPtr>& pre) {
        for (auto& d : a.defaults) desugar_expr(d, pre);
        for (auto& d : a.kw_defaults)
            if (d) desugar_expr(d, pre);
    }

    void desugar_exprs(std::vector<ExprPtr>& es, std::vector<StmtPtr>& pre) {
        for (auto& e : es)
            if (e) desugar_expr(e, pre);
    }

    void desugar_lambda(Lambda& l, ExprPtr& slot, std::vector<StmtPtr>& pre) {
        const int line = l.line;
        const int col = l.col;
        Arguments args = std::move(l.args);
        ExprPtr body = std::move(l.body);
        if (!pending_lambda_ann_.empty()) {
            size_t k = 0;
            for (auto& p : args.posonly)
                if (k < pending_lambda_ann_.size()) p.annotation = std::move(pending_lambda_ann_[k++]);
            for (auto& p : args.args)
                if (k < pending_lambda_ann_.size()) p.annotation = std::move(pending_lambda_ann_[k++]);
            pending_lambda_ann_.clear();
        }

        // 默认值在 lambda 创建时求值，属于外层作用域；如果默认值里还有
        // lambda，它们要插在合成 def 之前。
        desugar_arguments(args, pre);

        auto ret = std::make_unique<Return>();
        ret->value = std::move(body);
        ret->line = line;
        ret->col = col;

        auto fn = std::make_unique<FunctionDef>();
        fn->name = pa_format("__pyadamas$lambda_{}", ++lambda_id_);
        fn->args = std::move(args);
        fn->line = line;
        fn->col = col;
        fn->body.push_back(std::move(ret));

        // lambda 体里的嵌套 lambda 也要展开，插在合成函数的 return 之前。
        desugar_body(fn->body, false);

        auto name = fn->name;
        pre.push_back(std::move(fn));

        auto n = std::make_unique<Name>(std::move(name));
        n->line = line;
        n->col = col;
        slot = std::move(n);
    }

    // 生成器表达式 → 合成的生成器函数 + 一次调用：
    //
    //     def __pyadamas$gen_N(__pyadamas$it_N):
    //         for x in __pyadamas$it_N:
    //             if <ifs>: yield <elt>
    //     __pyadamas$gen_N(<最外层 iterable>)
    //
    // 最外层 iterable 在创建时求值（Python 语义），其余部分在 next() 时
    // 才执行，所以 sum(x*x for x in xs) 不再先建整个列表。合成函数体里的
    // 嵌套 lambda / 生成器表达式在合成函数作用域内展开，闭包捕获照旧。
    void desugar_genexpr(GeneratorExp& g, ExprPtr& slot, std::vector<StmtPtr>& pre) {
        if (g.generators.empty()) return;
        bool any_async = false;
        for (auto& gp : g.generators)
            if (static_cast<Comprehension&>(*gp).is_async) any_async = true;
        const int line = g.line;
        const int col = g.col;
        const int id = ++gen_id_;
        const std::string itname = pa_format("__pyadamas$it_{}", id);
        const std::string sname = pa_format("__pyadamas$rs_{}", id);
        const std::string ename = pa_format("__pyadamas$re_{}", id);
        const std::string tname = pa_format("__pyadamas$rt_{}", id);

        auto named = [&](const std::string& s) {
            auto n = std::make_unique<Name>(s);
            n->line = line;
            n->col = col;
            return n;
        };

        // 最外层 iterable 属于外层作用域：它内部的 lambda 提到 pre 里，
        // 之后整个表达式作为实参传进来。
        auto& first = static_cast<Comprehension&>(*g.generators[0]);

        // 源是 range(...) 时改成传边界值 + 计数循环：跳过范围对象的下标
        // 调用（pa_range_new 只存边界，本身已经是惰性的），直接按
        // start/step 递增。边界值在创建时求值（Python 语义），元素在
        // next() 时才产出。
        ExprPtr rstart, rstop, rstep_expr;
        int64_t rstep = 1;
        bool dyn_step = false;
        bool is_range = allow_range_ &&
                        parse_range(first.iter.get(), rstart, rstop, rstep, rstep_expr);
        dyn_step = static_cast<bool>(rstep_expr);
        if (is_range) {
            desugar_expr(rstart, pre);
            desugar_expr(rstop, pre);
            if (dyn_step) desugar_expr(rstep_expr, pre);
        } else {
            desugar_expr(first.iter, pre);
        }

        // 合成函数体里的 range(...)：边界值是形参，步长是字面量或形参。
        auto range_iter = [&]() {
            auto c = std::make_unique<Call>();
            c->func = named("range");
            c->args.push_back(named(sname));
            c->args.push_back(named(ename));
            if (dyn_step) {
                c->args.push_back(named(tname));
            } else {
                auto st = Constant::integer(rstep);
                st->line = line;
                st->col = col;
                c->args.push_back(std::move(st));
            }
            c->line = line;
            c->col = col;
            return c;
        };

        // 从最内层往外搭：yield elt，再逐层包 if / for。
        std::vector<StmtPtr> body;
        {
            auto y = std::make_unique<Yield>();
            y->value = std::move(g.elt);
            y->line = line;
            y->col = col;
            auto es = std::make_unique<ExprStmt>();
            es->value = std::move(y);
            es->line = line;
            es->col = col;
            body.push_back(std::move(es));
        }
        for (size_t i = g.generators.size(); i-- > 0;) {
            auto& c = static_cast<Comprehension&>(*g.generators[i]);
            for (size_t k = c.ifs.size(); k-- > 0;) {
                auto iff = std::make_unique<If>();
                If::Branch b;
                b.cond = std::move(c.ifs[k]);
                b.body = std::move(body);
                iff->branches.push_back(std::move(b));
                iff->line = line;
                iff->col = col;
                body.clear();
                body.push_back(std::move(iff));
            }
            auto fr = std::make_unique<For>();
            fr->target = std::move(c.target);
            fr->is_async = c.is_async;
            if (i == 0 && is_range) fr->iter = range_iter();
            else fr->iter = i == 0 ? named(itname) : std::move(c.iter);
            fr->body = std::move(body);
            fr->line = line;
            fr->col = col;
            body.clear();
            body.push_back(std::move(fr));
        }

        auto fn = std::make_unique<FunctionDef>();
        fn->name = pa_format("__pyadamas$gen_{}", id);
        fn->is_async = any_async;
        if (is_range) {
            Arg s;
            s.name = sname;
            fn->args.args.push_back(std::move(s));
            Arg e;
            e.name = ename;
            fn->args.args.push_back(std::move(e));
            if (dyn_step) {
                Arg t;
                t.name = tname;
                fn->args.args.push_back(std::move(t));
            }
        } else {
            Arg a;
            a.name = itname;
            fn->args.args.push_back(std::move(a));
        }
        fn->body = std::move(body);
        fn->line = line;
        fn->col = col;

        // 体里的嵌套 lambda / 生成器表达式插在合成函数自己的作用域里。
        desugar_body(fn->body, false);

        auto call = std::make_unique<Call>();
        call->func = named(fn->name);
        if (is_range) {
            call->args.push_back(std::move(rstart));
            call->args.push_back(std::move(rstop));
            if (dyn_step) call->args.push_back(std::move(rstep_expr));
        } else {
            call->args.push_back(std::move(first.iter));
        }
        call->line = line;
        call->col = col;
        slot = std::move(call);
        pre.push_back(std::move(fn));
    }

    // 推导式里出现 lambda 时改成「生成器表达式 + 构造器」：
    // 列表/集合推导式目前是就地展开的，循环变量存在临时槽里，lambda
    // 脱糖后是个独立函数，看不到这些槽。生成器表达式本来就被脱糖成
    // 合成函数，循环变量是它的局部变量，闭包捕获按常规路径就能工作，
    // 语义（所有 lambda 共享同一个循环变量 cell）也和 CPython 一致。
// 推导式里是否有 async for（0.638）：有的话不能改写成 list(<genexp>)——
// 合成出来的是异步生成器，同步构造器迭代不了。
static bool any_async_gen(const Expr& e) {
    const std::vector<ExprPtr>* gens = nullptr;
    switch (e.kind) {
        case ExprKind::ListComp: gens = &static_cast<const ListComp&>(e).generators; break;
        case ExprKind::SetComp: gens = &static_cast<const SetComp&>(e).generators; break;
        case ExprKind::DictComp: gens = &static_cast<const DictComp&>(e).generators; break;
        case ExprKind::GeneratorExp: gens = &static_cast<const GeneratorExp&>(e).generators; break;
        default: return false;
    }
    for (auto& g : *gens)
        if (g && static_cast<const Comprehension&>(*g).is_async) return true;
    return false;
}

    static bool has_lambda(const Expr* e) {
        if (!e) return false;
        switch (e->kind) {
            case ExprKind::Lambda:
                return true;
            case ExprKind::Constant:
            case ExprKind::Name:
                return false;
            case ExprKind::Go:
                return has_lambda(static_cast<const GoExpr&>(*e).call.get());
            case ExprKind::FormattedValue: {
                auto& f = static_cast<const FormattedValue&>(*e);
                return has_lambda(f.value.get()) || has_lambda(f.format_spec.get());
            }
            case ExprKind::JoinedStr: {
                for (auto& v : static_cast<const JoinedStr&>(*e).values)
                    if (has_lambda(v.get())) return true;
                return false;
            }
            case ExprKind::List:
                for (auto& v : static_cast<const ListExpr&>(*e).elts)
                    if (has_lambda(v.get())) return true;
                return false;
            case ExprKind::Tuple:
                for (auto& v : static_cast<const TupleExpr&>(*e).elts)
                    if (has_lambda(v.get())) return true;
                return false;
            case ExprKind::Set:
                for (auto& v : static_cast<const SetExpr&>(*e).elts)
                    if (has_lambda(v.get())) return true;
                return false;
            case ExprKind::Dict: {
                auto& d = static_cast<const DictExpr&>(*e);
                for (auto& v : d.keys)
                    if (has_lambda(v.get())) return true;
                for (auto& v : d.values)
                    if (has_lambda(v.get())) return true;
                return false;
            }
            case ExprKind::BinOp: {
                auto& b = static_cast<const BinOp&>(*e);
                return has_lambda(b.left.get()) || has_lambda(b.right.get());
            }
            case ExprKind::UnaryOp:
                return has_lambda(static_cast<const UnaryOp&>(*e).operand.get());
            case ExprKind::BoolOp: {
                for (auto& v : static_cast<const BoolOp&>(*e).values)
                    if (has_lambda(v.get())) return true;
                return false;
            }
            case ExprKind::Compare: {
                auto& c = static_cast<const Compare&>(*e);
                if (has_lambda(c.left.get())) return true;
                for (auto& v : c.comparators)
                    if (has_lambda(v.get())) return true;
                return false;
            }
            case ExprKind::Call: {
                auto& c = static_cast<const Call&>(*e);
                if (has_lambda(c.func.get())) return true;
                for (auto& v : c.args)
                    if (has_lambda(v.get())) return true;
                for (auto& k : c.keywords)
                    if (has_lambda(k.value.get())) return true;
                return false;
            }
            case ExprKind::Attribute:
                return has_lambda(static_cast<const Attribute&>(*e).value.get());
            case ExprKind::Subscript: {
                auto& sb = static_cast<const Subscript&>(*e);
                return has_lambda(sb.value.get()) || has_lambda(sb.slice.get());
            }
            case ExprKind::Slice: {
                auto& sl = static_cast<const SliceExpr&>(*e);
                return has_lambda(sl.lower.get()) || has_lambda(sl.upper.get()) ||
                       has_lambda(sl.step.get());
            }
            case ExprKind::IfExp: {
                auto& i = static_cast<const IfExp&>(*e);
                return has_lambda(i.test.get()) || has_lambda(i.body.get()) ||
                       has_lambda(i.orelse.get());
            }
            case ExprKind::Starred:
                return has_lambda(static_cast<const Starred&>(*e).value.get());
            case ExprKind::NamedExpr: {
                auto& n = static_cast<const NamedExpr&>(*e);
                return has_lambda(n.value.get());
            }
            case ExprKind::Await:
                return has_lambda(static_cast<const Await&>(*e).value.get());
            case ExprKind::Yield:
                return has_lambda(static_cast<const Yield&>(*e).value.get());
            case ExprKind::YieldFrom:
                return has_lambda(static_cast<const YieldFrom&>(*e).value.get());
            case ExprKind::GeneratorExp: {
                // 内层生成器（0.638）：它会被脱糖成独立函数，需要捕获外层推导式的循环变量；
                // 而推导式就地展开时循环变量在 lower 的临时槽里，独立函数看不到。
                return true;
                auto& g = static_cast<const GeneratorExp&>(*e);
                if (has_lambda(g.elt.get())) return true;
                for (auto& gen : g.generators) {
                    auto& c = static_cast<const Comprehension&>(*gen);
                    if (has_lambda(c.iter.get())) return true;
                    for (auto& cond : c.ifs)
                        if (has_lambda(cond.get())) return true;
                }
                return false;
            }
            case ExprKind::ListComp: {
                auto& g = static_cast<const ListComp&>(*e);
                if (has_lambda(g.elt.get())) return true;
                for (auto& gen : g.generators) {
                    auto& c = static_cast<const Comprehension&>(*gen);
                    if (has_lambda(c.iter.get())) return true;
                    for (auto& cond : c.ifs)
                        if (has_lambda(cond.get())) return true;
                }
                return false;
            }
            case ExprKind::SetComp: {
                auto& g = static_cast<const SetComp&>(*e);
                if (has_lambda(g.elt.get())) return true;
                for (auto& gen : g.generators) {
                    auto& c = static_cast<const Comprehension&>(*gen);
                    if (has_lambda(c.iter.get())) return true;
                    for (auto& cond : c.ifs)
                        if (has_lambda(cond.get())) return true;
                }
                return false;
            }
            case ExprKind::DictComp: {
                auto& g = static_cast<const DictComp&>(*e);
                if (has_lambda(g.key.get()) || has_lambda(g.value.get())) return true;
                for (auto& gen : g.generators) {
                    auto& c = static_cast<const Comprehension&>(*gen);
                    if (has_lambda(c.iter.get())) return true;
                    for (auto& cond : c.ifs)
                        if (has_lambda(cond.get())) return true;
                }
                return false;
            }
            case ExprKind::Comprehension:
                return false;
        }
        return false;
    }

    // 把含 lambda 的 list/set 推导式改写成 list()/set() + 生成器表达式。
    static ExprPtr as_ctor_genexp(ExprPtr& src, const char* ctor_name,
                                  ExprPtr elt, std::vector<ExprPtr> gens) {
        auto call = std::make_unique<Call>();
        call->line = src->line;
        call->col = src->col;
        auto fn = std::make_unique<Name>(ctor_name);
        fn->line = src->line;
        fn->col = src->col;
        call->func = std::move(fn);
        auto gen = std::make_unique<GeneratorExp>();
        gen->line = src->line;
        gen->col = src->col;
        gen->elt = std::move(elt);
        gen->generators = std::move(gens);
        call->args.push_back(std::move(gen));
        return call;
    }

    void desugar_expr(ExprPtr& e, std::vector<StmtPtr>& pre) {
        if (!e) return;
        if (e->kind == ExprKind::Lambda) {
            desugar_lambda(static_cast<Lambda&>(*e), e, pre);
            return;
        }
        switch (e->kind) {
            case ExprKind::Constant:
            case ExprKind::Name:
                break;
            case ExprKind::Go:
                desugar_expr(static_cast<GoExpr&>(*e).call, pre);
                break;
            case ExprKind::FormattedValue: {
                auto& f = static_cast<FormattedValue&>(*e);
                desugar_expr(f.value, pre);
                if (f.format_spec) desugar_expr(f.format_spec, pre);
                break;
            }
            case ExprKind::JoinedStr:
                desugar_exprs(static_cast<JoinedStr&>(*e).values, pre);
                break;
            case ExprKind::List:
                desugar_exprs(static_cast<ListExpr&>(*e).elts, pre);
                break;
            case ExprKind::Tuple:
                desugar_exprs(static_cast<TupleExpr&>(*e).elts, pre);
                break;
            case ExprKind::Set:
                desugar_exprs(static_cast<SetExpr&>(*e).elts, pre);
                break;
            case ExprKind::Dict: {
                auto& d = static_cast<DictExpr&>(*e);
                desugar_exprs(d.keys, pre);
                desugar_exprs(d.values, pre);
                break;
            }
            case ExprKind::BinOp: {
                auto& b = static_cast<BinOp&>(*e);
                desugar_expr(b.left, pre);
                desugar_expr(b.right, pre);
                break;
            }
            case ExprKind::UnaryOp:
                desugar_expr(static_cast<UnaryOp&>(*e).operand, pre);
                break;
            case ExprKind::BoolOp:
                desugar_exprs(static_cast<BoolOp&>(*e).values, pre);
                break;
            case ExprKind::Compare: {
                auto& c = static_cast<Compare&>(*e);
                desugar_expr(c.left, pre);
                desugar_exprs(c.comparators, pre);
                break;
            }
            case ExprKind::Call: {
                auto& c = static_cast<Call&>(*e);
                desugar_expr(c.func, pre);
                desugar_call_args(c, pre);
                for (auto& k : c.keywords) desugar_expr(k.value, pre);
                // map(f, xs) → [f(x) for x in xs]
                // filter(f, xs) → [x for x in xs if f(x)]
                // filter(None, xs) → [x for x in xs if x]
                // f 只接受名字（含脱糖后的 lambda），否则逐个元素求值会改变
                // 求值次数；这类写法请直接写推导式。
                if (!c.keywords.empty() || c.args.size() != 2) break;
                bool is_map = false;
                bool is_filter = false;
                if (auto* fn = dynamic_cast<Name*>(c.func.get())) {
                    is_map = allow_map_ && fn->id == "map";
                    is_filter = allow_filter_ && fn->id == "filter";
                }
                if (!is_map && !is_filter) break;
                if (c.args[0]->kind == ExprKind::Starred ||
                    c.args[1]->kind == ExprKind::Starred)
                    break;
                bool func_none =
                    is_filter && c.args[0]->kind == ExprKind::Constant &&
                    static_cast<Constant*>(c.args[0].get())->ck == Constant::CK::None;
                if (!func_none && c.args[0]->kind != ExprKind::Name) break;

                const int line = e->line;
                const int col = e->col;
                const std::string tmp = pa_format("__pyadamas$map_arg_{}", ++map_arg_id_);
                auto named = [&](const std::string& id) {
                    auto n = std::make_unique<Name>(id);
                    n->line = line;
                    n->col = col;
                    return n;
                };
                auto guarded_call = [&](ExprPtr fn) {
                    auto call = std::make_unique<Call>();
                    call->line = line;
                    call->col = col;
                    call->func = std::move(fn);
                    call->args.push_back(named(tmp));
                    return call;
                };

                auto gen = std::make_unique<Comprehension>();
                gen->line = line;
                gen->col = col;
                gen->target = named(tmp);
                gen->iter = std::move(c.args[1]);
                auto lc = std::make_unique<ListComp>();
                lc->line = line;
                lc->col = col;
                if (is_map) {
                    lc->elt = guarded_call(std::move(c.args[0]));
                } else {
                    lc->elt = named(tmp);
                    if (func_none)
                        gen->ifs.push_back(named(tmp));
                    else
                        gen->ifs.push_back(guarded_call(std::move(c.args[0])));
                }
                lc->generators.push_back(std::move(gen));
                e = std::move(lc);
                break;
            }
            case ExprKind::Slice: {
                auto& s = static_cast<SliceExpr&>(*e);
                if (s.lower) desugar_expr(s.lower, pre);
                if (s.upper) desugar_expr(s.upper, pre);
                if (s.step) desugar_expr(s.step, pre);
                // 切片里的 None 表示「这一端不设限」：xs[None:3] / xs[-2:None]。
                // 留成常量会被降级层当成 0。
                auto drop_none = [](ExprPtr& x) {
                    if (x && x->kind == ExprKind::Constant &&
                        static_cast<Constant*>(x.get())->ck == Constant::CK::None)
                        x.reset();
                };
                drop_none(s.lower);
                drop_none(s.upper);
                drop_none(s.step);
                break;
            }
            case ExprKind::Subscript: {
                auto& s = static_cast<Subscript&>(*e);
                desugar_expr(s.value, pre);
                desugar_expr(s.slice, pre);
                // xs[slice(a, b, c)] → xs[a:b:c]：切片本身在 PyAdamas 里是
                // 语法层的，没有运行期 slice 对象；这里把直接调用的写法
                // 折成同样的形状，typecheck/lower 完全不用改。
                // slice() 当独立值用仍然不支持（降级层会明确报错）。
                if (allow_slice_ && s.slice && s.slice->kind == ExprKind::Call) {
                    auto& call = static_cast<Call&>(*s.slice);
                    auto* fn = dynamic_cast<Name*>(call.func.get());
                    bool plain = fn && fn->id == "slice" && call.keywords.empty() &&
                                 call.args.size() >= 1 && call.args.size() <= 3;
                    for (auto& a : call.args)
                        if (a->kind == ExprKind::Starred) plain = false;
                    if (plain) {
                        auto sl = std::make_unique<SliceExpr>();
                        sl->line = call.line;
                        sl->col = call.col;
                        auto take = [](ExprPtr& x) -> ExprPtr {
                            if (!x) return nullptr;
                            if (x->kind == ExprKind::Constant &&
                                static_cast<Constant*>(x.get())->ck == Constant::CK::None)
                                return nullptr;
                            return std::move(x);
                        };
                        if (call.args.size() == 1) {
                            sl->upper = take(call.args[0]);
                        } else {
                            sl->lower = take(call.args[0]);
                            sl->upper = take(call.args[1]);
                            if (call.args.size() == 3) sl->step = take(call.args[2]);
                        }
                        s.slice = std::move(sl);
                    }
                }
                break;
            }
            case ExprKind::Attribute:
                desugar_expr(static_cast<Attribute&>(*e).value, pre);
                break;
            case ExprKind::Comprehension: {
                auto& c = static_cast<Comprehension&>(*e);
                desugar_expr(c.target, pre);
                desugar_expr(c.iter, pre);
                desugar_exprs(c.ifs, pre);
                break;
            }
            case ExprKind::ListComp: {
                auto& c = static_cast<ListComp&>(*e);
                if (has_lambda(e.get()) && !any_async_gen(*e)) {
                    e = as_ctor_genexp(e, "list", std::move(c.elt),
                                       std::move(c.generators));
                    desugar_expr(e, pre);
                    break;
                }
                desugar_expr(c.elt, pre);
                desugar_exprs(c.generators, pre);
                break;
            }
            case ExprKind::SetComp: {
                auto& c = static_cast<SetComp&>(*e);
                if (has_lambda(e.get()) && !any_async_gen(*e)) {
                    e = as_ctor_genexp(e, "set", std::move(c.elt),
                                       std::move(c.generators));
                    desugar_expr(e, pre);
                    break;
                }
                desugar_expr(c.elt, pre);
                desugar_exprs(c.generators, pre);
                break;
            }
            case ExprKind::GeneratorExp:
                desugar_genexpr(static_cast<GeneratorExp&>(*e), e, pre);
                break;
            case ExprKind::DictComp: {
                auto& c = static_cast<DictComp&>(*e);
                if (has_lambda(e.get()) && !any_async_gen(*e)) {
                    auto tup = std::make_unique<TupleExpr>();
                    tup->line = c.key->line;
                    tup->col = c.key->col;
                    tup->elts.push_back(std::move(c.key));
                    tup->elts.push_back(std::move(c.value));
                    e = as_ctor_genexp(e, "dict", std::move(tup),
                                       std::move(c.generators));
                    desugar_expr(e, pre);
                    break;
                }
                desugar_expr(c.key, pre);
                desugar_expr(c.value, pre);
                desugar_exprs(c.generators, pre);
                break;
            }
            case ExprKind::IfExp: {
                auto& i = static_cast<IfExp&>(*e);
                desugar_expr(i.test, pre);
                desugar_expr(i.body, pre);
                desugar_expr(i.orelse, pre);
                break;
            }
            case ExprKind::Starred:
                desugar_expr(static_cast<Starred&>(*e).value, pre);
                break;
            case ExprKind::NamedExpr: {
                auto& n = static_cast<NamedExpr&>(*e);
                desugar_expr(n.target, pre);
                desugar_expr(n.value, pre);
                break;
            }
            case ExprKind::Await:
                desugar_expr(static_cast<Await&>(*e).value, pre);
                break;
            case ExprKind::Yield: {
                auto& y = static_cast<Yield&>(*e);
                if (y.value) desugar_expr(y.value, pre);
                break;
            }
            case ExprKind::YieldFrom:
                desugar_expr(static_cast<YieldFrom&>(*e).value, pre);
                break;
            case ExprKind::Lambda:
                break;  // 上面已经处理
        }
    }

    void desugar_stmt(Stmt& s, std::vector<StmtPtr>& pre, bool class_body) {
        switch (s.kind) {
            case StmtKind::CImport:
                break;
            case StmtKind::StructDef:
                break;  // 值类型声明，无需脱糖
            case StmtKind::Expr:
                if (!class_body) desugar_expr(static_cast<ExprStmt&>(s).value, pre);
                break;
            case StmtKind::Assign: {
                auto& a = static_cast<Assign&>(s);
                if (!class_body) {
                    desugar_exprs(a.targets, pre);
                    // M4（0.912）：`self.cb = lambda ...`：用类体字段标注推断 lambda。
                    const Expr* ann = nullptr;
                    if (a.targets.size() == 1 && a.value) {
                        if (auto* at = dynamic_cast<Attribute*>(a.targets[0].get())) {
                            if (auto* rn = dynamic_cast<Name*>(at->value.get());
                                rn && rn->id == current_self_name())
                                ann = current_class_field_ann(at->attr);
                        }
                    }
                    if (ann && a.value->kind == ExprKind::Lambda)
                        pending_lambda_ann_ = desugar_annot::callable_param_clones(ann);
                    else if (ann && (a.value->kind == ExprKind::List ||
                                     a.value->kind == ExprKind::Tuple)) {
                        Expr* inner = desugar_annot::container_elem_annotation(ann);
                        auto& elts = (a.value->kind == ExprKind::List)
                                         ? static_cast<ListExpr&>(*a.value).elts
                                         : static_cast<TupleExpr&>(*a.value).elts;
                        for (auto& el : elts) {
                            if (inner && el && el->kind == ExprKind::Lambda)
                                pending_lambda_ann_ = desugar_annot::callable_param_clones(inner);
                            desugar_expr(el, pre);
                            pending_lambda_ann_.clear();
                        }
                        desugar_expr(a.value, pre);
                        break;
                    }
                    desugar_expr(a.value, pre);
                    pending_lambda_ann_.clear();
                }
                break;
            }
            case StmtKind::AugAssign: {
                auto& a = static_cast<AugAssign&>(s);
                if (!class_body) {
                    desugar_expr(a.target, pre);
                    desugar_expr(a.value, pre);
                }
                break;
            }
            case StmtKind::AnnAssign: {
                auto& a = static_cast<AnnAssign&>(s);
                if (!class_body && a.value) {
                    // `x: big = <全常量整数表达式>`：在 int 域里算会回绕，
                    // 这里按精确值折成 CK::Big 字面量（见上面的说明）。
                    if (ann_is_big(a.annotation)) {
                        __int128 v = 0;
                        bool any_i64 = false;
                        std::string dec;
                        int st = fold_int_const(a.value.get(), v, any_i64, &dec);
                        if (st == 2 && !dec.empty()) {
                            // __int128 装不下，但十进制串算出来了：直接当 big 字面量。
                            auto c = std::make_unique<Constant>();
                            c->line = a.value->line;
                            c->col = a.value->col;
                            c->ck = Constant::CK::Big;
                            c->s = dec;
                            a.value = std::move(c);
                        } else if (st == 1) {
                            // 结果超出 int64，**或者**求值途中有子表达式超出 int64
                            // （`2 ** 70 // 2 ** 69` 结果虽小，但子式会在运行期回绕）。
                            auto c = std::make_unique<Constant>();
                            c->line = a.value->line;
                            c->col = a.value->col;
                            c->ck = Constant::CK::Big;
                            c->s = i128_to_dec(v < 0 ? -v : v);
                            if (v < 0) {
                                auto neg = std::make_unique<UnaryOp>();
                                neg->line = c->line;
                                neg->col = c->col;
                                neg->op = Tok::MINUS;
                                neg->operand = std::move(c);
                                a.value = std::move(neg);
                            } else {
                                a.value = std::move(c);
                            }
                        }
                    }
                    if (a.value->kind == ExprKind::Lambda) {
                        pending_lambda_ann_ = desugar_annot::callable_param_clones(a.annotation.get());
                        desugar_expr(a.value, pre);
                        pending_lambda_ann_.clear();
                    } else if (a.value->kind == ExprKind::List ||
                               a.value->kind == ExprKind::Tuple) {
                        Expr* inner = desugar_annot::container_elem_annotation(a.annotation.get());
                        auto& elts = (a.value->kind == ExprKind::List)
                                         ? static_cast<ListExpr&>(*a.value).elts
                                         : static_cast<TupleExpr&>(*a.value).elts;
                        for (auto& el : elts) {
                            if (inner && el && el->kind == ExprKind::Lambda)
                                pending_lambda_ann_ = desugar_annot::callable_param_clones(inner);
                            desugar_expr(el, pre);
                            pending_lambda_ann_.clear();
                        }
                    } else {
                        desugar_expr(a.value, pre);
                    }
                }
                break;
            }
            case StmtKind::Return: {
                auto& r = static_cast<Return&>(s);
                // M4（0.911）：`def g() -> Callable[...]: return lambda ...`
                if (r.value && r.value->kind == ExprKind::Lambda && !fn_stack_.empty()) {
                    FunctionDef* cur = fn_stack_.back();
                    if (cur && cur->returns)
                        pending_lambda_ann_ = desugar_annot::callable_param_clones(cur->returns.get());
                }
                if (r.value) desugar_expr(r.value, pre);
                pending_lambda_ann_.clear();
                break;
            }
            case StmtKind::If: {
                auto& f = static_cast<If&>(s);
                for (auto& b : f.branches) {
                    if (!class_body) desugar_expr(b.cond, pre);
                    desugar_body(b.body, class_body);
                }
                desugar_body(f.orelse, class_body);
                break;
            }
            case StmtKind::While: {
                auto& w = static_cast<While&>(s);
                if (!class_body) desugar_expr(w.cond, pre);
                desugar_body(w.body, class_body);
                desugar_body(w.orelse, class_body);
                break;
            }
            case StmtKind::For: {
                auto& f = static_cast<For&>(s);
                if (!class_body) {
                    desugar_expr(f.target, pre);
                    desugar_expr(f.iter, pre);
                }
                desugar_body(f.body, class_body);
                desugar_body(f.orelse, class_body);
                break;
            }
            case StmtKind::FunctionDef: {
                auto& f = static_cast<FunctionDef&>(s);
                if (!class_body) {
                    desugar_exprs(f.decorators, pre);
                    desugar_arguments(f.args, pre);
                    if (f.returns) desugar_expr(f.returns, pre);
                }
                // 函数体里绑定了 range 的话，体里的生成器表达式看到的可能
                // 不是内建 range：这一层先记下来，宁可少改写也不误改。
                bool saved_range = allow_range_;
                allow_range_ = allow_range_ && !body_binds(f.body, "range");
                fn_stack_.push_back(&f);
                desugar_body(f.body, false);
                fn_stack_.pop_back();
                allow_range_ = saved_range;
                break;
            }
            case StmtKind::ClassDef: {
                auto& c = static_cast<ClassDef&>(s);
                desugar_exprs(c.bases, pre);
                for (auto& k : c.keywords) desugar_expr(k.value, pre);
                desugar_exprs(c.decorators, pre);
                std::unordered_map<std::string, const Expr*> fields;
                for (auto& bs : c.body) {
                    if (!bs || bs->kind != StmtKind::AnnAssign) continue;
                    auto& aa = static_cast<AnnAssign&>(*bs);
                    auto* fn = dynamic_cast<Name*>(aa.target.get());
                    if (fn) fields[fn->id] = aa.annotation.get();
                }
                class_fields_.push_back(std::move(fields));
                desugar_body(c.body, true);
                class_fields_.pop_back();
                break;
            }
            case StmtKind::Try: {
                auto& t = static_cast<Try&>(s);
                desugar_body(t.body, class_body);
                for (auto& h : t.handlers) {
                    if (h.type) desugar_expr(h.type, pre);
                    desugar_body(h.body, class_body);
                }
                desugar_body(t.orelse, class_body);
                desugar_body(t.finalbody, class_body);
                break;
            }
            case StmtKind::With: {
                auto& w = static_cast<With&>(s);
                for (auto& it : w.items) {
                    desugar_expr(it.context, pre);
                    if (it.optional_vars) desugar_expr(it.optional_vars, pre);
                }
                desugar_body(w.body, class_body);
                break;
            }
            case StmtKind::Raise: {
                auto& r = static_cast<Raise&>(s);
                if (r.exc) desugar_expr(r.exc, pre);
                if (r.cause) desugar_expr(r.cause, pre);
                break;
            }
            case StmtKind::Assert: {
                auto& a = static_cast<Assert&>(s);
                desugar_expr(a.test, pre);
                if (a.msg) desugar_expr(a.msg, pre);
                break;
            }
            case StmtKind::Delete:
                desugar_exprs(static_cast<Delete&>(s).targets, pre);
                break;
            case StmtKind::Match: {
                auto& m = static_cast<Match&>(s);
                desugar_expr(m.subject, pre);
                for (auto& c : m.cases) {
                    if (c.guard) desugar_expr(c.guard, pre);
                    desugar_body(c.body, class_body);
                }
                break;
            }
            case StmtKind::Break:
            case StmtKind::Continue:
            case StmtKind::Pass:
            case StmtKind::Import:
            case StmtKind::ImportFrom:
            case StmtKind::Global:
            case StmtKind::Nonlocal:
                break;
        }
    }
};

}  // namespace

void desugar_lambdas(Module& m) {
    Desugarer d;
    d.run(m);
}

}  // namespace pyadamas
