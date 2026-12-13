// backend/core.h —— AsmGen 的骨架：位置状态 / 输出辅助 / 目标指示符 /
// 函数·基本块·指令·对象·调用（类体片段）
//
// **本文件是 class AsmGen 的类体片段**：由 backend/impl.h 在 class 体内
// #include，内容就是 AsmGen 的成员声明，不单独编译、没有 include guard。
// 不要在文件里写 namespace / 文件级 #include —— 那会出现在类体中间，编译失败。
//
// 从 backend/impl.h 按原有分组注释整段切出（纯文本移动，无逻辑改动）。
// 函数体已经搬进 backend/impl.cpp 的只剩声明；仍保留内联的是极热小工具：
// emit2 族 / op_* 操作数工厂 / mem·smem·slot·src·dst 查表 / line·label 入口。
//
// 分段说明：源码里有若干段没有分组注释（mem_mop…is_fp 的位置查找与搬运、
// block_stores_/cur_pos_ 的块内位置索引），它们夹在「零开销异常」与
// 「live range splitting」之间；按内容属于位置状态，收在本文件。

    // ── 位置状态（每次 emit_function 重建）──────────────────────
    //
    // ra_.slot_reg[s] 非空表示变量 s 常驻在这个寄存器里，栈槽作废。
    // 分配是函数级的、固定的：不做活跃性分析，一个变量要么整函数
    // 在寄存器里，要么整函数在栈上，规则简单到不会出隐蔽 bug。
    // 槽/跨块 vreg 的寄存器提升状态已拆到 RegAlloc（src/backend/reg_alloc.h）。
    RegAlloc ra_;
    int n_saved_regs_ = 0;  // 实际 push 了几个 callee-saved
    // R36（PYADAMAS_ARG_HOIST，默认开）：形参「入口 ABI 寄存器直通」表。
    // 下标 = 槽号；非空表示该槽的值在入口实参寄存器里，且本函数对它的全部
    // 读取都发生在任何破坏实参寄存器的指令之前（判定见 backend/param_pin.cpp）。
    // 这类槽不落实参、不参与寄存器提升，load.slot 直接读入口寄存器。
    std::vector<const char*> slot_entry_reg_;

    // 当前块内的位置索引，gen_block 开头重建。
    std::unordered_map<int, std::vector<int>> block_stores_;
    // 块内首次读位置 + RcMark 打标（见 common/block_bitset.h 里的 BlockUseIndex）
    BlockUseIndex block_use_;
    int cur_pos_ = 0;  // 正在生成的指令在块内的下标

    // R27：整函数的 vreg 定义点索引（每个函数在 emit_function 开头重建）。
    // 目前只有 str(int) 个位数范围推导（PYADAMAS_I2S_RANGE）用它查
    // 「这个 vreg 是不是 x % C 的结果」；非 SSA 的重复定义用 dup 标记排除。
    std::vector<const Inst*> vreg_def_;
    std::vector<uint8_t> vreg_def_dup_;
    // R27：可以信任 elem_kind==1 的 list 槽（APEND_KIND 的判据结果，
    // compute_trusted_append_slots 在 emit_function 开头重算）。
    std::vector<uint8_t> trusted_append_slot_;

    // ── 输出辅助（结构化 Machine 层）──────────────────────────────
    //
    // emit_.out 曾经是 std::string，逐段拼接 AT&T 文本；现在是 MachFunc：每条
    // 发射落成 MItem（Label/Directive/Instr/Comment/Raw）。指令结构化之后，
    // 后续的寄存器分配 / 指令选择 pass 可以直接改写 MInstr 的操作数，而
    // 不必只在发射前的字符串上做映射。
    //
    // 保留 line() 这个文本入口，是为了让历史发射点零改动地接进来：它把
    // 一行文本解析成结构化 item（认不出的文法退化 Raw，字节不变）。
    // 新写的发射点应优先用 instr()/directive()/label() 直接构造。

    // 兜底：原样文本进 Raw（与上一条 Raw 合并）。全部迁移完后应无调用点。
    void emit_raw(std::string_view s) { emit_.out.append_raw(s); }

    // 一行汇编：指令 / 指示符 / 标签 / 注释都走这里。
    // 含换行的多行文本直接进 Raw，保证字节不变。
    void line(std::string_view s) override {
        if (s.find('\n') != std::string_view::npos) {
            emit_raw("\t");
            emit_raw(s);
            emit_raw("\n");
            return;
        }
        // 旧实现是 "\t" + s + "\n"；这里复用缓冲区补上前导 tab，避免每行一次分配。
        emit_.line_buf.clear();
        emit_.line_buf += '\t';
        emit_.line_buf.append(s);
        emit_.out.push_line(emit_.line_buf);
    }

    // 静态字面量行（line("movq %rax, %rbx") 这类）：进程内只解析一次，
    // 之后直接复制结构化结果——RC 内联序列等固定指令模板每次发射都重新
    // parse_instr/parse_operand 是纯浪费。按内容做透明哈希键（字面量地址
    // 可能被链接器合并/变化，内容才是稳定标识）。编译器单线程，静态缓存
    // 键只来自字面量与 ABI 静态串，规模有界。
    // P1-C2：缓存改为线程私有（thread_local）。整段模块并行时每个 worker
    // 各自解析同一批字面量，产出的结构化条目逐字节相同；串行路径行为不变。
    void line(const char* s) {
        struct SvHash {
            using is_transparent = void;
            size_t operator()(std::string_view v) const {
                return std::hash<std::string_view>{}(v);
            }
        };
        struct Entry { MItem item; int32_t inst = -1; };
        struct Cache {
            std::unordered_map<std::string, Entry, SvHash, std::equal_to<>> map;
            std::vector<MInstr> insts;  // 缓存指令池（Entry.inst 下标）
        };
        static thread_local Cache cache;
        const std::string_view sv(s);
        auto it = cache.map.find(sv);
        if (it == cache.map.end()) {
            Entry e;
            if (sv.find('\n') != std::string_view::npos) {
                e.item = make_raw("\t" + std::string(sv) + "\n");
            } else {
                emit_.line_buf.clear();
                emit_.line_buf += '\t';
                emit_.line_buf.append(sv);
                MachFunc tmp;
                parse_line_into(emit_.line_buf, tmp);
                e.item = std::move(tmp.items[0]);
                if (e.item.kind == MItem::Instr) {
                    e.inst = static_cast<int32_t>(cache.insts.size());
                    cache.insts.push_back(std::move(tmp.insts[0]));
                    e.item.inst = -1;  // 下标按目标函数重定位，缓存里不存
                }
            }
            it = cache.map.emplace(std::string(sv), std::move(e)).first;
        }
        const Entry& e = it->second;
        if (e.inst >= 0)
            emit_.out.push_cached(e.item, cache.insts[static_cast<size_t>(e.inst)]);
        else
            emit_.out.push(e.item);
    }

    // ── 同模块协作面（P0-3）：发射原语 + 向量化成员 ────────────────
    // 向量化器（backend/vect_planner*）是同模块的后端 pass：它要发指令、读
    // 槽/vreg 操作数、跑向量化判据。这些成员原先靠 friend 穿透 AsmGen，现在
    // 显式放进公开段（只改可见性，行为不变）。
    // emit.h / vect_gates.h / vect.h 是类体片段，跟随这一段一起展开。
