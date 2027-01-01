# 13 driver/shared（第二轮）

## 覆盖范围

- 审计日期：2027-01-01；基线 `HEAD=8aecaa18`，工作树中 `src/driver`、`src/shared`、`src/README.md` 无未提交改动（`git status` 为空）。
- 对照起点 `5d4bc06f`，本分区实际发生改动的文件为：
  - `src/driver/cli.py`、新增 `src/driver/cli_link.py`、`src/driver/compiler.py`、`src/driver/pkg_io.py`、`src/driver/win.py`；
  - `src/shared/runtime_abi.py`、`src/shared/type_rules.py`。
- 未改动：`base.py`、`diagnostics.py`、`irfast.py`、`lto.py`、`mod.py`、`native.py`、`pkg.py`、`pkg_store.py`、`tail.py`、`compare.py`、`facts.py`、`number.py`、`operands.py`、`runtime_layout.py`、`src/README.md`。第一轮对这些文件的结论主要按现行行号做了定点复核；本轮未再次逐行通读全部约 1 万行 shard。
- 跨文件只读取证：`src/backend/abi.py`（Win64 工具链默认值）、`src/frontend/parser.py`、`src/frontend/lexer.py`、`src/lower/intbytes.py`（仅核对 ABI 调用方）、`runtime/rt_api_*.h`、`runtime/rt_gc.c`、`runtime/win_min/rt_win_min.c`、`tools/selfhost_manifest.py`、`tools/check_win64_target.sh`、`tools/win_fastcc.py`、`docs/reference/targets.md`、`docs/reference/compatibility.md`。
- 运行的轻量脚本（仅使用本机 CPython 3.13.16；未运行 gate/构建/`--merge`/编译器/测试套件）：
  - `scripts/13-driver-shared/verify_win_quoting.py`：从 `win.py`/`cli.py` 用 AST 提取真实函数，使用 Windows `CommandLineToArgvW` 解析输出；另验证 `cli_tool_q` 对“可执行文件 + `-c`”的整体引用，以及 `cmd.exe` 的 `%VAR%` 展开。
  - `scripts/13-driver-shared/verify_number_scan.py`：加载 `shared/number.py`，用最小 cursor 驱动 `number_scan`，并以 CPython 3.13.16/3.14.11 的 `compile()` 作为语法 oracle。
- 新文件 `cli_link.py` 已登记在 `tools/selfhost_manifest.py:226`（`pc_cli_link.py`），不会因拼接清单遗漏。

## 第一轮发现复核

第一轮无 P0/P1；共 4 条 P2。

