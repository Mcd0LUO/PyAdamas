# 164 — R72 自举编译器用户 CLI（build/run/asm/check/deps/--help）

> 任务：给自举编译器（stage0 从 L5 编出的 seed）补用户可用 CLI，使其能作为 pyadamas 前端被调用；
> 验收 = tests/run 的 accepted 子集端到端 build+run 与 C++ stage0 逐字节一致（≥20 例）、rejected
> 非零退出 + 诊断、deps --json 可解析、canonical 572 不变、拆分/行限过、fixedpoint PASS。
> 基线：master `fdf5cf8d`；本树 `/src/luo-proj/.wt/r72-cli`（分支 `r72-cli`）。
> 相关：[162 切换计划](162-r71-selfhost-switch-plan.md)、[163 R71 结果](163-r71-results.md)、
> [tools/selfhost_seed.sh](../../tools/selfhost_seed.sh)、[tools/selfhost_cli_e2e.py](../../tools/selfhost_cli_e2e.py)。

## 0. 结论

1. **seed 现在有完整用户 CLI**：`build/run/asm/check/deps/--help/--version`，canonical -O0 发射
   `.s` 后经 as+cc 链接出可执行；`run` 执行并透传返回码；legacy `<src> <out> [--mode=...]` 与
   `batch` 原样保留（既有 harness/自举链零改动）。
2. **验收达标**：accepted 子集 24 例 build+run stdout 与 C++ stage0 逐字节一致（下限 20）；
   rejected 例 `check/build/run` 全部非零退出且有 stderr 诊断；`deps --json` 可被
   `python -c json.loads` 解析；canonical 572/572 与 fixedpoint（P1==P2、stage2==stage3）不回归；
   拆分契约/行限过。
3. **三条显式 fail-closed 边界（回退 C++ stage0 的信号，不静默）**：
   * `-O1/-O2/-O3` → rc=3（自举前端只实现 canonical -O0；-O2 管线未就绪）；
   * 纯 Python stdlib 模块 import（asm 出现 `pyadamas$<mod>$v$0$` 模块符号）→ **R72 时** rc=3
     （自举前端只发射单文件 .s；模块编译链在 C++ 驱动）。**R73 已补模块编译链**
     （见 [168](171-r73-selfhost-modules.md)）：build/run 递归编译模块 .s→.o 并链接；
     rc=3 现在只在「模块源码被自举前端拒绝 / 找不到源码」时出现（fail-closed 回退信号）；
   * 未知选项/参数 → rc=2（122 §4 B1 的静默忽略教训）。
4. **发现一处 canonical 语义面质量债（非本 CLI 引入）**：`tests/run/139_class_decorator.py`
   seed canonical 接受、但产物运行输出与 C++ stage0 不同（类装饰器未生效：打印 None 而不是
   Box、打印 class ? 而不是 class Box），且 seed asm 与 stage0 contract-env `asm -O0` 不是逐字节
   ——对应 R71 记录的两例类对象值模型「IR-diff 待收敛」（139/138）。CLI 只是把这个已存在的
   canonical 缺口暴露到用户面；归因/修复属 canonical 轨。

## 1. CLI 契约（`seed --help` 原文摘要）

```
usage: pyadamas <command> [options] <file.py>

  build [-O0] [-o out] [--asan] <src.py>   编译并链接成可执行文件（缺省输出 = src 去 .py）
  run   [-O0] [--asan] <src.py> [args...]  编译、链接并运行（程序参数原样透传；返回码透传）
  asm   [-O0] [-o out.s] <src.py>          输出 canonical -O0 汇编（缺省 stdout）
  check <src.py>                           可编译性检查：不支持的结构 -> 非零退出 + 诊断
  deps  [--json] [-o out] [<src.py>]       输出确定性 JSON（compiler.version/target 等）
  --help, -h / --version, -V

legacy（既有 harness/自举链）： <src.py> <out.s> [--stats] [--mode=native|canonical|auto] ...
                               batch <src.py> <out.s> [<src.py> <out.s> ...]
```

