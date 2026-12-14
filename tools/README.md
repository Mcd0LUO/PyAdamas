# tools —— 开发基础设施

当前主线用 [离线引导](../bootstrap/README.md) 构建 `src/`。`selfhost_manifest.py`、`compiler_layout.py`、`selfhost_splice.py` 是构建依赖。`checkall.sh --quick` 用于日常小回归，`--merge` 覆盖两档全量、行为对照和固定点；`--light` 仅跳过固定点。`make_release.sh build/native` 生成并验证独立包。

**以下为原 C++ 时代的工具记录。** 旧功能选项、性能数值及 T0–T5 分类不是原生入口的承诺；需要复现实验时请在 `cpp-final` 或 `selfhost-r89` 的独立工作树使用对应工具。详见 [正式交接记录](../docs/arch/193-native-handoff.md)。

## checkall.sh —— 一键闸门（R39：--merge 分层；--quick / --full 保留）

R39 起**日常合并**用 `bash tools/checkall.sh --merge`：它用 `git diff --name-only` 看「相对基线改了什么」，
只在 T0（quick 集合）之上叠加与改动面相关的 tier；`--quick` / `--full` 的语义保持不变（固定集合，排查/对照用），
`--merge --full` 是 T5 完整验证（现有 full 全套 + net + 全套自举 + pin/realistic）。

```bash
bash tools/checkall.sh --merge             # 日常合并（docs-only 实测 ≈74s；backend ≈91s）
bash tools/checkall.sh --merge --plan      # 只打印「命中/跳过哪些 tier、为什么、触发文件」，不跑闸门
bash tools/checkall.sh --merge --full      # T5：full 全套 + net + 全套自举 5 项 + fixed-point + pin/realistic
bash tools/checkall.sh --fixedpoint        # R43：只跑 stage2 fixed-point 闸门（一条命令复现）
bash tools/checkall.sh --merge --base REV  # 指定 diff 基线（默认 origin/master；或 PYADAMAS_DIFF_BASE）
bash tools/checkall.sh --merge --jobs 16   # 并行度（默认 16，上限 16；BUILD_JOBS 控构建并行，默认 8）
```

tier 映射（路径 → 追加验证；自上而下匹配；**未命中任何规则的路径保守升 T1**，不允许静默跳过）：

| tier | 触发路径 | 追加验证 |
|---|---|---|
| T0（总是） | 任意改动 | build + quick 套件 + quick difftest + check_size/binary_size/win64/avx512/mn（即 `--quick` 集合） |
| T1 codegen | `src/**`（`src/*net*` 再加 T3）、`CMakeLists.txt`/`cmake/**`/`include/**`、未知路径 | difftest **全量** + bench-12x4（win64 已在 T0） |
| T2 runtime | `runtime/**`（`*net*`/`rt_vthread*` 再加 T3） | **全量套件开 ASan**（构建补 `pyadamas_rt_asan`），替代 T0 的 quick 套件 |
| T3 net | `runtime/*net*`、`runtime/rt_vthread*`、`src/*net*`、`tools/netbench/**` | netbench 门禁（A/B×7 + M=1/4/8 缩放 + 稳定性×10） |
| T4 selfhost | `selfhost/**`、`tests/selfhost/**`、selfhost harness 脚本 | 按文件映射**单 harness**：parser/lexer/desugar/frontend→AST 对拍；typecheck→check 对拍；lower/asm→canonical；pa_compiler→canonical+e2e+io；未知 selfhost 文件→四组全跑。**自举编译器源码（L5 输入）/splice/bfp2 改动再追加 T4-FIXPOINT** |
| T5 | 仅 `--merge --full` | 现有 full 全套 + net + 全套自举 5 项 + **stage2 fixed-point（强制新鲜 + 全量行为等价）** + pin/realistic（pa/Go pin-min 15 轮） |

行为约定：

- base 优先级：`--base` > `PYADAMAS_DIFF_BASE` > `origin/master` > `master`；取不到 git/diff 时回退 T0
  （= `--quick`）并在开头打印原因。
- 改动面 = `git diff --name-only --diff-filter=ACMRD <base>` + `git ls-files --others`（未跟踪文件也算）。
- T1 命中时 difftest 跑**全量**（替换 T0 的 quick 子集）；T2 命中时套件跑**全量 + ASan**（替换 quick 套件）。
- T4 canonical 的 run-ok 抽样为每 5 例 1 例（`CHECKALL_SELFHOST_RUN_SAMPLE`，默认 5），IR/asm 逐字节判定仍全量；
  对应开关是 `tools/selfhost_asm_diff.sh --run-sample N`（默认 1 = 全查）。
- T5 的 pin/realistic 轮数用 `CHECKALL_PIN_ROUNDS`（默认 15）；失败时汇总表后打印「失败项：…」清单。
- **T4-FIXPOINT（R43）**：自举编译器源码（L5 拼合输入：`selfhost/*.py` 中的 lexer/parser/desugar/
  typecheck + lower/asm 段 + pa_compiler）、`tools/selfhost_splice.py`、`tools/bootstrap_fixedpoint2.sh`
  改动 → 追加 `bootstrap_fixedpoint2.sh --fixedpoint --standalone`（含无回退双路径回归，见下）。
  指纹缓存目录 `CHECKALL_FIXEDPOINT_CACHE_DIR`（默认 `build/checkall/fixedpoint-cache`）；
  T5 固定 `CHECKALL_FIXEDPOINT_FRESH=1 CHECKALL_FIXEDPOINT_FULL_EQUIV=1`（不吃缓存、全量等价）。
- 单独 `--full` 保持旧语义（不含 net/自举/pin）；T5 只在 `--merge --full` 触发。

实测（2026-12-11，R38 树，私有 build；`--jobs 16` + `BUILD_JOBS=8`；loadavg 随行记录；
本机 perf 不可用 → avx512/vect/perf 记 SKIP）：

| 模拟改动面 | `--merge` 墙钟 | 命中 tier（附加项耗时） | `--full` 墙钟 |
|---|---|---|---|
| 只改 docs | **73.5s**（load 6.5） | T0 | 149.9s（load 6.5） |
| 只改 selfhost/parser.py | **148.4s 冷 / 97.8s 暖**（load 5.3 / 19.6） | T0+T4-AST（74.8s 冷 / 27.9s 暖） | 200.7s（load 37，外部负载） |
| 只改 src/backend | **90.9s**（load 4.8） | T0+T1（difftest 738 例 22.9s + bench-12x4 10.5s） | 154.0s（load 11.1） |
| 只改 runtime/rt_core.c | **150.2s**（load 7.6→37.6） | T0+T2（ASan 全量 808 例 69.8s） | 299.0s（load 41，外部负载） |
| 只改 selfhost/lower.py | 206.5s（load 41；T4-CANON 51.4s，291/291，run-ok 59/291） | T0+T4-CANON | —（full 不跑自举） |

口径：`--full` 与改动面无关，表中多个 full 值是不同窗口的重复实测；共享机负载 37–41 时 full 可从 150s 抖到 299s，
收益判断只看同窗口对照。自举单脚本耗时（解释 T4）：AST 27.9s 暖/74.8s 冷、canonical 51.4s（291 例、run-ok 抽样 59）、
e2e 18.6s、io e2e 11.5s、check 对拍冷启动 ≈79s；golden/中间产物缓存在 `build/checkall/selfhost/`。

**R43 增量**：上表 R39 数字未含 T4-FIXPOINT。自举编译器源码改动的 T4 会追加该闸门，独立实测
真冷跑 **92.5–96s**（L5 gen ~9.9s + stage1 build 6.0s + P1 25.8s + P2 34.6s + 链接 10.8s + 行为等价 ~4–5s，
2026-12-11 / 私有 build / 共享机负载随行）、L5 已缓存时 **81.7–86.4s**、**同指纹缓存命中 0.76–0.83s**；
T5 的 `--no-cache --full-equiv` 口径 **101.5s**。

## nightly_t5.sh —— 夜间 T5 草案（R66）

把 `checkall.sh --merge --full` 包成可无人值守的一跑：flock 互斥、日志/结果 JSON/失败证据落在
`build/nightly/`，默认不传输、不推送；`--quick` 只跑 `--merge --smoke` 冒烟。本轮**不创建定时任务**，
启用方式（cron/systemd 示例）与判据见 [docs/arch/154-r66-nightly-draft.md](../docs/arch/154-r66-nightly-draft.md)。

```bash
bash tools/nightly_t5.sh --dry-run   # 先看计划（不建目录、不取锁、不跑闸门）
bash tools/nightly_t5.sh             # 完整 T5；--quick 冒烟；退出码 0/1/2/4/75 见文档
```

## bootstrap_fixedpoint2.sh —— stage2 fixed-point 闸门（R43）

R42 达成 stage2 fixed-point（P1==P2 逐字节）后，R43 把它纳入常规闸门：**自举编译器源码（L5 拼合输入）
一改就必须保持不动点**，不允许静默破坏。本脚本是唯一判据入口，`checkall` 的 T4/T5 只负责接线。

```bash
# 一条命令：L5 拼合件（按 selfhost/ 源码 sha 缓存）→ P1==P2 → stage2==stage3 → 行为等价
bash tools/bootstrap_fixedpoint2.sh --fixedpoint               # 指纹缓存命中 ~1s；冷跑 ~93s
bash tools/bootstrap_fixedpoint2.sh --fixedpoint --standalone --no-cache  # 强制全新证据
bash tools/checkall.sh --fixedpoint                            # 含独立验收；默认允许同指纹缓存
bash tools/bootstrap_fixedpoint2.sh --selftest                 # harness 机制自检 7/7（不需要 L5）
```

判据（全部通过才 `verdict.result=verified`）：

