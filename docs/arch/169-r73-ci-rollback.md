# R73 自举前端的 CI / 发布 / 回滚演练（169）

> 状态：已落地（R73，2026-12-13）。本轮**不改编译器行为**（不动 `src/`、`runtime/`、`selfhost/`），
> 只把 R72 落地的自举切换通道（`docs/arch/164-r72-selfhost-switch.md`）接进 CI、发布与回滚演练。
> 所有数字均在代码基线 `58853a2f`（pyadamas 0.952）+ 本分支工具提交 `aa28a319` 的树上本机实跑，口径写在每节里。

## 0. 结论（TL;DR）

- 新增 `tools/ci_selfhost.sh`：一条命令跑完 **seed 构建 → 切换验收 → 回退矩阵 → 阈值 → artifact manifest**。
  本机两次实跑均 **PASS**：空载 **113 s**（seed 55 / verify 7 / matrix 49 / 打包 1），并行负载 **158 s**
  （seed 80 / verify 6 / matrix 69），数字完全一致；产物含 `manifest.json`（schema `pyadamas-ci-selfhost/1`）
  与 9.3 MB artifacts 包；`--dry-run` 零写盘、退出码 0/1/2 分明。
- 新增阈值基线 `tools/selfhost_ci_baseline.json`（本树实测：canonical 接受 **425/767 = 55.41%**、
  P0 **17**、fallback parity **32/32**、stage0 拒绝 **0**）；`--update-baseline` 用实测刷新，CI 只读不写。
- 新增 `.github/workflows/selfhost.yml`（advisory / **非阻塞** lane）与 `release.yml` 的 seed 构建 +
  快速验收 + artifact 上传步骤；release 包本身**仍按单 C++ 前端**产出（翻默认是后续决定，见 §6）。
- 新增 `tools/selfhost_rollback_drill.sh`：双前端包安装 → 坏 seed 强制失败自动回退 → fail-closed →
  **回滚四层**实跑；本机 **PASS，13.7 s（最终树复跑 14.1 s），10 层 + 60 条逐用例断言 0 失败**，回退产物 stdout+rc 与纯 stage0 逐字节一致。
- 数字：全量切换验收（独立复跑）canonical -O0 **572/572**、e2e/io **46/46**、tests/run 抽样 -O0 **26/26** /
  -O2 **13/13**；回退矩阵 767 例、fallback 演练 32/32、P0 17 例（12 lowering + 4 contract_mask + 1 mixed）。

## 1. 背景与目标

R72 把自举前端做成可切换通道：自举优先 + 自动回退 C++ stage0 + 等价性闸（164 号），并给了验收脚本
（`tools/selfhost_switch.sh --verify`）与回退矩阵（165 号）。R73 补的是**工程闭环**：

| 缺口 | 本轮动作 |
|---|---|
| 只在手工跑，CI 里没有确定性闸门 | `tools/ci_selfhost.sh`（本地/CI 通用，五步流水线 + artifact manifest） |
| 没有「阈值」概念，数字漂移只能人眼看 | 阈值基线 `tools/selfhost_ci_baseline.json` + 5 项 PASS/FAIL 检查 |
| 发布链没有自举产物 | `release.yml` 加 seed 构建/快速验收/artifact 上传（非阻塞） |
| 「真出问题能不能退回来」没实跑过 | `tools/selfhost_rollback_drill.sh` 四层回滚演练 + 证据 |

约束：不改编译器行为；不把自举升成 required check（用户面 4 硬门仍未达，见 162/164）；
所有产物写 `build/`（已 gitignore），不进版本库。

## 2. CI lane：`tools/ci_selfhost.sh`

### 2.1 五步流水线

```bash
bash tools/ci_selfhost.sh --stage0 build/lead/pyadamas \
    --out build/ci-selfhost/run --root build/ci-selfhost/state --jobs 4
```

