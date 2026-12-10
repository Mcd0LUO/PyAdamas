// backend/call.cpp —— 调用、对象、字段与分支/返回
//
// C 互操作边界编组（gen_call_extern / gen_load_extern / gen_store_extern /
// gen_ptr_load / gen_ptr_store）在 backend/cffi.cpp（P1 收尾拆分，纯移动）。
#include <charconv>
#include "backend/impl.h"
#include "common/pa_format.h"

namespace pyadamas {

// call_inst.cpp —— 调用/返回/分支/setjmp 指令发射（0.810 从 call.cpp 拆出）

namespace {

// R4b（PYADAMAS_INLINE_STRDICT=1 时的**形状收窄**）：_str 快入口只在运行时
// 「key 域是 str 且值是标量」的形状下命中；非 str 键 / 未注解 `{}` / 堆值域
// 进去只会付回落税（第一版 rec_memo dict[int,int] +8.4% Ir、未注解 {} +5.0%，
// 根因见 docs/arch/28-inline-strdict-default.md §7.3/§7.4）。
//
// 判据取**调用点上 dict 静态类型**（IR 的 vreg_ty），不改 IR 结构、不改实参
// 编组：只有 dict[str, 标量]（int/float/bool）与 set[str]（运行时就是
// dict[str, 0]，key_own==1 / val_own==0，同一套快路径）才换 `_str` 符号，
// 其余形状保持通用入口 → 税归零。拿不到类型（vreg_ty 缺失 / unknown）时
// 保守不换。flag 关闭时本函数根本不会被求值，默认路径零影响。
bool strdict_fast_shape(const TypePtr& t) {
    if (!t) return false;
    if (t->kind == TyKind::Set) {
        return !t->sub.empty() && t->sub[0] && t->sub[0]->kind == TyKind::Str;
    }
    if (t->kind != TyKind::Dict || t->sub.size() < 2) return false;
    const TypePtr& kt = t->sub[0];
    const TypePtr& vt = t->sub[1];
    if (!kt || kt->kind != TyKind::Str) return false;
    if (!vt) return false;
    return vt->kind == TyKind::Int || vt->kind == TyKind::Float || vt->kind == TyKind::Bool;
}

}  // namespace

void AsmGen::gen_call(const Inst& in) {
        // 间接调用走「统一调用约定」：第 i 个实参放第 i 个整型实参寄存器，
        // 返回值从 %rax 取。闭包 +0 指向的入口要么是 shim（签名含浮点时由
        // shim 重排到真实位置），要么是签名不含浮点的函数本体（统一约定与它
        // 的 ABI 恰好一致）。这样调用点不需要知道被调函数的真实签名 ——
        // 而在间接调用点上，实参类型常常是 unknown，本来就无从得知。
        //
        // 浮点实参按位模式搬进整型寄存器（movq），不改变位，由 shim 那边
        // 读回后解释为 double。
        emit2(MOp::kMovq, src_mop(in.a), kR11);
        for (size_t i = 0; i < in.args.size(); ++i) {
            const auto& ty = ty_of(in.args[i]);
            if (i < static_cast<size_t>(kMaxIntArgs())) {
                if (ir_is_float(ty)) {
                    // 浮点值在 %xmm 里，先搬到位模式再进整型寄存器。
                    emit2(MOp::kMovq, src_mop(in.args[i]), kXmm15);
                    emit2(MOp::kMovq, kXmm15, arg_reg_i(static_cast<int>(i)));
                } else {
                    emit2(MOp::kMovq, src_mop(in.args[i]), arg_reg_i(static_cast<int>(i)));
                }
            } else {
                // 超出寄存器个数：走栈。统一约定下按位置放在 out_base 之后。
                emit2(MOp::kMovq, src_mop(in.args[i]), kR10);
                emit2(MOp::kMovq, kR10,
                      op_mem(kRsp, out_base() + static_cast<int>(i - kMaxIntArgs()) * 8));
            }
        }
        if (tag_.type_tags) {
            // P2：间接调用（跨模块导入的函数 / 函数值 / 闭包）的 tag 数组
            // 走 pa_ptag_in 侧信道（%r11 仍是闭包指针，ABI 逐字不变）。
            // 布局按静态函数签名算；无 tag 或签名不可推导时写 0（回退 UNK）。
            const int ntags = call_ptag_words(in);
            if (ntags > 0) {
                const int nstack = in.args.size() > static_cast<size_t>(kMaxIntArgs())
                                       ? static_cast<int>(in.args.size()) - kMaxIntArgs()
                                       : 0;
                const int base = out_base() + 8 * nstack;
                int k = 0;
                TypePtr ft = ty_of(in.a);
                const FuncInfo* fi = (ft && ft->kind == TyKind::Func) ? ft->fn.get() : nullptr;
                for (size_t i = 0; i < in.args.size(); ++i) {
                    if (!fi || i >= fi->pos.size()) continue;
                    // **每个形参一个字**：被调按「第 i 个形参 = 第 i 个字」
                    // 读，静态形参也要写（占位，被调按需忽略）。漏写会让
                    // 后面的 unknown 形参整体错位（错 tag → 错误堆性 RC）。
                    // tag_src 可能是内存操作数（槽 tag 字）→ move_to 走
                    // scratch，不能直接 emit 成 mem→mem 的 movq。
                    move_to(MOperand(pa_format("{}(%rsp)", base + 8 * k)),
                            MOperand(tag_src(in.args[i])));
                    ++k;
                }
                emit2(MOp::kLeaq, op_mem(kRsp, base), kR10);
                line("movq %r10, " + tls_sym("pa_ptag_in"));
                emit_imm(MOp::kMovq, static_cast<int64_t>(in.args.size()),
                         tls_sym("pa_ptag_len"));
            } else {
                line("movq $0, " + tls_sym("pa_ptag_in"));
                line("movq $0, " + tls_sym("pa_ptag_len"));
            }
        }
        // 0.864：unknown 结果按 unknown 域收 —— 先告诉 shim 把 float 返回值装箱；
        // 实参若在 unknown 域装箱过（lower 标记），再告诉 shim 先解盒。
        const bool unk_ret = is_unk_ty(in.ty);
        if (unk_ret) line("movq $1, " + tls_sym("pa_dyn_boxret"));
        if (in.dyn_boxed_args) line("movq $1, " + tls_sym("pa_dyn_argbox"));
        if (in.ret_raw_f64) line("movq $1, " + tls_sym("pa_dyn_ret_f64"));

        // 闭包环境指针走 %r10（被调方从 %r10 读 env）。
        line("movq %r11, %r10");
        if (opt_ < 2) line("xorl %eax, %eax");
        spill_fp_slots();
        line("call *(%r11)");
        reload_fp_slots();
        if (unk_ret) line("movq $0, " + tls_sym("pa_dyn_boxret"));
        if (in.dyn_boxed_args) line("movq $0, " + tls_sym("pa_dyn_argbox"));
        if (in.ret_raw_f64) line("movq $0, " + tls_sym("pa_dyn_ret_f64"));
        if (tag_.type_tags) {
            line("movq $0, " + tls_sym("pa_ptag_in"));
            line("movq $0, " + tls_sym("pa_ptag_len"));
        }

        if (!dst_unused(in)) {
            // 统一约定下返回值在 %rax（浮点也是位模式）。
            if (ir_is_float(in.ty)) {
                line("movq %rax, %xmm0");
                move_fp(dst_op(in.dst), "%xmm0");
            } else {
                emit2("movq", "%rax", dst_op(in.dst));
            }
            // P2：unknown 返回值的 tag 在被调的 %rdx（type_tags 构建里
            // 所有非生成器函数都发）。间接调用点没有 IRFunction 可查，
            // 用**静态签名**判断：签名不含浮点（闭包 +0 直指函数本体，
            // 不走重排 shim）且返回 unknown 才读 —— shim 的重排会碰 %rdx。
            if (tag_.type_tags && vreg_tagged(in.dst) && is_unk_ty(in.ty)) {
                TypePtr ft = ty_of(in.a);
                const FuncInfo* fi = (ft && ft->kind == TyKind::Func) ? ft->fn.get() : nullptr;
                bool fp = false;
                if (fi) {
                    fp = ir_is_float(fi->ret);
                    for (const auto& p : fi->pos)
                        if (ir_is_float(p.ty)) fp = true;
                }
                if (fi && !fp && is_unk_ty(fi->ret))
                    emit2("movq", "%rdx", tag_mop(in.dst));
            }
        }
    }

void AsmGen::gen_setjmp(const Inst& in) {
        // handler 记录的第一个字段就是 jmp_buf，所以记录指针可以直接
        // 作为 setjmp 的参数。longjmp 回来后 $rax 非 0。
        emit2("movq", src_op(in.a), arg_reg_i(0));
        // 用 _setjmp 而不是 setjmp：glibc 的 setjmp 每次都存信号掩码
        //（一次 rt_sigprocmask 系统调用），实测 117ns vs 2.5ns。
        // pyadamas 从不改信号掩码，没有要恢复的东西。
        line(pa_format("call {}", target_abi().setjmp_sym));
        line("movslq %eax, %rax");
        emit2("movq", "%rax", dst_op(in.dst));
        // P2（type_tags）：longjmp 回到这里时清 tag 侧信道（理由同 landing pad）。
        if (tag_.type_tags) {
            line("movq $0, " + tls_sym("pa_ptag_in"));
            line("movq $0, " + tls_sym("pa_ptag_len"));
        }
    }

void AsmGen::gen_call_rt(const Inst& in) {
        auto fn = static_cast<RtFn>(in.imm);
        // ── math.sqrt 内联 fast path ──────────────────────────────
        //
        // pa_math_sqrt 的语义是 x<0 抛 ValueError，其余返回 sqrt(x)。
        // 现状每次都 call，实测 nbody 的内层循环里还要额外 3 条浮点
        // spill/reload（调用点保存），而 Go 的 math.Sqrt 直接内联成
        // 一条 SQRTSD + 冷路径 panic —— go tool objdump 确认 Go 的
        // advance 里 0 次函数调用（20 个 CALL 全是冷路径 panicBounds）。
        //
        // 这里照同样结构做：comisd 判负 -> 非负走 sqrtsd（无调用、
        // 无 spill），负数才落到原调用序列。语义完全一致。
        //
        // **必须整条路径自己发完**：gen_rt_args 只装参数，真正的 call
        // 和结果写回在这个函数下面。若只在 gen_rt_args 里特判，外层
        // 仍会再发一次 call 把结果覆盖掉 —— 实测 nbody 输出从
        // -928502048 变成 -319441880。
        if (fn == RtFn::MathSqrt && !in.args.empty() && ir_is_float(in.ty)) {
            const std::string& x = src_op(in.args[0]);
            // x 可能在内存里（栈槽），先装进 xmm 寄存器再比较。
            if (x.find('(') != std::string::npos)
                line(pa_format("movsd {}, %xmm0", x));
            else
                line(pa_format("movapd {}, %xmm0", x));
            line("xorpd %xmm1, %xmm1");
            line("comisd %xmm0, %xmm1");
            const std::string cold = fresh_label("sqrtneg");
            const std::string done = fresh_label("sqrtdone");
            emit_jmp("ja", cold);
            line("sqrtsd %xmm0, %xmm0");
            emit_jmp("jmp", done);
            label(cold);
            spill_fp_slots();
            line("call pa_math_sqrt");
            reload_fp_slots();
            label(done);
            move_fp(dst_op(in.dst), "%xmm0");
            return;
        }
        // ── PYADAMAS_INLINE_LIST（R2，默认关）：call.rt 列表下标内联 ──
        // 降级器大多已发 IndexLoad/IndexStore；这两条 call.rt 只剩特化路径
        // （time.struct_time / os.stat_result 的字段读、datetime.replace 的
        // 字段表写）。门控关时这里第一步返回 false，call 序列逐字节不变。
        // 实现在 backend/inline_containers.cpp，返回 true 表示已整条发完。
        if (gen_list_rt_inline(in, fn)) return;
        // ── RC 记账的内联快路径 ──────────────────────────────────
        //
        // pa_rc_inc / pa_rc_dec / pa_rc_mark / pa_rc_cleanup 原来每次都
        // 走 call。实测（perf 采样，queue_sim / str_build）：
        //
        //     pa_rc_cleanup  8.2% / 11.4%
        //     pa_rc_inc      4.0% /  3.0%
        //     pa_rc_dec      4.2% /  3.7%
        //
        // 这几个函数体本身只有 3~6 条指令，call/ret + 被调用者保存
        // 的开销比它们干的活还大。内联实现放在 backend/call_rt.cpp 的
        // gen_rc_inline（那边是「实参装填」专门文件，本来就集中放这类
        // 逐指令发射）。返回 true 表示已发完，外层不再补 call。
        if (gen_rc_inline(in, fn)) return;
        // int-tag 实验：unknown↔int/堆 边界的行内化（慢路径落回运行时）。
        if (gen_nanbox_inline(in, fn)) return;
        // ── P3：门控内拦截旧 Any 算术/比较/一元负，改发 tag 版 ────────
        // tag 从平行 tag 区/静态类型装填；双字返回 {rax=payload,rdx=tag}。
        // 门控关（含 26 个热基准）不进这里，逐字旧路径。
        if (tag_.tags_enabled &&
            (fn == RtFn::AnyArith || fn == RtFn::AnyCmp || fn == RtFn::AnyNeg)) {
            gen_any_tagged(in, fn);
            return;
        }
        // Win64 C ABI does not return a two-word struct in rax/rdx.
        if (tag_.tags_enabled && gnu_cfi() &&
            (fn == RtFn::AnyBigBinary || fn == RtFn::AnyInvert)) {
            gen_any_tagged(in, fn);
            return;
        }
        // P3：单操作数 Any 入口同样改 tag 版（免探针解码）。
        if (tag_.tags_enabled && in.args.size() == 1 && vreg_tagged(in.args[0]) &&
            (fn == RtFn::AnyIsFloat || fn == RtFn::AnyToF64 || fn == RtFn::AnyToI64)) {
            gen_any_tagged(in, fn);
            return;
        }
        // ── P2：类型内省入口带 tag（PYADAMAS_TYPE_TAGS）────────────────
        // repr/print_repr/isinstance 的 unknown 分支：tag 从平行 tag 区装填，
        // 运行期按类型码分派（免探针，且 None/bool/bytes/tuple/set 可区分）。
        // 门控关时 lowering 不发这些新入口、旧入口逐字旧路径。
        if (tag_.type_tags && (fn == RtFn::ReprAny || fn == RtFn::PrintAnyRepr) &&
            in.args.size() == 1 && vreg_tagged(in.args[0])) {
            emit_arg(0, false, 0, src_mop(in.args[0]));
            emit_arg(1, false, 1, tag_src(in.args[0]));
            spill_fp_slots();
            line(fn == RtFn::ReprAny ? "call pa_repr_any_t"
                                     : "call pa_print_any_repr_t");
            reload_fp_slots();
            if (!dst_unused(in) && fn == RtFn::ReprAny)
                emit2("movq", "%rax", dst_op(in.dst));
            return;
        }
        if (tag_.type_tags && fn == RtFn::AnyIterList && in.args.size() == 1 &&
            vreg_tagged(in.args[0])) {
            // P2：unknown 迭代物化带 tag（标量元组未进 RC 索引，探针会漏）。
            emit_arg(0, false, 0, src_mop(in.args[0]));
            emit_arg(1, false, 1, tag_src(in.args[0]));
            spill_fp_slots();
            line("call pa_any_iter_list_t");
            reload_fp_slots();
            if (!dst_unused(in)) emit2("movq", "%rax", dst_op(in.dst));
            return;
        }
        if (tag_.type_tags && fn == RtFn::AnyDictItems && in.args.size() == 2 &&
            vreg_tagged(in.args[0])) {
            // P2：unknown dict 的 (key,value) 对物化（pprint 取键值用）。
            // 门控关时 IR 的第二个实参是常量 0（UNK），走旧探针路径。
            emit_arg(0, false, 0, src_mop(in.args[0]));
            emit_arg(1, false, 1, tag_src(in.args[0]));
            spill_fp_slots();
            line("call pa_any_dict_items");
            reload_fp_slots();
            if (!dst_unused(in)) emit2("movq", "%rax", dst_op(in.dst));
            return;
        }
        if (tag_.type_tags && fn == RtFn::AnyTypeIs && in.args.size() == 3 &&
            vreg_tagged(in.args[0])) {
            emit_arg(0, false, 0, src_mop(in.args[0]));
            emit_arg(1, false, 1, tag_src(in.args[0]));
            emit_arg(2, false, 2, src_mop(in.args[2]));   // 类型码常量
            spill_fp_slots();
            line("call pa_any_type_is");
            reload_fp_slots();
            if (!dst_unused(in)) emit2("movq", "%rax", dst_op(in.dst));
            return;
        }
        // ── list.append 内联快路径（0.282）─────────────────────────
        // 无扩容 + 无位图 + 非 kind2 时就是 data[len++]=v 一条 store，
        // call/ret + 装填 + 运行时检查比活本身还贵（str_build 14.6%）。
        // R30：SbAppend 与 ListAppend 共用同一个内联发射入口（gen_append_inline
        // 内部按 RtFn 分支到 builder 字节追加）。
        if ((fn == RtFn::ListAppend || fn == RtFn::SbAppend) && opt_ >= 1 &&
            in.args.size() == 3) {
            // P3：unknown 值带 tag 时堆标志从 tag 导出（保住 kind2 位图）。
            if (tag_.tags_enabled && vreg_tagged(in.args[1])) {
                gen_append_tagged(in);
                return;
            }
            gen_append_inline(in);
            return;
        }
        // ── DictTryGet：一次查找两个结果（0.284）──────────────────
        // found 在 rax（0/1）落 dst（原 contains 的 bool）；值由运行时
        // 写入 idx 指定的帧槽（借用，无 RC）。槽地址 leaq 作第三实参。
        if (fn == RtFn::DictTryGet && in.args.size() == 2) {
            emit_arg(0, false, 0, src_mop(in.args[0]));
            emit_arg(1, false, 1, src_mop(in.args[1]));
            line(pa_format("leaq {}, {}", smem(static_cast<int>(in.idx)), arg_reg_i(2)));
            spill_fp_slots();
            const bool str_fast =
                inline_strdict_ && strdict_fast_shape(ty_of(in.args[0]));
            line(str_fast ? "call pa_dict_try_get_str" : "call pa_dict_try_get");
            reload_fp_slots();
            if (!dst_unused(in)) emit2("movq", "%rax", dst_op(in.dst));
            // P3-1b：一次探针导槽 tag（miss 槽留旧值，探针与旧 payload 一致）。
            if (slot_tagged(static_cast<int>(in.idx)))
                emit_tag_probe(smem(static_cast<int>(in.idx)),
                               slot_tag_op(static_cast<int>(in.idx)));
            return;
        }
        gen_rt_args(in, fn);
        spill_fp_slots();
        // R4b（PYADAMAS_INLINE_STRDICT，默认开；=0 回退）：dict[str, 标量] 的
        // 取/写/存在性/bump 调用换成专用快入口（运行期内联 chash+开放寻址探测，
        // 未命中/非 str 键域回落原入口）。关闭时调用符号与实参编组逐字不变。
        // R4b：只有调用点的 dict 静态类型是 dict[str, 标量]（或 set[str]）
        // 才换 —— 非 str 键 / 未注解 / 堆值域保持通用入口，回落税归零。
        const char* callee = rt_name(fn);
        if (inline_strdict_ && !in.args.empty() &&
            strdict_fast_shape(ty_of(in.args[0]))) {
            switch (fn) {
                case RtFn::DictGet: callee = "pa_dict_get_str"; break;
                case RtFn::DictSet: callee = "pa_dict_set_str"; break;
                case RtFn::DictContains: callee = "pa_dict_contains_str"; break;
                case RtFn::DictGetOr: callee = "pa_dict_get_or_str"; break;
                case RtFn::DictGetOpt: callee = "pa_dict_get_opt_str"; break;
                case RtFn::DictBump: callee = "pa_dict_bump_str"; break;
                default: break;
            }
        }
        line(pa_format("call {}", callee));
        reload_fp_slots();
        if (!dst_unused(in)) {
            // 有些运行时入口**总是返回机器字**（%rax），哪怕静态类型是 float
            // —— 它们把 double 的位模式塞进 int64 返回（多态返回值、
            // 按位取元素等）。这类不能按 double 去读 %xmm0。
            //
            //   * DictKeyAt：dict 的 key 一律机器字，float key 的位模式也
            //     从 rax 取；
            //   * dict 取值全家（DictGet/DictGetOr/DictGetOpt/DictPop/
            //     DictPopLast）：运行时签名统一 int64_t pa_dict_*(...)，
            //     float 值按位模式存在 entry.val、原样从 rax 返回。
            //     dict[str,float] 的下标读 / get / pop / set.pop 全走这里；
            //   * JsonLoads：json.loads(text, sample) 的返回值类型由 sample
            //     决定，运行时统一返回 int64 位模式（见 ir/ops.h 的
            //     `(str* text, str* desc) -> i64`）。
            //
            // JsonLoads 漏在这里曾导致 `json.loads("2.5", 0.0)` 读出垃圾
            // 浮点（-1.688e+260）：codegen 读 %xmm0，而实际值在 %rax。
            // 这个 bug 在普通构建下被寄存器残留值掩盖，ASan 改变内存布局
            // 后才稳定复现 —— 由 `PYADAMAS_TEST_ASAN=1` 的套件扫描发现。
            //
            // dict 取值漏在这里是同款 bug 的更大面积版本（0.313 修复）：
            // d.get(k, 0.0) 对存在键也返默认值（const.float 默认值经
            // %xmm0 物化，调用后 %xmm0 恰好还是它）；d[k] 读回 %xmm0
            // 残留（上次浮点物化/运行时调用的 leftovers）。非字面量 float
            // 「存储后读回损坏/累加失效」的存储本身逐位正确，坏的是读路径；
            // O0/O2 同病，只是残留值不同。DictTryGet 融合路径不受影响：
            // 值由运行时 movq 直写帧槽，load.slot 按位读回。
            bool raw_ret = fn == RtFn::DictKeyAt || fn == RtFn::JsonLoads ||
                           fn == RtFn::JsonOp ||
                           fn == RtFn::DictGet || fn == RtFn::DictGetOr ||
                           fn == RtFn::DictGetOpt || fn == RtFn::DictPop ||
                           fn == RtFn::DictPopLast ||
                           // P5 dynattr：float 域 __getattr__ 入口把 double 位模式
                           // 塞进 %rax 返回（静态类型仍是 float）。
                           fn == RtFn::DynAttrGetF;
            if (raw_ret) {
                // 位模式在 %rax 里。静态类型是 float 时把它搬到 %xmm0，
                // 否则直接按整数落位。
                if (ir_is_float(in.ty)) {
                    // movsd 不能从通用寄存器取源操作数：先把位模式搬到
                    // %xmm0（movq 的 GPR->XMM 形式），再按浮点落位。
                    line("movq %rax, %xmm0");
                    move_fp(dst_op(in.dst), "%xmm0");
                } else {
                    emit2("movq", "%rax", dst_op(in.dst));
                }
            } else if (ir_is_float(in.ty)) {
                move_fp(dst_op(in.dst), "%xmm0");
            } else {
                emit2("movq", "%rax", dst_op(in.dst));
            }
            // P3：unknown dst 落 tag（AnyFromF64→FBOX、StrAny→STR、其余 UNK）。
            emit_call_dst_tag(in);
        }
    }

}  // namespace pyadamas