环境变量：`PYADAMAS_RT_O` / `PYADAMAS_RT_ASAN_O`（运行时对象；缺省找编译器同目录）、
`PYADAMAS_AS` / `PYADAMAS_CC`（缺省 as/cc）、`PYADAMAS_CC_FLAGS`（与 C++ 驱动同义）、
`PYADAMAS_VERSION`（deps 版本覆盖；缺省按 CHANGELOG.md 首条版本）、`TMPDIR`（临时目录父目录）。

## 2. 实现位置（拆分契约同步）

| 文件 | 改动 |
|---|---|
| `selfhost/pc_cli.py`（新段，684 行） | CLI 全部实现：参数解析/os.system 组装 as+cc/rt.o 定位/deps JSON/help；顺序插在 `pc_irfast.py` 之后、`pc_native.py` 之前（`class Native` 类体跨 pc_native→pa_compiler 两段，不能插中间）。 |
| `selfhost/pa_compiler.py` | `main` 顶部加 `cli_main(args)` 分派（>=0 已处理 / -1 让位 legacy）；原 usage 文本移入 `pc_cli.cli_usage`（行限保持 1200）。 |
| `tools/selfhost_manifest.py` | pc 组显式顺序加 `pc_cli.py`（禁止 glob）。 |
| `tools/selfhost_split_check.py` | pa_compiler 组 parts 加段 + POST_SPLIT_EDITS 登记新 rebuilt sha。 |
| `tools/selfhost_splice.py` | L5 full driver 的 `main` 前置 `@compiler.cli_main@` 分派；原 `check` 探针改名 `check_probe`（用户 `check` 归 CLI；l5base/check_diff 同步），MODE_META/l5 报告/前缀同步。 |
| `tools/selfhost_seed.sh` | seed 构建后把 rt.o（+存在时 rt_asan.o）复制到 seed 同目录；追加 `--help` 与 `deps --json` 冒烟。 |
| `tools/selfhost_cli_e2e.py`（新增，336 行） | CLI 端到端验收工具（accepted/rejected/deps/未知选项/-O2/模块 skip 分类 + JSON）。 |

## 3. 关键实现细节 / 踩坑（负结论）

1. **as/cc 调用走 `os.system`**（runtime `pa_os_system`）：返回裸 wait status，按 WIFEXITED/SIG
   解码（`w>>8`；信号 → `128+sig`）。汇编命令 = `as --64 -c -o <o> <s>`（有 `PYADAMAS_CC_FLAGS`
   时退回 `cc -c`）；链接 = `cc -o <out> -Wl,--eh-frame-hdr <flags> <o> <rt.o> -ldl -lm`，
   与 `src/driver/build_unit.cpp` / `build.cpp` 的 cc 回退路径同口径（direct-ld 是 stage0 的
   启动开销优化，自举前端先不做）。
2. **rt.o 定位**：`$PYADAMAS_RT_O` / `$BOOTSTRAP_RT_O` → 编译器同目录 → 上两级 / lib/pyadamas →
   cwd；`selfhost_seed.sh` 已把 rt.o 复制到 seed 同目录，发布布局照此带 rt.o 即可。
3. **Optional 收窄坑**：`v: str = os.getenv(...)` 这种把 `str | None` 标注成 str 的写法会让
   类型检查器把 `if v != None and v != ""` 的 `v != None` 折叠成恒真，于是 None 被当 str 比较/
   拼接 → 运行期 NULL→len 读，ASan 下 SIGSEGV（`cli_compiler_version` 实测踩到）。修法：
   `cli_env(name)` 用「`if v == None: return ""` 然后 return v」的早返回形态收窄（pa 子集只认
   这种收窄），全部 getenv 走它。
4. **`sys.executable` 不在自举 canonical lower 子集**（lower_native 的 MOD_SPECIAL 列了名但没有
   实现分支，seed 自编译 L5 会 `unsupported: sys.executable`）→ 用 `sys.argv[0]`（`sys.argv`
   有实现）；发布包要求「同目录带 rt.o」时 dirname(argv[0]) 即命中。