| 编号 | 第一轮级别 | 标题 | 第二轮状态 | 现行证据（file:line） | 验证方式 | 备注 |
|---|---|---|---|---|---|---|
| 13-1 | P2 | Windows 子进程参数未处理尾随/引号前反斜杠及 `%VAR%` | **部分修复** | CRT 转义已重写：`src/driver/win.py:111-140`；通用分派 `src/driver/cli.py:24-27`；`run` 参数 `src/driver/cli.py:492-494`；Windows 目标链接 `src/driver/win.py:200-240` | 脚本实测（静态提取 + `CommandLineToArgvW`） | 反斜杠/引号规则正确，`C:\dir\`、`C:\dir\"q"`、空格路径均能按 `argv[1:]` 还原。**残留**：`%VAR%` 仍经 `cmd /c` 展开；脚本中 `cmd /c echo %PYADAMAS_AUDIT_VAR%` 实测输出 `EXPANDED`。另发现修复的边界遗漏，见“新发现 N1”。 |
| 13-2 | P2 | `pyadamas deps --json` 固定单模块占位、`interface_hash=null` | **仍存在（性质更接近已声明的版本/目标元数据）** | `src/driver/cli.py:696-721`：`order=["__main__"]`、`deps=[]`、`version="0"`、`interface_hash=null`；命令解析 `724-760`；分发 `844-845` | 静态；未运行 `deps`（无需构建，但其依赖 `pkg_prepare_auto`，本轮按约束未执行编译器入口） | 输出仍不反映真实 import 图；`src/driver/cli.py:8` 与 `116` 的帮助已明确该命令是“deterministic version/target JSON”，不是完整依赖图。`module_format=21`、`module_abi=2`（`:707`）说明 schema 版本在演进，但 `order/modules[].deps/interface_hash` 仍为空/`null`。建议要么补真实图，要么把未实现字段改为明确的 `"unavailable"` 状态并在文档中列出；仅凭帮助文案，外部工具若消费这些字段仍可能误判。置信度：高（代码事实）；是否为有意裁剪：中高（帮助文本支持该判断）。 |
| 13-3 | P2 | 十六进制浮点字面量 `0x1.8p2` 不支持、错误靠后 | **已变化（首轮兼容性定性被实测推翻；仅剩诊断措辞问题）** | 扫描仍只处理十六进制整数：`src/shared/number.py:15-54`；非十进制分支提前生成 `INT`：`src/frontend/parser.py:521-549` | 脚本实测 CPython 3.13.16 与 3.14.11 | 两个 CPython 版本对 `0x1.8p2`、`0x1.0p2`、`0x1.8`、`0x1P+2` 均报 `SyntaxError`（如 `invalid decimal literal` / `invalid hexadecimal literal`）。**Python 语法本身没有十六进制浮点字面量**；`float.fromhex()` 是字符串/数值转换 API，不是字面量语法。因此“合法 CPython 输入被拒”的 P2 兼容性结论不成立。PyAdamas 仍可能把错误报在后续 token 而非小数点处（静态推演），但同样是非零退出的语法拒绝，无静默错误；建议降为 P3 诊断改进，而非功能缺口。脚本同时确认前导零、下划线等边界与 CPython 一致。 |
| 13-4 | P2（低置信） | 模块缓存编译器戳记只有大小/秒级 mtime/版本，缺少二进制内容哈希 | **仍存在（低置信）** | `src/driver/mod.py:174-182`：`"boxed-optionals:"+size+":"+mtime+":"+cli_compiler_version()`；版本来自 CHANGELOG 顶部：`src/driver/cli.py:150-165`；缓存键组装 `mod.py:447-480` 未在本轮改动 | 静态；未构造同尺寸/同秒或固定时间戳构建 | 常规开发中源文件 FNV、依赖清单、目标与编译选项等分量通常足以失效；极端可复现构建/同尺寸同秒重建仍依赖 mtime。新增的 `ld.lld` 派生计划缓存也只以编译器路径和 runtime 路径为键（见“低风险观察”）。实际碰撞未复现，维持低置信。 |

### 第一轮备注线索复核

1. **模块依赖校验/并发发布**：`cli_mod_deps_valid`、`cli_mod_digest_valid`、`cli_mod_probe`、原子 `os.replace`、独占生成目录与锁逻辑未在 `5d4bc06f..HEAD` 改动；结论维持。`cli_tmp_dir` 改为独占 `mkdir` + 0700 权限和递增后缀（`cli.py:190-213`），`cli_tmp_clean` 改为删除目录内全部条目（`cli.py:214-226`），第一轮“固定文件名之外的中间产物可能残留”已改善；但清理仍只对文件调用 `os.remove`，若临时目录内出现**子目录**会抛 `IsADirectoryError`（当前正常链接流程不创建子目录，故仅为潜在健壮性问题）。
2. **Windows 大小写模块名**：`mod.py` 路径规范化/逻辑名冲突检查未变，`Foo`/`foo` 指向同一物理文件时仍可能形成两套模块缓存/初始化符号；与 CPython 大小写不敏感文件系统上的模糊行为近似，是否为缺陷仍取决于产品语义，未升级。
3. **legacy 超大整数 `ival=0` 线索**：`src/frontend/lexer.py` 未在本分区 diff 中变化；`compiler.py:948-952` 仅在 legacy 入口新增 `pa_rc_stats_init`、`pa_disable_unknown_index`、`pa_static_strs_init` 调用。现代路径仍走 `parser.py` 的 `INTBIG` 文本保留。legacy 后端是否消费文本而非溢出的 `ival` 仍未完整追踪，无法确认是否存在静默截断。
4. **数字规则**：本轮脚本复测 `00`、`00_1`、`0_00`、`0x_1`、`1_`、`_1`、`1__2` 与 CPython 接受/拒绝方向一致；错误消息文本不完全相同（如 `0x1p2`），不影响退出码。负数最小值的一元负号路径仍未在本分区完整追踪。
5. **ABI/布局**：本轮改动的原型与 C 头文件逐一匹配：
   - `pa_int_to_bytes(int64_t v, int64_t n, int64_t little, int64_t signed_flag)` 为返回指针的 4 个整数参数，对应 `runtime_abi.py` 的 `piiii`（`runtime/rt_api_values.h:334`）。
   - `pa_int_from_bytes_signed(PyAdamasStr*, int64_t little, int64_t signed_flag)` 对应 `ipii`（`rt_api_values.h:336`）。
   - `pa_class_eq_any(void*, void*) -> int64_t` 对应 `ipp`（`rt_api_values.h:212`）。
   - `pa_path_write_text(PyAdamasPath*, PyAdamasStr*, PyAdamasStr* encoding, PyAdamasStr* errors)` 对应 `ipppp`（`runtime/rt_api_stdlib.h:153`）。
   - 新增 legacy main 调用的 `pa_rc_stats_init`/`pa_disable_unknown_index` 在 `runtime/rt_gc.c:421,446` 定义，Win64 最小 runtime 有空桩（`runtime/win_min/rt_win_min.c:143,147`）；`pa_static_strs_init` 定义于 `bootstrap/runtime_selfhost_core_str_finish.c:255` 和 Win64 桩 `rt_win_min.c:110`。未逐行核对其余约百条原型。
6. **包管理安全**：路径遍历、符号链接、环检测、提交/树哈希固定等核心逻辑未变。新增的 URL/ref 校验是正向加固（见下）。残留：
   - `pkg_url_safe`（`pkg_io.py:208-219`）拒绝引号、CR/LF、控制字符和 DEL，但**允许 `%`**；Windows 下经 `os.system`/`cmd` 执行时，含多组百分号编码的 URL（例如 `%20...%20`）可能被 `%VAR%` 展开改写。POSIX 单引号不展开 `%`。
   - `pkg_git_ref_safe`（`pkg_io.py:252-266`）拒绝首字符 `-`、空白/DEL、引号、反斜杠、`$`、反引号、`;`、`&`、`|`；`rev-parse` 还加了 `--end-of-options`，`checkout` 前用 `pkg_valid_commit` 校验完整哈希（`pkg_io.py:280-296`）。这些降低了 git 参数注入面。
   - `file://` 带 `localhost` 主机名的 Windows 路径转换旧边界仍未处理（第一轮备注 6）。
