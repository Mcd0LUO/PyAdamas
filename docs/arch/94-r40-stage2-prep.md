# 94 — R40 stage2 预研：确定性契约审计 + fixed-point harness（2026-12-11）

> 基线 master `06206c44`（R39 已合并：stage1-frontend 4/5、canonical 316/316）。
> worktree `p410-stage2prep`，本文件 + `tools/bootstrap_fixedpoint2.sh` 两个文件，**零编译器/runtime/codegen
> 改动**（按 AGENTS §2/§4 不需要 suite/difftest/ASan 闸门；理由与 R31 文档一致）。
>
> **R41 追加（2026-12-11，分支 `p411-stage2path`）**：§9 给出「源路径入产物」的契约定案与 harness
> enforcement（方案 b 采纳 / 方案 a 判负），并同步更新 §4.2/§4.4/§4.5/§6 的相关条目；正文其余部分保持 R40 原样。
> 注意 §2 中的「10 行不同」是 diff 输出行数（两侧合计）= JSON 的 5 个行位置，口径见 §9.2。
> R41 另发现 stage0 的 `.pysig` 查找有 cwd 依赖（R38b 回归）；harness 已隔离，根因修复建议见 §9.6 第 7 条。
>
> 分工：R31（`docs/arch/75-r31-fixedpoint.md`）回答「stage1 是否验证通过、stage2 还差什么」；
> 本文回答「stage2 真正可达后**怎么判**、判据会受哪些不确定性污染、这些源头逐一判定」，
> 并交付可直接运行的 harness：现在就报「未就绪 + 缺口」，L5 落地后同一条命令直接给 fixed-point 结论。

## 0. 结论（先看这个）

| 目标 | 本轮结果 |
|---|---|
| 确定性契约审计 | ✅ **19 条来源逐一判定**（§2）：产品级确定性的 6 类主要风险全部给出「是否影响产物」结论与证据；其中 4 条是**真实边界**（源路径、继承的环境开关、cc 直编 .s 的临时名、`PYADAMAS_INC_PATH=0` 回退），其余为「可复现但实现定义」或「仅诊断/缓存命中」。 |
| harness `tools/bootstrap_fixedpoint2.sh` | ✅ 骨架可跑：`--selftest` **5/5**；真实链按预期在 [4/8] 判 **BLOCKED**（fail-closed）并以 exit 3 报未就绪；`--expect-not-ready`→0 / `--require-fixedpoint`→1 的映射实测正确。 |
| stage2 fixed point | ❌ **仍不可达**（符合 R40 预期）：canonical 首错 `pa_compiler: unsupported: class decorator`，native/auto 首错 `unsupported annotation: ArgRec`；3/3 mode 均 rc=2 + 0 字节产物（fail-closed，无静默产物）。 |
| 就绪条件 | **L4 `str.split`（typecheck.py 7 处）→ L4 accepted → L5 = 21k 行全量拼接自编译**（R39 结论）；本 harness 用 `--amalgam` 直接吃 L5 拼接产物，接口不变。 |

**一句话**：fixed-point 的**主判据只依赖 pa 编译器自身**（stage1 vs stage2 两代编译器对同一份源码的 asm），
不依赖 C++ stage0 的 codegen；stage0 的确定性只影响「stage1 能否复现」和 R31 的 canonical 对拍。
这条分工是本轮审计的骨架，也是 §4 比较口径的依据。

## 1. 口径与命名（与 docs/self-hosting.md §6、R31 §1 对齐）

| 名字 | 定义 | 本 harness 产物 |
|---|---|---|
| stage0 | 现有 C++ 编译器（唯一构建者；本脚本**不构建**） | `--stage0`（默认 `build/lead/pyadamas`） |
| stage1 | stage0(pa 编译器源码) | `<work>/bin/stage1` |
| **P1** | **stage1(pa 编译器源码)** —— 第一代自举产物（asm） | `<work>/gen/P1.s` |
| stage2 | as+cc(P1 + rt.o) —— 第二代编译器 | `<work>/bin/stage2` |
| **P2** | **stage2(pa 编译器源码)** —— 第二代自举产物（asm） | `<work>/gen/P2.s` |
| stage3 | as+cc(P2 + rt.o) | `<work>/bin/stage3` |

**验收口径（两级）**：

1. **主口径（fixed point 本体）**：`P1` 与 `P2` **逐字节相同**。即「第一代编译器编出的编译器源码 asm」
   与「第二代编译器编出的同一份 asm」完全一致。两代编译器的**输入路径、mode、语言子集、rt.o、cc/as 版本**
   全部相同，因此这是纯 pa 侧确定性判据。
2. **次口径（链接确定性）**：`stage2` 与 `stage3` 二进制逐字节相同。asm 相同是它的充分条件（harness 用**固定
   中间路径** as+cc：`<work>/gen/prog.o`，见 §2 D7），若 asm 相同而二进制不同 ⇒ 链接链（as/cc/ld）不确定。
3. 不达成时的诊断口径：diff 定位到**首个差异行 + 所在 section/函数 + diff 行数/hunks**，并单独判定
   `path_only`（差异是否只与源路径及其 hash 有关）；同时保留 `diff.patch` 供 lead 归档。

**语义等价口径（降级用，本轮未启用）**：若未来必须换工具链/换路径比较，规范做法是「归一化 asm（源路径 → `@SRC@`）
+ 归一化 str hash 值 + 行为语料对拍」。但 `__file__` 的 str hash 是路径内容的 FNV 哈希，**路径一变 hash 必变**，
归一化要同时重算 hash，成本高且容易把真差异一起抹掉；因此默认要求「同路径编译、直接逐字节比」，
只有换工具链时才退到归一化口径（并在 JSON 里标 `normalized`，本轮未实现）。

## 2. 确定性契约清单（19 条：来源 → 是否影响产物 → 判定）

扫描面：`src/`（466 处 unordered_* 出现（声明/使用）、37 处 std::sort、driver 全链路）与
`selfhost/`（13 文件 26789 行，pa 侧数据面）。「影响产物」中的「产物」= 编译器输出（asm/二进制/模块接口），
不含 stderr 诊断与缓存内容（两者单列）。

### A. 绝对路径（**影响产物，是 fixed-point 的硬约束**）

| # | 来源 | 位置/证据 | 判定 |
|---|---|---|---|
| A1 | `__file__` 全局 = 源文件绝对路径 | `src/lower/lower.cpp:478-482` 把 `mod.source_path` 存成 str 全局；asm 里表现为 `.LstrN_c: .ascii \"/abs/path.py\"` + 该串的 FNV hash `.quad 0x…` | **影响**。同内容不同路径 → asm 至少 10 行不同（实测 §3 E3）。fixed point 必须两代编译**同一绝对路径**。 |
| A2 | 调试表 `.Ldbfile` / `.LfnnameN` / `.file 1 \"<path>\"` | `src/backend/codegen.cpp:125`（`dbg_on_ = !source_path.empty()`，正常文件输入恒真）、`578-604`；`src/backend/block.cpp:340,951` | **影响**（同一来源的另一条路径）。同 A1。 |
| A3 | 路径规范化 | `src/driver/modules.cpp:36-40` `weakly_canonical`（失败退 absolute+lexically_normal） | **不影响**「同一文件经相对/绝对路径访问」：实测 asm 逐字节相同（§3 E2）。不同文件路径 → 不同产物（A1/A2），这是**有意的**（R32 修复）。 |
| A4 | 模块缓存目录键含源路径 | `src/driver/build_cache.cpp:405-430`（`path_scoped_module_cache`，默认开）、`432-464`（键 = 名字+版本+源码哈希+工具链+路径哈希） | **不影响产物字节**，只影响缓存分桶。但**回退开关 `PYADAMAS_INC_PATH=0` 会重开 R31 §6 记录的静默错值**（同内容不同路径命中旧产物；本轮复现，§3 E4）→ harness 不得设置该回退。 |

