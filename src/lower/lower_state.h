// lower/lower_state.h —— Lowerer 的按域状态分组（P2-1 Phase 1）
//
// 背景：P1 收尾时 Lowerer 仍有 39 个状态字段（tools/check_structure.py 口径），
// 全部平铺在 impl.h 的类体里，跨域混放。计划见 docs/arch/15-lowerer-split-plan.md：
// 先把状态按语义域收拢，下一步再抽协作对象。
//
// Phase 1 只做「状态按域分组」，零行为变化：
//   * 每个 struct 是纯数据聚合：没有构造/析构/虚函数/成员函数，不引用 Lowerer；
//   * 方法仍全部留在 Lowerer，只把字段访问点改成 `域_.字段`（机械替换）；
//   * 定义放独立头而不是 impl.h 类体，使 check_structure 的「Lowerer 字段数」
//     真正下降（39 → 20），并给 Phase 2 的协作对象（持 Lowerer& 或窄接口）预留落点。
//
// 不变量：本文件只声明状态，不 include lower/impl.h（无环）；impl.h 在 #include
// 本文件之前已经引入同样的依赖，所以单个 TU 的 include 代价不变。
#pragma once

#include <cstdint>
#include <string>
#include <unordered_map>
#include <unordered_set>
#include <vector>

#include "common/ast.h"       // FunctionDef / Expr
#include "ir/ir.h"            // IRFunction（fn_owner_class_ 的键，仅指针）
#include "lower/ops_map.h"     // ConstVal / ClosureMeta
#include "model/module_info.h"  // ImportedClass / ModuleInfoPtr

namespace pyadamas {

// ── 域内辅助类型（原先嵌在 Lowerer 类体里，随状态一起搬出）──

// 零开销 try 区域（方案 A 第一步：只记账，不改变任何语义）。
// 降级 try 体期间压栈，供后续「raise 直接跳 LP」判断「当前 raise 是否
// 在同一函数的保护区里、目标 LP 是谁」；本轮没有消费者（lower_raise 不动）。
struct ZcRegion {
    uint32_t lp_block = 0;       // landing pad 块 id（正常入口，personality 的落点）
    uint32_t end_block = 0;      // 保护区终点块 id（.LEHE 所在）
    int land_direct_block = -1;  // 第二条入口块下标；-1 = 没建（默认门控关）
    int handlers = 0;            // handler 个数
    bool has_finally = false;    // 有 finally 体
    bool has_with = false;       // 体内有 with（零开销形状按设计排除，恒 false）
};

// from math/sys import f：原生函数只能直接调用。
struct NativeRef {
    std::string module;
    std::string member;
};

// 早返回漏 dec 补齐站点（0.358）：函数体降级完成后，按出口发射那一刻的
// slot_owned 快照补发缺失的 release。发射下标不可记（语句/循环的 mark
// 擦除会让下标失效），所以只存块号与快照。
struct EarlyReleaseSite {
    int blk = -1;
    std::vector<bool> owned;  // 该出口发射那一刻的 slot_owned 快照
};

// ── 状态域 ──

// 模块级表：模块常量、导入接线、全局符号，以及预扫描阶段建好的函数/闭包树。
// 全部在 run() 的模块头 / 预扫描阶段建立，降级期只读（导入类登记除外）。
struct ModuleState {
    // 0.580：模块级字面量常量（name → 值），用于折叠 Name/Attribute 默认值
    std::unordered_map<std::string, ConstVal> module_consts_;
    // 模块导入：顶层别名 + 已插入的外部全局（按链接符号去重）。
    std::unordered_map<std::string, ModuleInfoPtr> module_aliases_;
    std::unordered_map<std::string, int> extern_globals_;
    // from m import C：类不是运行时值，只登记编译期元数据。
    std::unordered_map<std::string, ImportedClass> imported_classes_;
    // from math/sys import f：原生函数只能直接调用。
    std::unordered_map<std::string, NativeRef> native_aliases_;
    // from dataclasses import asdict：调用点按实参静态类型做编译期字段展开
    // （lower/call.cpp 的 asdict 拦截点）。记绑定名而不是「按名字判」，
    // 用户自己定义/遮蔽的同名名字不会被误认。
    std::unordered_set<std::string> dc_asdict_names_;

    std::unordered_map<std::string, int> global_ids_;
    std::unordered_map<std::string, FunctionDef*> func_defs_;
    // 闭包捕获分析：函数树 + 每个函数的捕获形态。
    std::unordered_map<const FunctionDef*, FunctionDef*> func_parent_;
    std::unordered_map<const FunctionDef*, std::vector<FunctionDef*>> func_children_;
    std::vector<FunctionDef*> func_roots_;
    std::unordered_map<const FunctionDef*, ClosureMeta> closure_meta_;
};

// 类/枚举元数据：typecheck 的 ClassInfo → IR 类号、属性全局、封印判定。
struct ClassState {
    // 类：ClassInfo 是 typecheck 的产物，IRClass 是它的运行时形态。
    // 用 ClassInfo 指针做键，同名类重定义时不会串。
    std::unordered_map<std::string, ClassInfoPtr> classes_;
    std::unordered_map<const ClassInfo*, int> class_ids_;
    // (声明类, 属性名) → 模块隐藏全局下标。子类读基类属性时用同一份。
    std::unordered_map<const ClassInfo*, std::unordered_map<std::string, int>> class_attr_globals_;
    // 没有任何本模块类继承的类（跨模块继承在导入方单独处理）：
    // 方法调用可以绕过 vtable 直接调用具体实现。
    std::unordered_set<const ClassInfo*> sealed_classes_;
    // 方法帧 → 运行时类。零参 super() 只在这个方法自己的帧里有效。
    std::unordered_map<const IRFunction*, const ClassInfo*> fn_owner_class_;
};

// 生成器/协程挂起上下文：只能在表达式根上挂起的约束、close 路径的异常语义。
struct GenState {
    // 含 async for 的推导式会挂起，只能作为整条语句/赋值/返回值的根表达式：
    // 嵌套在别的表达式里时，外层还有未完成的临时值，挂起会一起清掉。
    const Expr* comp_ctx_node_ = nullptr;
    // 正在编译生成器 close 路径里的 finally 体：此时遇到挂起点要报
    // RuntimeError（generator/coroutine ignored GeneratorExit），不能真挂起。
    int close_replay_depth_ = 0;
};

// 零开销异常：正在降级的 try 保护区栈（只记账，发射在 lower/exc*.cpp）。
struct ExcState {
    // 方案 A 第一步：正在降级的零开销 try 区域栈（只记账）。
    std::vector<ZcRegion> zc_try_stack_;
};

// RC 收尾补丁：早返回漏 dec 的补齐站点（docs/strfix-rc-early-return.md）。
struct RcState {
    std::vector<EarlyReleaseSite> early_release_sites_;
    bool releasing_at_return_ = false;
};

}  // namespace pyadamas
