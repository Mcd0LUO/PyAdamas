# PyAdamas 测试与全闸门指南

> 归档：原 `docs/testing.md` 的 C++ 编译器时期全闸门说明（至 2026-12-18）。当前命令见 [testing.md](../testing.md)。
> 旧选项、并行度、路径和测试数不代表原生主线。

日常构建、行为验证和发布自举是独立操作。命令中的「自编」指生成候选之后，再由它编译编译器本身；不含从种子构建候选，也不含编译测试程序。

| `bash tools/checkall.sh` 参数 | 额外自编 | 用途 |
| --- | ---: | --- |
| `--dev` | 0 | 只构建本机编译器和运行库，不报告测试通过 |
| 无参数或 `--smoke` | 0 | 本机 CTest、布局、工具和双档冒烟 |
| `--micro` / `--case 名称.py` | 0 | 双档小集或点名用例，支持重复 `--case` |
| `--quick` | 0 | 本机核心回归 |
| `--light` | 0 | 完整双档语料和规范对照 |
| `--merge` | 1 | 从当前源码冷编 19 单元并验证新编译器，候选另跑完整双档语料和规范对照 |
| `--release` / `--full` | 3 + 3 | 另需单体及生产分区各自三代、无缓存、逐字节固定点和完整行为等价 |

`--merge --full --both` 仍等价于发布档。`--fixedpoint` 单独排查单体固定点，`--fixedpoint --units` 排查生产分区，`--fixedpoint --both` 同时排查。`--units`、`--both`、`--integrated-as` 是显式固定点选项，不能拿来加速单次合并；不支持单链发布。

`--plan` 只列出计划。`--jobs N` 指定并发预算；`--base REV` 校验基线存在，不裁剪语料。默认路径为 `build/native`，可用 `PYADAMAS_BUILD_DIR` 切换独立构建目录。除 `--dev` 外可在目标已就绪时加 `--no-build`。不要让并发验收共用同一报告目录。

合并档 `selfbuild.json` 记录一次新鲜自编的 19 个单元、候选及运行库身份和执行结果，结论是 `selfbuilt`，不是 `verified`。`gate-merge.json` 与 `gate-full.json` 分开。判断结果以本次命令退出码和对应档次报告为准，不要把目录里的旧固定点报告当作当前结果。

当前口径以 [R98 分级和计时](../arch/202-r98-native-gates.md) 和 `--plan` 为准。以下保留 C++ 编译器的历史记录，旧选项、并行度、路径和测试数不代表原生主线。

---

## 一键全闸门：tools/checkall.sh

checkall.sh 把闸门合成一条命令，输出汇总表（每项状态 + 耗时 + 总耗时），任一项失败非零退出。`--full` 共 8 道闸门。

```bash
bash tools/checkall.sh --full --jobs 8    # 发版/大改（不带参数时默认就是 --full）
bash tools/checkall.sh --quick            # 日常：1 构建 + 2 套件 + 3 difftest + 4 check_size + 5 win64_target + 6 avx512_vect
bash tools/checkall.sh --perf             # 只采集/比对 -O2 指令数基线（不跑构建闸门、不跑套件）
bash tools/checkall.sh --jobs 8           # 覆盖并行度（默认 16，上限 16）
bash tools/checkall.sh --no-build         # 已手工构建过：跳过第 1 步（等价 CHECKALL_SKIP_BUILD=1）
bash tools/checkall.sh --asan             # 显式 opt-in：套件阶段给生成代码开 ASan（默认关）
bash tools/checkall.sh --write-baseline   # !! 人工确认后才用：覆盖 tools/perf_baseline.txt
```

### 三种模式

| 模式 | 闸门 | 用途 |
|---|---|---|
| --full（默认） | 1 构建 + 2 套件 + 3 difftest + 4 check_size + 5 12 基准 × 4 档（-O0/-O1/-O2/-O3）输出与 CPython 逐字节比对 + 6 向量化自检（默认 vs `PYADAMAS_VECT=0`；0.483 起替代已删除的 SIMD 变体闸门）+ 7 git 状态 + 8 性能基线比对 | 发版/大改 |
| --quick | 1 构建 + 2 套件 + 3 difftest + 4 check_size + 5 win64_target（Win64 对象级可用性；缺交叉工具链时 SKIP）+ 6 avx512_vect（默认 vs AVX512=0：输出一致 + matmul 指令数更少）（**含构建**，--no-build / CHECKALL_SKIP_BUILD=1 可跳） | 日常合并 |
| --perf | 只跑性能基线的采集与比对 | 排查性能变化 / 验证告警 |

