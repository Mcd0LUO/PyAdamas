# 118 — R54 嵌套容器链式析构的 C 递归爆栈：trashcan 迭代回灌（2026-12-12）

> **判定：修复落地（默认行为修复，无开关）。** 基线 master `821b4887` 上，纯迭代构造的深嵌套容器在 drop
> 或进程退出时于 C 递归析构链上爆栈 SIGSEGV：主栈 8 MiB 时 **N=55000 OK / 60000 崩**，vthread 256 KiB
> mmap 栈时 **N=1500 OK / 2000 崩**（R53 本轮前发现：gdb 17.47 万帧 `list_destroy →
> pa_rc_dec_slow → list_destroy`，与 unroll 层无关）。修复后 **N=1e6 的 list/实例链显式 drop、退出路径全部
> rc=0**，vthread（含 64 KiB 栈）10 万层正常，ASan leak check 干净；`list_destroy` 链的 C 递归深度恒
> ≤128（显式回收栈 + 最深一层内联递归），总工作量保持线性。
>
> 顺带修掉一个**既有 UAF**（基线 ASan 确定性复现）：dtor 级联中途的 `__del__` 里分配触发 major GC 时，
> 会把「父容器已摘链、子引用仍在缓冲里」的活跃子树当垃圾 free，dtor 再 dec 已释放块。
>
> 性能：12+6 基准 pin-min A/B（同源，两版 rt.o）无回退（min 比值 0.98–1.01，dtor 热点 queue_sim/
> obj_dispatch/dict_wordfreq 在噪声带内）。闸门：`--merge`（T0+T2 全量 ASan）**全部 PASS**，T5 见 §5。

## 0. 结论总览

| # | 检查项 | 结果 | 口径 |
|---|---|---|---|
| 1 | 基线复现 | 显式 drop：55000 OK / **60000 SIGSEGV(rc=139)**；退出路径同阈值 | `build/lead` @821b4887，8 MiB 主栈 |
| 2 | 崩溃点 | gdb **174721 帧**，重复 3 帧 `list_destroy→pa_rc_dec_heap_slice_fast→pa_rc_dec_slow`；外层 `pyadamas_fn_0__pa_main`（退出路径同理） | N=70000 |
| 3 | 修复后 | list 链 **1e6 显式 drop / 1e6 退出路径 rc=0**；dict/交替链 1e5；实例链 1e6（0.52s/73MiB）| 三种链型 + 退出 |
| 4 | vthread | 基线 256 KiB 栈：1500 OK / **2000 SIGSEGV**；修复后 1e5 层 OK，`PYADAMAS_VT_STACK_KB=64` 也 OK | vthread 内 drop |
| 5 | ASan | 20 万层 drop+exit：无 UAF/无 leak（detect_leaks=1）；基线 UAF 探针由 crash→通过 | rt_asan + `--asan` |
| 6 | 全量套件 | **817 ran ok / 0 失败**（ASan 全量，T2）；3 个新回归用例 normal/ASan 双跑 OK | `tests/run_tests.sh` |
| 7 | difftest | **747 个用例 / 0 不一致**（-O0 vs -O2） | `tools/difftest.sh` |
| 8 | 闸门 | `--merge`（T0+T2）TOTAL 1:32.60 **全部 PASS**；`--merge --full`（T5）TOTAL **11:40.29 全部 PASS** | 私有 build + 私有 SUITE_BUILD_DIR |
| 9 | 性能 | 12+6 基准 min 比值 0.98–1.01（噪声带内）；无回退 | pin-min 15 轮，重点项 31/41 轮 |
| 10 | 语义 | 链式结构析构顺序逐位相同；**分叉结构深度 >128 时被压栈分支晚于同父兄弟**（CPython trashcan 同类差异） | 见 §3 |

## 1. 复现（基线 master 821b4887）

```python
# /tmp/probe_deep.py：纯迭代构造，无 Python 递归 → 不触发 RecursionError
import sys
N = int(sys.argv[1])
node = []
for i in range(N):
    node = [node]
print('built', N)
node = None          # 显式 drop；删掉本行即『活到进程退出』
print('dropped')
```