1. **P1 == P2**：stage1(自举源码) 与 stage2(自举源码) 的 asm **逐字节相同**（R42 口径：2,006,187 行 / 41.6MB）；
2. **stage2 == stage3**：asm→as+cc 后二进制逐字节相同（链接确定性次口径）；
3. **行为等价**（`--equiv`/`--fixedpoint` 默认开）：stage2 编译 e2e 语料（默认抽 12/36）与 12 基准抽样
   （轻量默认 4/12 = pa 子集内全部可编译基准 collatz/fib/mandelbrot/sieve；T5 全量逐个尝试 12 个），
   产物 stdout+rc 与 stage1 产物一致；pa 编译器不支持的基准记 `skip_s1`（**不掩盖为 fail**，明细在
   `equiv.tsv`）。轻量实测 16/16（12 e2e + 4 基准）全部 equal；全量实测 40/48（36 e2e + 4 基准 equal，
   8 基准 skip）。

闸门接线：

- `checkall.sh --merge`：改动面命中 `selfhost/**.py`（L5 输入）、`tools/selfhost_splice.py`、
  `tools/bootstrap_fixedpoint2.sh` → T4 自动追加 **T4-FIXPOINT**（失败=合并红）；
- `checkall.sh --merge --full`（T5）：固定跑**新鲜 + 全量等价**（`--no-cache --full-equiv`：12 基准逐个尝试
  + 全部 36 e2e），不吃缓存；
- 缓存键 = 本脚本 sha + stage0/rt.o/L5 sha + mode/o-level/链接工具链版本 + 等价参数；**只缓存 verified**
  （失败每次重跑可见），`--inject-diff` 自测永不读写缓存。

<a id="无回退验收r78"></a>

<a id="无回退验收r79"></a>

<a id="无回退验收r80"></a>

<a id="无回退验收r81"></a>

<a id="无回退验收r82"></a>

### 无回退验收（R85）

`checkall.sh --fixedpoint` 及 T4/T5 的固定点步骤会传 `--standalone`，用当次构建的 stage1
做两路 `-O2` 回归，不读取已安装 seed。默认检查 180 个 `tests/run` 程序和 10 个附加例（N 皇后、变量重绑定、
跨模块标签、C 缓冲区、继承工厂、线程捕获、静态字段反射、动态闭包转发、异步推导重入、临时对象方法绑定），另测 `295_intloop_thread` 的 `--opt=pipe`。
固定期望按 `run_tests.sh` 的 `2>&1` 顺序比对，包含线程退出时的错误流；其余程序按参考 stdout 和退出码比对。
必测源码、标准库 `.py`、`.cpya`、C 胶水和测试器的指纹进入固定点缓存键。

没有 stage0 时，包装器的 `build/run` 使用配套种子的 `build` 递归编译并链接依赖；原生 seed 也支持
`-O0` 和 `-O2`。必须一起更新包装器、种子及 `stdlib/`。`as`、`cc` 和 `rt.o` 仍是必需品。
R85 候选默认直接使用种子的原生构建链，不逐程序对拍参考汇编。构建失败时可回退，但不会重跑已启动的用户程序。
`PYADAMAS_SELFHOST_STRICT=1` 恢复旧的入口与依赖字节检查（有 stage0 时）；`PYADAMAS_NO_FALLBACK=1` 只禁止回退。
交付验收比较测试程序实际行为；跨编译器汇编与 IR 的字节差异仅作诊断。自举固定点仍严格要求二进制一致。
使用 C 绑定还需随安装保留声明与 `*_glue.c`，安装 zlib 开发头文件与 OpenBLAS、zlib 链接库。
原生 `build` 默认 `-O0`，包装器默认 `-O2`，比较时请显式指定同档。

```bash
# 在私有目录装配，不启用；仅已有候选时可跳过第一步
bash tools/selfhost_switch.sh --build --root build/r85-test --stage0 build/lead/pyadamas
pkg=build/r85-test/artifacts
python3 tools/selfhost_standalone.py --seed "$pkg/bin/pyadamas-selfhost" --rt-o "$pkg/bin/rt.o"
# 全语料：另起 stage0 进程只给非固定语料提供参考输出，不给被测安装包提供 stage0
python3 tools/selfhost_standalone.py --seed "$pkg/bin/pyadamas-selfhost" --rt-o "$pkg/bin/rt.o" \
  --all --stage0 "$pkg/bin/pyadamas-stage0" --opt 2 --json build/r85-test/standalone.json
# 正式交付路径（默认自举与自动回退）；0 表示两档均不抽样
python3 tools/selfhost_switch_verify.py --artifacts "$pkg" --tests-run-target 0 --json build/r85-test/delivery.json
# 冷/热缓存、声明失效和非法 ABI 检查（--work 用新目录；--asan 冒烟另外需要 rt_asan.o）
PYADAMAS_RT_ASAN_O="$PWD/build/lead/rt_asan.o" python3 tools/selfhost_cli_e2e.py \
  --seed "$pkg/bin/pyadamas-selfhost" --stage0 "$pkg/bin/pyadamas-stage0" --work build/r85-test/cli
```

`--all` 允许非必测例明确拒编（`reject` / `module_reject`）；汇编或链接失败、错值、运行错误、超时、
参考失败或必测例失败均返回非零。用 `--opt 0` 测另一档，用 `--require-all` 要求每例独立通过。
默认交付看 `selfhost_pass`、`fallback_reasons`，不要把含回退的 `pass` 当作独立覆盖率。
详见 [R89 原生全覆盖](../docs/arch/192-r89-full-native.md)、[R89 原生覆盖与固定点](../docs/arch/191-r89-native.md)、[R88 禁回退原生开发](../docs/arch/190-r88-native.md)、[R87 类作用域与原生绑定](../docs/arch/189-r87-refactor.md)、[R86 三组独立覆盖](../docs/arch/188-r86-batch.md)、[R85 自举构建与行为验收](../docs/arch/187-r85-behavior.md)、[R84 完整入口与优化档](../docs/arch/186-r84-closure-entry.md)、[R83 默认多模块链接](../docs/arch/185-r83-checked-modules.md)、[R82 绑定方法与标准库](../docs/arch/184-r82-bound-methods.md)、[R81 自举开发与异步迭代](../docs/arch/183-r81-async-iteration.md)、[R80 异步与动态类型](../docs/arch/182-r80-async.md)、[R79 虚拟线程与模式匹配](../docs/arch/181-r79-threads.md)、[R78 工厂与标准库](../docs/arch/180-r78-factories.md)、[R77 C 绑定](../docs/arch/179-r77-cimport.md)、[R76 模块链](../docs/arch/178-r76-module-link.md) 和 [R75 基线](../docs/arch/177-r75-standalone.md)。

失败诊断：打印「哪一步失败」（[1/8] L5 拼合 / [2/8] stage1 构建 / [4/8] stage1 自编译被拒 /
[6/8] stage2 自编译 / [7/8] fixed point / [9/9] 行为等价），P1!=P2 时给出 **首差行 + section/函数 +
diff.patch**；退出码 1。`--fixedpoint` 下「未就绪（fail-closed 拒绝自编译）」也按失败处理
（R42 之后不动点破坏=回归）。

实测（2026-12-11，R43 树，私有 build，stage0=R42 `build/lead`，48 逻辑核）：

| 场景 | 墙钟 | 拆解 / 说明 |
|---|---|---|
| `--fixedpoint` 真冷跑（L5+结论都无缓存） | **92.5–96s**（多次） | L5 gen ~9.9s + stage1 build 6.0s + P1 25.8s + P2 34.6s + 链接 10.8s + 等价 ~4–5s |
| 仅结论未命中（L5 已缓存） | **81.7–86.4s**（两次，随负载） | 省掉 L5 splice gen；自举链本身 ~80s |
| 同指纹缓存命中 | **0.76–0.83s** | 仅 L5 指纹 + 缓存校验，不发 asm/不链接 |
| T5 口径（`--no-cache --full-equiv`） | **101.5s** | 真冷 + 等价全量 13.0s（48 项：36 e2e + 12 基准尝试，compared 40 / skip 8） |
| `--selftest` | 0.9s（暖） | 7/7：asm 确定性 / 固定路径链接 / 差异定位 / 状态机 / 比较路径 / 路径契约 / 分类器安全 |

失败路径实测（`--inject-diff` 自测 + 真实回归注入）：P1!=P2 → `asm_mismatch`（首差行/差异行数/hunks/
diff.patch，exit 1，失败 work 保留）；二进制注入 → `binary_mismatch`；行为输出注入 → `behavior_mismatch`
（criteria 明细 `equiv.tsv`）；自举源码被 stage1 拒绝（not-ready）→ 闸门 exit 1 并打印首错（22s）。

负结论/边界（R43 实测）：

- pa 编译器（自举产物）当前只覆盖 12 基准中的 **4 个**（collatz/fib/mandelbrot/sieve，行为一致）；
  其余 8 个被 pa 子集缺口拒绝（`skip_s1`，不算 fail）：binary_trees（Optional[Node]）、fannkuch（tuple）、
  fasta（append str）、matmul/nqueens/wordfreq（list 注解）、nbody/spectral_norm（list[float]）。所以全量
  基准行为等价是「逐个尝试 + 显式 skip」，不是 12/12（轻量默认 4/12 抽到的正是 4 个可编译基准）；
  e2e 36/36 全部接受且 stdout+rc 一致。
- 闸门冷跑 ~93s 是 T4 的净增量（同指纹重跑才 ~1s）。它换的是「自举源码改动静默破坏不动点」这类事故的
  拦截能力，因此 T4 只对**编译器源码/生成器/本脚本**触发，`tests/selfhost/**` 不触发。

## selfhost_seed.sh —— 自举 seed 生成 + 固定点 sha 校验（R71 切换计划）

