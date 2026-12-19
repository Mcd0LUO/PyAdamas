# 111 — R52 结果：INLINE_OPT 进 -O2 默认（fib pa/C++ 1.85→1.67）、覆盖 129→133、driver 头链瘦身（check −9.2%）（2026-12-12）

> 三轨：① **optlead**——`INLINE_OPT` 从 -O3 提升为 **-O2 默认**（15 轮 pin：12+6 基准无非负回退、fib **−7.7%**；fib vs C++ **1.80→1.67**）；`SELF_UNROLL_LAYERS=2` opt-in 实测 fib **−20.8%（pa/C++ 1.32）**，因栈深度语义偏差未默认。② **cover1**——for 类迭代续接/类下标/模块接口（accepted **129→133**、canonical 417/417）。③ **hdr1**——driver 头链瘦身：check.cpp 单编 **−9.2%**、build_units **−9.6%**、driver 簇 −4.6% CPU；clean 中性（−0.3% 噪声内）；全语料 asm **856/856 逐字节**。

## 0. 闸门（合并后实跑）

- **T5（--merge --full）全绿**；**stage2 fixed-point PASS 145.5s**（P1==P2、stage2==stage3、行为等价 43/48）。
- stage1 分层 **6/6 ACCEPT**；canonical **417/417**（429,343 行 asm）；check_size/split_check 通过。
- corpus（745）：**accepted 133、IR 133、asm 133（全逐字节，0 回退）**。

## 1. INLINE_OPT 进 -O2 默认 + fib 专项（optlead）

- 改动：`prog.inline_opt` 未设 env 时取 `opt_level >= 2`（原 `gate()` 仅 -O3）；显式 `PYADAMAS_INLINE_OPT=0` 仍可关。只翻默认值、无新代码路径；旧产物可逐字节复现（`=0` 与 master 18/18 + 空程序相同；新默认 = 旧 `=1` 18/18 相同）。
- **复测判定（15 轮 pin ABBA）**：12 基准仅 fib PAIRED **0.9229 [0.9144,0.9332]（−7.7%）**；其余 16 例 0.9945–1.0034、realistic 0.9977–1.0019（A/A 噪声带 ±0.6%）；18+空程序 **15/18 产物逐字节相同** → **无非负回退，默认化通过**。
- **fib vs C++（同窗 15 轮，两窗口）**：**1.8024 → 1.6764 [1.6673,1.6851]（W1）/ 1.6653（W2）**，达到 ≤1.75 且 ≤1.7（本轮 pin 复核 1.71）。
- fib 残差归因（cachegrind）：默认 L1 Ir 77.80M / 条件误预测 1.088M vs C++ 56.41M / 0.547M（×1.38 / ×1.99）→ 墙钟由误预测主导；g++ 15.2 `-O2` 的 `tailr1` 把 `fib(n-1)+fib(n-2)` 变形成「尾递归模加法」单递归+累加器循环（`-fno-optimize-sibling-calls` 可证），不是序言/寄存器（C++ 帧更大仍快）。
- 门限矩阵：`inline#1` 48/12/24/256 与 fib 无关（递归 callee 排除）；`self_unroll` 层 1 界已命中、放宽零影响；**唯一有效杠杆是层数**：`PYADAMAS_SELF_UNROLL_LAYERS=2` → fib **−20.8%（0.7922 [0.7825,0.8057]）**、**pa/C++ 1.32**（1.3394/1.3225 两窗口）、17/18 产物不变、opt-in 路径 difftest 744/0。**默认未动**（栈深度语义偏差随层数加深 ×3.5，需专测拍板）。
- 风险：默认化使 self_unroll「栈深度减半」从 opt-in 变 -O2 生产默认（-O0/-O1 不受影响，=0 逃生）；依赖 RecursionError 触发深度的用户代码未单测。

## 2. 覆盖：for 类迭代续接 / 类下标 / 模块接口（cover1）

