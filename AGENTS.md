# AGENTS.md —— 给在这个仓库里干活的人和代理

> 目标：**用最少的命令拿到可信结论**。构建/测试不便宜（完整 `--merge` 约 2 分钟起，`--release` 更久），「什么时候跑什么」比「跑得多」重要。
> 现行命令与分级以 [docs/testing.md](docs/testing.md)、[bootstrap/README.md](bootstrap/README.md) 和 `python3 bootstrap/gate.py --help` 为准；历史规则见 [docs/archive/](docs/archive/README.md)。
> 宿主 Python 需 **3.14+**（gate/bootstrap 单测依赖 PEP 649；WSL 的 `python3` 可能是 3.13，需显式 `python3.14`）。

## 0. 优先级

**包管理（mangling/接口坐标、`check --imports` 包映射、本地名与包名冲突、provider `modules`）与 pya-lsp 一律最后做。**
在它们之前只做：编译器正确性（静默错值/误报必修）→ 语义缺口 → 性能。理由：这两块接口面最宽、最易随语义返工。

## 1. 最易踩的几条

1. **非必要不跑全量 ASan**：gate 不含 ASan；只在改 `runtime/` 内存路径或修 UAF/越界时按 §3 跑。
2. **gate 自带 O0/O2 双档**：`--light`/`--release`/`--win64` 全量，`--merge` 为 `REQUIRED+EXTRA` 核心集（216 例），`--micro`/`--smoke`/`--case` 子集；`tools/difftest.sh` 是旧工具，不要用它替代 `--merge`。
3. **优先用现有脚本**（§5），不要手搓 `find | xargs` 或按文件名拼合。
4. **每次合并只跑一次闸门**：合并前 `bash tools/checkall.sh --merge`，发布用 `--release`；不要拼档位或每改一行全跑。
5. **快速反馈**：`--dev`（只构建）、`--micro`、`--case <文件名>`（点名 `tests/run` 或 10 个固定命名专项）。`--merge` 不能与 `--dev/--micro/--smoke/--quick/--light/--fixedpoint/--case` 组合（会报参数错误）。

## 2. 构建与闸门

`tools/checkall.sh` 转发到 `bootstrap/gate.py`；默认构建目录 `build/native`（`PYADAMAS_BUILD_DIR` 可切），默认档 `smoke`。

```bash
bash bootstrap/bootstrap.sh      # 首次/种子变化：从锁定种子构建 build/native/pyadamas
cmake --build build/native       # 改编译器/运行期后的增量重建
bash tools/checkall.sh --dev     # 只构建
bash tools/checkall.sh --micro   # 双档小集
bash tools/checkall.sh --case 01_basics.py
bash tools/checkall.sh --plan    # 只看计划
bash tools/checkall.sh --merge   # 合并前：冷自编 22 单元 + 核心双档语料 + 完整规范对照
bash tools/checkall.sh --release # 发布：两条独立三代冷固定点
bash tools/checkall.sh --win64   # 仅原生 Windows：独立 Win64 验收（默认 build/win）
```

- 档位组合、`--base/--no-build/--linker/--resident`、`--win64`（Linux CTest 9 项 / Win64 7 项、`win_smoke` 60 项、936 例全集、三代固定点）与报告语义见 [docs/testing.md](docs/testing.md)；`--win64` 写 `gate-win64.json`，不替代 Linux `--merge`。
- **不要共用报告目录**：并发验收用不同 `PYADAMAS_BUILD_DIR`（gate 无目录锁）；`--merge` 的 `selfbuild.json` 是单次自编（`selfbuilt`），不是固定点证明。
- **WSL 跑 `--merge`**：`/mnt/d`（9p）会因 I/O 慢让 `semantic_diff` 120s 预算耗尽；复制到 WSL ext4（如 `/tmp/pa-gate`）构建运行，并核对 `gate-merge.json` 的 `binary_sha256` 与当前二进制一致。
- gate 不含 ASan/`--perf`/netbench；Windows 其它流程见 `bootstrap/README.md` 与 CI。

## 3. ASan：什么时候必须跑

现行 gate 无 ASan；ASan 只给**生成代码**插桩，不插桩编译器本身。selfhost 前端只支持 `-O0`/`-O2`/`-O3`（`-O1` 报错）。

- 改 `runtime/` 内存布局、RC/GC、分配器、索引，新增/删除堆对象种类、改 RC kind/GC 根，或修 UAF/越界：给生成代码开 ASan。单用例 `build/native/pyadamas build --asan -O2 -o /tmp/t 用例.py`，`ASAN_OPTIONS=detect_leaks=0 /tmp/t`；整套用旧 harness `PYADAMAS_TEST_ASAN=1 bash tests/run_tests.sh build/native build/native/pyadamas`（不在 gate/CI，会按需补建 `rt_asan.o`）。
- 只改类型检查/降级/后端/优化：不跑全量 ASan，最多对目标用例 `--asan` 一次。
- 只改文档/基准/测试脚本：不跑。

