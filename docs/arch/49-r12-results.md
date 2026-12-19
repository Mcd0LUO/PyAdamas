# 49 — R12 结果：循环旋转、RA 冷块降权、跨步散射、append 堆泛化、None 窄化（2026-12-10）

> 五路并行：① 循环旋转 IR pass（#23，BCE 之后）；② RA 冷块降权 + ilv 守卫 v2 + 只读槽别名；③ AVX2 4-lane 跨步散射 + Cmp 融合；④ append-fill 堆元素泛化；⑤ 赋值感知 None 窄化（自举 P0）。
> Ir：nqueens **−12.01%**、sieve **−30.39%**、fannkuch −3.49%，其余 ±0.00%。

## 0. 闸门

- full：suite **769/0**、difftest **700/0**、cache_key 48/48、bench-12x4 **48/48 逐字节**、win64、mn_skeleton、check_size。
- **ASan 全量 769/0**（runtime 新增堆元素批量填充）。

## 1. 指令数（R11 → R12）

| 用例 | R11 | R12 | 变化 | 归因 |
|---|---|---|---|---|
| **nqueens** | 241,901,254 | **212,845,962** | **−12.01%** | 循环旋转（−9.26M）+ RA 冷块降权（−8.01M）+ ilv 守卫 v2（−6.74M）+ 只读槽别名（−5.05M）的一部分 |
| **sieve** | 4,648,386 | **3,235,756** | **−30.39%** | AVX2 4-lane 跨步散射（−1.29M）+ Cmp 融合（−0.13M） |
| fannkuch | 33,316,151 | 32,151,833 | −3.49% | 循环旋转（`while temp[0]!=0` 回边） |
| 其余 9 例 | — | — | ±0.00% | — |

## 2. 循环旋转（`PYADAMAS_LOOP_ROTATE`，新 pass #23；默认开）

- 旧形状（#16）要求头块 branch 直接指向回边块；通用形状放宽为「头块 branch 后继 != 头块自己 + 单入口单回边」，因此 for/continue 多块循环体也能旋转：`while (c) { B }` → `if (c) { do { B } while (c) }`，条件求值次数逐点不变（h 入口 1 次 + latch 每轮 1 次）。
- **顺序是硬要求**：旋转必须晚于 BCE/ILV——BCE 按自然循环回边定位头块，先旋转会让 BCE 匹配不到（实测 nqueens BCE −31M 全丢、净 +12.9%）。故新增 #23 在 #16 之后、24 个注册点 → 25 个。
- 实测 nqueens −9.26M（指令级动态 jmp 11.00M→1.74M）、fannkuch −1.16M；其余 10 例 ±0；`=0` 时 12 例 asm 逐字节回退。
- 文件行数超限：实现拆到 `src/opt/loop_rotate.cpp`（loop.cpp 1263→956 行）。

## 3. nqueens RA/守卫（`PYADAMAS_RA_COLDW` / `PYADAMAS_ILV_GUARD_V2` / `PYADAMAS_RA_SLOTALIAS`，默认开）

- **RA 冷块降权**：版本化 pass 把被克隆的原循环体标为回退冷路径，`assign_global_vreg_regs` 对冷块使用点不计循环深度，热副本优先拿 callee-saved；`row+c`/`row-c+n` 从冷版克隆手里拿回 %r15/%rbp。
- **ilv 守卫 v2**：取消 R11 SLIM 的基址/长度缓存（实测净负：缓存值跨检查块要栈中转），把「off 是编译期常量 0」纳入便宜化；守卫 60→52 条/次进入。
- **只读槽别名**：把 RA_OPT 的 P2（含 `reg_users==1` 单射门禁）独立默认开；P1 仍默认关。
- 实测（隔离）：V2 −6.74M、COLDW −8.01M、SLOTALIAS −5.05M；其余 11 例逐位相同。

## 4. sieve 跨步散射（`PYADAMAS_AVX2_SCATTER` / `PYADAMAS_AVX2_CMPFUSE`，默认开）

