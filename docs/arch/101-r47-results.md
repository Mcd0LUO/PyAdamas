# 101 — R47 结果：P0 dict 逐字节修复 + B04 扩量（accepted 48→72）、第二个 tier C pass BCE（oracle 368/368，性能向判负）（2026-12-11）

> 两轨：① **cov1**——P0 修 `dict[str,float]`/`dict[unknown,unknown]` 的 asm/IR 逐字节；B04 扩量（print 序列/native 成员/os.path/net/uname/inf-nan 等）→ **accepted 48→72**（IR 63 / asm 61）、canonical **387/387**；② **bce**——第二个 tier C pass（C++ R22 while-BCE 移植）→ 与 C++ 单 pass oracle **368/368 逐字节**，但仅 **1/368** 命中 → **BCE 性能向判负**。

## 0. 闸门

- **T5（--merge --full）全绿**；**stage2 fixed-point PASS 117.9s**（P1==P2、stage2==stage3、行为等价 40/48）。
- stage1 分层 **6/6 ACCEPT**；canonical **387/387**（392,474 行 asm）；BCE 检查工具 **PASS**（零回归 387/387、双实现、oracle）；check_size 通过。

## 1. P0 修复 + B04 扩量（cov1）

**P0（R46 发现的两个既有 asm bug，先于扩语料修）**：
- `dict[str,float]`/`dict[int,float]` 下标读 asm：`raw_ret` float-dst 路径（先 `movq %rax,%xmm0` 再浮点落位）→ asm 逐字节。
- `dict[unknown,unknown]`（own_kind=2 / 空 dict kind 3/2/2 / 局部未知索引启发式 + 全局函数类型截断）→ IR/asm 均逐字节；均有 canonical 用例钉住。

**B04 扩量（数据驱动，非用例特判）**：print 序列（list/tuple）、print(bytes/None/异常值)、native 成员表（math.fsum/prod/sumprod/dist/frexp/modf、os.path.split/splitext、net.socketpair/recvfrom、os.uname）、bytes/str 池分域、math inf/nan 常量。

**数据**：tests/run 739 → **accepted 48→72**、IR 逐字节 43→63、asm 逐字节 41→61（后两数字仅 accepted 子集）；canonical **368→387/387**（+19 新例全 IR+asm 逐字节 + run-ok）；stage1 6/6、fixedpoint PASS 107.7s。

**未修/负结论**：accepted 中 9 例 IR 不逐字节属既有缺口（多行表达式行号元数据、空 list 推导 refinement、except-as unknown 全局、string 池序）——已记 commit message，建议后续 P0 批；B04 剩余 ~65 例以**模块类**（queue.Queue/io.StringIO/weakref/threading/configparser/argparse/itertools）为主，需模块类布局+方法表（XL），from-import 纯 Python 模块（typing/contextlib/statistics）亦未做。

## 2. 第二个 tier C pass：BCE（bce）

- `selfhost/opt_bce.py`（812 行）：C++ `src/opt/intloop_bce.cpp` 的 R22 while-BCE（`loop_bound_bce_function`）逐判据移植 + `il_loop_op_safe` 白名单 + `shape_inert_functions`；`pa_compiler --opt=bce|all`（all = fold→licm→bce，与 C++ 固定相对顺序一致）。
- **正确性硬判据**：临时 C++ 单 pass 隔离 oracle（验证后还原、未提交）→ **pa `--opt=bce` IR == C++ 单 pass 输出 368/368 逐字节**；默认路径零回归 IR+asm **368/368**；双实现/不动点 368/368；A-B 运行 363/363（+5 pymod skip）。
- **收益与判定**：changed **仅 1/368**（`for_tuple_basic.py`：1 条 index.get→unchecked；asm call→2 条内联 mov），热点 nqueens/sieve/spectral/fannkuch/nbody 命中 **0**（上界是 range 参数/计算值而非 `len(容器)`，证明链不成立）⇒ **BCE 不值得作为性能向 tier C 继续投入**；真实价值在 `version_bounds_affine`（ILV：守卫+unchecked 克隆，nqueens 有命中）或先补 slot forwarding/unroll 前置 pass。
- 顺带修复 IR 框架缺口：`import.module`/`call` 进 canonical op 全集（R46 pymod 引入但未登记，master 上 `--opt=*` 在 5 个 pymod canonical 用例 fail-closed）；`LICM_CALL_OPS` 补 `call`（间接调用须算 has_call）。
- 工时 **~30 min**（与 LICM ~35min 同量级，远低于 R45 首估）；tier C 流水线（oracle/双实现/A-B/不动点/零回归）已固化第二个 pass。

## 3. 工具修复（lead，R46/R47 遗留）

- `selfhost_licm_check.py`：SIMPLIFY_ENV 补 `PYADAMAS_TYPE_TAGS=0`；pymod 用例独立链接不可行 → `skip-module-link`（与 bce 检查同口径）；`[8]` 管线段改为单 pass LICM 口径（fold→licm→bce 全管线由 `selfhost_bce_check.py` 覆盖）。
- `selfhost_split_check.py`：lower 组指纹同步（R46 pymod 后 10 段 9594 行、后置改动 116 个顶层名原序保留）。

## 4. 仓库状态

- canonical **387/387** 逐字节；stage1 6/6；stage2 fixed-point PASS；selfhost 全部 ≤1200 行。
- corpus：**accepted 72/739（IR 63、asm 61）**；B04 剩余模块类/from-import 为下一批。

## 5. 下一步（R48）

1. **P0 第 2 批**：accepted 中 9 例 IR 不逐字节（行号元数据/空 list 推导/except-as unknown/string 池序）——正确性优先。
2. **B04 模块类**（~65 例，XL）：queue/io/weakref/threading/configparser/argparse/itertools 的模块类布局+方法表+类方法降级。
3. **优化器**：ILV/version_bounds（nqueens 有命中）优先于 BCE；inline 是性能真正杠杆（下一步前置）。
4. 生产化路线复测：每轮 accepted + IR 逐字节双数字；27 桶路线图。
