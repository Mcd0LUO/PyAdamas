# 164 — R72 自举切换工程开关与自动回退（Phase 1/2，2026-12-13）

> 任务：交付「切到自举版」的工程开关与回退（Phase 1/2 最小可落地）——自举编译器（seed）可从发布/构建链作为默认前端使用，失败自动回退 C++ stage0。
> **不改 selfhost 编译器行为代码**（另有轨）；文件范围 `tools/**`、`docs/**`。
> 基线：master `fdf5cf8d`（R71 末）；工作树 `/src/luo-proj/.wt/r72-switch`（分支 `r72-switch`）。
> 口径：除非注明「引用」，本文数字均为本树实跑（命令见 §8）。共享机多轨并行，绝对墙钟只作同窗口参考。
> 相关：[162 R71 切换计划](162-r71-selfhost-switch-plan.md)、[124 自举替换计划](124-selfhost-replace-cpp-plan.md)、[163 R71 结果](163-r71-results.md)、[tools/pyadamas_selfhost.sh](../../tools/pyadamas_selfhost.sh)、[tools/selfhost_switch.sh](../../tools/selfhost_switch.sh)。

## 0. 结论（先看这个）

1. **工程开关已可切换 + 自动回退**：`tools/selfhost_switch.sh`（build/install/enable/disable/status/verify/dry-run）+ `tools/pyadamas_selfhost.sh`（自举优先薄驱动）+ `tools/selfhost_switch_verify.py`（验收）已落地；`tools/make_release.sh --with-selfhost` 可打「双前端发布布局」。发布包里 `bin/pyadamas` 就是自举薄驱动，失败自动回退 `bin/pyadamas-stage0`。
2. **设计核心是双保险**：① CLI/模式门（只认 `build/run/asm/check` 的 `-O0/-O2` 子集，其余直接 stage0）；② **等价性闸**（自举 asm 必须与 stage0 同档 asm 在 canonical 契约 env 下逐字节一致，否则回退）。闸不是保守洁癖：**无闸自举实测会静默错值**（§6.8：抽样 39 例自举接受中 3 例输出与 stage0 不一致），闸把这些全部挡回 stage0。
3. **实跑验收（本树）**：seed **21,479,296B**（sha256 `521ff3c3…`，L5 **82,513 行 / 3,214,271B**）；`--verify` **PASS**：canonical -O0 **572/572**（asm+IR 逐字节）、e2e/io **46/46**、tests/run 全量 767 例 build+run 抽样 **-O0 764/767 / -O2 764/767，0 输出不一致**（其余 3 例 stage0 自身同档 build 失败，基线同样跳过）；`--status/--disable` 干净回退；dry-run 零写盘；发布包双前端 9.3M（单 C++ 前端 4.5M）。
4. **状态定性（重要）**：**「默认前端」在工程链上已可切换**（wrapper 即 `bin/pyadamas`，自举不可用/不一致时自动回退），但**功能覆盖仍是 Phase 1 水平**：tests/run 里自举实际接管只有 **-O0 261/767（34%）**、**-O2 121/767（16%）**，其余走回退；`-O1/-O3`、`deps/tokens/ast/types/ir/cdecl/resolve` 一律回退。M4（pa -O2 == stage0 -O2 asm）**278/572=48.6%**（R71 补丁后已知回退窗口，与 lead 归因一致）。**这不是「M1/M4 已完成」的替代品**，162 号文档 G2/G3 硬门仍未达。
5. **负结论**：不能假设「pa 接受即等价」。无闸抽样（96 例 tests/run，stride 8）自举接受 39 例中 3 例输出错（7.7%）：`283_simd`（SIMD intrinsic 未建模）、`506_file_io`（lang_gaps/file 协议未建模）、`isinstance_neg_branch`（type_tags 标签路径未建模，实测 SIGSEGV）。等价性闸（`TYPE_TAGS` 不钉死、按 stage0 生产语义对拍）后同一批 96 例 **39 自举 / 57 回退 / 0 不一致**。→ 闸默认开，是「自举前端可安全默认」的必要条件。

## 1. 口径与环境

