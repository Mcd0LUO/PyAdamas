# bench

性能基准目录。**R39 起 benchmark 输出不再有 CPython**：CPython 只在正确性 oracle
（`tests/`、`checkall` 的 12 基准输出比对）里保留，不参与任何计时 / 对比 / 表格。
三套基准：

| 目录 | 内容 | 语言 |
|---|---|---|
| `builtins/` | 53 个内置函数微基准 + 1 个启动基线（`run_bench.py`） | 只测 PyAdamas 绝对耗时 |
| `compare/` | 12 个经典算法基准（`run_compare.py`） | PyAdamas / Go / C++ |
| `realistic/` | 6 个真实程序形态长跑基准（`run_realistic.py`） | PyAdamas / Go |
| `p36/` | P36 基线重建：6 个规范 realistic 任务 + 经典长版 + 仅展示变体（`README.md`） | PyAdamas / Go / C++ / C / Rust |

`bench/compare/RESULTS-*.md` 是含 CPython 口径的历史快照，**保留原样不改数字**；
需要对照时按「历史：含 CPython 口径」读，新结论不要引用其中的 CPython 列。

## 内置函数 bench（`bench/run_bench.py`）

逐个内置函数的 PyAdamas 性能：同一份源码编译成原生二进制跑，编译时间不计入。

```bash
cd /w && python3 bench/run_bench.py                      # 全量（默认 16 路并行 + 每例绑核）
cd /w && python3 bench/run_bench.py 13_sum 32_sorted     # 只跑指定用例
cd /w && python3 bench/run_bench.py --repeat 5           # 每例取 5 次最小值
cd /w && python3 bench/run_bench.py --jobs 24            # 调整并行度（--jobs 1 串行）
cd /w && python3 bench/run_bench.py --no-linear          # 跳过 2N 线性检查，更快

# 出表：Markdown 快照 + 原始数据
cd /w && python3 bench/run_bench.py --md bench/RESULTS.md --json bench/report.json

# 不重跑，用已有结果重新出表（改了表格格式时用）
cd /w && python3 bench/run_bench.py --from-json bench/report.json --md bench/RESULTS.md
```

表格直接打在 stdout 上。`report.json` 与 `RESULTS.md` 是同一次实测的原始数据和快照，
机器相关；对比 base/after 时必须用同样的 `--jobs` / `--repeat`。

## 对比两份结果

```bash
# 按 ns/op 归一化对比（两份结果的 N 不同也不会误判成变慢）
cd /w && python3 bench/cmp_bench.py --base bench/report.json --after /tmp/bench_after.json

# 只看变化最大的 10 行，并写一份 Markdown
cd /w && python3 bench/cmp_bench.py --base a.json --after b.json --head 10 --md /tmp/cmp.md
```

「自身变化」= base 的 ns/op ÷ after 的 ns/op，>1 表示 after 更快；超过
`--threshold`（默认 8%）才标「快/慢」，避免把噪声当结论。

## perf 采样

```bash
cd /w && bash bench/profile.sh 40_map          # 用例名，或直接给 .py 路径
PERF_FREQ=1999 bash bench/profile.sh 47_open   # 提高采样频率
```

脚本用 dev preset 编译（默认追加 `-g -fno-omit-frame-pointer`），`perf record`
一次后打印 self time 热点和调用链；`perf.data` 留在 `$TMPDIR/pya-prof/`。
需要内核允许 perf（`perf_event_paranoid <= 1` 或以 root 运行）。

## 加一个用例

复制 `bench/builtins/` 下现成的 `.py`，改三处：文件名（`<序号>_<内置名>.py`）、
第一行的说明（`# <名字> —— <说明>`，驱动会把它写进结果表）、以及 `N = `
那一行后面的初值。正文只要 **PyAdamas 能跑通**（不再要求 CPython 也能跑）。
加完跑一次 `python3 bench/run_bench.py --calibrate <用例前缀>`，把打印的
`N_TABLE` 条目粘回 `bench/run_bench.py` 的固定表。

## 用例怎么设计的

`bench/builtins/<序号>_<内置名>.py` 每个文件测一个内置函数，第一行是
`N = <整数>`（驱动用 `N_TABLE` 的固定值覆盖它）。

三条规则，都是为了让 ns/op 有意义：

1. **参数必须随循环变化。** 写 `len(S)`（`S` 是常量）的话，PyAdamas 的 LICM
   会把整个调用提到循环外，测出来的是「优化器有多强」，不是「`len` 有多贵」。
   所以取值一律走 `S[i % 64]` 这种下标，或者直接用循环变量。
2. **容器类内置先改写再消费。** `sum(T)`（`T` 是常量）同样会被提出来。
   用例里每轮先 `T[i % 64] = i` 再调用，`T` 被改了就提不动了。
3. **结果要打印出来。** 末尾 `print(total)`，避免整段被当成死代码删掉。

驱动脚本还会用 `2N` 再跑一次 PyAdamas：耗时没有跟着翻倍，就说明循环体被优化
掉了（提出 / 常量折叠 / DCE），这时候数字只能当「优化器收益」看，不能当
「内置函数成本」看。表格里的「线性」列就是这个检查的结果。

R39 起不再比对 CPython 输出：`44_hash` / `46_id` 这类与 CPython 语义不同的用例
只记录 PyAdamas 自身耗时。

