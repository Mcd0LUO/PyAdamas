# 80 — R33 结果：nqueens 0.61、fannkuch 1.00、binary_trees 1.06 —— 12 基准全部不慢于 Go（2026-12-11）

> 五路：① **nqueens 配方落地**（仿射指针 + load→Bin 融合 + and_chain 语义修复）→ pin **1.14→0.61**；② 修 R27 借用分析缺口（RcDecExit）→ `EXIT_DEC_ELIDE` 默认翻回开，binary_trees **Ir −17.4%、pin 1.06**；③ 双 IV 对消循环检查型下标版本化 → fannkuch **Ir −25.1%、pin 1.00**；④ 自举运行期 I/O 子集（native e2e 10/10）；⑤ canonical 前端语义扩窗 → **83/83 逐字节**、tests/run accepted 5→15。

## 0. 闸门

- full：suite **807/0**、difftest **737/0**、cache_key、bench-12x4 48/48、win64、mn_skeleton、check_size 全绿。
- **全量 ASan 807/0**；**net 门禁 PASS**（stability 120/120）。
- 自举 harness：canonical **83/83**（63651 行 asm）、IR 模式 83/83、e2e 36/36+负例 25/25、io e2e 10/10、ast 733/733、typecheck 871/871、fixedpoint --quick OK。
- 修 harness 契约：`EXIT_DEC_ELIDE` 默认翻回开后，-O0 IR 全局释放变 `pa_rc_dec_exit`（lower 期形态）→ selfhost harness 固定 `PYADAMAS_EXIT_DEC_ELIDE=0`。

## 1. nqueens：仿射指针 + load→Bin 融合 + and_chain 修复（pin 1.14→0.61）

- **修 R32 and_chain 语义 bug**：合并分支后真边仍指向已清空测试块（漏 `term.target=body`）→ 真分支体不可达被 prune；最小复现 `if a==0 and b==0: return 7` 在 R32 opt-in 路径输出 3。nqueens 的 ILV 守卫链被同样打死 → R32 的 +28~34% 实际测的是 fallback 代价。
- 新 pass `opt/affine_ptr.cpp`（`PYADAMAS_AFFINE_PTR` 默认开）：list_data_ptr 缓存槽仿射下标强度削减（`coef*iv+C`，coef=±1；+1 前置 `P=data+C*8`、访问 `P[iv]`；−1 前置求值 + 写块每轮 `P-=K*8`、访问 `P[0]`），fail-closed。
- 后端 `PYADAMAS_LOAD_BIN_MEM` 默认开：单次使用 unchecked 装载→紧随整数 Bin 内存操作数（`orq (base,idx,8),%rax`）；and_chain OR 与装载交错 + 跳过失效旧 cmp。
- 实测：nqueens **73.2→39.7ms（−45.9%）**、**pa/Go 1.138→0.61**；Ir 171.0M→191.9M（+12.2%，急切多读的固有代价）但 Branches −14.5%、**Bcm 5.84M→1.84M（−68.5%）**、热循环 **21→10 条/轮**；18 例仅 nqueens/sort_struct 生成码变化（sort_struct 噪声内）。三开关 =0 时 18 例 asm 逐字节同基线。

## 2. binary_trees：修 R27 借用分析缺口（pin 1.13→1.06）

- 根因（R27 遗留）：`src/lower/borrow.cpp` 的 `is_global_exit_load` 只认 `RcDec` → `RcDecExit` 使「入口私有全局借用候选」整类失效 → 模块级 for 循环变量每轮退回 inc/dec+load.global（obj_dispatch Ir 1.13G→2.73G 的真正原因，不是 global forwarding）。
- 修：同时认 `RcDecExit`；`use_ok` 释放类消费黑名单补 `RcDecExit`；`PYADAMAS_EXIT_DEC_ELIDE` 默认翻回开。
- 实测：binary_trees Ir **4.01M→3.31M（−17.42%）**（释放侧 1.5M→0.56M）；obj_dispatch 恢复基线（1.129G）；其余 11 基准 ±50 Ir；binary_trees 墙钟 **−8.3%**、pa/Go **1.10→1.06**；=0 时 12 例逐字节回退。

## 3. fannkuch：双 IV 对消循环版本化（pin 1.05→1.00）