| 项 | 值 |
|---|---|
| 机器 | 48 逻辑核 Linux x86-64；多轨并行（本树窗口 loadavg 约 7–20） |
| 树 | `/src/luo-proj/.wt/r72-switch`（分支 `r72-switch`，基线 `fdf5cf8d`） |
| stage0（C++） | 本树 `build/r72-switch/pyadamas`：`pyadamas 0.952`，10,720,080B，sha256 `b3680a1c…`；`rt.o` 1,830,632B sha256 `dad3aa53…` |
| L5（自举编译器全量拼合源） | `tools/selfhost_seed.sh` 生成：**82,513 行 / 3,214,271B**，sha256 `f757306b…` |
| seed（自举二进制） | stage0 `-O2` 编 L5：**21,479,296B**，sha256 `521ff3c3…`（`-O2` 生产形态） |
| 构建耗时 | seed 链 **48s**（L5 拼合 32.4s + seed 构建 20.4s 冷 cache；共享机负载窗口） |
| state root | 本树 `build/r72-switch/sw`（`--root` 可换）；artifacts 里 wrapper sha256 `2ca3c14e…`（15,530B） |
| TMPDIR | `build/r72-switch/tmp`（磁盘卷；`/tmp` 是 tmpfs，沿用 R69 事故防护） |
| 语料 | `tests/selfhost/asm_cases` 572 例、`e2e_cases` 34 + `io_cases` 12、`tests/run` 767 例 |

路径契约：L5 绝对路径进产物，**seed sha 随 `--out` 路径变化**（同路径重建 sha 稳定：本树两次 `--build` 均为 `521ff3c3…`）；跨机器复现需固定路径（与 162 §1 同口径）。

## 2. 交付物与状态布局

| 文件 | 行数 | 作用 |
|---|---|---|
| `tools/pyadamas_selfhost.sh` | 358 | 自举优先薄驱动 + 自动回退 C++ stage0（可安装为 `bin/pyadamas`） |
| `tools/selfhost_switch.sh` | 580 | 工程开关：`--build/--install/--enable/--disable/--status/--verify/--dry-run` |
| `tools/selfhost_switch_verify.py` | 482 | 验收：canonical 逐字节 + e2e/io + tests/run build+run 抽样 |
| `tools/make_release.sh` | 154 | 新增 `--with-selfhost[=DIR]` 双前端发布布局（默认路径完全不变） |

状态目录（默认 `<repo>/build/selfhost-switch`）：

```
build/selfhost-switch/
  seed/                 selfhost_seed.sh 原始产物（L5_full.py / seed / manifest.json）
  artifacts/            --build 装配的规范布局
    bin/pyadamas            wrapper（自举优先 + 自动回退）
    bin/pyadamas-selfhost   seed（自举二进制）
    bin/pyadamas-stage0     C++ stage0（回退 + 下次构建 seed 的种子）
    bin/rt.o                自举产物链接用运行期对象
    stdlib/                 运行期 stdlib（回退 stage0 通过 PYADAMAS_STDLIB 指向它）
    manifest.json           stage0/L5/seed sha、构建命令、布局、回退策略、git head
    sha256sums.txt          bin/ 四个产物的 sha256
  current -> artifacts  --enable 创建的启用标记（--disable 删除）
  env                   --enable 生成的环境文件（PATH 前置 + 导出自举路径）
  verify.json           --verify 验收结果
  build.log             最近一次 --build 的完整日志
```

`--install DIR` 把 `artifacts/` 落成发布布局（`bin/` + `stdlib/` + `manifest.json`），安装后冒烟：`--version`（stage0 单一事实来源）、`deps --json`（回退）、`run -O0`（自举路径）三项。

## 3. 设计：三层回退结构

### 3.1 路由表（`tools/pyadamas_selfhost.sh`）

| mode | `-O0` | `-O2`（默认档） | `-O1/-O3` | 其它 mode |
|---|---|---|---|---|
| `build` / `run` | 自举 canonical asm + as+cc(rt.o)；闸通过才交付 | 自举 `--opt-level=2` canonical asm + 同档闸 | 回退 stage0 | — |
| `asm` | 自举 asm → stdout（契约 env 口径） | 同左（默认 -O2） | 回退 | — |
| `check` | seed 规范化 check（rc 0 接受）；拒绝时回退 stage0 定论 | 同左 | — | — |
| `deps` / `tokens` / `ast` / `types` / `ir` / `cdecl` / `resolve` | — | — | — | 一律回退 stage0 |