### B. 时间戳 / 随机数 / 临时文件名（**不影响产物**，一处链接级例外）

| # | 来源 | 位置/证据 | 判定 |
|---|---|---|---|
| B1 | 墙钟时间 | `src/driver/build_unit.cpp:216-313`、`build_parallel.cpp:563-604`、`build.cpp:334-421`、`src/backend/block.cpp:159,318-319,976`（计时段）、`src/main.cpp:639-648`；selfhost 侧 `pa_compiler.py:2457+` 的 `time.perf_counter` | **不影响产物**：只进 stderr 计时/`--stats` 行（`pa_compiler.py:2449-2451` 只写 stderr），asm/IR 无时间字段。实测 stats 行只进 stderr、不进 `.s`。 |
| B2 | 随机数 | `src/` 无 `rand()`/`random_device`；`runtime/rt_random.c` 的 `mt_time_seed` 只服务用户 `random` 模块；编译器字符串哈希是 **FNV-1a + mix64、无种子**（`runtime/rt_internal.h:1763-1777`）；selfhost 无 `random` | **不影响**。asm 字符串池里的 `0x…` 是内容哈希（无 ASLR/无种子），跨进程可复现。 |
| B3 | 临时文件名 / pid | `src/driver/build_cache.cpp:70-74` `cache_temp_path` = `path + \".tmp.\" + getpid + seq`；`build_unit.cpp:81-143` 先写 tmp 再原子 rename；progcache 同 | **不影响产物**：tmp 名只做原子写，最终链接输入是稳定名 `mod.o`（ld 的 `.symtab` 只记 basename；实测 build 两次冷重建二进制相同，§3 E6）。 |
| B4 | **cc 直编 `.s` 的临时名**（链接级） | `cc -O0 -o x a.s rt.o` 时 gcc 驱动生成随机 tmp `.o`（如 `ccPdFNPs.o`），ld 把它写进 `.symtab`/`.strtab` | **影响「二进制逐字节」**（不影响到 asm）：同一份 .s 两次链接出 6 字节不同（§3 E5）。→ harness 用 **固定路径 as+cc**（先 `as -o <work>/gen/prog.o` 再 `cc` 链接）；R31 脚本未涉及二进制比较，故未暴露。 |

### C. 指针 / 哈希顺序（unordered_map/unordered_set 迭代）

| # | 来源 | 位置/证据 | 判定 |
|---|---|---|---|
| C1 | **指针键**容器的 range-for 迭代（ASLR 会暴露） | 静态扫描 `src/`：466 处 unordered_* 声明中指针键（`ClassInfo*`/`FunctionDef*`/`Inst*`/`Try*` 等）全部只做查找/插入；**range-for 迭代指针键容器 = 0 处**（`src/lower/lower_state.h:78-98`、`lower.cpp:435`、`syntax/desugar.cpp:53,59,1104`、`opt/{devirt,and_chain}.cpp` 等） | **不影响**（无指针序泄漏；§3 E1 的 30/30 跨进程一致也佐证）。 |
| C2 | **string/int 键**迭代影响布局/顺序 | ① `Scope::vars` 是 `std::unordered_map<std::string, Symbol>`（`typecheck/tc_state.h:72-73`），**局部槽号按它的迭代序编号**（`lower/lower.cpp:646-658`、`gen_suspend.cpp:82-95`）；② 分支合并 declare 顺序 `typecheck/stmt.cpp:201-208`、`stmt_forms.cpp:519-641`；③ 诊断顺序 `classdef.cpp:513-540`（方法 kinds）、`cimport/native_sigs_parse.cpp:428-449`；④ opt 顺序 `opt/global_promote.cpp:234-325`（body/loop set 驱动 touched 序）、`affine_ptr.cpp:347`（随后 `1068` 显式排序收敛）、`loop_ptr.cpp:176`（随后 `183-187` 按 (count, slot) 排序收敛）、`vect_planner_slp.cpp:289`、`vect_planner_intfast.cpp:156-165`；⑤ `ir/module.cpp:982`（imported_refs 生命周期，不进接口 hash） | **影响产物布局但可复现**：`std::hash<std::string>` 是内容哈希（无种子），int 键是恒等哈希；同一 libstdc++ + 同一插入序列 → 同一次序（无 ASLR 依赖）。**跨 libstdc++ 版本/跨平台不稳定** → 这是「stage1 产物 vs stage0 `asm -O0`」逐字节对拍的隐含契约，selfhost 已显式复刻（见 D 组 I2）。 |
| C3 | 局部槽编号的实现定义契约 | `selfhost/lower_base.py:62-66`（murmur64A 常量）、`253-399`（`u_hash` + prime 桶 + rehash + 迭代语义）；`selfhost/README.md:167-169` | **契约化**：canonical 路径把 stage0 的 unordered 迭代序当作规范复刻。stage2 主判据（P1 vs P2）不经过 stage0，但 R31 canonical 对拍依赖它 → 换 GCC/libstdc++ 会破 canonical 对拍（风险 §6 R3）。 |

### D. 排序 / 并行构建 / 缓存

