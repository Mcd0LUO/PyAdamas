# 开发

当前编译器源码是 `src/` 下的 PyAdamas 分片，由固定种子构建；`CMakeLists.txt` 只启用 C 语言构建本机编译器与运行库。C++ 编译器时期的开发说明已归档到 [archive/development-cpp.md](archive/development-cpp.md)，其中的 C++ 文件、工具和命令不再适用于当前主线。

## 环境

| 依赖 | 版本/说明 | 用途 |
|---|---|---|
| Python | 3.14+（gate/单测依赖 PEP 649 延迟注解；纯构建脚本 3.10+ 可运行） | 拼合源码、构建脚本、闸门与工具 |
| CMake + Ninja | CMake 3.28+ | 配置并构建本机编译器与 C 运行库 |
| C11 编译器 + binutils | gcc / clang / MinGW-w64 | 编译运行库、汇编与链接生成程序 |
| Linux CI 附加库 | libcurl、libopenblas、zlib 及开发头文件 | 运行期与标准库相关组件 |

编译器本身不再需要 C++ 编译器。Windows 依赖与步骤见 [bootstrap/README.md](../bootstrap/README.md)。

## 构建

首次获取源码或种子变化后：

```bash
bash bootstrap/bootstrap.sh
./build/native/pyadamas --version
cmake --build build/native
```

- `bootstrap/bootstrap.sh` 解压并校验收到的种子、配置 `build/native`、构建本机编译器。之后改 `src/` 或 `runtime/` 用 `cmake --build build/native` 增量重建；只改编译器源码时不要按文件名手工拼合，拼合顺序来自 [selfhost_manifest.py](../tools/selfhost_manifest.py)。
- 默认构建目录是 `build/native`；`PYADAMAS_BUILD_DIR` 可切换独立构建目录。`tools/checkall.sh` 会在自己的构建目录里配置 Release；若同时使用 CMake preset（`dev` 指向 `build/native`，`release` 指向 `build/native-release`），注意不要和正在跑的 gate 共用目录。
- 种子、缓存、分区自编、并行度和 Windows 引导见 [bootstrap/README.md](../bootstrap/README.md)。领域细节见 [docs/index.md](index.md)。

## 测试与快速验证

当前验收入口与分级见 [testing.md](testing.md)。最常用：

```bash
bash tools/checkall.sh --dev                 # 只构建
bash tools/checkall.sh --micro               # 双档小集
bash tools/checkall.sh --case 01_basics.py   # 点名 tests/run 或 10 个固定命名专项（按 basename）
bash tools/checkall.sh --merge               # 合并前：一次冷自编 + 完整双档语料和规范对照
bash tools/checkall.sh --release             # 发布：两条独立三代冷固定点
ctest --test-dir build/native --no-tests=error --output-on-failure
bash tests/check_size.sh
python3 tools/check_docs_links.py            # 文档相对链接检查（手动；尚未接入 gate）
```

- CTest 在 Linux 上当前 9 项（以 `ctest --test-dir build/native -N` 为准），在原生 Windows 上为 7 项（4 个运行期测试 + 编译器冒烟 + `pyadamas_value_and_handoff` + `pyadamas_register_liveness`）；Linux 侧覆盖运行期元数据、NaN-boxing、列表后缀、pending-free、编译器冒烟、handoff、寄存器活跃区间、向量与真实应用路径。
- 行为语料主集在 `tests/run/*.py`（当前 926 个）加 10 个固定命名专项，由 gate 的 O0/O2 双档执行；`tests/compiler/` 的 `asm_cases`、`e2e_cases`、`e2e_neg_cases`、`io_cases`、`io_neg_cases` 等由 `bootstrap/check_cases.py`（`oracle` lane）做 R89 规范对照和 CPython 行为对拍，`standalone_cases` 中 9 个用例并入 gate 双档全集。
- 旧套件脚本 `tests/run_tests.sh`（`tests/run`、`tests/fail`、`tests/strict` 等）与 `tools/difftest.sh` 仍保留，但不在当前 gate/CI 调用链中；它们不是合并验收的替代品。
- **ASan**：现行 gate 不含 ASan。改 `runtime/` 的 RC/GC/分配器/内存布局，或排查 UAF/越界时，给生成代码开 ASan：单用例用 `build/native/pyadamas build --asan -O2 -o /tmp/t 用例.py`（selfhost 前端支持 `-O0`/`-O2`/`-O3`，不支持 `-O1`），运行前设 `ASAN_OPTIONS=detect_leaks=0`；整套可用旧套件 `PYADAMAS_TEST_ASAN=1 bash tests/run_tests.sh build/native build/native/pyadamas`（会按需补建 `rt_asan.o`）。只改文档/脚本/类型检查时不必全量跑 ASan。

## 调试