回退触发（任一条命中即 `exec stage0` 原 argv，stderr 打一行说明）：
1. **模式/选项门**：不在上表子集（未知 flag、`-I`、`--asan`、`--imports`、`-v`、`--` 之后参数用于非 run 等）。
2. **自举失败门**：自举二进制缺失、seed 返回非 0（不支持/拒绝/崩溃）、asm 为空、as/cc 链接失败、rt.o 缺失。
3. **等价性闸**：自举 asm 与 stage0 **同档** asm 在 canonical 契约 env 下不逐字节一致。

回退日志形如（`PYADAMAS_NO_FALLBACK=1` 关闭回退；`PYADAMAS_FORCE_STAGE0=1` 直达 stage0；`PYADAMAS_SELFHOST=0` 同前者）：

```
pyadamas_selfhost: 自举路径不可用（自举编译器拒绝/不支持 rc=1（pyadamas: uncaught ValueError: unsupported: import json member dumps））→ 自动回退 C++ stage0（PYADAMAS_NO_FALLBACK=1 可关闭；PYADAMAS_FORCE_STAGE0=1 可直达）
```

### 3.2 等价性闸（本轨的关键设计）

判据：`cmp 自举asm == stage0 asm -O<档>`，stage0 侧固定 canonical 契约 env（`PYADAMAS_NO_RA=1 / FWD_TEMP=0 / SLOT_FWD=0 / FWD_GLOBAL=0 / CALL_LEA=0 / INT_TESTFUSE=0 / STG_FWD=0 / LEN_CMP=0 / IDX_FAST=0 / RA_SLOTALIAS=0 / EXIT_DEC_ELIDE=0 / STR_INT_INLINE=1 / I2S_RANGE=0`，与 `tools/selfhost_asm_diff.sh`、`tools/selfhost_o2_asm_match.py` 的 M2/M4 口径同集），**但 `PYADAMAS_TYPE_TAGS` 故意不钉死**：stage0 生产默认对含 `isinstance` 的程序按需开标签，pa 未建模标签路径，因此这类程序会因 asm 不一致被回退（§6.8 的 `isinstance_neg_branch` 就是这样被挡住的）。

为什么用契约 env 而不是生产 env 对拍：pa（自举编译器）只复刻了 stage0 在简化开关下的 -O0/-O2 形态（M4 口径，见 145/140）；生产 env 还开 RA/向量化/FWD 等后端优化，asm 必然不同，但那些是**语义保持**优化。闸的语义是「自举产物 == stage0 同档产物（在已知等价口径下）」；一致即证明该程序 pa 建模完整，产物可直接交付。

`PYADAMAS_SELFHOST_UNGATED=1` 可关闸（只按「自举接受/拒绝」走，用于覆盖实验；**不建议作为用户默认**——§0.5 的静默错值反例）。

### 3.3 其它口径说明

- `asm` 模式下自举产物是**契约 env 形态**（与 stage0 生产 `-O0` peephole 形态可能逐字节不同，但都是合法 asm）；需要与 stage0 逐字节相同请 `PYADAMAS_FORCE_STAGE0=1`。
- `check` 自举路径输出是 seed 的**规范化**形式（`check: ok` / `check: error line=N`），与 stage0 的 `ok: <path> (N statements…)` 文本不同，rc 语义一致；自举拒绝时回退 stage0 定论（避免覆盖缺口造成假阴性）。
- `-O1/-O3` 不接自举：pa `--emit-level=o2` 之外的档位未实现/未验证（`-O2` 走 `--opt-level=2` canonical 路径，受闸保护）。

## 4. 切换步骤（build → verify → enable → 使用 → install/release）

