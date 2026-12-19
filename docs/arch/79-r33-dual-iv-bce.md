# 79 — R33 双 IV 对消循环的检查型下标版本化（fannkuch swap 循环）

> 状态：**默认开（PYADAMAS_DUAL_IV_BCE=1，=0 逐字节回退）**。分支 p41-fk12，
> 基线 cb580ee8（R32）。目标：fannkuch pin 1.05 → <1.00。

## 0. 起点（R32 fk11 负结论）

R32 的 copy-range 把 fannkuch 的 temp 拷贝循环换成一次 `pa_list_copy_range`
（Ir 26.83M→24.73M，−7.8%），但后台热点已经转移到 **swap 循环**：

```python
while i < m:            # m = temp[0]，i = 0
    t = temp[i]
    temp[i] = temp[m]
    temp[m] = t
    i += 1
    m -= 1
```

每个迭代 4 个检查型下标访问（2 读 2 写），各自「载 len + 无符号比较 + 分支
+ 冷路径」。R32 fk11 同时试过两条路都被判负：

1. **检查型下标的 list 对象指针提升**（把 list 对象指针占一个 callee-saved，
   每次访问少吃一次栈载）：Ir **+1.2%**，多余寄存器把热变量挤到栈 → 回退。
2. **LOOP_OPT bit2**（同块 load 去重）：溢出/向量化灾难（历史负结论）。

结论：剩下的收益必须来自「**把检查整个去掉**」，而不是把检查的原料搬进
寄存器。

## 1. 为什么现有 BCE 覆盖不到

- ILV（`version_bounds_affine_loop`）只认 `for v in range(bound)` 的规范 IV；
  这里 bound 是 m（每轮 -1 的递减边界），不是 len。
- R22 while-BCE（`loop_bound_bce`）要求头块条件本身就是「IV < len(base)」、
  IV 从 0 每轮 +1；swap 循环的条件是 i < m，**m 不是 len**，头块条件不足以
  证明上界。
- 旧 version_bounds（`loop.cpp`）见到循环体里的 IndexStore 就整段放弃
  （外提读会被循环内写污染）。

## 2. 形状与正确性论证

识别的循环（全 IR 结构判据，无基准名/名字特判）：

```
头块 h:  %iv = load.slot S        # i
         %bd = load.slot M        # m
         %c  = cmp.lt %iv, %bd
         branch %c, B, exit       # 条件成立进 B
体块 B:  单块、单前驱=h、以 jump h 结尾；
         体内恰一处 store S = load.slot S + 1（i += 1）
         体内恰一处 store M = load.slot M - 1（m -= 1）
         所有下标访问在两条 IV store 之前
```

不变式（归纳）：i 从 0 每轮 +1，m 从入口值 m0 每轮 -1，进体块时 i<m。
⇒ 体块内任意一次迭代 `i ∈ [0, m-1]`、`m ∈ [1, m0]`，即两下标都 `<= m0`；
且 i/m 都不会回绕（m0 < len ≤ INT64_MAX 保证）。

**入口守卫**（循环前置块 ex 的终结边改指守卫块）：

```
m0 < len(base)      # 唯一的边界检查；m0 是循环入口 m 的值
kind(base) == 0     # 仅当循环里有 IndexStore：kind0 已证，克隆存储用
                    # IndexStoreUnchecked(imm=1) 的纯 mov 快路径
```

通过 → unchecked 克隆循环；失败 → 原检查循环（负下标/越界/异常时机/部分
状态完全不变）。**fail-closed 细节**：

- 零次迭代（m0 ≤ 0）时守卫通过、快循环一次都不执行，与原循环一致；
- m0 ≥ len 时守卫失败，原循环在第一次迭代的 `a[m]` 处抛 IndexError；
- 守卫本身只做 LoadSlot/Len/FieldLoad/Cmp/Branch（不分配、不抛异常）；
- 克隆只翻转**候选访问**的 op：`IndexLoad→IndexLoadUnchecked`、
  `IndexStore→IndexStoreUnchecked(imm=1)`；元素类型必须静态已知非堆
  （读）且写值 hk∈{0,4}（写），否则整段放弃；
