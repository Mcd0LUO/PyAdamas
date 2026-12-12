# AGENTS.md —— 给在这个仓库里干活的人和代理

> 目标：**用最少的命令拿到可信结论**。这个仓库的构建/测试/基准都不便宜（全量 3–5 分钟），
> 所以「什么时候跑什么」比「跑得多」重要。以下规则对所有代理（含子代理）生效。


## 0. 优先级（明确约定）

**包管理（package management，含 P0-b 版本号参与 mangling/接口坐标、`check --imports` 包映射、
本地名与包名冲突、provider 的 `modules` 声明）与 pya-lsp 一律放到最后做。**
在它们之前只做：编译器本身的正确性（静默错值 / 误报必修）→ 语义缺口 → 性能。

理由：这两块的接口面最宽、最容易随语言语义变化而返工；先把语义/正确性钉死，再动包与工具链。
## 1. 先看这几条（最容易踩的）

1. **非必要不跑全量 ASan。** 默认构建就是 Release，跑功能用普通构建；见 §3 的「必须跑 ASan」清单。
2. **difftest 只在改了「会进生成代码」的部分时跑**；纯文档、纯运行期 C、纯类型检查放宽通常不需要，见 §4。
3. **优先用 `tools/` 里已有的脚本**，不要手搓 `find | xargs` 循环；见 §5 的清单。
4. **每次合并只跑一次闸门**：日常 `bash tools/checkall.sh --merge`、发版/轮末 `--merge --full`（§2）；
   不要手动把 full+net+自举+pin 拼起来全跑，也不要每改一行跑一遍。
5. 测行为用**单个用例**：`PYADAMAS_TEST_FILTER='<名字>' bash tests/run_tests.sh build/lead build/lead/pyadamas`。

## 2. 构建与闸门

> **R39 起日常合并优先用 `--merge`（改动面驱动分层闸门）；`--full` 只留给轮末/发版。**
> ```bash
> bash tools/checkall.sh --merge          # 日常：T0 总是 + 按 diff 命中 T1/T2/T3/T4
> bash tools/checkall.sh --merge --micro  # ★ 秒级微闸门（~1.6s）：4 语义 + 5 canonical（pa_compiler 缓存 + 跳过 as/链接/运行）
> bash tools/checkall.sh --merge --smoke  # 冒烟（~50s）：79 测试 + 12 个 canonical 用例
> bash tools/checkall.sh --merge --light  # 高频轻量（R60+）：T0 + 命中 T1/T2/T4，跳过
>                                         #   stage2 fixed-point / netbench / bench-12x4；~1-4 分钟
> bash tools/checkall.sh --merge --no-fixedpoint  # 中间合并跳过 fixedpoint（轮末 T5 统一跑）
> bash tools/checkall.sh --merge --plan   # 只看分层计划（不跑）
> bash tools/checkall.sh --merge --full   # T5：full + net + 全套自举 + fixed-point + pin/realistic
> ```
> 分层：T0 quick（~60s，改文档/tools/bench 即只跑这层）；T1 codegen（src/、CMake；+difftest/bench-12x4）；
> T2 runtime（runtime/；+ASan 全量）；T3 net（rt_net/vthread；+net 门禁）；T4 selfhost（按文件映射单 harness；
> 自举编译器源码再加 stage2 fixed-point 闸门）；T5 显式 --full。未知路径保守升级 T1，不会静默跳过。

```bash
# 构建（增量，改 C++ 后约 30 秒）
cmake -S . -B build/lead -G Ninja -DCMAKE_BUILD_TYPE=Release && cmake --build build/lead -j8

# 闸门（R39 起日常/发版分开）
bash tools/checkall.sh --merge                 # ★ 日常合并：改动面 → tier 并集（T0 总是）
bash tools/checkall.sh --merge --plan          # 只看会跑哪些 tier/为什么/触发文件，不跑闸门
bash tools/checkall.sh --merge --full          # 发版/轮末：T5 = full + net + 全套自举 + fixed-point + pin/realistic
bash tools/checkall.sh --fixedpoint            # R43：一条命令复现「stage2 fixed-point verified」（只跑该闸门）
bash tools/checkall.sh --quick                 # 旧语义保留：固定 quick 集合（排查/对照用）
bash tools/checkall.sh --full                  # 旧语义保留：固定 full 全套（不含 net/自举/pin）
ctest --test-dir build/lead                    # 9 项（含 import 检查、traceback、opt 档位、progcache、pkg、gc_conservative）
```

