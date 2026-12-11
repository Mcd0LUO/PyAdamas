// driver/check_internal.h —— check 模式 import 图的内部接口（R53：check.cpp 按功能拆分）
//
// R52 §7.4：check.cpp 单编 ~8.5 s 的大头是本 TU 自身的模板实例化/代码生成，
// 砍头链边际已很小；按 R39 的纯代码移动法把 check.cpp 拆成 3 个 TU（行为/
// 诊断文本/调用顺序逐字节不变）：
//   check.cpp      入口 load_check_lookup / check_hard_errors —— 只建上下文/闭包
//   check_load.cpp 依赖模块加载（check_preload/check_load_file/check_load）+ 硬错误计数
//   check_info.cpp 接口拍平（check_build_info，与 build 侧导出同口径）
// 本头只放三个 TU 共用的状态与声明；**不是**公开接口，不对外暴露新符号。
#pragma once

#include <functional>
#include <map>
#include <memory>
#include <set>
#include <string>
#include <vector>

#include "typecheck/types.h"  // ModuleInfoPtr

namespace pyadamas {

struct Scope;
class TypeChecker;

namespace check_detail {

// 依赖侧硬错误计数（语法/词法/契约错误）。原为 check.cpp 匿名名字空间的
// g_check_hard_errors；定义在 check_load.cpp（唯一递增点），check.cpp 的
// check_hard_errors() 读取。check 模式单线程执行，普通 int 足够。
extern int g_check_hard_errors;

struct CheckCtx {
    std::vector<std::string> include_dirs;
    std::map<std::string, pyadamas::ModuleInfoPtr> loaded;
    std::set<std::string> loading;
    std::vector<std::string> missing;
    // 依赖模块的 TypeChecker 拥有 ClassInfo；必须活到 check 结束，
    // 否则接口里的 ClassInfo* 会悬空。
    std::vector<std::shared_ptr<pyadamas::TypeChecker>> keep_alive;
    // 原生模块与系统标准库模块是否按严格接口解析：默认 false = 保持 unknown
    // （0.486 的「前端宽、后端严」），--imports 时为 true（成员缺失会报错）。
    // 本项目自己的模块**始终**严格解析（接口完整，unknown 只会掩盖错误）。
    bool strict_all = false;

    // R53：析构器定义在 check_load.cpp（那里 TypeChecker 是完整类型），
    // 让入口 TU（check.cpp）不必为了销毁 keep_alive 而 include typecheck.h。
    ~CheckCtx();
};

// 入口模块的 import 预扫描（原 load_check_lookup 的内联块，纯代码移动）：
// 解析入口、扫出 import 需求并逐个加载（加载经 lookup 闭包，失败模块由
// check_load 记进 ctx.missing）。必须在 load_check_lookup 返回闭包之前同步调用一次。
void check_preload(const std::string& entry,
                   const std::function<ModuleInfoPtr(const std::string&)>& lookup);

// 把某个模块的类型检查结果压成扁平 ModuleInfo（类方法/字段按 MRO 拍平），
// 和 build_unit 的接口导出逻辑保持一致，但不做编解码归一。
// R53：参数从 TypeChecker& 收窄成 module_scope() 的返回值 —— 函数体只用到
// 这一个入口（调用点 tc->module_scope() 语义不变），使本函数所在的 TU 不必
// include typecheck/typecheck.h（结构预算：typecheck.h 传递扇入只降不升）。
pyadamas::ModuleInfoPtr check_build_info(const pyadamas::Scope* sc,
                                         const std::string& runtime_name);

// 按文件解析一个模块、建出接口；ctx.loading 负责环检测。失败时记
// missing 并返回 nullptr（调用方按 unknown 处理）。
pyadamas::ModuleInfoPtr check_load_file(CheckCtx& ctx, const std::string& name,
                                        const std::string& path);

// 按模块名解析接口（模块表/unknown 策略/环检测都在这）。
pyadamas::ModuleInfoPtr check_load(CheckCtx& ctx, const std::string& importer,
                                   const std::string& name);

}  // namespace check_detail
}  // namespace pyadamas