```bash
# 0) 前置：C++ stage0 已构建（TMPDIR 用磁盘卷）
export TMPDIR=$PWD/build/<build>/tmp

# 1) 构建自举二进制 + 装配状态布局（清空继承 PYADAMAS_*、固定路径、冷 cache、sha 记录）
bash tools/selfhost_switch.sh --stage0 build/<build>/pyadamas --build

# 2) 验收（canonical -O0 572 + e2e/io + tests/run 抽样；--quick 为快速子集）
bash tools/selfhost_switch.sh --verify

# 3) 启用（current -> artifacts、写 env；此时 pyadamas = 自举薄驱动）
bash tools/selfhost_switch.sh --enable
source build/selfhost-switch/env        # 或直接用 build/selfhost-switch/current/bin/pyadamas
pyadamas run -O0 hello.py               # 自举路径（闸不过自动回退）

# 4) 打双前端发布包（bin/pyadamas=wrapper + bin/pyadamas-stage0 回退）
bash tools/make_release.sh build/<build> --with-selfhost=build/selfhost-switch/artifacts
```

`--build` 产物（本树实测）：L5 82,513 行 → seed 21,479,296B；artifacts 四个 bin sha 记入 `manifest.json`/`sha256sums.txt`；build.log 保留 seed 链完整日志。

## 5. 回滚四层（按触发条件，逐层更重）

| 层 | 动作 | 生效范围 | 实测 |
|---|---|---|---|
| a. 运行时环境变量 | `PYADAMAS_FORCE_STAGE0=1`（或 `PYADAMAS_SELFHOST=0`） | 单次调用/单进程 | wrapper 直接 `exec` stage0，输出与纯 stage0 逐字节一致（§6.3） |
| b. 开关停用 | `bash tools/selfhost_switch.sh --disable` | 删 `current` + `env`；默认路径回 C++ | 实测 current/env 删除、status 回「默认 C++ stage0」、artifacts 保留可立即 --enable（§6.5） |
| c. 换回二进制 | 发布包内直接改用 `bin/pyadamas-stage0`（或软链 `pyadamas -> pyadamas-stage0`） | 单机/单包 | 布局自带 stage0；wrapper 也识别 `PYADAMAS_STAGE0_BIN` |
| d. 代码层 revert | revert 本轨提交（新增脚本 + docs + make_release 可选 flag） | 全仓 | 默认发布/构建路径零改动：不传 `--with-selfhost` 时 `make_release.sh` 行为与之前一致（§6.7 对照 4.5M 包） |

回滚演练记录见 §6.5；切换前建议在发布包上做一次「自举拒绝 → 自动回退 → 同用例输出一致」演练。

## 6. 验收记录（本树实跑）

### 6.1 `--build`（自举二进制 + 布局 + sha 记录）

- 命令：`bash tools/selfhost_switch.sh --stage0 build/r72-switch/pyadamas --build`（state root `build/r72-switch/sw`）。
- 结果：L5 82,513 行 / 3,214,271B（拼合 32.4s）→ seed **21,479,296B / sha256 `521ff3c3…`**（stage0 -O2 冷 cache 20.4s）；artifacts 装配 4 个 bin + stdlib 57 个 .py；冒烟「自举 build+run stdout == CPython；deps 回退 stage0」OK；manifest 写全 stage0/L5/seed sha 与构建命令。
- 确定性：同 `--out` 路径两次重建 seed sha 相同（`521ff3c3…`）。

### 6.2 `--verify`（默认口径；全量 572 + 46 + tests/run 抽样）

| 项 | 结果 | 耗时 |
|---|---|---|
| canonical -O0（seed canonical asm+IR vs stage0 -O0 契约 env） | **572/572 PASS**（asm 与中间 IR 均逐字节） | 2.8s |
| M4 信息项（seed -O2 canonical asm vs stage0 -O2 契约 env） | **278/572 逐字节（48.6%），294 失配**（R71 补丁后已知回退窗口；不参与 PASS/FAIL，仅作趋势记录） | 1.8s |
| e2e/io（安装布局 wrapper build+run vs CPython3） | **46/46 PASS**（走自举 46 / 回退 0） | 1.2s |
| tests/run 抽样 -O0（wrapper vs 纯 stage0 同档 build+run） | **26/26 PASS**（走自举 7 / 回退 19） | 0.7s |
| tests/run 抽样 -O2 | **13/13 PASS**（走自举 5 / 回退 8） | 4.7s |
| 合计 | **RESULT: PASS**（`verify.json`） | 约 12s |

