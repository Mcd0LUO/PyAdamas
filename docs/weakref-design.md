# weakref 最小切片施工图（0.953.0 已落地）

> 状态（2026-12-19）：最小切片已落地（`stdlib/weakref.py` + 运行期旁表/释放 hook，不改 RC 头布局）；本文保留设计推导与验收记录。
> 目标：让 `import weakref` 与 `weakref.ref` 的核心语义可用——**目标对象被回收后，ref 自动变 None**。
> 仍不做：`WeakValueDictionary`/`WeakSet`/`finalize`/`WeakMethod`/`proxy`/`getweakrefs`（第二阶段）。

## 1. 落地前现状（历史）

- 当时 `import weakref` 直接失败（模块不存在；原 `docs/stdlib-gaps.md` 已归档）；
- RC 头（`PyAdamasRc`，32 字节）：`next/prev/rc/size/kind/marked/pad/young_idx`；
- 释放路径：`pa_rc_dec` → `pa_rc_dec_slow` → `trigger_free(kind)` / `rc_unlink`；
- 第三方对象（int/str/list/dict/set/tuple/类实例）全部走这条路径。

## 2. 设计（旁表，不改 RC 头布局）

**为什么用旁表而不是加字段**：RC 头已 32 字节、`pad` 只有 16 位且被 per-M/共享标记占满；
加字段会改所有分配点与缓存行，风险/成本远大于收益。

```c
// runtime/rt_weakref.c（新文件）
typedef struct PaWeakNode {
    void* target;          // 被观察对象（RC 头指针 h，即 payload-32）
    PyAdamasWeakRef* ref;  // 弱引用对象（自己的 RC 对象）
    PaWeakNode* next;      // 同目标链
} PaWeakNode;

// 旁表：目标指针 -> 节点链。开放寻址 + 墓碑，与 rc_index 同套路；
// 目标销毁时无需按地址查找自己的 bucket（记在节点里）。
static PaWeakNode** wr_tab;   // 或按页位图分桶（目标都 16 对齐）
```

**关键点：不存目标指针反查，而是把节点挂在目标的释放路径上。**
用一个全局 `pa_weak_hook`（函数指针）在 `rc_unlink` 之前被调用：

```c
// rt_core.c 的释放路径（pa_rc_dec_slow 里 rc==0 分支）插入：
if (__builtin_expect(pa_weak_hook != NULL, 0)) pa_weak_hook(h);
```

`pa_weak_hook` 由第一次创建 weakref 时安装（`pa_weak_enable()`），这样**没有 weakref 的程序
零开销**（一次可预测的全局判空）。

## 3. 语义映射

| Python | 实现 |
|---|---|
| `weakref.ref(obj)` | 分配 `PyAdamasWeakRef`（RC 对象，kind 新增 `PYADAMAS_RC_WEAKREF`），挂节点 |
| `r()` | 节点有效则返回目标（`pa_rc_inc`），否则 None |
| `r() is None` | 目标释放时 hook 把 `ref->target = NULL` |
| `del r` / r 出作用域 | ref 的 dtor 从旁表摘节点（O(1)，节点自带 prev 指针） |
| `weakref.ref(int)` | 经典 CPython 也拒（不可弱引用类型）→ `TypeError` |

## 4. 施工顺序（每步可独立验证）

1. `runtime/rt_weakref.c` + 旁表 + `PYADAMAS_RC_WEAKREF` kind + hook 插入点；
   - 验证：C 单测（不暴露 Python API）——目标释放后节点标记失效；
2. RtFn 四件套（`WeakNew`/`WeakGet`）+ `pa_weak_hook` 安装；
3. typecheck/降级：`weakref.ref` 是一个内建类，`W = weakref.ref`；`r()` 调用；
   - 简化：返回值静态类型 `unknown`，调用 `r()` 时若 `r` 的类型是 WeakRef 则发 `WeakGet`；
4. `stdlib/weakref.py` 桩（`ref = _native.ref`）；
5. 测试：`r() is not None` → `del obj; r() is None`、多重 ref、ref 先死后目标再死。

## 5. 已知坑（必须覆盖）

- **ref 自身先死**：dtor 必须从旁表摘链，否则 hook 会写已释放的 ref（UAF）；
- **hook 期间 gc 清扫**：目标销毁可能发生在 GC 扫码阶段，此时不能分配 ——
  旁表查找只在已分配节点里遍历，不 malloc；
- **循环引用**：目标成环时 RC 不归零，weakref 不会提前变 None（CPython 也如此，不是 bug）；
- **ASan**：改的是 RC 释放路径 → 按 AGENTS.md §3 必须跑全量 ASan 套件；
- **win64**：hook 是普通 C 函数，无 ABI 问题（与第 117 轮的内联调用不同）。

## 6. 与 threading 的关系

