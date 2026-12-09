// backend/mir.h —— 机器级中间表示（MIR）与活跃区间寄存器分配原型（P-A）
//
// 设计见 docs/arch/26-mir-design.md。定位：IR 与 asm 之间的结构化机器层。
// 本原型**默认关**（PYADAMAS_MIR=1 才启用），且只对「全部指令可安全降级」的
// 函数生效，其余函数逐字节走原 AsmGen 路径。
//
// 与 IR 的关系：MIR 值编号**直接复用 IR vreg 编号**（非生成器函数的 vreg
// 天生单定义），因此 MIR 不需要额外的值映射表；槽位复用 IR 槽号。
// MIR 只负责「机器级位置选择」：哪些值进寄存器、哪些留在原 vreg 栈槽。
//
// 分层（可替换性）：
//   ir_to_mir()            IR → MIR（本文件，纯数据，无 AsmGen 依赖）
//   build_live_intervals() MIR 块级活跃性 + 线性区间包络
//   linear_scan_allocate() 线性扫描 RA（GPR 用 callee-saved，FPR 用 xmm3–7）
//   verify_mir()           MIR/RA 不变量校验（非法 MIR 必须被拒绝）
//   AsmGen::emit_mir_body  MIR → asm（backend/mir_emit.cpp，唯一依赖发射器）
#pragma once

#include <cstdint>
#include <string>
#include <vector>

#include "ir/ir.h"

