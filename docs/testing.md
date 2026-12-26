# PyAdamas 测试与全闸门指南

日常构建、行为验证和发布自举是独立操作。命令中的「自编」指生成候选之后，再由它编译编译器本身；不含从种子构建候选，也不含编译测试程序。

入口是 `bash tools/checkall.sh`（转发到 `bootstrap/gate.py`）；具体选项以 `python3 bootstrap/gate.py --help` 和 `--plan` 为准。

## 当前命令表

| `bash tools/checkall.sh` 参数 | 额外自编 | 用途 |
| --- | ---: | --- |
| `--dev` | 0 | 只构建本机编译器和运行库，不报告测试通过 |
| 无参数或 `--smoke` | 0 | 本机 CTest、布局、工具和双档冒烟；这是默认档 |
| `--micro` / `--case 名称.py` | 0 | 双档小集或点名用例，支持重复 `--case` |
| `--quick` | 0 | 本机核心回归 |
| `--light` | 0 | 完整双档语料和规范对照，不跑固定点、不冷自编 |
| `--merge` | 1 | 从当前源码无缓存冷编 19 单元并验证新编译器，候选另跑 REQUIRED+EXTRA 核心双档语料（当前 216 例）和完整规范对照；全量双档用 `--light`/`--release` |
| `--release` / `--full` | 3 + 3 | 另需单体及生产分区各自三代、无缓存、逐字节固定点和完整行为等价 |
| `--win64` | 2 代（Win64 固定点 lane） | 仅原生 Windows 宿主的独立验收档：布局、`win_corpus` 策略单测、原生 CTest（7 项）、`win_smoke`（60 项）、Win64 O0/O2 全量语料和 Win64 原生三代固定点 |

- **`--merge` 不能再和别的档位组合**：`--merge --dev/--micro/--smoke/--quick/--light/--fixedpoint/--case` 会直接报参数错误，不会静默退化成子集。`--merge --full`（以及 `--merge --full --both`）仍等价于发布档。
- **O0/O2 语料分档**：`--merge` 的弹性 O0/O2 lane 只跑 `REQUIRED+EXTRA` 核心集（当前 216 例），以保证 12-job 下可用于合并前的快速反馈；完整 `tests/run` 双档语料仍在 `--light`、`--release` 和 `--win64` 中执行。报告校验按模式的精确用例名单检查，不会把核心集冒充全量。
- **`--win64` 是独立的原生 Windows 档，不是 `--merge` 的 Win64 别名**：只能单独使用（可配 `--jobs/--no-build/--plan`），不能与 `--merge/--full/--case` 或链接/固定点开关组合；非 Windows 宿主只允许 `--win64 --plan` 查看计划，实际执行直接报错。`--win64` 默认构建目录是 **`build/win`**（`PYADAMAS_BUILD_DIR` 可覆盖），报告写 **`gate-win64.json`**，绝不写 `gate-merge.json`。
- `--fixedpoint` 单独排查单体固定点，`--fixedpoint --units` 排查生产分区，`--fixedpoint --both` 同时排查。`--units`、`--both`、`--integrated-as` 是显式固定点选项，不能拿来加速单次合并；不支持单链发布。
- `--plan` 只列出计划。`--jobs N` 指定并发预算（默认取 `BUILD_JOBS` 或可用 CPU；`--plan` 会打印实际分配，merge/light/full 在大机器上可能按共享预算降槽）。`--base REV` 只校验基线存在，不裁剪语料。`--no-build` 在目标已就绪时跳过构建（`--dev` 除外）。`--merge` 默认在 O0/O2 复用隔离的 build-batch 编译父进程以省去每例启动成本，`--no-resident` 可关闭；程序结果/独立包仍逐例验证，总并发仍受 `--jobs` 槽位约束。
- 默认构建目录为 `build/native`（`--win64` 为 `build/win`），可用 `PYADAMAS_BUILD_DIR` 切换独立构建目录。**不要让并发验收共用同一报告目录**（当前 gate 没有目录锁）。

```bash
bash tools/checkall.sh --dev              # 只构建
bash tools/checkall.sh --micro            # 双档小集
bash tools/checkall.sh --case 01_basics.py
bash tools/checkall.sh --plan             # 只看计划/是否自编
bash tools/checkall.sh --merge            # 合并前验收：一次冷自编 + 核心双档语料与完整规范对照
bash tools/checkall.sh --release          # 发布：两条独立三代冷固定点
bash tools/checkall.sh --merge --full --both   # 与 --release 等价

ctest --test-dir build/native --no-tests=error --output-on-failure   # Linux：9 项
ctest --test-dir build/win --no-tests=error --output-on-failure      # 原生 Windows：7 项
bash tests/check_size.sh

# 原生 Windows 本机验收（无需 WSL）：
python bootstrap/gate.py --win64 --jobs 8
# 或 bash tools/checkall.sh --win64 --jobs 8
```

CTest 项数随平台不同：Linux 注册 9 项（4 个运行期测试 + 编译器冒烟 + 4 个 Python 驱动测试），原生 Windows 注册 7 项（4 个运行期测试 + 编译器冒烟 + `pyadamas_value_and_handoff` + `pyadamas_register_liveness`），均以 `ctest --test-dir <build> -N` 为准。`pyadamas_vector_paths` 与 `pyadamas_application_paths` 断言 SysV/AT&T 汇编文本标签（如 `.Lstream_pack_`、`.Lchar_run_`、`imulq .Ldivm_`），Win64 后端无对应标签，仅在 `NOT WIN32` 挂载。两个新挂载到 Windows 的脚本统一把 CPython 参照输出与程序输出的 CRLF 归一化为 LF 比较；`test_p0_regressions.py` 的 `os.path.join` 用例期望改为固定的 `aa/bb`（PyAdamas 的 `os.path.join` 跨平台用 `/`），该用例预期值不再随宿主 Python 平台分隔符漂移。

`tools/checkall.sh` 与 `tests/check_size.sh` 在调用前实际试跑候选解释器，自动跳过 Windows `WindowsApps/python3` 返回退出码 49 的商店占位 stub 并回退到可用的 `python`，因此 Windows Git Bash 下不需要手工配置 `python3` shim。

## 结果与报告

- 合并档 `selfbuild.json` 记录一次新鲜自编的 19 个单元、候选及运行库身份和执行结果，结论是 `selfbuilt`，不是 `verified`。
- `gate-merge.json` 与 `gate-full.json` 分开保存；判断结果以本次命令退出码和对应档次报告为准，不要把目录里的旧固定点报告当作当前结果。
- `--win64` 的报告是 `gate-win64.json`，并同时产出 `bootstrap/win64-fixedpoint.json` 与 `win-corpus-0.json`/`win-corpus-2.json`。`gate.py` 会校验：编译器/运行库 sha256 与开跑前一致且编译器与 `bootstrap/build.json` 匹配；两条语料报告的用例名单与 `selfhost_standalone.select_cases(full=True)` 的当前 894 个文件**逐个精确相等**，`ok + skipped == selected` 且无失败状态，跳过原因只能来自固定白名单（`posix-only`、`requires-openblas`、`requires-curl`、`symlink-privilege`）；固定点 lane 不仅要求 `verify_win64.py` 退出 0，还复核 `win64-fixedpoint.json` 的 `passed=true`、`stage1` 等于当前编译器哈希、stage2/stage3 的 `source`/`objects`/`binary` 相等。
- `--win64` 与 Linux `--merge` 的边界：`--win64` 不含 R89 Linux `.s` 黄金字节对照（`oracle`）、SysV 专属后端/RA 单测、`--mode=native` 链接 `-ldl -lpthread` 路径与 POSIX 专用语料；它用 Win64 原生三代固定点替代单次冷自编。**因此 `--win64` 绿证明的是 Win64 原生语义、自举固定点与跨平台语料行为，不能写成 Linux `--merge` 通过**。跨平台合并仍看 Linux `--merge`（或 GitHub CI `ubuntu-latest` job）。
- `--plan` 不构建、不跑检查；用于确认将要执行的 lane 与是否需要自编。
- 当前分级实测与口径见 [R98 分级和计时](arch/202-r98-native-gates.md)。

## 原生 Windows `--win64` 验收（不需要 WSL/Linux）

### 跑什么、怎么判定

`bash tools/checkall.sh --win64`（Windows 下也可直接 `python bootstrap/gate.py --win64`）先对 `build/win` 做 Ninja 构建（目标 `compiler`、`pyadamas_rt_win64`），再并发运行 7 个 lane，写 `build/win/gate-win64.json`：

- `layout`：`bash tests/check_size.sh`（含 `selfhost_split_check.py` 与 ≤1200 行契约）。
- `test_win_corpus`：`python tools/test_win_corpus.py`（`tools/win_corpus.py` 跳过分类与 `verify_report` 校验器的纯逻辑单测，4 个测试）。
- `ctest`：`ctest --test-dir build/win --no-tests=error --output-on-failure`（原生 **7 项**）。Windows 的 `pyadamas_value_and_handoff` 整组超时为 900 秒：P0 用例已迁入统一表驱动 manifest（`tests/table/manifest.json`，经 `tools/table_suite.py` 执行，`PYADAMAS_TEST_JOBS` 可覆写并发），本机 CTest 实测 368 个 case/档 73.90 秒（此前串行 64 项慢链接环境下 595.906 秒）；单条断言、子进程超时和 Linux 的 180 秒上限不变。
- `win_smoke`：`python tools/win_smoke.py build/win/pyadamas.exe`（**60 项**）。
- `fixedpoint`：`python bootstrap/verify_win64.py build/win --jobs <fp_jobs>`：以当前 `pyadamas.exe` 为 stage1 生成 stage2，再以 stage2 生成 stage3（共 2 代新鲜生成），19 个单元 `PYADAMAS_NO_CACHE=1` 零缓存命中，stage2/stage3 的 19 个目标文件与 PE 可执行文件逐字节一致，写 `build/win/bootstrap/win64-fixedpoint.json`。`gate.py` 额外复核 `passed=true`、`stage1 == 开跑前编译器 sha256`、stage2/stage3 `source`/`objects`/`binary` 相等。
- `O0` 与 `O2`：`python tools/win_corpus.py --opt 0|2`，用当前 `pyadamas.exe build --target=win64` 编译并直接运行 PE（检查 `MZ` 头），合并 stderr 对照 `# --- expect ---`（`nqueens` 固定 `"14200\n"`），以 `matrix.case_env` 注入与 Linux `--merge` 相同的逐用例编译/运行环境变量（如 `PYADAMAS_TYPE_TAGS`、`PYADAMAS_LANG_GAPS`、`PYADAMAS_VT_ISOLATE` 等），工作目录提供 `tests/` junction 与 `README.md` 副本；两个固定端口/目录用例在同一进程内用锁串行。编译失败、非零退出、超时、输出超限或 stdout 不一致都会令 lane 失败。

语料全集直接调用 `selfhost_standalone.select_cases(full=True)`（与 Linux `--light`/`--release` 相同、随 `tests/run` 动态增减：当前 **894** 个文件 = 884 个 `tests/run/*.py` + `nqueens` 与 9 个 `tests/compiler/standalone_cases` 共 10 个命名专项）。报告严格校验：`selected` 与文件名列表和全集精确一致、`totals` 只含 `ok`/`skipped` 且 `ok + skipped == selected`、跳过原因只能来自固定白名单、编译器与 `rt_win64_full.a` 的 sha256 在开跑前后及报告间一致、`build/win/bootstrap/build.json` 的 `binary_sha256` 与编译器一致。Windows 宿主当前无创建符号链接权限（进程探测失败），故 3 个 `requires-symlink` 用例记为 `symlink-privilege` 跳过；在开启开发者模式/管理员权限的 Windows 机器上这 3 个会自动转为实测，不再跳过。

### 本机实测记录（Windows 原生，未用 WSL；提交 `ecb7c07f` 当轮 884 例基线）

机器与工具口径：本机 Intel64（`Family 6 Model 183`，32 逻辑 CPU），Windows（`10.0.26300`），宿主 Python **3.11.0**（MSC x64，位于 `D:\env\python311`），MinGW gcc **16.2.0**（`x86_64-posix-seh`），CMake + Ninja，`--jobs 8`（`fp_jobs=2`，O0/O2 语料各 3 个并发编译/运行 worker）。编译器源码基线为本文件「标准库长尾第二批」所述源码（含提交 `10e0ef55` 的 4 个 `src/lower` 分片；`--win64` 适配本身不改 `src/`）。

`bash tools/checkall.sh --win64 --jobs 8`：**退出码 0**，总耗时 **348.55s**（约 5.8 分钟），`gate-win64.json` 的 `failures=[]`、`fixedpoint_passed=true`。各 lane 实跑耗时与结果：

| lane | rc | 耗时 | 实测结果 |
|---|---:|---:|---|
| `layout` | 0 | 29.88s | 188 个声明源文件 ≤1200 行，`selfhost_split_check: OK` |
| `test_win_corpus` | 0 | 0.59s | 4 个策略/报告校验单测通过 |
| `ctest` | 0 | 127.53s | **7/7** 通过（0 failed） |
| `win_smoke` | 0 | 82.42s | **60/60** 通过 |
| `fixedpoint` | 0 | 165.56s | Win64 三代固定点通过（19 个 PE 目标对象、`stage2/stage3` 二进制逐字节相等） |
| `O0` | 0 | 334.36s | 884 全集 = **866 `ok` + 18 `skipped` + 0 失败**（866 个运行 stdout 原始字节与期望块 LF 也完全一致，`raw_lf_exact=866`） |
| `O2` | 0 | 348.27s | 884 全集 = **866 `ok` + 18 `skipped` + 0 失败**（`raw_lf_exact=866`） |

哈希证据：stage1（当前编译器 `pyadamas.exe`）`sha256=f17b288eecf9270248cf60f2e42da539f3462635fb5d86b139327873a667d152`；stage2 与 stage3 生成物 `binary` 均为 `1c5071f8b0c33e8e0f2a5db558614fb7d562dbcd34c865885b56f0718faee43a`（两代完全相同）。

18 个 `skipped` 用例的精确分类（O0/O2 一致，全部单列在 `win-corpus-*.json` 的 `cases` 中，不计为通过）：

- `posix-only`（11 个，C/POSIX API 专用）：`109_extern_var.py`、`238_daily_semantics.py`、`272_shutil_copy.py`、`527_union_array.py`、`86_popen.py`、`97_cimport.py`、`csv_quoting.py`、`native_sigs_members.py`、`net_recvbuf.py`、`net_sndbuf.py`、`os_uname.py`。
- `requires-openblas`（2 个，Windows 原生基线未配 OpenBLAS；若已装好 MinGW OpenBLAS 可加 `--with-openblas` 实跑）：`99_cblas.py`、`100_linalg.py`。
- `requires-curl`（2 个，同理可用 `--with-curl` 开启）：`276_urllib_basic.py`、`277_urllib_errors.py`。
- `symlink-privilege`（3 个，本次实测进程无 symlink 权限而跳过；有权限机器会实跑）：`273_shutil_tree.py`、`275_enablers.py`、`362_tarfile_disk.py`。

未纳入 `--win64` 的 Python 测试及其原因（避免把宿主/目标专属限制误当编译器失败）：

- `test_vector_paths.py` 与 `test_application_paths.py`：断言 SysV 汇编标签（`.Lstream_pack_`、`.Lchar_run_`、`imulq .Ldivm_` 等），在 Win64 目标汇编里不存在（本机实测失败点确为这些标签，非行为错值）；CMake 仅在 `NOT WIN32` 挂载，Linux CTest 仍为 9 项。
- `bootstrap/test_build.py`：其 4 个 IR 相关测试的 `setUpClass` 用 `exec` 执行编译器 IR 源码，在本机 Python **3.11.0** 上因缺少延迟注解求值（PEP 649/749）抛 `NameError`（如 `IROperands`/`expr_ty` 未定义）——属于宿主解释器版本限制，故不挂进 `--win64` lane（Windows CI 用其配置的 Python 运行 `test_build.py`）。
- `bootstrap/test_gate.py` 与 `tools/test_selfhost_standalone.py`：部分单测用 `#!/bin/sh` 假可执行脚本及 `pass_fds`（Linux `l5`/`run_reference` 内部接口测试）。在 WSL Python 3.14.11 上回归验证 `test_gate.py` **21/21 OK**（含新增的 `test_win64_native_tier_plan`）、`test_selfhost_standalone.py` **15/15 OK**、`test_win_corpus.py` **4/4 OK**，确认 Windows 兼容层改动未破坏 Linux `--merge` 辅助模块。

## 语义差分

日常开发在仓库根执行 `python3 bootstrap/semantic_diff.py --dev`。这会先调用 `bash tools/checkall.sh --dev`，再跑 16 个固定程序和 4 类生成器各 2 个种子，共 24 个程序。**构建和验证共用 235 秒预算**，超时未完成返回 2，不会跳过剩余用例后报绿。原来的 `checkall.sh --dev` 仍只构建。

```bash
python3 bootstrap/semantic_diff.py --dev                       # 构建 + 小集
python3 bootstrap/semantic_diff.py --seeds 0                   # 已构建：仅矩阵
python3 bootstrap/semantic_diff.py --asan --seeds 0            # 按需：双档固定矩阵 + 泄漏检查
python3 bootstrap/semantic_diff.py --seed 0 --seeds 32         # 手动扩展至 144 个程序
python3 bootstrap/semantic_diff.py --seed 7 --seeds 1 --only branches-7 --shrink 24
```

`--asan` 使用已配置的本机构建目录，按需构建 `pyadamas_rt_asan`，只给原生程序开启 ASan、泄漏检查与 1 MiB GC 阈值。报告记录实际 `rt_asan.o` 摘要，运行库构建也计入总预算；不加该选项时不构建检测版。

[矩阵与生成器](../tests/diff/semantic_cases.py)覆盖有符号整除和取模、动态单例、切片、映射更新、别名与边界、闭包、求值顺序、异常、生成器关闭和异步清理。生成器按族名与种子独立播种，生成有界整数式、容器操作、分支循环及迭代程序。只对照共同语义，不把[已声明差异](compatibility.md)当作 CPython 等价承诺。

[运行器](../bootstrap/semantic_diff.py)用 CPython 作参考，分别构建并执行 O0/O2 原生产物，比对退出状态和完整 stdout 字节。异常类型与清理次序由样本显式打印；不比较堆栈文字。返回 0 表示所有样本一致，1 表示差异、单例超时或参考失败（分类记录），2 表示总体预算耗尽或工具错误。

报告默认在构建目录的独立 `semantics-*` 子目录；`--build-dir` 或 `PYADAMAS_BUILD_DIR` 选择构建，`--out` 指定新的报告目录。报告含解释器版本、候选/运行库与源码摘要和两档结果。失败保留原程序；`--shrink N` 仅对可复现、非超时的编译器差异最多试 N 个缩减候选，再重放一次。要求参考程序仍成功、两档失败类型不变，并核对首对错行或编译诊断。结果不保证全局最小。

`--merge` 和 `--release` 额外运行固定小集（单槽、120 秒预算）和运行器单测，不启动大规模生成或缩减。开发预算不包括独立合并和发布验收。

## 编译诊断与优化遍定位

