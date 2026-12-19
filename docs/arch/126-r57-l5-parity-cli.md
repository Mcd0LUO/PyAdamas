# 126 — R57 T-PROD/T-SPEED：G8 编译器源跨实现 parity 报告、pa -O2 CLI 契约、编译吞吐

> 轨道 T-PROD + T-SPEED（战役 [124](124-selfhost-replace-cpp-plan.md) 的 M3/M4 前哨）。基线 master `93b26608`。
> 工作树 `.wt/p427-prodspeed`。改动面：**只改 tools/ + docs/ + selfhost 的 CLI 契约**（`selfhost/pa_compiler.py`
> 的 `--emit-level` 入口 + `tools/selfhost_splice.py` 的 `stage1full` driver 参数解析）；不改 C++/runtime/语义。
> stage0（`build/lead/pyadamas`）只读使用。全部数字可由 §7 命令复现；结果 JSON 在 `<work>/results/`。

## 0. 结论（先看这个）

1. **G8 工具有了，且差异 100% 归因、零残余**：新增 `tools/selfhost_l5_parity.py`，对「pa_bin canonical(L5)
   vs stage0 ir/asm -O0(L5)」输出 G8.0–G8.6 门状态 + 根因分类。当前（最终 L5，43k 行）：
   IR globals **1478 vs 1476**、字符串池 **3782 vs 3435**、函数 **1601 vs 1597**、asm **3,075,947 vs 2,965,746**
   （**−110,201 行 / −3.6%**）。**parity 不成立（G8 红）**，与 R56 结论一致，但现在每个字节差异都有类别。
2. **4 类根因 + 1 条口径规避**（分类证据见 §3）：
   - **A. stage0 的 lang_gaps 模式未建模（≈95.9% 的 asm 差）**——L5 源里有一行
     `from dataclasses import dataclass`，stage0 据此**全局**开启 lang_gaps：422 次 `pa_method_register`
     （pa 0 次）、1 次 `pa_lang_gaps_enable`、**51,586 行 ptag 运行期标签维护**（`pa_ptag_in/ptag_len`，
     pa 0 行）、205 次 `pa_any_*` 动态分派调用（pa 0）、类型标注中 `unknown` 889 vs 113；
     加上 325 条只被该模式引用的字符串。共 **≈105.7k/110.2k 行**。
   - **B. dataclass `__repr__`/`__eq__` 未合成（≈4.1%）**：`Inst`/`Src` 两个 `@dataclass` 各缺 2 个函数
     （4 个函数 3,638 行 asm）+ 22 条 repr 格式串 + vtable 槽 330→332。
   - **C. native import 全局缺失**：`dataclass`、`dataclasses.dataclass` 2 个 IR globals（import 建模）。
   - **D. 前向类型引用解析顺序差**：`gen_identity_compare` 第三参 pa=`Env` / ref=`unknown`（class 定义在
     函数之后：stage0 单遍解析为 unknown，pa 后解析为具体类）。
   - **口径规避（非根因）**：L5 绝对路径进产物；两侧必须传**同一绝对路径**（相对路径会被 stage0 归一化成
     abspath 而 pa 保留原样 → 假差异）。工具已强制 abspath（G8.0 PASS）。
3. **pa -O2 CLI 契约已落地并 fail-closed**：`--emit-level=o0|o2` 在**两个入口**（高层面 `pa canonical …` 与
   旧式 `pa … --mode=canonical`）都生效；o0 与现状逐字节相同、o2 报 not-ready **rc=3 且不产出**、未知参数
   rc=2。**契约自检 13/13 PASS**（`tools/selfhost_o2_contract_check.py`）。R56 B1 的「静默吞参数」已关闭。
4. **编译吞吐（T-SPEED）**：pa_bin L5 自发射 **52.26 s**，其中 **asm 发射占 75.6%**（parse 6.4% / lower 15.4% /
   emit 75.6% / 启动+IO 2.7%）；同窗口 stage0 `ir -O0` **2.0 s**、`asm -O0` **4.1 s**、`asm -O2` **5.2 s**
   ——**pa 后端发射相位（38.94 s）比 C++ 后端（asm−ir ≈2.1 s）慢 ≈18×**，同「发 asm」总口径慢 ≈12.8×，
   是 pa 编译吞吐的真正瓶颈（不是进程启动，也不是前端）。用户程序 A/B（12 基准 + tests/run 抽样，仅计
   pa 接受的 14 例）：pa 产线（canonical+as+cc）**1.37×** C++ -O2 产线（build -O2 编译+链接）。
   M4 若直接切换生产会退化编译速度。