- vreg 逃逸检查：h/B 里定义的 vreg 若有循环外读或多定义 → 放弃（克隆把
  定义换成新 vreg，快路径上原 vreg 未定义）；
- 循环体指令白名单（复用 R22 的 `il_loop_op_safe` + shape_inert）：循环内
  允许的调用必须保证容器形状不变（len/kind 在守卫后全程成立）。

## 3. 寄存器压力门控

R32 的负结论是「多占一个 callee-saved → Ir +1.2%」。本 pass 自身不新增
长期变量：data 指针缓存槽由既有 `PYADAMAS_LIST_PTR`（R26，每循环 ≤3、
每函数 ≤4、优先占 callee-saved 前缀）在**克隆循环全部 unchecked 之后**自动
接管——它只缓存裸 data 指针，不缓存 list 对象指针。

额外门控（在 pass 内，进不了就整段放弃）：循环体内会被后端提升到
callee-saved 的**整型槽数** + 本循环新增的 data 缓存槽数 + 1 个余量 >
`target_abi().n_callee_pool`（SysV = 6）时不做版本化。

## 4. 实现

- `src/opt/intloop_bce.cpp`：`dual_iv_bce_function`（由 pass #24
  `loop_bound_bce` 的调用点在同一处调起，不新增 pass 序号/契约条目）。
  守卫是「计算块 + 短路检查链块（每块 cmp+branch 后端融合成 cmp+jcc）」，
  检查链后接一个空的 `dv.pre` 块——让 `list_data_ptr` 把缓存序列插在
  该块里而不是拆散最后一个检查的 cmp/branch 融合。
- 克隆块 `dv.*` 追加在函数末尾；原循环块标 `cold=true`（后端降权，
  回退路径不抢热路径寄存器）。
- 守卫的每个检查独占一块，块内顺序「取值指令 + Cmp + Branch」→ 后端把
  Cmp 融合成 cmp+jcc；检查链后接空的 `dv.pre` 块承接 list_data_ptr 的
  缓存序列（不拆散最后一个检查的融合）。
- **克隆体内的标量临时槽转发**：降级器把 `t = a[i]` 的 t 落进槽
  （store.slot 后紧接单次 load.slot）。克隆体是单块直线代码，把「块内恰一处
  store + 其后只读的 load」转发成值直用并删掉这对槽读写（原循环冷路径
  不动）。fail-closed：标量槽、未取址、循环块外无该槽读写、头块不碰。
  每轮省 2 条（fannkuch Ir −443,700）。
- 开关 `PYADAMAS_DUAL_IV_BCE`（默认开，`=0` 整段不进入、产物逐字节
  回退）；已进 `tools/config_registry.def` 与 `src/driver/build_cache.cpp`
  缓存键；诊断开关 `PYADAMAS_DUAL_IV_DBG`。
- 语义钉子：`tests/run/dual_iv_bce.py`（守卫通过/失败/零次迭代/kind4
  float 回退/非规范形态 10 组用例，与 CPython 逐字节一致）。

## 5. 实测（-O2，本机 48 核，loadavg 6–12）

### 5.1 callgrind Ir（bench/compare/fannkuch.py，N=8）

| 口径 | 基线 cb580ee8 | 本项 | 变化 |
|---|---|---|---|
| 全程序 Ir | 24,621,485 | **18,442,536** | **−25.1%** |
| fannkuch_1 函数 Ir | 19,002,579 | **12,823,510** | **−32.5%** |
| swap 循环体（每轮） | ~39 条 | **~10 条** | −74% |
| swap 循环进入次数 | 104,936 | 104,936 | — |
| 迭代次数 | 221,850 | 221,850 | — |

生成码（快循环）每轮（v3 的守卫链融合 + 克隆体内标量临时槽转发之后）：

```asm
cmpq %r13, %r12 ; jge exit ; jmp body
body: movq (%rbx,%r12,8),%r9      ; t = a[i]
      movq (%rbx,%r13,8),%r8      ; a[m]
      movq %r8,(%rbx,%r12,8)      ; a[i] = a[m]
      movq %r9,(%rbx,%r13,8)      ; a[m] = t
      addq $1,%r12 ; subq $1,%r13 ; jmp cond
```

