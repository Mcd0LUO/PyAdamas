# 78 — R32 结果：canonical 73/73、启动 −19.4%（fasta/sieve/fib 反超 Go）、cache 路径键修复、and-chain 负结论（2026-12-11）

> 五路：① 自举后端扩窗：帧记录 + str/list 运行时 + RC + std::sort 移植 → **canonical 73/73 IR+asm 逐字节**、e2e canonical 23/36、tests/run accepted 5/736；② **progcache/modcache 路径键 P0 修复**（同内容不同路径 `__file__` 串台）；③ **启动/初始化 −19.4%**（短基准 −4~12%，fasta/sieve/fib pin 反超 Go）；④ nqueens and-chain 融合：手写 asm −52.8% 但编译器路径暂为负（默认关，配方已写）；⑤ fannkuch copy-range 惯用法 Ir −9.4%（墙钟中性）。

## 0. 闸门

- full：suite **806/0**、difftest **736/0**、cache_key（含新断言）、bench-12x4 48/48、win64、mn_skeleton、check_size 全绿。
- **全量 ASan 806/0**（runtime 改动：启动优化 + copy-range + asm 子集无 C++）；**net 门禁 PASS**（stability 120/120）。
- 自举 harness：canonical **73/73**（53800 行 asm）、e2e 36/36 + 负例 25/25、ast **732/732**、typecheck **870/870**、fixedpoint --quick OK。

## 1. 自举后端扩窗（`asm.py`/`lower.py`，canonical 50→73）

- 帧记录（owned/scan/scan_words/scan_mask/`.Lscanmask`、序言压/尾声弹 CFA）、RcMark 全函数区间、`pa_rc_mark/cleanup/temp/temp_take` 内联逐条复刻、str/list/len/list.new/index get/set/print_str/str_concat、单字节 ASCII char_tab、UTF-8 字符串 pub/字节长/哈希、**libstdc++ `std::sort` 精确移植**（RcMark 相等区间顺序决定槽号，逐字节必需）。
- lower：堆全局/局部/形参（借用）/返回 RC 口径（fresh 临时栈 + take/inc + 出口 load/dec/清零）、语句 mark/cleanup 水位、for-in-list（延迟分配 len vreg）、3 参 range、None 注解。
- 实测：canonical **73/73 IR+asm 逐字节**（+运行等价 73/73）；e2e canonical 接受 14/36→**23/36**（22/23 逐字节，control_if 仍 elif 行号已知差）；tests/run `--corpus` accepted **1→5/736**（ir/asm 逐字节 3）；剩余第一墙是 import 82/间接调用 72/class 56/None 注解 54/float 42 等前端语义。

## 2. 正确性 P0：modcache 路径键（`PYADAMAS_INC_PATH` 默认开）

- 根因：mod.o 内嵌源文件绝对路径（`__file__` 全局 + `.Ldbfile`/`.file`/`.loc`），但模块缓存键只有「名字+版本+内容哈希+工具链」→ 同缓存 a/p.py→b/p.py（同内容）命中首份 mod.o，运行打印 a/p.py（`NO_PROGCACHE=1` 仍复现）。
- 修：缓存目录键尾追加 `-p<fnv1a64(canonical path)>`；新 `tests/modcache_path.sh`（13 检查）+ ctest；`tests/run_tests.sh` 旧断言「拷目录必须命中」正是该 bug 的固化，改为「必须重编 + mod.pya 逐字节相同 + 重建输出一致」。
- 实测：修复前 b 打印 a/p.py（脚本 6 项 FAIL）→ 修复后 b 打印 b/p.py（13/13 ok）；同路径重复 build 仍 `cached module` + `progcache hit`；incbuild check 21/21、cache_key 114/114；产物与基线逐字节相同。

## 3. 性能：启动/初始化 −19.4%（short benchmarks 反弹）

- 6 项：per-M 堆 mutex 惰性（16 冷页 → 1）、`pa_heap_drain_all` 单实例只排 heap0、leaf_index_shutdown 先取表指针、`sys.argv` 惰性、`-lm` 先不带试链（glibc 2.34+ 少一个 NEEDED）、unwinder 静态 `libgcc_eh.a`（少一个 .so）。
- 实测：空程序 wall **0.826→0.666ms（−19.4%）**、hello −20.3%、minflt 166→129；短基准 binary_trees −11.5%、fasta −12.3%、matmul −7.9%、sieve −4.3%、fannkuch −4.1%；长基准无退化；对比 Go hello CPU 2.27ms vs pa 0.58ms。
- 关键结论：启动成本主体不在 syscall（56 个）而在页缺与 .so 装载 → 链接层收益 > runtime init。

