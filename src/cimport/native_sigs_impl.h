// cimport/native_sigs_impl.h —— native_sigs 加载器的内部中间表示（R39）
//
// 只给两个 TU 用：
//   * cimport/native_sigs_parse.cpp —— .pysig（Python 语法）→ ModuleSig；
//   * cimport/native_sigs.cpp       —— ModuleSig → 编译器类型 / FuncInfo 表 / 对外接口。
// 对外接口仍然是 cimport/native_sigs.h；调用点不包含本头，所以 R38b 的
// 「header inline 链下沉」收益不会被拆 TU 重新引入（本头只依赖数据模型头）。
//
// 依赖刻意保持最小：native_sigs.h（SigConst + 对外接口）+ ir/ops.h（RtFn）+
// typecheck/types.h（TypePtr/FuncInfoPtr/LiteralValue 模型头），不碰
// pydecl / syntax / annotation / filesystem——那是 parse TU 自己的依赖。
#pragma once

#include <string>
#include <string_view>
#include <vector>

#include "cimport/native_sigs.h"
#include "ir/ops.h"
#include "typecheck/types.h"

namespace pyadamas {
namespace nativesig {

// ── 数据模型（与自定义语法版本逐字相同：下游一行没动）──────────────

struct SigParam {
    std::string name;
    TypePtr ty;
    bool kwonly = false;
    bool has_default = false;
    LiteralValue def;
};

struct SigFunc {
    std::string name;         // 模块内属性名（Python 里看到的名字）
    std::string rt_symbol;    // 运行期 C 符号（如 "pa_time_sleep"）
    // @reject("msg")：成员存在但不可用，使用时报编译错误。
    std::string reject_msg;
    RtFn fn = RtFn::ListNew;  // 由 rt_symbol 反查 rt_name() 得到
    std::vector<SigParam> pos;
    std::vector<SigParam> kwonly;
    bool varargs = false;
    std::string vararg_name;
    TypePtr vararg_ty;
    bool kwargs = false;
    std::string kwarg_name;
    TypePtr kwarg_ty;
    TypePtr ret;
    // @ret_specialized：返回类型由调用点按实参特化（FuncInfo::ret_known=false），
    // 与硬编码里 random.choice/sample/choices 的行为一致。
    bool ret_specialized = false;
    int line = 0;  // 声明所在行（诊断用）
};

// 原生类声明（.pysig 的 class）：body 只有方法（def），没有字段。
// __init__ 是构造器（映射到构造 RtFn），其余是实例方法；方法首参固定 self
// （不参与签名）。方法可带 @native("pa_xxx") 覆盖符号、@ret_specialized
// 表示返回类型按调用点特化。
struct SigClass {
    std::string name;
    bool has_init = false;
    SigFunc init;
    std::vector<SigFunc> methods;
    int line = 0;
    const SigFunc* find_method(std::string_view n) const {
        for (auto& m : methods)
            if (m.name == n) return &m;
        return nullptr;
    }
};
struct ModuleSig {
    std::string module;
    std::string path;
    std::vector<SigFunc> funcs;
    std::vector<SigConst> consts;
    std::vector<SigClass> classes;

    const SigFunc* find_func(std::string_view n) const {
        for (auto& f : funcs)
            if (f.name == n) return &f;
        return nullptr;
    }
    const SigConst* find_const(std::string_view n) const {
        for (auto& c : consts)
            if (c.name == n) return &c;
        return nullptr;
    }
    const SigClass* find_class(std::string_view n) const {
        for (auto& c : classes)
            if (c.name == n) return &c;
        return nullptr;
    }
};

// 读并解析 <stdlib>/sigs/<模块路径>.pysig（Python 语法）；实现见
// cimport/native_sigs_parse.cpp。没有声明文件返回 nullptr（调用方退回硬编码）；
// 有文件但内容不合法 → 打印 <文件>:<行>: <msg> 后退出（绝不静默跳过）。
const ModuleSig* load(const std::string& module);

}  // namespace nativesig
}  // namespace pyadamas
