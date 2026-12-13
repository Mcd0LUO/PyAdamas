// Inline fast paths for common container operations.
#include <charconv>
#include <climits>
#include <cstdlib>
#include <string_view>
#include "backend/impl.h"

namespace pyadamas {


// PYADAMAS_ITUPLE（R23，默认开，=0 逐字节回退）：kind-0 内联元组的 marked 置
// bit32（0x40），并新增「干净内联整型元组」专用池分配快路径。释放侧命中一次
// 16 位 kind/marked 比较就整块挂回专用池（runtime/rt_core.c）；分配侧从该池
// 弹出时只重写 rc/len/元素 —— 其余载荷字段由「专用池只收干净块」不变量保证
// （runtime/rt_internal.h 的 RC_ITUPLE marked 位）。运行时 pa_tuple_new_filled
// 的 untracked 分支用同一标记。
bool itup_on() {
    static const bool on = [] {
        const char* e = std::getenv("PYADAMAS_ITUPLE");
        return !(e != nullptr && e[0] == '0' && e[1] == '\0');
    }();
    return on;
}

// kind-0 元组分配内联快路径（0.280）：池命中 + gc_need_check==0 + diag 关
// 时直接在生成代码弹池初始化，省 call/ret + 装填 + 运行时检查；否则落回
// pa_tuple_new_filled。池块 dtor/release/kind/size 恒定（0.276 不变量）。
void AsmGen::gen_tuple_inline(const Inst& in) {
        const size_t n = in.args.size();
        const bool itup = itup_on();
        std::string slow = fresh_label("tupslow");
        // 只有默认开的 ITUPLE 路径才占用新标签：=0 时必须与旧产物逐字节相同
        // （fresh_label 的编号顺序也会进 asm 文本）。
        std::string full, finish;
        if (itup) {
            full = fresh_label("tupfull");
            finish = fresh_label("tupfinish");
        }
        std::string done = fresh_label("tupdone");
        for (size_t ai = 0; ai < n; ++ai)
            emit2(MOp::kMovq, src_mop(in.args[ai]), arg_reg_i(2 + ai));
        // 注意 cmpl：gc_need_check / pa_diag_rc_on 是 4 字节 int，
        // cmpq 会连同相邻 .bss 变量一起读，高 4 字节非零时永真。
        line("cmpl $0, gc_need_check(%rip)");
        emit_jmp("jne", slow);
        line("cmpl $0, pa_diag_rc_on(%rip)");
        emit_jmp("jne", slow);
        if (itup) {
            // R23 快路径：专用池命中 → 只写 rc/len/元素。块的 size/kind/
            // marked(2|0x40)/cap/data/elem_kind/heap_bits/bits_cap 由专用池
            // 不变量保证（释放快路径只把干净块挂进来），这里不再重写。
            line("movq " + tls_sym("pa_tuple_itup_pool") + ", %rax");
            line("testq %rax, %rax");
            emit_jmp("jz", full);
            line("movq (%rax), %r10");
            line("movq %r10, " + tls_sym("pa_tuple_itup_pool"));
            line("decl " + tls_sym("pa_tuple_itup_pool_count"));
            line("movl $1, 16(%rax)");          // rc = 1
            emit_imm(MOp::kMovq, static_cast<int64_t>(n), op_mem(kRax, 32));
            for (size_t ai = 0; ai < n; ++ai) {
                const MReg areg = mreg_from_name(arg_reg_i(2 + ai));
                if (areg != kMRegNone) {
                    emit2(MOp::kMovq, areg, op_mem(kRax, 80 + 8 * ai));
                } else {
                    std::string aop = arg_reg_i(2 + ai);
                    emit2("movq", aop, "%r10");
                    emit2(MOp::kMovq, kR10, op_mem(kRax, 80 + 8 * ai));
                }
            }
            emit_jmp("jmp", finish);
            label(full);
        }
        line("movq " + tls_sym("pa_list_inline_pool") + ", %rax");
        line("testq %rax, %rax");
        emit_jmp("jz", slow);
        line("movq (%rax), %r10");
        line("movq %r10, " + tls_sym("pa_list_inline_pool"));
        line("decl " + tls_sym("pa_list_inline_pool_count"));
        // RC 头（0.695 起 32 字节）：next(+0)/prev(+8)/rc:u32(+16)/size:u32(+20)/
        // kind(+24)/marked(+25)=UNTRACKED(2)/pad(+26)/young_idx(+28)；payload 从 +32 起。
        line("movq $0, (%rax)");
        line("movq $0, 8(%rax)");
        line("movl $1, 16(%rax)");          // rc = 1
       // size 是「payload 字节数」（不含 RC 头），必须与运行时 rc_alloc_core
       // 的 alloc_size = sizeof(PyAdamasList) + PYADAMAS_LIST_INLINE_BYTES 一致：
       // 48 + 64 = 112。原先写的是 0.695 之前的块总长 176（64 字节旧头 + 112），
       // 于是 pa_rc_dec_slow 的内联元组快释放判据永远不命中 —— 内联路分配的
       // 元组每次释放都走 list_destroy+free，池也永远热不起来（下一个分配池空
       // 又落慢路径 malloc）。修成 112 后这些元组能挂回 list_inline_pool 复用。
       line("movl $112, 20(%rax)");        // size = 48 (list) + 64 (8 槽内联缓冲)
        line("movb $1, 24(%rax)");          // kind = LIST
       line(itup ? "movb $66, 25(%rax)"    // marked = UNTRACKED|ITUPLE
                 : "movb $2, 25(%rax)");   // marked = UNTRACKED
        // payload(+32..)：len/cap=8/data=h+80/elem_kind=0/
       // heap_bits=0/bits_cap=0
        emit_imm(MOp::kMovq, static_cast<int64_t>(n), op_mem(kRax, 32));
        line("movq $8, 40(%rax)");
        line("leaq 80(%rax), %r10");
        line("movq %r10, 48(%rax)");   // data = payload+16
        line("movq $0, 56(%rax)");     // elem_kind
        line("movq $0, 64(%rax)");     // heap_bits
        line("movq $0, 72(%rax)");     // bits_cap
        for (size_t ai = 0; ai < n; ++ai) {
            const MReg areg = mreg_from_name(arg_reg_i(2 + ai));
            if (areg != kMRegNone) {
                emit2(MOp::kMovq, areg, op_mem(kRax, 80 + 8 * ai));
            } else {
                std::string aop = arg_reg_i(2 + ai);
                emit2("movq", aop, "%r10");
                emit2(MOp::kMovq, kR10, op_mem(kRax, 80 + 8 * ai));
            }
        }
        // 返回值是 payload（h+32），不是 RC 头 —— 运行时
        // rc_alloc_core 返回 h+1，内联路径必须一致。漏了这
        // 步会把头指针当对象值存进槽，dec 时 p-1 落到前一个
        // 对象内部，池链被Interior指针污染（0.280 调试实录）。
        // 0.952：索引维护模式下，内联池元组必须补登记 —— 快路径不经过 rc_link，
        // 对象不在 RC 索引里，而 pa_unknown_is_heap 在索引维护时只查索引，
        // 于是这类元组进入 unknown 域会被判非堆（判等静默错值 / 运行时按对象
        // 分派的功能失效）。不维护索引的模块（编译期已知）按 0.952 的分析
        // 保证没有 unknown 值，保持原样以零开销。
        if (itup) label(finish);
        if (!disable_unknown_index_ && !index_readonly_) {
            // Win64 调用必须预留 32 字节影子空间（target_abi().shadow_space），
            // 否则被调方写参数区会砸到本帧栈槽 —— 实现在下一段代码才炸
            // （wine 跑 33_builtins 表现为 rc=5）。
            const int shadow = target_abi().shadow_space;
            if (shadow) line(pa_format("subq ${}, %rsp", shadow));
            line(pa_format("movq %rax, {}", arg_reg_i(0)));
            line("call pa_tuple_inline_finish");
            if (shadow) line(pa_format("addq ${}, %rsp", shadow));
        } else {
            line("leaq 32(%rax), %rax");
        }
        emit_jmp("jmp", done);
        label(slow);
        emit_imm(MOp::kMovq, static_cast<int64_t>(n), arg_reg_i(0));
        emit_imm(MOp::kMovq, 0, arg_reg_i(1));
        for (size_t ai = n; ai < 4; ++ai)
            emit_int_arg_imm(2 + static_cast<int>(ai), 0);
        spill_fp_slots();
        line("call pa_tuple_new_filled");
        reload_fp_slots();
        label(done);
        emit2(MOp::kMovq, kRax, dst_mop(in.dst));
        return;
}


namespace {

// R9：append 内联快路径的守卫最小化（默认开；=0 回退旧守卫序列）。
// 默认开、开关参与缓存身份（build_cache.cpp cg 列表）。
bool append_guard_min() {
    static const bool on = [] {
        const char* v = std::getenv("PYADAMAS_APPEND_GUARD");
        return !(v != nullptr && v[0] == '0' && v[1] == '\0');
    }();
    return on;
}

// PYADAMAS_APPEND_IMM（默认开；=0 逐字节回退）：append 的值是编译期整型
// 常量且能放进 imm32 时，快路径用一条 `movq $imm, m64` 直接写元素，省掉
// 「movq $imm, %rsi + movq %rsi, (data,len,8)」里的寄存器中转（每轮 1 条）。
// 慢路径（扩容/种类升级）在 call 前补装 %rsi 实参，语义不变。
bool append_imm_on() {
    static const bool on = [] {
        const char* v = std::getenv("PYADAMAS_APPEND_IMM");
        return !(v != nullptr && v[0] == '0' && v[1] == '\0');
    }();
    return on;
}

// R15：str 下标快路径的下标守卫用一次无符号比较同时挡负下标与越界（默认开；
// =0 逐字节回退到 test/js + 有符号比较的旧序列）。负索引是 pa_str_char_at 的
// 慢路径语义（从尾部数），快路径只需拒绝它：负数按无符号是极大值，一次
// jae 就够，省掉每条 2 条指令。
bool idx_str_min_on() {
    static const bool on = [] {
        const char* v = std::getenv("PYADAMAS_IDX_STR_MIN");
        return !(v != nullptr && v[0] == '0' && v[1] == '\0');
    }();
    return on;
}

// R27 PYADAMAS_STR_IDX_ASCII（默认开；=0 逐字节回退）：str 下标快路径在
// 「pub == len」检查之后不再逐字符重复检查字节 < 0x80 —— 运行期不变量是
// 「pub == len 当且仅当全 ASCII」（runtime/rt_internal.h 的 PyAdamasStr 注释），
// 字节一定 < 0x80，pa_char_tab 索引安全。省掉 cmp+jae 两条/次。
bool idx_ascii_on() {
    static const bool on = [] {
        const char* v = std::getenv("PYADAMAS_STR_IDX_ASCII");
        return !(v != nullptr && v[0] == '0' && v[1] == '\0');
    }();
    return on;
}

// R34 PYADAMAS_SB_FAST（默认开；=0 逐字节回退）：builder append 内联快路径
// 的守卫裁剪 —— 第一次容量检查（len > cap*8）被第二次（len + 1 > cap*8）
// 完全蕴含，删掉；known 分支里那条随后被 leaq 覆盖的 `movq $1, %r10` 也删掉。
// 两条序列只在「本来就会跳慢路径」的情形少走几步，语义逐位相同。
bool sb_fast_on() {
    static const bool on = [] {
        const char* v = std::getenv("PYADAMAS_SB_FAST");
        return !(v != nullptr && v[0] == '0' && v[1] == '\0');
    }();
    return on;
}

// R35 PYADAMAS_SB_PUBDELTA（默认开；=0 逐字节回退）：builder append 快路径
// 不再每字符 incq pub（bits_cap），改由慢路径累计「码点-字节差」、收尾一次
// 还原码点数（runtime/rt_list.c 的 pa_sb_append2/pa_sb_finish2，lower 侧
// lower/list_suffix.cpp 发 SbFinishP=46 与之配对）。单字节元素（ASCII 负载
// 的全部元素）差恒为 0，快路径每字符省一条 incq；多字节元素由差记账，
// 码点数逐位不变。与 lower 侧同名开关同源（同一 env，进程内各读一次）。
bool sb_pubdelta_on() {
    static const bool on = [] {
        const char* v = std::getenv("PYADAMAS_SB_PUBDELTA");
        return !(v != nullptr && v[0] == '0' && v[1] == '\0');
    }();
    return on;
}

}  // namespace

// list.append 内联快路径（0.282）：len<cap（不扩容）、heap_bits==NULL
// （无位图维护）、elem_kind!=2（kind2 空表运行时会分配位图）时，append
// 就是 data[len++]=v。RC retain 不在这条指令里 —— 生成代码在 append 前
// 单独发 pa_rc_inc（见 lower_method_containers），语义不变。
// 守卫任一不满足落回 pa_list_append 原调用（扩容/位图/定型全在那边）。
// 0.303：静态 heap 0/1 时还要求运行期 elem_kind 与它一致 —— 不一致时
// 运行时要升级种类（kind1 存标量 / kind0 存堆值），内联路径不做探针，
// 直接落回。heap 参数是编译期常量（heap_arg），按立即数比较，热路径
// （kind0+0 / kind1+1 / kind4+4）只多一条 cmp+jne。
// heap==2（unknown）不需要额外守卫：降级器对 heap2 的 append 必先调
// pa_list_prep（store_list_elem 的 lk==3 / vk==2 分支；其余 heap2 发射点
// 的目标表建表即 kind2），prep 已把 kind0/1 与新值堆性调和一致，kind2/3
// 由下面的 jae 守卫落回运行时（str_build 的 parts.append(str(...)) 全靠
// 这条快路径，恒落回会 +5.8%）。运行时 pa_list_append 的种类维护仍兜底
// 非 prep 调用方。
void AsmGen::gen_append_inline(const Inst& in) {
    // R30：str builder 形态融合的 append（RtFn::SbAppend）。builder 是降级器
    // 换成的「字节缓冲」列表（见 lower/list_suffix.cpp 与 runtime/rt_list.c 的
    // pa_sb_append）：元素是 str，但 append 只把字节写进缓冲（不再存指针、
    // join 也不再第二趟填充）。快路径（容量够 + 单字节 + 驻留元素）直接写
    // 一个字节并 len/pub 各 +1；其余落回 pa_sb_append（扩容 / 多字节 / 释放
    // 堆元素）。与 ListAppend 共用本方法入口只是为了不新增 AsmGen 方法
    // （结构预算只降不升）。
    if (static_cast<RtFn>(in.imm) == RtFn::SbAppend) {
        const MReg bl = mreg_from_name(arg_reg_i(0));
        const MReg bv = mreg_from_name(arg_reg_i(1));
        std::string sbslow = fresh_label("sbslow");
        std::string sbdone = fresh_label("sbdone");
        // 「已知单字节驻留」的 vreg：str(x%C)（C<=10）的 char_tab 结果或单字节
        // 字面量 —— 连长度/rc 检查都省掉（build_line 的形态，每字符 4 条）。
        const Inst* vd = vreg_def_inst(in.args[1]);
        bool known = false;
        if (vd != nullptr) {
            if (vd->op == IrOp::ConstStr) {
                known = char_tab_literal(vd->idx) >= 0;
            } else if (vd->op == IrOp::Convert && vd->ty &&
                       vd->ty->kind == TyKind::Str) {
                known = str_int_inline_on() && i2s_range_on() &&
                        mod_result_lt10(vd->a);
            }
        }
        emit2(MOp::kMovq, src_mop(in.args[0]), bl);
        emit2(MOp::kMovq, src_mop(in.args[1]), bv);
        // rax = 已写字节数，r11 = 字节容量（cap 是槽数，字节 = cap*8），
        // r10 = 元素字节数 / 临时。
        emit2(MOp::kMovq, op_mem(bl), kRax);
        emit2(MOp::kMovq, op_mem(bl, 8), kR11);
        emit_imm(MOp::kShlq, 3, kR11);
        if (sb_fast_on()) {
            // R34：首检 len > cap*8 被次检 len+1 > cap*8 完全蕴含（单字节元素
            // need = len+1），删掉；known 分支的 `movq $1, %r10` 被下面的 leaq
            // 覆盖，是死指令，删掉。
            if (!known) {
                // R35 SB_PUBDELTA：直接与内存比较（`cmpq $1, 8(%rsi)`），
                // 省掉先装载到 %r10 的一条 mov（%r10 下面立刻被 leaq need
                // 覆盖）；=0 时保持 R34 的 mov+cmp 序列（逐字节回退）。
                if (sb_pubdelta_on()) {
                    emit_imm(MOp::kCmpq, 1, op_mem(bv, 8));
                } else {
                    emit2(MOp::kMovq, op_mem(bv, 8), kR10);
                    emit_imm(MOp::kCmpq, 1, kR10);
                }
                emit_jmp(MOp::kJne, sbslow);       // 多字节元素 → 运行时
            }
            emit2(MOp::kLeaq, op_mem(kRax, 1), kR10);   // need = len + 1
            emit2(MOp::kCmpq, kR11, kR10);
            emit_jmp(MOp::kJg, sbslow);
        } else {
            emit2(MOp::kCmpq, kR11, kRax);
            emit_jmp(MOp::kJg, sbslow);            // len > cap → 需要扩容
            if (known) {
                emit_imm(MOp::kMovq, 1, kR10);
            } else if (sb_pubdelta_on()) {
                emit_imm(MOp::kCmpq, 1, op_mem(bv, 8));
                emit_jmp(MOp::kJne, sbslow);       // 多字节元素 → 运行时
            } else {
                emit2(MOp::kMovq, op_mem(bv, 8), kR10);
                emit_imm(MOp::kCmpq, 1, kR10);
                emit_jmp(MOp::kJne, sbslow);       // 多字节元素 → 运行时
            }
            emit2(MOp::kLeaq, op_mem(kRax, 1), kR10);   // need = len + 1
            emit2(MOp::kCmpq, kR11, kR10);
            emit_jmp(MOp::kJg, sbslow);
        }
        if (!known) {
            // 堆元素需要运行时 release 引用（append 语义是转交一个拥有引用）。
            line("cmpl $0x80000000, -16(%rsi)");
            emit_jmp(MOp::kJne, sbslow);
        }
        emit2(MOp::kMovq, op_mem(bv, 24), kR10);    // 元素数据指针
        emit2(MOp::kMovzbq, op_mem(kR10), kR10);
        emit2(MOp::kMovq, op_mem(bl, 16), kR11);    // 缓冲数据指针
        emit2(MOp::kMovb, mreg_operand(kR10b), op_mem(kR11, kRax, 1));
        emit1(MOp::kIncq, op_mem(bl));              // len += 1
        // R35 SB_PUBDELTA：单字节元素 pub 恒 +1，由收尾一次补（差记账在慢
        // 路径），快路径不再每字符 incq pub；=0 回退 R30 的逐字符累加。
        if (!sb_pubdelta_on()) emit1(MOp::kIncq, op_mem(bl, 40));  // pub += 1
        emit_jmp(MOp::kJmp, sbdone);
        label(sbslow);
        // bl/bv 在快路径开头装载后没有被写过（中间只用 rax/r10/r11），这里
        // 直接用它们装实参。**不能**重新 src_mop(in.args[1])：该 vreg 可能
        // 别名到 %rax（str(int) 的 char_tab 结果就是 %rax），快路径已把 %rax
        // 当成字节数用掉。bl/bv 恒是 arg_reg_i(0)/arg_reg_i(1)，不需再搬。
        if (in.args.size() > 2)
            emit2(MOp::kMovq, src_mop(in.args[2]), arg_reg_i(2));
        else
            emit_imm(MOp::kMovq, 0, arg_reg_i(2));
        spill_fp_slots();
        line(sb_pubdelta_on() ? "call pa_sb_append2" : "call pa_sb_append");
        reload_fp_slots();
        label(sbdone);
        return;
    }
    const MReg lr = mreg_from_name(arg_reg_i(0));
    const MReg vr = mreg_from_name(arg_reg_i(1));
    // heap 参数形态：src_mop 对常量 vreg 返回 Imm 单元。
    int64_t heap = -1;
    const MOperand& hs = src_mop(in.args[2]);
    if (hs.kind == MOperandKind::Imm) heap = hs.imm;
    std::string slow = fresh_label("appslow");
    std::string done = fresh_label("appdone");
    // 常量值：快路径直接立即数写，慢路径再补装实参寄存器。
    const MOperand vs = src_mop(in.args[1]);
    const bool v_imm = append_imm_on() && vs.kind == MOperandKind::Imm &&
                       vs.imm >= INT32_MIN && vs.imm <= INT32_MAX;
    emit2(MOp::kMovq, src_mop(in.args[0]), lr);
    if (!v_imm) emit2(MOp::kMovq, vs, vr);
    emit2(MOp::kMovq, op_mem(lr), kRax);
    emit2(MOp::kCmpq, op_mem(lr, 8), kRax);
    emit_jmp(MOp::kJge, slow);
    // R9（PYADAMAS_APPEND_GUARD，默认开；=0 逐字节回退旧守卫序列）：
    // 静态非堆值（heap 0/4）的 append 既不需要写屏障（标量/裸 double 进
    // pa_gc_write_barrier 只是集合表查不到的 no-op），也不需要维护位图
    // （heap_bits 只在 elem_kind==2 时分配，kind 0/4 恒为 NULL）—— 只要
    // kind 与静态 heap 一致就能保持种类不变，这正是内联快路径的前提。
    // 三个守卫因此缩成一条 kind 比较，append 紧凑循环每轮省 4 条指令。
    // heap==1（堆值）仍需写屏障（标记期标灰新元素），但 kind==1 的列表
    // 同样恒无位图（位图只属于 kind2），可省掉 bitmap 检查。
    const bool min_guard = append_guard_min();
    // R27 APPEND_KIND：接收者是「创建即 kind==1 且只会被 heap==1 append
    // 写」的局部 list 槽时，运行期 elem_kind 恒为 1，kind 守卫整条删掉。
    bool trusted_kind = false;
    if (append_kind_on() && heap == 1 && !in.args.empty()) {
        const Inst* recv = vreg_def_inst(in.args[0]);
        if (recv != nullptr && recv->op == IrOp::LoadSlot && recv->idx >= 0 &&
            static_cast<size_t>(recv->idx) < trusted_append_slot_.size() &&
            trusted_append_slot_[static_cast<size_t>(recv->idx)])
            trusted_kind = true;
    }
    if (min_guard && (heap == 0 || heap == 4)) {
        emit_imm(MOp::kCmpq, heap, op_mem(lr, 24));
        emit_jmp(MOp::kJne, slow);
    } else if (min_guard && heap == 1) {
        line("cmpl $0, pa_gc_incr_mark_fast(%rip)");
        emit_jmp(MOp::kJne, slow);
        if (!trusted_kind) {
            emit_imm(MOp::kCmpq, 1, op_mem(lr, 24));
            emit_jmp(MOp::kJne, slow);
        }
    } else {
        emit_imm(MOp::kCmpq, 0, op_mem(lr, 32));
        emit_jmp(MOp::kJne, slow);
        /* 0.698：增量标记期必须走写屏障（pa_list_append 里的 pa_gc_insert_barrier）。
           内联路径原先没有这道守卫 —— 默认关的实验开关下无影响，但一旦打开
           PYADAMAS_GC_INCR_MARK，标记期 append 的堆元素不会被标灰，可能被误收。
           代价是一条 cmp + 可预测分支（开关关闭时恒不跳）。 */
        line("cmpl $0, pa_gc_incr_mark_fast(%rip)");
        emit_jmp(MOp::kJne, slow);
        if (heap == 0 || heap == 1 || heap == 4) {
            // kind 必须与静态 heap 完全一致 —— 一条比较同时排除 kind2（位图）、
            // kind3（未定型）与冲突种类（0.303 种类维护）。与 0.282 守卫同指令
            // 数（只是立即数从 $2 变成 $heap），str_build 热路径零额外开销。
            // heap==4（A1，全 float 列表的 append）走同一条形态。
            emit_imm(MOp::kCmpq, heap, op_mem(lr, 24));
            emit_jmp(MOp::kJne, slow);
        } else {
            // heap==2（unknown）：kind0/1 已由紧邻的 prep 与新值堆性调和
            // （见函数头注释），kind2/3 落回运行时。
            emit_imm(MOp::kCmpq, 2, op_mem(lr, 24));
            emit_jmp(MOp::kJae, slow);
            if (heap != 2) {
                // 非常量 heap 参数（正常降级不会发生）：运行期比较。
                emit2(MOp::kMovq, src_mop(in.args[2]), kR10);
                emit2(MOp::kCmpq, op_mem(lr, 24), kR10);
                emit_jmp(MOp::kJne, slow);
            }
        }
    }
    emit2(MOp::kMovq, op_mem(lr, 16), kR10);
    if (v_imm)
        emit2(MOp::kMovq, op_imm(vs.imm), op_mem(kR10, kRax, 8));
    else
        emit2(MOp::kMovq, vr, op_mem(kR10, kRax, 8));
    emit1(MOp::kIncq, op_mem(lr));
    emit_jmp(MOp::kJmp, done);
    label(slow);
    if (v_imm) emit2(MOp::kMovq, op_imm(vs.imm), vr);
    emit_arg(2, false, 2, src_mop(in.args[2]));
    spill_fp_slots();
    line("call pa_list_append");
    reload_fp_slots();
    label(done);
}

// str 下标 ASCII 快路径（0.287，gen_index_load 的 Str 分支）：
// 0<=i<pub 且 pub==len（全 ASCII）且字节<0x80 → 查 pa_char_tab 驻留表；
// 负索引/越界/非 ASCII 落回 pa_str_char_at（语义不变）。
void AsmGen::gen_str_index_inline(const Inst& in) {
        const MReg sr = mreg_from_name(arg_reg_i(0));
        const MReg ir = mreg_from_name(arg_reg_i(1));
        std::string slow = fresh_label("idxstrslow");
        std::string done = fresh_label("idxstrdone");
        emit2(MOp::kMovq, src_mop(in.a), sr);
        emit2(MOp::kMovq, src_mop(in.b), ir);
        if (idx_str_min_on()) {
            // 一次无符号比较同时挡负下标与越界（负数按无符号是极大值）。
            emit2(MOp::kMovq, op_mem(sr), kRax);
            emit2(MOp::kCmpq, kRax, ir);
        } else {
            emit2(MOp::kTestq, ir, ir);
            emit_jmp(MOp::kJs, slow);
            emit2(MOp::kMovq, op_mem(sr), kRax);
            emit2(MOp::kCmpq, kRax, ir);
        }
        emit_jmp(MOp::kJae, slow);
        emit2(MOp::kCmpq, op_mem(sr, 8), kRax);
        emit_jmp(MOp::kJne, slow);
        emit2(MOp::kMovq, op_mem(sr, 24), kR10);
        emit2(MOp::kMovzbq, op_mem(kR10, ir), kRax);
        if (!idx_ascii_on()) {
            line("cmpq $0x80, %rax");
            emit_jmp("jae", slow);
        }
        line("leaq pa_char_tab(%rip), %r10");
        line("movq (%r10,%rax,8), %rax");
        emit_jmp("jmp", done);
        label(slow);
        spill_fp_slots();
        line("call pa_str_char_at");
        reload_fp_slots();
        label(done);
        emit2(MOp::kMovq, kRax, dst_mop(in.dst));
        return;
}

// ── PYADAMAS_INLINE_LIST（R2 容器访问内联，默认关）────────────────────
//
// 0.952 的降级器已经把绝大多数下标降成 IndexLoad / IndexStore，codegen 对它们
// 有「无符号比较挡越界 + 静态类型载荷」的快路径（backend/call.cpp 的
// gen_index_load、backend/index.cpp 的 gen_index_store）。仍走 call.rt 的只剩
// 少数特化路径：time.struct_time 的字段/下标读（lower/expr_container.cpp、
// lower/expr_assign.cpp → RtFn::ListGet）、os.stat_result 的字段读（同样
// ListGet）与 datetime.replace 的字段表写（lower/method/method_native.cpp →
// RtFn::ListSet）。
//
// 本开关把这两条 call.rt 也内联成「边界检查 + 静态类型载荷读写」：
//   - 接收者只认**运行期布局是 PyAdamasList** 的静态类型（list/tuple/
//     struct_time/stat_result），其它一概不碰；
//   - ListGet：一次无符号比较同时挡负下标与越界（负数按无符号是极大值），
//     命中直接读 data[i]，静态类型是 float 时按 double 落位（不经过 GPR 往返）；
//   - ListSet：只内联「静态非堆标量值 + heap 实参为立即数 0」形态，且运行期
//     elem_kind == 0 才写（kind0 元素必是标量，旧值释放是空操作）；kind1/2/3/4
//     一律落回运行时（位图/种类升级/RC 维护都在那边）；
//   - 慢路径原样调用 pa_list_get / pa_list_set：负下标归一化、越界 IndexError、
//     种类维护语义与基线逐位一致。
//
// 默认关：门控关时 gen_list_rt_inline 第一步返回 false，call.rt 序列逐字节与
// 基线相同。开关参与缓存身份（src/driver/build_cache.cpp 的 cg 列表），
// A/B 切换不会误命中模块缓存。
bool AsmGen::inline_list_enabled() {
    static const bool on = [] {
        const char* e = std::getenv("PYADAMAS_INLINE_LIST");
        return e != nullptr && e[0] != '\0' && std::string_view(e) != "0";
    }();
    return on;
}

bool AsmGen::gen_list_rt_inline(const Inst& in, RtFn fn) {
    if (!inline_list_enabled() || opt_ < 1) return false;
    if (fn != RtFn::ListGet && fn != RtFn::ListSet) return false;
    if (in.args.empty()) return false;
    // 接收者静态类型必须能证明运行期是 PyAdamasList（+0 len / +16 data /
    // +24 elem_kind）。str/bytes/dict/unknown 及 Optional 一律不碰。
    TypePtr ot = ty_of(in.args[0]);
    const bool list_layout =
        ot && (ot->kind == TyKind::List || ot->kind == TyKind::Tuple ||
               ot->kind == TyKind::StructTime || ot->kind == TyKind::StatResult);
    if (!list_layout || vreg_tagged(in.args[0])) return false;
    const MReg r0 = mreg_from_name(arg_reg_i(0));
    const MReg r1 = mreg_from_name(arg_reg_i(1));
    const MReg sp = mreg_from_name(target_abi().scratch_ptr);
    if (fn == RtFn::ListGet) {
        // (list*, i64) -> i64。越界/负下标由 pa_list_get 归一化并抛 IndexError。
        if (in.args.size() != 2) return false;
        const bool use_dst = !dst_unused(in);
        TypePtr rt = use_dst ? ty_of(in.dst) : nullptr;
        if (use_dst && (!rt || rt->kind == TyKind::Unknown)) return false;
        if (use_dst && vreg_tagged(in.dst)) return false;
        const std::string slow = fresh_label("ligslow");
        const std::string done = fresh_label("ligdone");
        emit2(MOp::kMovq, src_mop(in.args[0]), r0);
        emit2(MOp::kMovq, src_mop(in.args[1]), r1);
        emit2(MOp::kMovq, op_mem(r0, 0), sp);
        // 一次无符号比较同时挡负下标与越界：负数按无符号是极大值。
        emit2(MOp::kCmpq, sp, r1);
        emit_jmp(MOp::kJae, slow);
        emit2(MOp::kMovq, op_mem(r0, 16), sp);
        if (use_dst) {
            if (rt->kind == TyKind::Float) {
                emit2(MOp::kMovsd, op_mem(sp, r1, 8), kXmm0);
                move_fp(dst_mop(in.dst), mreg_operand(kXmm0));
            } else {
                emit2(MOp::kMovq, op_mem(sp, r1, 8), kRax);
                move_to(dst_mop(in.dst), mreg_operand(kRax));
            }
        }
        emit_jmp(MOp::kJmp, done);
        label(slow);
        // 冷路：实参已在 arg 寄存器里（r0/r1 未被改），补浮点槽落盘即可。
        spill_fp_slots();
        line("call pa_list_get");
        reload_fp_slots();
        if (use_dst) {
            if (rt->kind == TyKind::Float) {
                emit2(MOp::kMovq, kRax, kXmm0);
                move_fp(dst_mop(in.dst), mreg_operand(kXmm0));
            } else {
                move_to(dst_mop(in.dst), mreg_operand(kRax));
            }
        }
        label(done);
        return true;
    }
    // ListSet：只内联「静态非堆标量值 + heap 立即数 0」形态。运行时
    // pa_list_set 在那形态下只剩：边界归一化/检查、data[i]=v、按写入前 kind
    // 释放旧值（kind0 元素必是标量 → 空操作）。kind0 以外全部落回运行时。
    if (in.args.size() != 4) return false;
    const MOperand& hs = src_mop(in.args[3]);
    if (hs.kind != MOperandKind::Imm || hs.imm != 0) return false;
    TypePtr vt = ty_of(in.args[2]);
    if (!vt || vt->kind == TyKind::Unknown || ir_is_float(vt) || ir_is_heap(vt))
        return false;
    if (vreg_tagged(in.args[2])) return false;
    const std::string slow = fresh_label("lisslow");
    const std::string done = fresh_label("lisdone");
    emit2(MOp::kMovq, src_mop(in.args[0]), r0);
    emit2(MOp::kMovq, src_mop(in.args[1]), r1);
    emit2(MOp::kMovq, op_mem(r0, 0), sp);
    emit2(MOp::kCmpq, sp, r1);
    emit_jmp(MOp::kJae, slow);
    emit_imm(MOp::kCmpq, 0, op_mem(r0, 24));
    emit_jmp(MOp::kJne, slow);
    emit2(MOp::kMovq, op_mem(r0, 16), sp);
    emit2(MOp::kMovq, src_mop(in.args[2]), kRax);
    emit2(MOp::kMovq, kRax, op_mem(sp, r1, 8));
    emit_jmp(MOp::kJmp, done);
    label(slow);
    // 冷路：重装第 3/4 个实参（scratch_ptr 在 SysV 上就是第 3 个实参寄存器）。
    emit2(MOp::kMovq, src_mop(in.args[2]), arg_reg_i(2));
    emit_imm(MOp::kMovq, 0, arg_reg_i(3));
    spill_fp_slots();
    line("call pa_list_set");
    reload_fp_slots();
    label(done);
    return true;
}


// ── PYADAMAS_ORD_INDEX（默认开；=0 逐字节回退旧序列）────────────────
//
// `ord(s[i])` 融合。两条 IR 指令（IndexLoad(str) + CallRt pa_ord）：
//   * 现状：内联下标快路径查 pa_char_tab 得到「1 码点 str」指针，紧接着
//     `call pa_ord` 又把那个 str 解码回码点 —— 两次调用 + 查表往返，
//     每个字符约 50 条指令（fasta 的 4 万次 hash 循环里占 2/3）。
//   * 融合：ASCII 快路径直接返回字节值（码点 == 字节），省掉 char_tab
//     查表与 pa_ord/str_cp_at 两次调用；负下标/越界/非 ASCII 走慢路径，
//     仍按原顺序调 pa_str_char_at + pa_ord，语义逐条不变（越界 IndexError
//     的抛出点、非 ASCII 码点解码、str 驻留都交给运行时原函数）。
//
// 触发条件（全部是 IR 结构，无程序/名字特判）：IndexLoad 的静态基址类型
// 是 str、结果 vreg 在函数内单次使用且不跨块、唯一使用者是紧邻的
// CallRt pa_ord 且实参就是它。FP 提升槽存在时保守关（调用点的浮点
// spill 掩码按指令位置算，跨两条合并会错位）。
namespace {

bool ord_index_fuse_on() {
    static const bool on = [] {
        const char* v = std::getenv("PYADAMAS_ORD_INDEX");
        return !(v != nullptr && v[0] == '0' && v[1] == '\0');
    }();
    return on;
}

}  // namespace

bool AsmGen::try_fuse_ord_index(const Block& b, size_t pos) {
    if (!ord_index_fuse_on() || opt_ < 2) return false;
    if (pos + 1 >= b.insts.size()) return false;
    const Inst& in = b.insts[pos];
    if (in.op != IrOp::IndexLoad || in.dst == kNoReg) return false;
    TypePtr ot = ty_of(in.a);
    if (!ot || ot->kind != TyKind::Str) return false;
    if (!ra_.fp_promoted_slots.empty()) return false;
    if (static_cast<size_t>(in.dst) >= use_count_.size()) return false;
    if (use_count_[static_cast<size_t>(in.dst)] != 1 ||
        cross_block_[static_cast<size_t>(in.dst)])
        return false;
    const Inst& call = b.insts[pos + 1];
    if (call.op != IrOp::CallRt || call.dst == kNoReg) return false;
    if (static_cast<RtFn>(call.imm) != RtFn::Ord) return false;
    if (call.args.size() != 1 || call.args[0] != in.dst) return false;
    const MReg sr = mreg_from_name(arg_reg_i(0));
    const MReg ir = mreg_from_name(arg_reg_i(1));
    const std::string slow = fresh_label("idxordslow");
    const std::string done = fresh_label("idxorddone");
    set_loc(in.line, in.debug_origin);
    comment_inst(in);
    comment("ord(str[i]) -> fused char load");
    emit2(MOp::kMovq, src_mop(in.a), sr);
    emit2(MOp::kMovq, src_mop(in.b), ir);
    // 一次无符号比较同时挡负下标与越界（与 gen_str_index_inline 同口径）。
    emit2(MOp::kMovq, op_mem(sr), kRax);        // len
    emit2(MOp::kCmpq, kRax, ir);
    emit_jmp(MOp::kJae, slow);
    emit2(MOp::kCmpq, op_mem(sr, 8), kRax);     // pub == len（全 ASCII）
    emit_jmp(MOp::kJne, slow);
    emit2(MOp::kMovq, op_mem(sr, 24), kR10);    // data
    emit2(MOp::kMovzbq, op_mem(kR10, ir), kRax);
    if (!idx_ascii_on()) {
        line("cmpq $0x80, %rax");
        emit_jmp(MOp::kJae, slow);
    }
    emit_jmp(MOp::kJmp, done);
    label(slow);
    // 语义等价的原序列：s[i]（含负下标/越界/非 ASCII）→ ord(...)。
    spill_fp_slots();
    line("call pa_str_char_at");
    reload_fp_slots();
    emit2(MOp::kMovq, kRax, mreg_from_name(arg_reg_i(0)));
    spill_fp_slots();
    line("call pa_ord");
    reload_fp_slots();
    label(done);
    move_to(dst_mop(call.dst), mreg_operand(kRax));
    return true;
}

}  // namespace pyadamas
