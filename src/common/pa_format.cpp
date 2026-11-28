// common/pa_format.cpp —— pa_format 的唯一实现 TU（<format> 只在这里实例化一次）
#include "common/pa_format.h"

#include <charconv>
#include <format>
#include <cstring>
#include <string>
#include <system_error>

namespace pyadamas {
namespace {

struct Spec {
    bool alt = false;
    bool zero = false;
    int width = -1;
    int precision = -1;
    char type = '\0';
};

bool parse_fast(std::string_view spec, Spec& s) {
    std::size_t i = 0;
    bool have_width = false;
    while (i < spec.size()) {
        const char c = spec[i];
        if (c == '#' && !s.alt) {
            s.alt = true;
            ++i;
            continue;
        }
        if (c == '0' && !have_width) {
            s.zero = true;
            ++i;
            continue;
        }
        if (c >= '0' && c <= '9') {
            int w = 0;
            while (i < spec.size() && spec[i] >= '0' && spec[i] <= '9') {
                w = w * 10 + (spec[i] - '0');
                if (w > 4096) return false;
                ++i;
            }
            s.width = w;
            have_width = true;
            continue;
        }
        if (c == '.') {
            ++i;
            int p = 0;
            if (i >= spec.size() || spec[i] < '0' || spec[i] > '9') return false;
            while (i < spec.size() && spec[i] >= '0' && spec[i] <= '9') {
                p = p * 10 + (spec[i] - '0');
                if (p > 4096) return false;
                ++i;
            }
            s.precision = p;
            continue;
        }
        if (c == 'x' || c == 'X' || c == 'o' || c == 'b' || c == 'B' || c == 'd' ||
            c == 'f' || c == 'F' || c == 'e' || c == 'E' || c == 'g' || c == 'G') {
            if (s.type != '\0') return false;
            s.type = c;
            ++i;
            continue;
        }
        return false;  // 对齐/填充/sign 等未使用的复杂 spec：交给回退
    }
    return true;
}

template <class T>
std::string vfmt(const std::string& f, T v) {
    return std::vformat(f, std::make_format_args(v));
}

std::string fallback(const FmtArg& a, std::string_view spec) {
    std::string f = "{:";
    f.append(spec);
    f.push_back('}');
    switch (a.kind) {
        case FmtArg::Kind::I64:
            switch (a.bits) {
                case 8: return vfmt(f, static_cast<signed char>(a.i));
                case 16: return vfmt(f, static_cast<std::int16_t>(a.i));
                case 32: return vfmt(f, static_cast<std::int32_t>(a.i));
                default: return vfmt(f, a.i);
            }
        case FmtArg::Kind::U64:
            switch (a.bits) {
                case 8: return vfmt(f, static_cast<unsigned char>(a.u));
                case 16: return vfmt(f, static_cast<std::uint16_t>(a.u));
                case 32: return vfmt(f, static_cast<std::uint32_t>(a.u));
                default: return vfmt(f, a.u);
            }
        case FmtArg::Kind::F32: return vfmt(f, static_cast<float>(a.d));
        case FmtArg::Kind::F64: return vfmt(f, a.d);
        case FmtArg::Kind::Str: return vfmt(f, std::string_view(a.s, a.len));
        case FmtArg::Kind::Char: return vfmt(f, a.c);
        case FmtArg::Kind::Bool: return vfmt(f, a.i != 0);
    }
    return {};
}

void append_padded(std::string& out, std::string_view body, const Spec& s, std::string_view prefix) {
    const std::size_t total = body.size() + prefix.size();
    const int want = s.width > static_cast<int>(total) ? s.width : 0;
    if (want <= 0) {
        out.append(prefix);
        out.append(body);
        return;
    }
    const std::size_t pad = static_cast<std::size_t>(want) - total;
    if (s.zero) {
        out.append(prefix);
        out.append(pad, '0');
        out.append(body);
    } else {
        out.append(pad, ' ');
        out.append(prefix);
        out.append(body);
    }
}

unsigned base_of(char type) {
    switch (type) {
        case 'x':
        case 'X': return 16;
        case 'o': return 8;
        case 'b':
        case 'B': return 2;
        default: return 10;
    }
}

void append_digits(std::string& out, std::uint64_t v, unsigned base, bool upper) {
    char buf[72];
    auto r = std::to_chars(buf, buf + sizeof buf, v, base);
    std::string_view sv(buf, static_cast<std::size_t>(r.ptr - buf));
    if (!upper) {
        out.append(sv);
        return;
    }
    const std::size_t at = out.size();
    out.append(sv);
    for (std::size_t i = at; i < out.size(); ++i)
        if (out[i] >= 'a' && out[i] <= 'z') out[i] = static_cast<char>(out[i] - 'a' + 'A');
}

void append_int(std::string& out, const FmtArg& a, const Spec& s) {
    const unsigned base = base_of(s.type);
    const bool signed_kind = a.kind == FmtArg::Kind::I64;
    bool neg = false;
    std::uint64_t mag = 0;
    if (signed_kind) {
        if (a.i < 0) {
            if (base == 10) {
                neg = true;
                mag = static_cast<std::uint64_t>(-(a.i + 1)) + 1;  // 避免 INT64_MIN 溢出
            } else {
                const std::uint8_t bits = a.bits == 0 ? 64 : a.bits;
                const std::uint64_t mask =
                    bits >= 64 ? ~std::uint64_t{0} : ((std::uint64_t{1} << bits) - 1);
                mag = static_cast<std::uint64_t>(a.i) & mask;
            }
        } else {
            mag = static_cast<std::uint64_t>(a.i);
        }
    } else {
        mag = a.u;
    }
    std::string body;
    append_digits(body, mag, base, s.type == 'X' || s.type == 'B');
    std::string prefix;
    if (neg) prefix.push_back('-');
    if (s.alt && base == 16) prefix.append(s.type == 'X' ? "0X" : "0x");
    else if (s.alt && base == 8 && (body.empty() || body[0] != '0')) prefix.push_back('0');
    else if (s.alt && base == 2) prefix.append(s.type == 'B' ? "0B" : "0b");
    append_padded(out, body, s, prefix);
}

void append_float(std::string& out, const FmtArg& a, const Spec& s) {
    char buf[96];
    char* const end = buf + sizeof buf;
    std::to_chars_result r{};
    const bool is_f32 = a.kind == FmtArg::Kind::F32;
    int prec = s.precision;
    char type = s.type;
    if (prec < 0 && (type == 'g' || type == 'G' || type == 'f' || type == 'F' || type == 'e' ||
                     type == 'E' || type == '\0'))
        prec = 6;
    if (type == '\0' && s.precision < 0) {
        if (is_f32) r = std::to_chars(buf, end, static_cast<float>(a.d));
        else r = std::to_chars(buf, end, a.d);
    } else if (type == 'g' || type == 'G' || (type == '\0' && s.precision >= 0)) {
        const std::chars_format cf = std::chars_format::general;
        if (is_f32) r = std::to_chars(buf, end, static_cast<float>(a.d), cf, prec);
        else r = std::to_chars(buf, end, a.d, cf, prec);
        if (r.ec == std::errc{})
            for (char* p = buf; p < r.ptr; ++p)
                if (type == 'G' && *p >= 'a' && *p <= 'z') *p = static_cast<char>(*p - 'a' + 'A');
    } else if (type == 'f' || type == 'F') {
        const std::chars_format cf = std::chars_format::fixed;
        if (is_f32) r = std::to_chars(buf, end, static_cast<float>(a.d), cf, prec);
        else r = std::to_chars(buf, end, a.d, cf, prec);
    } else if (type == 'e' || type == 'E') {
        const std::chars_format cf = std::chars_format::scientific;
        if (is_f32) r = std::to_chars(buf, end, static_cast<float>(a.d), cf, prec);
        else r = std::to_chars(buf, end, a.d, cf, prec);
    } else {
        out.append(fallback(a, {}));
        return;
    }
    if (r.ec != std::errc{}) {
        out.append(fallback(a, {}));
        return;
    }
    std::string_view sv(buf, static_cast<std::size_t>(r.ptr - buf));
    append_padded(out, sv, s, {});
}

void append_arg(std::string& out, const FmtArg& a, std::string_view spec) {
    Spec s;
    if (!parse_fast(spec, s)) {
        out.append(fallback(a, spec));
        return;
    }
    switch (a.kind) {
        case FmtArg::Kind::I64:
        case FmtArg::Kind::U64: append_int(out, a, s); return;
        case FmtArg::Kind::F32:
        case FmtArg::Kind::F64: append_float(out, a, s); return;
        case FmtArg::Kind::Str:
            if (spec.empty()) out.append(a.s, a.len);
            else out.append(fallback(a, spec));
            return;
        case FmtArg::Kind::Char:
            if (spec.empty()) out.push_back(a.c);
            else out.append(fallback(a, spec));
            return;
        case FmtArg::Kind::Bool:
            if (spec.empty()) out.append(a.i != 0 ? "true" : "false");
            else out.append(fallback(a, spec));
            return;
    }
}

}  // namespace

std::string pa_format_impl(std::string_view f, const FmtArg* args, std::size_t n) {
    std::string out;
    out.reserve(f.size() + 16);
    std::size_t idx = 0;
    for (std::size_t pos = 0; pos < f.size();) {
        const char ch = f[pos];
        if (ch == '{') {
            if (pos + 1 < f.size() && f[pos + 1] == '{') {
                out.push_back('{');
                pos += 2;
                continue;
            }
            const std::size_t close = f.find('}', pos + 1);
            if (close == std::string_view::npos) {
                out.append(f.substr(pos));
                break;
            }
            const std::string_view field = f.substr(pos + 1, close - pos - 1);
            if (!field.empty() && field[0] != ':') {
                out.append(f.substr(pos, close - pos + 1));  // 参数索引/名字：未用，原样输出
                pos = close + 1;
                continue;
            }
            const std::string_view spec = field.empty() ? std::string_view{} : field.substr(1);
            if (idx >= n) {
                out.append(f.substr(pos, close - pos + 1));
                pos = close + 1;
                continue;
            }
            append_arg(out, args[idx++], spec);
            pos = close + 1;
            continue;
        }
        if (ch == '}' && pos + 1 < f.size() && f[pos + 1] == '}') {
            out.push_back('}');
            pos += 2;
            continue;
        }
        out.push_back(ch);
        ++pos;
    }
    return out;
}

}  // namespace pyadamas
