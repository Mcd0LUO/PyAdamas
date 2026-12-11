# 119 — R54 结果：深链析构 trashcan（修 SIGSEGV+UAF）、FRESH_SLICE（fannkuch 1.21）、TRMA 判负（fib 保持 1.32）（2026-12-12）

> 三轨：① **rcdestroy**——P0 正确性：**深链析构迭代回灌（trashcan）+ 级联期禁 GC**，修嵌套容器 drop SIGSEGV（5.5 万→**100 万层**）并顺带修**既有 UAF**（dtor 级联中 major GC 释放活跃子树）；② **fann4**——`FRESH_SLICE` fresh-list 复用 + 条件读值复用：fannkuch **Ir −16.35%**、churn **−53.4%**、**pa/C++ 1.21**（目标 ≤1.2 未达，负结论：瓶颈转 flip 分支误预测）；③ **fibtail**——TRMA（尾递归模加法）pass 实现但**性能判负**：fib 1.32–1.34 保持（调用数杠杆饱和，代码膨胀抵消）。

## 0. 闸门（合并后实跑）

- **T5（--merge --full）全绿**；**stage2 fixed-point PASS 145.5s**（P1==P2、stage2==stage3、行为等价 43/48）。
- stage1 分层 **6/6 ACCEPT**；canonical **417/417**（429,343 行 asm）；check_size/split_check 通过。
- **pin 复核（本轮，9 轮）**：**fannkuch pa/C++ 1.21**（5.2 vs 4.3ms，原 1.28）、**fib 1.32**、collatz 1.06；fannkuch pa/Go 0.85。
- 深链析构冒烟：`deep_nest_destroy.py`（10 万层）编译运行 rc=0。

## 1. 深链析构 trashcan + 级联期禁 GC（rcdestroy，P0）

- 实现（`runtime/rt_core.c` +279/−83）：`pa_rc_dec_slow` 归零分支加深度闸——dtor 嵌套 ≥128 且对象带 dtor → 压入本线程显式回收栈（延迟点在 `rc_unlink` 前、对象仍在 GC 堆链上、出边有效）；最外层深度归 0 时 `rc_destroy_drain()` 迭代弹出、重走同一份释放本体 `rc_release_zeroed()`；链式析构顺序与递归逐位相同（分叉结构 >128 层有 CPython-trashcan 同类顺序偏差，已登记）。
- `gc_collect()` 在 `rc_destroy_depth>0 || rc_trash_len>0` 时**不发起新收集**（回灌对象不会被当垃圾）→ **顺带修既有 UAF**：dtor 级联中途 `__del__` 分配触发 major GC 会把「父已摘链、子引用仍在缓冲」的活跃子树 free 掉（基线 ASan 确定性复现）。
- 数据：基线 8MiB 主栈 **55000 OK / 60000 SIGSEGV**（vthread 256KiB 1500/2000）；修复后 **list 链 1e6 显式 drop/1e6 退出路径 rc=0**、实例链 1e6（0.52s/73MiB）、vthread 10 万层 OK（含 64KiB 栈）、ASan 20 万层无 UAF/无 leak、conservative/incr_mark/RC_STATS/GC_DISABLE/RC_INDEX 模式矩阵全过。
- 闸门：全量套件 **817 ran ok**（普通 T5 + T2 ASan 各一次）、difftest **747/0**、T5 全 PASS；性能 pin A/B 无回退（min 0.97–1.03，dtor 热点 queue_sim/obj_dispatch/dict_wordfreq 噪声内）。
- 既有问题登记（未修，AGENTS §0 包管理最后优先级）：ctest `pyadamas_pkg` 基线失败（37 FAIL/55、23 SIGSEGV，崩在 C++ `std::_Rb_tree::_M_erase` 递归）。

## 2. FRESH_SLICE fresh-list 复用（fann4）

