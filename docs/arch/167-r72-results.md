# 167 — R72 结果：自举切换通道落地（自举前端 + 等价性闸 + 自动回退）、M4 恢复 99.1%（2026-12-13）

> R72 用户要求：本轮做完要能切到自举版。结论：**切换通道已落地并全量验证通过**（一条命令 `--enable`/`--disable`）；**默认前端未翻**（M1 覆盖/P0/性能三面仍不满足，162 号 G2/G3 未达），但发布包可双前端（`make_release.sh --with-selfhost`），自举前端 + 自动回退已可用。

## 0. 总闸门（master R72 末）

| 项 | R71 末 | **R72 末** |
|---|---|---|
| **T5** | PASS（11:58） | **PASS（13:57；20 闸门全绿）** |
| **M4** | 48.6%（278/572） | **99.1%（567/572）恢复** |
| **M2** | 100% | **100%（572/572）** |
| **canonical** | 572/572 | **572/572**（674,953 行） |
| **corpus accepted / IR / asm** | 425 / 351 / 344 | **425 / 351 / 344**（不改语义） |
| suite / difftest / ASan（补丁树） | 837/0 / 766/0 / 837/0 | **837/0 / 766/0 / 837/0** |
| fixedpoint | PASS | **PASS** |

## 1. ⭐ 自举切换通道（本轮核心交付）

### 1.1 组件

| 组件 | 作用 |
|---|---|
| `tools/selfhost_switch.sh` | `--build`（stage0 -O2 从 L5 拼合源构建自举 seed + 装配 artifacts）/ `--verify`（canonical -O0 572 + M4 信息项 + e2e/io + tests/run 抽样；`--quick`/`--tests-run-target 0`）/ `--enable`/`--disable`/`--status` / `--install DIR`（发布布局：`bin/pyadamas`(wrapper)+`bin/pyadamas-selfhost`+`bin/pyadamas-stage0`+`bin/rt.o`+`stdlib/`+`manifest.json`）/ `--dry-run` |
| `tools/pyadamas_selfhost.sh` | 自举优先薄驱动 + **自动回退 C++ stage0** + **等价性闸**（自举 asm 必须与 stage0 同档 canonical 契约 env 逐字节一致才交付；`PYADAMAS_SELFHOST_UNGATED=1` 关闭）；`PYADAMAS_NO_FALLBACK=1`/`PYADAMAS_FORCE_STAGE0=1` 可控 |
| `tools/selfhost_switch_verify.py` | 验收 runner（写 `verify.json`） |
| `tools/selfhost_cli_e2e.py` | CLI 端到端验收（accepted build+run vs stage0、rejected fail-closed、meta） |
| `make_release.sh --with-selfhost` | 双前端发布包（默认行为不变） |
| 文档 | 164（switch）、165（fallback matrix）、166（CLI） |

### 1.2 最终树实跑（master 84becfae 后）

- `--build`：L5 83,273 行 → seed **21,691,416B / sha `a481273c…`**；装配 artifacts + manifest + sha256sums + 冒烟 OK；同路径重建 sha 稳定。
- `--verify`（全量 `--tests-run-target 0`）：**PASS**
  - canonical -O0：**572/572**（asm+IR 逐字节，3.6s）；M4 信息项 **567/572**
  - e2e/io：**46/46**（走自举 46 / 回退 0）
  - tests/run 全量 767（wrapper vs 纯 stage0 同档，stdout+rc）：**-O0 764/767 PASS（自举 261 / 回退 503，skip 3）**、**-O2 764/767 PASS（自举 167 / 回退 597，skip 3）**，输出不一致 **0**。
- `--enable` → `source build/selfhost-switch/env` → `pyadamas --version`/`run` 正常；`--status` 显示最近验收 PASS（572/46）；`--disable` 后 current/env 删除、干净回退 C++ stage0；`--install /tmp/...` 后换 cwd 可跑。
- 回退证据：无闸抽样 96 例中自举接受 39 例有 3 例静默错值（SIMD/file IO/type_tags，后者 SIGSEGV）→ **闸默认开是必要安全网**；开闸后 0 不一致。

## 2. M4 恢复：48.6% → 99.1%

