// driver/lock_util.h —— pyadamas.lock 的文本/树哈希小工具（0.737 从 lock.cpp 拆出）
//
// 内部头：只给 driver/lock.cpp 与 lock_util.cpp 用。放这里是为了让 lock.cpp
// 只留「解析/渲染/校验」主体，改这些纯文本工具只重编 1 个 TU。
#pragma once

#include <cstddef>
#include <filesystem>
#include <string>
#include <string_view>
#include <vector>

namespace pyadamas {
namespace lock_util {

bool is_hex64(const std::string& s);
std::string canonical_dir(const std::string& p);
std::string generic_rel(const std::string& from_dir, const std::string& target);
std::string quote(const std::string& s);
bool parse_quoted(const std::string& line, std::size_t& i, std::string& out, std::string& err);
bool tokenize(const std::string& line, std::vector<std::string>& out, std::string& err);
bool field_value(const std::string& tok, std::string_view key, std::string& out);
bool relative_path_ok(const std::string& p, bool allow_parent);
std::string json_quote(const std::string& s);
bool collect_files(const std::filesystem::path& dir, const std::string& prefix,
                   std::vector<std::string>& rels, std::string& err);

}  // namespace lock_util
}  // namespace pyadamas