```bash
O=/src/luo-proj/pyadamas/build/lead/pyadamas
$O build -O2 -o /tmp/base_drop /tmp/probe_deep.py
for n in 50000 55000 60000 70000 100000; do /tmp/base_drop $n; echo rc=$?; done
# 50000 rc=0 / 55000 rc=0 / 60000 rc=139 / 70000 rc=139 / 100000 rc=139（SIGSEGV）
```

崩溃点是 C 递归，不是 Python 递归：

```
(gdb) bt 12
#0 pa_rc_dec_slow
#1 pa_rc_dec_heap_slice_fast
#2 list_destroy
#3 pa_rc_dec_slow
#4 pa_rc_dec_heap_slice_fast
#5 list_destroy
...
(gdb) bt -8
#174714 ... pa_rc_dec_heap_slice_fast
#174715 list_destroy
#174716 pa_rc_dec_slow
#174717 pyadamas_fn_0__pa_main   ← 退出路径：生成代码释放模块全局根
#174718 main
```

- 每层 3 个 C 帧、实测 **≈145 B/层**（8 MiB / ~5.8 万层）；vthread 默认栈 256 KiB
  （`runtime/rt_vthread.c` 的 `vt_stack_bytes`）→ **≈1500–2000 层就崩**。
- 退出路径与显式 drop 走同一条链：`main` 收尾按 `pa_rc_dec_exit → pa_rc_dec → pa_rc_dec_slow`
  释放模块全局根，所以「N=10 万活到退出」同样 SIGSEGV。
- 基线阈值随栈大小线性移动（主栈 8 MiB ≈ 5.8 万、256 KiB ≈ 1.7 千），与 unroll 层、opt 档位无关。

## 2. 修复设计：显式回收栈（trashcan）+ 深度闸

`runtime/rt_core.c`：

1. **深度闸**：`pa_rc_dec_slow` 的「计数归零」分支在进入释放本体前检查
   `rc_destroy_depth >= RC_DESTROY_DEPTH_LIMIT`（128）且对象带 dtor（只有它们会再 dec 子对象）。
   命中时**不调用 dtor**，把对象压进本线程显式栈 `rc_trash` 后返回。延迟点选在
   `rc_unlink` **之前**：对象 rc 已是 0，但仍在 GC 堆链上、出边引用全部有效。
2. **归零释放本体抽出**：原 `pa_rc_dec_slow` 的 rc==0 分支（weakref hook / 统计 / `__del__` /
   unlink / dtor / 池回收）逐位搬进 `rc_release_zeroed()`，普通路径与回灌路径共用同一份逻辑。
3. **迭代回灌**：`rc_release_zeroed` 在 dtor 返回后把 `rc_destroy_depth` 减 1；降到 **0**（最外层
   释放调用）时 `rc_destroy_drain()` 循环弹出 `rc_trash`、重走释放本体，直到栈空。释放过程中再次
   递归到 128 层会继续压栈，由同一个 drain 循环续排；`rc_drain_active` 阻止 drain 重入。
   由于回灌发生在最外层释放调用**返回前**（池回收之前），链式结构「子先于父回池」的顺序与递归版
   一致。
4. **级联期间禁新 GC**：`gc_collect()` 在 `rc_destroy_depth != 0 || rc_trash_len != 0` 时直接返回
   （不动分配记账/阈值/`gc_need_check`，所以只是延后到级联结束后的下一次分配，不会漏收）。
   这保证 GC 永远看不到「已交给回灌栈、但还没析构」的 rc==0 对象，顺带修掉 §4 的既有 UAF。
5. 退出清理：`pa_gc_shutdown()` 归还 `rc_trash` 数组（懒分配，只在触发过深度闸时存在）。

为什么 128：实测每层 ≈145 B 的 C 栈（-O2），ASan 下更大；128 层即使「ASan + 256 KiB vthread 栈」也
留一个数量级余量，而正常代码的 dtor 嵌套极少超过 128（现有套件/基准 0 命中——见 §3）。

