// driver/util.h —— 命令行/构建共用的文件与诊断辅助
#pragma once

#include <expected>
#include <string>
#include <string_view>

namespace pyadamas {

std::expected<std::string, std::string> read_file(const std::string& path);

// 是否是常规文件（实现见 util.cpp，走 std::filesystem）。R52：让只需要这一个
// 判断的 TU（如 driver/check.cpp）不必自己 include <filesystem> —— 后者在
// libstdc++ 15 会带进 iomanip/sstream 整条模板链，隔离单编 +1.3 s。
bool is_regular_file(const std::string& path);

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
//   E4xxx 工程 / 接口 / 驱动  E4001 导入解析失败（找不到/无法解析模块、模块名冲突、签名目录误用）
//                             E4002 静态契约（导出面类型不完整）
//                             E4003 命令行/用法错误（未知选项、模式/选项组合、目标 ABI、已删除开关）
//                             E4004 清单/锁/缓存（pyadamas.toml、pyadamas.lock、模块映射、
//                                                   模块接口产物；含这些文件的读写失败）
//                             E4005 构建/链接/IO/环境（as/cc/ld 失败、输出文件写失败、
//                                                   临时文件、缺运行期对象）
//                             E4006 C 声明文件解析失败（.cpya / C 头文件子集）
//   E5xxx 内部错误            E5001 内部错误（编译器自检失败、接口编解码不一致、未捕获异常）
// 细分码只增不改：已有码的语义保持稳定，新错误族往后追加。
void set_json_diagnostics(bool on);
bool json_diagnostics();

void report(const std::string& path, const std::string& source, int line, int col,
            std::string_view msg, std::string_view code = {});
// 无源码片段的诊断行：默认输出与调用点原来的
// `fprintf(stderr, "%s:%d:%d: error: ...")` 逐字节相同（check 的依赖加载路径用）。
void report_no_snippet(const std::string& path, int line, int col, std::string_view msg,
                       std::string_view code = {});

// P2-5：无源位置的诊断（CLI/参数、清单/锁、构建/链接、内部错误）。
// 默认模式与原先的 fprintf 输出逐字节相同；--json-diagnostics 下改为一行
// JSON，file 为空串、line/col 为 0（表示「没有源码位置」）。
//   report_error          : 默认在 msg 前加 "error: "（旧 fprintf(stderr, "error: ...")）
//   report_file_error     : 默认为 <path>: error: <msg>（旧 fprintf(stderr, "%s: error: ...")）
//   report_internal_error : 默认 <path>: internal error: <msg>（code 固定 E5001）
// msg 不含结尾换行（多行消息的内部换行原样保留，函数只补最后一个换行）。
void report_error(std::string_view msg, std::string_view code = {});
void report_file_error(const std::string& path, std::string_view msg,
                       std::string_view code = {});
void report_internal_error(const std::string& path, std::string_view msg);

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
