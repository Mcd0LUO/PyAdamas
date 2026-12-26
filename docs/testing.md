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
| `--merge` | 1 | 从当前源码无缓存冷编 22 单元并验证新编译器，候选另跑 REQUIRED+EXTRA 核心双档语料（当前 216 例）和完整规范对照；全量双档用 `--light`/`--release` |
| `--release` / `--full` | 3 + 3 | 另需单体及生产分区各自三代、无缓存、逐字节固定点和完整行为等价 |
| `--win64` | 2 代（Win64 固定点 lane） | 仅原生 Windows 宿主的独立验收档：布局、`win_corpus` 策略单测、原生 CTest（7 项）、`win_smoke`（60 项）、Win64 O0/O2 全量语料和 Win64 原生三代固定点 |

- **`--merge` 不能再和别的档位组合**：`--merge --dev/--micro/--smoke/--quick/--light/--fixedpoint/--case` 会直接报参数错误，不会静默退化成子集。`--merge --full`（以及 `--merge --full --both`）仍等价于发布档。
- **O0/O2 语料分档**：`--merge` 的弹性 O0/O2 lane 只跑 `REQUIRED+EXTRA` 核心集（当前 216 例），以保证共享预算下可用于合并前的快速反馈；完整 `tests/run` 双档语料仍在 `--light`、`--release` 和 `--win64` 中执行。报告校验按模式的精确用例名单检查，不会把核心集冒充全量。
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

- 合并档 `selfbuild.json` 记录一次新鲜自编的 22 个单元、候选及运行库身份和执行结果，结论是 `selfbuilt`，不是 `verified`。
- `gate-merge.json` 与 `gate-full.json` 分开保存；判断结果以本次命令退出码和对应档次报告为准，不要把目录里的旧固定点报告当作当前结果。
- `--win64` 的报告是 `gate-win64.json`，并同时产出 `bootstrap/win64-fixedpoint.json` 与 `win-corpus-0.json`/`win-corpus-2.json`。`gate.py` 会校验：编译器/运行库 sha256 与开跑前一致且编译器与 `bootstrap/build.json` 匹配；两条语料报告的用例名单与 `selfhost_standalone.select_cases(full=True)` 的当前 939 个文件**逐个精确相等**，`ok + skipped == selected` 且无失败状态，跳过原因只能来自固定白名单（`posix-only`、`requires-openblas`、`requires-curl`、`symlink-privilege`）；固定点 lane 不仅要求 `verify_win64.py` 退出 0，还复核 `win64-fixedpoint.json` 的 `passed=true`、`stage1` 等于当前编译器哈希、stage2/stage3 的 `source`/`objects`/`binary` 相等。
- `--win64` 与 Linux `--merge` 的边界：`--win64` 不含 R89 Linux `.s` 黄金字节对照（`oracle`）、SysV 专属后端/RA 单测、`--mode=native` 链接 `-ldl -lpthread` 路径与 POSIX 专用语料；它用 Win64 原生三代固定点替代单次冷自编。**因此 `--win64` 绿证明的是 Win64 原生语义、自举固定点与跨平台语料行为，不能写成 Linux `--merge` 通过**。跨平台合并仍看 Linux `--merge`（或 GitHub CI `ubuntu-latest` job）。
- `--plan` 不构建、不跑检查；用于确认将要执行的 lane 与是否需要自编。
- 当前分级实测与口径见 [R98 分级和计时](arch/202-r98-native-gates.md)。

## 原生 Windows `--win64` 验收（不需要 WSL/Linux）

### 跑什么、怎么判定

`bash tools/checkall.sh --win64`（Windows 下也可直接 `python bootstrap/gate.py --win64`）先对 `build/win` 做 Ninja 构建（目标 `compiler`、`pyadamas_rt_win64`），再并发运行 7 个 lane，写 `build/win/gate-win64.json`：

