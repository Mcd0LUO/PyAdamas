# 91 — R39/jcc2：JCC 热分支「两遍地址反馈 padding」管线（opt-in；obj_dispatch −4.4%）

> 主题：收割 R38 §4.4 的「10/18 基准有热 taken 越界分支」。
> **结论：管线实现并验证；生成本模块 asm 的热分支可定向修（obj_dispatch 单点 2 字节
> 死点 padding = 配对 −4.4% 墙钟），但运行期 rt.o 的热分支（sort_struct/rec_memo 等）
> 不可达，且静态可安全标热的收益 <0.2% —— 判为 **opt-in 工具，不做默认开关**。**
> 无编译器/运行期源码改动（仅 tools/ + docs/），不触发 build/difftest/ASan。

## 0. 口径与边界

- 机器：Intel Xeon Gold 6252（Cascade Lake，受 JCC erratum 影响），48C/96T，共享机
  loadavg 8–45（每轮结论都带同窗 COPY 对照与 p25–p75）。
- 编译器：`build/lead/pyadamas 0.952`（master `60eab05f`，未改一行 C++）；**私有模块缓存**
  `PYADAMAS_CACHE_DIR=/tmp/jcc2/cache`（不碰 `build/lead/modcache`），未构建 C++ 编译器。
- 用例：`bench/compare` 12 + `bench/realistic` 6（R39 口径，无 CPython 计时）。
- 测量：`tools/pin_ab.py`（绑核、ABBA 轮转、逐轮配对中位；每表附 **COPY=同二进制副本**
  对照，COPY 偏离 1.0 即该窗口不可用）。剖面：`valgrind --tool=callgrind --branch-sim=yes
  --dump-instr=yes --collect-jumps=yes`。
- 安全前提：改动只在「执行上不可达的死点」插 `.space D,0x90`；候选可执行文件必须过
  `jcc_layout.py check`（stdout 等价 + nop/对齐过滤后指令序列等价），否则不采信。

## 1. 管线（`tools/jcc_layout.py`）

两遍地址反馈，全部确定性、非基准特判：

1. **第一遍（地址）**：正常编译出可执行文件 → callgrind 采逐分支 `jcnd=taken/exec` →
   `objdump -d` 找出「热 taken（exec≥1e5、taken≥1e4）且跨 32B 边界 / 恰好结束在 32B
   边界」的 jcc（JCC erratum 软件判据）。
2. **映射回 asm**：命中函数按名字在 modcache 的 `mod.s` 里定位；函数内 jcc 序号在
   exe 与 .s 中一一对应（无汇编器展开/重排），据此把地址映射回源码行。
3. **选锚点**：只认「死点」标签 —— 前一条指令是 `jmp/ret/ud2` 的标签：任何跳转都落在
   标签之后，插入的填充字节**不在执行路径上**（decode 税 = 0）。优先取包含该热 jcc 的
   最内层回边循环头；否则取分支前最近的死点标签；一个都没有就跳过（不插进执行路径）。
4. **选 δ**：`D∈[1,32)` 逐个「重写候选 mod.s → `as` 重汇编 → 重测所有被跟踪热分支的
   函数内偏移」，取加权坏槽最少者（再重汇编 `.o`、缓存命中重链）。
5. **校验**：`check` 子命令跑两侧可执行文件比 stdout；反汇编两侧按函数比较「去掉 nop
   与对齐填充后」的指令序列（objdump 的符号注释也剥掉，避免重链后注释漂移假阳性）。

设计边界（重要）：工具只能 patch **生成本模块**的 asm。运行期 `rt.o` 由 C 编译，
不在 mod.s 里；且实测「在模块 .text 尾部追加 padding 平移后续 .text」会被各输入段
对齐吸收（追加 31B 只移动了 rt.o 前 5 个函数 31B，随后按 16/32B 对齐复位，
`bin_ins_keys`/`pa_list_sort` 等热函数地址不变）→ **运行期热分支不在本机制可达范围**。

## 2. 18 例审计：10/18 有热越界，但只有 6 例在生成码

阈值 exec≥1e5、taken≥1e4（口径同 R38 §4.4）；「生成码」= 命中函数定义在 mod.s。