- 新增 `selfhost/lower_for_cls.py`（419 行）：`__iter__` 返回 generator→`pa_gen_next_opt` 循环；list/str/bytes/tuple→序列 index 循环；unknown(object)→`pa_any_iter_list`+list[unknown] 循环；`list(类实例)` 物化；类下标读写→`__getitem__/__setitem__` vcall；unknown 槽 slot_owned 出口释放；asm 补 `pa_gen_next_opt/pa_any_iter_list`；模块接口前向引用字符串注解/跨模块类名/常量名默认值/yield 模块类方法→generator[unknown]/from-import 类名构造。
- 数据：corpus accepted **129→133**（IR 133、asm 133、0 回退；解锁 weakref_weakset、393_configparser_mutation、91_csv、ann_io_from）；canonical **417/417**（+3）；stage1 6/6；fixedpoint P1==P2（2,745,549 行）。
- 负结论：`361_tarfile_memory` 仍 fail-closed——非 ASCII bytes 字面量 `b"\x00\x01\x02\xff"` 要求 IR 原样字节，pa 字符串池为 UTF-8 无法无损表示（需改字符串表示/IR 序列化）；`list[unknown]` 直接迭代（295/485/488/513/hugepage_list）**故意 fail-closed**（stage0 会回填洞成 list[int]、pa 无推断，放开会假 accepted）。

## 3. driver 头链瘦身（hdr1，编译速度 objective）

- 新增 `src/driver/build_check.h`（`CheckLookup/check_hard_errors/load_check_lookup` 从 build.h 拆出，check.cpp 不再引 `Program/ModuleUnit`）；`src/driver/timing.h`（`UnitTiming` 改 int64 纳秒 + `clock_gettime`，build_units 不再引 `<chrono>`）；`modules.h` 只前置声明；5 TU 去未用重模板头。
- 数据（同机 ABBA）：隔离单编 driver 簇 18 TU+main **93.01→88.73 CPU·s（−4.6%）**；check.cpp **9.41→8.54（−9.2%，parse 2.39→1.87）**、build_units 8.48→7.67（−9.6%）、lock_util −14.1%、manifest −10.1%；真实编辑延迟（touch+ninja）check.cpp **−11%**；clean J16 4 棵交替 −0.3%（±2% 噪声内）；编译器编用户程序吞吐 −0.03%（中性）。
- **零差异**：全语料 **856/856 `asm -O2` 逐字节相同**、12 基准可执行文件 12/12 相同；T5 PASS TOTAL 11:01。
- 负结论：单点 −20~30% 未达（可回收头链仅 ~1.2s，剩余 5.2s 是本 TU 模板实例化/dgen）；clean CPU −2~3% 不可达（driver 簇仅占 clean 总 CPU 7.3%）。建议后续：①按功能拆 check.cpp（预估单点 −40%、clean 中性）；②PCH 冷构建 −7.5% 但与 ccache 互斥；③R51 的「-O3→-O2」建议已过期（R19 起默认 -O2）。

## 4. 性能全景（12 基准 vs C++，本轮 pin 复核）

| 基准 | pa | Go | C++ | pa/Go | pa/C++ |
|---|---|---|---|---|---|
| fib | 12.8ms | 17.1 | 7.5 | 0.75 | **1.71**（原 1.85） |
| collatz | 13.7 | 15.6 | 12.9 | 0.88 | 1.06 |
| spectral_norm | 13.3 | 15.8 | 14.5 | 0.84 | 0.92 |

- fib 是 12 基准唯一大差距；`SELF_UNROLL_LAYERS=2` 可到 1.32（opt-in，待栈深度安全性拍板）。

## 5. 下一步（R53）

1. **SELF_UNROLL_LAYERS=2 默认化安全性专测**：RecursionError 触发深度/栈溢出边界/深递归用例（fib 深度 n、递归列表处理），与层 1 语义对比；若可证安全（或加栈深度守卫/上限）→ 默认化（fib 1.32）。
2. **fannkuch 1.33× 攻坚**：按 R43 归因做「前缀移位→memmove 惯用法」（估 −5%）+ 局部 list 逃逸/栈化（大特性）评估。
3. **check.cpp 按功能拆分**（hdr1 建议 ①，编译速度单点 −40% 预估）。
4. 覆盖余项：361（bytes 字面量/字符串池表示）；其它桶（B05/B07/B09）。
