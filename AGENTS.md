# AGENTS.md —— 给在这个仓库里干活的人和代理

> 目标：**用最少的命令拿到可信结论**。这个仓库的构建/测试都不便宜（完整 `--merge` 约 2 分钟起，`--release` 更久），
> 所以「什么时候跑什么」比「跑得多」重要。以下规则对所有代理（含子代理）生效。
>
> 现行命令与分级以 [docs/testing.md](docs/testing.md)、[bootstrap/README.md](bootstrap/README.md) 和 `python3 bootstrap/gate.py --help` 为准；
> 旧的 T0–T5/`merge_classify` 规则已退役，历史说明在 [docs/archive/testing-cpp.md](docs/archive/testing-cpp.md)。

## 0. 优先级（明确约定）

**包管理（package management，含 P0-b 版本号参与 mangling/接口坐标、`check --imports` 包映射、
本地名与包名冲突、provider 的 `modules` 声明）与 pya-lsp 一律放到最后做。**
在它们之前只做：编译器本身的正确性（静默错值 / 误报必修）→ 语义缺口 → 性能。

理由：这两块的接口面最宽、最容易随语言语义变化而返工；先把语义/正确性钉死，再动包与工具链。

## 1. 先看这几条（最容易踩的）

1. **非必要不跑全量 ASan。** 现行 gate 不含 ASan；只在改动 `runtime/` 的内存路径或修 UAF/越界时按 §3 跑。
2. **现行 gate 已包含 O0/O2 双档语料比较**（`--light`/`--release`/`--win64` 全量，`--merge` 为 `REQUIRED+EXTRA` 核心集，`--micro`/`--smoke`/`--case` 子集）。`tools/difftest.sh` 是旧工具，不在当前 gate/CI 调用链；不要用它替代 `--merge`。
3. **优先用现有脚本**，不要手搓 `find | xargs` 循环；见 §5 的现行入口。
4. **每次合并只跑一次闸门**：合并前 `bash tools/checkall.sh --merge`，发布用 `bash tools/checkall.sh --release`；不要手动把多个档位拼起来全跑，也不要每改一行跑一遍。
5. **快速反馈用单例或小集**：`bash tools/checkall.sh --dev`（只构建）、`--micro`（双档小集）、`--case <文件名>`（点名 `tests/compiler` 用例）。**`--merge` 不能和 `--dev/--micro/--smoke/--quick/--light/--fixedpoint/--case` 组合**（会报参数错误，不再静默降级）。

## 2. 构建与闸门

现行实现是 `bootstrap/gate.py`，`tools/checkall.sh` 只是转发。默认构建目录 `build/native`（`PYADAMAS_BUILD_DIR` 可切换），默认档是 `smoke`。

```bash
bash bootstrap/bootstrap.sh          # 首次/种子变化：从锁定种子构建 build/native/pyadamas
cmake --build build/native          # 改编译器/运行期后的增量重建

bash tools/checkall.sh --dev        # 只构建本机编译器和运行库
bash tools/checkall.sh --micro      # 双档小集
bash tools/checkall.sh --case 01_basics.py
bash tools/checkall.sh              # 默认 smoke：CTest、布局、工具和双档冒烟
bash tools/checkall.sh --plan       # 只看计划，不跑
bash tools/checkall.sh --merge      # 合并前验收：一次冷自编 + 核心双档语料和完整规范对照
bash tools/checkall.sh --release    # 发布：两条独立三代冷固定点
bash tools/checkall.sh --win64      # 仅原生 Windows 宿主：本机 Win64 独立验收（默认 build/win）
ctest --test-dir build/native --no-tests=error --output-on-failure
```

| 参数 | 额外自编 | 用途 |
| --- | ---: | --- |
| `--dev` | 0 | 只构建 |
| 无参数 / `--smoke` | 0 | 本机 CTest、布局、工具和双档冒烟（默认） |
| `--micro` / `--case 名称.py` | 0 | 双档小集或点名用例，`--case` 可重复 |
| `--quick` | 0 | 本机核心回归 |
| `--light` | 0 | 完整双档语料和规范对照，不冷自编、不跑固定点 |
| `--merge` | 1 | 从当前源码冷编 19 单元并验证新编译器，候选另跑 `REQUIRED+EXTRA` 核心双档语料和完整规范对照 |
| `--release` / `--full` | 3 + 3 | 单体及生产分区各自三代、无缓存固定点和完整行为等价 |
| `--win64` | Win64 三代固定点 lane | 仅原生 Windows 宿主：布局、`test_win_corpus`、CTest 7 项、`win_smoke`、Win64 O0/O2 全量语料与原生三代固定点，默认 `build/win`，报告 `gate-win64.json` |

