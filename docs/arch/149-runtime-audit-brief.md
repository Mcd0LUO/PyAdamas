# 149 — R63 运行时审计简报（运行时模块地图 / 不变量 / 已知债 / 审计清单）

> 目的：给独立审计代理一份**当前树（master `ad8ee2ab`）**的运行时全貌与已知问题清单，避免从旧文档得到过期结论。
> 审计范围：`runtime/**`（C11 运行时）+ 与运行期 ABI 相关的 `src/backend` 发射约定。

## 1. 代码地图（runtime/，44 个 .c + rt_internal.h + win_shim/win_min）

| 组 | 文件 | 职责 |
|---|---|---|
| 核心 RC/GC | `rt_core.c` | RC 头（64B）、kind 表（13 universal + 26 OBJ 子 kind）、dtor/release 分派、循环收集器、GC 根/扫描、R54 深链迭代回灌/trashcan、级联期禁 GC |
| | `rt_internal.h` | 共享布局/宏/内联（RC 头、kind 枚举、scan）；**审计从这里开始** |
| 容器 | `rt_list.c`、`rt_dict.c`（dict+set）、`rt_slice.c`、`rt_deque.c`、`rt_buffer.c`、`rt_str.c` | 动态容器布局、迭代、切片、R55 fresh-slice 复用（`pa_list_slice_reuse_do`） |
| 类型/对象 | `rt_class.c`（含 `pa_dyn_check`）、`rt_any.c`（unknown 分派）、`rt_del.c`、`rt_hash.c` | 类实例/vtable、unknown 域、`__del__`、哈希 |
| 标量/大数 | `rt_big.c`、`rt_complex.c`、`rt_math.c`、`rt_format.c`、`rt_lang.c` | big int 四则/模幂、complex、数学、格式化、语言缺口 |
| 异常 | `rt_exc.c`、`rt_eh.c`、`rt_personality.c` | 异常对象/handler 栈、零开销异常胶水、`_Unwind` personality/LSDA |
| 生成器/异步 | `rt_gen.c`、`rt_async.c`、`rt_task.c`、`rt_fd.c`、`rt_agen.c` | 生成器、协程/事件循环、Task/Future、fd 轮询、异步生成器 |
| 线程 | `rt_vthread.c`（+ `rt_task.c`） | 虚拟线程/M:N 调度、pin/并发（R44 起的 vthread 面） |
| IO/OS | `rt_file.c`、`rt_os.c`、`rt_time.c`、`rt_subprocess.c`、`rt_stdlib.c` | 文件对象、os、time、subprocess（fork/exec/流重定向）、stdlib 杂项 |
| 标准库 | `rt_itertools`（在 rt_stdlib?）、`rt_json.c`、`rt_re.c`、`rt_datetime.c`、`rt_functools.c`、`rt_random.c` | 各 stdlib 原语 |
| FFI/桥 | `rt_cffi.c`、`rt_cpy.c` | C FFI、CPython 桥 |
| 网络 | `rt_net.c` | socket/HTTP 面（netbench 门禁） |
| 调试 | `rt_debug.c`、`rt_diag.c`、`rt_templ.c` | traceback、诊断、模板 |
| 平台 | `rt_win32_init.c`、`rt_win_abi.c`、`win_shim/`、`win_min/` | Win64 目标垫片（T0 的 win64_target 闸门） |

## 2. 核心不变量（审计重点）