5. **阻断点更新**：B1（pa -O2 CLI 入口/静默忽略）**已清**；M3 仍被 M2（-O2 管线逐字节）阻断；**M4 新增
   G8 阻断 A–D**，其中 A 是最大项、且是 M2 语料外的「编译器源自身」缺口。pa -O2 若只移植 pass 而不优化
   发射器，编译吞吐会进一步退化（emit 已是 77%）。

## 1. 口径与环境

| 项 | 值 |
|---|---|
| 机器 | 48 逻辑核（`nproc`=48），Linux x86-64；共享机 loadavg 1 分钟窗口 **4.4–8.8**（本轨数据窗口） |
| stage0 | 主仓库 `build/lead/pyadamas`：`pyadamas 0.952`，10,690,968 B（只读使用，未构建） |
| L5 | `python3 tools/selfhost_splice.py gen` 生成的整个自举编译器拼合件（含 `stage1full` driver）：`<work>/amal/L5_full.py`，**43,102 行 / 1,633,638 B**（sha256 `0661977e8a9b82cb…`） |
| 工作目录 | `/tmp/p427prodspeed`（固定绝对路径——源路径进产物，G8 判据依赖它） |
| 工具 | `tools/selfhost_l5_parity.py`（report/speed 两子命令）、`tools/selfhost_o2_contract_check.py` |
| 时钟 | 墙钟含进程启动；同一窗口内做 A/B，绝对值不跨窗口比较 |

**ref 契约**：stage0 `ir -O0`/`asm -O0` 运行时固定 `STAGE0_CONTRACT_ENV`（与 pa canonical 的 -O0 简化
契约同口径，常量读自 `tools/selfhost_splice.py`；`--work` 的 ref cache 隔离）。

## 2. G8 判据（M4 门草案）与门状态

| # | 判据 | 现状 |
|---|---|---|
| G8.0 | 两侧同一绝对路径、同一 L5 内容；发射记录 sha/耗时 | **PASS** |
| G8.1 | IR globals：数量+名字集合+类型逐一相等 | **FAIL**（1478/1476，2 缺失 + 1 类型差） |
| G8.2 | IR 字符串池：多重集相等（顺序由 G8.4 覆盖） | **FAIL**（3782/3435，缺 347） |
| G8.3 | 函数集合（名字归一 `_N` 后缀）+ 签名（参数数/返回类型）相等 | **FAIL**（1601/1597） |
| G8.4 | IR 文本逐字节相同 | **FAIL**（首差行 1：`; globals:`） |
| G8.5 | asm 文本逐字节相同 | **FAIL**（首差 line 2506 / offset 30,046，字符串池数据区） |
| G8.6 | 类表（字段数/类名集合）相等 | **PASS**（56/56；vtable 长度差是 B 的派生） |

M4 放行建议：**G8.0–G8.6 全绿**才可把「自举二进制替换 C++ 生产编译器」；且判据必须记录 L5 sha256
（源变化即重跑）。interim 报告可接受有明确分类的差异，但**不允许「未归类差异」**（本工具 E 桶必须为 0）。

## 3. G8 实测数据与根因分类（最终 L5）

### 3.1 IR 层

| 指标 | ref(stage0 -O0) | pa(canonical) | 差 |
|---|---|---|---|
| globals（header 计数一致） | 1478 | 1476 | −2：`dataclass`、`dataclasses.dataclass`（C） |
| 其中之一类型差 | `gen_identity_compare: …Env…` | `…unknown…` | 1 处（D） |
| string 池 | 3782 | 3435 | −347（A 325 + B 22） |
| 函数 | 1601 | 1597 | −4：`Inst___repr__/___eq__`、`Src___repr__/___eq__`（B） |
| 类 | 56 | 56 | 字段全同；vtable 330→332（B 派生） |
| IR 行数 | 436,029 | 432,548 | −3,481 |

### 3.2 asm 层（行数分解闭合）