- **组合规则**：`--merge` 只能单独用，或与 `--full`（等价发布档）及 `--jobs/--base/--plan/--no-build/--linker/--link-plan/--resident` 等修饰选项同用；`--merge --full --both` 等价于 `--release`。`--win64` 只能单独用（可配 `--jobs/--no-build/--plan`），不能与 `--merge/--case/--linker/--link-plan/--resident` 或固定点开关组合。`--fixedpoint` 用于排查单体固定点，`--fixedpoint --units` 排查生产分区；`--units/--both/--integrated-as` 不能拿来加速单次合并。
- `--base REV` 只校验基线提交存在，不裁剪语料。`--plan` 列出计划但不构建；`--no-build` 在目标已就绪时跳过构建（`--dev` 除外）。
- **不要共用报告目录**：并发验收要给每个进程不同的 `PYADAMAS_BUILD_DIR`（当前 gate 无目录锁）。
- **报告语义**：合并档的 `selfbuild.json` 是单次自编（`selfbuilt`），不是固定点证明；`gate-merge.json` 与 `gate-full.json` 分开；`--win64` 写 `gate-win64.json`（并写 `bootstrap/win64-fixedpoint.json` 与 `win-corpus-0/2.json`），不冒充 `gate-merge.json`。判断只看本次命令退出码和对应档次报告，不要把旧报告当当前结果。
- `--win64` 的语料全集与 Linux `select_cases(full=True)` 一致（当前 896 例，随 `tests/run` 增减动态计算），但 `posix-only`、未开启对应 `--with-*` 的 OpenBLAS/curl 用例、无权限时的 `requires-symlink` 用例显式记 `skipped`（原因白名单受报告校验约束），且不含 SysV `.s` 黄金对照与 SysV 专属后端单测。**日常 Win64 语义迭代可在 Windows 本机跑 `--win64`；跨平台合并结论仍以 Linux `--merge` 或 CI 为准**。
- 当前 gate 不含 ASan、`--perf` 或 netbench；`--win64` 是独立原生 Windows 档。Windows 其它流程见 `bootstrap/README.md` / CI（`tools/win_smoke.py`、`bootstrap/verify_win64.py`）。
- CTest 在 Linux 上当前 9 项、原生 Windows 上 7 项（`pyadamas_vector_paths` 与 `pyadamas_application_paths` 因断言 SysV 汇编标签仍仅 Linux 挂载；以 `ctest --test-dir <build> -N` 为准）；旧文档里的 12/13 项与 `build/lead` 路径已过期。

## 3. ASan：什么时候必须跑

现行 gate 没有 ASan 选项；ASan 只给**生成代码**插桩，不插桩编译器本身。只在下列情况跑：

| 场景 | 跑什么 |
|---|---|
| 改 `runtime/` 的内存布局、RC/GC、分配器、索引（`rt_core.c` `rt_*.c`） | 给生成代码开 ASan：单用例 `build/native/pyadamas build --asan -O1 -o /tmp/t 用例.py`；整套用旧套件 `PYADAMAS_TEST_ASAN=1 bash tests/run_tests.sh build/native build/native/pyadamas`（旧 harness，不在当前 gate/CI；会按需补建 `rt_asan.o`） |
| 新增/删除堆对象种类、改 RC kind、改 GC 根 | 同上 |
| 修 UAF/越界类 bug | 先用 ASan 复现（`--asan`），修完再跑 |
| 只改类型检查/降级/后端/优化（不碰 runtime） | **不跑全量 ASan**，最多对目标用例 `--asan` 跑一次 |
| 只改文档/基准脚本/测试脚本 | 不跑 |

单用例：
```bash
build/native/pyadamas build --asan -O1 -o /tmp/t 用例.py
ASAN_OPTIONS=detect_leaks=0 /tmp/t
```

## 4. O0/O2 与差分

- 现行 gate 的 `--smoke`/`--micro`/`--case` 对子集、`--light`/`--release` 对完整 `tests/compiler` 语料、`--merge` 对 `REQUIRED+EXTRA` 核心集跑 **O0 与 O2 双档**并比较行为/规范结果。这是验证优化遍静默错误的主入口。
- `tools/difftest.sh` 与 `tests/run_tests.sh` 保留作手动对照/旧套件，不在 gate 或 CI 调用链；不要用它们的结果替代对应档次的 gate 报告。
- **改了 `src/` 下编译器源码（尤其 lower/opt/backend/typecheck）必须跑 `--merge`**；开发中可先用 `--case`/`--micro` 缩小范围，但合并结论以 `--merge` 为准。只改文档/脚本不需要跑编译器语义闸门，可用 `--dev` 或直接不构建。

