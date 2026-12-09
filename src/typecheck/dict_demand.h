// typecheck/dict_demand.h —— needs_dict 写点统一入口（P2-S2 方案 A）
//
// 背景：ClassInfo::needs_dict 是跨模块共享可变状态（导入方拿到的是定义模块
// 接口里的 flat 记录，与定义模块的本地 ClassInfo 是两个对象）。串行路径里
// 导入方 front 的写只影响 p.order 中更晚的模块，回传不到定义模块的 lower 布局
// → 跨模块 setattr 运行期 panic（docs/arch/16-parallel-design.md §2c）。
//
// 本头把 10 个「= true」写点收敛成一个入口：
//   * 默认（未安装收集槽）：行为与原先的 `cls->needs_dict = true` 逐字节相同；
//   * PYADAMAS_JOBS_EMIT=3：driver 在每模块 front/lower 前安装本模块的需求集，
//     导入类（flat 记录）的写额外记一条 (定义模块, 导出类名)，front 全部完成后
//     由 driver/build_merge.cpp 一次全局合并，回传定义模块本地 ClassInfo；
//     本地类的写仍然立即置位（同模块内可见性与串行一致）。
//   * 第二轮 front（P4-S2b）：全局合并完成后，driver 通过 install_preset()
//     安装最终需求集；build_unit_front 在 typecheck 成功后、构造接口前把
//     「本模块定义」的那部分需求预置到本地 ClassInfo，使这一轮的诊断与类型
//     看到最终 needs_dict（而不是等到 front 全部结束才合并）。默认路径不安装。
#pragma once

#include <set>
#include <string>
#include <utility>

#include "typecheck/types.h"

namespace pyadamas {
namespace dict_demand {

// 需求键：(定义模块名, 该模块接口里的导出类名)。
using Key = std::pair<std::string, std::string>;
using Set = std::set<Key>;

// 当前线程的收集槽（driver 逐模块安装；未安装 = 只做串行语义的立即置位）。
inline Set*& slot() {
    static thread_local Set* s = nullptr;
    return s;
}

inline void install(Set* s) { slot() = s; }

// 第二轮 front 的预置需求集：driver 在全局合并后安装，build_unit_front 在
// typecheck 成功后把 (本模块, 本地类) 的需求置位。nullptr = 未安装（默认）。
inline const Set*& preset() {
    static thread_local const Set* s = nullptr;
    return s;
}
inline void install_preset(const Set* s) { preset() = s; }

// 所有 needs_dict 写点的统一入口（替换 `cls->needs_dict = true`）。
// 单调：只 false→true，无清除（设计 §3 前提 P1）。
inline void mark(ClassInfo* cls) {
    if (cls == nullptr) return;
    if (cls->imported()) {
        Set* s = slot();
        if (s != nullptr) s->emplace(cls->origin_module, cls->external_name());
    }
    // 冻结/监视守卫（P2-C1 S1）：默认路径等价于旧的 `cls->needs_dict = true`。
    mark_needs_dict(cls);
}

}  // namespace dict_demand
}  // namespace pyadamas
