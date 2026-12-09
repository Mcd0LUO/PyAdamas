// 0.555：程序级按需开关（type_tags / lang_gaps）的探测。从 build.cpp 拆出来，
#include <functional>
#include <cstdlib>
#include "driver/build.h"
#include "driver/build_mode.h"
#include "driver/util.h"

namespace pyadamas {

// 0.528：按需开启运行期类型标签（见 Program::type_tags 注释）。
//
// 关着时 isinstance(x, int/bool/bytes) 对动态值是静默错值；全量默认开又会给
// 每个 unknown 值多一个 tag 字（实测 12 基准 matmul +660%、spectral_norm +148%）。
// 折中：程序里出现 isinstance 才开。判据故意用**源码包含**而不是 AST 扫描——
// 编译起点还没有类型信息，而这里只决定表示层，误报的代价只是多一个字 tag。
bool program_wants_type_tags(const Program& p) {
    if (p.type_tags) return true;
    if (p.type_tags_off) return false;
    for (auto* u : p.order) {
        if (!u) continue;
        if (u->source.find("isinstance") != std::string::npos) return true;
    }
    return false;
}
// 0.555：程序里用 @dataclass 时按需打开 lang_gaps（与 type_tags 同一套「按需自动开」口径）：
// lang_gaps 会改语义（dataclass 编译期展开、file 协议泛化、异常类当值），默认全开会拖累别的程序的
// 行为；只在源码出现 dataclass 时开，显式 PYADAMAS_LANG_GAPS=0 可关。
bool program_wants_lang_gaps(const Program& p) {
    if (p.lang_gaps) return true;
    if (p.lang_gaps_off) return false;
    // 只对**项目代码**自动开：标准库/CPython Lib 的文件提到 dataclass 很常见，
    // 给它们开 lang_gaps 会改变诊断口径（实测 626 基线 default 500 -> 495）。
    // 0.951 修：判据从「源码纯文本搜索 dataclass」改成「AST 里真的有 @dataclass
    // 装饰器」。
    //
    // 旧做法的实测后果（这是真实可复现性问题，不是洁癖）：
    //   同一份代码，只改注释里的一个词，生成的**汇编就不同** ——
    //     # no word                -> md5 dcc8f9c4d695
    //     # dataclass              -> md5 34d94f90fe89
    //   因为 `source.find("dataclass")` 会把注释和字符串里出现的词也算命中。
    //   更糟的是**假阴性方向**：`csv.reader(io.StringIO(...))` 这类真正需要
    //   FileLike 解析的代码，只要注释里没那个词就不开 lang_gaps → 运行时崩
    //   （AttributeError: object has no attribute 'read'）。
    //
    // 新判据只看**实际装饰器用法**：`@dataclass` / `@dataclasses.dataclass` /
    // `@dataclass(...)`。接受 ExprKind::Name（名字恰为 dataclass）与
    // ExprKind::Attribute（.attr == "dataclass"）。不递归进嵌套作用域 ——
    // 模块顶层的类才可能被 lang_gaps 的 dataclass 展开影响。
    std::function<bool(const Expr&)> decorator_is_dataclass = [&](const Expr& e) -> bool {
        if (e.kind == ExprKind::Name) return static_cast<const Name&>(e).id == "dataclass";
        if (e.kind == ExprKind::Attribute)
            return static_cast<const Attribute&>(e).attr == "dataclass";
        if (e.kind == ExprKind::Call) {
            const auto& c = static_cast<const Call&>(e);
            return c.func && decorator_is_dataclass(*c.func);
        }
        return false;
    };
    auto stmt_has_dataclass_decorator = [&](const StmtPtr& s) -> bool {
        if (!s) return false;
        auto* cd = dynamic_cast<ClassDef*>(s.get());
        if (!cd) return false;
        for (const auto& d : cd->decorators)
            if (d && decorator_is_dataclass(*d)) return true;
        return false;
    };
    const std::string sd = stdlib_dir();
    for (auto* u : p.order) {
        if (!u) continue;
        const std::string& path = u->path;
        if (path.find("/python3.") != std::string::npos) continue;
        if (!sd.empty() && path.rfind(sd, 0) == 0) continue;
        if (!u->ast) continue;
        for (const auto& s : u->ast->body)
            if (stmt_has_dataclass_decorator(s)) return true;
    }
    return false;
}

// ── PYADAMAS_JOBS_EMIT 模式解析（P2-S2，从 build.cpp 拆出）──────────
// 0/未设 = 关（默认）；1/2 = 现有并行路径（产物与串行相同）；3 = 全局确定性
// needs_dict 合并（driver/build_units.cpp 的 merge_dict_demands）。非数字/其它
// 非零值按 1 处理，兼容旧实现「任何非 "0" 即开」。
int emit_parallel_mode() {
    const char* v = std::getenv("PYADAMAS_JOBS_EMIT");
    if (v == nullptr || *v == '\0' || (*v == '0' && v[1] == '\0')) return 0;
    char* end = nullptr;
    const long n = std::strtol(v, &end, 10);
    if (end == v) return 1;  // 非数字：旧行为是「非 "0" 即开」
    if (n == 2) return 2;  // P2-C1 S1：front 串行 + lower/codegen 流水
    if (n == 3) return 3;
    return n == 0 ? 0 : 1;
}

int emit_parallel_fingerprint() {
    // 任何非零模式都进缓存身份：mode 3 会改变顺序敏感程序的产物；1/2 虽然
    // 产物与串行相同，也保守隔离（实验模式，避免跨模式误命中）。
    static const int mode = emit_parallel_mode();
    return mode;
}

}  // namespace pyadamas
