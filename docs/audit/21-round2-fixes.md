# 21 第二轮修复抽样复审（Round-2 fixes）

- 复审日期：2026-12-31
- 复审对象：`HEAD = 8aecaa18` 及 7 个修复提交 `9aa509dd`、`e70c6ce8`、`fe838042`、`f0fccb23`、`c5901edb`、`3786cfa9`、`8aecaa18`，并包含工作树 6 个未提交修改（`docs/design/architecture.md`、`docs/development/development.md`、`docs/development/testing.md`、`src/backend/parse.py`、`stdlib/functools.py`、`tools/README.md`）。
- 方式：只读静态复审（`git show` / `git diff` + 逐条在当前磁盘代码定位修复点），辅以宿主 CPython/ntpath 只读小实验。**未运行 gate/`--merge`/`--win64`/任何写 `build/` 的构建，未编译或运行 PyAdamas 产物**。
- 编号说明：`00-summary.md` 写“P1 20 条”，但其 18 个 bullet 中把 `07-lower-controlflow.md` 的两条 P1 合并成了一条；各分区报告实际有 **19 条 P1 标题**（含 `16-stdlib-a.md` 的 F-01/F-02）。本报告按 19 条逐条覆盖（拆分 07 的两条），并覆盖 3 条 P0。

## 覆盖范围

- 逐条核对 3 条 P0 + 19 条 P1 的修复点是否存在、是否只是 commit message 声称。
- 重点细读最近两个提交的核心路径：
  - `8aecaa18`：POSIX `subprocess` 的 `close_fds`/pre-fork argv/execve（`runtime/rt_subprocess_posix.c`）、net rbuf 引用（`runtime/rt_net.c`）、`gpromote` addr-taken（`src/opt/gpromote.py`）、Win64 byref 结构体（`src/backend/win64.py`、`src/backend/data.py`）、跨模块 rich 异常槽位（`src/lower/raises.py`）、`int(str)` 溢出检查与 `int.from_bytes/to_bytes`（`runtime/selfhost/str_numconv_mod.py`、`runtime/selfhost/bytes_mod.py`、`src/lower/intbytes.py`）、动态 JSON float/bool（`runtime/selfhost/json_mod.py`）、`string.Template`（`stdlib/string.py`）。
  - `3786cfa9`：SysV C 回调 trampoline 的混合寄存器/栈参数（`src/backend/data.py`）、O2 浮点比较 scratch 寄存器（`src/backend/emit_alu.py`）、`int.from_bytes/to_bytes` lowering。
- 工作树 6 个未提交文件全部检查了 diff：
  - `src/backend/parse.py:381-390`：缺少 ` = ` 时改为 `fail("missing value ...")`，不再默认 `val=-1`，是更严格的 fail-closed 修复。
  - `stdlib/functools.py:54-108`：`cmp_to_key` 去掉模块级不断增长的 `_cmp_fns` 表，改为 `_Key` 自带 `cmp`；语义保持，未发现回归。
  - 4 篇文档：已用只读命令核对 `tests/run/*.py = 1012`、`REQUIRED+EXTRA = 322`、`select_cases(full=True) = 1022`、CMake 注册的 CTest 项 Linux 8 / Win64 3（`CMakeLists.txt:290-318`），`tools/README.md` 的 `--check-manifest` 也确在 `tools/table_suite.py:562` 存在，计数与选项更新属实。
- 未做：P2 全量复审、实际构建/运行、Win64 目标运行、M>1/ASan 压测。

## P0 / P1 状态表

