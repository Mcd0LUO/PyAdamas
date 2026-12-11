// opt/arg_hoist.cpp —— R36：调用实参纯计算上提（PYADAMAS_ARG_HOIST，默认开；=0 逐字节回退）
//
// 目标形态（fib 类自递归双调用）：
//
//   bb: %a = load.slot p        ; p 是只读整型形参
//       %b = const.int C
//       %c = bin.sub %a, %b
//       %d = call.direct f(%c)
//       %e = load.slot p        ; 第二个调用的实参计算在第一个调用之后
//       %f = const.int D
//       %g = bin.sub %e, %f
//       %h = call.direct f(%g)
//
// 把第二个调用实参的**纯计算链**（%e/%f/%g，及更长的传递链）上提到块内
// 第一个调用之前。之后形参 p 的全部读取都落在「第一次调用之前」，后端
// 的形参寄存器直通（backend/block.cpp 的 compute_param_entry_regs）就能
// 让 p 全程留在入口 ABI 实参寄存器里：不落槽、不提升 callee-saved、
// 省掉每调用的 push/pop。实测 fib 循环口径墙钟 −10%（docs/arch/85）。
//
// 判据（纯 IR 结构，不看函数名/基准名）：
//   * 链上每条指令必须纯（opt_may_raise 为假）：常量 / 只读标量槽的
//     LoadSlot / 整数或浮点的 Bin·Un·Cmp·Convert（div·mod·int(未定) 会抛，
//     一概不搬 —— 搬过调用会改变异常先后）；
//   * R37：`not x` 在 x 静态类型是 unknown 时发射的是 pa_truth_unknown
//     **运行时调用**（不是纯指令）—— 操作数类型逐个检查，unknown 拒绝；
//   * 链上的 LoadSlot 只允许**全函数只读**的 int/bool 形参槽（无 StoreSlot /
//     SlotAddr / 运行时写槽），这样跨调用搬动不会读到不同值；
//   * 链上其它操作数必须在块内、且在目标点（块内第一个调用）之前已定义；
//     定义在别的块或多重定义的 vreg 一律拒绝（保守）；
//   * 只在「入口到该块沿途没有任何调用」的块里搬（valid_in），否则搬了
//     也不会让形参直通生效；链里至少含一条这种形参 LoadSlot，避免无关重排。
//
// 安全性：搬动的都是不抛、无副作用、只读输入的运算，提前执行不可观测；
// 唯一代价是 vreg 活跃区间变长（可能多占一个槽），只在命中上述形态时发生。
#include "opt/detail.h"

#include <algorithm>
#include <cstdlib>
#include <vector>