口径/背景见 `docs/arch/162-r71-selfhost-switch-plan.md`。把「C++ stage0 -O2 编 L5 全量拼合源码 → 自举编译器
二进制（seed）」固化成可复现件；只读 stage0/selfhost，只写 `--out`（默认 `build/seed/`），不改 src/runtime/selfhost。

```bash
bash tools/selfhost_seed.sh --dry-run              # 只打印计划（不写盘）
bash tools/selfhost_seed.sh --verify               # 生成 seed + P1==P2 + stage2==stage3（~3–5 分钟）
bash tools/selfhost_seed.sh --verify --no-rebuild  # 复用已有 L5/seed 直接校验
```

- 产物：`build/seed/{L5_full.py,seed,manifest.json}`；`--verify` 另加 `P1.s/P2.s/stage2/stage3`。
  R72 起另把 rt.o（stage0 同目录存在 rt_asan.o 时一并）复制到 seed 同目录，并追加 CLI 冒烟
  `seed --help` / `seed deps --json`（自举前端默认经编译器同目录定位运行时对象）。
- 判据：seed = stage0 -O2 编 L5（即 `bootstrap_fixedpoint2.sh` 的 stage1）；`--verify` 断言 P1==P2（asm 逐字节）
  + stage2==stage3（二进制逐字节），与 bfp2 主/次判据同口径。
- R72 起 seed 同时是用户前端（`build/run/asm/check/deps/--help`；见 `docs/arch/166-r72-selfhost-cli.md`）。
- manifest 记录 stage0/rt.o/L5/seed/P1/P2/stage2/stage3 的 sha256、版本、host、命令；L5 绝对路径进产物
  （跨机器复现需固定路径，见文档 §6）。
- 退出码：0 成功/固定点成立；1 校验失败；2 环境/参数/构建错误。

## selfhost_switch.sh —— 自举切换开关（R72 Phase 1/2）

口径/验收见 `docs/arch/164-r72-selfhost-switch.md`。把「C++ stage0 从 L5 拼合源构建自举二进制 →
固定路径装配 → 开关 → 验收 → 发布布局 → 回退」固化成一条工程通道；**不改 selfhost 编译器行为**。
状态目录默认 `build/selfhost-switch/`（`--root` 可换）；产物不进版本库。

```bash
bash tools/selfhost_switch.sh --build                  # 构建 seed + 装配 artifacts（seed 21.48MB，~48s）
bash tools/selfhost_switch.sh --verify                 # canonical -O0 572 逐字节 + e2e/io + tests/run 抽样
bash tools/selfhost_switch.sh --verify --quick         # 快速子集（canonical 48 例）
bash tools/selfhost_switch.sh --enable                 # current -> artifacts；source build/selfhost-switch/env
bash tools/selfhost_switch.sh --status                 # 模式/链接/sha/最近验收/回退开关
bash tools/selfhost_switch.sh --disable                # 删 current/env，干净回退默认 C++ stage0
bash tools/selfhost_switch.sh --install DIR            # 发布布局：bin/pyadamas(wrapper)+stage0+rt.o+manifest
bash tools/selfhost_switch.sh --build --dry-run        # 只打印计划，不写盘
```

- `--build`：固定绝对路径、清空继承 `PYADAMAS_*`、冷 cache、probe sha 记录（复用 `selfhost_seed.sh`），
  装配 `artifacts/{bin/pyadamas,bin/pyadamas-selfhost,bin/pyadamas-stage0,bin/rt.o,stdlib/,manifest.json}`
  并做「自举 build+run == CPython、deps 回退 stage0」冒烟；同路径重建 seed sha 稳定。
- `--verify`：canonical -O0 asm+IR 逐字节（默认全量 572；`--tests-run-target 0` 让 tests/run 两档全量），
  结果写 `<root>/verify.json`；`--quick` 快速子集。
- 退出码：0 成功；1 验收失败；2 环境/参数/构建错误。

## pyadamas_selfhost.sh —— 自举优先薄驱动 + 自动回退 C++ stage0（R72）

可安装为发布包的 `bin/pyadamas`。先走自举编译器（seed）；模式/选项不在子集、seed 拒绝/崩溃、链接失败
或**等价性闸**不通过时，自动用 stage0 原 argv 重跑并在 stderr 打一行说明；`PYADAMAS_NO_FALLBACK=1` 关闭回退。

| mode | 自举路径 | 说明 |
|---|---|---|
| `build` / `run` | `-O0`、`-O2`（默认档） | seed canonical 发 asm -> `as` + `cc`(rt.o) -> 运行/产物；其它档回退 |
| `asm` | `-O0`、`-O2` | canonical asm 到 stdout（契约 env 形态） |
| `check` | 单文件 | seed 规范化 check；拒绝时回退 stage0 定论 |
| `deps`/`tokens`/`ast`/`types`/`ir`/`cdecl`/`resolve` | — | 一律回退 stage0 |

等价性闸（默认开）：自举 asm 必须与 stage0 **同档** asm 在 canonical 契约 env 下逐字节一致才交付，
否则回退（防「pa 接受但建模不完整」的静默错值；反例见 164 §6.8）。`PYADAMAS_SELFHOST_UNGATED=1` 关闸（不建议默认）。
其它环境变量：`PYADAMAS_SELFHOST_BIN` / `PYADAMAS_STAGE0_BIN` / `PYADAMAS_RT_O` 覆盖二进制定位，
`PYADAMAS_FORCE_STAGE0=1` 强制 stage0（A/B 对照）。

## selfhost_switch_verify.py —— 切换产物验收（被 selfhost_switch.sh --verify 调用）

`--artifacts DIR --json OUT [--quick] [--jobs N] [--no-tests-run] [--tests-run-target N]`：
[1] canonical -O0 逐字节（seed canonical asm+IR vs stage0 -O0 契约 env）；
[1b] M4 信息项（seed -O2 vs stage0 -O2 asm 逐字节率，不参与 PASS/FAIL）；
[2] e2e/io（安装布局 wrapper build+run vs CPython3，统计走自举/走回退）；
[3] tests/run build+run 抽样（wrapper vs 纯 stage0 同档，stdout+rc 必须一致；非确定性用例两侧重跑排除）。
验收全量口径（本树 2026-12-13）：canonical 572/572、e2e/io 46/46、tests/run 767 例 -O0/-O2 各 764 PASS / 0 不一致。

## make_release.sh --with-selfhost —— 双前端发布布局（R72）

`bash tools/make_release.sh [构建目录] --with-selfhost[=DIR]`：发布包内 `bin/pyadamas` 是自举薄驱动，
另带 `bin/pyadamas-selfhost`（seed）、`bin/pyadamas-stage0`（回退）、`bin/rt.o`、`manifest.json`；
`DIR` 默认 `build/selfhost-switch/artifacts`。不带 flag 时行为与切换前完全一致（单 C++ 前端包）。

## nightly_selfhost.sh —— 自举前端夜间闸门（R73）

把「seed 构建 + 切换验收 + 回退矩阵/P0 趋势」固化成可每夜跑的独立闸门；nightly_t5.sh 以 `NIGHTLY_SELFHOST=1` 调用（`--lane` 输出 `[PASS]`/`[FAIL]` 行），也可单独 cron。

```bash
bash tools/nightly_selfhost.sh --quick --matrix   # seed 构建 + 快速验收 + 矩阵/P0（~90s）
bash tools/nightly_selfhost.sh --lane            # checkall 风格 gate 行（nightly 集成用）
bash tools/nightly_selfhost.sh --strict-matrix   # P0 超过基线则判失败
```

产物 `build/nightly/selfhost/run-<ts>/{lane.log,result.json}` + `latest`；退出码 0/1/2。详见 154 号文档。

## ci_selfhost.sh —— 自举前端 CI 闸门（R73）

口径/背景见 `docs/arch/169-r73-ci-rollback.md`。把「seed 构建 → 切换验收 → 回退矩阵阈值 → artifact manifest」
固化成**本地/CI 通用一条命令**（复用 `selfhost_switch.sh` / `selfhost_fallback_matrix.py`）；不改 src/runtime/selfhost。
产物写 `--out`（默认 `build/ci-selfhost/run-<ts>`），state root 默认 `build/ci-selfhost/state`。

```bash
bash tools/ci_selfhost.sh --dry-run                       # 只打印计划（零写盘、零构建）
bash tools/ci_selfhost.sh --stage0 build/lead/pyadamas     # quick 验收 + 矩阵阈值 + 打包（~113s / 96 核）
bash tools/ci_selfhost.sh --no-matrix                      # 只 seed + quick verify（本地快跑）
bash tools/ci_selfhost.sh --full                           # canonical 全量 572 例验收
bash tools/ci_selfhost.sh --update-baseline                # 用实测刷新阈值基线（随 PR 提交）
bash tools/ci_selfhost.sh --summary build/ci-selfhost/run/manifest.json   # 渲染 CI job summary
```

- 五步：`selfhost_switch --build` → `--verify [--quick]` → matrix/fallback/bugs → 阈值 → manifest+tar。
- 阈值（基线 `tools/selfhost_ci_baseline.json`）：canonical 接受率 / P0 只降不升 / stage0 拒绝 0 /
  fallback parity 100% / P0 候选复核完成；`--update-baseline` 本地手动刷基线，CI 只读。
- 产物：`manifest.json`（schema `pyadamas-ci-selfhost/1`）+ `pyadamas-selfhost-<head>.tar.gz`
  （bin/pyadamas + pyadamas-selfhost + pyadamas-stage0 + rt.o + stdlib/ + manifest）+ 矩阵/验收 json + ci.log。
- 退出码 0 全过 / 1 闸门失败 / 2 环境参数错误；`--dry-run` 零副作用；同一 `--root` 用 flock 互斥。