- 根因（R71 §4 已定位）：补丁给 stage0 后端加 `Inst.debug_origin`（内联源 fi），`set_loc` 去重键变 `(line, origin)`，traceback 表引用 `.Lfnname<origin>`。
- 修法（复用 R66/R68 进程内元数据交接）：`IRInst.origin`（IR 文本不落，保 M2 100%）→ `opt_inline` 克隆按 C++ `clone_into` 赋 origin、rotate/unroll 克隆同步保留 → `opt_pipe/opt_fold` 末次发射按序登记 `DBG_ORIGIN_POOL` → asm 侧 `attach_dbg_origins` 同序贴回、`set_loc` 去重 `(line, origin)`、表项 `.Lfnname<origin>`；数量不匹配 fail-closed。15 文件 +117/−38。
- 效果：294 失配中 **289 例纯调试元数据** 全消 → 剩 5 例全部是 R70/R71 原有的 VECT 模板 B–F（与本轮补丁无关）。
- 注意（负结论）：自举 dataclass 字段默认值只收字面量（负数 `-1` 是 UnaryOp 不认）→ origin 必须是必需字段、9 个构造点显式传 -1，否则 fixedpoint 在 stage1 self-apply fail-closed。

## 3. 自举编译器用户 CLI（pc_cli.py）

- 新增 `pc_cli.py`（684 行）：`build/run/asm/check/deps/--help/--version`；build/run 支持 `-O0`（canonical）；`deps --json` 可 json.loads。
- fail-closed 回退信号（不静默）：`-O1/-O2/-O3` → **rc=3**；纯 Python stdlib 模块 import（自举只发单文件 .s，模块流水线未建）→ build/run **rc=3**；未知参数 rc=2。
- 端到端验收（`selfhost_cli_e2e.py`）：accepted **24/20** build+run 与 stage0 -O0 逐字节一致；rejected **3/3** 非零+诊断；skipped_module 15（设计）；meta 5/6（`--asan` 通过）；**唯一 FAIL 项是已知 `139_class_decorator` canonical 语义债**（类对象值模型 IR-diff 未收敛，非 CLI 问题）。

## 4. 回退覆盖矩阵（165 号文档，最终树复测）

- tests/run 767：stage0 接受 767；自举 canonical 接受 425（55.4%），**可运行 327（42.6%）**、拒绝 342（28 桶）、**接受但链接失败 98（97 例缺模块符号 + 1 例汇编错误）** → **需回退 440/767（57.4%）**。
- 回退演练（R71 基线树）：**64/64** 回退产物 stdout+rc 与纯 C++ 全等、二进制 sha 相同；失败 pa 尝试 median 20ms。
- **P0 盲区 17 例**（pa 接受但输出≠C++，回退不触发；2.2% 全集）：12 lowering_divergence + 4 contract_mask + 1 mixed（5 SIGSEGV）；`--opt-level=2` 口径 20 例。**这是 R73 正确性轨的第一优先输入。**

## 5. 能力边界与「能切」的准确含义

- **已能**：`selfhost_switch.sh --build/--verify/--enable/--install` 全链路实跑 PASS；发布包可双前端；回退一条命令；最终树 T5 全绿。
- **未翻默认**：默认前端仍是 C++ stage0（覆盖 44.6% 拒绝、17+ P0 正确性盲区、-O2 接管 167/767、性能 G3 未达）——162 号 G2/G3 硬门未过，翻默认会让用户程序大面积回退/错值。
- 下一步（R73）：P0 正确性清零（17→0）→ 模块编译链（接住 98 链接失败）→ M1 覆盖提升 → 再谈默认翻转；夜间加 seed lane（matrix/fallback/bugs ~40s + seed verify）。

## 6. T5（终局验证）

| 闸门 | 结果 |
|---|---|
| suite / difftest | 837/0；766/0 |
| selfhost-ast / check | 762/762、900/900 |
| selfhost-canonical / e2e / io | 572/572（674,953 行）、36/0、10/0 |
| fixedpoint | PASS |
| netbench / win64 / bench-12x4 / cache_key / pin | 全 PASS；avx512/vect/perf 因本机 perf 不可用 SKIP |
| 总墙钟 | **13:57**（5 lane 并行 + netbench 串行） |

## 7. 卫生治理

- R72 四轨（m4-align、switch、fallback-matrix、cli）全合并后删除分支/worktree；`git worktree list` 仅主树。
- 文档编号重排：164 switch、165 fallback、166 CLI；修复 split 白名单 sha（pc 组 96762a77→d68a08b7，因文档重编号改到 pc_cli.py 注释）。
- seed/artifacts 产物留在 `build/seed/`、`build/selfhost-switch/`（gitignore），不污染仓库。