public:
    // 列 0 的标签（函数标签、数据段符号）。
    void label(const std::string& s) override { emit_.out.push_label(s, false); }
    // 直接塞一条已构造好的结构化指令。
    void emit_instr(MInstr&& ins) override { emit_.out.push_instr(std::move(ins)); }
    // 带前导 tab 的块内局部标签（"\t1:" 这种）。
    void label_block(const std::string& s) { emit_.out.push_label(s, true); }
    // "\t# s" / 指令注释 / 列 0 注释行（"# ..."）。实现见 backend/comment.cpp。
    void comment(std::string_view s); void comment_inst(const Inst& in); void comment0(std::string_view s);
    // "\t" + body + "\n"：.align/.quad/.section 这类汇编指示符。
    void directive(std::string_view body) { emit_.out.push_directive(body); }
    // 空行。
    void blank_line() { emit_.out.push(make_raw("\n")); }

    // 结构化指令发射：操作码 + 操作数。
    void instr(MOp op, std::initializer_list<MOperand> ops);
    // 操作数工厂 + 迷你发射器（emit2/emit_imm_op/emit_jmp）拆在 backend/emit.h，
    // 类体片段，就地展开（文件规模闸门）。
#include "backend/emit.h"
    // 向量化成员/声明拆在 backend/vect.h（类体片段，文件规模闸门）。
    // 0.480：特化 SIMD 模板（原 backend/simd*.cpp，PYADAMAS_SIMD）整段删除 ——
    // 对当前 IR 一次都没匹配上（12 基准 asm 零 SIMD 标记、指令数与关掉向量化
    // 逐位相同），见 docs/simd-vectorization-design.md 与 CHANGELOG 0.480。
