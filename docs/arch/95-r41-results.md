# 95 — R41 结果：⭐ **stage1-full 达成（pa 编译器编译整个 27k 行自身源码，accepted 6/6）**；stage2 首次自应用成功、第二代冒烟 segfault 待修；L5 缺口清零（2026-12-11）

> 四轨：① **stage1-full**——L5（整个编译器 27186 行）被 pa 编译器 canonical 接受，L5 全口径 tokens/ast/check 739/739/739 + IR/asm 334/334 逐字节；② **L5 缺口清零**——@dataclass 展开、隐式字段局部名/一元推断、import time、下标 AugAssign、拼接重名去重（6→0）；③ **stage2 首次自应用成功**（stage1 编译自身 rc=0、asm 41.6MB、deterministic）→ 第二代 stage2 构建成功但冒烟 SIGSEGV（下一轮调试）；④ stage2 路径契约（两代同绝对路径）落定，harness selftest 7/7。

## 0. 闸门

- full：suite 808/0、difftest 738/0、bench-12x4 48/48、win64、mn_skeleton、cache_key、check_size（含文档数字）全绿。
- 自举 harness：**stage1 分层 6/6 ACCEPT**（L0–L5）；L5 全口径 all_ok=True（tokens 739/739、ast 734/734、check 739/739、IR 334/334、asm 334/334）；canonical 334/334；e2e 36/36+负例 25/25、io e2e 10/10、ast 734/734、check 872/872。
- 本轮无 runtime/C++ 改动（仅 selfhost + tools/docs）→ 按 AGENTS §3/§4 未跑 ASan。

## 1. ⭐ stage1-full：整个编译器的 pa 自编译达成

`tools/selfhost_stage1_frontend.sh`：**pa_compiler canonical 分层接受 6/6（全部接受）**，L5_full rc=0。

| 项 | 结果 |
|---|---|
| L5 拼接规模 | 27186 行（lexer+parser+desugar+typecheck+lower 三段+asm 四段+pa_compiler 驱动；去重后顶层名 722） |
| stage0 编 L5 基线 | tokens 739/739；ast 734/734；check 739/739（100%） |
| pa 编译器编 L5 | **accepted**；L5 全口径 all_ok=True：tokens 739/739、ast 734/734、check 739/739、IR 334/334、asm 334/334 逐字节 |
| stage1 self-apply（canonical） | rc=0 accepted、asm 41,643,568B、deterministic=1 |

**L5 缺口闭合（4 项移交 R42 前全部清零）**：
- **l5a @dataclass 展开 + 隐式字段推断**：canonical 输入是裸 AST（无 desugar），需在 lower 合成 `__init__`（仅构造语义，repr/eq 未建模）；隐式字段初值推断补「局部名（静态类型表）」与「一元表达式（-1/+x/~x/not）」，asm 源码扫描同步；L5 首错 class decorator → import time。
- **l5b import time + 下标 AugAssign**：`import time` 按 import sys 口径零指令放行 + `time.perf_counter()→pa_time_perf_counter`；下标目标 AugAssign 复用 stage0 读-改-写口径（下标求值两次与 -O0 指令序一致，dict key retain/堆值口径复用）；+11 canonical 例。
- **l5c 拼接重名去重**：6 组「无害覆盖」死绑定（EXC_TYPE_NAMES/head_args/grp/maybe_grp/u_utf8/unsup）确定性删除（仅多文件拼合段，删后 AST 自校验，fail-closed），L5 dup_tops 6→[]；另修 R40 `l5_canonical_baseline` 死代码（available 未赋值导致 L5 闸门从未生效）。

**canonical 318→334/334**（+16：import_time×2、下标 AugAssign×8、@dataclass/隐式字段×5 等）。

## 2. stage2 fixed-point：首次自应用成功，第二代冒烟 SIGSEGV

`tools/bootstrap_fixedpoint2.sh --amalgam <L5>` 实测：
- [1/8] amalgam 27185 行；[2/8] stage1 = stage0 编 L5（8.48MB, 5.9s, deterministic）；[3/8] stage1 冒烟 OK；
- [3.5/8] 路径契约：same-path emit equal=1；同内容异路径仅 7 行路径差异（path_only=1、non_path=0）；
- [4/8] **stage1 self-apply：rc=0 accepted、asm 41.6MB、deterministic=1**；
- [5/8] stage2 = as+cc(P1) 构建成功（10.73MB）但 **SIGSEGV**（no-arg rc=2 + smoke segfault）→ 冒烟门 fail-closed。
- 结论：自编译链路已通到「第二代可执行」，崩溃根因（canonical 错误发射/ABI/栈/重定位）留 R42 调试；P1==P2 仍待验证。

## 3. stage2 路径契约（方案 b 采纳）

- 审计：路径进产物仅 **3 处字面量 + 2 个派生 FNV hash**（`.Lstr`/`.Ldbfile`/`.file` + 2 `.quad`）；同路径双发逐字节相同；同内容异路径 5–7 个位置差（等长 5、不等长 7）。
- **方案 a（产物内归一化路径）判负**：`__file__` 是用户可见语义（tests/modules/stat_xmod、traceback、modcache_path 断言）、相对路径引入 cwd 依赖、basename 多模块撞值、R32 路径进缓存键是 P0 修复。
- **方案 b 采纳**：两代编译同一绝对源路径，写进 harness（[3.5/8] 探针 + [4/8][6/8] amalgam sha guard + [7/8] 内嵌路径硬检查 + locate_diff 字符串池归一化 + selftest 7/7）。
- 附带发现（**R42 已修**）：`src/cimport/native_sigs_parse.cpp:35-36` 曾有 cwd 相对 `stdlib` 回退（R38b 回归），从 /tmp 编译 import time 找不到签名。R42 改为 `pyadamas::stdlib_dir()`（不是 `build_config::stdlib_dir()`：后者跳过 `PYADAMAS_STDLIB` 与发布布局回退，见 [96-r42-stdlibpath.md](96-r42-stdlibpath.md)）。

## 4. 下一步（R42）

1. **stage2 调试（进行中）**：定位 stage2 segfault（gdb/差异对比：canonical 错误代码 / ABI / 栈 guard / 重定位溢出）→ 修复 → 跑通 [5/8]~[7/8] → **P1==P2 逐字节 = stage2 fixed-point，路线图终点**。
2. 修 `native_sigs_parse.cpp` cwd 依赖（T1 difftest+full）。
3. queue_sim 布局控制；typecheck.py 拆段；12 基准 C++ 逼近。
