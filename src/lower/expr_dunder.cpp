// lower/expr_dunder.cpp —— dunder 协议、类型转换与 f-string
#include "lower/impl.h"
#include "common/pa_format.h"
#include "typecheck/types.h"

namespace pyadamas {

VReg Lowerer::dunder_str(VReg v, TypePtr ty, bool prefer_repr) {
    // repr 语义（容器元素、repr()、!r）只用 __repr__；str 语义先 __str__，
    // 没有再回退 __repr__。和 CPython 的默认关系一致。
    if (prefer_repr) return dunder_call(v, ty, "__repr__", {}, t_str());
    VReg s = dunder_call(v, ty, "__str__", {}, t_str());
    if (s != kNoReg) return s;
    return dunder_call(v, ty, "__repr__", {}, t_str());
}

VReg Lowerer::dunder_len(VReg v, TypePtr ty) {
    VReg ln = dunder_call(v, ty, "__len__", {}, t_int());
    if (ln != kNoReg) return ln;
    // __len__ 返回 bool 也合法（bool 是 int 的子类，check_dunder_returns
    // 同样放行）。以前这里只认 int，bool 版本被当成「没有 __len__」，
    // 于是 len() 直接报错、真值判断退回指针判空——静默算错。
    VReg bl = dunder_call(v, ty, "__len__", {}, t_bool());
    if (bl != kNoReg) return retype(bl, t_int());
    return kNoReg;
}

VReg Lowerer::dunder_bool(VReg v, TypePtr ty) {
    VReg b = dunder_call(v, ty, "__bool__", {}, t_bool());
    if (b != kNoReg) return b;
    // __bool__ 返回 int 时按非零判真（类型检查层把 bool/int 视为兼容）。
    // 以前只认 bool，int 版本被当成「没有 __bool__」，真值退回 __len__ /
    // 指针判空，bool(v) / not v 会给出相反的结果。
    VReg i = dunder_call(v, ty, "__bool__", {}, t_int());
    if (i != kNoReg) {
        Inst c;
        c.op = IrOp::Cmp;
        c.cop = CmpKind::Ne;
        c.a = i;
        c.b = const_int(0);
        return def(t_bool(), std::move(c));
    }
    return kNoReg;
}

VReg Lowerer::lower_dunder_eq(VReg l, TypePtr lt, VReg r, TypePtr rt, bool ne) {
    auto one = [&](VReg self, TypePtr st, VReg other, TypePtr ot) -> VReg {
        if (!st || st->kind != TyKind::Class || !st->cls) return kNoReg;
        std::vector<TypePtr> tys{ot};
        if (ne) {
            VReg v = dunder_call(self, st, "__ne__", {other}, t_bool(), &tys);
            if (v != kNoReg) return v;
        }
        VReg eq = dunder_call(self, st, "__eq__", {other}, t_bool(), &tys);
        if (eq == kNoReg) return kNoReg;
        if (!ne) return eq;
        Inst un;
        un.op = IrOp::Un;
        un.uop = UnKind::Not;
        un.a = eq;
        return def(t_bool(), std::move(un));
    };
    // 先左后右：左边类没有 __eq__ 时，右边的实现仍然可以接收它。
    VReg res = one(l, lt, r, rt);
    if (res != kNoReg) return res;
    return one(r, rt, l, lt);
}

VReg Lowerer::lower_dunder_cmp(VReg l, TypePtr lt, VReg r, TypePtr rt, CmpOp op) {
    struct Ref {
        CmpOp op;
        const char* fwd;
        const char* rev;
    };
    static const Ref tbl[] = {
        {CmpOp::Lt, "__lt__", "__gt__"},
        {CmpOp::Le, "__le__", "__ge__"},
        {CmpOp::Gt, "__gt__", "__lt__"},
        {CmpOp::Ge, "__ge__", "__le__"},
    };
    const Ref* ref = nullptr;
    for (const auto& e : tbl)
        if (e.op == op) {
            ref = &e;
            break;
        }
    if (!ref) return kNoReg;
    std::vector<TypePtr> ltys{rt};
    std::vector<TypePtr> rtys{lt};
    VReg v = dunder_call(l, lt, ref->fwd, {r}, t_bool(), &ltys);
    if (v != kNoReg) return v;
    v = dunder_call(r, rt, ref->rev, {l}, t_bool(), &rtys);
    if (v != kNoReg) return v;
    return kNoReg;
}

VReg Lowerer::lower_dunder_binop(VReg l, TypePtr lt, VReg r, TypePtr rt, Tok op, bool aug) {
    struct Ref {
        Tok op;
        const char* fwd;
        const char* rev;
        const char* iaug;
    };
    static const Ref tbl[] = {
        {Tok::PLUS, "__add__", "__radd__", "__iadd__"},
        {Tok::MINUS, "__sub__", "__rsub__", "__isub__"},
        {Tok::STAR, "__mul__", "__rmul__", "__imul__"},
        {Tok::SLASH, "__truediv__", "__rtruediv__", "__itruediv__"},
        {Tok::DOUBLESLASH, "__floordiv__", "__rfloordiv__", "__ifloordiv__"},
        {Tok::PERCENT, "__mod__", "__rmod__", "__imod__"},
        {Tok::DOUBLESTAR, "__pow__", "__rpow__", "__ipow__"},
    };
    if (aug) op = aug_to_bin(op);
    const Ref* ref = nullptr;
    for (const auto& e : tbl)
        if (e.op == op) {
            ref = &e;
            break;
        }
    if (!ref) return kNoReg;
    std::vector<TypePtr> ltys{rt};
    std::vector<TypePtr> rtys{lt};
    VReg v = kNoReg;
    if (aug) {
        v = dunder_call(l, lt, ref->iaug, {r}, nullptr, &ltys);
        if (v != kNoReg) return v;
    }
    v = dunder_call(l, lt, ref->fwd, {r}, nullptr, &ltys);
    if (v != kNoReg) return v;
    // 增量赋值同样可能落到右操作数的反射版（int += 类实例）。
    v = dunder_call(r, rt, ref->rev, {l}, nullptr, &rtys);
    if (v != kNoReg) return v;
    return kNoReg;
}

VReg Lowerer::truth_bool(VReg v, TypePtr ty) {
    // CPython：先 __bool__，没有再按 __len__ 是否非零；都没有时按指针判空。
    VReg b = dunder_bool(v, ty);
    if (b != kNoReg) return b;
    // PYADAMAS_NARROW_FALSY：Optional 的真值必须同时考虑 None 与空容器/空串。
    // 旧路径把 Optional 当指针判空：(a) 空串/空容器（非零指针）被当成真，
    // 走错分支（`if s:` 在 s="" 时本应为假）；(b) 窄化后槽的最终类型是 T
    // 而条件处 v 仍可能是 None 时，emit_truth 按容器解引用 NULL → SIGSEGV
    // （`if not v: v = [0]` 的实测形态）。运行期 pa_truth_unknown 按 RC kind
    // 看 str/list/dict 的长度、None（0）为假，正好是 Python 真值语义。
    // 浮点/复数内层保持旧行为：它们的槽表示不是指针，交给 emit_truth 的浮点
    // 真值路径（Optional[float] 目前不是完整支持的表示）。
    if (narrow_falsy_on() && ty && ty->kind == TyKind::Optional) {
        TypePtr inner = ty->sub.empty() ? nullptr : ty->sub[0];
        if (!(inner && (ir_is_float(inner) || inner->kind == TyKind::Complex)))
            return call_runtime(RtFn::TruthAny, t_bool(), {v});
    }
    // P3 big：真值按值（nd != 0），不能按指针判空（永生字面量地址恒非零）。
    if (ty && ty->kind == TyKind::Big) {
        Inst in;
        in.op = IrOp::CallRt;
        in.imm = static_cast<int64_t>(RtFn::BigTruth);
        in.args = {v};
        return def(t_bool(), std::move(in));
    }
    // **unknown 必须走运行期真值**：机器字可能是整数、空串、空容器、None。
    // 直接把它当布尔用（branch 只测非零）会让空串/空容器恒真 ——
    // filter(None, 异构列表) 保留空串就是这个洞（N7）。
    if (!ty || ty->kind == TyKind::Unknown)
        return call_runtime(RtFn::TruthAny, t_bool(), {v});
    VReg ln = dunder_len(v, ty);
    if (ln == kNoReg) return v;
    Inst c;
    c.op = IrOp::Cmp;
    c.cop = CmpKind::Gt;
    c.a = ln;
    c.b = const_int(0);
    return def(t_bool(), std::move(c));
}

VReg Lowerer::class_default_str(TypePtr ty, VReg obj) {
    // 0.952（静默错值）：**枚举成员的 str 是 `ClassName.member`**（CPython 口径），
    // 原来一律走默认的 `<ClassName object>`。
    //
    // 枚举成员对象是编译器生成的实例，带 `name` / `value` 字段（lower/class.cpp）。
    // 这里运行期读 `name` 字段再与类名 StrConcat —— StrConcat 是纯函数、不接管
    // 实参所有权，所以读出来的借用引用可以直接用，不需要 inc。
    if (ty && ty->cls && ty->cls->is_enum && obj != kNoReg) {
        const FieldInfo* nfl = ty->cls->field("name");
        int nidx = ty->cls->field_index("name");
        if (nfl && nidx >= 0) {
            VReg nm = field_load(obj, 8 * (1 + nidx), nfl->ty);
            VReg head = call_runtime(RtFn::StrConcat, t_str(),
                                     {const_str(ty->cls->name), const_str(".")});
            push_temp(head);
            VReg out = call_runtime(RtFn::StrConcat, t_str(), {head, nm});
            push_temp(out);
            return out;
        }
    }
    std::string name = ty && ty->cls ? ty->cls->name : "object";
    return const_str("<" + name + " object>");
}

VReg Lowerer::class_default_repr(TypePtr ty, VReg obj) {
    // 0.952（静默错值）：**枚举成员的 repr 是 `<ClassName.member: value>`**
    // （CPython 口径），原来是默认的 `<ClassName object>`。
    //
    // 与 `class_default_str` 同源：成员对象带 `name` / `value` 字段，运行期读出来
    // 再拼。value 只处理 int / float（枚举值绝大多数是这两种）；其它类型退回默认
    // 描述 —— 宁可不精确也不静默错值。
    if (ty && ty->cls && ty->cls->is_enum && obj != kNoReg) {
        const FieldInfo* nfl = ty->cls->field("name");
        const FieldInfo* vfl = ty->cls->field("value");
        int nidx = ty->cls->field_index("name");
        int vidx = ty->cls->field_index("value");
        if (nfl && vfl && nidx >= 0 && vidx >= 0) {
            VReg nm = field_load(obj, 8 * (1 + nidx), nfl->ty);
            TypePtr vty = vfl->ty;
            VReg vs = kNoReg;
            if (vty && (is_int_kind(vty->kind) || vty->kind == TyKind::Bool)) {
                VReg vv = field_load(obj, 8 * (1 + vidx), vty);
                vs = call_runtime(RtFn::StrFromI64, t_str(), {vv});
            } else if (vty && vty->kind == TyKind::Float) {
                VReg vv = field_load(obj, 8 * (1 + vidx), vty);
                vs = call_runtime(RtFn::StrFromF64, t_str(), {vv});
            }
            if (vs != kNoReg) {
                push_temp(vs);
                auto cat = [&](VReg a, VReg b) {
                    VReg r = call_runtime(RtFn::StrConcat, t_str(), {a, b});
                    push_temp(r);
                    return r;
                };
                VReg head = cat(const_str("<"), const_str(ty->cls->name));
                head = cat(head, const_str("."));
                head = cat(head, nm);
                head = cat(head, const_str(": "));
                head = cat(head, vs);
                head = cat(head, const_str(">"));
                return head;
            }
        }
    }
    std::string name = ty && ty->cls ? ty->cls->name : "object";
    return const_str("<" + name + " object>");
}

}  // namespace pyadamas