7. **LTO**：保守内联前提和 `lto_cleanup_tmp` 未变；异常/`sys.exit` 崩溃路径仍可能不清理临时目录。新增的 `cli_link.py` 直接 `ld.lld` 计划派生只在 SysV、非 ASan、默认编译器且 `PYADAMAS_CC_FLAGS` 为空时启用；解析失败会回退普通 `cc` 链接（`cli.py:313-353`）。
8. **退出码/清理**：CLI 缺值、未知选项、错误优化级别、文件读失败和语法错误码未变。`cli_cmd_build`/`run`/asm/check 的正常返回路径均调用 `cli_tmp_clean`（如 `cli.py:483-487,556,617,668`）；异常路径仍无 `finally`。

## 第二轮新发现

### [P2] Windows/交叉汇编器在 `PYADAMAS_WIN64_AS` 为空且编译器为绝对路径时，`-c` 被包进可执行文件引号，导致汇编命令失败

- **位置**：
  - `src/driver/cli.py:47-51`（`cli_tool_q`）；
  - `src/driver/win.py:175-181`（Win64 汇编调用）；
  - `src/driver/base.py:512-527`（`assembler()` 可能返回 `compiler() + " -c"`）；
  - Win64 目标默认值：`src/backend/abi.py:110-120`，其中 `as_env="PYADAMAS_WIN64_AS"`、`as_default=""`、`cc_env="PYADAMAS_CROSS_CC"`、`cc_default_win="gcc"`；
  - Win64 的 `build.tools.flags()` 不读取 `PYADAMAS_CC_FLAGS`（`base.py:505-510` 仅 SysV 分支赋值），因此 `assembler()` 在未设置 `PYADAMAS_WIN64_AS` 时走最后的 `compiler() + " -c"`。