| 分量 | 行数 | 归属 |
|---|---|---|
| 总差 | **−110,201**（−3.6%；64,728,494 B vs 61,913,939 B，−2.81 MB） | — |
| 其中：prologue（字符串池/类表/数据） | +6,091 | 347 串 × 16 行 = 5,552（A 325×16 + B 22×16）+ 类/vtable/globals 539（B/C） |
| 其中：共有函数体 | +100,468 | A：ptag 51,586 + method_register 844 + lang_gaps_enable 2 + unknown 动态分派残余 48,036 |
| 其中：pa 缺失的 4 个函数 | +3,638 | B（1,645+736+777+480） |
| 首差 | line 2506 / offset 30,046（`.quad 12` vs `.quad 8`，字符串池数据区） | 由 A/B 的池序与内容差引起 |

函数级：1,597 个共有函数**全部**不同大小（规模差直方图 top：+2 行 397 个、+8 行 123 个、+9 行 80 个），
最大 `__pa_main` +4,717（= 方法登记 844 行 + 注册串加载附近代码 + lang_gaps_enable）、`gen_call` +2,747、
`gen_expr` +1,278、`expr_type` +1,233（unknown 分派放大）。

### 3.3 根因分类（工具输出，证据计数）

- **A. lang_gaps 模式（触发点：L5 里的 `from dataclasses import dataclass`）**：stage0 的
  `program_wants_lang_gaps` 使整个模块的 typecheck 放宽（889 vs 113 个 unknown 标注）+ 后端加 ptag
  标签维护 + 类方法名运行期登记 + `pa_lang_gaps_enable`。pa 侧这些全部未建模。
  **注意：canonical 455 语料含 0 个 dataclass ⇒ 现有闸门完全覆盖不到该模式**（R56 已发现的语料盲区，
  本轮给出精确构成）。修复点：pa typecheck 的 lang_gaps 判定/放宽 + lower 的方法登记/import 全局 +
  backend 的 ptag 发射（等价 C++ `class_lower.cpp`/`typecheck` 的 lang_gaps 门控），属于 M2 量级。
- **B. dataclass `__repr__`/`__eq__` 未合成**：pa 只合成 `__init__`（最小复现：8 行 `@dataclass` 单类，
  ref 有 init/repr/eq 三函数，pa 只有 init）。修复点：pa 的 dataclass 展开补 repr/eq（对齐 stage0
  `typecheck/dataclass.cpp` 的格式串与签名）；同时补 canonical 语料（当前 455 无 dataclass 例）。
- **C. native import 全局**：`from dataclasses import dataclass` 的 2 个绑定全局未建模（`lower_import`）。
- **D. 前向类型引用**：stage0 单遍解析 → 类未定义前出现于注解即 `unknown`；pa 后置解析成具体类
  （最小复现：`def f(e: E)…` 在 `class E` 之前，ref=`func(unknown)` / pa=`func(E)`）。二选一：
  复刻 stage0 的单遍口径（G8 需要），或作为有记录的已接受差异（则 G8.1 需放宽——不建议，M4 判据要逐字节）。
- **E. 未归类**：**0**（工具把字符串按「注册方法名/注册类名/动态分派串/dataclass repr 串/import 名/缺失函数
  体内使用」逐条归因；残余为 0 是分类完备性的自检）。

## 4. pa -O2 CLI 契约（M3 就绪条件）

### 4.1 契约（已实现）

两个调用入口（harness 实际使用面）：

1. 高层面模式：`pa_bin canonical <src> <out> [--emit-level=o0|o2]`（`stage1full` 探针模式，canonical/native/ir 同规则）；
2. 旧式 CLI（fallback）：`pa_bin <src> <out> --mode=canonical [--emit-level=o0|o2]`（bfp2/harness 调用面）。

语义（两入口一致）：

| 输入 | rc | stderr | 产物 |
|---|---|---|---|
| `--emit-level=o0` 或不给 | 0 | 空 | 与现状**逐字节相同**（显式档位恒等） |
| `--emit-level=o2` | **3** | `pa: --emit-level=o2 not ready (M2: pa -O2 pipeline absent; see docs/arch/122 §4 B1)` | **无**（fail-closed，不写半成品） |
| 其他 `--emit-level=<x>` | 2 | `unknown option: …` | 无 |
| 任意未知参数（含旧行为会吞的 `-O2`） | 2 | `unknown option: …` | 无 |

证据：`tools/selfhost_o2_contract_check.py` **13/13 PASS**（基线/o0 恒等/o2 fail-closed/非法档位×4/
未知参数/两入口 + `ir` 探针模式 o0/o2）。

### 4.2 M3 就绪条件（剩余项）

1. **M2 达成**：pa `--emit-level=o2` 在 canonical 455 + 12 基准上 IR/asm 与 stage0 `-O2` 逐字节；
   且 L5 语料通过 G8（§2）——G8 的 A–D 必须先清。
