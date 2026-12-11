// driver/build.h —— 多模块构建驱动
#pragma once

#include <map>
#include <memory>
#include <optional>
#include <functional>
#include <set>
#include <string>
#include <atomic>
#include <utility>
#include <vector>

#include "ir/ir.h"
#include "ir/module.h"
#include "ir/module_map.h"
#include "typecheck/builtin_sigs.h"  // builtin_module / reject_message（P1-1a 从本头拆出）

namespace pyadamas {

class TypeChecker;  // 只以 shared_ptr 持有，完整定义只在构造/调用点的 .cpp 里需要

struct ModuleUnit {
    std::string key;           // 内部映射键；入口是 "@entry"
    std::string name;          // 符号前缀；入口是 "__entry__"
    std::string runtime_name;  // __name__
    std::string path;
    std::string source;
    std::unique_ptr<pyadamas::Module> ast;
    pyadamas::ModuleInfoPtr info;
    std::shared_ptr<pyadamas::TypeChecker> tc;
    std::optional<pyadamas::IRModule> ir;
    std::vector<std::string> deps;
    // 有 import 语句（含 from/import 原生模块；cimport 不算模块依赖）。
    // P1-C2：无 import 的模块不读任何依赖接口，可整段并行构建。
    bool has_imports = false;
    std::string cache_dir;
    std::string asm_path;
    std::string obj_path;
    std::string iface_path;
    std::string manifest_path;
    std::string asm_text;
    bool is_entry = false;
    bool is_package = false;
    std::string parent_name;
    bool from_cache = false;
    bool mentions_big = false;  // 在构造 AST 时记录的语法特征
    // 模块的 IR 是否用到 unknown 保守 retain（含 asyncio/生成器运行时）。
    // 写进缓存清单：命中缓存时也要参与整程序判断。
    bool needs_unknown_index = true;
    // 模块是否用到 from c import（dlsym RTLD_DEFAULT）。写进缓存清单：
    // 命中缓存时也要参与整程序判断（--gc-sections 安全性，见 link_program）。
    bool uses_c_sym_default = false;
    int state = 0;  // 0 未访问 / 1 正在访问 / 2 完成
    // P2-S2 / P4-S2b（PYADAMAS_JOBS_EMIT=3）：本模块收集的 needs_dict 需求
    // (定义模块, 导出类名)。front 与 lower 的需求都会被收集：第一轮探测
    // （front+lower）后一次全局合并（回传定义模块布局，见 driver/build_merge.h），
    // 第二轮 front 用最终 needs_dict 重跑，之后 lower 只读（写点转 violation）。
    std::set<std::pair<std::string, std::string>> front_dict_demands;
    std::set<std::pair<std::string, std::string>> lower_dict_demands;
};

struct Program {
    std::map<std::string, std::unique_ptr<ModuleUnit>> units;
    std::vector<ModuleUnit*> order;
    ModuleUnit* entry = nullptr;
    std::vector<std::string> include_dirs;
    // cimport .cpya 里 link 声明的链接参数（已归一化并去重）。
    std::vector<std::string> link_args;
    // 外部模块映射（--module-map）：非空时，「逻辑名 → 源文件」优先查它，
    // 未命中再回落路径搜索（保持向后兼容）。
    std::shared_ptr<ModuleMap> module_map;
    bool rebuild = false;
    bool verbose = false;
    int opt = 2;
    bool fast_math = false;
    // 零开销异常（--zero-cost-exc）：编译选项，写进模块缓存清单参与失效。
    // Z5：表驱动展开默认开启；--no-zero-cost-exc 可回退。
    bool zero_cost_exc = true;
    // callee-saved 提升增强（PYADAMAS_RA_OPT，默认关）：改变代码生成结果，
    // 必须写进模块缓存清单参与失效。
    bool ra_opt = false;
    // P-A MIR 原型（PYADAMAS_MIR，默认关）：支持子集函数走 MIR+线性扫描 RA；
    // 会改变生成代码，必须参与模块缓存失效；默认 off 时 asm 逐字节不变。
    bool mir = false;
    // 通用循环自动向量化（PYADAMAS_VECT，默认开）：改变代码生成结果，
    // 必须写进模块缓存清单参与失效。
    bool vect = false;
    // 浮点归约用 packed 累加（PYADAMAS_VECT_FASTFLOAT=1，默认关）：��度快，
    // 但**不保序**——与标量逐位结果可能不同，故默认关且参与缓存失效。
    bool vect_fastfloat = false;
    // 整数循环优化（PYADAMAS_LOOP_OPT，默认 0 全关）：改变 IR 优化结果，
    // 同样必须写进模块缓存清单参与失效。位掩码见 opt/opt.h。
    int loop_opt = 0;
    // 内联/devirt 深化（PYADAMAS_INLINE_OPT，R52 起 -O2 默认开、显式 =0 关）：改变 IR 优化与
    // 代码生成结果，必须写进模块缓存清单参与失效。
    bool inline_opt = false;
    // 只读借用槽细化（PYADAMAS_BORROW_OPT，默认 0 关）：改变 IR 与代码生成
    // 结果，必须写进模块缓存清单参与失效。
    bool borrow_opt = false;
    // 只读 str 累积的原地追加（是否随 -O3 默认开，见 docs/str-iadd-design.md）：
    // 改变 IR 与生成代码，必须写进模块缓存清单参与失效。
    bool str_iadd = false;
    // 唯一持有者 list 的后缀原地收缩（B2，-O2 起默认开）：见 lower/list_suffix.cpp。
    bool list_suffix = false;
    // R26：join/append 所有权融合（-O2 起默认开）：join 改为「填充+元素释放」
    // 一趟并把列表引用转交，见 lower/list_suffix.cpp 的 str_join_own_refine。
    bool str_join_own = false;
    // R30：builder 形态融合（-O2 起默认开）：同样形状下把列表换成字节缓冲，
    // append 直接写字节、join 换成一次分配收尾。见 lower/list_suffix.cpp。
    bool str_builder = false;
    // dict[str, 标量]/set[str] 专用快入口（PYADAMAS_INLINE_STRDICT，默认开，R4b；=0 回退）：
    // 改变生成代码（调用符号），必须写进模块缓存清单参与失效。
    bool inline_strdict = false;
    // 运行期类型标签（PYADAMAS_TYPE_TAGS，默认关）：在 P3 shadow tag 之上
    // 追加 NONE/BOOL/精确堆子类 tag，解锁 isinstance/repr/pprint。改变 IR
    // 与代码生成结果（也改变 tag 判定），必须参与模块缓存失效。
    bool type_tags = false;
    // PYADAMAS_TYPE_TAGS=0：显式禁止自动开启（逃生口）。
    bool type_tags_off = false;
    // 全图门控：无 big 的构建沿用旧 lowering 与 asm；模式参与缓存校验。
    bool needs_dynamic_big = false;
    // P4 语言缺口（PYADAMAS_LANG_GAPS，默认关）：异常类当值 / file 协议泛化 /
    // traceback / dataclass 编译期展开。开启时强制 type_tags（CLASS tag=11
    // 等精确堆子类标签是 P4 的表示基础）。改变 IR 与代码生成结果，参与缓存失效。
    bool lang_gaps = false;
    // 显式关掉（PYADAMAS_LANG_GAPS=0）：自动探测就不生效。
    bool lang_gaps_off = false;
    // 任一模块需要 unknown 索引就保持开启；全都不需要时入口关掉维护。
    // P1-C2：整段模块并行的前置改造 —— 两阶段聚合标志改为原子累加。
    // 当前 front/emit 仍按 p.order 串行，原子只是把「裸 OR」换成有定义的
    // 并发写，为后续把 lower 挪到 worker 做准备。
    std::atomic<bool> needs_unknown_index{false};
    // 任一模块用到 from c import（dlsym RTLD_DEFAULT）就置位：链接期
    // --gc-sections 无法静态覆盖运行期符号查找，整程序保守关 gc。
    std::atomic<bool> uses_c_sym_default{false};
    // -c / --compile-only：只编译+汇编模块，不链接（跨目标可用性用）。
    bool compile_only = false;
};

// check 模式用的 import 图解析：加载依赖模块的接口（不生成代码），
// 返回一个 module_lookup 闭包给 TypeChecker。无法解析的依赖返回 nullptr
// （调用方按 unknown 处理）。diagnostics 里收集真正解析失败的模块。
using CheckLookup = std::function<ModuleInfoPtr(const std::string&)>;
// 依赖侧**硬错误**计数（语法/词法错误）。0 表示所有依赖都至少能解析。
// check 模式用它决定退出码：依赖都解析不了时，「ok」是假绿。
int check_hard_errors();

CheckLookup load_check_lookup(const std::string& entry_path,
                               const std::vector<std::string>& include_dirs,
                               std::vector<std::string>& missing,
                               bool strict_native = false);
bool load_program(const std::string& entry_path, const std::vector<std::string>& include_dirs,
                  Program& p);
// 0.555：程序级按需开关的探测（实现见 program_opts.cpp）。
bool program_wants_type_tags(const Program& p);
bool program_wants_lang_gaps(const Program& p);
bool prepare_program(Program& p, bool emit_objects, bool entry_ir);
bool link_program(Program& p, const std::string& output);
// --asan 时改用插桩版运行时（rt_asan.o），让 RC/GC 内部的越界/UAF 也能被
// AddressSanitizer 检查到。默认的 rt.o 不带插桩，只覆盖生成代码那一侧。
void set_asan_runtime(bool on);
// 缓存根目录（PYADAMAS_CACHE_DIR 或配置期常量）。模块缓存与整程序产物缓存
// 共用这一个根：换目录 = 两套缓存一起搬家。实现是 build.cpp 内部 cache_root()
// 的导出壳（那个在匿名命名空间里，外部链接不到）。
std::string prog_cache_root();

}  // namespace pyadamas
