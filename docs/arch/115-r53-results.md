# 115 — R53 结果：SELF_UNROLL_LAYERS=2 默认化（fib 1.33）、fannkuch 前缀移位 SHIFT_BCE（1.28）、check.cpp 拆分（单点 −79%）（2026-12-12）

> 三轨：① **unroll2**——`SELF_UNROLL_LAYERS` **默认 2**（fib **−20.2%**、pa/C++ **1.32→本轮 pin 1.33**；栈深度安全性专测：1e6 深递归两层都可捕获 RecursionError、stderr 逐字节相同；`=1` 逃生）。② **fann3**——`PYADAMAS_SHIFT_BCE` **默认开**：`while j<i: a[j]=a[j+1]` → 入口守卫 + unchecked 克隆循环（优于 runtime memmove；fannkuch Ir **−3.70%**、移位三行 **−39.1%**；pa/C++ **1.34→1.31/1.28/1.24**）+ **R33 双 IV BCE 守卫 off-by-one 正确性修复**。③ **checkcpp**——check.cpp 按功能拆 3 TU（单点 **−79%**、编辑延迟 **−75%**；clean 中性；全语料 856/856 asm 逐字节）。

## 0. 闸门（合并后实跑）

- **T5（--merge --full）全绿**；**stage2 fixed-point PASS 145.4s**（P1==P2、stage2==stage3、行为等价 43/48）。
- stage1 分层 **6/6 ACCEPT**；canonical **417/417**（429,343 行 asm）；check_size/split_check/docs links 通过。
- **pin 复核（本轮，9 轮）**：**fib pa/C++ 1.33**（10.8 vs 8.1ms，原 1.85→1.71→1.33）、**fannkuch 1.28**（5.4 vs 4.2，原 1.33）、collatz 1.05；fib pa/Go 0.62、fannkuch 0.91。

## 1. SELF_UNROLL_LAYERS 默认 2（unroll2）