| 步 | 动作（复用件） | 本机耗时（空载 / 并行负载） | 失败含义 |
|---|---|---|---|
| 1/5 | `selfhost_switch.sh --build`（C++ stage0 从 L5 拼合源构建 seed + 装配 artifacts） | 55 s / 80 s | seed 构建/冒烟坏 → rc=1 |
| 2/5 | `selfhost_switch.sh --verify --quick`（canonical -O0 48 例 + e2e/io 12 例） | 7 s / 6 s | 切换验收不过 → rc=1 |
| 3/5 | `selfhost_fallback_matrix.py matrix/fallback/bugs`（767 例矩阵 + 32 样例回退演练 + P0 复核） | 49 s / 69 s | 命令/样例不等 → rc=1 |
| 4/5 | 阈值检查（对 `selfhost_ci_baseline.json`） | <1 s | 阈值超限 → rc=1 |
| 5/5 | 写 `manifest.json` + 打包 artifacts `pyadamas-selfhost-<head>.tar.gz` | 1 s | tar 失败 → rc=1 |

- 环境/参数错误（缺 stage0/rt.o/python3/as/cc、state root 被并发占用）→ **rc=2**，不误报成「闸门失败」；
  全部通过 → **rc=0**。`--quick`（默认）/`--full` 选验收口径；`--no-matrix` 只跑 1+2 步（本地快跑，不做阈值判定）。
- `--dry-run`：只打印计划（路径/命令/阈值来源），**不 mkdir、不构建、不调外部命令**；已实测目录不存在、
  `git status --porcelain` 前后不变、rc=0。
- `--summary FILE`：把 manifest 渲染成 markdown（CI job summary 用，零写盘；同时识别 switch artifacts manifest）。
- 环境净化与 `selfhost_seed.sh` 同口径（剥离继承的 `PYADAMAS_*`，固定 `TMPDIR`），保证 CI 与本地可复现。
- 同一 `--root` 加 `flock -n` 互斥，避免两个 job 抢 artifacts/current。

### 2.2 artifact manifest（`<out>/manifest.json`）

schema `pyadamas-ci-selfhost/1`，关键字段：

| 字段 | 内容（本机实测值） |
|---|---|
| `verdict` / `failed_steps` | `pass` / `[]` |
| `git.head`、`host` | `58853a2f`、linux x86_64 / 96 核 |
| `duration_s` | `{total 113, build 55, verify 7, matrix 49}`（空载）/ `{total 158, build 80, verify 6, matrix 69}`（负载） |
| `verify` | `ok=true`，canonical -O0 48/48，e2e/io 12/12 |
| `matrix` | total 767、stage0_accept 767、pa_accept（可运行）327、link_fail 98、canonical 接受 425（55.41%）、reject 342、parity_same 310 / diff 17、p0 17 |
| `fallback` | samples 32、pass 32、fail 0、stdout/rc 全同；失败 pa 浪费 median 28–47 ms / p95 347–537 ms |
| `bugs` | 17 例 = lowering_divergence 12 + contract_mask 4 + mixed 1 |
| `thresholds` | 5 项检查明细 + baseline 路径/sha |
| `artifacts` | seed（21,691,424 B、-O2、sha 7e47d9dd…）、L5（3,243,102 B / 83,273 行 / sha 16c875e6…）、stage0（10,720,080 B / sha 3acfce0e…）、wrapper（15,530 B / sha 2ca3c14e…）、package（9,674,543 B、sha 378bc109…）、各 json/log 的 sha256 |

> seed 二进制的 sha **依赖状态目录绝对路径**（L5 绝对路径进产物，含 DWARF：162 号 + `selfhost_seed.sh` 口径）。
> 同一 `--root` 下可复现；换 `--root`/机器后 seed sha 不同是预期，**跨构建比较 seed sha 无意义**；
> 可比较的是 L5 sha（本树 `16c875e6…`，与路径无关）+ canonical 逐字节 + fixedpoint。

## 3. 阈值与基线

`tools/selfhost_ci_baseline.json` 只读基线（本树实测写入，随 PR 提交），`tools/ci_selfhost.sh` 默认读它；
文件缺失时用内置默认（accept 54.4%、P0 17、stage0 拒绝 0）并在输出里标注 `<内置默认>`。