| 用例 | 热越界 | 生成码 | 运行期 | 生成码 taken | 运行期 taken | 最重生成码 / 运行期 |
|---|---|---|---|---|---|---|
| obj_dispatch | 1 | 1 | 0 | 21,760,000 | 0 | `_pa_main` `je` / — |
| dict_wordfreq | 16 | 1 | 15 | 4,800,000 | 2,093,212 | `_pa_main` `je` / `rc_link` |
| rec_memo | 10 | 0 | 10 | 0 | 6,785,300 | — / `pa_dict_set` `js` |
| sort_struct | 5 | 0 | 5 | 0 | 12,909,570 | — / `bin_ins_keys` `jne` |
| str_build | 2 | 0 | 2 | 0 | 264,000 | — / `pa_rc_dec_slow` |
| wordfreq | 1 | 0 | 1 | 0 | 199,001 | — / `pa_rc_dec_slow` |
| nbody | 3 | 3 | 0 | 150,000 | 0 | `advance` |
| fannkuch | 1 | 1 | 0 | 104,936 | 0 | `fannkuch` |
| mandelbrot | 1 | 1 | 0 | 24,960 | 0 | `run` |
| nqueens | 1 | 1 | 0 | 14,200 | 0 | `place` |
| 其余 8 例（binary_trees/collatz/fasta/fib/matmul/sieve/spectral_norm/queue_sim） | 0 | 0 | 0 | 0 | 0 | — |

合计：**10/18 有热越界（与 R38 一致）**；生成码 taken 26.85M、运行期 taken 22.25M。
可被本管线定向修复的只有前者；其中最重者 obj_dispatch 21.76M。

## 3. A/B：obj_dispatch −4.4%，dict_wordfreq 噪声，其它太小测不出

全部 61/41 轮绑核配对，COPY 为同二进制副本（理想 1.000）。`fixed` = 本管线实际插入的
死点 padding 数。

| 用例 | fixed | 热 taken（生成码） | CAND/BASE 配对中位 | p25–p75 | COPY 对照 | 判定 |
|---|---|---|---|---|---|---|
| **obj_dispatch** | 1（δ=2） | 21.76M | **0.9559** | 0.9483–0.9679 | 1.0004 | **−4.4%（两窗口方向一致：0.974 / 0.956）** |
| obj_dispatch（窗口1，41 轮） | 1 | 21.76M | 0.9738 | 0.9613–0.9839 | 1.0004 | 同上 |
| dict_wordfreq | 1（δ=2） | 4.80M | 0.9985 | 0.9873–1.0103 | 0.9996 | 噪声内（运行期 15 个热分支主导） |
| nbody | 3（δ=5/1/1） | 0.15M | 0.9883 | 0.9700–1.0119 | 1.0106 | 噪声（用例仅 ~8ms） |
| fannkuch | 1（δ=2） | 0.105M | 1.0080 | 0.9753–1.0494 | 1.0145 | 噪声（~5.7ms） |
| mandelbrot | 1（δ=1） | 0.025M | 0.9942 | 0.9775–1.0090 | 0.9950 | 噪声（~11.5ms） |
| nqueens | 0（无死点锚点） | 0.014M | 0.9987 | 0.9944–1.0082 | 0.9999 | 无操作（候选=基线） |

obj_dispatch 的机制解释：热循环体里 `je .Lvleafhit_72`（21.76M taken，2 字节指令
恰好结束在 32B 边界），delta=2 的 2 字节死填充把它从 off32=30「end」槽平移到
off32=0；代价 0 条执行路径上的字节。窗口 2 观察到 −4.4%，与「每次 taken 罚 ~1 cycle」
（21.76M × ~1 cycle ≈ 140ms 程序 ~3% 量级）自洽；同时把循环里另一个冷 jcc 移进坏槽
（taken≈0，按模型无罚）。

dict_wordfreq 的 4.8M 生成码热分支同样修掉，但 15 个运行期热分支仍在（2.09M taken），
预期收益 ~0.5%，落在 61 轮噪声带内。

## 4. 默认开评估：静态可安全标热的收益 <0.2% —— 不做默认开关

默认开不能用 callgrind（编译期没有运行时剖面），只能静态推断。保守且可证明安全的
静态热 = **回边 jcc**（每轮循环都 taken）。全 18 例生成码里的统计：

- 静态越界的回边 jcc 共 12 个（其中 8 个在 binary_trees/collatz/fasta/fib/matmul/sieve/
  spectral_norm/wordfreq 里 taken 低于热阈值或 0 taken）；
