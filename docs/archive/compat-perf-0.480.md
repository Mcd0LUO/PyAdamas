# compatibility.md 旧性能节归档（0.470/0.480 口径）

> 原出处：`docs/compatibility.md` §四「当前性能」（2026-11-27 轮转，正文逐字保留）。
> 转入日期：2026-11-27。
> 口径：0.470/0.480 时代——`-O0` 相对 CPython 3.13 的倍数、逐个内置函数对比、`range` 惰性对象说明；
> 其中逐个内置函数对比引用的是 0.7/0.8 时代数字，**不是当前 HEAD 的实测**。
> 为何归档：当前文档只保留「现在是什么 / 当前口径 / 下一步」；正文 §四 已改为口径与指针。
> 当前口径入口：[bench/compare/RESULTS-0.480.md](../../bench/compare/RESULTS-0.480.md)（墙钟四语言对比）、
> [tools/perf_baseline.txt](../../tools/perf_baseline.txt)（12 基准指令数基线）、CHANGELOG 0.695（最新性能记录）。
> 归档文件不再修改；需要更正历史事实时在本文件头加注。

## 四、当前性能

> **0.480 复核（默认 `-O2` 管线）**：12 个经典基准与 CPython / Go / C++ 的同机对比表在
> [bench/compare/RESULTS-0.480.md](../bench/compare/RESULTS-0.480.md)（每例 `--rebuild`、
> 跑 5 次取最小、绑核）。要点：12 例全部快于 CPython（4.6× ~ 57.1×）；**spectral_norm 26.0 ms**
> （Go 16.1 / C++ 14.0，即 1.61× Go、1.86× C++）；obj_dispatch 291.9 ms 是唯一显著落后项
> （Codon 113.6 ms，2.57×；开 `PYADAMAS_BORROW_OPT=1` 后 202.2 ms / 1.78×，该开关按
> [experiment-switches.md](experiment-switches.md) 保持 opt-in）。
> 生成码的用户态指令数基线在 [tools/perf_baseline.txt](../tools/perf_baseline.txt)（0.480 刷新）。
> 向量化覆盖：12 例中 5 例命中（[vectorization-coverage.md](vectorization-coverage.md)）。
>
> 下面 `-O0` 一节是历史口径（0.7 时代），保留作对照。

`-O0` 构建的 PyAdamas 生成 `-O0` 风格的代码，对手是同机容器内的 CPython 3.13.5：

| 程序 | 相对 CPython 3.13 |
|---|---|
| `fib(35)`（递归 + 调用） | 约 16× |
| 2 亿次 `while` 累加 | 约 33× |
| 2000 万次方法调用 `a.add(1)` | 约 19× |

只看数量级就好：PyAdamas 的优化遍仍然很轻（折叠/内联/LICM/下标版本化/循环旋转/跨块 CSE，外加后端拷贝合并），赢在「静态类型 + 直接出机器码」；下表是 0.7 口径，0.74 默认 -O2，实际会更快。0.156 之后 `bench/` 的 mandelbrot 同机 release 26.4→12.0ms（约 CPython 23.3×），其余用例持平。
0.7 加入引用计数后，整数路径与 0.6.1 持平（不含临时堆值的语句/循环/
函数会把 RC 脚手架删掉）；方法调用因为 self 形参的 inc/dec 慢约 30%。

### 内置函数逐个对比

`bench/` 下有一套逐个内置函数的对比设施：同一份源码分别喂给 PyAdamas（编译成
原生二进制）和容器内的 CPython 3.13.5，按 CPython 的实测时间校准循环次数，
取多次运行的最小值，并扣掉进程启动开销（CPython 约 6ms，PyAdamas 约 0.5ms）。
口径与跑法见 [development.md](development.md#性能-bench)，逐项结果见
[bench/RESULTS.md](../bench/RESULTS.md)。

结果分四类：

1. **编译期折叠（34~55×）**：静态类型够用时这些内置直接在编译期算掉，循环
   里几乎免费——`isinstance` / `setattr` / `issubclass` / `callable` /
   `hasattr` / `getattr` / `type` / `id`。
2. **整数路径（19~35×）**：`len` / `abs` / `bool` / `range` / `pow` / `sum` /
   `min` / `max` / `hash` / `ord` / `reversed`。
3. **字符串格式化与容器构造（1.6~4.5×）**：`hex` / `bin` / `oct` / `repr` /
   `format` / `str` / `float` / `chr` 走运行时的通用实现，`list` / `tuple` /
   `set` / `frozenset` / `dict` / `map` 的拷贝建表也贵。
4. **其余**：`filter` 16.7×、`int` 15.4×、`round` 13.0×、`all` 10.1×、
   `print` 3.8~11.4×（I/O 主导）、`any` 7.2×、`next` 5.1×、`complex` 4.9×、
   `open` 1.1×（系统调用主导）。

`sorted` / `enumerate` / `zip` 在 0.87 / 0.88 之后也追上了：

| 内置 | 相对 CPython | 做法 |
|---|---|---|
| `sorted` | 约 1.1× | 0.87 换成 Timsort（稳定 + 自适应）；两边都是 C 实现的 Timsort，天花板就是打平 |
| `enumerate` | 约 30.9× | 0.88 在 `for` 里脱糖成计数循环，不再建 `[下标, 值]` 的元组表 |
| `zip` | 约 43.2× | 0.88 在 `for` 里脱糖成双游标，不再建元组表 |

注意：脱糖只覆盖 `for` 循环。`e = enumerate(xs)` / `list(zip(a, b))` 这种
当普通值用的写法仍然物化成列表（可以 `len`、下标），和以前一样。

### range 是惰性对象

`range(...)` 返回的是惰性对象（类型 `range[int]`）：只存起点、终点、步长，
元素按需算。`len(r)` / `r[i]` / `x in r` / `for x in r` / 推导式都不物化，
`range(10**9)` 只占几十字节。`list(r)` / `tuple(r)` / `sorted(r)` 这类需要
真列表时才物化。`repr(r)` 是 `"range(0, 10)"`，和 CPython 一样。

（以前 `range` 作为值使用会实体化成整数列表，`r = range(10**9)` 就是当场
造 10 亿个元素、8GB 内存。现在没有这个坑了。）

还剩一处差异：

- **range 不可变**：`r[0] = 1` 在 PyAdamas 是**编译期**报错（类型检查就拦住），
  CPython 是运行期 `TypeError`。range 也没有 list 的那些方法。

错误措辞按 CPython 对齐了：`min()/max()` 空序列是
`min() iterable argument is empty`，不可变对象的赋值是
`'tuple' object does not support item assignment` 这种 CPython 原话
（类型名不带参数）。