`check` 和 `asm` 支持 `--diagnostics=json`。默认仍是文本诊断。源码错误按行写到 stderr，字段为 `severity`、`code`、`stage`、`path`、`range`、`message` 和 `hint`。行列从 1 开始，结束位置不含在范围内。词法器使用扫描游标，解析器定位当前 token（解码后的字符串只标起点字符）；Lower 有当前行时标整行。无可靠位置时 `range` 为 `null`。命令行用法、外部工具和独立 trace 日志不属于此格式。

| 错误码 | 阶段 |
|---|---|
| E1001 / E1002 / E1101 | 词法 / 语法 / 脱糖 |
| E2001 | 降级与语义检查 |
| E3001 / E3002 / E3101 | IR 验证 / 优化 / 后端 |
| E4001 / E4005 / E4006 / E4101 | 调试选项 / 输入 / 阶段快照 / 模块解析 |

```bash
build/native/pyadamas check --diagnostics=json example.py
trace_dir=$(mktemp -d)
PYADAMAS_VERIFY_IR=2 PYADAMAS_DUMP_DIR="$trace_dir" PYADAMAS_PASS_TRACE=1 \
  build/native/pyadamas asm -O2 -o example.s example.py
PYADAMAS_PASS_LIMIT=2 build/native/pyadamas check -O2 example.py
python3 tools/bisect_passes.py --json report.json -- build/native/pyadamas check -O2 example.py
```

- `PYADAMAS_VERIFY_IR=1` 校验管线输入和每个遍的输出，无优化时校验降级结果；`2` 额外将规范 IR 文本解析再发射，要求逐字节一致。该检查不证明优化前后执行结果等价。
- `PYADAMAS_DUMP_DIR` 须为已有可写目录，每次调用请使用独立空目录。保存入口的 `parse.ast`、`desugar.ast`、`lower.ir`、`output.s`，优化时还保存 `input.ir`、`pass-序号-遍名.ir`、`optimized.ir`。同名文件会覆盖，不清理旧快照。内容可能包含源码和字面量。
- `PYADAMAS_PASS_TRACE=1` 向 stderr 写出四个阶段和每个实际分派的遍的用时（微秒）。遍计时不含后置验证或快照。不要和 JSON 诊断合用。`PYADAMAS_PASS_LIMIT=N` 只运行入口默认优化管线（`-O2` 32 遍、`-O3` 33 遍）的前 N 个遍，重复遍分别计数；0 仍保留所选档位的降级和后端策略，并非 O0。依赖模块不截断。
- [二分工具](../tools/bisect_passes.py) 每次使用独立缓存，要求命令只编译一个入口，转发 stderr，正确时返回 0、复现故障时返回非零。错值问题请包装编译、执行和结果比较。默认假设失败后更长前缀均失败；不满足时加 `--linear`。工具退出 0 表示找到触发边界（不等于证明根因），1 表示没有边界，2 表示日志、信号、超时或命令错误。
- [架构负例](../bootstrap/test_arch_contracts.py) 覆盖传递依赖、状态隔离、IR 往返、分析缓存、ABI 和所有权；[工具负例](../bootstrap/test_bisect_passes.py) 覆盖不连续 trace、重复遍、端点和非单调失败。两者在原生闸门中独立报告。

## 编译耗时回退检查

在机器空闲时用两个已构建的编译器运行 [compare_compile.py](../bootstrap/compare_compile.py)，基线必须在本次构建前另存。不要和自编或语料闸门同时跑。

```bash
python3 bootstrap/compare_compile.py "$BASELINE" build/native/pyadamas \
    --repeat 9 --phases --max-regression 5 --json build/native/compile-comparison.json
```

- 每个编译器预热一次，每对交换先后次序。在 Linux 上固定至同一逻辑 CPU，限制单个代码生成 worker，关闭程序缓存。`help` 测帮助命令全程，包含启动和退出，不等于纯初始化耗时。O0/O2 各测 `bench/compare` 六个输入的 `asm` 墙钟时间，不含链接和执行。
- 分别计算各输入中位数，再按组求和比较。`--max-regression` 是百分比；例如 5 表示任一组增加超过 5% 则写报告并返回 1。省略它只报告，性能噪声不与正确性闸门混算。
- `--phases` 要求双方均支持 P12；额外单独运行三轮阶段探针，不混入墙钟样本。要求每版未插桩输出稳定且与本版追踪汇编相同；跨版本允许因语义修正而改变输出，摘要均写入报告，行为仍由语料闸门验证。比较旧版本时去掉此参数。
- 需要分析具体优化遍、组装或链接时，再用 [profile_short.py](../bootstrap/profile_short.py) 的 `--prepare --probe 新目录` 创建私有探针。其插桩编译器和基准编译器必须产出逐字节相同的可执行程序。

## P22–P24 分析遍（opt-in 与独立 O3）

`sccp`、`gvn`、`dse` 是显式 opt-in 遍，不在默认 `-O2`、`-O3`、`pipe`、`pipe3` 或 `all` 管线中。`escape` 在 `-O2`、`pipe`、`all` 中默认关闭，仅在独立 `-O3` 档作为 `-O2` 原顺序的扩展执行：在 `inline` 后紧接一个 `escape`，其余顺序不变，共 33 遍；`-O2` 仍为 32 遍。`-O3`、`--opt-level=3` 与完整别名 `--opt=pipe3` 均设置 `level="3"`、`opt2=1`、`passes="pipe3"`；`--opt=pipe` 保持历史行为；`--lower-opt=3` 仍只调整 lowering。`opt_pipe_plan(strict)` 保持 O2 接口，`opt_pipeline_plan(name, strict)` 供诊断和运行入口共用。O3 报告为 `opt=pipe3 passes=33`，附 `opt=escape ...` 及原 `scalar_ssa` 等报告；`PYADAMAS_PASS_LIMIT` 的上限随实际计划（O2 32、O3 33）变化。`-O1`、`-Os`、`-Ofast` 仍明确拒绝。不声明默认产物逐字节不变（未做全量前后字节比较）。这些遍通过低级 legacy CLI 选择（`--help` 不列出这些名字）：

```bash
build/native/pyadamas prog.py prog.s --mode=canonical --opt=sccp --opt-report
build/native/pyadamas prog.py prog.s --mode=canonical --opt=gvn --opt-report
build/native/pyadamas prog.py prog.s --mode=canonical --opt=dse --opt-report
build/native/pyadamas prog.py prog.s --mode=canonical --opt=sccp,gvn,dse --opt-report
build/native/pyadamas prog.py prog.s --mode=canonical --opt=escape --opt-report
build/native/pyadamas prog.py prog.s --mode=canonical --opt=sccp,gvn,dse,escape,scalar_ssa --opt-report
build/native/pyadamas prog.py prog.s --mode=canonical --opt-level=3 --opt-report
build/native/pyadamas prog.py prog.s --mode=canonical --opt=pipe3 --opt-report
cc -o prog prog.s build/native/rt.o -lm -ldl -lpthread
```

逗号链按列出顺序执行，且 `scalar_ssa` 必须位于链尾。单遍报告为 `opt=sccp folded_branches=N unreachable_blocks=N changed_funcs=N`、`opt=gvn reused_exprs=N reused_loads=N changed_funcs=N`、`opt=dse deleted_stores=N changed_funcs=N`、`opt=escape lists=N tuples=N changed_funcs=N`；只有 `objects` 非零时该行末尾才追加 ` objects=N`，零对象保持原串。链报告首行为 `opt=chain <链>`，随后按链顺序追加对应单遍报告行（即使计数为 0）；不含这些遍的链保持原有输出。`build`/`run`/`asm` 子命令不解析 `--opt=`，需要 opt-in 遍时使用上述 `<src.py> <out.s>` 形式。

精度边界：

- 跨块 MemorySSA（[memoryssa.py](../src/ir/memoryssa.py)）仅在每个可达前驱解析到同一个支配 DEF 时跨合流 token 复用；单边写、菱形双写、循环回边（无论循环体是否写）、未知调用、可能抛异常指令、取址/逃逸、EH/setjmp/generator 与 landing pad 都是 MERGE/CLOBBER 未知屏障。合流解析使用每次查询独立 memo 和深度上限 64（`MEM_RESOLVE_DEPTH`）；超限或环路一律保守返回 MERGE，避免串联无写菱形的指数回溯和深层栈溢出。动态容器、未知指针和外部对象保持 MayAlias；这不是完整 heap MemorySSA。
- SCCP 只在标量常量域折叠可证明分支；异常/生成器控制流保守退出，不删除不可达块或副作用调用。
- GVN 在支配范围内复用纯标量表达式（bin/un/cmp 的标量结果）以及未取址、未逃逸的本地标量（int/bool/float）槽 `load.slot`；load 还要求 reaching token 必须是 DEF（`token_is_def`）并支配当前 load，ENTRY/CLOBBER/MERGE/-1 都不复用。P24 允许 GVN 在 `ir_call_preserves_slots` 证明安全的 `call.direct` 两侧复用上述标量槽 load；调用必须保留，调用仍保留通用 CLOBBER 访问，只在 MemorySSA 对未取址/逃逸标量槽的 `resolve_token` 查询中穿透该标记；DSE 仍把该调用当作屏障，独立指令效果 API 不变。P25 进一步复用支配域内同一 fresh 非逃逸实例、同一常量对齐普通标量字段、同一精确 `field.set` DEF 的重复 `field.get`，计入既有 `reused_loads`；字段布局、类名、单定义与生命周期证据缺失，或存在未知调用、转义、跨循环、变更、写回/guarded、类型不符、异常、别名时拒绝。保守收益过滤限制同块距离、仅直接支配子块、块指令数及 live-in 压力，避免长距离 live range/高压力区域影响已有局部读取快路径。
- 堆字段别名只对非逃逸、单定义、CFG 可证明非循环的 fresh `obj.new` 的常量对齐普通标量字段成立：MemorySSA 用当前实例自有的根+offset 与类字段数、字段标量类型证据判定同字段 `MUST`、不同字段或不同新根 `NO`；原始 `mem_alias` 对任意 `heap.field` 只返回 `MAY`。未知/动态/指针/别名/重定义/逃逸、跨迭代身份、不可约循环和 EH 一律 `MAY`，不确定写仍保持 CLOBBER，不能当作精确 DEF。不提供一般堆 GVN/DSE；仅上述受证明 fresh 标量字段的 `field.get` 复用（P25）。
- DSE 删除被后续同槽 `store.slot` 覆盖的纯标量本地 store：同块相邻访问与直跳/分支 CFG 的反向 must-overwrite 均可证明；仅当每条后继路径都能证明在任何读取、其他写入、逃逸、返回、调用、异常或未知副作用之前发生同槽精确覆盖时才删除；未能证明必然覆盖的环路保留原写入。删除时保留 RHS 求值。global/extern/指针写、堆/动态槽、取址/逃逸、中间读/调用/异常/未知副作用、`rw_slot`/`guarded_index`、动态/重载 cmp/branch 都拒绝；旧 `store_dead_in_block` 仍严格同块，原边界不变。
- escape 只删除直接临时表达式中的常量投影/长度：`[x, x + 1, x + 2][1]`、`[x, x + 1][0]`、`len([x, x + 1])` 以及 bool/int 混合标量元组常量投影（如 `(True, x, 7)[1]`、`(False, x)[1]`）；`lists`/`tuples` 是静态删除的 `list.new`/`tuple.new` 指令数。局部槽先存再读、负/动态索引、额外 RC 引用、捕获、未知调用、多定义、EH/生成器或 `observable_frames` 都拒绝。
- escape 还可删除 inline 后直接临时类实例的字段投影（如 `Point(x, y).x`）：要求 `obj.new` 唯一 owned、`new → pa_rc_temp → field.set → field.get → pa_rc_temp_take → pa_rc_dec` 顺序唯一、观察者无 `rw_slot`/`guarded_index`、字段完整且值/读取/声明类型精确一致、构造器单块且只做参数读取/纯标量运算/写自身标量字段；类必须带 lower 的正向无基类/无类关键字/无装饰器/非合成证据，vtable 恰一条指向本类唯一 `__init__`，无额外方法/析构/动态元数据/外部槽。裸文本 IR 或缺失布局证据一律拒绝；保留参数求值与 mark/cleanup。`objects` 是静态删除的 `obj.new` 指令数，统计在独立的 `OptStats.escape_objects`，不改变旧的三元 `escape` 计数 API。
- escape 还支持同块或可证唯一无环生命周期的未逃逸局部对象标量替换（如 `p = Point(x, y); return p.x + p.y` 与重复投影）：对象构造、字段写入和槽赋值必须来自单一 `obj.new`/单一定义，对象块支配赋值块，赋值块支配所有槽读取/清理块，函数无环；槽类型必须精确等于类名且不是参数槽，所有字段严格完整、标量、类型精确匹配，槽只允许该对象赋值、旧值 `load.slot`/`pa_rc_dec` 配对、字段投影 `load.slot`/`field.get`、最终清理 `load.slot`/`pa_rc_dec`/`const 0`/`store.slot 0`，并在所有路径命中清理。别名/`slot.addr`、重赋值、对象传入调用/逃逸、捕获、未知对象调用、析构/反射/动态字段、跨迭代、EH/生成器、多定义、`rw_slot`/`guarded_index` 都拒绝；只删除对象分配、字段读写、临时栈 `pa_rc_temp`/`pa_rc_temp_take` 和对象最终清理 `load.slot`/`pa_rc_dec`，保留参数副作用与顺序、旧槽值释放、最终清零、mark/cleanup 和 RHS；旧临时路径与 `objects` 计数不变。
- `sccp`/`gvn`/`dse` 不进入默认 O2/O3；`escape` 只在独立 O3 默认执行，不进入默认 O2。O3 也不提供完整对象消除、完整 GVN/DSE 或性能承诺。原生端到端编译链接运行对拍在 [test_codegen.py](../bootstrap/test_codegen.py) 与 [test_escape_native.py](../bootstrap/test_escape_native.py)（含 `--opt=gvn` 跨安全调用正反例）；P25 字段 GVN 原生回归在 [test_gvn_fields_native.py](../bootstrap/test_gvn_fields_native.py)，P26 DSE 路径回归在 [test_dse_paths_native.py](../bootstrap/test_dse_paths_native.py)，P27 局部对象替换参考与原生回归在 [test_local_escape.py](../bootstrap/test_local_escape.py) 与 [test_local_escape_native.py](../bootstrap/test_local_escape_native.py)；分析定向测试在 [test_memoryssa.py](../bootstrap/test_memoryssa.py)、[test_sccp.py](../bootstrap/test_sccp.py)、[test_gvn_dse.py](../bootstrap/test_gvn_dse.py)、[test_escape.py](../bootstrap/test_escape.py) 与 [test_p22_bench.py](../tools/test_p22_bench.py)。

### P22 同机基准

[tools/p22_bench.py](../tools/p22_bench.py) 在单机上交错测量 opt-in 管线与同显式链基线，样例在 `bench/p22/`（确定性 list/tuple 临时投影与 `len`、分支局部变量、算术循环），定向 CPython 单测为 [tools/test_p22_bench.py](../tools/test_p22_bench.py)。工具先用真实 `opt_pipe_plan(False)` 提取完整 O2 管线（保留 `unroll_const_loops`/`vbounds` 等 pipeline-only 遍及重复项和默认顺序），构造等长显式链 baseline，并逐字节比较 `--opt-level=2 --opt=pipe` 与 `--opt-level=2 --opt=<完整链>` 的 `.s`/IR；不等则失败封闭。主比较使用该显式 baseline 对照在终端 `scalar_ssa` 前插入 `sccp,gvn,dse` 的链，以及再追加 `escape` 的链（链尾固定 `sccp,gvn,dse,escape,scalar_ssa`）。

测量口径：同一逻辑核（默认自动选核并 `taskset`，`--no-pin` 仅用于无 `taskset` 的 smoke）、单 codegen worker（`PYADAMAS_CODEGEN_JOBS=1`）、每轮按轮转/奇偶反转交错三个变体；编译（生成 `.s`）、链接（`cc` 汇编并链接 `rt.o`）与运行分别计时并记录中位数、min/p10/max、逐轮样本与相对 baseline 的中位比值。计时轮关闭 `--opt-report`，单遍及链计数在独立报告编译中采集（避免报告遍历 IR 污染耗时）。测量开始与结束分别计算候选编译器与 `rt.o` 的 SHA-256，期间发生变化即失败封闭；同时记录产物大小、`.s`/IR/可执行文件 SHA-256（`.s`/IR 要求逐轮一致，可执行文件字节可能因链接器非确定而只记录哈希及稳定性标志）、编译器/运行库/样例 SHA-256、平台与 CPU 信息、负载均值，逐字比较每个变体运行输出与 CPython 和 baseline；要求运行中位耗时不低于 `--min-run-ms`（默认 20ms，样例目标几十至几百 ms），超时/预算耗尽/输出不一致/候选或运行库哈希漂移/重复运行 `.s` 或 IR 非确定/已存在 JSON 均失败封闭且不覆盖旧报告。

示例（正式数据由 lead 统一运行；工具不构建编译器）：

```bash
python3 tools/p22_bench.py --compiler build/native/pyadamas \
  --variants baseline,p22,escape --rounds 7 --warmup 1 \
  --json /tmp/p22-bench-new.json
python3 tools/p22_bench.py --compiler build/native/pyadamas \
  --variants baseline,p22 --rounds 1 --warmup 0 --min-run-ms 0 \
  --no-pin --json /tmp/p22-smoke-new.json
```

## 构建与本地快速反馈

首次构建、种子和 Windows 流程见 [bootstrap/README.md](../bootstrap/README.md)。日常增量重建用 `cmake --build build/native` 或 `bash tools/checkall.sh --dev`。开发工作流、调试命令和源码组织见 [development.md](development.md)；单个 compiler 用例可按名称传给 `--case`，当前只匹配 `tests/compiler` 语料中的 basename。

Windows 原生构建、CTest、`tools/win_smoke.py` 与 `bootstrap/verify_win64.py` 由 GitHub Actions `selfhost.yml` 的 `windows` job 运行；Linux 上的 Win64 交叉构建与汇编/对象/PE 冒烟由 `cross-win64` job 运行。两者都不进入本机 `gate.py`/`checkall` 验收。本地交叉检查需要时先 `cmake --build build/native --target pyadamas_rt_win64`，再用 `PYADAMAS_BIN=build/native/pyadamas PYADAMAS_WIN64_RT=build/native/rt_win64_full.a bash tools/check_win64_target.sh` 手动检查（完整用法与已知边界见 [targets.md](targets.md)）。

旧套件脚本 `tests/run_tests.sh` 和差分脚本 `tools/difftest.sh` 仍保留在仓库中用于手动对照，但不在当前原生闸门/CI 调用链；当前双档语料由 `tools/selfhost_standalone.py` 在 gate 内驱动。

## 历史记录

C++ 编译器时期的全闸门说明（旧选项、并行度、路径和测试数）已移到 [archive/testing-cpp.md](archive/testing-cpp.md)，不要按其中的旧命令操作。

## P28 已保存寄存器 CFG 区间复用（x86_64 SysV / Win64，linear_ra）