- **类别**：工具链 / 跨平台参数引用 / 构建失败。
- **证据**：

  ```python
  # cli.py:47
  def cli_tool_q(name: str) -> str:
      # Quote explicit tool paths with separators; leave "gcc -c" style commands intact.
      if name.find("\\") >= 0 or name.find("/") >= 0:
          return cli_shq(name)
      return name
  ```

  当 `assembler()` 为 `C:\cross\bin\gcc.exe -c` 或 `/opt/cross/bin/gcc -c` 时，`cli_tool_q` 因路径分隔符存在而对**整个字符串**加引号，生成：

  ```text
  "C:\cross\bin\gcc.exe -c" -o out.o in.s
  ```

  脚本 `verify_win_quoting.py` 用 `CommandLineToArgvW` 解析该命令的第一个 argv，得到的是完整字符串 `C:\cross\bin\gcc.exe -c`，而不是可执行路径 `C:\cross\bin\gcc.exe` 加参数 `-c`。POSIX 下 `cli_shq` 对含 `/` 的工具名使用单引号，问题同构：`'/opt/cross/bin/gcc -c'` 会被 shell 当作一个可执行文件名。

  该路径在旧代码中也不正确（旧代码完全不引用含空格的路径），但**无空格的绝对路径 + 尾随 ` -c` 在修改前可以工作**；新引用逻辑把原本能按空格分词的命令变成单个带参数的可执行路径，因此是本轮引用修复引入的边界回归。`cli_target_link`（`win.py:233`）调用的是不含参数的 `compiler()`，不受此问题影响。
- **触发场景**：
  - 非默认 Win64 交叉构建只设置 `PYADAMAS_CROSS_CC=/abs/path/x86_64-w64-mingw32-gcc`，且未设置 `PYADAMAS_WIN64_AS`（或该变量为空）；
  - 或用户设置 `PYADAMAS_WIN64_AS=/abs/path/as.exe` 但把 `-c` 等参数一并写进变量值（`as` 本身不需要 `-c`，属于边缘配置）。
  - 文档 `docs/reference/targets.md:63-72` 给出了 `PYADAMAS_CROSS_CC` 示例并列出 `PYADAMAS_WIN64_AS`，但没有明确要求交叉构建必须设置 AS。
- **影响**：汇编阶段找不到名为 `...gcc -c` 的可执行文件，构建以非零退出结束；不会产生错误对象或静默错误结果。现有官方脚本通常显式注入裸名汇编器（`tools/check_win64_target.sh:8` 默认为 `x86_64-w64-mingw32-as`；`tools/win_fastcc.py:383` 设置 `PYADAMAS_WIN64_AS="as"`），且常见默认 `gcc` 不含路径分隔符，因此实际触发面较窄。Win64 完整运行时当前也处于退役/需手动构建状态（见第一轮及 `docs/audit/22-round2-residuals.md`），故置信度为**中低**：命令拼接和 shell/CRT 解析为静态+脚本证实，但未使用真实交叉编译器执行构建（本轮禁止构建）。
- **修复建议**：让工具引用只作用于可执行文件前缀，而不是整个 `assembler()` 命令。可将 `assembler()` 拆成 `as_exe` 与固定参数（Win64 空 AS 时的 `-c` 应作为独立 argv 拼接），或在 `cli_tool_q` 中仅引用首个 token；同时为“绝对路径 CC + 未设 AS”的 Win64 交叉构建补一个不依赖真实编译器的命令字符串断言。
- **置信度**：中低（代码路径、默认值和 argv 解析明确；真实 gcc/cmd 执行未做，且官方脚本多规避该组合）。