- `PYADAMAS_FRESH_SLICE`（默认开，=0 回退）：外层循环 `dst = []` 的 fresh prologue（`list.new` + rc_temp/take + 旧值 load/store/dec）与紧随的 R32 while 形态 copy_range 同块相邻时删 prologue → 两次运行时调用 `pa_list_slice_reuse_ok` + `pa_list_slice_reuse`（旧表 rc==1 时复用其 data 缓冲一次 memcpy；否则走原分配块，异常时机/槽状态与基线一致）；runtime `rt_list.c` + rtfn.def 同步；附带**条件读值复用**（`while xs[K]!=C: x=xs[K]` 复用条件块 vreg，无独立开关）。
- 分析对齐：borrow_classify/shape_inert/R53 kind0 证明登记新 RtFn（否则 ldc 退一条运行期 kind 守卫，实测 +726k Ir 已修）。
- 数据（fannkuch N=8）：callgrind Ir **15,937,740→13,331,325（−16.35%）**、分配 churn 3.47M→**1.62M（−53.4%）**、temp[0] 二次读 −88.9%；pin 三窗口墙钟 min/med **−4.5~−7.9%**、CPU −5.0~−7.7%；**pa/C++ 1.30→1.24–1.26**（本轮 pin 1.21）。
- 无回退：全语料 asm -O2 **761 文件仅 fannkuch 变化**（760/761 逐字节相同，含 11/12 基准+realistic 6/6）；T5 全绿 TOTAL 11:51；全量 ASan 独立跑 EXIT 0。
- **负结论**：目标 ≤1.2 未达 —— Ir→墙钟 ≈1:3，瓶颈转为 flip 循环（while temp[0]!=0/变长内层）**分支误预测**；churn 类 Ir 优化到顶；**逃逸/栈化 ROI 已降到 −1.5~2.5% → 建议不做**。

## 3. TRMA 尾递归模加法 pass 判负（fibtail）

- 实现 `src/opt/tailr1.cpp`（456 行，PASS-ORDER #4，`PYADAMAS_TAILR1` opt-in 默认关）：纯标量单参数双自递归 + 加法树 + 尾模调用 `f(n-k)` → 累加器循环（int64 回绕语义逐位等价；Div/Mod/浮点/其它调用 fail-closed）；levels 2–8 用原始 4 块体嵌套内联。
- 语义验证：TRMA=1 全量 difftest **744/0**、定向 fib/f3/回绕/深递归 -O0 vs -O2 逐字节、深递归仍抛可捕获 RecursionError；默认关 18 基准 asm 逐字节相同；T5 全绿 TOTAL 10:24。
- **性能判负（fib N=32）**：现状 L0 70.66M Ir/711k 误预测/1.72M 调用/pin **1.32–1.34**；TRMA L1 **1.80**、L2 **1.41**、L8 **1.52**（调用数最低 76k 也救不回 Ir 75.1M/代码膨胀）；classic 递归内联 depth4/5 Ir 更低（63.8M/误预测 465k）但 asm 2120 行墙钟不改善 → **调用数杠杆已饱和**。
- **建议**：fib ≤1.2 只能转「常数系数线性递推 → 迭代状态机」（理论 ≈0.3×，但**消除 RecursionError 属可观测语义变化**，需 lead/用户拍板，不建议默认）；否则接受 fib **1.32–1.34**（12 基准唯一 >1.3 项）。

## 4. 性能全景（12 基准 vs C++，本轮 pin）

| 基准 | pa | Go | C++ | pa/Go | pa/C++ |
|---|---|---|---|---|---|
| fib | 10.6ms | 17.3 | 8.1 | 0.62 | **1.32** |
| fannkuch | 5.2ms | 6.1 | 4.3 | 0.85 | **1.21** |
| collatz | 13.7ms | 15.6 | 12.9 | 0.88 | 1.06 |

- 12 基准 vs C++：9 项更快，3 项较慢（fib 1.32、fannkuch 1.21、collatz 1.06）；R39 时为 fib 1.85/fannkuch 1.33。

## 5. 下一步（R55）

1. **fannkuch 分支误预测方向**：flip 循环 BCE/事实传播（减少分支数/改善可预测性），目标把 1.21 拉到 ≤1.15；或接受现状。
2. **fib 语义拍板项（需用户决定）**：线性递推迭代（快但改变 RecursionError 可观测语义）vs 接受 1.32–1.34。
3. **collatz +7.8% 内联依赖**已量化（R51）；可评估「循环旋转/出口检查沉入」降低对 inline 的依赖。
4. 覆盖余项：361 bytes 字面量/字符串池表示；B05/B07/B09 桶；ctest pyadamas_pkg 既有失败（包管理，低优先级）。