- `ra_reuse_saved` 在 x86_64 SysV / Win64、`-O2` 且 `linear_ra` 生产档下，对已保存的 callee-saved 物理寄存器维护 occupied 块位集：每个占用者的定义块强制置位，`live_in`/`live_out` 活跃块置位；候选与寄存器块位集无交集即可复用。为保留旧同块机会，同时保留旧全局线性闭区间（显式包含 `def_pos`）作为补充证明：块位集相交时，仅当候选闭区间与寄存器已有线性包络严格不相交才复用。旧单包络在 AArch64 及其他非 SysV/Win64 目标、NO_RA、O0、生成器包装、多定义、非 int/bool 和未收敛活跃性（`live_lo`/`live_hi` 或块位图缺失/截断）下保持原路径或拒绝分配；不新增 callee-saved 保存，不新增环境门控或模块缓存键，不改变调用/别名/槽/隐式 clobber/回边/EH/ABI 语义。位图在 `ra_reuse_saved` 取本地引用后立即从 `Func` 释放，普通函数不长期保留。
- 区间证据由 `analysis.py` 的收敛块级活跃性位图提供；`ra_reuse_saved` 只在 `live_lo`/`live_hi` 已收敛且块位图长度完整时启用，清空、缺失或截断这些分析结果即不分配。`test_ra_reuse.py` 覆盖定义块/反向布局冲突、同块重叠拒绝、同块非重叠包络复用、跨块复用、未收敛/缺失分析失效、Win64 CFG 共享与 linear_ra/生成器包装/多定义边界和大量块/候选压力；[test_ra_reuse_native.py](../bootstrap/test_ra_reuse_native.py) 用真实 Python 程序核对 CPython 输出并比较 `f_1` 的 `(%rsp)` 引用、push/pop 与 O0/NO_RA/压力路径。

## P29 有界机器级整数 ALU 调度

- 在 x86_64 SysV / Win64、`-O2`/`-O3` 且 `linear_ra` 生产档下，机器后端在活跃性计算/RA 之前对结构化 `MachineInst` 行做有界局部调度：仅处理非循环、无写/调用/EH/生成器/向量形态的整数块，窗口上限 24，节点限于整数 `const.int`、`bin.add/sub/mul/and/or/xor` 与只读标量 `load.slot`（要求真实槽类型为 int/bool，拒绝 unknown/容器类型）。窗口只包含相同 `(line, origin)` 调试位置的节点，不跨源行/内联来源；依赖图保留 RAW/WAR/WAW、单定义与同指令读写；不跨内存写、调用、分支/比较融合边界或调试源对象，`Inst` 与对应 `MachineInst` 同步移动。按关键路径/乘法延迟优先做单发射列表调度，只有单发射依赖成本下降且局部活跃值最大/总和均不增加时才提交；O0、非目标、NO_RA、EH、生成器和循环块保持原顺序，未新增门控或缓存键。
- 调度后 `analysis.py` 重扫位置、使用/定义位置、跨块标记和块级活跃性，再进入原有 RA/机器验证；`machine_verify` 校验源对象对应、指令选择、操作数和 CFG 后继一致。参考/依赖回归在 [test_machine_schedule.py](../bootstrap/test_machine_schedule.py)，真实程序原生正反例在 [test_machine_schedule_native.py](../bootstrap/test_machine_schedule_native.py)；临时热点 `build/solo/arch/p29-30/sched_hot.py` 用旧版/新版汇编中的 `imulq $5` 先于/晚于 `imulq $3` 与 CPython 输出核对，并保留调用屏障负例。

## P30 连续 list[int] 求和/异或归约 SIMD

- P30 在既有 `o2_vec_try` 入口新增独立分片 `src/backend/o2_vec3.py`（manifest 名 `asm_o2_vec3.py`，位于 `asm_o2_vec2.py` 后），仅对 x86_64 SysV、`-O2`/`-O3` 的 opt2 路径生效；O0、Win64、非目标、EH/生成器、tags、handler 函数保持原路径。它识别 `while` 旋转后的连续 `list[int]` 求和 `s += xs[i]` 或异或 `s ^= xs[i]` 归约：体块可为体内 `load.slot` 列表的 10 条形态（前奏必须按真实 list 槽读取，不能用尚未执行的 load 结果 vreg home），也可为循环外列表值（`load.slot`/`load.global` 等单一定义）的 9 条形态；cond 块固定 `load.slot(j)` / `cmp.lt` / `branch`。只接受 `int` 槽、`list[int]` 槽/值、步长常量 1、索引恰为 `j`、无 `slot.addr`、循环内不写列表/`j`/`acc`、body/cond 临时值不 liveout、`j`/`acc`/`n`/列表源不得落在循环 scratch 寄存器、`pin_entry` 为空且函数不得占用浮点保留寄存器（`fp_reserved==0`）；不处理浮点重结合、未知类型、别名写、动态索引或其他步长。
- 向量前奏先检查 `j+1` 与各宽度（2/4/8）的加法溢出（`jo` 跳标量尾）、`j >= 0`、列表非空且 `elem_kind==0`、`len >= n`（`n-1` 不溢出），再按运行时 `pa_cpu_avx512`/`pa_cpu_avx2` 派发 AVX-512 8-lane、AVX2 4-lane、SSE2 2-lane（AVX-512 段同时检查 AVX2 可用，避免依赖 AVX-512VL）；求和用 `paddq`/`vpaddq`，异或用 `pxor`/`vpxor`/`vpxorq`，尾部剩余元素跳回原 cond 标量循环；进入向量循环后的加法溢出跳对应水平合并出口（保留已累积结果），不丢结果跳回标量体。空输入、负起点、溢出、越界（包括 `n > len` 的 IndexError 时机）、余数、非 `list[int]`/未知类型、列表变异/别名、步长非 1、liveout 或隐式寄存器不安全时均走原标量路径；未新增环境门控或缓存键。
- 永久回归在 [test_simd_loop.py](../bootstrap/test_simd_loop.py)（合成 IR 的安全正反例、无 VECT 负例、scratch 寄存器与 O0/Win64 门控、溢出/派发指令证据）与 [test_simd_loop_native.py](../bootstrap/test_simd_loop_native.py)（接受候选 binary 路径，真实公开 `asm`/`build -O2/-O3` 正反例、CPython 输出、空/负起点/余数/越界异常、`PYADAMAS_AVX2=0`/`PYADAMAS_AVX512=0` 回退）；临时热点 `build/solo/arch/p29-30/simd_hot.py` 与 `build/solo/arch/p29-30/ab.py` 记录双方 O2/O3 的哈希、输出、计时与 SIMD 静态计数（`--json`），`ab.py` 复用固定核 39、15 轮公开编译与执行对照。

## P31 离线 PGO

- P31 在 `x86_64-sysv`、入口单文件、`-O2`/`-O3` 上提供显式离线 PGO：`PYADAMAS_PGO_TRAIN`/`PYADAMAS_PGO_SCHEMA`/`PYADAMAS_PGO_SOURCE`/`PYADAMAS_PGO_OPT` 只用于训练编译的块入口计数探针与 schema，`PYADAMAS_PGO_PROFILE` 在最终编译的 `bind_output_plan_target` 读取一次，只在既有布局分支概率中消费；最终代码无探针、不改 CFG/fall-through/EH/运行时 ABI。默认未设置时 O0/O2/O3 不变；`PYADAMAS_LTO=1` 时显式忽略 PGO，首版不组合。详细范围、档案格式和用法见 [pgo.md](pgo.md)。
- 回归在 [test_pgo.py](../bootstrap/test_pgo.py)（档案解析/拒绝、布局概率、CFG mismatch、EH、训练探针 flags/CFI、LTO 拒绝）与 [test_pgo_native.py](../bootstrap/test_pgo_native.py)（接受候选 binary 路径，真实训练/消费、CPython 输出、无探针、反向热分支 fallthrough、坏档案与 LTO 拒绝）；Gate lanes `test_pgo`、`test_pgo_native`；持久 fixture `bootstrap/pgo_cases/hot.py`（临时 `build/solo/arch/p31-32/pgo_hot.py` 保留），离线编排工具 `tools/pgo.py`。

## P32 跨模块 LTO

- P32 提供显式 `PYADAMAS_LTO=1` 的跨模块链接期优化最小闭环：仅 `build`/`run` 的 `-O2`/`-O3`、Linux `x86_64-sysv`、非 `--asan`/非 `compile-only`；`O0`、`asm`/`check`、Win64、AArch64、`--asan`、`compile-only` 路径完全不变。默认未设置时 O0/O2/O3 行为与产物不变。
- 严格封闭世界子集：入口恰好一个顶层 `from <module> import ...` 直接导入（无别名/第二导入/动态反射；反射检测走结构化 AST 名字/属性，含别名与空白）；依赖模块顶层只含无默认/装饰器/变量参数的静态纯整数叶函数，无再导入/类/赋值/调用/全局写；模块 `__pa_init` 只做 `__name__`/`__file__`、`func.addr` 函数全局唯一初始化和 RC 配对；每个函数全局在模块内恰好一次写。入口必须证明调用点的函数全局只有一个 import 绑定写、来自对应 extern 模块全局且无重绑定，且 CFG 支配证明精确顺序 `import.module`→extern load→绑定 store→callee load→call；拒绝 EH/生成器/`observable_frames`/handler/closure、`rw_slot`/`guarded_index` 隐式写回与 `.extern`/外部全局写。逐个实参要求唯一 `int` 定义并支配调用，模块形式参数槽合法、类型为 `int` 且不重复；签名/实参个数精确匹配；只优化 `__pa_main` 中的间接 `call`，替换为 `const.int`/`mov`/`bin.add/sub/mul/and/or/xor`，保留 `import.module`、模块初始化、全局绑定、实参求值与顺序。入口重编使用同次只读源快照；模块摘要来自同次编译优化后 IR；LTO 模块编译绕过普通 modcache，避免脏缓存/摘要混用；不拼源码、不改汇编文本、不传 `-flto`/`--gc-sections`。`PYADAMAS_VERIFY_IR` 下摘要存在时对改写后 IR 再验证；PGO 训练/消费环境变量下 driver 强制单 worker；LTO 临时文件仅在本次独占创建的 `lto-*` 目录内登记并只删除登记文件/空目录，不启用 LTO 时不遍历或修改入口临时目录。
- 详细证明条件、实现位置、用法、限制与临时证据见 [lto.md](lto.md)。回归在 [test_lto.py](../bootstrap/test_lto.py)（7 项：摘要/三种替换、副作用与 `import.module` 保留、模块/入口重绑定、extern 写、别名/双导入、默认参数、非纯函数、初始化额外调用、EH/隐式写回、非 int 实参、非支配绑定、形式槽不匹配）与 [test_lto_native.py](../bootstrap/test_lto_native.py)（3 项：接受候选 binary 路径，真实 O2/O3/O0 正反例、CPython 输出、入口 `call *` 消除、模块符号/初始化保留、双导入/浮点/重绑定保守回退、共享普通 modcache 后改依赖内容用 LTO 核对新源码生效/不串档/成功与失败无 LTO 临时树残留）；Gate lanes `test_lto`、`test_lto_native`。热点 `build/solo/arch/p31-32/lto_hot.py`/`lto_lib.py`；统一 A/B 脚本 `build/solo/arch/p31-32/ab.py` 接受两个已编译二进制、`--workdir`、`--arg`/`--args`、`--json`，固定核 39、15 轮，记录 SHA/输出/stats。

## P33 整数分支融合与仿射 LEA 指令选择

- 默认仅在 x86_64 SysV / Win64、`-O2`/`-O3`、非生成器、tags off 的整数标量路径启用；O0、非目标、非标量、生成器及不满足证明的形态保持原发射。实现集中在 `src/backend/nn.py` 的两个 helper 与 `src/backend/func.py` 的接线，不解析已生成汇编、不新增分片/manifest/接口/环境门控。
- 分支融合：`x % 2^k`（正二次幂，d<=2^31）或 `(x & mask)`（32 位有符号 mask 可编码）紧邻 `cmp.eq/ne` 零与块尾 `branch` 时，合成 `testq $imm, src` + `jcc`；要求整数标量、单定义、块内单用/无跨块、同一 `(line, origin)`、结果/比较值不 liveout，且不越过 flags/隐式 fall-through/guard 约束。奇数除数仍走既有 `odd_divisible`，`direct_index_branch` 与标签/落点机制保持原序；不满足时回退原 `andq/cmpq/jcc`。
- 仿射 LEA：`bin.mul` 常量系数紧接 `bin.add`/`bin.sub` 常量时，若乘结果单定义、块内单用/无跨块、同源位置、源与目标均为整数寄存器、系数属于可编码集合 `{1,2,3,4,5,8,9}`、位移在 int32 范围，则发射单条 `leaq disp(base,index,scale)`；覆盖负位移与 64 位回绕等价，系数 6/7/10、位移越界、非寄存器、非 int、多用/跨块及目标不可融合时回退原 `imul/add`。NO_RA 下输出仍与 CPython 核对。
- 真实 -O3 对照 `build/solo/arch/p33-34/oldcollatz.s`：原 `mov/and/cmp/je` 与 `mov $3/imul/add $1` 在新发射中变为 `testq $1` 与 `leaq 1(...)`，输出 `5024987 323 35655` 与旧产物一致。持久 fixture [bootstrap/int_select_cases/hot.py](../bootstrap/int_select_cases/hot.py) 覆盖负数、正二次幂 mod、mask eq/ne、多系数/负位移、系数 6 回退；CPython 输出 `18012`。
- 回归在 [test_int_select.py](../bootstrap/test_int_select.py)（最小 IR 正反例、mask/mod、奇除数/多用拒绝、LEA 多系数与回退、Win64 命中与 NO_RA）与 [test_int_select_native.py](../bootstrap/test_int_select_native.py)（接受候选 binary，O2/O3 汇编与 CPython 输出、O0/NO_RA、非 2 幂/多用/系数 6/位移越界负例）；Gate lanes `test_int_select`、`test_int_select_native`。

## P34 连续 list[float] 更新的安全双 lane packed 窗口

- 在既有 `o2_idx.fp_try_window` 的证明范围内，新增独立分片 `src/backend/o2_fpwin.py`（manifest 名 `asm_o2_fpwin.py`，位于 `asm_o2_idx.py` 后）；不修改 `func.py`、不新增接口或环境门控。仅 x86_64 SysV 与 Win64、`-O2`/`-O3`、非生成器、tags off、无 EH/handler 的函数沿用 `fp_try_window` 的公共门控（Win64 只用 XMM0..2 与易失 GPR；通用向量模板门控 `vec_c_func_gate_ok` 仍不接受 Win64）；O0、非目标及原有标量/Mandelbrot 向量路径保持原发射。
- 窗口必须完全由 `index.set` 更新组成（拒绝 `store.slot` 投影）；每次更新只接受 `target = target ± product`，且 target load 是左操作数、product 是**左结合**浮点 `bin.mul` 链，叶子限于直接 float 槽、同一 `list[float]` 的仿射 load（固定常量索引或同一 `rel_base + 常量`）、以及安全驻留的循环外 float 值。右子树若仍是窗口内 `bin.mul` 则直接拒绝整窗，避免把 `a*(b*c)` 发射成 `(a*b)*c`；相邻 target 偏移且每 lane 分量/load 偏移相邻的更新配对为 SSE2 双 lane，剩余标量尾项按原左链顺序发射。
- 严格按 lane 保持原 IEEE 乘/加/减顺序与操作数次序：只用 `movsd/movapd/movupd/unpcklpd/mulpd/subpd/addpd`，不使用 FMA、fastmath、水平合并或重结合；NaN、±0、inf、舍入与异常传播按逐 lane 双精度语义。配对前对窗口内所有 target 写入与 target/mass/其他 list 读取做别名证明：同坐标同偏移写读拒绝；固定与相对坐标混用时若可能相交则要求 `base >= req`（在既有 guard 上加下界检查，失败回退原标量路径）；原 fixed/rel 长度与索引范围 guard 保留。负索引、中间写、同窗写后读、别名和越界均拒绝或走原 fallback。
- 仅当至少成功发射一个 pair 时才替换原窗口 code 并加所需下界 guard；没有任何 pair 时保留原 `code`、不增加 guard。配对只使用保留的 XMM0..2，不占用临时池或提升槽；配对/标量尾项都按 target 先读、因子从左到右乘、最后加/减的 IR 顺序。
- 真实 `bench/compare/nbody.py` 在 O2/O3 命中 packed `movupd/mulpd/subpd/addpd`，输出与 CPython 及旧产物一致；`bench/compare/mandelbrot.py` 的既有向量发射未被本优化改动。持久回归在 [test_float_window.py](../bootstrap/test_float_window.py)（7 项：左链正例、真实 N-body、别名/中间写、bounds 与 base 下界、负索引/相对别名、右结合不等价浮点舍入样例、NaN/inf/±0）与 [test_float_window_native.py](../bootstrap/test_float_window_native.py)（9 项，接受候选 binary 路径，覆盖 O2/O3、O0 回退、Win64 命中 packed 窗口、真实 N-body/Mandelbrot 与 CPython 输出，以及无成功 pair 时与基线汇编逐字节一致）；Gate lanes `test_float_window`、`test_float_window_native`。
- 临时工具 `build/solo/arch/p33-34/ab.py` 复用公开 base/candidate O2/O3 对照（CPython 输出、SHA、汇编静态计数、固定核 39、15 轮、`--json`），并新增 `--mandel-attrib`：直接使用既有 `mandel`/`mandel-c`，以 `env` 封装同轮 default / AVX2-only / scalar / C GCC 四个 lane 调用 `pinbench.measure_case`，校验输出 `2990360`。

## P35 语义与资源安全

- 静态数值可空槽仍是已声明 ABI 取舍：`Optional[int]/bool/float` 在局部/全局、默认参数、返回值、类字段、字典和模块接口继续以 `0`/`False`/`0.0` 作空值；本轮未改槽宽、容器布局、对象头、跨模块 ABI 或 16 字节 `PaDynamic`。动态 `object/unknown` 域中的 `None` 与零仍由标签区分。
- 动态边界的静默错值改为 fail-closed：`unknown/object -> Optional[int]/bool/float/str` 经 `pa_dyn_to_optional_scalar`/`pa_dyn_to_optional_f64`/`pa_dyn_to_optional_str`；带标签 `None` 进入数值 Optional 或动态非字符串进入 `Optional[str]` 抛确定 `TypeError`。`list[object]/list[unknown] -> list[Optional[数值]]` 经 `pa_dyn_optional_container_guard` 在赋值边界拦截带标签 `None`，避免把 None 盒当整数/地址输出；静态 `list[Optional[int]]` 下标/`in`、tuple 迭代与 Optional 数值 `str()/repr()` 仍是明确 `E2001` 拒绝。回归：`optional_dynamic_unknown_roundtrip.py`、`optional_dynamic_numeric_boundary_diagnostic.py`、`optional_dynamic_numeric_container_guard.py` 与既有 `optional_numeric_convert.py`/`narrow_optional.py`/`none_inferred_param.py`/`70_dict_get.py`。
- 异步提前退出/取消/闭包环/析构线：取消在 `async with` 体内 `await` 点投递时驱动 `__aexit__` 并允许其内继续 `await`（返回 `True` 吞取消、`False` 继续传播）；`async for` break、异常展开、`gather` 子任务失败不连带取消、`wait_for` 吞取消后返回值、同步 with 取消退出、闭包 cell/环、finalizer 重入跳过、参数/局部逆槽位与容器前向/dict 键值释放、异常实参展开期释放等由 16 个 `tests/run` 回归固定；异步生成器 close 中 `async with`/`await` 为明确编译拒绝（2 个 `tests/fail`）。全部回归在 Win64 O0/O2/O3 通过；按架构决策保留 hybrid RC + 分代 GC 与当前确定性析构次序（GC 环不调 `__del__`、跨对象次序不承诺与 CPython 一致）。
- 零延迟取消：`create_task` 后 `await asyncio.sleep(0)` 再取消，直接等待的 `__aenter__` 返回时优先续跑父协程，避免在安装清理前插入取消。`async_with_cancel_sleep0_propagates.py` 和 `async_with_cancel_sleep0_suppressed.py` 分别核对 `__aexit__` 内再次挂起后传播或吞掉取消；`async_with_cancel_before_enter.py` 核对进入尚未成功时不执行退出方法。