## 已知口径

- 计时取多次运行的**最小值**：噪声只会让时间变长，不会变短。
- 每个用例绑定到独立 CPU 运行：毫秒级的原生二进制跨核迁移会带来 1.5–2.4× 的
  虚假开销，不绑核的数字不可比。base/after 必须用同样的并行度和绑定方式。
- `N` 是 `bench/run_bench.py` 里的固定表 `N_TABLE`（按 PyAdamas 实测校准到约
  0.25 秒）。同一个用例在不同机器上绝对耗时不同，跨版本/跨机器比较用 **ns/op**
  或 `bench/cmp_bench.py` 的归一化比值，不要比裸 ms。
- 「净」耗时扣掉了进程启动开销（`00_baseline` 用例实测：PyAdamas 约 0.8 ms）。
- PyAdamas 侧只算**运行**时间，不含编译时间；编译是静态编译，不参与每次运行。
- CPU 频率、邻居负载仍会影响结果，量级看就好；对比时建议同样参数跑两轮取中位数。

## 墙钟口径：以后只认 pin-min（R22 起）

共享机上旧口径不可信：`run_compare.py` 默认每种语言「连跑 N 次取最小」，但几种
语言是分批测的，一次 ±1.5ms 的系统抖动作用在 10ms 级用例上就是 15%。R17 的
nbody「1.22×」、R19–R21 表里 nqueens/spectral 的 30% 漂移都是这么来的。

新口径 `--pin`（opt-in，不传时默认行为逐字节不变）固定四件事：

1. 所有语言的 runner（PyAdamas/Go/C++）都 `taskset -c <cpu>` 绑到同一个
   **空闲逻辑核**；选核时采样 `/proc/stat` 的忙闲差，并避开超线程兄弟在忙的核；
2. 每轮每种语言各跑一次，顺序按轮打乱 + 奇数轮反转（ABBA），系统漂移平均到
   各语言，而不是系统性压在某一种上；
3. 默认 15 轮，取 min（干净样本），同时报 median/p10；median/min >1.10 的行
   标「不可信」；
4. 每例测量前在测量核上先烧 200ms 拉高 cpufreq（空闲核常驻 1.0GHz，短用例
   前几轮会天然慢 2×），并记录起止 loadavg、核号、频率、governor。

```bash
# 经典 12 基准：pin-min 口径（推荐；--pin 下 --repeat 不生效）
PYADAMAS_BIN=$PWD/build/lead/pyadamas python3 bench/compare/run_compare.py \
    --pin --pin-rounds 15 --json /tmp/pin.json --md /tmp/pin.md

# realistic 6 例：pa/Go，pin-min 是默认口径（--no-pin 回退旧口径）
PYADAMAS_BIN=$PWD/build/lead/pyadamas python3 bench/realistic/run_realistic.py \
    --rounds 15 --json /tmp/real.json --md /tmp/real.md
```

**结论口径**：以后性能结论只认 pin-min 的 min（且该行 median/min ≤1.10）；
旧 `--repeat`/`--merge` 表只能横向看数量级，不能判 ±10% 以内的胜负。JSON 里
保留了每种语言的 `samples`，可分位数重算/复核。

## 三语言经典基准（`bench/compare/`）

同一份算法用 **PyAdamas / Go / C++** 各写一遍（`.py` 由 PyAdamas 编译，同名
`.go` / `.cpp` 是手写实现），比墙钟时间并核对三份输出逐字节一致。

```bash
# 推荐：pin-min 口径（绑核 + 15 轮交替，见上一节），一次出表
PYADAMAS_BIN=$PWD/build/lead/pyadamas python3 bench/compare/run_compare.py \
    --pin --pin-rounds 15 --json /tmp/pin.json --md /tmp/pin.md

# 历史对照：旧口径（不绑核、分批测）。判 ±10% 以内的胜负请勿使用。
PYADAMAS_BIN=$PWD/build/lead/pyadamas python3 bench/compare/run_compare.py \
    --repeat 9 --json /tmp/r1.json
PYADAMAS_BIN=$PWD/build/lead/pyadamas python3 bench/compare/run_compare.py \
    --merge /tmp/r1.json /tmp/r2.json /tmp/r3.json \
    --md bench/compare/RESULTS.md --json bench/compare/report.json
```

加一个用例：在同目录写 `<名字>.py` / `.go` / `.cpp` 三份，**三份的 `N` 必须相同**
（驱动读 `N = <int>` / `const N = <int>` / `static const int N = <int>;`），
输出必须逐字节一致 —— 不一致的行会在表里标 **否**。

口径：

- PyAdamas 每次 `--rebuild` 强制真编译。modcache 的键不含编译器版本，命中旧
  产物会量出和上次一模一样的二进制；
- 新结论一律用 `--pin`（上一节）；旧 `--repeat`/`--merge` 多轮取最小是历史
  口径，只用于和旧 RESULTS-*.md 对照，不能判 ±10% 以内的胜负；
- 表里给 **pa/Go** 与 **pa/C++** 两组比值（pa 时间 ÷ 对方时间，<1 表示 pa 更快）；
  非 pin 表的结论行还会按「Go/C++ 中的较快者」统计明显快/慢的个数。