### 6.3 wrapper 模式矩阵实测

| 命令 | 路径 | 结果 |
|---|---|---|
| `pyadamas_selfhost.sh build -O0 -o out tests/run/01_basics.py` | 自举 | rc=0，产物运行输出与 stage0 -O0/CPython 一致 |
| `pyadamas_selfhost.sh build -O0 -o out tests/run/100_linalg.py` | 自举拒绝（import 成员表未建模）→ 回退 | rc=0（stage0 产物），stderr 一行回退说明 |
| `pyadamas_selfhost.sh build -O2 -o out tests/selfhost/asm_cases/rec_fact.py` | 自举（-O2 闸通过） | rc=0，输出与 stage0 -O2 一致 |
| `pyadamas_selfhost.sh build -O1 … rec_fact.py` | 回退 | stderr「自举只支持 -O0/-O2」 |
| `pyadamas_selfhost.sh run -O0 tests/selfhost/io_cases/argv_echo.py -- a b` | 自举 | argv/输出与 CPython 一致 |
| `pyadamas_selfhost.sh asm -O0 tests/run/01_basics.py` | 自举 | 1144 行 canonical asm（契约 env 形态） |
| `pyadamas_selfhost.sh check tests/run/01_basics.py` | 自举 | `check: ok`，rc=0 |
| `echo "x = 1" | pyadamas_selfhost.sh deps --json /dev/stdin` | 回退 | rc=0，deps JSON 正常 |
| `PYADAMAS_NO_FALLBACK=1 … run 01_basics.py`（默认 -O2 可自举） | — | 仍走自举（不经回退） |
| `PYADAMAS_NO_FALLBACK=1 … build -O1 …` | 失败可见 | rc=2 + 明确说明 |
| `PYADAMAS_FORCE_STAGE0=1 … run -O0 01_basics.py` | 强制 stage0 | 输出 == 纯 stage0 |

### 6.4 wrapper 在 tests/run 上的 build+run 抽样（全量 767，验收项 ④）

命令（全量口径）：`bash tools/selfhost_switch.sh --verify --tests-run-target 0 --jobs 12`（每个用例：wrapper build + 运行 vs 纯 stage0 同档 build + 运行，比对 stdout+rc；输出不一致时两侧各自重跑排除运行时非确定性）。

| 档位 | PASS | 走自举 | 走回退 | 输出不一致 | 跳过（stage0 同档 build 失败） |
|---|---|---|---|---|---|
| `-O0` | **764/767** | 261 | 503 | **0** | 3：`340_exc_class_value.py` `341_io_stringio.py` `350_traceback_exc_info.py` |
| `-O2`（默认档） | **764/767** | 121 | 643 | **0** | 同上 3 例 |

读法：**只要 wrapper 交付了自举产物，输出就与纯 stage0 同档一致（0 不一致）**——这是等价性闸的直接效果；回退路径本身就是 stage0 原 argv，天然一致。3 例跳过是 stage0 `-O0/-O2` 自身 build 失败（lang_gaps 语义类），基线同样跳过，不是自举引入的差异。

### 6.5 `--status` / `--disable` 干净回退 + dry-run 零写盘

实测（节选）：

```
--- B1 enable → RESULT: 已启用自举前端（current -> …/artifacts）
--- B3 source env && pyadamas run -O0 tests/selfhost/e2e_cases/rec_fact.py → 120 / 3628800 / 1
--- B4 status（启用）→ 模式: 自举（wrapper）+ 自动回退 C++ stage0 [已启用]；seed 521ff3c3… (sha 一致)；最近验收 PASS (canonical 572/572; e2e/io 46/46)
--- B5 disable → RESULT: 已停用自举前端（current/env 已删除；默认路径回到 C++ stage0）
--- B6 回退后 current/env: No such file or directory（两者都消失）
--- B7 status（停用）→ 模式: 默认 C++ stage0（自举未启用）
```

dry-run 零写盘（判定：全新 root 不被创建；已有 root 下 `find -newer marker` 为空；install 目标不创建；current/env 不出现）：

