# 诊断码表与 --json-diagnostics 契约

本文是**机读诊断**的唯一入口：码怎么分族、JSON 契约是什么、加新码要动哪几处。
实现在 [src/driver/util.h](../src/driver/util.h)（发射器与短表）、[src/driver/util.cpp](../src/driver/util.cpp)，
验收锚点在 [tests/diag_json.sh](../tests/diag_json.sh)。

## 1. 一句话

诊断码（code）是**稳定的机读标识**：它只出现在 `--json-diagnostics` 的 JSON 里，
**默认 stderr 文本逐字节不变**。码的存在与否不影响消息文本、退出码与默认输出。

## 2. `--json-diagnostics` 契约

打开后（任意模式、全局选项），stderr 上**每条诊断**输出一行固定顺序的 JSON：

```json
{"file":"tests/run/x.py","line":3,"col":7,"severity":"error","code":"E2001","message":"undefined name 'foo'"}
```

| 字段 | 约定 |
|---|---|
| `file` | 诊断所属文件；**无源位置**的诊断（CLI/参数、清单/锁、IO、内部错误）为空串 `""` |
| `line` / `col` | 1-based 行列，与默认文本同口径；无源位置时为 `0` |
| `severity` | 目前恒为 `"error"`（warning/note 不是诊断，见 §6） |
| `code` | 码表里的稳定字符串；**不再允许空串**（新增发射点必须归族） |
| `message` | 诊断正文，**不含** `error: ` 前缀、不含源码片段；多行消息按 JSON 转义保留换行 |

其余保证：

- **字段顺序固定**为 `file,line,col,severity,code,message`（pya-lsp / CI 的跨仓库契约，
  见 [arch/00-overview.md](arch/00-overview.md) P1-3）；
- JSON 模式**不输出**计数摘要（`N errors`）、源码片段、unsupported-note、清单 note；
- 退出码与默认模式完全相同（CLI 用法错误 `2`，编译/检查错误 `1`）；
- 默认模式（不加该 flag）与 P1 基线逐字节一致，`tests/diag_json.sh` 有 golden 断言。

## 3. 码表

按错误族分段；**细分码只增不改**：已有码的语义保持稳定，新错误族往后追加。

### E1xxx 前端

| 码 | 含义 | 典型消息 |
|---|---|---|
| `E1001` | 词法错误 | `invalid character '$'` |
| `E1002` | 语法错误 | `expected ')', found 'newline'` |

### E2xxx 类型检查（P1-C3 已覆盖 276 处调用点）

| 码 | 含义 | 典型消息 |
|---|---|---|
| `E2001` | 名字/成员不存在 | `undefined name 'x'`、`class 'Random' has no attribute 'x'` |
| `E2002` | 类型不匹配 | `annotated as 'int' but assigned 'str'`、`unsupported operand type(s)` |
| `E2003` | 调用参数个数/形状不符 | `json.dumps() expects 1 argument, got 2` |
| `E2004` | 不可赋值的目标 | `cannot assign to this expression` |

### E3xxx 降级 / 不支持

| 码 | 含义 | 典型消息 |
|---|---|---|
| `E3001` | code generator 暂不支持（lowering unsupported） | `Ellipsis is not supported by the code generator` |

### E4xxx 工程 / 接口 / 驱动

| 码 | 含义 | 典型消息 |
|---|---|---|
| `E4001` | 导入解析失败（找不到/无法解析模块、模块名冲突、`.cpya`/签名目录误用、循环导入） | `cannot find module 'x'`、`circular import: a -> b -> a` |
| `E4002` | 静态契约（导出面类型不完整） | `PYADAMAS_STRICT_CONTRACT` 下的导出面诊断 |
| `E4003` | 命令行/用法错误（未知选项、模式/选项组合、目标 ABI、已删除开关） | `unknown option '--rebild'`、`invalid optimization level '9'` |
| `E4004` | 清单/锁/缓存（`pyadamas.toml`、`pyadamas.lock`、模块映射、模块接口产物的内容或读写错误） | `unterminated table header`、`duplicate 'lock' line` |
| `E4005` | 构建/链接/IO/环境（`as`/`cc`/`ld` 失败、输出文件写失败、临时文件、缺运行期对象） | `link failed`、`cannot write 'out'` |
| `E4006` | C 声明文件解析失败（`.cpya` / C 头文件子集） | `cannot find C declaration file 'x'` |