#include "backend/vect_gates.h"
#include "backend/vect.h"
private:
    // ── 目标相关的汇编指示符 ────────────────────────────────────
    // ELF/GNU as 的 .cfi_*、.type、.size、.note.GNU-stack 在 COFF 目标上
    // 要么非法要么被忽略，所以按 TargetABI::gnu_cfi 关掉。关掉后 Windows
    // 侧没有 .eh_frame 展开信息——那是 SEH 的地盘，需要单独实现。
    bool gnu_cfi() const { return target_abi().gnu_cfi; }

    // 出参区的基址。Win64 要求调用点在栈顶留 32 字节影子空间给被调方写
    // 寄存器实参，所以栈传实参和所有暂存都从 shadow_space 之上开始。
    // SysV 的 shadow_space 是 0，偏移与原来完全一致。
    int out_base() const { return target_abi().shadow_space; }

    // 搬运第 pos 个（0 基）实参到 ABI 规定的位置。is_fp 表示浮点类；
    // cls_idx 是该类内的序号（SysV 按类型分计数时用）。
    void emit_arg(int pos, bool is_fp, int cls_idx, const MOperand& v);

    // 导出符号前缀（0.738）：ELF 用 .globl + .hidden（隐藏可见性）；COFF
    // 没有 .hidden 伪指令，只发 .globl。
    std::string global_symbol(const std::string& sym) {
        std::string out = pa_format("\t.globl {}\n", sym);
        if (gnu_cfi()) out += pa_format("\t.hidden {}\n", sym);
        return out;
    }

    // 整数类实参直接落位（0.738）：pos 超过该 ABI 的整型实参寄存器数时
    // 写调用者的出参区（out_base + (pos-n_arg_int)*8）。Win64 只有 4 个
    // 整型实参寄存器，以前调用点按 SysV 的 6 个写 arg_reg_i(4/5) 会越界
    // 读到相邻目标 ABI 表的垃圾（发出 movq $0, %xmm0 这种非法指令）。
    void emit_int_arg_imm(int pos, int64_t v) {
        const TargetABI& abi = target_abi();
        if (pos < abi.n_arg_int) {
            emit_imm(MOp::kMovq, v, abi.arg_int[pos]);
        } else {
            emit_imm_mem(pa_format("{}(%rsp)", out_base() + 8 * (pos - abi.n_arg_int)), v);
        }
    }
    void emit_int_arg_copy(int pos, const MOperand& v) {
        const TargetABI& abi = target_abi();
        if (pos < abi.n_arg_int) {
            emit2(MOp::kMovq, v, abi.arg_int[pos]);
            return;
        }
        const std::string mem = pa_format("{}(%rsp)", out_base() + 8 * (pos - abi.n_arg_int));
        if (v.kind == MOperandKind::Mem) {
            emit2(MOp::kMovq, v, kR10);
            emit2(MOp::kMovq, kR10, mem);
        } else {
            emit2(MOp::kMovq, v, mem);
        }
    }

    void cfi(const std::string& s);
    // CFI 数字行直拼（to_chars）：序言/尾声每函数十几条，免 std::format。
    // 走 directive() 直发，不复用 line()（避免 emit_.line_buf 自引用）。
    void cfi_cfa_offset();
    void cfi_restore(const char* reg);
    void cfi_offset(const char* reg, int off);
    // relro 段：ELF 下是 .data.rel.ro，COFF 没有这个概念，退到 .rdata。
    void section_relro();
    void section_rodata();
    // R26（PYADAMAS_DIVMEM，默认开）：把 64 位魔数常量放 .rodata，用
    // `sym(%rip)` 直接作 mulq/imulq/cmpq 的内存操作数 —— 省掉每次的
    // movabsq(10B) 装载。只对 ELF 目标发 .pushsection/.popsection；
    // COFF（Win64）调用点回退旧形态，产物不变。
    std::string emit_ro_const64(uint64_t v, const char* tag);
    // 开关：默认开；PYADAMAS_DIVMEM=0 逐字节回退旧形态。
    static bool div_mem_on();
    // R35（PYADAMAS_DIVPOW2WIDE，默认开）：正 2 的幂除数放宽到 2^31 也走
    // 移位/掩码快路径（掩码仍是 imm32）；=0 时 2^31 回退 idivq。
    static bool div_pow2_wide_on();
    void emit_type_func(const std::string& n);
    void emit_size_func(const std::string& n);
    void emit_gnu_stack_note();

    // 数字后缀标签（.Lvt3 / .Ldtor2 这类）：to_chars 直拼。
    static std::string num_label(const char* prefix, int64_t n);

    // 向量化器用标签工厂（原 friend 访问）。
public:
    // 标签工厂：to_chars 直拼，免 std::format（RC 序列每条 2-3 个标签，
    // 是 vformat 热点的大头）。
    std::string fresh_label(const char* tag) override {
        std::string s = ".L";
        s += tag;
        s += '_';
        char buf[24];
        auto r = std::to_chars(buf, buf + sizeof buf, emit_.label_id++);
        s.append(buf, r.ptr);
        return s;
    }

private:
    static std::string func_label(int i) {
        std::string s = ".Lf";
        char buf[24];
        auto r = std::to_chars(buf, buf + sizeof buf, i);
        s.append(buf, r.ptr);
        return s;
    }
    // 写槽（提升到 xmm 的槽 + 立即数需要特殊编码，见 backend/store.cpp）。
    void store_slot_checked(const Inst& in);
    std::string entry_ref(int i) const { return inline_opt_ ? func_label(i) + "e" : func_label(i); }
    // 统一调用约定的 shim 入口标签（见 ir/types.h 的 closure_needs_shim）。
    static std::string shim_label(int i);

    // 向量化器读块标签（原 friend 访问）。
public:
    std::string block_label(int bi) const { return block_labels_[static_cast<size_t>(bi)]; }