1. **RC 头 64 字节**（`docs/mem-rc-header.md`：评估过 48B，结论不可单做）；refcount 之外含 kind/scan 与容器元数据。
2. **kind 表**：13 universal kind + 26 OBJ 子 kind；dtor/release 由 kind 或类元数据决定（`pa_rc_dtor_indirect`/`pa_rc_dtor_instance`）。
3. **GC 可见性**：任何「把对象从 RC 图摘下」的操作必须排在 GC 可见性变化之后（R54 的延迟点 = `rc_unlink` 前）；trashcan 迭代回灌复用 `rc_release_zeroed`。
4. **dtor 深度闸**：默认 128 层后转入显式回收栈（防 C 递归爆栈）；已知：**分叉结构 >128 层析构顺序与 CPython trashcan 有同类偏差**（已登记，见 `118-r54-rcdestroy.md`）。
5. **异常**：setjmp 兜底（生成器/协程/异步生成器整函数排除）+ 零开销已实测但非默认；handler 栈/帧清理语义见 `exc-semantics.md`/`exc-frame-cleanup.md`。
6. **vthread**：栈大小语义（256 KiB 默认？显式 64 KiB 测试通过）、跨 suspend 的帧记录、禁止 RC 递归、失败/放弃路径。
7. **subprocess/IO**：fork 后只允许 async-signal-safe；管道/流重定向的 fd 归属；Python 语义（CPython 子进程）。
8. **net**：socket 生命周期、fd 轮询与 RC 释放顺序、M=1/4/8 缩放门禁。

## 3. 已知问题 / 债务（审计时不要重复发现已登记的）

| # | 项 | 状态/证据 |
|---|---|---|
| 1 | 深链析构（R54 已修）：8MiB 主栈/256KiB vthread 栈的嵌套容器 drop SIGSEGV | 已修；1e6 层、10 万层 vthread OK；**>128 层分叉析构顺序偏差**已登记（设计取舍） |
| 2 | weakref | **未实现**；方案见 `docs/weakref-design.md`（旁表 + 释放 hook，不改 RC 头） |
| 3 | 并发/分代 GC | 仅设计稿（`docs/concurrent-cycle-gc-design.md`）；当前为分代循环收集，GC 诊断可开 |
| 4 | unknown 语义退化 | 已修 4 个 bug，剩余缺口见 `docs/unknown-semantics-audit.md`（**优先审计：unknown 容器的指针语义**） |
| 5 | 异常性能 | 抛出路径比 setjmp 慢 ~7×（`docs/exc-path-performance.md`：方案 A 施工图；B/分配侧已证否） |
| 6 | RC 头 64B | 评估不建议缩到 48B（`docs/mem-rc-header.md`） |
| 7 | heap slot promotion | 反例：放行后慢 5.5%（`docs/heap-slot-promotion.md`），当前默认关 |
| 8 | R55 fresh-slice 复用 | `pa_list_slice_reuse_do` **默认开**（fannkuch Ir −16.4%）；语义=复用 fresh list 底层数组，审计时确认无别名破坏 |
| 9 | `pa_dyn_check`（R62） | Any→有标注 list[类] 的运行期检查；R62 才补发射（修前静默错值），运行时实现见 `rt_class.c:42` |
| 10 | 4 例 -O2 语义差 | 基线既有（非 runtime：编译侧 -O2 与 -O0 输出不同），见 `docs/arch/141/148` |
| 11 | 平台 | Win64 垫片已可用（T0 win64 闸门 8 asm + 3 COFF + wine 12 例）；SysV 为主目标 |

## 4. 验证入口（审计复现命令）

```bash
# 增量构建（C++ 编译器）
cmake -S . -B build/audit -G Ninja -DCMAKE_BUILD_TYPE=Release && cmake --build build/audit -j16
# 运行时全量语义套件（817 例）
PYADAMAS_TEST_JOBS=16 bash tests/run_tests.sh build/audit build/audit/pyadamas
# 运行时 ASan 全量（runtime/ 改动必跑）
PYADAMAS_TEST_ASAN=1 PYADAMAS_TEST_JOBS=16 bash tests/run_tests.sh build/audit build/audit/pyadamas
# 单用例
build/audit/pyadamas build --asan -O1 -o /tmp/t tests/run/<case>.py && ASAN_OPTIONS=detect_leaks=0 /tmp/t
# 闸门（T2 = runtime 改动自动全量 ASan；T5 = 全套 + fixedpoint + pin）
bash tools/checkall.sh --merge          # 日常（runtime 改动会命中 T2 ASan）
bash tools/checkall.sh --merge --full   # T5（并发 5 lane）
# 性能门禁（净核、与 Go 对比，15 轮）
bash tools/checkall.sh --merge --full --no-build   # 含 pin-realistic
# 网络门禁
bash tools/checkall.sh --net
```

## 5. 审计检查清单（按模块）

