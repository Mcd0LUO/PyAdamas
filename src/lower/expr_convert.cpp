// lower/expr_dunder.cpp —— dunder 协议、类型转换与 f-string
#include "lower/impl.h"
#include "common/pa_format.h"
#include "typecheck/tc_query.h"

namespace pyadamas {

// expr_convert.cpp —— 类型转换/强制转换与 joined str（0.816 从 expr_dunder.cpp 拆出）

VReg Lowerer::convert_to(VReg v, TypePtr from, TypePtr to) {
    if (!to) return v;
    // 0.951（审计）：**入口就把 Optional 剥壳**。
    // 类型检查的「反向放宽」允许 Optional[T] 当 T 用，但本函数下面所有分支
    // 都在比具体 kind —— Optional[big] 一个都不命中，会一路落到
    // `RtFn::BigFromI64`，把**已经是 big 指针**的值当整数再转一次：
    //     z: big | None = 3; def f(x: big): ...; f(z)
    //     → pa_big_from_i64(<big 指针>) → 打印 98728022159712
    // 在入口剥壳比在 coerce 里剥更彻底：convert_to 还有一批直接调用点
    // （形参绑定、返回值、容器元素写等）绕过 coerce。
    //
    // NoneType **不剥**：None 字面量赋给 Optional 是合法路径，要留给后面的
    // none 分支处理。
    if (from && from->kind == TyKind::Optional && !from->sub.empty() &&
        from->sub[0]->kind != TyKind::None) {
        from = from->sub[0];
    }
    if (to->kind == TyKind::Optional && !to->sub.empty() &&
        to->sub[0]->kind != TyKind::None) {
        to = to->sub[0];
    }
    if (!to) return v;
    if (from && type_eq(from, to)) return v;
    // ── unknown 域的进出（0.324）────────────────────────────────
    // float 进入 unknown 时装箱成 CPYFLOAT（8 字节 payload），这样
    // int / float / 堆指针在 unknown 里可以靠「堆探针 + kind」分开。
    // 反向（unknown → float/int/bool/str）解盒或走保守分派。
    // 这些分支只在静态类型是 unknown 的表达式上发射，热路径零调用。
    if (to->kind == TyKind::Unknown && from && from->kind == TyKind::Float) {
        VReg r = call_runtime(RtFn::AnyFromF64, t_unknown(), {v});
        push_temp_any_heap(r);
        return r;
    }
    if (from && from->kind == TyKind::Unknown) {
        if (to->kind == TyKind::Float)
            return call_runtime(RtFn::AnyToF64, t_float(), {v});
        if (to->kind == TyKind::Int)
            return call_runtime(RtFn::AnyToI64, t_int(), {v});
        if (to->kind == TyKind::Bool)
            return call_runtime(RtFn::TruthAny, t_bool(), {v});
        if (to->kind == TyKind::Str) {
            // str(unknown)：堆字符串原样、CPYFLOAT 按 double、容器按 repr、
            // 其余按整数。与 print(unknown) 的口径一致。
            VReg s = call_runtime(RtFn::StrAny, t_str(), {v});
            push_temp(s);
            st_->fresh_vregs.insert(s);
            return s;
        }
    }
    // str(类型对象)："<class 'name'>"（值本身就是类型名字符串）。
    if (from && from->kind == TyKind::TypeObj && to->kind == TyKind::Str) {
        VReg a = call_runtime(RtFn::StrConcat, t_str(), {const_str("<class '"), v});
        push_temp(a);
        VReg b = call_runtime(RtFn::StrConcat, t_str(), {a, const_str("'>")});
        push_temp(b);
        return b;
    }
    // Path → str：拿底层路径字符串
    if (from && from->kind == TyKind::Path && to->kind == TyKind::Str) {
        VReg s = call_runtime(RtFn::PathStr, t_str(), {v});
        push_temp(s);
        return s;
    }
    // 类实例的字符串/布尔转换走协议 dunder；没有实现就用默认行为。
    if (from && from->kind == TyKind::Class) {
        if (to->kind == TyKind::Str) {
            VReg s = dunder_str(v, from, false);
            return s != kNoReg ? s : class_default_str(from, v);
        }
        if (to->kind == TyKind::Bool) {
            VReg b = dunder_bool(v, from);
            if (b != kNoReg) return b;
            VReg ln = dunder_len(v, from);
            if (ln != kNoReg) {
                Inst c;
                c.op = IrOp::Cmp;
                c.cop = CmpKind::Gt;
                c.a = ln;
                c.b = const_int(0);
                return def(t_bool(), std::move(c));
            }
        }
    }
    if (to->kind == TyKind::Bool && from && from->kind == TyKind::Complex) {
        Inst in;
        in.op = IrOp::CallRt;
        in.imm = static_cast<int64_t>(RtFn::ComplexTruth);
        in.args = {v};
        return def(t_bool(), std::move(in));
    }
    if (to->kind == TyKind::Complex) {
        if (from && from->kind == TyKind::Complex) return v;
        VReg f = (from && from->kind == TyKind::Float) ? v
                                                       : convert_to(v, from, t_float());
        Inst in;
        in.op = IrOp::CallRt;
        in.imm = static_cast<int64_t>(RtFn::ComplexNew);
        in.args = {f, const_float(0.0)};
        return def_heap(t_complex(), std::move(in));
    }
    if (to->kind == TyKind::Str && from && from->kind == TyKind::Complex) {
        Inst in;
        in.op = IrOp::CallRt;
        in.imm = static_cast<int64_t>(RtFn::ComplexStr);
        in.args = {v};
        VReg s = def_heap(t_str(), std::move(in));
        return s;
    }
    if (to->kind == TyKind::Str && from && from->kind == TyKind::Exception) {
        VReg s = call_runtime(RtFn::ExcValueStr, t_str(), {v});
        push_temp(s);
        return s;
    }
    // 原生对象没有 __str__ 协议，按和其他内置对象一致的默认文本处理。
    if (to->kind == TyKind::Str && from && from->kind == TyKind::Random)
        return const_str("<random.Random object>");
    if (to->kind == TyKind::Str && from && from->kind == TyKind::CompletedProcess)
        return const_str("<subprocess.CompletedProcess object>");
    if (to->kind == TyKind::Str && from && from->kind == TyKind::StatResult)
        return const_str("<os.stat_result object>");
    if (to->kind == TyKind::Str && from && from->kind == TyKind::StructTime)
        return const_str("<time.struct_time object>");
    // 0.951：`str(datetime)` 以前没有分支，落到底部兜底把 DateTime 的机器字当
    // str 指针 —— `print(str(dt))` 打出 95924660298560（指针十进制）。print(dt)
    // 走的是 print.cpp 的分派（那里早就有分支），所以这个洞只在显式 str() 上。
    if (to->kind == TyKind::Str && from && from->kind == TyKind::DateTime) {
        VReg s = call_runtime(RtFn::DateTimeStr, t_str(), {v});
        push_temp(s);
        return s;
    }
    if (to->kind == TyKind::Str && from && from->kind == TyKind::UnameInfo)
        return const_str("<posix.uname_result object>");
    if (to->kind == TyKind::Str && from && from->kind == TyKind::Popen)
        return const_str("<subprocess.Popen object>");
    // ── P3 big 的转换（docs/numeric-types-design.md §1）─────────────
    // 进 big：int/定宽/bool 加宽（pa_big_from_i64）、float 按 int(float)
    // 截断（pa 格口径）、str 按十进制解析、unknown 运行期分派。
    // ── 元组元素级转换（0.359）───────────────────────────────────
    // 元组字面量按**推断**类型构造（`(1, 2)` 是 tuple[int, int]），边界上
    // 目标类型元素不同时必须逐元素重建。之前这里是机器字直通：
    //   def f() -> tuple[float, float]: return 1, 2   → (5e-324, 1e-323)
    //   def f() -> tuple[int, big, int]: return 0,0,0 → 取 b 即段错误
    // 重建的新元组自己持有元素引用；源值不动（它是调用方的，照旧由临时栈
    // 或槽释放），所以没有多减/漏减。
    if (from && to->kind == TyKind::Tuple && from->kind == TyKind::Tuple &&
        !from->variadic && !to->variadic && !from->sub.empty() &&
        from->sub.size() == to->sub.size()) {
        bool differs = false;
        for (size_t i = 0; i < from->sub.size(); ++i)
            if (!type_eq(from->sub[i], to->sub[i])) {
                differs = true;
                break;
            }
        if (differs) {
            std::vector<VReg> vals;
            std::vector<TypePtr> tys;
            vals.reserve(from->sub.size());
            tys.reserve(from->sub.size());
            for (size_t i = 0; i < from->sub.size(); ++i) {
                vals.push_back(seq_elem_at(v, from, static_cast<int64_t>(i)));
                tys.push_back(from->sub[i]);
            }
            return build_seq_vregs(std::move(vals), std::move(tys), to, true);
        }
    }
    if (to->kind == TyKind::Big) {
        if (from && from->kind == TyKind::Big) return v;
        if (from && from->kind == TyKind::Unknown) {
            VReg r = call_runtime(RtFn::AnyToBig, t_big(), {v});
            push_temp(r);
            st_->fresh_vregs.insert(r);
            return r;
        }
        RtFn fn = RtFn::BigFromI64;
        if (from && ir_is_float(from)) fn = RtFn::BigFromF64;
        if (from && is_unsigned_int(from)) fn = RtFn::BigFromU64;
        Inst in;
        in.op = IrOp::CallRt;
        in.imm = static_cast<int64_t>(fn);
        in.args = {v};
        if (from && from->kind == TyKind::Str) {
            in.imm = static_cast<int64_t>(RtFn::BigFromStr);
            in.args = {v, const_int(10)};
        }
        return def_heap(t_big(), std::move(in));
    }
    // 出 big：int/定宽是 cast 截断（低 64 位回绕 + 宽度正常化）、float
    // 正确舍入、str 十进制、bool 真值。big → unknown 直通（堆指针）。
    if (from && from->kind == TyKind::Big) {
        if (to->kind == TyKind::Unknown) return v;
        if (to->kind == TyKind::Int || is_fixed_int(to)) {
            VReg w = call_runtime(RtFn::BigToI64, t_int(), {v});
            if (is_fixed_int(to)) return convert_to(w, t_int(), to);
            return w;
        }
        if (to->kind == TyKind::Float) {
            Inst in;
            in.op = IrOp::CallRt;
            in.imm = static_cast<int64_t>(RtFn::BigToF64);
            in.args = {v};
            return def(t_float(), std::move(in));
        }
        if (to->kind == TyKind::Str) {
            Inst in;
            in.op = IrOp::CallRt;
            in.imm = static_cast<int64_t>(RtFn::BigStr);
            in.args = {v};
            return def_heap(t_str(), std::move(in));
        }
        if (to->kind == TyKind::Bool) {
            Inst in;
            in.op = IrOp::CallRt;
            in.imm = static_cast<int64_t>(RtFn::BigTruth);
            in.args = {v};
            return def(t_bool(), std::move(in));
        }
    }
    // P0-C：非数值源 → 数值目标**不发 Convert**（那会把指针位模式当数值 = 静默错值）。
    // 类实例先试 __float__/__int__/__index__ 协议；没有就按 CPython 的文本报错。
    if (to->kind == TyKind::Float || to->kind == TyKind::Int) {
        bool non_num = from && (from->kind == TyKind::Class || from->kind == TyKind::List ||
                                from->kind == TyKind::Dict || from->kind == TyKind::Set ||
                                from->kind == TyKind::Tuple || from->kind == TyKind::None ||
                                from->kind == TyKind::Bytes);
        if (non_num) {
            if (from->kind == TyKind::Class) {
                const char* dn = to->kind == TyKind::Float ? "__float__" : "__int__";
                VReg r = dunder_call(v, from, dn, {}, to);
                if (r == kNoReg && to->kind == TyKind::Int)
                    r = dunder_call(v, from, "__index__", {}, to);
                if (r != kNoReg) return r;
            }
            err(cur_line_, 1,
                to->kind == TyKind::Float
                    ? pa_format("float() argument must be a string or a real number, not '{}'",
                                  type_name(from))
                    : pa_format("int() argument must be a string, a bytes-like object or a "
                                  "real number, not '{}'",
                                  type_name(from)));
            return v;
        }
    }
    Inst in;
    in.op = IrOp::Convert;
    in.a = v;
    VReg r = def(to, std::move(in));
    // 数值转换产出标量；转成字符串才是一个新的堆对象。
    //
    // **push_temp 必须配对 fresh_vregs.insert。** 漏登记时容器构造/推导式
    // 走 retain_elem 分支（多一次 pa_rc_inc + 语句水位上的 dec），持有
    // 方拿不到 take 快路径。40_map（`map(str, ...)`）每元素因此多一组
    // temp→inc→append→cleanup→dec，pa_rc_cleanup 单项就占 6.3%。
    if (to->kind == TyKind::Str && (!from || from->kind != TyKind::Str)) {
        push_temp(r);
        st_->fresh_vregs.insert(r);
    }
    return r;
}

// 存储位置（槽 / 全局 / 形参 / 列表元素）有静态类型，值可能落在另一个
// 数值域上——典型是 `x: float = 1`。不补这条 convert，整数 1 的位模式
// 会被当成 double 读出来（5e-324），而且错得毫无声响。
// 只在数值域之间转：指针类之间的差异属于类型检查该报的错，这里不猜。
VReg Lowerer::coerce(VReg v, TypePtr from, TypePtr to) {
    if (!from || !to) return v;
    if (type_eq(from, to)) return v;
    // 0.917（NaN-boxing 阶段 2b）：产出 unknown 值时统一走运行期编码器
    // （int/指针打 tag；float 在 nanbox 运行期返回裸 double 位模式）。
    // 0.922：nanbox 模式 unknown→int/bool 必须解码（int 在 unknown 域带 tag，
    // 裸字直接当下标/计数会得到巨大值）。
    if (nanbox_int_tag_ && from->kind == TyKind::Unknown &&
        (is_int_kind(to->kind) || to->kind == TyKind::Bool)) {
        // 0.943：宽松解码（只去 tag，其它透传），与 legacy 直通语义一致；
        // 严格 pa_any_to_i64 会把静态推断成 int 的 unknown 值（实为 str）报 TypeError。
        VReg d = call_runtime(RtFn::AnyIntLenient, t_int(), {v});
        return convert_to(d, t_int(), to);
    }
    if (nanbox_int_tag_ && to->kind == TyKind::Unknown && from->kind != TyKind::Unknown) {
        if (from->kind == TyKind::Float)
            return call_runtime(RtFn::AnyEncodeF64, t_unknown(), {v});
        // 0.935：None/bool 用立即数编码（0xFFFA），与 int 0 区分。
        if (nanbox_imm_ && from->kind == TyKind::None)
            return call_runtime(RtFn::AnyNoneEncode, t_unknown(), {const_int(0)});
        if (nanbox_imm_ && from->kind == TyKind::Bool)
            return call_runtime(RtFn::AnyBoolEncode, t_unknown(), {v});
        // 0.940：u64 的值域超出 48 位 tag，负数半边会被误判成可 tag 的小整数
        // （0xFFFF…FE → -2 打上 tag 后变成 0xFFF9FFFF…），保持裸字。
        if (from->kind == TyKind::U64) return v;
        if (is_int_kind(from->kind))
            return call_runtime(RtFn::AnyEncodeInt, t_unknown(), {v});
        if (ir_is_heap(from)) {
            // 0.925：堆值的 unknown 编码就是原裸指针，运行时表示不变；把结果
            // 标回原类型，避免 store_slot 的「未知槽首次写入升级」失效
            // （否则 l1: str = non_blank[0] 的槽停留在 unknown，后续 l1[i]
            // 被当成 list 下标发射 —— textwrap _dedent 崩溃的根因）。
            VReg e = call_runtime(RtFn::AnyEncodeHeap, t_unknown(), {v});
            return retype(e, from);
        }
    }
    // unknown 与 float 的互转不是机器字直通：float -> unknown 要装箱
    // （CPYFLOAT），unknown -> float 要解盒。放在数值域判断之前，因为
    // unknown 不属于 num 域。其余「unknown 与具体非数值类型」仍按原样
    // 直通（指针/整数机器字），保持旧行为。
    if (to->kind == TyKind::Unknown && from->kind == TyKind::Float)
        return convert_to(v, from, to);
    // **只做 float 的解盒**：unknown -> int/bool 保持裸机器字直通。
    // 这两类目标绝大多数是下标/计数/长度（unknown 实际上是 int），
    // 每次插一条解盒调用会把 fannkuch 这类热循环拖慢；显式 int(x)/
    // bool(x) 在各自的内置调用点单独处理。
    if (from->kind == TyKind::Unknown && to->kind == TyKind::Float)
        return convert_to(v, from, to);
    // 定宽整数（P1）：**目标**是定宽整数时必须发转换（按宽度截断 +
    // 符号/零扩展），不能像 int/bool 那样直通。这是「宽→窄」的唯一
    // 落地指令；类型检查已经保证它只出现在允许的位置（字面量、cast、
    // 复合赋值、按 §1.2 提升后的运算两侧）。
    if (is_fixed_int(to)) return convert_to(v, from, to);
    // 定宽 → float 需要 cvtsi2sd（u64 还要走无符号转换路径）。
    if (to->kind == TyKind::Float && is_fixed_int(from)) return convert_to(v, from, to);
    // P3 big：进出 big 都不是机器字直通（堆指针 ↔ 数值要调运行时）。
    // big → unknown 例外：unknown 的堆值表示就是裸指针，直通。
    if (to->kind == TyKind::Big || from->kind == TyKind::Big) {
        if (from->kind == TyKind::Big && to->kind == TyKind::Unknown) return v;
        // **big → big 必须直通**：0.951 加 Optional 剥壳后，`z: big|None` 传给
        // `def f(x: big)` 会走 coerce(Optional[big], big) → 剥壳 → coerce(big, big)，
        // 若这里不再短路就会多调一次 pa_big_from_i64，把已经是 big 指针的值
        // 当整数转成另一个 big —— 打印出 `99493213921632` 这样的指针（实测）。
        if (from->kind == TyKind::Big && to->kind == TyKind::Big) return v;
        return convert_to(v, from, to);
    }
    // complex 不是机器字直通：int/float → complex 要构造 16 字节复数对象
    // （pa_complex_new）。三元/if 赋值按 join 出来的 complex 落槽时若塞
    // 裸整数，打印时会把 1 当复数指针解引用（实测 c=True 的
    // 1 if c else 1j 直接段错误）。
    // 只处理「目标是 complex」：int/float/bool → complex 要构造 16 字节
    // 复数对象（pa_complex_new）。反过来 complex → unknown 必须保持机器字
    // 直通（复数就是堆指针），走 convert_to 的通用 Convert 会把它当数值
    // 转换，unknown 参数收到坏值（42_match_corners 的 case 3j 实测失效）。
    if (to->kind == TyKind::Complex) return convert_to(v, from, to);
    // 元组/列表的元素类型转换不是机器字直通（见 convert_to 的重建分支）。
    if (from->kind == TyKind::Tuple && to->kind == TyKind::Tuple &&
        !to->variadic && !from->variadic && from->sub.size() == to->sub.size())
        return convert_to(v, from, to);
    // 0.951（类型审计 R1/R2/R3/R4/R5）：**Optional 必须先剥壳再判转换**。
    //
    // 类型检查侧 `assignable` 有一条「反向放宽」（join.h:428）：`Optional[T]`
    // 当 T 用不报错（剥壳后判 assignable）。所以 `o: int|None = 3` 赋给
    // `x: float` 能过 check。但降级层这里拿到的 `from` 仍是 Optional，
    // 不命中任何具体分支，末尾 `num(from->kind)` 为假 → **直通、零转换**，
    // int 的位模式原样落进 float 槽：`take(o)` 打印 1.5e-323 而不是 3。
    //
    // 实测 8 个转换位置全中招（函数实参 / 赋值 / 返回 / list 字面量 /
    // list 元素写 / dict 值写 / tuple 元素 / 类字段），narrow 之后也仍然错
    // （窄化只改静态类型，降级层没消费）。
    //
    // 剥壳语义：Optional[T] 的机器字表示就是 T（None 是同形哨兵），
    // 所以按内层类型做转换是正确的 —— 与 `x is None` 走的 strip_optional 同口径。
    if (from->kind == TyKind::Optional && !from->sub.empty()) {
        TypePtr inner = from->sub[0];
        // 目标侧也是 Optional 时，剥到它的内层再比。
        TypePtr tgt = to;
        if (tgt->kind == TyKind::Optional && !tgt->sub.empty()) tgt = tgt->sub[0];
        // **无条件递归**：不要用「kind 相同就直通」做短路。内层类型相同也
        // 可能需要转换 —— big/complex 是堆表示，int→big 要调 pa_big_from_i64，
        // 直通会把裸整数当指针（实测 `z: big|None = 3; take_big(z)` 打出
        // 103268994781536 而不是 3）。交给下面的具体分支决定。
        return coerce(v, inner, tgt);
    }
    // **目标侧是 Optional 也要剥壳**：`x: float | None = 1` 里 from=int、
    // to=Optional[float]。上面只处理了 from 是 Optional 的方向。
    // 不剥的话 `num(Optional)` 为假 → 直通 → int 位模式落进 float 槽，
    // 打印 5e-324（实测）。同理 `big | None` / `complex | None` 会把裸整数
    // 当对象指针存进堆类型槽，print 时解引用 → SIGSEGV（实测 R4/R5）。
    if (to->kind == TyKind::Optional && !to->sub.empty()) {
        TypePtr inner = to->sub[0];
        // None 字面量（from 是 NoneType）不能剥壳 —— 它是合法的 None 赋值。
        if (from->kind != TyKind::None) return coerce(v, from, inner);
        return v;
    }
    // Path → str（0.951）：path-like 协议。
    //
    // 以前没有这个分支，落到下面 `!num(from) || !num(to)` 直通 —— **把 Path
    // 指针当 PyAdamasStr* 用**。实测 `Path('/a').joinpath(Path('b'))` 段错误；
    // 而 `open(Path('x'))` 更早被类型检查拒（assignable 不认 Path）。
    // 现在 assignable 放宽 + 这里转换，path-like 才真正可用。
    if (to->kind == TyKind::Str && from->kind == TyKind::Path) {
        VReg r = call_runtime(RtFn::PathStr, t_str(), {v});
        push_temp(r);
        return r;
    }
    auto num = [](TyKind k) {
        return is_int_kind(k) || k == TyKind::Bool || k == TyKind::Float;
    };
    if (!num(from->kind) || !num(to->kind)) return v;
    bool from_int = from->kind != TyKind::Float;
    bool to_int = to->kind != TyKind::Float;
    if (from_int == to_int) return v;  // int/bool/定宽→i64：位模式已是规范值
    return convert_to(v, from, to);
}

VReg Lowerer::lower_joined(JoinedStr& j) {
    // 0.567：t-string -> Template(strings, interpolations)。
    // strings 的条数恒为 interpolations + 1（空片段也保留），与 PEP 750 一致。
    if (j.is_template) {
        TypePtr lty = mk_list(t_str());
        std::vector<VReg> strs, interps;
        std::string lit;
        auto flush = [&]() {
            strs.push_back(const_str(lit));
            lit.clear();
        };
        for (auto& part : j.values) {
            if (part->kind == ExprKind::Constant) {
                auto& c = static_cast<Constant&>(*part);
                if (c.ck != Constant::CK::Str) {
                    err(part->line, part->col, "non-string literal inside t-string");
                    continue;
                }
                lit += c.s;
                continue;
            }
            auto& fv = static_cast<FormattedValue&>(*part);
            flush();
            VReg val = expr(*fv.value);
            VReg conv = const_str(fv.conversion == 'r'   ? "r"
                                  : fv.conversion == 's' ? "s"
                                  : fv.conversion == 'a' ? "a"
                                                          : "");
            VReg fmt = fv.format_spec
                           ? lower_joined(static_cast<JoinedStr&>(*fv.format_spec))
                           : const_str("");
            VReg ip = call_runtime(RtFn::InterpNew, t_template(),
                                   {val, const_str(fv.expr_src), conv, fmt});
            interps.push_back(ip);
        }
        flush();
        VReg slist = call_runtime(RtFn::ListNew, lty,
                                  {const_int(static_cast<int64_t>(strs.size())), const_int(1)});
        for (VReg v : strs) {
            retain_elem(v, 1);
            call_void(RtFn::ListAppend, {slist, v, const_int(1)});
        }
        TypePtr ity = mk_list(t_template());
        VReg ilist = call_runtime(RtFn::ListNew, ity,
                                  {const_int(static_cast<int64_t>(interps.size())), const_int(1)});
        for (VReg v : interps) {
            retain_elem(v, 1);
            call_void(RtFn::ListAppend, {ilist, v, const_int(1)});
        }
        return call_runtime(RtFn::TemplateNew, t_template(), {slist, ilist});
    }
    VReg acc = const_str("");
    bool first = true;
    for (auto& part : j.values) {
        VReg piece;
        if (part->kind == ExprKind::Constant) {
            auto& c = static_cast<Constant&>(*part);
            if (c.ck != Constant::CK::Str) {
                err(part->line, part->col, "non-string literal inside f-string");
                continue;
            }
            if (c.s.empty()) continue;
            piece = const_str(c.s);
        } else if (part->kind == ExprKind::FormattedValue) {
            auto& fv = static_cast<FormattedValue&>(*part);
            TypePtr vt = tc_.type_of(fv.value.get());
            VReg raw = expr(*fv.value);
            if (fv.conversion == 's') {
                if (!vt || vt->kind != TyKind::Str) raw = convert_to(raw, vt, t_str());
            } else if (fv.conversion == 'r' || fv.conversion == 'a') {
                if (vt && vt->kind == TyKind::Str) {
                    Inst in;
                    in.op = IrOp::CallRt;
                    in.imm = static_cast<int64_t>(RtFn::ReprStr);
                    in.args = {raw};
                    raw = def_heap(t_str(), std::move(in));
                } else if (vt && vt->kind == TyKind::Class) {
                    // !r 用 __repr__；没有就退回默认对象描述。
                    VReg s = dunder_str(raw, vt, true);
                    raw = s != kNoReg ? s : class_default_str(vt, raw);
                } else {
                    raw = convert_to(raw, vt, t_str());
                }
            }
            VReg spec = const_str("");
            if (fv.format_spec)
                spec = lower_joined(static_cast<JoinedStr&>(*fv.format_spec));
            // __format__ 已经用同一个 spec 产出最终字符串：**不能再套一次**
            // 格式化。之前这里把 vt 改成 str 后仍走 FmtStr，等价于拿数值型
            // 说明符去格式化一个字符串 —— f"{d:.0f}" 直接 ValueError，
            // f"{d:<10}" 则重复补白（width 幂等所以看不出来）。
            bool already_formatted = false;
            // __format__ 已经用同一个 spec 产出最终字符串：**不能再套一次**
            // 格式化。之前这里把 vt 改成 str 后仍走 FmtStr，等价于拿数值型
            // 说明符去格式化一个字符串 —— f"{d:.0f}" 直接 ValueError，
            // f"{d:<10}" 则重复补白（width 幂等所以看不出来）。
            // 没有 !s/!r 的普通格式化：有 __format__ 就用它（和 format() 一致），
            // 否则按 __str__ 转成字符串再走字符串的格式说明。
            // （无转换时 conversion 是 -1。）
            if (fv.conversion < 0 && vt && vt->kind == TyKind::Class) {
                VReg r = kNoReg;
                if (vt->cls && vt->cls->method("__format__"))
                    r = dunder_call(raw, vt, "__format__", {spec}, t_str());
                if (r != kNoReg) {
                    raw = r;
                    already_formatted = true;
                } else {
                    VReg s = dunder_str(raw, vt, false);
                    raw = s != kNoReg ? s : class_default_str(vt, raw);
                }
                vt = t_str();
            }

            auto fmt_call = [&](RtFn fn) {
                Inst in;
                in.op = IrOp::CallRt;
                in.imm = static_cast<int64_t>(fn);
                in.args = {raw, spec};
                return def_heap(t_str(), std::move(in));
            };
            TypePtr ct = vt;
            if (fv.conversion == 's' || fv.conversion == 'r' || fv.conversion == 'a')
                ct = t_str();
            if (already_formatted) {
                // __format__ 已产出最终字符串，直接拼进结果（不能再套 FmtStr）。
                piece = raw;
            } else if (!ct || ct->kind == TyKind::Unknown) {
                VReg s = convert_to(raw, ct, t_str());
                Inst in;
                in.op = IrOp::CallRt;
                in.imm = static_cast<int64_t>(RtFn::FmtStr);
                in.args = {s, spec};
                piece = def_heap(t_str(), std::move(in));
            } else {
                switch (ct->kind) {
                    case TyKind::Bool: piece = fmt_call(RtFn::FmtBool); break;
                    case TyKind::Int:
                    // 定宽整数（P1）：窄宽度/无符号 8..32 的值在槽内恒非负
                    // 或已是正确有符号值，格式化走 i64 版本即可。
                    case TyKind::I8:
                    case TyKind::I16:
                    case TyKind::I32:
                    case TyKind::U8:
                    case TyKind::U16:
                    case TyKind::U32: piece = fmt_call(RtFn::FmtI64); break;
                    case TyKind::U64: piece = fmt_call(RtFn::FmtU64); break;
                    case TyKind::Big: piece = fmt_call(RtFn::BigFmt); break;
                    case TyKind::Float: piece = fmt_call(RtFn::FmtF64); break;
                    case TyKind::Str: piece = fmt_call(RtFn::FmtStr); break;
                    case TyKind::Complex: piece = fmt_call(RtFn::FmtComplex); break;
                    case TyKind::Path:
                        // f"{path}" 与 str(path) 同口径（CPython 默认 __format__
                        // 就是 str()）：先取底层路径串，再按字符串的格式说明处理。
                        raw = convert_to(raw, ct, t_str());
                        piece = fmt_call(RtFn::FmtStr);
                        break;
                    // 容器的 f-string 语义是 str(x) = repr(x)（CPython 的
                    // object.__format__ 默认走 str()）。list/dict 的 repr 是探针
                    // 口径（运行期按堆对象分派、元素递归 repr）；set/bytes 的
                    // 运行期表示与 dict/str 撞车，静态已知类型时走专用入口。
                    // 非空格式说明在 CPython 是 TypeError，这里退化成对 repr 结果
                    // 做字符串格式化（与下面 unknown 分支同口径，文档化边界）。
                    case TyKind::List:
                    case TyKind::Dict:
                    case TyKind::Set:
                    case TyKind::Bytes: {
                        RtFn fn = ct->kind == TyKind::Set     ? RtFn::ReprSet
                                   : ct->kind == TyKind::Bytes ? RtFn::ReprBytes
                                                                : RtFn::ReprAny;
                        VReg s = call_runtime(fn, t_str(), {raw});
                        push_temp(s);
                        raw = s;
                        piece = fmt_call(RtFn::FmtStr);
                        break;
                    }
                    case TyKind::Exception: {
                        VReg ev = call_runtime(RtFn::ExcValueStr, t_str(), {raw});
                        push_temp(ev);
                        Inst in;
                        in.op = IrOp::CallRt;
                        in.imm = static_cast<int64_t>(RtFn::FmtStr);
                        in.args = {ev, spec};
                        piece = def_heap(t_str(), std::move(in));
                        break;
                    }
                    default:
                        err(part->line, part->col,
                            pa_format("f-string cannot format '{}'", type_name(ct)));
                        continue;
                }
            }
        } else {
            err(part->line, part->col, "unsupported f-string part", "E3001");
            continue;
        }

        if (first) {
            acc = piece;
            first = false;
        } else {
            acc = call_runtime(RtFn::StrConcat, t_str(), {acc, piece});
            push_temp(acc);
        }
    }
    return acc;
}

// 按签名重排实参：位置实参、关键字实参、缺省值、形参类型的数值转换。
// info 为空（签名未知）时按源码顺序直传，关键字参数直接报错。

}  // namespace pyadamas