## selfhost_rollback_drill.sh —— 自举前端回滚四层演练（R73）

口径/背景见 `docs/arch/169-r73-ci-rollback.md` §5。安装双前端包 → 坏 seed 强制失败自动回退（产物 stdout+rc == 纯 stage0）
→ `PYADAMAS_NO_FALLBACK=1` fail-closed → 四层回滚（FORCE_STAGE0 / `--enable`+`--disable` / 换回
`bin/pyadamas-stage0` / revert 提交）；第 4 层用 `--out` 下**临时 git 仓库**，不触碰主树。

```bash
bash tools/selfhost_rollback_drill.sh --dry-run            # 只打印计划（零写盘）
bash tools/selfhost_rollback_drill.sh --root build/selfhost-switch --no-build   # 复用已构建 artifacts
bash tools/selfhost_rollback_drill.sh --cases 'arith_basic rec_fact'             # 换用例集
```

- 产物 `build/rollback-drill/run-<ts>/{drill.txt,drill.json,cases.tsv,install/,runs/,oracle/,revert-repo/}`。
- 本机实跑 PASS 13.7s（10 层全 PASS、60 条逐用例断言 0 失败）；退出码 0/1/2。
- 要求 `--root` 未启用（无 current/env），避免关掉用户当前通道；回退侧 stage0 沿用编译期 rt.o 绝对路径（R72 已知限制）。

## selfhost_fallback_matrix.py —— 自举默认+自动回退覆盖矩阵 / 回退演练 / P0 清单（R72）

口径/背景见 `docs/arch/165-r72-fallback-matrix.md`。只读分析：不构建 stage0、不改 selfhost/ 与编译器行为；
扫 `tests/run` 767 例，对比 C++ stage0 与自举 seed 的接受面 / 拒绝 B 桶 / 可运行产物的 stdout+rc，并做回退等价演练。

```bash
python3 tools/selfhost_fallback_matrix.py matrix   --work build/r72-fallback   # 767 例矩阵（本树 ~15s）
python3 tools/selfhost_fallback_matrix.py matrix --pa-extra='--opt-level=2' --work build/r72-fallback-opt2
python3 tools/selfhost_fallback_matrix.py fallback --work build/r72-fallback --samples 48 --link-samples 16
python3 tools/selfhost_fallback_matrix.py bugs     --work build/r72-fallback   # P0 串行复核 + contract 口径归因
python3 tools/selfhost_fallback_matrix.py summary  --work build/r72-fallback
```

- 前置：本树 stage0 构建 + `tools/selfhost_seed.sh` 产 seed（默认 `build/r72-fallback-matrix/{pyadamas,seed/seed,rt.o}`）。
- `matrix`：逐例记录 canonical rc / cc 链接 / 运行 / 首差 / B 桶，产 `matrix.json` + `matrix-summary.txt`。
- `fallback`：先 pa、失败/超时/链接失败才回退 stage0 的驱动语义，验证回退产物 stdout+rc == 纯 C++；
  `--link-samples` 覆盖「canonical 接受但链接失败」（R72 实测 98/767，回退触发必须含 as/cc）。
- `bugs`：对 matrix 的 P0 候选串行复核（3 次重复查不确定性），并用 contract ENV 区分
  `lowering_divergence`（pa lower 自身语义不同）与 `contract_mask`（契约口径掩盖生产默认语义）。
- 退出码：0 正常（矩阵差异是数据不是失败）；`fallback` 抽样有不等为 1；环境/参数错误 2。

## p0_guard.py —— P0 正确性盲区回归守卫（R73）

口径/背景见 `docs/arch/165-r72-fallback-matrix.md` §4/§5。R72 的 17 例 P0（`-O2` 档 20 例）是
「自举 seed 接受且可运行、但 stdout+rc 与 C++ 不同」的**静默错值**——自动回退按定义不触发。
本工具用 `tests/run` 里 11 个 P0 最小复现钉三条判据：

1. **stage0 基线**：C++ `stage0 build -O<N>` 产物 stdout+rc == 用例内嵌 `# --- expect ---`；
2. **wrapper 回退等价**：`tools/pyadamas_selfhost.sh build`（先自举、失败/不等价回退 C++）
   产物 stdout+rc == stage0（`type-tags` 指令的 contract_mask 用例除外，见下）；
3. **自举直编基线**：seed canonical `.s` + cc(rt.o) 产物与 stage0 比，等于基线表
   `KNOWN_DIRECT_BAD` 里的已知错值 = KNOWN（盲区仍在但没变差）；清单缩小 = FIXED（可更新基线）；
   既不同也不在基线 = FAIL（新 P0 / 行为漂移，必须复核）。

```bash
python3 tools/p0_guard.py check  --stage0 build/lead/pyadamas --seed build/seed/seed --rt-o build/lead/rt.o
python3 tools/p0_guard.py direct --opt 0 --stage0 ... --seed ... --rt-o ...   # 只列直编已知错值清单
python3 tools/p0_guard.py direct --opt 2 ...                                  # -O2 档口径（R72 §5）
python3 tools/p0_guard.py wrapper ...                                         # 只验回退等价
python3 tools/p0_guard.py list                                                # 用例/归因/是否可回退
python3 tools/p0_guard.py selftest                                            # 首差/expect 解析离线自检
```

- 前置：本树 stage0 构建 + `bash tools/selfhost_seed.sh --stage0 build/lead/pyadamas --out build/seed --skip-split-check`。
- 默认 opt 档 `-O0`（canonical 口径，对应 R72 §4 的 17 例）；`--opt 2` 对应 §5 的 pa -O2 管线。
- **checkall 接入（可选 gate）**：T4 自举改动命中时，checkall 会调用 `p0_guard.py check`（`gate_p0_guard`）：
  有可用 seed 即跑（实测 ~4–5s）；没有 seed 时显式 `[SKIP] p0-guard`，置 `CHECKALL_P0_GUARD=1` 会现场
  用 `selfhost_seed.sh` 构建到 `build/checkall/p0-guard/seed`（~45s，之后复用）。
- 已知边界（负结论）：`# pyadamas: type-tags` 指令用例（`type_tags_repr_unknown.py` /
  `type_tags_rc_object.py`）**wrapper 不会回退**——wrapper 的等价闸在 `TYPE_TAGS=0` 契约 env 下比 asm，
  源码没有 `isinstance` 时不触发按需类型标签，pa asm 与 C++ 契约 asm 逐字节相同 → 静默放行。
  p0_guard 把这 2 例标成 KNOWN-NO-FALLBACK（只断言 wrapper == 直编，即同样错），并在 `check` 里计入
  「不可回退」清单；这类盲区只能靠修 pa 或让 wrapper 感知用例级开关来消除。
- 退出码：0 = 全部 PASS/KNOWN/FIXED；1 = 有 FAIL；2 = 环境/参数错误。

## selfhost_cli_e2e.py —— 自举前端用户 CLI 端到端验收（R72）

口径见 `docs/arch/166-r72-selfhost-cli.md`。对 seed（stage0 编 L5 得到的自举二进制）验证用户 CLI：
accepted 子集（tests/run 中 seed canonical 接受）`asm/build/run` 的 stdout/rc 与 C++ stage0 `build -O0`
产物逐字节一致；rejected 子集 `check/build/run` 必须非零退出且有诊断；`deps --json` 可 `json.loads`；
`--help`/`--version`/未知选项/`-O2` fail-closed/`--asan` 元检查。R73 起纯 Python stdlib 模块 import
的用例走模块编译链 build+run（成功计入 accepted_pass，结果标 `module: true`）；只有模块链不支持时才
记 `skipped_module`（CLI rc=3 回退 stage0 信号）；build/run 成功但与 C++ 输出不一致的用例记为
`divergences`（canonical 语义面质量债，单独列出）。

```bash
python3 tools/selfhost_cli_e2e.py --seed build/seed/seed --stage0 build/lead/pyadamas \
    --work build/selfhost-cli-e2e --json build/selfhost-cli-e2e.json
```

- 退出码：0 = accepted_pass >= --min-accepted（默认 20）且无 CLI 过程性失败；1 = 未达标；2 = 环境/参数。
- 典型耗时：~20s（240 例扫描 + 24 例 accepted + 3 例 rejected；共享机实测 20.2s）。
## selfhost_module_e2e.py —— 自举模块编译链验收（R73）

口径见 `docs/arch/171-r73-selfhost-modules.md`。对 R72 矩阵里「canonical 接受但链接失败」的用例
（默认取 `build/r72-fallback/matrix.json` 的 `pa_link_fail_files`；缺省扫描语料里 asm 含
`pyadamas$<mod>$v$0$` 模块符号且 canonical 接受的用例）：

1. `seed build -O0` 出可执行（rc=3 = 模块链 fail-closed 回退信号，记 `unsupported`）；
2. seed 产物与 C++ stage0 `build -O0` 产物的 stdout+rc 逐字节对拍；
3. `--check-table` 校验 `selfhost/pc_mod.py` 的 `CLI_MOD_TABLE` 与 `src/driver/modules.cpp`
   kModuleTable 里「登记了源文件」的条目一致（防模块表漂移）。

```bash
python3 tools/selfhost_module_e2e.py --seed build/seed/seed --stage0 build/lead/pyadamas \
    --from-matrix build/r72-fallback/matrix.json --min-pass 20 --check-table \
    --json build/selfhost-module-e2e.json
```

- 判定：`parity_ok >= --min-pass`（默认 20）且无过程性失败（build rc 既非 0 也非 3）且模块表无漂移 → rc=0；
  build 成功但输出不一致记 `divergences`（单独列出，不影响达标判定但必须可见）。
- 模块 `.o` 缓存：`$PYADAMAS_MODCACHE`（缺省 `$TMPDIR/pyadamas-sh-modcache`），键 = 模块名 +
  编译器指纹 + 源文本内容哈希；R73 实测 98 例冷跑 ~5.4s / 热 ~1.7s（jobs=8）。