## 5. 优先用 `tools/` 里的脚本

| 脚本/文档 | 用途 | 典型命令 |
|---|---|---|
| `tools/checkall.sh` | 原生闸门入口（转发 `bootstrap/gate.py`） | `bash tools/checkall.sh --merge` |
| `bootstrap/README.md` | 种子、离线构建、缓存/并行、Windows 流程 | — |
| `tools/dev.py` / `tools/impact.py` | 改动面聚焦、调用者与测试建议 | 当前用法见 `tools/README.md` 顶部 |
| `tools/selfhost_manifest.py` | 拼合清单与逻辑组（唯一顺序来源） | `python3 tools/selfhost_manifest.py --list` |
| `tests/check_size.sh` | 分片覆盖、1200 行限与拆分契约（自动跳过 Windows 返回 49 的 `python3` 商店 stub） | `bash tests/check_size.sh` |
| `tools/win_corpus.py` | 原生 Windows Win64 全量语料验收（显式记录 skipped 原因） | `python tools/win_corpus.py --opt 0` |
| `tools/modernize_compiler.py` | 编译器写法的自动改写（默认预览） | 见 `src/README.md` |
| `tools/check_docs_links.py` | 文档相对链接检查（手动） | `python3 tools/check_docs_links.py` |

- `tools/README.md` 顶部是现行工具入口，后半是历史记录；旧命令里的 `build/lead`、`selfhost/`、`tests/selfhost/` 已不代表当前树，运行前先确认路径。
- `src/` 是自举源码分片（清单拼合、单文件 ≤1200 行），不是独立模块；拼合顺序只来自 `selfhost_manifest.py`。`R43-SPLIT-HEADER`/`R39-SPLIT-HEADER` 是拆分校验精确匹配的契约标记，`bootstrap/build.py` 的 `R89` 是种子锁键，**不要当历史注释清理**；新增注释引用当前文件/设计文档，不新增 `# R<数字>：` 轮次头。
- **别自己写**批处理循环或按文件名拼合；优先用清单/脚本，口径统一才能避免数字漂移。

## 6. 测试用例写法

- **新用例不编号**（不要 `570_xxx.py`），直接用有意义的文件名；gate 双档行为语料主集在 `tests/run/*.py`（当前 886 个，含历史编号与不编号长尾用例）加 10 个固定命名专项（`bench/compare/nqueens.py` 与 `tests/compiler/standalone_cases/` 中 9 个），即 `select_cases(full=True)` 的 896 例；`tests/compiler/` 下的 `asm_cases`/`e2e_cases`/`io_cases` 等由 `bootstrap/check_cases.py`（`oracle` lane）与 CTest 按各自契约验收。
- **不要用 `f<数字>` 前缀**（旧反例组脚本会把它当反例组处理）；
- **不要打印墙钟时间**（双档比较会判不一致）；
- 输出要与 CPython 逐字节可比；不确定顺序时先排序再打印。

## 7. 提交与文档纪律

- **CHANGELOG 只由 lead 写**；代理不写、不改版本号；
- **代理不 push**；合并与推送由 lead 做；
- **不要动** `build/release/`（0.271 的对照构建）、`pya-lsp/`（独立仓库）；
- git add 尽量**限定路径**（`git commit -- <files>`），避免把别人在途的改动扫进来；
- **文档里的数字必须实跑**，并写清口径（文件集、`--imports` 与否、机器）；判负也要记录理由与前置条件。

## 8. 目录速查

| 路径 | 内容 |
|---|---|
| `src/frontend/` | 词法/语法/脱糖 |
| `src/typecheck/` | 类型检查（窄化、接口表、类布局） |
| `src/ir/` | IR 数据模型与优化元数据 |
| `src/lower/` | IR 生成（含多继承 thunk、导入接线、生成器/异步） |
| `src/opt/` | 优化遍与调度（`opt/registry.py`、`opt/pipe.py`） |
| `src/backend/` | x86-64 汇编生成、寄存器分配与 ABI 适配 |
| `src/driver/` | CLI、缓存、链接与编译上下文 |
| `src/shared/` | 跨阶段共享规则 |
| `runtime/` | C11 运行期（RC/GC、容器、异常、系统与并发支持） |
| `stdlib/` | `.py` 标准库 + `sigs/*.pysig` 声明式签名 |
| `bootstrap/` | 种子引导、构建与原生闸门（`gate.py`） |
| `tests/compiler/` | 当前 gate 双档行为/规范语料 |
| `tests/run/` `tests/strict/` | 正例 / 反例（旧套件语料，仍保留） |
| `tools/` | 开发基础设施（见 §5） |
| `docs/` | 设计文档；**索引在 `docs/index.md`**，接手先读它 |
