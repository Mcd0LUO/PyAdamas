// common/pa_format.h —— 轻量格式化入口（替代 std::format 的编译期开销）
//
// 为什么不用 std::format：GCC 15 下任何一个 TU 只要出现一次 std::format 调用，
// 就要实例化并优化整套 <format> 机制（整型/浮点/charconv 模板机器）。实测
// -O3 下：只 include <format> 的 TU 1.09 s；加一次 std::format("{}", 1) 变成
// 4.55–4.65 s，其中 3.5 s 花在 opt+generate 相位。项目有 92 个 .cpp 用它，
// 等于每次全量构建烧掉 300 多 CPU·秒。
//
// 这里把调用点收缩成一个类型擦除的小结构体 + 一个非模板实现（common/pa_format.cpp）：
// 调用点模板只做参数归一化（无 <format> 依赖），真正的格式化逻辑与（极少数）
// 复杂 spec 的 std::vformat 回退都只在那一个 TU 里实例化一次。
//
// 支持 std::format 的常用子集：{} / {:x} / {:#x} / {:0Nx} / {:0No} / {:.Ng} / {:.Nf} / {:Ne}
// 以及 {{ }} 转义；其它 spec 回退到 std::vformat（语义等价，只在 helper TU 实例化）。
#pragma once

#include <cstddef>
#include <cstdint>
#include <string>
#include <string_view>
#include <type_traits>

namespace pyadamas {

struct FmtArg {
    enum class Kind : std::uint8_t { I64, U64, F32, F64, Str, Char, Bool };
    Kind kind = Kind::I64;
    std::uint8_t bits = 64;  // 整数原始位宽（负数按位宽掩码成十六/八进制）
    std::int64_t i = 0;
    std::uint64_t u = 0;
    double d = 0;  // F32 也存这里（值已从 float 提升，输出仍按 float 精度）
    const char* s = nullptr;
    std::size_t len = 0;
    char c = 0;
};

// 实现见 common/pa_format.cpp（非模板；调用点不实例化 <format>）。
std::string pa_format_impl(std::string_view fmt, const FmtArg* args, std::size_t n);

namespace fmt_detail {

inline FmtArg make_str(const char* s, std::size_t n) {
    FmtArg a;
    a.kind = FmtArg::Kind::Str;
    a.s = s;
    a.len = n;
    return a;
}

inline FmtArg to_fmt_arg(std::string_view v) { return make_str(v.data(), v.size()); }
inline FmtArg to_fmt_arg(const std::string& v) { return make_str(v.data(), v.size()); }
inline FmtArg to_fmt_arg(std::string& v) { return make_str(v.data(), v.size()); }
inline FmtArg to_fmt_arg(const char* v) { return make_str(v, v ? std::char_traits<char>::length(v) : 0); }
inline FmtArg to_fmt_arg(char* v) { return make_str(v, v ? std::char_traits<char>::length(v) : 0); }
template <std::size_t N>
inline FmtArg to_fmt_arg(const char (&v)[N]) {
    return make_str(v, N > 0 ? N - 1 : 0);
}

inline FmtArg to_fmt_arg(char v) {
    FmtArg a;
    a.kind = FmtArg::Kind::Char;
    a.c = v;
    a.i = static_cast<std::int64_t>(v);
    a.bits = 8;
    return a;
}
inline FmtArg to_fmt_arg(bool v) {
    FmtArg a;
    a.kind = FmtArg::Kind::Bool;
    a.i = v ? 1 : 0;
    return a;
}
inline FmtArg to_fmt_arg(float v) {
    FmtArg a;
    a.kind = FmtArg::Kind::F32;
    a.d = static_cast<double>(v);
    return a;
}
inline FmtArg to_fmt_arg(double v) {
    FmtArg a;
    a.kind = FmtArg::Kind::F64;
    a.d = v;
    return a;
}
template <class T,
          std::enable_if_t<std::is_integral_v<T> && !std::is_same_v<T, bool> &&
                           !std::is_same_v<T, char> && !std::is_same_v<T, signed char> &&
                           !std::is_same_v<T, unsigned char>, int> = 0>
inline FmtArg to_fmt_arg(T v) {
    FmtArg a;
    a.bits = static_cast<std::uint8_t>(sizeof(T) * 8);
    if constexpr (std::is_signed_v<T>) {
        a.kind = FmtArg::Kind::I64;
        a.i = static_cast<std::int64_t>(v);
    } else {
        a.kind = FmtArg::Kind::U64;
        a.u = static_cast<std::uint64_t>(v);
    }
    return a;
}
// signed char / unsigned char 按整数格式化（与 std::format 一致）。
inline FmtArg to_fmt_arg(signed char v) {
    FmtArg a;
    a.kind = FmtArg::Kind::I64;
    a.bits = 8;
    a.i = static_cast<std::int64_t>(v);
    return a;
}
inline FmtArg to_fmt_arg(unsigned char v) {
    FmtArg a;
    a.kind = FmtArg::Kind::U64;
    a.bits = 8;
    a.u = static_cast<std::uint64_t>(v);
    return a;
}

}  // namespace fmt_detail

template <class... A>
std::string pa_format(std::string_view f, const A&... a) {
    if constexpr (sizeof...(A) == 0) {
        return pa_format_impl(f, nullptr, 0);
    } else {
        FmtArg args[] = {fmt_detail::to_fmt_arg(a)...};
        return pa_format_impl(f, args, sizeof...(A));
    }
}

}  // namespace pyadamas