- 改动：未设 env 时默认 2（layer=2 只对 layer=1 已命中的纯标量自递归函数再展开一层，无新代码路径）；显式 `=1` 产物与 R52 默认**逐字节相同**（asm md5 20/20）；缓存键已登记 + exe build-id 分桶。
- **安全性专测**：作用面 = 789 文件扫描 13 函数/9 文件、无新类别；深递归 1e4–1e6（列表/嵌套容器/纯标量/互递归）两层都抛**可捕获** RecursionError、无 SIGSEGV；捕获后连跑 50×1e6 正常；未捕获 rc/stdout/**stderr 逐字节相同**；全量套件 814 ran ok ×层1/层2 各一次 + 新默认再 814/0；difftest 744/0。
- 触发深度 layer2/layer1 = ×0.765–×1.556（CPython 偏差内）；唯一净回退形状 f2（2 站点+大帧）**×0.765**，只对深度 ≥6 万且依赖 pa 真实栈的用户代码可见（CPython 语义 ≤1000 不可观测），逃生 `=1`。
- 性能：12+6 基准产物 17/18 逐字节相同（仅 fib 变）；fib 15 轮 pin PAIRED **0.7978 [0.7373,0.9233]（−20.2%）**、fib pa/C++ **1.3180 [1.3146,1.3311]**；T5 全绿 TOTAL 11:46。
- **顺带发现既有问题（另立轨）**：嵌套容器**释放**是 C 递归——纯迭代构 N 层 list 后 drop：N=5 万 OK、7 万 SIGSEGV、10 万正常退出也崩（gdb ~17.4 万帧 list_destroy→pa_rc_dec_slow）；两层 asm 逐字节相同，非本轮引入。

## 2. fannkuch 前缀移位 SHIFT_BCE（fann3）

- 实现：`while j<i: a[j]=a[j+1]; j+=1`（C++ 侧被 g++ 变 memmove 的同一处）→ 入口守卫 `i<len(a)` 通过后走 **unchecked 克隆循环**（base data 指针由 list_data_ptr 外提、失败回原检查循环）；槽级 **kind0 静态证明** `il_kind0_slots`（R33/R53 共用）使热路径免运行期 kind 守卫。新文件 `src/opt/intloop_bce_shift.cpp`（535 行，pass #24 调用点，不新增注册点）。
- **负结论（memmove 变体不采用）**：移位长度 {1:20160, 2:13440, 3:5040…}（均值 1.72 元素），runtime-call memmove ≈19–25 Ir/次 > 内联 10 条/轮；pa 的成本在检查不在拷贝。
- 数据：fannkuch N=8 callgrind Ir **16,549,283→15,937,759（−3.70%）**、移位三行 **1,933,420→1,176,558（−39.1%）**；pin 15 轮 A/B 三窗口 min **−2.4/−4.5/−9.1%**（median −4.6/−3.2/−7.2%）、**pa/C++ 1.343→1.311、1.352→1.278、1.363→1.239**（C 窗口严格达标 ≤1.27；B 差 0.008、A 未达 → 接近未稳定；本轮 pin 1.28）。
- **附带正确性修复（重要）**：R33 双 IV BCE 守卫链 **off-by-one**——`n_checks>1` 时第 1 条检查跳过后续，**kind 守卫块从未执行**，unchecked 写 imm=1 假设 kind0，未知别名下可静默错值。已修（`chk_base+k+1`）+ kind0 静态证明；`tests/run/dual_iv_bce.py` 与 CPython 逐字节一致。
- 无回退：765 文件 asm -O2 仅 2 例变化（fannkuch + dual_iv 测试）、realistic 6/6 全同、12 基准其余噪声带。
- **逃逸/栈化预研**：`temp=[]` 每轮 ~193 Ir（3.9M=23%）；栈化 = 逃逸分析+后端栈对象，预估 **−8~−12% 墙钟、2–4 人日**（风险：异常展开/循环内 reset/data-ptr 交互）；更便宜替代：`temp=[]`+copy_range 融合成 `pa_list_from_slice`（**0.5–1 人日、预估 −6~−8% 墙钟**）→ 建议 R54 先做。

## 3. check.cpp 按功能拆分（checkcpp，编译速度）

- check.cpp(42 行入口) + check_load.cpp(247) + check_info.cpp(171) + check_internal.h(71)；公开接口/错误文本/顺序不变；函数体逐字节校验。
- 数据（同窗口 ABBA）：隔离单编 check.cpp **7.60→1.60s（−79%）**；check_load 5.49s（−28%）、check_info 4.07s（−46%）；**3 TU 合计 11.16s vs 7.60（+46.8%）**；真实增量 touch+ninja check.cpp **8.36→2.08s（−75%）**；clean J16 四棵交替 wall −0.15%/CPU −0.09%（噪声内中性）。
- 零差异：全语料 **856/856 asm -O2**、tests/run **745/745 check**、**745/745 check --imports**（rc/stdout/stderr sha）逐字节相同；T5 PASS TOTAL 10:19。
- **负结论**：单点 −40% 达标（−79%）但本质是**编辑延迟局部化**——总编译量 +46.8%（同一头链 3 次 parse +2.09s、模板重复实例化 +1.47s），R52「新 TU 首编≈拆出节省」对 3-way 不成立；clean 吞吐若为硬指标本方案应判负（2-way 变体仅 +18.4% 未提交）。

## 4. 下一步（R54）

1. **fannkuch 残差**：`temp=[]`/copy_range 融合为 `pa_list_from_slice`（0.5–1 人日、预估 −6~−8%）→ 目标 pa/C++ **≤1.2 稳定**；随后评估逃逸/栈化（−8~−12%）。
2. **fib 残差**：当前 1.33；要 ≤1.2 需 tailr1 类新 pass（双递归→尾递归模加法，估 150–300 行）或更深 unroll 层（层数 3 风险高）。
3. **RC 链式析构 C 递归 SIGSEGV**（unroll2 发现，既有）：list_destroy 深嵌套 ≥7 万层崩溃 → 改迭代/深度守卫（正确性 P0，另立轨）。
4. 覆盖余项：361 bytes 字面量/字符串池表示；B05/B07/B09 桶。