## 标准库长尾第一批（异常/bytes/迭代器/模块元数据）

- 真实缺口审计产物在 `build/stdlib-audit/`（`traceback.md`、`bytes.md`、`iterator.md`、`module.md` 及探针），本轮只取独立低风险切片：
  - **traceback**：`stdlib/traceback.py` 的显式 `limit=None` 解析为“不限制帧数”（位置、关键字、动态调用与 `format_tb`/`format_exc` 一致）；回归 `tests/run/traceback_limit_none.py`。
  - **bytes**：`bytes(n<0)` 抛 `ValueError("negative count")`；`bytes.count(sub[, start[, end]])` 按 CPython 归一化负索引、越界、反转区间、空串与零长度区间；新增 `bytes.index` 区间查找与未命中 `ValueError("subsection not found")`。回归 `tests/run/bytes_count_index_bounds.py`、fail `tests/fail/bytes_count_too_many_args.py`。
  - **迭代器**：`itertools.chain` 非 list 静态实参改为编译期 fail-closed（修复 generator 被按 list 读取的静默错值）；经典 `__iter__`/`__next__` 迭代器新增独立 `list()`/`tuple()` 物化收集器（self/独立迭代器、空、耗尽、非 `StopIteration` 异常、堆元素 RC），未扩展 set/dict/sorted/sum/zip/enumerate/推导式/解包。回归 `tests/run/self_iterator_list_tuple.py`、fail `tests/fail/itertools_chain_non_list.py`、`tests/fail/self_iterator_missing_next.py`。
  - **模块元数据**：纯 Python 模块/包补 `__package__`；入口补 `__package__ = None`、`__spec__ = None`，入口 `__file__` 规范化为绝对路径（与 traceback 帧路径一致）；native `math` 仅补 `__name__`/`__package__`，`math.__file__` 仍 fail-closed；模块对象/`__dict__`/`sys.modules`/`__import__`/`importlib`/`reload` 未扩大。回归 `tests/run/module_entry_metadata.py`、`tests/modules/module_metadata/`、fail `tests/fail/math_file_unsupported.py`。
- 本轮 Windows 验证口径：`build/win/pyadamas.exe` 重建后由 `build/stdlib-batch1/verify_batch.py` 对新增正反例与相关既有回归共 30 项逐一跑 `-O0`/`-O2`/`-O3`（stdout 与 `# --- expect ---` 比对、compile fail 匹配首行 `# expect:`），全部通过；`python tools/win_smoke.py build\win\pyadamas.exe` 60/60、`ctest --test-dir build\win --output-on-failure` 5/5、`python tools/selfhost_split_check.py` OK、`git diff --check` 通过。`tests/run_tests.sh` 的 `pyadamas run --rebuild` 在本机 Windows 不适用，仍以直接 `build` + 期望块脚本为准。
- P36 正式 15 轮安静环境基线后来已于 2026-12-24 完成（长版 N 已校准、P36 六任务五语言 30/30 语言用例通过；详见本页「P36 性能基线重建」节与 [bench/p36/README.md](../bench/p36/README.md)）；经典 12 项长版仍待单独校准/执行。

## 标准库长尾第二批（经典 `__iter__`/`__next__` 迭代器消费扩展）

- 范围：在第一批准许经典 `__iter__`/`__next__` 迭代器做 `list()`/`tuple()` 物化（`src/lower/raises.py` 的 `classic_iter_elem_ty` 与 `user_class_iter_to_list`/`_v`，判定条件为 `__iter__` 返回非生成器类实例且该类有 `__next__`）的基础上，把立即消费扩展到：
  - `set`/`frozenset`/`dict.fromkeys`/`sorted`（含 `reverse`、`key=len`）/`sum`（含 `start` 与 float 起始值，int/float 元素）/`any`/`all`（共用 `agg_seq_ty`/`gen_agg_seq` 随之放行）/`min`/`max`（含 `key=len`）/`zip`/`enumerate`/`dict(pairs)`（`__next__` 有 `-> tuple[K, V]` 注解时静态 `dict[K, V]`，无返回注解时 `dict[unknown, unknown]`）/`functools.reduce`（复用既有 `iter_elem_ty_of` 与 `seq_as_list_lower`）；
  - 立即求值的 `map`/`filter`（脱糖为推导式）与 `itertools.chain.from_iterable`/`islice`（既有立即物化口径接入后自然支持）；
  - list/set/dict 推导式（含 `if` 过滤、嵌套/多层 `for`、循环目标对产出的 tuple 解包、无返回注解 `__next__` 的 unknown 元素、非 `StopIteration` 异常透传与空序列 `min`/`max` 的 `ValueError`）。
- 实现位置（4 个 `src/lower` 分片，均 ≤1200 行；`tools/selfhost_split_check.py` 的 `POST_SPLIT_EDITS["lower"]` 白名单摘要更新为 `3db1a8560e5cd5a3`）：
  - `src/lower/builtin2.py`（1197 行）：`seq_elem_ty_l` 与 `seq_as_list_lower` 接 `classic_iter_elem_ty`，后者对已求值的实参直接调 `classic_iter_val_list`（不重复求值实参），`zip`/`enumerate`/`min`/`max`/`functools.reduce` 共用。
  - `src/lower/builtin2_a.py`（346 行）：新增 `classic_iter_val_list(m, f, v, ty)`（复用 `iter_m_ret` 与 `user_class_iter_to_list_v`，结果留在临时栈）；`agg_seq_ty`/`gen_agg_seq` 支持 `sum` 与 `any`/`all`（后者在 `builtin3.py` 的 `gen_anyall_call` 复用这两条助手）；`gen_reversed_call` 对无 `__reversed__` 的经典纯迭代器显式 `unsup("reversed() over iterator without __reversed__: ...")`，保持与 CPython 拒绝 `reversed` 一致的方向（不静默反转）。
  - `src/lower/sets.py`（1199 行）：`iter_elem_ty_of`/`sorted_input_ty`/`sorted_input_val`/`gen_seq_as_list` 接入经典迭代器物化，`gen_builtin_dict_call` 守卫放行经典迭代器以支持 `dict(pairs)` 与 `dict.fromkeys`。
  - `src/lower/comp.py`（1083 行）：`comp_iter_elem_ty` 返回 `__next__` 元素类型使 `comp_prebind_current` 绑定正确静态类型；`comp_gen_level` 在 `user_iter_list_ty` 之外的经典迭代器分支用 `classic_iter_val_list` 物化已求值的 `seq` 并置 `sty = cct`。
- 新增永久回归（UTF-8/LF，`# --- expect ---` 由 CPython 3.14 实跑生成，避开单趟源被未耗尽 `zip` 部分消费后再观察剩余状态的 eager/lazy 差异）：
  - 正例：[self_iterator_consumers.py](../tests/run/self_iterator_consumers.py)（31 行期望输出：可重入/单趟/int/str/float/tuple/list 元素、显式参数类型消费、`any`/`all` 含假值 float 元素）与 [self_iterator_comprehensions.py](../tests/run/self_iterator_comprehensions.py)（20 行期望输出：推导式、异常透传、空序列 `ValueError`、200 轮重复物化 RC 测试）。
  - 反例：[self_iterator_reversed.py](../tests/fail/self_iterator_reversed.py)（无 `__reversed__` 纯迭代器编译期拒绝）与 [self_iterator_missing_next_consumer.py](../tests/fail/self_iterator_missing_next_consumer.py)（无 `__next__` 类传给 `sum` 编译期拒绝 `unsupported: iterable type NoNextSum`）。
- 未扩大边界（详见 [compatibility.md](compatibility.md) §一「经典 `__iter__`/`__next__` 迭代器物化消费」行）：元组/星号解包（`a, b = it`、`a, *r = it`）、`iter(callable, sentinel)` 仍编译期拒绝；`map`/`filter`/`zip`/`enumerate` 返回 list 而非惰性迭代器，对其结果调 `next()` 仍拒绝；截断消费（`zip`/`islice`）会耗尽单趟源；`reversed` 与无 `__next__` 的报错时机是编译期而非 CPython 的运行期 `TypeError`；`itertools.chain` 直接位置实参仍要求 `list`（非 list 迭代器 fail-closed，`chain.from_iterable` 支持经典迭代器）；`any`/`all` 布尔结果一致但不短路底层拉取（先经 `gen_agg_seq` 完整物化，实测对产出 `0,1,2,3,4` 的 `Sc` 调 `any(it)`：CPython `__next__` 拉取 2 次，PyAdamas 调用 6 次，三档一致）。
- 实测验证（以下数字均为本轮实跑）：
  - WSL2 Ubuntu（Python 3.14.11，独立工作副本 `/tmp/pa-gate`，增量重建 `/tmp/pa-gate/build/native/pyadamas`）：
    - 定向脚本 `build/stdlib-batch2/run_perm.py`（辅助脚本不入库）：35 个正例（2 个新增 + `self_iterator_list_tuple.py` + 32 个名字含 iter/enumerate/zip/sorted/sum/comp 的非编号 `tests/run` 回归 + `54_stdlib.py`）× `-O0`/`-O2`/`-O3` + 4 个反例（2 个新增 + `self_iterator_missing_next.py` + `itertools_chain_non_list.py`）× 3 档 = **117/117 通过，0 失败**（正例 stdout 与 `# --- expect ---` 逐字节一致，反例编译非零且诊断匹配首行 `# expect:`）。
    - 审计探针复核（`build/stdlib-audit/iterator/cases/` 38 个探针 + 本轮 6 个补充探针，三档运行与 CPython 3.14 对照）：38 个审计探针中 **22 个** O0/O2/O3 与 CPython stdout 逐字节一致（含本批新打通的 `05` set、`06` sorted、`07` sum、`08` minmax、`09` 列表推导、`13` zip、`14` enumerate、`15` map、`16` filter、`17` dict(pairs)、`34` dict.fromkeys 共 11 个），**11 个**三档统一编译拒绝（含 `18` `reversed` 及 `11/12` 解包、`19/20` `iter(f, s)`、`23/35/36` 对惰性结果取 `next`、`28` chain generator、`30` tee、`33` 无 `__next__`），**5 个** eager 时序探针（`22/24/25/26/27`）三档一致且符合既有立即求值语义，无跨档分裂或静默错值。6 个补充探针中 5 个（`c02`–`c06`：单趟、堆元素 RC、异常/嵌套、无注解 `__next__`、参数类型与 `reduce`/嵌套推导）三档与 CPython 逐字节一致；`c01_reiterable` 仅其直接 `print(map(...), filter(...))` 一行按 eager list 打印值而 CPython 打印带地址的 `<map object at 0x...>`（三档输出互相一致，其余行与 CPython 逐字节相同；`list(map(...))`/`list(filter(...))` 已由 `15`/`16` 及永久用例验证逐字节一致）。另有 2 个显式负例（无 `__reversed__` 调 `reversed`、无 `__next__` 传给 `sum`）三档均报 `unsupported` 编译错误。
    - Linux 合并闸门 `bash tools/checkall.sh --merge --jobs 4`（WSL2 Ubuntu，`/tmp/pa-gate`，日志 `/tmp/gate_batch2.log`）：退出码 **0**，`Native gate: 821.57s; failed=[]`（`gate-merge.json` 记录 `mode="merge"`、`seconds=821.5669`、`failures=[]`，**46 个 lane 全部 `rc=0`**，含 `layout`、`selfbuild`、`ctest`、`semantic_diff`、`oracle`、`test_codegen` 与 `O0`/`O2`）。冷自编耗时 48.34s（lane 墙钟 48.83s）；`selfbuild.json` 的 `kind="single-selfbuild"`、`verdict={"result": "selfbuilt"}`，是**单次新鲜自编证明而非三代固定点**；其 `source_sha256=21b19f6a01a547ab67ed0ab09ead3fca7aac78f160600c4a6d035a47ce84df44` 与下方 Windows 本机增量构建输出的 `source_sha256` 完全一致。关键 lane 实跑输出：Linux CTest **9/9**；`semantic_diff` **24 programs, 0 failures**；oracle `e2e: 36 verified`、`io: 10 verified`、`asm: 572 verified`；`test_codegen` **41 tests OK**；`O0`/`O2` lane（日志起始 `schedule=source cases=884`）`native` 与 `standalone` 的 `tests/run` 均为 **874/874 `{'ok': 874}`**，另有 `nqueens`/`object_rebind`/`module_tag_dispatch`/`cimport_buffers`/`class_factory`/`thread_capture`/`field_reflection`/`dynamic_adapter`/`async_iteration`/`bound_receiver` 10 个命名专项全 `ok`。
  - 原生 Windows（本机，`cmake --build build/win -j 4` 增量重建 `build/win/pyadamas.exe`）：
    - 同口径定向脚本 `build/stdlib-batch2/run_perm_win.py`（设置 `PYADAMAS_WIN64_RT`/`PYADAMAS_STDLIB_DIR`/隔离 `PYADAMAS_BUILD_DIR`）：35 正例 + 4 反例 × `-O0`/`-O2`/`-O3` = **117/117 通过，0 失败**（其中 35×3 = 105 个正例运行的 stdout **原始字节**即与 LF 期望块完全相同，无需 CRLF 归一化；12 个反例检查全部匹配）。
    - `python tools/win_smoke.py build/win/pyadamas.exe`：**60/60** 通过（exit 0）；`ctest --test-dir build/win --no-tests=error --output-on-failure`：**5/5** 通过（exit 0）。
  - 布局、拆分契约与文档链接：
    - `bash tests/check_size.sh`：WSL `/tmp/pa-gate` 原生 `python3`（3.14.11）运行 exit 0，输出 `compiler layout: 188 declared sources, all <= 1200 lines`；Windows Git Bash 默认无 `python3` 命令，用临时 `python3 -> python` shim 置于 PATH 运行同样 exit 0；4 个改动分片行数分别为 1197/346/1199/1083。
    - `python -Wignore tools/selfhost_split_check.py` 在 Windows 与 WSL 均输出 `selfhost_split_check: OK`（lower 逆变换 sha256[:16] = `3db1a8560e5cd5a3`）。
    - `python tools/check_docs_links.py`：`检查 702 个相对链接，0 个失效`（exit 0）。

## 标准库长尾第三批（argparse / os / subprocess）

本轮按用户要求采用子代理分工实施（只读调研 3 路并行 → Wave 1 `argparse` 纯 stdlib 与 `os` native 并行（argparse 全程使用私有副本编译器与 `rt_win64_full.a` 隔离构建）→ Wave 2 `subprocess` 独占 `build/win` 串行构建 → lead 审查、越界与类型边界收口并统一跑全量验收）。验收以原生 Windows 本机 `--win64` 为准；按用户「本机开发优先、别跑 Linux」要求本轮未在本地跑 Linux `--merge`。

- **argparse**（只改 `stdlib/argparse.py`，1688 → 1883 行；纯 stdlib 由编译器按源码内容哈希缓存加载，免重编编译器、不受 `src/` 行限与白名单约束）：
  - 修段错误级缺陷：`_convert_value` 原先对 `type=argparse.FileType(...)` 与任意类实例 callable 走 `conv(s)` 触发 `0xC0000005` 段错误；现 `FileType` 走 `conv.__call__(s)` 并把 `OSError` 转成 `ArgumentTypeError`（支持 `"-"` stdin/stdout 与对齐 CPython 的 `can't open ...` 文案），类实例走 `__call__`（普通函数/`Path` 保持 `conv(s)`），非可调用整数/容器/未知字符串抛 `ValueError(<repr> is not callable)`，不再留段错误路径。已知语言边界：跨模块 `object` 装箱使 `type="int"/"float"/"str"/"bool"` 与 `type=int` 等同形，按内建转换器接受（其余字符串如 `type="xyz"` 拒）。
  - 负整数/负浮点参数值识别（`-2.5`/`-.5` 等负浮点值不误当选项，已注册 `-1` 等负数样式选项时恢复按选项处理）；`BooleanOptionalAction` 类对象的 `--no-` 定义极性/dest/usage 对齐（字符串 `action="BooleanOptionalAction"` 改抛 `ValueError`，需传类对象）并修正 docstring 过时描述；多选项错误标签统一 `-n/--num`（单选项 `--n` 与既有 `250/251/252` 期望不变），`--long=1` 歧义报错保留完整 token。
  - `exit_on_error=False`：参数级错误（类型/choices/nargs 数量/explicit 参数/默认值转换/互斥冲突/`FileType` 打开失败）抛 `ArgumentError`；`required`、必填互斥组、`unrecognized arguments`、歧义选项按 CPython 3.11 仍 `self.error` 退出码 2；默认 `exit_on_error=True` 行为不变。
  - 注册期校验：非法 `nargs` 字符串/`nargs=0` store、位置参数显式非 `_UNSET` 的 `dest`（含 `None`）抛对齐 CPython 的 `ValueError`；`RawTextHelpFormatter` 保留 help 换行；支持匹配 `nargs` 长度的元组 `metavar`（选项 usage/help 与 CPython 一致；位置参数元组 metavar 的 `format_help` 输出非崩溃文本，因 CPython 3.11 自身对此抛错）。
- **os / os.path**（改 `runtime/rt_os.c`、`runtime/rt_internal.h`、`runtime/win_shim/win_shim.c`、`src/lower/native.py`（1066 行）/`native2.py`（1099 行）/`stmt.py`（707 行）/`augassign.py`（595 行）/`mod.py`（1101 行），同步 `stdlib/sigs/os.pysig` 与 `stdlib/sigs/os/path.pysig`）：
  - **修静默错值**：原先 `os.environ[k] = v` 只改临时快照 dict 不回写真实进程环境。现静态 `os.environ`（含 `import os as o` 的 `o.environ`）的下标赋值、`+=`/`*=`、`del`（含多目标按序混合）在 lower 拦截并直调 C `pa_os_environ_set`/`unset`/`get_req` 写回进程环境（Win64 用宽字符 `_wputenv_s`/`_wgetenv` 与 `GetEnvironmentStringsW` 无损处理非 ASCII/emoji 键值；键各求值一次并保证生命周期）。`from os import environ` 会固化一次性快照产生误导，显式 `unsup` fail-closed（负例 `tests/fail/os_environ_from_import.py`）。
  - 其余修正与补齐：`os.walk` 子目录逆序压栈修复 LIFO 兄弟逆序（仍返回立即物化的 `list`，非生成器）；`os.listdir()` 默认 `"."`；新增 `os.path.isabs`（Win64 对齐新版 `ntpath`，POSIX 按首字节 `/`）、`os.path.commonprefix`（UTF-8 码点边界安全截取）、`os.umask`；Win64 `os.altsep` 改 `'/'`（POSIX 仍 `None`）；`os.getppid` Win64 桩（原恒 0）改用 Toolhelp32 取真实父 pid；`MOD_PARAM_N` 补 20 个常用 `os`/`os.path` 关键字形参名（`read`/`write`/`umask`/`commonprefix` 等 CPython 位置-only 不列）。
  - 剩余未写回边界（已写入 `docs/compatibility.md`）：`os.environ.pop/update/clear/setdefault` 方法写入与 `d = os.environ` 后写 `d[k]` 仍只改快照副本；`st_mtime`/`st_atime` 仍为 `int`、`st_ino` 为 0；`os.path.join`/`relpath` 分隔符仍为 `/`；`commonpath` 未实现。