开关 / 缓存登记：**无新增 env 开关**（默认行为修复，不需要逃生门）。build_cache 的工具链指纹已经
包含 `rt.o` 内容摘要（`src/driver/build_cache.cpp` 的 `toolchain_id`：`bid:…|rt:…`），rt.o 变 →
toolchain_id 变 → modcache 目录键与 progcache/manifest 条目自动失效，无需在开关表里单独登记。

## 3. 语义分析（哪些不变、哪些变了）

**不变**：

- 引用计数/GC 可见性：压栈对象仍是 rc==0 的堆对象、仍在堆链上；级联期间不发起新 GC，级联结束后
  才能收集，所以「半死」对象及其子树对 GC 不可见的时间窗不存在。
- 析构顺序：**链式结构（每层单子节点）在任意深度都与递归版逐位相同**（10 万层 list 链实测输出
  一致）。深度 <128 的任何形状（= 现有全部用例/基准）顺序逐位不变。
- 池回收口径、统计/诊断/`__del__` 调用次数、退出期整堆清扫（`gc_free_body` 本来就不走 dtor 递归）。
- 异常安全：`__del__` 抛异常本来就 abort（rt_del.c 0.951 语义），不变。

**变了（已登记的偏差）**：

- **分叉结构、dtor 嵌套深度 >128** 时，先被压栈的分支会在最外层级联收尾后**统一 drain**，因此晚于
  同一父节点里「后处理」的兄弟。最小复现：
  ```python
  class A:
      def __init__(self, i): self.i = i
      def __del__(self): print('del', self.i)
  node = []
  for i in range(129): node = [A(i), node]   # 形状 [A_i, L_{i-1}]
  node = None
  # 期望/基线：del 128, 127, ..., 1, 0
  # 修复后：  del 128, 127, ..., 2, 0, 1   （A_1 在深度闸处被压栈）
  ```
  这是 CPython trashcan 同类的可观测差异（CPython 在 `Py_TRASHCAN_SAFE_LIMIT` 处分层回灌，
  `__del__` 顺序同样只在超深处变化；CPython 的阈值是几百，本实现 128）。**链式结构与 ≤128 层零差异**，
  且该偏差只在「单个对象子树里 dtor 嵌套 >128」时出现——现有 814+ 用例与 18 个基准 0 命中。
- 延迟析构对象的池回收时点：最外层级联结束前完成（相对递归版，池回收在子析构之后、父池回收之前，
  链式结构顺序相同）。
- GC 触发时点：dtor 级联期间的新收集请求延后到级联后的下一次分配（只影响内存峰值时机，不影响命中
  判定/统计终值）。

## 4. 顺带修复：dtor 级联中途 major GC 的 UAF（既有 bug）

基线 master 可确定性复现（ASan）：

```python
class Holder:
    def __del__(self):
        junk = []
        i = 0
        while i < 200000:      # 纯 tracked 分配，把 major 阈值顶穿
            junk.append(['xxxxxxxxxx'])
            i += 1
        junk = None

payload = [Holder(), [1, 2, 3, 4, 5]]
payload = None
print('cascade done')
```

机制：`payload` 归零 → 已 `rc_unlink`（GC 集合里看不到它）→ dtor 逐个 dec 元素；dec `Holder` 时先跑
`__del__`，其中分配触发 **major GC**。此时兄弟元素 `[1,2,3,4,5]` 还挂在已摘链父容器的缓冲里，
从 GC 根不可达 → 被 `gc_free_body` 释放；`__del__` 返回后父容器 dtor 继续 dec 已释放块
（基线 ASan：`heap-use-after-free in pa_rc_dec_slow`，freed by `gc_free_body` ← `gc_collect_body`）。

修复即 §2-4 的「级联期间禁新 GC」：`rc_destroy_depth > 0` 时不发起收集。回归用例
`tests/run/gc_major_during_del.py`（普通模式输出与 CPython 一致，ASan 下基线崩、修复后过）。

## 5. 验证

### 5.1 功能 / 内存