| 检查 | 判据 | 本树实测 | 为什么这么定 |
|---|---|---|---|
| `accept_rate` | canonical 接受率 ≥ 基线（写入时留 1 pp 容差） | 55.41% ≥ 54.41% | 自举能力主指标；接受 = runnable 327 + link_fail 98（模块 import 暂不支持，属已知缺口，计入能力面） |
| `p0_candidates` | ≤ 基线（**只降不升**） | 17 ≤ 17 | 165 号的 P0 盲区是真实静默错值风险，涨一个都要人看 |
| `stage0_reject` | = 0 | 0 | stage0 拒绝说明矩阵语料本身有问题，不是自举的数据 |
| `fallback_parity` | 100%（stdout+rc 与纯 stage0 一致） | 32/32 | 自动回退的正确性硬门：回退必须**完全等价**，否则比不回退更危险 |
| `bugs_review` | P0 候选逐例复核完成 | 17 == 17 | 防止 bugs 阶段静默漏跑 |

口径说明：

- `matrix.summary.pa_accept`（327）是**可运行**数（canonical 接受且 cc 链接成功）；`pa_link_fail`（98）单独计。
  阈值用「canonical 接受 = 327+98 = 425/767 = 55.41%」，与 165 号文档的「接受 425（55.4%）」同口径；
  runnable 42.63% 只记录、不判（模块编译链是已知未接项，判它会和 M1 覆盖目标混在一起）。
- `pa_reject`（342）与 `pa_link_fail`（98）**不做阈值**：语料/模块支持变化都会动，作为趋势数字保留。
- 更新流程：本地 `bash tools/ci_selfhost.sh --update-baseline`（先用本次实测刷新基线再判，当次即按新阈值判定）；
  CI 永远不写基线（只读 artifact 中的 `thresholds.json`/`manifest.json`）。基线变更随提交 review。
- 与 nightly lane（`tools/nightly_selfhost.sh`，154 号）的分工：nightly 关注「趋势 / P0 只降不升」并使用
  `build/nightly/selfhost/p0-baseline.txt`；CI lane 是「确定阈值 + 可复现 artifact」。两者共用同一批工具，
  基线机制暂各自独立（合并成单一事实来源列为未接项，见 §6）。
## 4. 发布 artifact

### 4.1 包布局

`<out>/pyadamas-selfhost-<head>.tar.gz`（本机 9.3 MB / 9,674,518 B，90 entries）：

```
./bin/pyadamas            自举薄驱动（自举优先 + 自动回退 C++ stage0）
./bin/pyadamas-selfhost   自举二进制（seed = stage0 -O2 编 L5，21,691,424 B）
./bin/pyadamas-stage0     C++ stage0（回退 + 下次 seed 构建的种子）
./bin/rt.o                自举产物链接用运行期对象
./stdlib/                 57 个 .py（+ sigs）
./manifest.json           stage0/L5/seed sha、构建命令、git head
./sha256sums.txt
```

可直接 `tar xzf ... && ./bin/pyadamas run hello.py`；回滚开关见 §5。

### 4.2 workflow

| 文件 | 内容 | 阻塞性 |
|---|---|---|
| `.github/workflows/selfhost.yml`（新） | 构建 stage0 → `tools/ci_selfhost.sh --jobs 4` → job summary（`--summary`）→ 上传 artifact（manifest/thresholds/verify/tar/log） | **非阻塞**：job 级 `continue-on-error: true` |
| `.github/workflows/release.yml`（改） | 冒烟后追加「构建 seed」「快速验收（`--verify --quick`）」「seed 摘要」「上传 seed artifact」 | **非阻塞**：两步都 `continue-on-error: true`，失败只标黄 |

触发：`selfhost.yml` 在 PR/push（命中 `selfhost/**`、`tools/selfhost*`、`src/**`、`runtime/**` 等路径）与
手动 `workflow_dispatch` 跑；`concurrency` 按 ref 取消旧跑。

为什么非阻塞：自举前端尚未翻默认（R72 结论：canonical 接受 55.4% / 可运行 42.6%，162 号 G2/G3 硬门未达），
让它在 PR 上红会挡住主线的正确性/性能工作。本 lane 的职责是**先攒趋势与可复现 artifact**；
等 M1/M4 达标后，把 job 的 `continue-on-error` 去掉升为 required。

### 4.3 CI 环境依赖（可选 / 换镜像时）

`tools/ci_selfhost.sh` 依赖 `python3`、`as`、`cc`、`ld`、`sha256sum`、`tar`、`git`、`flock`（stage0 由 job 预先构建）。
GitHub `ubuntu-latest` 自带上述工具，只需 `apt-get install -y ninja-build`；若换用精简镜像导致 python3/cmake
缺失，在「安装依赖」步骤补 `apt-get install -y python3 cmake binutils build-essential` 即可。
本地等价命令（已构建 stage0 后）：`bash tools/ci_selfhost.sh --stage0 build/lead/pyadamas`。

