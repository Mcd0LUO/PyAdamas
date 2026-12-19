# R28 自举增量构建：模块级缓存语义、工具链分桶与实测（2026-12-11）

> 分支 `p36-incbuild`，基线 `a3d4ea2e`（R3–R27 已合并）。本文件所有数字都是本机
> 本树实跑；口径与复现命令见 §6。编译器 = 本树私有构建 `build/inc/pyadamas`
> （Release，与 `build/lead` 同 flags；仅多 R28 改动 + PYADAMAS_TIMING 诊断）。

## 0. 结论（给排期/验收的人看）

1. **pa 的模块级增量语义在 R28 之前就已经成立**：编译单元 = 模块，模块产物按
   「模块名 + 模块版本 + 源码内容哈希」缓存在 modcache；manifest 逐字段校验
   （源码哈希/target/模块版本/工具链指纹/opt/各 codegen 开关/**每个依赖的接口哈希**）。
   实测：10k 行、41 单元的链式程序，改 1 行实现只重编 **1** 个模块（104 ms vs
   全量 465 ms，4.5×）；改叶子接口只重编 **2** 个（该模块 + 直接导入方）。
2. **真正的缺口是「产物身份」不全**，R28 修了两处：
   - modcache **目录键不含编译器身份** → 换编译器（stage0/stage1 轮换、A/B、重编
     C++ 编译器）整棵缓存判失效，且旧产物被就地覆盖，切回来还要再全量重编。
     实测 10k 行 41 单元：切回旧编译器 **348 ms（全量）→ 56 ms（直接命中，6.2×）**。
   - `PYADAMAS_CC_FLAGS` 会改 `mod.o` 字节却不在模块缓存键里：`-g` 构建会命中
     普通构建的 mod.o（实测 "cached module"）。已折进工具链指纹。
3. **自举规模的外推**：按本机线性外推，自举编译器源码 30k 行 / 100 模块时，
   「改一行」墙钟 ≈ **0.2–0.4 s**；100k 行 / 300 模块 ≈ **0.6–1 s**。口径是
   「全部模块的文件读取/哈希/解析（本文称 load）+ 1 个模块的 check/lower/
   codegen/as + 链接」，远低于 ccache 增量 5–10 s 的对照线。
4. **剩余最大的单项是 load**：它每次 build 都解析**所有**模块源码，占 1 模块增量
   墙钟的 ~30%（10k 行时 30 ms）。用 manifest/计划文件跳过未变模块的解析是下一
   轮候选（设计见 §5），本轮未做（正确性优先，且收益 <30%）。
5. 负结论：**接口变更的失效半径是「直接导入方」，对中心模块（自举的 ast 等）
   等于近全量**。实测 20 个模块扇入 base：改 base 实现 = 1 模块重编；改 base 接口
   = 21 模块重编（~180 ms，1.9k 行）。这是保守正确方向（不是 bug）；自举排期时
   把「改导出签名」当成近全量成本即可。

## 1. 现状机制（R28 之前）

三个缓存，键各不同：

| 缓存 | 位置 | 键 | 校验 |
|---|---|---|---|
| 模块产物 modcache | `PYADAMAS_CACHE_DIR`（默认 `build/dev/modcache`）/ `<name>-v<ver>-<src_hash>` | 名字+模块版本+源码内容 FNV | manifest 逐字段（见下） |
| 整程序链接产物 progcache | `<root>/progcache/<key>.bin` | 所有 .o（含 rt.o）内容摘要 + target + toolchain + gc/asan + cc flags + cimport link args | 键即校验 |
| 依赖接口 | 模块目录内 `mod.pya` | 接口编码字节 | `interface_hash = fnv1a64(bytes)`，进导入方 manifest 的 `dep` 行 |

**失效链路**（`driver/build.cpp:load_program` → `visit_unit` 建 import 图；
`prepare_program` 按依赖后序对每个模块 `try_cache`）：
- 模块源码变 → 内容哈希变 → 目录键变 → 自身必重编（新目录）。
- 它重编后接口字节若变 → 直接导入方 manifest 里的 `dep <name> <iface_hash>` 不匹配
  → 直接导入方重编；再往下同理，但**接口不变则链条立即截断**。
- `toolchain_id()`（exe ELF build-id + rt.o 摘要 + 全部 codegen env 开关 + 模块
  格式/ABI 版本）与 opt/开关等其余输入都在 manifest 里逐字段比对，所以旧键下也
  不会误命中，只是**不共存**（见 §0-2）。

## 2. R28 改动

### 2.1 模块缓存目录键带工具链指纹（`PYADAMAS_INC_TOOLCHAIN`，默认开，=0 回退）

`driver/build_cache.cpp:set_cache_paths`：键尾追加 `-t<hex64(fnv1a64(toolchain_id()))>`。
不同编译器 / 不同 codegen env 开关的产物**共存**；切回旧编译器直接命中（manifest
的 toolchain 校验保留作双保险）。语义等价于 ccache 按编译器版本分桶，直接服务
自举 fixed-point 的「stage0→stage1→stage2 反复换编译器」流程。

代价：旧桶等有界 GC（默认 512 条 / 512MiB，按 mtime）回收。回退：
`PYADAMAS_INC_TOOLCHAIN=0`（键形状回到旧版，**产物字节不变**）。

### 2.2 cc flags / 交叉工具链进工具链指纹（修「缓存键不覆盖产物输入」）

- `PYADAMAS_CC_FLAGS` 会进 `assemble_object` 的 cc/as 命令行，`-g`、`-Wa,*`
  等改变 `mod.o` 字节；原来只在**链接** progcache 键里有。实测（基线）：
  先普通 build，再 `PYADAMAS_CC_FLAGS=-g build` → `cached module`（拿到无 -g 的
  .o）。R28 把它折进 `toolchain_id()` 的 cg 指纹。
- `PYADAMAS_CROSS_CC`（Win64 交叉汇编器）同理折进指纹（未设时指纹逐字节不变）。

### 2.3 诊断：`PYADAMAS_TIMING` 增加 load / prepare 两行

`[timing] load=<ms> modules=<N> parsed=<M>` 与 `[timing] prepare=<ms>`。load 是
「文件读取/哈希/词法/语法/import 图」总时间，prepare 是「缓存校验 + 重编 + 汇编」。
（`parsed` 本轮恒等于 modules；将来若做「跳过未变模块解析」它会变小，方便验收。）

### 2.4 工具 `tools/incbuild.sh`（新增）

- `check`：21 条断言 —— 冷/热构建、改一行只重编 1 模块（注释与真实代码各一次）、
  改叶子/中间接口只重编 2 模块、改入口只重编入口、**命中 vs `--rebuild` 的
  mod.s/mod.pya/可执行文件/程序输出逐字节一致**、工具链 A→B→A 分桶、=0 回退、
  cc flags 分桶。
- `bench`：现场生成 N 模块链语料，输出「冷/热/改叶子/改中间/改入口/改叶子接口/
  改中间接口/全量」墙钟中位数 + 重编/命中模块数 + load 耗时。

## 3. 实测

### 3.1 语料与口径

- 语料：40 个模块（每模块 36 个带 6 次循环的 int 函数，~250 行）+ 入口 main.py
  = **41 个编译单元 / 10,120 行**；纯链 import（m_i → m_{i-1}）。
- 机器：Xeon Gold 6252（48 逻辑核共享），多租户 loadavg 3–8（绝对值受负载影响，
  表内是同一窗口内 5 次中位数；「重编模块数」不受负载影响）。
- 命令：`bash tools/incbuild.sh bench --pyadamas build/inc/pyadamas --modules 40 --funcs 36 --iters 5`

| 场景 | 墙钟中位 | 重编 | 命中 | load |
|---|---|---|---|---|
| 冷构建（空缓存） | **465 ms** | 41 | 0 | 30.5 ms |
| 热构建（无改动） | **56 ms** | 0 | 41 | 31.2 ms |
| 改 m0 实现（叶子） | **104 ms** | 1 | 40 | 30.3 ms |
| 改 m20 实现（中间） | **106 ms** | 1 | 40 | 30.2 ms |
| 改入口 | **71 ms** | 1 | 40 | 30.9 ms |
| 改 m0 接口（叶子） | **210 ms** | 2 | 39 | 31.9 ms |
| 改 m20 接口（中间） | **212 ms** | 2 | 39 | 32.6 ms |
| 全量 `--rebuild` | **449 ms** | 41 | 0 | 33.1 ms |

单模块重编的相位（m20，250 行，PYADAMAS_TIMING 实测）：check 0.5 ms、lower 5.0 ms、
写 mod.s 14 ms、`as` 汇编 26 ms；其余是链接/清单写入/进程开销。

吞吐口径：全量 10,120 行 / 449 ms ≈ **22.5k LOC/s**；「改一行」有效吞吐
250 行 / 104 ms ≈ 2.4k LOC/s —— 差值就是固定开销（load 30 ms + 启动/校验/链接
~26 ms）。改一行的绝对成本因此随模块平均行数线性增长、随模块数（load 部分）线性
增长；外推见 §0-3。

### 3.2 工具链分桶（10k 行语料，A/B 两个 PYADAMAS_TOOLCHAIN_ID）

| 操作 | 基线（无分桶） | R28（默认开） |
|---|---|---|
| A 冷构建 | 41 重编 | 41 重编 |
| A→B | 41 重编 | 41 重编 |
| B→A（切回） | **41 重编 / 348 ms** | **0 重编 / 56 ms** |
| 目录数 | 41（就地覆盖） | 82（两桶共存） |

cc flags：基线 `PYADAMAS_CC_FLAGS=-g` 命中普通 mod.o（0 重编，**错误复用**）；
R28 全量重编 41，再跑 -g 热命中 0，切回默认仍命中自己的桶（0）。

### 3.3 扇入（对自举中心模块的外推）

语料：base.py（26 个函数）+ 20 个模块各自 import base + 入口（1,896 行 / 22 单元）。

| 改动 | 重编模块 | 墙钟（3 次中位） |
|---|---|---|
| base 实现（接口不变） | 1 | ~30 ms |
| base 接口（加一个导出函数） | **21**（base + 20 导入方） | ~180 ms |

自举中心模块（ast/ir 等）的接口变更 = 近全量，这是排期时要计入的成本。

## 4. 验证

- `tools/incbuild.sh check`：**PASS（21/21）**；同脚本对基线编译器跑：失败 2 条
  （工具链 B→A、cc flags）——正是 R28 修的两处。
- 多模块套件：`PYADAMAS_TEST_FILTER=main.py bash tests/run_tests.sh build/inc build/inc/pyadamas`
  → 64/64 module 全 ok（其中含「第二次 build 必须 grep 到 cached module」断言）。
- `tests/gate/quick.list`（135 用例，含 cache:key / deps:json / modulemap）全过。
- **全量套件：804 ran ok / exit 0**（`bash tests/run_tests.sh build/inc build/inc/pyadamas`）。
- **全量 difftest：734 个用例 0 不一致 / exit 0**（`bash tools/difftest.sh build/inc/pyadamas`）；
  子集 33/33 也单独跑过（`PYADAMAS_TEST_FILTER='3[0-4]*'`）。
- ctest 13 项：11 过；`pyadamas_pkg` / `pyadamas_traceback_lines` 失败，但**同脚本换
  基线二进制 `build/lead/pyadamas` 复现完全相同的失败**（traceback 缺 header、pkg
  的 resolve 段错误），属本机环境的既有问题，不是本轮改动引入。
- asm 逐字节：6 个多样用例（dataclass/pathlib/generator/classes/module）`asm` 输出
  与基线编译器 `cmp` 相同（缓存键改动不影响 codegen）。
- 确定性：命中路径 vs `--rebuild` 的 mod.s、mod.pya、可执行文件、程序输出逐字节一致。

## 5. 未做 / 风险 / 下一步

1. **load 跳过未变模块（下一轮最大单项，~30%）**：本轮只做了测量与诊断。
   设计草案：在 `<cache>/.incplan/` 按「入口路径 + include dirs + module_map +
   模块格式版本」缓存构建计划（每单元：path/源码哈希/deps（名字+解析后路径）/
   mentions_big/has_imports/lang_gaps 标记/cimport link args/.cpya 内容哈希/未解析
   from 子模块探针）；下次 build 逐单元校验源码哈希与**重新解析的依赖路径**，全部
   匹配则跳过解析、只对变了的模块 parse 并核对依赖集合；任何不一致回退经典
   `load_program`（保守正确）。风险点：from 子模块解析随文件系统变化、cimport
   链接参数、dataclass/isinstance 自动开关需要 AST 特征标记——必须逐项进计划并校验。
2. **opt 级别未进目录键**：`-O0`/`-O2` 交替（difftest）仍互相覆盖清单、每次
   重编。把 `p.opt`/`--fast-math`/`--no-zero-cost-exc`/target ABI 也折进目录键
   可让两档共存（对 difftest 是数量级级别的重复利用率），但会乘大条目数，
   与 512 条上限的 GC 交互需先量。本轮未做。
3. **工具链分桶 × 有界 GC**：每个 C++ 编译器构建 = 一组新桶；条目上限 512，
   频繁重编 C++ 编译器 + 大工程时旧桶会被按 mtime 回收（正确性无影响，只是
   切回旧编译器可能从「命中」退化为「重编」）。自举 fixed-point 双编译器轮换
   在 100 模块规模（~200 条）下安全。
4. **跨机器共享**：toolchain_id 含 exe build-id，不同机器/构建不可共享 modcache
   —— 与 R28 前一致（manifest 本来就校验 toolchain），未劣化。
5. **闸门覆盖**：本轮已跑全量 suite（804/0）与全量 difftest（734/0）+ 64/64 多模块
   套件 + quick.list；未跑：ASan 全量、bench-12、win64、net 门禁（按 AGENTS.md 由 lead
   的 full 闸门统一跑；本改动不碰 runtime/codegen，产物逐字节不变已由 asm 对比与
   difftest 证明）。

## 6. 复现

```bash
# 私有构建（不碰 build/lead）
cmake -S . -B build/inc -G Ninja -DCMAKE_BUILD_TYPE=Release && cmake --build build/inc -j8

# 语义断言（21 条）
bash tools/incbuild.sh check --pyadamas build/inc/pyadamas

# 数据表（§3.1）
bash tools/incbuild.sh bench --pyadamas build/inc/pyadamas --modules 40 --funcs 36 --iters 5

# 分桶 / cc flags 两条新行为（同 check 内，单独复现）：
#   PYADAMAS_TOOLCHAIN_ID=A build ...  →  PYADAMAS_TOOLCHAIN_ID=B build ...  →  A build（0 重编）
#   PYADAMAS_CC_FLAGS=-g build ...（全量重编，不与普通 mod.o 混用）

# 多模块套件 / quick 闸门 / difftest 子集
PYADAMAS_TEST_FILTER=main.py bash tests/run_tests.sh build/inc build/inc/pyadamas
PYADAMAS_TEST_LIST=tests/gate/quick.list bash tests/run_tests.sh build/inc build/inc/pyadamas
PYADAMAS_TEST_FILTER='3[0-4]*' bash tools/difftest.sh build/inc/pyadamas
```
