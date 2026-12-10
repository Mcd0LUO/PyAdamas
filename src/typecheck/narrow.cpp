// typecheck/stmt.cpp —— 语句类型检查：控制流、try/with、赋值与解包
#include "typecheck/typecheck.h"

#include <filesystem>
#include <set>

#include "model/module_info.h"
#include "common/pa_format.h"


namespace pyadamas {

// 流窄化（if/isinstance/None 判定）：条件到类型的推导

bool TypeChecker::maybe_none(const Expr* e, const TypePtr& t, int line, int col) {
    if (!t || t->kind != TyKind::Optional) return false;
    if (auto* n = e ? dynamic_cast<const Name*>(e) : nullptr)
        err(line, col, pa_format("'{}' may be None here; check it first "
                                   "(if {} is not None:) or use assert",
                                   n->id, n->id));
    else
        err(line, col, "this value may be None here; check it first "
                        "(if x is not None:) or use assert");
    return true;
}

// 从条件表达式里取「可窄化的名字」：裸名字，或 walrus 的被赋值目标
// （`if (n := d.get(k)) is not None:` 之后要窄化的是 n）。
Name* TypeChecker::narrow_name_of(Expr* e) {
    if (!e) return nullptr;
    if (auto* n = dynamic_cast<Name*>(e)) return n;
    if (auto* w = dynamic_cast<NamedExpr*>(e))
        return w->target ? dynamic_cast<Name*>(w->target.get()) : nullptr;
    return nullptr;
}

std::vector<TypeChecker::Narrowing> TypeChecker::narrow_all(Expr& cond, bool truthy) {
    std::vector<Narrowing> out;
    // `A and B` 为真 ⇒ A、B 都为真（短路窄化要叠加）；`A or B` 为假 ⇒ 两者都假。
    if (cond.kind == ExprKind::BoolOp) {
        auto& b = static_cast<BoolOp&>(cond);
        const bool conj = b.op == Tok::KW_AND;
        if (conj == truthy) {
            for (auto& v : b.values) {
                auto sub = narrow_all(*v, truthy);
                for (auto& n : sub) out.push_back(n);
            }
            return out;
        }
        return out;  // 混合极性（and 为假 / or 为真）不窄化，保守
    }
    auto one = narrow_on(cond, truthy);
    if (one.sym) out.push_back(one);
    return out;
}

// 内置类型的 isinstance 窄化（`isinstance(o, int/str/float/list/...)`）。
//
// 以前只认用户类（narrow_isinstance 需要 ClassInfo），内置类型的 isinstance
// **完全不窄化**：`if isinstance(o, int): return` 之后的 o 仍是 `int | str`。
// 0.529 的 P0-D 于是让降级层按「唯一命中方法」的启发式挑成员来兜底
// （tests/run/isinstance_neg_branch.py 就是这类形状），那条启发式对真·多类
// 联合是静默错值（0.679 审计 r13/r15）。补上按 TyKind 的收窄之后，降级层
// 可以只对「非 None 成员恰好一个」的形态静态选型。
namespace {
bool builtin_kind_matches(const TypePtr& m, const TypePtr& want) {
    if (!m || !want) return false;
    switch (want->kind) {
        // CPython：bool 是 int 的子类；定宽整数也是 int。
        case TyKind::Int:
            return m->kind == TyKind::Int || m->kind == TyKind::Bool || is_fixed_int(m);
        case TyKind::Bool: return m->kind == TyKind::Bool;
        case TyKind::Float: return m->kind == TyKind::Float;
        case TyKind::Str: return m->kind == TyKind::Str;
        case TyKind::Bytes: return m->kind == TyKind::Bytes;
        case TyKind::Complex: return m->kind == TyKind::Complex;
        case TyKind::List: return m->kind == TyKind::List;
        case TyKind::Dict: return m->kind == TyKind::Dict;
        case TyKind::Tuple: return m->kind == TyKind::Tuple;
        case TyKind::Set: return m->kind == TyKind::Set;
        default: return false;
    }
}
}  // namespace

// 真值分支留下 kind 兼容的成员（并去掉 None）；假值分支去掉它们。
// 判不准（没有命中 / 去掉就空）返回 nullptr，保持原类型。
static TypePtr narrow_isinstance_builtin(const TypePtr& t, const TypePtr& want, bool truthy) {
    if (!t || !want) return nullptr;
    std::vector<TypePtr> members;
    bool optional = false;
    if (t->kind == TyKind::Optional) {
        optional = true;
        if (t->sub.empty() || !t->sub[0]) return nullptr;
        union_flatten(t->sub[0], members);
    } else if (is_union_ty(t)) {
        union_flatten(t, members);
    } else {
        members.push_back(t);
    }
    if (members.empty()) return nullptr;
    std::vector<TypePtr> keep;
    int hits = 0;
    for (auto& m : members) {
        const bool hit = builtin_kind_matches(m, want);
        if (hit) ++hits;
        if (truthy ? hit : !hit) keep.push_back(m);
    }
    if (hits == 0) return nullptr;              // 联合里没有这种内置类型：不动
    if (!truthy && keep.empty()) return nullptr;  // 去掉就空：不动（保守）
    TypePtr acc = nullptr;
    for (auto& m : keep) acc = acc ? mk_union(acc, m) : m;
    if (!acc) return nullptr;
    // 真值分支一定非 None；假值分支在 Optional 上保留 Optional 包装。
    if (truthy || !optional) return acc;
    return mk_optional(acc);
}

// isinstance 窄化：真值分支取 cls（联合里必须至少有一个与之兼容的类成员），
// 假值分支把「cls 或其子类」的成员去掉。判不准返回 nullptr（保持原类型）。
TypePtr TypeChecker::narrow_isinstance(const TypePtr& t, const ClassInfo* cls, bool truthy) {
    if (!t || !cls) return nullptr;
    std::vector<TypePtr> members;
    bool optional = false;
    if (t->kind == TyKind::Optional) {
        optional = true;
        if (t->sub.empty() || !t->sub[0]) return nullptr;
        union_flatten(t->sub[0], members);
    } else if (is_union_ty(t)) {
        union_flatten(t, members);
    } else {
        members.push_back(t);
    }
    if (members.empty()) return nullptr;
    auto exactly = [&](const TypePtr& m) {
        if (!m || m->kind != TyKind::Class || !m->cls) return false;
        return m->cls == cls || m->cls->is_subclass_of(cls);
    };
    auto compat = [&](const TypePtr& m) {
        if (!m) return false;
        /* 0.859：unknown 接收者（未标注形参等）在 isinstance 真值分支可以安全收窄到类。
           运行期 guard 保证「进入真值分支的值就是 cls 的实例」，静态上原来只是 unknown；
           不收窄的话降级层看到 unknown 会报 "method ... is not supported by the code
           generator yet"（跨模块链 m3 -> m4 -> 入口 的最小复现，BUG_XMOD_METHOD.md）。 */
        if (m->kind == TyKind::Unknown) return true;
        if (m->kind != TyKind::Class || !m->cls) return false;
        return m->cls == cls || m->cls->is_subclass_of(cls) || cls->is_subclass_of(m->cls);
    };
    if (truthy) {
        bool any = false;
        for (auto& m : members)
            if (compat(m)) any = true;
        if (!any) return nullptr;  // 联合里没有这个类：判不准，不动
        return mk_class(const_cast<ClassInfo*>(cls));
    }
    std::vector<TypePtr> keep;
    bool removed = false;
    for (auto& m : members) {
        if (exactly(m)) {
            removed = true;
            continue;
        }
        keep.push_back(m);
    }
    if (!removed || keep.empty()) return nullptr;  // 去掉就空了：判不准
    TypePtr acc = nullptr;
    for (auto& m : keep) acc = acc ? mk_union(acc, m) : m;
    if (!acc) return nullptr;
    return optional ? mk_optional(acc) : acc;
}

// 0.861：下标收窄的键——认「名字[整型/布尔常量]」（xs[0]、xs[-1]）与「名字[变量]」
// （xs[j]；numpy 的 condlist[j].tolist() if isinstance(condlist[j], ndarray) 就是这种）。
// 这个 key 和属性收窄（attr_refine_）同一套作用域/恢复语义：条件真值分支内生效，
// 出块恢复；切片/属性链基址不建键（判不准就不窄化）。
bool TypeChecker::sub_refine_key(const Subscript& s, std::string& key) {
    auto* bn = dynamic_cast<Name*>(s.value.get());
    if (!bn || !s.slice) return false;
    if (auto* c = dynamic_cast<Constant*>(s.slice.get())) {
        if (c->ck == Constant::CK::Int)
            key = bn->id + "[" + std::to_string(c->i) + "]";
        else if (c->ck == Constant::CK::Bool)
            key = bn->id + "[" + (c->b ? "1" : "0") + "]";
        else
            return false;
        return true;
    }
    if (auto* ix = dynamic_cast<Name*>(s.slice.get())) {
        key = bn->id + "[" + ix->id + "]";
        return true;
    }
    return false;
}

TypeChecker::Narrowing TypeChecker::narrow_on(Expr& cond, bool truthy) {
        // 真值分支去 None。0.563：`ptr[T]` 就是 Optional[int]+celem，收窄不能
        // 拆成纯 int（否则 p[i] 报 "int 不可下标"）；形状原样保留，运行期
        // guard_not_none 照旧检查 —— strip_none 已经处理这条。
        auto non_none = [](const TypePtr& t) -> TypePtr {
            if (!t) return t;
            if (t->kind == TyKind::None) return t_unknown();  // 分支实际不可达
            TypePtr s = strip_none(t);
            return s ? s : t_unknown();
        };
        // 「v 就是 None」分支的收窄（PYADAMAS_NARROW_FLOW）：只对 Optional /
        // 含 None 成员的联合认。具体类型（甚至标注成非可空的）**不**收窄 ——
        // CPython 代码里有防御性的 `if x is None:`，别把分支体变成一片错误。
        auto none_only = [](const TypePtr& t) -> TypePtr {
            if (!t) return nullptr;
            if (t->kind == TyKind::Optional) {
                if (t->celem != CKind::None || !t->cdims.empty()) return nullptr;
                return t_none();
            }
            if (is_union_ty(t)) {
                for (auto& m : t->sub)
                    if (m && m->kind == TyKind::None) return t_none();
                return nullptr;
            }
            return nullptr;
        };
        auto is_none_const = [](Expr* e) {
            auto* c = dynamic_cast<Constant*>(e);
            return c && c->ck == Constant::CK::None;
        };

        if (cond.kind == ExprKind::UnaryOp) {
            auto& u = static_cast<UnaryOp&>(cond);
            if (u.op == Tok::KW_NOT) return narrow_on(*u.operand, !truthy);
        }
        if (cond.kind == ExprKind::Compare) {
            auto& c = static_cast<Compare&>(cond);
            if (c.ops.size() == 1) {
                // `(n := expr) is not None`：walrus 也应该被窄化 —— 参与判断的
                // 是**被赋名的那个变量**（graphlib 的 nodeinfo 就是这种写法）。
                Name* name = narrow_name_of(c.left.get());
                bool none_right = is_none_const(c.comparators[0].get());
                if (!name && is_none_const(c.left.get()))
                    name = narrow_name_of(c.comparators[0].get());
                if (!name) {
                    // 属性收窄：`if self.x is not None:` → 之后 `self.x.foo()`。
                    // 只认单层「名字.属性」，键 action 存 attr_refine_。
                    Expr* oe = none_right ? c.left.get() : c.comparators[0].get();
                    auto* at = dynamic_cast<Attribute*>(oe);
                    auto* bn = at ? dynamic_cast<Name*>(at->value.get()) : nullptr;
                    if (at && bn) {
                        bool is_not2 = c.ops[0] == CmpOp::IsNot;
                        if (is_not2 != truthy) return {};
                        TypePtr cur = expr(*at);
                        Narrowing n;
                        n.akey = bn->id + "." + at->attr;
                        auto it2 = attr_refine_.find(n.akey);
                        n.had_old = it2 != attr_refine_.end();
                        n.old = n.had_old ? it2->second : nullptr;
                        n.now = non_none(cur);
                        attr_refine_[n.akey] = n.now;
                        return n;
                    }
                }
                if (name && (none_right || is_none_const(c.left.get()))) {
                    // is not None 方向（非 None 分支）从 0.498 就有；
                    // is None 方向（PYADAMAS_NARROW_FLOW）把变量落到 None 类型：
                    //     v = d.get(k)          # v: list[int] | None
                    //     if v is None:
                    //         v = [0]           # 分支内 v 是 None → 赋值换类型
                    //     len(v)                # 合并后 v: list[int]
                    // 原来「is None」分支完全不动类型，赋值又只是把 Optional
                    // 保持住，分支合并 join(Optional, list) 还是 Optional
                    // （tools/audit_dict_writes.py 的 13 条 "may be None" 就是这形状）。
                    bool is_not = c.ops[0] == CmpOp::IsNot;
                    Symbol* sym = lookup(name->id);
                    if (!sym) return {};
                    const bool is_cmp = c.ops[0] == CmpOp::Is || c.ops[0] == CmpOp::IsNot;
                    if (is_not == truthy) {
                        Narrowing n{};
                        n.sym = sym;
                        n.old = sym->ty;
                        n.now = nullptr;
                        sym->ty = non_none(sym->ty);
                        n.now = sym->ty;
                        return n;
                    }
                    if (!narrow_flow_on() || !is_cmp) return {};
                    TypePtr only = none_only(sym->ty);
                    if (!only || type_eq(only, sym->ty)) return {};
                    Narrowing n{};
                    n.sym = sym;
                    n.old = sym->ty;
                    sym->ty = only;
                    n.now = only;
                    return n;
                }
            }
        }
        // isinstance(x, T)：真值分支把联合收窄成 T，假值分支把 T 去掉。
        // T 可以是用户类（narrow_isinstance）或内置类型（按 TyKind 收窄，
        // `isinstance(o, int)` 之后 o: int|str → int / str）。元组形式与属性
        // 目标仍不窄化（保守：判不准就不动，避免误杀）。
        if (cond.kind == ExprKind::Call) {
            auto& call = static_cast<Call&>(cond);
            auto* cfn = dynamic_cast<Name*>(call.func.get());
            if (cfn && cfn->id == "isinstance" && !lookup("isinstance") &&
                call.keywords.empty() && call.args.size() == 2) {
                Name* tgt = narrow_name_of(call.args[0].get());
                TypePtr ct = expr(*call.args[1]);
                const ClassInfo* cls = nullptr;
                if (ct && ct->kind == TyKind::ClassObj && !ct->sub.empty() && ct->sub[0] &&
                    ct->sub[0]->kind == TyKind::Class)
                    cls = ct->sub[0]->cls;
                // 内置类型名（int/str/float/...）是 TypeObj：按 kind 窄化联合。
                TypePtr want_builtin;
                if (!cls && ct && ct->kind == TyKind::TypeObj && !ct->sub.empty())
                    want_builtin = ct->sub[0];
                Symbol* sym = tgt ? lookup(tgt->id) : nullptr;
                if (sym && sym->ty && (cls || want_builtin)) {
                    TypePtr narrowed = cls ? narrow_isinstance(sym->ty, cls, truthy)
                                           : narrow_isinstance_builtin(sym->ty, want_builtin,
                                                                       truthy);
                    if (narrowed && !type_eq(narrowed, sym->ty)) {
                        Narrowing n{};
                        n.sym = sym;
                        n.old = sym->ty;
                        sym->ty = narrowed;
                        n.now = narrowed;
                        return n;
                    }
                }
                if (!tgt) {
                    // 0.861：下标表达式收窄 `if isinstance(xs[0], Box): xs[0].get()`。
                    // 同一 AST 节点不会重复出现（条件里一个、body 里另一个），所以按
                    // 「名字[常量下标]」做键，body 里再求同一个下标时查这张表。
                    auto* sub = dynamic_cast<Subscript*>(call.args[0].get());
                    std::string key;
                    if (sub && sub_refine_key(*sub, key)) {
                        TypePtr cur = expr(*sub);
                        TypePtr narrowed =
                            cls ? narrow_isinstance(cur, cls, truthy)
                                : narrow_isinstance_builtin(cur, want_builtin, truthy);
                        if (narrowed && !type_eq(narrowed, cur)) {
                            Narrowing n{};
                            n.skey = key;
                            n.now = narrowed;   // elif 重放要用（restore 不看 now）
                            auto oi = sub_refine_.find(key);
                            n.s_had_old = oi != sub_refine_.end();
                            n.sold = n.s_had_old ? oi->second : nullptr;
                            sub_refine_[key] = narrowed;
                            return n;
                        }
                    }
                }
            }
        }
        if ((cond.kind == ExprKind::Name || cond.kind == ExprKind::NamedExpr) && truthy) {
            Name* nn = narrow_name_of(&cond);
            if (!nn) return {};
            auto& n = *nn;
            if (Symbol* sym = lookup(n.id)) {
                Narrowing r{};
                r.sym = sym;
                r.old = sym->ty;
                r.now = nullptr;
                sym->ty = non_none(sym->ty);
                r.now = sym->ty;
                return r;
            }
        }
        return {};
    }

