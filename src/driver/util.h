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
//
// 机读错误码（P1-C3）：按错误族分配，填在 err()/report() 的 code 参数上；
// 空串 = 尚未分配（消息文本与默认输出完全不受影响，code 只进 JSON 模式）。
//   E1xxx 词法 / 语法         E1001 词法错误   E1002 语法错误
//   E2xxx 类型检查            E2001 名字/成员不存在（未定义名字、对象/类/模块无此属性）
//                             E2002 类型不匹配（标注不符、赋值不符、实参类型不符、不可排序/迭代/下标）
//                             E2003 调用参数个数/形状不符
//                             E2004 不可赋值的目标（方法名、表达式、只读成员）
//   E3xxx 降级 / 不支持       E3001 code generator 暂不支持（lowering unsupported）
//   E4xxx 契约 / 导入         E4001 导入解析失败（找不到/无法解析模块、模块名冲突）
//                             E4002 静态契约（导出面类型不完整）
// 细分码只增不改：已有码的语义保持稳定，新错误族往后追加。
void set_json_diagnostics(bool on);
bool json_diagnostics();

void report(const std::string& path, const std::string& source, int line, int col,
            std::string_view msg, std::string_view code = {});
// 无源码片段的诊断行：默认输出与调用点原来的
// `fprintf(stderr, "%s:%d:%d: error: ...")` 逐字节相同（check 的依赖加载路径用）。
void report_no_snippet(const std::string& path, int line, int col, std::string_view msg,
                       std::string_view code = {});

// P1-4：并行构建（PYADAMAS_JOBS>1）的诊断缓冲。worker 线程先
// diag_capture_begin(&buf)，此后本线程的 report()/diag_write() 输出都追加到
// buf，diag_capture_end() 后恢复。主线程 join 后按模块顺序 diag_write(buf)。
// 未开启捕获时 diag_write 直接 fwrite(stderr)，默认路径逐字节不变。
void diag_capture_begin(std::string* out);
void diag_capture_end();
void diag_write(std::string_view text);
std::string shell_quote(const std::string& s);
std::expected<std::string, std::string> make_temp(const char* suffix);

// 运行期定位 stdlib 目录（环境变量 → 编译期路径 → 可执行文件旁边）。
const std::string& stdlib_dir();

}  // namespace pyadamas
