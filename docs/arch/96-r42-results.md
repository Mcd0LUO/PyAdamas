# 96 — R42 结果：🏆 **stage2 fixed-point 达成（P1==P2 逐字节、stage2==stage3 二进制相同）**；stage0 stdlib 路径 cwd 依赖修复；queue_sim 地址反馈 1.0469（2026-12-11）

> 三轨：① **stage2 fixed-point**——舞台 1 自应用产物 P1 与舞台 2 自应用产物 P2 **逐字节相同**（2,006,187 行 asm / 41.6MB）、stage2 与 stage3 二进制相同 → **自举路线图终点达成**；② **stdlib 路径 cwd 依赖修复**（R38b 回归，`pyadamas::stdlib_dir()`，任意 cwd 编译一致）；③ **queue_sim 内层循环地址反馈**：δ=36 死点填充 1.0565→1.0469（<1.05），E1+δ 组合 1.017–1.021，闭合 qsim17「Ir 被地址位移吞掉」结论。

## 0. 闸门

- full：suite 808/0、difftest 738/0、bench-12x4 48/48、win64、mn_skeleton、cache_key、check_size（含文档数字）全绿。
- 自举：stage1 分层 **6/6 ACCEPT**；canonical **335/335**（359,790 行 asm）；e2e 36/36+负例 25/25；io e2e 10/10；L5 全口径 all_ok=True。
- **bootstrap_fixedpoint2 独立复验：RESULT OK（verdict=verified；P1==P2=1；stage2==stage3=1）**。

## 1. 🏆 stage2 fixed-point 达成（路线图终点）

`tools/bootstrap_fixedpoint2.sh --amalgam <L5>`（主仓库 build/lead 独立复跑）：

| 阶段 | 结果 |
|---|---|
| [2/8] stage1 = stage0 编 L5 | 8,476,248B，5.9s，deterministic=1 |
| [3/8] stage1 冒烟 | canonical stdout_ok=1 |
| [3.5/8] 路径契约 | same-path emit equal=1；同内容异路径仅 7 行 path-only 差 |
| [4/8] stage1 self-apply | rc=0 accepted、asm 41,637,625B、det=1 |
| [5/8] stage2 = as+cc(P1+rt.o) | 10,731,152B、冒烟 asm_equal_s1=1 |
| [6/8] stage2 self-apply → P2 | accepted、asm 41,637,625B、det=1 |
| [7/8] **P1 vs P2** | **逐字节相同：2,006,187 行 asm（sha256=088b38ec…）** |
| [7/8] stage2 vs stage3 | **二进制相同**（10,731,152B，sha256=c2dd194c…） |

**两层崩溃根因（均为 pa canonical 自举产物的代码/元数据错，已修）**：
1. **类布局漂移**：`asm_parse.parse_ir_source` 对字段做源码文本重扫；R41 隐式字段下把 `UMap.before` 等判成不可定型追加尾部，而 lower（AST）按字典序定型 → UMap dtor dec `8/24/40` 而非 `16/32/48`（对 int 字段做 dec）→ 首个 SIGSEGV。修复：`pa_compiler.compile_canonical` 类布局改以 lower `CLASSES` 为准（带 class count/order fail-closed 校验）。
2. **ifexp 借用槽双释放**：`gen_ifexp` 的 join 槽是 borrow 槽但未登记 `f.borrow_slots` → 函数出口 `release_heap_slots` 当 owned 再 dec 一次。最小复现 `v: str = xs[i] if 0<=i<len(xs) else ""`（修复前 IR 比 stage0 -O0 多 3 条 load/dec/store）。修复：+1 行登记 borrow 槽；新增 `tests/selfhost/asm_cases/ifexp_heap_borrow.py` 回归。

**含义**：pa 编译器编译自身（stage1）→ 该产物再编译自身（stage2）→ 输出逐字节固定；且两代二进制相同。**自举前中后端 + stage1 + stage2 全部达成。**

## 2. stage0 stdlib 路径 cwd 依赖修复（R38b 回归）

- 根因：`src/cimport/native_sigs_parse.cpp` 仍有 `#define PYADAMAS_STDLIB_DIR "stdlib"` 相对回退 → 从 /tmp 等 cwd 编译 `import time` 找不到 `.pysig`（`module time has no attribute perf_counter`）；cwd 放旧 sigs 副本还会静默改变产物（asm +`cvtsi2sdq`）。
- 修复：改 `pyadamas::stdlib_dir() / "sigs"`（与 `driver/modules.cpp path_under_sigs_dir` 同源；保留 `PYADAMAS_STDLIB` 覆盖与可执行文件旁发布布局回退）；删相对回退（fail-closed）。
- 验证：/tmp、/、仓库根均逐字节同产物（12 基准 asm 12/12 相同）；cwd 不再参与产物；从 cwd=/tmp 跑 tests/run 抽样与 tests/modules **64/64** 通过；T5 full 闸门全绿。

## 3. queue_sim 内层循环地址反馈（qsim18）

- 实现 `PYADAMAS_INNERLOOP_PAD=<δ>`（默认关/fail-closed）：最热 depth≥2 自然循环「死点填充」（上一块以跳转/返回结束的位置插 δ 字节 nop，零执行成本只平移地址）；`tools/innerloop_pad.py` 两遍地址反馈（δ=0 基线 → 逐 δ 编译+stdout 校验 → 7 轮 ABBA 粗测 → top3 31 轮复核）。
- 族测量：内层 while 死点 δ=0..63 墙钟 0.9882–1.3121（r=0.9990，Ir/Bc/Bcm 逐点不变）→ 纯前端地址效应；自然对齐判负（内层头 32B **+25.4%**、回边 32B **+21.8%**）。
- **可复现 δ=36**：queue_sim pa/Go **1.0565→1.0469（<1.05 达成，余量薄 p75=1.0504）**；默认关（δ 是每程序地址量）。
- **闭合 qsim17 结论**：E1 产物上重选 δ=37 → **1.0210/1.0201**，δ=36 → 1.0192/1.0167（E1 δ0 与 δ36 Ir 逐点相同）→「E1 的 Ir −4.44% 被热循环地址位移吞掉」定量闭合；E1+δ 仍 opt-in（E1 的 12 基准矩阵未做）。

## 4. 下一步（R43）

1. **收尾自举工程化**：stage2 fixed-point 纳入常规闸门（`--merge` T4/T5 已可跑）；自举产物/编译器二进制回归（stage2 编译 → 用 stage2 编 12 基准/自举语料，验证行为等价）。
2. **全基准逼近/反超 C++**：当前 12 基准 vs C++ 仍 3 项落后——fib（1.85×，g++ 算法级变换，需 allocator/IR 实参方向）、fannkuch（1.33×）、collatz（1.06×）；realistic queue_sim 默认 1.10（δ/E1 组合 opt-in 后 1.017–1.021 需默认化论证）。
3. 编译速度：native_sigs parse TU 6.9s、main.cpp 9.2s 为 Top；typecheck.py 拆段；CI/多 worktree ccache 治理。
4. 代码组织：selfhost typecheck.py（5184 行）拆段；pa_compiler 驱动拆分。