namespace pyadamas {
namespace mir {

// MIR 操作码。只列**本原型原生发射**的算子；其余 IR 指令一律降级成
// Fallback（由旧 AsmGen::gen_inst 发射，语义零重复实现，见设计文档 §5）。
enum class Op : uint8_t {
    ConstInt,    // dst = imm
    ConstFloat,  // dst = fimm（位模式）
    ConstNone,   // dst = 0
    Mov,         // dst = a（整型/指针位模式搬运）
    FMov,        // dst = a（浮点位模式搬运）
    Add, Sub, Mul, BitAnd, BitOr, BitXor, Shl, Shr,  // 整型 bin
    FAdd, FSub, FMul, FDiv,                         // 浮点 bin
    Cmp,         // dst = (a cop b)，整型/布尔
    FCmp,        // dst = (a cop b)，浮点（NaN 语义同 gen_cmp_fp）
    Neg, BitNot, Not,  // 整型 un
    LoadSlot,    // dst = slot[idx]（fwidth/fp 由 dst 类型决定）
    StoreSlot,   // slot[idx] = a
    Branch,      // a 为真 → target，否则 target2
    Jump,        // target
    Return,      // 返回 a（a == kNoReg 表示 None）
    Fallback,    // 原始 IR 指令，交给旧发射器（参数已物化到栈槽）
};

const char* op_name(Op op);

// 一条 MIR 指令。操作数是 MIR 值编号（-1 = 无）：
//   dst/a/b  值编号；slot  IR 槽号；imm/fimm 立即数；target 块号。
//   ir_pos   Fallback 用：IR 函数内全局指令序号（base[block] + idx）。
//   line     源码行（0 = 未知），用于 .loc。
struct Inst {
    Op op = Op::Fallback;
    int32_t dst = -1;
    int32_t a = -1;
    int32_t b = -1;
    int32_t slot = -1;
    int32_t target = -1;
    int32_t target2 = -1;
    int32_t ir_pos = -1;
    int32_t line = 0;
    int64_t imm = 0;
    double fimm = 0.0;
    uint8_t sub = 0;  // BinKind/CmpKind/UnKind 的原始枚举值
    // 操作数列表（活跃性/fallback 物化用）。原生指令 = 操作数值，Fallback =
    // 原始 IR 指令的全部 a/b/c/args。
    std::vector<int32_t> uses;
};

struct Block {
    std::vector<Inst> insts;
    int first_pos = 0;  // 本块首条指令在函数内的全局序号
};

// 值的位置类别：由 IR 类型决定。
enum class Class : uint8_t {
    Gpr,  // 整数/布尔：可进 GPR（callee-saved 池）
    Fpr,  // 浮点：可进 XMM（xmm3–7 池）
    Mem,  // 堆/unknown/其它：永远留在原 vreg 栈槽（RC/GC 可见性）
};

struct Function {
    const IRFunction* ir = nullptr;
    std::vector<Block> blocks;
    std::vector<int32_t> def_block;  // 值 → 定义块（-1 = 无定义/形参）
    std::vector<int32_t> def_pos;    // 值 → 定义位置（-1）
    std::vector<uint8_t> klass;      // 值 → Class
    std::vector<uint32_t> def_count; // 值 → 定义次数（>1 → 不支持）
    std::vector<Inst*> flat;         // 全局指令序号 → 指令
    // 全局指令序号 → 原始 IR 指令（Fallback 发射用；IR 在 codegen 期间不变）。
    std::vector<const pyadamas::Inst*> ir_insts;
    // 立即数折叠：ConstInt 且值落在 int32 内的值不进寄存器/不发射定义指令，
    // 原生使用点直接用 $imm；Fallback 使用点在调用旧发射器前物化回栈槽。
    std::vector<uint8_t> immable;
    std::vector<int64_t> imm_val;
    int n_pos = 0;
    bool supported = false;
    std::string reason;  // supported=false 的原因（诊断用）
};

// IR → MIR。不支持时返回 supported=false 且 reason 非空；不抛异常。
Function ir_to_mir(const IRFunction& f);

// ── 活跃区间 ────────────────────────────────────────────────
// 线性区间（按块序全局指令序号的包络）。对非 SSA 槽位而言包络是保守但
// 正确的：块级 live-in/live-out 保证循环回边上的值延伸到块末尾。
struct LiveInterval {
    int32_t value = -1;
    int32_t start = 0;  // 含
    int32_t end = 0;    // 不含
    uint8_t klass = 0;  // Class
    bool crosses_fallback = false;  // 区间内部（不含定义点）含 Fallback
};

struct Liveness {
    std::vector<std::vector<uint64_t>> live_in;   // [块][值位图]
    std::vector<std::vector<uint64_t>> live_out;  // [块][值位图]
};

Liveness build_liveness(const Function& fn);
std::vector<LiveInterval> build_live_intervals(const Function& fn, const Liveness& lv);

// ── 寄存器分配 ──────────────────────────────────────────────
// 池：GPR = target_abi().callee_pool[0..n)（callee-saved，跨调用安全）；
//     FPR = xmm3..xmm7（caller-saved，因此跨 Fallback 的浮点区间强制留内存）。
struct Allocation {
    std::vector<int8_t> gpr;  // 值 → GPR 池下标，-1 = 留内存
    std::vector<int8_t> xmm;  // 值 → XMM 池下标，-1 = 留内存
    int n_gpr = 0;            // 用到的 callee-saved 前缀长度（序言 push 数）
    int n_xmm = 0;
    int spills = 0;           // 因容量不足溢出的区间数（统计）
};

Allocation linear_scan_allocate(const Function& fn, const std::vector<LiveInterval>& li);

// ── Verifier ───────────────────────────────────────────────
// 校验 MIR 不变量：def-use 合法、单定义、块目标合法、每条指令操作数
// 值域正确、RA 不变量（同寄存器区间不重叠、池下标范围、跨调用约束）。
bool verify_mir(const Function& fn, const std::vector<LiveInterval>& li,
                const Allocation& alloc, std::string* err);

// ── 计划（AsmGen 侧持有的整套产物）────────────────────────
struct Plan {
    Function fn;
    Liveness lv;
    std::vector<LiveInterval> intervals;
    Allocation alloc;
    std::vector<std::vector<int32_t>> live_after_fallback;  // 与 flat 对齐（非 fallback 为空）
    int fallback_count = 0;
    int64_t saved_positions = 0;  // 诊断：估算省下的栈往返条数
    // ── P10 块级混合发射（PYADAMAS_MIR_BLOCK=1，默认关）──────────
    // block_old[b] != 0：该块含至少一条 Fallback 指令，整块交给旧发射器
    // （gen_block）发射；其余块走 MIR 原生发射。hybrid=true 时 emit_mir_body
    // 按这个标记分派。默认 hybrid=false → 逐指令 fallback（P-A2 语义）。
    std::vector<uint8_t> block_old;
    int n_old_blocks = 0;
    int n_native_blocks = 0;
    int n_native_insts = 0;
    int n_old_insts = 0;
    bool hybrid = false;
};

// 构建整套计划（转换 + 活跃性 + RA + verifier）。失败返回 false 并填 err。
bool build_plan(const IRFunction& f, Plan* out, std::string* err);

// Verifier 自检（PYADAMAS_MIR_SELFTEST=1）：合法 MIR 必须通过，三类非法 MIR
// 必须被拒绝。返回 false 时 err 给出原因。
bool selftest(std::string* err);

}  // namespace mir
}  // namespace pyadamas