2. **CLI**：本轨已把 o2 入口做成 fail-closed；M2 落地时只需把 rc=3 分支替换为真实 -O2 管线，契约不变。
3. **harness 扩展**（[122](122-selfhost-o2-bootstrap-draft.md) §3.3 设计）：`bootstrap_fixedpoint2.sh --emit-level o2`
   + 缓存键追加 emit_level 与 pa pass 顺序指纹 + `--expect-not-ready` 语义（现在可复用 rc=3）。
4. **注意 `--opt` 仍不在 L5 driver 白名单**：`pa_bin … --opt=all` 现在会 **rc=2 fail-closed**（而不是静默忽略），
   M3 若用 `--opt` 作为管线入口，需 T-OPT 同步把 `--opt` 加入白名单（本轨只规范化了 `--emit-level`）。
5. **M3 不动点判据结构**沿用 bfp2（P1==P2 asm + stage2==stage3 + 行为等价），主/次判据见 122 §3.2。

## 5. 编译吞吐（T-SPEED）

### 5.1 L5 自编译（pa_bin 最终二进制，同窗口）

| 口径 | 墙钟 | 说明 |
|---|---|---|
| pa_bin `canonical` L5 | **52.26 s**（rss 2.29 GB） | 产线候选的发射速度（含写 61.9 MB asm + 16.1 MB IR） |
| 其中 parse | 3.27 s（6.4%） | 词法+语法 |
| 其中 lower（IR 生成） | 7.90 s（15.4%） | |
| 其中 **asm 发射** | **38.94 s（75.6%）** | **瓶颈**：字符串构建/行输出在 pa 源里是解释执行的 |
| 启动+IO（wall − internal） | 1.40 s（2.7%） | |
| stage0 `asm -O0` L5（同窗口） | **4.10 s** | 同「发 asm」口径 |
| stage0 `ir -O0` L5（同窗口） | 2.00 s | 前端+lower（C++）→ C++ 后端 ≈2.10 s |
| stage0 `asm -O2` L5（相邻窗口） | ≈5.2 s | 带 -O2 优化遍 |
| stage0 `build -O2` L5（→ 二进制） | 10.2 s（相邻窗口） | hybrid bootstrap 的实际构建成本（R56 9.5 s 同量级） |

**归因**：pa 与 C++ 的差距不在进程启动（tiny 用例 pa ≈25 ms vs stage0 asm ≈16 ms，差 ~9 ms）也不在
前端（3.27 s vs C++ 前端+lower 2.00 s，约 1.6×），而在 **asm 发射：pa 38.94 s vs C++ 后端 ≈2.10 s，约 18×**；
即使按「同一份 L5 发 asm」总口径也是 52.26 s vs 4.10 s ≈12.8×。这与「pa 源里的 asm 发射段是大量 str
拼接/append，自举后是解释器级别的运行时」一致，也是 T-SPEED 的第一优化目标。

### 5.2 三二进制相位归因（pa_bin / pa_bin_o0 / stage2，最终 L5）

（同 L5、同 `--mode=canonical --stats`、同窗口；三者源相同、发射逻辑相同，唯一差别是编译器二进制自身代码质量。）

| 二进制 | 构建方式 | L5 发射墙钟 | parse | lower | emit | 启动+IO |
|---|---|---|---|---|---|---|
| pa_bin | stage0 -O2 编 L5 | **51.51 s** | 3.27 s | 7.90 s | 38.94 s | 1.40 s |
| pa_bin_o0 | stage0 -O0 编 L5 | 61.87 s（1.20×） | 5.13 s | 6.75 s | 48.62 s | 1.38 s |
| stage2 | pa 自举（-O0 代码） | 62.17 s（1.21×） | 4.82 s | 6.30 s | 49.58 s | 1.13 s |

读法（R56 的 1.25×→1.11× 即这三行之间的比值；本轮窗口 1.20–1.21×）：把差距按相位分解，
**emit 贡献了几乎全部差距**——stage2 比 pa_bin 总计 +10.66 s，其中 emit +10.65 s（≈100%）、parse +1.54 s（+47%）、
lower −1.60 s（反向）、启动+IO −0.27 s；`pa_bin_o0` 比 pa_bin +10.36 s，emit +9.68 s（93%）、parse +1.85 s（+57%）。
结论：**-O2 编译器二进制的收益 ≈全部来自 asm 发射代码质量**（前端 parse 也显著受益，但被 lower 的轻微反向
抵消；lower 在两种 -O0 二进制上一致偏低 15–20%，暂归相位计时/频率噪声，不作为结论）；启动+IO 基本恒定，
**不是** 26% 差的来源。