| # | 来源 | 位置/证据 | 判定 |
|---|---|---|---|
| D1 | `std::sort` 不稳定序 / 平局 | 37 处（`backend/layout.cpp:430,527,569,628`、`mir.cpp:422,475,613`、`regalloc*.cpp`、`opt/*`）。多数有显式平局键（block/slot/start/end），少数只按单一度量（`layout.cpp:628` 只按 freq；`mir.cpp:613` 只按 start） | **不影响 run-to-run**：同实现 + 同输入 → `std::sort` 是确定性函数（不稳定 ≠ 随机）。**跨 libstdc++ 版本/跨机器**可能改变平局序 → canonical 对拍需固定工具链；selfhost 的 `asm_analysis.py` 复刻了 libstdc++ `std::sort` 比较序列（R39 README），同属 C3 类契约。 |
| D2 | 并行构建顺序 | `src/driver/build_parallel.cpp:84-100`：默认未设 = `min(8, 硬件线程)` **并行**（注意 84 行旧注释写「0/1/未设→串行」与 89-100 行代码矛盾，以实现为准）；front/lower 严格按 `p.order` 串行语义、只并行 finish/自包含模块（`build_parallel.cpp:61-127`）；mode1/2 声称产物逐字节同串行；mode3（`PYADAMAS_JOBS_EMIT=3`）是**显式 opt-in**，会改 needs_dict 合并 → 产物可不同，模式位进缓存指纹（`build_mode.h`、`program_opts.cpp:84-100`） | **不影响**：实测 JOBS=1 vs JOBS=8 二进制逐字节相同（§3 E7）；mode3 与默认在 `tests/modules/basic` 上产物相同（E8）。harness 不设置 `PYADAMAS_JOBS*`，用默认（并行）即可。 |
| D3 | 模块缓存键 / 工具链指纹 | `build_cache.cpp:178-374`：`toolchain_id()` = exe build-id + rt.o 摘要 + 模块格式/ABI + **224 条注册开关**（`tools/config_registry.def` 的 `^PYADAMAS_` 行）中影响 codegen 的部分；`progcache.cpp:118-136` 键 = 各 .o 内容摘要 + extra；缓存根路径**不嵌入产物**（实测 `strings prog.bin \| grep -c <cachedir>` = 0） | **不影响产物**（键只影响命中/重编）；曾有「缺项 = 静默错值」历史（R28/R32 已修）。缓存目录也不进 asm。 |

### E. asm 结构 / 地址泄漏

| # | 来源 | 位置/证据 | 判定 |
|---|---|---|---|
| E1 | asm 标签 / 段 / 字符串池顺序 | 标签号 = 每函数归零计数器（`backend/emitter.h:18-34`）；发射按 `MachFunc` MItem **插入序**（`backend/comment.cpp:1-25`）；段顺序由 `codegen.cpp:570-604` 固定；字符串池 `.LstrN` 按插入序 | **不影响**：全部由 IR/遍历顺序决定（无哈希/无地址）；实测同二进制重复发射一致（E1 30/30 + 冷缓存 10/10）。 |
| E2 | 指针/地址打印 | `src/` 中 `%p` 仅 `typecheck/dict_audit.h:69`（DICTAUDIT 审计格式，头注释「默认关」）；`reinterpret_cast<...void*>` 无；asm 无地址字面量 | **不影响**：地址只可能进**诊断**，不进产物。GC 的堆地址/时序只影响运行期墙钟，不进 asm。 |
| E3 | 模块接口字节（多模块） | 接口 `mod.pya` / `interface_hash` 由类字段/方法**vector 序**编码；`ir/deps_json.cpp:59,98` 对依赖排序 | **不参与 stage2 主链**：L5 的编译器源是单文件 amalgamation（无 import）→ 无模块接口。多模块差分语料（harness `--corpus`）目前只比 asm，接口层留待 R41 另审（§6）。 |

### F. 环境变量 / selfhost 侧数据面

| # | 来源 | 位置/证据 | 判定 |
|---|---|---|---|
| F1 | 继承的 `PYADAMAS_*` 开关 | 224 条注册开关；实测 `PYADAMAS_NO_RA=1` 即让同一用例 asm 差 28 行（§3 E9）；`PYADAMAS_CC_FLAGS` 进链接输入 | **影响**：harness 启动时**清空全部继承 `PYADAMAS_*`**（记录进 JSON `env_unset`），每个 stage 只用命令前缀显式设缓存根。 |
| F2 | selfhost(pa) 侧数据面 | 全量 grep：无 `.items()` 迭代、无 `set()`/`sorted()` 调用、无 `os.*`/`glob`、无 `random`、无 `id()/hash()`、不读自身 `__file__`/`argv[0]`（3 处 `__file__` 都是「给被编译程序发 __file__ 全局」）；`sys.argv` 只做 CLI；`time.perf_counter` 只进 `--stats`；str hash 走 runtime FNV（无种子）；唯一哈希序契约是 C3 的 `UMap` 复刻 | **不影响**：这就是 stage2 主判据（P1 vs P2）可以期待逐字节的根据。pa 侧全部容器是 list/vec + 显式排序，顺序由源码语义决定。 |

## 3. 实测证据（2026-12-11；48 核 Linux x86-64；stage0 `pyadamas 0.952` sha256 `7c9d3cc4…`；
cc `gcc 15.2.0-16ubuntu1`、`as 2.46`）

> 计量口径：`asm`/`build` 都用 stage0 直接跑；「两次」= 两个独立进程（ASLR 生效），缓存根按需隔离。
> 命令模板见 §7；下表全部为本轮实跑，非引用。

| # | 实验 | 结果 | 结论 |
|---|---|---|---|
| E1 | 30 个 `tests/run` 文件：同二进制、同缓存根、两次进程 asm 对比 | **30/30 逐字节相同**（0 diff） | 无跨进程不确定性（指针序/时间/随机/地址） |
| E2 | 同一文件绝对路径 vs 相对路径（不同 cwd）编译 | asm **逐字节相同** | 路径规范化生效（A3） |
| E3 | 同内容复制到两个路径编译 | asm **10 行不同**：2×`.quad hash`（4 行）+ `.ascii`/`.Ldbfile`/`.file` 路径（6 行） | 路径是产物真实输入（A1/A2）；其余 550 行相同 |
| E4 | 同内容 a/b 两路径 `build` 后运行打印 `__file__` | 默认：各自打印自己的路径（正确）；`PYADAMAS_INC_PATH=0`：b 打印 a 的路径（旧 bug 复现） | 路径进缓存键默认开；回退开关会重开静默错值（A4） |
| E5 | `cc -O0 x.s rt.o` 同一 .s 两次 | 二进制 890896B 相同大小、**6 字节不同**（offset 863434：`.symtab` 里临时对象名 `ccPdFNPs.o` vs `cchtbEnJ.o`） | cc 直编 .s 不可作二进制判据（B4）；as+cc 固定路径后相同（E6） |
| E6 | `build` 两次（冷缓存、同路径） | 二进制 sha **相同**（3a371567…） | stage0->stage1 可复现（R31 的 deterministic=1 复验） |
| E7 | `tests/modules/basic`：`PYADAMAS_JOBS=1` vs `=8`（冷缓存、同缓存根） | 二进制 sha **相同**；运行输出相同（3/7） | 并行构建不改产物（D2） |
| E8 | 同上：`PYADAMAS_JOBS_EMIT=3` vs 默认（JOBS=8） | 二进制 sha **相同**；运行输出相同 | mode3 在该 fixture 上未改产物；仍是 opt-in + 指纹隔离 |
| E9 | `PYADAMAS_NO_RA=1` vs 默认（同一用例） | asm **28 行不同** | 继承开关会改产物（F1）→ harness 必须清空环境 |
| E10 | 10 个文件冷缓存（每次清空缓存根）两次 asm | **10/10 相同** | 缓存冷/热不影响产物 |
| E11 | 多模块 `tests/modules/basic/main.py`：`asm` 两次（默认 jobs vs `JOBS=8`） | 708 行 asm **逐字节相同** | 多模块 + 并行路径也确定 |
| E12 | R31 harness `bootstrap_fixedpoint.sh --quick`（本轮基线树） | 墙钟 **66.1s**；stage1 build **3584ms** deterministic=1；canonical **IR 316/316、asm 316/316**；stage2 探针 blocked；census **18744 行 / 559 超子集构造 / 1735 超子集注解** | stage1 侧既有结论复验（A/B 类证据的底座） |

