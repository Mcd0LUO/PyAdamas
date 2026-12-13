// backend/fuse.cpp —— 代码生成的指令融合判据（纯 IR 结构）
//
// can_fuse / can_fuse_global / can_fuse_fp_temp / can_fuse_branch：相邻指令融合的准入判据；
// can_fuse_bin_cmp_branch / can_fuse_int_bin_temp：整数结果留在 %rax 的相邻融合。
// 判据全部只看 IR 结构（相邻指令、单次使用、不跨块、类型类别），不含任何程序/名字/常量特判。
// 从 backend/block.cpp 拆出（该文件超 1200 行硬限），行为零变化。
#include <charconv>
#include <cstdlib>
#include <algorithm>
#include "backend/impl.h"
#include "backend/div.h"
#include "common/pa_format.h"

namespace pyadamas {

// R27 PYADAMAS_SLOT_FWD（默认开；=0 逐字节回退）：GC 扫描栈槽的
// 「取值指令 → store.slot」直写 + store.slot → 紧邻 load.slot 的寄存器转发。
bool AsmGen::slot_fwd_on() {
    static const bool on = [] {
        const char* v = std::getenv("PYADAMAS_SLOT_FWD");
        return !(v != nullptr && v[0] == '0' && v[1] == '\0');
    }();
    return on;
}

// R27 PYADAMAS_I2S_RANGE（默认开；=0 逐字节回退）：str(x % C) 的个位数
// 范围检查可以整段删掉（C 是正的编译期常量且 <= 10 时 x%C 恒在 [0,10)）。
bool AsmGen::i2s_range_on() {
    static const bool on = [] {
        const char* v = std::getenv("PYADAMAS_I2S_RANGE");
        return !(v != nullptr && v[0] == '0' && v[1] == '\0');
    }();
    return on;
}

// R27 PYADAMAS_APPEND_KIND（默认开；=0 逐字节回退）：局部 list 槽创建即
// elem_kind==1、且全函数只被 heap==1 的 append 写时，append 内联的 kind
// 守卫恒真，整条删掉（判据见 compute_trusted_append_slots）。
bool AsmGen::append_kind_on() {
    static const bool on = [] {
        const char* v = std::getenv("PYADAMAS_APPEND_KIND");
        return !(v != nullptr && v[0] == '0' && v[1] == '\0');
    }();
    return on;
}

// 这个 vreg 是不是「x % C」的结果，且 C 是 1..10 的编译期正常量？
// Python 的 % 结果与除数同号（backend/div.h 的 kDivModeMod），C > 0 时
// 结果恒在 [0, C) ⊂ [0, 10)，所以 str(int) 的 0..9 范围检查永远通过。
// 判据纯 IR 结构：定义点唯一、Bin::Mod、除数定义点是 1..10 的 ConstInt。
bool AsmGen::mod_result_lt10(VReg v) const {
    if (v == kNoReg || static_cast<size_t>(v) >= vreg_def_.size()) return false;
    if (vreg_def_dup_[static_cast<size_t>(v)]) return false;
    const Inst* d = vreg_def_[static_cast<size_t>(v)];
    if (d == nullptr || d->op != IrOp::Bin || d->bop != BinKind::Mod) return false;
    if (!d->ty || d->ty->kind != TyKind::Int) return false;
    const VReg cv = d->b;
    if (cv == kNoReg || static_cast<size_t>(cv) >= vreg_def_.size()) return false;
    if (vreg_def_dup_[static_cast<size_t>(cv)]) return false;
    const Inst* c = vreg_def_[static_cast<size_t>(cv)];
    if (c == nullptr || c->op != IrOp::ConstInt) return false;
    return c->imm >= 1 && c->imm <= 10;
}

bool AsmGen::can_fuse(const Inst& in, const Inst& nx) const {
        if (in.dst == kNoReg) return false;
        if (in.op == IrOp::StoreSlot || in.op == IrOp::StoreGlobal) return false;
        if (nx.op != IrOp::StoreSlot || nx.a != in.dst) return false;
        // P3：unknown 结果不融合 —— 融合绕过 StoreSlot 的 tag 搬运。
        if (tag_.tags_enabled && is_unk_ty(ty_of(in.dst))) return false;
        // **GC 要扫描的槽不能融合。**
        //
        // 融合会把 `store.slot s` 的目标替换成 dst_loc_（某个 vreg 寄存器或
        // 临时槽），**栈槽 smem(s) 从此不再被写**。而帧记录登记的是
        // smem(s) —— GC 和异常展开都从那里读值。结果是：
        //   * GC 读到序言清零留下的 0 → 不标记 → 对象被回收；
        //   * 之后从已释放对象取元素得到垃圾指针，当场 SEGV。
        //
        // ASan 实测（x_min.py）：s1（u，200 元素列表）的 store 被融合成
        // `movq 224(%rsp), %r12`，48(%rsp) 自序言清零后再没写过；major GC
        // 回收 u 后 `index.get` 取出 -26，传给 pa_rc_temp 崩溃。
        bool gc_slot_fwd = false;
        if (nx.idx >= 0 && nx.idx < static_cast<int>(gc_scan_slot_.size()) &&
            gc_scan_slot_[static_cast<size_t>(nx.idx)]) {
            // R27 SLOT_FWD：GC 扫描槽不能提升到寄存器（帧记录按栈槽地址读
            // 值），但「生产者直接写栈槽内存」不改变这个前提 —— dst_loc_ 就是
            // 栈槽本身，GC/异常展开照常读到新值。只放行确定以
            // move_to(dst_mop, %rax) 收尾的 str 下标取值（call.cpp
            // gen_str_index_inline 的慢/快路径都这样落位），其它生产者保守拒绝。
            if (!slot_fwd_on() || opt_ < 2) return false;
            if (nx.idx < 0 || nx.idx >= static_cast<int>(ra_.slot_reg.size()) ||
                !ra_.slot_reg[static_cast<size_t>(nx.idx)].empty())
                return false;
            if (in.op != IrOp::IndexLoad) return false;
            TypePtr bt = ty_of(in.a);
            if (!bt || bt->kind != TyKind::Str) return false;
            if (!in.ty || ir_is_float(in.ty) || is_unk_ty(in.ty)) return false;
            if (tag_.tags_enabled) return false;
            gc_slot_fwd = true;
        }
        if (nx.idx < 0 || nx.idx >= static_cast<int>(ra_.slot_reg.size())) return false;
        // 值与目标槽的寄存器类不同（典型：入口把 const.int 0 写进提升到
        // xmm 的 float 槽）时不能融合：融合会绕过 store_slot_checked 对
        // 「xmm 槽 + 立即数」的 %rax 中转，直接发出非法的
        // `movq $imm, %xmmN`（实测 `def f(): for y in [1.5, 2.5]: pass`
        // 的入口零初始化，as 报 operand type mismatch）。留给普通
        // StoreSlot 走 store_slot_checked。
        if (f_ && nx.idx < static_cast<int>(f_->slot_ty.size()) &&
            ir_is_float(ty_of(in.dst)) != ir_is_float(f_->slot_ty[static_cast<size_t>(nx.idx)]))
            return false;
        // O0 只融合到提升过的寄存器；O1 起允许直接写变量栈槽。
        if (!gc_slot_fwd && opt_ < 1 && ra_.slot_reg[nx.idx].empty()) return false;
        if (in.dst >= use_count_.size()) return false;
        // 只有「定义后在本块里正好被用一次」才能就地写变量槽。
        // 用两次就不行了：第二次读到的会是新值。
        return use_count_[in.dst] == 1 && !cross_block_[in.dst];
    }

// 0.289：Bin(int) + StoreGlobal 融合。obj_dispatch 的 total += s.area()
// 每轮把 add 结果写进 vreg 栈槽再读回来写全局（mov %rax,0xf8 +
// mov 0xf8,%rax 的 STLF 往返，64M 轮）。结果只被这条 store 用时，
// 让 bin 直接留在 %rax，紧跟一条 movq %rax, global 即可。
// StoreGlobal 是纯 store（RC 由降低器单独发 inc/dec），无 GC 帧扫描
// 问题（全局根本身就是那个符号），任意类型安全；这里只接整数 Bin。
bool AsmGen::can_fuse_global(const Inst& in, const Inst& nx) const {
        if (opt_ < 1) return false;
        if (in.dst == kNoReg || in.op != IrOp::Bin) return false;
        if (ir_is_float(in.ty)) return false;
        switch (in.bop) {
            case BinKind::Add:
            case BinKind::Sub:
            case BinKind::Mul:
            case BinKind::BitAnd:
            case BinKind::BitOr:
            case BinKind::BitXor:
            case BinKind::Shl:
            case BinKind::Shr:
                break;
            default:
                return false;
        }
        if (nx.op != IrOp::StoreGlobal || nx.a != in.dst) return false;
        // P3：unknown 全局不融合 —— 融合绕过 StoreGlobal 的 tag 搬运。
        if (tag_.tags_enabled && nx.idx >= 0 &&
            nx.idx < static_cast<int>(m_->globals.size()) &&
            is_unk_ty(m_->globals[static_cast<size_t>(nx.idx)].ty))
            return false;
        if (in.dst >= use_count_.size()) return false;
        return use_count_[in.dst] == 1 && !cross_block_[in.dst];
    }

bool AsmGen::can_fuse_fp_temp(const Inst& in, const Inst& nx) const {
        if (opt_ < 1) return false;
        auto simple_bin = [](const Inst& x) {
            if (x.op != IrOp::Bin || !ir_is_float(x.ty)) return false;
            return x.bop == BinKind::Add || x.bop == BinKind::Sub ||
                   x.bop == BinKind::Mul || x.bop == BinKind::Div;
        };
        if (!simple_bin(in) || !simple_bin(nx)) return false;
        if (in.dst == kNoReg || (nx.a != in.dst && nx.b != in.dst)) return false;
        if (in.dst >= use_count_.size()) return false;
        return use_count_[in.dst] == 1 && !cross_block_[in.dst];
    }

bool AsmGen::can_fuse_branch(const Inst& in, const Inst& nx) const {
        if (in.op != IrOp::Cmp || nx.op != IrOp::Branch) return false;
        if (in.dst == kNoReg || nx.a != in.dst) return false;
        if (!single_use_in_block(in.dst)) return false;
        // str/bytes 走内容比较（pa_str_eq 慢路径），融合成指针 cmpq 会静默判不等
        // （zipfile magic 校验，基线 0.327 已存在）；浮点交给 gen_cmp_branch_fp（ja/jae 归 NaN 假分支，== 补 jp）。
        TypePtr t = ty_of(in.a);
        if (t && (t->kind == TyKind::Str || t->kind == TyKind::Bytes)) {
            // R15（PYADAMAS_CMP_STRCONST）：一侧是编译期 str 字面量（<=8 字节）
            // 且是 Eq/Ne 时，内容相等性可以展开成「长度立即数 + 逐字节立即数
            // + 条件跳转」，由 gen_cmp_strconst_branch 发射。**顺序比较
            // （< <= > >=）不放行**：内容顺序不是指针顺序，融合成 cmpq 会静默
            // 错值（这里曾把 `s[i] >= "0"` 放进相等特化，decimal 解析直接坏）。
            if (in.cop != CmpKind::Eq && in.cop != CmpKind::Ne) return false;
            VReg x = kNoReg;
            VReg c = kNoReg;
            return cmp_strconst_operand(in, &x, &c) != nullptr;
        }
        return true;
    }

// 比较结果只用来做分支时，直接发条件跳转：  `setl` + `movzbq` +
    // 一次内存往返 + `cmpq $0` 全部省掉。循环条件走的就是这条路。
void AsmGen::gen_cmp_branch(const Inst& in, const Inst& br) {
        if (ir_is_float(ty_of(in.a))) {
            gen_cmp_branch_fp(in, br);
            return;
        }
        {
            TypePtr bt = ty_of(in.a);
            if (bt && (bt->kind == TyKind::Str || bt->kind == TyKind::Bytes)) {
                if (in.cop == CmpKind::Eq || in.cop == CmpKind::Ne) {
                    // can_fuse_branch 只在「一侧是编译期 str 字面量且 Eq/Ne」
                    // 时放行 str；这里不会落到普通路径（那是指针比较，内容
                    // 比较会静默错值）。
                    gen_cmp_strconst_branch(in, br);
                    return;
                }
                // 顺序比较兜底：can_fuse_branch 不放行，正常到不了这里。
                // 用 pa_str_cmp 三路比较 + setcc，绝不发指针比较。
                comment(pa_format("{} -> {} (str order)", in.text(), br.text()));
                emit2(MOp::kMovq, src_mop(in.a), arg_reg_i(0));
                emit2(MOp::kMovq, src_mop(in.b), arg_reg_i(1));
                spill_fp_slots();
                line("call pa_str_cmp");
                reload_fp_slots();
                line("cmpq $0, %rax");
                switch (in.cop) {
                    case CmpKind::Lt: line("setl %al"); break;
                    case CmpKind::Le: line("setle %al"); break;
                    case CmpKind::Gt: line("setg %al"); break;
                    default: line("setge %al"); break;
                }
                emit2(MOp::kMovzbq, kAl, kRax);
                line("testq %rax, %rax");
                emit_jmp(MOp::kJne, block_label(br.target));
                emit_jmp(MOp::kJmp, block_label(br.target2));
                return;
            }
        }
        comment(pa_format("{} -> {}", in.text(), br.text()));
        const MOperand& sa = src_mop(in.a);
        const MOperand& sb = src_mop(in.b);
        bool sa_mem = is_mem_mop(sa);
        bool sb_mem = is_mem_mop(sb);
        if (sa_mem && sb_mem) {
            emit2(MOp::kMovq, sa, kRax);
            emit2(MOp::kCmpq, sb, kRax);
        } else if (sa_mem || sa.kind == MOperandKind::Reg) {
            emit2(MOp::kCmpq, sb, sa);
        } else {
            emit2(MOp::kMovq, sa, kRax);
            emit2(MOp::kCmpq, sb, kRax);
        }
        MOp jcc = MOp::kJe;
        MOp inv = MOp::kJne;
        // 无符号 64 位（P1 定宽 u64）用 ja/jb 族。宽度 < 64 的无符号槽内
        // 值恒非负，jl/jg 与 jb/ja 结论相同（见 norm_int_rax 的不变量）。
        const bool uns = ty_of(in.a) && ty_of(in.a)->kind == TyKind::U64;
        switch (in.cop) {
            case CmpKind::Lt:
                jcc = uns ? MOp::kJb : MOp::kJl;
                inv = uns ? MOp::kJae : MOp::kJge;
                break;
            case CmpKind::Le:
                jcc = uns ? MOp::kJbe : MOp::kJle;
                inv = uns ? MOp::kJa : MOp::kJg;
                break;
            case CmpKind::Gt:
                jcc = uns ? MOp::kJa : MOp::kJg;
                inv = uns ? MOp::kJbe : MOp::kJle;
                break;
            case CmpKind::Ge:
                jcc = uns ? MOp::kJae : MOp::kJge;
                inv = uns ? MOp::kJb : MOp::kJl;
                break;
            case CmpKind::Eq: jcc = MOp::kJe; inv = MOp::kJne; break;
            case CmpKind::Ne: jcc = MOp::kJne; inv = MOp::kJe; break;
        }
        // O2：一边就是下一个块时，用反向条件跳走另一边，省掉无条件跳。
        if (opt_ >= 2 && layout_next_is(br.target)) {
            emit_jmp(inv, block_label(br.target2));
        } else if (opt_ >= 2 && layout_next_is(br.target2)) {
            emit_jmp(jcc, block_label(br.target));
        } else {
            emit_jmp(jcc, block_label(br.target));
            emit_jmp(MOp::kJmp, block_label(br.target2));
        }
    }

void AsmGen::gen_cmp_branch_fp(const Inst& in, const Inst& br) {
        comment(pa_format("{} -> {}", in.text(), br.text()));
        const MOperand* sa = &src_mop(in.a);
        const MOperand* sb = &src_mop(in.b);
        MOp jcc = MOp::kJe;
        MOp inv = MOp::kJne;
        bool ordered = true;  // 无序（NaN）时 Python 的比较结果为假
        bool swap = false;
        // 四种有序比较换个操作数顺序就能把 NaN 归到「不满足」那一侧：
        // ucomisd 对无序置 CF=1，ja/jae 都不会跳，正好落到假分支，于是
        // 不用再补一条 jp（内层循环里省一条分支）。
        switch (in.cop) {
            case CmpKind::Lt: swap = true; jcc = MOp::kJa; inv = MOp::kJbe; ordered = false; break;
            case CmpKind::Le: swap = true; jcc = MOp::kJae; inv = MOp::kJb; ordered = false; break;
            case CmpKind::Gt: jcc = MOp::kJa; inv = MOp::kJbe; ordered = false; break;
            case CmpKind::Ge: jcc = MOp::kJae; inv = MOp::kJb; ordered = false; break;
            case CmpKind::Eq: jcc = MOp::kJe; inv = MOp::kJne; break;
            case CmpKind::Ne: jcc = MOp::kJne; inv = MOp::kJe; ordered = false; break;  // NaN 由下面的特例先跳真分支
        }
        if (swap) std::swap(sa, sb);
        // ucomisd 的第二个操作数是 xmm；左操作数不在 xmm 里就先搬进 %xmm0。
        if (sa->kind == MOperandKind::Reg && sa->reg >= kXmm0 && sa->reg <= kXmm15) {
            emit2(MOp::kUcomisd, *sb, *sa);
        } else {
            emit2(MOp::kMovsd, *sa, kXmm0);
            emit2(MOp::kUcomisd, *sb, kXmm0);
        }
        // NaN 时 PF=1：!= 的结果应为真，不能直接 je。单独把无序跳到真分支，
        // 再按 ZF 分真/假；其它比较的 jp 在下面按 ordered 处理。
        if (in.cop == CmpKind::Ne) {
            if (opt_ >= 2 && layout_next_is(br.target)) {
                // 真块就是下一块：NaN 和不等都落到 fallthrough，相等跳假。
                emit_jmp(MOp::kJp, block_label(br.target));
                emit_jmp(MOp::kJe, block_label(br.target2));
            } else if (opt_ >= 2 && layout_next_is(br.target2)) {
                // 假块就是下一块：NaN 和不等跳真，相等 fallthrough 到假。
                emit_jmp(MOp::kJp, block_label(br.target));
                emit_jmp(MOp::kJne, block_label(br.target));
            } else {
                emit_jmp(MOp::kJp, block_label(br.target));
                emit_jmp(MOp::kJne, block_label(br.target));
                emit_jmp(MOp::kJmp, block_label(br.target2));
            }
            return;
        }
        // 有序比较的 ja/jae 本身已排除无序，ordered=false 时不需要 jp。
        // 之后的落点选择与整型版本一致，利用「目标块就是下一块」省掉无条件跳。
        if (opt_ >= 2 && layout_next_is(br.target)) {
            if (ordered) emit_jmp(MOp::kJp, block_label(br.target2));
            emit_jmp(inv, block_label(br.target2));
        } else if (opt_ >= 2 && layout_next_is(br.target2)) {
            if (ordered) emit_jmp(MOp::kJp, block_label(br.target2));
            emit_jmp(jcc, block_label(br.target));
        } else {
            if (ordered) emit_jmp(MOp::kJp, block_label(br.target2));
            emit_jmp(jcc, block_label(br.target));
            emit_jmp(MOp::kJmp, block_label(br.target2));
        }
    }

// 保留原 IR 和活跃性。只融合相邻的「读旧全局、发布、释放、再读」，
// 中间至多跨过一个不同全局的整数读，且它不能覆盖融合的结果位置。
bool AsmGen::try_forward_global_across_rc(const Block& b, size_t at, size_t& load_pos,
                                         bool& forward_to_receiver) {
    if (opt_ < 2 || gen_ || at < 2 || at + 1 >= b.insts.size()) return false;
    const auto& old = b.insts[at - 2];
    const auto& store = b.insts[at - 1];
    const auto& dec = b.insts[at];
    if (old.op != IrOp::LoadGlobal || store.op != IrOp::StoreGlobal || old.idx != store.idx ||
        dec.op != IrOp::CallRt || dec.imm != static_cast<int64_t>(RtFn::RcDec) ||
        dec.dst != kNoReg || dec.args.size() != 1 || dec.args[0] != old.dst ||
        !ir_is_heap(old.ty) || old.dst == kNoReg || store.a == kNoReg || store.a == old.dst)
        return false;
    const auto& next = b.insts[at + 1];
    // 不能跨越 EH 标记、其他释放、写入或可能重入的操作。
    // 中间可以夹一条标量读：全局（别的全局）或帧槽（入口模块私有标量
    // 全局提升后，同一累加形态里的定值是 load.slot）。两者都是纯读，
    // 读不到也改不了 store 的全局。
    const bool across_scalar =
        (next.op == IrOp::LoadGlobal && next.idx != store.idx &&
         next.ty && next.ty->kind == TyKind::Int) ||
        (next.op == IrOp::LoadSlot && next.ty && next.ty->kind == TyKind::Int);
    const size_t pos = at + 1 + across_scalar;
    if (pos + 1 >= b.insts.size()) return false; // 原块末的 spill 不能跳过。
    const auto& load = b.insts[pos];
    if (load.op != IrOp::LoadGlobal || load.idx != store.idx ||
        !single_use_in_block(load.dst) || !ir_is_heap(load.ty) ||
        !type_eq(ty_of(store.a), load.ty)) return false;
    const auto& use = b.insts[pos + 1];
    const bool receiver = use.op == IrOp::VCall && use.a == load.dst && use.args.empty();
    const bool gen_next = use.op == IrOp::CallRt &&
                          use.imm == static_cast<int64_t>(RtFn::GenNext) &&
                          use.args.size() == 1 && use.args[0] == load.dst;
    if (!receiver && (!gen_next || across_scalar)) return false;

    // 从已发布值的栈位置读，只在没有运行时调用的那一支使用；慢路
    // 可能释放该对象，返回后不得再读 src，必须按当前全局内容写回。
    const auto src = src_op(store.a);
    if (!is_mem_operand(src) || src != mem(store.a) || alias_.contains(store.a)) return false;
    const std::string dst = receiver ? arg_reg_i(0) : mem(load.dst);
    if (!receiver && !is_mem_operand(dst)) return false;
    set_loc(dec.line, dec.debug_origin);
    comment(dec.text() + " -> conditional global forwarding");
    gen_rc_dec(dec, src, dst, load.idx);
    load_pos = pos;
    // 只有紧邻且不带其他实参的 VCall 可以直接消费 arg0；别名到调用后失效。
    forward_to_receiver = receiver;
    return true;
}

// 整数 Bin 结果只被紧随的 Cmp 使用、且该 Cmp 与 Branch 融合：让 Bin 把结果
// 留在 %rax，Cmp 直接拿 %rax 当操作数，省掉「Bin 结果 → 临时槽 → cmpq $0,槽」
// 的 store + 内存读（Collatz 内层循环每轮一次，占生成指令 ~2.5%）。
//
// 纯 IR 结构判据，不含任何程序/名字/常量特判：
//   * in 是整数 ALU Bin（除法/取模除外：它们已自己管 %rax）；
//   * nx 是 Cmp，且 nx.a == in.dst；nx2 是 Branch 且消费 nx.dst；
//   * in.dst 只在本块用这一次、不跨块。
bool AsmGen::can_fuse_bin_cmp_branch(const Inst& in, const Inst& nx,
                                     const Inst& nx2) const {
    if (opt_ < 2) return false;
    if (in.op != IrOp::Bin || in.dst == kNoReg) return false;
    if (ir_is_float(in.ty) || in.ty == nullptr) return false;
    switch (in.bop) {
        case BinKind::Add: case BinKind::Sub: case BinKind::Mul:
        case BinKind::BitAnd: case BinKind::BitOr: case BinKind::BitXor:
        case BinKind::Shl: case BinKind::Shr:
        // 除/取模/地板除的所有路径（gen_div_const 快路径 + 通用 idiv 尾巴）
        // 最终都把结果放进 %rax，与 ALU 运算一样可留在寄存器里。
        case BinKind::Div: case BinKind::Mod: case BinKind::FloorDiv:
            break;
        default: return false;
    }
    if (nx.op != IrOp::Cmp || nx.a != in.dst) return false;
    if (nx2.op != IrOp::Branch || nx2.a != nx.dst) return false;
    if (in.dst >= use_count_.size() || use_count_[in.dst] != 1) return false;
    if (cross_block_[in.dst]) return false;
    if (tag_.tags_enabled && is_unk_ty(ty_of(in.dst))) return false;
    return true;
}

// 开关：默认开；PYADAMAS_FWD_TEMP=0 显式关闭（产物逐字节回到旧行为）。
// 函数内 static：每个进程读一次环境变量，热路径零开销。
//
// load.global 直用（FWD_TEMP 规则 2）：R10 起**默认开**（=0 逐字节回退）。
// 历史负结论「fib +6.06% Ir」已定位为无关的代码布局假象：函数入口标签
// .LfN 排在 .p2align 5 之前，直接调用先执行对齐填充 nop；该融合让 __pa_main
// 的代码缩短，填充 nop 被拆成两条，fib 每次自调用多付 1 条 nop。R10 修好
// 标签位置（PYADAMAS_FN_ALIGN）后复测：fib 由 +6.04% 变为 ±0.00%，其余
// 11 基准 Ir 不变或下降（sieve −7.65%）。
bool AsmGen::fwd_global_on() {
    static const bool on = [] {
        const char* v = std::getenv("PYADAMAS_FWD_GLOBAL");
        return !(v != nullptr && v[0] == '0' && v[1] == '\0');
    }();
    return on;
}

bool AsmGen::temp_fwd_on() {
    static const bool on = [] {
        const char* v = std::getenv("PYADAMAS_FWD_TEMP");
        return !(v != nullptr && v[0] == '0' && v[1] == '\0');
    }();
    return on;
}

// 开关：默认开；PYADAMAS_IDX_FAST=0 显式关闭（产物逐字节回到旧行为）。
bool AsmGen::idx_fast_on() {
    static const bool on = [] {
        const char* v = std::getenv("PYADAMAS_IDX_FAST");
        return !(v != nullptr && v[0] == '0' && v[1] == '\0');
    }();
    return on;
}

// R25 开关（opt-in，默认关；PYADAMAS_IDX_MEMCMP=1 打开）：unchecked 元素→
// 紧邻 Cmp 走内存直比较，优先于 FWD_TEMP(1) 的「留 %rax」。默认关时回到
// R9–R24 的分支次序（mem-cmp 分支不可达）→ 产物逐字节不变。
//
// 为什么默认关（R25 nqueens 实测负结论）：Ir 184.21M → 169.52M（−7.97%），
// 但墙钟 min 75.82 → 85.42 ms（+12.7%）：cmpq $0,(mem) 让热循环尾块
// （add/cmp/jl）整体前移 9B，回边 jl 正落在 32B 边界上；在成功路径补
// 9B 把尾块恢复到与原产物完全相同的地址后仍 77.92 ms（+2.8%，见
// docs/experiment-switches.md）。收益被码址效应 + 内存比较本身的代价吃掉。
bool AsmGen::idx_memcmp_on() {
    static const bool on = [] {
        const char* v = std::getenv("PYADAMAS_IDX_MEMCMP");
        return v != nullptr && v[0] != '\0' && v[0] != '0';
    }();
    return on;
}

// 判据（PYADAMAS_IDX_FAST）：IndexLoadUnchecked 的元素结果只被紧邻的 Cmp
// 读，元素确定是 Int/Bool → 整条元素装载不发，别名到元素自己的内存操作数
// （地址由 gen_index_unchecked_load 算好，data/idx 落在 ABI scratch，Cmp 与
// 地址计算之间相隔 0 条指令，scratch 不会被改写）。与 FWD_TEMP(1) 同一套
// 「相邻两条」推理，只是把「留 %rax」推进到「连 load 都不发」。
bool AsmGen::can_fuse_index_load_cmp_mem(const Inst& in, const Inst& nx) const {
    if (opt_ < 2) return false;
    if (in.op != IrOp::IndexLoadUnchecked) return false;
    // R26：裸 data 指针基址的装载有自己的发射路径（不回填 idx_mem_alias_），
    // 不参与 mem-cmp 融合。
    if (in.raw_data_base) return false;
    if (in.dst == kNoReg || in.dst >= static_cast<VReg>(use_count_.size())) return false;
    if (use_count_[in.dst] != 1) return false;
    if (cross_block_[in.dst]) return false;
    if (tag_.tags_enabled && vreg_tagged(in.dst)) return false;
    if (nx.op != IrOp::Cmp || nx.a != in.dst) return false;
    TypePtr t = ty_of(in.dst);
    if (!t) return false;
    return t->kind == TyKind::Int || t->kind == TyKind::Bool;
}

// 开关：默认开；PYADAMAS_INT_TESTFUSE=0 显式关闭（产物逐字节回到旧行为）。
// 函数内 static：每个进程读一次环境变量，热路径零开销。
static bool int_testfuse_on() {
    static const bool on = [] {
        const char* v = std::getenv("PYADAMAS_INT_TESTFUSE");
        return !(v != nullptr && v[0] == '0' && v[1] == '\0');
    }();
    return on;
}

// 判据（纯 IR 结构，不含程序名/循环形状/字面量特判）。两种发射形态：
//
//   形态 1「掩码」：in 是整数 Bin：BitAnd（一侧是编译期常量 M）或 Mod（除数是
//   2^k，k>=1，d <= 2^31 —— 与 gen_div_const 的「正 2 的幂」快路径同一族：
//   Python 语义下 x % 2^k 的零值性 == (x & (2^k-1)) 的零值性，对负数/INT64_MIN
//   都成立）。整条 Bin 不发，改发一条 `testq $M, x`（testq 用 AND 语义置 ZF，
//   ZF == ((x & M) == 0)，与原序列 `and/mod; cmpq $0` 送给分支的 ZF 相同）。
//   掩码落在 [0, 0x7fffffff]：testq 的 imm32 按符号扩展，只有非负掩码才与
//   64 位常量逐位一致（也正是幂模的掩码范围）。
//
//   形态 2「奇数除数整除」(R21)：in 是 Mod，除数为 >1 的奇数 d，被除数 x 可证
//   非负（降级期 nonneg 提示，与 gen_div_const 的无符号魔数快路径同一前提）。
//   整条取模不发，改发「乘模逆 + 无符号比较」判整除。数学依据（d 为奇数 ⇒ 在
//   Z/2^64 中可逆）：记 inv = d^-1 mod 2^64、bound = floor((2^64-1)/d)。对任意
//   0 <= x < 2^64，d 整除 x <=> (x * inv mod 2^64) <= bound。正向：x = k*d ⇒
//   x*inv ≡ k，且 k*d = x <= 2^64-1 ⇒ k <= bound。反向：令 k = x*inv mod 2^64，
//   则 x ≡ k*d (mod 2^64) ⇒ x - k*d 是 2^64 的倍数；而 0 <= x <= 2^64-1、
//   0 <= k*d <= 2^64-1 ⇒ 差为 0 ⇒ x = k*d。非负提示保证 x 按无符号解读与原值
//   一致（负数在 Python 语义下 % 也可判零，但无符号域不再等价，这里不放行）。
//   偶数非幂除数要拆 2 的因子，收益与风险都不划算，留给普通取模。
//
//   共同判据：in.dst 只在本块被用一次、不跨块（唯一读者就是紧邻的 nx）；nx 是
//   Cmp，cop 为 Eq/Ne，一侧是 in.dst、另一侧是常量 0（左右都认，Eq/Ne 对称）；
//   被测操作数此刻已经能当 r/m64 直接操作数（寄存器/内存），相邻 ⇒ 发射点与
//   判定点之间没有第三条指令，操作数位置不会变。
//
// 返回：0=不命中；1=形态 1（*mask 有效）；2=形态 2（*inv/*bound 有效）。
int AsmGen::zero_test_plan(const Inst& in, const Inst& nx, VReg* src, int64_t* mask,
                           uint64_t* inv, uint64_t* bound) const {
        if (opt_ < 2) return 0;
        if (!int_testfuse_on()) return 0;
        if (in.op != IrOp::Bin || in.dst == kNoReg) return 0;
        if (in.bop != BinKind::BitAnd && in.bop != BinKind::Mod) return 0;
        if (in.dst >= static_cast<VReg>(use_count_.size())) return 0;
        if (use_count_[in.dst] != 1 || cross_block_[in.dst]) return 0;
        TypePtr t = ty_of(in.dst);
        if (!t || ir_is_float(t) || t->kind == TyKind::Unknown) return 0;
        // 只接默认的 int（i64）：定宽整数走 gen_bin_int_fixed 的另一套归一化/
        // 宽度回绕路径，零值等价性未逐宽度实测，先不收（对 12 基准零影响）。
        if (t->kind != TyKind::Int) return 0;
        if (tag_.tags_enabled && vreg_tagged(in.dst)) return 0;
        if (nx.op != IrOp::Cmp) return 0;
        if (nx.cop != CmpKind::Eq && nx.cop != CmpKind::Ne) return 0;
        if (nx.dst == kNoReg || !single_use_in_block(nx.dst)) return 0;
        VReg zero = kNoReg;
        if (nx.a == in.dst) zero = nx.b;
        else if (nx.b == in.dst) zero = nx.a;
        else return 0;
        const MOperand& z = src_mop(zero);
        if (z.kind != MOperandKind::Imm || z.imm != 0) return 0;
        VReg x = kNoReg;
        int64_t m = -1;
        if (in.bop == BinKind::BitAnd) {
            const MOperand& oa = src_mop(in.a);
            const MOperand& ob = src_mop(in.b);
            if (oa.kind == MOperandKind::Imm && ob.kind != MOperandKind::Imm) {
                m = oa.imm;
                x = in.b;
            } else if (ob.kind == MOperandKind::Imm && oa.kind != MOperandKind::Imm) {
                m = ob.imm;
                x = in.a;
            } else {
                return 0;
            }
        } else {
            int64_t d = 0;
            if (!operand_const_imm(src_op(in.b), &d)) return 0;
            if (d > 1 && d <= (int64_t{1} << 31) && (d & (d - 1)) == 0) {
                m = d - 1;
                x = in.a;
            } else if (d > 1 && d <= INT32_MAX && (d & 1) != 0) {
                x = in.a;
                if (x == kNoReg) return 0;
                if (static_cast<size_t>(x) >= f_->vreg_nonneg.size() ||
                    f_->vreg_nonneg[static_cast<size_t>(x)] == 0)
                    return 0;
                const MOperand& xm = src_mop(x);
                if (xm.kind != MOperandKind::Reg && !is_mem_mop(xm)) return 0;
                const uint64_t ud = static_cast<uint64_t>(d);
                // 牛顿迭代求模逆：inv 初值在 mod 2 下正确，每轮精度翻倍，
                // 6 轮覆盖 2^64。
                uint64_t mi = 1;
                for (int k = 0; k < 6; ++k) mi *= 2 - ud * mi;
                *src = x;
                *inv = mi;
                *bound = ~uint64_t{0} / ud;
                return 2;
            } else {
                return 0;
            }
        }
        if (m < 0 || m > 0x7fffffff) return 0;
        if (x == kNoReg) return 0;
        const MOperand& xm = src_mop(x);
        if (xm.kind != MOperandKind::Reg && !is_mem_mop(xm)) return 0;
        *src = x;
        *mask = m;
        return 1;
}


// ── 单次使用的「取值类」生产者与紧邻消费者融合（PYADAMAS_FWD_TEMP，默认开）──
//
// 背景（docs/fwd-temp-design.md）：热点整数循环里最大的栈往返不是变量槽，
// 而是**临时值**——「取值指令的结果先 store 到 vreg 栈槽，紧接着的下一条
// 指令又 load 回来」。这些往返全部满足「相邻两条指令、单次使用、不跨块」，
// 不需要寄存器池容量，也不需要活跃性分析：只要让生产者把结果留在它本来就
// 所在的寄存器（或干脆不落盘），消费者直接读那个位置即可。
//
// 两条判据都只看 IR 结构（指令种类、相邻性、单次使用、不跨块、类型类别），
// 不含任何程序名/循环形状/字面量特判。
//
// 为什么安全：值的存活区间是「生产者结束 → 消费者第一条指令读它」，中间
// 没有第三条指令，所以不存在被 clobber / 全局被改写 / GC 打断的窗口。
// 与既有 can_fuse_bin_cmp_branch（Bin→Cmp→Branch 留在 %rax）同一套推理，
// 只是把生产者从 Bin 扩到取值类指令。

// (1) IndexLoad/IndexLoadUnchecked 的结果只被紧邻的 Cmp 用（典型
//     `if a[i] == 0`）：两个路径都把值落在 %rax/mem，别名到 %rax 后
//     Cmp 直接 cmpq，省掉「结果 store 到 vreg 槽 + cmp 从槽读回」两条。
//
//     类型白名单只收确定是 Int/Bool 的元素：浮点元素的结果在 %xmm0（别名到
//     %rax 会读错），str 下标走 inline 字符串快路径（结果不在 %rax），
//     unknown/optional/定宽整数不碰。single_use + !cross_block 保证 %rax
//     别名没有第二个读者。
bool AsmGen::can_fuse_index_load_cmp(const Inst& in, const Inst& nx) const {
    if (opt_ < 2) return false;
    if (in.op != IrOp::IndexLoad && in.op != IrOp::IndexLoadUnchecked) return false;
    if (in.dst == kNoReg || in.dst >= static_cast<VReg>(use_count_.size())) return false;
    if (use_count_[in.dst] != 1) return false;
    if (cross_block_[in.dst]) return false;
    if (tag_.tags_enabled && vreg_tagged(in.dst)) return false;
    // 消费者必须是紧邻的 Cmp，且把该值当左操作数（gen_cmp_branch 从 src_mop
    // 读左操作数；右操作数在生成期仍可用内存/立即数形式）。
    if (nx.op != IrOp::Cmp || nx.a != in.dst) return false;
    TypePtr t = ty_of(in.dst);
    if (!t) return false;
    return t->kind == TyKind::Int || t->kind == TyKind::Bool;
}

// (2) LoadGlobal 的结果只被紧邻的下一条指令用（典型 `xs.append(1)` 的
//     基址、`a = g; f(a)` 的实参）：整条 load 不发，把该 vreg 别名到全局
//     自己的内存操作数，消费者直接 `movq g(%rip), %reg` 一条到位。
//
//     为什么可以不写 vreg 栈槽：值只在相邻两条指令之间活着，消费者读的是
//     全局本身（与原先 load 的执行点相隔 0 条指令，全局不可能变），所以
//     不需要寄存器，也没有「栈槽里是旧值」的窗口。全局本身是 GC 根，被读
//     对象不会因为不写临时槽而漏标。
//
//     只接非浮点/非 unknown/非 tagged：浮点/unknown 的装载有额外 tag 搬运
//     （P3），跳过指令会漏掉 tag 写入。
bool AsmGen::can_fuse_load_global_direct(const Inst& in, const Inst& nx) const {
    if (opt_ < 2) return false;
    if (in.op != IrOp::LoadGlobal) return false;
    if (in.dst == kNoReg || in.dst >= static_cast<VReg>(use_count_.size())) return false;
    if (use_count_[in.dst] != 1) return false;
    if (cross_block_[in.dst]) return false;
    if (tag_.tags_enabled && vreg_tagged(in.dst)) return false;
    TypePtr t = ty_of(in.dst);
    if (!t || ir_is_float(t) || t->kind == TyKind::Unknown) return false;
    // 消费者白名单：这些指令的生成期**先把操作数读进寄存器/内存目标**，
    // 之后不会再回头读源（所以「晚读」与「原 load 点读」逐点等价）。
    // 反向约束：如果将来某条指令在自身展开里「先调用、后读操作数」，而那个
    // 调用可能改写该全局，就必须把它从白名单里删掉。
    switch (nx.op) {
        case IrOp::Call:
        case IrOp::CallRt:
        case IrOp::CallDirect:
        case IrOp::CallExtern:
        case IrOp::CallPtr:
        case IrOp::VCall:
        case IrOp::VCallStatic:
        case IrOp::SuperVCall:
        case IrOp::Return:
        case IrOp::StoreSlot:
        case IrOp::StoreGlobal:
        case IrOp::StoreExtern:
        case IrOp::Bin:
        case IrOp::Un:
        case IrOp::Convert:
        case IrOp::Cmp:
        case IrOp::Branch:
        case IrOp::Len:
        case IrOp::IndexLoad:
        case IrOp::IndexLoadUnchecked:
        case IrOp::IndexStore:
        case IrOp::IndexStoreUnchecked:
            break;
        default:
            return false;
    }
    // 消费者必须真的读这个 vreg。
    if (nx.a == in.dst || nx.b == in.dst || nx.c == in.dst) return true;
    for (VReg r : nx.args)
        if (r == in.dst) return true;
    return false;
}

// 整数 Bin 结果只被紧邻的下一条整数 Bin 使用时留在 %rax。
// 判据纯 IR 结构：相邻两 Bin、结果单次使用、不跨块、非浮点/非 unknown。
bool AsmGen::can_fuse_int_bin_temp(const Inst& in, const Inst& nx) const {
    if (opt_ < 2) return false;
    if (in.op != IrOp::Bin || in.dst == kNoReg) return false;
    if (nx.op != IrOp::Bin || nx.dst == kNoReg) return false;
    if (ir_is_float(in.ty) || in.ty == nullptr) return false;
    if (ir_is_float(nx.ty) || nx.ty == nullptr) return false;
    // 只融合结果当 nx.a 的情形：gen_bin_int 先把 nx.a 装进 %rax，若结果
    // 在 nx.b 则这次装载会先破坏 %rax 里的上一条结果。
    if (nx.a != in.dst) return false;
    if (in.dst >= use_count_.size() || use_count_[in.dst] != 1) return false;
    if (cross_block_[in.dst]) return false;
    if (tag_.tags_enabled && is_unk_ty(ty_of(in.dst))) return false;
    return true;
}

// 同一条「结果留在 %rax」的判据，把消费者从 Bin 扩到两种「紧邻即用」的
// 情形：①直接调用（CallDirect）的实参，②本块 return 的返回值。
//
// 为什么安全（不碰 ABI）：
//  * 值只在相邻两条指令之间活；调用实参装载的第一条就是
//    `movq %rax, <arg 寄存器>`，之前没有任何指令碰 %rax（栈实参用 %r10
//    中转，ptag 编组会用 %rax 中转 → 那条路径被 call_ptag_words==0 关掉）；
//  * return 的 gen_return 就是 `movq src, %rax`，源已经是 %rax 时直接跳过；
//  * 只放行非浮点、非堆类型（int/bool）：没有 RC/GC 所有权转移，也不涉及
//    多字返回结构；单次使用 + 不跨块保证没有第二个读者。
//  * 被调函数仍然按原 ABI 收实参；改动只发生在调用点把临时值留在哪个寄存器。
namespace {
// PYADAMAS_CALL_LEA（默认开，=0 逐字节回退）：整数 Bin 结果直入紧邻直接调用的
// 整型实参寄存器，省掉经 %rax 的一次搬运（add/sub ±imm 由 gen_bin_int 发 lea）。
bool call_lea_on() {
    static const bool on = [] {
        const char* v = std::getenv("PYADAMAS_CALL_LEA");
        return !(v != nullptr && v[0] == '0' && v[1] == '\0');
    }();
    return on;
}
}  // namespace

bool AsmGen::can_fuse_bin_value_use(const Inst& in, const Inst& nx, MOperand* direct_arg) const {
    if (opt_ < 2) return false;
    if (in.op != IrOp::Bin || in.dst == kNoReg) return false;
    if (!in.ty) return false;
    if (ir_is_float(in.ty) || ir_is_heap(in.ty)) return false;
    if (in.ty->kind != TyKind::Int && in.ty->kind != TyKind::Bool) return false;
    if (in.dst >= use_count_.size() || use_count_[in.dst] != 1) return false;
    if (cross_block_[in.dst]) return false;
    if (tag_.tags_enabled && is_unk_ty(ty_of(in.dst))) return false;
    if (nx.op == IrOp::Return) return nx.a == in.dst;
    // R15：整数 Bin 结果只被紧邻的 str(int) 转换消费时也把结果留在 %rax。
    // 转换的快路径/慢路径都先把源装进实参寄存器，读 %rax 的那条 mov 就是
    // 唯一读者（单次使用 + 不跨块），语义不变。
    if (nx.op == IrOp::Convert && nx.a == in.dst) {
        if (!str_int_inline_on()) return false;
        TypePtr dt = nx.ty;
        return dt && dt->kind == TyKind::Str;
    }
    if (nx.op != IrOp::CallDirect) return false;
    int pos = -1;
    for (size_t ai = 0; ai < nx.args.size(); ++ai)
        if (nx.args[ai] == in.dst) { pos = static_cast<int>(ai); break; }
    if (pos < 0) return false;
    // tag 数组编组（tag.cpp 的 move_to）在装实参之前会用 %rax 当内存中转，
    // 会把刚留在 %rax 的值冲掉；有平行 tag 数组的调用点不走这条融合。
    if (call_ptag_words(nx) > 0) return false;
    // R23（PYADAMAS_CALL_LEA）：实参按 ABI 落在整型寄存器时把目标交给调用者，
    // Bin 直接算进那个寄存器（gen_bin_int 对 add/sub ±imm 发一条 lea），调用点
    // 再跳过「值已在位」的 mov。栈/浮点实参位置有自己的装填序列，不参与。
    if (direct_arg != nullptr && call_lea_on()) {
        std::vector<TypePtr> types;
        types.reserve(nx.args.size());
        for (VReg a : nx.args) types.push_back(ty_of(a));
        auto locs = classify(types);
        const ArgLoc& l = locs[static_cast<size_t>(pos)];
        if (l.stack_off < 0 && !l.fp && l.reg >= 0 && l.reg < kMaxIntArgs())
            *direct_arg = MOperand(arg_reg_i(l.reg));
    }
    return true;
}

// BinKind 是否满足交换律。只有交换律的 Bin 才能在「右操作数已经躺在 %rax」
// 时把两个操作数换过来原地算（见 gen_bin_int 的 swap 分支）。
bool AsmGen::bin_commutative(BinKind b) {
    switch (b) {
        case BinKind::Add:
        case BinKind::Mul:
        case BinKind::BitAnd:
        case BinKind::BitOr:
        case BinKind::BitXor:
            return true;
        default:
            return false;   // sub/shl/shr/div/mod/floordiv/pow 不换序
    }
}

// R15：str(int) 的转换结果只被紧邻的 CallRt 实参消费：留在 %rax，让调用点
// 的实参装载直接吃 %rax（省掉「结果 → 临时槽 store → 实参 load」两条）。
// 判据纯 IR 结构：相邻、单次使用、不跨块、目标类型 str、消费指令是 CallRt
// 且把该 vreg 当实参。结果串是 rc=1 的新对象，仅作实参转交，两条指令之间
// 没有调用/分配点，不存在根扫描窗口。
bool AsmGen::can_fuse_str_convert_arg(const Inst& in, const Inst& nx) const {
    if (opt_ < 2) return false;
    if (!str_int_inline_on()) return false;
    if (in.op != IrOp::Convert) return false;
    if (in.dst == kNoReg) return false;
    if (!in.ty || in.ty->kind != TyKind::Str) return false;
    if (in.dst >= use_count_.size() || use_count_[in.dst] != 1) return false;
    if (cross_block_[in.dst]) return false;
    if (tag_.tags_enabled && vreg_tagged(in.dst)) return false;
    if (nx.op != IrOp::CallRt) return false;
    for (VReg v : nx.args)
        if (v == in.dst) return true;
    return false;
}

// 调用结果与 Bin 之间允许夹的整数常量条数上限。
constexpr int kCallFuseSkip = 2;

// 直接调用返回的单字整数只被后面的整数 Bin 用一次：把返回值留在 %rax，
// 让 Bin 直接拿它当操作数，省掉「返回值 store 到临时槽 → Bin load 回来」。
//
// 为什么安全（不碰 ABI）：
//  * 只有 SysV/Win64 都从 %rax 返回的单字整数/布尔放行；浮点返回在 %xmm0、
//    多字结构走隐藏 sret 指针、unknown 返回还要 %rdx 带 tag —— 全部拒绝；
//  * 单次使用 + 不跨块 ⇒ 值的唯一读者就是那条 Bin；中间只允许过 ConstInt，
//    它只写自己的槽（或折成立即数一条不发），两种形态都不碰 %rax；
//  * 左操作数：gen_bin_int 本来就把 a 装进 %rax，a 已在 %rax 时该 mov 直接
//    跳过（同一套判据，op_div 等也安全）；
//  * 右操作数：只有交换律 Bin 放行，gen_bin_int 用 `op a, %rax` 的交换形式；
//    非交换律（sub/div/...）一律不融合，宁可不提速也不换错顺序。
bool AsmGen::can_fuse_call_result_bin(const Block& b, size_t i) const {
    if (opt_ < 2) return false;
    const Inst& in = b.insts[i];
    if (in.op != IrOp::CallDirect || in.dst == kNoReg) return false;
    if (!in.ty) return false;
    // 浮点返回在 %xmm0；堆类型有 RC/GC 所有权；unknown 有 %rdx tag。
    if (ir_is_float(in.ty) || ir_is_heap(in.ty)) return false;
    if (in.ty->kind != TyKind::Int && in.ty->kind != TyKind::Bool) return false;
    if (in.dst >= use_count_.size() || use_count_[in.dst] != 1) return false;
    if (cross_block_[in.dst]) return false;
    if (tag_.tags_enabled && is_unk_ty(ty_of(in.dst))) return false;
    // 找消费者：跳过中间至多 kCallFuseSkip 条 ConstInt。ConstInt 只写自己的
    // 槽（或者被折成立即数、一条都不发），两种形态都不碰 %rax，所以 %rax 里
    // 的返回值能安全穿过它们。其它指令（LoadSlot 在 mem-to-mem 时会用 %rax
    // 中转、任何 Bin 都会写 %rax）一律不跳，宁可不融合。
    size_t j = i + 1;
    for (int skipped = 0; j < b.insts.size() && skipped < kCallFuseSkip; ++skipped) {
        if (b.insts[j].op != IrOp::ConstInt) break;
        ++j;
    }
    if (j >= b.insts.size()) return false;
    const Inst& nx = b.insts[j];
    if (nx.op != IrOp::Bin || nx.dst == kNoReg) return false;
    if (!nx.ty) return false;
    if (ir_is_float(nx.ty) || ir_is_heap(nx.ty)) return false;
    if (nx.ty->kind != TyKind::Int && nx.ty->kind != TyKind::Bool) return false;
    if (nx.a == in.dst) return true;
    if (nx.b == in.dst) return bin_commutative(nx.bop);
    return false;
}

// ── R26：PYADAMAS_LEN_CMP（默认开；=0 逐字节回退）──
//
// len(x) 的结果只被紧邻 Cmp 读时（典型 `for s in shapes:` 每轮重算的循环
// 上界），整条 Len 不发：vreg 别名到长度自己的内存操作数 (%base)，Cmp 直接
// cmpq (%base), reg。原发射是三条（基址装机 → 读 +0 长度 → 落 vreg 栈槽），
// 消费者再把值读回来；这里值的存活窗口仍只有相邻两条指令，所以「晚读」与
// 「原读点」逐点等价 —— 与 PYADAMAS_FWD_TEMP 同一套推理，只是把「留 %rax」
// 再推进一步：连装载也不发。
//
// 判据纯 IR 结构：Len、结果单次使用且不跨块、确定 int/bool、基址静态类型
// 非 unknown（unknown 的 Len 发 pa_any_len 运行时调用，保留原路径）、基址
// 当前是寄存器（(%base) 才能直接当 Cmp 的 r/m 操作数）、消费者是紧邻 Cmp 且
// 读这个值。不含程序名/循环形状/字面量特判。
bool AsmGen::len_cmp_on() {
    static const bool on = [] {
        const char* v = std::getenv("PYADAMAS_LEN_CMP");
        return !(v != nullptr && v[0] == '0' && v[1] == '\0');
    }();
    return on;
}

bool AsmGen::can_fuse_len_cmp_direct(const Inst& in, const Inst& nx) const {
    if (opt_ < 2 || !len_cmp_on()) return false;
    if (in.op != IrOp::Len || in.dst == kNoReg) return false;
    if (in.dst >= static_cast<VReg>(use_count_.size())) return false;
    if (use_count_[in.dst] != 1 || cross_block_[in.dst]) return false;
    if (tag_.tags_enabled && vreg_tagged(in.dst)) return false;
    TypePtr lt = ty_of(in.dst);
    if (!lt) return false;
    if (lt->kind != TyKind::Int && lt->kind != TyKind::Bool) return false;
    TypePtr bt = ty_of(in.a);
    if (!bt || bt->kind == TyKind::Unknown) return false;
    const MOperand& base = src_mop(in.a);
    if (base.kind != MOperandKind::Reg || base.reg == kMRegNone) return false;
    if (nx.op != IrOp::Cmp) return false;
    return nx.a == in.dst || nx.b == in.dst;
}

bool AsmGen::try_emit_len_cmp_fwd(const Inst& in, const Inst& nx) {
    if (!can_fuse_len_cmp_direct(in, nx)) return false;
    set_loc(in.line, in.debug_origin);
    comment_inst(in);
    comment("len -> direct operand (fwd)");
    const MOperand& base = src_mop(in.a);
    alias_[in.dst] = op_mem(base.reg);
    return true;
}

// ── R26：PYADAMAS_STG_FWD（默认开；=0 逐字节回退）──
//
// 形态：`v = <取值>; store.global g, v; <至多两条零发射取值>; vcall v`
// 典型是热循环里 `for s in shapes: total += s.area()`（s 是模块级全局，
// 接收者就是刚存进全局的那个值）。原发射把 v 落 vreg 栈槽，随后
// store.global 与 vcall 的接收者装载各自 reload 一次 —— 三次栈往返。
// 这里让生产者把值留在 %rax、不落栈槽：store.global 直接从 %rax 写全局
//（ops.cpp 的 StoreGlobal 改用 move_to，源已是 %rax 时不再自搬），vcall 的
// 接收者装载也从 %rax 取。窗口内只有零发射的取值（单次使用 LoadSlot 别名/
// 延迟常量）和那条 store，%rax 不会被写。
//
// 正确性：
//  * 值的唯一两个读者就是相邻 store.global 和窗口末尾的 VCall 接收者位；
//  * vreg 栈槽不再被写 —— 只在该槽**不被 GC 保守扫描**时放行（类型化堆
//    指针/整数/浮点本就不扫，见 build_frame_scan_info）；
//  * 窗口内没有分配点，且窗口结束前 store.global 已把值发布进全局根，
//    不存在「只在寄存器里的堆引用」窗口；
//  * VCall 的发射先装接收者（move_to(self, src)），之后才碰 scratch。
bool AsmGen::stg_fwd_on() {
    static const bool on = [] {
        const char* v = std::getenv("PYADAMAS_STG_FWD");
        return !(v != nullptr && v[0] == '0' && v[1] == '\0');
    }();
    return on;
}

bool AsmGen::vreg_slot_may_be_scanned(VReg v) const {
    if (frame_.scan_words <= 0) return false;
    if (frame_.scan_mask.empty()) return true;
    if (v >= vreg_slot_.size()) return true;
    const int s = vreg_slot_[v];
    if (s < 0 || s >= frame_.scan_words) return true;
    return ((frame_.scan_mask[static_cast<size_t>(s) >> 6] >>
             (static_cast<size_t>(s) & 63)) &
            1) != 0;
}

// k 处的指令在发射期是否零条指令：单次使用 LoadSlot 走别名（gen_load_slot
// 不发指令）、延迟常量只进 const_val_。判据与两个发射点逐条对齐。
bool AsmGen::inst_emits_nothing_at(const Block& b, size_t k) const {
    if (k >= b.insts.size()) return false;
    const Inst& x = b.insts[k];
    const int pos = static_cast<int>(k);
    if (x.op == IrOp::LoadSlot) {
        if (x.dst == kNoReg || x.dst >= use_count_.size()) return false;
        if (use_count_[x.dst] != 1 || cross_block_[x.dst]) return false;
        if (slot_tagged(x.idx)) return false;
        const MOperand& sop = slot_mop(x.idx);
        if (opt_ < 1 && sop.kind != MOperandKind::Reg) return false;
        const int us = block_use_.first_use(x.dst);
        if (us < 0) return false;
        auto stv = block_stores_.find(x.idx);
        if (stv != block_stores_.end()) {
            auto up = std::upper_bound(stv->second.begin(), stv->second.end(), pos);
            if (up != stv->second.end() && *up < us) return false;
        }
        return true;
    }
    return is_deferable_const(x) && single_use_in_block(x.dst);
}

bool AsmGen::can_fuse_def_store_global_use(const Block& b, size_t i,
                                           size_t* second_use) const {
    if (opt_ < 2 || !stg_fwd_on()) return false;
    // 生成器的 vreg 槽在堆帧里、扫描/回收规则与常规帧不同，保守不碰。
    if (gen_) return false;
    const Inst& in = b.insts[i];
    if (in.dst == kNoReg) return false;
    // 生产者白名单：这几种取值指令都以「写入 dst_mop」收尾（dst_loc_ = %rax
    // 时就是留在 %rax），不存在先写 dst 再改 %rax 的尾部序列。
    switch (in.op) {
        case IrOp::IndexLoad:
        case IrOp::IndexLoadUnchecked:
        case IrOp::LoadGlobal:
        case IrOp::FieldLoad:
            break;
        default:
            return false;
    }
    if (in.dst >= static_cast<VReg>(use_count_.size())) return false;
    if (use_count_[in.dst] != 2 || cross_block_[in.dst]) return false;
    if (tag_.tags_enabled && is_unk_ty(ty_of(in.dst))) return false;
    // 单定义：同一 vreg 的再次定义会让别名指向旧值。
    for (size_t k = 0; k < b.insts.size(); ++k)
        if (k != i && b.insts[k].dst == in.dst) return false;
    if (vreg_slot_may_be_scanned(in.dst)) return false;
    if (i + 1 >= b.insts.size()) return false;
    const Inst& st = b.insts[i + 1];
    if (st.op != IrOp::StoreGlobal || st.a != in.dst) return false;
    if (tag_.tags_enabled && st.idx >= 0 &&
        st.idx < static_cast<int>(m_->globals.size()) &&
        is_unk_ty(m_->globals[static_cast<size_t>(st.idx)].ty))
        return false;
    // 第二个读者：跨过至多两条零发射取值后必须是把该 vreg 当接收者的 VCall。
    size_t j = i + 2;
    for (int skipped = 0; j < b.insts.size() && skipped < 2; ++skipped) {
        if (!inst_emits_nothing_at(b, j)) break;
        ++j;
    }
    if (j >= b.insts.size()) return false;
    const Inst& use = b.insts[j];
    if (use.op != IrOp::VCall && use.op != IrOp::VCallStatic) return false;
    if (use.a != in.dst) return false;
    for (VReg r : use.args)
        if (r == in.dst) return false;
    *second_use = j;
    return true;
}

 }  // namespace pyadamas
