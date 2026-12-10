// typecheck/join.h —— 类型合并/赋值兼容/容器元素合并
//
// typecheck/types.h 的组成部分（纯代码移动，声明顺序不变）：
// 由 typecheck/types.h 末尾统一包含，不要单独 include。
#pragma once

#include <cstdlib>

#include "typecheck/types.h"

namespace pyadamas {

// 联合类型的构造（0.488 修 Bug A）：放在 query.h/type_eq 之后可用。
inline void union_flatten(const TypePtr& t, std::vector<TypePtr>& out) {
    if (!t) return;
    if (is_union_ty(t)) {
        for (auto& m : t->sub) union_flatten(m, out);
        return;
    }
    if (is_unknown(t)) return;  // unknown 成员 = 整个联合退化成 unknown
    for (auto& m : out)
        if (type_eq(m, t)) return;
    out.push_back(t);
}

inline TypePtr mk_union(const TypePtr& a, const TypePtr& b) {
    // 联合也是 kind==Unknown（成员表在 sub 里），不能按「裸 unknown」短路——
    // 否则 mk_union(int | str, float) 直接塌成 unknown，三元以上联合永远建不起来
    // （0.529 实测：三成员标注在 types 里显示 func(unknown)）。
    if ((!is_union_ty(a) && is_unknown(a)) || (!is_union_ty(b) && is_unknown(b)))
        return t_unknown();
    std::vector<TypePtr> ms;
    union_flatten(a, ms);
    union_flatten(b, ms);
    if (ms.empty()) return t_unknown();
    if (ms.size() == 1) return ms[0];
    auto t = new_ty(TyKind::Unknown);
    t->sub = std::move(ms);
    return t;
}

// 真值方向去 None（窄化与 `or` 结果类型推导共用）：
//   Optional[T]        → T
//   含 None 成员的联合   → 去掉 None 后的联合
//   其余（裸 None/具体类型）→ 原样返回
// ptr[T] 的可空性是裸指针语义（celem/cdims 非 None），不是 Python None，不动。
inline TypePtr strip_none(const TypePtr& t) {
    if (!t) return t;
    if (t->kind == TyKind::Optional) {
        if (t->celem != CKind::None || !t->cdims.empty()) return t;
        return t->sub.empty() ? t_unknown() : t->sub[0];
    }
    if (is_union_ty(t)) {
        std::vector<TypePtr> keep;
        bool removed = false;
        for (auto& m : t->sub) {
            if (m && m->kind == TyKind::None) {
                removed = true;
                continue;
            }
            keep.push_back(m);
        }
        if (!removed) return t;
        TypePtr acc = nullptr;
        for (auto& m : keep) acc = acc ? mk_union(acc, m) : m;
        return acc;  // 只剩 None 时返回 nullptr（调用方按「无值可留」处理）
    }
    return t;
}

// ── 类型合并 ──────────────────────────────────────────────────────
// 两个分支的类型不同时取公共上界；同一数值域内做提升，其余情况
// 只要有一边是 Unknown 就取另一边，实在合不了就退化成 Unknown。

// 静态类型是否可能取到 Python None（显式 None / Optional / 含 None 成员的
// 联合）。仅用于「形参可能为 None」的观测事实：调用点单态回填不能把它丢掉。
// 注意 ptr[T] 的可空性是 C 指针语义（celem/cdims 非空），不是 Python None，
// 与 strip_none 的判据保持一致。
inline bool ty_may_be_py_none(const TypePtr& t) {
    if (!t) return false;
    if (t->kind == TyKind::None) return true;
    if (t->kind == TyKind::Optional)
        return t->celem == CKind::None && t->cdims.empty();
    if (is_union_ty(t)) {
        for (auto& m : t->sub)
            if (m && m->kind == TyKind::None) return true;
    }
    return false;
}

// 容器的元素槽是否是**真正的 unknown**（不是待填的洞、不是联合）：
// `[None]` / `[None, None]` / 异构字面量按 list[unknown] 推断（见
// typecheck/expr.cpp 的注释）。它表示「元素类型未知，可能含 None」——
// 调用点把这种容器传给已经单态出具体元素类型的形参时，不能按具体元素
// 收（否则元素上的 `is None` 会被折成常量 false，参见 call.cpp R24）。
// 待填的洞（fresh_hole）不算：那是空字面量，会被调用点正常填满。
inline bool container_has_unknown_elem(const TypePtr& t) {
    if (!t) return false;
    auto real_unknown = [](const TypePtr& e) {
        return e && e->kind == TyKind::Unknown && !is_union_ty(e) &&
               e.get() == t_unknown().get();
    };
    switch (t->kind) {
        case TyKind::List:
        case TyKind::Set:
        case TyKind::Deque:
        case TyKind::Range:
        case TyKind::Chan:
        case TyKind::AsyncQueue:
            return !t->sub.empty() && real_unknown(t->sub[0]);
        case TyKind::Dict:
            return t->sub.size() >= 2 &&
                   (real_unknown(t->sub[0]) || real_unknown(t->sub[1]));
        case TyKind::Tuple:
            for (auto& e : t->sub)
                if (real_unknown(e)) return true;
            return false;
        default:
            return false;
    }
}

inline TypePtr join(const TypePtr& a, const TypePtr& b);
// 定义在文件末尾（join_into 里要用，先声明）。
inline bool fn_sig_alias_on();

inline void fill_hole(const TypePtr& hole, const TypePtr& with) {
    if (!hole || hole->kind != TyKind::Unknown) return;
    if (is_union_ty(hole)) return;  // 联合不是「待填的洞」（0.488）
    if (!with || with->kind == TyKind::Unknown) return;
    // t_unknown() 是全程序共享的单例，不是「洞」。原地写它会把所有
    // unknown 一起改掉（曾把全程序的 unknown 变成某个函数类型）。
    if (hole.get() == t_unknown().get()) return;
    if (type_contains(with, hole)) return;  // 会形成环，保持 unknown
    *hole = *with;
}

/* 递归检查类型里有没有「类型洞」（可变的 Unknown，不是全局单例）。
 *
 * 裸 `list` / `set` / `dict` / `tuple` 标注解析成含 fresh_hole 的类型，
 * 这些洞等着被调用点实参或函数体用法填上。判断时要排除 t_unknown()
 * 单例 —— 那是「推断失败」，不是「待填」。 */
inline bool ty_contains_hole(const TypePtr& t, int depth) {
    if (!t || depth > 6) return false;
    if (t->kind == TyKind::Unknown) return t.get() != t_unknown().get();
    for (const auto& s : t->sub)
        if (ty_contains_hole(s, depth + 1)) return true;
    return false;
}

/* 把 `from` 里已知的容器元素类型递归填进 `to` 的类型洞里。
 *
 * 只填洞，不覆盖 `to` 已有的具体类型 —— 用户明确写的 `list[str]` 不会
 * 被推断结果改掉。 */
inline void fill_holes_recursive(const TypePtr& to, const TypePtr& from, int depth) {
    if (!to || !from || depth > 6) return;
    if (to->kind == TyKind::Unknown) {
        fill_hole(to, from);
        return;
    }
    if (to->kind != from->kind) return;
    size_t n = to->sub.size() < from->sub.size() ? to->sub.size() : from->sub.size();
    for (size_t i = 0; i < n; ++i) fill_holes_recursive(to->sub[i], from->sub[i], depth + 1);
}

/* 两个类型是否共享一个**可保结构退化**的容器外壳。
 *
 * 保结构退化（放弃元素、保留外壳）只有在两个调用点也同意外壳时才有意义：
 *   list[int] vs list[str]  -> list[unknown]（外壳可是可靠信息）
 *   list[int] vs int        -> 必须退成裸 unknown
 * 否则参数 ABI 会停在「list 指针」，而实际传入的是标量 —— 被调方按容器布局
 * 解引用整数值。实测：tests/run/vt_isolate_runtime_guard.py（spawn_it(values)
 * 然后 spawn_it(7)）在这个错误下直接段错误，正是本判据的回归锚点。
 *
 * 长度/元素宽度这类**结构**信息同样必须一致：定长元组长度不同、buffer 的
 * celem 不同，都是真冲突，不能靠「保留外壳 + 元素 unknown」表达。
 *
 * **float 与非 float 的元素冲突也一律不保结构。** float 与整数/字符串是不同的
 * 机器表示（xmm vs 通用寄存器），调用点早就在 call.cpp 的 mixed_float() 里
 * 拒绝把同一形参用于 float 与非 float —— 保结构退化会绕过这条判据：形参停在
 * list[unknown]，函数体照常生成，而 list[unknown] 的元素读回在本仓库有既有缺陷
 * （浮点按整数位模式打印，见「Bug B」）。实测 /tmp/p_floatmix.py：基线是
 * codegen 硬报错，保结构后变成编译通过 + 打印 4609434218613702656 —— 把错误
 * 变成静默错值，属于不可接受的退步。冲突里只要沾 float 就退回裸 unknown，
 * 与 mixed_float() 同口径。 */
inline bool same_degradable_shell(const TypePtr& a, const TypePtr& b) {
    if (!a || !b) return false;
    // 元素冲突沾 float 就不保结构（见上）。两边比较「元素是否 float」：
    // 容器元素里含 float（或非容器类型本身就是 float）都算。
    auto has_float_elem = [](const TypePtr& t) {
        if (!t) return false;
        if (t->kind == TyKind::Float) return true;
        for (const auto& s : t->sub)
            if (s && s->kind == TyKind::Float) return true;
        return false;
    };
    if (has_float_elem(a) || has_float_elem(b)) return false;
    switch (a->kind) {
        case TyKind::List:
        case TyKind::Set:
        case TyKind::Deque:
        case TyKind::Range:
        case TyKind::Chan:
        case TyKind::AsyncQueue: return a->kind == b->kind;
        case TyKind::Dict: return b->kind == TyKind::Dict;
        case TyKind::Tuple:
            if (b->kind != TyKind::Tuple) return false;
            // 定长元组长度一致才保留；变长元组要两边都变长（元素类型才是
            // 唯一冲突项）。长度不同 = 解包形状未知，退回裸 unknown。
            if (a->variadic != b->variadic) return false;
            return a->variadic || a->sub.size() == b->sub.size();
        case TyKind::Buffer:
            // celem（元素宽度 Float/Float32/Int32/...）是 ABI 事实，
            // 两边不一致就是真冲突，不能保结构。
            return b->kind == TyKind::Buffer && a->celem == b->celem;
        default:
            // Optional / Class / Struct / Func / 标量：没有可靠的容器外壳。
            // （Optional[unknown] 在 join/mk_optional 里本来就会规约成裸
            // unknown，这里保持同一口径。）
            return false;
    }
}

/* 多态退化时保留容器结构：把容器里已经推断出的元素类型替换成 unknown。
 *
 * 背景（docs/unknown-convergence.md §9）：同一个形参被多种实参类型调用时，
 * 单态回填的 p.ty 失效，call.cpp 的退化分支原来直接写 p.ty = t_unknown()，
 * 于是 def f(xs: list) 在 list[int] / list[str] 两个调用点之后签名变成
 * 裸 unknown。降级层于是无法判断 xs 是容器：sorted(xs) 报
 * cannot iterate over 'unknown'，本来能编译的程序反而编译不过。
 *
 * 退化只需要放弃**元素**信息（那是冲突的部分），容器外壳是可靠的公共信息：
 *   list[T]        -> list[unknown]
 *   set[T]         -> set[unknown]
 *   dict[K, V]     -> dict[unknown, unknown]
 *   tuple[...]     -> tuple[unknown, ...]（长度/变长属性保留）
 *   deque/buffer/range/chan 这类单元素参数容器同理保留外壳。
 * 标量（int/float/str/...）没有可保留的结构，才退成裸 unknown。
 *
 * **调用方必须先确认 same_degradable_shell(p.ty, 实参类型)**；不共享外壳时
 * 直接用裸 t_unknown()。本函数只负责「按已有外壳重建元素为 unknown 的新节点」。
 *
 * 返回值总是新节点或共享单例，绝不原地改 p.ty：标注解析出来的容器可能被
 * lock_type() 锁住，也可能被别的签名共享。 */
inline TypePtr degrade_to_element_unknown(const TypePtr& t) {
    if (!t) return t_unknown();
    // 标量 / 已经是 unknown：没有结构可保留。
    if (t->kind == TyKind::Unknown) return t_unknown();
    // Class / Struct / Func / DateTime 这类有身份的类型不能靠「换元素」表达，
    // 退化成裸 unknown（与旧行为一致）。
    TypePtr shell;
    switch (t->kind) {
        case TyKind::List: shell = mk_list(t_unknown()); break;
        case TyKind::Set: shell = mk_set(t_unknown()); break;
        case TyKind::Deque: shell = mk_deque(t_unknown()); break;
        case TyKind::Buffer:
            shell = mk_buffer(t_unknown());
            // celem（元素宽度：Float/Float32/Int32/...）是 ABI 事实，不是
            // 推断结果。丢了它，buffer_i32 形参退化后会被当成 8 字节元素，
            // cptr_buffer 的宽度检查随之失效 → C 侧按 8 字节读 4 字节 buffer。
            shell->celem = t->celem;
            break;
        case TyKind::Range: shell = mk_range(t_unknown()); break;
        case TyKind::Chan: shell = mk_chan(t_unknown()); break;
        case TyKind::AsyncQueue: shell = mk_async_queue(t_unknown()); break;
        case TyKind::Dict: shell = mk_dict(t_unknown(), t_unknown()); break;
        case TyKind::Tuple: {
            // 长度保留：定长元组逐元素 unknown，变长元组保持 variadic。
            std::vector<TypePtr> elems(t->sub.size(), t_unknown());
            shell = mk_tuple(std::move(elems));
            shell->variadic = t->variadic;
            break;
        }
        case TyKind::Optional:
            shell = new_ty(TyKind::Optional);
            shell->sub.push_back(t_unknown());
            break;
        default: return t_unknown();
    }
    shell->locked = t->locked;
    return shell;
}

inline TypePtr join_into(const TypePtr& a, const TypePtr& b) {
    if (!a) return b;
    if (!b) return a;
    // **洞（fresh_hole）参与 join 时不能退化成全局 unknown 单例。**
    //
    // 洞是「待填」，不是「推断失败」：它应该被另一边填上。原来的判据
    // `is_unknown(a) || is_unknown(b)` 对两者一视同仁，于是洞一参与 join
    // 就变成 t_unknown() 单例 —— 从此再也不能被 fill_hole 填上（fill_hole
    // 显式跳过单例），洞被销毁。
    //
    // 典型后果：
    //     out = []            # list[hole]
    //     if c: out.append(1) # 分支合并时 join(list[hole], list[int])
    //     else: out.append(2) # → 洞没了，变成 list[unknown]
    //
    // 判据：洞是「独占的、非单例的 Unknown」。单例 Unknown 仍是「信息已丢」，
    // 遇到就退化成 unknown（原逻辑保留）。
    // 联合类型也是「非单例 Unknown」，但它不是待填的洞（0.488）：把它当洞会
    // 让 Decimal | int | big 在第二次 join 时被 big 顶掉（实测报 expects big）。
    const bool a_hole =
        a->kind == TyKind::Unknown && a.get() != t_unknown().get() && a->sub.empty();
    const bool b_hole =
        b->kind == TyKind::Unknown && b.get() != t_unknown().get() && b->sub.empty();
    // 联合参与合并（0.529）：join(int | str, int) 必须是 int | str。原来走到下面的
    // is_unknown 判断，联合直接退成裸 unknown —— 多分支 isinstance 窄化（两次 if）
    // 就再也窄不回来，降级层只能报「方法不支持」。
    if (is_union_ty(a) || is_union_ty(b)) {
        std::vector<TypePtr> members;
        union_flatten(a, members);
        union_flatten(b, members);
        TypePtr acc;
        for (auto& m : members) {
            if (!m) continue;
            acc = acc ? mk_union(acc, m) : m;
        }
        return acc ? acc : t_unknown();
    }
    if (a_hole && !b_hole) return b;
    if (b_hole && !a_hole) return a;
    if (is_unknown(a) || is_unknown(b)) return t_unknown();
    if (type_eq(a, b)) {
        // R23：两个结构等价但不同函数时，把 b 的签名登记为 a 的候选别名
        // （见 FuncInfo::sig_aliases 与 call.cpp 的回填传播）。只登记。
        if (fn_sig_alias_on() && a->kind == TyKind::Func && a->fn && b->fn &&
            a->fn != b->fn && a->fn->sig_aliases.size() < 32) {
            bool dup = false;
            for (auto& al : a->fn->sig_aliases)
                if (al.lock() == b->fn) { dup = true; break; }
            if (!dup) a->fn->sig_aliases.push_back(b->fn);
        }
        return a;
    }
    if (is_num(a) && is_num(b)) {
        // 定宽整数参与合并时走 §1.2 的整数提升（取较宽、同宽无符号胜出）。
        // 其余数值组合保持旧行为（int/float 混 → float），**不要**顺手
        // 改成整数提升：那会改变既有程序的分支合并结果与生成代码。
        // P3：big 顶层（big 与任何数值合并 → big）。
        if (a->kind == TyKind::Big || b->kind == TyKind::Big) return t_big();
        // Bool 也走整数提升：bool 是 int 的子类型，join(int, bool) 应该是
        // int。原来只有定宽整数才进这里，bool 落到下面的 t_float()：
        //     x = 1 if c else True    -> float（打印 1.0，CPython 是 int 1）
        //     [1, True]              -> list[float]
        // 更糟的是 return 7 if c else True 在 -> int 的函数里会直接报
        // 「declared to return 'int', got 'float'」，合法程序编译不过。
        if (is_fixed_int(a) || is_fixed_int(b) || a->kind == TyKind::Bool ||
            b->kind == TyKind::Bool) {
            if (a->kind == TyKind::Float || b->kind == TyKind::Float) return t_float();
            return int_promote(a, b);
        }
        return t_float();
    }
    // 数值塔：int/float/bool/big 与 complex 合并 → complex（CPython 的
    // int + complex、float + complex 都是 complex）。原来直接落到末尾的
    // t_unknown()：三元表达式/if 赋值把复数值塞进 8 字节的 unknown 槽，
    // 打印时按整数读复数的堆指针，输出 9xxxxx 这种地址（CPython 是 1j）。
    if ((a->kind == TyKind::Complex && is_num(b)) ||
        (b->kind == TyKind::Complex && is_num(a)))
        return t_complex();
    if (a->kind == TyKind::List && b->kind == TyKind::List)
        return mk_list(join(a->sub[0], b->sub[0]));
    if (a->kind == TyKind::Range && b->kind == TyKind::Range)
        return mk_range(join(a->sub.empty() ? t_unknown() : a->sub[0],
                             b->sub.empty() ? t_unknown() : b->sub[0]));
    if (a->kind == TyKind::Set && b->kind == TyKind::Set)
        return mk_set(join(a->sub[0], b->sub[0]));
    if (a->kind == TyKind::Dict && b->kind == TyKind::Dict)
        return mk_dict(join(a->sub[0], b->sub[0]), join(a->sub[1], b->sub[1]));
    if (a->kind == TyKind::Generator && b->kind == TyKind::Generator)
        return mk_generator(
            join(a->sub.empty() ? t_unknown() : a->sub[0],
                 b->sub.empty() ? t_unknown() : b->sub[0]),
            (a->sub.size() > 1 && b->sub.size() > 1) ? join(a->sub[1], b->sub[1]) : nullptr,
            (a->sub.size() > 2 && b->sub.size() > 2) ? join(a->sub[2], b->sub[2]) : nullptr);
    if (a->kind == TyKind::Coroutine && b->kind == TyKind::Coroutine)
        return mk_coroutine(join(a->sub.empty() ? t_unknown() : a->sub[0],
                                 b->sub.empty() ? t_unknown() : b->sub[0]));
    if (a->kind == TyKind::Task && b->kind == TyKind::Task)
        return mk_task(join(a->sub.empty() ? t_unknown() : a->sub[0],
                            b->sub.empty() ? t_unknown() : b->sub[0]));
    if (a->kind == TyKind::AsyncGenerator && b->kind == TyKind::AsyncGenerator)
        return mk_async_generator(join(a->sub.empty() ? t_unknown() : a->sub[0],
                                       b->sub.empty() ? t_unknown() : b->sub[0]));
    if (a->kind == TyKind::Future && b->kind == TyKind::Future)
        return mk_future(join(a->sub.empty() ? t_unknown() : a->sub[0],
                              b->sub.empty() ? t_unknown() : b->sub[0]));
    if (a->kind == TyKind::TypeObj && b->kind == TyKind::TypeObj)
        return mk_typeobj(join(a->sub.empty() ? t_unknown() : a->sub[0],
                               b->sub.empty() ? t_unknown() : b->sub[0]));
    if (a->kind == TyKind::ClassObj && b->kind == TyKind::ClassObj) {
        // 两个不同的类对象合并后没法静态表示，只能退 unknown。
        return t_unknown();
    }
    if (a->kind == TyKind::AsyncQueue && b->kind == TyKind::AsyncQueue)
        return mk_async_queue(join(a->sub.empty() ? t_unknown() : a->sub[0],
                                   b->sub.empty() ? t_unknown() : b->sub[0]));
    if (a->kind == TyKind::AsyncTimeout && b->kind == TyKind::AsyncTimeout) return a;
    if (a->kind == TyKind::AsyncTaskGroup && b->kind == TyKind::AsyncTaskGroup) return a;
    if (a->kind == TyKind::AsyncSemaphore && b->kind == TyKind::AsyncSemaphore) return a;
    if (a->kind == TyKind::AsyncEvent && b->kind == TyKind::AsyncEvent) return a;
    if (a->kind == TyKind::AsyncLock && b->kind == TyKind::AsyncLock) return a;
    if (a->kind == TyKind::VThread && b->kind == TyKind::VThread) return a;
    if (a->kind == TyKind::Chan && b->kind == TyKind::Chan)
        return mk_chan(join(a->sub.empty() ? t_unknown() : a->sub[0],
                            b->sub.empty() ? t_unknown() : b->sub[0]));
    if (a->kind == TyKind::Exception && b->kind == TyKind::Exception) return a;
    if (a->kind == TyKind::Complex && b->kind == TyKind::Complex) return a;
    if (a->kind == TyKind::Tuple && b->kind == TyKind::Tuple) {
        if (a->variadic || b->variadic) {
            // 有一边长度不定，结果也只能是长度不定：元素取公共上界
            TypePtr acc = nullptr;
            for (auto& e : a->sub) acc = acc ? join(acc, e) : e;
            for (auto& e : b->sub) acc = acc ? join(acc, e) : e;
            return mk_tuple_rest(acc ? acc : t_unknown());
        }
        if (a->sub.size() == b->sub.size()) {
            std::vector<TypePtr> elems;
            for (size_t i = 0; i < a->sub.size(); ++i) elems.push_back(join(a->sub[i], b->sub[i]));
            return mk_tuple(std::move(elems));
        }
    }
    if (a->kind == TyKind::Optional) {
        if (b->kind == TyKind::None) return a;
        return mk_optional(join(a->sub.empty() ? t_unknown() : a->sub[0], b));
    }
    if (a->kind == TyKind::Class && b->kind == TyKind::Class) {
        // 单继承下两个类实例的公共上界就是较浅的那个；不同分支合并只能放弃
        if (!a->cls || !b->cls) return t_unknown();
        if (a->cls->is_subclass_of(b->cls)) return b;
        if (b->cls->is_subclass_of(a->cls)) return a;
        return t_unknown();
    }
    if (b->kind == TyKind::Optional) {
        if (a->kind == TyKind::None) return b;
        return mk_optional(join(a, b->sub.empty() ? t_unknown() : b->sub[0]));
    }
    // join(T, None) = Optional[T]。
    //
    // 这一行原来直接返回 unknown，于是三元表达式、if-else 合并、列表字面量
    // 里只要掺了 None 就全退化成 unknown：
    //     v = 1 if flag else None        -> unknown（应为 int | None）
    //     xs = [1, None]                 -> list[unknown]（应为 list[int | None]）
    // 而 Optional[T] 本身是**完整支持**的类型（标注路径 IR 正确、`is not None`
    // 收窄也正确），只是这条 join 没走它 —— 是实现缺口，不是设计权衡。
    //
    // 实测退化：300 万次热循环，unknown 34-36ms vs int|None 6-7ms（4.7x）。
    if (a->kind == TyKind::None) return mk_optional(b);
    if (b->kind == TyKind::None) return mk_optional(a);
    return t_unknown();
}

inline TypePtr join(const TypePtr& a, const TypePtr& b) { return join_into(a, b); }

// P4 门控（PYADAMAS_LANG_GAPS）的全局开关：assignable 是自由函数，拿不到
// TypeChecker 成员；整个进程共享同一个门控值，由 set_lang_gaps 写入。
// 门控关时恒 false，下面的 FileLike 放宽分支永不命中（asm/行为不变）。
inline bool& lang_gaps_enabled() { static bool v = false; return v; }

// PYADAMAS_NARROW_FLOW（默认开；=0 逐字节回退旧窄化行为）：
//   1) `if v is None: v = ...` 的**真值分支**把 v 收窄成 None，于是分支内
//      赋值走 declare() 的「None 占位赋确定值」路径，分支合并后不再是 T|None；
//   2) `x = f() or default` 的结果类型对非末位操作数去掉 None（None 是假值，
//      不可能成为 `or` 的返回值）。
// 两者都只改静态类型（槽表示不变），但会改变 guard 的生成 → codegen=1。
inline bool narrow_flow_on() {
    static const bool on = [] {
        const char* v = std::getenv("PYADAMAS_NARROW_FLOW");
        return !(v != nullptr && v[0] == '0' && v[1] == '\0');
    }();
    return on;
}

// PYADAMAS_NARROW_FALSY（默认开；=0 回退旧行为）：
//   `if not v:` 的**假值分支**里，v 的静态类型保守地还是 T|None（None 和空
//   容器都是假值，收窄成任何一个都会误杀：收成 T 会放行 None 的方法调用，
//   收成 None 会误杀空容器用法），但分支内一旦给 v 赋值，槽就是赋值的确切
//   类型（赋值即定型）。于是分支出口 merge 得到确定类型：
//       v = d.get(k)          # list[int] | None
//       if not v: v = [0]     # 分支内赋值 → 槽 = list[int]
//       len(v)                # join(list, list) = list（不再是 Optional）
//   只改静态类型，但会改变 None 守卫/表示的生成 → codegen=1。
inline bool narrow_falsy_on() {
    static const bool on = [] {
        const char* v = std::getenv("PYADAMAS_NARROW_FALSY");
        return !(v != nullptr && v[0] == '0' && v[1] == '\0');
    }();
    return on;
}

// PYADAMAS_ELIF_NARROW（默认开；=0 回退旧行为）：
//   `if A: ... elif B:` 的 B 条件在「A 为假」的环境里检查与窄化。
//   旧行为只给 then 分支做真值窄化、只给单分支 if 的 else 做假值窄化；
//   elif 条件链（If::branches 有多个）在检查第 n 条条件时没有施加前面
//   各条「为假」的窄化 —— `if x is None: ... elif x.foo()` 里 x 仍是
//   T | None。check 侧对 Optional 上的方法调用放行（运行期守卫），但
//   lowering 会报 called on a maybe-None value，且 expr_types_ 里记的
//   是 Optional，导致本可编译的程序编不过。只改静态类型/守卫生成，
//   不改槽表示；默认开，=0 逐字节回退。
// PYADAMAS_FN_SIG_ALIAS（默认开；=0 回退旧行为）：
//   函数值合流（`fs = [f, g]` 后 `fs[i](x)`）时，join 只保留一个函数签名，
//   调用点的单态回填只写那一个函数；其余结构等价签名的函数体停在 unknown，
//   需要类型才能降级的语句编不过（tools/check_str_ops.py 的三个 _mutate_*）。
//   开启时 join 把等价签名登记为候选别名，调用点回填时按同一份实参证据同步
//   回填（只影响静态推断，不新增生成码路径）。默认开，=0 逐字节回退。
inline bool fn_sig_alias_on() {
    static const bool on = [] {
        const char* v = std::getenv("PYADAMAS_FN_SIG_ALIAS");
        return !(v != nullptr && v[0] == '0' && v[1] == '\0');
    }();
    return on;
}
inline bool elif_narrow_on() {
    static const bool on = [] {
        const char* v = std::getenv("PYADAMAS_ELIF_NARROW");
        return !(v != nullptr && v[0] == '0' && v[1] == '\0');
    }();
    return on;
}

// PYADAMAS_UNKNOWN_DIV（默认开；=0 回退旧行为）：
//   `/` 有一侧 unknown 时不再一律伪造 float。另一侧是数值（int/float/bool/
//   big/定宽整数）时 float 是正确的 Python 语义（int/int 也是 float）；另一侧
//   是 str/bytes/容器/类实例时，`/` 要么是运行期 TypeError、要么是自定义
//   __truediv__（pathlib.Path / str 就是 Path），静态类型不能猜。旧规则一律
//   float 的实测代价：单文件 check 不解析 import，pathlib.Path 在 check 口径下
//   是 unknown，`root / "x"` 被判成 float，下游 `.read_text()` 全报
//   "float object has no method"（tools/*.py 的最大单点误报簇）。保持 unknown
//   交给动态车道，诊断正确性优先。
inline bool unknown_div_defer_on() {
    static const bool on = [] {
        const char* v = std::getenv("PYADAMAS_UNKNOWN_DIV");
        return !(v != nullptr && v[0] == '0' && v[1] == '\0');
    }();
    return on;
}

// 赋值的兼容性：允许 int -> float 的隐式提升，Unknown 与任何类型兼容
inline bool assignable(const TypePtr& dst, const TypePtr& src) {
    // 联合目标（0.488 修 Bug A）：任一成员能接住就行，**不能**走下面的
    // is_unknown 捷径 —— 否则 float 能赋进 int | str（x: int | str = 1.5
    // 静默通过，double 位模式一路漏到运行期）。隐式转换方向仍按成员各自
    // 规则：int→float 可以，float→int/big 不行。
    if (is_union_ty(dst)) {
        if (is_unknown(src)) return true;  // unknown 源仍然放行（推断失败，不判死）
        for (auto& m : dst->sub)
            if (assignable(m, src)) return true;
        return false;
    }
    if (is_unknown(dst) || is_unknown(src)) return true;
    if (type_eq(dst, src)) return true;
    // time.struct_time 的旧 tuple 语义（0.518）：它运行期就是 9 个 int 的 list，
    // 所有吃 tuple[int, ...] 的接口（mktime / strftime / 下标切片以外）都该继续接受它。
    if (dst->kind == TyKind::Tuple && src->kind == TyKind::StructTime) return true;
    if (dst->kind == TyKind::Float &&
        (src->kind == TyKind::Int || is_fixed_int(src)))
        return true;  // int/定宽整数 → float 提升
    // ── P3：big 的隐式转换 ─────────────────────────────────────
    // int/定宽/bool → big：无信息损失的加宽（big 是格顶层）。
    // big → int/定宽：必须显式 cast（cast_i64/cast_int 截断回绕）。
    // big → float：Python int→float 隐式（有损但口径一致）。
    // float → big：必须 cast_big（int(float) 截断）。
    if (dst->kind == TyKind::Big &&
        (src->kind == TyKind::Int || is_fixed_int(src) || src->kind == TyKind::Bool))
        return true;
    if (dst->kind == TyKind::Float && src->kind == TyKind::Big) return true;
    // bool 是 int 的子类型（Python 里 True + 1 == 2）
    if (is_int_kind(dst->kind) && src->kind == TyKind::Bool) return true;
    // ── 定宽整数的隐式转换（P1）──────────────────────────────────
    //
    // 宽→窄**一律要显式 cast**（设计 §1.2：静默截断是最难查的算错）。
    // 字面量在范围内的情形不靠这里：调用点（手里有表达式）先把字面量的
    // 静态类型标成目标类型，所以那条路根本不进这条判断。
    //
    // 允许的隐式路径只有三条无信息损失的加宽：
    //   i8/i16/i32 → int（默认 int 是 i64，任何定宽有符号都放得下）
    //   窄无符号 → 宽无符号
    //   窄有符号 → 宽有符号
    // 其余组合（i32→i8、u8→i8、int→u8、u64←i64 等）要求 cast。
    if (is_fixed_int(dst) || is_int_kind(src->kind)) {
        auto di = int_info_of(dst->kind);
        auto si = int_info_of(src->kind);
        if (di && si) {
            if (di->width == 64 && di->is_signed) return true;   // → int(i64)
            if (di->width > si->width && di->is_signed == si->is_signed) return true;
            return false;
        }
    }
    if (dst->kind == TyKind::Optional)
        return src->kind == TyKind::None ||
               (dst->sub.empty() ? true : assignable(dst->sub[0], src));
    // 子类实例可以放进父类类型的槽（布局前缀相同，方法槽位相同）
    if (dst->kind == TyKind::Class && src->kind == TyKind::Class)
        return dst->cls && src->cls && src->cls->is_subclass_of(dst->cls);
    // 反向放宽：Optional[T] 当作 T 用不报错（类型收窄需要数据流分析，
    // 在这个阶段做了只会误杀）
    if (src->kind == TyKind::Optional)
        return src->sub.empty() ? true : assignable(dst, src->sub[0]);
    if (dst->kind == TyKind::List && src->kind == TyKind::List)
        return assignable(dst->sub[0], src->sub[0]);
    // 0.543：deque 同 list —— `d: deque[int] = deque()` 的元素类型从 unknown 收窄。
    if (dst->kind == TyKind::Deque && src->kind == TyKind::Deque)
        return dst->sub.empty() || src->sub.empty() || assignable(dst->sub[0], src->sub[0]);
    // range 不是 list：不能互相赋值（CPython 也是两回事）。
    if (dst->kind == TyKind::Range && src->kind == TyKind::Range)
        return dst->sub.empty() || src->sub.empty() || assignable(dst->sub[0], src->sub[0]);
    // 协程/生成器是只读产出，元素类型按协变放宽（coroutine[int] 可传给
    // coroutine[unknown] 的 asyncio.gather/run）。
    if (dst->kind == TyKind::Coroutine && src->kind == TyKind::Coroutine)
        return dst->sub.empty() || src->sub.empty() || assignable(dst->sub[0], src->sub[0]);
    if (dst->kind == TyKind::Generator && src->kind == TyKind::Generator)
        return dst->sub.empty() || src->sub.empty() || assignable(dst->sub[0], src->sub[0]);
    if (dst->kind == TyKind::Task && src->kind == TyKind::Task)
        return dst->sub.empty() || src->sub.empty() || assignable(dst->sub[0], src->sub[0]);
    if (dst->kind == TyKind::AsyncGenerator && src->kind == TyKind::AsyncGenerator)
        return dst->sub.empty() || src->sub.empty() || assignable(dst->sub[0], src->sub[0]);
    if (dst->kind == TyKind::Future && src->kind == TyKind::Future)
        return dst->sub.empty() || src->sub.empty() || assignable(dst->sub[0], src->sub[0]);
    if (dst->kind == TyKind::TypeObj && src->kind == TyKind::TypeObj) return true;
    if (dst->kind == TyKind::ClassObj && src->kind == TyKind::ClassObj) {
        ClassInfo* dc = class_obj_cls(dst);
        ClassInfo* sc = class_obj_cls(src);
        if (!dc || !sc) return true;
        return sc->is_subclass_of(dc);
    }
    if (dst->kind == TyKind::AsyncTimeout && src->kind == TyKind::AsyncTimeout) return true;
    if (dst->kind == TyKind::AsyncTaskGroup && src->kind == TyKind::AsyncTaskGroup)
        return true;
    if (dst->kind == TyKind::AsyncSemaphore && src->kind == TyKind::AsyncSemaphore)
        return true;
    if (dst->kind == TyKind::AsyncEvent && src->kind == TyKind::AsyncEvent) return true;
    if (dst->kind == TyKind::AsyncLock && src->kind == TyKind::AsyncLock) return true;
    if (dst->kind == TyKind::VThread && src->kind == TyKind::VThread) return true;
    if (dst->kind == TyKind::Chan && src->kind == TyKind::Chan)
        return dst->sub.empty() || src->sub.empty() || assignable(dst->sub[0], src->sub[0]);
    if (dst->kind == TyKind::AsyncQueue && src->kind == TyKind::AsyncQueue)
        return dst->sub.empty() || src->sub.empty() || assignable(dst->sub[0], src->sub[0]);
    if (dst->kind == TyKind::Exception && src->kind == TyKind::Exception) return true;
    // path-like 协议（0.951）：`str` 形参可以收 `pathlib.Path`。
    //
    // CPython 的 open()/os.path.*/shutil.* 都接受 path-like（走 os.fspath）。
    // 以前这里不认 Path，于是 `open(Path('x'))` / `os.path.exists(Path('.'))`
    // 这类**最常见**的 pathlib 用法全部编译不过。
    //
    // 必须同时有 coerce 的 Path→str 转换（expr_convert.cpp）：只放宽 assignable
    // 而不转换的话，Path 指针会被当 PyAdamasStr* 读 —— 正是
    // `Path.joinpath(Path(...))` 段错误（exit 139）的成因。
    if (dst->kind == TyKind::Str && src->kind == TyKind::Path) return true;
    // int/float 可以隐式提升为 complex
    if (dst->kind == TyKind::Complex && src->kind == TyKind::Complex) return true;
    if (dst->kind == TyKind::Complex && is_num(src)) return true;
    if (dst->kind == TyKind::Set && src->kind == TyKind::Set)
        return assignable(dst->sub[0], src->sub[0]);
    if (dst->kind == TyKind::Dict && src->kind == TyKind::Dict)
        return assignable(dst->sub[0], src->sub[0]) && assignable(dst->sub[1], src->sub[1]);
    if (dst->kind == TyKind::Tuple && src->kind == TyKind::Tuple) {
        if (dst->variadic && src->variadic)
            return dst->sub.empty() || src->sub.empty() ||
                   assignable(dst->sub[0], src->sub[0]);
        // 长度不定的一端按元素类型逐个核对，不因为「长度不同」直接报错
        if (dst->variadic) {
            for (auto& s : src->sub)
                if (!assignable(dst->sub[0], s)) return false;
            return true;
        }
        if (src->variadic) {
            for (auto& d : dst->sub)
                if (!assignable(d, src->sub[0])) return false;
            return true;
        }
        if (dst->sub.size() == src->sub.size()) {
            for (size_t i = 0; i < dst->sub.size(); ++i)
                if (!assignable(dst->sub[i], src->sub[i])) return false;
            return true;
        }
    }
    // 容器字面量的空类型洞
    if (dst->kind == TyKind::Tuple && src->kind == TyKind::Tuple && src->sub.empty()) return true;
    // P4（lang_gaps）file 协议泛化：file 槽收带 read/write 方法面的类实例
    // （FileLike，io.StringIO/BytesIO 等）。运行期 pa_file_* 入口按值分派
    // （真 file 直调 / 实例走方法名→槽登记表），静态类型仍是 file。
    if (lang_gaps_enabled() && dst->kind == TyKind::File &&
        src->kind == TyKind::Class && src->cls &&
        src->cls->method("read") && src->cls->method("write"))
        return true;
    return false;
}

// 开放容器扩宽元素类型。若扩宽结果指回容器自身（x[0] = x），
// 就退化成 unknown，避免形成类型环。
inline void widen_slot(TypePtr& slot, const TypePtr& container, const TypePtr& add) {
    TypePtr merged = join(slot, add);
    if (type_contains(merged, container)) {
        slot = t_unknown();
        return;
    }
    slot = std::move(merged);
}

// 把一个值并进容器的元素槽位。返回值 true 表示兼容（或已经扩宽），
// false 表示不兼容且容器被标注锁住，由调用方报错。
//
// 关键一条：来源是 unknown 时也要把槽位退化成 unknown。否则
// `iters = [None] * n; iters[0] = gs[i]().__next__`（值未知）之后，
// 槽位还停在 None 上，下一句 iters[i]() 就报「None 不可调用」。
inline bool merge_elem(TypePtr& slot, const TypePtr& container, const TypePtr& value, bool locked) {
    if (is_unknown(value)) {
        if (!locked && !is_unknown(slot)) slot = t_unknown();
        return true;
    }
    if (assignable(slot, value)) {
        if (is_unknown(slot)) fill_hole(slot, value);
        // 槽位具体、值带洞（d[k] = {} / xs.append({}) 这类空字面量）：
        // 把槽位类型填进值的洞，否则空容器按 unknown 种类建表，str 键
        // 退化成指针哈希，内容相同的键查不回来（configparser 实测）。
        else if (value && ty_contains_hole(value, 0))
            fill_holes_recursive(value, slot, 0);
        return true;
    }
    if (!locked) widen_slot(slot, container, value);
    return !locked;  // 扩宽过就算兼容，只有标注锁住时才是真错误
}


// ── 所有权契约访问器 ──────────────────────────────────────────
// Type::cls / Type::st 是裸指针，指向 TypeChecker 拥有的对象。正常路径
// 下 TypeChecker 一定活得更久（ModuleUnit 同时持有 tc 和 ir）。但契约
// 一旦被破坏就是 use-after-free，而且普通构建下读到的垃圾指针很难追。
//
// 这几个访问器在 PYADAMAS_CHECK_TYPE_OWNERSHIP 打开时校验 alive 标志；
// 默认（生产）构建里是纯内联指针读取，零开销。
#if defined(PYADAMAS_CHECK_TYPE_OWNERSHIP)
#include <cstdio>
#include <cstdlib>
inline void pa_assert_type_alive(const void* p, bool alive, const char* what) {
    if (p && !alive) {
        std::fprintf(stderr,
                     "pyadamas: internal error: type owner accessed after its "
                     "TypeChecker was destroyed (use-after-free of %s)\n",
                     what);
        // 必须立即终止：这个访问器要返回的正是已经析构的对象指针，继续
        // 执行就是实实在在的 use-after-free。只打日志等于把断言降级成
        // 一行可能被 CI 日志淹没的输出。
        std::abort();
    }
}
inline ClassInfo* type_cls(const TypePtr& t) {
    if (!t) return nullptr;
    pa_assert_type_alive(t->cls, t->cls ? t->cls->alive : true, "ClassInfo");
    return t->cls;
}
inline StructInfo* type_struct(const TypePtr& t) {
    if (!t) return nullptr;
    pa_assert_type_alive(t->st, t->st ? t->st->alive : true, "StructInfo");
    return t->st;
}
#else
inline ClassInfo* type_cls(const TypePtr& t) { return t ? t->cls : nullptr; }
inline StructInfo* type_struct(const TypePtr& t) { return t ? t->st : nullptr; }
#endif

}  // namespace pyadamas