**harness 本轮实跑**（同一 stage0）：拼接 18744 行 / 681493 B sha256 `c4e7c288…`；stage1 构建 3729ms、冷重建 3578ms deterministic=1、5643664 B sha256 `b6e1b1ac…`；canonical 冒烟用例 625 行 asm、stdout 与 CPython 一致；[4/8] 三 mode 探针：canonical 1389ms、native 1478ms、auto 2683ms，全部 rc=2/0 字节，首错见 §0；**exit 3**；`--selftest` 5/5。

## 4. harness：`tools/bootstrap_fixedpoint2.sh`

### 4.1 与 `tools/bootstrap_fixedpoint.sh`（R31）的分工

| | R31 脚本 | 本脚本 |
|---|---|---|
| 回答的问题 | stage0->stage1 是否可信、stage2 为什么还不行 | stage2 可达后「两代是否不动点」、不达标差在哪 |
| 覆盖阶段 | [1] stage1 构建、[2] 功能对拍、[3] canonical 对拍、[4] stage2 探针 + 缺口普查 | [1]~[3] 同左（精简）、[4] readiness、[5] stage2、[6] P2、[7] 对比+定位、[8] 差分语料 |
| 比较对象 | stage1 产物 vs stage0 `asm -O0`（跨实现对拍） | **P1 vs P2**（同实现两代，不依赖 stage0 codegen）+ stage2 vs stage3 二进制 |
| 未就绪时 | exit 0（探针自洽即可） | exit 3（默认）/ 0（`--expect-not-ready`）/ 1（`--require-fixedpoint`） |

### 4.2 步骤（8 步，每步落 `results/*.tsv` + 汇总 JSON）

1. **[0/8] 环境**：清空继承 `PYADAMAS_*`、`LC_ALL=C/TZ=UTC`；记录 stage0/rt.o sha、cc/as 版本、git HEAD、host、被清空变量名。
2. **[1/8] 拼接**：默认按 R39 显式文件列表（parser → asm_parse/analysis/emit → asm 去尾 main → lower_base/expr/stmt → 可选 `--extra-src` → pa_compiler）；**固定路径** `<work>/amalgam/pa_compiler_src.py`；`--amalgam` 可直接吃 L5 全量拼接产物。逐文件 sha 落 `results/amalgam.tsv`。
3. **[2/8] stage1**：stage0 构建 + **清缓存同路径冷重建**，要求二进制逐字节相同（否则直接失败）。
4. **[3/8] stage1 冒烟**：stage1 编译 `tests/selfhost/e2e_cases/rec_fact.py`（默认；可 `--smoke-case`）→ as+cc → 运行，stdout/rc 必须与 CPython 一致。目的：把「stage1 二进制坏了」与「子集缺口」分开。
4b. **[3.5/8] 路径契约探针（R41）**：同路径两次发射必须逐字节相同（硬失败）；同内容复制到另一路径后
   asm 差异必须全部是路径相关行（path_only；否则 WARN 并记 `premise_ok=0`），结果落 `results/path_contract.json`
   与 JSON `path_contract.*`。目的：把「P1/P2 同绝对路径」这条比较前提实测成数据，见 §9。
5. **[4/8] readiness**：stage1 自编译 `<amalgam>`；状态机三态——`accepted`（rc=0 且 asm>0）/ `blocked`（rc=2 且 0 字节）/ `broken`（其它）。blocked → 记录首错、额外探针其它 mode、`readiness.ready=false`，走 exit 3 收尾。
6. **[5/8] stage2**：P1 → `as --64 -o <work>/gen/prog.o` → `cc -O0 … rt.o -lm -lpthread -ldl` → `stage2`；再跑冒烟用例，要求 **stage2 的 asm 与 stage1 逐字节相同**（第二代语义未漂移的强证据；比 fixed point 更早失败）。
7. **[6/8] P2**：stage2 自编译同一 `<amalgam>`（同 mode、同路径）+ 二次发射确定性检查；非 accepted → 直接判失败（此时 stage2 可达但产物不合格，是真 bug，不是就绪缺口）。
8. **[7/8] 对比 + [8/8] 可选语料**：`cmp P1 P2`；不等时由内嵌 python 定位「首个差异行 / section / 函数 / diff 行数 / hunks / path_only」并写 `diff.patch`；再链接 stage3 比较二进制；`--corpus DIR` 时对 `DIR/*.py` 做 stage1 vs stage2 的 asm 对拍（默认 8 例，固定 point 未成立时 SKIP）。

### 4.3 选项 / 退出码

```bash
bash tools/bootstrap_fixedpoint2.sh                       # 默认 canonical；R40 预期 exit 3
bash tools/bootstrap_fixedpoint2.sh --selftest            # 机制自检（不需要 L5），5/5 → exit 0
bash tools/bootstrap_fixedpoint2.sh --expect-not-ready    # 未就绪也 exit 0（R40 CI 用）
bash tools/bootstrap_fixedpoint2.sh --require-fixedpoint  # 未就绪算失败（发布闸门用）
bash tools/bootstrap_fixedpoint2.sh --amalgam <L5-full-src.py>   # L5 落地后直接验收
bash tools/bootstrap_fixedpoint2.sh --mode native|canonical|auto --corpus tests/selfhost/e2e_cases --corpus-limit 8
```

| 退出码 | 含义 |
|---|---|
| 0 | fixed point 已验证：P1==P2 且 stage2==stage3（`--corpus` 时还要求 0 diff） |
| 3 | **未就绪但状态自洽**：stage1 fail-closed 拒绝自编译（无静默产物）——R40 预期 |
| 1 | 失败：状态不自洽 / stage1 构建不可复现 / stage2 冒烟漂移 / P1!=P2 / 二进制不一致 |
| 2 | 环境或参数错误 |

### 4.4 JSON（默认 `$TMPDIR/bootstrap_fixedpoint2.json`）

主要字段：`kind`（stage2-fixedpoint/selftest）、`env`（stage0/rt.o sha、cc/as、host、git、`env_unset`）、`amalgam`（lines/bytes/sha256/ms/逐文件表）、`s1_build`、`s1_smoke`、`s1_selfapply`、`readiness{ready,blocker}`、`s2_build`、`s2_smoke`、`s2_selfapply`、`s3_build`、`fixedpoint{p1_p2_equal,binaries_equal,first_diff_line,diff_lines,hunks,path_only}`、`path_contract`（R41：同路径/异路径探针、内嵌源路径相等性、跨运行 work 约束，字段见 §9.4）、`corpus`、`verdict{result,fixed_point,binaries_equal,corpus_diff}`、`exit_code`、`tables{probes,fixedpoint,corpus}`。

### 4.5 `--selftest` 的 7 项（R40 为 5 项；R41 增加 T6/T7 后 7/7，worktree 实测）