### E5xxx 内部错误

| 码 | 含义 | 典型消息 |
|---|---|---|
| `E5001` | 内部错误（编译器自检失败、接口编解码不一致、未捕获异常） | `internal error: ...`、`module table: ...`、`cross-module slot conflict` |

## 4. 如何加新码

1. **登记**：在 [src/driver/util.h](../src/driver/util.h) 顶部的短表里加一行（范围/含义）。
   没有登记表的码不允许出现在 `src/` 里。
2. **填在发射点**（消息文本一个字都不改，code 只进 JSON）：
   - 有源码位置：`report(path, source, line, col, msg, "E4004")` 或 `report_no_snippet(...)`；
   - 无源码位置（CLI/清单/IO/内部错误）：`report_error(msg, code)`、
     `report_file_error(path, msg, code)`、`report_internal_error(path, msg)`（固定 `E5001`）；
   - typecheck/lower 侧：填 `Diag::code` / `LowerError::code`，由 driver 的 `report()` 透传。
3. **保持默认输出不变**：新码不得改变默认模式的任何字节；`code` 为空串只在历史遗留点允许。
4. **加断言**：在 [tests/diag_json.sh](../tests/diag_json.sh) 补默认 golden + JSON 的 `code`/字段断言。
5. **更新本文**。

## 5. 覆盖现状（P2-5 收口）

口径：`src/driver/**`、`src/main.cpp`、`src/cimport/**` 里所有**向 stderr 报告 error** 的发射点
（`report()`/`report_no_snippet()` 调用点 + 无位置的 `report_error()`/`report_file_error()`/
`report_internal_error()` 调用点）。P2-5 之后这些发射点全部带非空 code；
新增的 `E4003`/`E4004`/`E4005`/`E4006`/`E5001` 覆盖此前无码的 CLI、清单/锁、
构建/链接/IO 与内部错误路径。

P2-5 收口时（2026-12-09）实测：范围内 **78 个**错误发射调用点，按码分布为
`E4001` 9、`E4002` 3、`E4003` 13、`E4004` 20、`E4005` 14、`E4006` 2、`E5001` 8、
透传 `Diag`/`LowerError` 的 `code` 9；**没有空 code 的 error 发射点**。
唯一的例外是 §6 的 `native_sigs.h` 文本路径（它不经过发射器）。

## 6. 边界 / 已知缺口

- **`cimport/native_sigs.h` 的 `fatal()`** 仍直接输出 `error: <file>:<line>: <msg>` 文本：
  该头被 typecheck/lower 层包含，分层规则不允许它反向依赖 `driver/util.h`；默认文本不变，
  但 JSON 模式下这条路径（`stdlib/sigs/*.pysig` 解析失败，正常安装不会触发）不是 JSON。
- **warning / note 不是诊断**：`cdecl: warning: ...`、`note: ...`、`-v` 与 `PYADAMAS_TIMING`
  调试输出没有 code，也不受 JSON 契约约束；JSON 模式下计数摘要、unsupported-note、清单 note
  不输出，但显式调试通道（`-v`/timing）仍会打印（它们是调试输出，不是诊断）。
- **多行诊断**：`.lock` 过期/diff 这类多行文本会整体放进 JSON 的 `message`（换行转义），
  不拆成多条诊断对象。
- **越界未补**：`src/typecheck/stmt_import.cpp` 里 `cimport` 加载失败走 `err(...)`（无 code，
  应为 `E4006`），属 typecheck 层，本轮未改。

## 7. 相关

- 发射器与短表：[src/driver/util.h](../src/driver/util.h)、[src/driver/util.cpp](../src/driver/util.cpp)
- 验收脚本：[tests/diag_json.sh](../tests/diag_json.sh)
- 架构背景：[arch/00-overview.md](arch/00-overview.md)（P1-3 诊断 JSON）