## prodbin_pipeline.py —— 生产二进制管线（T-PROD / 战役 M3 前哨，R56）

口径与判据草案见 `docs/arch/122-selfhost-o2-bootstrap-draft.md`。只读使用 stage0（`build/lead/pyadamas`），
不改 C++ / runtime / selfhost；产物全部落在 `--work` 下。

```bash
python3 tools/prodbin_pipeline.py all       --work /tmp/prodbin   # 全链：build + canonical + selfapply + speed
python3 tools/prodbin_pipeline.py build     --work /tmp/prodbin
python3 tools/prodbin_pipeline.py canonical --work /tmp/prodbin --jobs 16
python3 tools/prodbin_pipeline.py selfapply --work /tmp/prodbin --equiv-limit 12
python3 tools/prodbin_pipeline.py speed     --work /tmp/prodbin --jobs 16
```

子命令/产物（`--work` 必须是固定绝对路径——源路径进产物，P1/P2 判据依赖它）：

| 子命令 | 做什么 | 结果 |
|---|---|---|
| `build` | splice gen L5 → stage0 `build -O2/-O0` → `pa_bin`/`pa_bin_o0` | `<work>/results/build.json` |
| `canonical` | 417 asm_cases 对拍 stage0 -O0 ref（IR+asm+as 语法+双发射） | `canonical.json` |
| `selfapply` | P1→stage2→P2→stage3 + P1==P2 / stage2==stage3 / 行为等价 | `selfapply.json` |
| `speed` | canonical 串行/并行 + batch + L5 自编译（pa_bin / pa_bin_o0 / stage2 对照） | `speed.json` |

R59 起 `canonical` 的 **pa 侧主路径改走 L5 driver 的 batch 单进程模式**（`pa_bin batch <src> <out> …`，
逐文件仍走完整 canonical 管线）：一次 spawn 编完全部语料，逐文件 rc/错误从 driver 的
`batch: idx=… rc=…` 行还原，产物对拍/确定性检查不变；batch 不可用（旧 driver）或运行异常
（无 `batch: failures=` 汇总 / rc≠0,1）自动回退逐文件 spawn。`--no-batch` 强制旧口径做 A/B。
JSON 新增 `pa_mode` / `pa_wall_ms`（`canonical`）与 `canonical_batch`（`speed`）。

实测（2026-12-12，R56 树，48 核共享机 load≈8–11）：`pa_bin` 11.52 MB / 9.5 s 构建；canonical **417/417**
（IR/asm/as/det 各 417）；P1==P2（2,745,549 行 / 57.2 MB）；stage2==stage3；行为等价 12/12；L5 自编译
`pa_bin` 54.6 s vs `pa_bin_o0` 60.7 s vs `stage2` 68.2 s。**M3 仍未就绪**（pa 无 -O2 档，阻断点见文档 §4）。

## bootstrap_o2_fixedpoint.py —— M3 -O2 fixed-point harness（R61：生产入口 + full 链判据）

口径/数据/阻断点见 `docs/arch/137-r61-m3-driver.md`（R60 草案见 `docs/arch/133-r60-m3-draft.md`）。
R61 起 **-O2 入口由生产 L5 driver 提供**（`tools/selfhost_splice.py` full driver：`--opt-level=1|2`、
`--opt-report`、`--opt-strict`；未知参数 rc=2、`--emit-level=o2` 仍按 R57 契约 rc=3 fail-closed），
harness 不再做 driver 文本 shim；`L5_safe` 只清 PIPE #11/#12/#15 三槽（27 pass）作为 safe 控制链。

```bash
python3 tools/bootstrap_o2_fixedpoint.py all --work /tmp/m3-o2-fixedpoint            # ~9–13 分钟
python3 tools/bootstrap_o2_fixedpoint.py all --work /tmp/m3-o2-fixedpoint --det-full  # +全量 L5 双发射确定性
python3 tools/bootstrap_o2_fixedpoint.py gen|build|caps|sample|emit_full|refs|parity|\
                                        emit_safe|relink|det_full|equiv|summary --work DIR
```

链路：stage0 -O2 编 L5 → P1b；P1b `-O2 发射 L5` → A1_full；as+cc → P2b_full；再发射 → A2_full；
as+cc → P3b_full；safe 控制链同结构。判据 G0–G11（G0 生产 -O2 入口 + fail-closed、G3 全量双发射、
G4 full 链可发射、G7=A1==A2、G8=P2b==P3b、G9 行为等价、G11 full 链 fixed point 汇总；G5 M2@L5 为
参考、G10 跨实现二进制为 M4 门）。本树实测 **M3-VERIFIED**：full 30 pass A1==A2（94,048,153B）、
P2b==P3b（28,080,344B）、行为等价 6/6+6/6；safe 27 pass 同绿；G10 预期 FAIL（+55.4%）。链接必须用固定
as/cc 中间路径（as 会把输入文件名写进 .o，路径不同 ⇒ 二进制不同）。大产物默认删除
（`--keep-artifacts` 保留）；共享 /tmp 配额紧张时注意 `EDQUOT`。

## selfhost_l5_parity.py / selfhost_o2_contract_check.py —— G8 跨实现 parity + pa -O2 CLI 契约（R57）

口径与数据见 `docs/arch/126-r57-l5-parity-cli.md`。只读使用 stage0 / pa_bin，产物全部落在 `--work` 下。

```bash
# G8：pa_bin canonical(L5) vs stage0 ir/asm -O0(L5) 的 IR/asm 差异分类报告（JSON+人读）
python3 tools/selfhost_l5_parity.py report --work /tmp/prodbin
python3 tools/selfhost_l5_parity.py report --work /tmp/prodbin --reuse   # 复用已有发射产物
# 编译吞吐 A/B：pa 产线（canonical+as+cc）vs C++ -O2 产线（build -O2）；12 基准 + tests/run 抽样
python3 tools/selfhost_l5_parity.py speed  --work /tmp/prodbin --rounds 3 --cases 12
# pa --emit-level CLI 契约（o0 恒等 / o2 fail-closed / 未知参数 rc=2；13 项）
python3 tools/selfhost_o2_contract_check.py --pa /tmp/prodbin/bin/pa_bin
```

G8 判据（M4 门）：G8.1 globals 集合+类型 / G8.2 字符串池多重集 / G8.3 函数集合+签名 / G8.4 IR 文本 /
G8.5 asm 文本 / G8.6 类表字段；全 PASS 才算跨实现 parity。两侧必须传**同一绝对路径**（路径进产物）。
## pa_o2_e2e.py —— pa `--opt-level=2` 端到端产物/性能审计（T-PERF-O2，R60）

口径/数据见 `docs/arch/135-r60-pa-o2-e2e.md`。只读 stage0，不改 C++ / runtime / selfhost：
用 `selfhost_manifest --emit compiler` 构建 manifest pa，逐例跑 `pa <src> <out.s> --mode=canonical`
（-O0 / `--opt-level=2`），验证「是否真的产出优化 asm」并与 stage0 `ir/asm -O0/-O2` 逐字节对拍；
bench 子命令对 12 基准做 pa -O0/-O2 产物 + stage0 -O0/-O2 + g++ -O2 对照（pin-min 墙钟 + callgrind
Ir + 正确性），`--hybrid` 再拆「C++ 后端开关」与「pa asm 发射质量」两段差距。

```bash
python3 tools/pa_o2_e2e.py all    --work /tmp/pa-o2-e2e --hybrid --rounds 15
python3 tools/pa_o2_e2e.py corpus --work /tmp/pa-o2-e2e --prod-env-ref
python3 tools/pa_o2_e2e.py bench  --work /tmp/pa-o2-e2e --hybrid --no-callgrind
```

- corpus 约 20s：513 canonical 例 → -O2 端到端 accepted / fail-closed 归因、M2 IR 逐字节、
  asm 逐字节、生产默认 env 下 IR 逐字节（`--prod-env-ref`）。
- bench 约 2–3min：pa canonical 可编译子集（当前 7/12）+ stage0 -O0/-O2 + C++ -O2；pin-min 最小值、
  callgrind Ir、stdout 正确性（相对 stage0 -O2）、pa -O2 的 IR/asm parity 与编译耗时。
- 产物：`<work>/results/{corpus,bench}.json` + `.md`；`<work>/{bin,corpus,bench,cg}`。
- 已知口径：参考使用 `tools/selfhost_optpipe_check.py` 同集 contract env（canonical -O0 简化开关）；
  两侧必须传同一绝对路径（路径进 IR 字符串池）。

## selfhost_o2_asm_match.py —— M4 口径 asm 逐字节率（R62）

口径/数据见 `docs/arch/145-r62-m4-layout.md`。对 `tests/selfhost/asm_cases` 的每个用例，比较
pa `--mode=canonical --opt-level=2` 的 .s 与 stage0 `asm -O2` 的 stdout（contract env + `PYADAMAS_STDLIB`，
两侧同一绝对路径）；pa 由 `selfhost_manifest --emit compiler` 源经 stage0 `build -O1` 构建，stage0 参考
产物缓存在 `--work/ref`（热态单轮 ~1.4s，16 路并行）。供 M4 各子轨（layout/RA/devirt/下标内联/浮点…）
量进度与做轨验收。

```bash
python3 tools/selfhost_o2_asm_match.py                    # 301/572（52.6%，R62 末）
python3 tools/selfhost_o2_asm_match.py --list             # 失配用例名
python3 tools/selfhost_o2_asm_match.py --diff while_if.py # 单例 unified diff
python3 tools/selfhost_o2_asm_match.py --as               # 逐例 GNU as --64 可汇编校验
python3 tools/selfhost_o2_asm_match.py --require 301      # 低于阈值退出码 1（轨验收）
```

