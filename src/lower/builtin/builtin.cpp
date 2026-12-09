// lower/builtin.cpp —— 内置函数调用降级的总入口
#include "lower/impl.h"
#include "common/pa_format.h"
#include "typecheck/typecheck.h"

namespace pyadamas {

VReg Lowerer::lower_builtin_call(const std::string& name, Call& c) {
    // ── 定宽整数显式转换（P1）──────────────────────────────────────
    // cast_i8(x) 等：降级成 convert（按目标宽度截断 + 符号/零扩展）。
    // 结果类型由类型检查给出（tc_.type_of(&c)），这里只负责发指令。
    if (name.starts_with("cast_")) {
        TypePtr to = cast_target_of(name);
        TypePtr want = tc_.type_of(&c);
        if (!to) {
            err(c.line, c.col, pa_format("unknown cast function '{}'", name));
            return const_none();
        }
        if (c.args.size() != 1) return const_none();
        TypePtr from = tc_.type_of(c.args[0].get());
        VReg v = expr(*c.args[0]);
        VReg r = convert_to(v, from, want ? want : to);
        return r;
    }

    // print 的关键字是 sep / end，得单独处理，不能走下面这条通用拦截
    if (name == "print") return lower_print(c);

    // 0.952：`zip(..., strict=...)` —— 现代 Python 代码里常见 `strict=False`。
    // `strict=False` 是默认行为（补一个求值即可），`strict=True` 需要长度一致性检查，
    // 目前不支持（明确报错，不静默）。
    if (name == "zip" && !c.keywords.empty()) {
        for (auto& kw : c.keywords) {
            if (kw.arg != "strict") {
                err(c.line, c.col, pa_format("zip() got an unexpected keyword '{}'", kw.arg));
                continue;
            }
            auto* lit = dynamic_cast<Constant*>(kw.value.get());
            if (lit && lit->ck == Constant::CK::Bool && lit->b) {
                err(kw.value->line, kw.value->col,
                    "zip(strict=True) is not supported by the code generator yet", "E3001");
                continue;
            }
            if (!lit) {
                err(kw.value->line, kw.value->col,
                    "zip(strict=...) requires a literal True/False");
                continue;
            }
            expr(*kw.value);
        }
        c.keywords.clear();
    }
    // 0.952：min/max 的 default= 也要放行（由 lower_minmax 自己校验）。
    if (!c.keywords.empty() && name != "dict" && name != "open" && name != "sorted" &&
        name != "min" && name != "max") {
        err(c.line, c.col, pa_format("{}() does not take keyword arguments here", name));
    }

    // 按类别拆到 lower_builtin_*.cpp；各自返回 kNoReg 表示不归它管。
    if (VReg r = lower_builtin_reflect(name, c); r != kNoReg) return r;
    if (VReg r = lower_builtin_seq(name, c); r != kNoReg) return r;
    if (VReg r = lower_builtin_container(name, c); r != kNoReg) return r;
    if (VReg r = lower_builtin_text(name, c); r != kNoReg) return r;
    if (VReg r = lower_builtin_misc(name, c); r != kNoReg) return r;
    if (VReg r = lower_builtin_vthread(name, c); r != kNoReg) return r;

    err(c.line, c.col,
        pa_format("builtin '{}' is not supported by the code generator yet", name), "E3001");
    return const_none();
}

}  // namespace pyadamas