## 4. nqueens and-chain（默认关，负结论+配方）

- 手写 asm 验证：三条件 OR 合并 + 仿射 data 指针 + 热路径 fall-through → **73.29→34.56ms（−52.8%）**，mispredict 5.84M→1.84M（−68.5%），输出一致。
- 编译器实现 `opt/and_chain.cpp`（`PYADAMAS_AND_FUSE=1` 开，默认关）：通用 CFG 变换但**只合并分支不做强度削减** → 循环 10.8→21 条/轮、Ir +82.8%、墙钟 +28~34% → 判负保持默认关；另「失败路径 fall-through」单独做 +4.5% 也判负。
- 配方（下轮）：① `data[inv±iv]` 仿射下标强度削减（派生基址+提升槽，估 −6~8 条/轮）② load→Bin 内存操作数融合（估 −4 条/轮）→ 打平需 ≤15 条/轮。正确性：默认关时 13 基准 + 7 realistic asm 逐字节同；`AND_FUSE=1` difftest 735/0。

## 5. fannkuch copy-range 惯用法（`PYADAMAS_COPY_RANGE_WHILE` 默认开）

- `while i<N: dst.append(src[i]); i+=1` → 一次 `pa_list_copy_range`（与 for 形态共用）；runtime 热入口叶子化（0 push/pop、n≤8 定长拷贝内联）。
- 实测：fannkuch Ir **26.83M→24.31M（−9.40%）**、temp 拷贝段 3.61M→1.01M；生成码仅 fannkuch 变化；但墙钟 **1.001（中性）**——启动占 2.2–2.7ms/5.7–6.4ms、剩余由 swap checked-index 依赖链主导。负结论：LOOP_OPT bit2（−溢出）与检查型下标 list 指针提升（Ir +1.2%）均判负。

## 6. 12 基准 pin-min（R32 收尾，15 轮，loadavg 3.9–8.2）

| 用例 | PyAdamas | Go | C++ | pa/Go | R31→R32 |
|---|---|---|---|---|---|
| mandelbrot | 11.2 ms | 17.3 | 15.3 | **0.65** | = |
| wordfreq | 16.0 ms | 22.1 | 18.2 | **0.72** | = |
| nbody | 7.9 ms | 10.2 | 8.8 | **0.77** | = |
| matmul | 3.9 ms | 4.9 | 4.7 | **0.80** | = |
| spectral_norm | 13.4 ms | 15.7 | 14.7 | **0.85** | = |
| collatz | 13.3 ms | 15.6 | 13.0 | **0.86** | = |
| sieve | 5.5 ms | 6.4 | 5.6 | **0.87** | 0.97→0.87 |
| fib | 15.5 ms | 17.3 | 7.8 | **0.89** | 0.94→0.89 |
| **fasta** | 3.1 ms | 3.3 | 3.1 | **0.94** | 1.02→**0.94（反超 Go）** |
| fannkuch | 6.2 ms | 5.9 | 4.1 | **1.05** | 1.10→1.05 |
| binary_trees | 3.2 ms | 2.8 | 3.0 | 1.13 | 1.12（Go min 波动） |
| nqueens | 73.1 ms | 64.6 | 63.2 | 1.13 | = |

realistic（11 轮）：**queue_sim 1.12**（1.17→1.12）、str_build 1.27、dict 1.02、obj 0.82、sort 0.81、rec 0.64。

## 7. 下一步

1. **nqueens 配方落地**：仿射下标强度削减 + load→Bin 内存操作数融合（手写 asm −52.8% 证据存在）；目标 1.13→<1.05。
2. 自举 stage2 推进：前端语义（import/间接调用/class/None/float）与运行期 I/O（open/ord/chr/argv）——canonical accepted 5/736 的第一墙。
3. fannkuch：swap 循环 list 元数据寄存器化 + 检查型下标循环版本化。
4. 短基准启动继续（binary_trees/fannkuch 启动仍占 48%/15%）与 12 基准全 <1.10 收尾。
