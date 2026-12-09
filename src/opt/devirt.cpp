// opt/devirt.cpp —— 去虚拟化（devirt）
//
// 本文件有两个 pass：
//   * devirt_module（无条件，lower_module 调用）：经全局/槽函数变量的间接
//     调用 → call.direct；
//   * devirt_vcall_module（PYADAMAS_DEVIRT_VCALL 门控，optimize_ir 最前面调用）：
//     虚调用 VCall → call.direct：A 槽实现全局唯一（P5 兜底）∪ B 接收者静态类
//     的子类闭包内槽实现唯一（P7 特化）。见文件末尾的说明。
//
// ── devirt_module ──────────────────────────────────────────────
//
// 目标形态（内层循环里每次迭代都白跑一遍统一约定的经典写法）：
//
//   %21 = load.global g1        ; func(int, int) -> float
//   %24 = call %21(%22, %23)    ; float
//
// 间接调用按「统一调用约定」装填：第 i 个实参进第 i 个**整型**寄存器，被调
// 一侧再由 closure shim 按真实签名重排（浮点实参/返回值都要搬一遍）。全局里
// 装的是哪个函数在编译期其实是唯一的，只要能证明这一点，就可以把它改写成
// call.direct（真实 ABI 装填 + 直接下标），省掉 shim，并让后端/向量化/内联
// 看到的不再是一个不透明调用。
//
// 判据全部是 IR 结构性质（与源码名字/基准无关），任一条证不出来就放过：
//
//   1. 被调操作数由 load.global / load.slot 定义（可穿过 mov 别名链）；
//   2. 全局：整个模块里**恰好一次** store.global，且它的值在同函数内可解析成
//      func.addr（函数下标）；全局从未被 global.addr 取过地址（否则可能被
//      间接改写）。只对入口模块生效 —— 非入口模块导出的全局符号会被导入方
//      改写，静态唯一性不成立。
//   3. 槽：函数内「可能到达该调用点」的 store.slot 恰好一条，且它**支配**调用
//      点（形参槽在入口有一份调用方给的初始值、不在 IR 里，只有支配才证得出调
//      用点看到的一定是这条 store 的值）；值同样解析成已知函数；槽从未被
//      slot.addr 取过地址；函数内不含 setjmp/EH 标记（longjmp 绕开 CFG，可达
//      性/支配性都推不出槽值）。
//   4. 被调函数：非生成器、无闭包环境（env_slot < 0，直调没有 %r10 传递通道）、
//      形参个数与实参一致、实参与返回类型逐项 type_eq —— 只有类型逐项相同，
//      「统一约定 + shim」才与真实 ABI 逐位等价（实参寄存器类别、栈实参位置、
//      返回值寄存器都一致）。
//   5. 调用点所在函数不是生成器/协程（帧槽在创建时已固定，不做任何形状改动）。
//
// 改写：op = call.direct、idx = 函数下标（Operand::func）、a 清空；args 原样，
// ty 不变，实参个数/顺序一个字都不动。
#include "opt/opt.h"
#include "typecheck/types.h"  // ClassInfo::name（接收者静态类型 → IR 类号）

#include <cstdio>
#include <cstdlib>
#include <unordered_map>
#include <vector>
#include <algorithm>
#include <utility>

