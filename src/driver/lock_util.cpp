// driver/lock_util.cpp —— pyadamas.lock 的文本解析/路径/树哈希小工具（0.737 从 lock.cpp 拆出）
//
// 锁是构建的**唯一输入**：包集合（坐标/相对路径/树哈希）+ 模块映射 + 依赖边。
// 三条硬性质在这里实现：
//   1) 确定性：所有集合排序、无时间戳/主机名/绝对路径、LF、单尾换行；
//   2) 完整性：每个包都有源码树 SHA-256（不是 FNV：这是信任根）；
//   3) 可校验：--locked 用 diff_locks 回答「清单现在会产出什么、和锁差在哪」。
#include "driver/lock_util.h"

#include <algorithm>
#include <cstdio>
#include <filesystem>
#include <fstream>
#include <set>
#include <string_view>
#include <utility>

#include "common/target_abi.h"
#include "driver/modules.h"
#include "driver/sha256.h"
#include "driver/util.h"
#include "ir/module.h"
#include "common/pa_format.h"
#include <optional>
#include <map>



// ── 小工具 ──────────────────────────────────────────────────────


namespace pyadamas {
namespace lock_util {

namespace fs = std::filesystem;

bool is_hex64(const std::string& s) {
    if (s.size() != 64) return false;
    for (char c : s)
        if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f'))) return false;
    return true;
}

std::string canonical_dir(const std::string& p) {
    std::error_code ec;
    auto c = fs::weakly_canonical(fs::path(p), ec);
    if (ec) return fs::absolute(fs::path(p), ec).lexically_normal().string();
    return c.string();
}

std::string generic_rel(const std::string& from_dir, const std::string& target) {
    return fs::path(target).lexically_relative(fs::path(from_dir)).generic_string();
}

// 行式格式里所有字符串都加引号：路径可能带空格，审计时也能一眼看出边界。
std::string quote(const std::string& s) {
    std::string out = "\"";
    for (const char ch : s) {
        const unsigned char c = static_cast<unsigned char>(ch);
        switch (c) {
            case '"': out += "\\\""; break;
            case '\\': out += "\\\\"; break;
            case '\n': out += "\\n"; break;
            case '\t': out += "\\t"; break;
            case '\r': out += "\\r"; break;
            default:
                if (c < 0x20) out += pa_format("\\x{:02x}", c);
                else out.push_back(ch);
        }
    }
    out += '"';
    return out;
}

bool parse_quoted(const std::string& line, std::size_t& i, std::string& out, std::string& err) {
    ++i;  // '"'
    while (i < line.size()) {
        const char c = line[i];
        if (c == '"') {
            ++i;
            return true;
        }
        if (c != '\\') {
            out.push_back(c);
            ++i;
            continue;
        }
        if (i + 1 >= line.size()) {
            err = "unterminated escape sequence";
            return false;
        }
        const char e = line[i + 1];
        switch (e) {
            case '"': out.push_back('"'); break;
            case '\\': out.push_back('\\'); break;
            case 'n': out.push_back('\n'); break;
            case 't': out.push_back('\t'); break;
            case 'r': out.push_back('\r'); break;
            case 'x': {
                if (i + 3 >= line.size()) {
                    err = "bad \\x escape";
                    return false;
                }
                auto hex = [](char h) -> int {
                    if (h >= '0' && h <= '9') return h - '0';
                    if (h >= 'a' && h <= 'f') return h - 'a' + 10;
                    if (h >= 'A' && h <= 'F') return h - 'A' + 10;
                    return -1;
                };
                const int hi = hex(line[i + 2]);
                const int lo = hex(line[i + 3]);
                if (hi < 0 || lo < 0) {
                    err = "bad \\x escape";
                    return false;
                }
                out.push_back(static_cast<char>(hi * 16 + lo));
                i += 2;
                break;
            }
            default:
                err = pa_format("bad escape '\\{}'", e);
                return false;
        }
        i += 2;
    }
    err = "unterminated quoted string";
    return false;
}

// 空白分词；引号内的空白不切分（path="a b" 是一个 token）。
bool tokenize(const std::string& line, std::vector<std::string>& out, std::string& err) {
    std::size_t i = 0;
    while (i < line.size()) {
        while (i < line.size() && (line[i] == ' ' || line[i] == '\t')) ++i;
        if (i >= line.size()) break;
        std::string tok;
        while (i < line.size() && line[i] != ' ' && line[i] != '\t') {
            if (line[i] == '"') {
                if (!parse_quoted(line, i, tok, err)) return false;
            } else {
                tok.push_back(line[i++]);
            }
        }
        out.push_back(std::move(tok));
    }
    return true;
}

bool field_value(const std::string& tok, std::string_view key, std::string& out) {
    const std::string prefix = std::string(key) + "=";
    if (!tok.starts_with(prefix)) return false;
    out = tok.substr(prefix.size());
    return true;
}

bool relative_path_ok(const std::string& p, bool allow_parent) {
    if (p.empty()) return false;
    const fs::path path(p);
    if (path.is_absolute()) return false;
    for (const auto& part : path) {
        if (part == "..") {
            if (!allow_parent) return false;
        } else if (part == "." || part.empty()) {
            return false;
        }
    }
    return true;
}

std::string json_quote(const std::string& s) {
    std::string out = "\"";
    for (const char ch : s) {
        const unsigned char c = static_cast<unsigned char>(ch);
        switch (c) {
            case '"': out += "\\\""; break;
            case '\\': out += "\\\\"; break;
            case '\n': out += "\\n"; break;
            case '\t': out += "\\t"; break;
            case '\r': out += "\\r"; break;
            default:
                if (c < 0x20) out += pa_format("\\u{:04x}", c);
                else out.push_back(ch);
        }
    }
    out += '"';
    return out;
}

// ── 源码树哈希 ──────────────────────────────────────────────────

bool collect_files(const fs::path& dir, const std::string& prefix, std::vector<std::string>& rels,
                   std::string& err) {
    std::error_code ec;
    fs::directory_iterator it(dir, ec);
    if (ec) {
        err = pa_format("cannot read directory '{}': {}", dir.string(), ec.message());
        return false;
    }
    std::vector<fs::directory_entry> entries(it, fs::directory_iterator());
    std::sort(entries.begin(), entries.end(), [](const fs::directory_entry& a,
                                                  const fs::directory_entry& b) {
        return a.path().filename().string() < b.path().filename().string();
    });
    for (const auto& e : entries) {
        const std::string name = e.path().filename().string();
        // VCS 元数据不是源码：它随每次 commit/checkout 变化，进树哈希只会制造噪声。
        if (name == ".git") continue;
        const fs::file_status status = e.symlink_status(ec);
        if (ec) {
            err = pa_format("cannot stat '{}': {}", e.path().string(), ec.message());
            return false;
        }
        const std::string rel = prefix.empty() ? name : prefix + "/" + name;
        if (fs::is_symlink(status)) {
            err = pa_format(
                "symlink '{}' is not supported by the P0 tree hash (use regular files; the P1 "
                "store will dereference and record link targets)",
                e.path().string());
            return false;
        }
        if (fs::is_directory(status)) {
            if (!collect_files(e.path(), rel, rels, err)) return false;
        } else if (fs::is_regular_file(status)) {
            rels.push_back(rel);
        } else {
            err = pa_format("'{}' is not a regular file or directory; the P0 tree hash only "
                              "covers regular files",
                              e.path().string());
            return false;
        }
    }
    return true;
}

}  // namespace lock_util
}  // namespace pyadamas