### 5.3 用户程序编译吞吐 A/B（12 基准 + tests/run 抽样）

产线口径（M4 真实替换后的两条命令）：
- **C++ 产线**：`pyadamas build --rebuild -O2 -o out src`（前端+优化+后端+as+链接，单进程链）；
- **pa 产线**：`pa_bin canonical src out.s` + `as --64` + `cc -O0 (rt.o)`（hybrid 生产路径）。

结果（rounds=3 中位数，交替测量；仅统计 pa canonical 接受的用例）：**14/24 可比；pa/C++ = 1.37×**
（总 1,653 ms vs 1,203 ms）。逐例：多数 1.4–1.7×（collatz 1.54、fib 1.48、mandelbrot 1.69、sieve 1.60），
spectral_norm 0.81×、tests_run:06 0.93×（pa 更快）。pa 被拒的 10 例是 canonical 覆盖缺口（list 注解/tuple/容器等），
不进入比值。pa 侧 15 例 `--stats` 合计：parse 16.1% / lower 21.7% / emit 62.1%，启动+IO 占 35–41%（小用例
启动与 `as`/`cc` 进程摊薄）。

**结论（负）**：当前 pa_bin **不是**「编译吞吐优于 C++」的生产候选：同「发 asm」口径 pa 52.3 s vs C++ `asm -O2` 5.2 s；
M4 切换前必须做 emit 性能优化（M2 的 pass 会增加成本，emit 已是 75.6%）；否则开发循环显著变慢。
这与 M4 判据「12 基准运行性能不退化」不冲突，但建议把「编译吞吐不退化」补进 M4 门（如 ≥ C++ -O2 产线 0.9×）。

## 6. 验证与硬闸门（本树最终实跑）

| 项 | 结果 |
|---|---|
| CLI 契约（`selfhost_o2_contract_check.py`） | **13/13 PASS** |
| canonical 455（`selfhost_asm_diff.sh --canonical --run-sample 5`） | **455/455**（471,552 行 asm；run-ok 抽样 91） |
| stage1 6/6（`selfhost_stage1_frontend.sh --require-stage1`） | **6/6 ACCEPT，stage1-full 达成；L5 canonical 455/455、all_ok=True** |
| T4 e2e（`selfhost_e2e.sh`） | **36/36 + 负例 26/26** |
| T4 I/O e2e（`selfhost_io_e2e.sh`） | **e2e/auto/canonical/stage0 各 10/10 + 负例 3/3** |
| stage2 fixed-point（`checkall.sh --fixedpoint` 强制新鲜） | **PASS**：P1==P2（2,965,746 行逐字节）、stage2==stage3、行为等价 16/16（166.03 s） |
| check_size | **PASS**（`selfhost/pa_compiler.py` 1199 ≤ 1200；其余为既有 warning） |
| docs links | **PASS**（570 链接，0 失效） |
| T0 build / quick 套件 / difftest | 未跑（本轨无 `src/`、`runtime/` 改动，提交面 = tools/docs/selfhost CLI；由 lead 合并闸门覆盖） |

## 7. 复现

```bash
# 0) 工作树 + 主仓库 stage0 只读：
git -C /src/luo-proj/pyadamas worktree add -b p427-prodspeed /src/luo-proj/.wt/p427-prodspeed 93b26608
cd /src/luo-proj/.wt/p427-prodspeed

# 1) 生成 L5 + 构建 pa_bin（stage0 -O2 编 L5；只读 stage0）：
python3 tools/prodbin_pipeline.py build --work /tmp/p427prodspeed

# 2) G8 报告（JSON + 人读；两侧 abspath 由工具保证）：
python3 tools/selfhost_l5_parity.py report --work /tmp/p427prodspeed
#    -> results/l5_parity.json；重复查看用 --reuse

# 3) CLI 契约自检：
python3 tools/selfhost_o2_contract_check.py --pa /tmp/p427prodspeed/bin/pa_bin

# 4) 吞吐 A/B（12 基准 + tests/run 12 例，rounds=3，含 pa --stats 相位）：
python3 tools/selfhost_l5_parity.py speed --work /tmp/p427prodspeed --rounds 3 --cases 12

# 5) 自举硬闸门（本轨改 selfhost CLI 契约，必须全跑）：
bash tools/selfhost_asm_diff.sh /src/luo-proj/pyadamas/build/lead/pyadamas --canonical --run-sample 5
PYADAMAS_STAGE0=/src/luo-proj/pyadamas/build/lead/pyadamas bash tools/selfhost_stage1_frontend.sh --require-stage1
CHECKALL_SKIP_BUILD=1 CHECKALL_FIXEDPOINT_FRESH=1 PYADAMAS_BIN=/src/luo-proj/pyadamas/build/lead/pyadamas \
  bash tools/checkall.sh --fixedpoint
bash tests/check_size.sh && python3 tools/check_docs_links.py
```