| 编号 | 标题 | 状态 | 证据（当前文件:行） | 置信度 |
|---|---|---|---|---|
| P0-1 | `enumerate`/`sum` 合法关键字参数被忽略且不求值 | **已修复** | `src/lower/builtin2_a.py:135-169`（`builtin_single_keyword`/`enumerate_effective_args`）、`src/lower/builtin2_a.py:341-356`（`sum_effective_args`）、`src/lower/builtin3.py:7`；`enumerate` 分派同时改为使用 effective args（`src/lower/builtin2.py:759`）；回归 `tests/run/builtin_keyword_start.py` | 高 |
| P0-2 | `gpromote` 不处理循环内 `return`，全局更新丢失 | **已修复** | `src/opt/gpromote.py:230-247`（`gp_loop_escaping_terminator` 拒绝循环体内非 jump/branch 终结符）、调用点 `src/opt/gpromote.py:427`；回归 `tests/run/global_loop_early_return.py` | 高 |
| P0-3 | tar 解压跟随归档内符号链接写出解压目录 | **已修复（残留 TOCTOU 说明）** | `stdlib/tarfile.py:919-948` 每个成员先校验再解压；`stdlib/tarfile.py:1214-1235` 拒绝链接祖先/目标链接/逃逸 linkname；`stdlib/tarfile.py:1244-1245` 延迟 chmod 前检查 `_path_is_link`；回归 `tests/run/tarfile_extract_safety.py`。注意校验与 `open/write` 非原子，见“残余风险” | 高（主向量） |
| P1-01 | 多继承同名字段导致字段偏移错位 | **已修复（fail-closed）** | `src/lower/inherit.py:480-498`：`skipped>0` 且有新字段追加或基类布局不等于前缀时 `unsup("multiple inheritance conflicting field layout: ...")`；回归 `tests/unsupported/mi_duplicate_field_layout.py` | 高 |
| P1-02 | `re.Pattern.findall` 多捕获组返回错误结构/类型 | **部分修复** | 字面量/可追踪模式：`src/lower/natcls.py:779-780`、`src/lower/natcls.py:866-903`（`ng>=2` 走 `pa_re_findall_groups_str`，返回 `list[tuple[str,...]]`），`src/lower/native_a.py:141-173` 修正了 `(?<name>` 计数，回归 `tests/run/pattern_findall_groups.py`。但动态/不可静态追踪模式 `ng=-1` 仍走单字符串 `pa_re_findall`（`src/lower/natcls.py:897-903`），结果仍与 CPython 不一致；`docs/reference/compatibility.md:74` 已明确声明该限制，属已文档化的残余缺口 | 高 |
| P1-03 | dataclass 字段 `compare=False`/`repr=False` 被静默丢弃 | **已修复（fail-closed）** | `src/lower/inherit.py:158-178`（`dc_field_option_error` 对非 default/default_factory 选项 `unsup`）、调用点 `src/lower/inherit.py:207`；前端 `src/frontend/desugar_dataclass.py:168-176,302-303` 也拒绝；回归 `tests/fail/dataclass_field_compare_unsupported.py` | 高 |
| P1-04 | `with` 目标赋值抛异常时 `__exit__` 未注册 | **已修复（fail-closed）** | `src/frontend/atom.py:320-325` 非简单名字目标写入 `__pa_invalid_with_target__`；`src/lower/with_stmt.py:625-628` 在 `gen_with` 入口 `unsup("with as target must be a name")`；回归 `tests/unsupported/with_complex_target.py` | 高 |
| P1-05 | 自定义 `__exit__`/`__aexit__` 收到类型名/消息字符串而非真实异常对象 | **部分修复** | 同步路径仅当 `language_gaps==1` 且参数为无注解/`object`/`Any`/rich 异常类时传真实 class/value：`src/lower/with_stmt.py:395-461`；测试 `tests/run/with_custom_exit_exception.py:1` 依赖 `# pyadamas: lang-gaps`。但 `language_gaps` 默认仅在模块使用 dataclass/traceback 或显式设 `PYADAMAS_LANG_GAPS` 时才开（`src/lower/imports.py:1063-1069`），默认构建仍走旧的字符串/`None` ABI；`async with` 仍固定字符串槽（`src/lower/with_stmt.py:515-545,552-580`）；标注为非 rich 异常类（如 `ValueError`）的 `exc` 形参仍走 `pa_exc_message`（`with_stmt.py:430-443`） | 高（静态） |
| P1-06 | `isinstance(x,T)` 静态折叠跳过 `x` 求值 | **已修复** | `src/lower/builtin2.py:147-149`：返回常量前 `gen_expr(m,f,env, maybe_grp(n,"args:")[0])` | 高 |
| P1-07 | 多个内建方法专用 lower 静默忽略合法关键字 | **已修复（fail-closed）** | `src/lower/call2.py:137-138,152-153`（`dict.get` 关键字直接 `unsup`）、`src/lower/call.py:245-246`（file 方法）、`src/lower/call2.py:245-246` 与 `src/lower/call_gen.py:134-135`（bytes 方法）；不再静默按默认值生成错误语义（但 `dict.get(..., default=)` 等合法写法仍未实现） | 高 |
| P1-08 | 动态 `*args` 后跟位置参数丢尾部元素 | **已修复** | `src/lower/call2.py:843-855` 将未消费尾部 `pa_list_slice` 后 `meth_star_extend` 进 `*args` 列表；回归 `tests/run/call_varargs_tail.py` | 高 |
| P1-09 | `random.randint` 完整 int64 区间宽度回绕为 0 | **已修复** | `runtime/selfhost/random_mod.py:252-264`：`width==0` 走 `_rng_randbelow_full64`（`random_mod.py:146-153`）并按有符号映射；回归 `tests/run/random_full_range.py` | 高 |
| P1-10 | `**dict` 解包调用被类型检查器误报缺参/意外关键字 | **已修复** | `src/typecheck/methods.py:874-885` 解析 `keyword **:` 置 `kw_star=1`；`methods.py:922,936,948,967` 透传；`methods.py:1044` 在 `kw_star!=0` 时跳过必填校验；回归 `tests/run/dict_unpack_call.py` | 高 |
| P1-11 | O2 内联 `list[i] = 堆对象` 跳过增量 GC 写屏障 | **已修复** | `src/backend/o2_idx.py:591-593` 与 `src/backend/o2_idx_tail.py:59-61`：`hk==1/2` 时检查 `pa_gc_incr_mark_fast`，非零跳 `slow` 走 `pa_list_set`（含屏障）；`slow` 路径寄存器状态未被前缀检查破坏 | 高（静态；未做 GC 压测） |
| P1-12 | 子进程 `run()`/`communicate()` 先写 stdin 再排空输出导致死锁 | **已修复** | POSIX `runtime/rt_subprocess_posix.c:212-347` 改为 `poll` 同时监听 stdin `POLLOUT`/stdout/stderr `POLLIN` 并设置非阻塞写，`rt_subprocess_posix.c:635-790` communicate 同样三路 poll；Windows `runtime/rt_subprocess_win.c:455-577` 为 stdin 起写线程同时排空输出，`rt_subprocess_win.c:890-1015` communicate 非阻塞泵+写线程。回归 `tests/run/subprocess_pipe_deadlock.py` | 高（静态） |
| P1-13 | 共享 socket 缓冲在 close 时释放，阻塞协程恢复后 UAF | **已修复** | rbuf 引用计数：`runtime/rt_net.c:351-397`（`refs`，table/caller 双引用，`net_rbuf_del` 只摘表项并 `release`）、等待前释放/唤醒后重新 acquire：`rt_net.c:1237-1241,1284-1288,1349-1351`；send sbuf 也加引用/`dead` 标记：`rt_net.c:528-557,669-679`；错误/返回路径补齐 release（`rt_net.c:259-288,1193,1259-1272,1337-1341`） | 高（静态；未做并发压测） |
| P1-14 | ZIP/TAR 反斜杠路径清洗在 Windows 不完整 | **部分修复** | `stdlib/zipfile.py:60-70`、`stdlib/tarfile.py:1190-1204` 已替换 `\`→`/` 并丢弃 `..` 组件、仅丢弃完全等于 `C:` 的首组件，且拒绝经符号链接祖先/目标写入（`zipfile.py:482-505`、`tarfile.py:1214-1235`）。但 Windows 盘符相对形式（如 `C:evil.txt`、`C:..\evil`）不被同一规则丢弃/拒绝，详见新发现 N-01 | 高 |
| P1-15 | `urlopen` 未校验请求头/方法 CRLF | **已修复（Python 层）** | `stdlib/urllib/request.py:221-226`（`add_header` 校验 key 不得含 `CR/LF/:`、value 不得含 `CR/LF`）、`request.py:284-297`（`urlopen` 对 headers 字典与 method 逐字符校验）；`stdlib/curl_glue.c:74-90` C 层仍未自行校验（仅 Python 入口校验，见残余风险） | 高 |
| P1-16 | `urlretrieve` 使用已删除 `mktemp` 路径 + 普通 `open("wb")` TOCTOU | **已修复** | `stdlib/urllib/request.py:343-354` 改用 `tempfile.mkstemp(prefix="urllib-")` + `os.fdopen(fd,"wb")`；`stdlib/tempfile.py:148-164` mkstemp 走 `O_CREAT|O_EXCL|O_RDWR,0600`（`stdlib/tempfile_glue.c:35-54`），`mktemp` 自身也改为 mkstemp+unlink 实现（`tempfile.py:166-175`） | 高 |
| P1-17 | `fnmatch` 在 Windows 未做 `normcase` | **已修复** | `stdlib/fnmatch.py:111-120` 新增 `_normcase`（`os.name=="nt"` 时 `/`→`\` 并小写），`fnmatch`/`filter` 对双方 normcase，`fnmatchcase` 保持精确；回归 `tests/run/fnmatch_platform_norm.py` | 高 |
| P1-18 | `statistics.mode/multimode` O(n²) | **已修复** | `stdlib/statistics.py:421-440`（mode 单遍历 `dict[int,int]` 计数再按首次出现取最大）、`statistics.py:442-466`（multimode 同样字典计数）；回归 `tests/run/statistics_mode_linear.py` | 高 |
| P1-19 | Win64 完整运行时已退役但构建/gate/CI 仍依赖 `rt_win64_full.a` | **未修复** | `bootstrap/build.py:300` 仍要求 `rt_win64_full.a`；`bootstrap/gate.py:797` 直接对其 `sha`、`gate.py:930` 仍构建目标 `pyadamas_rt_win64`；`bootstrap/parallel.py:150`、`bootstrap/verify_win64.py:49` 仍指向该文件；`CMakeLists.txt:166-175` 只有 `pyadamas_rt_win_min` 并警告 `rt_win64_full.a` 不可用；`.github/workflows/selfhost.yml:253,258` 仍 `--target pyadamas_rt_win64` / `PYADAMAS_WIN64_RT: build/native/rt_win64_full.a`。7 个修复提交均未改这些文件（`git log 9aa509dd..HEAD -- CMakeLists.txt bootstrap/build.py bootstrap/gate.py ...` 为空） | 高 |

**统计（3 P0 + 19 P1 = 22 项）**：已修复 **18**（P0 3 + P1 15）；部分修复 **3**（P1-02、P1-05、P1-14）；未修复 **1**（P1-19）；未核实 **0**（但部分子行为见“仍未核实项”）。若按 `00-summary.md` 宣称的 20 条 P1 口径，需先修正汇总计数（正文无第 20 个 P1 标题）。

## 新发现问题

### [P1] Windows 下 ZIP/TAR 的 `_safe_name` 未处理盘符相对路径（`C:evil` / `C:..\evil`），仍可写出解压目录外
- **位置**：`stdlib/zipfile.py:60-70`（`_safe_name`）、`stdlib/zipfile.py:482-505`（`_extract_member`）；`stdlib/tarfile.py:1190-1204`（`_safe_name`）、`stdlib/tarfile.py:919-948`（`extract`/`extractall` 组合 `base+rel`）
- **类别**：安全 / Windows 路径穿越
- **证据**：两个 `_safe_name` 现在把 `\` 换成 `/`、丢弃 `..`，但盘符判断只匹配“整个组件恰好是两个字符 `C:`”：
  ```python
  raw: list[str] = name.replace("\\", "/").split("/")
  seen: bool = False
  ...
  if len(p) > 0 and p != "." and p != "..":
      if not (not seen and len(p) == 2 and p[1] == ":"):
          parts.append(p)
  ```
  `C:evil.txt`（或 `C:..\evil.txt` → `C:../evil.txt`）不是长度 2 的组件，不会被剥离；`arcname`/`rel` 原样为 `C:evil.txt`。随后 `_osp.join(targetpath, arcname)` / `normpath` 在 Windows 上按 `ntpath` 语义得到 `C:evil.txt`（盘符相对路径，基准是 C: 盘当前目录而非解压根），`_gzipio.write_bin(target, data)` 就写到解压目录之外。宿主 `ntpath` 只读实验：`ntpath.join('D:\\tmp\\root','C:evil') == 'C:evil'`、`ntpath.normpath(ntpath.join('D:\\tmp\\root','C:../evil')) == 'C:..\\evil'`。ZIP/TAR 的 `_validate_extract_member`/符号链接校验也不会拦截，因为它只检查 `rel` 组件和符号链接。
- **触发场景**：Windows 目标上解压不可信 ZIP/TAR，成员名为 `C:evil.txt`、`C:..\evil`、`C:../../evil`（无前导 `/`，按当前代码清洗后仍保留盘符相对前缀）。
- **影响**：在解压根目录之外创建/覆盖文件（盘符相对路径按进程当前目录解析）；与已被修复的 `..\..\evil` 同属原 P1 目录穿越，修复不完整。此问题使 `zipfile.py`/`tarfile.py` 文档中“drops drive prefixes”的描述与实现不符。
- **修复建议**：在按组件处理前先整体处理盘符/UNC/绝对路径：对 `name.replace("\\","/")` 用 `splitdrive` 剥离并拒绝非空 drive，或把任何以 `/` 开头或首段匹配 `^[A-Za-z]:` 的成员整体去掉盘符/拒绝；最终再用 `commonpath`/`realpath` 确认目标仍在 `base` 内。补 `C:evil`/`C:..\evil` Windows 回归用例。
- **置信度**：高（代码静态明确；已用宿主 `ntpath` 验证 join/normpath 行为，未在 Windows 上实际跑 PyAdamas 解压）。

### [P1] POSIX `subprocess` 在 PATH 找不到裸程序名时回退 `execve(裸名)`，会意外执行 cwd/子进程 cwd 中的同名本地文件
- **位置**：`runtime/rt_subprocess_posix.c:39-75`（`sp_resolve_path` 找不到返回 `NULL`）、`runtime/rt_subprocess_posix.c:240-242` 与 `rt_subprocess_posix.c:563-565`（`exec_file = resolved ? resolved : cargv[0]`）、`runtime/rt_subprocess_posix.c:95-98`（`chdir(cwd)` 后 `execve(exec_file, ...)`）
- **类别**：安全 / 行为回归
- **证据**：提交 `8aecaa18` 将子进程 `execvp(argv[0], argv)` 改为父进程 `sp_resolve_path()` + `execve(exec_file, ...)`。`sp_resolve_path` 对裸名（不含 `/`）沿 PATH `stat/access` 查找，找不到直接 `return NULL`；调用方随后把 `exec_file` 回落为原始裸名：
  ```c
  char* resolved = (shell || !cargv[0]) ? NULL : sp_resolve_path(cargv[0], envp);
  const char* exec_file = shell ? "/bin/sh" : (resolved ? resolved : cargv[0]);
  ...
  if (cwd && cwd[0] && chdir(cwd) != 0) _exit(127);
  execve(exec_file, argv, envp ? envp : environ);
  ```
  `execve("prog", ...)` 不搜索 PATH；文件名不含 `/` 时内核按子进程当前目录（已 `chdir(cwd)`）解析为 `./prog`。因此 PATH 中没有 `prog` 时，原先 `execvp` 会失败（最终 rc=127/ENOENT），现在若 cwd（或当前目录）存在可执行文件 `prog`，会**静默执行该本地文件**。另外 `sp_resolve_path` 对 PATH 中的相对条目（如 `PATH=bin` 或空条目 `::`）返回相对路径 `bin/prog`，同样在 `chdir(cwd)` 后按新 cwd 解析，可能执行错误文件或失败。
- **触发场景**：`subprocess.run(["tool"], cwd=untrusted_dir)` 或 `subprocess.run(["tool"])`，其中 `tool` 不在 PATH 中而 `untrusted_dir/tool` 是可执行脚本/二进制（攻击者可在可写工作目录放置同名文件）。CPython 在同样场景抛 `FileNotFoundError`，不会执行本地 `tool`。
- **影响**：在调用者未预期的目录执行任意本地可执行文件（安全边界突破）；普通场景下把“找不到程序”变成“运行 cwd 里的同名文件”，并掩盖 `FileNotFoundError`。
- **修复建议**：`sp_resolve_path` 返回 `NULL` 且 `cargv[0]` 不含 `/` 时，在父进程直接 `pa_raise_c("FileNotFoundError", ...)`（或保留只按 PATH 搜索、绝不回落裸名的语义）；对 PATH 中相对/空条目先转绝对路径；补“PATH 缺失 + cwd 含同名可执行文件”的 POSIX 回归用例。
- **置信度**：高（POSIX `execve`/`execvp` 语义明确；静态路径完整；未实际运行 PyAdamas 产物）。

### [P2] `int.to_bytes` 新关键字绑定按形参顺序而非源码顺序求值 `length`/`signed`
- **位置**：`src/lower/intbytes.py:72-126`（`gen_int_to_bytes`，`length` 在 117-120 行先求值，`signed` 在 121-125 行后求值；关键字解析在 82-104 行不记录源码顺序）
- **类别**：静默错误 / 求值顺序
- **证据**：提交 `3786cfa9` 新增 `to_bytes` 关键字后，固定按 `receiver → length → signed` 调用 `gen_expr`：
  ```python
  if has_len != 0:
      ...
      nv = gen_expr(m, f, env, len_n)
  ...
  if has_signed != 0:
      ...
      sv = gen_expr(m, f, env, signed_n)
  ```
  而 CPython 按调用点源码从左到右求值实参。宿主 CPython 验证：`f(1, signed=mk('signed'), length=mk('length'))` 输出顺序为 `signed`、`length`；当前 lowering 在 `(7).to_bytes(signed=side1(), length=side2())` 会先执行 `side2()` 再 `side1()`。`int.from_bytes` 的 `byteorder` 只接受字面量/裸名、无可观察副作用，暂不受影响。
- **触发场景**：两个关键字实参都有可观察副作用（打印、修改全局/文件、抛异常）且 `signed=` 写在 `length=` 之前。
- **影响**：副作用顺序与异常先后与 CPython 不一致；不改变无副作用调用的结果，故定 P2。
- **修复建议**：按 `n.groups` 中的源码顺序统一收集位置+关键字实参再依次求值，同时绑定到对应形参槽位（与 `dict.get`/内建调用统一绑定器方向一致）。
- **置信度**：高（代码顺序与宿主 CPython 实验均确认；未运行 PyAdamas 产物）。

## 仍未核实项 / 残余风险

1. **未实际运行任何构建或测试**：上述“已修复”均为静态核对修复点与回归用例存在，未执行 O0/O2 二进制、gate、Win64 或 ASan/GC 压测。
2. **P1-05 的运行期表现**未验证：默认 `language_gaps=0` 下自定义 `__exit__(self,t,exc,tb)` 仍收到字符串；只有 `PYADAMAS_LANG_GAPS=1` 或模块使用 dataclass/traceback 才走新 ABI。`async with` 的 `__aexit__` 仍固定字符串槽，且已标注非 rich 异常类型形参仍走消息字符串路径，建议确认产品是否接受该“门控特性”定位，或改为默认 fail-closed。
3. **P0-3 / P1-14 的残余**：
   - `tarfile._validate_extract_member` 是“先 lstat 校验、后 open/write”的 check-then-use，与外部并发替换目录为符号链接之间仍有 TOCTOU；`_linkname_within` 仅做词法栈检查，不解析解压根内既有符号链接祖先（若解压根内已有 `sub -> 外部`，成员 `link -> sub/x` 可通过词法检查并创建指向外部的软链，但后续经 `link/...` 写文件会被祖先检查拒绝）。未实际在 Windows/ASan 下复现。
   - `zipfile._extract_member` 的符号链接祖先检查同样是先检查后写入。
4. **`_curlc.request` C 层仍未自行校验 CRLF**：`stdlib/urllib/request.py` 的 `add_header`/`urlopen` 已拦住常规路径，但 `stdlib/curl_glue.c:44-120` 对 `method`/`headers` 无校验；若有代码直接 `import _curlc` 调用 `request`，仍可注入请求头/请求行。该模块是内部 C 模块，本次未将其单列为正式 P1/P2。
5. **跨模块 rich 异常槽位**：`src/lower/raises.py:526-531` 改为返回 `layouts[idx].ty`（模块限定类型），静态看起来与调用点一致，但未编译/运行跨模块 `except` 绑定与后端帧分类验证；同模块 rich 异常仍返回 `registry.items[cix].name`（未限定）是否存在同模块/跨模块混用差异未核实。
6. **`pa_class_eq_any` 按 qualname 比较**：`runtime/selfhost/class_mod.py:209-224` 以类名字符串相等判定 class 对象相等/`is`；若不同模块/局部作用域产生相同 qualname 的不同类，可能被判定相等。未构造出同 qualname 碰撞用例，未核实。
7. **Win64 byref 拷贝布局**：`src/backend/win64.py:414-426` 与 `src/backend/data.py:751-806` 的 copy/tail 偏移与 `analysis.py:961-982` 栈空间计算静态自洽，但未在 Win64 上编译/运行 `struct_aggregate_abi.py` 验证；`ret_struct==1` 且小结构体 byval 时仍预留 32 字节 tail（仅栈浪费，不影响正确性）。
8. **O2 GC 写屏障**：`o2_idx.py`/`o2_idx_tail.py` 已对 `hk==1/2` 加 `pa_gc_incr_mark_fast` 回退，但未做 GC 压力/增量标记窗口复现；`hk` 的其他取值（0/4）按设计不需要屏障。
9. **`Template` dict 快路径**：`stdlib/string.py:195-235` 的 `dmap: dict = {}; dmap = mapping` 在 PyAdamas 类型检查器下是否允许 `object → dict` 赋值，未运行编译验证（仅静态阅读未发现显式拒绝规则）。
10. **`ir_func_check` 未定义操作数计数**：`src/ir/model.py:1111-1116` 新增 `ud.def_blk[u] == -1` 判定，未运行 IR 验证器确认不会对合法 IR（如参数/隐式定义）产生误报。
11. **`stdlib/fnmatch.py:113` 使用 `os.name`**：已确认 `src/lower/native.py:56,339-342` 支持 `os.name`，但未运行 Windows 目标验证。
12. **工作树文档计数**：只读核对 `tests/run` 1012、`REQUIRED+EXTRA` 322、`select_cases(full=True)` 1022、CMake CTest 项数 8(Linux)/3(Win64) 与文档一致；未验证 `--win64` 实际 `select_cases` 运行结果与 `gate.py` 校验逻辑随文档更新后的行为。