## 4. O0/O2 与差分

- `--smoke`/`--micro`/`--case` 对子集、`--light`/`--release` 对完整 `tests/run`（另有 `tests/compiler` 规范对照）、`--merge` 对核心集跑 **O0/O2 双档**并比较行为/规范结果，是验证优化遍静默错误的主入口。
- `tools/difftest.sh`、`tests/run_tests.sh` 仅手动对照/旧套件，不在 gate/CI；不要用其结果替代 gate 报告。
- **改 `src/` 编译器源码必须跑 `--merge`**；开发中可先用 `--case`/`--micro` 缩小范围，结论以 `--merge` 为准。只改文档/脚本不用跑；只改 `src/`/`runtime/` 注释也会改变行号元数据与 `binary_sha256`，需增量重建并让报告匹配当前二进制。

## 5. 工具与源码纪律

| 入口 | 用途 |
|---|---|
| `tools/checkall.sh` / `bootstrap/gate.py` | 原生闸门 |
| `bootstrap/README.md` | 种子、离线构建、缓存/并行、Windows 流程 |
| `tools/dev.py` / `tools/impact.py` | 改动面聚焦、调用者与测试建议（用法见 `tools/README.md`） |
| `tools/selfhost_manifest.py` | 拼合清单与逻辑组（唯一顺序来源） |
| `tests/check_size.sh` | 分片覆盖、1200 行限与拆分契约 |
| `tools/table_suite.py` | 统一表驱动 runner（`tests/run` + `tests/fail` + P0） |
| `tools/win_corpus.py` | Win64 全量语料验收（显式记录 skipped 原因） |
| `tools/check_docs_links.py` | 文档相对链接检查（手动） |

- `src/` 是自举源码分片（≤1200 行），不是独立模块；拼合顺序只来自 `selfhost_manifest.py`。`R43-SPLIT-HEADER`/`R39-SPLIT-HEADER` 与 `bootstrap/build.py` 的 `R89` 是工具契约/种子锁键，不要清理；不新增 `# R<数字>：` 轮次头，注释引用当前文件/设计文档。
- 改 `src/` 分片后跑 `bash tests/check_size.sh`；`selfhost_split_check` MISMATCH 时按输出更新 `tools/selfhost_split_check.py` 的 `POST_SPLIT_EDITS` 指纹并写明原因（注释改动也会变指纹）。
- `tools/README.md` 顶部是现行入口，后半是历史记录；旧命令里的 `build/lead`、`selfhost/`、`tests/selfhost/` 不代表当前树。

## 6. 测试用例写法

- **新用例不编号**，直接用有意义的文件名；双档行为语料主集在 `tests/run/*.py`（当前 926 个）+ 10 个固定命名专项 = `select_cases(full=True)` 936 例；`tests/compiler/` 的 `asm_cases`/`e2e_cases`/`io_cases` 等由 `bootstrap/check_cases.py`（`oracle` lane）与 CTest 验收。
- 不要用 `f<数字>` 前缀；不要打印墙钟时间；输出与 CPython 逐字节可比，顺序不确定先排序。

## 7. 提交与文档纪律

- **CHANGELOG 只由 lead 写**；代理不写、不改版本号；轮转按 `docs/archive/README.md`，未发布条目不写成 `## [...]`（版本取首条 `## [`）。
- **代理不 push**；合并与推送由 lead 做；git add/commit 限定路径，避免扫入他人改动。
- 不要动 `build/release/`（若存在，0.271 对照）、`pya-lsp/`（若存在，独立仓库）。
- 文档数字必须实跑并写清口径；完成并被新版本覆盖的逐轮记录移入 `docs/archive/`，当前文档只留现行契约与当前实测基线；文档链接用 `tools/check_docs_links.py` 检查。

## 8. 目录速查

`src/{frontend,typecheck,ir,lower,opt,backend,driver,shared}/` 为编译器分片（拼合顺序见 manifest）；`runtime/` 为 C11 运行期；`stdlib/` 为 `.py` 标准库与 `sigs/*.pysig`；`bootstrap/` 为种子引导与闸门；`tests/run/` 为 gate 双档行为语料主集，`tests/compiler/` 为规范/对照语料（oracle lane），`tests/strict`/`fail`/`modules`/`unsupported` 为旧套件；`tools/` 为开发基础设施；`docs/` 索引在 `docs/index.md`（接手先读），历史归档在 `docs/archive/`（不再修改）。