- **tier 映射**（`--merge` 自动选择；规则在 `tools/checkall.sh` 的 `merge_classify`；改动面 =
  `git diff --name-only --diff-filter=ACMRD <base>` + 未跟踪文件）：

  | tier | 触发路径（改动面） | 追加验证 |
  |---|---|---|
  | T0（总是） | 任意改动 | build + quick 套件 + quick difftest + check_size/binary_size/win64/avx512/mn（即 `--quick` 集合） |
  | T1 codegen | `src/**`（`src/*net*` 再加 T3）、`CMakeLists.txt`/`cmake/**`/`include/**`、**未命中规则的未知路径** | difftest **全量** + bench-12x4（win64 已在 T0） |
  | T2 runtime | `runtime/**`（`*net*`/`rt_vthread*` 再加 T3） | **全量套件开 ASan**（构建补 `pyadamas_rt_asan`），替代 T0 的 quick 套件 |
  | T3 net | `runtime/*net*`、`runtime/rt_vthread*`、`src/*net*`、`tools/netbench/**` | netbench 门禁（A/B×7 + M=1/4/8 缩放 + 稳定性×10） |
  | T4 selfhost | `selfhost/**`、`tests/selfhost/**`、selfhost harness 脚本 | 按文件映射**单 harness**：parser/lexer/desugar/frontend→AST 对拍；typecheck→check 对拍；lower/asm→canonical（**R60+ 用例级 16 路并行 + pa_compiler 构建缓存：572 例 ~22s**，run-ok 每 5 例抽 1 例）；pa_compiler→canonical+e2e+io；未知 selfhost 文件→四组全跑。**自举编译器源码（L5 输入）再追加 stage2 fixed-point 闸门**（见下） |
  | T5 | 仅 `--merge --full` | 现有 full 全套 + net + 全套自举 5 项 + **stage2 fixed-point（强制新鲜 + 全量行为等价）** + pin/realistic（pa/Go pin-min 15 轮）。**R60+ 五 lane 并发编排（实测 10:40 → 3:05；fixedpoint 为关键路径）；`CHECKALL_T5_SEQ=1` 回退串行** |

- **stage2 fixed-point（R43 起进闸门）**：自举编译器源码（L5 拼合输入：lexer/parser/desugar/typecheck +
  lower/asm 段 + pa_compiler）改动的合并必须保持不动点。判据 = **P1==P2 asm 逐字节相同**
  + stage2==stage3 二进制相同 + 行为等价抽样（stage2 编 e2e/基准，stdout+rc 与 stage1 一致）；
  失败会打印哪一步失败与 P1 vs P2 首差行。`--merge` 的 T4 自动追加；独立复现/排障用
  `bash tools/checkall.sh --fixedpoint`（= `tools/bootstrap_fixedpoint2.sh --fixedpoint`）。
  指纹缓存默认 `build/checkall/fixedpoint-cache`（`--no-cache` / `CHECKALL_FIXEDPOINT_FRESH=1` 强制重跑）；
  实测（2026-12-11，R43 树，私有 build）：真冷跑 **92.5–96s**、仅结论未命中（L5 已缓存）
  **81.7–86.4s**、同指纹命中 **0.8s**；失败（P1!=P2/行为不等价/自举被拒）会打印哪一步 + 首差
  （口径见 `tools/README.md`）。
- **base 与回退**：默认 `origin/master`；可用 `--base REV` / `PYADAMAS_DIFF_BASE` 覆盖（R38/R39 未合并期间必须显式给 base）。
  取不到 git/diff 时回退 T0（= `--quick`）并在开头打印原因；未知路径保守升 T1，**不允许静默跳过**。