两者独立。`threading` 的前置是「RC/GC 原子化 + 每 M 堆 + GIL 或每线程堆模型」，
成本远高于 weakref；建议先做 weakref（旁表 + hook，不改布局），再做 threading 最小切片
（仅 `Lock`，并明确标注「只保证互斥」）。

## 7. 实现约束（第 127 轮调研，实做前必读）

1. **运行期文件是显式清单，不是 glob**：`CMakeLists.txt:258` 的
   `PYADAMAS_RT_PARTS` 列举所有 `runtime/rt_*.c`；新增 `rt_weakref.c` 必须同时
   加进这个列表（win64 侧 line 352 复用同一变量）。
2. **新增 RC kind 的位置有硬约束**：`rt_internal.h` 里 `OBJ_*` 子 kind 是**连续编号**，
   `pa_rc_kind_is_obj_payload` 用区间判定；新增 kind 要么放在 OBJ 区间之外（并检查
   GC 扫描 switch 的 default 分支），要么插进区间并同步 `OBJ_LAST`。
   最小切片建议：**不改 RC kind**，把 weakref 对象做成「payload 里带 {target,next} 的
   普通 RC 对象」，用 `rc_alloc(size, dtor, NULL, <选定的既有叶子 kind>)` —— 但需要先确认
   该 kind 的 GC 分类语义（叶子/可扫描），否则会漏扫或误扫。
3. **旁表放哪**：为免动 CMake 清单，最小实现可先写在 `rt_core.c`（hook 已在同文件）；
   等 Python API 稳定后再拆 `rt_weakref.c`。
4. 语义验证顺序不变：C 层自检（目标释放 → ref.target=0）→ RtFn → typecheck/降级 →
   `stdlib/weakref.py` 桩 → 三态测试 → **全量 ASan**。

**2026-12-08 第 129 轮：weakref 第 2 步的全量 ASan 验证（通过）**

上轮（`ebdbabda`）改动了 RC 释放路径（`pa_weak_hook` 插入点）并新增了 RC kind
`PYADAMAS_RC_WEAKREF`，按 AGENTS.md §3 必须跑全量 ASan：

```
PYADAMAS_TEST_ASAN=1 PYADAMAS_TEST_JOBS=8 bash tests/run_tests.sh build/gfix build/lead/pyadamas
# rc=0, 727 ran ok, 无 AddressSanitizer 报错
```

结论：weakref 旁表核心（第 2 步）**ASan 干净**，可继续做 RtFn 接线（第 3 步）。

**2026-12-08 第 130 轮：weakref 核心改动后的 quick 闸门 —— 全部通过**

`ebdbabda`（旁表核心 + 新 RC kind）之后复跑：

| 闸门 | 结果 |
|---|---|
| suite | 216 / 0 |
| difftest | 154 / 0 |
| check_size | PASS |
| binary_size | PASS |
| win64_target | PASS（wine 12 例逐字节一致）|
| mn_skeleton | PASS |

结论：新 RC kind 与 hook 插入点没有影响产物体积、跨平台与并发路径。

## 8. Python 面的可行路径（第 132 轮调研结论）

**问题**：`r = weakref.ref(obj); r()` 要求 weakref 对象**可调用**。查证结果：

- `pa_cpy_call(module, attr, args)` 只服务「C Python 模块调用」，不处理任意 unknown 值调用；
- 但 PA **原生支持 `__call__` dunder**：类型检查 `cpp-final:src/typecheck/call_value.cpp:76`、
  降级 `cpp-final:src/lower/call.cpp:975` 都会对类实例查 `__call__` 并做 dunder 派发。

**结论：用「类实例 + `__call__`」实现，而不是新增动态调用机制。**

```python
# stdlib/weakref.py（桩，0.953.0）
import weakref_native as _wr   # 或直接复用内建 _weakref_new/_weakref_get

class ref:
    def __init__(self, obj):
        self._t = _wr.new(obj)      # 存 payload（int），不持有引用
    def __call__(self):
        v = _wr.get(self._t)
        return None if v == 0 else v  # 目标已释放 → None
```

需要先解决的两点（下轮顺序）：

1. 把 `pa_weakref_new/get` 暴露成**内建函数**或一个 `weakref_native` 原生模块
   （参照 `itertools` 的注册方式；这两个 RtFn 已经接好，缺的是 Python 可见的入口）；
2. `self._t` 是 int、`v` 是 payload 指针 —— `_wr.get` 的返回类型在 typecheck 里应标
   `unknown`，让 `None if v == 0 else v` 走 unknown 语义（PA 已支持 unknown 值比较与返回）。

实施后三态测试：`r() is not None` → `del obj; r() is None`；多重 ref；ref 先死。

**2026-12-08 第 135 轮：weakref 释放钩子的性能开销 A/B（结论：噪声内）**

对比加钩子之前的提交 `e7be2a0b`（realistic 6 例，交替测量中位数）：

