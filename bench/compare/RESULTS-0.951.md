# 四语言经典基准对比

生成时间：2026-12-07 10:09（PyAdamas 0.951，HEAD `d88fac8`，`--repeat 5`）

环境：Linux-7.0.0-44-generic-x86_64-with-glibc2.43，CPU 未识别；Python 3.14.4；go version go1.27.4 linux/amd64；g++ (Ubuntu 15.2.0-16ubuntu1) 15.2.0。

每种实现 跑 5 次取最小值；PyAdamas 用 `build/lead/pyadamas` 编译（生成码 `-O2`，每次 `--rebuild` 强制真编译），Go 用默认优化，C++ 用 `g++ -O2`。编译时间不计入；多租户机器上单轮绝对值能差 2 倍，所以这里按轮取最小值再合并。

**这里的 PyAdamas 是默认管线**：通用自动向量化（`src/backend/vect.cpp` + `backend/masked.cpp`）默认开，5/12 个基准命中（matmul −86.5%、spectral_norm −59.6%、sieve −51.9%、nbody −45.2%、mandelbrot −36.3%，口径见 `docs/vectorization-coverage.md`）。照着基准循环形状写死的特化 SIMD 模板（`PYADAMAS_SIMD`）已在 0.480 **整段删除**——它们对当前 IR 一次都没再匹配上，留着只会把「靶子上的性能」当成通用性能。换句话说：这张表没有用靶子上的特化。

| 用例 | N | CPython | PyAdamas | Go | C++ | PyAdamas/CPython | PyAdamas/最快编译实现 | 输出一致 |
|---|---|---|---|---|---|---|---|---|
| `binary_trees` | 12 | 18.5 ms | 2.3 ms | 3.5 ms | 3.8 ms | 8.08× | 0.66× | 是 |
| `collatz` | 50000 | 484.4 ms | 30.2 ms | 15.2 ms | 11.4 ms | 16.01× | 2.66× | 是 |
| `fannkuch` | 8 | 71.3 ms | 8.1 ms | 8.0 ms | 4.5 ms | 8.84× | 1.80× | 是 |
| `fasta` | 40000 | 32.5 ms | 2.3 ms | 5.1 ms | 4.1 ms | 14.38× | 0.55× | 是 |
| `fib` | 32 | 403.2 ms | 14.7 ms | 16.7 ms | 6.5 ms | 27.40× | 2.25× | 是 |
| `mandelbrot` | 350 | 466.5 ms | 19.0 ms | 17.3 ms | 14.7 ms | 24.60× | 1.29× | 是 |
| `matmul` | 120 | 205.4 ms | 2.8 ms | 7.1 ms | 6.9 ms | 73.17× | 0.41× | 是 |
| `nbody` | 50000 | 574.6 ms | 33.2 ms | 10.1 ms | 9.7 ms | 17.31× | 3.44× | 是 |
| `nqueens` | 12 | 704.0 ms | 84.8 ms | 63.9 ms | 62.1 ms | 8.30× | 1.37× | 是 |
| `sieve` | 500000 | 310.7 ms | 8.1 ms | 8.9 ms | 9.0 ms | 38.55× | 0.91× | 是 |
| `spectral_norm` | 600 | 1498.5 ms | 39.0 ms | 15.3 ms | 22.7 ms | 38.46× | 2.54× | 是 |
| `wordfreq` | 200000 | 176.6 ms | 31.0 ms | 21.9 ms | 16.6 ms | 5.69× | 1.87× | 是 |

共 12 个用例。对比 CPython：全部更快；对比 Go/C++ 中的较快者：4 个明显更快、8 个明显更慢、0 个落在 ±5% 噪声内。

明显偏慢：`collatz`、`fannkuch`、`fib`、`mandelbrot`、`nbody`、`nqueens`、`spectral_norm`、`wordfreq`

用例：nbody（5 体积分）、spectral_norm（谱范数迭代）、matmul（整数矩阵乘）、nqueens（N 皇后回溯）、mandelbrot（迭代计数）、fib（朴素递归）、fannkuch（全排列翻转）、binary_trees（二叉树分配）、fasta（伪随机序列生成）、collatz（Collatz 步数统计）、sieve（埃氏筛计数）、wordfreq（LCG 造词 + dict 计数）。

## 附注（0.951）

- **比值列口径**：`PyAdamas/最快编译实现` = PyAdamas 时间 / min(Go, C++)，比值 <1 表示 PyAdamas 更快。
  该列在 `run_compare.py` 里长期算反（用的是 `min(go,cpp)/pyadamas`），0.951 一并修正；
  修正后的数值与 [RESULTS-0.756.md](RESULTS-0.756.md) 的历史口径一致（可用 fib / matmul 两例对照验证）。
- **绝对时间不可跨版本直接比**：本机多租户共享，单轮墙钟能差 2 倍。同机 0.950 vs 0.951 的
  交替 A/B（9 轮取最小）实测：wordfreq −0.7%、nbody −11.0%、binary_trees +2.3%、
  spectral_norm 在 +0.1%~+0.5% 与 +22% 之间抖动（后者是噪声）—— **0.951 未引入系统性性能回退**。
- 12 个用例的输出与 CPython / Go / C++ 全部逐字节一致（JSON 里 `output_same` 全为 true）。