- 热回边 jcc 只有 **fannkuch（104,936 taken）+ nbody（150,000 taken）** 两处，
  合计 0.255M taken —— 按 obj_dispatch 的每 taken ~1 cycle 折算 <0.2% 墙钟，处于噪声带；
- **obj_dispatch（21.76M）与 dict_wordfreq（4.8M）的热分支都是循环内前向 `je`**（虚调用
  守卫链），静态回边规则根本覆盖不到；要覆盖只能把「循环体内全部 jcc」都算热，
  等于把 queue_sim 那种「给从不 taken 的冷分支补填充」的钝器重新引入（R38 §4.1 已判负）。

因此：**没有可默认开的新开关**，不新增 registry/缓存键；机制以 opt-in 工具存在
（需要部署方提供 callgrind 剖面，属于「profile-guided layout」而非编译器默认行为）。

## 5. 负结论与边界（明确记录）

1. **运行期热分支不可达**：sort_struct（12.91M taken，`bin_ins_keys`/`merge_at_keys`/
   `pa_list_sort`）、rec_memo（6.79M，`pa_dict_set`）、wordfreq/str_build 的热越界全在
   rt.o；模块级 padding 被输入段对齐吸收（§1）。要收割它们需要「运行期 C 也走同一套
   `gcc -S` → padding → `as`」的构建级管线，属独立立项，且会改变全程序布局（风险面大）。
2. **queue_sim/其它 8 例基线本来就干净**（热越界 0）→ 对它们是回归哨兵，不是收益源。
3. **全局 `as -mbranches-within-32B-boundaries` 仍不采用**：R38 已判负（queue_sim +3.3%），
   本管线选的是「按 taken 定向、死点填充、零执行成本」，与之不同。
4. **`dict_wordfreq` 未测出收益**：单点 4.8M taken 预期 ~0.5%，61 轮噪声带
   （p25–p75 0.987–1.010）无法判正；按「收益 <噪声不宣称」原则记中性。
5. 短基准（nbody 8ms / fannkuch 5.7ms / mandelbrot 11.5ms）的 A/B 分辨率不足 ~1%，
   表中判噪声；未把它们算作收益。

## 6. 工具用法（复现）

```bash
# 0) 私有缓存，避免污染 build/lead/modcache（工具会原地改 mod.s/mod.o，.orig 备份可回滚）
export PYADAMAS_CACHE_DIR=/tmp/jcc2/cache

# 1) 基线 + 剖面
build/lead/pyadamas build -O2 bench/realistic/obj_dispatch.py -o /tmp/od.base
valgrind --tool=callgrind --branch-sim=yes --dump-instr=yes --collect-jumps=yes \
    --callgrind-out-file=/tmp/od.cg /tmp/od.base

# 2) 两遍管线：审计 → 死点 padding → 重汇编重链
python3 tools/jcc_layout.py patch --bench bench/realistic/obj_dispatch.py \
    --compiler build/lead/pyadamas --cache /tmp/jcc2/cache --cg /tmp/od.cg -o /tmp/od.cand

# 3) 语义校验（stdout + nop 过滤后指令序列逐条）
python3 tools/jcc_layout.py check /tmp/od.cand.base /tmp/od.cand

# 4) 配对 A/B（一定要带 COPY 对照；p25–p75 覆盖 1.0 即噪声）
cp /tmp/od.cand.base /tmp/od.copy
python3 tools/pin_ab.py 61 auto BASE=/tmp/od.cand.base CAND=/tmp/od.cand COPY=/tmp/od.copy
```

## 7. 风险 / 未验证

- 共享机 loadavg 8–45：obj_dispatch 的 −4.4% 在两个独立窗口方向一致且 COPY 紧（1.0004），
  但幅度（−2.6% ~ −4.4%）只能当量级；其余用例未观测到 >噪声 的收益。
- 剖面阈值（exec≥1e5/taken≥1e4）沿用 R38；更低的阈值会多抓冷分支，收益未验证。
- 工具依赖 GNU binutils（objdump 的 `<sym+off>` 分块/注释格式已做兼容）+ `as --64`，
  只支持 ELF/GNU x86-64；Win64 交叉目标不适用。
- 未做「多次 iterated 修复直到全清」的收敛性评测（本次每个用例 ≤16 个 patch，实际最多 3 个）。
- 未跑 12 基准 instructions:u 侧的口径（本轮只看墙钟）：padding 不增加执行指令，Ir 预期不变，
  但未实测记录。
