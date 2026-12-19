# 68 — R27 结果：fib 0.93（反超 Go）、queue_sim 1.37、str_build 1.48、binary_trees 1.15（2026-12-10）

> 五路：① 自递归栈守卫冷路径化 → **fib pa/Go 1.08→0.93（反超 Go）**；② str_build 槽转发/ASCII 下标/str(int) 范围/append kind/grow64（Ir −9.5%，pin 1.59→1.48）；③ queue_sim self_suffix ITUPLE 内联释放 + 宽口径槽转发（Ir −6.4%，pin 1.37）；④ 退出清扫快路径 + 实例全局 RC 折叠（binary_trees Ir −11%，但 **EXIT_DEC_ELIDE 因 obj_dispatch 退化默认关**）；⑤ net M≥4 缩放第二判据。

## 0. 闸门

- full：suite **804/0**、difftest **734/0**、cache_key PASS、bench-12x4 **48/48 逐字节**、win64、mn_skeleton、check_size。
- **ASan 全量 804/0**；**net 门禁 PASS**（A/B ≤15% + **M≥4 缩放比 ≤10%** 新判据、稳定性 120/120）。

## 1. fib：自递归栈守卫冷路径化（`PYADAMAS_GUARD_COLD`，默认开）

- 旧序言 `cmpq floor; jae 1f; call pa_recursion_guard; 1:` 的 `jae` 是每次函数调用都 taken 的条件跳转；改为热路径 fall-through、越界跳函数末尾冷块（call + jmp 回入口）。只给**自递归函数**（其余函数序言逐字节不变，避免 fasta 级地址抖动）。
- 实测：fib pin **18.1→16.4ms**，**pa/Go 1.08→0.93**（Go 17.6ms）；Ir 95,523,244→95,523,267（冷块不执行）；nqueens/binary_trees 复测无退化；其余 14 例产物逐字节相同。
- 机制诊断：完全去掉守卫 fib 18.5→13.8ms（−25%）；冷块形态回收约 3/4；寄存器化 floor（%r15）可到 14.2ms（≈0.82）但需 ABI 级保留寄存器（callee pool 6→5），留作下轮候选。

## 2. str_build：五项后端/运行期优化（Ir −9.5%，pin 1.59→1.48）

- `SLOT_FWD`：GC 扫描栈槽的 str 下标取值→store.slot 直写、store.slot→紧邻 load(唯一读者 Cmp) 别名 %rax（每字符省 3 条）。
- `STR_IDX_ASCII`：pub==len 后删冗余字节 <0x80 检查；`I2S_RANGE`：`str(x % C)` 恒在 [0,10) 删慢路；`APPEND_KIND`：局部 list 槽由 `list.new(_,1)` 创建且只被 heap==1 append ⇒ 删 kind 守卫；`LIST_GROW64`：8 槽满直接跳 64（少一次增长+拷贝+池往返）。
- 实测：str_build Ir **537.2M → 486.3M（−9.48%）**、fasta −4.2%，其余 16 例 asm 逐字节不变；墙钟 68.2→62.2ms（0.913），**pin 1.59→1.48**。

## 3. queue_sim：self_suffix ITUPLE 内联释放 + 宽口径槽转发（Ir −6.4%，pin 1.37）

- `SUFFIX_ITUP_FAST`：self_suffix 的 queue 前进（hi==n、0<lo≤4）内联「rc=0 + 挂回专用池」（head/count 批量，只付 2 次 TLS）；`SLOT_FWD_WIDE`：块内 store.slot→load.slot 窄口径转发（单次使用/紧跟/无调用/单定义）；下标 data 指针复用基址从内存推广到寄存器；ITUPLE 池上限单一事实源。
- 实测：queue_sim Ir **380.93M → 356.61M（−6.39%）**（slice_fast 57.59M→1.64M，Bc 64.83M→59.01M）；pin 47.06→44.66ms，**pa/Go 1.53→1.37**。

## 4. 退出清扫快路径 + EXIT_DEC_ELIDE（binary_trees Ir −11%，但默认关）

- `PYADAMAS_FAST_EXIT`（默认开）：`gc_shutdown` 清扫段整表释放（不逐对象 rc_unlink/删索引），实例块仍回 slab 池。
- `PYADAMAS_EXIT_DEC_ELIDE`（**默认关/opt-in**）：类实例全局改发 `pa_rc_dec_exit`（交给 gc_shutdown 整链释放）。binary_trees Ir **−11.07%**、pin 0.971；**但 obj_dispatch 热循环退化**：模块级 for 循环变量是堆全局 → 每轮多一对 rc_inc/rc_dec，Ir 1.129G→2.73G、墙钟 0.15→0.32s（根因：global forwarding 在该路径被关掉，未查清）→ **回滚默认值**，=1 可复现，修好再翻。
- 负结论（short2）：binary_trees 1.15 / fannkuch 1.18 在本窗口不可复现（pa/go 波动 1.03–1.22，启动开销占 wall 50%+），两者属噪声级；真正结构差距是 binary_trees `Node.left` unknown → 全程序开 rc_index（估 −25% Ir，下轮：隐式字段类型定型 + 重查）。