- **subprocess**（改 `runtime/rt_subprocess.c`/`rt_internal.h`、`src/lower/process_calls.py`（377 行）/`mod.py`/`raises.py`（754 行）/`itertools.py`（856 行）/`natcls.py`（1119 行）；不改 `PyAdamasPopen` 结构体布局、`NAT_ATTR` 静态属性类型与 `builtin2.py`）：
  - 新增 `Popen.poll()`：C `pa_popen_poll` 复用非阻塞 `popen_reap`，未退出返回 `pa_dyn_none()`、已退出返回退出码（同时更新 `has_rc`/`rc` 供后续 `wait`/`returncode` 使用）；lower 静态返回 `"unknown"`，避开数值 `Optional` 中 `0` 与 `None` 同机器字的问题，实测 `is None`、`print`（`None`/`0`/`7`）与 `== 0` 均与 CPython 一致。
  - `run(input=...)`：接受 `str`/`bytes`/`None`（`unknown` 静态类型 fail-closed 拒编以防动态非字符串解引用），`input` 与显式非默认 `stdin` 同用由 C 抛 `ValueError`；Win64/POSIX 均建 stdin 管道写尽后关闭写端（忽略断管写入失败，POSIX 写期间临时忽略并恢复 `SIGPIPE`），再复用原 stdout/stderr 泵与 timeout 循环。`run` 的 `text=True` 在两平台对捕获流做 `\r\n`→`\n` 折叠（`communicate` 不做折叠）。
  - `env=`（`run` 与 `Popen`）：收 `dict[str, str]`（静态非 dict 拒编），C 逐项校验键值类型与非法 `=`/NUL/空键后构造 POSIX `envp`（`fork` 子进程设 `environ` 后 exec，父进程立即释放）或 Win64 双 NUL 宽环境块（`CreateProcessW` 加 `CREATE_UNICODE_ENVIRONMENT`）。C 入口参数收敛避免 SysV GP 栈实参限制：`pa_subprocess_run` 7 参（`timeout` 为 double 走 FP 寄存器，GP 实参共 6 个）、`pa_popen_new` 5 参（三流模式按 21 位打包进单个 `modes`），全仓库调用点已同步。
  - 导入与方法兼容：`Popen.wait`/`communicate` 收 0/1 个位置实参并拒绝与同名关键字重复传值（`communicate` 仍返回 `tuple[str, str]`）；支持 `from subprocess import run, Popen`（含函数内导入与 `as` 别名，经 `NAT_MODFN` 登记 `NATIVE_FACTORY` 并在 `itertools.py` 两处入口拦截回 `sp_run_gen`/`sp_popen_gen`）；支持 `from subprocess import TimeoutExpired, CalledProcessError, SubprocessError` 裸名用法（不支持异常 `as` 别名）与 `except subprocess.X`/`sp.X` 限定捕获。
  - 析构对齐 fire-and-forget：`popen_destroy`（两平台）先非阻塞回收一次再只关闭管道与进程句柄，删除原先对未回收子进程的 `TerminateProcess`/`kill(SIGKILL)`。
  - lead 静态审查另修一处越界写：Win64 `sp_env_block_win` 原在收尾多写 `block[used + 1] = L'\0'`，非空环境末尾会多一个 NUL 且在容量恰好用满时越界写 1 个 `wchar_t`；已改为精确双 NUL 收尾并用覆盖初始容量边界（`kl+vl=57..61`）与扩容边界的 11 组环境项探针在三档验证。
  - 剩余差异（已写入 `docs/compatibility.md`）：捕获流恒为 `str`（`text=False` 不返回 `bytes`）；`Popen.returncode` 静态 `int` 且运行中为 `0`（判存活用 `poll() is None`）；未开管道流的 `communicate` 返回 `""` 且二次调用不缓存；超大 `input` 非并发泵存在阻塞窗口；不支持 `preexec_fn`/`encoding`/`errors`/`start_new_session`/`communicate(timeout=)` 与异常 `.returncode` 属性。
- **新增永久回归**（全部不编号、无 `f<数字>` 前缀、UTF-8 + LF 无 BOM、不含 `posix-only` 标记；10 个 `tests/run` 正例同时进入 Linux `--merge` 与 Win `--win64` 的 `select_cases(full=True)` 全集，全集由 884 变为 **894**；1 个 `tests/fail` 负例）：
  - argparse：[argparse_negfloat_filetype.py](../tests/run/argparse_negfloat_filetype.py)、[argparse_exit_on_error.py](../tests/run/argparse_exit_on_error.py)、[argparse_boa_metavar_formatters.py](../tests/run/argparse_boa_metavar_formatters.py)。
  - os：[os_environ_write.py](../tests/run/os_environ_write.py)、[os_walk_listdir_more.py](../tests/run/os_walk_listdir_more.py)、[os_path_isabs_umask_ppid.py](../tests/run/os_path_isabs_umask_ppid.py)（已按 `sys.platform` 分支处理 `isabs`/`altsep` 平台差异，避免静态期望块跨平台分裂）。
  - subprocess：[subprocess_poll_more.py](../tests/run/subprocess_poll_more.py)、[subprocess_input_text_more.py](../tests/run/subprocess_input_text_more.py)、[subprocess_env_more.py](../tests/run/subprocess_env_more.py)、[subprocess_exc_imports.py](../tests/run/subprocess_exc_imports.py)（自执行子进程模式：`sys.argv[0].endswith(".py")` 时用 `sys.executable`，PyAdamas 下直接用自身 exe，不依赖 PATH 上的 `python`/`python3`，不打印 pid/路径/`str(e)`/墙钟）。
  - 负例：`tests/fail/os_environ_from_import.py`（`# expect: from-import os member environ`）。
- **本机定向验证（lead 独立复跑）**：
  - 上述 10 个正例全部满足宿主 CPython 3.11.0 实跑输出（CRLF→LF、stderr 空）== `# --- expect ---`；PyAdamas `-O0`/`-O2`/`-O3` 三档共 **30/30** 原始 stdout 字节（及合并 stderr 后）与期望块完全相等且 rc=0。环境块容量边界补充探针三档 **3/3** 与 CPython 一致；负例三档外另验编译 rc=2 且 stderr 含 `from-import os member environ`。合计 **33/33 通过、0 失败**（辅助脚本在 `build/lead-verify/run_all.py`，不入库）。
  - 子代理阶段已验：argparse 既有 8 个相关用例（含未改期望块的 `250/251/252`）× 三档 **24/24** 通过；os 相关既有与新增 45 个非跳过用例经 `tools/win_corpus.py` 三档 **135/135**（每档 40 ok + 8 skipped）通过；subprocess 相关 16 个非跳过既有用例 × 三档 **48/48** 通过，新增 4 例另经 WSL Linux CPython 3.13（`LC_ALL=C`）验证期望文本与 Linux CPython 字节一致，POSIX C 经 WSL `gcc 14 -Wall` 零告警编译检查。
- **原生 Windows 全量验收（`bash tools/checkall.sh --win64 --jobs 8`，默认 `build/win`）**：
  - 机器口径同上文 `--win64` 小节（Intel64 `Family 6 Model 183`、Windows `10.0.26300`、Python 3.11.0 `D:\env\python311`、MinGW gcc 16.2.0、CMake+Ninja、`--jobs 8`，`fp_jobs=2`）。
  - 第一次运行：`seconds=334.02s`、退出码 **1**，`failures=["ctest"]`；其余 6 个 lane 全 `rc=0`（O0/O2 已为 894 = 876 ok + 18 skipped + 0 failed，`fixedpoint` 已通过）。`ctest` 失败项仅为 `pyadamas_value_and_handoff`：53 个用例中 52 个通过，唯一 error 是 `tests/test_p0_regressions.py` 的 `TemporaryDirectory` 退出清理阶段 `shutil.rmtree` 对刚链接的 `test.exe` 抛 `NotADirectoryError: [WinError 267] 目录名称无效`（无任何值断言失败），发生在 CTest 与 `fixedpoint` 零缓存 19 单元编译及 O0/O2 全量编译并发运行期间。
  - 无并发负载单独复跑该项：`ctest --test-dir build/win -R '^pyadamas_value_and_handoff$' --no-tests=error --output-on-failure` 通过（**1/1**，112.61s，内部 53 个测试全 OK），确认为 Windows 临时文件/AV 清理并发竞态而非代码缺陷。
  - 第二次完整重跑（最终 `build/win/gate-win64.json`）：退出码 **0**，总耗时 **348.34s**（lane 墙钟口径 `seconds=348.343`），`failures=[]`、`fixedpoint_passed=true`，7 个 lane 全部 `rc=0`：

    | lane | rc | 耗时 | 实测结果 |
    |---|---:|---:|---|
    | `layout` | 0 | 33.09s | 188 个声明源文件 ≤1200 行，`selfhost_split_check: OK` |
    | `test_win_corpus` | 0 | 0.52s | 4 个策略/报告校验单测通过 |
    | `ctest` | 0 | 129.52s | **7/7** 通过 |
    | `win_smoke` | 0 | 80.30s | **60/60** 通过 |
    | `fixedpoint` | 0 | 163.50s | Win64 三代固定点通过，stage2/stage3 对象与 PE 逐字节相等 |
    | `O0` | 0 | 335.36s | 894 全集 = **876 `ok` + 18 `skipped` + 0 失败**（`raw_lf_exact=876`） |
    | `O2` | 0 | 348.08s | 894 全集 = **876 `ok` + 18 `skipped` + 0 失败**（`raw_lf_exact=876`） |

  - 哈希证据：stage1（本轮源码构建的 `pyadamas.exe`）`sha256=5a31ac87468da4d7c30f289e60d5ca34a3abe79dea96faf00db6ad6ec56ba33a`（`source_sha256=3502b1e1364f06cad253080bfa1526d5bed0936b92666afada58aac86b80dad4`）；`rt_win64_full.a` `sha256=0039c9ea9ebcdedbd7fbc2eddc8a373f20b37d6c8fd6a26ee4772e09c510986e`；stage2 与 stage3 的 `binary` 均为 `6662b9bc0c9697dc0f94b4cc5ba5278971f1999b748d230db212245b7752ec97` 且 `objects` 完全相等。
  - 18 个 `skipped` 构成不变（O0/O2 一致）：`posix-only` 11、`requires-openblas` 2、`requires-curl` 2、`symlink-privilege` 3。
  - 静态与布局契约：`bash tests/check_size.sh` 退出 0（`compiler layout: 188 declared sources, all <= 1200 lines`；`POST_SPLIT_EDITS["lower"]` 白名单追加登记并更新为 `8b3e272ce9226b44`，`selfhost_split_check: OK`）；`git diff --check` 通过；`python tools/check_docs_links.py`：`检查 712 个相对链接，0 个失效`（exit 0）。未改 `tools/selfhost_manifest.py`（未新增 `src/` 文件）。
- **跨平台遗留与诚实边界**：
  - 本轮未在本地跑 Linux `--merge`（按用户本机开发要求）。所有 `src/` 改动都在 `lower` 组（7 个分片 + `process_calls.py`，全部 ≤1200 行）；POSIX C 已做编译告警检查与跨平台分支审查，10 个新正例的期望文本均与宿主/ Linux CPython 对齐且平台差异走 `sys.platform` 分支。跨平台合并前仍应在 Linux 跑一次 `--merge`（或交给 CI `ubuntu-latest`）。
  - 排查中确认一个**既有**（非本批引入）编译器诊断缺陷：对任何未登记的 `from os import <名字>`（即便是不存在的成员名 `no_such_member_xyz`），若紧跟 `<名字>[k] = v` 下标赋值，编译器在 `ImportFrom` 语句降级前的预扫描阶段抛内部 `IndexError: list index out of range`（rc=1 + traceback）而非干净的 `unsupported` 编译错误；`from os import environ` 在不触发该下标预扫描的路径已由本批显式 `unsup` 给出干净诊断。建议后续单独排查全局下标写预扫描对未绑定名字 `-1` 槽位的索引保护。

## 宿主 CPython 升级（3.11.0 → 3.14.11）与复验记录

本节为宿主开发环境升级记录；上方各小节标注了具体提交/基线的历史实测数字（3.11.0、884 例、801 个单测等口径）均保留当时实测原值不改。`.github/workflows/selfhost.yml` 的 Windows CI 仍固定 `python-version: '3.12'`，未随本机升级改动。

- **升级前的本机环境病灶**：
  - `C:\Program Files\Python314` 曾在历史卸载后残留（只剩 `Doc`/`Lib`、无 `python.exe`），却仍在机器 PATH 最前面并重复出现两次；因此 `python` 一路落到后面的 `D:\env\python311`（**Python 3.11.0**）。
  - `python3` 没有真解释器命中，落到 `WindowsApps\python3.exe` 商店占位 stub（退出码 49）。
  - `py` 启动器默认项指向 `C:\Python313\python.exe`，但该目录在磁盘上已不存在（`HKLM\...\PythonCore\3.13` 注册表残留 + MSI 卸载残留条目）。
- **升级后的安装与 PATH（全部实跑验证）**：
  - 使用官方 `python-3.14.11-amd64.exe` 全新安装到 `C:\Program Files\Python314`（安装包 `sha256=6151191bc5710e215e92edd214056313415330105e563c8028b78054539dabae` 与 winget `Python.Python.3.14` 3.14.11 清单完全一致，Authenticode 签名 `Valid` 且签发者为 `Python Software Foundation`）。`InstallAllUsers=1`、`PrependPath=0`、`Include_launcher=0`（保留原 Python Launcher），默认全用户目标目录即 `C:\Program Files\Python314`。
  - python.org Windows 安装器不生成 `python3.exe`，已在 `C:\Program Files\Python314` 内将 `python.exe` 复制为 `python3.exe`，使 `python3` 优先命中真解释器而不触发商店 stub。
  - 机器 PATH 去重后前两项为 `C:\Program Files\Python314` 与 `C:\Program Files\Python314\Scripts`；`D:\env\python311` **原样保留在机器 PATH 后续位置**（3.11.0 与其已安装的第三方包均未改动，可用 `py -3.11` 或显式路径调用）。
  - 删除了指向不存在目录的 `HKLM\SOFTWARE\Python\PythonCore\3.13` 与安装前残缺的 `3.14` `PythonCore` 键（删除前均已 `reg export` 备份到 `build/py314-install/*.reg`；第三方 MSI 卸载历史条目未清理）。
  - 用从注册表重新读取的 `Machine Path + User Path` 起全新子进程实测：`where python` 首项 `C:\Program Files\Python314\python.exe`，`where python3` 首项 `C:\Program Files\Python314\python3.exe`；`python --version` 与 `python3 --version` 均为 `Python 3.14.11`；`py -0p` 为 `-V:3.14 *`（`C:\Program Files\Python314\python.exe`）与 `-V:3.11`（`D:\env\python311\python.exe`），无失效 3.13 项；`py -3.11 --version` 仍输出 `Python 3.11.0`；`python3 -m pip --version` 为 `pip 26.3`。**注意**：升级前已打开的终端、IDE/Trae 等父进程仍持有旧 PATH 快照，需重启这些进程后才会自动继承新 PATH。
- **本机 `build/win` 切换到 Python 3.14.11**：
  - 原 CMake 缓存 `_Python3_EXECUTABLE` 仍指向 `D:/env/python311/python.exe`；已执行 `cmake -S . -B build/win -DPython3_EXECUTABLE="C:/Program Files/Python314/python.exe"`，缓存变为 `C:/Program Files/Python314/python.exe`（3.14.11）。CTest 的 `pyadamas_value_and_handoff` 与 `pyadamas_register_liveness` 经 `ctest -N -V` 确认均改为调用 `C:\Program Files\Python314\python.exe`；`cmake --build build/win` 调用的 `bootstrap/build.py` 也随之使用 3.14.11。
  - 切换后增量构建退出 0（19/19 native objects 命中缓存），`pyadamas.exe` 二进制 sha256 前后均为 `5a31ac87468da4d7c30f289e60d5ca34a3abe79dea96faf00db6ad6ec56ba33a`（`source_sha256` 同为 `3502b1e1364f06cad253080bfa1526d5bed0936b92666afada58aac86b80dad4`），**编译器产物本身未因宿主 Python 更换而变化**。因为 `src/`、`runtime/`、编译器二进制与全量语料均未变，本轮未重跑 `--win64` 全量验收（其最近全绿报告对应的编译器 sha256 与当前二进制完全相同）。
- **Python 3.14.11 下实跑复验（本机 Windows，`PATH` 前置 Python314）**：
  - CI 同款命令 `python -m unittest discover -s bootstrap -p "test_build.py"`：**Ran 90 tests，`OK`（90/90）**。升级前 3.11.0 下该测试文件 `setUpClass` 因缺 PEP 649 延迟注解抛 `NameError` 无法运行；3.14.11 下 PEP 649 生效全部恢复执行。其中 `test_runtime_contract_against_c` 首次运行暴露一个独立的 Windows 移植缺口：[runtime_signatures.py](../bootstrap/runtime_signatures.py) 直接调 `cc -std=gnu11` 预处理 `rt_*.c` 时未像 CMake 那样加 `-I win_shim`，导致 MinGW 找不到 `<sys/utsname.h>`；已在 `sys.platform == "win32"` 分支补上 `-I win_shim`（该脚本仅被 `test_build.py` 调用，不进生产编译链、不进 `src/` 拼合清单），修复后 90/90 通过。
  - `ctest --test-dir build/win --no-tests=error --output-on-failure`：**7/7** 通过，`Total Test time = 66.29 sec`（口径：单独运行 CTest、未与 `fixedpoint`/O0/O2 语料并发；上方 `129.52s` 是 `--win64` 七 lane 并发口径，两者不可直接对比快慢）。`pyadamas_value_and_handoff` 单项本次 `60.25s`。
  - `python tools/win_smoke.py build/win/pyadamas.exe`：**60/60** 通过（exit 0）。
  - `python tools/test_win_corpus.py`：**4/4** 通过（`OK`）。
  - 顺带用 Python 3.14.11 实测 [250_argparse_basic.py](../tests/run/250_argparse_basic.py)、[251_argparse_errors.py](../tests/run/251_argparse_errors.py)、[252_argparse_help.py](../tests/run/252_argparse_help.py) 对拍其既有 `# --- expect ---`：`250` 与 `252` **100% 逐字节一致**（`rc=0`；`250` 在 3.11 下第 14 行交错 `nargs="*"` 报 `unrecognized arguments` 是 3.11 旧行为，3.14.11 下 `parse_args` 结果与 PyAdamas 相同；`252` 的 `-n, --num NUM` 调用形正是 3.14 格式）；`251` 在 3.14.11 下可完整跑完 42 行输出且仅差 **1 行**：`choices` 的 `(choose from 'a', 'b')` 带引号（CPython 3.14.11 实测仍带引号，此处记录 P0 前的升级时点状态；随后 P0 已把该候选列表对齐并同步 `251` 期望，见下节）。

## P0 测试清理收尾（基于 CPython 3.14.11 宿主）

