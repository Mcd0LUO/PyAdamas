// backend/call_rt.cpp —— 运行期调用的实参装填
//
// gen_call_rt 的 case 按实参形态（整数/浮点/混合）分组后搬到这里：
// 每个 gen_rt_* 只负责把实参搬进对应寄存器，调用序列和返回值落盘
// 仍由 backend/call.cpp 的 gen_call_rt 负责。
#include <charconv>
#include "backend/impl.h"
#include "common/target_abi.h"
#include <cstring>

// 0.852（P2）：temp 栈全局已 TLS 化（每 M 一份）。SysV x86-64 用 initial-exec 模型
// 直接从 %fs 取（一条指令，无额外 load）；Win64 目标暂不支持 M:N，仍用原全局符号，
// 保证 win64_target 闸门的 mingw 汇编路径不变。


namespace pyadamas {

// 0.852/0.853（P2）：运行时 per-M 全局的访问形式（temp 栈、异常帧顶、list 内联池等）。
// SysV x86-64 用 initial-exec TLS（%fs:sym@tpoff，一条指令，无额外 load/call）；
// Win64 目标暂不支持 M:N，仍用原全局 %rip，保证 win64_target 闸门的 mingw 路径不变。
std::string tls_sym(const char* name) {
    if (std::strcmp(target_abi().name, "x86_64-win64") == 0)
        return std::string(name) + "(%rip)";
    return std::string("%fs:") + name + "@tpoff";
}


// 引用计数内联：pa_rc_inc/dec 的机器码生成

/* 0.953（netio3）：NO_GIL 多 M 下的共享句柄（vthread / channel）。
   pa_rc_atomic_enabled=1 时运行期 C 内部的内联 RC 与 pa_rc_inc/dec 外部符号
   都会走原子路径，但**生成代码的内联快路径**一直无条件做普通 h->rc++/--：
   主线程对 VT 句柄做 inc/dec（循环变量/容器/临时值）时会与 worker 上
   rq 条目持引用（原子 inc）或调度器收尾 dec（原子）丢失更新 —— M=8 网络
   ping-pong 退出期 ~1% 复现 `refcount decrement on a freed object`：VT 被
   提前释放后主线程释放句柄容器时再 dec 一次（结果已正确打印，只在 teardown
   崩）。跨 M 契约允许共享的堆对象只有 vthread / channel 句柄，这里只对这两个
   静态类型插入一行动态分派；str/list/dict 等按契约不跨 M，保持原内联路径零
   额外指令。 */
static bool rc_shared_handle_ty(const TypePtr& t) {
    return t && (t->kind == TyKind::VThread || t->kind == TyKind::Chan);
}

void AsmGen::gen_rc_dec(const Inst& in, const std::string& src,
                        const std::string& dst, int global) {
    const MReg p = mreg_from_name(arg_reg_i(0));
    move_to(mreg_operand(p), src_mop(in.args[0]));
    const std::string at_most_one = fresh_label("decle1");
    const std::string slow = fresh_label("decslow");
    const std::string done = fresh_label("decdone");
    const bool forward = global >= 0;
    const bool copy = forward && src != dst;
    const std::string fast = copy ? fresh_label("decforward") : done;
    emit2(MOp::kTestq, p, p);
    emit_jmp(MOp::kJe, slow);            // p == NULL
    line("cmpl $0, pa_gc_phase_fast(%rip)");
    emit_jmp(MOp::kJne, slow);           // 收集期只登记边，不能重入释放
    if (rc_shared_handle_ty(ty_of(in.args[0]))) {
        line("cmpl $0, pa_rc_atomic_enabled(%rip)");
        emit_jmp(MOp::kJne, slow);       // 共享句柄：原子 CAS 归零 + 跨 M 路由
    }
    emit2(MOp::kMovl, op_mem(p, -16), kEax);
    TypePtr t = ty_of(in.args[0]);
    const bool check_first = t && (t->kind == TyKind::Str || t->kind == TyKind::Bytes);
    if (check_first) {
        /* 0.695：rc 是 u32，永生哨兵是 0x80000000（32 位比较）。 */
        line("cmpl $0x80000000, %eax");
        emit_jmp(MOp::kJe, fast);
        line("cmpl $1, %eax");
        emit_jmp(MOp::kJle, slow);
    }
    // sub 同时计算新值和旧 rc 与 1 的有符号比较。仅 rc > 1 时写回。
    line("subl $1, %eax");
    if (!check_first) emit_jmp(MOp::kJle, at_most_one);
    emit2(MOp::kMovl, kEax, op_mem(p, -16));
    emit_jmp(MOp::kJmp, fast);
    if (!check_first) {
        label(at_most_one);
        // jle 不改标志位，OF 仍来自 sub；仅 INT64_MIN - 1 溢出，不写回。
        emit_jmp("jo", fast);  // jo 不在 MOp 表：历史发射是列 0 Raw（无 tab），保持字节不变
    }
    label(slow);
    spill_fp_slots();
    line("call pa_rc_dec_slow");
    reload_fp_slots();
    if (forward) move_to(dst, global_label(global) + "(%rip)");
    if (copy) {
        emit_jmp("jmp", done);
        label(fast);
        move_to(dst, src);
    }
    label(done);
}

// ── RC 记账的内联快路径 ──────────────────────────────────────
//
// 生成代码里 inc/dec/mark/cleanup 的出现频率极高（内层循环一轮几次），
// 但运行时那四个函数体分别只有 1~6 条指令：
//
//     pa_rc_mark()          -> return temp_len;                （1 条 load）
//     pa_rc_cleanup(m)      -> if (m == temp_len) return; ...  （1 条 cmp）
//     pa_rc_inc(p)          -> NULL/永生/rc<=0 判断 + h->rc++   （5 条）
//     pa_rc_dec(p)          -> 同上 + gc_phase 判断 + h->rc--   （6 条）
//
// call/ret + 被调用者保存 + PLT 跳板比它们干的活贵一个数量级。perf 实测
// （queue_sim / str_build 各自占比）：
//
//     pa_rc_cleanup  8.2% / 11.4%
//     pa_rc_inc      4.0% /  3.0%
//     pa_rc_dec      4.2% /  3.7%
//
// 内联结构照抄 rt_internal.h 的 pa_rc_inc_fast / pa_rc_dec_fast：慢路径
// （NULL、统计模式、GC 进行中、rc<=0、归零）仍然落回 pa_rc_*_slow，语义
// 逐条对齐。快路径不 clobber 任何寄存器，所以不需要落盘浮点槽；**慢路径
// 必须** spill_fp_slots / reload_fp_slots —— 它会真的调用运行时，可能跑
// 析构函数，而 xmm 全是 caller-saved。
//
// 返回 true 表示这条指令已经发完，gen_call_rt 不要再补 call。
bool AsmGen::gen_rc_inline(const Inst& in, RtFn fn) {
    // P3：unknown RC 三入口的 tag 判别（设计 §3.3）。tag>=3 直接
    // inc/dec/temp（免探针）；INT/FRAW 跳过；UNK 回退旧探针调用。
    if (tag_.tags_enabled &&
        (fn == RtFn::RcIncUnknown || fn == RtFn::RcDecUnknown ||
         fn == RtFn::RcTempUnknown) &&
        in.args.size() == 1 && vreg_tagged(in.args[0])) {
        gen_rc_unknown_tagged(in, fn);
        return true;
    }
    if (fn == RtFn::RcMark) {
        line("movq " + tls_sym("temp_len") + ", %rax");
        if (!dst_unused(in)) emit2(MOp::kMovq, kRax, dst_mop(in.dst));
        return true;
    }
    if (fn == RtFn::RcCleanup && in.args.size() == 1) {
        // 只内联「水位没变就直接返回」这一条出口 —— 它是最常见的情形，
        // 其余（真的要逐个 dec）整段落回原函数。
        // 参数寄存器按目标 ABI 选（Win64 首参是 rcx，SysV 是 rdi）；
        // 同时只把该寄存器当局部值用，慢路径直接 call，无需再搬。
        const std::string a0 = std::string(mreg_name(mreg_from_name(arg_reg_i(0))));
        emit_int_arg_copy(0, src_mop(in.args[0]));
        const std::string skip = fresh_label("cln");
        line("cmpq " + tls_sym("temp_len") + ", " + a0);
        emit_jmp("je", skip);
        spill_fp_slots();
        line("call pa_rc_cleanup");
        reload_fp_slots();
        label(skip);
        return true;
    }
    // 字符串热点常操作驻留字符，优先检查永生哨兵；普通堆值则把哨兵
    // 判断留到冷分支。两条路径接受完全相同的计数，不依赖类型保证。
    const auto immortal_first = [&] {
        TypePtr t = ty_of(in.args[0]);
        return t && (t->kind == TyKind::Str || t->kind == TyKind::Bytes);
    };
    const auto skip_immortal = [&](const std::string& done) {
        line("cmpl $0x80000000, %eax");  /* 0.695: rc 是 u32 */
        emit_jmp(MOp::kJe, done);
    };
    if (fn == RtFn::RcInc && in.args.size() == 1) {
        const MReg p = mreg_from_name(arg_reg_i(0));
        move_to(mreg_operand(p), src_mop(in.args[0]));
        const std::string nonpos = fresh_label("incnonpos");
        const std::string slow = fresh_label("incslow");
        const std::string done = fresh_label("incdone");
        emit2(MOp::kTestq, p, p);
        emit_jmp(MOp::kJe, slow);            // p == NULL
        if (rc_shared_handle_ty(ty_of(in.args[0]))) {
            line("cmpl $0, pa_rc_atomic_enabled(%rip)");
            emit_jmp(MOp::kJne, slow);       // 共享句柄：原子 add，避免丢更新
        }
        emit2(MOp::kMovl, op_mem(p, -16), kEax); // h->rc：h = p - 32，rc 在 +16
        const bool check_first = immortal_first();
        /* 0.695：rc 是 u32，0x80000000 是永生哨兵（不再是 64 位负数），
           所以两条路径都必须显式比较它，不能靠符号位。 */
        if (check_first) skip_immortal(done);
        else { line("cmpl $0x80000000, %eax"); emit_jmp(MOp::kJe, done); }
        line("testl %eax, %eax");
        emit_jmp(MOp::kJle, check_first ? slow : nonpos);
        line("addl $1, %eax");
        emit2(MOp::kMovl, kEax, op_mem(p, -16));
        emit_jmp(MOp::kJmp, done);
        if (!check_first) {
            label(nonpos);
            /* 0.695：u32 的 rc 只有非法值（>2^31 或 0）能到这里，一律走慢路径报错。 */
            emit_jmp(MOp::kJmp, slow);
        }
        label(slow);
        spill_fp_slots();
        line("call pa_rc_inc_slow");
        reload_fp_slots();
        label(done);
        return true;
    }
    if (fn == RtFn::RcDec && in.args.size() == 1) {
        gen_rc_dec(in);
        return true;
    }
    // ── 临时栈 push/take 内联（0.286）─────────────────────────────
    // str_build 逐字符循环里 pa_rc_temp 占 6.8%：字符串是永生值，push
    // 读 rc 比较 0x80000000（u32 永生哨兵）就返回，take 更要把整条栈扫一遍（永生值从
    // 不入栈）。call/ret + 扫描全是浪费。快路径把这两个形态变成 5 条
    // 指令；非永生 push 也就 12 条。stats/diag/扩容落回原函数。
    if (fn == RtFn::RcTemp && in.args.size() == 1) {
        const std::string a0 = std::string(mreg_name(mreg_from_name(arg_reg_i(0))));
        emit_int_arg_copy(0, src_mop(in.args[0]));
        const std::string slow = fresh_label("tmpslow");
        const std::string done = fresh_label("tmpdone");
        line("testq " + a0 + ", " + a0);
        emit_jmp("je", done);
        line("movl -16(" + a0 + "), %eax");
        line("cmpl $0x80000000, %eax");
        emit_jmp("je", done);            // 永生：不入栈
        line("cmpl $0, pa_rc_stats_on_fast(%rip)");
        emit_jmp("jne", slow);
        line("cmpl $0, pa_diag_rc_on(%rip)");
        emit_jmp("jg", slow);            // diag>0 要记录（-1 视同 0，与运行时一致）
        line("movq " + tls_sym("temp_len") + ", %rax");
        line("cmpq " + tls_sym("temp_cap") + ", %rax");
        emit_jmp("jge", slow);           // 扩容
        line("movq " + tls_sym("temp_stack") + ", %r11");
        line("movq " + a0 + ", (%r11,%rax,8)");
        line("incq " + tls_sym("temp_len"));
        emit_jmp("jmp", done);
        label(slow);
        spill_fp_slots();
        line("call pa_rc_temp");
        reload_fp_slots();
        label(done);
        return true;
    }
    if (fn == RtFn::RcTempTake && in.args.size() == 1) {
        const std::string a0 = std::string(mreg_name(mreg_from_name(arg_reg_i(0))));
        emit_int_arg_copy(0, src_mop(in.args[0]));
        const std::string slow = fresh_label("tkslow");
        const std::string scan = fresh_label("tkscan");
        const std::string loop = fresh_label("tkloop");
        const std::string found = fresh_label("tkfound");
        const std::string done = fresh_label("tkdone");
        line("testq " + a0 + ", " + a0);
        emit_jmp("je", done);
        line("movl -16(" + a0 + "), %eax");
        line("cmpl $0x80000000, %eax");
        emit_jmp("je", done);            // 永生：从不入栈，无可取（运行时同判）
        line("cmpl $0, pa_rc_stats_on_fast(%rip)");
        emit_jmp("jne", slow);
        line("movq " + tls_sym("temp_len") + ", %rax");
        line("testq %rax, %rax");
        emit_jmp("jle", done);
        line("movq " + tls_sym("temp_stack") + ", %r11");
        line("cmpq " + a0 + ", -8(%r11,%rax,8)");
        emit_jmp("jne", scan);
        line("decq " + tls_sym("temp_len"));     // 栈顶命中
        emit_jmp("jmp", done);
        label(scan);
        line("subq $2, %rax");           // i = len-2，从后往前找
        label(loop);
        line("testq %rax, %rax");
        emit_jmp("jl", done);            // 找不到：与运行时一样静默返回
        line("cmpq " + a0 + ", (%r11,%rax,8)");
        emit_jmp("je", found);
        line("decq %rax");
        emit_jmp("jmp", loop);
        label(found);
        line("movq " + tls_sym("temp_len") + ", %rdx");
        line("decq %rdx");
        line("movq %rdx, " + tls_sym("temp_len"));
        line("movq (%r11,%rdx,8), %rdx");
        line("movq %rdx, (%r11,%rax,8)");
        emit_jmp("jmp", done);
        label(slow);
        spill_fp_slots();
        line("call pa_rc_temp_take");
        reload_fp_slots();
        label(done);
        return true;
    }
    return false;
}


}  // namespace pyadamas