编译器已精简为以下 CLI（`./build/native/pyadamas --help`）：

| 想看什么 | 命令 |
|---|---|
| 可编译性/诊断 | `build/native/pyadamas check x.py` |
| 编译并运行 | `build/native/pyadamas run -O0 x.py`（或 `-O2`） |
| 生成汇编 | `build/native/pyadamas asm -O0 -o x.s x.py` |
| 只编译成可执行文件 | `build/native/pyadamas build -O2 -o x x.py` |
| 依赖图 | `build/native/pyadamas deps --json x.py` |
| 调试生成程序 | `pyadamas build x.py -o x && gdb ./x` |
| 生成程序 ASan | `build/native/pyadamas build --asan -O2 -o /tmp/prog x.py` |
| 环境变量（运行时对象、汇编器/链接器、并行度等） | `build/native/pyadamas --help` 的 environment 段 |

旧的 `tokens` / `ast` / `types` / `ir` 诊断命令不在当前 CLI 中；需要中间结果时看 `asm` 输出中的 IR 注释或现有测试/harness，不要按旧文档执行。

## 代码风格

跟着周围的代码写；没有单独格式化工具。详细约定见 [src/README.md](../src/README.md)，这里列硬规矩：

- **注释解释为什么**，不重复说明“是什么”，优先引用当前文件或设计文档，不重复记录提交历史。
- **不要新增 `# R<数字>：` 轮次头**；需要说明由来时链接到 `docs/arch/` 的对应设计记录。历史 R 注释只在触达相关代码时整理，不要批量重写。
- **`R43-SPLIT-HEADER` / `R39-SPLIT-HEADER` 是工具契约**（`tools/selfhost_manifest.py`、`tools/selfhost_split_check.py` 精确匹配），`bootstrap/build.py` 中的 `R89` 是种子选择键；它们不是普通注释，不能当历史注释删除或改写。
- **死代码立刻删**；错误消息保持统一格式，拒绝的能力给出下一步提示；新谓词优先返回 `bool`，不要把索引、三态、所有权或 ABI 标记布尔化。
- `src/` 的新分片必须能由仓库种子和新编译器同时编译；按职责命名，新分片不要用 `_a`/`2` 这类无语义后缀。
- 自动改写工具 [modernize_compiler.py](../tools/modernize_compiler.py) 默认只预览，写入前审阅 diff；规则与限制见 `src/README.md`。

### 规模检查

`bash tests/check_size.sh` 当前只做三件事：`src/**/*.py` 清单覆盖完整、每个分片不超过 1200 行、以及拆分契约（R43 段头/顺序/剥头逐字节等价）校验。改源码或新增分片后先跑它；文档链接检查单独跑 `python3 tools/check_docs_links.py`。

## 扩展 checklist

无论是新语法、类型规则、IR 指令还是内置函数，按当前自举源码的流程：

1. **定位阶段与分片**：`python3 tools/selfhost_manifest.py --list` 看逻辑组，`python3 tools/selfhost_manifest.py --group <组>` 看真实文件。职责分区：`frontend/` 词法/语法/脱糖，`typecheck/` 类型检查，`lower/` 降级，`ir/` IR 模型，`opt/` 优化遍，`backend/` 汇编生成，`driver/` CLI/缓存/链接；共享规则在 `shared/`。
2. **修改或新增分片**：保持文件仍在 1200 行以内。新增分片要登记到 [tools/selfhost_manifest.py](../tools/selfhost_manifest.py) 的顺序清单；需要逻辑名到物理路径映射时同步 [tools/compiler_layout.py](../tools/compiler_layout.py)。不要按目录排序或文件名猜测拼合顺序。
3. **保持种子兼容**：`src/` 源码要能同时被仓库种子和当前新编译器编译；只使用当前语言子集支持的写法，避免依赖仅新编译器才有的能力。
4. **补测试**：行为用例放进 `tests/run/`（不编号，输出与 CPython 逐字节可比，进入 gate 双档全集）；`tests/compiler/` 对应语料组用于 R89 规范/对照契约；运行期 C 的行为/拒绝覆盖放到现有 CTest 或对应测试脚本；用 `bash tools/checkall.sh --case <文件名>` 做单例快速验证，再用 `bash tools/checkall.sh --merge` 完成合并验收。
5. **同步文档**：改语义/IR/运行期契约时更新对应 `docs/`，并跑 `bash tests/check_size.sh`、`python3 tools/check_docs_links.py`；不要手写未经实跑的数字。

## 历史

- C++ 时期开发说明：[archive/development-cpp.md](archive/development-cpp.md)
- C++ 时期架构说明：[archive/architecture-cpp.md](archive/architecture-cpp.md)
- C++ 时期测试与闸门说明：[archive/testing-cpp.md](archive/testing-cpp.md)