- **解释与失败**：`--plan` 打印命中/跳过的 tier 与触发文件；失败时汇总表后打印「失败项：…」清单。
- **R60+ 速度**（同机器实测）：`--merge --micro` **~1.5s**；`--merge --smoke` **~20s**；`--merge` 日常 **~40-60s**；`--merge --full`（T5）**~3:05**。主要手段：pa_compiler 构建缓存、canonical 用例级 16 路并行、suite 段并行/计数器限流、check_size 结果缓存、T5 五 lane 并发。

- **实测对照**（2026-12-11，R38 树，私有 build，`--jobs 16` + `BUILD_JOBS=8`，loadavg 随行记录；本机 perf 不可用→avx512/vect/perf 记 SKIP）：

  | 模拟改动面 | `--merge` 墙钟 | 命中 tier（附加项耗时） | `--full` 墙钟 |
  |---|---|---|---|
  | 只改 docs | **73.5s**（load 6.5） | T0 | 149.9s（load 6.5） |
  | 只改 selfhost/parser.py | **148.4s 冷 / 97.8s 暖**（load 5.3 / 19.6） | T0+T4-AST（74.8s 冷 / 27.9s 暖） | 200.7s（load 37，外部负载） |
  | 只改 src/backend | **90.9s**（load 4.8） | T0+T1（difftest 738 例 22.9s + bench-12x4 10.5s） | 154.0s（load 11.1） |
  | 只改 runtime/rt_core.c | **150.2s**（load 7.6→37.6） | T0+T2（ASan 全量 808 例 69.8s） | 299.0s（load 41，外部负载） |
  | 只改 selfhost/lower.py | 206.5s（load 41；T4-CANON 51.4s，291/291，run-ok 59/291） | T0+T4-CANON | —（full 不跑自举） |

  口径：`--full` 与改动面无关，表中多个 full 值是不同窗口的重复实测；共享机负载 37–41 时 full 可从 150s 抖到 299s，
  收益判断只看同窗口对照（loadavg 记录在案）。
- **改运行期 C**：`build` → 单用例 → 全套件 → 闸门；不要跳过套件（`--merge` 会自动走 T2 全量 ASan）。
- **只改文档**：`--merge` 仍跑 T0（约 75s：quick 套件 ~42s + quick difftest ~16s）——R39 的保守默认；
  纯文档提交若不想跑，至少 `--merge --plan` 确认只命中 T0 并在提交信息写明。
- **只改运行期且没碰 codegen**：`--merge` 自动省掉 difftest（T2 不叠加 T1）；手动组合时要在提交信息里写明「未跑 difftest 的理由」。

## 3. ASan：什么时候必须跑

全量 ASan 套件 = 重新构建一份 `-fsanitize=address` 的编译器 + 全跑，时间成本高。**只在下列情况跑**：

| 场景 | 跑什么 |
|---|---|
| 改 `runtime/` 的内存布局、RC/GC、分配器、索引（`rt_core.c` `rt_*.c`） | 全量 ASan 套件：`PYADAMAS_TEST_ASAN=1 bash tests/run_tests.sh ...` |
| 新增/删除堆对象种类、改 RC kind、改 GC 根 | 同上 |
| 修 UAF/越界类 bug | 先用 ASan 复现（`build --asan`），修完再跑全量 |
| 只改类型检查/降级/后端（不碰 runtime） | **不跑全量 ASan**，最多对目标用例 `build --asan` 跑一次 |
| 只改文档/基准脚本/测试脚本 | 不跑 |

R39 起：`--merge` 检测到 `runtime/` 改动会自动执行上表第一/二行的**全量 ASan**（T2），不必手动设
`PYADAMAS_TEST_ASAN`；手动调试单用例时仍按本表。

单用例 ASan：
```bash
build/lead/pyadamas build --asan -O1 -o /tmp/t tests/run/<case>.py
ASAN_OPTIONS=detect_leaks=0 /tmp/t
```

## 4. difftest：什么时候跑

`tools/difftest.sh` 比对同一份源码在 `-O0` 与 `-O2` 下的输出（抓优化遍的静默错误）。