- 不变量步长 `while q<n: xs[q]=v; q+=p` 的 4-lane 散射写：J1 复用成全下标 J3=q+3p，三个负基址覆盖 lane 0..3，每轮 4 store + lea + cmp + jl = **7 条/4 元素（3.0→1.75 条/元素）**；无 VEX 指令，不做运行时派发；写值限 imm32。
- 4-lane Eq 谓词归约融合：`acc += (a[i]==c)` 的 0/1 只被归约加法使用且相邻时，`vpcmpeqq` 掩码直接 `vpsubq` 累加（模 2^64 同群）。
- 新用例 `vect_stride_scatter.py`（n%4、小 n、imm32 边界、非 imm 回退、多 p）。

## 5. append-fill 堆泛化（`PYADAMAS_APPEND_FILL_HEAP`，默认开）

- 运行时：一次扩容 + 引用一次加 n（`h->rc += n`，统计/已死/近永生退逐次）+ AVX2 批量写 + **len 最后发布**（GC 只能看到旧 len，发布前插入屏障标灰一次）。
- 判据额外要求：元素/值静态类型都确定是堆（Optional/None/unknown 拒绝）、值表达式不分配对象（Constant/Name，保证 `is` 身份语义）。
- 实测：`append_fill_heap.py` Ir 16.43M→10.30M（−37.3%）；`stdlib/textwrap._expand_tabs` 驱动 Ir 985.05M→720.37M（−26.87%，墙钟 −25.3%）；`argparse.format_usage` 填充点 −52%。12 基准 asm 逐字节不变。

## 6. 自举 P0：赋值感知 None 窄化（`PYADAMAS_NARROW_FLOW`，默认开）

- `if v is None:` 真值分支把 Optional 收窄成 None 类型，分支内赋值走「None→确定类型」路径；`a or b` 对非末位操作数去 None。
- 实测：`tools/*.py` 15 个仓库工具 `check` 错误 77→64、`may be None` 13→0；CPython 3.14 stdlib default 504/626（新增 `pickletools.py`）；12 基准 asm 12/12 逐字节相同。
- 已知未修：`if not v:`（假值可能是 None 或空容器）、属性目标 `self.v is None`。

## 7. 恢复 R11 漏合的自举交付

R11 的 `p19-bootstrap` 分支（`012a713a`：`docs/self-hosting.md`、`tools/selfhost_audit.sh`、dataclass field 工厂 v2）当时未合入 p19-int 就被清理，本轮从对象库恢复并合入（本轮 suite 的 `module:dc_dataclass` 即其用例，expect 块尾换行已修）。

## 8. 四语言基准（R12 收尾，`--repeat 7`，loadavg 5.3）

| 用例 | PyAdamas | Go | C++ | pa/最快编译实现 |
|---|---|---|---|---|
| matmul | 2.5 ms | 8.2 | 7.1 | **0.35** |
| fasta | 2.0 ms | 4.6 | 4.2 | **0.48** |
| mandelbrot | 12.6 ms | 28.0 | 26.2 | **0.48** |
| binary_trees | 2.3 ms | 4.7 | 3.8 | **0.61** |
| nbody | 8.9 ms | 13.0 | 14.0 | **0.68** |
| sieve | 8.7 ms | 11.3 | 7.9 | 1.10（Ir 3.24M，R11 前 4.65M） |
| spectral_norm | 13.6 ms | 15.9 | 12.7 | 1.07 |
| collatz | 13.7 ms | 15.0 | 11.8 | 1.17 |
| wordfreq | 18.4 ms | 21.9 | 16.4 | 1.12 |
| nqueens | 94.1 ms | 63.8 | 61.9 | 1.52（Ir −12% 后墙钟未同步，受分支/布局敏感影响） |
| fib | 29.3 ms | 17.4 | 15.2 | 1.93（该轮噪声；Ir 109.6M） |
| fannkuch | 8.6 ms | 11.6 | 4.3 | 2.00（C++ 对照） |

## 9. 下一步

1. nqueens 墙钟未随 Ir 同步：需要 A/B 定位（分支预测/I-cache/DSB），或继续削 Ir。
2. sieve 剩余 3.24M：q 循环已 1.75 条/元素；扫描循环残量（4-lane 化）。
3. append-fill 泛化后：真实负载（textwrap/argparse）证明有效，可推广到 dict/set 批量构造。
4. 自举 P0 后续：`if not v:` 的窄化（需区分 None 与空容器语义）、`if self.v is None` 属性目标。
5. 编译速度：PCH 在 J≤5 环境实测（R11 数据 −14.6%），可考虑 CI 预设。