```bash
WT=/src/luo-proj/.wt/p424-rcdestroy; B=$WT/build/rcdestroy/pyadamas
# 基线崩溃点之后：1e6 层显式 drop + 退出路径
$B build -O2 -o /tmp/drop /tmp/probe_deep.py && /tmp/drop 1000000        # rc=0
$B build -O2 -o /tmp/exit /tmp/probe_exit.py && /tmp/exit 1000000        # rc=0
# ASan：20 万层 drop + 退出 + leak check
$B build --asan -O1 -o /tmp/drop_a /tmp/probe_deep.py
ASAN_OPTIONS=detect_leaks=1:halt_on_error=1 /tmp/drop_a 200000           # rc=0，无 leak
# 运行期模式矩阵（conservative / 增量标记 / RC 统计 / GC 关闭 / 索引）
for e in PYADAMAS_GC_CONSERVATIVE=1 PYADAMAS_GC_INCR_MARK=1 PYADAMAS_RC_STATS=1 \
         PYADAMAS_GC_DISABLE=1 PYADAMAS_RC_INDEX=1; do env $e /tmp/drop 100000; done  # 全 rc=0
```

回归用例（已提交，normal/ASan 双跑 `ran ok`）：

| 用例 | 覆盖 | 基线行为 |
|---|---|---|
| `tests/run/deep_nest_destroy.py` | list / dict / list-dict 交替 / 实例链 10 万层显式 drop + 退出路径 | 60000 层 SIGSEGV |
| `tests/run/vt_deep_nest_destroy.py` | vthread（256 KiB 栈）内 10 万层 list 链 drop | 2000 层 SIGSEGV |
| `tests/run/gc_major_during_del.py` | dtor 级联中途 major GC（§4 UAF） | ASan heap-use-after-free |

### 5.2 套件 / 差分 / 闸门

| 项 | 命令 | 结果 |
|---|---|---|
| 全量套件（ASan，T2） | `PYADAMAS_TEST_ASAN=1 bash tests/run_tests.sh build/rcdestroy build/rcdestroy/pyadamas` | **817 ran ok / 0 失败** |
| difftest 全量 | `PYADAMAS_TEST_JOBS=16 bash tools/difftest.sh build/rcdestroy/pyadamas` | **747 用例 / 0 不一致** |
| `--merge`（T0+T2） | 私有 build + 私有 `SUITE_BUILD_DIR`，`--base 821b4887` | **全部 PASS**，TOTAL 1:32.60（suite 61.16s / difftest 16.66s / check_size / binary_size / win64 / mn）|
| T5（`--merge --full`） | 同上 | **全部 PASS，TOTAL 11:40.29**（见 §5.4）|
| ctest | `ctest --test-dir build/rcdestroy` | 14/15 通过；唯一失败 `pyadamas_pkg` 为**基线既有**（见 §6 末条）|

### 5.3 性能（无回退）

同源 A/B：两版 rt.o（baseline `build/lead` vs 新 `build/rcdestroy`），同一份基准源码各编一份，
`bench/pinbench.py` 的 pin-min 口径（绑核 + ABBA 交替 + 多轮）测同一工作负载的 min。
12 个 `bench/compare` + 6 个 `bench/realistic`，15 轮；dtor 热点 31/41 轮复测。

| 用例 | cur/base min | 备注 |
|---|---|---|
| binary_trees | 1.01–1.11（p10 0.97–1.01）| 程序本体仅 ~2–3 ms，进程启动占一半 → 噪声主导，p10 无回退 |
| queue_sim | **0.990 / 1.008 / 1.012**（三次） | tuple/list 释放热点，落在噪声带 |
| obj_dispatch | 0.992–0.997 | 实例释放热点 |
| dict_wordfreq | 1.001 | 字典/字符串释放 |
| str_build | 1.000–1.010 | 字符串 builder |
| 其余 7 个基准（fasta/nbody/nqueens/collatz/fannkuch/mandelbrot/matmul/sieve/spectral_norm/fib） | 0.97–1.03（单次 15 轮） | 计算密集型，释放路径不在热面 |
| 其余 realistic（rec_memo/sort_struct） | 0.993 / 1.005 | — |