5. **L5 驱动与用户 `check` 的命名冲突**：原来 full driver 的 `check` 是 typecheck 探针（l5base/
   check_diff 用，输出 `check: ok` / `check: error line=N`），与用户 CLI `check <src>` 无法按
   参数区分 → 探针改名 `check_probe`，splice 工具内（MODE_META/l5base/check_diff/报告）同步；
   输出与判定口径不变。

## 4. 验收（本树实跑；口径：cwd=本树根，TMPDIR=build/r72-cli/tmp）

| 项 | 结果 |
|---|---|
| `selfhost_seed.sh --verify` | PASS：L5 83,202 行 / 3,239,585B（sha `4d5ba44e…`）；seed 21,677,752B（sha `534c2822…`）；P1==P2 5,564,440 行 / 117,633,636B；stage2==stage3 29,162,864B；脚本内 CLI 冒烟 `--help`/`deps --json` OK（version=0.952，rt.o 已复制同目录） |
| CLI e2e（accepted） | 24/24 例 build+run stdout 与 C++ stage0 逐字节一致（下限 20） |
| CLI e2e（rejected） | 3/3 例 check/build/run 非零 + 诊断 |
| CLI e2e（meta） | 6/6：--help/--version/deps --json/未知选项/-O2 fail-closed/--asan build+run |
| CLI e2e（模块 import） | 15 例被判为跳过：seed canonical 接受但 asm 含 `pyadamas$<mod>$v$0$` 模块符号 → CLI build/run 按设计 rc=3 fail-closed（回退信号；不是静默失败） |
| T4 回归（自举 harness） | `selfhost_e2e.sh` 36/0（负例 26/0）；`selfhost_io_e2e.sh` e2e 10/10、auto 10/10、canonical 10/10、负例 3/3 |
| CLI e2e（divergences） | 1 例 `139_class_decorator`（canonical 语义面质量债，见 §0.4） |
| canonical 572 | 572/572（IR+asm 逐字节，`tools/selfhost_asm_diff.sh --canonical`） |
| 拆分/行限 | `selfhost_split_check.py` OK；`tests/check_size.sh` 通过 |

## 5. 后续（按优先级）

1. **模块编译链**（最大 gating）：CLI build/run 目前只发单文件 .s；要支持 `import` 纯 Python
   stdlib 模块需要模块对象流水线（C++ 驱动 ModuleKind::Python 的同构实现：模块 .s 发射 +
   per-module 符号/mangle + 拓扑序汇编链接）。当前 fail-closed rc=3 + 回退 stage0。
2. **canonical 语义缺口**：139/138 类对象值模型的两例（R71 记录 IR-diff 待收敛）在 CLI 用户面
   表现为输出差异；需 canonical 轨归因后重跑本 e2e 工具（工具已单列 divergences）。
3. `-O2` 档：等 M2/M4/opt 管线的 CLI 入口就绪后接 `--opt-level`；当前 rc=3 显式拒绝。
4. 发布/回退接线（162 Phase 2）：`bin/pyadamas`（seed）+ `bin/pyadamas-stage0` + manifest；
   CLI 已就绪，剩余是构建/打包脚本与 nightly lane（另一轨）。

## 6. 复现命令

```bash
# seed 生成 + 固定点校验 + CLI 冒烟（含 rt.o 同目录）
bash tools/selfhost_seed.sh --verify --stage0 /path/to/build/lead/pyadamas \
    --out build/seed --work build/seed/work

# CLI 端到端验收（accepted/rejected/deps/meta；结果 JSON）
python3 tools/selfhost_cli_e2e.py --seed build/seed/seed \
    --stage0 /path/to/build/lead/pyadamas --json build/cli-e2e.json

# canonical 572（不回归）
bash tools/selfhost_asm_diff.sh /path/to/build/lead/pyadamas --canonical
```
