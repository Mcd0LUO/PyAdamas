# PyAdamas 测试与全闸门指南

日常构建、行为验证和发布自举是独立操作。命令中的「自编」指生成候选之后，再由它编译编译器本身；不含从种子构建候选，也不含编译测试程序。

入口是 `bash tools/checkall.sh`（转发到 `bootstrap/gate.py`）；具体选项以 `python3 bootstrap/gate.py --help` 和 `--plan` 为准。

## 当前命令表

| `bash tools/checkall.sh` 参数 | 额外自编 | 用途 |
| --- | ---: | --- |
| `--dev` | 0 | 只构建本机编译器和运行库，不报告测试通过 |
| 无参数或 `--smoke` | 0 | 本机 CTest、布局、工具和双档冒烟；这是默认档 |
| `--micro` / `--case 名称.py` | 0 | 双档小集或点名用例，支持重复 `--case` |
| `--quick` | 0 | 本机核心回归 |
| `--light` | 0 | 完整双档语料和规范对照，不跑固定点、不冷自编 |
| `--merge` | 1 | 从当前源码无缓存冷编 19 单元并验证新编译器，候选另跑完整双档语料和规范对照 |
| `--release` / `--full` | 3 + 3 | 另需单体及生产分区各自三代、无缓存、逐字节固定点和完整行为等价 |

- **`--merge` 不能再和别的档位组合**：`--merge --dev/--micro/--smoke/--quick/--light/--fixedpoint/--case` 会直接报参数错误，不会静默退化成子集。`--merge --full`（以及 `--merge --full --both`）仍等价于发布档。
- `--fixedpoint` 单独排查单体固定点，`--fixedpoint --units` 排查生产分区，`--fixedpoint --both` 同时排查。`--units`、`--both`、`--integrated-as` 是显式固定点选项，不能拿来加速单次合并；不支持单链发布。
- `--plan` 只列出计划。`--jobs N` 指定并发预算（默认取 `BUILD_JOBS` 或可用 CPU；`--plan` 会打印实际分配，merge/light/full 在大机器上可能按共享预算降槽）。`--base REV` 只校验基线存在，不裁剪语料。`--no-build` 在目标已就绪时跳过构建（`--dev` 除外）。
- 默认构建目录为 `build/native`，可用 `PYADAMAS_BUILD_DIR` 切换独立构建目录。**不要让并发验收共用同一报告目录**（当前 gate 没有目录锁）。

```bash
bash tools/checkall.sh --dev              # 只构建
bash tools/checkall.sh --micro            # 双档小集
bash tools/checkall.sh --case 01_basics.py
bash tools/checkall.sh --plan             # 只看计划/是否自编
bash tools/checkall.sh --merge            # 合并前验收：一次冷自编 + 完整双档语料与规范对照
bash tools/checkall.sh --release          # 发布：两条独立三代冷固定点
bash tools/checkall.sh --merge --full --both   # 与 --release 等价

ctest --test-dir build/native --no-tests=error --output-on-failure   # Linux：9 项
ctest --test-dir build/win --no-tests=error --output-on-failure      # 原生 Windows：5 项
bash tests/check_size.sh
```

CTest 项数随平台不同：Linux 注册 9 项（4 个运行期测试 + 编译器冒烟 + 4 个 Python 驱动测试），原生 Windows 注册 5 项（4 个运行期测试 + 编译器冒烟），均以 `ctest --test-dir <build> -N` 为准。

## 结果与报告

- 合并档 `selfbuild.json` 记录一次新鲜自编的 19 个单元、候选及运行库身份和执行结果，结论是 `selfbuilt`，不是 `verified`。
- `gate-merge.json` 与 `gate-full.json` 分开保存；判断结果以本次命令退出码和对应档次报告为准，不要把目录里的旧固定点报告当作当前结果。
- `--plan` 不构建、不跑检查；用于确认将要执行的 lane 与是否需要自编。
- 当前分级实测与口径见 [R98 分级和计时](arch/202-r98-native-gates.md)。

## 构建与本地快速反馈

首次构建、种子和 Windows 流程见 [bootstrap/README.md](../bootstrap/README.md)。日常增量重建用 `cmake --build build/native` 或 `bash tools/checkall.sh --dev`。开发工作流、调试命令和源码组织见 [development.md](development.md)；单个 compiler 用例可按名称传给 `--case`，当前只匹配 `tests/compiler` 语料中的 basename。

Windows 原生构建、CTest、`tools/win_smoke.py` 与 `bootstrap/verify_win64.py` 由 GitHub Actions `selfhost.yml` 的 `windows` job 运行；Linux 上的 Win64 交叉构建与汇编/对象/PE 冒烟由 `cross-win64` job 运行。两者都不进入本机 `gate.py`/`checkall` 验收。本地交叉检查需要时先 `cmake --build build/native --target pyadamas_rt_win64`，再用 `PYADAMAS_BIN=build/native/pyadamas PYADAMAS_WIN64_RT=build/native/rt_win64_full.a bash tools/check_win64_target.sh` 手动检查（完整用法与已知边界见 [targets.md](targets.md)）。

旧套件脚本 `tests/run_tests.sh` 和差分脚本 `tools/difftest.sh` 仍保留在仓库中用于手动对照，但不在当前原生闸门/CI 调用链；当前双档语料由 `tools/selfhost_standalone.py` 在 gate 内驱动。

## 历史记录

C++ 编译器时期的全闸门说明（旧选项、并行度、路径和测试数）已移到 [archive/testing-cpp.md](archive/testing-cpp.md)，不要按其中的旧命令操作。