- 公共参数：`--stage0` / `--pa`（复用已构建二进制）/ `--work` / `--jobs` / `--cases` / `--refresh` / `--json`。
- 退出码：0 = 测量完成；1 = `--require` 未达标或 `--as` 失败；2 = 环境/构建错误。

## pa_speed_profile.py —— 自举二进制编译吞吐剖析 + batch（T-SPEED，R58）

口径/数据见 `docs/arch/127-r58-tspeed-batch.md`。只新增测量能力，不改 C++ / runtime / selfhost：
插桩作用于 `--work` 下生成的 L5 副本（锚点 fail-closed，锚点消失即报错，不做静默降级）。

```bash
python3 tools/pa_speed_profile.py all     --work /tmp/paspeed        # build + profile + batch
python3 tools/pa_speed_profile.py build   --work /tmp/paspeed        # pa_bin + 插桩版 pa_bin_prof（透明性校验）
python3 tools/pa_speed_profile.py profile --work /tmp/paspeed --corpus bench --reps 7
python3 tools/pa_speed_profile.py batch   --work /tmp/paspeed --corpus all --rounds 3
```

- `profile`：把 `compile_canonical` 插桩成 8 相（读源 / 前端 / IR 生成 / IR 写 / IR 重解析 / asm 生成 /
  join / asm 写），再与 stage0 `asm -O0/-O2` 同窗口对照；`--corpus bench|run|asm|all`，run 语料按
  `--run-sample` 抽 accepted 例。
- `batch`：用 L5 driver 的 `batch <src> <out> ...` 单进程多文件模式，与逐文件 CLI 交替 A/B 取 min，
  并按 accepted 例做 asm/.ir 逐字节校验（不一致直接非零退出）。
- 测量口径：子进程 spawn 用 `stdout/stderr=DEVNULL`，每项 `--reps` 次取最小；batch 逐语料独立跑、交替顺序；
  共享机绝对值只做同窗口比值（`loadavg` 记进 JSON）。
- R59：`compile_canonical` 改走 `pc_irfast.py` 快加载/快扫后，插桩锚点已同步（`irparse` = 快加载 +
  源文本快扫，与 R58 的 `parse_ir`+`parse_ir_source` 同语义）；锚点数量/唯一性由脚本 fail-closed 自检。

## pc_irfast_check.py —— IR 文本快加载/源文本快扫的等价性静态校验（T-SPEED，R59）

判据见 `docs/arch/127-r58-tspeed-batch.md` 的 IR 重解析热点与 `selfhost/pc_irfast.py` 头注释。
不构建、不调 stage0，纯 Python：按 `selfhost_manifest.py` 的 `COMPILER_GROUPS`（唯一拼接事实来源）把
canonical 编译器整体 exec 进同一命名空间（R68 起；`--from-lower` 需要真实 lower），然后逐字段比对
旧/新解析器。CPython 语义差异处补 `len_bytes`/`cast_*` 等价实现；lower 在 CPython 下拒绝的用例单列
`CPY-DIFF`（`--strict-cpy` 判负），不静默通过。

```bash
python3 tools/pc_irfast_check.py                                   # 合成 all-op 语料 + selfhost 全量源快扫
python3 tools/pc_irfast_check.py --ir /tmp/paspeed/gen/L5_stats.s.ir --reps 3   # 真实 IR：逐字段 + 墙钟
python3 tools/pc_irfast_check.py --src tests/selfhost/asm_cases/*.py           # 指定源文件快扫
python3 tools/pc_irfast_check.py --from-lower    # R68：同源两路 Module 全字段比对（572 asm_cases + 20 tests/run）
python3 tools/pc_irfast_check.py --from-lower --l5 /tmp/r68ih/amal/L5_full.py  # 追加 L5 拼合件
```

- `--ir`：旧 `asm.parse_ir` vs `irf_load_module` 的 Module/Func/Block/Inst **全部字段**逐一相等（比对前把
  旧 parser 也喂同一份内存文本，避免 I/O 影响判定），并给两边墙钟（方向性参考；pa_bin 上以
  `pa_speed_profile.py profile` 为准）。
- `--src`：旧 `asm.parse_ir_source` vs `irf_scan_src` 的 canonical 路径活字段（`names/lines/cls_names`）相等；
  缺省跑 `selfhost/*.py` 全量（L5 级源文本上旧路径是 O(类×行) 外扫，快扫只做两遍行扫描）。
- 合成语料覆盖 `parse_inst` 的全部分派分支（含 gen.* / eh.* / index.set.unchecked / func.code / vcall /
  import.module / call / list.new / tuple.new / field.set 等 L5 IR 里低频形态）。

## R68 路线 B 的 --from-lower（同一段落内）

`--from-lower`：跑**真实 lower**（read_source→parse→desugar→lower_module_ir）拿进程内 `IrMod` 池，
比对 `irf_from_lower(池)` 与 `irf_load_module(dump_ir 文本)` 的 Module 全字段（globals/strings/pubs/
global_tys/type_tags/类表/params/slot_ty/blocks/Inst 13 字段）；逐例 fail-closed。
## ir_handoff_probe.py —— IR 内存交接可行性测量（T-SPEED，R67）

口径/结论见 `docs/arch/156-r67-ir-handoff.md`。只读测量（不改 src/runtime/selfhost）：
先按 `pa_speed_profile.py build` 构建 L5 拼合件与 `pa_bin`/`pa_bin_prof`，再测 L5 自编译逐相与
dump/逐指令解析计时变体（插桩只作用于 `--work` 下生成的 L5 副本，产物逐字节校验）。

```bash
python3 tools/pa_speed_profile.py build --work /tmp/paspeed-r67 --regen
python3 tools/ir_handoff_probe.py l5     --work /tmp/paspeed-r67 --rounds 2 --dump
python3 tools/ir_handoff_probe.py corpus --work /tmp/paspeed-r67 --reps 2
# R68 交接 A/B（A0 文本路径+.ir / A1 交接+.ir / A2 交接+不落 .ir；同窗口 min 轮 + 产物 md5）
python3 tools/ir_handoff_probe.py l5     --handoff --work /tmp/r68ih --rounds 2
python3 tools/ir_handoff_probe.py corpus --handoff --work /tmp/r68ih --reps 2
```

- `l5`：`canonical L5_full.py` 的 plain 墙钟与 10 相插桩分布（plain/prof 交错 N 轮取 min）；
  `--dump` 追加「dump_ir 文本装配」与「irparse 中逐指令解析」计时变体（内存交接收益分解用）。
  相口径与 `pa_speed_profile.py` 一致（read/frontend/lower/irwrite/irparse/asmmeta/analyze/emit/join/write）。
- `corpus`：572 个 `tests/selfhost/asm_cases` 语料级相分布（委托 `pa_speed_profile.py profile`）。
- 结果 JSON：`<work>/results/l5_handoff.json`、`<work>/results/profile_asm.json`；输出与 JSON 都记 loadavg。

## build_pch.sh —— PCH 冷构建 profile（低并行机 / CI）

PCH（std 头 + 高扇入项目头）在 **J≤5** 的 clean build 上净赚（R11 J=5 −14.6%），
J=8 反而 +42%（PCH 串行构建 + 内存争抢）。默认构建不受影响（PCH=OFF）。

```bash
bash tools/build_pch.sh                # build/pch，-j min(nproc,5)
bash tools/build_pch.sh -j 4           # 指定并行度（J>6 会警告净亏）
bash tools/build_pch.sh /tmp/build-pch # 指定构建目录
cmake --preset release-pch && cmake --build --preset release-pch   # 等价 preset
```

注意：PCH 与 ccache 互斥（PCH 编译 100% uncacheable），脚本内 ccache 默认关；
pch_project.h 里的项目头一改整份 PCH 失效。数据与复现命令见 docs/compile-speed.md §16。

## tu_time_report.py —— TU 编译时间排行（.ninja_log，只读）

回答「clean build 的 CPU 花在哪些 TU」「Top10 占多少」，为编译速度立项提供可复现基线。

```bash
python3 tools/tu_time_report.py                    # 默认 build/lead
python3 tools/tu_time_report.py build/release --top 25
```

口径：ninja `.ninja_log` 每个构建边的 start/end（同一 output 取最近一次构建）× `compile_commands.json`
的当前源文件集合；多租户下绝对值会漂移，比较不同提交请用同一构建目录的相邻 clean 构建。

## ccache_wrapper.sh —— CMake launcher：跨 worktree 共享 ccache（R37b）

`CMAKE_{C,CXX}_COMPILER_LAUNCHER` 默认指向本脚本：补 `CCACHE_BASEDIR`/`NOHASHDIR`/
`COMPRESS`/`COMPILERCHECK` 默认值后 exec ccache。fresh worktree clean build 命中率
95.7%（R36 前 7%）；内容改动仍正确 miss（fail-closed）。详见 docs/compile-speed.md §25。
回退：`-DPYADAMAS_USE_CCACHE=OFF`（或删除本脚本自动退回裸 ccache）。

## ccache_setup.sh —— ccache 配置 / 体检 / CI 环境（R36）

本仓默认构建自动探测 ccache（`PYADAMAS_USE_CCACHE=ON`）。这个脚本只服务「让缓存
真正命中」：warm clean 重建 137.7 s → 1.5~1.8 s（≈75–90×），冷构建无实质惩罚；
真实源码改动的增量无收益（必然 miss）。数据与口径见 docs/compile-speed.md §24。

```bash
bash tools/ccache_setup.sh              # 体检：配置/命中率/缓存大小 + 建议
bash tools/ccache_setup.sh --apply      # 写入推荐配置（max_size/compression/hard_link）
bash tools/ccache_setup.sh --stats      # 只打印 ccache -s
bash tools/ccache_setup.sh --env        # 多 worktree 用（CCACHE_BASEDIR+NOHASHDIR）
bash tools/ccache_setup.sh --env github # CI 用 actions/cache 片段
```

