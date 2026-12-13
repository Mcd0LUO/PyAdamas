// typecheck/call.cpp —— 调用入口、参数检查与 builtin 判定
#include "typecheck/typecheck.h"
#include "typecheck/contract.h"

#include "model/module_info.h"
#include "common/pa_format.h"
#include <algorithm>
#include <unordered_set>
#include <ranges>

namespace pyadamas {
namespace {

TypePtr literal_type(const LiteralValue& lit) {
    switch (lit.kind) {
        case LiteralValue::Kind::None: return t_none();
        case LiteralValue::Kind::Bool: return t_bool();
        case LiteralValue::Kind::Int: return t_int();
        case LiteralValue::Kind::Float: return t_float();
        case LiteralValue::Kind::Str: return t_str();
        case LiteralValue::Kind::Bytes: return t_bytes();
        case LiteralValue::Kind::Big: return t_big();
    }
    return t_unknown();
}

// 形参类型回填（未标注形参 p.ty = 实参类型）时，把实参类型里的「洞」
// 克隆成新洞：洞是**可变**的（会被后续调用点 / 函数体 / 声明路径原地填），
// 直接共享实参的洞会让形参的单态化反向改写调用方变量/表达式的元素类型。
// 实测 tools/audit_dict_writes.py：
//   `_count_by([e for e in events ...], lambda e: e.site)` 把 items 形参回填
//   成 list[<events 的元素洞>]（洞与 events 共享）；下一个
//   `_count_by([(st, ev) for ...], ...)` 的 list[tuple[unknown, unknown]] 调用点
//   填 items 的洞时，把 events 的元素类型一起改成 tuple，随后
//   `e.is_write` / `e.phase` 全部报「attribute access is only supported as a
//   method call」。只克隆洞节点，具体子树仍共享（类型树按值不可变）。
auto clone_holes(const TypePtr& t, int depth) -> TypePtr {
    if (!t || depth > 6) return t;
    if (t->kind == TyKind::Unknown) {
        if (t.get() == t_unknown().get() || is_union_ty(t)) return t;
        return fresh_hole();
    }
    bool has_hole = false;
    for (const auto& s : t->sub)
        if (s && ty_contains_hole(s, depth + 1)) { has_hole = true; break; }
    if (!has_hole) return t;
    auto n = std::make_shared<Type>(*t);
    n->sub.clear();
    n->sub.reserve(t->sub.size());
    for (const auto& s : t->sub) n->sub.push_back(clone_holes(s, depth + 1));
    return n;
}

}  // namespace

TypePtr TypeChecker::call(Call& c) {
        // 0.952：itertools.chain.from_iterable(xs) —— chain 是函数对象，其上的
        // from_iterable 在类型系统里没有方法表，这里按语法形态特判。
        if (auto* fa = dynamic_cast<Attribute*>(c.func.get())) {
            if (auto* inner = dynamic_cast<Attribute*>(fa->value.get())) {
                if (auto* n = dynamic_cast<Name*>(inner->value.get());
                    n && inner->attr == "chain" && fa->attr == "from_iterable") {
                    if (auto mod = lookup_module_alias(n->id);
                        mod && mod->builtin && mod->name == "itertools") {
                        if (!c.keywords.empty()) {
                            err(c.line, c.col,
                                "itertools.chain.from_iterable() does not take keyword arguments");
                            for (auto& kw : c.keywords) expr(*kw.value);
                        }
                        if (c.args.size() != 1) {
                            err(c.line, c.col,
                                pa_format("itertools.chain.from_iterable() expects 1 argument, got {}",
                                            c.args.size()));
                            for (auto& arg : c.args) expr(*arg);
                            return mk_list(t_unknown());
                        }
                        TypePtr at = expr(*c.args[0]);
                        if (at && at->kind != TyKind::Unknown && at->kind != TyKind::List &&
                            at->kind != TyKind::Tuple && at->kind != TyKind::Set &&
                            at->kind != TyKind::Range)
                            err(c.args[0]->line, c.args[0]->col,
                                "itertools.chain.from_iterable() expects an iterable");
                        return mk_list(t_unknown());
                    }
                }
            }
        }

        // 按被调表达式形态分流：名字、属性、任意值。
        if (auto* n = dynamic_cast<Name*>(c.func.get())) return call_name(*n, c);
        if (auto* a = dynamic_cast<Attribute*>(c.func.get())) return call_attr(*a, c);
        return call_value(c);
    }

TypePtr TypeChecker::check_args(const FuncInfoPtr& fn, Call& c) {
        if (fn && fn->name.starts_with("random.")) {
            if (auto r = random_call(fn->name.substr(7), c)) return *r;
        }
        if (fn && fn->name.starts_with("itertools.")) {
            if (auto r = itertools_call(fn->name.substr(10), c)) return *r;
        }
        if (fn && fn->name.starts_with("operator.")) {
            if (auto r = operator_call(fn->name.substr(9), c)) return *r;
        }
        if (fn && fn->name.starts_with("collections.")) {
            if (auto r = collections_call(fn->name.substr(12), c)) return *r;
        }
        if (fn && fn->name.starts_with("json.")) {
            if (auto r = json_call(fn->name.substr(5), c)) return *r;
        }
        if (fn && fn->name.starts_with("functools.")) {
            if (auto r = functools_call(fn->name.substr(10), c)) return *r;
        }
        if (fn && fn->c_lazy)
            return check_c_lazy(c, fn->c_symbol.empty() ? fn->name : fn->c_symbol);
        // 实参和关键字实参都只求值一次。之前关键字值在循环里被求了两次，
        // 一次的类型错误会重复报两遍。
        struct PosArg {
            TypePtr ty;
            Expr* source;
            bool dynamic_star = false;
        };
        std::vector<PosArg> positional;
        positional.reserve(c.args.size());
        bool has_dynamic_star = false;
        for (auto& arg : c.args) {
            if (arg->kind != ExprKind::Starred) {
                TypePtr want;
                if (fn && positional.size() < fn->pos.size()) want = fn->pos[positional.size()].ty;
                positional.push_back({expr_expected(arg.get(), want), arg.get()});
                continue;
            }
            auto t = expr(*static_cast<Starred&>(*arg).value);
            if (t && t->kind == TyKind::Tuple && !t->variadic) {
                // Lowering expands a fixed tuple slot by slot. A joined
                // element type loses both the arity and numeric ABI facts.
                for (auto& elem : t->sub) positional.push_back({elem, arg.get()});
            } else {
                has_dynamic_star = true;
                positional.push_back({iter_elem(t, arg->line, arg->col), arg.get(), true});
            }
        }
        std::vector<std::pair<std::string, TypePtr>> kws;
        kws.reserve(c.keywords.size());
        for (auto& kw : c.keywords) {
            TypePtr want;
            if (fn)
                for (auto& wp : fn->kwonly)
                    if (wp.name == kw.arg) want = wp.ty;
            kws.emplace_back(kw.arg, expr_expected(kw.value.get(), want));
        }

        if (!fn || fn->unchecked) return t_unknown();

        const size_t npos = fn->pos.size();
        std::vector<bool> filled(npos, false);
        std::vector<bool> kw_filled(fn->kwonly.size(), false);
        // **mapping 调用：键在静态上不可知，缺参检查必须整体放弃
        bool has_dstar = false;
        for (auto& [name, ty] : kws)
            if (name.empty()) has_dstar = true;

        if (!has_dynamic_star && positional.size() > npos && !fn->varargs) {
            err(c.line, c.col,
                pa_format("function '{}' takes {} positional argument{} but {} were given",
                            fn->name, npos, npos == 1 ? "" : "s", positional.size()),
                "E2003");
        }

        // cimport 的 ptr/ptr[T]：除原始地址外，还接受底层布局兼容的缓冲区。
        // 返回 0 表示不是缓冲区（交给 assignable），1 兼容，-1 元素不匹配。
        auto cptr_buffer = [](CKind elem, bool opaque, TypePtr ty) -> int {
            if (!ty) return 0;
            // addr(struct) 的机器表示就是结构体 payload 的地址，ptr/ptr[T]
            // 都能直接接收；C 结构体指针字段/返回值是 Optional[StructPtr]。
            if (ty->kind == TyKind::StructPtr) return 1;
            if (ty->kind == TyKind::Optional && !ty->sub.empty() &&
                ty->sub[0]->kind == TyKind::StructPtr)
                return 1;
            if (ty->kind == TyKind::List) {
                if (opaque) return -1;
                if (ty->sub.empty() || !ty->sub[0]) return 0;
                TyKind e = ty->sub[0]->kind;
                if (elem == CKind::None)
                    return (e == TyKind::Float || e == TyKind::Int) ? 1 : -1;
                if (elem == CKind::Float) return e == TyKind::Float ? 1 : -1;
                if (elem == CKind::Int) return e == TyKind::Int ? 1 : -1;
                return -1;
            }
            // 0.536：pa_buffer 的连续内存同样按元素类型匹配（float64/i32/f32）。
            // 无类型 ptr 直接接受；宽度不匹配按 -1 报错，不静默重解释。
            if (ty->kind == TyKind::Buffer) {
                if (opaque) return 1;
                if (ty->sub.empty() || !ty->sub[0]) return 0;
                // 0.537（f32 方案①）：元素宽度必须与 ptr[T] 的 T 一致；32 位 buffer
                // 只接受**裸 ptr**（调用方自己给正确字节数），否则 8 字节步长读越界。
                if (elem == CKind::None) return 1;
                if (ty->celem == CKind::Float32 || ty->celem == CKind::Int32) return -1;
                if (elem == CKind::Float) return ty->celem == CKind::Float ? 1 : -1;
                if (elem == CKind::Int) return 1;
                return -1;
            }
            if (ty->kind == TyKind::Bytes) return (opaque || elem != CKind::None) ? -1 : 1;
            return 0;
        };

        // 未标注的形参用实参类型回填（单态化）。回填后函数体要按新签名
        // 重查；同一形参被多种类型调用则退回 unknown，不误杀 Python 的
        // 0.864：本模块没有定义的函数（跨模块导入 / 接口解码）其形参 ABI 已在
        // 定义模块编译时冻结。调用点回填形参类型会让调用方按新类型装填寄存器，
        // 与被调方实际 ABI 不一致 —— 实测 def lam(x, y): float(x)+float(y) 定义在
        // m10、入口用 float 调用时静默输出 9.2e18（BUG_XMOD_CALLBACK 的表亲）。
        // 只允许对本模块定义的签名做单态回填。
        auto local_sig = [&](const FuncInfoPtr& sig) {
            if (!sig) return false;
            if (signature_defs_.find(sig.get()) != signature_defs_.end()) return true;
            if (sig->outer && signature_defs_.find(sig->outer) != signature_defs_.end()) return true;
            return false;
        };
        const bool foreign = !local_sig(fn);

        // 多态用法。
        auto bind_param = [&](Param& p, size_t idx, TypePtr ty, int line, int col,
                              bool is_default = false, Expr* arg_expr = nullptr) {
            // 0.869：严格契约模式下未标注形参不会被回填，p.ty 可能仍是 null。
            // 后续判定统一按 unknown 处理（原来靠回填掩盖了这个空值）。
            if (!p.ty) p.ty = t_unknown();
            // Bound and unbound calls to a method must use the same evidence.
            Param* source = nullptr;
            if (fn->outer) {
                auto& params = p.kwonly ? fn->outer->kwonly : fn->outer->pos;
                const size_t k = p.kwonly ? idx : idx + fn->outer_off;
                if (k < params.size() && params[k].name == p.name) source = &params[k];
            }
            auto copy_inference = [](Param& to, const Param& from) {
                to.ty = from.ty ? from.ty : t_unknown();  // 0.872：outer 形参可能未标注（ty=null）
                to.inferred = from.inferred;
                to.multi = from.multi;
                to.omitted_none = from.omitted_none;
                to.none_ev = from.none_ev;
            };
            if (source) copy_inference(p, *source);
            if (!p.ty) p.ty = t_unknown();  // copy_inference 之后重新兜底
            auto sync = [&]() {
                if (!source) return;
                copy_inference(*source, p);
                fn->outer->sig_dirty = true;
            };
            auto mixed_float = [&]() {
                err(line, col,
                    pa_format("argument '{}' of '{}' is used with both float and "
                                "non-float values; annotate the parameter type",
                                p.name, fn->name));
            };
            // R24（正确性 P0）：保留「形参可能为 None」的观测事实。
            //
            // 未标注形参按调用点单态回填（p.ty = 实参类型）是性能关键路径，
            // 但 None 不能被单态消除：数值槽放不下 None（汇编层 None 就是 0，
            // 与 int 0 / +0.0 同形）。形参一旦被钉成数值类型，降级器会把
            // `p is None` 折成常量 false（0.952 的静态折叠），而传 None 的调用点
            // 只是把 0 塞进数值槽 —— 两个错误叠加成静默错值（R23 selfhost12：
            // 三路 if/elif/else 恒走 else，基线也错）。
            //
            // 证据来源：a) 实参静态类型可能是 None（显式 None / Optional /
            // 含 None 成员的联合，例如 d.get(k)）；b) 调用点省略实参、用到了
            // None 默认值（下方 omitted_none 路径）。与「先单态成具体类型、后传
            // None」既有的退化路径（p.inferred → 退回 unknown）保持同一口径：
            // 一旦观测到 None，形参就不能再被单态成**数值**类型（None 与 0 同形
            // 的冲突域，见 ty_num_none_ambiguous），退回 unknown 动态通道；堆类型
            // （str/类/容器）的 None 是 NULL，运行期 `is None` 判定本来就正确，
            // 不做额外退化（避免无谓的产物变化）。
            // 只对「未标注 / 已由调用点推断」的形参生效；显式非 Optional 标注
            // （int 等）仍走原有 E2002。
            const bool none_evidence = ty && ty_may_be_py_none(ty);
            if (!foreign && !p.ann_unknown && none_evidence &&
                (p.inferred ||
                 (p.ty && p.ty->kind == TyKind::Unknown && !is_union_ty(p.ty)))) {
                p.none_ev = true;
                if (source) source->none_ev = true;
                // float 槽也收不下 None（None == +0.0 的位模式），沿用既有
                // 「不能进 float 槽」判据：后续 float 实参报混用错误，与
                // tests/fail/f62/f66（None 默认值 + float）口径一致。
                p.omitted_none = true;
                if (p.inferred && p.ty && p.ty->kind != TyKind::Float &&
                    ty_num_none_ambiguous(p.ty)) {
                    // 已单态的数值形参：退回 unknown 动态通道，并让函数体按新
                    // 签名重查（`p is None` 重新变成运行期判定）。
                    p.ty = t_unknown();
                    p.inferred = false;
                    p.multi = true;
                    fn->sig_dirty = true;
                }
                sync();
            }
            // 显式 object/Any 标注：故意保持 unknown 域，不回填、不报
            // float 混用——调用点对 float 实参装箱（AnyFromF64），callee
            // 按 unknown 动态分派。这是 argparse.add_argument(default=...)
            // 这类异构 API 的前提。
            // EXPERIMENT(BARE_CONTAINER_HOLE)：含洞容器在 ann_unknown 早退**之前**填洞。
            // 0.951 的 same_degradable_shell 已保证多态退化保结构，此处只在
            // 「洞确实被填满」时接管，并把形参标记成调用点推断。
            if (!foreign && p.ty && p.ty->kind != TyKind::Unknown &&
                ty_contains_hole(p.ty, 0) && ty && ty->kind != TyKind::Unknown) {
                fill_holes_recursive(p.ty, ty, 0);
                if (!ty_contains_hole(p.ty, 0)) {
                    p.inferred = true;
                    fn->sig_dirty = true;
                    sync();
                    return;
                }
            }
            if (p.ann_unknown && !p.inferred) return;
            if (is_default && ty && ty->kind == TyKind::None) {
                if (p.ty && p.ty->kind == TyKind::Float) mixed_float();
                if (is_unknown(p.ty) || p.inferred) {
                    p.omitted_none = true;
                    if (source) source->omitted_none = true;
                }
                return;
            }
            if (ty && ty->kind == TyKind::Float && (p.multi || p.omitted_none)) {
                mixed_float();
                return;
            }
            if (p.multi) {
                // 已经退化过（p.multi）的形参，后续调用原先无条件放行。但若退化
                // 保住了容器外壳，后续实参连外壳都对不上（list[unknown] 收到
                // 标量），放行就等于让容器 ABI 去接标量 —— 实测
                // tests/run/206_list_store_kind.py 的 ident(x) 先被 list 调用、
                // 再被标量调用，段错误。此时必须把签名退回裸 unknown（动态通道
                // 是唯一能同时容纳两者的表示），让函数体按 unknown 重查。
                if (p.ty && !is_unknown(p.ty) && !same_degradable_shell(p.ty, ty)) {
                    p.ty = t_unknown();
                    fn->sig_dirty = true;
                    sync();
                }
                return;
            }
            if (p.cptr) {
                int r = cptr_buffer(p.cptr_elem, p.cptr_opaque, ty);
                if (r == 1) return;
                if (r == -1) {
                    std::string want;
                    if (p.cptr_opaque)
                        want = "an opaque C pointer";
                    else if (p.cptr_elem == CKind::Float)
                        want = "list[float] for 'ptr[float]'";
                    else if (p.cptr_elem == CKind::Int)
                        want = "list[int] for 'ptr[int]'";
                    else
                        want = "list[float], list[int] or bytes for 'ptr'";
                    if (ty && ty->kind == TyKind::Buffer) {
                        // buffer 被拒的真实原因是**元素宽度**，不是「类型不对」：
                        // buffer_i32/buffer_f32 是 4 字节元素，冒充 ptr[int]/ptr[float]
                        // 会让 C 侧按 8 字节步长读越界。别让用户去猜「expects list」。
                        const bool narrow = ty->celem == CKind::Int32 ||
                                            ty->celem == CKind::Float32;
                        err(line, col,
                            pa_format("argument '{}' of '{}' cannot take this buffer: "
                                        "it has {}-byte elements, but {} is {}-byte; pass the "
                                        "bare 'ptr' (with a byte count) or use buffer(n) "
                                        "(8-byte elements)",
                                        p.name, fn->name, narrow ? 4 : 8, want,
                                        p.cptr_elem == CKind::Float ? 8 : 8));
                        return;
                    }
                    err(line, col,
                        pa_format("argument '{}' of '{}' expects {}, got '{}'", p.name,
                                    fn->name, want, type_name(ty)),
                        "E2002");
                    return;
                }
            }
            // **标注里含类型洞（裸 `list` / `set` / `dict` / `tuple`）时，
            // 也走调用点回填，而不是当成「已标注」直接比对。**
            //
            // 裸 `list` 解析成 `list[fresh_hole]`，kind 是 List 不是 Unknown，
            // 原来会跳过下面这个回填分支、直接落到 assignable(p.ty, ty) ——
            // assignable 对 `list[hole]` vs `list[int]` 返回 true（unknown 与任何
            // 类型兼容），但**不回填**，于是洞永远是空的，参数停在 list[unknown]。
            //
            // 结果：`def f(xs: list)` 比 `def f(xs)` 还差 —— 后者 p.ty 是 Unknown，
            // 能走回填分支拿到 list[int]。这是结构性缺陷。
            //
            // 修法：含洞时先递归填洞，再继续原有的 assignable 检查（填完就
            // 等价于用户写了 `list[int]`，后续逻辑不变）。
            const bool ty_has_hole = p.ty && p.ty->kind != TyKind::Unknown &&
                                     ty_contains_hole(p.ty, 0);
            if (!foreign && ty_has_hole && ty && ty->kind != TyKind::Unknown) {
                fill_holes_recursive(p.ty, ty, 0);
                fn->sig_dirty = true;
                sync();
            }
            // 实参是带洞容器、形参具体（f({}) 传 dict[str,str]）：把形参
            // 类型填进实参的洞，空字面量才按正确的键/值种类建表。
            if (!foreign && ty && p.ty && ty_contains_hole(ty, 0) &&
                !ty_contains_hole(p.ty, 0))
                fill_holes_recursive(ty, p.ty, 0);
            // R24（容器元素版 P0）：已单态出具体元素类型的容器形参，遇到
            // 「元素类型真正未知」的实参（[None] / 异构字面量 → list[unknown]）
            // 不能按具体元素收：未知元素可能含 None，元素上的 `p is None` 会被
            // 降级器折成常量 false（与标量形参同一个坑）。保容器外壳、把元素
            // 退成 unknown，让函数体按新签名重查。空字面量的洞不算（会先被上面
            // 的填洞路径处理）。
            if (!foreign && p.inferred && p.ty && ty &&
                !ty_contains_hole(p.ty, 0) && !ty_contains_hole(ty, 0) &&
                same_degradable_shell(p.ty, ty) && container_has_unknown_elem(ty) &&
                !container_has_unknown_elem(p.ty)) {
                p.ty = degrade_to_element_unknown(p.ty);
                fn->sig_dirty = true;
                sync();
            }
            // 联合形参（kind 仍是 Unknown，带成员表）不能走下面这条「未知形参
            // → 回填并放行」的捷径，否则 float 能进 int | str（0.488 Bug A）。
            // 0.869（M1b）：严格契约模式下不再按调用点回填 ABI —— 缺信息就是缺信息，
            // 由契约检查报错，而不是猜一个类型再让跨模块 ABI 对不上。
            if (!foreign && !contract_forced() &&
                (!p.ty || (p.ty->kind == TyKind::Unknown && !is_union_ty(p.ty))) &&
                !(p.none_ev && ty_num_none_ambiguous(ty))) {
                // 实参是 None 时不回填：None 是「没传 / 清空」的哨兵，不是
                // 「这个形参就是 NoneType」。回填了会把 copy._reconstruct(x,
                // None, *rv) 这种调用点的 memo 钉成 None，随后 memo[k]=v
                // 就报「NoneType 不支持下标赋值」。留 unknown，等真正带
                // 类型的调用点（或干脆一直 unknown）来决定。
                if (ty && ty->kind != TyKind::Unknown && ty->kind != TyKind::None) {
                    // 洞克隆：形参类型不能和实参共享可变的洞节点（见 clone_holes）。
                    p.ty = clone_holes(ty, 0);
                    p.inferred = true;
                    fn->sig_dirty = true;
                    sync();
                }
                return;
            }
            // Inferred float is not permission to convert an integer: float
            // and non-float calls need distinct representations. Check both
            // orders before assignable(), which allows int -> float.
            if (p.inferred && !is_unknown(ty) &&
                ((p.ty->kind == TyKind::Float) != (ty->kind == TyKind::Float))) {
                mixed_float();
                return;
            }
            // 定宽形参 + 字面量实参：范围内隐式 coerce（超范围在此报错）。
            // 非字面量 int 实参窄化到定宽形参仍然要求显式 cast。
            if (arg_expr && (is_fixed_int(p.ty) || p.ty->kind == TyKind::Big) &&
                accept_literal_into(p.ty, arg_expr))
                return;
            // 定宽元素容器形参 + 字面量容器实参：逐元素 coerce（同口径）。
            if (arg_expr && coerce_container_literal(p.ty, arg_expr))
                return;
            if (assignable(p.ty, ty)) return;
            if (p.inferred) {
                // Keep the existing fallback for other incompatible types.
                // Sharing a register class is not general dynamic dispatch.
                // 退化只丢**冲突的元素类型**，保留容器外壳 —— 但**仅当两个调用点
                // 都同意这个外壳时**：list[int] 与 list[str] 冲突 → list[unknown]。
                // 裸 unknown 会让降级层认不出它是容器（sorted() cannot iterate
                // over 'unknown'），把本来能编译的程序判死。
                //
                // 外壳不一致（list[int] vs int）时**必须**退回裸 unknown：
                // unknown 是动态通道，list[unknown] 是容器 ABI，两者在降级层是
                // 不同表示，不能互换。实测 vt_isolate_runtime_guard.py
                // （spawn_it(values) 后 spawn_it(7)）把 int 当列表指针解引用 →
                // 段错误。same_degradable_shell 就是这条判据。
                p.ty = same_degradable_shell(p.ty, ty) ? degrade_to_element_unknown(p.ty)
                                                      : t_unknown();
                p.inferred = false;
                p.multi = true;
                fn->sig_dirty = true;
                sync();
                return;
            }
            // 基类 __init__ 显式接收子类 self（Base.__init__(self,...)）合法。
            if (p.name == "self" && ty && ty->kind == TyKind::Class) return;
            // R16：原生签名表形参与实参不匹配时，check 模式按 unknown 放行
            // （前端宽、后端严）；build 仍报 E2002，不会生成错误 ABI 的代码。
            if (fn->native_sig && lenient_native()) return;
            err(line, col,
                pa_format("argument '{}' of '{}' expects '{}', got '{}'", p.name, fn->name,
                            type_name(p.ty), type_name(ty)),
                "E2002");
        };

        size_t pos_i = 0;
        bool uncertain_pos = false;
        for (const auto& a : positional) {
            if (a.dynamic_star && pos_i < npos) uncertain_pos = true;
            if (uncertain_pos) continue;
            if (pos_i < npos) {
                filled[pos_i] = true;
                bind_param(fn->pos[pos_i], pos_i, a.ty, a.source->line, a.source->col,
                           false, a.source);
                ++pos_i;
            } else if (fn->varargs) {
                // EXPERIMENT(VARARG_HOLE)：*args 位置的裸容器标注同样含洞
                // （`def f(*xs: list)` 的 vararg_ty 是 list[fresh_hole]）。
                // 原来这里只做 assignable，从不填洞 —— 于是 *args 形态永远
                // 停在 func(*list[unknown])。复用与普通形参相同的填洞 + 保结构
                // 退化判据。
                if (!foreign && fn->vararg_ty && ty_contains_hole(fn->vararg_ty, 0) &&
                    a.ty && a.ty->kind != TyKind::Unknown) {
                    fill_holes_recursive(fn->vararg_ty, a.ty, 0);
                    if (!ty_contains_hole(fn->vararg_ty, 0)) {
                        fn->sig_dirty = true;
                    }
                }
                if (!assignable(fn->vararg_ty, a.ty)) {
                    // 与普通形参同口径的多态退化：外壳一致时保结构，否则退裸
                    // unknown（unknown 是动态通道，list[unknown] 是容器 ABI）。
                    if (!is_unknown(fn->vararg_ty) &&
                        same_degradable_shell(fn->vararg_ty, a.ty)) {
                        fn->vararg_ty = degrade_to_element_unknown(fn->vararg_ty);
                        fn->sig_dirty = true;
                    } else if (!is_unknown(fn->vararg_ty)) {
                        fn->vararg_ty = t_unknown();
                        fn->sig_dirty = true;
                    }
                }
            }
        }

        for (auto& [name, ty] : kws) {
            if (name.empty()) continue;  // **mapping：键在静态上不可知
            auto pit = std::find_if(fn->pos.begin(), fn->pos.end(),
                                    [&](const Param& p) { return p.name == name; });
            if (pit != fn->pos.end()) {
                size_t idx = static_cast<size_t>(pit - fn->pos.begin());
                if (idx < fn->n_posonly) {
                    if (fn->kwargs) continue;  // The name belongs to **kwargs, not this slot.
                    err(c.line, c.col, pa_format("'{}' is a positional-only argument of '{}'",
                                                   name, fn->name));
                    continue;
                }
                if (filled[idx]) {
                    // 同一个参数被位置实参和关键字实参同时指定（或关键字重复）
                    err(c.line, c.col,
                        pa_format("'{}' got multiple values for argument '{}'", fn->name, name));
                    continue;
                }
                filled[idx] = true;
                bind_param(*pit, idx, ty, c.line, c.col);
                continue;
            }
            auto kit = std::find_if(fn->kwonly.begin(), fn->kwonly.end(),
                                    [&](const Param& p) { return p.name == name; });
            if (kit != fn->kwonly.end()) {
                size_t idx = static_cast<size_t>(kit - fn->kwonly.begin());
                if (kw_filled[idx]) {
                    err(c.line, c.col,
                        pa_format("'{}' got multiple values for argument '{}'", fn->name, name));
                    continue;
                }
                kw_filled[idx] = true;
                bind_param(*kit, idx, ty, c.line, c.col);
                continue;
            }
            if (!fn->kwargs) {
                // R16：原生签名表未覆盖的关键字在 check 模式放行（前端宽、后端
                // 严；build 仍在这里报错，不会生成忽略关键字的错误代码）。
                if (fn->native_sig && lenient_native()) continue;
                err(c.line, c.col,
                    pa_format("'{}' got an unexpected keyword argument '{}'", fn->name, name));
            }
        }

        // 缺参检查：位置参数可以被关键字补上，关键字参数只能靠关键字
        std::string missing;
        auto add_missing = [&](const std::string& n) {
            if (!missing.empty()) missing += ", ";
            missing += "'" + n + "'";
        };
        auto bind_default = [&](Param& p, size_t idx) {
            if (!p.has_default) {
                add_missing(p.name);
                return;
            }
            // Only a default actually used by this call is type evidence.
            // Nonliteral defaults are not supported by the call lowerer.
            if (!p.default_lit) return;
            const auto* impl = fn->outer ? fn->outer : fn.get();
            const auto it = signature_defs_.find(impl);
            const bool can_recheck = it != signature_defs_.end() &&
                (!func_owners_.contains(it->second) ||
                 std::ranges::find(func_defs_, it->second) != func_defs_.end());
            TypePtr ty = literal_type(*p.default_lit);
            // 定宽形参的整数字面量默认值：范围内的常量直接兼容
            // （default_lit 里是编译期常量，降级按形参类型生成常量）。
            if (p.ty && is_fixed_int(p.ty) &&
                p.default_lit->kind == LiteralValue::Kind::Int &&
                (int_literal_fits(p.ty, p.default_lit->i) ||
                 (p.ty->kind == TyKind::U64 && p.default_lit->u64)))
                return;
            if (can_recheck) {
                bind_param(p, idx, ty, c.line, c.col, true);
                // The invocation may go through a vtable. Validate any newly
                // inferred FP argument against the module's possible overrides.
                if (ty->kind == TyKind::Float && p.inferred) {
                    if (auto owner = func_owners_.find(it->second);
                        owner != func_owners_.end() && owner->second)
                        methods_with_float_defaults_.insert(it->second);
                }
            } else if (!p.ann_unknown &&
                       ((ty->kind == TyKind::Float && (!p.ty || p.ty->kind != TyKind::Float)) ||
                        (ty->kind == TyKind::None && p.ty && p.ty->kind == TyKind::Float))) {
                err(c.line, c.col, pa_format(
                    "default for '{}' of '{}' has no compatible compiled parameter type",
                    p.name, fn->name));
            }
        };
        if (!has_dstar) {
            if (!uncertain_pos)
                for (size_t i = 0; i < npos; ++i)
                    if (!filled[i]) bind_default(fn->pos[i], i);
            for (size_t i = 0; i < fn->kwonly.size(); ++i)
                if (!kw_filled[i]) bind_default(fn->kwonly[i], i);
        }
        if (!missing.empty())
            err(c.line, c.col,
                pa_format("function '{}' missing required argument{}: {}", fn->name,
                            missing.find(',') == std::string::npos ? "" : "s", missing));

        if (fn->ret) {
            // 合成生成器函数的返回类型跟着形参回填走：第一次检查时形参
            // 还是 unknown，重查后才是 Generator[T]。
            if (fn->name.rfind("__pyadamas$gen_", 0) == 0) {
                genexpr_call_sites_[&c] = fn;
                // **同步重查**：`for v in (x for x in xs)` 的循环变量类型
                // 取 iter_elem(调用结果)；如果等到 worklist 末尾再刷新，
                // 调用点早已按 Generator[unknown] 给 v 定过型（0.322 P0：
                // 生成器表达式丢浮点元素类型，打印 double 位模式）。
                recheck_synth_gen(fn);
            }
        }
        // 0.951（编译速度）：被调函数体还没检查过就地查一次 —— 前向调用链
        // 否则要靠整模块重跑把返回类型一格一格推出来（O(N²)）。
        // 见 TypeChecker::ensure_body_checked 的注释。
        // R23：函数值合流签名别名回填（见 FuncInfo::sig_aliases）。fs = [f, g] 里
        // join 只保留一个签名，调用点回填也只写那一个函数；其余候选的函数体停在
        // unknown，需要类型才能降级的语句编不过。这里按同一份实参证据回填候选的
        // 同位置形参（只传播调用点推断出的具体类型；候选已有具体类型时不覆盖）。
        if (fn && !foreign && fn_sig_alias_on() && !fn->sig_aliases.empty()) {
            for (auto& alias_w : fn->sig_aliases) {
                FuncInfoPtr alias = alias_w.lock();
                if (!alias || alias == fn || alias->outer || fn->outer) continue;
                if (alias->pos.size() != fn->pos.size()) continue;
                bool dirty = false;
                for (size_t i = 0; i < fn->pos.size(); ++i) {
                    const Param& src = fn->pos[i];
                    Param& dst = alias->pos[i];
                    // R24：None 证据也要镜像。别名候选可能已被它自己的直接
                    // 调用点单态成数值类型；间接调用实参里的 None 会落进那个
                    // 数值槽（None == 0），而函数体里的 `is None` 已被折成常量。
                    if (src.none_ev) {
                        if (!dst.none_ev) {
                            dst.none_ev = true;
                            dst.omitted_none = dst.omitted_none || src.omitted_none;
                            if (dst.inferred && dst.ty && dst.ty->kind != TyKind::Float &&
                                ty_num_none_ambiguous(dst.ty)) {
                                dst.ty = t_unknown();
                                dst.inferred = false;
                                dst.multi = true;
                            }
                            dirty = true;
                        }
                        // 数值/float 已单态的候选不再镜像具体类型（上面已退化，或
                        // float 走混用报错）；堆类型（str/类/容器）的 None 是 NULL，
                        // 运行期判定正确，照常镜像以保留调用点推断。
                        if (src.inferred && src.ty &&
                            (src.ty->kind == TyKind::Float || ty_num_none_ambiguous(src.ty)))
                            continue;
                    }
                    if (!src.inferred) continue;
                    if (!src.ty || is_unknown(src.ty)) continue;
                    if (dst.ty && !is_unknown(dst.ty)) continue;
                    dst.ty = clone_holes(src.ty, 0);
                    dst.inferred = true;
                    dirty = true;
                }
                if (dirty) alias->sig_dirty = true;
            }
        }
        ensure_body_checked(fn);
        return observe_call_result(c, fn, fn->ret ? fn->ret
                                      : fn->ret_known ? t_none() : t_unknown());
    }

bool TypeChecker::is_exception_type(const std::string& n) {
        return is_exception_name(n);
}

bool TypeChecker::is_exception_name(const std::string& n) {
        static const std::unordered_set<std::string> names = {
            "BaseException", "Exception", "ArithmeticError", "AssertionError",
            "AttributeError",  "IndexError",  "KeyError",        "LookupError",
            "MemoryError",     "NameError",   "NotImplementedError", "OSError",
            "UnboundLocalError",
            "IOError",         "OverflowError", "RecursionError", "RuntimeError",
            "StopIteration",   "SyntaxError", "TypeError",       "ValueError",
            "QueueEmpty", "QueueFull",
            "ZeroDivisionError", "FileNotFoundError", "PermissionError",
            "ImportError",     "ModuleNotFoundError", "UnicodeDecodeError",
            "UnicodeEncodeError", "TimeoutError", "SystemExit",   "KeyboardInterrupt",
            "Warning", "DeprecationWarning", "UserWarning", "RuntimeWarning",
            "FutureWarning", "PendingDeprecationWarning", "ResourceWarning",
            "SyntaxWarning", "BytesWarning", "ImportWarning", "UnicodeWarning",
            "EncodingWarning", "ExceptionGroup", "BaseExceptionGroup",
            "EnvironmentError", "ConnectionError", "BrokenPipeError",
            "UnicodeError", "ReferenceError", "BufferError", "EOFError",
            // 文件系统与解释器相关的异常：标准库到处在用，漏一个就是一片未定义名
            "FileExistsError", "IsADirectoryError", "NotADirectoryError",
            "IndentationError", "TabError", "SystemError", "FloatingPointError",
            "BlockingIOError", "ChildProcessError", "ConnectionAbortedError",
            "ConnectionRefusedError", "ConnectionResetError", "InterruptedError",
            "ProcessLookupError", "UnicodeTranslateError", "GeneratorExit",
            "CancelledError",
            "StopAsyncIteration", "WindowsError",  // WindowsError 只在 Windows 上存在（OSError 别名）
            // subprocess 相关：PyAdamas 没有模块限定异常名，按内置名捕获
            "SubprocessError", "TimeoutExpired", "CalledProcessError",
        };
        return names.count(n) > 0;
    }

TypePtr TypeChecker::builtin_value_type(const std::string& n) {
        if (n == "__name__" || n == "__file__" || n == "__doc__") return t_str();
        if (n == "__debug__") return t_bool();
        if (n == "NotImplemented" || n == "Ellipsis") return t_unknown();
        return nullptr;
    }

bool TypeChecker::is_builtin_callable(const std::string& n) {
        static const std::unordered_set<std::string> names = {
            "print",  "len",    "range",  "abs",   "min",     "max",    "sum",
            "buffer", "buffer_i32", "buffer_f32",
            "sorted", "reversed", "enumerate", "zip", "int",  "float",  "str",
            "bool",   "list",   "dict",   "tuple", "set",     "ord",    "chr",
            "repr",   "any",    "all",    "round", "isinstance", "input", "type",
            "map",    "filter", "divmod", "pow",   "hex",     "bin",    "oct",
            // weakref 最小切片（0.953）：stdlib/weakref.py 内部原语
            "_weakref_new", "_weakref_get", "_weakref_count",
            // 装饰器/元编程名字：staticmethod / classmethod / property /
            // lru_cache / wraps 已实现；abstractmethod / dataclass 等其余名字
            // 只做解析，避免真实代码在第一行就报未定义、淹没真正的类型错误
            "staticmethod", "classmethod", "property", "abstractmethod",
            "dataclass", "override", "cached_property", "contextmanager",
            "lru_cache", "wraps", "total_ordering", "singledispatch",
            // 运行时依赖名字：类型无法静态表达，值一律为 unknown
            "open",  "getattr", "setattr", "hasattr", "delattr", "dir",   "vars",
            "id",    "hash",    "iter",    "next",    "slice",   "callable",
            "format", "super",  "exec",    "eval",    "globals", "locals",
            "compile", "__import__", "breakpoint", "help", "memoryview",
            "bytearray", "frozenset", "object", "complex", "bytes",
            "__build_class__",
            "issubclass", "ascii", "aiter", "anext",
            // 内部 intrinsics：stdlib/string.py 的 capwords 走单遍 C 实现
            "__pa_capwords",
            // 内部 intrinsics：stdlib/hashlib.py 的 sha256 走 C 实现
            "__pa_sha256",
            "__pa_sha256_hex",
            // 内部 intrinsics：stdlib/base64.py 的 b64 编解码走 C 实现
            "__pa_b64encode",
            "__pa_b64decode",
            // 内部 intrinsics：stdlib/pprint.py 取 unknown dict 的键值对
            "__pa_any_items",
            // 内部 intrinsics（P4）：stdlib/contextlib.py 的 suppress/closing。
            // 异常类当值后按名字判父子；unknown 值上的零参方法调用（close）。
            "__pa_exc_is_a", "__pa_close",
            // 内部 intrinsic（P4 块3）：stdlib/traceback.py 取 tb 帧链。
            "__pa_tb_frames",
            // site 模块注入的内置名（交互式退出），真实代码里也会用到
            "quit", "exit", "copyright", "credits", "license",
            // 字节长度出口：len 返回码点数，len_bytes 返回 UTF-8 字节数（O(1)）
            "len_bytes",
            // 虚拟线程先验（docs/vthread-design.md）：join/sleep/make_chan
            "join", "sleep", "make_chan",
            // 定宽整数显式转换（P1）：cast_i8/.../cast_u64。宽→窄的唯一
            // 隐式途径之外的手段；语义是 C 式截断 + 回绕（见设计 §1.2/§1.3）。
            "cast_i8", "cast_i16", "cast_i32", "cast_i64", "cast_int",
            "cast_u8", "cast_u16", "cast_u32", "cast_u64", "cast_big",
        };
        return names.count(n) > 0;
    }

// 免写直调的调用点检查：没有声明可查，只求实参类型并推断返回 ABI。
// 规则（ctypes 式契约，调用方负责）：有 float 实参 → 返回按 double；
// 否则按 int。标量标注（x: float = f(...) / -> float 的 return）覆盖推断。
TypePtr TypeChecker::check_c_lazy(Call& c, const std::string& sym) {
        if (!c.keywords.empty()) {
            err(c.line, c.col,
                pa_format("C function '{}' without a declaration does not take keyword "
                            "arguments", sym));
            for (auto& kw : c.keywords) expr(*kw.value);
        }
        bool any_float = false;
        for (auto& arg : c.args) {
            if (arg->kind == ExprKind::Starred) {
                err(arg->line, arg->col,
                    pa_format("'*args' is not supported for C function '{}' without a "
                                "declaration", sym));
                expr(*static_cast<Starred&>(*arg).value);
                continue;
            }
            TypePtr t = expr(*arg);
            if (t && t->kind == TyKind::Float) any_float = true;
        }
        return any_float ? t_float() : t_int();
    }

TypePtr TypeChecker::builtin_type(const std::string& n) {
        auto info = std::make_shared<FuncInfo>();
        info->name = n;
        info->unchecked = true;
        // 具体规则在 builtin_call 里按名字分派，这里只给出可调用标记
        auto t = new_ty(TyKind::Func);
        t->fn = info;
        return t;
    }


}  // namespace pyadamas