结论：**无可测回退**；新增成本是「归零释放」路径上的 1 次 TLS 读取 + 深度计数（只在 refcount 归零
时执行）与释放本体的一次函数调用，基准级落在噪声内。

### 5.4 T5 全闸门

`bash tools/checkall.sh --merge --full --base 821b4887`（私有 build / 私有 SUITE_BUILD_DIR /
`CHECKALL_SKIP_BUILD=1`，构建手工完成；T5 跑在 rt.o 与最终提交**逐字节相同**的构建上）：

| 项 | 结果 |
|---|---|
| suite（全量，普通模式） | **817 ran ok / 0 失败** |
| difftest（全量） | **747 / 0 不一致** |
| netbench | PASS（A/B M=1,4,8 ×7 + 缩放 + 稳定性 120/120） |
| selfhost-ast / selfhost-check | **743 / 743**、**881 / 881** |
| selfhost-canonical | **417/417**（ir_ok 417、asm 429343 行、run-ok 84 例） |
| selfhost-e2e / selfhost-io | 36/36（负例 26/26）、10/10/10/10（负例 3/3） |
| fixed-point（新鲜、全量行为等价） | **P1==P2（2745549 行逐字节）、stage2==stage3、行为等价 43/48** |
| bench-12x4 | 48/48 输出逐字节一致 |
| cache_key / win64 / mn_skeleton / check_size / binary_size | PASS |
| avx512_vect / vect-variants / perf-baseline | SKIP（本机 perf 不可用，与 R53 同口径） |
| TOTAL | **11:40.29，结果：全部通过** |

## 6. 风险 / 未验证 / 负结论

- **析构顺序偏差**：§3 的分叉 >128 层场景。无开关（默认行为修复）；如需逐位比较旧行为只能回退
  整补丁。现有用例/基准 0 命中该形状。
- **GC 延后**：dtor 级联期间不收集。若用户的 `__del__` 在单次级联里分配大量内存，峰值内存会比基线高
  （基线此时会触发 GC、并可能因此踩 §4 的 UAF）。只影响峰值，不影响终值/统计。
- **vthread 挂起中途级联（未测）**：若 `__del__` 里调用会挂起 vthread 的阻塞操作（vthread 协作调度），
  级联会带着 `rc_destroy_depth>0` 挂起，其它 vthread 的 GC 被延后到它恢复；回灌栈是 OS 线程局部的，
  恢复后由同一 OS 线程排空（堆按 M 归属，安全）。该路径属极端用法，未做专项测试；正常 `__del__`
  （同步代码）不会挂起。
- **>1e6 深度未测**：1e6 已验证（list / 实例链）；更深的线性增长只有内存限制，C 栈不再增长。
- **栈大小假设**：`RC_DESTROY_DEPTH_LIMIT=128` 按「8 MiB 主栈 / 256 KiB vthread 栈」与 ≈150 B/层
  估算；若未来把 vthread 栈调到 <64 KiB（`PYADAMAS_VT_STACK_KB` 最小允许 16 KiB）且 ASan 叠加极深
  的 dtor 塔，余量会变小——16 KiB 实测未覆盖，登记为已知边界。
- **基线数字的平台依赖**：崩溃阈值（8 MiB 主栈 ≈5.8 万层）随 ulimit -s / 平台变化；回归用例取 10 万
  层，跨平台仍有充足余量（win64 运行期同源，win64_target 闸门通过；Windows 主栈默认 1 MiB，
  但该路径的深度闸同样生效）。
- **既有失败（与本轮无关，记录备查）**：`ctest` 的 `pyadamas_pkg` 在基线 master 上同样失败——用
  `build/lead` 与修复后编译器各跑 `tests/pkg/run.sh` 均为 **37 FAIL / 55 checks、23 次 SIGSEGV**，
  失败集合逐项相同；崩溃点在本轮完全没碰的 C++ 侧（`std::_Rb_tree::_M_erase` 递归）。包管理按
  AGENTS §0 属最后优先级，本轮不修，仅登记。
- 无负结论：本轮为 P0 正确性修复，未见性能/语义回退（除已登记的超深分叉析构顺序偏差）。
