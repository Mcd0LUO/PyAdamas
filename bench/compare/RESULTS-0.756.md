# 四语言经典基准对比

生成时间：2026-11-29（本轮实测，`bench/compare/run_compare.py --repeat 3`）

环境：Linux-7.0.0-38-generic-x86_64-with-glibc2.43；Python 3.14.4；go version go1.26.10 linux/amd64；g++ (Ubuntu 15.2.0-16ubuntu1) 15.2.0。

每种实现跑 3 次取最小值；PyAdamas 用 `build/lead/pyadamas` 编译（生成码 `-O2`，每例 `--rebuild` 强制真编译），Go 用默认优化，C++ 用 `g++ -O2`。编译时间不计入；多租户机器上单轮绝对值能差 2 倍，所以按轮取最小值再合并。

**PyAdamas 是默认管线**（0.756 树，HEAD `2af1629`，版本 0.756）：通用自动向量化默认开（AVX2 4-lane / AVX-512 8-lane 按 CPU 运行期派发），无靶向特化。

| 用例 | N | CPython | PyAdamas | Go | C++ | PyAdamas/CPython | PyAdamas/最快编译实现 | 输出一致 |
|---|---|---|---|---|---|---|---|---|
| `binary_trees` | 12 | 32.9 ms | 2.2 ms | 4.8 ms | 3.8 ms | 15.20× | 0.57× | 是 |
| `collatz` | 50000 | 495.4 ms | 29.3 ms | 16.9 ms | 11.4 ms | 16.92× | 2.56× | 是 |
| `fannkuch` | 8 | 71.9 ms | 10.1 ms | 7.0 ms | 5.9 ms | 7.08× | 1.71× | 是 |
| `fasta` | 40000 | 32.4 ms | 2.0 ms | 3.2 ms | 3.0 ms | 16.07× | 0.66× | 是 |
| `fib` | 32 | 415.1 ms | 26.6 ms | 17.5 ms | 9.4 ms | 15.62× | 2.82× | 是 |
| `mandelbrot` | 350 | 479.3 ms | 9.8 ms | 19.4 ms | 26.1 ms | 48.70× | 0.51× | 是 |
| `matmul` | 120 | 219.8 ms | 5.0 ms | 5.6 ms | 5.0 ms | 43.70× | 1.01× | 是 |
| `nbody` | 50000 | 588.9 ms | 28.2 ms | 10.0 ms | 7.3 ms | 20.87× | 3.89× | 是 |
| `nqueens` | 12 | 705.6 ms | 85.0 ms | 63.2 ms | 76.5 ms | 8.30× | 1.35× | 是 |
| `sieve` | 500000 | 302.0 ms | 7.3 ms | 8.4 ms | 5.8 ms | 41.60× | 1.26× | 是 |
| `spectral_norm` | 600 | 1495.8 ms | 27.1 ms | 15.3 ms | 25.3 ms | 55.11× | 1.77× | 是 |
| `wordfreq` | 200000 | 190.0 ms | 27.5 ms | 26.1 ms | 30.7 ms | 6.92× | 1.05× | 是 |

共 12 个用例。对比 CPython：全部更快；对比 Go/C++ 中的较快者：3 个更快、8 个更慢、1 个落在 ±5% 噪声内。

用例：nbody（5 体积分）、spectral_norm（谱范数迭代）、matmul（整数矩阵乘）、nqueens（N 皇后回溯）、mandelbrot（迭代计数）、fib（朴素递归）、fannkuch（全排列翻转）、binary_trees（二叉树分配）、fasta（伪随机序列生成）、collatz（Collatz 步数统计）、sieve（埃氏筛计数）、wordfreq（LCG 造词 + dict 计数）。

## 校验与附注（0.756 复核）

- 编译器：`build/lead/pyadamas`（0.756，HEAD `2af1629 2026-11-29`）；生成码 `-O2`，每例 `--rebuild`。
- 12 例输出均与 CPython 逐字节一致（`run_compare.py` 自带比对）。
- 本轮为三轮取最小（此前存档为五轮）；机器负载与 CPU 频率会带来 ±5% 级别抖动，跨日期比较只看量级。
- 12 个 `-O2` 产物的用户态指令数基线见 `tools/perf_baseline.txt`（如需刷新可跑 `bash tools/checkall.sh --perf`）。

## 附录：nbody 复查（0.758）

上面 `nbody` 的 28.2 ms 是机器负载采样偏大（`--repeat 3` 取到的是受干扰轮）。0.758 在安静窗口用 10 次取最小值 + 中位数做了 A/B：

| 配置 | min | median |
|---|---|---|
| 默认（VECT+AVX2+AVX-512 派发） | **16.57 ms** | 30.29 ms |
| `PYADAMAS_AVX512=0` | 16.57 ms | 30.24 ms |
| `PYADAMAS_AVX2=0` | 16.67 ms | 30.14 ms |
| AVX2+AVX-512 都关 | 16.59 ms | 30.20 ms |
| `PYADAMAS_VECT=0` | 32.76 ms | 46.69 ms |

结论：`nbody` 的 min 在 16.6 ms 左右，与 0.480 存档一致；**AVX2/AVX-512 开关对 nbody 无影响**（它的循环形状没命中 4/8-lane 路径），而通用向量化整体仍有约 2× 收益（16.6 vs 32.8 ms）。中位数受多租户负载影响大，跨日期比较只看 min/指令数。