private:

    // PYADAMAS_BLOCK_LAYOUT：b 是否就是当前块在发射顺序里的下一块
    // （是则无条件跳可省、条件分支可反转成单条条件跳）。未重排时
    // layout_next_[cur_block_] == cur_block_ + 1，判据与旧实现完全相同。
    bool layout_next_is(int b) const {
        return cur_block_ >= 0 &&
               static_cast<size_t>(cur_block_) < layout_next_.size() &&
               layout_next_[static_cast<size_t>(cur_block_)] == b;
    }

    // 槽位一律相对 rsp：帧的布局是
    //   [出参区 frame_.out_bytes][槽位区 slot0…][帧记录][push 的 callee-saved][返回地址]
    // rsp 在函数体里从头到尾不动（出参区一次性预留，调用点不再 subq，
    // setjmp/longjmp 也只会回到同一个 rsp），所以偏移是常量。
    // 槽号小的（形参、最常用的局部）排在**低地址**，偏移能落在 disp8 里；
    // 帧记录这种每函数只碰一两次的放到最上面。
    int slot_off(int slot) const { return frame_.out_bytes + 8 * slot; }

    int vreg_off(VReg r) const;

    // 帧记录（PyAdamasFrame）在槽位区上面，内存里从低地址往高地址依次是
    // prev、n、临时区起点、临时区字数、临时区位图、本帧 CFA、槽地址×n，
    // 与两边共用的结构体布局一致。
    int rec_off(int i) const;
    MOperand rec_mem(int i) const { return op_mem(kRsp, rec_off(i)); }

    // 本次代码生成是否压了帧记录（弹栈只在这个函数里发）。
    bool frame_rec_ = false;
    // DWARF 行号：当前已发出的 .loc 行，切函数/切行时更新。
    int cur_loc_line_ = 0;
    // 生成指令前按需要发出 .loc；line<=0 或 (line, 来源 fi) 未变化时不动。
    // 来源 fi 直接取 dbg_entries_ 尾项（每次写都同步 push；block.cpp 切函数
    // 时已重置 cur_loc_line_），不再单存字段，避免 AsmGen 字段数超限。
    // origin < 0 表示本函数自身（fi_）。
    void set_loc(int line, int origin = -1);
    // 运行时 traceback 用的 PC → (函数, 行号) 表的一项。
    struct DbgEntry {
        std::string label;  // .LdbgN / .LdbgEndN
        int fi = -1;        // 函数下标；-1 表示函数结束哨兵
        int line = 0;
    };
    std::vector<DbgEntry> dbg_entries_;
    int dbg_seq_ = 0;
    bool dbg_on_ = false;
    std::string dbg_name_label(int fi) const;
    void emit_debug_sections(const IRModule& m);

    // vreg/槽的内存操作数：结构化单元优先（发射点直取免回解析），
    // 字符串接口委托 .text（历史调用点零改动）。
    const MOperand& mem_mop(VReg r) const {
        if (r < static_cast<VReg>(vreg_reg_.size()) && !vreg_reg_[r].empty())
            return vreg_reg_[r];
        if (r < static_cast<VReg>(vreg_mem_.size())) return vreg_mem_[r];
        static const MOperand kFallback = op_mem("%rsp", 0);
        return kFallback;
    }
    const MOperand& smem_mop(int slot) const {
        if (slot >= 0 && slot < static_cast<int>(smem_cache_.size()))
            return smem_cache_[static_cast<size_t>(slot)];
        static const MOperand kFallback = op_mem("%rsp", 0);
        return kFallback;
    }
    const MOperand& gen_smem_mop(int slot) const {
        if (slot >= 0 && slot < static_cast<int>(gen_smem_cache_.size()))
            return gen_smem_cache_[static_cast<size_t>(slot)];
        static const MOperand kFallback = op_mem("%r15", 0);
        return kFallback;
    }
    const std::string& mem(VReg r) const { return mem_mop(r).text; }
    const std::string& smem(int slot) const { return smem_mop(slot).text; }
    const std::string& gen_smem(int slot) const { return gen_smem_mop(slot).text; }

    // 向量化器读槽/vreg 操作数（原 friend 访问 SlotQuery/EmitSink 的 override）。
public:
    // 变量的现在位置：寄存器（提升过）或栈槽。结构化版本。
    const MOperand& slot_mop(int slot) const override {
        if (gen_) return gen_smem_mop(slot);
        if (slot >= 0 && slot < static_cast<int>(ra_.slot_reg.size()) && !ra_.slot_reg[slot].empty())
            return ra_.slot_reg[slot];
        return smem_mop(slot);
    }
    const std::string& slot_op(int slot) const { return slot_mop(slot).text; }
    // 读一个 vreg 的操作数。块内别名优先（别名指向的就是它的当前值），
    // 其次是可以直接当立即数用的常量，最后退回它自己的栈槽。
    const MOperand& src_mop(VReg r) const override {
        static const MOperand kZero = op_imm(0);
        if (r == kNoReg) return kZero;
        auto it = alias_.find(r);
        if (it != alias_.end()) return it->second;
        auto ct = const_val_.find(r);
        if (ct != const_val_.end()) return ct->second;
        auto gi = global_imm_.find(r);
        if (gi != global_imm_.end()) return gi->second;
        return mem_mop(r);
    }
    const std::string& src_op(VReg r) const { return src_mop(r).text; }

private:
    // 把 src 搬进 dst 操作数。两个都是内存时 x86 没有 mem-to-mem，
    // 中间过一下 rax。
    static bool is_mem_operand(const std::string& s);

    void move_to(const std::string& dst, const std::string& src);

    // 结构化搬运：操作数单元直发。mem-to-mem 判定与字符串版同口径
    // （非 Reg 非 Imm 即「内存类」，含符号/标签兜底）。
    static bool is_mem_mop(const MOperand& o);
    void move_to(const MOperand& dst, const MOperand& src);

    // 浮点搬运。寄存器之间用 movapd 做整 128 位拷贝：movsd 只写低 64 位，
    // 硬件得把它和目的寄存器的旧值合并，于是凭空多出一条对旧值的依赖
    // （紧挨着复用一个临时寄存器时可能明显变慢）。访存仍用 movsd。
    void move_fp(const std::string& dst, const std::string& src);

    // 结构化浮点搬运（与字符串版同口径：%xmm 寄存器判据）。
    void move_fp(const MOperand& dst, const MOperand& src);

    // 本指令 dst 的落点。
    const MOperand& dst_mop(VReg r) const;
    const std::string& dst_op(VReg r) const { return dst_mop(r).text; }

    // 字符串字面量 idx 如果是「单字节 ASCII 的 str」，返回该字节值（0..127），
    // 否则 -1。这类字面量在生成代码里直接取运行时驻留表 pa_char_tab 的对象，
    // 于是和 s[i] 的结果是同一个指针（见 gen_inst 的 ConstStr 分支）。
    int char_tab_literal(int idx) const;

public:
    // 向量化器查 vreg 类型（原 friend 访问 ValueQuery 的 override）。
    TypePtr ty_of(VReg r) const override;