### 其他新代码观察（未达到单独 P2 定级阈值）

1. **派生 `ld.lld` 计划缓存的键较粗，且直接链接失败不回退 cc**：`src/driver/cli_link.py:167-185` 的键仅包含 `compiler` 与 `rt` 路径（`"v2" + \x1f + compiler + \x1f + rt`），未包含编译器版本/构建时间、`PYADAMAS_CC_FLAGS`（但启用条件已要求其为空）、`PATH` 内容或 `PYADAMAS_LD` 之外的链接环境。系统 GCC 原地升级、默认库目录或链接规范变化时，`~/.cache/pyadamas/lld-plan-*` 可能保留旧响应文件。正常情况下这更可能表现为链接器明确报错（旧绝对路径不存在），而非静默错链；`cli_link.py:125-129` 的严格结构校验也会在 `cc -###` 布局不符时返回 0 并回退普通 cc 链接。另注意：计划**生成阶段**失败会回退，但 `cli.py:339-344` 直接执行 `ld.lld` 失败时立即 `return 1`，不会再尝试 cc；这是有意的 fail-fast 还是应增加一次回退，需产品确认。低置信，未实际复现。
2. **`cli_tmp_clean` 不递归处理子目录**：`src/driver/cli.py:214-226` 对每个条目调用文件删除函数；若链接器/工具在临时目录留下子目录，`os.remove` 会失败并中断后续清理。当前驱动的中间产物均为文件，故仅为健壮性缺口。
3. **Windows 包 URL 的 `%` 展开**：新增 `pkg_url_safe` 允许 `%`（`src/driver/pkg_io.py:208-219`）。这是第一轮 P2#1 在包管理路径上的具体残留；`pkg_git_clone` 等仍经 `os.system`/`cmd` 执行（`pkg_io.py:267-276`）。含成对 `%` 的 URL 编码可能在 Windows 上被环境变量展开；POSIX 不受影响。是否需要对 Windows `cmd` 层的 `%` 做转义或改用 `CreateProcessW`/参数数组，属于第一轮已记录的架构级修复。

## 仍存疑 / 无法验证

- 未运行 gate、`--merge`、构建、`pyadamas` 编译、完整测试语料或真实 Win64 交叉链接；N1 的最终失败现象、`%` 对真实 git URL 的改写均未端到端验证。脚本只证明字符串拼接、CRT argv 解析和 `cmd` 变量展开。
- 模块缓存同尺寸/同秒/固定时间戳碰撞、`ld.lld` 计划跨编译器升级的陈旧性，均缺少真实可复现构建；当前结论是“需要极端条件且通常表现为显式失败/重编译”。
- legacy 编译器路径上超大整数是否仍可能使用溢出的 `ival`，需要追踪 `legacy_gen_lit`/常量折叠或构造 legacy 后端用例；本轮只确认现代路径保留 `INTBIG` 文本且 legacy main 新增运行时初始化调用。
- `ty_union_domain` 对 `None | X` 顺序的修复（`src/shared/type_rules.py:181-196`）静态正确，且与大量 `X | None` 可选类型调用点一致；但未运行类型检查/编译测试，无法排除某些依赖旧错误行为的边缘用例。
- 本轮未逐行核对 `runtime_abi.py` 全部原型；仅核对了 diff 中的 4 个函数及其 C 声明/定义。
- Windows 大小写不敏感文件系统上的 `Foo`/`foo` 模块名、包 `file://localhost/` 主机名、工作区外显式 `path` 依赖等属于产品策略或跨分区线索，仍需结合目标语义确认，未作为新缺陷计数。