## 8. 阻断点 / 风险 / 未验证 / 负结论

**阻断点（M3/M4 前必须清）**

1. **A（lang_gaps，最大）**：pa 侧无 lang_gaps 模式。需要 pa typecheck 复刻「源含 dataclass import ⇒ 全局
   放宽/unknown 化」、lower 的 `pa_method_register`/`pa_lang_gaps_enable`/dataclass import 全局、backend
   的 ptag 发射。**这是 G8 的 ≈96% asm 差**；不是小修补，量级接近 M2 的一条 pass 链。
2. **B**：dataclass repr/eq 合成 + canonical 语料补 dataclass 例（当前 0 例，覆盖不到）。
3. **C**：`from dataclasses import dataclass` 的 native import 全局建模（与 A 的触发点同源）。
4. **D**：前向类型引用口径二选一（改 pa 为单遍，或 G8 判据记例外——M4 逐字节要求下建议改 pa）。
5. **M2**：pa -O2 管线本身（T-OPT 主线），本轨只铺 CLI/契约。

**风险**

1. **emit 吞吐是硬风险**：pa emit 38.9 s vs C++ 后端 2.1 s（18×）；M2 加 ~30 pass 后 emit 占比可能仍压倒性，
   M4 前需专项优化（如 asm 行构建用预分配/批量写、减少中间 str），否则生产编译速度不可接受。
2. **G8 判据对源敏感**：L5 每改一行都要重跑；缓存键应含 L5 sha256 + stage0 sha。
3. **lang_gaps 的开关语义**：stage0 判定是「源码里出现 dataclass」这类文本级启发；pa 复刻时必须逐字节
   对准同一判定（含 stdlib 导入的间接效果），否则 A 会以「时有时无」形式漂移。
4. **路径契约**：任何 harness 若用相对路径编译 L5，G8 会出现 1 条长串 + 池序全移位的假差异；工具已强制
   abspath，但外部脚本仍可能踩。

**未验证**

- pa 以 `--emit-level=o2` 的真实产物（未实现，当前 fail-closed 是契约占位）；
- tests/run 全量语料的 pa 接受面与吞吐（本轨只抽 12 例）；`--opt` 入口（T-OPT 负责）；
- native 模式、`--opt=pipe` 与 `--emit-level` 的组合（当前 `--opt` 在 L5 driver 仍是 rc=2，M3 需先白名单）。

**负结论**

1. 不能把 R56 的「canonical 417/417」当作自举替换的 parity 证据：L5 自身 1478/1476 globals、3782/3435 串、
   −3.6% asm，且差距 96% 来自一个**现有闸门完全不覆盖的模式**（lang_gaps）。
2. 不能直接切 pa_bin 为生产编译器：编译吞吐 1.3–10× 落后（按口径），M4 需补「编译吞吐」门。
3. 只做 CLI 契约（本轨）不足以解锁 M3：rc=3 仍是 fail-closed，M3 绿必须等 M2 + G8 A–D。

## 9. 交付物

- `tools/selfhost_l5_parity.py`（新增，report/speed）：G8 差异分类 + 吞吐 A/B/相位归因；
- `tools/selfhost_o2_contract_check.py`（新增）：`--emit-level` CLI 契约 13 项自检；
- `selfhost/pa_compiler.py`（+~15 行）：`--emit-level` 解析 + `emit_level_gate`；`tools/selfhost_splice.py`：
  `stage1full` driver 的 canonical/native/ir/fallback 四个入口统一走该 gate（fail-closed）；
- 本文件；`tools/README.md`、`docs/index.md` 各一条入口；
- 数据（不提交）：`/tmp/p427prodspeed/results/{l5_parity,l5_speed,o2_contract}.json`、`/tmp/p427prodspeed/log/final_*.txt`。