`--asan` 不是独立模式，是给套件阶段加装 ASan，可与 `--full` / `--quick` 组合（`--perf` 不含套件，等于无效开关）。

各闸门实际做什么：

- **2 套件**：`tests/run_tests.sh`（正例/反例/严格/运行/未建模 + 多模块 + 缓存键等专项；本轮 603 ran ok / 0 失败。用例与目录口径见 [development.md](../development.md#测试)）。
- **3 difftest**：`tools/difftest.sh`，同一份源码在 `-O0` 与 `-O2` 下各编一次，比较**标准输出 + 退出码**；首轮 DIFF/BUILDFAIL 的用例单路复跑（超时 20s → 90s），复跑一致的记为「抖动」不算失败，任一侧编不过直接报 BUILDFAIL。
- **4 check_size**：`tests/check_size.sh`——源文件 >1200 行失败（函数 >300 行只警告），另检查 `rtfn` 生成物一致性、分层依赖与 docs 相对链接；本轮 PASS。
- **5 win64_target**：`tools/check_win64_target.sh`——`asm --target=win64` 经 mingw as 汇编成 COFF、`build --target=win64 -c` 产 COFF、`build --target=win64` 链接 PE32+、有 wine 时实跑 12 个基础用例（含 dict/异常/f-string/JSON/bytes）并与 expect 逐字节比对、缺运行期对象时必须明确报错；交叉工具链缺失时 SKIP。见 [targets.md](../targets.md)。
- **6 avx512_vect**：`checkall.sh` 内置——matmul 默认（AVX-512 8-lane）与 `PYADAMAS_AVX512=0`（AVX2 4-lane）各编译一次：输出必须一致；CPU 有 AVX512 时还要求默认指令数更少；无 AVX512 的机器只校验回退输出一致。见 [avx512-plan.md](../avx512-plan.md)。

#### 6b avx512f_map（0.748 起，随 6 一起）

- `tests/run/avx512f_map.py` 默认 vs `PYADAMAS_AVX512=0`：输出一致 + 有 AVX512 时指令数更少（浮点 map 8-lane）。

#### 6c mn_skeleton（0.749 起，0.774 扩到 M=8）

- `tests/run/mn_threads.py` 在 `PYADAMAS_VT_M=3` 下：`/proc/<pid>/task` ≥3 且输出与 M=1 逐字节一致；
- 五个并发用例（net_vthread / net_udp_vthread / 310_borrow_vthread / 228_vthread_drain / mn_stress）分别在 **M=3 与 M=8** 下与 M=1 输出逐字节一致（M=8 每例至多两次尝试，吸收 ~0.5% 的残余偶发；0.776 后默认路径长跑 0/300）；非 Linux SKIP。

#### 4b ctest（12 项）

- `ctest --test-dir build/lead`：pyadamas_suite / opt_levels / cache_race / pkg_sha256 / pkg / progcache / check_imports / gc_conservative / traceback_lines；最近一次 **9/9 通过**（0.780 复核）。

- **6 向量化自检**：`matmul` / `spectral_norm` 默认 vs `PYADAMAS_VECT=0`，默认指令数必须显著更少。

### 环境变量

| 变量 | 默认 | 说明 |
|---|---|---|
| PYADAMAS_BIN | build/lead/pyadamas | 被测编译器 |
| SUITE_BUILD_DIR | build/gfix | 套件/difftest 的构建目录（多人共用时各设各的） |
| CHECKALL_SKIP_BUILD | 0 | =1 跳过第 1 步增量构建（同 `--no-build`） |
| CHECKALL_WARN_PCT | 2 | 黄色警告阈值（%） |
| CHECKALL_FAIL_PCT | 5 | 红色失败阈值（%） |
| CHECKALL_PERF_REPS | 3 | 性能采集轮数（取最小；脚本默认 3，不是 20） |
| BUILD_JOBS | 4 | checkall 内 cmake 构建并行度（`cmake --build build/lead -j$BUILD_JOBS`） |
| CHECKALL_STRICT_GIT | 0 | =1 时 git status 非空即失败（多代理会话默认只提示） |
| CHECKALL_STRICT_PERF | 0 | =1 时「perf 不可用 → SKIP」改判失败（CI 里需要「性能没验就等于没通过」时用）；默认 SKIP 不算失败，汇总记 `SKIP` |
| PYADAMAS_TEST_JOBS | 空 | 覆盖并行度；checkall 会把它注入套件与 difftest（可被 `--jobs` 覆盖） |
| PYADAMAS_TEST_FILTER | 空 | 套件用例过滤器（ASan 缩小范围用） |
| PYADAMAS_TEST_OPT | 空 | 套件按指定优化档编译运行（如 `=3` 验证 -O3 语义） |
| PYADAMAS_LIST_SUFFIX | 空 | B2 list 后缀原地收缩开关；用例文件头写 `# pyadamas: list-suffix` 时 harness 自动带上 |

## 并行度

**三个入口的默认值并不相同**：

| 入口 | 默认并行度 | 上限 |
|---|---|---|
| `tools/checkall.sh` | **16**（`--jobs N` 或 `PYADAMAS_TEST_JOBS` 覆盖） | 16（超出会被压回 16 并警告） |
| 它内部的 cmake 构建 | `BUILD_JOBS=4` | 无 |
| `tests/run_tests.sh`（直接跑） | **nproc** | 无 |
| `tools/difftest.sh`（直接跑） | **nproc** | 无（脚本无内建上限） |

checkall 会把 `PYADAMAS_TEST_JOBS=$JOBS` 注入两个子脚本，所以走 checkall 时套件与 difftest 统一用同一个值。想在所有入口都用一个值，就导出 `PYADAMAS_TEST_JOBS`——三个脚本都认它。

**difftest 实操建议 ≤8 路**：脚本本身默认 nproc，但 48 路并行时曾因超时/资源竞争出假 DIFF（2026-11-27 本轮 `--jobs 8` 实测 546 个用例 / 0 不一致、29.79s；详见下文「实测纪律」）。跑整套闸门时用 `bash tools/checkall.sh --quick --jobs 8`。

## 实测耗时（2026-12-06，0.950 树，HEAD 7fa43dc）

`bash tools/checkall.sh --quick --jobs 8`，全部 PASS：

| 闸门 | 耗时 | 备注 |
|---|---:|---|
| build（第 1 项） | 0.08s | 增量（源码未改动时）；冷构建见下方说明 |
| suite（quick 子集） | 42.57s | 212 ran ok / 0 失败 |
| difftest（quick 子集） | 22.42s | 150 个用例 / 0 不一致 |
| check_size | 5.25s | PASS |
| win64_target | 7.42s | Wine 12 例逐字节一致 |
| avx512_vect | 1.12s | matmul 指令数下降 |
| mn_skeleton | 4.19s | M=3 线程数/输出一致 |
| **TOTAL** | **1:18.81** | 增量构建后的 --quick |

 > 口径：单机一次实测（2026-12-07，0.951 树，`--jobs 8`）。**quick 子集**由 `tests/gate/quick.list`（127 行）决定，见 §「0.867：gate 分层」；**全量**口径为 **659 ran ok / 0 失败**（0.951 依次修好 487/488/503、tarfile 组、521、dict/set 相等、`len()` 段错误）。全量 difftest **596 用例 / 0 不一致**；全量 ASan **659 / 0 报告**。本机 perf 不可用，`avx512_vect` 的指令数比对记 SKIP（见「perf 不可用」一节）。JOBS 扫描与 0.470 口径的旧耗时表已轮转到 [archive/testing-status-0.470.md](testing-status-0.470.md)。

## 用例命名：不再分配序号（2026-11-25 起）

`tests/run/` 与 `tests/fail/` 里**已有**的编号保留不动，**新增用例不再编号**，直接用描述性名字，
例如 `re_anchors.py`、`fnmatch_anchor.py`、`big_round_powmod.py`。

理由：编号是并行开发时的协调负担——两个代理会话里撞过两次（标准库第二轮占了 570–574，而主线已有
570/571；re 锚点修复又占了 573），每次都要重命名并改文档引用，收益为零。
`PYADAMAS_TEST_FILTER` 按 basename glob 匹配，名字本身就能当过滤器，不需要序号。

两条命名约束（工具按名字分支，别踩）：
- **不要以 `f<数字>` 开头**（`f80_…` 是反例组的命名约定，`tools/difftest.sh` 会跳过）；
- 不要叫 `180_codepoint_perf` 这类打印 wall-clock 的名字——difftest 会跳过它们（`233_json_perf` 只钉正确性、不打印时间，仍参与差分）。

## ctest（12 项，与 checkall 独立）

`ctest --test-dir build/lead` 另跑 12 项：套件、-O0/-O1/-O2 档位、两进程并发缓存、pkg、pkg_sha256、动态元数据、NaN-boxing、progcache、`check --imports` 口径、GC 保守模式、GC 策略、traceback 行号。它们**不在 checkall 里**，改编译器/运行时后单独跑一次。清单与各脚本职责见 [development.md](../development.md#测试)。

## 基线对拍：别用不自包含的二进制（2026-12-07 踩坑记录）

**问题**：编译器二进制里**硬编码了构建时的 `rt.o` 绝对路径**，链接生成程序时会去读它。
所以一个二进制是不是「自包含的版本基线」，取决于那个路径指向谁的 `rt.o`：

```bash
strings <binary> | grep -E 'rt\.o$'     # 看它指向哪里
```

- **自包含**（可以当版本基线）：`build/<preset>/pyadamas` → 指向自己的 `build/<preset>/rt.o`。
  例如 `build/dev`（0.924）、`build/gfix`（0.476）、`build/asan2`（0.558）、`build/release`。
- **不自包含**（**不能**用来测运行期行为）：任何被复制出来的二进制，如果它的 `rt.o` 路径
  仍指向某个活着的构建目录 —— 最典型的是 `/tmp/pyadamas-base`，它指向
  `build/lead/rt.o`，也就是**当前工作区**的运行期。

**后果**：`/tmp/pyadamas-base` 的**编译期**行为（IR 里生成 `cmp.eq` 还是 `pa_list_eq`、
静态类型等）是可信的 0.950 快照；但**运行期**行为会随当前 `runtime/` 的改动漂移 ——
用它对比「运行期返回值对不对」「会不会段错误」会得出反向结论。

**正确姿势**：判运行期行为时，用 `build/dev`（0.924）、`build/gfix`（0.476）、
`build/asan2`（0.558）这类自包含构建，或给旧版本单独开一个 worktree/build 目录。

**一次性扫全部构建**（判断哪些能当基线）：

```bash
# 默认扫 build/*/pyadamas；也可以把别的构建路径当参数传进来（如 /tmp/pbase/build/pyadamas）
check_baseline() {
  for b in "$@"; do
    [ -x "$b" ] || continue
    p=$(strings "$b" 2>/dev/null | grep -E 'rt\.o$' | head -1)
    [ -z "$p" ] && { echo "NOREF   $b"; continue; }
    [ -f "$p" ] && echo "OK      $b -> $p" || echo "MISSING $b -> $p"
  done
}
check_baseline build/*/pyadamas
# 外部 worktree / 拷贝出来的二进制也一起查：
check_baseline /tmp/pbase/build/pyadamas /tmp/pyadamas-base
```

判据：**`rt.o` 路径落在该二进制自己的 build 目录内**才算自包含；落在别的目录
（尤其 `build/lead/`）就是「会跟着那个目录漂移」，运行期结论不可用。

2026-12-07 实扫结果：**20 个构建全部自包含，全部可用**。

> 历史遗留已清理：`build/asan` 与 `build/nocet` 曾把源目录配成 `/src/luo-porj`（拼写错误，
> 少一个 `-`），导致它们的 `PYADAMAS_RT_OBJ` 指向那个不存在的目录下的 rt.o。
> 2026-12-07 已删除 `/src/luo-porj`、修正两个 `CMakeCache.txt` 并重新构建，现在两个构建
> 的 `strings` 都指向自己的 `build/<preset>/rt.o`。
>
> 注意：**改 `CMakeCache.txt` 不够** —— `PYADAMAS_RT_OBJ` 是编译期 `-D` 宏
> （`src/main.cpp` 等三处引用），必须重新配置 + 重新编译，二进制里的字符串才会更新。

**这条坑的实际代价**：0.951 修 `dict`/`set` 相等时，曾据 `/tmp/pyadamas-base`（运行期已被
当前 rt.o 替换）判成「基线一直 False」，实际是 **0.871↔0.924 之间的回归**——用自包含基线
实测 0.476/0.558 都是 True。结论方向没变（都需要修），但「是不是回归」这个定性错了。

## 并发安全（多人同时跑时必读）

1. difftest 必须独占：它写共享的编译器模块缓存（`build/<preset>/modcache`），两个 difftest 并发会互相污染、出假 timeout。checkall.sh 已内置 `flock /tmp/pyadamas-difftest.lock`，不需要手动加。
   0.471 起脚本自身也兜了一层：首轮 DIFF/BUILDFAIL 的用例会单路复跑一次（20s → 90s 超时），复跑一致的记为「抖动」单独列出、不算失败；任一侧编不过则直接报 BUILDFAIL（旧版两侧都编不过会被判成一致，即「假绿」）。
2. 套件用独立构建目录：checkall.sh 默认用 build/gfix；多人同时跑时给每个人传不同的 SUITE_BUILD_DIR（例如 SUITE_BUILD_DIR=build/gfix-gates）。
3. 整个闸门串行化：如果多个人要跑完整闸门，用 flock 包住整条命令：
   ```bash
   flock /tmp/pyadamas-checkall.lock bash tools/checkall.sh --full
   ```
4. 构建：checkall.sh 用 `cmake --build build/lead -j$BUILD_JOBS`（默认 4）；不要在别人跑测试时对同一个 build 目录 rebuild 到一半又跑测试。

## ASan 政策：默认完全不跑
## perf 不可用时闸门记 SKIP，不记 FAIL/PASS（2026-12-07）

`checkall --perf` 与 `avx512_vect` 都依赖 `perf stat -e instructions:u`。在
`perf_event_paranoid >= 2`（或容器没给 `CAP_PERFMON`）的机器上这条命令直接失败，
而原来有两个错误行为：

| 现象 | 性质 | 后果 |
|---|---|---|
| 12 个基准全 MISSING → 逐个 FAIL | **假红** | 看起来像代码全面回退，实际是本机测不了 |
| `avx512_vect` 的指令数断言静默跳过却仍记 PASS | **假绿** | 闸门声称验证了 AVX-512F 收益，其实什么都没测 |

现在启动时用 `probe_perf()` 探一次（`perf stat -e instructions:u -- /bin/true`）：
- 不可用 → 采集/比对整段 **SKIP**，`record` 用 `rc=2`，汇总里显示 `[SKIP]`/`WARN` 且
  **不影响整体退出码**；提示里给出 `perf_event_paranoid` 的实际值；
- `--write-baseline` 在 perf 不可用时**拒绝写**（否则会把空值写进基线）；
- `avx512_vect` 指令数拿不到时记 SKIP，不再冒充 PASS。

判据：**「测不了」和「测出来回退」是两件事，闸门必须分得清。** 混在一起会让
真实回退被淹在假红里，也会让假绿掩盖真实问题。

要恢复 perf：`sudo sysctl kernel.perf_event_paranoid=1`，或给容器 `CAP_PERFMON`。

## ASan 政策：默认完全不跑

**`--full` 和 `--quick` 都不含 ASan**；要跑就显式 `--asan`（或直接给 `tests/run_tests.sh` 设 `PYADAMAS_TEST_ASAN=1`）。
`rt_asan.o` 从 R22 起不再随默认构建产出（clean build −7% 墙钟，见 [compile-speed.md](../compile-speed.md) §21）：
`run_tests.sh` / `checkall.sh --asan` 会按需自动补构建（`cmake --build <编译器构建目录> --target pyadamas_rt_asan`），
不需要手工建；只有不经脚本直接 `pyadamas build --asan` 时才要先建一次该 target。
ASan 只给生成程序插桩，编译器本身不插桩；整套闸门的耗时主要来自编译，因此开 ASan 的墙钟与普通模式接近
（用例集相同——本轮普通模式 603 ran ok / 547 个运行用例、8 作业；ASan 未在本轮复测），不要因为「会很慢」而跳过必要的 ASan 验证。

### 什么时候真的需要 ASan

- **需要**：`runtime/` 下的 RC/GC/EH/容器/字符串/文件内存路径改动；lowering 的所有权/cleanup 改动。
- **不需要**：类型检查、代码生成/向量化判据、文档/脚本/测试改动。

### 需要时的正确姿势：只跑相关用例，不要全量

```bash
PYADAMAS_TEST_FILTER='51[67]*' PYADAMAS_TEST_ASAN=1 PYADAMAS_TEST_JOBS=8 \
    bash tests/run_tests.sh build/gfixa build/lead/pyadamas
```

`PYADAMAS_TEST_FILTER` 是现有过滤器（按 basename 的 shell glob），先用它缩小范围。
历史记录里全量 + `PYADAMAS_TEST_JOBS=1` 要跑 14–20 分钟——别这么干；如果非要全量 ASan，用 `PYADAMAS_TEST_JOBS=8`。
套件模式下 `ASAN_OPTIONS=detect_leaks=0` 是脚本默认（GC 程序里「故意留到进程退出」的对象很多，泄漏报告会淹没 use-after-free）；要查泄漏时显式 `detect_leaks=1`。

### 性能告警与 ASan

`--perf` / `--full` 第 8 项发现某项回退 >5% 时只报红，**不会自动触发 ASan**。

## 性能基线

### 文件

tools/perf_baseline.txt：12 个基准在 -O2 下的 perf stat -e instructions:u 值，每行 name value，# 开头是注释（日期 / HEAD / 说明）。

### 采集口径
### 实测纪律（长期有效）

1. **`difftest` 并行度 ≤8**：脚本默认 nproc，但高并行（48 路）会让 tarfile 组
   （361–364）因超时/资源竞争出现**假 DIFF**（O2 侧 rc=1 + Traceback）。
   跑整套闸门用 `--jobs 8`；0.471 起脚本自身也会对首轮 DIFF/BUILDFAIL 单路复跑一次
   （复跑一致的记为「抖动」、不算失败）。
2. **短用例基准不可信**：<2ms 的 builtins 用例（isinstance/hasattr/setattr/type/id/len/
   range/abs）多轮中位数可波动 ±20%。判定回归**前先用 `cmp` 比两侧 `mod.s` 是否逐字节相同** ——
   零代码变化的「快/慢」标记都是噪声。
3. **ASan 不在 checkall 默认闸门**：动 lowering 所有权 / runtime / RC / GC 时必须单独跑
   `PYADAMAS_TEST_ASAN=1 PYADAMAS_TEST_JOBS=8 bash tests/run_tests.sh build/lead build/lead/pyadamas`。
4. **ASan 抓不住所有所有权 bug**：自定义分配器池化/复用会掩盖悬垂读（for 迭代源悬垂读实测 ASan 0 报错），
   所有权改动必须**同时**配 CPython 对拍 + 语料对拍。
5. **绑核计时**：`taskset -c <cpu>`，多轮取中位数/最小值 —— 机器是双峰的，别用单轮。

### 采集口径

- 必须 instructions:u：perf stat 默认会算内核态指令，内核路径随负载变化，引入假差异。
- **`perf stat -x,` 的字段顺序是 `count,unit,event,run_time,percent`**：取指令数要 `$1`，
  `$4` 是 **run_time（纳秒）**。0.4x 版本曾误取 `$4`，于是把「墙钟时间」当成了指令数，
  表现为「同一二进制指令数差 40%」「多代理并发时误报 +39%」——那不是机器噪声，是取错字段。
- 取 3 轮最小即可（脚本默认 `CHECKALL_PERF_REPS=3`）：`instructions:u` 是**确定性**的，同一二进制重复跑只差几条（实测 ±0.001%）。
  可用 `CHECKALL_PERF_REPS` 调整。
- 绑核（`taskset`）与 `MALLOC_ARENA_MAX=1` 只是让个别分配相关路径更稳定，对指令数判定不是必需的（脚本已默认加上）。
- 每轮 `build --rebuild -O2` 强制真编译（codegen 改动不进 modcache 键，不 rebuild 会命中旧产物——这个坑踩过两次）。

### 告警阈值

| 变化 | 行为 |
|---|---|
| ≤ +2% | OK（噪声内） |
| +2% ~ +5% | 黄色 WARN（打印表格，不失败） |
| > +5% | 红色 FAIL（非零退出） |
| 负值（变好） | 只打印，不失败 |

### 更新基线

只在人工确认这次变更是有意的性能变化后才更新，不要因为一次红就改：

```bash
bash tools/checkall.sh --write-baseline
```

脚本会打印醒目警告，并重新采集全部 12 个基准覆盖 tools/perf_baseline.txt。

### 噪声有多大

- **`instructions:u` 是确定性的**：同一二进制跑两次只差几条（实测 3 轮分别 44,080,443 / 44,080,444 / 44,080,444）。
- 历史文档里「同一二进制差 20%~40%」「多代理并发误报 +39%」的记载，**是 `checkall.sh` 早期误取 `$4`(run_time) 造成的假象**，已修；
  现在机器满载跑 `--perf` 也不受影响（同一字节码就是同一指令数）。
- 仍建议 `--perf` / `--full` 用 `flock /tmp/pyadamas-checkall.lock` 串行化：不是为指令数准，而是避免**构建/模块缓存**互相踩。
- 阈值保持 +2% 警告 / +5% 失败：相对于 ±0.001% 的实际噪声这里留了很宽的余量，
  好处是能容忍「不同机器/不同 libc 下几条指令的差异」，坏处是 <2% 的真实回退看不出来（需要对比 asm 或用 `tools/opt_stats.sh`）。

### 当前基线值

基线值与写入时间以 `tools/perf_baseline.txt` 文件头为准（12 个基准，判定以文件为准，本文不复制整表以免两处漂移）。
最近一次写入：2026-11-24 21:23（HEAD 44ca045）。2026-11-23 的历史快照见 [archive/testing-status-0.470.md](testing-status-0.470.md)。

#### 6d gate_mn 用例集（0.826 扩到 9 例）

`net_vthread` / `net_udp_vthread` / `310_borrow_vthread` / `228_vthread_drain` / `mn_stress` /
`net_wait` / `net_udp_edge` / `net_getpeername` / `net_getsockname`：每例在 M=3 与 M=8 下与 M=1 输出逐字节一致
（M=8 每例至多两次尝试，吸收残余偶发；0.776 后默认路径长跑 0/300）。

## 0.867：gate 分层（quick 子集 / full 全量）

`bash tools/checkall.sh --quick` 不再跑整个 `tests/run`，只跑 `tests/gate/quick.list` 里列出的
用例；`fail/`、`strict/`、多模块用例仍全跑（编译快、契约回归价值高）。`--full` 不设清单，跑全量。

- 清单口径：`tests/gate/quick.list` 一行一个 `tests/run` 文件名（支持 shell glob，`#` 注释）；
- 实现：`tests/run_tests.sh` 与 `tools/difftest.sh` 都读 `PYADAMAS_TEST_LIST`（quick 由
  `checkall.sh` 传入），未列出的 run 用例只在 `--full` 跑；
- 新增回归用例优先加进 `quick.list`（或直接命中已有 glob），否则只在 `--full` 出现；
- 实测（本机，-j8）：quick suite **178** 用例 **33.6s**（全量 567/49s）、quick difftest **118** 用例
  **12.9s**（全量 566/32s），quick 闸门总计约 **55s**（此前约 93s）；
- 后续（M1+ 契约改造）会按 `--full` 逐轮清点冗余用例，删除/合并只保语义覆盖：先跑
  `tools/test_audit.sh` 看近重复与未覆盖清单。
