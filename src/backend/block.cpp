// backend/block.cpp —— 函数与基本块、融合与分支
#include <charconv>
#include "common/block_bitset.h"
#include <chrono>
#include <cstring>
#include "backend/impl.h"
#include "backend/layout.h"

#include <cctype>
#include "common/pa_format.h"
#include <algorithm>
#include <cstdlib>
#include <cstdio>
#include <climits>

namespace pyadamas {

namespace {
}  // namespace


static std::string debug_func_symbol(int fi, const std::string& name) {
    std::string s = "pyadamas_fn_" + std::to_string(fi);
    for (char c : name) s.push_back(std::isalnum(static_cast<unsigned char>(c)) ? c : '_');
    return s;
}

// ── GC 保守扫描范围（临时区） ──────────────────────────────────
//
// 判据里只有一条算「证明」：静态类型是 unknown（或没有类型）的字可能装
// 着 unknown 值——unknown 的机器表示既可能是整数，也可能是借来的堆指针，
// 只有保守扫描能兜住。其余类型：
//
//   - int / bool / float / None / Optional[标量]：机器表示不可能是堆指针；
//     float 的位模式即使撞上堆地址也只能造成误报，不扫只会少留垃圾；
//   - 堆类型（str/list/dict/类实例……）：引用要么是 owned（在临时栈 /
//     槽 / 容器里，GC 从精确根可达），要么是 borrowed 而其持有者本身从根
//     可达，所以不需要按字扫——这也是「纯类型化帧整帧不扫」的既有前提；
//   - BoundMethod / 非 C 结构体指针：机器表示是指针但不归 RC 管，静态上
//     说不清谁持有它，一律标 1（宁可多扫）；
//   - vreg 槽复用：一个字被多个 vreg 用过时，只要任一 vreg 需要扫，这个
//     字就标 1（按字取并集）。
//
// 位图是超集，宁多勿少：少扫一个真正含指针的字 = 提前释放 = UAF，比多留
// 一个垃圾严重得多。收窄不到一半时直接不发位图，让运行时按整段扫。
void AsmGen::build_frame_scan_info(const IRFunction& f) {
        frame_.scan_words = 0;
        frame_.scan_mask.clear();
        if (gen_ || n_vreg_slots_ <= 0 || vreg_slot_.empty()) return;
        const size_t nwords = static_cast<size_t>(n_vreg_slots_);
        std::vector<uint64_t> mask((nwords + 63) / 64, 0);
        // 该类型在临时区里是否可能留下一个「只能靠保守扫描看见」的指针。
        auto maybe_pointer = [](const TypePtr& t, auto&& self) -> bool {
            if (!t) return true;
            switch (t->kind) {
                case TyKind::Unknown:
                    return true;
                // Optional 的机器表示是「内层值或 0」：内层是 unknown 时
                // 可能是借来的指针。
                case TyKind::Optional:
                    return self(t->sub.empty() ? TypePtr() : t->sub[0], self);
                case TyKind::BoundMethod:
                    return true;
                case TyKind::StructPtr:
                    return !(t->st && t->st->c_struct);
                default:
                    return false;
            }
        };
        int64_t nbits = 0;
        for (size_t v = 0; v < f.vreg_ty.size(); ++v) {
            if (!maybe_pointer(f.vreg_ty[v], maybe_pointer)) continue;
            // 槽号越界说明布局和 vreg 表对不上：这时不敢收窄，直接按整段扫。
            if (v >= vreg_slot_.size()) return;
            int s = vreg_slot_[v];
            if (s < 0 || s >= static_cast<int>(nwords)) return;
            uint64_t& w = mask[static_cast<size_t>(s) >> 6];
            uint64_t bit = static_cast<uint64_t>(1) << (s & 63);
            if (!(w & bit)) {
                w |= bit;
                ++nbits;
            }
        }
        if (nbits == 0) return;  // 这一帧的临时区零扫描
        frame_.scan_words = n_vreg_slots_;
        // 收窄不到一半就不发位图：整段扫的每字成本更低。
        if (nbits * 2 > static_cast<int64_t>(nwords)) return;
        frame_.scan_mask = std::move(mask);
}

void AsmGen::emit_function(const IRFunction& f, int fi) {
        f_ = &f;
        fi_ = fi;
        // R27：整函数 vreg 定义点索引（str(int) 的 x%C 范围推导用）。
        // 非 SSA 的重复定义单独打标，查询方 conservatively 放弃。
        vreg_def_.assign(f.vreg_ty.size(), nullptr);
        vreg_def_dup_.assign(f.vreg_ty.size(), 0);
        for (const auto& bb : f.blocks)
            for (const auto& x : bb.insts) {
                if (x.dst == kNoReg || static_cast<size_t>(x.dst) >= vreg_def_.size())
                    continue;
                auto& dslot = vreg_def_[static_cast<size_t>(x.dst)];
                if (dslot != nullptr) vreg_def_dup_[static_cast<size_t>(x.dst)] = 1;
                else dslot = &x;
            }
        compute_trusted_append_slots(f);
        cur_block_ = -1;
        layout_next_.clear();
        gen_ = f.is_generator;
        // 每个函数入口清空 MIR 计划：prepare_mir 只在非生成器分支调用，
        // 生成器/（异常路径提前返回的）函数若不在这里清，会带着上一个函数的
        // 计划去 emit_mir_body —— 重复块标签 + 覆盖 n_saved_regs_（实测踩到）。
        ra_.mir_plan.reset();
        n_slots_ = static_cast<int>(f.slot_ty.size());
        frame_rec_ = false;
        frame_.owned.clear();
        frame_.owned_unknown.clear();
        frame_.scan.clear();
        frame_.scan_words = 0;
        frame_.scan_mask.clear();
        cur_loc_line_ = 0;
        auto t_alloc = std::chrono::steady_clock::now();
        assign_vreg_slots();
        // P3：平行 tag 字分配（设计 §3.2）。每个 unknown vreg / unknown 命名
        // 槽一个专属字（不复用，避免陈旧 tag）。生成器堆帧里的命名槽不加 tag
        // （装载得 UNK 回退探针）；vreg 在常规帧，生成器也分配（P3-1b：
        // 清零挪到 g.entry 块头，每次 resume 都走；GenSent 写 UNK）。
        tag_.vreg_tag.assign(f_->vreg_ty.size(), -1);
        tag_.slot_tag.assign(f_->slot_ty.size(), -1);
        tag_.n_tag_words = 0;
        if (tag_.tags_enabled) {
            if (!gen_)
                for (size_t s = 0; s < f_->slot_ty.size(); ++s)
                    if (is_unk_ty(f_->slot_ty[s]))
                        tag_.slot_tag[s] = tag_.n_tag_words++;
            for (size_t v = 0; v < f_->vreg_ty.size(); ++v)
                if (is_unk_ty(f_->vreg_ty[v]))
                    tag_.vreg_tag[static_cast<VReg>(v)] = tag_.n_tag_words++;
}

        if (gen_) {
            ra_.slot_reg.assign(f.slot_ty.size(), std::string());
            // 生成器帧不提升槽位，但必须清掉上一个函数留下的浮点提升状态，
            // 否则调用点的 spill/reload 会去读写一个空寄存器。
            ra_.slot_fpidx.assign(f.slot_ty.size(), -1);
            ra_.fp_promoted_slots.clear();
            n_saved_regs_ = 1;  // %r15 帧指针
        } else {
            // **先算「哪些槽必须留在内存」，再分配寄存器。**
            //
            // 顺序不能反：GC 要靠帧记录里的栈槽地址找根，所以「会被 GC
            // 扫描的槽」绝不能提升。而一个槽是否被扫描取决于它的静态类型
            // （堆槽 / unknown 槽）和是否被取地址 —— 全是分配前就能确定的
            // 信息，不需要看 ra_.slot_reg。
            //
            // 之前的写法是「先分配寄存器，再把没提升的槽登记给 GC」，于是
            // unknown 槽被提升后既不在栈槽里、也不在扫描清单里，GC 读到
            // 序言清零的 0，对象被提前回收 —— ASan 实测 SEGV（x_min.py）。
            gc_scan_slot_.assign(f.slot_ty.size(), 0);
            {
                std::vector<bool> addr_taken(f.slot_ty.size(), false);
                for (const auto& bb : f.blocks)
                    for (const auto& in : bb.insts)
                        if (in.op == IrOp::SlotAddr && in.idx >= 0 &&
                            in.idx < static_cast<int>(f.slot_ty.size()))
                            addr_taken[static_cast<size_t>(in.idx)] = true;
                for (size_t s = 0; s < f.slot_ty.size(); ++s) {
                    TypePtr ty = f.slot_ty[s];
                    // 堆槽：异常展开要按地址读它来 dec。
                    // unknown 槽：可能装着堆指针，GC 要靠它找根。
                    const bool heap = ir_is_heap(ty);
                    const bool unk = !ty || ty->kind == TyKind::Unknown;
                    if (heap || unk) gc_scan_slot_[s] = 1;
                    (void)addr_taken;
                }
            }
            // P-A MIR（PYADAMAS_MIR=1，默认关）：函数在支持子集内时改走
            // MIR+线性扫描 RA。旧槽提升必须让路——MIR 自己用 callee-saved
            // 前缀池放值，n_saved_regs_ 由 RA 计划给出（序言按同一前缀 push）。
            if (prepare_mir(f)) {
                ra_.slot_reg.assign(f.slot_ty.size(), std::string());
                ra_.slot_fpidx.assign(f.slot_ty.size(), -1);
                ra_.fp_promoted_slots.clear();
                ra_.fp_promoted_vregs.clear();
            } else {
                assign_slot_regs();
            }

            // 持有引用的槽要按栈槽地址登记，异常 longjmp 跳过本帧时逐个
            // dec。生成器/协程的槽在堆帧里，由帧销毁负责，不走这条路径。
            gc_scan_slot_.assign(f.slot_ty.size(), 0);
            const size_t n_owned =
                std::min(f.slot_owned.size(), f.slot_ty.size());
            // **被提升到寄存器的槽不能进 owned 清单。**
            //
            // 帧记录登记的是栈槽地址，GC / 异常展开从那里读值。槽一旦
            // 提升到寄存器，栈槽里就是旧值（常常是序言清零留下的 0）：
            //   * GC 读到 0 → 不标记 → 对象被提前回收（use-after-free）；
            //   * 异常展开读到 0 → 不 dec → 泄漏。
            //
            // ASan 实测（x_min.py）：s1（u，200 元素列表）被提升到 %r12，
            // 栈槽 48(%rsp) 自序言清零后再没写过。major GC 时读到 0，
            // u 被回收，之后 `index.get` 从已释放的列表取元素得到 -26，
            // 传给 pa_rc_temp 当场 SEGV。
            //
            // 提升槽由 gc_scan_registers 兜底（见下面 frame_.scan 的注释）。
            for (size_t s = 0; s < n_owned; ++s) {
                TypePtr ty = f.slot_ty[s];
                bool unk_ty = !ty || ty->kind == TyKind::Unknown;
                // 0.323：unknown 槽也按 slot_owned 记账（写入点 retain、
                // 出口释放），所以「持有引用」的清单不再只限堆槽。异常
                // 展开时这些槽要按注册表 dec，和堆槽一样登记。
                if (f.slot_owned[s] && (ir_is_heap(ty) || unk_ty) &&
                    ra_.slot_reg[s].empty()) {
                    if (s < gc_scan_slot_.size()) gc_scan_slot_[s] = 1;
                    frame_.owned.push_back(static_cast<int>(s));
                    frame_.owned_unknown.push_back(
                        unk_ty || (s < f.slot_unknown.size() && f.slot_unknown[s]));
                }
            }
            // 借来的 unknown 引用（unknown 形参/未标记 owned 的槽）只登记
            // 给 GC 扫描，异常展开不能释放。提升到 callee-saved 寄存器的
            // 槽不在内存里，由 GC 的寄存器扫描兜住。
            for (size_t s = 0; s < n_owned; ++s) {
                TypePtr ty = f.slot_ty[s];
                bool unk = s < f.slot_unknown.size() && f.slot_unknown[s];
                bool unk_ty = !ty || ty->kind == TyKind::Unknown;
                bool owned = f.slot_owned[s] && (ir_is_heap(ty) || unk_ty);
                if (!owned && (unk || unk_ty) && ra_.slot_reg[s].empty()) {
                    frame_.scan.push_back(static_cast<int>(s));
                    if (s < gc_scan_slot_.size()) gc_scan_slot_[s] = 1;
                }
            }
            // 临时区里可能流过 unknown 值：只有「可能装指针」的帧才登记
            // 临时区，纯 int/float 帧和纯类型化帧一个字节都不扫。
            build_frame_scan_info(f);
        }
        const int rec_entries =
            static_cast<int>(frame_.owned.size() + frame_.scan.size());
        // 记录头 6 个字：prev、n、临时区起点、临时区字数、临时区位图、本帧 CFA。
        const int rec_words =
            (rec_entries == 0 && frame_.scan_words == 0) ? 0 : 6 + rec_entries;
        if (ra_.mir_plan) {
            // MIR 路径不使用 AsmGen 的 vreg 别名/常量/块内临时寄存器状态：
            // 保留上一次分配的结果会让 fallback 发射读到过期寄存器。
            ra_.slot_reg.assign(f.slot_ty.size(), std::string());
            vreg_reg_.clear();
            global_imm_.clear();
            alias_.clear();
            const_val_.clear();
        } else {
            assign_global_vreg_regs();
            assign_block_temp_regs();
        }
        build_fp_liveness();
        // MIR：序言按 RA 用到的 callee-saved 前缀 push，n_saved_regs_ 由计划给出。
        if (ra_.mir_plan) n_saved_regs_ = ra_.mir_plan->alloc.n_gpr;
        // 槽位操作数是缓存好的字符串，偏移依赖帧布局，所以先定型再建缓存。
        frame_.out_bytes = outgoing_bytes(f);
        if (std::getenv("PYADAMAS_FRAME_DBG"))
            std::fprintf(stderr, "[frame] %-32s gen=%d n_saved=%d out=%d slots=%d\n",
                         f.name.c_str(), static_cast<int>(gen_), n_saved_regs_, frame_.out_bytes,
                         n_slots_ + n_vreg_slots_ + rec_words);
        layout_frame(n_slots_ + n_vreg_slots_ + tag_.n_tag_words + rec_words);
        build_operand_caches();
        // 零开销异常（Z2-b2）：预扫本函数的 EH 标记、分配标签。fname 在这里
        // 就要算出来——LSDA 的偏移基准是 FDE 起点（.cfi_startproc 的地址），
        // 而 .LfN 与它之间隔着 .p2align 的填充，不能拿 .LfN 当基准。
        const std::string fname = debug_func_symbol(fi, f.name);
        prepare_eh_plan(f, fname);
        auto t_emit = std::chrono::steady_clock::now();
        alloc_ns_ += std::chrono::duration<double, std::nano>(t_emit - t_alloc).count();
        {
            size_t ninst = 0;
            for (const auto& b : f.blocks) ninst += b.insts.size();
            // 0.952（性能，O(n²) → 线性）：MachFunc 的 items/insts 是**跨函数累积**的，
            // 而这里原来传 `emit_.out.size() + ninst*20 + 256`（size() 是全局字节数），
            // 于是每个函数都按「已输出总量」去 reserve —— 精确 reserve 每次都会
            // 重新分配并拷贝全部已有条目，N 个函数就是 O(N²)。
            // 实测：2000 个平凡函数 asm 19.3s（check 只要 0.03s），而输出体积是线性的；
            // 换成 200 个函数×10 条语句只要 0.21s —— 代价随**函数个数**平方增长。
            // 改成：按**本函数**的指令数估算，且只在容量明显不足时按 2 倍几何增长。
            const size_t need = ninst * 20 + 256;
            if (need > emit_.out.items.capacity() / 2) emit_.out.reserve(need * 2);
        }

        emit_.out += pa_format("\n# ---- {} ({}) ----\n", f.name, type_name(f.ret));
        // PYADAMAS_FN_ALIGN：**对齐必须在 .LfN 之前**（标签是 entry_ref 的
        // 调用目标，见 fn_align_on 注释）；=0 回退到旧布局（标签在前）。
        const bool align_first = fn_align_on();
        if (align_first) emit_.out += "\t.p2align 5\n";
        label(func_label(fi));
        if (dbg_on_) {
            // 函数起点也登记一项：生成器/协程帧只保存 resume 代码地址，
            // 回溯时用它找回函数名。
            std::string start = num_label(".LdbgStart", fi);
            emit_.out += start + ":\n";
            dbg_entries_.push_back({start, fi, 0});
        }
        // 可读的函数别名，供 addr2line / nm / gdb 定位；.LfN 仍是内部跳转名。
        // （fname 在 prepare_eh_plan 之前就算好了，见上面的注释。）
        if (!align_first) emit_.out += "\t.p2align 5\n";
        if (inline_opt_) label(func_label(fi) + "e");  // P0 对齐入口别名（docs/inline-devirt-design.md §2）
        emit_type_func(fname);
        emit_.out += fname + ":\n";
        // CFI（.eh_frame 里的栈展开规则）：从「rsp 指向返回地址」到「帧指针
        // 就位」的每一步都写下来。gdb 的 DWARF 展开器和 libgcc 的
        // _Unwind_Backtrace 都不解析 prologue，只认这张表——缺了它们就
        // 展不过生成出来的帧。运行时 traceback 同样走 CFI（rt_debug.c 用
        // _Unwind_Backtrace 按 .eh_frame 逐帧还原，不依赖帧指针）。
        cfi(".cfi_startproc");
        // 栈对齐自检（PYADAMAS_ALIGN_CHECK=1）。
        //
        // SysV 要求函数入口 rsp ≡ 8 (mod 16)。生成代码里若有间接调用/尾跳
        // 破坏了这个不变量，会在这里 ud2 当场暴露 —— 比等运行时函数里的
        // movaps 崩在别处好定位得多（见 docs/stack-alignment.md）。
        if (std::getenv("PYADAMAS_ALIGN_CHECK")) {
            const std::string aok = fresh_label("alignok");
            line("movq %rsp, %rax");
            line("andl $15, %eax");
            line("cmpl $8, %eax");
            emit_jmp("je", aok);
            line("ud2");
            label(aok);
        }
        // 零开销异常：personality / LSDA 必须落在 .cfi_startproc 与
        // .cfi_endproc 之间。空计划（老路径函数）什么也不发。
        emit_eh_directives_for_current();
        // P3-1b：直调 tag ABI 双入口（发射细节见 backend/tag.cpp）。
        if (func_ptag_words() > 0) emit_ptag_entry(fi);
        // 帧里没有帧指针：CFA 全程由 rsp 定义。prologue 每动一次 sp 就把
        // 偏移记下来，gdb / _Unwind_Backtrace 才能从任意 PC 还原上一层帧。
        // 被保存的寄存器相对 CFA 的偏移不随 push 变化（CFA 也跟着涨）。
        // PYADAMAS_GUARD_SPEC_ENTRY：序言体抽成 lambda，正常入口与函数末尾的
        // 第二入口各调用一次（帧布局 / callee-saved / CFI / 形参落位 / 帧记录
        // 完全相同）。EH 指令、tag 双入口、导入 init 不在其中（全函数一份）。
        auto emit_body_prologue = [&]() {
        frame_.cfa_off = 8;
        if (gen_) {
            emit1(MOp::kPushq, kR15);
            frame_.cfa_off += 8;
            cfi_cfa_offset();
            cfi(".cfi_offset %r15, -16");
            // 生成器/协程 resume 的第一个实参是生成器对象，按 ABI 位置取。
            emit2(MOp::kMovq, arg_reg_i(0), kR15);
        } else {
            for (int i = 0; i < n_saved_regs_; ++i) {
                emit1(MOp::kPushq, mreg_from_name(kSlotRegs()[i]));
                frame_.cfa_off += 8;
                cfi_cfa_offset();
                cfi_offset(kSlotRegs()[i], frame_.cfa_off);
            }
        }
        frame_alloc();
        // P3：tag 区清零（UNK=0 探针回退）。非生成器在常规序言；生成器
        // 这里就是 g.entry 块头——每次 resume 都经过，垃圾 tag 不会跨
        // resume 残留（P3-1b，118/124/128/133 回归钉住）。
        for (int w = 0; w < tag_.n_tag_words; ++w)
            emit_imm(MOp::kMovq, 0, op_mem(kRsp, tag_off(w)));

        if (!gen_) {
            // 非参数变量清零。`x: int` 这种纯声明在 lower 里不生成任何指令，
            // 靠的是「槽初值为 0」，而栈帧里的内存是脏的——不显式清掉就会
            // 读到上一个函数留下的垃圾。参数槽下面马上被实参覆盖，跳过。
            std::vector<bool> is_param(static_cast<size_t>(n_slots_), false);
            for (const auto& p : f.params)
                if (p.slot >= 0 && p.slot < n_slots_) is_param[p.slot] = true;
            std::vector<bool> need_zero;
            const std::vector<bool>* need = nullptr;
            if (opt_ >= 2 && !f.has_handlers) {
                need_zero = slots_needing_zero();
                need = &need_zero;
            }
            for (int s = 0; s < n_slots_; ++s)
                if (!is_param[s] && (!need || (*need)[static_cast<size_t>(s)])) {
                    const MOperand& loc = slot_mop(s);
                    if (loc.kind == MOperandKind::Reg && loc.reg >= kXmm0 && loc.reg <= kXmm15)
                        emit2(MOp::kXorpd, loc, loc);
                    else
                        emit_imm(MOp::kMovq, 0, loc);
                }
            // P3-1b：tag 入口装载形参 tag（%r11==0 → 保持 UNK 回退）。
            // P2（type_tags）：没有带 tag 形参的函数也要清一次侧信道 ——
            // 被调若不读（无 tag 形参），调用点的 stale 值可能被之后的
            // 运行时回调（vthread/生成器 resume）误读；每次进入生成代码
            // 函数都归零，异常展开另在 landing pad / setjmp 返回点清理。
            if (tag_.type_tags && func_ptag_words() == 0) {
                line("movq $0, " + tls_sym("pa_ptag_in"));
                line("movq $0, " + tls_sym("pa_ptag_len"));
            }
            if (func_ptag_words() > 0) emit_ptag_param_load();

            // 形参落位
            std::vector<TypePtr> ptypes;
            ptypes.reserve(f.params.size());
            for (auto& p : f.params) ptypes.push_back(p.ty);
            auto locs = classify(ptypes);
            for (size_t i = 0; i < f.params.size(); ++i) {
                const auto& p = f.params[i];
                const auto& l = locs[i];
                if (l.stack_off >= 0) {
                    // 栈上实参在返回地址上面：rsp + 帧长 + 8 + 偏移。
                    emit2(MOp::kMovq, op_mem(kRsp, frame_.bytes + 8 + l.stack_off), kRax);
                    move_to(slot_mop(p.slot), mreg_operand(kRax));
                } else if (l.fp) {
                    emit2(MOp::kMovsd, static_cast<MReg>(kXmm0 + l.reg), slot_mop(p.slot));
                } else {
                    move_to(slot_mop(p.slot), mreg_operand(mreg_from_name(arg_reg_i(l.reg))));
                }
            }

            // 有捕获的函数从 %r10 拿闭包环境；调用方在 call 前设置。
            if (f.env_slot >= 0) emit2(MOp::kMovq, kR10, slot_mop(f.env_slot));

            // 压帧记录。槽地址在 %rsp 上是固定的（rsp 全程不动），异常
            // 展开时按地址读最新值即可；正常返回由 emit_epilogue 弹栈。
            if (rec_words > 0) {
                frame_rec_ = true;
                line("movq " + tls_sym("pa_frame_top") + ", %rax");
                emit2(MOp::kMovq, kRax, rec_mem(0));
                emit_imm(MOp::kMovq, static_cast<int64_t>(rec_entries), rec_mem(1));
                if (frame_.scan_words > 0) {
                    // 临时区从第一个 vreg 槽开始，往高地址扫 scan_words 个字。
                    emit2(MOp::kLeaq, op_mem(kRsp, vreg_slot_off(0)), kRax);
                    emit2(MOp::kMovq, kRax, rec_mem(2));
                } else {
                    emit_imm(MOp::kMovq, static_cast<int64_t>(0), rec_mem(2));
                }
                emit_imm(MOp::kMovq, static_cast<int64_t>(frame_.scan_words), rec_mem(3));
                if (!frame_.scan_mask.empty()) {
                    // 位图是静态只读数据，地址编译期就能定。
                    emit2(MOp::kLeaq, op_mem_sym(num_label(".Lscanmask", fi), "%rip"), kRax);
                    emit2(MOp::kMovq, kRax, rec_mem(4));
                } else {
                    emit_imm(MOp::kMovq, static_cast<int64_t>(0), rec_mem(4));
                }
                int ri = 6;
                for (size_t i = 0; i < frame_.owned.size(); ++i, ++ri) {
                    emit2(MOp::kLeaq, smem_mop(frame_.owned[i]), kRax);
                    // 低位标记：该槽可能装着非堆值，展开时走注册表释放。
                    if (frame_.owned_unknown[i]) line("orq $1, %rax");
                    emit2(MOp::kMovq, kRax, rec_mem(ri));
                }
                for (int s : frame_.scan) {
                    emit2(MOp::kLeaq, smem_mop(s), kRax);
                    // bit1：只给 GC 扫描，异常展开不释放。
                    line("orq $2, %rax");
                    emit2(MOp::kMovq, kRax, rec_mem(ri++));
                }
                // 本帧 CFA（= rsp + frame_.bytes + 8，与 .cfi_def_cfa 同一口径）：
                // 表驱动展开在 phase 2 的 handler 帧人格调用里按它批量释放更深
                // 帧的记录，所以必须在进链之前写好。
                emit2(MOp::kLeaq, op_mem(kRsp, frame_.bytes + 8), kRax);
                emit2(MOp::kMovq, kRax, rec_mem(5));
                emit2(MOp::kLeaq, rec_mem(0), kRax);
                line("movq %rax, " + tls_sym("pa_frame_top"));
            }
        }
        };
        emit_body_prologue();

        // 被导入模块的 init：先把自己的全局根表交给 GC，再跑顶层代码。
        if (!m_->is_entry && fi == m_->entry) {
            // 根表指针也是实参：Win64 的最内层实参寄存器是 %rcx。
            emit2(MOp::kLeaq, op_mem_sym(roots_label(), "%rip"), arg_reg_i(0));
            emit_imm(MOp::kMovq, static_cast<int64_t>(local_global_count()), arg_reg_i(1));
            spill_fp_slots();
            line("call pa_gc_add_roots");
            reload_fp_slots();
        }

        // 循环头对齐：热循环的入口落在 16 字节边界上，取指和分支预测
        // 都更稳定。回边目标就是循环头，不需要额外的支配分析。
        std::vector<bool> loop_header(f.blocks.size(), false);
        for (size_t bi = 0; bi < f.blocks.size(); ++bi) {
            const auto& blk = f.blocks[bi];
            if (blk.insts.empty()) continue;
            const Inst& term = blk.insts.back();
            auto mark = [&](int t) {
                if (t >= 0 && t <= static_cast<int>(bi) && t < static_cast<int>(f.blocks.size()))
                    loop_header[static_cast<size_t>(t)] = true;
            };
            if (term.op == IrOp::Jump) mark(term.target);
            else if (term.op == IrOp::Branch) {
                mark(term.target);
                mark(term.target2);
            }
        }
        // PYADAMAS_ALIGN_COND（默认开，=0 回退到旧行为）：**只对齐以条件分支
        // 结尾的候选块。**
        //
        // 上面「回边目标即循环头」是廉价近似（注释也写明不做支配分析）：它会把
        // 循环体内被后向跳转命中的 continue/收敛块也标成「循环头」。这类块常常
        // 是上一块条件分支的 fall-through 落点 —— 对齐填充因此落在**执行路径**
        // 上，每轮白跑。nqueens 的 for.incr（continue 落点）实测每轮 3 条 nop，
        // 7,188,128 轮 × 3 = 21.6M 指令，占全程序 7.9% Ir。
        //
        // 真正的循环头以循环条件结尾（Branch）：填充只在跳入时被跳过、不执行，
        // 同时保住热循环入口的 32B 对齐（反例实测：把热循环头的对齐也去掉，
        // uop cache 命中变差，nqueens 墙钟 −11%，Ir 少了也没用）。
        // 判据纯 IR 结构（块终止指令 + 前驱 fall-through 关系），与程序无关。
        // PYADAMAS_BLOCK_LAYOUT：基本块发射顺序重排（默认开，=0 回退）。
        // 布局只改「块按什么顺序发射」；终止指令的 fall-through 判据统一从
        // 「IR 下一块」改成「发射顺序下一块」（layout_next_）。回退/无收益
        // （order 为空）时 layout_next_[b] = b + 1，与旧行为逐字节相同。
        std::vector<int> emit_order;
        BlockLayoutPlan layout_plan;
        bool layout_reordered = false;
        {
            const size_t nb = f.blocks.size();
            if (opt_ >= 2 && !ra_.mir_plan) layout_plan = compute_block_layout_plan(f);
            if (layout_plan.order.size() != nb) {
                emit_order.resize(nb);
                for (size_t i = 0; i < nb; ++i) emit_order[i] = static_cast<int>(i);
            } else {
                emit_order = std::move(layout_plan.order);
                layout_reordered = true;
            }
            layout_next_.assign(nb, -1);
            for (size_t i = 0; i + 1 < nb; ++i)
                layout_next_[static_cast<size_t>(emit_order[i])] = emit_order[i + 1];
        }
        // R26：热循环尾块地址稳定化（PYADAMAS_ALIGN_TAIL）。
        //
        // 尾块 = 含自然回边、且回边目标是被判定的热循环头的块；循环体尺寸一
        // 变它的地址就漂移，nqueens 反复因此「Ir 降但墙钟升」（R25 §3 的
        // IDX_MEMCMP、R26 的 list data 指针提升都是同一现象）。给它做固定边界
        // 对齐后，尾块与回边地址只取决于对齐、不再随循环体长度漂移。
        //
        // 对齐点前移到「紧邻的、以 jump 落到尾块的循环收尾块」：这样填充与跳板
        // 落在**继续路径**上（每轮一次的条件不成立跳板），而不是落在每轮都走
        // 的回边路径上 —— 后者会每次迭代多付一条 jmp（nqueens 实测 +10M Ir）。
        // 只在**本函数被 list data 指针提升改过**时才做尾块对齐：地址稳定化
        // 是为「循环体尺寸变了、尾块跟着漂」配套的；没被动过的函数不做任何
        // 填充，默认产物逐字节不变（12 基准里除 nqueens 外全部相同）。
        const int tail_level =
            (layout_reordered && !f.slot_data_cache.empty()) ? align_tail_level() : 0;
        std::vector<char> tail_align_block;
        if (tail_level > 0 && layout_plan.backedge_src.size() == f.blocks.size()) {
            tail_align_block.assign(f.blocks.size(), 0);
            auto hot_hdr = [&](int tgt) {
                return tgt >= 0 &&
                       static_cast<size_t>(tgt) < layout_plan.hot_loop_header.size() &&
                       layout_plan.hot_loop_header[static_cast<size_t>(tgt)] != 0;
            };
            for (size_t k = 0; k < emit_order.size(); ++k) {
                const int bi = emit_order[k];
                if (bi < 0 || static_cast<size_t>(bi) >= f.blocks.size() ||
                    !layout_plan.backedge_src[static_cast<size_t>(bi)])
                    continue;
                const Block& tblk = f.blocks[static_cast<size_t>(bi)];
                if (tblk.insts.empty()) continue;
                const Inst& tt = tblk.insts.back();
                bool to_hot = false;
                if (tt.op == IrOp::Jump) {
                    to_hot = hot_hdr(tt.target);
                } else if (tt.op == IrOp::Branch) {
                    to_hot = hot_hdr(tt.target) || hot_hdr(tt.target2);
                }
                if (!to_hot) continue;
                int target = bi;
                if (k > 0) {
                    const int pb = emit_order[k - 1];
                    if (pb >= 0 && static_cast<size_t>(pb) < f.blocks.size() &&
                        !layout_plan.backedge_src[static_cast<size_t>(pb)]) {
                        const Block& pblk = f.blocks[static_cast<size_t>(pb)];
                        if (!pblk.insts.empty()) {
                            const Inst& pt = pblk.insts.back();
                            if (pt.op == IrOp::Jump && pt.target == bi) target = pb;
                        }
                    }
                }
                tail_align_block[static_cast<size_t>(target)] = 1;
            }
        }
        // 热自然循环头对齐提示（PYADAMAS_ALIGN_HOTLOOP，默认开）。
        const bool align_hotloop = align_hotloop_on() && layout_reordered &&
                                   layout_plan.hot_loop_header.size() == f.blocks.size();
        // PYADAMAS_GUARD_CHAIN（opt-in，默认关）：守卫链融合发射计划。不改 IR/CFG，
        // 只在发射期把「纯计算前导块 + ilv.chk 检查链」当一个虚拟块重新调度；
        // 计划无效（判据不成立/开关关）时发射路径与基线逐字节相同。
        GuardChainPlan guard_chain;
        const bool guard_chain_ok = plan_guard_chain(f, emit_order, &guard_chain);
        if (!layout_reordered && align_cond_on()) {
            for (size_t bi = 1; bi < f.blocks.size(); ++bi) {
                if (!loop_header[bi]) continue;
                const auto& blk = f.blocks[bi];
                // 以条件分支结尾：保留对齐（真正的循环头形态）。
                if (!blk.insts.empty() && blk.insts.back().op == IrOp::Branch) continue;
                // 只有「上一块会顺序落入本块」时填充才会被执行；此时跳过对齐。
                const auto& prev = f.blocks[bi - 1];
                if (prev.insts.empty()) {
                    loop_header[bi] = false;
                    continue;
                }
                const Inst& pt = prev.insts.back();
                if (pt.op == IrOp::Branch &&
                    (pt.target == static_cast<int>(bi) || pt.target2 == static_cast<int>(bi)))
                    loop_header[bi] = false;
            }
        }
        // 0.952：**递归栈守卫**。深递归原来直接 SIGSEGV；序言里比较 %rsp 与
        // 运行期的 pa_stack_floor（RLIMIT_STACK - 256KB），越界抛 RecursionError。
        // R27 PYADAMAS_GUARD_COLD（默认开；=0 逐字节回退）：热路径守卫 = 安全
        // fall-through + 越界跳到函数末尾冷块。旧形态 `jae 1f` 是每次调用都
        // taken 的条件跳转（跳过内联 call）；冷块形态发不 taken 的 jb 并把
        // call 移出热路径，语义不变（越界仍调 pa_recursion_guard）。
        // 只给**自递归函数**（IR 有 call.direct 指向自己）：递归调用的守卫
        // 分支最热，收益集中在这里；其余函数序言逐字节不变（无地址风险）。
        struct GuardCold { std::string cold, ok; };
        std::vector<GuardCold> guard_cold;
        auto self_rec = [&]() -> bool {
            if (!guard_cold_on()) return false;
            for (const Block& gb : f.blocks)
                for (const Inst& gin : gb.insts)
                    if (gin.op == IrOp::CallDirect && gin.idx == fi) return true;
            return false;
        };
        const bool cold_guard = self_rec();
        auto emit_stack_guard = [&]() {
            if (f.blocks.empty()) return;
            if (cold_guard) {
                GuardCold g{fresh_label("gdc"), fresh_label("gdo")};
                line("cmpq pa_stack_floor(%rip), %rsp");
                line("jb " + g.cold);
                label(g.ok);
                guard_cold.push_back(std::move(g));
                return;
            }
            // 数字标号 1f 是 gas 的局部标号，可在同一函数里重复使用。
            line("cmpq pa_stack_floor(%rip), %rsp");
            line("jae 1f");
            line("call pa_recursion_guard");
            line("1:");
        };
        emit_stack_guard();
        // P-A MIR：计划就绪时整函数体由 MIR 发射（块标签/终止指令自带），
        // 否则逐字节走原 AsmGen 路径。
        if (ra_.mir_plan) {
            emit_mir_body();
        } else {
            for (size_t k = 0; k < emit_order.size(); ++k) {
                const int bi = emit_order[k];
                cur_block_ = bi;
                // 重排后：上一块若按 fall-through 落进本块，对齐填充会落在
                // 执行路径上（R10 ALIGN_COND 同一问题的推广）→ 本块不填充。
                bool prev_falls = false;
                if (layout_reordered && k > 0) {
                    const int pb = emit_order[k - 1];
                    if (pb >= 0 && static_cast<size_t>(pb) < layout_next_.size() &&
                        layout_next_[static_cast<size_t>(pb)] == bi) {
                        const Block& pbk = f.blocks[static_cast<size_t>(pb)];
                        if (pbk.insts.empty()) {
                            prev_falls = true;
                        } else {
                            const Inst& pt = pbk.insts.back();
                            if (pt.op == IrOp::Jump) {
                                prev_falls = pt.target == bi;
                            } else if (pt.op == IrOp::Branch) {
                                prev_falls = pt.target == bi || pt.target2 == bi;
                            } else if (is_terminator(pt)) {
                                // Return / 生成器终止 / 不返回的运行时调用：
                                // 控制不落到下一块，对齐填充不可达。
                                prev_falls = false;
                            } else {
                                prev_falls = true;
                            }
                        }
                    }
                }
                // 32 字节（DSB uop 缓存的窗口粒度）：16 字节对齐只稳定取指，
                // 上游代码尺寸变化仍会把热循环的 uop 挤出 DSB（obj_dispatch
                // 实测 MITE uops +176M、cycles +9%）；32 字节对齐后大部分恢复。
                // 64 字节无进一步收益（DSB 组冲突不由入口对齐 alone 解决）。
                // 融合链整体在 guard 块位置发射；链里的检查块没有链外前驱，
                // 不发射（否则会出现不可达的重复指令）。
                if (guard_chain_ok && bi == guard_chain.next_real &&
                    guard_chain.tail == bi && !prev_falls)
                    prev_falls = true;  // 融合序列末尾会顺序落入本块
                // PYADAMAS_ALIGN_HOTLOOP（默认开，=0 逐字节回退）：真自然循环头
                // 的 64B 地址稳定化。顺序落入时在块首补一条显式 jmp 跳板跨过对齐
                // 填充，填充因此不在执行路径上（否则每次进入循环都要白跑一遍），
                // 代价是循环入口多 1 条 jmp。若这个 fall-through 本身是自然回边
                // （latch 直接落进 header），对齐会把填充塞进每轮路径 → 放弃对齐，
                // 保住布局省下的那条回边 jmp。
                bool hot_align = false;
                bool hot_align_blocked = false;
                // R26：热循环尾块对齐（计划在上面的发射序确定后一次算好）。
                const bool tail_align =
                    bi >= 0 && static_cast<size_t>(bi) < tail_align_block.size() &&
                    tail_align_block[static_cast<size_t>(bi)] != 0;
                // 触发条件再收紧一层：只在**本函数真的发生了守卫链融合**时对齐。
                // 融合是「热循环前面代码尺寸突变」的根源；无条件给所有循环头
                // 对齐实测是赌博（collatz 热循环从好地址挪到坏地址，墙钟 −25%），
                // 所以默认产物（GUARD_CHAIN 默认关）逐字节不变，只有 opt-in 的
                // 融合路径才附带地址稳定化。
                if (guard_chain_ok && align_hotloop && bi >= 0 &&
                    static_cast<size_t>(bi) < layout_plan.hot_loop_header.size() &&
                    layout_plan.hot_loop_header[static_cast<size_t>(bi)]) {
                    // 融合守卫链吞掉的检查块不发射标签，不能对齐（否则 jmp 目标
                    // 是不存在的标签）。
                    const bool skipped =
                        guard_chain_ok && static_cast<size_t>(bi) < guard_chain.skip.size() &&
                        guard_chain.skip[static_cast<size_t>(bi)];
                    if (!skipped) {
                        hot_align = true;
                        if (prev_falls && k > 0) {
                            const int pb = emit_order[k - 1];
                            if (pb >= 0 &&
                                static_cast<size_t>(pb) < layout_plan.backedge_src.size() &&
                                layout_plan.backedge_src[static_cast<size_t>(pb)])
                                hot_align_blocked = true;
                        }
                    }
                }
                if (tail_align) {
                    if (prev_falls) emit_jmp(MOp::kJmp, block_label(bi));
                    line(pa_format(".p2align {}", tail_level));
                } else if (hot_align && !hot_align_blocked) {
                    if (prev_falls) emit_jmp(MOp::kJmp, block_label(bi));
                    line(".p2align 6");
                } else if (loop_header[static_cast<size_t>(bi)] &&
                           (!layout_reordered || !prev_falls)) {
                    line(".p2align 5");
                }
                if (guard_chain_ok && bi == guard_chain.guard) {
                    label(block_label(bi));
                    emit_guard_chain(f, guard_chain);
                    continue;
                }
                if (guard_chain_ok && static_cast<size_t>(bi) < guard_chain.skip.size() &&
                    guard_chain.skip[static_cast<size_t>(bi)])
                    continue;
                label(block_label(bi));
                gen_block(f.blocks[static_cast<size_t>(bi)]);
            }
        }

        // 重排后「最后发射的块」才决定会不会掉出函数末尾（旧实现两者相同）。
        const int last_bi = emit_order.empty() ? -1 : emit_order.back();
        bool empty_func = last_bi < 0 || f.blocks[static_cast<size_t>(last_bi)].insts.empty();
        if (empty_func || !f.blocks[static_cast<size_t>(last_bi)].terminated()) {
            // 正常路径不会走到这里，除非 lower 漏了终止指令
            line("xorl %eax, %eax");
            emit_epilogue();
        }
        // ── PYADAMAS_GUARD_SPEC_ENTRY：守卫第二入口 ─────────────────────
        // IR 侧（opt/intloop_bce.cpp）在函数末尾追加了「精简守卫」块，并把
        // 热副本里已证的自调用点标成 imm=1。这里发射第二入口：对齐标签 +
        // 一份与正常入口逐字节相同的序言（帧布局 / callee-saved / CFI / 形参
        // 落位 / 帧记录同构）+ 递归栈守卫 + 跳到精简守卫块。热循环体全函数
        // 只有一份、地址与基线相同，因此没有 R16 克隆体的 DSB/布局回退。
        // 限制：tag ABI / MIR / 生成器不走（gen_call_direct 用同一组判据，
        // 那种情况调用点仍走正常入口，语义不变）。导入 init 不在序言副本里 —
        // 第二入口只可能被本函数体内的自调用命中，那时正常入口已跑过 init。
        if (f.alt_entry_block != 0 && !ra_.mir_plan && !gen_ && !tag_.tags_enabled) {
            int alt_bi = -1;
            for (size_t bi = 0; bi < f.blocks.size(); ++bi)
                if (f.blocks[bi].id == f.alt_entry_block) {
                    alt_bi = static_cast<int>(bi);
                    break;
                }
            if (alt_bi >= 0) {
                emit_.out += "\t.p2align 5\n";
                label(num_label(".Lgs", fi));
                // CFI：把展开规则从「函数体」状态拉回「函数入口」状态（正常
                // 入口在 .cfi_startproc 处就是这个状态；尾声的
                // .cfi_restore_state 之后又回到函数体状态）。
                for (int i = 0; i < n_saved_regs_; ++i) cfi_restore(kSlotRegs()[i]);
                frame_.cfa_off = 8;
                cfi_cfa_offset();
                emit_body_prologue();
                emit_stack_guard();
                emit_jmp(MOp::kJmp, block_label(alt_bi));
            }
        }
        // 栈守卫冷块：函数体（含第二入口）发完再发，不占热路径取指窗口；
        // 此处 CFI 状态 = 序言完成后的函数体状态，与冷块实际 rsp 一致。
        for (const GuardCold& g : guard_cold) {
            label(g.cold);
            line("call pa_recursion_guard");
            emit_jmp(MOp::kJmp, g.ok);
        }
        if (dbg_on_) {
            std::string end = num_label(".LdbgEnd", fi);
            emit_.out += end + ":\n";
            dbg_entries_.push_back({end, -1, 0});
        }
        cfi(".cfi_endproc");
        emit_size_func(fname);
        if (!frame_.scan_mask.empty()) {
            // 临时区位图：只读静态数据，运行时按位决定扫哪些字。
            // 0.738：.pushsection/.popsection 是 ELF as 扩展，COFF（Win64）不接受；
            // 那边退化成「切到 .rdata 再切回 .text」。
            if (gnu_cfi()) {
                emit_.out += "\t.pushsection .rodata\n\t.align 8\n";
            } else {
                emit_.out += "\t.section .rdata,\"dr\"\n\t.align 8\n";
            }
            emit_.out += pa_format(".Lscanmask{}:\n", fi);
            for (uint64_t w : frame_.scan_mask)
                emit_.out += pa_format("\t.quad 0x{:016x}\n", w);
            if (gnu_cfi()) {
                emit_.out += "\t.popsection\n";
            } else {
                emit_.out += "\t.text\n";
            }
        }
        emit_ns_ += std::chrono::duration<double, std::nano>(
                        std::chrono::steady_clock::now() - t_emit)
                        .count();
    }

// R27 PYADAMAS_APPEND_KIND：找出「创建即 elem_kind==1、之后只会被 heap==1
// 的 append 写」的局部 list 槽。这些槽的 elem_kind 恒为 1（运行时
// pa_list_append 在 kind == heap 时不做种类维护），append 内联快路径的
// kind 守卫可以整条删掉。判据纯 IR 结构、fail-closed：
//   ① 槽恰好两次 StoreSlot：一次来自 list.new(_, kind=1)，一次是出口清零
//     （ConstInt 0）；其它写 → 不可信；
//   ② list.new 的结果 vreg 除了这次 store 之外没有别的消费（不逃逸）；
//   ③ 槽的每次 load 只被 append(heap 实参 == 1) 的接收者 / join / rc_dec
//     消费，其它消费（set/sort/传参/…)→ 不可信。
// 关掉 APEND_KIND 时直接返回，产物逐字节回退。
void AsmGen::compute_trusted_append_slots(const IRFunction& f) {
    trusted_append_slot_.assign(f.slot_ty.size(), 0);
    const int ns = static_cast<int>(f.slot_ty.size());
    if (ns == 0 || !append_kind_on()) return;
    const size_t uns = static_cast<size_t>(ns);
    std::vector<int> n_create(uns, 0);
    std::vector<char> bad_store(uns, 0);
    std::vector<int> create_kind(uns, -2);
    std::vector<char> bad(uns, 0);
    // 0) list.new 结果被非 store.slot 消费（逃逸）→ 创建结果不可信。
    std::vector<char> new_escaped(vreg_def_.size(), 0);
    auto note_operand = [&](VReg r, const Inst& x) {
        const Inst* d = vreg_def_inst(r);
        if (d == nullptr ||
            !((d->op == IrOp::CallRt && static_cast<RtFn>(d->imm) == RtFn::ListNew) ||
              d->op == IrOp::MakeList))
            return;
        if (x.op != IrOp::StoreSlot || x.a != r)
            new_escaped[static_cast<size_t>(r)] = 1;
    };
    for (const auto& bb : f.blocks)
        for (const auto& x : bb.insts) {
            if (x.a != kNoReg) note_operand(x.a, x);
            if (x.b != kNoReg) note_operand(x.b, x);
            if (x.c != kNoReg) note_operand(x.c, x);
            for (VReg r : x.args) note_operand(r, x);
        }
    // 1) 槽的写：恰好一次创建（list.new(_, 1)）+ 其余只允许 ConstInt 0 清零。
    for (const auto& bb : f.blocks)
        for (const auto& x : bb.insts) {
            if (x.op != IrOp::StoreSlot || x.idx < 0 || x.idx >= ns) continue;
            const Inst* d = vreg_def_inst(x.a);
            if (d != nullptr && d->op == IrOp::MakeList) {
                // 空列表/列表字面量：创建种类就是 Inst::imm（与 gen_make_list
                // 传给 pa_list_new 的 elem_kind 同源）。
                ++n_create[static_cast<size_t>(x.idx)];
                if (static_cast<size_t>(d->dst) < new_escaped.size() &&
                    new_escaped[static_cast<size_t>(d->dst)])
                    bad[static_cast<size_t>(x.idx)] = 1;
                create_kind[static_cast<size_t>(x.idx)] = static_cast<int>(d->imm);
            } else if (d != nullptr && d->op == IrOp::CallRt &&
                       static_cast<RtFn>(d->imm) == RtFn::ListNew &&
                       d->args.size() >= 2) {
                ++n_create[static_cast<size_t>(x.idx)];
                if (static_cast<size_t>(d->dst) < new_escaped.size() &&
                    new_escaped[static_cast<size_t>(d->dst)])
                    bad[static_cast<size_t>(x.idx)] = 1;
                const Inst* k = vreg_def_inst(d->args[1]);
                if (k != nullptr && k->op == IrOp::ConstInt)
                    create_kind[static_cast<size_t>(x.idx)] = static_cast<int>(k->imm);
                else
                    bad[static_cast<size_t>(x.idx)] = 1;
            } else if (d != nullptr && d->op == IrOp::ConstInt && d->imm == 0) {
                // 出口清零：允许
            } else {
                bad_store[static_cast<size_t>(x.idx)] = 1;
            }
        }
    // 2) 槽的 load 消费白名单。
    for (const auto& bb : f.blocks)
        for (const auto& x : bb.insts) {
            auto check = [&](VReg r) {
                if (r == kNoReg) return;
                const Inst* ld = vreg_def_inst(r);
                if (ld == nullptr || ld->op != IrOp::LoadSlot) return;
                if (ld->idx < 0 || ld->idx >= ns) return;
                const size_t s = static_cast<size_t>(ld->idx);
                if (x.op == IrOp::CallRt) {
                    const RtFn fn = static_cast<RtFn>(x.imm);
                    if (fn == RtFn::ListAppend && !x.args.empty() && x.args[0] == r) {
                        const Inst* h =
                            x.args.size() > 2 ? vreg_def_inst(x.args[2]) : nullptr;
                        if (h == nullptr || h->op != IrOp::ConstInt || h->imm != 1)
                            bad[s] = 1;
                        return;
                    }
                    if (fn == RtFn::StrMethod && x.args.size() > 2) {
                        // pa_str_method(sep, op, parts, ...)：parts 在 args[2]。
                        const Inst* opi = vreg_def_inst(x.args[1]);
                        bool used = false;
                        for (VReg a : x.args)
                            if (a == r) { used = true; break; }
                        if (used && opi != nullptr && opi->op == IrOp::ConstInt &&
                            (opi->imm == static_cast<int64_t>(StrOp::Join) ||
                             opi->imm == static_cast<int64_t>(StrOp::JoinOwn))) {
                            return;
                        }
                        bad[s] = 1;
                        return;
                    }
                    if (fn == RtFn::RcDec || fn == RtFn::RcDecUnknown) return;
                }
                bad[s] = 1;
            };
            if (x.a != kNoReg) check(x.a);
            if (x.b != kNoReg) check(x.b);
            if (x.c != kNoReg) check(x.c);
            for (VReg r : x.args) check(r);
        }
    // 3) 判定。
    for (int s = 0; s < ns; ++s) {
        if (n_create[static_cast<size_t>(s)] != 1) continue;
        if (create_kind[static_cast<size_t>(s)] != 1) continue;
        if (bad_store[static_cast<size_t>(s)]) continue;
        if (bad[static_cast<size_t>(s)]) continue;
        TypePtr ty = f.slot_ty[static_cast<size_t>(s)];
        if (!ty || ty->kind != TyKind::List) continue;
        trusted_append_slot_[static_cast<size_t>(s)] = 1;
    }
}

// ── 基本块 ──────────────────────────────────────────────────
    //
    // 别名只在块内有效，块边界一律清空——跨块的值永远走栈槽，所以
    // 不需要在块之间传播任何状态，也就不可能读到过期的寄存器。
void AsmGen::gen_block(const Block& b) {
        alias_.clear();
        const_val_.clear();

        // 向量化前奏（PYADAMAS_VECT 门控，默认开；0.480 起只剩通用路径）：
        // 匹配到可数循环的 map/reduction → 发「守卫 + 向量循环 + 跳标量尾」，
        // 随后照常发射原标量指令作尾循环/fallback；masked divergence 形状由
        // try_vect_loop 内部转到 backend/masked.cpp。不匹配零字节。
        try_vect_loop(b);

        // 预扫描：每个变量槽在本块内被 store 的位置，以及每个 vreg
        // 第一次被读的位置。LoadSlot 的别名只在「读之后、第一次赋值之前」
        // 成立；第一次赋值之后别名会读到新值。
        block_stores_.clear();
        block_use_.reset_first_use();
        for (int i = 0; i < static_cast<int>(b.insts.size()); ++i) {
            const Inst& in = b.insts[i];
            if (in.op == IrOp::StoreSlot) block_stores_[in.idx].push_back(i);
            VReg ops[3] = {in.a, in.b, in.c};
            for (VReg r : ops) block_use_.mark_first_use(r, i);
            for (VReg r : in.args) block_use_.mark_first_use(r, i);
        }

        // 每条指令执行后仍存活的浮点提升槽（live-after），调用点只保存
        // 这些槽。从块末尾倒推，遇到 store 清位、load 置位。
        //
        // **别名 load 的 use 点也是槽寄存器的一次读。**
        //
        // gen_load_slot 对「单次使用 + 块内 + 读后无赋值」的 load 不发
        // 指令，直接把 vreg 别名到槽寄存器。于是这个值在寄存器里一直活到
        // vreg 的**使用点**，而槽级活跃性只看见 load 那一点：s = s + f(x)
        // 的 load 在调用前、真正 readsd 在调用后，调用点掩码因此漏掉累加器，
        // 被调用者（自己也用 xmm8-15 提升）踩掉 —— 0.314 的 N19a：
        // det4(单位阵) 静默算成 0.0。这里把别名 vreg 的使用点补成一次读，
        // 位在「使用点之前、最近一次 store 之后」整段置位（store 仍清位，
        // 因为 store 会重写寄存器）。块内没有别名的 load 不置位。
        std::vector<uint8_t> fp_after;
        if (!ra_.fp_promoted_slots.empty() && !ra_.fp_live_off &&
            cur_block_ >= 0 && static_cast<size_t>(cur_block_) < ra_.fp_live_out.size()) {
            const size_t kf = ra_.fp_promoted_slots.size();
            fp_after.assign(b.insts.size() * kf, 0);
            std::vector<uint8_t> fp_alias_use(b.insts.size() * kf, 0);
            for (int k = 0; k < static_cast<int>(b.insts.size()); ++k) {
                const Inst& x = b.insts[static_cast<size_t>(k)];
                if (x.op != IrOp::LoadSlot || x.dst == kNoReg) continue;
                if (x.idx < 0 || x.idx >= static_cast<int>(ra_.slot_fpidx.size()))
                    continue;
                const int fi = ra_.slot_fpidx[static_cast<size_t>(x.idx)];
                if (fi < 0 || static_cast<size_t>(fi) >= kf) continue;
                // 别名只发生在单次使用上；跨块值/多次使用的值，load
                // 会真的写寄存器或内存，寄存器此后无人读。
                if (x.dst >= use_count_.size() || use_count_[x.dst] != 1 ||
                    cross_block_[x.dst])
                    continue;
                const int us = block_use_.first_use(x.dst);
                if (us < 0 || us <= k) continue;
                // 使用点前有对该槽的赋值 → gen_load_slot 判定 clobbered，
                // 不会别名（真的发了一次 mov），寄存器此后无人读。
                auto stv = block_stores_.find(x.idx);
                if (stv != block_stores_.end()) {
                    auto it = std::upper_bound(stv->second.begin(),
                                               stv->second.end(), k);
                    if (it != stv->second.end() && *it < us) continue;
                }
                fp_alias_use[static_cast<size_t>(us) * kf +
                             static_cast<size_t>(fi)] = 1;
            }
            std::vector<uint8_t> cur = ra_.fp_live_out[static_cast<size_t>(cur_block_)];
            for (int k = static_cast<int>(b.insts.size()) - 1; k >= 0; --k) {
                const size_t row = static_cast<size_t>(k) * kf;
                std::memcpy(&fp_after[row], cur.data(), kf);
                for (size_t j = 0; j < kf; ++j)
                    if (fp_alias_use[row + j]) cur[j] = 1;
                const Inst& x = b.insts[static_cast<size_t>(k)];
                if (x.idx >= 0 && x.idx < static_cast<int>(ra_.slot_fpidx.size())) {
                    int fi = ra_.slot_fpidx[static_cast<size_t>(x.idx)];
                    if (fi >= 0 && static_cast<size_t>(fi) < kf) {
                        if (x.op == IrOp::StoreSlot)
                            cur[static_cast<size_t>(fi)] = 0;
                        else if (x.op == IrOp::LoadSlot)
                            cur[static_cast<size_t>(fi)] = 1;
                    }
                }
            }
        }

        size_t forwarded_load = b.insts.size();
        bool forward_to_receiver = false;
        // R27 SLOT_FWD(2)：本块内要转发掉的那个 load.slot 的指令下标
        // （由融合掉 store 的那次迭代设置，下一次迭代消费）。
        size_t fwd_load_at = b.insts.size();
        size_t i = 0;
        while (i < b.insts.size()) {
            const Inst& in = b.insts[i];
            dst_loc_.clear();

            // R27 SLOT_FWD(2)：上一条 store.slot 的值仍在 %rax（见下面
            // fused_slot 的设置条件），紧跟的 load.slot 同槽 → 别名到 %rax，
            // 省掉一次槽装载。值的唯一使用点是紧邻的 Cmp（已在校验时确认）。
            if (i == fwd_load_at) {
                set_loc(in.line);
                comment_inst(in);
                alias_[in.dst] = "%rax";
                ++i;
                continue;
            }

            cur_pos_ = static_cast<int>(i);
            if (i == forwarded_load) {
                set_loc(in.line);
                comment_inst(in);
                if (forward_to_receiver) alias_[in.dst] = arg_reg_i(0);
                ++i;
                continue;
            }

            // R26 PYADAMAS_LEN_CMP（默认开）：len(x) 结果只被紧邻 Cmp 读 →
            // 整条 Len 不发，vreg 别名到长度自己的内存操作数 (%base)，Cmp
            // 直接 cmpq (%base), reg（省掉「装机 + 读长度 + 落 vreg 槽」三条）。
            if (i + 1 < b.insts.size() && try_emit_len_cmp_fwd(in, b.insts[i + 1])) {
                ++i;
                continue;
            }

            // PYADAMAS_INT_TESTFUSE（默认开）：`x & M` / `x % 2^k` 的零值判定，
            // 或 R21 的 `(x % d) == 0`（d>1 奇数、x 可证非负）整除判定：Bin、
            // Cmp、Branch 三条合成「testq / 乘模逆 + 条件跳转」。判据与两种形态
            // 的数学依据见 fuse.cpp 的 zero_test_plan。整组在同一次循环里消费，
            // 不跨迭代留状态。
            {
                VReg zt_src = kNoReg;
                int64_t zt_mask = 0;
                uint64_t zt_inv = 0, zt_bound = 0;
                const int zt_kind =
                    (i + 2 < b.insts.size() &&
                     can_fuse_branch(b.insts[i + 1], b.insts[i + 2]))
                        ? zero_test_plan(in, b.insts[i + 1], &zt_src, &zt_mask, &zt_inv,
                                         &zt_bound)
                        : 0;
                if (zt_kind != 0) {
                    const Inst& cmp = b.insts[i + 1];
                    const Inst& br = b.insts[i + 2];
                    set_loc(in.line);
                    comment_inst(in);
                    const bool eq = cmp.cop == CmpKind::Eq;
                    MOp jcc = MOp::kJe, inv_jcc = MOp::kJne;
                    if (zt_kind == 1) {
                        comment(pa_format("{} -> testq zero-test (fused)", cmp.text()));
                        emit_imm(MOp::kTestq, zt_mask, src_mop(zt_src));
                        jcc = eq ? MOp::kJe : MOp::kJne;
                        inv_jcc = eq ? MOp::kJne : MOp::kJe;
                    } else {
                        comment(pa_format("{} -> mul-inverse divisibility test (fused)",
                                          cmp.text()));
                        const MOperand& xm = src_mop(zt_src);
                        if (xm.text != mreg_operand(kRax).text)
                            emit2(MOp::kMovq, xm, kRax);
                        // R26（PYADAMAS_DIVMEM，默认开）：两个 64 位魔数改放
                        // .rodata，以内存操作数直接参与 imulq/cmpq —— 循环里
                        // 从 4 条（movabsq×2 + imul + cmp）缩到 2 条，且不再
                        // 破坏 %rcx。COFF 回退旧形态。
                        if (div_mem_on() && gnu_cfi()) {
                            line("imulq " + emit_ro_const64(zt_inv, "zinv") +
                                 "(%rip), %rax");
                            line("cmpq " + emit_ro_const64(zt_bound, "zbnd") +
                                 "(%rip), %rax");
                        } else {
                            emit_imm_hex(MOp::kMovabsq, zt_inv, kRcx);
                            emit2(MOp::kImulq, kRcx, kRax);
                            emit_imm_hex(MOp::kMovabsq, zt_bound, kRcx);
                            emit2(MOp::kCmpq, kRcx, kRax);
                        }
                        // 乘积（模 2^64）<= bound（无符号）即整除。
                        jcc = eq ? MOp::kJbe : MOp::kJa;
                        inv_jcc = eq ? MOp::kJa : MOp::kJbe;
                    }
                    if (opt_ >= 2 && layout_next_is(br.target)) {
                        emit_jmp(inv_jcc, block_label(br.target2));
                    } else if (opt_ >= 2 && layout_next_is(br.target2)) {
                        emit_jmp(jcc, block_label(br.target));
                    } else {
                        emit_jmp(jcc, block_label(br.target));
                        emit_jmp(MOp::kJmp, block_label(br.target2));
                    }
                    i += 3;
                    continue;
                }
            }

            // 比较 + 分支连在一起时不需要把布尔值真的算出来
            if (i + 1 < b.insts.size() && can_fuse_branch(in, b.insts[i + 1])) {
                dst_loc_.clear();
                gen_cmp_branch(in, b.insts[i + 1]);
                i += 2;
                continue;
            }

            int fused_slot = -1;
            int fused_global = -1;
            bool fp_temp = false;
            bool bin_cmp_branch = false;
            bool int_bin_temp = false;
            bool bin_value_use = false;
            bool call_rax_temp = false;
            bool str_conv_arg = false;
            size_t stg_second_use = 0;
            MOperand bin_arg_tgt;  // PYADAMAS_CALL_LEA：可直入的整型实参寄存器
            // PYADAMAS_FWD_TEMP（默认开）：取值类指令结果免落临时槽。
            bool idx_load_cmp = false;   // IndexLoad 结果留在 %rax 供紧邻 Cmp
            // PYADAMAS_IDX_FAST：unchecked 下标元素只被紧邻 Cmp 读 → 整条装载免发。
            bool idx_load_mem_cmp = false;
            // 拷贝合并：目标值和左操作数被分到同一个临时寄存器时，直接原地
            // 算就行，不必再借 %xmm1 中转（否则还要多一条 movsd）。
            bool dst_coalesced =
                in.dst != kNoReg && in.a != kNoReg &&
                in.dst < static_cast<VReg>(vreg_reg_.size()) &&
                in.a < static_cast<VReg>(vreg_reg_.size()) &&
                !vreg_reg_[in.dst].empty() && vreg_reg_[in.dst] == vreg_reg_[in.a];
            if (i + 2 < b.insts.size() &&
                can_fuse_bin_cmp_branch(in, b.insts[i + 1], b.insts[i + 2])) {
                // Bin 结果留给紧随的 Cmp+Branch 直接用 %rax 比较。
                dst_loc_ = "%rax";
                bin_cmp_branch = true;
            } else if (i + 1 < b.insts.size() &&
                       can_fuse_int_bin_temp(in, b.insts[i + 1])) {
                // 整数 Bin 结果只被下一条 Bin 用：留在 %rax。
                dst_loc_ = "%rax";
                int_bin_temp = true;
            } else if (i + 1 < b.insts.size() &&
                       can_fuse_bin_value_use(in, b.insts[i + 1], &bin_arg_tgt)) {
                // 整数 Bin 结果只被紧邻的直接调用实参 / return 用：留在 %rax（R23：
                // 可直入整型实参寄存器），省掉「临时槽 store → 立刻 load」的往返。
                if (bin_arg_tgt.empty()) dst_loc_ = "%rax";
                else dst_loc_ = bin_arg_tgt;
                bin_value_use = true;
            } else if (i + 1 < b.insts.size() &&
                       can_fuse_str_convert_arg(in, b.insts[i + 1])) {
                // R15：str(int) 结果只被紧邻调用的实参用：留在 %rax。
                dst_loc_ = "%rax";
                str_conv_arg = true;
            } else if (can_fuse_call_result_bin(b, i)) {
                // 直接调用的单字整数返回只被后面的 Bin 用：返回值留在 %rax，
                // 跳过「返回值落临时槽 → Bin 再 load 回来」（fib 每调用 2 条）。
                dst_loc_ = "%rax";
                call_rax_temp = true;
            } else if (can_fuse_def_store_global_use(b, i, &stg_second_use)) {
                // R26 STG_FWD（默认开，见 fuse.cpp）：值留在 %rax、不落 vreg 栈槽。
                dst_loc_ = "%rax";
            } else if (i + 1 < b.insts.size() && can_fuse_global(in, b.insts[i + 1])) {
                fused_global = b.insts[i + 1].idx;
                dst_loc_ = "%rax";
            } else if (i + 1 < b.insts.size() && can_fuse(in, b.insts[i + 1])) {
                fused_slot = b.insts[i + 1].idx;
                // 提升到寄存器的槽直接写寄存器；没提升的槽也可以把
                // 结果直接落到变量内存，省掉「临时 vreg 槽 → 变量槽」。
                dst_loc_ = ra_.slot_reg[fused_slot].empty() ? slot_mop(fused_slot)
                                                         : ra_.slot_reg[fused_slot];
                // R27 SLOT_FWD(2)：store.slot s; load.slot s; <唯一读者>。
                // 生产者（str 下标取值）最后一步把 %rax 直接写进槽内存，
                // %rax 里仍是同一个值；紧跟的 load 若只被紧邻 Cmp 读，
                // 就可以别名到 %rax，省掉那次 mov 槽→寄存器。
                if (slot_fwd_on() && fused_slot >= 0 && i + 3 < b.insts.size() &&
                    ra_.slot_reg[fused_slot].empty() &&
                    (in.op == IrOp::IndexLoad) &&
                    b.insts[i + 2].op == IrOp::LoadSlot &&
                    b.insts[i + 2].idx == fused_slot &&
                    b.insts[i + 2].dst != kNoReg &&
                    static_cast<size_t>(b.insts[i + 2].dst) < use_count_.size() &&
                    use_count_[b.insts[i + 2].dst] == 1 &&
                    !cross_block_[b.insts[i + 2].dst] &&
                    block_use_.first_use(b.insts[i + 2].dst) ==
                        static_cast<int>(i + 3) &&
                    b.insts[i + 3].op == IrOp::Cmp &&
                    b.insts[i + 3].a == b.insts[i + 2].dst)
                    fwd_load_at = i + 2;
            } else if (!dst_coalesced && i + 2 < b.insts.size() &&
                       can_fuse_fp_temp(in, b.insts[i + 1]) &&
                       !can_fuse_fp_temp(b.insts[i + 1], b.insts[i + 2])) {
                // 下一条自己也要当临时结果时不能共用 %xmm1。
                dst_loc_ = "%xmm1";
                fp_temp = true;
            } else if (temp_fwd_on() && idx_fast_on() && idx_memcmp_on() &&
                       i + 1 < b.insts.size() &&
                       can_fuse_index_load_cmp_mem(in, b.insts[i + 1])) {
                // PYADAMAS_IDX_FAST：unchecked 下标（无调用、地址计算只写
                // ABI scratch）的元素只被紧邻 Cmp 读 → 元素装载整条不发，
                // 别名到元素自己的内存操作数，Cmp 直接比较该内存。
                // 地址计算与 Cmp 之间相隔 0 条指令，scratch 不会被改写。
                //
                // R25：本支必须排在下面 FWD_TEMP(1) 之前 —— 它的判据是
                // FWD_TEMP(1) 的真子集（多要求 op==IndexLoadUnchecked），
                // 而 FWD_TEMP(1) 也接受 IndexLoadUnchecked。R9 起次序颠倒，
                // 导致 unchecked 元素永远走「留 %rax」而 mem-cmp 从不生效。
                // PYADAMAS_IDX_MEMCMP=0 回到旧次序（A/B 与逐字节回退用）。
                dst_loc_ = "%rax";
                idx_load_mem_cmp = true;
                idx_fast_flags_ |= kIdxMemCmpPending;
            } else if (temp_fwd_on() && i + 1 < b.insts.size() &&
                       can_fuse_index_load_cmp(in, b.insts[i + 1])) {
                // PYADAMAS_FWD_TEMP(1)：a[i] 的元素值只被紧邻的 Cmp 读
                // （if a[i] == k 形态）。两条路径都把值落在 %rax，别名给
                // Cmp 后直接 cmpq，省掉「结果 -> vreg 槽 -> 槽读回」两条。
                dst_loc_ = "%rax";
                idx_load_cmp = true;
            }

            // PYADAMAS_FWD_TEMP(2)：单次使用的 load.global 只被紧邻的下一条
            // 指令读 -> 整条 load 不发，vreg 别名到全局自己的内存操作数
            // （xs.append(1) 这类每轮一次的「load 全局 -> 装实参」往返）。
            // 值只在相邻两条指令之间活着，消费者读到的是全局本身。
            if (fused_slot < 0 && fused_global < 0 && dst_loc_.empty() && fwd_global_on() &&
                i + 1 < b.insts.size() && can_fuse_load_global_direct(in, b.insts[i + 1])) {
                set_loc(in.line);
                comment_inst(in);
                comment("load.global -> direct operand (fwd)");
                alias_[in.dst] = global_mop(in.idx);
                ++i;
                continue;
            }

            // 常量干脆不生成指令，让使用者把它当立即数。`s += 1` 因此
            // 是 `addq $1, %rbx`，而不是「先 movq $1 到栈上再读回来」。
            // 只处理 32 位范围内的整数：x86 的 movq 立即数只有
            // 符号扩展的 32 位，更大的必须走 movabsq。跨块常量由
            // assign_global_vreg_regs 记进 global_imm_，整函数范围生效。
            if (fused_slot < 0 && is_deferable_const(in) &&
                (single_use_in_block(in.dst) || global_imm_.contains(in.dst))) {
                const_val_[in.dst] = op_imm(in.imm);
                ++i;
                continue;
            }

            if (!fp_after.empty()) {
                ra_.fp_spill_mask.assign(ra_.fp_promoted_slots.size(), 0);
                const size_t row = i * ra_.fp_promoted_slots.size();
                for (size_t j = 0; j < ra_.fp_spill_mask.size(); ++j)
                    ra_.fp_spill_mask[j] = static_cast<char>(fp_after[row + j]);
                ra_.fp_mask_valid = true;
            }
            // R22：相邻两条 unchecked 下标访问同一基址（`a[0] + a[1]`）时，
            // 第二条复用第一条留在 scratch_ptr 里的 data 指针（省 2 条/对）。
            // 相邻性就在这里保证：只认 i-1 是 IndexLoadUnchecked 且基址
            // vreg 相同；是否真能复用由 gen_index_unchecked_load 用
            // idx_unchecked_prev_ok_ 再确认（目标写 scratch 时自动放弃）。
            idx_fast_flags_ &= ~kIdxUncheckedReuse;
            if (idx_fast_on() && in.op == IrOp::IndexLoadUnchecked && i > 0) {
                // 向前跳过「别名转发、发射 0 条」的单次使用 load.slot（IR 里
                // 中间的 `%49 = load.slot s8` 就是这种），看前一条发射的指令
                // 是否也是 unchecked 下标。真正发射了指令的 load.slot 会把
                // idx_unchecked_prev_ok_ 清掉，由 gen_index_unchecked_load 兜底。
                size_t j = i - 1;
                while (j > 0 && b.insts[j].op == IrOp::LoadSlot &&
                       b.insts[j].dst != kNoReg &&
                       b.insts[j].dst < static_cast<VReg>(use_count_.size()) &&
                       use_count_[b.insts[j].dst] == 1 && !cross_block_[b.insts[j].dst]) {
                    --j;
                }
                if (b.insts[j].op == IrOp::IndexLoadUnchecked)
                    idx_fast_flags_ |= kIdxUncheckedReuse;
            }
            const bool fused_vcall_add = try_fuse_guarded_vcall_add(b, i);
            const bool fused_ord_idx = !fused_vcall_add && try_fuse_ord_index(b, i);
            if (!fused_vcall_add && !fused_ord_idx &&
                !try_forward_global_across_rc(b, i, forwarded_load, forward_to_receiver))
                gen_inst(in);
            idx_fast_flags_ &= ~kIdxUncheckedReuse;
            if (forward_to_receiver && i == forwarded_load + 1) {
                alias_.erase(b.insts[forwarded_load].dst);
                forward_to_receiver = false;
            }
            ra_.fp_mask_valid = false;
            dst_loc_.clear();
            if (fused_ord_idx) {
                i += 2;
                continue;
            }
            if (fused_vcall_add) {
                i += 3;
                continue;
            }
            if (fp_temp) alias_[in.dst] = "%xmm1";
            if (bin_cmp_branch) {
                // Bin 结果留在 %rax：让紧随的 Cmp（与 Branch 融合）直接
                // 从 %rax 取操作数，跳过临时槽的 store/load。
                alias_[in.dst] = "%rax";
            }
            if (idx_load_cmp) {
                // IndexLoad 结果留在 %rax：紧随的 Cmp 直接 cmpq %rax。
                alias_[in.dst] = "%rax";
            }
            if (idx_load_mem_cmp) {
                // 元素内存操作数由 gen_index_unchecked_load 填好（地址 scratch
                // 在紧邻的 Cmp 之前不变）；退化路径（未填）则回 %rax。
                alias_[in.dst] = idx_mem_alias_.empty() ? MOperand("%rax") : idx_mem_alias_;
                idx_mem_alias_.clear();
                idx_fast_flags_ &= ~kIdxMemCmpPending;
            }
            if (int_bin_temp) {
                // 整数 Bin 结果留在 %rax 供下一条 Bin 直接使用。
                alias_[in.dst] = "%rax";
            }
            if (bin_value_use) {
                // 同上：下一条（CallDirect 实参装载 / Return）从该位置取。
                alias_[in.dst] = bin_arg_tgt.empty() ? MOperand("%rax") : bin_arg_tgt;
            }
            if (call_rax_temp) {
                // 返回值已经在 %rax：紧邻的 Bin 直接把它当操作数（见 gen_bin_int）。
                alias_[in.dst] = "%rax";
            }
            if (str_conv_arg) {
                // 同上：紧邻调用的实参装载直接从 %rax 取。
                alias_[in.dst] = "%rax";
            }
            if (stg_second_use != 0) alias_[in.dst] = "%rax";  // R26 STG_FWD

            if (fused_slot >= 0) {
                // 融合掉的 store.slot 仍然改了变量，指向它的别名要失效
                invalidate_slot(fused_slot);
                ++i;
            }
            if (fused_global >= 0) {
                emit2(MOp::kMovq, kRax, global_mop(fused_global));
                ++i;
            }
            ++i;
        }
    }

}  // namespace pyadamas