namespace pyadamas {
namespace {

using DefMap = std::unordered_map<VReg, const Inst*>;

// 被调者是怎么证出来的（只用于诊断输出/统计）。
enum class Via : uint8_t { None, Global, Slot, FuncAddr };

const char* via_name(Via v) {
    switch (v) {
        case Via::Global: return "global";
        case Via::Slot: return "slot";
        case Via::FuncAddr: return "func.addr";
        case Via::None: break;
    }
    return "?";
}

// 函数内的槽位/控制流事实（每个函数算一次，供所有候选点复用）。
struct FuncFacts {
    DefMap defs;
    // SlotAddr 取过地址的槽：取地址后无法证明没人间接写。
    std::vector<char> slot_addr;
    // 含 setjmp / EH 标记：longjmp 进入 landing pad 的路径不在 CFG 里。
    bool has_eh = false;
    // 每个块的后继（只用于可达性判断）。
    std::vector<std::vector<int>> succ;
};

FuncFacts analyze_func(const IRFunction& fn) {
    FuncFacts ff;
    const size_t nb = fn.blocks.size();
    ff.slot_addr.assign(fn.slot_ty.size(), 0);
    ff.succ.assign(nb, {});
    for (const auto& b : fn.blocks)
        for (const auto& in : b.insts)
            if (in.dst != kNoReg) ff.defs[in.dst] = &in;
    for (size_t bi = 0; bi < nb; ++bi) {
        const auto& insts = fn.blocks[bi].insts;
        for (const auto& in : insts) {
            if (in.op == IrOp::SlotAddr) {
                const int s = in.idx.value;
                if (s >= 0 && static_cast<size_t>(s) < ff.slot_addr.size())
                    ff.slot_addr[static_cast<size_t>(s)] = 1;
            } else if (in.op == IrOp::Setjmp || in.op == IrOp::EhBegin ||
                       in.op == IrOp::EhLandingPad) {
                ff.has_eh = true;
            }
        }
        if (insts.empty()) {
            if (bi + 1 < nb) ff.succ[bi].push_back(static_cast<int>(bi + 1));
            continue;
        }
        const Inst& last = insts.back();
        if (last.op == IrOp::Jump) {
            if (last.target >= 0) ff.succ[bi].push_back(last.target);
        } else if (last.op == IrOp::Branch) {
            if (last.target >= 0) ff.succ[bi].push_back(last.target);
            if (last.target2 >= 0) ff.succ[bi].push_back(last.target2);
        } else if (!is_terminator(last)) {
            if (bi + 1 < nb) ff.succ[bi].push_back(static_cast<int>(bi + 1));
        }
    }
    return ff;
}

// 从 from 出发能否沿 CFG 到达 to。from == to 时要求存在经过它的环（同块内
// 「store 在调用点之后」只有靠上一轮迭代才可能到达）。
bool block_reaches(const FuncFacts& ff, int from, int to) {
    const int nb = static_cast<int>(ff.succ.size());
    if (from < 0 || from >= nb || to < 0 || to >= nb) return false;
    std::vector<char> seen(static_cast<size_t>(nb), 0);
    std::vector<int> stack;
    auto push = [&](int s) {
        if (s < 0 || s >= nb || seen[static_cast<size_t>(s)]) return false;
        seen[static_cast<size_t>(s)] = 1;
        stack.push_back(s);
        return true;
    };
    for (int s : ff.succ[static_cast<size_t>(from)]) {
        if (s == to) return true;
        push(s);
    }
    while (!stack.empty()) {
        const int b = stack.back();
        stack.pop_back();
        for (int s : ff.succ[static_cast<size_t>(b)]) {
            if (s == to) return true;
            push(s);
        }
    }
    return false;
}

// d 块是否支配 c 块：把 d 从 CFG 里删掉后 c 是否还能从入口到达。
//
// 槽这一侧必须用**支配**而不是「可能到达」：形参槽在入口处有一份调用方给的
// 初始值（不在 IR 里），若唯一那条 store.slot 只在某个分支里执行，调用点完全
// 可能读到初始值 —— 「唯一可达的 store」证不出这件事，只有支配才证得出。
bool dominates_block(const FuncFacts& ff, int d, int c) {
    if (d == c) return true;
    const int nb = static_cast<int>(ff.succ.size());
    if (d < 0 || d >= nb || c < 0 || c >= nb) return false;
    std::vector<char> seen(static_cast<size_t>(nb), 0);
    std::vector<int> stack;
    if (d != 0) {
        seen[0] = 1;
        stack.push_back(0);
    }
    while (!stack.empty()) {
        const int b = stack.back();
        stack.pop_back();
        if (b == c) return false;
        for (int s : ff.succ[static_cast<size_t>(b)]) {
            if (s == d || s < 0 || s >= nb || seen[static_cast<size_t>(s)]) continue;
            seen[static_cast<size_t>(s)] = 1;
            stack.push_back(s);
        }
    }
    return true;
}

// 全局写入事实。
struct GlobalFact {
    int stores = 0;
    bool value_ok = true;   // 所有写入都可解析成同一个 func.addr
    bool addr_taken = false;
    int fidx = -1;
};

const Inst* def_of(const FuncFacts& ff, VReg v) {
    auto it = ff.defs.find(v);
    return it == ff.defs.end() ? nullptr : it->second;
}

// 函数内「可能到达 (bi,ii) 这个调用点」的槽存储；多于一条就返回 nullptr。
// 同时要求这条 store **支配**调用点：只「可能到达」不够 —— 形参槽的初始值
// （调用方给的）不在 IR 里，分支里的唯一 store 不支配调用点时，调用点可能
// 读到那份初始值，改直调就错了。
const Inst* reaching_store(const IRFunction& fn, const FuncFacts& ff, int slot, int bi, int ii) {
    if (ff.has_eh) return nullptr;  // longjmp 绕过 CFG 可达性
    if (slot < 0 || static_cast<size_t>(slot) >= ff.slot_addr.size()) return nullptr;
    if (ff.slot_addr[static_cast<size_t>(slot)]) return nullptr;
    const Inst* found = nullptr;
    int fbi = -1, fii = -1;
    for (int bi2 = 0; bi2 < static_cast<int>(fn.blocks.size()); ++bi2) {
        const auto& insts = fn.blocks[static_cast<size_t>(bi2)].insts;
        for (int ii2 = 0; ii2 < static_cast<int>(insts.size()); ++ii2) {
            const Inst& in = insts[static_cast<size_t>(ii2)];
            if (in.op != IrOp::StoreSlot || in.idx.value != slot) continue;
            bool reaches;
            if (bi2 == bi)
                reaches = ii2 < ii || block_reaches(ff, bi2, bi2);  // 块在环上 → 上轮可达
            else
                reaches = block_reaches(ff, bi2, bi);
            if (!reaches) continue;
            if (found) return nullptr;  // 多条可能到达：证不出唯一
            found = &in;
            fbi = bi2;
            fii = ii2;
        }
    }
    if (!found) return nullptr;
    // 支配：同块要求写在前；跨块要求该块支配调用块。
    const bool dom = (fbi == bi) ? (fii < ii) : dominates_block(ff, fbi, bi);
    if (!dom) return nullptr;
    return found;
}

// 把一个 vreg 解析成「已知函数下标」。allow_global/allow_slot 控制允许穿透
// 到哪一层（存储值那一侧不允许再穿全局，避免依赖扫描顺序）。
int resolve_value(const IRFunction& fn, const FuncFacts& ff,
                  const std::vector<GlobalFact>& gf, const std::vector<IRGlobal>& globals,
                  bool entry_module, VReg v, int bi, int ii, Via* via, bool allow_global,
                  bool allow_slot, int depth) {
    if (v == kNoReg || depth > 8) return -1;
    const Inst* d = def_of(ff, v);
    if (!d) return -1;
    switch (d->op) {
        case IrOp::FuncAddr: {
            // 注意：func.addr 的函数下标在 **imm** 里（CallDirect 才用 idx）。
            const int f = static_cast<int>(d->imm);
            if (f < 0) return -1;
            *via = Via::FuncAddr;
            return f;
        }
        case IrOp::Mov:
            return resolve_value(fn, ff, gf, globals, entry_module, d->a, bi, ii, via,
                                 allow_global, allow_slot, depth + 1);
        case IrOp::LoadGlobal: {
            if (!allow_global) return -1;
            // 非入口模块导出的全局符号会被导入方改写（store.global 出现在别的
            // 模块里，本模块扫不到），「整模块只写一次」不成立。
            if (!entry_module) return -1;
            const int g = d->idx.value;
            if (g < 0 || static_cast<size_t>(g) >= gf.size()) return -1;
            const IRGlobal& gv = globals[static_cast<size_t>(g)];
            // 全局本身必须是函数类型；外部符号由别的模块分配/写入，不接。
            if (gv.external || !gv.ty || gv.ty->kind != TyKind::Func) return -1;
            const GlobalFact& f = gf[static_cast<size_t>(g)];
            if (f.stores != 1 || !f.value_ok || f.addr_taken || f.fidx < 0) return -1;
            *via = Via::Global;
            return f.fidx;
        }
        case IrOp::LoadSlot: {
            if (!allow_slot) return -1;
            const int s = d->idx.value;
            if (s < 0 || static_cast<size_t>(s) >= fn.slot_ty.size()) return -1;
            const TypePtr& sty = fn.slot_ty[static_cast<size_t>(s)];
            if (!sty || sty->kind != TyKind::Func) return -1;
            const Inst* st = reaching_store(fn, ff, s, bi, ii);
            if (!st) return -1;
            // 槽里存的值再解析一次（不再允许嵌套槽，避免自依赖）。
            const int f = resolve_value(fn, ff, gf, globals, entry_module, st->a, bi, ii, via,
                                        true, false, depth + 1);
            if (f < 0) return -1;
            *via = Via::Slot;
            return f;
        }
        default:
            return -1;
    }
}

TypePtr vreg_type(const IRFunction& fn, VReg v) {
    if (v == kNoReg || v >= fn.vreg_ty.size()) return nullptr;
    return fn.vreg_ty[v];
}

// 被调函数与调用点是否在 ABI 上完全对齐。
bool callee_matches(const IRModule& m, const IRFunction& fn, const Inst& in, int cidx) {
    if (cidx < 0 || static_cast<size_t>(cidx) >= m.funcs.size()) return false;
    if (cidx == m.entry) return false;  // 模块入口带收尾序列，保守不接
    const IRFunction& callee = *m.funcs[static_cast<size_t>(cidx)];
    // 生成器入口签名不同（参数由创建包装写进堆帧）；闭包环境要靠 %r10 传。
    if (callee.is_generator) return false;
    if (callee.env_slot >= 0) return false;
    if (callee.params.size() != in.args.size()) return false;
    for (size_t i = 0; i < in.args.size(); ++i) {
        if (!type_eq(vreg_type(fn, in.args[i]), callee.params[i].ty)) return false;
    }
    // 结果没人用时不读返回寄存器，返回类型不必对齐；否则必须逐项相同
    // （浮点走 %xmm0、整数走 %rax，错了就是静默读错寄存器）。
    if (in.dst != kNoReg && !type_eq(in.ty, callee.ret)) return false;
    return true;
}

}  // namespace

bool devirt_module(IRModule& m) {
    const bool dbg = std::getenv("PYADAMAS_DEVIRT_DBG") != nullptr;
    if (m.funcs.empty()) return false;

    // ── 全局写入事实：整模块扫一遍 ───────────────────────────────────
    std::vector<GlobalFact> gf(m.globals.size());
    for (const auto& fp : m.funcs) {
        const IRFunction& fn = *fp;
        const FuncFacts ff = analyze_func(fn);
        for (const auto& b : fn.blocks) {
            for (const auto& in : b.insts) {
                if (in.op == IrOp::StoreGlobal) {
                    const int g = in.idx.value;
                    if (g < 0 || static_cast<size_t>(g) >= gf.size()) continue;
                    GlobalFact& f = gf[static_cast<size_t>(g)];
                    ++f.stores;
                    Via via = Via::None;
                    const int fidx = resolve_value(fn, ff, gf, m.globals, m.is_entry, in.a,
                                                   -1, -1, &via, false, false, 0);
                    if (fidx < 0) f.value_ok = false;
                    else if (f.fidx < 0) f.fidx = fidx;
                    else if (f.fidx != fidx) f.value_ok = false;
                } else if (in.op == IrOp::GlobalAddr) {
                    const int g = in.idx.value;
                    if (g >= 0 && static_cast<size_t>(g) < gf.size())
                        gf[static_cast<size_t>(g)].addr_taken = true;
                }
            }
        }
    }

    int n_global = 0, n_slot = 0, n_funcaddr = 0;
    bool changed = false;
    for (size_t fi = 0; fi < m.funcs.size(); ++fi) {
        IRFunction& fn = *m.funcs[fi];
        if (fn.is_generator) continue;
        const FuncFacts ff = analyze_func(fn);
        for (size_t bi = 0; bi < fn.blocks.size(); ++bi) {
            auto& insts = fn.blocks[bi].insts;
            for (size_t ii = 0; ii < insts.size(); ++ii) {
                Inst& in = insts[ii];
                if (in.op != IrOp::Call || in.a == kNoReg) continue;
                Via via = Via::None;
                const int cidx = resolve_value(fn, ff, gf, m.globals, m.is_entry, in.a,
                                               static_cast<int>(bi), static_cast<int>(ii),
                                               &via, true, true, 0);
                if (cidx < 0) continue;
                if (!callee_matches(m, fn, in, cidx)) continue;
                if (dbg)
                    std::fprintf(stderr, "[devirt] %s: call %%%u -> f%d %s (via %s)\n",
                                 fn.name.c_str(), in.a, cidx,
                                 m.funcs[static_cast<size_t>(cidx)]->name.c_str(),
                                 via_name(via));
                if (via == Via::Global) ++n_global;
                else if (via == Via::Slot) ++n_slot;
                else ++n_funcaddr;
                in.op = IrOp::CallDirect;
                in.idx = Operand::func(cidx);
                in.a = kNoReg;
                changed = true;
            }
        }
    }
    if (dbg && changed)
        std::fprintf(stderr, "[devirt] total %d site(s): global=%d slot=%d func.addr=%d\n",
                     n_global + n_slot + n_funcaddr, n_global, n_slot, n_funcaddr);
    return changed;
}

// ── 虚调用去虚拟化（VCall → CallDirect，PYADAMAS_DEVIRT_VCALL 门控）──────────
//
// lower 只对「接收者静态类型是终态类（本模块没有任何子类）」发 call.direct
// （method/method.cpp 的 sealed_classes_ 判据），其余实例方法调用一律发
// vcall：`dst = a->vtable[imm](a, args...)`，运行期两次查表 + 间接跳转。
//
// 入口 + 无 import ⇒ 整程序只有这一个模块：类的集合、继承关系、vtable 都是
// 封闭的，槽的实现集合可以静态枚举。本 pass 有两条规则，取并集：
//
//   A. 槽全局唯一（P5 兜底）：某个槽在所有类里的非空实现都指向同一个函数
//      下标 → 任何运行期接收者都只会调到它，VCall 改对同一入口的 CallDirect。
//      省掉两次查表 + 间接跳转，并让内联/向量化看见一个已知 callee。
//
//   B. 静态接收者类特化（P7）：VCall 接收者的静态类型在 IR 里是已知的
//      （fn.vreg_ty[in.a] 是 lower 记录的类型；Type::cls 指到编译期类）。
//      运行期接收者只可能是 C 本身或本模块内 C 的子类，所以只要**这个子类
//      闭包**里 slot 的实现唯一，就可以直调 —— 无关类覆盖同一个槽不影响本
//      调用点。A 规则被子类覆盖一次就整槽失效，B 把「没被子类覆盖的基类
//      方法」都收进来，命中率显著高于 A。
//
// 判据（保守，任一条证不出来就放过）：
//   1. 只对**入口模块且没有 import** 的程序生效。导入方可以继承本模块的类并
//      覆盖方法：`from mod import Base` + `class Sub(Base): def m(...)` 时
//      覆盖实现编在**另一个模块**里，本模块的 vtable 看不到它 —— 只查
//      imports.empty() 不够（非入口模块自己可能没有 import，但仍有导入方），
//      所以必须同时要求 m.is_entry。入口 + 无 import ⇒ 整程序只有这一个模块，
//      类的集合与 vtable 是封闭的（同 devirt.cpp 的 global 判据同一口径）。
//   2. 任一类的 vtable_ext 非空（槽来自导入基类的外部符号）→ 整 pass 放过：
//      外部符号与本地函数下标无法比较，且这种模块必然有 import（1 已拦）。
//   3. A：槽至少有一个本地非空实现；出现两个不同函数下标 → 放过（多继承
//      thunk 与真实实现在同一槽上并存时自然不唯一，自动跳过）。
//      B：类名在 IR 类表里唯一（同名类重定义时放弃该名字，避免把旧 ClassInfo
//      的接收者映射到新类）；静态类 C 的子类闭包 = {C} ∪ {mro 含 C 的本地类}，
//      闭包内每个类的 vtable[slot] 都必须 ≥ 0 且相同。
//   4. 目标函数不能带闭包环境（env_slot ≥ 0：直调没有 %r10 通道）；B 另外
//      要求目标不是生成器入口、有结果时返回类型逐项相同。
//   5. 形参个数必须 = 实参个数 + 1（接收者）；接收者 vreg 有效。
//   6. 只改 op/idx/a/imm/args：不动 CFG、块、槽表、类型；实参序列变成
//      [接收者] + 原实参（与 vcall 的调用规约逐位一致）。
//
// 多继承 thunk 不需要额外判：vtable 槽里装的本来就是 thunk 入口，vcall 与
// call.direct(thunk) 调的是同一个入口、同一组实参（thunk 自己把 self 挪到
// 字段块起点），语义完全相同。B 的「闭包内实现相同」判据天然把 thunk 与
// 普通实现并存的情况排除掉（下标不同 → 不特化）。
//
// 门控：PYADAMAS_DEVIRT_VCALL 设为任意非空值即开启（默认关）。静态缓存一次，
// 后续每次调用只读一个 bool（同 exc_direct 的门控惯例）。
bool devirt_vcall_on() {
    static const bool on = [] {
        const char* s = std::getenv("PYADAMAS_DEVIRT_VCALL");
        return s != nullptr && s[0] != '\0';
    }();
    return on;
}

// 2 路守卫直调的门控：PYADAMAS_DEVIRT_GUARD=1 开启（默认关）。开启时 A/B
// 规则一并执行 —— 单实现调用点仍然走 A/B 直调，本 pass 只补多实现（恰好
// 两种实现）的调用点。静态缓存一次，后续每次调用只读一个 bool。
bool devirt_guard_on() {
    static const bool on = [] {
        const char* s = std::getenv("PYADAMAS_DEVIRT_GUARD");
        return s != nullptr && s[0] != '\0' && !(s[0] == '0' && s[1] == '\0');
    }();
    return on;
}

namespace {

// 类型系统的类名 → IR 类号。入口模块 + 无 import 时本模块的类就是全集；
// IRClass.qualname 由 lower 按 runtime_name + 类名生成，同模块内类名唯一。
// 同名类重定义会让名字不再唯一（lower 只保留最终 ClassInfo 的 IRClass，而
// 早期函数体里的 Type::cls 仍可能指旧 ClassInfo）—— 这种名字整体放弃，
// 静态规则宁可不命中，也不误直调。
std::unordered_map<std::string, int> vcall_class_ids(const IRModule& m) {
    const size_t n = m.classes.size();
    std::vector<char> dup(n, 0);
    std::unordered_map<std::string, int> first;
    for (size_t i = 0; i < n; ++i) {
        auto [it, inserted] = first.emplace(m.classes[i].name, static_cast<int>(i));
        if (!inserted) {
            dup[i] = 1;
            dup[static_cast<size_t>(it->second)] = 1;
        }
    }
    std::unordered_map<std::string, int> out;
    for (size_t i = 0; i < n; ++i) {
        if (dup[i]) continue;
        const IRClass& c = m.classes[i];
        // mro[0] 必须是自身；负项是导入祖先的 mirror —— 两种都让「子类闭包」
        // 不可信赖，跳过这个类（其余类照常参与）。
        bool usable = !c.mro.empty() && c.mro[0] == static_cast<int>(i);
        for (int k : c.mro)
            if (k < 0) usable = false;
        for (const std::string& e : c.vtable_ext)
            if (!e.empty()) usable = false;
        if (usable) out.emplace(c.name, static_cast<int>(i));
    }
    return out;
}

// B 规则的槽实现：cid（接收者静态类）与它在本模块里的全部子类的 vtable[slot]
// 都指向同一个函数才返回该函数下标，否则 -1。结果按 (类号, 槽号) 缓存 ——
// 同一调用形态（如循环里的 s.m()）只算一次。
int static_receiver_slot_target(const IRModule& m, int cid, int slot,
                                std::unordered_map<uint64_t, int>& memo) {
    const uint64_t key = (static_cast<uint64_t>(static_cast<uint32_t>(cid)) << 32) |
                         static_cast<uint32_t>(slot);
    auto mit = memo.find(key);
    if (mit != memo.end()) return mit->second;
    int target = -1;
    bool found = false;
    bool ok = true;
    for (int di = 0; ok && di < static_cast<int>(m.classes.size()); ++di) {
        const IRClass& d = m.classes[static_cast<size_t>(di)];
        if (di != cid) {
            bool sub = false;
            for (int k : d.mro)
                if (k == cid) {
                    sub = true;
                    break;
                }
            if (!sub) continue;
        }
        if (static_cast<size_t>(slot) >= d.vtable.size() ||
            (static_cast<size_t>(slot) < d.vtable_ext.size() &&
             !d.vtable_ext[static_cast<size_t>(slot)].empty())) {
            ok = false;
            break;
        }
        const int f = d.vtable[static_cast<size_t>(slot)];
        if (f < 0) {
            ok = false;
            break;
        }
        if (!found) {
            target = f;
            found = true;
        } else if (target != f) {
            ok = false;
        }
    }
    if (!ok || !found) target = -1;
    memo.emplace(key, target);
    return target;
}

// B 规则直调的 ABI 对齐：目标无闭包环境、不是生成器入口、形参个数 = 实参+1、
// 有结果时返回类型一致（浮点走 %xmm0 / 整数走 %rax，错了就是静默读错寄存器）。
bool vcall_direct_ok(const IRModule& m, const Inst& in, int fidx) {
    if (fidx < 0 || static_cast<size_t>(fidx) >= m.funcs.size()) return false;
    const IRFunction& callee = *m.funcs[static_cast<size_t>(fidx)];
    if (callee.env_slot >= 0 || callee.is_generator) return false;
    if (callee.params.size() != in.args.size() + 1) return false;
    if (in.dst != kNoReg && !type_eq(in.ty, callee.ret)) return false;
    return true;
}

// VCall → CallDirect：实参序列变成 [接收者] + 原实参（与 vcall 的调用规约
// 逐位一致）。不动 CFG / 块 / 槽表 / 类型。
void vcall_to_direct(Inst& in, int fidx) {
    std::vector<VReg> na;
    na.reserve(in.args.size() + 1);
    na.push_back(in.a);
    for (VReg a : in.args) na.push_back(a);
    in.op = IrOp::CallDirect;
    in.idx = Operand::func(fidx);
    in.a = kNoReg;
    in.imm = 0;
    in.args = std::move(na);
}

// ── C 规则（P8）：2 路守卫直调的静态候选枚举 ────────────────────────────
//
// A/B 规则证明「运行期只会调到同一个入口」才改 CallDirect；两路实现时证不
// 出来。这里退一步：闭包内该槽恰好**两种**实现 → 调用点保留 VCall，但把两个
// 实现下标标到 Inst::guard_fn*，后端在调用点发射
//
//   vptr = self->vtable; fn = vptr[slot];
//   if (fn == &impl0) impl0(self, args...);      // 直调（省一级间接）
//   else if (fn == &impl1) impl1(self, args...);
//   else vcall 原样;                              // 语义兜底
//
// 守卫比较的是**实际实现指针**（vtable 槽里存的值），与 INLINE_OPT P2 的
// gen_guarded_vcall_direct 同一安全论证：指针相同 ⇒ 慢路径会调到同一个入口 ⇒
// 快慢路径逐位等价。运行期出现闭包外的接收者（如 Any 注入的非子类实例）时
// 守卫必然失配 → 回退原 vcall，语义不变。
//
// 收益前提：候选 ≤2（守卫成本是 2 条装载 + 每条 jcc；≥3 的实现是热多态点，
// 守卫链收益不抵代码增长，与 P2 同口径放弃）且槽表静态可枚举（无外部槽）。

// (类号, 槽号) → 闭包内该槽的不同实现（按函数下标去重，附带覆盖类数）。
// 空 = 不可枚举 / 实现数 ≠ 2。结果缓存：同一调用形态（循环里的 s.m(...)）
// 只枚举一次。
void guard_candidates(const IRModule& m, int cid, int slot,
                      std::unordered_map<uint64_t, std::vector<std::pair<int, int>>>& memo,
                      std::vector<std::pair<int, int>>& out) {
    const uint64_t key = (static_cast<uint64_t>(static_cast<uint32_t>(cid)) << 32) |
                         static_cast<uint32_t>(slot);
    auto mit = memo.find(key);
    if (mit != memo.end()) {
        out = mit->second;
        return;
    }
    out.clear();
    for (int di = 0; di < static_cast<int>(m.classes.size()); ++di) {
        const IRClass& d = m.classes[static_cast<size_t>(di)];
        if (di != cid) {
            bool sub = false;
            for (int k : d.mro)
                if (k == cid) {
                    sub = true;
                    break;
                }
            if (!sub) continue;
        }
        if (static_cast<size_t>(slot) >= d.vtable.size() ||
            (static_cast<size_t>(slot) < d.vtable_ext.size() &&
             !d.vtable_ext[static_cast<size_t>(slot)].empty())) {
            out.clear();  // 槽表不可枚举
            break;
        }
        const int f = d.vtable[static_cast<size_t>(slot)];
        if (f < 0) {
            out.clear();
            break;
        }
        bool merged = false;
        for (auto& e : out)
            if (e.first == f) {
                ++e.second;
                merged = true;
                break;
            }
        if (merged) continue;
        if (out.size() == 2) {  // 第 3 种实现：热多态点，放弃
            out.clear();
            break;
        }
        out.push_back({f, 1});
    }
    if (out.size() != 2) out.clear();
    memo.emplace(key, out);
}

// 调用点判据（在 A/B 都没命中之后）：候选恰好 2 个、都满足直调 ABI、
// 都是小方法（守卫成本固定，大方法命中收益占比低且 codegen 增长大）。
// 命中时把候选写进 Inst::guard_fn0/1（覆盖类数多的排前面，先验命中率更高）。
bool guard_site_ok(const IRModule& m, Inst& in,
                   const std::vector<std::pair<int, int>>& cands) {
    if (cands.size() != 2) return false;
    const auto small_enough = [&](int f) {
        if (!vcall_direct_ok(m, in, f)) return false;
        const IRFunction& c = *m.funcs[static_cast<size_t>(f)];
        size_t n = 0;
        for (const auto& b : c.blocks) n += b.insts.size();
        // 比 INLINE_OPT P2 的 32 条/4 块稍宽：这里是 IR 级能力，不依赖
        // PYADAMAS_INLINE_OPT；守卫固定成本 2 条装载 + 每条候选一条 jcc。
        return n <= 48 && c.blocks.size() <= 6;
    };
    int f0 = cands[0].first;
    int f1 = cands[1].first;
    if (!small_enough(f0) || !small_enough(f1)) return false;
    if (cands[1].second > cands[0].second) std::swap(f0, f1);
    in.guard_fn0 = f0;
    in.guard_fn1 = f1;
    return true;
}

}  // namespace

namespace {

// devirt_vcall_module / devirt_guard_module 的共享实现。guard=false：只跑 A/B
// 规则（PYADAMAS_DEVIRT_VCALL）；guard=true：A/B 之后对剩下的多实现调用点标注
// 2 路守卫候选（PYADAMAS_DEVIRT_GUARD）。两个开关共用「入口 + 无 import ⇒
// 类集合/vtable 封闭」这一前提，门控本身在导出函数里判（只读一次静态 bool）。
bool devirt_vcall_impl(IRModule& m, bool guard) {
    // 判据 1：只有「入口 + 无 import」的单模块程序，类的 vtable 才是封闭集合。
    if (!m.is_entry || !m.imports.empty()) return false;
    if (m.funcs.empty() || m.classes.empty()) return false;
    const bool dbg = std::getenv("PYADAMAS_DEVIRT_DBG") != nullptr;

    // 判据 2 + 3（A 规则）：所有类「非空实现唯一」的槽。
    std::unordered_map<int64_t, int> slot_fidx;      // 槽 → 唯一本地实现
    std::unordered_map<int64_t, bool> slot_conflict;  // 槽 → 出现过多实现
    for (const IRClass& c : m.classes) {
        for (const std::string& ext : c.vtable_ext)
            if (!ext.empty()) return false;
        for (size_t s = 0; s < c.vtable.size(); ++s) {
            const int f = c.vtable[s];
            if (f < 0) continue;
            const int64_t key = static_cast<int64_t>(s);
            auto it = slot_fidx.find(key);
            if (it == slot_fidx.end()) {
                slot_fidx.emplace(key, f);
            } else if (it->second != f) {
                slot_conflict[key] = true;
            }
        }
    }
    if (slot_fidx.empty()) return false;

    // B 规则用的类表与 (类, 槽) → 目标缓存：只有 A 规则没命中的点才查，
    // 没有相应调用形态时一次都不建（零成本）。
    std::unordered_map<std::string, int> class_ids;
    bool class_ids_built = false;
    std::unordered_map<uint64_t, int> slot_target_memo;
    std::unordered_map<uint64_t, std::vector<std::pair<int, int>>> guard_memo;

    int changed = 0;
    int n_slot = 0;
    int n_static = 0;
    int n_guard = 0;
    for (auto& fp : m.funcs) {
        IRFunction& fn = *fp;
        for (auto& blk : fn.blocks) {
            for (Inst& in : blk.insts) {
                if (in.op != IrOp::VCall) continue;
                if (in.a == kNoReg) continue;
                const int64_t slot = in.imm;
                if (slot < 0) continue;
                int fidx = -1;
                bool via_static = false;
                // A：槽全局唯一。判据 4/5：直调 ABI 通道与实参个数必须严丝合缝。
                if (!slot_conflict.count(slot)) {
                    auto it = slot_fidx.find(slot);
                    if (it != slot_fidx.end()) {
                        const int f = it->second;
                        if (f >= 0 && static_cast<size_t>(f) < m.funcs.size()) {
                            const IRFunction& callee = *m.funcs[static_cast<size_t>(f)];
                            if (callee.env_slot < 0 &&
                                callee.params.size() == in.args.size() + 1)
                                fidx = f;
                        }
                    }
                }
                // B：静态接收者类特化（P7）。只在 A 没命中时做，两条规则并集。
                if (fidx < 0 && slot <= 0x7fffffffLL) {
                    const TypePtr rt = vreg_type(fn, in.a);
                    if (rt && rt->kind == TyKind::Class && rt->cls && !rt->cls->imported()) {
                        if (!class_ids_built) {
                            class_ids = vcall_class_ids(m);
                            class_ids_built = true;
                        }
                        auto cit = class_ids.find(rt->cls->name);
                        if (cit != class_ids.end()) {
                            const int f = static_receiver_slot_target(
                                m, cit->second, static_cast<int>(slot), slot_target_memo);
                            if (vcall_direct_ok(m, in, f)) {
                                fidx = f;
                                via_static = true;
                            }
                        }
                    }
                }
                // C：2 路守卫直调（P8，PYADAMAS_DEVIRT_GUARD）。只在 A/B 都没
                // 命中时做：接收者静态类的子类闭包内该槽恰好两种实现 → 把候选
                // 标到 Inst::guard_fn*，后端发射「比较实现指针 → 命中直调 /
                // 未命中回退原 vcall」。单实现由 A/B 处理，≥3 实现是热多态点
                // （守卫链收益不抵代码增长）→ 放过。
                if (fidx < 0 && guard && slot <= 0x7fffffffLL) {
                    const TypePtr rt = vreg_type(fn, in.a);
                    if (rt && rt->kind == TyKind::Class && rt->cls && !rt->cls->imported()) {
                        if (!class_ids_built) {
                            class_ids = vcall_class_ids(m);
                            class_ids_built = true;
                        }
                        auto cit = class_ids.find(rt->cls->name);
                        if (cit != class_ids.end()) {
                            std::vector<std::pair<int, int>> cands;
                            guard_candidates(m, cit->second, static_cast<int>(slot),
                                             guard_memo, cands);
                            if (guard_site_ok(m, in, cands)) {
                                if (dbg)
                                    std::fprintf(stderr,
                                                 "[devirt-guard] %s: vcall %%%d[%lld] "
                                                 "guard f%d/f%d\n",
                                                 fn.name.c_str(), in.a,
                                                 static_cast<long long>(slot),
                                                 in.guard_fn0, in.guard_fn1);
                                ++changed;
                                ++n_guard;
                                continue;
                            }
                        }
                    }
                }
                if (fidx < 0) continue;
                if (dbg)
                    std::fprintf(stderr,
                                 "[devirt-vcall] %s: vcall %%%d[%lld] -> f%d %s (%s)\n",
                                 fn.name.c_str(), in.a, static_cast<long long>(slot), fidx,
                                 m.funcs[static_cast<size_t>(fidx)]->name.c_str(),
                                 via_static ? "static-class" : "slot-unique");
                vcall_to_direct(in, fidx);
                ++changed;
                if (via_static) ++n_static;
                else ++n_slot;
            }
        }
    }
    if (dbg && changed)
        std::fprintf(stderr, "[devirt-vcall] total %d site(s): slot=%d static=%d guard=%d\n",
                     changed, n_slot, n_static, n_guard);
    return changed > 0;
}

}  // namespace

bool devirt_vcall_module(IRModule& m) {
    if (!devirt_vcall_on()) return false;
    return devirt_vcall_impl(m, false);
}

bool devirt_guard_module(IRModule& m) {
    if (!devirt_guard_on()) return false;
    return devirt_vcall_impl(m, true);
}

}  // namespace pyadamas