| 用例 | 5 轮 | 11 轮 |
|---|---|---|
| dict_wordfreq | +2.8% | +3.2% |
| obj_dispatch | -0.6% | -0.5% |
| queue_sim | -0.4% | -9.6% |
| rec_memo | -0.7% | +2.3% |
| sort_struct | +2.3% | -2.8% |
| str_build | -0.0% | +0.5% |
| **总计** | **+0.7%** | **-1.3%** |

5 轮 +0.7%、11 轮 -1.3%，符号相反且幅度在共享机噪声内 → **钩子分支无可测开销**
（`__builtin_expect(pa_weak_hook != NULL, 0)` 只多一条可预测判空）。

## 第 133–135 轮交付

- `weakref.ref` 可用（`b758e3cd`），三态 + 多重 ref 与 CPython 一致；
- quick 闸门全绿（`0db1b08a` 记录）；
- 性能 A/B 无回退（本轮）。

## 9. WeakValueDictionary 受阻记录（第 137 轮）

设计了纯 Python 版 `WeakValueDictionary`（并行列表存键 + ref），但**编译失败**：

```
self._vs[i]()   # error: function '__init__' missing required argument: 'obj'
```

即「**索引/元素访问得到的 ref 类型值被当成类构造器**」，而 `for r in refs: r()` 的
**迭代路径**能正确解析成实例 `__call__`（WeakSet 因此可用）。

两种规避都验证无效：
1. dict 值类型（`self._vals[k]()`）—— 同样按构造器解析；
2. 并行列表索引（`self._vs[i]()`）—— 同上。

**结论**：需要一个通用修复——「值类型是类实例时，调用解析必须优先 `__call__`，
而不是 `Class(...)` 构造」。这是 typecheck 的 call 解析问题（不是 weakref 特有），
影响所有「把可调用实例存进容器再取出调用」的代码。

修复落点（下一轮）：`cpp-final:src/typecheck/call_value.cpp` 里区分「类型名调用 = 构造」与
「实例值调用 = __call__」——目前对容器元素类型丢失了「这是值不是类型名」的信息。
修好后 WeakValueDictionary 可直接照第 137 轮的草稿（见 git 历史 `33e24de1` 之后未提交版本）。

**2026-12-08 第 145 轮：WeakKeyDictionary 受阻记录**

尝试纯 Python 版 `WeakKeyDictionary`（键弱引用、值强持，复用 `ref` + 并行列表），
编译与构造通过，但**语义有错值**：

```
PA:       1 None [2]     # d.get(k2) 返回 None
CPython:  1 2 [2]        # 应返回 2
```

而同一时刻 `d.pop(k2)` 能取到 2（`_idx` 在 pop 里工作正常），说明不是简单的**键比对**
问题（`is`/`==` 两种写法都试过）。怀疑与「purge 重建列表后字段类型/列表身份」相关，
需单独排查（可写最小复现：类内 `__len__` 重建 list 后，下一方法对同字段索引读回）。

**已回退**，weakref 保持 `ref` / `WeakSet` / `WeakValueDictionary` 三个能力（测试全过）。
下一轮若继续此线，先写最小复现定位 `_purge` 重建列表后的字段读取行为。

**2026-12-08 第 146 轮：WeakKeyDictionary 异常的复现尝试（未复现，记录）**

为第 145 轮的 `d.get(k2)` 返回 None 写了两组最小复现，**都正确**：

1. 类内 `purge()` 重建两个 list 后，下一方法索引读回 —— 正确（7 / -1）；
2. list 存 `R` 实例（`R.__call__` 返回对象），`self.rs[i]() == o` 比对 —— 正确（7 / True）。

说明异常不是「purge 重建列表」或「容器内可调用实例比较」的泛化缺陷，而可能是
WeakKeyDictionary 具体实现与**死键清扫时点**的交互（测试里在 `len(d)` 触发 purge 后
立即 `d.get(k2)`）。

下一步（若再碰此线）：把第 145 轮实现逐行还原并加打印定位 `_idx` 返回；或改用
「键 ref 列表 + 值 dict」结构绕开并行列表。优先级：低（不影响已交付的三个 weakref 能力）。

**2026-12-08 第 147 轮：WeakKeyDictionary 逐行还原仍未复现**

在独立文件中按第 145 轮结构逐行还原（`put()` 版与 `__setitem__`/`__getitem__` 版），
两版**全部正确**（`len/get/__getitem__` 均与 CPython 一致）。

结论：第 145 轮的 `get` 返回 None 无法在等价结构下重现，可能需要**完整 stdlib 上下文**
（模块级 `ref` 类 + 多个类共存）才触发；也可能是我当时的测试/实现笔误（未保留代码，
无法逐字比对）。

**处理**：不再追这条线（收益不明、成本高）。weakref 交付维持三项已验证能力。
若未来用户报告类似问题，用「保留原文件 + 逐条注释」的方式定位，而不是重写还原。