| id | 验证什么 |
|---|---|
| T1 | 同二进制两次发射 asm 逐字节相同（ASLR 跨进程） |
| T2 | 固定路径 as+cc 两次链接二进制相同（B4 的回归锚点） |
| T3 | 差异定位器：注入第 30 行差异 → 必须报 `first_diff_line=30、diff_lines=1、hunks=1` |
| T4 | 状态机三态：accepted / blocked / broken（含 rc=0 空文件、rc=1 有产物） |
| T5 | 定点比较成功路径：相同副本判 equal、注入差异判 differ |
| T6 | **R41 路径契约前提**：同内容放到另一路径 → asm 必须有差异且 `path_only=true`（异长路径覆盖 `.quad pub/bytes` 归一化） |
| T7 | **R41 分类器安全**：异路径差异 + 注入 1 处非路径差异 → `path_only` 必须 false、`non_path_diff_lines>=1`（不掩盖真差异） |

## 5. 到 stage2 还差什么（就绪条件）

| # | 条件 | 现状（R40 基线） |
|---|---|---|
| R1 | stage0 输出可复现（stage1 冷重建逐字节） | ✅ 实测 deterministic=1 |
| R2 | stage1 二进制可用（冒烟用例与 CPython 一致） | ✅ 本轮 625 行 asm、stdout/rc 一致 |
| R3 | **L4_typecheck 被 pa 编译器接受** | ❌ 唯一缺口 `str.split`（`typecheck.py` 7 处，R39 结论）；其余 20/21 构造 accepted |
| R4 | **L5：整个 21k 行编译器（加 lower/asm 段）可被自编译** | ❌ 未开始；本轮 harness 实测 3/3 mode fail-closed |
| R5 | stage1 自编译产出的 P1 确定（两次发射相同） | ⏳ 不可测（R3/R4 未过） |
| R6 | stage2 可链接、可运行、产物 P2 确定 | ⏳ 不可测 |
| R7 | P1==P2（主判据） | ⏳ 不可测 |
| R8 | stage2==stage3 二进制（次判据） | ⏳ 不可测 |
| R9 | 差分语料 stage1 vs stage2 全等（可选） | ⏳ 不可测 |

缺口量化（R31 census 口径复跑，R39 树）：拼接 18744 行 / 559 处超子集**构造**（Slice 440、Raise 47、Tuple 36、ClassDef 24、Import 4、Dict 4）、1735/5476 处超子集**注解**（`Node` 374、`list[str]` 317、`list[Node]` 189…）。这一组数字只用于「R4 需要补什么」，不参与判定；R40 本轮没有改编译器，数字与 R39 一致。

## 6. 风险 / 负结论 / 未验证

1. **路径是产物输入（最大实践风险）**：fixed point 必须「两代编译同一绝对路径的同一文件」。CI/基准若把 work 目录换掉再比 asm，会得到 10+ 行假差异（E3）。harness 已固定 `<work>/amalgam/pa_compiler_src.py`；lead 若移动 work 目录，只影响与历史运行的可比性，不影响单次内部自洽。**R41 已把这条升级成 harness 契约**（[3.5/8] 路径探针 + amalgam sha guard + [7/8] 内嵌源路径相等检查 + selftest T6/T7，见 §9）。
2. **`cc` 直编 `.s` 不能作二进制判据**：随机临时对象名进 `.symtab`（E5）。任何「比二进制」的脚本都应先 `as -o` 固定路径；harness 已内置（B4）。
3. **libstdc++ 迭代序契约**：stage1 产物 vs stage0 `asm -O0` 的逐字节对拍依赖 `std::hash<std::string>`（murmur64A）+ 桶增长/迭代语义，selfhost 用 `UMap` 显式复刻（C3）。换 GCC/libstdc++ 版本可能破 canonical 对拍（不影响 P1 vs P2 主判据）。对策：canonical 对拍与构建绑定同工具链；跨工具链改走归一化口径（本轮未实现）。
4. **`PYADAMAS_INC_PATH=0` / 环境回退开关**：默认开是对的（R32 修复），但回退开关会重开静默错值（E4）。harness **清空**继承 `PYADAMAS_*`（F1），并且不使用任何回退开关。
5. **并行构建默认开**：未设 `PYADAMAS_JOBS` 时是 `min(8, hw)` 并行（`build_parallel.cpp:89-100`；同处 84 行注释「未设→串行」已过时，建议 lead 顺手修注释）。产物实测确定（E7/E8/E11），但若 R41 新增调度模式，需同时给「产物无关」证据与缓存指纹位。
6. **诊断顺序未纳入主判据**：§6 的「差分：判定与 stage0 完全一致（含错误消息）」目前不在本 harness：C2 的多错误顺序（`classdef kinds`、`native_sigs want` 迭代）可能随 libstdc++ 变；R4 之后要单独设计诊断对拍（含 stderr 顺序）才能收 §6 第 2 条。
7. **模块接口/多模块未审入 fixed point**：L5 amalgam 是单文件，无 import；`mod.pya`/`interface_hash`（E3 组）与多模块差分语料本轮未覆盖，R41 若走「多文件编译器源码」需重审。
8. **未验证**：其它 stage0 版本/机器；`--mode native|auto` 的完整 fixed-point 路径（当前都 blocked）；链接确定性只在 `as 2.46 + gcc 15.2.0 + -O0` 下验证；`--corpus` 路径未实跑（fixed point 未成立）。
9. **负结论（不做的方向）**：不把「stage1 产物 vs stage0 asm」当作 stage2 fixed point 判据——那是 R31 的 stage1 交叉校验；stage2 的可信判据只能是 P1 vs P2（外加行为语料），否则 stage0 的 C++ 实现细节会永久耦合进验收。

## 7. 复现

```bash
# 1) harness 机制自检（不需要 L5；当前应 5/5）
bash tools/bootstrap_fixedpoint2.sh --selftest --json /tmp/fx2-selftest.json

# 2) 当前 readiness（R40 预期 exit 3；--keep 保留 work 目录）
bash tools/bootstrap_fixedpoint2.sh --keep --work /tmp/fx2run --json /tmp/fx2run.json

# 3) L5 落地后验收（全量拼接产物经 --amalgam 注入；或去掉 --amalgam 用默认 R39 列表）
bash tools/bootstrap_fixedpoint2.sh --require-fixedpoint --amalgam /tmp/pa_compiler_full_src.py \
     --json /tmp/fx2-full.json

# 4) 机器可读结论
python3 -c \"import json;d=json.load(open('/tmp/fx2run.json'));print(d['verdict'],d['readiness'])\"

# 5) 本轮确定性实验的独立复现（口径见 §3）
STAGE0=/src/luo-proj/pyadamas/build/lead/pyadamas
\$STAGE0 asm -O2 tests/selfhost/asm_cases/while_sum.py > /tmp/a1.s
\$STAGE0 asm -O2 tests/selfhost/asm_cases/while_sum.py > /tmp/a2.s
cmp /tmp/a1.s /tmp/a2.s && echo asm-deterministic
```

## 8. 本轮改动 / 闸门