namespace pyadamas {
namespace optdetail {

namespace {

// 开关（默认开；=0 逐字节回退）。与后端形参寄存器直通共用 PYADAMAS_ARG_HOIST。
bool arg_hoist_on() {
    static const bool on = [] {
        /* R37：判据修复后翻回默认开（=0 逐字节回退）。R36 的 27 例 difftest
           误编译根因有三类（docs/arch/85-r36-fib.md §6）：①形参入口寄存器被
           块内临时池借用（混合 ABI 形参落在 %r8/%r9）；②入口寄存器表在生成器
           函数上不重置（生成器 resume 读到上一个函数的 pin）；③load 上提到
           块首后「第一个破坏点」按 load 处计算，使用点在破坏点之后也放行。 */
        const char* v = std::getenv("PYADAMAS_ARG_HOIST");
        return !(v != nullptr && v[0] == '0' && v[1] == '\0');
    }();
    return on;
}

bool arg_hoist_is_call(IrOp op) {
    switch (op) {
        case IrOp::Call:
        case IrOp::CallRt:
        case IrOp::CallExtern:
        case IrOp::CallPtr:
        case IrOp::CallDirect:
        case IrOp::VCall:
        case IrOp::VCallStatic:
        case IrOp::SuperVCall:
        case IrOp::Setjmp:
            return true;
        default:
            return false;
    }
}

bool arg_hoist_int_bool(const TypePtr& t) {
    return t && (t->kind == TyKind::Int || t->kind == TyKind::Bool);
}

// 链上允许的指令：纯 + 不抛（opt_may_raise 是仓库唯一事实来源）。
bool arg_hoist_inst_ok(const Inst& in, const IRFunction& fn,
                       const std::vector<char>& ro_param_slot) {
    switch (in.op) {
        case IrOp::ConstInt:
        case IrOp::ConstFloat:
        case IrOp::ConstNone:
        case IrOp::Mov:
            return true;
        case IrOp::LoadSlot:
            return in.idx >= 0 && in.idx < static_cast<int>(ro_param_slot.size()) &&
                   ro_param_slot[static_cast<size_t>(in.idx)];
        case IrOp::Bin:
        case IrOp::Un:
            if (opt_may_raise(in, &fn)) return false;
            // `not unknown` 的发射是 pa_truth_unknown 运行时调用（不是纯指令）；
            // 上提一个调用会改变调用顺序/临时栈观察点，直接拒绝。操作数取
            // 静态类型：Un 的结果类型恒为 bool，只看结果会把这种形态放过去。
            {
                TypePtr at = (in.a != kNoReg && static_cast<size_t>(in.a) < fn.vreg_ty.size())
                                 ? fn.vreg_ty[static_cast<size_t>(in.a)]
                                 : nullptr;
                if (!at || at->kind == TyKind::Unknown) return false;
            }
            return arg_hoist_int_bool(in.ty) || (in.ty && ir_is_float(in.ty));
        case IrOp::Convert:
            if (opt_may_raise(in, &fn)) return false;
            return in.ty && (in.ty->kind == TyKind::Int || in.ty->kind == TyKind::Bool ||
                             ir_is_float(in.ty));
        case IrOp::Cmp: {
            // 比较不抛；只收整数/布尔操作数（字符串比较走调用，不会是这个形态）。
            auto ok = [&](VReg v) {
                TypePtr t =
                    (v != kNoReg && static_cast<size_t>(v) < fn.vreg_ty.size())
                        ? fn.vreg_ty[static_cast<size_t>(v)]
                        : nullptr;
                return !t || arg_hoist_int_bool(t);
            };
            return ok(in.a) && ok(in.b);
        }
        default:
            return false;
    }
}

// 入口到每个块沿途「从未执行过调用」的必须性分析（AND 语义）。
std::vector<char> arg_hoist_call_free_in(const IRFunction& fn) {
    const int nb = static_cast<int>(fn.blocks.size());
    std::vector<char> has_call(static_cast<size_t>(nb), 0);
    std::vector<std::vector<int>> preds(static_cast<size_t>(nb));
    for (int b = 0; b < nb; ++b) {
        for (const auto& in : fn.blocks[static_cast<size_t>(b)].insts)
            if (arg_hoist_is_call(in.op)) has_call[static_cast<size_t>(b)] = 1;
        const auto& insts = fn.blocks[static_cast<size_t>(b)].insts;
        auto add = [&](int t) {
            if (t >= 0 && t < nb) preds[static_cast<size_t>(t)].push_back(b);
        };
        if (insts.empty()) {
            add(b + 1);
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
            case IrOp::GenDone:
                break;
            default: add(b + 1); break;
        }
    }
    // 必须性（must）分析：in[b] = 所有前驱的 out 都成立；entry 为真。
    std::vector<char> in(static_cast<size_t>(nb), 0);
    std::vector<char> out(static_cast<size_t>(nb), 0);
    if (nb > 0) in[0] = 1;
    bool changed = true;
    int guard = 0;
    while (changed && guard++ < 2000) {
        changed = false;
        for (int b = 0; b < nb; ++b) {
            char nin;
            if (b == 0) {
                nin = 1;
            } else if (preds[static_cast<size_t>(b)].empty()) {
                nin = 0;  // 不可达块：保守当作已调用过
            } else {
                nin = 1;
                for (int p : preds[static_cast<size_t>(b)])
                    if (!out[static_cast<size_t>(p)]) { nin = 0; break; }
            }
            const char nout = nin && !has_call[static_cast<size_t>(b)];
            if (nin != in[static_cast<size_t>(b)] || nout != out[static_cast<size_t>(b)]) {
                in[static_cast<size_t>(b)] = nin;
                out[static_cast<size_t>(b)] = nout;
                changed = true;
            }
        }
    }
    return in;
}

}  // namespace

bool arg_hoist_function(IRFunction& fn) {
    if (!arg_hoist_on()) return false;
    if (fn.is_generator || fn.has_handlers || !fn.eh_regions.empty()) return false;
    const int ns = static_cast<int>(fn.slot_ty.size());
    if (ns == 0 || fn.params.empty()) return false;
    // 只读标量形参槽（LoadSlot 可安全跨调用提前）。
    std::vector<char> written(static_cast<size_t>(ns), 0);
    for (const auto& b : fn.blocks)
        for (const auto& in : b.insts) {
            if (in.idx < 0 || in.idx >= ns) continue;
            if (in.op == IrOp::StoreSlot || in.op == IrOp::SlotAddr ||
                (in.op == IrOp::CallRt &&
                 in.imm == static_cast<int64_t>(RtFn::DictTryGet)))
                written[static_cast<size_t>(in.idx)] = 1;
        }
    std::vector<char> ro_param_slot(static_cast<size_t>(ns), 0);
    for (const auto& p : fn.params) {
        const int s = p.slot;
        if (s < 0 || s >= ns) continue;
        if (!arg_hoist_int_bool(p.ty)) continue;
        if (s < static_cast<int>(fn.slot_unknown.size()) && fn.slot_unknown[static_cast<size_t>(s)])
            continue;
        if (written[static_cast<size_t>(s)]) continue;
        ro_param_slot[static_cast<size_t>(s)] = 1;
    }
    bool any_ro = false;
    for (char c : ro_param_slot)
        if (c) any_ro = true;
    if (!any_ro) return false;
    const std::vector<char> call_free_in = arg_hoist_call_free_in(fn);
    const size_t nv = fn.vreg_ty.size();
    bool changed_any = false;
    for (size_t b = 0; b < fn.blocks.size(); ++b) {
        if (!call_free_in[b]) continue;  // 搬了也不会让形参直通生效
        std::vector<Inst>& insts = fn.blocks[b].insts;
        // 快速判据：块内存在「第一个调用之后的只读形参 LoadSlot」才值得做。
        {
            bool has_call = false, need = false;
            for (const auto& in : insts) {
                if (arg_hoist_is_call(in.op)) has_call = true;
                else if (has_call && in.op == IrOp::LoadSlot && in.idx >= 0 &&
                         in.idx < ns && ro_param_slot[static_cast<size_t>(in.idx)])
                    need = true;
            }
            if (!need) continue;
        }
        for (int iter = 0; iter < 8; ++iter) {
            const int n = static_cast<int>(insts.size());
            int fc = -1;
            for (int i = 0; i < n; ++i)
                if (arg_hoist_is_call(insts[static_cast<size_t>(i)].op)) { fc = i; break; }
            if (fc < 0) break;
            // 块内定义位置（多重定义 -2 = 拒绝）。
            std::vector<int> defpos(nv, -1);
            bool dup = false;
            for (int i = 0; i < n; ++i) {
                const VReg d = insts[static_cast<size_t>(i)].dst;
                if (d == kNoReg || static_cast<size_t>(d) >= nv) continue;
                int& dp = defpos[static_cast<size_t>(d)];
                if (dp >= 0) { dp = -2; dup = true; } else if (dp == -1) { dp = i; }
            }
            (void)dup;
            bool moved = false;
            for (int i = fc + 1; i < n && !moved; ++i) {
                const Inst call = insts[static_cast<size_t>(i)];  // 拷贝：下面会搬动
                if (!arg_hoist_is_call(call.op)) continue;
                std::vector<int> cone;
                std::vector<char> in_cone(static_cast<size_t>(n), 0);
                // 不用迭代器区间构造：GCC 15 -O2 会对该形态误报
                // -Wfree-nonheap-object（把 vector 析构的 delete 认成非堆指针）。
                std::vector<VReg> work;
                work.reserve(call.args.size());
                for (VReg r : call.args) work.push_back(r);
                bool ok = true, has_ro_load = false;
                while (!work.empty() && ok) {
                    const VReg v = work.back();
                    work.pop_back();
                    if (v == kNoReg) continue;
                    if (static_cast<size_t>(v) >= nv) { ok = false; break; }
                    const int d = defpos[static_cast<size_t>(v)];
                    if (d < 0) { ok = false; break; }  // 别的块 / 多重定义
                    if (d <= fc) continue;             // 目标点之前已可用
                    if (d >= i) { ok = false; break; }
                    if (in_cone[static_cast<size_t>(d)]) continue;
                    const Inst& h = insts[static_cast<size_t>(d)];
                    if (!arg_hoist_inst_ok(h, fn, ro_param_slot)) { ok = false; break; }
                    in_cone[static_cast<size_t>(d)] = 1;
                    cone.push_back(d);
                    if (h.op == IrOp::LoadSlot) has_ro_load = true;
                    if (h.a != kNoReg) work.push_back(h.a);
                    if (h.b != kNoReg) work.push_back(h.b);
                    if (h.c != kNoReg) work.push_back(h.c);
                    for (VReg r : h.args) work.push_back(r);
                }
                if (!ok || !has_ro_load || cone.empty()) continue;
                std::sort(cone.begin(), cone.end());
                // 插到「尽可能早」的合法位置：目标点 = max(链外操作数的定义点)+1，
                // 至少 0。为什么不插在 fc（第一个调用之前）—— 那样会落在第一个
                // 调用自己的实参计算链中间，打断「Bin 结果直入实参寄存器」的相邻
                // 融合（fib 实测多出 mov+store+load 三条）。必须在 erase 之前用
                // 旧下标算，再按「删除点在插入点之前」的个数折算成删除后的下标。
                int insert_pos = 0;
                for (int k : cone) {
                    const Inst& h = insts[static_cast<size_t>(k)];
                    auto bump = [&](VReg v) {
                        if (v == kNoReg || static_cast<size_t>(v) >= nv) return;
                        const int d = defpos[static_cast<size_t>(v)];
                        if (d >= 0 && !in_cone[static_cast<size_t>(d)] && d + 1 > insert_pos)
                            insert_pos = d + 1;
                    };
                    bump(h.a);
                    bump(h.b);
                    bump(h.c);
                    for (VReg r : h.args) bump(r);
                }
                std::vector<Inst> moved_insts;
                moved_insts.reserve(cone.size());
                for (int k : cone) moved_insts.push_back(insts[static_cast<size_t>(k)]);
                int shifted = 0;
                for (int k : cone)
                    if (k < insert_pos) ++shifted;
                for (int k = static_cast<int>(cone.size()) - 1; k >= 0; --k)
                    insts.erase(insts.begin() + cone[static_cast<size_t>(k)]);
                insts.insert(insts.begin() + (insert_pos - shifted), moved_insts.begin(),
                             moved_insts.end());
                moved = true;
                changed_any = true;
            }
            if (!moved) break;
        }
    }
    return changed_any;
}

}  // namespace optdetail
}  // namespace pyadamas