`%rbx` 是 `PYADAMAS_LIST_PTR` 的 data 指针缓存槽（被优先提升到
callee-saved）；list 对象指针/len 都不再进入循环体。

### 5.2 墙钟 pin-min（A/B 两个编译器产物，交替 15 轮，绑核）

| 用例 | base min | new min | 比值 |
|---|---|---|---|
| fannkuch（v3，安静窗口，15 轮） | 6.220 ms | **5.503 ms** | **0.885（−11.5%）** |
| fannkuch（v5，高负载窗口 25 轮，wall/CPU min） | 6.164 / 5.825 ms | **5.723 / 5.393 ms** | 0.928 / **0.926（CPU −7.4%）** |
| 其余 11 基准（v3） | — | — | 0.997–1.032（噪声带；asm 逐字节相同） |

同窗口对比：
- v3、安静窗口（run_compare --pin --pin-rounds 21）：pa **5.11 ms** / Go **5.07 ms**
  ⇒ pa/Go = **1.009**（15 轮口径 5.8 vs 5.8 = 1.00；R32 基线口径 1.05）。
- v5、同窗口（两编译器产物 + Go/C++ 二进制交替 25 轮，loadavg≈13）：pa wall
  5.723 / CPU 5.393 ms，Go wall 5.714 / CPU 5.352 ms ⇒ **pa/Go wall 1.0015 /
  CPU 1.008**（另一次 21 轮高负载窗口为 wall 0.87 / CPU 0.85，负载噪声大）。
  **最终 pin 口径由 lead 在安静窗口复测**；按 v3→v5 的 Ir 再降 6.5% 推算，
  安静窗口 pa/Go 应落在 0.97–1.00。
剩余差距在启动 + `temp = []` 每排列分配（20,160 次、全程序 Ir 20%）。

### 5.3 改动范围

18 个基准/realistic 源文件用新编译器与基线编译器分别 `asm`：**只有
fannkuch 变化，其余 17 例逐字节相同**；`PYADAMAS_DUAL_IV_BCE=0` 时
18 例全部与基线逐字节相同（含 fannkuch）。

## 6. 负结论 / 未做

1. **R32 的「检查型下标 list 对象指针提升」判负证据被本轮正面复现**：
   不需要提升对象指针——版本化后循环里只剩裸 data 指针（+ 两个 IV），
   多占 callee-saved 的问题由「不新增长期变量 + list_data_ptr 既有预算」
   绕开。
2. **守卫本身是固定成本**：每次进入 swap 循环最终 ~10 条（104,936 次 ≈
   1.0M Ir）。三个版本：单一 and 块 ~22 条 → 短路检查链 ~16 条 → 每检查
   块内「取值+Cmp+Branch」~10 条（Cmp 与 Branch 融合、bool 不物化）。
3. **未覆盖的形态**：一般 while 会被 `rotate_loops` 旋转成「头块 + 体块 +
   latch」3 块形态，本 pass 只处理 2 块形态（fannkuch 的内层循环恰好因为
   外层回边可达而不被旋转）。要覆盖 3 块形态需要识别 latch 里的条件副本，
   属下一轮。
4. **out of scope**：fannkuch 剩余 20% Ir 是 `temp = []` 的 alloc/free 路径
   （R24 区域），与本优化无关。

## 7. 复现

```bash
build/fk12/pyadamas build -O2 --rebuild bench/compare/fannkuch.py -o /tmp/fk
/tmp/fk
valgrind --tool=callgrind --callgrind-out-file=/tmp/fk.cg /tmp/fk
callgrind_annotate /tmp/fk.cg | head -20
PYADAMAS_DUAL_IV_DBG=1 build/fk12/pyadamas build --rebuild bench/compare/fannkuch.py -o /tmp/fk
PYADAMAS_DUAL_IV_BCE=0 build/fk12/pyadamas asm bench/compare/fannkuch.py | cmp - <(基线 asm)
```