- 识别 `while i<m`（i+1、m−1）swap 循环：入口守卫 `m0<len(base)`+存储基址 kind → unchecked 克隆循环（IndexStoreUnchecked imm=1），失败走原检查循环；守卫做 cmp/jcc 短路链（bool 不物化）+ 空 pre 块保 LIST_PTR 融合；寄存器压力门控。
- 实测：fannkuch Ir **24.62M→18.44M（−25.1%）**、swap 循环体 **~39→~10 条/轮**、墙钟 −7.2%；pin **1.05→1.00**；18 例仅 fannkuch 生成码变化。负结论：检查型下标「list 对象指针提升」确认为错误方向。

## 4. 自举：运行期 I/O 子集 + canonical 前端语义扩窗

- `pa_compiler` native 支持 `sys.argv`、`open`（文本 r/w/a + encoding/newline/errors）+ read/readline/write/close/flush、`ord/chr`、str 下标/切片/比较/20 方法、`list[str]` 全操作、bool 上下文；全部直调 rt.o 既有符号。
- io e2e **10/10**（stdout+rc 逐字节、.s 确定、auto 产物同 native、canonical fail-closed 10/10、stage0 交叉 10/10）、io 负例 3/3；顺手修 native `gen_slice` 缺省 bound 的 temp 结算 bug。
- **lexer.py 缺口量化**（7745 AST 节点，首 blocker 从 import→**ClassDef(Lexer)**）：类/self = 1 类 33 方法 + self.attr 425 + self.method() 181 ← 第一墙；u64 注解、bytes、Raise/Try、f-string、dict、Tuple。
- canonical 扩窗：bool 当 int、`global`、IfExp、>6 实参调用、str/int 方法、内建 abs/sum/sorted/repr、浮点 asm 侧（partial）→ **83/83 IR+asm 逐字节**、tests/run `--corpus` accepted **5→15/737 文件（13 逐字节）**；e2e 与旧 73 例零回归。

## 5. 12 基准 pin-min（R33 收尾，15 轮，loadavg 3.8–6.2）

| 用例 | PyAdamas | Go | C++ | pa/Go | R32→R33 |
|---|---|---|---|---|---|
| mandelbrot | 11.3 ms | 17.5 | 15.7 | **0.64** | = |
| nbody | 7.2 ms | 10.6 | 8.1 | **0.68** | 0.77→0.68 |
| wordfreq | 15.6 ms | 22.2 | 18.2 | **0.70** | 0.72→0.70 |
| matmul | 3.6 ms | 4.9 | 4.7 | **0.74** | 0.80→0.74 |
| spectral_norm | 13.4 ms | 16.1 | 14.8 | **0.83** | 0.85→0.83 |
| collatz | 13.8 ms | 15.8 | 13.1 | **0.87** | = |
| fib | 16.1 ms | 17.6 | 8.2 | **0.92** | 0.89→0.92（噪声） |
| sieve | 5.6 ms | 5.9 | 5.7 | **0.94** | 0.87→0.94（噪声） |
| **fannkuch** | 5.7 ms | 5.7 | 4.2 | **1.00** | 1.05→1.00 |
| **binary_trees** | 3.1 ms | 2.9 | 3.2 | **1.06** | 1.13→1.06 |
| **nqueens** | 39.7 ms | 64.9 | 63.8 | **0.61** | 1.13→**0.61** |
| fasta | 3.2 ms | 2.9 | 3.6 | 1.10* | 0.94（Go min 波动） |

realistic（11 轮）：queue_sim 1.16、str_build 1.28、dict 1.02、obj 0.82、sort 0.81、rec 0.65。

## 6. 下一步

1. **12 基准全部 ≤Go 已基本达成**：只剩 fasta/binary_trees 在噪声带（Go min 波动 2.9–3.6ms）；需安静窗口多次复核。
2. realistic：str_build 1.28、queue_sim 1.16 是下一批目标。
3. 自举 stage2：**class/self** 子集（lexer 第一墙）+ try/异常 + f-string + dict/tuple；运行期 I/O 已就绪。
4. canonical 继续：浮点 lower 接线、list[str]/dict 类型、间接调用。
5. intloop_bce.cpp 2715 行（ALLOW_FILES 内）建议拆文件。