- 新增：`tools/bootstrap_fixedpoint2.sh`（骨架 + selftest + readiness + fixed-point 对比/定位）、本文件。
- 零 `src/`、`runtime/`、`selfhost/` 改动 → 按 AGENTS §2/§4 不跑 suite/difftest/ASan；`--selftest` 与真实链已覆盖脚本逻辑。
- 与 R31 脚本的回退关系：R31 脚本继续作为 stage0->stage1 + 缺口普查入口；本脚本只做 stage2 验收，二者不互相替代。
- 已知限制：真实 fixed-point 分支（[5]~[8]）当前不可达，仅有 `--selftest` T5 覆盖「比较成功路径」的逻辑；`diff 定位` 已用注入差异验证（T3）。



## 9. R41 追加：源路径入产物 —— 契约定案与 harness enforcement（2026-12-11）

> 分支 `p411-stage2path`，基线 `366a58c1`（R40 合并后）。本轮只改 `tools/bootstrap_fixedpoint2.sh`
> 与本文档，**零 `src/` / `runtime/` / `selfhost/` 改动**（不需要 suite/difftest/ASan，见 §9.6）。
> 问题：P1==P2 逐字节比较的前置条件怎么钉死？方案 a（产物内归一化源路径）判负；
> 方案 b（同一绝对路径契约 + harness 强制/探针）采纳并实现。

### 9.0 结论（先看这个）

| 问题 | 结论 |
|---|---|
| 源路径在产物里出现在哪 | **3 个字面量位置 + 2 个派生 hash**：`.Lstr` 串块的 `.ascii`（= `__file__` 值）、`.Ldbfile: .asciz`、`.file 1`，外加路径串的 2 个编译期 FNV hash `.quad`。无第 4 处（接口/缓存路径不进产物，§9.1）。 |
| 同内容不同路径差多少 | **5 个行位置**（路径等长；diff 输出 10 行）/ **7 个位置**（路径长度不同，多 `.quad` pub/bytes 2 行）；L5 全量 asm 1,445,582 行里也是这个数（§9.2）。 |
| 同一文件不同写法的路径 | **不影响**：相对路径、`..`、软链、不同 cwd 都被 `weakly_canonical` 归一，asm 逐字节相同（§9.2 E2~E5）。 |
| 方案 a（归一化源路径） | **判负**：`__file__` 是用户可见语义（`tests/modules/stat_xmod` 直接 `os.stat(__file__)`；异常 traceback 会与 CPython 对拍输出），相对路径归一化还会引入 cwd 依赖；另有 R32「路径进缓存键」P0 修复与 canonical 318/318 逐字节基线会被全量改写。见 §9.3。 |
| 方案 b（同一绝对路径契约） | **采纳**：P1/P2 都由 harness 用同一个 `$SRC` 编译（构造保证）；本轮把它从「注释约定」升级成**可测/可诊断的 harness 契约**（§9.4）。跨运行比较归档 P1 必须固定同一绝对 `--work`（默认 mktemp 每跑不同，P1 只在本运行内有意义）。 |
| 验证 | `--selftest` **7/7**；当前基线树真实链 `--expect-not-ready` → exit 0，readiness blocked（`class decorator`），path_contract 探针 `same_path_emit_equal=1`、`alt_diff=7 lines / path_only=1 / non_path=0`、`smoke_path_literals=3`、`premise_ok=1`（§9.5）。 |

| R41 附带发现 | stage0 的 `.pysig` 查找依赖 cwd（R38b 回归，§9.6 第 7 条）：从仓库外 cwd 调 stage0 会 fail-closed；harness 已用 `stage0_run` 固定 `cd $ROOT` 隔离，根因建议下轮修 `src/`。 |
### 9.1 审计：路径进产物的全部位置（`src/` 事实核对）

| # | 位置 | 证据 | 产物表现 |
|---|---|---|---|
| P1 | `__file__` 全局 | `src/lower/lower.cpp:478-482`：`store_global(file_gi, const_str(mod_.source_path))`；源路径 = canonical（`driver/modules.cpp:36-40`） | `.LstrN:` 串块：`.quad pub`（码点数）/`.quad bytes`/`.quad 0x<hash>`/`.quad .LstrN_c`/`.quad 0x<hash>` + `.LstrN_c: .ascii "<abs path>"`；**即使用户不读 `__file__` 也发射**（保留给导入方/反射） |
| P2 | 调试/traceback 表 | `src/backend/codegen.cpp:125`（`dbg_on_ = !source_path.empty()`，文件输入恒真）、`581`（`.Ldbfile`）、`604`（`.file 1`）、`795`（`.Ldbgtab` 引用 `.Ldbfile`）；`ops.cpp:44` 发 `.loc`（只带行号） | 每模块各 1 行 `.Ldbfile` + 1 行 `.file 1`；traceback 从 `.Ldbfile` 取文件名 |
| P3 | 路径串的编译期 hash（派生量） | `src/backend/codegen.cpp:179-198` `str_literal_hash`；算法 = FNV-1a 64（offset 1469598103934665603、prime 1099511628211）+ `mix64`（`runtime/rt_internal.h:1763-1777`、`runtime/rt_dict.c:13-21`），0 映射为 1 | 同一路径串的 **2 个 `.quad 0x…`**（+16 pub 处与 +32 chash 处）。本轮用 Python 复算验证：`0x7e291a0ada2bd5b1` == 该路径在 asm 中的值 ⇒ hash 只依赖路径字节，无时间/随机/机器因子 |
| 不入产物 | 模块接口 / 缓存目录 / `.Lfnname` / `.loc` | `src/ir/module.h:26`（接口不再编码绝对 source_path）；R40 D3（缓存根不进产物）；`.Lfnname` 是函数显示名；`.loc` 只有行号 | — |
| 缓存键（非产物） | 模块缓存目录键含 canonical 路径 | `src/driver/build_cache.cpp:405-464`（R32 P0：`-p` + FNV(u.path)，默认开，`PYADAMAS_INC_PATH=0` 回退） | 只影响命中分桶，不改变产物字节；**回退开关会重开 R32 静默错值**（R40 E4），harness 继续不设它 |

结论：路径是产物真实输入，且只有 P1/P2/P3 三类，值完全由「源文件 canonical 路径」决定。
因此 fixed-point 可比性条件可精确写成：**两代编译的输入源路径（canonical）逐字节相同，且内容相同**。

### 9.2 量化（2026-12-11 实跑；stage0 `pyadamas 0.952` sha256 `29db3413…`，48 核 Linux x86-64，`asm -O2`，独立 cache 根）