- `layout`：`bash tests/check_size.sh`（含 `selfhost_split_check.py` 与 ≤1200 行契约）。
- `test_win_corpus`：`python tools/test_win_corpus.py`（`tools/win_corpus.py` 跳过分类与 `verify_report` 校验器的纯逻辑单测，4 个测试）。
- `ctest`：`ctest --test-dir build/win --no-tests=error --output-on-failure`（原生 **7 项**）。Windows 的 `pyadamas_value_and_handoff` 整组超时为 900 秒：P0 用例已迁入统一表驱动 manifest（`tests/table/manifest.json`，经 `tools/table_suite.py` 执行，`PYADAMAS_TEST_JOBS` 可覆写并发）；单条断言、子进程超时和 Linux 的 180 秒上限不变。
- `win_smoke`：`python tools/win_smoke.py build/win/pyadamas.exe`（**60 项**）。
- `fixedpoint`：`python bootstrap/verify_win64.py build/win --jobs <fp_jobs>`：以当前 `pyadamas.exe` 为 stage1 生成 stage2，再以 stage2 生成 stage3（共 2 代新鲜生成），22 个单元 `PYADAMAS_NO_CACHE=1` 零缓存命中，stage2/stage3 的 22 个目标文件与 PE 可执行文件逐字节一致，写 `build/win/bootstrap/win64-fixedpoint.json`。`gate.py` 额外复核 `passed=true`、`stage1 == 开跑前编译器 sha256`、stage2/stage3 `source`/`objects`/`binary` 相等。
- `O0` 与 `O2`：`python tools/win_corpus.py --opt 0|2`，用当前 `pyadamas.exe build --target=win64` 编译并直接运行 PE（检查 `MZ` 头），合并 stderr 对照 `# --- expect ---`（`nqueens` 固定 `"14200\n"`），以 `matrix.case_env` 注入与 Linux `--merge` 相同的逐用例编译/运行环境变量（如 `PYADAMAS_TYPE_TAGS`、`PYADAMAS_LANG_GAPS`、`PYADAMAS_VT_ISOLATE` 等），工作目录提供 `tests/` junction 与 `README.md` 副本；两个固定端口/目录用例在同一进程内用锁串行。编译失败、非零退出、超时、输出超限或 stdout 不一致都会令 lane 失败。

语料全集直接调用 `selfhost_standalone.select_cases(full=True)`（与 Linux `--light`/`--release` 相同、随 `tests/run` 动态增减：当前 **939** 个文件 = 929 个 `tests/run/*.py` + `nqueens` 与 9 个 `tests/compiler/standalone_cases` 共 10 个命名专项）。报告严格校验：`selected` 与文件名列表和全集精确一致、`totals` 只含 `ok`/`skipped` 且 `ok + skipped == selected`、跳过原因只能来自固定白名单、编译器与 `rt_win64_full.a` 的 sha256 在开跑前后及报告间一致、`build/win/bootstrap/build.json` 的 `binary_sha256` 与编译器一致。Windows 宿主当前无创建符号链接权限（进程探测失败），故 3 个 `requires-symlink` 用例记为 `symlink-privilege` 跳过；在开启开发者模式/管理员权限的 Windows 机器上这 3 个会自动转为实测，不再跳过。

### 当前实测记录（2026-12-26，Windows 原生，未用 WSL）