    void TypeChecker::restore_narrowing(const Narrowing& n) {
        if (!n.skey.empty()) {
            if (n.s_had_old) sub_refine_[n.skey] = n.sold;
            else sub_refine_.erase(n.skey);
            return;
        }
        if (!n.akey.empty()) {
            if (n.had_old) attr_refine_[n.akey] = n.old;
            else attr_refine_.erase(n.akey);
            return;
        }
        // 块内可能已经重新赋值（类型变了），这时不该把类型恢复成收窄前的
        if (!n.sym || n.sym->ty != n.now) return;
        n.sym->ty = n.old;
    }


// ── PYADAMAS_NARROW_FALSY：假值守卫分支的赋值即定型 ──────────────────
// `if not v:` 的进入分支里，Optional[T] 的 v 可能是 None 也可能是空容器；
// 静态类型保持 T|None（保守：空容器的属性/方法照旧按容器检查，不误判成
// None），但分支内一旦赋值，槽里就是赋值的确切类型。没有这条，declare()
// 会把 T 并回 T|None，`if not v: v = [0]` 之后 len(v) 继续报 may be None
// （tools/*.py 的 shape；R12 已修 `is None` 方向，本条补假值方向）。
static bool ty_may_be_none(const TypePtr& t) {
    if (!t) return false;
    if (t->kind == TyKind::Optional || t->kind == TyKind::None) return true;
    if (is_union_ty(t))
        for (auto& m : t->sub)
            if (m && m->kind == TyKind::None) return true;
    return false;
}

void TypeChecker::collect_falsy_names(Expr& cond, bool truthy,
                                        std::vector<Name*>& out) {
    // 与 narrow_all 同一套极性规则：`A and B` 为真 / `A or B` 为假时，
    // 子条件按同一极性成立；`not A` 翻转极性；裸名字为假即该名字是假值。
    if (cond.kind == ExprKind::BoolOp) {
        auto& b = static_cast<BoolOp&>(cond);
        const bool conj = b.op == Tok::KW_AND;
        if (conj == truthy)
            for (auto& v : b.values) collect_falsy_names(*v, truthy, out);
        return;
    }
    if (cond.kind == ExprKind::UnaryOp) {
        auto& u = static_cast<UnaryOp&>(cond);
        if (u.op == Tok::KW_NOT) collect_falsy_names(*u.operand, !truthy, out);
        return;
    }
    if (!truthy) {
        if (Name* n = narrow_name_of(&cond)) out.push_back(n);
    }
}

std::vector<const Symbol*> TypeChecker::mark_falsy_flow(Expr& cond, bool truthy) {
    std::vector<const Symbol*> added;
    if (!narrow_falsy_on()) return added;
    std::vector<Name*> names;
    collect_falsy_names(cond, truthy, names);
    for (Name* n : names) {
        Symbol* s = lookup(n->id);
        if (!s || !ty_may_be_none(s->ty)) continue;
        if (falsy_flow_.insert(s).second) added.push_back(s);
    }
    return added;
}

void TypeChecker::unmark_falsy_flow(const std::vector<const Symbol*>& added) {
    for (const Symbol* s : added) falsy_flow_.erase(s);
}

}  // namespace pyadamas