- [ ] **RC/GC**：每个 pa_rc_inc/dec 配对、异常路径、容器 remove/clear、DTOR 递归、循环收集器的 mark/sweep 根集合、GC 期间分配。
- [ ] **未知语义**：unknown 值/容器在 index/迭代/比较/真值路径是否退化成指针语义（`unknown-semantics-audit.md` 的 4 个已修 bug 是最佳样例）。
- [ ] **异常**：setjmp 路径的帧清理、`pa_exc_*` 对象 RC、`with/try/finally` 的退出、跨生成器/协程的 `_Unwind` 边界。
- [ ] **容器**：slice/view 别名（R55 复用）、dict 迭代中修改、set 元素 hash/RC、deque/list 缩容、buffer 越界。
- [ ] **IO/subprocess**：fd 泄漏、fork 后 async-signal-safe、stdin/stdout/stderr 语义、异常路径关闭。
- [ ] **线程/vthread**：M:N 调度、跨 suspend 的 RC/GC 交互、栈溢出边界、pin/隔离模式（`PYADAMAS_VT_*`）。
- [ ] **网络**：socket 错误路径、非阻塞、fd 轮询与关闭、M=8 缩放。
- [ ] **FFI/CPython 桥**：托管对象生命周期跨越 C 边界、CPython GIL/引用计数（`rt_cpy.c`）。
- [ ] **大数/字符串**：big int 溢出/模幂、非 ASCII str 索引（R54 优化过 O(n²)→O(n)）、format。
- [ ] **诊断**：traceback 与 panic 路径自身不分配/不崩。

## 6. 相关文档索引

| 文档 | 内容 |
|---|---|
| `docs/runtime.md` | 运行时完整手册（ABI/对象布局/函数表/内存模型/循环收集器，1259 行；**以本简报 §1-3 为准解释近期变更**） |
| `docs/unknown-semantics-audit.md` | unknown 语义缺口（审计首读） |
| `docs/exc-semantics.md` / `docs/zero-cost-exceptions.md` / `docs/exc-frame-cleanup.md` / `docs/exc-path-performance.md` | 异常模型与性能 |
| `docs/arch/118-r54-rcdestroy.md` | R54 深链析构修复/trashcan/顺序偏差 |
| `docs/arch/120-r55-fannkuch.md`（+116/119/125） | R54/R55 性能与 fresh-slice 复用 |
| `docs/mem-rc-header.md` / `docs/heap-slot-promotion.md` / `docs/weakref-design.md` | RC 头/heap 槽/weakref 评估 |
| `docs/concurrent-cycle-gc-design.md` / `docs/go-concurrent-gc-study.md` | GC 设计研究 |
| `docs/vthread-design.md` / `docs/mn-concurrency-design.md` / `docs/static-boundary-contract.md` | 线程/并发设计 |
| `docs/arch/148-r62-results.md` | 最新总状态（M2 100%、M4 81.8%、覆盖 348） |

## 7. 最近变更（必须知道的）

> **R64（2026-12-13）已合入独立运行时修复补丁**（vthread EH personality/CFA、drain 原子判定、time.strptime 公历口径、file/os 位置与 Unicode、deque 无界哨兵、list/dict/str、win_shim），并修复 7 个运行期用例；suite 828/0。细节见 `docs/arch/152-r64-results.md` §1，审计时以该节列出的行为变化为准。


1. **R54（2026-12-12）**：`rc_release_zeroed` + dtor 深度闸 128 + 显式回收栈迭代回灌；`__del__` 级联中途 major GC 的既有 UAF 修复；延迟点在 `rc_unlink` 前。
2. **R55（2026-12-12）**：`pa_list_slice_reuse_do` fresh-slice 融合（默认开）；`pa_list_slice_reuse`（R54 fresh-list 复用）——两者都与 slice/list 别名语义相关，审计优先确认。
3. **R62（2026-12-12）**：`pa_dyn_check` 开始发射（Any→有标注容器）；`rt_class.c:42` 实现，之前是静默错值。
4. **R57c**：`rc_redundant_pairs`/`rc_immortal_elide` 是 C++ **优化 pass**（编译侧），非运行期；审计 runtime 时不必找对应代码。

