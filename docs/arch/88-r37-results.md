# 88 — R37 结果：canonical 211/211、ARG_HOIST 修复默认开（fib 0.83）、ccache 跨 worktree 95.7%、stage1 前端 L0 推进到 open（2026-12-11）

> 五路：① 自举 **G1/G2/G3/G7/G9 + G11–G14/G16/G17/G19/G20** 进 canonical → **153→211/211 逐字节**；② **stage1-frontend 拼接 harness** 落地（L0–L3 基线 100%、hook 自检通过），L0 阻挡从 `bytes` 前进到 `open`；③ **ARG_HOIST 三条根因修复**并恢复默认开（fib pin 0.83）；④ **ccache wrapper** 让跨 worktree 命中率 7%→**95.7%**；⑤ R37 收尾 pin：12 基准全部 ≤0.97、realistic str_build 0.90/dict 0.66/sort 0.66。

## 0. 闸门

- full：suite **808/0**、difftest **738/0**、cache_key、bench-12x4 48/48、win64、mn_skeleton、check_size 全绿。
- **ASan 808/0**（一次 `180_codepoint_perf` 时序 flake，单跑两次均过，记录为已知 flake）；**net 门禁 PASS**（stability 120/120）。
- 自举 harness：canonical **211/211**（200688 行 asm）、IR 模式 211/211、e2e 36/36+负例 25/25、io e2e 10/10、ast 734/734、typecheck 872/872。
- **stage1-frontend harness**：stage0 基线 L0 tokens 739/739、L2 ast 734/734、L3 1473/1473；pa_compiler canonical 0/4 层（阻塞面持续前移）；hook 自检 4 层里程碑全通。

## 1. 自举：canonical 153→211/211（+58 例逐字节）

**批 A — 类签名 pre-scan 三墙 + bytes/u64/big（+20）**
- list[类]/tuple[...]/dict[str,类] 注解进 `ann_ty/sup_ty/container_elem_ty`；空 list 按注解定型（AnnAssign/Assign/Return 期望类型传播）；tuple 字面量/常量下标（三条 -O0 路径：imm0 内联池/imm1 filled/混合 append，标签分配序同 stage0）；u64 字面量（2^64-1→位模式）/cast/算术/比较/print；bytes 字面量/构造/encode/decode；非堆标量槽提升放宽到 u64。
- 探针推进：L3/L0 `list element type Node` → `method call .join`(G13)；L1/L2 → **`attribute .ftext is not a field`（G21：`__init__` 里 self.x 自动加字段未建模）**；G1/G2/G4/G5/G6/G7/G9/G17/G19 全 OK。

**批 B — str 比较/dict/join/format/pop/insert/属性 AugAssign（+38）**
- str 比较逐条复刻 `ops_cmp.cpp`（同对象→单字节→`pa_str_eq` 慢路；CMP_STRCONST 字面量特化；序比较 `pa_str_cmp+setcc`）与 Cmp+Branch 融合判据；dict 字面量/下标读写/`in`/类字段 dict；`str.join`/`format()`/f-string spec；`list.pop/insert`；for list[str|bool]；空容器期望类型；属性 AugAssign；G15 后端部分（`pa_exc_value_new/pa_raise_value_from`）。
- 探针：**G11/G12/G13/G14/G16/G17/G19/G20 全部由缺变 OK**；剩余 G1/G2/G3（pre-scan 已 OK，余 dict/big 值面）、G7–G10（G7 已 OK）、G15（raise/try，剩 raise 66/try 1）。

## 2. stage1-frontend 拼接 harness（tools/selfhost_splice.py + selfhost_stage1_frontend.sh）

- 通用**确定性改名**（顶层绑定扫描 + 作用域改写 + AST 逆变换/ token 归一化双校验）：解决 lexer/parser 4 个顶层重名（Lexer/read_source/utf8_char/main）；产出 L0(1001 行)/L1(2954)/L2(4748)/L3(5743) 单文件 + driver；两次生成 sha256 相同。
- 验收链：stage0 基线逐字节（L0 tokens 739/739、L2 ast 734/734、L3 tokens+ast 全 100%）→ pa_compiler canonical 分层尝试 → 被接受层自动 emit→cc→全语料对拍（里程碑判定）→ JSON+markdown 报告 + G1–G20 映射。
- 当前：L0 首错 `call to unknown function open`（G8，文件 open 的 canonical 形态）；L1–L3 首错 G1 相关（list[Node] 值面）。**距 stage1-frontend 还差 G8/G21/G1 值面/G2 值面/G3 值面 等 5–8 项**。

