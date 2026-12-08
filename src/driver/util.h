// driver/util.h —— 命令行/构建共用的文件与诊断辅助
#pragma once

#include <expected>
#include <string>
#include <string_view>

namespace pyadamas {

std::expected<std::string, std::string> read_file(const std::string& path);

// 诊断输出（P1-3）。默认格式不变：`path:line:col: error: msg` + 源码片段。
// --json-diagnostics 打开后，每条诊断改为向 stderr 输出一行固定顺序的 JSON：
//   {"file":"...","line":N,"col":N,"severity":"error","code":"...","message":"..."}
// 关闭（默认）时与旧输出逐字节一致（tests/diag_json.sh 有 golden 断言）。
void set_json_diagnostics(bool on);
bool json_diagnostics();

void report(const std::string& path, const std::string& source, int line, int col,
            std::string_view msg, std::string_view code = {});
// 无源码片段的诊断行：默认输出与调用点原来的
// `fprintf(stderr, "%s:%d:%d: error: ...")` 逐字节相同（check 的依赖加载路径用）。
void report_no_snippet(const std::string& path, int line, int col, std::string_view msg,
                       std::string_view code = {});
std::string shell_quote(const std::string& s);
std::expected<std::string, std::string> make_temp(const char* suffix);

// 运行期定位 stdlib 目录（环境变量 → 编译期路径 → 可执行文件旁边）。
const std::string& stdlib_dir();

}  // namespace pyadamas