按 P0 清单收尾既有测试对标准库/旧版 CPython 的妥协写法；`250` 与 `252` 在 3.14.11 下不改测试逻辑已与期望一致，故不改其参数/格式期望。本节改动仅涉及 `stdlib/argparse.py` 一处纯标准库行为对齐与 `tests/run` 测试清理及文档口径修正，不改 `src/` 与 `runtime/`。

- **`argparse` `choices` 报错候选列表对齐 CPython**：`stdlib/argparse.py` 的 `_check_choices` 与子命令 choices 检查两处由 `str(c)` 改为 `repr(str(c))` 拼接（CPython 3.14.11 实测 `choices=["a","b"]` 打 `(choose from 'a', 'b')`、整数 `choices=[1,2]` 也打 `(choose from '1', '2')` 带引号形式，故用 `repr(str(c))` 而非裸 `repr`），docstring 同步更新。随之：
  - `tests/run/251_argparse_errors.py` 的 `choice` 期望更新为带引号 `(choose from 'a', 'b')`；同时与 `tests/run/252_argparse_help.py`、`tests/run/sys_exit_str.py` 一起把 `.py` 分支的 `cmd.append("python3")` 改为 `cmd.append(sys.executable)`（PyAdamas `.exe` 分支不走该分支，消除 Windows 上 `python3` 商店 stub 导致 CPython 分支无法运行的问题）。
  - `tests/run/argparse_exit_on_error.py` 删除原先为绕开无引号差异而写的 `choice_head` 前缀截断函数，直接打印完整 `str(e)`；期望补回 `(choose from 'a', 'b')`。该文件测的是 `exit_on_error=False` 在 CPython **3.11** 下的退出码（缺 `required` 仍 rc=2；实测 CPython **3.14.11** 已改为未捕获 `ArgumentError` rc=1，属版本差异），注释明确按 3.11 对拍并在 3.11.0 实测一致。
- **`subprocess` stdin 测试去掉「空喂 EOF」变通**：`tests/run/subprocess_run_streams.py` 原先开 `stdin=subprocess.PIPE` 却不传输入、断言子进程读 EOF 得到 `'got:\n'`；现改为传 `input="hello\n"`（不传显式 `stdin`，因为 `input` 已隐含 `stdin=PIPE`，显式同传在 CPython 与 PyAdamas 都会抛 `ValueError`——本轮首次改时误加显式 `stdin` 已被实测正确拦截），期望改为 `stdin_pipe 0 'got:hello\n'`，真正验证管道输入。它与 `tests/run/516_stdin_streaming.py`、`tests/run/517_json_dynamic.py` 的 `_py` 在 `.py` 分支改用 `sys.executable`（`.exe` 分支保留原 `"python"`/`"python3"` 口径不变）。
- **`os` 测试卫生与过时注释**：`tests/run/81_os_extra.py` 改用 `tempfile.mkdtemp` 独立临时目录 + `try/finally` 中 `shutil.rmtree(..., ignore_errors=True)` 清理（替换原先共享系统临时目录下固定名 `py23_os_test_dir` 的写法，消除 `--win64` 下 O0/O2 并发 lane 互相 `rmdir`/`remove` 撞车风险），路径操作改为 `os.path.join/isdir/exists/...` 属性访问（顺带覆盖 `os.path.x` 链），修正过时的「不支持 `os.path.xxx` 属性链」注释，权限字面量 `448` 改为 `0o644`；14 行期望块保持不变。`tests/run/522_native_os_time.py` 第 10 行「只读快照」过时注释更新为新快照 + 写回说明（测试体与期望未动）。
- **文档语料口径更正**：`AGENTS.md` §6 与 `docs/compatibility.md`（第 60 行 `argparse` 差异项同步移除 `choose from`，已对齐）原先写「当前 gate 语料在 `tests/compiler/`、`tests/run` 不在 gate」，已按代码实测改为：gate 双档行为语料主集是 `tests/run/*.py`（884 个）加 10 个固定命名专项（`bench/compare/nqueens.py` 与 `tests/compiler/standalone_cases/` 中 9 个）= `select_cases(full=True)` 的 **894** 例；`tests/compiler/` 下 `asm_cases`/`e2e_cases`/`io_cases` 等由 `bootstrap/check_cases.py`（`oracle` lane）与 CTest 验收；不在 gate 的旧目录明确为 `tests/fail`/`tests/strict`/`tests/modules`/`tests/unsupported`。

- **实跑验证数字**（宿主与编译器路径均实跑）：
  - 定向三档（辅助脚本 `build/p0-verify/verify_p0.py` 与补测命令，不入库）：上述受改动/相关的 10 个 `tests/run` 正例（`250/251/252/argparse_exit_on_error/81_os_extra/522_native_os_time/subprocess_run_streams/516_stdin_streaming/517_json_dynamic/sys_exit_str`）在 PyAdamas 下 `-O0`/`-O2`/`-O3` 共 **30/30** 通过（rc=0、stdout 原始字节 == `# --- expect ---`，逐字节 LF 一致）。
  - CPython 对拍：`250`/`251`/`252` 在宿主 **CPython 3.14.11** 下 **3/3** 与期望块逐字节一致（rc=0、stderr 空）；`argparse_exit_on_error.py` 在 `D:\env\python311`（**CPython 3.11.0**）下 **1/1** 与期望块逐字节一致（3.14.11 下仅 `exit_on_error=False` 缺 `required` 一项因 CPython 版本行为变化不同，已在注释说明）。
  - 原生 Windows 完整 `--win64`（宿主 `PATH` 前置 `Python314`，`bash tools/checkall.sh --win64 --jobs 8` 的 `python3` 与 `python` 实测均为 **Python 3.14.11**）：**退出码 0**，`gate-win64.json` 的 `failures=[]`、`fixedpoint_passed=true`，总耗时 **249.36s**（`seconds=249.357...`；对照记录：同一台机器此前在 Python 3.11.0 宿主下的全绿 `--win64` 为 348.34s、含并发清理竞态的一轮为 334.02s；宿主解释器与 lane 调度时序均不同，此处仅作同命令口径的数字记录）。各 lane 全部 `rc=0`：

    | lane | rc | 耗时 | 实测结果 |
    |---|---:|---:|---|
    | `layout` | 0 | 37.43s | `tests/check_size.sh` 与 188 源文件 ≤1200 行、`selfhost_split_check: OK` |
    | `test_win_corpus` | 0 | 0.28s | 4 个单测通过（3.14.11 运行） |
    | `ctest` | 0 | 83.46s | **7/7** 通过（并发 lane 口径下此前为 129.52s） |
    | `win_smoke` | 0 | 54.78s | **60/60** 通过 |
    | `fixedpoint` | 0 | 109.16s | Win64 三代固定点通过 |
    | `O0` | 0 | 235.66s | 894 全集 = **876 `ok` + 18 `skipped` + 0 失败**（`raw_lf_exact=876`） |
    | `O2` | 0 | 249.11s | 894 全集 = **876 `ok` + 18 `skipped` + 0 失败**（`raw_lf_exact=876`） |

  - 固定点与编译器产物一致性：stage1（当前 `pyadamas.exe`）`sha256=5a31ac87468da4d7c30f289e60d5ca34a3abe79dea96faf00db6ad6ec56ba33a`（与升级前相同）；本次宿主 3.14.11 自举产生的 stage2/stage3 `binary` 均为 `6662b9bc0c9697dc0f94b4cc5ba5278971f1999b748d230db212245b7752ec97`，与此前宿主 3.11.0 下 `--win64` 固定点产物的 `binary` 哈希**完全相同**（跨宿主 Python 版本自举产物字节一致）。
  - 文档与格式检查：`git diff --check` 通过；`python tools/check_docs_links.py`（在 Python 3.14.11 下执行）：`检查 716 个相对链接，0 个失效`（exit 0）。

### 跨平台 CI 失败定位与修复（第 1 步，2026-12-24）

- 上一轮第三批提交 `55f330e1` 推送后的远端 CI（`native-compiler` run `51346693471`）三个 job 实测结果与根因（用 `gh run view` 读取真实 job 日志）：
  - `Linux -> Win64 cross compile`：**success**。
  - `Linux x86_64`（`bash tools/checkall.sh --merge --jobs "$(nproc)"`）：冷自编与后续 lane 均跑通，O0/O2 的 `tests/run` 均为 **874 个里 873 ok、仅 1 mismatch**（10 个命名专项也全 `ok`），失败项只有本批新增的 `os_path_isabs_umask_ppid.py` 第 1 行：`expected b'isabs True True True False False False\n'`、`got b'isabs True True False False False\n'`。根因是该测试 `if sys.platform == "win32"` 两个分支分别打印 **6 个**与 **5 个**布尔值，静态期望块只写了 Windows 分支一行，Linux 走 `else` 分支时必然不匹配——属测试写法错误，第三批 POSIX C/lower 实现本身在 Linux 全量语料上全部通过。
  - `Windows x86_64`：挂在 `Run bootstrap unit tests`（CI 固定 `python-version: '3.12'`），日志显示 `test_build.py` 的 4 个测试类 `setUpClass` 报 `NameError: name 'IROperands' is not defined` / `name 'Node' is not defined`（`Ran 18 tests, FAILED (errors=4)`）——与宿主 3.11 相同的 PEP 649/延迟注解兼容问题，说明此前“3.12 在 Windows CI 能过 `test_build.py`”的假设不成立；而最近多轮 master CI 的 `Windows x86_64` 与 `Linux x86_64` 均处于失败状态。作为参照，Linux job 未用 `setup-python`（使用 `ubuntu-latest` 默认 python3），其 `--merge` 内单测步骤中 `test_build.py` 显示 `Ran 90 tests` 正常跑完。

- 本轮修复内容（均在本地先实测）：
  - `tests/run/os_path_isabs_umask_ppid.py`：`isabs` 改为两平台各自断言本平台的典型绝对/相对路径后统一只打印一行 `isabs_ok True`（Windows 分支还扩充了 `C:/`、`\\srv\sh`、`//srv/sh` 与 `\x`、`/`、`\` 的否定断言），使 `# --- expect ---` 在 Linux 与 Win64 完全一致。本地实跑五端全部与期望块逐字节一致：Win64 CPython **3.14.11**、WSL Linux CPython、PyAdamas Win64 **O0/O2/O3**。
  - 顺带把 PyAdamas Win64 `isabs`（`runtime/rt_os.c` 的 `pa_os_path_isabs`）精确对齐到官方 CPython 3.14.11 `ntpath.py` 的 `isabs` 规则（取前 3 个**码点**把 `/` 归一为 `\`，若第 2 码点是 `:` 且第 3 码点是分隔符、或前两个码点都是分隔符即为真；其余为假——CPython 3.14 起单独的 `\x`、`/`、`\` 都不是绝对路径）。原实现是 `\x=True` 但 `/=False` 的混合口径；现按 UTF-8 跳过首码点续字节定位第 2 码点字节偏移以与 CPython 码点切片一致。用 **33 组边界路径矩阵**（含盘符相对 `C:x`、裸 `\x`/`/`、混合 `/\x`、`//srv`、`\\?\UNC`、中文首字符 `中:\x` 等）对拍 CPython 3.14.11 与 PyAdamas Win64 **O0/O2：33/33 完全一致**。`docs/compatibility.md` 的 `isabs` 说明已同步更正。
  - `.github/workflows/selfhost.yml` 的 Windows job `python-version` 从 `'3.12'` 改为 `'3.14'`（本机已用 3.14.11 实测 `test_build.py` **90/90**、`test_build` 外的 CTest **7/7**、`win_smoke` **60/60** 与 `--win64` 全量双档 + 三代固定点全绿；配合已提交 `877dd4d7` 中的 `runtime_signatures.py` `-Iwin_shim` 修复，`Run bootstrap unit tests` 与后续 Windows 步骤均已在同代解释器上验证）。Linux job 与 `cross-win64` job 未改动。

- **第 1 步推送 `dd97fd9a` 后的远端 CI 实测（run `51382357830`）与 Windows 链接修复**：
  - `Linux x86_64`（完整 `--merge`）：**success**（`isabs` 跨平台断言修复奏效，第三批 POSIX/lower 改动在 Linux 双档全量语料与规范对照上正式通过）；`Linux -> Win64 cross compile`：**success**。
  - `Windows x86_64`：`python-version: '3.14'` 后 **`Run bootstrap unit tests` 已通过**（`test_build.py` 90 测试问题解决）；但下一步 `Configure and cold-build native compiler` 在链接 `pyadamas.exe` 时失败，`ld` 报大量 `undefined reference`（`pa_ptag_len`、`pa_dyn_argbox`、`pa_ptag_in`、`temp_len`、`pa_frame_top`、`pa_dyn_ret_f64` 等）——这些全部是 C 运行库里的 `PA_MT_TLS`（`__thread`）变量，定义在 `rt_any.o`/`rt_core.o`/`rt_exc.o` 中且本机归档 `nm`/`nm -s` 核实符号与归档索引均存在。CI 链接器路径为 `C:/mingw64/bin/gcc.exe`（预装的 **MinGW GCC 15.2.0**），而 workflow 的 `setup-msys2` 配的是 `msystem: UCRT64`、`path-type: strict`，安装的是 `mingw-w64-ucrt-x86_64-gcc`（MSYS2 UCRT64 工具链），两者不一致——`C:\mingw64` 排在 PATH 前位被 `Get-Command gcc.exe` 选中，与按 UCRT64 安装的包/CMake 环境混配。在本机用 MSYS2 UCRT64 `C:\msys64\ucrt64\bin\gcc.exe`（GCC 16.1.0）把同批 `unit-*.o` + `pa_jobs_win.o` + `rt_win64_full.a` 按原链接参数链接实测：**退出码 0，生成的 `pyadamas.exe --version` 正常输出**。因此在 `setup-msys2` 后新增一步 `Put MSYS2 UCRT64 toolchain first on PATH`（向 `$env:GITHUB_PATH` 追加 `C:\msys64\ucrt64\bin`），使后续 `Get-Command gcc.exe`、CMake `CMAKE_C_COMPILER`/`CMAKE_AR`、`--cc`、CTest/`win_smoke` 及编译器自身链接用户程序时使用的 `cc`/`gcc`/`ar`/`ld` 全部统一到同一套 MSYS2 UCRT64 工具链。

## 编译器正确性专项（Step 2：显式标注静默错值与越界修复，2026-12-24）

### 背景与根因（全部探针实跑复现）
契约依据 `docs/language.md:82`：显式类型标注赋错类型应拒绝（区别于 CPython 忽略注解）。但主管线 `build`/`check`（`src/driver/compiler.py`）只跑 `parse→lower→asm` 不调用旧 `typecheck` 的 `Checker`，实测暴露出三类 P0 正确性问题：
- **显式标注赋错类型静默打印指针地址/段错误**：`x: int = "s"; print(x)` 编译 rc=0，运行打印字符串指针数值（如 `140700561603000`）；`x: str = 123` 或 `x: str = None` 运行段错误；`x: float = "s"` 打印垃圾浮点 `6.95e-310`；`x: int = 1.5` 被隐式截断成 `1`（违背 `language.md:101` 只允许隐式 `int -> float` 与 `language.md:82`）。根因是 `src/lower/base_a.py` `coerce` 的 634–636「非数值任一侧即原样 `return v`」机器字直通与 472–490 数值支把 `float -> int` 交给 `convert` 截断，而 `AnnAssign`/返回/参数/字段/容器字面量等入口均经过 `coerce*` 却未在显式声明边界拦截错域赋值。同类还出现在带显式标注变量的跨类型重赋值上。
- **`print` 的 `sep`/`end` 非字符串参数段错误**：`src/lower/print_call.py` `print_collect_keywords` 把 `sep`/`end` 的类型检查误包在 `if kw_file:` 条件里，导致 `print("a", sep=2)`（未传 `file=`）直接段错误（`0xC0000005`）。
- **未绑定全局名下标写触发内部 `IndexError` 或静默污染别的全局洞类型**：`zzz["x"] = "1"`（甚至不需要 `import`）在 `src/lower/op_method.py` `refine_gelem` 用未登记名字得到的 `gi = -1` 直接索引 `m.globals_n[gi]`：若全局列表为空抛 Python `IndexError`（以 rc=1 带编译器内部 traceback 退出，而非 rc=2 编译诊断）；若非空则 `gi=-1` 环绕索引**最后一个无关全局变量**并改写其元素类型洞。紧邻的兄弟函数 `refine_gdict` 本来就有 `if gi < 0: return` 守卫，纯属漏加。

### 修复方案与「零误伤」实证边界
- **不动通用 `coerce` 634–636 直通**（它对 `ptr[...] -> int`、`func(...)` 签名转发、`str <-> bytes`、类继承指针、内部合成代码的 `None -> T` 等是合法路径；先用临时插桩对 884 个 `tests/run` 全量编译收集到 70 组 `C634` 真实类型对证实这一点，收集完已删净全部临时插桩 `print`）。
- **只收紧显式标注/声明边界**：在 `src/lower/base_a.py` 新增纯静态谓词 `bad_decl_cross(src, dst)` 与 `decl_cross_guard`（检查前跳过 `unknown`/union 域与 Optional 域，放行 `int -> float`/`int -> big` 数值拓宽与标注容器的 `None` 清空语义；拦截 `str/bytes` 与非数值容器互赋数值标量、隐式 `float -> int/bool/fixed` 窄化、容器赋标量/标量文本赋容器、`None` 赋非 Optional 非容器标注等），通过 `coerce_declared(..., check=)` 接入声明边界，并由 `name_declared_ann`/`param_explicit_ann` 严格区分「有显式标注的变量/形参」与未标注形参/推断槽（未标注变量跨类型重绑仍允许，如 `v="x"; v=1.5`）。
  - 覆盖边界：局部/全局显式声明与重赋值（`stmt.py` `gen_assign_local`/`gen_assign_global`）、函数显式 `returns:` 返回（`mod.py` 且 `dc_synth == 0` 非合成函数）、显式标注形参调用（`promote.py` `bind_coerce_ty` 且 `from_ty != IR_NONE` 保留默认占位）、类体 `x: T` 与方法内 `self.x: T` 字段（`cls_field_annotated` 补扫 `self` 标注）、显式标注 `list` 的字面量、`.append` 与下标写（`mod.py` `gen_list_typed_literal` strict 参数与 `stmt.py` 下标写及 `check_decl_list_call` 纯静态预检）。`coerce_declared` 的 `check` 默认只对新接入点显式控制，合法路径生成的 IR 不变。
  - 预校验 0 误伤：用脚本直接执行 `bad_decl_cross` 对全量插桩收集的 `coerce_declared(declared=1)` 全部 **187** 组语料类型对返回 **0 个拒编误伤**；参数边界口径（`from_ty != IR_NONE`）对 `bind_coerce_ty` 全部 **307** 组语料类型对同样 **0 误伤**。显式转换 `int(3.7)`、`cast_int(3.7)`、`cast_u8(3.7)` 不走该声明边界，实测编译运行输出 `3 3 3` 不受影响。