## 3. 性能：ARG_HOIST 三条根因修复（默认恢复开，fib pin 0.83）

- 根因均不在上提判据，而在「直通 × 后端寄存器池」交互：
  1. `194_vcall_abi`：无调用块把 %r8/%r9 借给临时值，覆盖第 5/6 个整型实参寄存器里的混合 ABI 形参 → 直通寄存器从 temp pool 与跨块 vreg 池中摘除；
  2. `24_async`：生成器 resume 带上一函数 pin 表 → 判定挪到 gen 分支前、每函数重置；
  3. `127_bound_method`：块首上提 load 处 `first_clob=-1` 放行 → 改为整块 clobber 预扫描，load/使用点必须严格早于 clobber；补 `Shl/Shr/FieldStore/Un-not-unknown` 破坏点、`Return` 放行。
- 实测：difftest **738/0**、suite **808/0**、定向 ASan 93/0；12 基准仅 fib 29 行/spectral 13 行变化；fib pin **0.816→0.83**（目标 0.80 未达，差每调用 1 条指令）；`=0` 时 12/12 逐字节回退。

## 4. 构建提速：跨 worktree ccache（wrapper 接线，7%→95.7%）

- `tools/ccache_wrapper.sh` 作为 CMake launcher 默认（`PYADAMAS_USE_CCACHE=OFF` 可关）：补 `CCACHE_BASEDIR=仓库根`/`NOHASHDIR=1`/`COMPRESS=true`/`COMPILERCHECK=content`；无 fork。
- 实测：**fresh worktree clean J=8 命中 266/278 = 95.68%**（R37b 前跨树全 miss）；`ninja -t clean` + J=16 warm **1.40s（278/278）**；内容改动正确 1 miss（fail-closed）；注释改动命中（预处理器输出等价，安全）。
- 边界：`-D` 宏里编进 build/源码绝对路径的 TU 跨 worktree 仍 miss（ccache BASE_DIR 不改写宏值）——剩余 4.3% miss 是正确性代价，文档 §25.4。

## 5. 12 基准 pin-min（R37 收尾，15 轮，loadavg 5.9–13.9）

| 用例 | PyAdamas | Go | pa/Go | R36→R37 |
|---|---|---|---|---|
| nqueens | 39.2 ms | 64.8 | **0.61** | = |
| wordfreq | 13.4 ms | 21.7 | **0.62** | = |
| mandelbrot | 11.3 ms | 17.5 | **0.64** | = |
| nbody | 7.5 ms | 10.8 | **0.69** | = |
| matmul | 3.9 ms | 4.8 | **0.81** | = |
| fib | 14.6 ms | 17.5 | **0.83** | 0.82→0.83（噪声） |
| spectral_norm | 13.4 ms | 16.1 | **0.83** | = |
| collatz | 13.4 ms | 15.8 | **0.85** | = |
| sieve | 5.7 ms | 6.5 | **0.88** | = |
| fasta | 3.0 ms | 3.3 | **0.92** | 0.75→0.92（Go/窗口噪声） |
| fannkuch | 5.5 ms | 5.9 | **0.93** | 0.90→0.93（噪声） |
| binary_trees | 3.1 ms | 3.2 | **0.97** | = |

realistic（15 轮）：dict 0.66、sort 0.66、**str_build 0.90**、obj 0.81、rec 0.64、**queue_sim 1.09**（唯一 >1.0）。

## 6. 下一步（R38）

1. **stage1-frontend 收尾**：G8（open/文件 API 的 canonical 形态）、G21（`__init__` 自动字段）、G1/G2/G3 值面（list[类]/tuple/dict[str,类] 的读写与 RC/GC）→ 目标 L0 层被 pa_compiler 接受并跑出 tokens 739/739。
2. G15 raise/try（剩 raise 66/try 1）→ 完整前端自举。
3. queue_sim 1.09（布局/前端系统方向：JCC-erratum、热路径重排）。
4. 构建：J=16 纳入文档默认；CI ccache 片段实测。