```
A1 --build --dry-run（全新 root）→ NEW_ROOT_NOT_CREATED=OK
A2 --install /tmp/r72-dry-install --dry-run → INSTALL_TARGET_NOT_CREATED=OK
A3 --enable --dry-run / A4 --disable --dry-run / A5 --verify --dry-run → rc=0（只打印计划）
A6 STATE_ROOT_UNTOUCHED=OK（dry-run 前后 state root 无新文件/新 mtime）
```

### 6.6 `--install` 发布布局（安装后冒烟）

- 命令：`bash tools/selfhost_switch.sh --install /tmp/r72-dist-test`。
- 布局：`bin/pyadamas`（wrapper）、`bin/pyadamas-selfhost`、`bin/pyadamas-stage0`、`bin/rt.o`、`stdlib/`、`manifest.json`（含 `install.installed_to/at`）、`sha256sums.txt`。
- 安装后冒烟：`--version` → `pyadamas 0.952`；`deps --json`（回退 stage0）OK；`run -O0`（自举路径）build+run 输出 == CPython。
- 换 cwd（`cd /tmp`）用安装目录直接跑 `run -O0 rec_fact.py` → `120 / 3628800 / 1`（自举路径只用包内 `bin/rt.o`，不依赖构建目录）。

### 6.7 `make_release.sh --with-selfhost` 双前端发布包

- 命令：`bash tools/make_release.sh build/r72-switch --with-selfhost=build/r72-switch/sw/artifacts`。
- 结果：`dist/pyadamas-0.952-linux-x86_64.tar.gz` **9.3M**；内容 `bin/pyadamas`（wrapper）+ `bin/pyadamas-selfhost` + `bin/pyadamas-stage0` + `bin/rt.o` + `stdlib/` + `manifest.json`（`release.frontend=selfhost-wrapper + stage0 fallback`）+ `RELEASE.txt`（回退/闸门说明）。
- 包内自检（解包到临时目录、换 cwd、不设环境变量）：`run`（默认 -O2，含 import → 自动回退 stage0）输出 == CPython；`run -O0`（自举路径，无 import 程序）输出 == CPython；`deps`（回退）返回 `pyadamas-deps` JSON。
- 对照（不带 flag）：单 C++ 前端包 **4.5M**，布局与行为同切换前（本轨对默认发布链零行为改动）。

### 6.8 负结论：无闸自举的静默错值（闸的存在理由）

无闸模式（`PYADAMAS_SELFHOST_UNGATED=1`，自举接受即交付）在 tests/run 抽样（96 例，stride 8）复现 3 例「自举接受但产物错」：

| 用例 | 症状 | 根因（pa 未建模） |
|---|---|---|
| `283_simd.py` | 输出与 stage0 不一致（首个数字即错） | SIMD intrinsic / 向量化语义 |
| `506_file_io.py` | 输出截断（with_exc/encoding/strict 段缺失） | lang_gaps / file 协议 |
| `isinstance_neg_branch.py` | SIGSEGV（rc=-11，stdout 空） | type_tags 标签路径 |

开启等价性闸（默认）后同一批 96 例：**39 自举 / 57 回退 / 0 不一致**。这三个用例在挡回后由 stage0 正确处理。→ **不能把「pa 接受」当作等价证明；闸是自举前端的必要安全网**（也是本轨不改 selfhost 行为、在工具层兜住覆盖缺口的做法）。

## 7. 限制与剩余工作（明确未达/判负）