跨 worktree / CI 的关键是 `CCACHE_BASEDIR=<checkout 根>` + `CCACHE_NOHASHDIR=1`：
单 TU 实测不同 worktree 路径可命中 preprocessed 缓存（不加则 miss）。

## ccache_wrapper.sh —— 默认构建的 ccache launcher（跨 worktree 共享缓存，R37b）

默认构建（`PYADAMAS_USE_CCACHE=ON`）的 `CMAKE_<C,CXX>_COMPILER_LAUNCHER` 现在指向本脚本
（不再直接指向裸 ccache）：它给 ccache 补 4 个默认环境变量后 `exec ccache "$@"`——
`CCACHE_BASEDIR=<仓库根>`、`CCACHE_NOHASHDIR=1`、`CCACHE_COMPRESS=true`、
`CCACHE_COMPILERCHECK=content`（用户已显式设置的变量优先；`PYADAMAS_CCACHE_BASEDIR`
可覆盖仓库根，CI 把源码挂到别的路径时用）。每个 TU 只多一次 `sh` 启动、不 fork 子进程，
231 TU 的 warm clean 仍是 ~1.4–1.5 s。

```bash
# 默认构建自动使用，无需手工操作；关掉仍是 -DPYADAMAS_USE_CCACHE=OFF
cmake -S . -B build/lead -G Ninja -DCMAKE_BUILD_TYPE=Release
# 手工调用（等价于 launcher 行为）：
tools/ccache_wrapper.sh /usr/bin/c++ -c foo.cpp -o foo.o
```

效果（同机共享缓存实测，见 docs/compile-speed.md §25）：同一 checkout 的 warm clean
仍是 100% direct hit（J=16 1.42 s）；**新建 worktree（同内容）首次 clean build 命中
95.7%**（278 个缓存调用命中 266；墙钟 22 s@J=16，冷构建对照 139 s@J=8）。
注意**不是 100% direct hit**：本仓库把 build 目录/源码根绝对路径用 `-D` 宏编进编译器，
ccache 的 `BASE_DIR` 不重写 `-D` 宏值里的路径——这些 TU 跨 worktree 必须 miss
（fail-closed，不会误命中）；其余 TU 走 preprocessed 命中。跨 worktree 复用时 build
目录相对仓库根的**深度要一致**（如都用 `build/w`），否则相对路径前缀不同会 miss
（安全，不靠放宽）。


## difftest.sh —— 差分测试（并行）

同一份源码在 `-O0` / `-O2` 下输出必须一致。优化遍引入静默错误
（野指针、越界、算错）时立刻抓出来。

**已并行化**：原来 188 用例串行跑 63s，现在 32 核并行约 5.6s。

```bash
bash tools/difftest.sh                        # 全部（默认 nproc 并发）
PYADAMAS_TEST_JOBS=8 bash tools/difftest.sh   # 指定并发度
PYADAMAS_TEST_FILTER='3[0-4]*' bash tools/difftest.sh   # 只跑匹配的用例
bash tools/difftest.sh build/release/pyadamas # 指定编译器
```

每个用例用独立临时目录，并行时不会互相覆盖产物。

反例组（`f*`）和 `*_perf` 用例会被自动跳过：前者本来就预期编译失败，后者的
`-O0` / `-O2` 墙钟时间天然不同，不适合做输出比对。

## abbench.sh —— A/B 性能对比

对比「当前工作区」与「某个 git 版本」的性能。固定了三件事，都是踩过坑的：

1. **独立 worktree 构建基线** —— 绝不碰当前 build 目录；
2. **交替测量**（A,B,A,B...）—— 抵消系统漂移。曾经因为「先测完全部 A
   再测全部 B」，把系统变慢误判成 17% 回归；
3. **报中位数** —— 最小值容易被单次幸运值带偏。

另外每个用例都带 `--rebuild`：modcache 的键不含编译器版本，换了编译器
但源码没变时会命中旧产物，量出完全相同的二进制（曾经连续几轮 A/B 拿到
假数据）。

```bash
bash tools/abbench.sh                          # 当前 vs HEAD，全部基准
bash tools/abbench.sh 575d4eb                  # 当前 vs 指定提交
bash tools/abbench.sh HEAD realistic 11        # 只跑真实基准，11 轮
```

输出示例（自检：当前 vs HEAD 代码相同时应接近 0%）：

```
用例                     基线     当前    变化 p25变化
dict_wordfreq         158.24ms  158.32ms   +0.1%   -0.7%
obj_dispatch          287.43ms  288.17ms   +0.3%   +3.7%
总计: 1344.68ms -> 1349.90ms  +0.4%
```

噪声在 ±2% 内。超过这个幅度才算真实变化。

## quickbench.sh —— 单版本回归计时

对一个构建目录跑「最好 N 次」的最短耗时，用来回答「这次改动之后变快还是变慢」。
默认跑 `queue_sim` / `str_build` 两个 realistic 用例，参数可以换成
`bench/realistic/` 里的其它用例名。

```bash
bash tools/quickbench.sh                        # 默认 queue_sim str_build
bash tools/quickbench.sh dict_wordfreq rec_memo # 指定用例
PYADAMAS_BIN=build/dev/pyadamas REP=9 bash tools/quickbench.sh
```

环境变量：`REP=` 重复次数（默认 5）、`PYADAMAS_BIN=` 换构建目录（默认
`build/release/pyadamas`）、`OUT=` 中间产物目录（默认 `/tmp/pyadamas-quickbench`）。
每个用例打印最短耗时和输出的前 40 字节；用例不存在或构建失败时退出码非 0。

## pin_ab.py —— 已编译二进制的配对 A/B（pin-min 口径）

比的是**已有二进制**（同一源码不同编译器/开关/代码布局产出的程序，或和 Go/C++
对照二进制），不是编译器；适合布局/对齐类实验：同一份 asm 手改 padding 后
`as`+`ld` 重链，再用它做配对测量。口径同 `bench/pinbench.py`：按 /proc/stat
挑空闲核 taskset 绑核、每轮各跑一次、轮内顺序轮转 + 奇数轮反转（ABBA），
报 min/median 与**逐轮配对比值中位**（p25–p75 覆盖 1.0 即噪声）。

```bash
python3 tools/pin_ab.py 31 auto BASE=/tmp/a NEW=/tmp/b GO=/tmp/c
python3 tools/pin_ab.py 61 95 BASE=/tmp/a NEW=/tmp/b   # 指定 CPU 编号
```

参数：`<轮数> <cpu|auto> 标签=路径 ...`（≥2 个候选）。用法与 queue_sim 布局
实验数据见 [docs/arch/89-r38-qsim14-jcc-layout.md](../docs/arch/89-r38-qsim14-jcc-layout.md)。

## jcc_audit.py —— 热条件分支 32B/64B 边界越界审计（JCC erratum）

Intel JCC erratum（Cascade Lake 等受影响）：条件分支**跨越 32B 边界或恰好结束
在 32B 边界**时每次执行可能吃罚。实测 queue_sim 的代码布局敏感度（同一段代码
平移 0..63 字节，墙钟 1.00→1.30）用该判据做线性拟合 R²=0.97。任何 codegen/布局
改动后，用它确认「热越界分支 = 0」（热点 = 执行次数/ taken 达阈值）：

```bash
python3 tools/jcc_audit.py /tmp/qs                 # 静态：列出全部越界条件分支
python3 tools/jcc_audit.py /tmp/qs --profile       # 跑 valgrind callgrind 采执行次数
python3 tools/jcc_audit.py /tmp/qs --callgrind /tmp/cg.out --json
python3 tools/jcc_audit.py /tmp/qs --callgrind /tmp/cg.out --suggest 0x5080 0x5280
```

退出码 1 = 存在「热且 taken」的越界分支。`--suggest LO HI` 对给定地址区间做
「入口 padding δ」搜索（需要剖面），是两遍 δ 管线的离线原型。背景与入口
padding 判负数据见 [docs/arch/89-r38-qsim14-jcc-layout.md](../docs/arch/89-r38-qsim14-jcc-layout.md)。


## jcc_layout.py —— JCC 热分支两遍地址反馈 padding（opt-in）

把 `jcc_audit.py` 的判据做成确定性两遍管线：callgrind 剖面 → 热 taken 越界 jcc 映射回
modcache 的 `mod.s` → 在「死点」标签（前一条指令是 jmp/ret/ud2，填充不在执行路径上）
插 `.space D,0x90`，D∈[1,32) 用重汇编重测偏移搜最优 → 缓存命中重链 → 输出等价 +
（nop/对齐过滤后）指令序列等价校验。只 patch 生成本模块 asm；运行期 rt.o 的热分支不可达。
R39 实测 obj_dispatch −4.4%（单点 2 字节死填充），dict_wordfreq 噪声内，静态可安全标热
收益 <0.2% → 不做默认开关。背景/数据见
[docs/arch/91-r39-jcc2-address-feedback.md](../docs/arch/91-r39-jcc2-address-feedback.md)。

```bash
export PYADAMAS_CACHE_DIR=/tmp/jcc2/cache   # 私有缓存：工具会原地改 mod.s/mod.o（有 .orig 备份）
python3 tools/jcc_layout.py patch --bench bench/realistic/obj_dispatch.py     --compiler build/lead/pyadamas --cache /tmp/jcc2/cache --cg /tmp/od.cg -o /tmp/od.cand
python3 tools/jcc_layout.py check /tmp/od.cand.base /tmp/od.cand
cp /tmp/od.cand.base /tmp/od.copy
python3 tools/pin_ab.py 61 auto BASE=/tmp/od.cand.base CAND=/tmp/od.cand COPY=/tmp/od.copy
```