## 5. 回滚四层演练：`tools/selfhost_rollback_drill.sh`

### 5.1 链路

```bash
bash tools/selfhost_rollback_drill.sh --root build/selfhost-switch --no-build   # 复用已构建 artifacts
```

`[1/6]` 用 `selfhost_switch.sh --install` 落双前端包（含安装后冒烟）→ `[2/6]` 纯 C++ stage0 跑 6 用例 ×
（`-O0`、默认 `-O2`）记 oracle → `[3/6]` 强制自举失败 / 正常接管 / fail-closed / 第 1 层 → `[4/6]` 第 2 层
`--enable`/`--disable` → `[5/6]` 第 3 层换回 `bin/pyadamas-stage0` → `[6/6]` 第 4 层 revert 提交。

强制自举失败的做法：把 `PYADAMAS_SELFHOST_BIN` 指到「退出 3」的坏 seed，断言 wrapper **打印自动回退**且
产物 stdout+rc 与 oracle 逐字节一致；同时 `PYADAMAS_NO_FALLBACK=1` 必须 fail-closed（rc≠0 且打印「禁止回退」），
证明坏 seed 真被调用、回退不是「假象成功」。

### 5.2 四层定义与实跑结果

| # | 回滚层 | 演练断言 | 实测 |
|---|---|---|---|
| 1 | `PYADAMAS_FORCE_STAGE0=1` | 6 用例 ×2 档输出 == oracle、无回退 | PASS 1816 ms |
| 2 | `--disable`（删 current/env） | enable 后 current/bin 输出 == oracle；disable 后 current/env 消失、`--status` 回「默认 C++ stage0」、输出仍 == oracle | PASS 1967 + 1174 ms |
| 3 | 启动器换回 `bin/pyadamas-stage0` | launcher sha == stage0 sha、输出 == oracle；恢复 wrapper 后 sha 一致 | PASS 760 ms |
| 4 | revert 提交 | 临时 git 仓库提交坏启动器（rc=9）→ `git revert` → wrapper sha 恢复 == good sha、输出 == oracle | PASS 1234 ms |

辅助层同时 PASS：`install`（双前端包 + 冒烟，44 ms）、`oracle`（纯 stage0 基准，1321 ms）、`selfhost-normal`
（自举路径真实接管：-O0 6/6 无回退、默认 -O2 输出亦一致，3879 ms）、`forced-fail-fallback`（坏 seed → 自动回退，
844 ms）、`failclosed`（NO_FALLBACK 不静默成功，891 ms）。**总 13.7 s（最终树复跑 14.1 s），10 层全 PASS，60 条逐用例断言 0 失败**。

证据（`--out`，默认 `build/rollback-drill/run-<ts>/`）：`drill.txt` / `drill.json`（逐层 ms + 逐用例明细）、
`cases.tsv`、`oracle/<case>/<level>/`、`runs/<layer>/<case>/<level>/{out,err,rc}`、`install/`、`revert-repo/`。
第 4 层是**临时 git 仓库**（`git init` + 坏提交 + `git revert`），不触碰主树历史。

### 5.3 注意事项

- 演练要求 `--root` 处于**未启用**状态（无 `current`/`env`），避免把用户当前通道关掉；脚本检测到已启用会 rc=2 退出。
- 回退侧 stage0 沿用其**编译期 rt.o 绝对路径**（R72 已知限制）：本机（构建机）回退完整可用；跨机只能验证
  自举产物路径。发布包里的 stage0 在构建机上可直接用，跨机回退需同路径 rt.o（§6 未接项）。
- `--dry-run` 同样零写盘；`--cases` 可换用例集（默认 `arith_basic control_if func_basic rec_fact list_bubble_sort str_basic`）。
## 6. 未接项 / 限制

1. **未把自举 lane 升为 required check**：等 162 号 G2/G3（M1 覆盖 / M4 -O2）达标后再翻；当前 `continue-on-error`。
2. **release 包仍是单 C++ 前端**：`make_release.sh --with-selfhost` 已支持双前端布局，但翻默认前发布包不带自举
   （避免用户拿到 42.6% 可运行面的默认前端）。seed 只作为独立 artifact 上传。
