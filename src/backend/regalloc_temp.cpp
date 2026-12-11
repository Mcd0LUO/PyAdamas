// backend/regalloc_temp.cpp —— 块内临时寄存器与跨块 vreg 提升
//
// 从 backend/regalloc.cpp 拆出（纯代码移动，函数体不变）：
// temp_reg_op_ok / assign_block_temp_regs / assign_global_vreg_regs /
// build_operand_caches / classify。块循环深度工具见 backend/regalloc_loop_depth.h。
#include <charconv>
#include "backend/impl.h"

#include "common/block_bitset.h"
#include "backend/regalloc_loop_depth.h"
#include "common/pa_format.h"
#include <algorithm>
#include <ranges>
#include <climits>
#include <cstdlib>

namespace pyadamas {

// 块内临时寄存器：%r8–%r11 只在调用序列里被用到（参数/函数地址），
// 所以「整块没有任何调用类指令」时可以把它们借给块内临时值。区间用
// 线性扫描分配，定义/使用不重叠的临时值复用同一个寄存器；块结束时
// 全部归还（值本身也不会跨块使用，候选要求 !cross_block_）。

// PYADAMAS_BT_P0A（R15，默认开，=0 逐字节回退）：0.951 给 Len 加
// 「unknown 操作数是真调用」门禁时，检查体落到了第一组 case 标签中间
// （ConstInt…StoreGlobal 与 Len 共用标签组），组尾没有 return true ——
// 于是**整组**都落入 Len 的 unknown 检查：in.a 为 kNoReg 的 ConstInt /
// LoadSlot / LoadGlobal / ConstStr / FuncAddr 等一律判「不安全」，块内
// 临时寄存器池 {r8,r9} 几乎全函数失效。修复把取值类直接 return true，
// Len 保留 unknown 门禁；=0 精确复现修复前行为（供 A/B 与回退）。
static bool bt_p0a_on() {
    static const bool on = [] {
        const char* e = std::getenv("PYADAMAS_BT_P0A");
        return !(e != nullptr && e[0] == '0' && e[1] == '\0');
    }();
    return on;
}

// PYADAMAS_RA_BT_LOADSLOT（默认开；=0 回退旧判据）：多次使用的 load.slot
// 结果也参与块内临时寄存器分配。单次使用的 load.slot 有块内别名机制
//（整条装载不发），不抢寄存器；但多使用时别名不了，落栈后每个使用点都
// 要重载 —— 典型如「list 指针同时喂 len 与另一次取值」，块内临时寄存器
// 能把这组重载全部省掉。
static bool ra_bt_loadslot_on() {
    static const bool on = [] {
        const char* v = std::getenv("PYADAMAS_RA_BT_LOADSLOT");
        return v != nullptr && v[0] == '1' && v[1] == '\0';
    }();
    return on;
}

bool AsmGen::temp_reg_op_ok(const Inst& in) const {
        const bool p0a_fix = bt_p0a_on();
        switch (in.op) {
            case IrOp::ConstInt:
            case IrOp::ConstFloat:
            case IrOp::ConstStr:
            case IrOp::ConstNone:
            case IrOp::ConstBig:
            case IrOp::FuncAddr:
            case IrOp::FuncCode:
            case IrOp::Mov:
            case IrOp::Un:
            case IrOp::Cmp:
            case IrOp::LoadSlot:
            case IrOp::StoreSlot:
            case IrOp::LoadGlobal:
            case IrOp::LoadExtern:
            case IrOp::StoreGlobal:
                if (!p0a_fix) {
                    // 修复前：整组落入下面 Len 的 unknown 检查（坏行为）。
                    TypePtr at0 = ty_of(in.a);
                    if (at0 && at0->kind == TyKind::Unknown) return false;
                }
                return true;
            case IrOp::Len:
                // 0.951（内存审计 P0-A）：**unknown 操作数的 Len 现在发真调用**
                // （`call pa_any_len`），但这里仍把它当「无调用指令」放行 →
                // {r8,r9} 块内临时池里的活值在调用点既不 spill 也不屏蔽，
                // 而 pa_any_len 的调用链会用 caller-saved 的 r9 当临时寄存器。
                // GDB 实测：进 pa_any_len 时 r9=0x29，返回时 r9=0x…d000（被改）。
                // 静态类型已知时 Len 仍是两条 mov（无调用），保持放行。
                {
                    TypePtr at = ty_of(in.a);
                    if (at && at->kind == TyKind::Unknown) return false;
                }
                [[fallthrough]];
            case IrOp::IndexLoadUnchecked:
            case IrOp::IndexStoreUnchecked:
                // BCE kind0 证明快路径（imm==1，0.335）：纯 mov，无调用、
                // 不碰 scratch_val（序列只用 r0/r1/scratch_ptr/nv=rax 或
                // sl，都在块内临时池 {r8,r9} 外）→ 借池安全。普通 unchecked
                // 存储仍有 kind 冲突慢路径（pa_list_set 会返回，破坏 r8-r11）
                // → 不安全。降级器发的 unchecked 存储 imm 恒 0，不走这里。
                if (in.op == IrOp::IndexStoreUnchecked) {
                    if (in.imm != 1) return false;
                    TypePtr ct = ty_of(in.c);
                    return ct && !ir_is_heap(ct) && ct->kind != TyKind::Unknown;
                }
                return true;
            case IrOp::FieldLoad:
            case IrOp::PtrLoad:
            case IrOp::FieldStore:
            case IrOp::SlotAddr:
            case IrOp::Jump:
            case IrOp::Branch:
            case IrOp::Return:
                return true;
            case IrOp::IndexLoad: {
                // 字符串下标会真的调 pa_str_char_at；列表下标只有不会
                // 返回的越界慢路径，借用寄存器是安全的。
                TypePtr bt = ty_of(in.a);
                return !(bt && bt->kind == TyKind::Str);
            }
            case IrOp::Bin: {
                TypePtr t = in.ty;
                if (t && t->kind == TyKind::Str) return false;
                switch (in.bop) {
                    case BinKind::Add:
                    case BinKind::Sub:
                    case BinKind::Mul:
                    case BinKind::BitAnd:
                    case BinKind::BitOr:
                    case BinKind::BitXor:
                    case BinKind::Shl:
                    case BinKind::Shr:
                        return true;
                    case BinKind::Div:
                        // 浮点除法只用 xmm0，不碰 %r8–%r11；整数除法要
                        // %rax/%rdx，块内临时寄存器方案不适用。
                        return in.ty && in.ty->kind == TyKind::Float;
                    default:
                        return false;  // mod/floordiv/pow 用 %r8 或调运行时
                }
            }
            case IrOp::Convert: {
                TypePtr t = in.ty;
                return t && (t->kind == TyKind::Bool || t->kind == TyKind::Int ||
                             t->kind == TyKind::Float);
            }
            default:
                return false;
        }
    }

void AsmGen::assign_block_temp_regs() {
        if (opt_ < 1 || gen_) return;

        // 块内 def/use 位置索引。原来是每块新建三张 unordered_map<VReg, …>：
        // 逐指令 find/insert + 每个结点一次 malloc，perf 显示
        // _M_insert_unique_node + emplace_uniq + malloc/free 合计约 15% 编译
        // 时间（大函数上）。改成按 vreg 直接下标 + 脏项复位：查询「存在/
        // 不存在」与取值完全一致；ranges 的起点是定义位置、各不相同，
        // 排序后与迭代顺序无关，因此分配结果不变。
        size_t nv = f_->vreg_ty.size();
        std::vector<int> def_pos(nv, -1);
        std::vector<const Inst*> def_inst(nv, nullptr);
        std::vector<int> last_use(nv, -1);
        std::vector<VReg> touched;
        auto ensure_slot = [&](VReg r) {
            if (static_cast<size_t>(r) < nv) return;
            nv = static_cast<size_t>(r) + 1;
            def_pos.resize(nv, -1);
            def_inst.resize(nv, nullptr);
            last_use.resize(nv, -1);
        };

        for (const auto& b : f_->blocks) {
            // GPR 池（r8-r11）与浮点池（xmm3-7）独立门控：整数除法类
            // 指令踢出 GPR 池但不踢浮点池（见 fp_temp_op_ok）。
            bool safe = true, fp_safe = true;
            for (const auto& in : b.insts) {
                if (safe && !temp_reg_op_ok(in)) safe = false;
                if (fp_safe && !fp_temp_op_ok(in)) fp_safe = false;
                if (!safe && !fp_safe) break;
            }
            if (!safe && !fp_safe) continue;

            // 上一块碰过的项复位 —— 等价于原来每块新建三张空表。
            for (VReg r : touched) {
                def_pos[r] = -1;
                def_inst[r] = nullptr;
                last_use[r] = -1;
            }
            touched.clear();
            int pos = 0;
            for (const auto& in : b.insts) {
                auto touch = [&](VReg r) {
                    if (r == kNoReg) return;
                    ensure_slot(r);
                    if (last_use[r] < 0 && def_pos[r] < 0) touched.push_back(r);
                    last_use[r] = pos;
                };
                touch(in.a);
                touch(in.b);
                touch(in.c);
                for (VReg r : in.args) touch(r);
                if (in.dst != kNoReg) {
                    ensure_slot(in.dst);
                    if (last_use[in.dst] < 0 && def_pos[in.dst] < 0) touched.push_back(in.dst);
                    def_pos[in.dst] = pos;
                    def_inst[in.dst] = &in;
                }
                ++pos;
            }

            struct Range {
                int start;
                int end;
                VReg v;
            };
            // 分配一个寄存器池。除了线性扫描，还带拷贝合并提示：`v = a op b`
            // 且 a 的最后一个使用就是这条指令时，把 a 的寄存器直接分给 v。
            // 指令生成器看到目标寄存器就是左操作数时会原地算（`subsd b, a`），
            // 省掉一条 movsd / movq。
            //
            // 提示只接受本块临时池里的寄存器：跨块值和变量槽的寄存器在定义
            // 块之外还有读者，覆盖掉就错了。in_place_ok 再筛掉后端不能原地
            // 算的算子，避免白白占住寄存器。
            auto allocate = [&](std::vector<Range>& ranges, const std::vector<std::string>& pool,
                                auto in_place_ok) {
                std::ranges::sort(ranges, [](const Range& x, const Range& y) {
                    return x.start != y.start ? x.start < y.start : x.end < y.end;
                });
                // until[i]：池里第 i 个寄存器当前占用区间的最大结束位置。
                std::vector<int> until(pool.size(), -1);
                for (const auto& r : ranges) {
                    int pick = -1;
                    const Inst* di = def_inst[r.v];
                    if (di != nullptr && in_place_ok(*di)) {
                        VReg a = di->a;
                        const int lu = static_cast<size_t>(a) < nv ? last_use[a] : -1;
                        if (a != kNoReg && lu >= 0 && lu == r.start &&
                            a < vreg_reg_.size() && !vreg_reg_[a].empty() && !cross_block_[a]) {
                            for (size_t i = 0; i < pool.size(); ++i)
                                if (pool[i] == vreg_reg_[a] && until[i] <= r.start) {
                                    pick = static_cast<int>(i);
                                    break;
                                }
                        }
                    }
                    if (pick < 0) {
                        // 最近释放的优先，保持和原来 LIFO 自由表一致的行为。
                        for (size_t i = 0; i < pool.size(); ++i)
                            if (until[i] < r.start && (pick < 0 || until[i] >= until[pick]))
                                pick = static_cast<int>(i);
                    }
                    if (pick < 0) continue;  // 后面的区间更晚开始，仍可能排上
                    vreg_reg_[r.v] = pool[static_cast<size_t>(pick)];
                    until[static_cast<size_t>(pick)] =
                        std::max(until[static_cast<size_t>(pick)], r.end);
                }
            };

            if (safe) {
            std::vector<Range> ranges;
            for (size_t v = 0; v < nv; ++v) {
                const int d = def_pos[v];
                if (d < 0) continue;
                if (v >= f_->vreg_ty.size()) continue;
                if (cross_block_[v]) continue;
                if (last_use[v] < 0) continue;
                // unknown 的机器表示可能是浮点位模式（元素类型丢失的下标装载），
                // 浮点/可选类型同理：只给「确定是整数/指针」的值分配 GPR。
                TypePtr vt = f_->vreg_ty[v];
                if (!vt) continue;
                if (vt->kind == TyKind::Float || vt->kind == TyKind::Unknown ||
                    vt->kind == TyKind::Optional)
                    continue;
                IrOp op = def_inst[v]->op;
                // 常量可以延迟成立即数，不用占寄存器。
                if (op == IrOp::ConstInt || op == IrOp::ConstNone) continue;
                // LoadSlot：单次使用走块内别名（整条装载不发）；多次使用时
                // 别名不了，落栈后每个使用点都要重载 → 交给块内临时寄存器。
                if (op == IrOp::LoadSlot &&
                    (!ra_bt_loadslot_on() ||
                     (static_cast<size_t>(v) < use_count_.size() &&
                      use_count_[static_cast<size_t>(v)] <= 1)))
                    continue;
                ranges.push_back(Range{d, last_use[v], static_cast<VReg>(v)});
            }
            allocate(ranges, block_temp_pool_, [](const Inst& in) {
                if (in.op != IrOp::Bin) return false;
                switch (in.bop) {
                    case BinKind::Add:
                    case BinKind::Sub:
                    case BinKind::Mul:
                    case BinKind::BitAnd:
                    case BinKind::BitOr:
                    case BinKind::BitXor:
                    case BinKind::Shl:
                    case BinKind::Shr:
                        return true;
                    default:
                        return false;  // 除法/取模/幂走 rax/rdx 或运行时调用
                }
            });

            }
            if (fp_safe) {
            // 浮点临时值单独用 xmm3–7：和整型池互不影响。只收块内产生、
            // 块内用完且确定是 float 的纯计算值；LoadSlot 有自己的别名
            // 机制，会正常返回的调用类指令所在块进不到这里。
            std::vector<Range> fp_ranges;
            for (size_t v = 0; v < nv; ++v) {
                const int d = def_pos[v];
                if (d < 0) continue;
                if (v >= f_->vreg_ty.size()) continue;
                if (cross_block_[v]) continue;
                if (last_use[v] < 0) continue;
                TypePtr vt = f_->vreg_ty[v];
                if (!vt || vt->kind != TyKind::Float) continue;
                IrOp op = def_inst[v]->op;
                if (op != IrOp::Bin && op != IrOp::Un && op != IrOp::Convert &&
                    op != IrOp::ConstFloat && op != IrOp::Mov)
                    continue;
                fp_ranges.push_back(Range{d, last_use[v], static_cast<VReg>(v)});
            }
            allocate(fp_ranges, std::vector<std::string>(kFpTempRegs, kFpTempRegs + kMaxFpTempRegs),
                     [](const Inst& in) {
                         if (in.op != IrOp::Bin || !ir_is_float(in.ty)) return false;
                         return in.bop == BinKind::Add || in.bop == BinKind::Sub ||
                                in.bop == BinKind::Mul || in.bop == BinKind::Div;
                     });
            }
        }
    }

// ── 跨块 vreg 提升 ──────────────────────────────────────────
    //
    // 块内临时寄存器只给「定义和使用同块」的值；跨块的值（循环不变量、
    // 合并结果、循环边界等）一直住栈槽。这里把局部变量没用到的
    // callee-saved 寄存器按「使用次数 × 循环深度」分给最热的跨块整型 vreg：
    //   - 寄存器整函数独占，不与其他值复用，所以不需要活跃性分析；
    //   - callee-saved 跨函数调用不会被破坏，only has_handlers 的函数
    //     例外（longjmp 会回滚），整函数跳过；
    //   - 不做支配性校验：IR 的 vreg 定义先于使用，整函数独占寄存器
    //     天然满足「定义后一直有效」。
    /* ── 失败记录：统一浮点寄存器分配 ────────────────────────────────
 *
 * 试过把「命名变量槽」和「跨块 vreg」放进同一个池、按 spill cost 竞争
 * xmm8–15（取代原来 assign_slot_regs 先占满、assign_global_vreg_regs 捡剩
 * 的两趟分配）。**失败**，两个原因：
 *
 * 1. `ra_.slot_reg[s]` 是「整函数在寄存器」的布尔标记，代码生成器（slot_op）
 *    在任意指令处看到非空就直接用寄存器，**不做区间判断、不在边界插 move**。
 *    所以给「只活跃一小段」的槽分配寄存器是错的：区间外的读写会拿到过期
 *    寄存器值。实测 mandelbrot 的 s6 只活跃 7 个位置，分到 %xmm12 后
 *    输出从 2990360 变成 1。
 *
 * 2. 加「只收整函数活跃的槽」的限制后覆盖的槽太少 —— 实测 spectral_norm
 *    从 28ms 退化到 94ms（3.4x）。而让不活跃的槽「参与竞争但不占位」
 *    同样退化（93ms）。
 *
 * 结论：要真正统一，必须先让代码生成器支持「区间边界插 move」，即
 * live range splitting。那是独立的一轮工作，不是分配器内部能解决的。
 *
 * 现状保留原版的两趟分配，跨块浮点 vreg 只在「无调用」函数里提升
 * （那里没有调用点 spill 开销，纯赚）。 */
// PYADAMAS_RA_SLOTALIAS（默认开）：只读音寄存器别名（原 RA_OPT 的 P2）。
// 只读参数槽整函数驻留在 callee-saved 时，``v = load.slot s`` 的值恒等于槽
// 寄存器，直接别名掉这条 load（不占新寄存器、不改 n_saved_regs_）。R12 默认
// 打开这一步（RA_OPT 的 P1 同块跨调用提升仍默认关）。=0 回退到只做跨块提升。
static bool ra_slot_alias_on() {
    static const bool on = [] {
        const char* v = std::getenv("PYADAMAS_RA_SLOTALIAS");
        return !(v != nullptr && v[0] == '0' && v[1] == '\0');
    }();
    return on;
}

// PYADAMAS_RA_CALLER（默认开；=0 逐字节回退）：caller-saved 变量池。
// 跨块整型 vreg 在 callee-saved 池排满后不再一律落栈：若它的整条活跃区段
// 都在「不含会写 %r10/%r11 的指令」的区域里，就分配 caller-saved 变量池
// 寄存器（SysV r10/r11，见 TargetABI::var_caller）而不落栈。
static bool ra_caller_on() {
    static const bool on = [] {
        const char* v = std::getenv("PYADAMAS_RA_CALLER");
        return v != nullptr && v[0] == '1' && v[1] == '\0';
    }();
    return on;
}

void AsmGen::assign_global_vreg_regs() {
        // **每个函数都要清空**：这些是 AsmGen 的成员，跨函数累积。
        //
        // 原来只清 ra_.fp_promoted_slots（在 assign_slot_regs 里），漏了
        // ra_.fp_promoted_vregs —— 于是上一个函数提升的 vreg 编号会带到下一个
        // 函数，而 vreg 编号是函数内局部的：同一个编号在下一个函数里可能
        // 是整型，spill 就生成 `movsd %r9, 80(%rsp)`（%r9 不是 xmm）。
        // 实测 spectral_norm 的 mul_ata_2 把 v=39（int）当浮点写回。
        ra_.fp_promoted_vregs.clear();
        const size_t nv = f_->vreg_ty.size();
        vreg_reg_.assign(nv, std::string());

        block_temp_pool_.assign(target_abi().block_temps,
                                 target_abi().block_temps + target_abi().n_block_temps);
        // R36 ARG_HOIST：形参入口 ABI 寄存器直通的槽必须在整个「无调用块」
        // 里保持形参原值（后端靠它直读实参寄存器）。块内临时池若把同一个
        // 寄存器借给临时值，后面的 load.slot 直通就读到临时值（R36 事故
        // 194_vcall_abi：混合 ABI 形参 d/e 在 %r8/%r9，被块内临时池覆盖）。
        // 没有 pin 的函数池内容不变 —— 回退口径仍逐字节一致。
        if (!slot_entry_reg_.empty()) {
            std::erase_if(block_temp_pool_, [&](const std::string& r) {
                for (const char* e : slot_entry_reg_)
                    if (e != nullptr && r == e) return true;
                return false;
            });
        }
        global_imm_.clear();
        if (nv == 0) return;
        if (opt_ < 2 || gen_ || f_->has_handlers) return;

        // 跨块的 const.int 整函数当立即数：寄存器、栈槽都不占。所有使用
        // 点生成的都是 movq $imm / addq $imm / cmpq $imm 形态（比较和
        // 分支对立即数位置有专门处理，转换会先搬进 %rax）。
        std::vector<int64_t> const_imm(nv, 0);
        std::vector<uint8_t> is_const(nv, 0);
        for (const auto& b : f_->blocks)
            for (const auto& in : b.insts) {
                if (in.op != IrOp::ConstInt || in.dst == kNoReg || in.dst >= nv) continue;
                if (in.imm < INT32_MIN || in.imm > INT32_MAX) continue;
                const_imm[static_cast<size_t>(in.dst)] = in.imm;
                is_const[static_cast<size_t>(in.dst)] = 1;
            }
        for (size_t v = 0; v < nv; ++v) {
            if (!is_const[v]) continue;
            // P3：unknown dst 的常量不折叠（跳过 tag 写入）。
            if (tag_.tags_enabled && v < f_->vreg_ty.size() &&
                is_unk_ty(f_->vreg_ty[v]))
                continue;
            global_imm_[static_cast<VReg>(v)] =
                pa_format("${}", const_imm[v]);
        }

        struct Cand {
            int v;
            int uses;
        };
        // 使用点按所在块的循环深度加权：内层循环里读一次，实际执行次数
        // 是循环外读一次的几十倍，寄存器应该给它。
        std::vector<int> depth = block_loop_depth(*f_);
        // R12：版本化回退块（Block::cold，见 opt/loop.cpp / opt/intloop_bce.cpp）
        // 里的使用不给循环深度加权。守卫通过是版本化被选中的前提；回退路径
        // 的克隆副本（原循环体里的 row+c 等）与热副本静态 weight 相同，会靠
        // vreg 编号小抢走本就不多的 callee-saved 寄存器（nqueens 热循环每轮
        // 多 2 次栈往返）。PYADAMAS_RA_COLDW=0 回退到纯深度加权。
        static const bool coldw = [] {
            const char* v = std::getenv("PYADAMAS_RA_COLDW");
            return !(v != nullptr && v[0] == '0' && v[1] == '\0');
        }();
        std::vector<int64_t> weight(nv, 0);
        {
            int bi = 0;
            for (const auto& b : f_->blocks) {
                int d = depth[static_cast<size_t>(bi)];
                int64_t w = 1;
                if (!(coldw && b.cold))
                    for (int i = 0; i < d && i < 4; ++i) w *= 10;
                auto add = [&](VReg r) {
                    if (r != kNoReg && r < nv) weight[r] += w;
                };
                for (const auto& in : b.insts) {
                    add(in.a);
                    add(in.b);
                    add(in.c);
                    for (VReg r : in.args) add(r);
                }
                ++bi;
            }
        }
        std::vector<Cand> cands;
        for (size_t v = 0; v < nv; ++v) {
            if (!cross_block_[v]) continue;
            if (global_imm_.contains(static_cast<VReg>(v))) continue;
            TypePtr vt = f_->vreg_ty[v];
            if (!vt || vt->kind == TyKind::Float || vt->kind == TyKind::Unknown ||
                vt->kind == TyKind::Optional)
                continue;
            if (use_count_[v] == 0 || def_block_[v] < 0) continue;
            // RcMark 的值必须留在栈槽里：它是 RC 临时栈水位，跨整个函数
            // 存活。放进 callee 寄存器看似安全，但它会和槽寄存器/其它
            // vreg 的复用产生冲突，cleanup 拿到错水位 —— 实测 fasta 报
            // invalid temporary stack mark、binary_trees 报 refcount 错误。
            if (block_use_.is_rc_mark(static_cast<VReg>(v))) continue;
            cands.push_back(Cand{static_cast<int>(v), static_cast<int>(weight[v])});
        }
        // P2 只读槽 load 别名（RA_SLOTALIAS，R12 默认开）+ P1 同块调用块候选
        // （RA_OPT，默认关）。两者都没开时整段跳过，候选池与基线逐位相同
        // （asm 逐字节不变）。门槛（opt_>=2 / 非生成器 / 非 has_handlers）由
        // 本函数入口统一把守。
        std::vector<Cand> ra_extra;
        const bool slot_alias = ra_opt_ || ra_slot_alias_on();
        if (slot_alias) {
            const std::vector<char> aliased = ra_opt_readonly_alias();
            if (ra_opt_) {
                for (const auto& [v, w] : ra_opt_call_block_cands(weight))
                    if (!aliased[static_cast<size_t>(v)])
                        ra_extra.push_back(Cand{v, w});
            }
            // 已别名的 vreg 已有位置（槽寄存器），从候选池剔除，
            // 不再另占一个寄存器。
            std::erase_if(cands, [&](const Cand& c) {
                return aliased[static_cast<size_t>(c.v)] != 0;
            });
        }
        // flag-on 时候选可能全被别名剔除：整型分配循环空转即可，后面的
        // 无调用块临时池 / 浮点提升路径照常走（与「原本有候选」一致）。
        if (cands.empty() && !slot_alias) return;
        std::ranges::sort(cands, [](const Cand& a, const Cand& b) {
            return a.uses != b.uses ? a.uses > b.uses : a.v < b.v;
        });
        // **P1 只捡跨块候选挑剩的寄存器，不按权重插队。**
        // 实测教训（nbody −1.5%）：P1 按权重混排会把已有跨块 vreg 挤出
        // 寄存器落栈，weight（使用次数×10^深度）误判冷热时就是净回归。
        // 排在跨块候选之后追加 → 现有分配一个不动，P1 只填真正的空位，
        // 结构性保证「不劣化已有分配」。
        if (ra_opt_ && !ra_extra.empty()) {
            std::ranges::sort(ra_extra, [](const Cand& a, const Cand& b) {
                return a.uses != b.uses ? a.uses > b.uses : a.v < b.v;
            });
            cands.insert(cands.end(), ra_extra.begin(), ra_extra.end());
        }
        // **vreg 从 n_saved_regs_ 开始用，正好是槽占完之后剩下的那部分。**
        //
        // 槽占 kSlotRegs()[0 .. n_saved_regs_)，从 n_saved_regs_ 起分配
        // 不会与槽冲突。剩下的 kSlotRegs() 不够时，跨块 vreg 还有后面的
        // %r8-%r11（block_temps，调用点会保存）路径。
        int next = n_saved_regs_;
        size_t ci = 0;
        for (; ci < cands.size() && next < kMaxSlotRegs(); ++ci)
            vreg_reg_[static_cast<size_t>(cands[ci].v)] = kSlotRegs()[next++];
        n_saved_regs_ = next;

        // 无调用函数里 %r8–%r11 也不会被任何指令破坏：再拿至多两个
        // 承载最热的跨块值，剩下的留给块内临时寄存器。
        bool call_free = true;
        for (const auto& b : f_->blocks) {
            for (const auto& in : b.insts)
                if (!temp_reg_op_ok(in)) {
                    call_free = false;
                    break;
                }
            if (!call_free) break;
        }
        if (call_free) {
            // 从**过滤后的**池里取（ARG_HOIST：被形参直通占用的实参寄存器
            // 不能借给跨块值；无 pin 时池 == target_abi().block_temps，逐个
            // 取值不变）。
            int used = 0;
            for (; ci < cands.size() && used < 2 &&
                   used < static_cast<int>(block_temp_pool_.size());
                 ++ci, ++used)
                vreg_reg_[static_cast<size_t>(cands[ci].v)] =
                    block_temp_pool_[static_cast<size_t>(used)];
            if (used > 0)
                block_temp_pool_.erase(block_temp_pool_.begin(),
                                       block_temp_pool_.begin() + used);
        }
        // ── caller-saved 变量池：无调用区域（PYADAMAS_RA_CALLER，默认开）──
        //
        // callee-saved 池（6 个，整型槽先按活跃区间分配）排满后，剩余的最热
        // 跨块整型 vreg 一律落栈。但它们中的一部分整条活跃区段都在「不含
        // 调用、也不含借 %r10/%r11 的发射序列」的区域里（典型：循环前置块
        // 算出的 list data 指针，循环体无调用、每轮读一次）；SysV 的
        // %r10/%r11 在无调用区域里是自由的（块内临时池只借 %r8/%r9），
        // 放进去就不必每次使用都从栈重载。
        //
        // 安全条件（保守、充分）：vreg 单定义；类型确定 int/bool（非 GC 根、
        // 无 RC 语义）；从定义块出发到**每个**使用块的**每条**路径上都没有
        //「会写 caller 池寄存器」的指令（块级 must 分析）。这类指令 = 不满足
        // temp_reg_op_ok 的指令（调用/整数除模/容器分配/虚拟调用…，其发射
        // 序列借用 %r10/%r11）与字符串比较（快路径把 data 指针装进 %r10/%r11
        // 逐字节比较）。handler/生成器函数在本函数入口已整段挡掉。
        if (ra_caller_on() && ci < cands.size() && target_abi().n_var_caller > 0) {
            const int nb = static_cast<int>(f_->blocks.size());
            // 1) 块级「破坏 caller 池」标记。
            auto clob = [&](const Inst& in) {
                if (!temp_reg_op_ok(in)) return true;
                if (in.op != IrOp::Cmp) return false;
                auto nonnum = [&](VReg r) {
                    if (r == kNoReg || static_cast<size_t>(r) >= nv) return false;
                    TypePtr t = f_->vreg_ty[static_cast<size_t>(r)];
                    return !(t && (t->kind == TyKind::Int || t->kind == TyKind::Bool ||
                                   t->kind == TyKind::Float));
                };
                return nonnum(in.a) || nonnum(in.b);
            };
            std::vector<uint8_t> block_clob(static_cast<size_t>(nb), 0);
            for (int b = 0; b < nb; ++b)
                for (const auto& in : f_->blocks[static_cast<size_t>(b)].insts)
                    if (clob(in)) {
                        block_clob[static_cast<size_t>(b)] = 1;
                        break;
                    }
            // 2) CFG 后继/前驱（与 assign_vreg_slots 同口径）。
            std::vector<std::vector<int>> succ(static_cast<size_t>(nb)),
                preds(static_cast<size_t>(nb));
            for (int b = 0; b < nb; ++b) {
                const auto& insts = f_->blocks[static_cast<size_t>(b)].insts;
                auto add = [&](int t) {
                    if (t >= 0 && t < nb) {
                        succ[static_cast<size_t>(b)].push_back(t);
                        preds[static_cast<size_t>(t)].push_back(b);
                    }
                };
                if (insts.empty()) {
                    if (b + 1 < nb) add(b + 1);
                    continue;
                }
                const Inst& last = insts.back();
                switch (last.op) {
                    case IrOp::Jump: add(last.target); break;
                    case IrOp::Branch: add(last.target); add(last.target2); break;
                    case IrOp::Return:
                    case IrOp::GenYield:
                    case IrOp::GenAwait:
                    case IrOp::GenRethrow:
                    case IrOp::GenDone: break;
                    default: add(b + 1); break;
                }
            }
            // 3) 剩余候选里挑 int/bool、还没分配位置的。
            std::vector<int> rem;
            std::vector<int> rem_idx(nv, -1);
            for (size_t k = ci; k < cands.size(); ++k) {
                const int v = cands[k].v;
                if (v < 0 || static_cast<size_t>(v) >= nv) continue;
                if (!vreg_reg_[static_cast<size_t>(v)].empty()) continue;
                if (global_imm_.contains(static_cast<VReg>(v))) continue;
                TypePtr vt = f_->vreg_ty[static_cast<size_t>(v)];
                if (!vt || (vt->kind != TyKind::Int && vt->kind != TyKind::Bool))
                    continue;
                // LoadSlot/常量定义的值放栈上本来就能被使用点直接当内存操作数
                //（或延迟成立即数），放寄存器不省指令；浅拷贝还会掩盖真正
                // 需要寄存器的计算值（E1 的 data 指针是 field.load 定义）。
                const int db = def_block_[static_cast<size_t>(v)];
                if (db < 0) continue;
                bool copy_def = false;
                for (const auto& in : f_->blocks[static_cast<size_t>(db)].insts)
                    if (in.dst == static_cast<VReg>(v) &&
                        (in.op == IrOp::LoadSlot || in.op == IrOp::ConstInt ||
                         in.op == IrOp::ConstNone)) {
                        copy_def = true;
                        break;
                    }
                if (copy_def) continue;
                rem_idx[static_cast<size_t>(v)] = static_cast<int>(rem.size());
                rem.push_back(v);
            }
            if (!rem.empty()) {
                // 4) 一次扫描：每个候选的定义块/定义次数/使用块。
                std::vector<int> dcount(rem.size(), 0), dblk(rem.size(), -1);
                std::vector<std::vector<int>> ublk(rem.size());
                std::vector<int> stamp(rem.size(), -1);
                for (int b = 0; b < nb; ++b) {
                    for (const auto& in : f_->blocks[static_cast<size_t>(b)].insts) {
                        auto use = [&](VReg r) {
                            if (r == kNoReg || static_cast<size_t>(r) >= nv) return;
                            const int ri = rem_idx[static_cast<size_t>(r)];
                            if (ri < 0) return;
                            if (stamp[static_cast<size_t>(ri)] == b) return;
                            stamp[static_cast<size_t>(ri)] = b;
                            ublk[static_cast<size_t>(ri)].push_back(b);
                        };
                        use(in.a);
                        use(in.b);
                        use(in.c);
                        for (VReg r : in.args) use(r);
                        if (in.dst != kNoReg && static_cast<size_t>(in.dst) < nv) {
                            const int ri = rem_idx[static_cast<size_t>(in.dst)];
                            if (ri >= 0) {
                                ++dcount[static_cast<size_t>(ri)];
                                dblk[static_cast<size_t>(ri)] = b;
                            }
                        }
                    }
                }
                // 5) 每个不同定义块算一次「从该块出发 must-clean」的块状态。
                //    out[b] = 从 def 块入口到 b 出口的每条路径都无破坏指令。
                //    回到 def 块的路径按「def 会重新定义」处理（out[def] 固定
                //    为 def 块自身是否干净），这正是单定义 SSA 的性质。
                std::vector<int> seen_def;
                std::vector<std::vector<uint8_t>> reg_reach, reg_out;
                auto region = [&](int d) -> size_t {
                    for (size_t i = 0; i < seen_def.size(); ++i)
                        if (seen_def[i] == d) return i;
                    std::vector<uint8_t> reach(static_cast<size_t>(nb), 0);
                    std::vector<int> work{d};
                    reach[static_cast<size_t>(d)] = 1;
                    while (!work.empty()) {
                        const int b = work.back();
                        work.pop_back();
                        for (int s2 : succ[static_cast<size_t>(b)])
                            if (!reach[static_cast<size_t>(s2)]) {
                                reach[static_cast<size_t>(s2)] = 1;
                                work.push_back(s2);
                            }
                    }
                    std::vector<uint8_t> out(static_cast<size_t>(nb), 0);
                    for (int b = 0; b < nb; ++b)
                        out[static_cast<size_t>(b)] =
                            static_cast<uint8_t>(reach[static_cast<size_t>(b)]);
                    out[static_cast<size_t>(d)] =
                        block_clob[static_cast<size_t>(d)] ? 0 : 1;
                    bool chg = true;
                    while (chg) {
                        chg = false;
                        for (int b = 0; b < nb; ++b) {
                            if (!reach[static_cast<size_t>(b)] || b == d) continue;
                            bool any = false, must = true;
                            for (int p : preds[static_cast<size_t>(b)])
                                if (reach[static_cast<size_t>(p)]) {
                                    any = true;
                                    if (!out[static_cast<size_t>(p)]) {
                                        must = false;
                                        break;
                                    }
                                }
                            const uint8_t v2 =
                                (any && must && !block_clob[static_cast<size_t>(b)]) ? 1 : 0;
                            if (v2 != out[static_cast<size_t>(b)]) {
                                out[static_cast<size_t>(b)] = v2;
                                chg = true;
                            }
                        }
                    }
                    seen_def.push_back(d);
                    reg_reach.push_back(std::move(reach));
                    reg_out.push_back(std::move(out));
                    return seen_def.size() - 1;
                };
                // 6) 按 weight 顺序（cands 已排序）分配 caller 池，一值一寄存器。
                int nc_used = 0;
                for (size_t k = ci; k < cands.size() && nc_used < target_abi().n_var_caller;
                     ++k) {
                    const int v = cands[k].v;
                    if (v < 0 || static_cast<size_t>(v) >= nv) continue;
                    const int ri = rem_idx[static_cast<size_t>(v)];
                    if (ri < 0) continue;
                    if (dcount[static_cast<size_t>(ri)] != 1 ||
                        dblk[static_cast<size_t>(ri)] < 0)
                        continue;
                    if (ublk[static_cast<size_t>(ri)].empty()) continue;
                    const size_t gi = region(dblk[static_cast<size_t>(ri)]);
                    bool ok = true;
                    for (int ub : ublk[static_cast<size_t>(ri)])
                        if (!reg_out[gi][static_cast<size_t>(ub)]) {
                            ok = false;
                            break;
                        }
                    if (!ok) continue;
                    vreg_reg_[static_cast<size_t>(v)] =
                        target_abi().var_caller[nc_used];
                    if (std::getenv("PYADAMAS_RA_DEBUG"))
                        std::fprintf(stderr, "[ra]   caller-pool v%u -> %s (def bb%d)\n",
                                     static_cast<unsigned>(v),
                                     target_abi().var_caller[nc_used],
                                     dblk[static_cast<size_t>(ri)]);
                    ++nc_used;
                }
                if (nc_used > 0 && std::getenv("PYADAMAS_RA_DEBUG"))
                    std::fprintf(stderr, "[ra] %s: caller-pool %d/%d vregs\n",
                                 f_->name.c_str(), nc_used,
                                 static_cast<int>(rem.size()));
            }
        }
        // 跨块浮点 vreg 提升：只在「无调用」函数里做。
        //
        // SysV 下 xmm8–15 是 caller-saved，有调用的函数需要每个调用点",
        // spill/reload。这套机制存在（ra_.fp_promoted_vregs），但实测收益为
        // 负：nbody 的 advance 有 7 个浮点变量 + 4 个跨块临时值竞争 8 个
        // xmm，变量优先的分配已经是最优；把临时值也塞进来反而挤掉变量。
        //
        // 保留无调用函数里的提升（那里没有调用点开销，纯赚）。
        bool call_free_fp = true;
        for (const auto& b : f_->blocks) {
            for (const auto& in : b.insts)
                if (!temp_reg_op_ok(in)) { call_free_fp = false; break; }
            if (!call_free_fp) break;
        }
        if (call_free_fp) {
            size_t fp_base = ra_.fp_promoted_slots.size();
            if (fp_base < static_cast<size_t>(kMaxFpSlotRegs())) {
                std::vector<Cand> fcands;
                for (size_t v = 0; v < nv; ++v) {
                    if (!cross_block_[v] || !vreg_reg_[v].empty()) continue;
                    TypePtr vt = f_->vreg_ty[v];
                    if (!vt || vt->kind != TyKind::Float) continue;
                    if (use_count_[v] == 0 || def_block_[v] < 0) continue;
                    fcands.push_back(Cand{static_cast<int>(v), static_cast<int>(weight[v])});
                }
                std::ranges::sort(fcands, [](const Cand& a, const Cand& b) {
                    return a.uses != b.uses ? a.uses > b.uses : a.v < b.v;
                });
                size_t used_fp = 0;
                for (const auto& cd : fcands) {
                    if (fp_base + used_fp >= static_cast<size_t>(kMaxFpSlotRegs())) break;
                    vreg_reg_[static_cast<size_t>(cd.v)] = kFpSlotRegs()[fp_base + used_fp];
                    ra_.fp_promoted_vregs.push_back(cd.v);
                    ++used_fp;
                }
            }
        }
    }
// ── 生成期字符串缓存 ────────────────────────────────────────
}  // namespace pyadamas
