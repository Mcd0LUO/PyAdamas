# 76 — R31 结果：canonical 50/50 逐字节、typecheck 100%、stage1 fixed-point 雏形、queue_sim 1.17、binary_trees 1.12（2026-12-11）

> 五路：① 自举 canonical 扩到 **50/50 IR+asm 双逐字节**（`// %`/位运算/AugAssign/常数除数魔数）；② typecheck 对拍 **869/869 = 100%**（match/单态推断/StringIO，零 FP/FN）；③ `bootstrap_fixedpoint.sh` **stage1 验证通过**、stage2 缺口量化；④ queue_sim **Ir −7.9%、pa/Go 1.38→1.17**；⑤ 隐式字段单态定型（binary_trees **Ir −13.8%、pin 1.12**）。

## 0. 闸门

- full：suite **805/0**、difftest **735/0**、cache_key、bench-12x4 **48/48 逐字节**、win64、mn_skeleton、check_size 全绿。
- **全量 ASan 805/0**（runtime 改动：qsim9 的 self_suffix）；**net 门禁 PASS**（stability 120/120）。
- 自举 harness：canonical **50/50**（36277 行 asm）、e2e 36/36 + 负例 25/25、ast **731/731**、typecheck **869/869**、fixedpoint --quick OK。

## 1. 后端 asm3：canonical 子集翻倍（`asm.py` +535 / `lower.py` +108）

- `bin.floordiv`/`bin.mod` 完整序列（idivq + floor/mod 符号修正、除零/INT64_MIN panic）；复刻 `div_const` 常数除数强度削减（2 的幂 sarq/andq、mulhi 魔数、65 位魔数，魔数用 128 位长除法在 pa 重算）；`and/or/xor/shl/shr/pow/not/~`；dst_unused 与 movabsq 修复。
- 实测：`asm_cases` **50/50 IR+asm 逐字节**（36277 行 asm，as 全过、确定性、运行等价 50/50）；常数除数交叉验证 49 除数×4 形态=196 函数逐字节；e2e canonical 接受 5/36→14/36（13/14 逐字节）；tests/run 真语料仍 1/736（下一层墙：print(str) 20、list 标注 103、间接调用 85、import 82、class 56、try/raise/yield）。
- 帧记录探针：IR dump 不含 scan_mask/owned/unknown 槽；int 子集 rec_words=0，堆帧记录要等 str/容器子集。

## 2. 前端：ast 零回归 + typecheck 100%（`parser.py`/`typecheck.py` +1051）

- parser 记录 case 模式（`patterns/pat_lines`，dump 不读）→ ast **731/731 零回归**；左结合链 800 层守卫对齐 stage0 错误。
- typecheck：match 三条检查（定位模式无 `__match_args__`/OR 绑定名不同/映射重复键）、未标注形参单态推断、未标注返回推断、float 存储/override、file/StringIO 模型、parse 错误行对齐。
- 实测：**869/869 = 100.0%**（正例 752/752、反例 117/117、首条错误行 117/117=100%）、**false-pos 0 / false-neg 0**。

## 3. fixed-point 雏形（`tools/bootstrap_fixedpoint.sh` 985 行）

- 4 段：s1_build（拼接 8314 行→stage0 冷构建×2 确定性）→ s1_functional（40/40 用例 stdout+退出码=CPython 与 stage0）→ s1_canonical（IR/asm 逐字节）→ s2_selfapply（编译自身 + 8 模块探针 + 缺口普查）。
- 实测：stage1 构建 1367–1392ms（确定性）、功能 40/40、canonical IR/asm 逐字节；**stage2 不可达**（native/canonical/auto 全 rc=2 fail-closed）：阻塞面 = 259 处超子集构造（Slice 144/Raise 45/Tuple 36/ClassDef 23/Import 5/Dict 4/Try 2）、注解 921/2447 超子集、**运行期缺 open/ord/chr/str 方法/argv**（编译器读不了源码写不了 .s，第一优先）。
- 顺带发现 stage0 progc​ache 键缺路径：同内容不同路径复用首个产物 → `__file__` 指向错误路径（建议单轮修）。