## 5. 网络：M≥4 缩放第二判据 + 失败复核轮

- `gate.py` 新判据：基线=同次运行 base 运行期的缩放 S_base=T(M)/T(1)，要求 S_new/S_base ≥ 1−10%；只查 base_scale≥1.25× 的多连接场景（pp-8p/32p、udp-8p）；`--retry-rounds 2` 对超阈值格追加样本再判。
- 注入实验有效性：主判据 15% 放过的 −14.0% 缩放退化被第二判据抓到；复核轮不掩盖真回退（追加 21 轮后仍 FAIL）。
- 噪声实测：无复核 24 样本缩放比 0.965–1.079（最差 −3.5%）；主判据 8% 在 loadavg 5–9 已边缘（p5=0.954），**复核开+runs=7 在 loadavg 7.7–10.5 三轮 3/3 PASS**（elapsed 24.5→25–29s）。结论：共享机保留 15%，安静窗口用 `CHECKALL_NET_MAX_REGRESS=8`。
- 负结论：未发现 M=4/8 真实退化（对负载极敏感，不把绝对数写死作门禁）。

## 6. 12 基准 pin-min（R27 收尾，15 轮，loadavg 4.0）

| 用例 | PyAdamas | Go | C++ | pa/Go | R26→R27 |
|---|---|---|---|---|---|
| mandelbrot | 11.4 ms | 17.6 | 15.2 | **0.65** | = |
| wordfreq | 16.0 ms | 22.2 | 18.1 | **0.72** | = |
| nbody | 8.0 ms | 10.9 | 8.8 | **0.74** | = |
| matmul | 3.8 ms | 4.9 | 4.7 | **0.78** | = |
| spectral_norm | 13.4 ms | 16.1 | 14.0 | **0.84** | = |
| collatz | 13.5 ms | 15.7 | 13.0 | **0.86** | = |
| sieve | 5.9 ms | 6.6 | 5.8 | **0.89** | 1.00 → 0.89 |
| **fib** | 16.3 ms | 17.5 | 8.1 | **0.93** | 1.08 → **0.93** |
| fasta | 3.4 ms | 3.4 | 3.5 | 1.01 | = |
| fannkuch | 6.4 ms | 5.9 | 4.2 | 1.09 | =（噪声） |
| nqueens | 73.3 ms | 64.7 | 63.8 | 1.13 | = |
| binary_trees | 3.5 ms | 3.1 | 3.0 | 1.15 | =（噪声级） |

realistic（11 轮）：**queue_sim 1.37**（1.51→1.37）、**str_build 1.48**（1.59→1.48）、dict_wordfreq 1.02、obj_dispatch 0.82、sort_struct 0.81、rec_memo 0.65。

## 7. Ir 变化（R26 → R27）

| 用例 | R26 | R27 | 变化 |
|---|---|---|---|
| fib | 95.52M | 95.52M | ±0（墙钟 −10%，冷守卫） |
| str_build | 540.92M | **486.27M** | **−9.48%**（五项优化） |
| queue_sim | 380.93M | **356.61M** | **−6.39%**（ITUPLE 内联 + 宽转发） |
| binary_trees | 4.80M | 4.27M（opt-in exit elide）/ 4.80M（默认） | opt-in −11.07% |
| fasta | 3.33M | 3.19M | −4.2% |

## 8. 代码组织

- `block.cpp` 1367 行超限 → 拆出 `src/backend/gen_block.cpp`（447 行），block.cpp 938 行。
- AsmGen 方法预算 250→255、字段 64→67（R27 五项发射/判据 + 三处发射状态，均已记录 12 号文档）；pass 数 29 不变。

## 9. 下一步

1. **修 EXIT_DEC_ELIDE 的 global forwarding 退化**（找到为什么模块级堆全局的 store→load 不再转发），恢复 binary_trees −11% 且不伤 obj_dispatch。
2. binary_trees：`Node.left` unknown → 隐式字段类型定型 + 重查 → 关 rc_index（估 −25% Ir）。
3. nqueens 1.13 剩余：数据相关误预测 83.85%（check 行）→ 前端/IPC 方向；fib 寄存器化 floor（%r15）候选 → 估 0.82。
4. 编译速度：PCH/unity 已判负；剩 runtime 变体（R22 已做）、`-g`（已关）、链接期（静态 libstdc++ 在链接前 0.5s 级）。