- 机器与工具：Intel64 32 逻辑 CPU，Windows `10.0.26300`，宿主 Python 3.14.11，MinGW-w64 GCC 16.2.0，CMake + Ninja。
- `python bootstrap/gate.py --win64 --no-build`（jobs=16）：**退出码 0**，总耗时 **61.37s**，`gate-win64.json` 的 `failures=[]`、`fixedpoint_passed=true`；`binary_sha256=3f450f0ba97b28c8badcab8c9e89d4c1cf4b57b76d04b217edbb5a553c955100`。
- 各 lane：`layout` 通过（188 个源文件 ≤1200 行、`selfhost_split_check: OK`，14.19s）；`test_win_corpus` 4/4；`ctest` **7/7**（13.60s）；`win_smoke` **60/60**（10.01s）；`fixedpoint` 通过（22 个单元零缓存、stage2/stage3 对象与 PE 逐字节一致，49.88s）；`O0`/`O2` 均 `selected=939, ok=921, skipped=18, failed=0`（44.27s / 48.88s；跳过原因：`posix-only` 11、`symlink-privilege` 3、`requires-openblas` 2、`requires-curl` 2）。
- 2026-12-24 及更早的 884/894 例基线、宿主 Python 3.11 记录与逐轮 lane 表已归档到 [archive/testing-round-records.md](archive/testing-round-records.md)。

### 当前实测记录（2026-12-26，Linux `--merge`，WSL Debian）

- `python3.14 bootstrap/gate.py --merge --jobs 4`（WSL 原生 ext4 独立副本 `/tmp/pa-gate`，与源码同内容）：**退出码 0**，`Native gate: 103.03s; failed=[]`；`binary_sha256=c21d5f7a0aa404c3b5a50bf884c84cf9a1950f625396dc89f5cea51735cc7baf`（与 `/mnt/d` 构建一致）。
- 关键 lane：`oracle`（asm 572 + e2e 36 + io 10 + e2e_neg 26 + io_neg 3 全过，27.21s）；`semantic_diff` 24 programs / 0 failures（13.71s）；`selfbuild` 通过（22 单元单次冷自编，44.49s）；`O0`/`O2` 各 206 例 + 10 专项全 ok（42.18s / 42.18s）；`test_codegen` 41 OK（18.42s）；`layout`（3.03s）、CTest 9/9 通过（13.16s）。
- 注意：在 `/mnt/d`（9p 文件系统）直接跑同一档位时 `semantic_diff` 会因 120s 预算只完成 18/24 例（0 failures）而判失败；WSL 内 `python3` 为 3.13，必须用 `python3.14` 否则多个单测因 PEP 649 延迟注解报 `NameError`。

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

首次构建、种子和 Windows 流程见 [bootstrap/README.md](../bootstrap/README.md)。日常增量重建用 `cmake --build build/native` 或 `bash tools/checkall.sh --dev`。开发工作流、调试命令和源码组织见 [development.md](development.md)；单个用例可按 basename 传给 `--case`，当前匹配 `tests/run` 语料与 10 个固定命名专项（`select_cases(names=...)`），不匹配 `tests/compiler` 语料。

Windows 原生构建、CTest、`tools/win_smoke.py` 与 `bootstrap/verify_win64.py` 由 GitHub Actions `selfhost.yml` 的 `windows` job 运行；Linux 上的 Win64 交叉构建与汇编/对象/PE 冒烟由 `cross-win64` job 运行。两者都不进入本机 `gate.py`/`checkall` 验收。本地交叉检查需要时先 `cmake --build build/native --target pyadamas_rt_win64`，再用 `PYADAMAS_BIN=build/native/pyadamas PYADAMAS_WIN64_RT=build/native/rt_win64_full.a bash tools/check_win64_target.sh` 手动检查（完整用法与已知边界见 [targets.md](targets.md)）。

旧套件脚本 `tests/run_tests.sh` 和差分脚本 `tools/difftest.sh` 仍保留在仓库中用于手动对照，但不在当前原生闸门/CI 调用链；当前双档语料由 `tools/selfhost_standalone.py` 在 gate 内驱动。

## 历史记录

- C++ 编译器时期的全闸门说明（旧选项、并行度、路径和测试数）见 [archive/testing-cpp.md](archive/testing-cpp.md)，不要按其中的旧命令操作。
- P28–P37 各阶段记录、标准库长尾批次、宿主 Python 升级、CI 复测、P0 测试清理、统一表驱动测试与性能/冷自编核算：[archive/testing-round-records.md](archive/testing-round-records.md)。