| # | 实验 | 结果 |
|---|---|---|
| E1 | 同路径、两次独立进程 | asm 逐字节相同；L5 全量 26,784 行源码 → 1,445,582 行 asm，两次 sha256 均 `cfa55ef7…` |
| E2 | 相对路径（不同 cwd）vs 绝对路径，同一文件 | 逐字节相同（`weakly_canonical` 归一） |
| E3 | 软链路径 vs 真实路径 | 逐字节相同（软链被解析） |
| E4 | 含 `..` 的路径 | 逐字节相同 |
| E5 | 同一绝对路径、不同 cwd 各自编译 | 逐字节相同 |
| E6 | 同内容复制到两个**等长**绝对路径 | **5 个行位置**不同（diff 输出 10 行）：2×`.quad hash` + `.ascii` + `.Ldbfile` + `.file`；小例 723 行 asm 中 718 行相同；L5 1,445,582 行中 1,445,577 行相同 |
| E7 | 同内容复制到两个**不等长**绝对路径 | **7 个位置**不同（diff 输出 14 行）：E6 的 5 处 + `.quad pub`/`.quad bytes`（字符串长度变化） |
| E8 | 硬链接（同 inode、不同路径） | 同样按「路径」区分（7 个位置）：产物跟**路径字符串**走，不跟文件身份走 |
| E9 | 跨运行（默认 `mktemp` work 目录，路径每次不同） | P1 的 sha 天然不可比（E6/E7 的 5~7 个位置差异）；要归档对比必须固定同一绝对 `--work`。实跑例证：同一基线、同一命令，work=`/tmp/fx2-real1` vs `/tmp/fx2-real2` 的 stage1 二进制 sha256 从 `fe7f2715…` 变为 `f94059cf…`（各自运行内冷重建 deterministic=1）——路径进产物，跨 work 不可比 |

> 口径：harness JSON 的 `diff_lines` 是**行位置数**；`diff -u` 两侧合计是 2 倍（E6=10 行输出 ⇔ JSON 5）。
> L5 = `tools/selfhost_splice.py gen` 生成的 `L5_full.py`（26,784 行；与 R40 stage1-full 预研同源）。

### 9.3 方案取舍

**a) 产物内归一化源路径（basename / 相对路径 / `--src-name` 覆盖）——判负**

1. `__file__` 是用户可见语义，归一化即改语言行为：`tests/modules/stat_xmod/main.py` 直接 `dmod.st(__file__)`
   （对源文件 stat）——basename 在 cwd 非源目录时直接错；`tests/run/350_traceback_exc_info.py` 一类异常/
   traceback 对拍会把路径打进输出；`tests/modcache_path.sh`（R32 P0 回归）断言每个入口 `__file__` == 自己的
   绝对路径、且同内容不同路径产物字节不同。
2. **相对路径归一化引入 cwd 依赖**：同一源码在不同 cwd 编译会得到不同 asm，反而破坏本轮的「E5 同路径不同 cwd 相同」。
   没有非任意的相对基准（cwd / 仓库根 / work 目录都依赖调用方式）。
3. **basename 有二义性**：多模块项目不同目录同名文件（`a/p.py` vs `b/p.py`）的 `__file__` 会撞值；调试表/
   traceback 也失去区分度。
4. **要动一条已钉死的链**：R32 起「路径进模块缓存键」是 P0 正确性修复；归一化后缓存键与产物语义要重新论证，
   且 canonical 逐字节口径（stage1 产物 vs stage0 `asm -O0`，R39/R40 318/318）会被全量改写 → 新开关默认关就
   无收益、默认开就要 registry/缓存键/full 闸门 + 回退开关（R41 时间盒内不值得）。
5. **收益为零**：P1==P2 只在同一次运行、同一个 `$SRC` 上比较；「两代同路径」是 harness 一行代码就能保证的事
   （R40 已如此），归一化不增加任何 fixed-point 可信度。

**b) 同一绝对路径契约 + harness 强制（采纳）**

- 判据（与 R40 一致，R41 只是钉死）：`P1 = stage1($SRC)`、`P2 = stage2($SRC)`，两代用**同一个 canonical 路径、
  同一份内容、同一 mode**，比较逐字节。跨运行比较需要同一个绝对 `--work`（默认 mktemp 不满足，这是**有意**的：
  路径是输入，不同路径产物本就不同，不是 bug）。
- R41 把契约写进 harness（§9.4）：构造保证（两代同一变量）+ 同路径双发硬失败 + amalgam sha guard +
  [7/8] 内嵌 `.file 1` 路径相等硬失败 + [3.5/8] 路径敏感度探针（JSON 证据）+ selftest T6/T7。
- 为什么探针失败只 WARN 不 fail：探针验证的是「当前工具链把路径当输入」这个**前提**；若未来编译器归一化路径，
  固定点会更容易（不再依赖路径），不该因此判失败——记 `premise_ok=0` 作为「契约前提已变，需更新文档」的信号。

### 9.4 实现（`tools/bootstrap_fixedpoint2.sh`，R41 增量）

1. **[3.5/8] 路径契约探针**（新增；真实运行都跑，约 0.1~0.2s）：a) 用 stage1 对冒烟用例同路径发射两次，必须逐字节
   相同（否则 failrun）；b) 把同一内容复制到 `<work>/pathprobe/<name>`（异路径），发射后与 a 比：期望 diff>0 且
   `path_only=true / non_path=0`；结果落 `results/path_contract.json` 与 JSON `path_contract.*`。
2. **构造保证 + 运行时 guard**：两代都编译 `$SRC`；[1/8] 记录 `AMALG_SHA`，[4/8]/[6/8] 前后 `amalgam_guard` 校验
   `$SRC` 内容 sha 未变（变了 = P1/P2 不同内容，直接失败）；记 `path_contract.src_path/src_realpath/src_sha256`。
3. **[7/8] 内嵌源路径相等检查**：从 P1/P2 各取 `.file 1 "<path>"`，两者必须逐字节相等（不同 = 契约破坏，失败），
   并记 `p1/p2_embedded_src`、`embedded_src_equal`、`embedded_src_matches_input`。
4. **`locate_diff` 重写 path_only 分类器**（R40 的 ±4 行启发式会漏 `.Lstr` 块的 hash/长度 `.quad` 行）：改为字符串池
   感知归一化——把路径串块的 `.quad pub/bytes/hash` 与 `.ascii`、`.Ldbfile`、`.file 1` 替换成占位符后重比；归一化后
   全等才 `path_only=true`；非路径 `.ascii/.quad` 不动。新增 `non_path_diff_lines`/`first_nonpath_diff_line`/`path_marks_a|b`。
5. **selftest 扩到 7 项**：T6 = 同内容异路径必须差且 path_only（覆盖异长路径 pub/bytes 归一化）；T7 = 异路径差异 +
   注入一处真差异 → path_only 必须 false（分类器不得掩盖真差异）。
6. **`--work` 规范化 + 文档化**：相对 `--work` 转绝对；JSON 记 `cross_run_requires_fixed_work`（默认 mktemp=1；
   显式 `--work`=0）。
7. 头部注释/用法/退出码说明同步（`--selftest` 7 项、`--work` 跨运行约束、§9 引用）。
8. **stage0 cwd 隔离（R41 附带发现）**：stage0 的 `.pysig` 查找是 cwd 相对的（§9.6 第 7 条），harness 的所有
   stage0 调用改走 `stage0_run()`（固定 `cd $ROOT`）；相对 `--stage0` 启动时转绝对。这样同一输入在任意
   cwd 下调用 harness 都得到同一产物。