private:

    bool is_fp(VReg r) const { return ir_is_float(ty_of(r)); }
    // ── 函数 ────────────────────────────────────────────────────
    std::vector<ArgLoc> classify(const std::vector<TypePtr>& types) const;

    void emit_function(const IRFunction& f, int fi);
    // 统一调用约定的 shim 入口（见 ir/types.h 的 closure_needs_shim）。
    void emit_closure_shim(const IRFunction& f, int fi);

    // O2：只给可能「读在写之前」的槽做序言清零。
    std::vector<bool> slots_needing_zero() const;

    // ── 基本块 ──────────────────────────────────────────────────
    //
    // 别名只在块内有效，块边界一律清空——跨块的值永远走栈槽，所以
    // 不需要在块之间传播任何状态，也就不可能读到过期的寄存器。
    bool can_fuse(const Inst& in, const Inst& nx) const;

    // 浮点二元结果只被紧邻的下一条浮点二元指令使用时，先留在 %xmm1，
    // 省掉「结果 → 临时槽 → 再读回」的一条存储和一条装载。
    bool can_fuse_global(const Inst& in, const Inst& nx) const;
    bool can_fuse_fp_temp(const Inst& in, const Inst& nx) const;

        bool can_fuse_branch(const Inst& in, const Inst& nx) const;

    // 整数 Bin 结果只被紧随的 Cmp 使用、且该 Cmp 与 Branch 融合时，让 Bin
    // 把结果留在 %rax，并把别名传播给 Cmp —— 省掉「Bin 结果 → 临时槽 →
    // cmpq $0,槽」的存储与内存读。判据纯 IR 结构（相邻三指令 + 单次使用）。
    bool can_fuse_bin_cmp_branch(const Inst& a, const Inst& b, const Inst& c) const;

    // 整数 Bin 结果只被紧邻的下一条整数 Bin 使用时，先留在 %rax（或复用
    // 目标寄存器），省掉「结果 → 临时槽 → 再读回」的 store/load。
    bool can_fuse_int_bin_temp(const Inst& in, const Inst& nx) const;
    // 单次使用的整数 Bin 结果被紧邻的调用实参 / return 消费：留在 %rax，
    // 跳过「临时槽 store + load」的往返（fib 这类递归每个调用省 2 条）。
    // R23（PYADAMAS_CALL_LEA）：direct_arg 非空时，若该实参按 ABI 落在整型
    // 实参寄存器，把它填进去 —— 结果直入实参寄存器（add/sub ±imm 用一条 lea），
    // `f(x-1)` 从 mov+sub+mov 三条变一条；留空表示按原样留在 %rax。
    bool can_fuse_bin_value_use(const Inst& in, const Inst& nx,
                               MOperand* direct_arg = nullptr) const;
    // R15：str(int) 转换结果只被紧邻的 CallRt 实参消费时留在 %rax，省掉
    // 「结果 store 到临时槽 → 调用的实参装载 load 回来」两条。值的存活窗口
    // 只有相邻两条指令；结果串是 rc=1 的新对象，只作实参传递，无根扫描需求。
    bool can_fuse_str_convert_arg(const Inst& in, const Inst& nx) const;
    // 直接调用（CallDirect）返回的单字整数只被后面的整数 Bin 用一次：结果
    // 留在 %rax 直接参与运算，跳过「返回值落临时槽 + Bin 再 load 回来」。
    // 中间允许夹至多 kCallFuseSkip 条整数常量定义（ConstInt 只写自己的槽
    // 或不发射，不碰 %rax）。只支持调用结果在 Bin 的左操作数或（交换律时
    // 的）右操作数。b.insts[i] 是那条 CallDirect。
    bool can_fuse_call_result_bin(const Block& b, size_t i) const;
    // ── PYADAMAS_FWD_TEMP（默认开）：单次使用的取值指令结果免落临时槽 ──
    //
    // (1) IndexLoad/IndexLoadUnchecked 的元素结果只被紧邻的 Cmp 读：
    //     结果留在 %rax，Cmp 直接 cmpq（省掉「结果 store → cmp 从槽读」）。
    // (2) LoadGlobal 的结果只被紧邻的下一条指令读：整条 load 不发，vreg
    //     别名到全局自己的内存操作数（省掉 store + 回读两条）。
    // 两条都要求单次使用 + 不跨块 + 相邻，值的存活窗口内没有别的指令。
    bool can_fuse_index_load_cmp(const Inst& in, const Inst& nx) const;
    bool can_fuse_load_global_direct(const Inst& in, const Inst& nx) const;
    // 开关读取（默认开；PYADAMAS_FWD_TEMP=0 关闭，产物逐字节回到旧行为）。
    static bool temp_fwd_on();
    static bool fwd_global_on();  // FWD_TEMP 规则 2（load.global 直用），默认关

    // ── R27 PYADAMAS_SLOT_FWD（默认开；=0 逐字节回退）──
    //
    // (1) GC 扫描栈槽的「取值指令 → store.slot」直写：槽没有被提升到寄存器时
    //     dst_loc_ 就是栈槽本身，生产者最后一步 move_to(dst_mop, %rax) 直接
    //     写进内存 —— GC/异常展开照常从栈槽读到值，省掉「落 vreg 临时槽 +
    //     再读回来写槽」两条。生产者为 IndexLoad(str)（最后一步确定写 %rax）。
    // (2) store.slot s → 紧邻 load.slot s：值仍在上一条写槽的 %rax 里，把
    //     load 的 vreg 别名到 %rax，省掉一次槽装载。要求 load 单次使用且
    //     唯一使用点是紧邻的 Cmp。
    static bool slot_fwd_on();

    // ── R27 PYADAMAS_I2S_RANGE（默认开；=0 逐字节回退）──
    //
    // str(x % C)（C 是正的编译期常量且 C <= 10）时 x%C 恒在 [0,10)，str(int)
    // 内联快路径的「0..9 范围检查 + 慢路径跳转」永远走不到 —— 省 3~4 条。
    static bool i2s_range_on();
    bool mod_result_lt10(VReg v) const;

    // ── R27 PYADAMAS_APPEND_KIND（默认开；=0 逐字节回退）──
    //
    // 局部 list 槽由 list.new(_, 1) 创建、全函数只有 append(heap=1) 写它时，
    // elem_kind 恒为 1（运行时 pa_list_append 在 kind == heap 时不做种类
    // 维护）—— append 内联快路径的 kind 守卫可以整条删掉（每轮 2 条）。
    // 判据纯 IR 结构：创建 vreg 的定义唯一、槽恰好两次 store（创建 + 出口
    // 清零）、槽的所有 load 只被 append(heap=1) / join / rc_dec 消费。
    static bool append_kind_on();
    void compute_trusted_append_slots(const IRFunction& f);
    const Inst* vreg_def_inst(VReg v) const {
        if (v == kNoReg || static_cast<size_t>(v) >= vreg_def_.size()) return nullptr;
        if (vreg_def_dup_[static_cast<size_t>(v)]) return nullptr;
        return vreg_def_[static_cast<size_t>(v)];
    }

    // ── PYADAMAS_IDX_FAST（默认开）：unchecked 下标的操作数直用 ──
    //
    // unchecked（BCE 证明过 0<=idx<len）下标读写是**无调用**的直线序列，
    // 但旧实现一律把 base/index 搬进 ABI 实参寄存器（%rdi/%rsi）再算：
    //   索引本来就在寄存器里时白多一条 mov；元素装载后又「load 到 %rax」
    // 再让紧邻的 Cmp 从 %rax 读。
    // 这里按操作数**当前位置**直接发指令：base/index 已经在寄存器里就用
    // 它做寻址；value 是立即数/寄存器时直接写内存；元素只被紧邻 Cmp 读时
    // 整条装载不发，别名到元素的内存操作数（cmp 直接读内存）。全部是
    // 无调用路径（unchecked），不涉及 ABI 实参约定。
    static bool idx_fast_on();
    // R25（opt-in，默认关；PYADAMAS_IDX_MEMCMP=1 打开）：unchecked 元素→
    // 紧邻 Cmp 的内存直比较优先于「留 %rax」。默认关 = R9–R24 的分支次序
    // （产物逐字节不变）。默认关的原因见 fuse.cpp 里 idx_memcmp_on 的注释。
    static bool idx_memcmp_on();
    // 元素只被紧邻 Cmp 读（IndexLoadUnchecked、确定整型）→ 可直接比较内存。
    bool can_fuse_index_load_cmp_mem(const Inst& in, const Inst& nx) const;

    // ── PYADAMAS_LEN_CMP（R26，默认开；=0 逐字节回退）：len(x) → 紧邻 Cmp ──
    // 
    // len(x) 在热循环条件里每轮重算一次（`for s in shapes:` 的循环头）：
    // 原发射是「基址装机 → 读 +0 长度 → 落 vreg 栈槽」三条，随后 Cmp 再把
    // 它读回来。与 FWD_TEMP 同一套「相邻两条」推理（单次使用、不跨块、
    // 相邻），只是把「留 %rax」再推进一步：整条 Len 不发，vreg 别名到长度
    // 自己的内存操作数 (%base)，Cmp 直接 cmpq (%base), reg —— 3 条变 0 条。
    // 判据纯 IR 结构 + 操作数类别（基址当前是寄存器）；不含任何程序/形状特判。
    bool can_fuse_len_cmp_direct(const Inst& in, const Inst& nx) const;
    // 命中时直接发射：注释 + 把 vreg 别名到长度内存操作数（返回 true）。
    bool try_emit_len_cmp_fwd(const Inst& in, const Inst& nx);
    static bool len_cmp_on();

    // ── PYADAMAS_STG_FWD（R26，默认开；=0 逐字节回退）：store.global 前后 ──
    //
    // 形态：`v = <取值指令>; store.global g, v; <至多两条不发射的取值>; vcall v`
    // （典型：热循环里 `for s in shapes: total += s.area()`，s 是模块级全局，
    //  s.area() 的接收者是刚存进全局的那个值）。原发射把 v 落 vreg 栈槽，
    // 随后 store.global 与 vcall 各自 reload 一次 —— 三次栈往返。
    // 这里让生产者把值留在 %rax、不落栈槽：store.global 直接从 %rax 写全局，
    // vcall 的接收者装载也从 %rax 取（%rax 在两个消费者之前不被写：store.global
    // 只读源，中间指令保证零发射，VCall 先装接收者再碰任何 scratch）。
    // vreg 的栈槽因此不再被写：只在该槽**不被 GC 保守扫描**时放行（类型化堆
    // 指针/整数/浮点本就不扫，见 build_frame_scan_info），且值在 vcall 之前
    // 已被 store.global 发布进全局根，不存在「只在寄存器里的堆引用」窗口。
    bool can_fuse_def_store_global_use(const Block& b, size_t i, size_t* second_use) const;
    // k 处的指令在发射期是否**零条指令**（单次使用 LoadSlot 别名 / 延迟常量）。
    bool inst_emits_nothing_at(const Block& b, size_t k) const;
    // v 的 vreg 栈槽是否可能被 GC 保守扫描（frame_.scan_words/scan_mask）。
    bool vreg_slot_may_be_scanned(VReg v) const;
    static bool stg_fwd_on();

    // ── PYADAMAS_INT_TESTFUSE（默认开）：零值测试的掩码运算整条免发 ──
    //
    // 「零值测试」融合查询（R8 掩码形态 + R21 奇数除数整除形态合并）。
    // in 是整数 Bin（bitand 常量 / mod 常量），in.dst 单次使用、不跨块，紧随
    // `cmp.eq/ne in.dst, 0` 且该 Cmp 与 Branch 融合（后半段由调用点
    // can_fuse_branch 保证）。返回 0=不命中；1=掩码形态：整条 Bin 不发，改发
    // `testq $M, x`（ZF == ((x & M) == 0)，与原 `and/mod; cmpq $0` 给分支的 ZF
    // 相同）；2=整除形态：整条 mod 不发，改用乘模逆 + 无符号 <= 判整除（数学
    // 依据与成立条件见 fuse.cpp 的 zero_test_plan）。
    int zero_test_plan(const Inst& in, const Inst& nx, VReg* src, int64_t* mask,
                       uint64_t* inv, uint64_t* bound) const;
    // BinKind 是否满足交换律（b 已在 %rax 时可交换两个操作数就地算）。
    static bool bin_commutative(BinKind b);

    // 比较结果只用来做分支时，直接发条件跳转：`setl` + `movzbq` +
    // 一次内存往返 + `cmpq $0` 全部省掉。循环条件走的就是这条路。
    void gen_cmp_branch(const Inst& in, const Inst& br);

    // 浮点比较 + 分支：ucomisd 直接吃标志位，NaN 走 jp 排除。
    void gen_cmp_branch_fp(const Inst& in, const Inst& br);

    // ── PYADAMAS_CMP_STRCONST（R15，默认开）：字符串与编译期字面量比较 ──
    //
    // 一侧是编译期 str 字面量（<=8 字节）时，长度与 UTF-8 字节都已知：长度
    // 检查和逐字节比较直接吃立即数，省掉常量侧两条 len 检查、data 指针装载
    // 与常量寄存器搬运；非等值形态落回 pa_str_eq。字节串相等 ⟺ 字符串相等
    // （UTF-8 单射），所以非 ASCII 字面量同样成立。
    // cmp_strconst_operand 返回字面量并给出「另一侧/字面量侧」vreg；
    // gen_cmp_strconst_branch 是 Cmp+Branch 融合形态（can_fuse_branch 放行）。
    const IRStringLit* cmp_strconst_operand(const Inst& in, VReg* xv, VReg* cv) const;
    void gen_cmp_strconst_branch(const Inst& in, const Inst& br);
    // str(int) 个位数内联快路径的开关（默认开；=0 逐字节回退到运行时调用）。
    // 同时门控「整数 Bin 结果直接喂 str(int)」的 %rax 融合。
    static bool str_int_inline_on();

        void gen_block(const Block& b);
    bool try_forward_global_across_rc(const Block& b, size_t at, size_t& load_pos,
                                      bool& forward_to_receiver);

        bool single_use_in_block(VReg v) const;

        bool is_deferable_const(const Inst& in) const;

        void invalidate_slot(int slot);

    // ── 指令 ────────────────────────────────────────────────────
    void gen_inst(const Inst& in);

    // x = y 这种加载能不能省掉，看两件事：
    //   1. 变量 x 在寄存器里（否则读出来就得写回一个栈槽，省不了）
    //   2. 这个临时值只被读一次，且读的时候中间没有对 x 的赋值
    // 都满足时，临时值直接指向 x 的寄存器，整条指令消失。
    void gen_load_slot(const Inst& in);

        void gen_const_int(const Inst& in);

        // P3 big：永生静态 BigInt 字面量（docs/numeric-types-design.md §1/§4）。
        void gen_const_big(const Inst& in);

        void gen_const_float(const Inst& in);

        void gen_bin(const Inst& in);

        void gen_bin_int(const Inst& in);

        // P1 定宽整数（backend/int_fixed.cpp）：按宽度回绕、u64 用无符号指令。
        void gen_bin_int_fixed(const Inst& in);
        void norm_int_rax(const TypePtr& t);  // 把 %rax 正常化到 t 的规范值
        void gen_udiv64(const Inst& in);      // 商在 %rax、余数在 %rdx

    // idiv 在除数为 0、以及 INT64_MIN / -1 时都会触发 #DE，
    // 那个信号没法带任何上下文。提前挡掉，给一条能看懂的消息。
    void gen_div_guard(bool check_overflow = true);
    // RC 记账（inc/dec/mark/cleanup）的内联快路径。返回 true 表示指令已发完。
    // 慢路径落回 pa_rc_*_slow，且会调运行时 —— 必须落盘提升过的浮点槽。
    bool gen_rc_inline(const Inst& in, RtFn fn);
    // 带全局读的版本：冷路永远重新装载，热路从已发布的操作数转发。
    void gen_rc_dec(const Inst& in, const std::string& src = {},
                    const std::string& dst = {}, int global = -1);
    // 常数除数的除法：能化简就生成「魔数乘法 + 符号修正」，结果留在 %rax
    // （mode 1/2 还会在 %rdx 留下余数），返回 true 表示已生成。
    // 除数为 0 / -1 / INT64_MIN 或不是编译期常量时返回 false，走 idivq。
    bool gen_div_const(const Inst& in, int mode);
    void gen_div_const_emit(int64_t d, int mode, bool a_nonneg);

    // x86 的 idiv 向零取整，Python 的 // 向下取整，余数符号也不同。
    // 差 1 的修正必须做对，否则负数的 // 和 % 全是错的。
    void gen_floordiv(const Inst& in);

    // Python 的 % 结果与除数同号（-7 % 3 == 2），x86 的余数与被除数同号，
    // 差一个除数，需要补回来。
    void gen_mod(const Inst& in);

        void gen_bin_fp(const Inst& in);

        void gen_un(const Inst& in);

    // 把一个值算成 0/1 放进 %al。浮点的 NaN 视为真（Python 语义），
    // 所以用 setne + setp 的组合。
    void emit_truth(VReg r, const char* byte_reg);

        void gen_cmp(const Inst& in);

        void gen_cmp_fp(const Inst& in);

        void gen_convert(const Inst& in);

        void gen_make_list(const Inst& in);
    void gen_tuple_inline(const Inst& in);
    void gen_append_inline(const Inst& in);
    void gen_str_index_inline(const Inst& in);
    // PYADAMAS_INLINE_LIST（R2，默认关）：call.rt pa_list_get / pa_list_set 的
    // 内联下标快路径（定义在 backend/inline_containers.cpp）。返回 true 表示
    // 这条指令已整条发完；门控关时恒 false，生成代码与基线逐字节相同。
    bool gen_list_rt_inline(const Inst& in, RtFn fn);
    static bool inline_list_enabled();

        void gen_index_load(const Inst& in);

    void gen_index_unchecked_load(const Inst& in);

    // R26（opt/loop.cpp 的 list_data_ptr_function）：a 操作数是裸 data 指针
    //（Inst::raw_data_base），跳过「从 list 对象 +16 取 data」那一级装载。
    void gen_index_unchecked_load_raw(const Inst& in);
    // R39 E2（opt/itup_load.cpp）：a 操作数是可证内联的元组对象
    //（Inst::inline_tuple_base），元素按 base+48+8*const_idx 直接寻址。
    void gen_index_unchecked_load_itup(const Inst& in);
    void gen_index_unchecked_store_raw(const Inst& in);

    void gen_index_store(const Inst& in);
    void gen_index_store_unchecked(const Inst& in);

    // ── 对象 ────────────────────────────────────────────────────
    // 对象布局：+0 是 vtable 指针，字段从 +8 开始，每个 8 字节。
    // 属性访问因此是一条固定偏移的 movq，没有查表、没有哈希。
    void gen_obj_new(const Inst& in);
    void gen_struct_new(const Inst& in);
    void gen_struct_copy(const Inst& in);
        void gen_field_load(const Inst& in);
        void gen_field_store(const Inst& in);
    // 虚调用：self 固定占第一个整数参数（%rdi），其余实参照常分类。
    // 函数地址在装参数之前取到 %r11 —— %r11 不在参数序列里，
    // 装参数的过程不会碰它。
    void gen_vcall(const Inst& in, bool keep_int_result = false, int direct_fn = -1);
    bool gen_guarded_vcall(const Inst& in, bool keep_int_result = false);
    bool gen_guarded_vcall_direct(const Inst& in, bool keep_int_result, int base, size_t slot);
    // P8：IR 级 2 路守卫直调（候选由 opt/devirt.cpp 标在 Inst::guard_fn0/1）。
    bool gen_guarded_vcall_ir(const Inst& in);
    bool try_fuse_guarded_vcall_add(const Block& b, size_t pos);
    // R26 PYADAMAS_VCALL_ADD_INPLACE（默认开；=0 逐字节回退）：守卫虚调用
    // 融合累加时，目标变量槽已提升到寄存器就 addq %rax, 槽寄存器 原地加。
    static bool inplace_add_ok();
    // ord(str[i]) 融合（PYADAMAS_ORD_INDEX，默认开）：IndexLoad(str) 的单次
    // 使用者就是紧邻 pa_ord 时合并成一次字符装载。实现见 inline_containers.cpp。
    bool try_fuse_ord_index(const Block& b, size_t pos);
    void gen_vcall_static(const Inst& in);
    void gen_super_vcall(const Inst& in);
    void gen_call_direct(const Inst& in);
    void gen_call_ptr(const Inst& in);
        void gen_branch(const Inst& in);
        void gen_return(const Inst& in);
    // ── 调用 ────────────────────────────────────────────────────
    void gen_call(const Inst& in);
    void gen_call_extern(const Inst& in);
    void gen_load_extern(const Inst& in);
    void gen_store_extern(const Inst& in);
    void gen_ptr_load(const Inst& in);
    void gen_ptr_store(const Inst& in);
        void gen_setjmp(const Inst& in);
        void gen_call_rt(const Inst& in);
        // 运行期调用的实参装填：按实参形态分组，实现在 backend/call_rt.cpp。
        void gen_rt_args(const Inst& in, RtFn fn);
        void gen_rt_none(const Inst& in);
        void gen_rt_args_n(const Inst& in, int n);
        void gen_rt_i1(const Inst& in);
        // int-tag 实验模式的热点边界内联（unknown↔int/堆 编码解码）。
        bool gen_nanbox_inline(const Inst& in, RtFn fn);
        void gen_rt_i2(const Inst& in);
        void gen_rt_i3(const Inst& in);
        void gen_rt_i4(const Inst& in);
        void gen_rt_i5(const Inst& in);
        void gen_rt_i6(const Inst& in);
        void gen_rt_f1(const Inst& in);
        void gen_rt_f2(const Inst& in);
        void gen_rt_f3(const Inst& in);
        void gen_rt_f4(const Inst& in);
        void gen_rt_i1f1(const Inst& in);
        void gen_rt_i1f2(const Inst& in);
        void gen_rt_i2f1(const Inst& in);  // (int, int, double)
        void gen_rt_i1f3(const Inst& in);
        void gen_rt_f1i1(const Inst& in);
        void gen_rt_i4opt5(const Inst& in);
        void gen_rt_reduce_f(const Inst& in);
        void gen_rt_subprocess_run(const Inst& in);