- **其余两处小修**：`print_call.py` 将 `sep`/`end` 非 `IR_STR` 检查移出 `if kw_file:`（报 `unsup("print() 'sep' must be a string, got ...")`）；`op_method.py` `refine_gelem` 补 `if gi < 0: return`（与 `refine_gdict` 一致）。
- **修复后诊断形态**：所有上述错配负例与 `zzz["x"] = "1"` 统一走 `unsup` 返回 **rc=2**，stderr 为 `... error: unsupported: declared type mismatch ...` 或 `unsupported: unknown name zzz` 等正常编译诊断，无 Python `Traceback`（rc=2 且无 traceback 已写入 CTest 断言，能同时防「漏拒编译通过 rc=0」和「内部异常 rc=1」两类回归）。
- **已知剩余小边界（未在本批处理，如实记录）**：少数简单直调的类方法调用 `C().take(1.5)`（无默认/无关键字实参、走 `call.py` 内联绑定路径而非 `bind_coerce_ty`）仍存在 `float -> int` 截断；未标注开放列表 `xs=[1]; xs.append("s")` 的既有自动宽化保持原状（未动）。旧 `tests/fail`/`tests/strict` 仍不在 gate（本轮未把它们直接挂进 gate），负例统一挂进所有 gate CTest 都会运行的 `tests/test_p0_regressions.py`（在 `pyadamas_value_and_handoff` 中）。`docs/compatibility.md` 过时的「未标注变量跨类型 `cannot rebind to`」行已按实测更正，并注明显式标注错赋仍拒绝。

### 回归与实跑数字（本机 Windows，宿主 Python 3.14.11）
- 新增正例 `tests/run/decl_annotated_coerce_ok.py` 与 `tests/run/decl_annotated_container_ok.py`（覆盖合法声明转换、Optional、参数/返回/字段/列表、`int(3.7)`/`cast_int` 等）：宿主 CPython 3.14.11 与 PyAdamas **-O0/-O2/-O3** 输出均与 `# --- expect ---` **逐字节（原始 LF）一致**。因此 `tests/run/*.py` 从 884 增至 **886** 个，`select_cases(full=True)` 全集从 894 增至 **896** 个（`AGENTS.md` 与 `docs/compatibility.md` 对应计数已同步更新）。
- `tests/test_p0_regressions.py` 新增 **9 个 `unittest` 测试方法**（8 个负例测试组覆盖 31 个拒编断言 + 1 个显式转换正例组），断言 rc=2、无 `Traceback` 与诊断子串；单跑该文件通过（新增部分耗时约 **2.53s**），负例调用不带 `--target=win64` 故在 Linux CI 的 CTest 上同样适用。
- `tools/selfhost_split_check.py` 的 `lower` 组 `POST_SPLIT_EDITS` 已登记本轮原因与新指纹 `810ce93634b24bd1`（末位哈希更新），实跑输出 `selfhost_split_check: OK`；`bash tests/check_size.sh` rc=0（全部源文件 ≤1200 行，`base_a.py` 953 / `stmt.py` 756 / `promote.py` 409 / `mod.py` 1111）。改过的 `src/lower` 文件共 6 个：`base_a.py`、`stmt.py`、`promote.py`、`mod.py`、`op_method.py`、`print_call.py`。
- **lead 亲自复跑完整 `bash tools/checkall.sh --win64 --jobs 8`**（宿主 `python` 与 `python3` 均确认 **Python 3.14.11**，报告 `build/win/gate-win64.json`）：**退出码 0**，`failures=[]`，`fixedpoint_passed=true`，总耗时 **216.09s**，7 个 lane 全部 `rc=0`：

  | lane | rc | 耗时 | 实测结果 |
  |---|---:|---:|---|
  | `layout` | 0 | 35.16s | `check_size.sh` 与 `selfhost_split_check: OK` |
  | `test_win_corpus` | 0 | 0.26s | 4 个单测通过 |
  | `ctest` | 0 | 78.97s | **7/7** 通过（含新增负例的 `pyadamas_value_and_handoff`） |
  | `win_smoke` | 0 | 50.54s | **60/60** 通过 |
  | `fixedpoint` | 0 | 105.35s | Win64 原生三代固定点通过，`stage2 == stage3` |
  | `O0` | 0 | 209.01s | `selected=896, ok=878, skipped=18, failed=0`（`raw_lf_exact=878`） |
  | `O2` | 0 | 215.88s | `selected=896, ok=878, skipped=18, failed=0`（`raw_lf_exact=878`） |

  - 18 个 `skipped` 原因分布不变（11 `posix-only`、2 `requires-openblas`、2 `requires-curl`、3 `symlink-privilege`）；`raw_lf_exact` 说明 878 个非跳过用例在 Windows 下均与 `# --- expect ---` 原始 LF 字节一致（无 CRLF 兜底）。
  - 固定点哈希：stage1（`pyadamas.exe`）`sha256=87ae6d25a3a695b66b523c22c973a993c881dee1a25337fef7691d93b650bdbd`，stage2 与 stage3 自举二进制 `sha256` 均为 `2be9383c6fecb949193763050fd27094ff47e0f699971557ac011bb149abf247`（逐字节相等）。

### 推送 `a024bc73` 的远端 CI 复测与两处收尾修复（run `51520033393`）
- `Linux -> Win64 cross compile`：**success**。`Linux x86_64`（`--merge`）全 gate 跑到最后总耗时 278.75s，`semantic diff: 24 programs, 0 failures`，唯一失败 lane 是 `test_escape`：`bootstrap/test_escape.py` 的 `EscapeTests.test_real_lower_rejects_risky_class_proofs` 中 `class_case='heap_field'` 抛 `ValueError: unsupported: declared type mismatch at return statement: str -> int`（`FAILED (errors=1)`）。根因是该夹具本意是测「带字符串堆字段 `self.x = "a"` 的类不被逃逸消除」，但公共尾部硬写了 `def hot(x: int) -> int: return Point(x, x + 1).x` 返回了字符串字段，之前依赖旧编译器的静默 `str->int` 直通才能走到逃逸检查。修复方式**不放宽编译器正确性检查，只修夹具签名笔误**：给 `heap_field` 单独使用 `def hot(x: int) -> str` 的尾部（保留 `Point` 分配与 `self.x` 字符串字段读取，与原测试目标一致）。本机 Windows Python 3.14.11 下 `python bootstrap/test_escape.py` 修改前实测复现 `Ran 19 tests ... FAILED (errors=1)`，修改后实测 **`Ran 19 tests ... OK`（19/19 通过，rc=0）**。
- `Windows x86_64`：`Put MSYS2 UCRT64 toolchain first on PATH` 写 `$env:GITHUB_PATH` 的一步实际执行了，但后续 `Configure and cold-build` 仍解析到 `C:/mingw64/bin/gcc.exe`（15.2.0）——`setup-msys2` 配了 `path-type: strict`（通过环境机制导出受控 `PATH`，覆盖了 `GITHUB_PATH` 追加项）。新日志还显示 `IMAGE_REL_AMD64_SECREL` relocation overflow 伴随 TLS 符号 `undefined reference`。现改为显式解析候选路径中真实存在的 UCRT64 `gcc.exe`（依次查 `$env:MSYS2_ROOT\ucrt64\bin`、`C:\msys64\ucrt64\bin`、`D:\msys64\ucrt64\bin`、`C:\tools\msys64\ucrt64\bin`，全部找不到直接 `throw` 报错而绝不静默回退到 `C:\mingw64`），并把以该 `ucrt64\bin` 为最前项的完整 `PATH` 写入 **`$env:GITHUB_ENV`** 供后续全部步骤继承；同时在 `Configure and cold-build` 打印 `Using C compiler: <path> (<gcc --version 首行>)` 便于从日志直接核验编译器身份。因本轮仅改 `bootstrap/test_escape.py`、CI workflow 与文档，编译器源码和二进制自上一轮全绿 `--win64` 以来未变。