JSON 新增 `path_contract` 对象：`mode/src_path/src_realpath/src_sha256/cross_run_requires_fixed_work/
same_path_emit_equal/alt_path/alt_diff_lines/alt_path_only/alt_non_path_lines/alt_path_blocks/smoke_path_literals/
premise_ok/p1_path_literals/p2_path_literals/p1_embedded_src/p2_embedded_src/embedded_src_equal/
embedded_src_matches_input/ms`。

### 9.5 验证（本轮实跑）

| # | 命令 / 场景 | 结果 |
|---|---|---|
| V1 | `bash tools/bootstrap_fixedpoint2.sh --selftest --json /tmp/fx2-st2.json` | **7/7 pass**，exit 0；T6 `same content @2 paths: diff=7 positions, path_only=true`；T7 `path_diff + 1 real diff: path_only=false non_path=1` |
| V2 | `bash tools/bootstrap_fixedpoint2.sh --keep --work /tmp/fx2-real2 --json /tmp/fx2-real2.json --expect-not-ready` | exit 0（R40 预期：readiness blocked `class decorator`）；[3.5/8] `same-path emit equal=1 ; alt-path diff=7 lines path_only=1 non_path=0 ; smoke path literals=3`；JSON `path_contract.premise_ok=1`、`cross_run_requires_fixed_work=0`（显式 `--work`；默认 mktemp 时为 1）、`alt_path_only=1`、`alt_non_path_lines=0` |
| V3 | 分类器在 L5 全量 asm 上的回归（harness 内同一实现） | E6/E7 判 `path_only=true / non_path=0`；注入 1 行真差异后 `path_only=false / non_path=1`（1.4M 行规模） |
| V4 | `cd /tmp && bash /src/luo-proj/.wt/p411-stage2path/tools/bootstrap_fixedpoint2.sh --keep --work fx2-rel --json /tmp/fx2-rel.json --expect-not-ready` | exit 0（修复前同一命令在 [2/8] 因 cwd 无 `stdlib/sigs` 失败）；`work_dir=/tmp/fx2-rel`（相对 `--work` 已规范成绝对）、`path_contract.premise_ok=1`、`alt_diff_lines=7 / path_only=1` |

### 9.6 风险 / 负结论 / 未验证

1. **跨运行不可比是有意行为**：默认 `mktemp` work 每次路径不同 → P1 sha 只在本运行内可比；跨运行复现必须显式固定
   同一绝对 `--work`（harness 已记录该标志）。别把「两次运行 P1 不同」误判为不确定性。
2. `path_only` 是**诊断启发式**：只识别「以 `/` 开头、含目录、扩展名 `.py/.pyi/.pysig`」的绝对路径字面量（本仓库
   源文件形态）。fixed-point 判定不依赖它（同路径构造保证 + [7/8] 内嵌路径硬检查），它只用于差异归因；若形态变化
   导致漏判，只是归因变保守，不会伪造 equal。
3. **契约前提可能变化**：若未来工具链归一化路径，selftest T6 会失败（同内容异路径不再差）——这是「契约前提变了」的
   信号，应更新本文档并相应放宽（那时 fixed point 将不依赖路径，是改进）。不要为让 T6 过而改坏语义。
4. 未验证：多模块 `--corpus` 的 path_only 归因（L5 是单文件 amalgam，无 import；多模块时每个模块 asm 各含自己的
   路径，但同路径比较逻辑相同）；其它 stage0 版本/机器；`--mode native|auto` 的完整 fixed-point（仍 blocked）。
5. 本轮**不跑** suite/difftest/ASan/full 闸门：改动面 = `tools/` + `docs/`（AGENTS §2 只到 T0；且 lead 规则
   「不构建 C++ 编译器」）。harness 自身用 `--selftest` 7/7 + 真实 blocked 链验证（§9.5）。
6. 负结论：**不做**「产物内路径归一化 / `--src-name` 覆盖」方向（§9.3 a）；不把 `PYADAMAS_INC_PATH=0` 回退用于任何
   验收路径（R32 静默错值）。
7. **R41 附带发现（R38b 回归）：stage0 的 `.pysig` 查找依赖 cwd**。`src/cimport/native_sigs_parse.cpp:35-36`
   仍保留 `#ifndef PYADAMAS_STDLIB_DIR -> #define "stdlib"` 的相对回退，而 R38b 已把该宏从
   `target_compile_definitions` 收进生成 TU（`CMakeLists.txt:540-556,646-661`），于是 `sigs_dir()`（同文件
   74-87）实际解析成 `<cwd>/stdlib/sigs`。实测：从 /tmp 调 `pyadamas build` 编译
   `import time; t: float = time.perf_counter()` 直接报 `module 'time' has no attribute 'perf_counter'`；
   在 `/tmp/stdlib/sigs/time.pysig` 放一份签名后同一命令成功 ⇒ 查找跟 cwd 走。影响：从任意 cwd 调用 stage0
   会 fail-closed（不是静默错值，但 fixed-point 验收/CI 会莫名失败）；若 cwd 恰有旧 `stdlib/sigs` 则可能
   **静默改变类型检查/产物**。本轮不改 `src/`（需 T1 difftest + full 闸门）：harness 用 `stage0_run()` 固定
   `cd $ROOT` 隔离；**建议 lead 下轮把该 TU 改用 `pyadamas::stdlib_dir()`（build_config 访问器）**，
   并同样给 `tools/bootstrap_fixedpoint.sh`（R31 脚本）加 cwd 隔离。

   **R42 追加：已修**。[96-r42-stdlibpath.md](96-r42-stdlibpath.md)：`sigs_dir()` 改调 `pyadamas::stdlib_dir()`
   （env → 编译期路径 → 发布布局，与模块表同源），从任意 cwd 编译一致、12 基准 asm 逐字节不变；
   harness 的 cwd 隔离不再必要（本轮未改 harness）。

### 9.7 复现

```bash
# 1) harness 机制自检（7/7，无需 L5）
bash tools/bootstrap_fixedpoint2.sh --selftest --json /tmp/fx2-selftest.json

# 2) 路径契约证据（当前基线树：readiness blocked，但 [3.5/8] 照跑）
bash tools/bootstrap_fixedpoint2.sh --keep --work /tmp/fx2 --json /tmp/fx2.json --expect-not-ready
python3 -c "import json;d=json.load(open('/tmp/fx2.json'));print(d['path_contract']);print(d['readiness'])"

# 3) 手工量化：同内容两路径的 asm 差异（stage0 直接跑；口径见 §9.2）
STAGE0=/src/luo-proj/pyadamas/build/lead/pyadamas
$STAGE0 asm -O2 /tmp/a0/p.py > /tmp/a0.s
$STAGE0 asm -O2 /tmp/a1/p.py > /tmp/a1.s   # 同内容、另一路径
diff -u /tmp/a0.s /tmp/a1.s | grep -c '^[<>]'   # 等长路径 10；不等长 14
```


> 4) 从仓库外 cwd 运行应得到同一结论（R41 已把 stage0 调用固定到 `$ROOT`）：
>    `cd /tmp && bash /abs/path/to/tools/bootstrap_fixedpoint2.sh --selftest` → 7/7 pass。