- **要跑**：改 `src/backend/`、`src/opt/`、`src/lower/`、IR 结构、或任何可能影响生成代码的类型检查改动；
- **不必跑**：纯运行期 C（不动 codegen）、纯文档、纯 pya-lsp、纯测试脚本；
- **只跑子集**：`PYADAMAS_TEST_FILTER='3[0-4]*' bash tools/difftest.sh`；
- 注意 `-O0`/`-O2` 的**墙钟时间天然不同**，别用 difftest 判性能。

R39 起：`--merge` 对 codegen 改动（T1）自动跑**全量** difftest；runtime-only 改动不会叠加 T1（因此不跑 difftest）。

## 5. 优先用 `tools/` 里的脚本

| 脚本 | 用途 | 典型命令 |
|---|---|---|
| `tools/checkall.sh` | 闸门（`--merge` 分层 / `--quick` / `--full`） | `bash tools/checkall.sh --merge`（日常）、`--merge --plan`、`--merge --full`（发版） |
| `tools/bootstrap_fixedpoint2.sh` | **stage2 fixed-point 验收/闸门**（L5 → P1==P2、stage2==stage3、行为等价） | `bash tools/bootstrap_fixedpoint2.sh --fixedpoint`（缓存 ~1s，冷跑 ~93s）；`--selftest` 7/7 自检 |
| `tools/difftest.sh` | `-O0` vs `-O2` 差分 | `PYADAMAS_TEST_JOBS=8 bash tools/difftest.sh build/lead/pyadamas` |
| `tools/frontend_baseline.sh` | **前端基线四口径**（syntax/default/old/imports） | `bash tools/frontend_baseline.sh` |
| `tools/abbench.sh` | A/B 性能（独立 worktree + 交替测量 + 中位数） | `bash tools/abbench.sh HEAD realistic 11` |
| `tools/quickbench.sh` | 单版本回归计时（最好 N 次） | `bash tools/quickbench.sh build/lead` |
| `tools/opt_stats.sh` | 优化遍统计（哪些遍真正改了 IR） | `bash tools/opt_stats.sh` |
| `tools/flagbench.sh` | 编译选项矩阵 | `bash tools/flagbench.sh` |
| `tools/decexpect.py` / `tools/decfuzz.py` | 决策/边界小工具 | 见 `tools/README.md` |
| `tools/codon_cmp.py` | 与 Codon 对比 | 见 `tools/README.md` |

**别自己写**：`find /usr/lib/python3.14 -name '*.py' | xargs ... check` 这种循环——`frontend_baseline.sh` 已经做了，
而且口径（文件集、是否 `--imports`）统一，避免数字漂移。

## 6. 测试用例写法

- **新用例不编号**（不要 `570_xxx.py`），直接用有意义的文件名；
- **不要用 `f<数字>` 前缀**（`difftest.sh` 会把它当反例组跳过）；
- **不要打印墙钟时间**（`difftest` 会判不一致）；
- 输出要与 CPython 逐字节可比；不确定顺序时先排序再打印。

## 7. 提交与文档纪律

- **CHANGELOG 只由 lead 写**；代理不写、不改版本号；
- **代理不 push**；合并与推送由 lead 做；
- **不要动** `build/release/`（0.271 的对照构建）、`pya-lsp/`（独立仓库）；
- git add 尽量**限定路径**（`git commit -- <files>`），避免把别人在途的改动扫进来；
- **文档里的数字必须实跑**，并写清口径（文件集、`--imports` 与否、机器）；判负也要记录理由与前置条件。

## 8. 目录速查

| 路径 | 内容 |
|---|---|
| `src/frontend/` | 词法/语法 |
| `src/typecheck/` | 类型检查（窄化、接口表、类布局） |
| `src/lower/` | IR 生成（含多继承 thunk、导入接线） |
| `src/backend/` | x86-64 汇编生成（含虚调用守卫） |
| `runtime/` | C11 运行期（RC/GC、容器、内建模块） |
| `stdlib/` | `.py` 标准库 + `sigs/*.pysig` 声明式签名 |
| `tests/run/` `tests/strict/` | 正例 / 反例 |
| `tools/` | 开发基础设施（见 §5） |
| `docs/` | 设计文档；**索引在 `docs/index.md`**，接手先读它 |
