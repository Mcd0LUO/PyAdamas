// lower/lower.h —— AST → IR
#pragma once

#include <string>
#include <vector>

#include "ir/ir.h"
#include "typecheck/types.h"   // TypePtr/ClassInfo/ModuleLookup/Module（AST）
#include "typecheck/tc_state.h"  // Scope/Symbol/PartialPlan（降级期查询类型检查结果）

namespace pyadamas {

// 降级器只读类型检查结果；lower 实现文件通过 typecheck/tc_query.h 的窄查询
// 接口取值（P1-C1：lower TU 不再直接 include typecheck/typecheck.h）。
// lower_module 入口保留 TypeChecker&（驱动侧不动），内部构造 TcQuery。
class TypeChecker;

// 0.917（NaN-boxing 阶段 2b）：编译期开关（PYADAMAS_NANBOX）。
// 定义放 .cpp：impl.h 不引 <cstdlib>（compile-speed 约束）。
bool nanbox_mode_enabled();
// 0.931：int tag 表示开关（PYADAMAS_NANBOX_INT_TAG，默认关）。
bool nanbox_int_tag_enabled();
bool nanbox_imm_enabled();

struct LowerError {
    int line = 1;
    int col = 1;
    std::string msg;
    // P1-3：可机读错误码；空串 = 尚未分配（放最后，聚合初始化兼容）。
    std::string code;
};

struct LowerResult {
    IRModule mod;
    std::vector<LowerError> errors;
};

struct LowerOptions {
    std::string module_symbol;        // 空表示单文件模式（本地 .LgN）
    std::string runtime_name = "__main__";
    std::string source_path;
    bool is_entry = true;
    // 0 基础 / 1 常规优化 / 2 默认（追加循环与控制流小优化）。
    int opt_level = 2;
    // 整数循环优化位掩码（PYADAMAS_LOOP_OPT，默认 0 全关）。见 opt/opt.h。
    int loop_opt = 0;
    // 内联/devirt 深化开关（PYADAMAS_INLINE_OPT，R52 起 -O2 默认开、显式 =0 关）。见 opt/opt.h。
    bool inline_opt = false;
    // 只读借用槽细化（PYADAMAS_BORROW_OPT，默认 0 关）。见 lower/borrow.cpp。
    bool borrow_opt = false;
    // `s = s + t` 唯一所有者原地追加（-O3 默认开）。见 lower/str_iadd.cpp。
    bool str_iadd = false;
    // 唯一持有者 list 的后缀原地收缩（-O2 起默认开）。见 lower/list_suffix.cpp。
    bool list_suffix = false;
    // R26：join/append 所有权融合（-O2 起默认开，PYADAMAS_STR_JOIN_OWN=0 关）。
    // 见 lower/list_suffix.cpp 的 str_join_own_refine。
    bool str_join_own = false;
    // R30：builder 形态融合（-O2 起默认开，PYADAMAS_STR_BUILDER=0 关）：
    // 同上形状下把列表换成字节缓冲、join 换成 SbFinish。
    bool str_builder = false;
    // 运行期类型标签（PYADAMAS_TYPE_TAGS，默认 0 关）：isinstance/repr 的
    // unknown 分支改发带 tag 的运行期入口（docs/numeric-types-design.md §2）。
    bool type_tags = false;
    bool needs_dynamic_big = false;
    // P4 语言缺口（PYADAMAS_LANG_GAPS，默认关）：异常类当值（ClassObj 单例 +
    // CLASS tag）、file 协议泛化、traceback、dataclass 编译期展开。
    // 开启时驱动已强制 type_tags=true（docs/numeric-types-design.md §3/§4）。
    bool lang_gaps = false;
    // 允许浮点归约用 SIMD 分组求和（会改变舍入顺序）。
    bool fast_math = false;
    // 零开销异常（Z5，默认开启）：非可挂起函数里的 try 走 LSDA / landing pad
    // 表驱动路径；可挂起函数（生成器/协程）永久保留 setjmp。
    // --no-zero-cost-exc 可回退（关闭时输出与老路径逐字节一致）。
    bool zero_cost_exc = true;
    ModuleLookup module_lookup;
};

// 把已通过类型检查的 AST 降级成 IR。
//
// 只覆盖后端当前支持的子集；遇到尚未实现的构造会记一条错误并尽量
// 继续降级，这样一次能报出全部缺口，而不是改一个跑一次。
LowerResult lower_module(Module& ast, TypeChecker& tc, const std::string& file,
                         const LowerOptions& options = {});

}  // namespace pyadamas