## irdump.cpp —— 枚举编号对照

把 IR 日志里的数字对回名字。**调试优化遍时最耗时的就是这个动作**，
实测踩过的坑：

- 日志打出 `op=36`，不知道那是 `call.rt`（`IrOp` 是 `uint8_t` 枚举，
  日志里只有数值）；
- 日志打出 `rt=58`，以为是 `RcMark`，实际是 `pa_rc_inc`（`RtFn` 有 528 项，
  靠数枚举位置必然出错）；
- 块号连续不等于 CFG 连续（内联后 `for.body` 会 branch 到很远的块），
  只看块号会漏掉循环体里的指令。

```bash
g++ -std=c++23 -I src tools/irdump.cpp -o /tmp/irdump

/tmp/irdump ops            # 全部 IrOp（60 项）
/tmp/irdump rt             # 全部 RtFn（528 项）
/tmp/irdump op 36          # 查 IrOp 36 附近
/tmp/irdump rt 58 79       # 查 RtFn 58 / 79 附近
```

```
$ /tmp/irdump op 36
=== IrOp: 36 附近 ===
  35  call
  36  call.rt   <== 命中
  37  call.extern

$ /tmp/irdump rt 58
=== RtFn: 58 附近 ===
  57  pa_panic_overflow
  58  pa_rc_inc   <== 命中
  59  pa_rc_dec
```

不放进 CMake 是刻意的：它是开发期辅助工具，不该影响主构建的依赖图。

## sync-server.sh —— 同步到开发服务器

本地改完推服务器上编译验证。rsync 前按排除表过滤，**构建产物一律不传**：
本地 `build/` 有 3GB，而且用本地工具链（gcc 14）编出来的 `.o` 拿到服务器
（gcc 15）上链接，结果不可信。排除项：`build/`、`build*/`、`modcache/`、`*.o`、
`*.a`、`*.so`、`prog.tmp`、`out.txt`、`exp.txt`、`*.log`、`__pycache__/`、
`.cache/`、`a.out`，以及 `.vscode/`、`.idea/`、`*~` 这类编辑器噪音。

```bash
tools/sync-server.sh              # 默认：推送当前 checkout 到服务器
tools/sync-server.sh --dry-run    # 只列出会传哪些文件，不实际传
tools/sync-server.sh --pull       # 反向：把服务器上的改动拉回本地
tools/sync-server.sh --build      # 推送后顺带在服务器上增量构建 + difftest
```

目标与密钥可覆盖：`PYADAMAS_SYNC_TARGET=user@host:/path`、`PYADAMAS_SYNC_KEY=~/.ssh/key`。

## split_class.py —— 拆超大源文件

把一个 header-only 的类拆成 `.h`（声明）+ `.cpp`（定义）。保留规则是「宁可少拆，
不可拆错」：函数体与签名同行、函数体不超过 4 行、模板成员一律留在头里
（这几类多在热路径，跨 TU 无法内联）。

```bash
python3 tools/split_class.py <src.h> <ClassName> <out.h> <out.cpp>
```

## audit_dict_writes.py —— needs_dict 写/读审计（P2-2 S0）

回答「lower 阶段的 `ClassInfo::needs_dict` 写是否都是 front 已置位的重复」
（决定 import emit 能否只冻结 front、lower 只读）。编译器侧开关默认关、
零产物变化，见 `src/typecheck/dict_audit.h`；日志格式与分析口径见脚本文件头。

```bash
PYADAMAS_AUDIT_DICT_WRITES=/tmp/dict.log bash tests/run_tests.sh build/lead build/lead/pyadamas
python3 tools/audit_dict_writes.py /tmp/dict.log          # 0=PASS / 1=FAIL / 2=INCONCLUSIVE
python3 tools/audit_dict_writes.py --selftest             # 不依赖编译器，自检解析/判据
```

注意：必须 `--rebuild`（modcache/progcache 命中会跳过 front/lower，日志为空）；
审计开关不参与缓存键。

## netbench/ —— 网络 IO 基准与门禁

`tools/netbench/bench_netio.py` 是四个场景的确定性基准（pp / stream / udp / fanin，全部
只打印 ops/bytes/ns 整数）；`gate.py` 是它的**可重复 A/B 门禁**：同一份 .s 分别与
基线/候选运行期对象链接（不重建编译器），交替 A/B、绑核、多轮，用逐轮配对中位比
（`pair_x`）判定，阈值超限退出码非 0。`--stability N` 做 M=1/3/8 的重复稳定性压测。
`build_rt.sh`（重组 rt.o）/ `check_rt.sh`（新旧 rt.o 逐字节比对用例输出）是底层工具。

```bash
python3 tools/netbench/gate.py --runs 7 --ms 1,3,8          # 全场景门禁
python3 tools/netbench/gate.py --stability 100 --stability-only --ms 1,3,8
bash tools/netbench/check_rt.sh /tmp/netout                # 功能：M=1/3/8 输出逐字节比对
```

口径与实测见 `docs/net-lib-design.md` 的 R15 附录。改 `runtime/rt_net.c`、
`runtime/rt_vthread.c` 的提交应附一次 `gate.py` 表。

## 其它

- `lsda_ref/` —— LSDA 字节格式的参考实现；
- `win/` —— Windows 移植相关文件；
- `selfhost_l5_accept.sh` —— L5 接受语料回归（R41 起）：`pa_compiler` canonical 必须接受
  `tests/selfhost/l5_accept_cases/` 里的用例，产物链接后运行 stdout 与 CPython 逐字节一致。
  收 `asm_cases` 收不了的形态（@dataclass 展开依赖 stage0 lang_gaps/typecheck-expand，
  pa 只建模构造语义 → 产物不与 stage0 -O0 逐字节），用法 
  `bash tools/selfhost_l5_accept.sh [pyadamas]`。

## selfhost_l5_baseline.sh —— L5 基线回归（R41）

stage0 编 L5 拼合件（整个自举编译器：前端 L4 + lower 三段 + asm 四段 + pa_compiler 驱动），
只跑 L5 一层的 tests/run tokens/ast/check 对拍（要求 100%）+ 拼接期去重/dup 自校验；
比完整 `selfhost_stage1_frontend.sh` 快（实测 L5 全口径 ≈22s，`--jobs 8`）。

```bash
bash tools/selfhost_l5_baseline.sh                            # tokens/ast/check 100%
bash tools/selfhost_l5_baseline.sh --canonical                # + asm_cases canonical IR/asm 逐字节
bash tools/selfhost_l5_baseline.sh --canonical --check-diff   # L5 全口径
python3 tools/selfhost_splice.py gen --work /tmp/gen          # 只看拼合/去重（不调用 stage0）
python3 tools/selfhost_l5_gaps.py                             # L5 缺口清单（推进链 + dup 判定）
```

R41 起拼接期对 R39 拆分边界的 6 组重复绑定（u_utf8/unsup/head_args/grp/maybe_grp/
EXC_TYPE_NAMES）做确定性去重：只删「后定义覆盖 + 加载期从未读取 + 求值无副作用」的死绑定，
保留最后一份（原语义），删除后 AST 与期望 AST 自校验；L5 dup_tops 必须为 0。

## selfhost_manifest.py / selfhost_split_check.py —— 拼接顺序单一事实来源 + 拆分等价性校验（R43）

R43 起 `selfhost/` 全部 .py 按「单文件 <=1200 行」拆段（29 段，纯文本原行序切片 + 段头
`R43-SPLIT-HEADER` 顺序契约）。**拼接顺序只由 `tools/selfhost_manifest.py` 定义**：

```bash
python3 tools/selfhost_manifest.py --list                  # 所有组及显式文件列表
python3 tools/selfhost_manifest.py --group asm             # 打印组内文件（相对仓库根）
python3 tools/selfhost_manifest.py --emit compiler         # canonical 编译器整源（parser+asm+lower+opt+pc，裁 main）
python3 tools/selfhost_manifest.py --emit asm_ir           # IR 模式整源（asm 8 段含 main）
python3 tools/selfhost_manifest.py --emit-modules DIR      # module-build 用的 lexer/parser/desugar/typecheck/frontend
python3 tools/selfhost_split_check.py                      # 剥头拼回逐字节等价 + 顺序契约 + 行限 + 顶层名
```

所有 harness（asm_diff/e2e/io/l5_accept/bootstrap_fixedpoint*/check_diff/ast_diff/…）都经
manifest 取顺序，禁止 glob 排序；改动拆分段后先跑 `selfhost_split_check.py`。

## 环境注意

WSL 在内存压力下会**整个服务失去响应**（所有命令返回
`Wsl/Service/0x8007274c`，连 `echo` 都不行）。`.wslconfig` 里必须有 swap：

```ini
[wsl2]
memory=5GB
swap=8GB
```

只有 `memory=6GB` 没有 swap 时，WSL 顶满后宿主机只剩 1.4GB，服务直接卡死，
必须 `wsl --shutdown` 才能恢复。

## incbuild.sh —— 自举增量构建验证 / 数据表（R28）

守模块级增量语义（改一行只重编 1 模块；改接口只失效该模块 + 直接导入方；缓存
命中 vs 全量重编产物逐字节一致；换编译器后产物按工具链分桶共存），并现场生成
N 模块链语料输出墙钟/重编数数据表。

```bash
bash tools/incbuild.sh check                       # 21 条语义断言（默认 build/lead/pyadamas）
bash tools/incbuild.sh bench --modules 40 --funcs 36 --iters 5   # 数据表
bash tools/incbuild.sh check --pyadamas build/inc/pyadamas
```

背景/实测见 [docs/arch/69-r28-incbuild.md](../docs/arch/69-r28-incbuild.md)。