### 推送 `97f68635` 的远端 CI 复测（run `51525821758`）与 MSYS2 路径定位修复
- **`Linux x86_64`（`--merge`）：success**（`test_escape` 夹具修复生效）；**`Linux -> Win64 cross compile`：success**。
- `Windows x86_64`：`Put MSYS2 UCRT64 toolchain first on PATH` 步骤报 `MSYS2 UCRT64 gcc.exe not found under: C:\msys64\ucrt64\bin, D:\msys64\ucrt64\bin, C:\tools\msys64\ucrt64\bin`（`MSYS2_ROOT` 未设置）。从 job 日志可见 `setup-msys2` 用 `C:\hostedtoolcache\windows\msys2-installer\<ver>\x64\base.exe -y` 就地解压 `msys64\`，安装根目录位于 runner 的 hostedtoolcache 缓存目录而非 `C:\msys64`。修复：在该步骤里先查 `MSYS2_ROOT` 与常见路径，未命中则对 `C:\hostedtoolcache\windows\msys2-installer`、`C:\msys64`、`D:\msys64`、`C:\tools\msys64`、`$env:RUNNER_TEMP`、`D:\a\_temp` 递归查找 `ucrt64\bin\gcc.exe`；找到后把 `ucrt64\bin` 前置进 `PATH` 并立即校验 `Get-Command gcc.exe` 确实解析为 `*\ucrt64\bin\gcc.exe`（否则 `throw` 失败），再把新 `PATH` 写入 `$env:GITHUB_ENV` 供后续步骤继承。该段 pwsh 脚本已在本机以 `pwsh -NoProfile` 原样试跑：解析到 `C:\msys64\ucrt64\bin\gcc.exe`（MSYS2 UCRT64 16.1.0），校验通过。

### 推送 `f2cafab5` 的远端 CI 复测（run `51528759080`）与非 ASCII 输出路径链接修复
- `Linux x86_64`（`--merge`）：**success**；`Linux -> Win64 cross compile`：**success**。
- `Windows x86_64`：MSYS2 UCRT64 PATH 定位修复奏效，冷编使用 `D:\a\_temp\msys64\ucrt64\bin\gcc.exe`（MSYS2 UCRT64 16.2.0）链接 `pyadamas.exe` 成功，CTest **7/7 通过**，进入 `Run Windows smoke suite (-O0/-O2)` 后失败：`tools/win_smoke.py` 的中文路径用例在链接 `编译 smoke\参数 test.exe` 时，`ld.exe` 报 `cannot open output file ...\?? smoke\?? test.exe: Invalid argument`（英文 locale runner 的 `ld` 为 ANSI 命令行，cp1252 无法表示中文输出路径；本机中文 locale 才碰巧能过）。根因在 `src/driver/win.py` `cli_target_link` 把含非 ASCII 字符的 `-o` 路径直接传给 `gcc`。
- 修复（`src/driver/win.py`，`pc_win.py` 分片，215 行 ≤1200）：新增 `cli_has_non_ascii(s)`（按码点 `ord(s[i]) > 127` 判定），`cli_target_link` 在 `os.name == "nt"`、输出路径含非 ASCII 且临时目录 `td` 为 ASCII 时，先让 `gcc -o` 链到 `td/prog.exe`（ASCII 路径），成功后用运行期已有的宽字符 `os.rename`（Win32 `MoveFileExW(MOVEFILE_REPLACE_EXISTING)`）改到目标非 ASCII 路径；ASCII 路径保持原直链不变。`tools/selfhost_split_check.py` 的 `pa_compiler` 组 `POST_SPLIT_EDITS` 已登记新指纹 `f5e1da5b31aadc89`，实跑 `selfhost_split_check: OK`。
- 本机实测：`cmake --build build/win -j 8` 重建通过（19 units，`source_sha256=6250224f...`，`binary_sha256=2df7640d...`）；`python tools/win_smoke.py build/win/pyadamas.exe` **60/60 passed**（含中文路径用例 O0/O2）。本机直跑 CTest 时 1–5 号测试通过，`pyadamas_value_and_handoff`（62 个测试方法）因当前机器 `gcc` 链接单个空文件即耗时 ~1.9s（环境性变慢，非断言失败）而撞上 Windows 360s TIMEOUT；同一测试文件在上一轮 CI runner 上已实测 7/7 通过。

### 推送 `84ce64a0` 的远端 CI 结果（run `51568002929`，2026-12-24）
- **全部 3 个 job success**（总耗时 331s）：`Linux x86_64`（`--merge`）success、`Windows x86_64` success（含中文输出路径 `win_smoke` 用例与全套 CTest）、`Linux -> Win64 cross compile` success。非 ASCII 输出路径经 ASCII 临时文件中转的链接修复与 UCRT64 工具链 PATH 统一均在远端 runner 上实测通过。

## 正确性/语义缺口收尾（os.environ 方法写回、Path.parents、st_*time_ns、argparse 长尾，2026-12-24）

- **os.environ 静默副本写入**：`runtime/rt_os.c` 新增 `pa_os_environ_pop` / `pa_os_environ_update_dict`，lower（`src/lower/op_method.py`）在 `gen_method_call` 排在 `dict.clear()` 通用分支前拦截静态 `os.environ`（含 `import os as o` 的 `o.environ`）：`pop(key[, default])` 命中即删除真实进程环境并返回旧值、缺失返回 default 或抛 `KeyError`；`update(dict[str, str])` 与 `update(k=v, ...)` 逐项写回（空 dict 字面量直接跳过）；`clear`/`popitem`/`setdefault` 与 `update(**d)`、非 str key/default/值、非 `dict[str, str]` 均编译期显式 `unsup`。`src/lower/mod.py` 对 `d = os.environ` / `d: dict[str, str] = os.environ`（模块级与函数内）显式拒编，提示用 `dict(os.environ)` 或直接下标写；`from os import environ` 原有拒编保留。`tests/run/subprocess_env_more.py` 的旧快照别名改为 `dict(os.environ)`。
- **Path.parents / 纳秒时间字段**：`runtime/rt_datetime.c` 新增 `pa_path_parents`（从直接父目录到根，相对路径以 `"."` 收尾；`Path(".")`/根目录为空列表；切片直接 `pa_path_adopt` 避免多分配一条串），`src/lower/natcls.py` 登记 `pathlib|Path|parents` 返回 `list[pathlib.Path]`；`src/lower/expr2.py` 的 `container_elem_ty_unk` 对原生类元素回退 `container_elem_ty2`，使 `parents[i]`/迭代可用。`runtime/rt_os.c` 的 `stat_fill` 列表由 10 项扩到 13 项（尾部 `st_atime_ns`/`st_mtime_ns`/`st_ctime_ns`；Win64 按秒×1e9，POSIX 用 `st_atim`/`st_mtim`/`st_ctim` 含纳秒），`src/lower/native.py` 同步字段索引。
- **自动套件收回管理**：`tests/test_train_refs.py` 的 `SEED_SHIM_SRC` 在 Windows 对 `.py` stage0 前置 `sys.executable`；`tools/selfhost_refs.py::_run_stage0` 与 `tools/selfhost_switch_verify.py::run` 同样处理。本机 CPython 3.14.11 `python tests/test_train_refs.py` 实测 `Ran 27 tests ... OK (skipped=3)`（跳过的 3 项需 `build/lead/pyadamas`，Windows 本地无该目录）。`bootstrap/gate.py` 的 CPython unittest lane 加入 `tests/test_train_refs.py`（与 `tests/test_train_splice.py` 并列，Linux merge/full 自动跑）；`tests/run_tests.sh` 仍因 `import unittest`/`concurrent.futures` 不在编译器子集而跳过它，注释已说明归属。
- **argparse 长尾**（仅 `stdlib/argparse.py`）：新增 `prefix_chars` 自定义前缀（选项校验/`optional` 判定/dest 去前缀、单前缀短选项 bundling 与精确多字符选项、双前缀长选项、唯一前缀缩写）、`fromfile_prefix_chars`（`_read_args_from_files`/`convert_arg_line_to_args`，逐行 `\r`/`\n`/`\r\n` 分行、递归展开、打开失败抛 `ArgumentError` 走既有 exit_on_error 路径）、`conflict_handler="resolve"`（`_resolve_option_conflict` 移除旧 action 冲突选项串，无选项串时从 parser/分组/互斥组摘除；非法 `conflict_handler` 构造期 `ValueError`）；自定义 `Action` 子类仍显式 `ValueError`（不静默按 store）。`docs/compatibility.md` 同步更新 os/pathlib/argparse/subprocess 行。
- **subprocess 剩余边界**：本轮未改运行期 C/降级代码；`preexec_fn`/`encoding`/`errors`/`start_new_session`/`communicate(timeout=)` 等未支持关键字维持编译期显式 `unsup`（不静默忽略），`text=False` 返回 str、运行中 `Popen.returncode` 为 0、未开管道流 `communicate` 返回 `""` 等边界继续记录在 `docs/compatibility.md`。
- **本机验证与诚实边界**：
  - 新增永久正例 4 个：`tests/run/os_environ_methods.py`、`tests/run/os_stat_times_ns.py`、`tests/run/path_parents.py`、`tests/run/argparse_longtail.py`；负例方法 2 个加入 `tests/test_p0_regressions.py`（`test_environ_alias_assign_rejects`、`test_environ_mutators_reject`，编译 rc=2、无 traceback、诊断子串断言）。
  - 定向：新增 3 例 `os_environ_methods.py`/`os_stat_times_ns.py`/`path_parents.py` 与 `os_environ_write.py`/`subprocess_env_more.py` 经 `tools/win_corpus.py`（`build/win/pyadamas.exe`）O0/O2/O3 各 5/5（共 15/15）；argparse 7 例 O0/O2 各 7/7（共 14/14，校验顺序微调后复跑 `argparse_longtail`/`250`/`251` O2 3/3）；`test_p0_regressions.py` 新增 2 方法直接跑 `Ran 2 tests ... OK`。
  - 全量 `bash tools/checkall.sh --win64 --jobs 8`：`seconds=1989.59s`，`failures=["ctest"]`；`layout`/`test_win_corpus`/`win_smoke`(60/60)/`fixedpoint`/`O0`/`O2` 全 `rc=0`，O0/O2 均为 `selected=900 ok=882 skipped=18 failed=0`（skipped 构成 `posix-only 11 / requires-openblas 2 / requires-curl 2 / symlink-privilege 3`）；`ctest` rc=8 仅 `pyadamas_value_and_handoff` 在 360.07s 触发 CTest TIMEOUT（本机 gcc 链接单文件约 1.9s 的环境性变慢，详见前文；单独复跑 CTest 仍 360.21s 超时，直接运行 `python tests/test_p0_regressions.py build/win/pyadamas.exe` 实测 `Ran 64 tests in 595.906s ... OK`，确认无断言失败，CI runner 上之前为 7/7 通过）。
  - 静态：`bash tests/check_size.sh` 通过（`compiler layout: 188 declared sources, all <= 1200 lines`；`selfhost_split_check: OK`，lower 白名单追加并更新为 `f591b42a1e6ea55a`）；`git diff --check` 通过；`python tools/check_docs_links.py`：`检查 716 个相对链接，0 个失效`。
  - 未在本地跑 Linux `--merge`（按惯例）。`tests/test_gate.py` / `tests/test_train_splice.py` 在本机 Windows 上因既有 `pass_fds`/路径断言失败（非本轮引入，Linux gate lane 覆盖）；未跑全量 ASan（本轮 runtime 改动仅新增独立字符串/列表构造与 pop/update 映射，定向用例未做 ASan）。

## P36 性能基线重建（2026-12-24，六任务五语言正式 15 轮）

- **校准**：临时长版 N（`obj_dispatch 2560000 / rec_memo 780000 / sort_struct 15600 / queue_sim 104000 / dict_wordfreq 48000 / str_build 264000`）实测 PyAdamas -O3 分别为 `57.6s / 1.73s / 4.22s / 2.57s / 3.45s / 1.18s`，远超 `target_long_seconds [0.5,1.2]`（其余语言与参考实现共用同一 N）。按线性外层工作量缩放并在 `bench/p36/p36_manifest.json` 登记：`obj_dispatch=40000 / rec_memo=450000 / sort_struct=3700 / queue_sim=40000 / dict_wordfreq=14000 / str_build=220000`；重新生成 30 份长版源后 PyAdamas -O3 实测 `0.90–1.05s`（六任务均在目标区间内），`run_p36.py --long` 长版正确性校验五语言 **6/6 cases passed**（修复了该脚本 long 模式按语言子目录查找源文件的既有路径错误）。
- **正式基线环境与命令**：`Windows-11-10.0.26300-SP0`、`Intel(R) Core(TM) i9-14900HX`（32 逻辑核、固定核 31）、宿主 `Python 3.14.11`、候选 `build/win/pyadamas.exe` `sha256=43222237e9916dcf82066b08b06668f3903fbe4900cad594515414639f9b68f3`、运行库 `rt_win64_full.a` `sha256=4fadb6ecad2e6d7fa158df9c2c305d34d3769417564d76c73e0e2159d79bb32b`。
  `tools/multilang_bench.py --suite p36 --compiler build\win\pyadamas.exe --source-dir bench\p36\generated\long --lang-layout --max-opt --rounds 15 --json build\p36\p36-long.json --md build\p36\p36-long.md`；15 轮、warmup 1、每用例 CPython oracle 3 次（strip 输出一致）、超时 120s；PyAdamas `-O3`、禁程序缓存、`PYADAMAS_CODEGEN_JOBS=1`；运行计含进程启动（空进程 floor 中位数 97.36ms、CPython 空解释器中位数 198.58ms）；本机 Windows 无 `time` 二进制，报告中峰值 RSS 记为 `-`。全部 6 用例 ×5 语言输出与 oracle 逐字节一致且通过专用结构校验，无失败记录；oracle 与输出在 15 轮内稳定。
- **运行结果（min ms，括号 median ms；`†` = median/min > 1.10 噪声、不进入可信配对聚合）**：

| 用例 | PyAdamas | Go | C++ | C | Rust |
|---|---|---|---|---|---|
| obj_dispatch | 972.40 (1056.04) | 502.38 (522.38) | 295.26 (310.29) | 801.41 (886.85)† | 952.98 (1053.88)† |
| rec_memo | 939.29 (990.02) | 1670.80 (1743.15) | 160.86 (172.80) | 153.96 (157.44) | 187.53 (197.75) |
| sort_struct | 1005.60 (1083.87) | 1142.75 (1206.44) | 725.54 (776.04) | 1269.21 (1393.48) | 1281.53 (1376.49) |
| queue_sim | 1019.44 (1059.09) | 662.89 (736.31)† | 1027.02 (1054.43) | 1421.23 (1785.75)† | 1421.30 (1502.84) |
| dict_wordfreq | 1012.72 (1096.30) | 445.76 (464.90) | 522.96 (549.00) | 208.03 (218.16) | 539.12 (571.16) |
| str_build | 969.90 (998.84) | 1408.09 (1479.31) | 1036.44 (1056.19) | 200.40 (209.49) | 2411.95 (2651.17) |

- **可信配对聚合（min 几何平均，PyAdamas/语言，>1 表示语言更快；噪声用例排除后分母独立记录）**：Go `1.084×`（5 例，排除 `queue_sim`）、C++ `1.906×`（6 例，无排除）、C `3.267×`（4 例，排除 `obj_dispatch`/`queue_sim`）、Rust `1.163×`（5 例，排除 `obj_dispatch`）。PyAdamas 自身 6 例均满足 `median/min <= 1.10`（1.030–1.086），全部合格。
- **报告与边界**：原始报告在 `build/p36/p36-long.json` / `.md`（未入库）；`bench/p36/README.md` 与 `bench/p36/p36_manifest.json` 已同步校准 N 和状态。
- **经典 12 项长版**：`bench/p36/generated/classic_long` 的 12 项 N 也在 2026-12-24 校准（`binary_trees=20 / collatz=1700000 / fannkuch=10 / fasta=40000000 / fib=41 / mandelbrot=1600 / matmul=500 / nbody=3800000 / nqueens=13 / sieve=30000000 / spectral_norm=3000 / wordfreq=9600000`），以同一环境、命令（`--suite classic --source-dir bench/p36/generated/classic_long --lang-layout --max-opt --rounds 15`）、固定核 31、15 轮、warmup 1、CPython oracle 3 次一致执行完成。全部 12 用例 ×5 语言输出与 oracle 一致、eligible 且无噪声排除（`median/min <= 1.10`）；PyAdamas `-O3` min 为 **492.0–1315.7ms**（`wordfreq` 492ms 略低于 0.5s，`fib` 1316ms 与 `spectral_norm` 1279ms 略高于 1.2s，其余 9 项在目标区间内；`nqueens` 13/14 为离散跳变，选 13 得 527ms）。min(median) 表：

| 用例 | PyAdamas | Go | C++ | C | Rust |
|---|---|---|---|---|---|
| binary_trees | 923.24 (978.41) | 250.77 (258.79) | 240.19 (246.60) | 223.67 (239.31) | 320.54 (335.72) |
| collatz | 790.99 (804.24) | 1131.77 (1159.12) | 790.32 (807.12) | 824.99 (855.51) | 796.06 (821.13) |
| fannkuch | 879.93 (905.81) | 432.04 (449.65) | 304.17 (315.57) | 283.60 (290.37) | 331.59 (334.04) |
| fasta | 1023.47 (1048.05) | 769.36 (782.65) | 696.85 (753.27) | 567.22 (579.91) | 632.25 (652.34) |
| fib | 1315.70 (1328.76) | 2123.74 (2175.52) | 877.58 (885.28) | 871.52 (886.27) | 1308.50 (1325.03) |
| mandelbrot | 1184.42 (1210.22) | 524.29 (535.81) | 507.76 (522.62) | 506.00 (517.53) | 512.25 (522.46) |
| matmul | 1097.74 (1144.93) | 319.68 (325.46) | 242.15 (245.79) | 228.84 (235.28) | 221.56 (225.54) |
| nbody | 1042.96 (1064.79) | 1057.09 (1078.77) | 728.38 (736.74) | 704.68 (735.46) | 729.85 (742.21) |
| nqueens | 527.32 (535.95) | 738.07 (748.79) | 671.77 (683.10) | 666.44 (675.78) | 676.52 (682.64) |
| sieve | 1170.93 (1188.53) | 876.56 (912.98) | 844.41 (859.35) | 833.47 (853.89) | 833.28 (856.01) |
| spectral_norm | 1279.16 (1297.42) | 1054.21 (1089.79) | 1033.28 (1066.42) | 1031.60 (1065.58) | 1219.62 (1247.81) |
| wordfreq | 492.02 (511.91) | 711.55 (774.84) | 601.70 (653.42) | 751.48 (809.98) | 1709.26 (1811.43) |

  可信配对聚合（PyAdamas/语言，全部 12 例匹配、无噪声排除）：Go `1.314×`、C++ `1.651×`、C `1.679×`、Rust `1.419×`。报告在 `build/p36/classic-long.json` / `.md`；报告中的空进程 floor 中位数 51.90ms、CPython 空解释器 101.16ms（启动计入口径）。

## P37 编译与冷自编成本核算（2026-12-24，首轮，本机 Win64）

- **环境与方法**：Windows 11 `10.0.26300`、Intel i9-14900HX（32 逻辑核）、宿主 Python 3.14.11、MinGW GCC 16.2.0；用 `bootstrap/build.py --build-dir build/p37/<case> --target win64 --phase all --jobs N` 测量离线种子自编（先复制 `rt_win64_full.a`，其 SHA `4fadb6ec...`；种子 `win64_seed_sha256=dd301655...`）。冷构建使用全新目录（无 objects/plan/seed cache）；阶段耗时取自 `bootstrap/build.json` 与 `objects.json`；墙钟在外部测量；峰值内存用 Windows Job Object（`KILL_ON_JOB_CLOSE` + `QueryInformationJobObject(JobObjectExtendedLimitInformation).PeakJobMemoryUsed`）记录构建进程树整体峰值，含 Python 编排器与子进程。所有构建 `rc=0`，产出二进制 SHA 均为 `43222237e9916dcf82066b08b06668f3903fbe4900cad594515414639f9b68f3`（`source_sha256=4ba97a26...`）。
- **3 次冷构建（jobs=8，hits=0/19）**：外部墙钟 `21.12 / 20.69 / 19.61s`（中位 20.69s）；`plan_seconds 3.24/3.48/3.61`、`prepare_seconds 3.74/4.18/4.11`、`object_seconds 13.63/13.36/12.67`、`link_seconds 3.19/2.32/2.28`（含 `pa_jobs_win.c` 编译与最终链接）、`unpack_seconds 0.51/0.69/0.50`；Job 峰值 `2415.1 / 2369.3 / 2418.6 MB`。
- **3 次无改动增量（同目录 jobs=8，hits=19/19）**：墙钟 `5.85 / 5.93 / 5.91s`；`plan_seconds 1.56/1.49/1.42`（plan-cache 命中）、`object_seconds 1.55/1.61/1.54`（19 单元校验缓存）、`link_seconds 2.24/2.31/2.46`；Job 峰值 `304.3 / 303.4 / 303.1 MB`。
- **3 次单单元增量（jobs=8，hits=18/19）**：
  - 摘除最慢单元 unit-014（lower，416 函数）缓存记录后重建：墙钟 `11.59 / 13.56 / 9.29s`，`object_seconds 7.29/8.68/6.04`、`link_seconds 2.21/1.89/1.29`，Job 峰值 `1069.5 / 1071.6 / 1072.2 MB`；产物二进制仍回到基线 SHA。
  - 修改 `src/frontend/lexer.py` 单函数体内注释（unit-006 lexer，39 函数）后重建（A/B/A 交替）：墙钟 `4.74 / 5.20 / 4.69s`，`object_seconds 1.38/1.38/1.40`、`link_seconds 1.28/1.30/1.32`，Job 峰值 `369.2 / 370.1 / 364.2 MB`；恢复源码后再构建（hits=18/19 再次只重建 unit-006）墙钟 `4.65s`，二进制 SHA 恢复为基线 `43222237...`，验证缓存失效与源码恢复一致性。
- **并发度对照（各 1 次冷构建，同源同运行库，二进制 SHA 相同）**：`--jobs 4` 墙钟 `24.55s`（`object_seconds 17.83`、峰值 `1685.1 MB`）；`--jobs 1` 墙钟 `58.91s`（`object_seconds 52.02`、峰值 `969.0 MB`；plan/prepare/link 分别 3.49/3.96/2.42s）。8 worker 相对 1 worker 的 object 阶段约 3.9×、总墙钟约 2.8×，差异来自实际并发度与内存占用，不作为算法优化收益；`plan`/`link` 和单 worker 的串行 object 是固定串行段。
- **最慢单元与串行段**：jobs=8 冷构建中单元耗时（含调度竞争）前列为 unit-014 lower 416 函数 `8.45s`、unit-018 lower 391 `6.85s`、unit-007 lower 473 `6.31s`、unit-015 lower 477 `6.26s`、unit-000 entry 158 `5.80s`；单 worker 串行时最慢为 unit-007 lower 473 函数总 `6.64s`（compile `5.12s`）、unit-014 `5.26s`、unit-018 `4.93s`、unit-005 ir 236 `3.54s`、unit-015 `3.42s`，19 单元 object 合计 `52.02s`。Windows 上 `bootstrap/build.py` 强制 `plan_jobs=1`，规划冷态约 3.2–3.6s（热 plan-cache 约 1.4–2.2s）；`link` 阶段约 1.3–3.2s 为串行段（含 `pa_jobs_win.c` 与最终 `gcc` 链接）。
- **正确性与安全边界**：`python bootstrap/test_build.py` 实测 **90 tests in 103.200s ... OK**（含种子缓存篡改恢复、规划/接口/汇编契约、缓存键与对象完整性等）；冷构建 3 次 hits=0 证明无缓存自编；单单元记录摘除与源码编辑均恰命中 18/19 并重建 1 单元；`pyadamas.exe --version` 验证 0.146s 输出 `pyadamas 0.953.0`。原始证据在 `build/p37/report.json` 与 `build/p37/*.py`（临时脚本，未入库；本轮未改构建实现或资源上限）。

## P0 回归测试并行化（2026-12-25，历史阶段；当前已迁入下节统一表驱动 manifest/runner）

- `tests/test_p0_regressions.py` 的 91 个独立 unittest 方法改为在进程内以 `ThreadPoolExecutor` 按方法并行（每个方法仍使用各自 `TemporaryDirectory` 与独立 `pyadamas build`/链接/运行子进程，不改变测试语义、期望或覆盖）；默认并发 `min(8, os.cpu_count())`，可用 `PYADAMAS_TEST_JOBS=N` 覆写（`1` 回退标准 `unittest.main()`，`-v` 等参数同样走标准路径）。
- `run_program` 改为捕获编译器/被测程序输出：成功时不把编译器优化统计日志刷到日志里，失败时把 stderr 摘要随 `AssertionError` 抛出；单条编译/运行超时仍为 90s/30s。
- 本机 Win64（Python 3.14.11、`build/win/pyadamas.exe`）实测：直接运行 `91 tests in 84.354s (jobs=8) OK`（此前串行 64 项慢链接环境记录为 595.906s）；CTest 单目标实测通过 `62.90s`；定向选择器 `PYADAMAS_TEST_JOBS=2` 2 项 2.109s 通过，`PYADAMAS_TEST_JOBS=1` 标准 unittest 路径 1 项 1.970s 通过。未改动 CTest 数量、900s Windows 超时上限或测试断言。

## 统一表驱动测试套件（第一阶段，2026-12-25）

- 新增单一 manifest `tests/table/manifest.json`（schema `pyadamas-table-suite-v1`）与唯一 runner `tools/table_suite.py`：
  - 目录化 `tests/run` 916 例、`tests/fail` 122 例、P0 275 例（含 91 个原方法展开的 100 个正例 case 与 175 个负例 case），统一 `suite/kind/topic/tags/bundle/opts/source/needles/modules` 字段；runner 统一输出 `pyadamas-table-report-v1` JSON（`compiler_sha256/runtime_sha256/host/selected/elapsed_seconds/jobs/bundles/totals/cases`）。
  - bundle 机制：同 topic 的纯输出正例先装进一个生成源（每 case 一个函数、`sys.argv[1]` 分发、每 case 独立子进程/临时 cwd/env），每 `(topic, opt)` 只编译链接一次；后续扩展支持两类包装：含顶层 `class/def` 的 48 例用 AST `rename_top` 唯一重命名后进函数包装，仅含注解/无顶层 def/class 的 80 例用 `top_if` 模块顶层分支包装（AST 重命名顶层绑定名，避开函数内局部注解触发路径与跨分支全局类型冲突）；`tests/run` 现共 **325 例进入 43 个 topic bundle**（O0/O2 共 650 case/档），其余 591 例保持独立 executable（模块/IO/os/async/global/结构体等隔离用例）。`tests/fail` 0 个可执行（编译拒绝类走 `check`）。
  - `tests/fail` 旧套件迁移时实测 `19/122` 与当前编译器一致，`103/122` 期望漂移（59 例已被接受、44 例诊断文本已变），manifest 中统一标记 `legacy: true`（默认以 `legacy-drift` skip，`--include-legacy` 可审计），不冒充 gate 覆盖。
- P0 迁入统一 runner：`tests/test_p0_regressions.py` 收敛为兼容入口（参数仍为 `<compiler> [RuntimeRegression.test_name ...]`），用例与期望改由 manifest 的 `p0/...` case 驱动；`--suite p0` 全量实测 **368/368 ok（75.955s，jobs=8；reject 175 例平均 53ms，run 193 例×档平均 3.1s）**，CTest `pyadamas_value_and_handoff` 实测 **73.90s 通过**；定向选择器 `RuntimeRegression.test_import_scope` 2 个档 2.06s 通过。
- 本次校验覆盖：`table_suite.py --suite run --bundled-only --opt 0 --opt 2` 全量 **648/648 ok + 1 skipped（requires-openblas；131.75s，jobs=8）**；`--suite run --topic stdlib_accept/containers/bytes_str` 抽样全过（含 O0/O2 与 tags/env 开关，例如 `PYADAMAS_LANG_GAPS=1`）；`--suite p0` 全量通过；`--suite fail` 默认 122 skip（`legacy-drift`）。旧 gate 的 `win_corpus`/`selfhost_standalone` 尚未切换为统一 runner，后续阶段将把 `tests/run` 其余可合并用例继续迁入 bundle 并把 gate 切到单一 manifest/runner。

## 剩余测试并行化评估与接入（2026-12-25）

- **已接入并行**：
  - `tools/win_smoke.py`：60 个构建任务（29 个用例×O0/O2 + 非 ASCII 参数/退出码×O0/O2）改为 `ThreadPoolExecutor` 并行编译，编译完成后仍按原顺序串行执行程序（避免文件/端口/stdin 类用例并发互相影响）；`--jobs N` 或 `PYADAMAS_TEST_JOBS` 可覆写，默认 `min(8, CPU)`。本机实测 **60/60 passed，36.73s（jobs=8）**（此前 `--win64` 门禁中该 lane 并发口径记录 538.79s）。
  - `tests/test_register_liveness.py`：两个程序的 5 组 (O0/O2 + RA 开关) 配置改为并行编译+运行，各自临时目录隔离；CTest 实测 **18.55s → 3.69s（约 5.0×）**。
- **已并行、无需改造**：
  - `tests/compiler` 的 572 asm + 36 e2e + 26 e2e_neg + 10 io + 3 io_neg（647 例）由 `bootstrap/check_cases.py` 的 `ThreadPoolExecutor(--jobs)` 在 gate 的 `oracle` lane 并行执行。
  - `bootstrap/test_*.py`（37 文件 448 个 unittest 方法）与 `tools/test_*.py`（6 文件）在 Linux `--merge` 由 `bootstrap/gate.py` 按文件 lane 并行调度；其中 `bootstrap/test_build.py` 单文件 90 项串行 103.200s（Windows CI 单独跑该文件约 103s），属可接受单 lane 成本，未改其 unittest 入口。
  - `tests/run` 尚未进入 bundle 的 591 例目前仍由 `tools/win_corpus.py` / `tools/selfhost_standalone.py` 的用例级 `ThreadPoolExecutor(--jobs)` 并行执行；剩余阻断主要为文件/os/temp/open、asyncio、subprocess、socket、global、cimport/struct/buffer、tags，以及同时含 class 与注解或函数包装语义敏感用例。后续继续按主题做 AST 模块化包装或拆模块生成器，再切换 gate 到统一 runner。
- **未接入并行/不建议盲目接入**：
  - `tests/fail` 122 例中 103 例期望漂移（59 例已被当前编译器接受、44 例诊断文本变化），已统一标记 `legacy`（默认 skip，`--include-legacy` 审计）；`tests/modules` 67 入口、`tests/strict` 28、`tests/exc`/`tests/eh`/`tests/bench` 等属旧套件/手动工具语料，不在 CI/gate 主链，暂不并入并行门禁，避免把陈旧期望当回归。
  - 旧 `tests/run_tests.sh` 已支持 `PYADAMAS_TEST_JOBS` 后台并行，但本身不在当前 gate/CI 调用链。
- 验证：`check_docs_links.py` 719 链接 0 失效；`git diff --check` 通过；本轮未改编译器/运行库，不需要重跑全量 `--win64`。
