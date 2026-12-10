// lower/compare_ops.cpp —— 比较降级（单步比较 + 链式比较），从 expr_ops.cpp 拆出（0.734）
#include "lower/impl.h"
#include "lower/any_desc.h"
#include "common/pa_format.h"
#include <optional>
#include <algorithm>
#include "typecheck/tc_query.h"

namespace pyadamas {

static int any_cmp_op(CmpOp op) {
    switch (op) {
        case CmpOp::Eq: return 0;
        case CmpOp::Ne: return 1;
        case CmpOp::Lt: return 2;
        case CmpOp::Le: return 3;
        case CmpOp::Gt: return 4;
        case CmpOp::Ge: return 5;
        default: return -1;
    }
}

// 单步比较的公共降级（单 op 与链式比较共用）：big/datetime/complex/
// unknown/定宽提升都在这里分派，链式比较不再退化成机器字比。
VReg Lowerer::lower_cmp_single(VReg l, TypePtr lt, VReg r, TypePtr rt, CmpOp op,
                               int line, int col) {
        // datetime / timedelta 按值比较：调运行时的三路比较，再和 0 比。
        if (lt && rt && lt->kind == rt->kind &&
            (lt->kind == TyKind::DateTime || lt->kind == TyKind::TimeDelta) &&
            (op == CmpOp::Eq || op == CmpOp::Ne || op == CmpOp::Lt || op == CmpOp::Le ||
             op == CmpOp::Gt || op == CmpOp::Ge)) {
            RtFn fn = lt->kind == TyKind::TimeDelta ? RtFn::TimeDeltaCmp : RtFn::DateTimeCmp;
            VReg cv = call_runtime(fn, t_int(), {l, r});
            Inst in;
            in.op = IrOp::Cmp;
            in.cop = map_cmp(op);
            in.a = cv;
            in.b = const_int(0);
            return def(t_bool(), std::move(in));
        }
        // `is` / `is not` 是同一性比较：比指针，不比内容。以前直接映射成
        // Eq/Ne，字符串和容器会走按值比较（pa_str_eq 解引用右操作数），
        // 而 None 就是 0，`x is None` 当场段错误。
        if (op == CmpOp::Is || op == CmpOp::IsNot) {
        // 0.952（None/0 分家·静态折叠）：静态类型**确定不是 None** 时，
        // `x is None` 恒 False、`x is not None` 恒 True。
        //
        // 原来一律编译成「机器字与 0 比较」，于是 `n = 0; n is None` 得到 True——
        // 静态 int 的 0 与 None 同形。实测受影响：`p.wait() is None` 把正常退出
        // 误判成还在跑、任何 `if some_int is None` 的防御分支都会被误触发。
        //
        // 只在**确定**非 None 时折叠（union 全成员非 None、非 Optional、非 unknown），
        // 所以 `int | None`（如 dict.get）不受影响，仍走运行期判定。
        {
            auto definitely_not_none = [](const TypePtr& t) -> bool {
                if (!t) return false;
                if (t->kind == TyKind::None || t->kind == TyKind::Unknown ||
                    t->kind == TyKind::Optional)
                    return false;
                if (is_union_ty(t)) return false;
                // 收窄到**数值域与 bool**：None 与 0 同形的冲突只发生在这些类型上。
                // 字符串/容器不折叠——它们的 None 走运行期 tag 判定，且 stdlib 里
                // 有「缺失返回空串而非 None」的既有偏差（os.getenv 等），折叠会
                // 把那些偏差变成可观察的行为变化。
                switch (t->kind) {
                    case TyKind::Bool:
                    case TyKind::Int:
                    case TyKind::I8:
                    case TyKind::I16:
                    case TyKind::I32:
                    case TyKind::U8:
                    case TyKind::U16:
                    case TyKind::U32:
                    case TyKind::U64:
                    case TyKind::Float:
                        return true;
                    default:
                        return false;
                }
            };
            // 只在**另一侧是 None** 时折叠；`a is b`（两个都非 None）不能折叠。
            const bool l_none = lt && lt->kind == TyKind::None;
            const bool r_none = rt && rt->kind == TyKind::None;
            if (r_none && lt && definitely_not_none(lt))
                return const_bool(op == CmpOp::IsNot);
            if (l_none && rt && definitely_not_none(rt))
                return const_bool(op == CmpOp::IsNot);
        }
            // 0.935（int-tag）：object 域的 None 是 0xFFFA 立即数，`x is None`
            // 必须走运行期判定（0 / 立即数 / JSONNULL 盒都算 None）。
            if (nanbox_imm_ && ((lt && lt->kind == TyKind::None) ||
                                    (rt && rt->kind == TyKind::None))) {
                VReg other = (lt && lt->kind == TyKind::None) ? r : l;
                VReg isn = call_runtime(RtFn::AnyIsNone, t_bool(), {other});
                if (op == CmpOp::Is) return isn;
                Inst un;
                un.op = IrOp::Un;
                un.uop = UnKind::Not;
                un.a = isn;
                return def(t_bool(), std::move(un));
            }
            auto as_bits = [&](VReg v, TypePtr t) -> VReg {
                // 同一性比较必须按机器字比：堆类型要 Mov 成 int，否则
                // codegen 按 vreg 的底层类型（str）走内容比较，None 当
                // NULL 解引用。unknown 同样要 Mov——槽里可能躺着 str，
                // 不 Mov 会让 cmp.eq 按槽的 str 类型走 pa_str_eq。
                TypePtr bt = strip_optional(t);
                // 0.951（类型审计 R6）：**float 必须也 Mov 成 int**。
                // 原来只在「堆类型 / unknown」时才 Mov，float 走 return v ——
                // 于是 IR 是 `cmp.eq %float, %none`，后端按 vreg 类型走
                // gen_cmp_fp 发 `ucomisd $0, %xmm0`（立即数操作数非法），
                // 汇编器直接报 `Error: operand type mismatch for 'ucomisd'`。
                // 实测：`x: float = 1.5; print(x is None)` 编译失败（三档一致）。
                // 语义上 `is` 只比机器字/位模式，float 落回 int 表示才是对的。
                if (bt && !ir_is_heap(bt) && bt->kind != TyKind::Unknown &&
                    bt->kind != TyKind::Float)
                    return v;
                Inst mv;
                mv.op = IrOp::Mov;
                mv.a = v;
                return def(t_int(), std::move(mv));
            };
            VReg bl = as_bits(l, lt);
            VReg br = as_bits(r, rt);
            Inst in;
            in.op = IrOp::Cmp;
            in.cop = op == CmpOp::Is ? CmpKind::Eq : CmpKind::Ne;
            in.a = bl;
            in.b = br;
            return def(t_bool(), std::move(in));
        }
        // == / != 在类实例上优先走 __eq__ / __ne__；两边都没有实现时
        // 维持原来的指针比较。
        if (op == CmpOp::Eq || op == CmpOp::Ne) {
            VReg eqres = lower_dunder_eq(l, lt, r, rt, op == CmpOp::Ne);
            if (eqres != kNoReg) return eqres;
            // 容器逐元素比较（CPython 语义），取代原来的指针比较。
            VReg ceq = lower_container_eq(l, lt, r, rt);
            if (ceq != kNoReg) {
                if (op == CmpOp::Ne) {
                    Inst un;
                    un.op = IrOp::Un;
                    un.uop = UnKind::Not;
                    un.a = ceq;
                    return def(t_bool(), std::move(un));
                }
                return ceq;
            }
            // ── str/bytes 与其它类型的 == / != ─────────────────────────
            // 生成器按**左操作数**的静态类型选比较指令：左边是 str/bytes
            // 时会把右操作数当字符串对象解引用（读 len 走 +8）。typecheck
            // 对 ==/!= 不限制类型对，于是 "a" == 1 把 1 当地址读、段错误
            // （ASan: SEGV on 0x8）。
            //
            // CPython 的口径：str.__eq__(非字符串) 返回 NotImplemented，
            // 对方也没有兼容的 __eq__ 时落到同一性比较，恒 False。所以
            // 一边确定是 str/bytes、另一边确定不可能是 str/bytes 时给常量；
            // 另一边是 Optional[str] 时走 pa_str_eq_unknown（它本身对
            // NULL / 非字符串安全），否则 "a" == None 会读地址 8。
            auto str_like = [](const TypePtr& t) {
                return t && (t->kind == TyKind::Str || t->kind == TyKind::Bytes);
            };
            auto opt_str = [](const TypePtr& t) {
                return t && t->kind == TyKind::Optional && !t->sub.empty() &&
                       t->sub[0] &&
                       (t->sub[0]->kind == TyKind::Str ||
                        t->sub[0]->kind == TyKind::Bytes);
            };
            auto maybe_str = [&](const TypePtr& t) {
                return !t || str_like(t) || opt_str(t) ||
                       t->kind == TyKind::Unknown;
            };
            // 0.951（静默错值）：**str 与 bytes 永不相等**（CPython 口径）。
            //
            // 原来 `str_like` 把 Str 与 Bytes 归为同一类，两侧都命中就落到
            // `pa_str_eq` 按内容比 —— `b'a' == 'a'` 返回 True。静态类型两端都
            // 已知，这里直接给常量，零运行期代价：
            //   b'a' == 'a'   → False
            //   b'a' != 'a'   → True
            // 注意只在**两侧都确定**是一边 str 一边 bytes 时成立；unknown /
            // Optional 仍走运行期分派（那是另一个已有分支）。
            bool l_str = lt && lt->kind == TyKind::Str;
            bool r_str = rt && rt->kind == TyKind::Str;
            bool l_bytes = lt && lt->kind == TyKind::Bytes;
            bool r_bytes = rt && rt->kind == TyKind::Bytes;
            if ((l_str && r_bytes) || (l_bytes && r_str))
                return const_bool(op == CmpOp::Ne);
            VReg seq = kNoReg;
            if (str_like(lt) && opt_str(rt))
                seq = call_runtime(RtFn::StrEqUnknown, t_bool(), {r, l});
            else if (opt_str(lt) && str_like(rt))
                seq = call_runtime(RtFn::StrEqUnknown, t_bool(), {l, r});
            else if ((str_like(lt) && !maybe_str(rt)) ||
                     (str_like(rt) && !maybe_str(lt)))
                return const_bool(op == CmpOp::Ne);
            if (seq != kNoReg) {
                if (op == CmpOp::Eq) return seq;
                Inst un;
                un.op = IrOp::Un;
                un.uop = UnKind::Not;
                un.a = seq;
                return def(t_bool(), std::move(un));
            }
        }
        // 大小比较：__lt__/__le__/__gt__/__ge__（含右操作数的镜像版）。
        if (op == CmpOp::Lt || op == CmpOp::Le || op == CmpOp::Gt || op == CmpOp::Ge) {
            VReg cmpres = lower_dunder_cmp(l, lt, r, rt, op);
            if (cmpres != kNoReg) return cmpres;
            // 容器的大小比较没有实现：list 是字典序、set 是子集关系、dict/tuple
            // 按 CPython 规则还要抛 TypeError。以前这里落到通用的机器字 Cmp，
            // 等于按堆指针比大小 —— 静默随机结果（实测 [2] < [1, 9] 得到 True、
            // set([1]) <= set([1,2,3]) 得到 False）。按项目口径「宁可报错，不可
            // 静默算错」：静态类型能确定任一侧是容器时，编译期直接拒绝。
            auto strip_opt = [](TypePtr t) -> TypePtr {
                return (t && t->kind == TyKind::Optional && !t->sub.empty()) ? t->sub[0] : t;
            };
            TypePtr cl = strip_opt(lt);
            TypePtr cr = strip_opt(rt);
            auto container = [](const TypePtr& t) {
                return t && (t->kind == TyKind::List || t->kind == TyKind::Tuple ||
                             t->kind == TyKind::Dict || t->kind == TyKind::Set);
            };
            // 0.952：**集合比较**已经有运行期入口（子集/真子集关系），不再报错。
            if (cl && cr && cl->kind == TyKind::Set && cr->kind == TyKind::Set) {
                const int64_t mode = op == CmpOp::Le ? 0
                                     : op == CmpOp::Lt ? 1
                                     : op == CmpOp::Ge ? 2
                                                       : 3;
                return call_runtime(RtFn::SetCmp, t_bool(), {l, r, const_int(mode)});
            }
            if (container(cl) || container(cr)) {
                const TypePtr& bad = container(cl) ? cl : cr;
                err(line, col,
                    pa_format("ordering comparison on {} is not supported by the code generator yet",
                                type_name(bad)), "E3001");
                return const_bool(false);
            }
        }
        if (op == CmpOp::In || op == CmpOp::NotIn) {
            VReg flag;
            if (rt && rt->kind == TyKind::Class) {
                std::vector<TypePtr> tys{lt};
                VReg cv = dunder_call(r, rt, "__contains__", {l}, t_bool(), &tys);
                if (cv == kNoReg) {
                    err(line, col,
                        pa_format("'{}' does not support 'in' (no usable __contains__)",
                                    type_name(rt)));
                    return const_bool(false);
                }
                flag = cv;
            } else if (rt && (rt->kind == TyKind::Dict || rt->kind == TyKind::Set)) {
                TypePtr kt = rt->sub.empty() ? t_unknown() : rt->sub[0];
                l = coerce(l, lt, kt);
                flag = call_runtime(RtFn::DictContains, t_bool(), {r, l});
            } else if (rt && rt->kind == TyKind::Range) {
                l = coerce(l, lt, t_int());
                flag = call_runtime(RtFn::RangeContains, t_bool(), {r, l});
            } else if (rt && (rt->kind == TyKind::List || rt->kind == TyKind::Tuple)) {
                TypePtr et = rt->sub.empty() ? t_unknown() : rt->sub[0];
                l = coerce(l, lt, et);
                int ck = key_kind(et);
                if (rt->kind == TyKind::Tuple) {
                    for (auto& sub : rt->sub)
                        if (key_kind(sub) != ck) { ck = 3; break; }
                }
                // P2-A（0.531）：元素类型静态已知时走特化入口（跳过通用 cmp_kind
                // 分派）。判不准（unknown/联合/容器元素）保持通用路径。
                RtFn spec = RtFn::ListContains;
                if (rt->kind == TyKind::List && et) {
                    if (et->kind == TyKind::Int || et->kind == TyKind::Bool)
                        spec = RtFn::ListContainsI64;
                    else if (et->kind == TyKind::Float)
                        spec = RtFn::ListContainsF64;
                    else if (et->kind == TyKind::Str)
                        spec = RtFn::ListContainsStr;
                }
                if (spec == RtFn::ListContains)
                    flag = call_runtime(spec, t_bool(), {r, l, const_int(ck)});
                else
                    flag = call_runtime(spec, t_bool(), {r, l});
            } else if (rt && (rt->kind == TyKind::Str || rt->kind == TyKind::Bytes)) {
                if (lt && lt->kind != TyKind::Str && lt->kind != TyKind::Bytes &&
                    lt->kind != TyKind::Unknown) {
                    err(line, col,
                        pa_format("'in <str>' requires a string, got '{}'", type_name(lt)));
                    return const_bool(false);
                }
                flag = call_runtime(RtFn::StrContains, t_bool(), {r, l});
            } else if (!rt || rt->kind == TyKind::Unknown) {
                /* R20：容器静态类型推不出来（json.parse 的结果、外部输入等）→
                   运行期按实际种类分派（pa_any_contains），语义与静态路径一致：
                   str/dict/set/list/tuple/range 都支持，非容器抛 TypeError。 */
                flag = call_runtime(RtFn::AnyContains, t_bool(), {r, l});
            } else {
                err(line, col,
                    pa_format("'in' on '{}' is not supported by the code generator yet",
                                type_name(rt)), "E3001");
                return const_bool(false);
            }
            if (op == CmpOp::NotIn) {
                Inst un;
                un.op = IrOp::Un;
                un.uop = UnKind::Not;
                un.a = flag;
                flag = def(t_bool(), std::move(un));
            }
            return flag;
        }
        if ((lt && lt->kind == TyKind::Complex) || (rt && rt->kind == TyKind::Complex)) {
            if (op != CmpOp::Eq && op != CmpOp::Ne) {
                err(line, col, "complex values are not orderable");
                return const_bool(false);
            }
            auto as_complex = [&](VReg v, TypePtr from) {
                return (from && from->kind == TyKind::Complex)
                           ? v
                           : convert_to(v, from, t_complex());
            };
            l = as_complex(l, lt);
            r = as_complex(r, rt);
            Inst in;
            in.op = IrOp::CallRt;
            in.imm = static_cast<int64_t>(RtFn::ComplexEq);
            in.args = {l, r};
            VReg eq = def(t_bool(), std::move(in));
            if (op == CmpOp::Eq) return eq;
            Inst un;
            un.op = IrOp::Un;
            un.uop = UnKind::Not;
            un.a = eq;
            return def(t_bool(), std::move(un));
        }
        // ── P3 big 比较：big/big、big/int 走 pa_big_cmp（两侧先转 big）；
        // big/float 用**精确**混比（CPython int/float 混比不走 double 近似）。
        {
            bool lb = lt && lt->kind == TyKind::Big;
            bool rb = rt && rt->kind == TyKind::Big;
            if ((lb || rb) && !is_unknown(lt) && !is_unknown(rt) &&
                is_num(lt) && is_num(rt) && op != CmpOp::Is && op != CmpOp::IsNot) {
                auto as_big = [&](VReg v, TypePtr from) {
                    return (from && from->kind == TyKind::Big) ? v
                                                               : convert_to(v, from, t_big());
                };
                if (ir_is_float(lt) || ir_is_float(rt)) {
                    // NaN（cmp=-2）：除 != 外全 false。
                    VReg bv = lb ? l : r;
                    VReg fv = ir_is_float(lt) ? l : r;
                    VReg cv = call_runtime(RtFn::BigCmpF64, t_int(), {bv, fv});
                    if (op == CmpOp::Eq || op == CmpOp::Ne) {
                        Inst in;
                        in.op = IrOp::Cmp;
                        in.cop = op == CmpOp::Eq ? CmpKind::Eq : CmpKind::Ne;
                        in.a = cv;
                        in.b = const_int(0);
                        return def(t_bool(), std::move(in));
                    }
                    Inst in;
                    in.op = IrOp::Cmp;
                    CmpOp ord_op = op;
                    if (!lb) {
                        switch (op) {
                            case CmpOp::Lt: ord_op = CmpOp::Gt; break;
                            case CmpOp::Le: ord_op = CmpOp::Ge; break;
                            case CmpOp::Gt: ord_op = CmpOp::Lt; break;
                            case CmpOp::Ge: ord_op = CmpOp::Le; break;
                            default: break;
                        }
                    }
                    in.cop = map_cmp(ord_op);
                    in.a = cv;
                    in.b = const_int(0);
                    VReg ord = def(t_bool(), std::move(in));
                    Inst nn;
                    nn.op = IrOp::Cmp;
                    nn.cop = CmpKind::Ne;
                    nn.a = cv;
                    nn.b = const_int(-2);
                    VReg notnan = def(t_bool(), std::move(nn));
                    Inst an;
                    an.op = IrOp::Bin;
                    an.bop = BinKind::BitAnd;
                    an.a = ord;
                    an.b = notnan;
                    return def(t_bool(), std::move(an));
                }
                l = as_big(l, lt);
                r = as_big(r, rt);
                VReg cv = call_runtime(RtFn::BigCmp, t_int(), {l, r});
                Inst in;
                in.op = IrOp::Cmp;
                in.cop = map_cmp(op);
                in.a = cv;
                in.b = const_int(0);
                return def(t_bool(), std::move(in));
            }
        }
        // unknown 域的动态比较：任一侧 unknown 时按运行期标签分派
        // （int / boxed float / str 混比；静态类型已知的路径不进这里）。
        if (is_unknown(lt) || is_unknown(rt)) {
            int cop = any_cmp_op(op);
            if (cop >= 0)
                return call_runtime(RtFn::AnyCmp, t_bool(),
                                    {const_int(cop), l, r, const_int(any_desc(lt)),
                                     const_int(any_desc(rt))});
        }
        // 混合数值比较统一到 float：codegen 按左操作数的类型选指令
        if ((ir_is_float(lt) || ir_is_float(rt)) && is_num(lt) && is_num(rt)) {
            if (!ir_is_float(lt)) l = convert_to(l, lt, t_float());
            if (!ir_is_float(rt)) r = convert_to(r, rt, t_float());
        }
        // §1.2：整数比较按**提升后的类型**比较（同宽 signed+unsigned →
        // unsigned 等）。两侧必须先转换到同一类型：i32 -1 与 u32 1 比较时
        // 若各按自己的机器字比，会拿符号扩展后的 -1 去比，结论正好相反。
        {
            TypePtr ct = int_promote(lt, rt);
            if (ct && is_fixed_int(ct) && is_int_like(lt) && is_int_like(rt)) {
                l = coerce(l, lt, ct);
                r = coerce(r, rt, ct);
            }
        }
        Inst in;
        in.op = IrOp::Cmp;
        in.cop = map_cmp(op);
        in.a = l;
        in.b = r;
        return def(t_bool(), std::move(in));
}

VReg Lowerer::lower_compare(Compare& c) {
    if (c.ops.size() == 1) {
        CmpOp op0 = c.ops[0];
        TypePtr lt0 = tc_.type_of(c.left.get());
        TypePtr rt0 = tc_.type_of(c.comparators[0].get());
        bool lto = lt0 && lt0->kind == TyKind::TypeObj;
        bool rto = rt0 && rt0->kind == TyKind::TypeObj;
        if ((lto || rto) && (op0 == CmpOp::Eq || op0 == CmpOp::Ne ||
                             op0 == CmpOp::Is || op0 == CmpOp::IsNot)) {
            auto operand_name = [&](Expr* e, TypePtr t) -> std::optional<std::string> {
                if (t && t->kind == TyKind::TypeObj && !t->sub.empty() && t->sub[0])
                    return py_type_name(t->sub[0]);
                if (e && e->kind == ExprKind::Name) {
                    auto& id = static_cast<Name*>(e)->id;
                    if (!is_bound_here(id)) {
                        if (auto cit = class_state_.classes_.find(id);
                            cit != class_state_.classes_.end() && cit->second)
                            return cit->second->name;
                        if (auto iit = mod_state_.imported_classes_.find(id);
                            iit != mod_state_.imported_classes_.end())
                            return iit->second.cls ? iit->second.cls->name : id;
                        if (TcQuery::is_builtin_name(id)) return id;
                    }
                }
                return std::nullopt;
            };
            auto ln = operand_name(c.left.get(), lt0);
            auto rn = operand_name(c.comparators[0].get(), rt0);
            if (ln && rn) {
                if (lto) (void)expr(*c.left);  // 保留 type(x) 里 x 的求值副作用
                if (rto) (void)expr(*c.comparators[0]);
                bool eq = *ln == *rn;
                if (op0 == CmpOp::Ne || op0 == CmpOp::IsNot) eq = !eq;
                return const_bool(eq);
            }
        }
        VReg l = expr(*c.left);
        VReg r = expr(*c.comparators[0]);
        CmpOp op = c.ops[0];
        TypePtr lt = tc_.type_of(c.left.get());
        TypePtr rt = tc_.type_of(c.comparators[0].get());
        return lower_cmp_single(l, lt, r, rt, op, c.line, c.col);
    }

    for (auto op : c.ops) {
        if (op == CmpOp::In || op == CmpOp::NotIn) {
            err(c.line, c.col, "chained 'in' comparisons are not supported", "E3001");
            return const_bool(false);
        }
    }

    // 链式比较：需要短路，用槽保存中间值。
    // P3：每个比较数按**自己的静态类型**落借用槽（big/str 等必须按值
    // 比；统一按 unknown 装载会退化成机器字比），每步走 lower_cmp_single。
    TypePtr prev_ty = tc_.type_of(c.left.get());
    // 每一环都走 lower_cmp_single（0.619）：原来只在「有 Big 参与」时才走它，
    // 其余全部退化成裸机器字 Cmp，左操作数还按 t_unknown() 装载——字符串/容器
    // 比的是堆指针、浮点按整型位模式比、定宽有符号/无符号混比跳过提升。
    // 去掉这条分支后，类型分派（str/容器/类/float/int_promote/身份比较）逐环生效。
    int res = new_temp_slot(t_bool());
    int prev_slot = new_borrow_slot(prev_ty);
    store_slot(res, const_bool(true));
    store_borrow_slot(prev_slot, expr(*c.left));

    int fail = new_block("cmp.fail");
    int done = new_block("cmp.end");

    for (size_t i = 0; i < c.ops.size(); ++i) {
        VReg l = load_slot(prev_slot, prev_ty);
        TypePtr rty = tc_.type_of(c.comparators[i].get());
        VReg r = expr(*c.comparators[i]);
        int cont = new_block("cmp.next");
        VReg cr = lower_cmp_single(l, prev_ty, r, rty, c.ops[i], c.line, c.col);
        Inst br;
        br.op = IrOp::Branch;
        br.a = cr;
        br.target = cont;
        br.target2 = fail;
        emit(std::move(br));

        switch_to(cont);
        prev_slot = new_borrow_slot(rty);
        store_borrow_slot(prev_slot, r);
        prev_ty = rty;
        if (i + 1 == c.ops.size()) {
            Inst j;
            j.op = IrOp::Jump;
            j.target = done;
            emit(std::move(j));
        }
    }

    switch_to(fail);
    store_slot(res, const_bool(false));
    Inst j;
    j.op = IrOp::Jump;
    j.target = done;
    emit(std::move(j));

    switch_to(done);
    return load_slot(res, t_bool());
}



}  // namespace pyadamas
