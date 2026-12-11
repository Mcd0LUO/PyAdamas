// driver/util.cpp —— 文件读取、错误片段与临时文件
#include "driver/util.h"

#include <cstdio>
#include <cstdlib>
#include <filesystem>
#include <cstring>
#include <fstream>
#include <sstream>
#include <string>
#include <string_view>
#include <unistd.h>
#include <vector>
#include "common/pa_format.h"
#include "common/build_config.h"  // R38b：编译期 stdlib 路径（生成 TU 单点定义）
#include <algorithm>
#include <expected>

namespace pyadamas {

namespace {

// 本轮 P1-4：并行构建的诊断缓冲开关（见 util.h）。
thread_local std::string* t_capture = nullptr;

// 把「源码行 + 插入符」写进 out；默认路径再原样 fwrite 到 stderr。
void snippet_text(std::string& out, const std::string& source, int line, int col) {
    if (line <= 0) return;
    size_t cur = 1;
    size_t begin = 0;
    for (size_t i = 0; i < source.size(); ++i) {
        if (cur == static_cast<size_t>(line)) break;
        if (source[i] == '\n') {
            ++cur;
            begin = i + 1;
        }
    }
    if (cur != static_cast<size_t>(line)) return;
    size_t end = source.find('\n', begin);
    if (end == std::string::npos) end = source.size();
    if (end <= begin) return;

    std::string_view text(source.data() + begin, end - begin);
    constexpr size_t kMaxCols = 120;
    size_t caret = (col > 0) ? static_cast<size_t>(col - 1) : 0;
    size_t start = 0;
    if (text.size() > kMaxCols) {
        if (caret > kMaxCols / 3) start = caret - kMaxCols / 3;
        if (start + kMaxCols > text.size()) start = text.size() - kMaxCols;
        if (caret < start) caret = start;
    }
    size_t len = std::min(kMaxCols, text.size() - start);

    // 展开 tab，否则插入符对不齐
    std::string shown;
    size_t caret_pad = 0;
    for (size_t i = start; i < start + len; ++i) {
        if (i == caret) caret_pad = shown.size();
        char c = text[i];
        if (c == '\t') {
            size_t n = 4 - shown.size() % 4;
            shown.append(n, ' ');
        } else {
            shown.push_back(c);
        }
    }
    if (caret >= start + len) caret_pad = shown.size();

    const char* ellipsis = start ? "..." : "";
    out += pa_format("  {:5d} | {}{}\n", line, ellipsis, std::string_view(shown));
    std::string pad(std::strlen(ellipsis) + caret_pad, ' ');
    out += pa_format("        | {}^\n", pad);
}

void print_snippet(const std::string& source, int line, int col) {
    std::string text;
    snippet_text(text, source, line, col);
    if (!text.empty()) std::fwrite(text.data(), 1, text.size(), stderr);
}

// P1-3：--json-diagnostics 的全局开关。编译器是单线程驱动的，文件作用域
// 布尔即可；默认 false 时所有输出路径与旧版逐字节相同。
bool g_json_diagnostics = false;

void json_escape_into(std::string& out, std::string_view s) {
    constexpr char kHex[] = "0123456789abcdef";
    for (char ch : s) {
        const unsigned char c = static_cast<unsigned char>(ch);
        switch (c) {
            case '"': out += "\\\""; break;
            case '\\': out += "\\\\"; break;
            case '\b': out += "\\b"; break;
            case '\f': out += "\\f"; break;
            case '\n': out += "\\n"; break;
            case '\r': out += "\\r"; break;
            case '\t': out += "\\t"; break;
            default:
                if (c < 0x20) {
                    // 其余控制字符：\u00XX（JSON 转义，保证 json.loads 可解析）
                    out += "\\u00";
                    out.push_back(kHex[c >> 4]);
                    out.push_back(kHex[c & 0xF]);
                } else {
                    // UTF-8 字节原样透传（JSON 字符串允许 UTF-8）
                    out.push_back(static_cast<char>(c));
                }
        }
    }
}

// 一条诊断 = 一行 JSON。字段顺序**固定**为 file,line,col,severity,code,message，
// 这是 pya-lsp/CI 的跨仓库契约（docs/arch/00-overview.md P1-3）。
void emit_json_diag(std::string_view file, int line, int col, std::string_view code,
                    std::string_view msg) {
    std::string out;
    out.reserve(file.size() + msg.size() + 96);
    out += "{\"file\":\"";
    json_escape_into(out, file);
    out += "\",\"line\":";
    out += std::to_string(line);
    out += ",\"col\":";
    out += std::to_string(col);
    out += ",\"severity\":\"error\",\"code\":\"";
    json_escape_into(out, code);
    out += "\",\"message\":\"";
    json_escape_into(out, msg);
    out += "\"}\n";
    diag_write(out);
}

}  // namespace

void diag_capture_begin(std::string* out) { t_capture = out; }
void diag_capture_end() { t_capture = nullptr; }
void diag_write(std::string_view text) {
    if (t_capture != nullptr) {
        t_capture->append(text.data(), text.size());
        return;
    }
    std::fwrite(text.data(), 1, text.size(), stderr);
}

void set_json_diagnostics(bool on) { g_json_diagnostics = on; }
bool json_diagnostics() { return g_json_diagnostics; }

std::expected<std::string, std::string> read_file(const std::string& path) {
    std::ifstream in(path, std::ios::binary);
    if (!in) return std::unexpected(pa_format("cannot open '{}'", path));
    std::ostringstream ss;
    ss << in.rdbuf();
    if (in.bad()) return std::unexpected(pa_format("failed while reading '{}'", path));
    return ss.str();
}

bool is_regular_file(const std::string& path) {
    std::error_code ec;
    return std::filesystem::is_regular_file(path, ec);
}

void report(const std::string& path, const std::string& source, int line, int col,
            std::string_view msg, std::string_view code) {
    if (g_json_diagnostics) {
        emit_json_diag(path, line, col, code, msg);
        return;
    }
    if (t_capture != nullptr) {
        *t_capture += pa_format("{}:{}:{}: error: {}\n", path, line, col, msg);
        snippet_text(*t_capture, source, line, col);
        return;
    }
    std::fprintf(stderr, "%s:%d:%d: error: %.*s\n", path.c_str(), line, col,
                 static_cast<int>(msg.size()), msg.data());
    print_snippet(source, line, col);
}

void report_no_snippet(const std::string& path, int line, int col, std::string_view msg,
                       std::string_view code) {
    if (g_json_diagnostics) {
        emit_json_diag(path, line, col, code, msg);
        return;
    }
    if (t_capture != nullptr) {
        *t_capture += pa_format("{}:{}:{}: error: {}\n", path, line, col, msg);
        return;
    }
    std::fprintf(stderr, "%s:%d:%d: error: %.*s\n", path.c_str(), line, col,
                 static_cast<int>(msg.size()), msg.data());
}

// P2-5：无源位置的诊断。默认文本与调用点原来的 fprintf 逐字节一致（这里也是
// 并行构建捕获路径：worker 线程经 diag_write 追加到线程缓冲，顺序由主线程恢复）。
void report_error(std::string_view msg, std::string_view code) {
    if (g_json_diagnostics) {
        emit_json_diag({}, 0, 0, code, msg);
        return;
    }
    std::string out = "error: ";
    out.append(msg);
    out.push_back('\n');
    diag_write(out);
}

void report_file_error(const std::string& path, std::string_view msg, std::string_view code) {
    if (g_json_diagnostics) {
        emit_json_diag(path, 0, 0, code, msg);
        return;
    }
    std::string out = path;
    out += ": error: ";
    out.append(msg);
    out.push_back('\n');
    diag_write(out);
}

void report_internal_error(const std::string& path, std::string_view msg) {
    if (g_json_diagnostics) {
        emit_json_diag(path, 0, 0, "E5001", msg);
        return;
    }
    std::string out = path;
    out += ": internal error: ";
    out.append(msg);
    out.push_back('\n');
    diag_write(out);
}

std::string shell_quote(const std::string& s) {
    std::string out = "'";
    for (char c : s) {
        if (c == '\'') out += "'\\''";
        else out += c;
    }
    out += "'";
    return out;
}

std::expected<std::string, std::string> make_temp(const char* suffix) {
    std::string tmpl = pa_format("/tmp/pyadamas-XXXXXX{}", suffix);
    std::vector<char> buf(tmpl.begin(), tmpl.end());
    buf.push_back('\0');
    int fd = ::mkstemps(buf.data(), static_cast<int>(std::strlen(suffix)));
    if (fd < 0) return std::unexpected("cannot create temporary file");
    ::close(fd);
    return std::string(buf.data());
}


// 运行期定位 stdlib 目录（发布版二进制要能在别的机器上跑）：
//   1. 环境变量 PYADAMAS_STDLIB（显式覆盖）
//   2. 编译期路径（原 PYADAMAS_STDLIB_DIR -D 宏；R38b 起由生成 TU 提供，
//      开发机构建时就是仓库里的 stdlib/）
//   3. 可执行文件旁边：<exe>/stdlib、<exe>/../stdlib、<exe>/../share/pyadamas/stdlib
// 都找不到时返回编译期值（后续读模块会明确报错，不会静默用空表）。
const std::string& stdlib_dir() {
    static const std::string dir = [] {
        std::error_code ec;
        if (const char* env = std::getenv("PYADAMAS_STDLIB"); env && *env) {
            if (std::filesystem::is_directory(env, ec)) return std::string(env);
        }
        const std::string& compiled = build_config::stdlib_dir();
        if (std::filesystem::is_directory(compiled, ec)) return compiled;
#if defined(__linux__)
        char buf[4096];
        ssize_t n = ::readlink("/proc/self/exe", buf, sizeof buf - 1);
        if (n > 0) {
            buf[n] = 0;
            std::filesystem::path exe_dir = std::filesystem::path(buf).parent_path();
            for (auto cand : {exe_dir / "stdlib", exe_dir / ".." / "stdlib",
                              exe_dir / ".." / "share" / "pyadamas" / "stdlib"}) {
                if (std::filesystem::is_directory(cand, ec))
                    return std::filesystem::weakly_canonical(cand, ec).string();
            }
        }
#endif
        return compiled;
    }();
    return dir;
}

}  // namespace pyadamas
