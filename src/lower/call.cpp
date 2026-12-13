// lower/call.cpp —— 调用降级：参数绑定、内置/方法/asyncio
#include "lower/impl.h"

#include <limits>
#include "common/pa_format.h"
#include <optional>
#include <unordered_set>
#include "typecheck/tc_query.h"

namespace pyadamas {

std::vector<VReg> Lowerer::bind_args(Call& c, const FuncInfoPtr& info, FunctionDef* defn) {
    std::vector<VReg> args;
    if (!info) {
        if (!c.keywords.empty()) {
            err(c.line, c.col, "keyword arguments require a known function signature");
            return args;
        }
        for (auto& a : c.args) {
            if (a->kind == ExprKind::Starred) {
                err(a->line, a->col, "'*args' is not supported by the code generator yet",
                    "E3001");
                continue;
            }
            VReg v = expr(*a);
            // 0.864：被调者静态类型 unknown（回调/lambda/跨模块未知签名）时，
            // 形参类型不可知。float 必须按 unknown 域装箱（CPYFLOAT），否则
            // 被调方把 double 位模式当整数/指针（BUG_XMOD_CALLBACK 的静默错值）。
            TypePtr vt = vreg_ty(v);
            // 0.926：int-tag-only 模式下裸 int 在 unknown 域仍按 legacy 语义解码，
            // 被调签名未知时**不能**再给实参打 tag——实际被调可能是静态 int 形参
            // （f: Any 收到 cbf(n:int) 时会把 tagged 当整数算出垃圾）。只保留 float 装箱。
            if (nanbox_int_tag_ && vt && vt->kind == TyKind::Unknown) {
                v = call_runtime(RtFn::AnyUntagValue, t_unknown(), {v});
            } else if (ir_is_float(vt)) {
                v = coerce(v, vt, t_unknown());
            }
            args.push_back(v);
        }
        return args;
    }

    size_t npos = info->pos.size();
    size_t nkw = info->kwonly.size();
    std::vector<VReg> bound(npos + nkw, kNoReg);

    // ── *args ────────────────────────────────────────────────
    // 变长实参在调用点打包成一个 list，作为最后一个（或倒数第二个）
    // 形参传进去；callee 里它就是一个普通 list 形参。
    TypePtr vty = info->varargs ? (info->vararg_ty ? info->vararg_ty : t_unknown()) : nullptr;
    TypePtr lty = info->varargs ? mk_list(vty) : nullptr;
    int vk = info->varargs ? list_kind_filled(lty) : 0;
    VReg vlist = kNoReg;
    auto vararg_list = [&]() -> VReg {
        if (vlist == kNoReg) {
            vlist = call_runtime(RtFn::ListNew, lty, {const_int(0), const_int(vk)});
            push_temp(vlist);
        }
        return vlist;
    };
    auto append_vararg = [&](VReg v, TypePtr vt) {
        v = coerce(v, vt, vty);
        retain_elem(v, vk);
        call_void(RtFn::ListAppend, {vararg_list(), v, heap_arg(vty)});
    };

    // 已知长度的 tuple 可以静态展开，即使 callee 没有 *args。
    auto is_fixed_tuple = [&](TypePtr t) {
        return t && t->kind == TyKind::Tuple && !t->variadic;
    };

    size_t pos_i = 0;
    for (auto& ap : c.args) {
        Expr& a = *ap;
        if (a.kind == ExprKind::Starred) {
            Expr& inner = *static_cast<Starred&>(a).value;
            TypePtr tt = tc_.type_of(&inner);
            if (is_fixed_tuple(tt)) {
                VReg tv = expr(inner);
                for (size_t j = 0; j < tt->sub.size(); ++j) {
                    TypePtr et = tt->sub[j];
                    Inst in;
                    in.op = IrOp::IndexLoad;
                    in.a = tv;
                    in.b = const_int(static_cast<int64_t>(j));
                    VReg ev = def(et, std::move(in));
                    if (pos_i < npos) {
                        bound[pos_i++] = ev;
                    } else if (info->varargs) {
                        append_vararg(ev, et);
                    } else {
                        err(a.line, a.col,
                            pa_format("too many positional arguments (expected at most {})", npos));
                        break;
                    }
                }
                continue;
            }
            if (pos_i < npos) {
                // 0.952：**泛型装饰器** `def wrap(*args): return f(*args)` —— 被调方
                // 有固定位置参数、实参来自 `*args` 列表时，静态地逐项取。
                //
                // 之前这里直接报「'*' cannot be expanded before the fixed positional
                // parameters are filled」，于是最经典的装饰器写法完全没法编译。
                //
                // 形状照 `aggregate.cpp` 的 `elem_at`：**先用列表的元素域读出来，
                // 再 coerce 到形参域**。上一版直接 `def(形参域)` 是错的 —— `*args`
                // 的元素域是 unknown，按标量 def 之后堆指针会被当整数，运行期段错误。
                VReg s = expr(inner);
                TypePtr st = tc_.type_of(&inner);
                if (!st || (st->kind != TyKind::List && st->kind != TyKind::Tuple &&
                            st->kind != TyKind::Unknown)) {
                    err(a.line, a.col,
                        pa_format("cannot expand '{}' before the fixed positional "
                                    "parameters",
                                    type_name(st)));
                    continue;
                }
                TypePtr ety = (st->sub.empty() || !st->sub[0]) ? t_unknown() : st->sub[0];
                size_t idx = 0;
                while (pos_i < npos) {
                    TypePtr pt = info->pos[pos_i].ty;
                    Inst ld;
                    ld.op = IrOp::IndexLoad;
                    ld.a = s;
                    ld.b = const_int(static_cast<int64_t>(idx));
                    VReg raw = def(ety, std::move(ld));
                    bound[pos_i++] = coerce(raw, ety, pt);
                    ++idx;
                }
                continue;
            }
            if (!info->varargs) {
                expr(inner);
                err(a.line, a.col,
                    pa_format("function '{}' does not accept a variable number of arguments",
                                info->name));
                continue;
            }
            VReg s = expr(inner);
            TypePtr st = tc_.type_of(&inner);
            if (st && st->kind == TyKind::Str) {
                VReg l = call_runtime(RtFn::StrToList, mk_list(t_str()), {s});
                push_temp(l);
                s = l;
            } else if (st && st->kind != TyKind::List && st->kind != TyKind::Tuple &&
                       st->kind != TyKind::Unknown) {
                err(a.line, a.col,
                    pa_format("cannot expand '{}' into '*args'", type_name(st)));
                continue;
            }
            // 元素级转换：ListExtend 是内存拷贝，不做 coerce。
            // `def f(*args: float)` + `f(*[1, 2])` 会把整数位模式直接塞进
            // list[float]（实测打印 1.5e-323）。list/tuple 元素类型不同就先提升。
            if (st && (st->kind == TyKind::List || st->kind == TyKind::Tuple) && vty &&
                !st->sub.empty() && st->sub[0] && st->sub[0]->kind != vty->kind) {
                VReg conv = promote_container(s, st, lty);
                if (conv != kNoReg) s = conv;
            }
            call_void(RtFn::ListExtend, {vararg_list(), s});
            continue;
        }
        // 0.908（C1）：形参是 float、实参是 unknown 返回值的调用 → 直接要 double。
        bool f64_arg_hint = false;
        if (pos_i < npos && pos_i < info->pos.size()) {
            TypePtr pt = strip_optional(info->pos[pos_i].ty);
            TypePtr rt = tc_.type_of(&a);
            if (pt && pt->kind == TyKind::Float && a.kind == ExprKind::Call &&
                (!rt || rt->kind == TyKind::Unknown)) {
                want_f64_ret_ = true;
                f64_arg_hint = true;
            }
        }
        VReg v = expr(a);
        want_f64_ret_ = false;
        TypePtr a_vt = tc_.type_of(&a);
        if (f64_arg_hint && vreg_ty(v) && vreg_ty(v)->kind == TyKind::Float) a_vt = vreg_ty(v);
        if (pos_i < npos) {
            bound[pos_i++] = v;
        } else if (info->varargs) {
            append_vararg(v, a_vt);
        } else {
            err(a.line, a.col,
                pa_format("too many positional arguments (expected at most {})", npos));
        }
    }

    // ── **kwargs ─────────────────────────────────────────────
    TypePtr kwty = info->kwargs ? (info->kwarg_ty ? info->kwarg_ty : t_unknown()) : nullptr;
    TypePtr kdty = info->kwargs ? mk_dict(t_str(), kwty) : nullptr;
    int kown = info->kwargs ? own_kind(kwty) : 0;
    VReg kwd = kNoReg;
    auto kwarg_dict = [&]() -> VReg {
        if (kwd == kNoReg) {
            kwd = call_runtime(RtFn::DictNew, kdty,
                               {const_int(1), const_int(1), const_int(kown),
                                const_int(-1), const_int(-1)});
            push_temp(kwd);
        }
        return kwd;
    };

    for (auto& k : c.keywords) {
        if (k.arg.empty()) {
            if (!info->kwargs) {
                expr(*k.value);
                err(k.value->line, k.value->col,
                    pa_format("'{}' does not accept '**kwargs'", info->name));
                continue;
            }
            VReg m = expr(*k.value);
            TypePtr mt = tc_.type_of(k.value.get());
            if (mt && mt->kind != TyKind::Dict && mt->kind != TyKind::Unknown) {
                err(k.value->line, k.value->col,
                    "cannot unpack a non-dict value into '**kwargs'");
                continue;
            }
            if (mt && mt->kind == TyKind::Dict && !mt->sub.empty() &&
                mt->sub[0]->kind != TyKind::Str && mt->sub[0]->kind != TyKind::Unknown) {
                err(k.value->line, k.value->col, "'**kwargs' keys must be strings");
                continue;
            }
            // 值类型跨数值域时逐键转换（0.631）：DictUpdate 是内存拷贝，
            // `def g(**kw: float)` + `d = {"a": 1}` 会把整数位模式当 double
            // （实测打印 a 5e-324）。dict[str,T] 的元素级转换 promote_container 支持。
            if (kwty && mt && mt->kind == TyKind::Dict && mt->sub.size() >= 2 &&
                mt->sub[1] && mt->sub[1]->kind != TyKind::Unknown &&
                mt->sub[1]->kind != kwty->kind) {
                TypePtr want_dict = mk_dict(t_str(), kwty);
                VReg conv = promote_container(m, mt, want_dict);
                if (conv == kNoReg) {
                    err(k.value->line, k.value->col,
                        pa_format("'**kwargs' element type '{}' does not match '{}' "
                                    "(element conversion is not supported here)",
                                    type_name(mt->sub[1]), type_name(kwty)), "E3001");
                    continue;
                }
                m = conv;
            }
            call_void(RtFn::DictUpdate, {kwarg_dict(), m});
            continue;
        }
        int idx = -1;
        for (size_t i = info->n_posonly; i < npos; ++i)
            if (info->pos[i].name == k.arg) idx = static_cast<int>(i);
        if (idx < 0) {
            for (size_t i = 0; i < nkw; ++i)
                if (info->kwonly[i].name == k.arg) idx = static_cast<int>(npos + i);
        }
        if (idx < 0) {
            if (info->kwargs) {
                VReg v = expr(*k.value);
                v = coerce(v, tc_.type_of(k.value.get()), kwty);
                retain_elem(v, kown);
                call_void(RtFn::DictSet, {kwarg_dict(), const_str(k.arg), v});
                continue;
            }
            err(k.value->line, k.value->col,
                pa_format("unexpected keyword argument '{}'", k.arg));
            continue;
        }
        if (bound[idx] != kNoReg) {
            err(k.value->line, k.value->col,
                pa_format("got multiple values for argument '{}'", k.arg));
            continue;
        }
        bound[idx] = expr(*k.value);
    }

    // 缺省参数：只支持字面量常量默认值
    auto lit_to_const = [](const LiteralValue& lv) {
        ConstVal cv;
        switch (lv.kind) {
            case LiteralValue::Kind::None: cv.ty = t_none(); break;
            case LiteralValue::Kind::Bool: cv.ty = t_bool(); cv.i = lv.b ? 1 : 0; break;
            case LiteralValue::Kind::Int: cv.ty = t_int(); cv.i = lv.i; break;
            case LiteralValue::Kind::Float: cv.ty = t_float(); cv.f = lv.f; break;
            case LiteralValue::Kind::Str: cv.ty = t_str(); cv.s = lv.s; break;
            case LiteralValue::Kind::Bytes: cv.ty = t_bytes(); cv.s = lv.s; break;
            case LiteralValue::Kind::Big: cv.ty = t_big(); cv.s = lv.s; break;
        }
        return cv;
    };
    auto default_of = [&](size_t pos_index) -> std::optional<ConstVal> {
        // 跨模块接口只有 default_lit，没有 AST。
        if (info && pos_index < info->pos.size() && info->pos[pos_index].default_lit)
            return lit_to_const(*info->pos[pos_index].default_lit);
        // 签名里的默认表达式优先：通过函数值 / lambda 调用时没有
        // FunctionDef 可查，只能靠 FuncInfo 带着的 AST 指针。
        if (info && pos_index < info->pos.size() && info->pos[pos_index].default_expr) {
            const Expr* de = info->pos[pos_index].default_expr;
            if (auto cv = as_const(de)) return cv;
            // 0.580：def f(a=_ONE) —— 模块级字面量常量编译期折叠
            if (de && de->kind == ExprKind::Name) {
                auto it = mod_state_.module_consts_.find(static_cast<const Name&>(*de).id);
                if (it != mod_state_.module_consts_.end()) return it->second;
            }
            return std::nullopt;
        }
        if (!defn) return std::nullopt;
        size_t nd = defn->args.defaults.size();
        if (pos_index + nd < npos) return std::nullopt;
        size_t di = pos_index - (npos - nd);
        if (di >= nd) return std::nullopt;
        return as_const(defn->args.defaults[di].get());
    };
    auto emit_const = [&](const ConstVal& cv) -> VReg {
        switch (cv.ty->kind) {
            case TyKind::None: return const_none();
            case TyKind::Bool: return const_bool(cv.i != 0);
            case TyKind::Int: return const_int(cv.i);
            case TyKind::Float: return const_float(cv.f);
            case TyKind::Str: return const_str(cv.s);
            case TyKind::Bytes: return const_bytes(cv.s);
            case TyKind::Big: return const_big(cv.s);
            default: return const_none();
        }
    };

    auto emit_default = [&](const Param& p, const ConstVal& cv) {
        // With **mapping or a callable signature we cannot refine, the
        // checker may not know which defaults are used. Check the final
        // representation before materializing an argument for this slot.
        if (ir_is_float(cv.ty) != ir_is_float(p.ty) &&
            !(ir_is_float(p.ty) && is_num(cv.ty)) && !is_unknown(p.ty)) {
            err(c.line, c.col, pa_format(
                "default for '{}' of '{}' has no compatible compiled parameter type",
                p.name, info->name));
            return const_none();
        }
        return emit_const(cv);
    };

    // R19：默认表达式是**当前模块的模块级全局名**时（def f(a=EXPECTED)，
    // EXPECTED 是 list/dict/tuple 这类非字面量值），调用点用 LoadGlobal 取值。
    // 此前这种形状显式 E3001 拒绝（只能内联字面量）。语义注意：CPython 在
    // def 时求值一次，这里在调用点读全局；只有「同名全局在 def 之后、调用之前
    // 被重新绑定」才有差异，而这种形状此前根本编不过，不会改变既有的可编程序。
    // 只认当前模块（mod_state_.global_ids_）：跨模块接口只序列化 default_lit，
    // 不携带 default_expr，所以不会把别处的全局名误解析到本模块。
    auto emit_default_global = [&](const Expr* de) -> VReg {
        if (!de || de->kind != ExprKind::Name) return kNoReg;
        const std::string& nm = static_cast<const Name&>(*de).id;
        if (mod_state_.global_ids_.find(nm) == mod_state_.global_ids_.end()) return kNoReg;
        return expr(const_cast<Expr&>(*de));
    };

    for (size_t i = 0; i < npos; ++i) {
        if (bound[i] != kNoReg) continue;
        if (!info->pos[i].has_default) {
            err(c.line, c.col,
                pa_format("missing required argument '{}'", info->pos[i].name));
            bound[i] = const_none();
            continue;
        }
        auto cv = default_of(i);
        if (!cv) {
            VReg g = kNoReg;
            if (info && i < info->pos.size()) g = emit_default_global(info->pos[i].default_expr);
            if (g == kNoReg && defn) {
                size_t nd = defn->args.defaults.size();
                if (i + nd >= npos) g = emit_default_global(defn->args.defaults[i - (npos - nd)].get());
            }
            if (g != kNoReg) {
                bound[i] = g;
                continue;
            }
            err(c.line, c.col,
                pa_format("default value of '{}' is not a literal constant; "
                            "the code generator cannot fill it in yet",
                            info->pos[i].name), "E3001");
            bound[i] = const_none();
            continue;
        }
        bound[i] = emit_default(info->pos[i], *cv);
    }
    for (size_t i = 0; i < nkw; ++i) {
        size_t bi = npos + i;
        if (bound[bi] != kNoReg) continue;
        if (!info->kwonly[i].has_default) {
            err(c.line, c.col,
                pa_format("missing required keyword argument '{}'", info->kwonly[i].name));
            bound[bi] = const_none();
            continue;
        }
        // kwonly 默认值：签名里带了默认值就直接用，否则回退到 def。
        std::optional<ConstVal> cv;
        if (info && i < info->kwonly.size() && info->kwonly[i].default_lit)
            cv = lit_to_const(*info->kwonly[i].default_lit);
        if (!cv && info && i < info->kwonly.size() && info->kwonly[i].default_expr) {
            const Expr* de = info->kwonly[i].default_expr;
            cv = as_const(de);
            if (!cv && de && de->kind == ExprKind::Name) {
                auto it = mod_state_.module_consts_.find(static_cast<const Name&>(*de).id);
                if (it != mod_state_.module_consts_.end()) cv = it->second;
            }
        }
        if (!cv && defn && i < defn->args.kw_defaults.size() && defn->args.kw_defaults[i])
            cv = as_const(defn->args.kw_defaults[i].get());
        if (!cv) {
            VReg g = kNoReg;
            if (info && i < info->kwonly.size()) g = emit_default_global(info->kwonly[i].default_expr);
            if (g == kNoReg && defn && i < defn->args.kw_defaults.size())
                g = emit_default_global(defn->args.kw_defaults[i].get());
            if (g != kNoReg) {
                bound[bi] = g;
                continue;
            }
            err(c.line, c.col,
                pa_format("default value of '{}' is not a literal constant", info->kwonly[i].name));
            bound[bi] = const_none();
            continue;
        }
        bound[bi] = emit_default(info->kwonly[i], *cv);
    }

    args = std::move(bound);
    // 实参按形参类型做数值转换：`def f(x: float)` 传 int 进来要变成 double，
    // 否则形参槽里躺的是整数位模式。
    for (size_t i = 0; i < args.size() && i < npos + nkw; ++i) {
        TypePtr want = i < npos ? info->pos[i].ty : info->kwonly[i - npos].ty;
        if (args[i] == kNoReg) continue;
        TypePtr from = vreg_ty(args[i]);
        if (bad_elem(from, want)) {
            VReg conv = promote_container(args[i], from, want);
            if (conv == kNoReg) {
                const std::string& pname =
                    i < npos ? info->pos[i].name : info->kwonly[i - npos].name;
                err(c.line, c.col,
                    pa_format("'{}' cannot be passed to parameter '{}' of type '{}': element "
                                "type conversion is not supported by the code generator yet",
                                type_name(from), pname, type_name(want)), "E3001");
            } else {
                args[i] = conv;
            }
        }
        args[i] = coerce(args[i], from, want);
        // 值语义：结构体按值传参，callee 改自己的副本不影响调用方。
        if (want && want->kind == TyKind::Struct && want->st)
            args[i] = struct_copy(args[i], want->st);
    }
    // 变长形参即使没收到实参也要传空容器：callee 的形参槽必须有值。
    if (info->varargs) args.push_back(vararg_list());
    if (info->kwargs) args.push_back(kwarg_dict());
    return args;
}

// A8-4：enum 按值反查成员（CPython EnumMeta.__call__）。本模块与导入类的
// 两类构造点共用：只依赖 ClassInfo 的字段布局、class_attrs（导入类是 A8-3
// 的外部全局）与 enum_members（导入类是接口里的编译期表）。
VReg Lowerer::lower_construct(Call& c, const ClassInfoPtr& cls) {
    auto cid_it = class_state_.class_ids_.find(cls.get());
    if (cls->is_enum) return class_lower_.lower_enum_by_value(c, cls.get());

    if (cid_it == class_state_.class_ids_.end()) {
        err(c.line, c.col,
            pa_format("class '{}' is not available here (nested classes are not supported yet)",
                        cls->name), "E3001");
        return const_none();
    }

    Inst in;
    in.op = IrOp::ObjNew;
    in.imm = cid_it->second;
    VReg obj = def_heap(mk_class(cls.get()), std::move(in));

    // 字段初值：从最根的类往下按布局顺序求值。放在构造点而不是
    // __init__ 里，是为了让「子类覆盖 __init__ 但父类有字段初值」
    // 这种情况也能初始化到。
    std::vector<std::pair<int, const FieldInfo*>> defaults;
    {
        std::vector<const ClassInfo*> chain;
        for (const ClassInfo* k = cls.get(); k; k = k->base) chain.push_back(k);
        for (auto it = chain.rbegin(); it != chain.rend(); ++it) {
            for (auto& f : (*it)->fields) {
                if (!f.has_default) continue;
                defaults.push_back({static_cast<int>(8 * (1 + (*it)->field_index(f.name))), &f});
            }
        }
    }
    for (auto& [off, fi] : defaults) {
        VReg v;
        if (fi->default_lit)
            v = const_literal(*fi->default_lit);
        else if (fi->default_expr) {
            // 0.579：类体已经算过的字段初值（x: int = 5 之后的 y: int = x + 1）
            // 直接用那份值；否则会在构造时以 x=0 重算，得到错的 1。
            // 全局名要用**声明该字段的基类**：类体求值时写的是 <Base>$<field>。
            const ClassInfo* decl = cls.get();
            for (const ClassInfo* q = cls.get(); q; q = q->base) {
                bool has = false;
                for (auto& qf : q->fields)
                    if (qf.name == fi->name) has = true;
                if (has) decl = q;
            }
            std::string gname = "__pyadamas$cbv$" + decl->name + "$" + fi->name;
            if (st_->class_body_globals.count(gname)) {
                int gi = global_idx(gname);
                v = load_global(gi, mod_.globals[static_cast<size_t>(gi)].ty);
            } else {
                v = expr(*fi->default_expr);
            }
        }
        else {
            err(c.line, c.col,
                pa_format("non-literal default of imported field '{}' is not supported yet",
                            fi->name), "E3001");
            continue;
        }
        v = coerce(v, vreg_ty(v), fi->ty);
        store_field(fi->ty, obj, off, v);
    }

    // 隐式字段遮蔽了同名类属性（方法里写了 self.x = ...，而 x 是类属性）：
    // 构造时先把类属性的当前值拷进字段，这样「还没赋值就读 self.x」看到的
    // 是类属性默认值，而不是 0 / None。
    for (const ClassInfo* k = cls.get(); k; k = k->base) {
        for (const FieldInfo& f : k->fields) {
            if (!f.implicit) continue;
            const ClassAttrInfo* ca = cls->class_attr(f.name);
            if (!ca) continue;
            int off = static_cast<int>(8 * (1 + cls->field_index(f.name)));
            VReg v = class_lower_.class_attr_load(cls.get(), ca);
            v = coerce(v, vreg_ty(v), f.ty);
            store_field(f.ty, obj, off, v);
        }
    }

    if (cls->has_init) {
        if (auto* im = cls->method("__init__"); im && im->call_sig) {
            std::vector<VReg> args = bind_args(c, im->call_sig, im->def);
            if (im->decorated) {
                // 装饰后的 __init__ 在类属性里：取包装函数并把 obj 显式传进去。
                TypePtr rt = im->call_sig->ret ? im->call_sig->ret : t_none();
                VReg r = dunder_call(obj, mk_class(cls.get()), "__init__",
                                     std::move(args), rt);
                if (r == kNoReg)
                    err(c.line, c.col,
                        pa_format("decorated __init__ of '{}' has an incompatible signature",
                                    cls->name));
            } else {
                // 刚构造出来的对象类型是确定的：本模块的类可以直接调用
                // 它 vtable 槽里的实现（子类构造函数同理，槽已按 MRO 解析）。
                bool direct = false;
                if (auto cid = class_state_.class_ids_.find(cls.get());
                    cid != class_state_.class_ids_.end() && im->slot >= 0) {
                    const auto& vt = mod_.classes[static_cast<size_t>(cid->second)].vtable;
                    if (im->slot < static_cast<int>(vt.size())) {
                        int fidx = vt[static_cast<size_t>(im->slot)];
                        const IRFunction* callee =
                            (fidx >= 0 && fidx < static_cast<int>(mod_.funcs.size()))
                                ? mod_.funcs[static_cast<size_t>(fidx)].get()
                                : nullptr;
                        if (callee && callee->env_slot < 0) {
                            Inst cd;
                            cd.op = IrOp::CallDirect;
                            cd.idx = Operand::func(fidx);
                            cd.args.push_back(obj);
                            for (VReg a : args) cd.args.push_back(a);
                            TypePtr rt = im->call_sig->ret ? im->call_sig->ret : t_none();
                            def_heap(rt, std::move(cd));
                            direct = true;
                        }
                    }
                }
                if (!direct) {
                    Inst vc;
                    vc.op = IrOp::VCall;
                    vc.a = obj;
                    vc.imm = im->slot;
                    vc.args = std::move(args);
                    TypePtr rt = im->call_sig->ret ? im->call_sig->ret : t_none();
                    def_heap(rt, std::move(vc));
                }
            }
        }
    }
    return obj;
}

VReg Lowerer::lower_call(Call& c) {
    // 0.952：itertools.chain.from_iterable(xs) —— 摊平成列表。运行期按子迭代
    // 对象的 RC kind 分派（list/tuple/range），与 itertools.chain 的简化模型一致。
    if (auto* fa = dynamic_cast<Attribute*>(c.func.get())) {
        auto* inner = dynamic_cast<Attribute*>(fa->value.get());
        if (inner && inner->attr == "chain" && fa->attr == "from_iterable") {
            if (c.args.size() != 1) {
                err(c.line, c.col,
                    pa_format("itertools.chain.from_iterable() expects 1 argument, got {}",
                                c.args.size()));
                for (auto& arg : c.args) expr(*arg);
                return const_none();
            }
            TypePtr elem = t_unknown();
            VReg outer = seq_as_list(c.args[0].get(), elem);
            TypePtr rt = tc_.type_of(&c);
            if (!rt || rt->kind != TyKind::List) rt = mk_list(t_unknown());
            VReg v = call_runtime(RtFn::ChainFromIterable, rt, {outer});
            push_temp(v);
            return v;
        }
    }

    ++side_effect_seq_;
    // 0.952: dict.fromkeys(iterable[, value]) -- 用可迭代的每个元素当键建字典。
    // 实现在这里做（而不是另开 RtFn）：复用 seq_as_list + DictNew + DictSet，
    // 与 dict(**kwargs) 的插入路径同一套所有权纪律。
    if (auto* ua2 = dynamic_cast<Attribute*>(c.func.get())) {
        auto* uvn2 = dynamic_cast<Name*>(ua2->value.get());
        if (uvn2 && uvn2->id == "dict" && ua2->attr == "fromkeys") {
            if (c.args.empty() || c.args.size() > 2) {
                err(c.line, c.col, "dict.fromkeys() takes 1 or 2 arguments");
                for (auto& a : c.args) expr(*a);
                return const_none();
            }
            TypePtr kt = t_unknown();
            VReg xs = seq_as_list(c.args[0].get(), kt);
            if (!kt) kt = t_unknown();
            TypePtr vt = t_none();
            VReg vv = kNoReg;
            if (c.args.size() >= 2) {
                vt = tc_.type_of(c.args[1].get());
                vv = expr(*c.args[1]);
            }
            for (auto& kw : c.keywords) {
                if (kw.arg == "value") {
                    vt = tc_.type_of(kw.value.get());
                    vv = expr(*kw.value);
                } else {
                    err(kw.value->line, kw.value->col,
                        pa_format("dict.fromkeys() got an unexpected keyword '{}'", kw.arg));
                }
            }
            if (!vt) vt = t_unknown();
            if (vv == kNoReg) vv = const_none();
            TypePtr dty = mk_dict(kt, vt);
            auto [hslot, eslot] = dunder_key_slots(kt);
            int kk = hash_key_kind(kt), ko = own_kind(kt), vo = own_kind(vt);
            VReg d = call_runtime(RtFn::DictNew, dty,
                                  {const_int(kk), const_int(ko), const_int(vo),
                                   const_int(hslot), const_int(eslot)});
            push_temp(d);
            VReg n = def(t_int(), [&] {
                Inst ln;
                ln.op = IrOp::Len;
                ln.a = xs;
                return ln;
            }());
            int idx = new_temp_slot(t_int());
            store_slot(idx, const_int(0));
            int cond = new_block("fromkeys.cond");
            int body = new_block("fromkeys.body");
            int end = new_block("fromkeys.end");
            {
                Inst j;
                j.op = IrOp::Jump;
                j.target = cond;
                emit(std::move(j));
            }
            switch_to(cond);
            {
                Inst cmp;
                cmp.op = IrOp::Cmp;
                cmp.cop = CmpKind::Lt;
                cmp.a = load_slot(idx, t_int());
                cmp.b = n;
                VReg cv = def(t_bool(), std::move(cmp));
                Inst br;
                br.op = IrOp::Branch;
                br.a = cv;
                br.target = body;
                br.target2 = end;
                emit(std::move(br));
            }
            switch_to(body);
            {
                Inst get;
                get.op = IrOp::IndexLoad;
                get.a = xs;
                get.b = load_slot(idx, t_int());
                VReg k = def(kt, std::move(get));
                retain_elem(k, ko);
                retain_elem(vv, vo);
                call_void(RtFn::DictSet, {d, k, vv});
                Inst inc;
                inc.op = IrOp::Bin;
                inc.bop = BinKind::Add;
                inc.a = load_slot(idx, t_int());
                inc.b = const_int(1);
                store_slot(idx, def(t_int(), std::move(inc)));
                Inst jj;
                jj.op = IrOp::Jump;
                jj.target = cond;
                emit(std::move(jj));
            }
            switch_to(end);
            return d;
        }
    }
    if (auto* ua0 = dynamic_cast<Attribute*>(c.func.get())) {
        if (auto* uvn0 = dynamic_cast<Name*>(ua0->value.get());
            uvn0 && TcQuery::is_type_name(uvn0->id)) {
            if (uvn0->id == "int" && ua0->attr == "from_bytes") {
                if (c.args.empty() || c.args.size() > 2) {
                    err(c.line, c.col, "int.from_bytes() takes 1 or 2 arguments");
                    for (auto& a : c.args) expr(*a);
                    return const_none();
                }
                VReg bv = expr(*c.args[0]);
                VReg little = const_int(0);
                if (c.args.size() == 2) {
                    std::string order;
                    if (auto* sarg = dynamic_cast<Constant*>(c.args[1].get());
                        sarg && sarg->ck == Constant::CK::Str)
                        order = sarg->s;
                    else if (auto* nm = dynamic_cast<Name*>(c.args[1].get()))
                        order = nm->id;
                    else {
                        err(c.args[1]->line, c.args[1]->col,
                            "int.from_bytes() byteorder must be a literal 'big' or 'little'");
                        return const_none();
                    }
                    if (order != "big" && order != "little") {
                        err(c.args[1]->line, c.args[1]->col,
                            "int.from_bytes() byteorder must be a literal 'big' or 'little'");
                        return const_none();
                    }
                    little = const_int(order == "little" ? 1 : 0);
                }
                return call_runtime(RtFn::IntFromBytes, t_int(), {bv, little});
            }
            if (uvn0->id == "float" && ua0->attr == "fromhex") {
                if (c.args.size() != 1) {
                    err(c.line, c.col, "float.fromhex() takes 1 argument");
                    for (auto& a : c.args) expr(*a);
                    return const_none();
                }
                VReg sv = expr(*c.args[0]);
                return call_runtime(RtFn::FloatFromHex, t_float(), {sv});
            }
            if (uvn0->id == "bytes" && ua0->attr == "fromhex") {
                if (c.args.size() != 1) {
                    err(c.line, c.col, "bytes.fromhex() takes 1 argument");
                    for (auto& a : c.args) expr(*a);
                    return const_none();
                }
                VReg sv = expr(*c.args[0]);
                return call_runtime(RtFn::BytesFromHex, t_bytes(), {sv});
            }
        }
    }
    //
    // `int.bit_length(x)` / `str.capitalize(s)` / `dict.keys(d)` 这类写法在
    // typecheck/expr_attr.cpp 里落到「类型上的未绑定方法」分支返回 unknown，
    // 降级层没有实现 —— 于是**静默产出 None**（实测 7 种形态全部输出 0，而 CPython
    // 分别给出 3 / 'Abc' / ...）。这是整类的静默错值，一起堵掉。
    if (auto* ua = dynamic_cast<Attribute*>(c.func.get())) {
        if (auto* uvn = dynamic_cast<Name*>(ua->value.get());
            uvn && TcQuery::is_type_name(uvn->id)) {
            err(c.line, c.col,
                pa_format("unbound method '{}.{}()' is not supported by the code generator",
                            uvn->id, ua->attr), "E3001");
            for (auto& a : c.args) expr(*a);
            for (auto& kw : c.keywords) expr(*kw.value);
            return const_none();
        }
    }
    // B1-min（0.535）：被调者是绑定了方法的局部变量 —— 还原成对接收者的方法调用。
    if (c.func->kind == ExprKind::Name) {
        auto it = st_->bm_names.find(static_cast<Name&>(*c.func).id);
        if (it != st_->bm_names.end() && it->second.at) {
            // 健全性：接收者在绑定与调用之间被写过就**不重放**（否则会静默打错对象）。
            if (st_->name_version[it->second.recv] != it->second.version) {
                err(c.line, c.col,
                    pa_format("bound method's receiver '{}' was reassigned after binding; "
                                "call the method directly instead",
                                it->second.recv));
                return const_none();
            }
            return lower_method_call(*it->second.at, c);
        }
    }
    // 内建函数
    if (c.func->kind == ExprKind::Name) {
        auto& n = static_cast<Name&>(*c.func);
        // dataclasses.asdict(x)：编译期字段展开（stdlib/dataclasses.py 里的
        // 声明只是接口占位）。三个排除条件保证用户自己定义/遮蔽的同名名字
        // 不会被误认：局部绑定、模块级函数定义、同名类。
        if (mod_state_.dc_asdict_names_.count(n.id) && !is_bound_here(n.id) &&
            !mod_state_.func_defs_.count(n.id) &&
            !class_state_.classes_.count(n.id)) {
            TypePtr at = c.args.empty() ? nullptr : tc_.type_of(c.args[0].get());
            if (c.args.size() != 1 || !c.keywords.empty() || !at ||
                at->kind != TyKind::Class || !at->cls || !at->cls->is_dataclass) {
                err(c.line, c.col,
                    "dataclasses.asdict() needs one argument whose @dataclass "
                    "type is statically known");
                for (auto& a : c.args) expr(*a);
                for (auto& kw : c.keywords) expr(*kw.value);
                return const_none();
            }
            // 复用内置 vars() 的降级：静态字段表 → dict[str, unknown]。
            return lower_builtin_call("vars", c);
        }
        // 异常构造器：内置异常名和自定义异常类都产生异常值
        bool exc_ctor = TcQuery::is_exception_type(n.id) && is_builtin(n.id);
        // 跨模块导入的自定义异常类：pass-only 产生扁平异常值，富异常走
        // 导入类构造。类型名用定义模块里的原名（别名不参与匹配）。
        std::string exc_name = n.id;
        // 富异常（有字段/方法）不产生扁平值，走普通类构造（vtable 实例）。
        const ClassInfo* rich_exc = nullptr;
        if (!exc_ctor) {
            auto eit = class_state_.classes_.find(n.id);
            if (eit != class_state_.classes_.end() && eit->second->is_exception_class) {
                if (eit->second->is_rich_exception) rich_exc = eit->second.get();
                else {
                    exc_ctor = true;
                    exc_name = eit->second->name;
                }
            } else if (auto iit = mod_state_.imported_classes_.find(n.id);
                       iit != mod_state_.imported_classes_.end() && iit->second.cls &&
                       iit->second.cls->is_exception_class) {
                if (iit->second.cls->is_rich_exception)
                    return construct_imported(iit->second, c, mk_class(iit->second.cls.get()));
                exc_ctor = true;
                exc_name = iit->second.cls->external_name();
            }
        }
        if (rich_exc) return lower_construct(c, class_state_.classes_[n.id]);
        if (exc_ctor) {
            VReg type = const_str(exc_name);
            // 关键字实参：求值但丢弃（简化）。多位置参 → 建 args 列表。
            for (auto& kw : c.keywords) expr(*kw.value);
            if (c.args.size() > 1 || (c.args.empty() && c.keywords.empty())) {
                if (c.args.empty()) {
                    Inst in;
                    in.op = IrOp::CallRt;
                    in.imm = static_cast<int64_t>(RtFn::ExcValueNew);
                    in.args = {type, const_int(0)};
                    return def_heap(mk_exception(exc_name), std::move(in));
                }
                TypePtr lt = mk_list(t_str());
                VReg al = call_runtime(RtFn::ListNew, lt,
                                       {const_int(static_cast<int64_t>(c.args.size())),
                                        const_int(list_kind_filled(lt))});
                push_temp(al);
                for (auto& arg : c.args) {
                    TypePtr mt = tc_.type_of(arg.get());
                    VReg raw = expr(*arg);
                    VReg sm = convert_to(raw, mt, t_str());
                    retain_elem(sm, 1);
                    call_void(RtFn::ListAppend, {al, sm, const_int(1)});
                }
                Inst in;
                in.op = IrOp::CallRt;
                in.imm = static_cast<int64_t>(RtFn::ExcValueNewArgs);
                in.args = {type, al};
                return def_heap(mk_exception(exc_name), std::move(in));
            }
            // 单位置参：走单消息 ExcValueNew（保持 e.args == [msg]）
            VReg msg = const_int(0);
            if (!c.args.empty()) {
                TypePtr mt = tc_.type_of(c.args[0].get());
                VReg raw = expr(*c.args[0]);
                msg = convert_to(raw, mt, t_str());
            }
            Inst in;
            in.op = IrOp::CallRt;
            in.imm = static_cast<int64_t>(RtFn::ExcValueNew);
            in.args = {type, msg};
            return def_heap(mk_exception(exc_name), std::move(in));
        }
        // sizeof / addr 是值类型 struct 的特殊形式；用户自己定义了同名
        // 函数或类时按普通调用处理。
        if ((n.id == "sizeof" || n.id == "addr") && !mod_state_.func_defs_.count(n.id) &&
            !class_state_.classes_.count(n.id))
            return lower_struct_builtin(n.id, c);
        if (is_builtin(n.id)) {
            static const std::unordered_set<std::string> kBuiltins = {
                "print", "len", "int", "float", "str", "bool", "range", "next",
                "buffer", "buffer_i32", "buffer_f32",
                "abs", "min", "max", "sum", "pow", "any", "all", "complex",
                "ord", "chr", "hex", "bin", "oct", "round", "divmod", "repr", "format",
                "list", "tuple", "dict", "set", "sorted", "reversed", "enumerate", "zip",
                "open", "input", "iter", "isinstance", "getattr", "setattr", "hasattr",
                "callable", "issubclass", "hash", "type", "id", "frozenset",
                "slice", "vars", "dir", "__pa_capwords", "__pa_sha256", "__pa_sha256_hex",
                "__pa_b64encode", "__pa_b64decode", "__pa_any_items", "bytes", "len_bytes",
                "__pa_exc_is_a", "__pa_close", "__pa_tb_frames",
                "_weakref_new", "_weakref_get", "_weakref_count", "join", "sleep", "make_chan",
                // 定宽整数显式转换（P1）：cast_i8 … cast_u64
                "cast_i8", "cast_i16", "cast_i32", "cast_i64", "cast_int",
                "cast_u8", "cast_u16", "cast_u32", "cast_u64", "cast_big",
            };
            if (kBuiltins.count(n.id)) return lower_builtin_call(n.id, c);
            // 名字能解析但语义没实现的内置：以前会退化成调用空指针直接
            // 段错误，这里明确报“未支持”，至少是可用诊断。
            if (TcQuery::is_builtin_name(n.id)) {
                err(n.line, n.col,
                    pa_format("builtin '{}' is not supported by the code generator yet",
                                n.id),
                    "E3001");
                return const_none();
            }
        }
        // @classmethod 里的 cls(...)：entry 模块静态绑定到所属类；
        // 非入口模块走运行期类对象，用实际子类的 ctor 包装构造。
        if (!st_->class_self_name.empty() && n.id == st_->class_self_name &&
            st_->class_self_ty) {
            if (st_->class_self_dynamic) {
                VReg cls_obj = expr(*c.func);
                const MethodInfo* init = st_->class_self_ty->method("__init__");
                FuncInfoPtr ctor_sig =
                    init && init->call_sig ? init->call_sig : std::make_shared<FuncInfo>();
                VReg callee = call_runtime(RtFn::ClassCtor, t_int(), {cls_obj});
                std::vector<VReg> args = bind_args(c, ctor_sig, init ? init->def : nullptr);
                Inst in;
                in.op = IrOp::Call;
                in.a = callee;
                in.args = std::move(args);
                return def_heap(mk_class(const_cast<ClassInfo*>(st_->class_self_ty)),
                                std::move(in));
            }
            auto it = class_state_.classes_.find(st_->class_self_ty->name);
            if (it != class_state_.classes_.end()) return lower_construct(c, it->second);
        }
        // 值类型构造：Point(1.0, 2.0)。按字段声明顺序逐位置求值。
        if (StructInfo* si = tc_.struct_info(n.id))
            return lower_struct_construct(c, si);
        // 类名直接调用 = 构造。类名不是可求值的表达式，必须在这里拦，
        // 否则会退化成 LoadGlobal 读到一个空槽。
        if (auto it = class_state_.classes_.find(n.id); it != class_state_.classes_.end())
            return lower_construct(c, it->second);
        if (auto it = mod_state_.imported_classes_.find(n.id); it != mod_state_.imported_classes_.end())
            return construct_imported(it->second, c, mk_class(it->second.cls.get()));
        if (auto it = mod_state_.native_aliases_.find(n.id); it != mod_state_.native_aliases_.end()) {
            if (it->second.module == "asyncio") return lower_asyncio(it->second.member, c);
            if (it->second.module == "itertools")
                return lower_itertools(it->second.member, c);
            if (it->second.module == "operator")
                return lower_operator(it->second.member, c);
            if (it->second.module == "collections")
                return lower_collections(it->second.member, c);
            if (it->second.module == "functools")
                return lower_functools(it->second.member, c);
            if (it->second.module == "datetime")
                return lower_datetime(it->second.member, c);
            if (it->second.module == "pathlib")
                return lower_pathlib(it->second.member, c);
            if (it->second.module == "json")
                return lower_json(it->second.member, c);
            TypePtr ft = tc_.type_of(c.func.get());
            FuncInfoPtr info = (ft && ft->kind == TyKind::Func) ? ft->fn : nullptr;
            return call_native(it->second.module, it->second.member, c, info);
        }
        // 免写直调：from c import X —— 符号经 dlsym(RTLD_DEFAULT) 解析。
        if (TypePtr ft = tc_.type_of(c.func.get());
            ft && ft->kind == TyKind::Func && ft->fn && ft->fn->c_lazy)
            return lower_c_lazy_call(c, ft->fn->c_symbol.empty() ? n.id : ft->fn->c_symbol,
                                     kNoReg);
    }

    // 实例调用：静态类型是类实例（类名构造已在上面拦掉），调用走 __call__。
    {
        TypePtr nt = tc_.type_of(c.func.get());
        bool class_ref = false;
        if (c.func->kind == ExprKind::Name) {
            auto& n = static_cast<Name&>(*c.func);
            class_ref = (class_state_.classes_.count(n.id) && !st_->slots.count(n.id)) ||
                        mod_state_.imported_classes_.count(n.id) ||
                        (!st_->class_self_name.empty() && n.id == st_->class_self_name);
        }
        if (!class_ref && nt && nt->kind == TyKind::Class && nt->cls) {
            const MethodInfo* m = nt->cls->method("__call__");
            if (m && m->call_sig) {
                VReg recv = expr(*c.func);
                std::vector<VReg> args = bind_args(c, m->call_sig, m->def);
                VReg r = dunder_call(recv, nt, "__call__", std::move(args), nullptr);
                if (r != kNoReg) return r;
                err(c.line, c.col,
                    pa_format("decorated __call__ of '{}' has an incompatible signature",
                                nt->cls->name));
                return const_none();
            }
            err(c.line, c.col,
                pa_format("'{}' object is not callable", nt->cls->name));
            for (auto& a : c.args) expr(*a);
            for (auto& kw : c.keywords) expr(*kw.value);
            return const_none();
        }
    }

    // 类对象值当构造器：静态类型仍是 ClassObj[Class]，按原类展开构造。
    if (TypePtr ft0 = tc_.type_of(c.func.get()); ft0 && ft0->kind == TyKind::ClassObj) {
        // P4（lang_gaps）：异常类对象值当构造器（E = ValueError; E("x")）。
        // 运行期从类对象读名字构造异常值——不用静态内层名：Exception 的
        // type_eq 不区分名字，形参回填可能留着首个调用点的类型。
        if (!ft0->sub.empty() && ft0->sub[0] && ft0->sub[0]->kind == TyKind::Exception) {
            TypePtr exc_ty = mk_exception(ft0->sub[0]->name);
            VReg cls = expr(*c.func);
            for (auto& kw : c.keywords) expr(*kw.value);
            if (c.args.size() > 1) {
                TypePtr lt = mk_list(t_str());
                VReg al = call_runtime(RtFn::ListNew, lt,
                                       {const_int(static_cast<int64_t>(c.args.size())),
                                        const_int(list_kind_filled(lt))});
                push_temp(al);
                for (auto& arg : c.args) {
                    TypePtr mt = tc_.type_of(arg.get());
                    VReg raw = expr(*arg);
                    VReg sm = convert_to(raw, mt, t_str());
                    retain_elem(sm, 1);
                    call_void(RtFn::ListAppend, {al, sm, const_int(1)});
                }
                Inst in;
                in.op = IrOp::CallRt;
                in.imm = static_cast<int64_t>(RtFn::ExcClassValueNewArgs);
                in.args = {cls, al};
                return def_heap(exc_ty, std::move(in));
            }
            VReg msg = const_int(0);
            if (!c.args.empty()) {
                TypePtr mt = tc_.type_of(c.args[0].get());
                VReg raw = expr(*c.args[0]);
                msg = convert_to(raw, mt, t_str());
            }
            Inst in;
            in.op = IrOp::CallRt;
            in.imm = static_cast<int64_t>(RtFn::ExcClassValueNew);
            in.args = {cls, msg};
            return def_heap(exc_ty, std::move(in));
        }
        ClassInfo* cls = class_obj_cls(ft0);
        // P4（lang_gaps）：自定义 pass-only 异常类对象值 → 扁平异常值
        // （与内建异常类同口径；运行期读类名，不用静态名）。富异常类
        // 仍走实例构造。
        if (cls && cls->is_exception_class && !cls->is_rich_exception) {
            TypePtr exc_ty = mk_exception(cls->name);
            VReg cv = expr(*c.func);
            for (auto& kw : c.keywords) expr(*kw.value);
            if (c.args.size() > 1) {
                TypePtr lt = mk_list(t_str());
                VReg al = call_runtime(RtFn::ListNew, lt,
                                       {const_int(static_cast<int64_t>(c.args.size())),
                                        const_int(list_kind_filled(lt))});
                push_temp(al);
                for (auto& arg : c.args) {
                    TypePtr mt = tc_.type_of(arg.get());
                    VReg raw = expr(*arg);
                    VReg sm = convert_to(raw, mt, t_str());
                    retain_elem(sm, 1);
                    call_void(RtFn::ListAppend, {al, sm, const_int(1)});
                }
                Inst in;
                in.op = IrOp::CallRt;
                in.imm = static_cast<int64_t>(RtFn::ExcClassValueNewArgs);
                in.args = {cv, al};
                return def_heap(exc_ty, std::move(in));
            }
            VReg msg = const_int(0);
            if (!c.args.empty()) {
                TypePtr mt = tc_.type_of(c.args[0].get());
                VReg raw = expr(*c.args[0]);
                msg = convert_to(raw, mt, t_str());
            }
            Inst in;
            in.op = IrOp::CallRt;
            in.imm = static_cast<int64_t>(RtFn::ExcClassValueNew);
            in.args = {cv, msg};
            return def_heap(exc_ty, std::move(in));
        }
        if (cls) {
            if (auto it = class_state_.classes_.find(cls->name);
                it != class_state_.classes_.end() && it->second.get() == cls)
                return lower_construct(c, it->second);
            if (const ImportedClass* ic = find_imported_class(cls))
                return construct_imported(*ic, c, mk_class(cls));
        }
        err(c.line, c.col, "class value is not available for construction here");
        return const_none();
    }

    // 方法调用。M4（0.912）：属性静态类型是函数值（类字段 `cb: Callable[...]` /
    // `func(...) -> R`）时不是方法调用，按普通函数值间接调用，走下面的通用路径。
    if (c.func->kind == ExprKind::Attribute) {
        TypePtr ftv = tc_.type_of(c.func.get());
        if (!(ftv && ftv->kind == TyKind::Func))
            return lower_method_call(static_cast<Attribute&>(*c.func), c);
    }

    // 类型对象值当被调者：机器表示是类型名字符串，不是闭包；间接调用
    // 会把字符串头当代码指针解引用。按名字的直调（int(x)）已在上面拦掉，
    // 这里明确拒绝动态调用，别静默崩溃。
    if (TypePtr ft0 = tc_.type_of(c.func.get()); ft0 && ft0->kind == TyKind::TypeObj) {
        err(c.line, c.col,
            "calling a type object value is not supported yet; call the type by name "
            "(e.g. int(x))", "E3001");
        for (auto& a : c.args) expr(*a);
        for (auto& kw : c.keywords) expr(*kw.value);
        return const_none();
    }

    // 普通调用：按签名重排参数
    VReg callee = expr(*c.func);
    TypePtr ft = tc_.type_of(c.func.get());
    FuncInfoPtr info = (ft && ft->kind == TyKind::Func) ? ft->fn : nullptr;

    FunctionDef* fdef = nullptr;
    if (c.func->kind == ExprKind::Name) {
        auto it = mod_state_.func_defs_.find(static_cast<Name&>(*c.func).id);
        if (it != mod_state_.func_defs_.end()) fdef = it->second;
    }

    std::vector<VReg> args = bind_args(c, info, fdef);

    // 0.864：unknown 被调者时 bind_args 把 float 实参按 unknown 域装箱了；
    // 记到指令上，codegen 会用 TLS 标志通知 shim 先解盒（shim 的 float 形参
    // 既可能收到位模式，也可能收到 CPYFLOAT 盒）。
    bool boxed_args = false;
    if (!info) {
        for (auto& a : c.args) {
            if (ir_is_float(tc_.type_of(a.get()))) {
                boxed_args = true;
                break;
            }
        }
    }
    Inst in;
    in.op = IrOp::Call;
    in.a = callee;
    in.args = std::move(args);
    in.dyn_boxed_args = boxed_args;
    // 0.908（C1）：RHS 被赋给 float 目标、被调者签名未知时，直接要 double 位模式
    // 返回值（shim 负责把 int 等其它类型转成 double，语义与 coerce 一致）。
    if (!info && want_f64_ret_) {
        want_f64_ret_ = false;
        in.ret_raw_f64 = true;
        in.ty = t_float();
        return def_heap(t_float(), std::move(in));
    }
    want_f64_ret_ = false;
    return def_heap(tc_.type_of(&c), std::move(in));
}

VReg Lowerer::lower_struct_builtin(const std::string& name, Call& c) {
    // 正好一个位置实参、且没有关键字实参（0.623）。原来只查了 empty()，
    // sizeof(Point, 1) / addr(p, extra=1) 的多余实参会被静默忽略。
    if (c.args.size() != 1 || !c.keywords.empty()) {
        err(c.line, c.col,
            pa_format("{}() takes exactly one positional argument", name));
        return const_int(0);
    }
    if (name == "sizeof") {
        // 0.560：C 类型名（sizeof(int32) / sizeof(ptr[float])）是编译期常量。
        Expr* a0 = c.args[0].get();
        if (a0->kind == ExprKind::Name) {
            bool found = false;
            int64_t sz = c_type_size(static_cast<Name&>(*a0).id, &found);
            if (found) return const_int(sz);
        }
        if (a0->kind == ExprKind::Subscript) {
            auto& sub = static_cast<Subscript&>(*a0);
            if (auto* bn = dynamic_cast<Name*>(sub.value.get()); bn && bn->id == "ptr")
                return const_int(8);
        }
        // 编译期常量：类型检查阶段已经保证实参是 struct 类型或值。
        TypePtr t = tc_.type_of(c.args[0].get());
        if (t && t->kind == TyKind::Struct && t->st) return const_int(t->st->size);
        err(c.args[0]->line, c.args[0]->col, "sizeof() expects a struct type or value");
        return const_int(0);
    }
    // addr(p)：payload 地址就是结构体值的机器表示，直接改类型即可。
    VReg v = expr(*c.args[0]);
    TypePtr t = vreg_ty(v);
    if (t && t->kind == TyKind::Struct) return retype(v, mk_struct_ptr(t->st));
    if (t && t->kind == TyKind::StructPtr) return v;
    err(c.args[0]->line, c.args[0]->col, "addr() expects a struct value");
    return const_none();
}

VReg Lowerer::lower_struct_construct(Call& c, StructInfo* s) {
    std::vector<VReg> vals;
    vals.reserve(s->fields.size());
    for (size_t i = 0; i < c.args.size() && i < s->fields.size(); ++i) {
        TypePtr at = tc_.type_of(c.args[i].get());
        VReg v = expr(*c.args[i]);
        vals.push_back(coerce(v, at, s->fields[i].ty));
    }
    for (size_t i = s->fields.size(); i < c.args.size(); ++i) expr(*c.args[i]);
    VReg obj = struct_new(s);
    for (size_t i = 0; i < vals.size(); ++i) {
        const StructFieldInfo& f = s->fields[i];
        field_store(obj, static_cast<int>(f.offset), vals[i],
                    static_cast<uint8_t>(f.size));
    }
    return obj;
}

}  // namespace pyadamas
