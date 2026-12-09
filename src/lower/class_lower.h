// lower/class_lower.h —— 类/枚举协作对象（P2-B3 Phase 2 ClassObj）
//
// 从 Lowerer 抽出的第一个 Phase 2 协作对象：类属性读写、类定义降级、
// enum 成员表与按值构造、ctor 包装、多继承 adjustor thunk。边界见
// docs/arch/15-lowerer-split-plan.md §3 #1：ClassInfo 是 typecheck 的只读
// 产物，这里只搬「类域的方法」；IR 构造内核（emit/def/alloc…）与运行期
// ABI 映射仍留在 Lowerer，由本对象经 `Lowerer&` 调用（Lowerer 声明
// `friend class ClassLowerer`，因此可以直接读 dom_/st_/class_state_ 等状态）。
//
// 与 AsmGen 的协作对象先例（docs/modularization.md §6）一致：
//   * 对象只持一个 owner 引用，没有自己的状态字段；
//   * 方法同名（迁移=纯移动），调用点从 `x(...)` 变成 `class_lower_.x(...)`；
//   * 生成码不变：这些方法全是编译期计算，不进任何逐指令路径。
#pragma once

#include <string>

#include "typecheck/types.h"  // ClassInfo / ClassAttrInfo / ClassInfoPtr / TypePtr / ClassDef / VReg

namespace pyadamas {

class Lowerer;

// 类属性的存储位置（从 Lowerer 类体搬出，P2-B3）。
//   声明者：自己就是唯一那份，没有标志位。
//   赋过值的子类：有自己的槽 + 「已拥有」标志；标志为 0 时读父类那份。
//   其余子类：直接读声明者那份（Python 的类属性继承就是这个语义）。
struct ClassAttrStorage {
    int slot = -1;    // 存储槽
    int flag = -1;    // 子类「已拥有自己一份」的标志；-1 表示无需判断
    int parent = -1;  // 标志为 0 时读哪里
};

// 类/枚举域的协作对象。方法语义与迁移前逐字节一致，只是访问 Lowerer
// 状态/方法时经 L_（两者是同一次编译期计算的拆分，无运行期成本）。
class ClassLowerer {
public:
    explicit ClassLowerer(Lowerer& L) : L_(L) {}

    // ── 类属性 ──
    int class_attr_global(const ClassInfo* owner, const std::string& name, TypePtr ty);
    int class_attr_decl_slot(const ClassAttrInfo* ca);
    ClassAttrStorage class_attr_storage(const ClassInfo* recv, const ClassAttrInfo* ca);
    int class_attr_slot(const ClassInfo* recv, const ClassAttrInfo* ca);
    VReg class_attr_load(const ClassInfo* recv, const ClassAttrInfo* ca);
    void class_attr_store(const ClassInfo* recv, const ClassAttrInfo* ca, VReg v, TypePtr vty);
    VReg class_attr_load_dyn(VReg obj, const ClassInfo* stat, const ClassAttrInfo* ca);

    // ── 类接收者（`C.x` / `cls.x`）──
    bool is_class_receiver(const Attribute& a);
    const ClassInfo* class_receiver_cls(const Attribute& a, TypePtr ot);

    // ── 类定义 / enum / ctor 包装 ──
    void lower_classdef(ClassDef& c);
    VReg enum_member_list(const ClassInfo* cls);
    int compile_ctor_wrapper(ClassDef& clsdef, const ClassInfoPtr& ci, int cid);
    VReg lower_enum_by_value(Call& c, const ClassInfo* cls);

    // ── 多继承 adjustor thunk（build_mi_thunk / install_mi_thunks 实现在
    //     lower/mi_thunk.cpp）──
    int build_mi_thunk(int target_fidx, int delta_bytes);
    void install_mi_thunks(const ClassInfoPtr& ci, int cid);

private:
    Lowerer& L_;
};

}  // namespace pyadamas