3. **seed sha 跨 `--root` 不可比**（L5 绝对路径进 DWARF）；如需可复现 seed，可考虑 `--build-id=none`/strip 或固定
   状态目录，均未做（会动链接形态，超出「不改编译器行为」边界）。
4. **矩阵阈值只在全量 767 例上算**；CI runner 是 4 vCPU，本机 96 核 / 16 jobs 跑 49 s，runner 上只会更慢
   （job timeout 45 min 留足），**未在 GitHub runner 实测耗时**——这是推断不是实测数字。
5. **CI 与 nightly 的基线机制各自独立**（`tools/selfhost_ci_baseline.json` vs `build/nightly/selfhost/p0-baseline.txt`），
   合并成单一事实来源留待后续；nightly 仍是趋势 / P0 看板，CI 是确定阈值。
6. **回退矩阵的 link_fail（98）与 reject（342）不设阈值**，模块编译链是已知未接项（166 号 CLI 的负结论）。
7. **drill 的用例集只有 6 个**（覆盖算术/分支/函数/递归/列表/字符串），未覆盖浮点/异常/容器边界；
   扩展用例集是一行 `--cases` 的事，但每加一个用例 ≈ +2 次自举编译 +2 次 stage0 编译，按需加。
8. **workflow 未在本仓 CI 实跑**（本环境没有 GitHub runner）：YAML 已用 `yaml.safe_load` 校验、步骤命令本地等价跑过，
   但 GitHub 端的执行结果要等首次 push 后确认；这是本轮唯一没有端到端实跑证据的环节。

## 7. 命令速查

```bash
# CI 闸门（本地/CI 通用；先构建 stage0）
bash tools/ci_selfhost.sh --dry-run                       # 只打印计划（零副作用）
bash tools/ci_selfhost.sh --stage0 build/lead/pyadamas     # quick 验收 + 矩阵阈值 + 打包（~113s / 96 核）
bash tools/ci_selfhost.sh --no-matrix                      # 只 seed + quick verify（本地快跑）
bash tools/ci_selfhost.sh --full                           # canonical 全量 572 例验收
bash tools/ci_selfhost.sh --update-baseline                # 用实测刷新阈值基线（随 PR 提交）
bash tools/ci_selfhost.sh --summary build/ci-selfhost/run/manifest.json   # 渲染 job summary

# 回滚四层演练
bash tools/selfhost_rollback_drill.sh --dry-run
bash tools/selfhost_rollback_drill.sh --root build/selfhost-switch --no-build

# 底层通道（R72）
bash tools/selfhost_switch.sh --build|--verify [--quick]|--install DIR|--enable|--disable|--status
bash tools/nightly_selfhost.sh --quick --matrix            # 夜间趋势/P0（154 号）
```

## 8. 本轮实跑证据索引（工作树 `r73-ci`，head 58853a2f）

| 证据 | 路径（worktree 内） | 关键数字 |
|---|---|---|
| CI 闸门（PASS，最终代码） | `build/r73-ci/ci-final/{manifest.json,thresholds.json,ci.log}` | 158 s（负载）/113 s（空载）；5/5 PASS；tar 9,674,543 B（`pyadamas-selfhost-aa28a319.tar.gz`） |
| 全量验收（独立复跑） | `build/r73-ci/ci-state2/verify.json` | canonical 572/572、e2e 46/46、抽样 26/26 + 13/13 |
| 阈值基线 | `tools/selfhost_ci_baseline.json` | accept 55.41%、P0 17、fallback 32/32 |
| 回滚四层演练（PASS，最终代码） | `build/r73-ci/drill-final/{drill.json,drill.txt,cases.tsv}` | 14.1 s（首跑 13.7 s）；10 层；60 断言 0 失败 |
| 回退矩阵原始数据 | `build/r73-ci/ci-final/{matrix.json,fallback.json,bugs.json}` | 767 例；32/32 回退等价；P0 17 |
| 本地快跑口径（`--no-matrix`） | `build/r73-ci/ci-nomatrix2/` | 59 s，seed+quick verify PASS，矩阵/阈值 SKIP |