1. **覆盖仍是最大阻断（M1）**：tests/run 全量里自举实际接管 -O0 261/767（34%）、-O2 121/767（16%）；其余（pa 拒绝 + 闸不一致）自动回退。要真正「用户默认全是自举」，必须等 M1 覆盖与 M4 parity 收敛；本开关不改变覆盖结论。
2. **M4 -O2 parity 48.6%（278/572）**：R71 补丁后已知回退（debug_origin/EH/gen/import 后端改动；lead 已归因，另有 m4-align 轨）。本轨不改 selfhost；闸保证不对用户交付错值，但 -O2 自举接管率受其限制。**该轨修复后本开关自动受益（无需改 wrapper）**。
3. **档位/模式限制**：`-O1/-O3` 无自举路径；`deps/tokens/ast/types/ir/cdecl/resolve` 恒回退；`check` 自举输出为规范化文本（非 stage0 逐字节）；`asm` 自举产物为契约 env 形态。
4. **回退二进制可移植性**：stage0 回退侧仍用其**编译期 rt.o 绝对路径**（C++ 构建链既有行为，未在 tools 层修复）；发布包在构建机/保留构建目录的机器上回退完整可用；自举路径只用包内 `bin/rt.o`，可跨机运行（被自举接受的程序）。跨机回退需 src 侧支持 rt.o 覆盖（不在本轮文件范围）。
5. **纯自举仍不可行**：生产二进制必须保持 hybrid（C++ stage0 只当种子）；`selfhost_seed.sh --verify` 的 P1==P2/stage2==stage3 属于构建面判据；stage2 自举产物体积/速度仍显著劣于 stage0 -O2（162 §5.4）。
6. **未接 CI/nightly**：本轨只交付开关/发布/验收命令；nightly/CI lane（162 Phase 1 第 2–3 项）未接线，属下一步。
7. **seed 构建成本**：本树 48s/次（L5 拼合 32.4s + seed 20.4s），适合 nightly/发版，不适合每次提交；checkall 未纳入（避免日常闸门变慢）。

## 8. 复现命令（本文全部数字）

```bash
# 0) 工作树 + stage0 构建（TMPDIR 必须指到磁盘卷）
git -C /src/luo-proj/pyadamas worktree add /src/luo-proj/.wt/r72-switch -b r72-switch fdf5cf8d
cd /src/luo-proj/.wt/r72-switch
TMPDIR=$PWD/build/r72-switch/tmp cmake -S . -B build/r72-switch -G Ninja -DCMAKE_BUILD_TYPE=Release
TMPDIR=$PWD/build/r72-switch/tmp cmake --build build/r72-switch -j8
export TMPDIR=$PWD/build/r72-switch/tmp

# 1) 构建自举二进制 + 状态布局（seed 21.48MB；同路径重建 sha 稳定）
bash tools/selfhost_switch.sh --stage0 build/r72-switch/pyadamas --root build/r72-switch/sw --build

# 2) 验收（默认抽样；--tests-run-target 0 = tests/run 全量 767 例两档）
bash tools/selfhost_switch.sh --stage0 build/r72-switch/pyadamas --root build/r72-switch/sw --verify --jobs 12
bash tools/selfhost_switch.sh --stage0 build/r72-switch/pyadamas --root build/r72-switch/sw --verify --tests-run-target 0 --jobs 12

# 3) 开关/回退演练（dry-run 零写盘见 §6.5）
bash tools/selfhost_switch.sh --root build/r72-switch/sw --build --dry-run
bash tools/selfhost_switch.sh --root build/r72-switch/sw --enable
bash tools/selfhost_switch.sh --root build/r72-switch/sw --status
bash tools/selfhost_switch.sh --root build/r72-switch/sw --disable

# 4) 安装布局 + 双前端发布包
bash tools/selfhost_switch.sh --root build/r72-switch/sw --install /tmp/r72-dist-test
bash tools/make_release.sh build/r72-switch --with-selfhost=build/r72-switch/sw/artifacts
```

## 9. 交付物清单

- `tools/pyadamas_selfhost.sh`（新增）：自举优先薄驱动 + 自动回退 + 等价性闸。
- `tools/selfhost_switch.sh`（新增）：build/install/enable/disable/status/verify/dry-run。
- `tools/selfhost_switch_verify.py`（新增）：canonical -O0 逐字节 + e2e/io + tests/run build+run 抽样。
- `tools/make_release.sh`（改）：`--with-selfhost[=DIR]` 双前端发布布局（默认行为不变）。
- `docs/arch/164-r72-selfhost-switch.md`（本文件）、`docs/index.md` 与 `tools/README.md` 入口。
- 数据（不提交）：`build/r72-switch/sw/{build.log,verify.json,artifacts/manifest.json}`、`build/r72-switch/probe/**`、`dist/*.tar.gz`。