## 4. 性能：queue_sim 1.38→1.17（Ir −7.94%）

- 后端 `PYADAMAS_IDX_BIN_MEM`（默认开）：相邻两条 unchecked 同基址常量下标（`item[0]+item[1]`）被紧随整数 Bin 读 → 两条元素装载不发、共享基址→data 取址、Bin 直接内存操作数；runtime self_suffix 前缀释放再收紧（容量整段判定、去每元素比较/cnt）。
- 实测：queue_sim Ir **356.61M → 328.29M（−7.94%，<330M）**、self_suffix 91.16M→82.68M；pin **42.50→35.44ms**、**pa/Go 1.382→1.17**；12 基准/realistic 其余 asm 逐字节不变；-O0/-O1 不触发（自举 -O0 契约不受影响）。

## 5. 性能：隐式字段单态定型（`PYADAMAS_FIELD_TY` 默认开）

- 新 `src/typecheck/fieldtype.cpp`：写点证据（按 AST Attribute 去重）→ 类级 fail-closed 判据（本模块定义/无继承·open·dataclass·enum·异常/needs_dict=false/无装饰器/无 `__setattr__`/外部写记 bad）→ 全部写点 known+非 None+完全相同才定型；跨轮 replay 8 轮不收敛丢弃。
- 实测：binary_trees Ir **4.85M→4.19M（−13.76%）**（与手写 `Optional[Node]` 标注同收益）；asm 仅 binary_trees 变化；**pin 1.24→1.20**（单次 4ms 中启动占 2.5–3.5ms）；=0 逐字节回退。
- **负结论**：不能关 rc_index —— 类对象创建 `pa_class_new`(ClassNew) 是 `ir_module_needs_unknown_index` 硬依赖；R27 的 −25% 估算高估，本机制兑现 −13.8%。

## 6. 12 基准 pin-min（R31 收尾，15 轮，loadavg 3.8–7.3）

| 用例 | PyAdamas | Go | C++ | pa/Go | R30→R31 |
|---|---|---|---|---|---|
| mandelbrot | 11.5 ms | 17.5 | 15.8 | **0.66** | = |
| wordfreq | 16.1 ms | 22.0 | 17.8 | **0.73** | = |
| nbody | 8.0 ms | 11.0 | 8.9 | **0.73** | = |
| matmul | 3.9 ms | 4.8 | 4.8 | **0.81** | = |
| spectral_norm | 13.6 ms | 16.0 | 14.7 | **0.85** | = |
| collatz | 13.7 ms | 15.8 | 12.8 | **0.87** | = |
| fib | 16.3 ms | 17.5 | 8.1 | **0.94** | = |
| sieve | 5.8 ms | 6.0 | 5.6 | 0.97 | =（噪声） |
| fasta | 3.4 ms | 3.3 | 3.4 | 1.02 | = |
| fannkuch | 6.4 ms | 5.8 | 4.2 | 1.10 | = |
| binary_trees | 3.4 ms | 3.0 | 3.2 | **1.12** | 1.14→1.12 |
| nqueens | 73.2 ms | 64.7 | 63.6 | 1.13 | = |

realistic（11 轮）：**queue_sim 1.17**（1.38→1.17）、**str_build 1.27**、dict 1.02、obj 0.81、sort 0.81、rec 0.65。

## 7. 下一步

1. **运行期 I/O 与 str 数据面**（open/ord/chr/str 方法/argv）——stage2 第一阻塞；同时扩 canonical；progcache 路径键 bug 修复。
2. 容器（list/dict/tuple）+ 异常/raise/class 子集进 pa_compiler；帧记录（堆槽 scan_mask）进 asm/lower。
3. nqueens 1.13（数据相关误预测）/ fannkuch 1.10 / binary_trees 1.12 继续；启动开销（4ms 级基准约 2.5–3.5ms 启动）专项。
4. 12 基准全 <1.10 后转向 realistic（str_build 1.27、queue_sim 1.17）。
