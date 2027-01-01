# 18 bootstrap 工具链与 CI（第二轮）

## 覆盖范围

- 审计基线：`5d4bc06f..HEAD=8aecaa18`，并检查当前磁盘工作树。当前未提交改动不涉及 `bootstrap/`、`CMakeLists.txt`、`.github/workflows/` 或 `bootstrap/README.md`。
- 本轮复查的主要文件：
  - `bootstrap/gate.py`、`build.py`、`parallel.py`、`objects.py`、`verify_win64.py`、`verify_units.py`、`semantic_diff.py`、`check_cases.py`、`runtime_signatures.py`、`profile_short.py`、`units.py`、`module_graph.py`、`interfaces.py`。
  - `CMakeLists.txt`、`bootstrap/README.md`。
  - `.github/workflows/selfhost.yml`、`.github/workflows/release.yml`。
  - 只读核对调用契约时查看了 `tools/selfhost_standalone.py`、`tools/win_corpus.py`、`tools/build_win64_rt.sh`、`docs/development/testing.md`、未跟踪的 `docs/development/win64-runtime-plan.md`。
- 区间内非排除的 bootstrap/构建文件改动规模：`CMakeLists.txt` 约 691 行增删、`bootstrap/README.md` 52 行、`bootstrap/gate.py` 3 行、`bootstrap/profile_short.py` 2 行、`bootstrap/runtime_signatures.py` 50 行。`.github/workflows/` 在该区间没有提交改动。
- 运行的只读脚本：
  - `docs/audit/round-2/scripts/18-bootstrap/verify_round1_18.py`
  - 用途：导入 `gate` 与 `semantic_diff` 的纯函数验证重复 `--case` 去重和 stderr 判定；扫描 Win64 运行时依赖；不执行 gate、build、CMake 或编译产物。
  - 结果：重复用例期望为 `['scalar_ops_strings.py', 'opt_semantics_uninit_local.py']`；相同 rc/stdout 但 stderr 不同仍返回 `ok`；扫描到 `rt_win64_full.a` 相关 11 处、`pyadamas_rt_win64` 相关 4 处、`rt_win_min` 相关 4 处。
- 另以只读文件元数据和 SHA-256 核对了本机残留 Win64 构建产物；未运行 `cmake`、`bootstrap/gate.py`、`bootstrap/build.py`、`verify_win64.py` 或任何写入 `build/` 的命令。

## 第一轮发现复核

| 编号 | 第一轮级别 | 标题 | 第二轮状态 | 现行证据（file:line） | 验证方式 | 备注 |
|---|---:|---|---|---|---|---|
| 1 | P1 | Win64 完整运行时退役后，干净构建、gate、CI、release 和 README 仍依赖 `rt_win64_full.a` / `pyadamas_rt_win64` | **仍存在** | `CMakeLists.txt:147-176` 仅构建 `rt_win_min.o` 并明确警告完整运行时不可用；`CMakeLists.txt:260-273` 仅在非 Win64 下把 `rt.o` 作为编译器链接依赖。`bootstrap/build.py:199-202` 固定 `PYADAMAS_WIN64_RT`，`bootstrap/build.py:300-302` 在非 objects 阶段强制要求 `rt_win64_full.a`。`bootstrap/parallel.py:148-154` 对当前 pinned seed 返回该归档，`bootstrap/parallel.py:164-173` 仍将其用于链接。`bootstrap/gate.py:795-804` 计算归档哈希并核对 `build.json`，`bootstrap/gate.py:928-930` 仍请求 `pyadamas_rt_win64`。`bootstrap/verify_win64.py:49-60` 仍以完整归档为固定点输入。`.github/workflows/selfhost.yml:189-202`、`.github/workflows/selfhost.yml:248-259`、`.github/workflows/release.yml:178-191` 仍执行对应构建和 `gate.py --win64`。`bootstrap/README.md:18-24` 虽说明退役，但 `bootstrap/README.md:492-494`、`bootstrap/README.md:529-533`、`bootstrap/README.md:548-553` 仍保留旧 target、旧固定点命令和不存在的 `tools/win64_corpus.py` 文件名（实际为 `tools/win_corpus.py`）。 | 静态调用链；只读脚本扫描；未运行构建 | 文档状态有部分变化：`docs/development/testing.md:61` 已明确“full `rt_win64_full.a` ... target is currently retired and must be restored before clean-host use”，未跟踪的 `docs/development/win64-runtime-plan.md` 给出恢复或正式降级方案。但代码、CI、release 与可执行验收命令没有完成统一，因此主缺陷仍为 P1。本机残留归档造成的增量构建证据风险另见“第二轮新发现”P2。 |
| 2 | P2 | 重复 `--case` 未在 gate 期望列表去重，而 runner 去重，可能误报 `incomplete corpus` | **已修复** | `bootstrap/gate.py:375-377` 现在仅在值不在 `names` 中时追加：`if value not in names: names.append(value)`。`tools/selfhost_standalone.py:383-391` 仍通过 `dict.fromkeys(names)` 保持首次出现顺序。`bootstrap/gate.py:500-506` 继续拒绝重复报告行并要求实际列表与期望列表完全一致。回归测试位于 `bootstrap/test_gate.py:543-557`，覆盖首次出现顺序、空列表、少选、乱序和重复行。 | 静态复核；CPython 只调用 `gate.expected_cases()` 的轻量脚本实测 | 脚本构造三个 `--case` 参数（首尾重复），输出去重后的两个文件名，未运行完整 gate。 |
| 3 | P2 | `semantic_diff.py` 只比较退出码和 stdout，stderr 差异不影响 `ok` | **仍存在** | `bootstrap/semantic_diff.py:49-64` 中 `classify()` 对运行结果仍只比较退出码与 `out == reference[1]`；`bootstrap/semantic_diff.py:67-71` 仅把 stderr 保存到报告；`bootstrap/semantic_diff.py:194-200` 仅在 signature 不是 `("ok", "ok")` 时记为失败。`bootstrap/verify_units.py:133-134`、`bootstrap/verify_units.py:167-170` 的程序执行比较也仍是退出码加 stdout。 | 静态复核；脚本构造相同 rc/stdout、不同 stderr 的结果，实测分类为 `ok` | 这仍是 semantic/unit 比较器的覆盖边界。主 corpus 的独立 runner 会合并 stderr，且存在 stderr 专项测试，因此不能定性为完整 gate 必然漏检；当前也未确认有现成 semantic case 仅靠 stderr 差异回归。 |

### 第一轮备注的第二轮复核

- **空扫描/最小样本数**：未发现新的可触发空洞。`bootstrap/check_cases.py:76-79` 对五类 fixture 有明确下限；`tools/win_corpus.py:320-369` 校验报告类型、选择数、重复文件、状态、skip reason、tag 和期望文件集合；`bootstrap/verify_units.py:147-153` 与 `bootstrap/verify_units.py:224-227` 对 e2e 样本和独立报告数量设限；`bootstrap/runtime_signatures.py:59-61` 在没有任何 `rt_*.c` 时直接报错。
- **seed/对象缓存**：对象缓存仍包含 seed、target、unit 身份、import、源码和对象记录哈希（`bootstrap/parallel.py:53-63`），seed 下载和解包均校验摘要（`bootstrap/build.py:61-93`、`bootstrap/build.py:166-193`）；`bootstrap/verify_units.py:184-186` 还会用 planner digest 发现过期编译器。但 Win64 外部运行时归档没有同等身份记录，形成本轮新增 P2。
- **Windows 路径与引号**：本轮改动未引入 `shell=True` 或字符串拼接命令；`build.py`、`parallel.py`、`verify_win64.py` 仍使用参数数组，CMake 自定义命令使用 `VERBATIM`。
- **gate 外层超时**：`bootstrap/gate.py:755`、`bootstrap/gate.py:837`、`bootstrap/gate.py:852` 的 gate 级 `subprocess.run()` 仍无外层 `timeout=`；主要子脚本内部已有超时，CI 另有 job 超时。未升级为新的正式缺陷，但若新增绕过内部超时的常驻 wrapper，仍可能挂死。
- **Windows 超时后的孙进程**：`bootstrap/semantic_diff.py:27-45` 仍只在 POSIX 使用进程组和 `killpg()`，Windows 走 `child.kill()`。当前未确认 semantic case 会派生常驻孙进程，因此维持低置信待验证线索。
- **`interfaces.py` 未直接进入 planner 指纹**：当前 unit 生成文本、import 元组和对象身份仍参与缓存 key，且 `CMakeLists.txt:195-210` 将 `interfaces.py`、`module_graph.py`、`units.py`、`parallel.py` 等列为构建依赖；未发现当前可触发的缓存失效缺口。

## 第二轮新发现

### [P2] Win64 旧运行时归档缺少来源/哈希绑定，增量或 `--no-build` gate 可能把非当前运行时产物当作当前证据

- **位置**：
  - `bootstrap/build.py:298-302`：只检查 `rt_win64_full.a` 是否存在，不检查其来源、输入摘要或与当前提交的对应关系。
  - `bootstrap/build.py:327-337`：`build.json` 记录 seed、`source_sha256`、`binary_sha256` 等字段，但没有 `rt_sha256` 或运行时输入清单。
  - `bootstrap/parallel.py:148-154`、`bootstrap/parallel.py:170-173`：Win64 链接直接使用 `rt_win64_full.a`，链接前校验的是 22 个 compiler object，而不是该归档。
  - `bootstrap/gate.py:795-804`：Win64 gate 计算当前 `pyadamas.exe` 和归档哈希，并要求 `build.json::binary_sha256` 与当前可执行文件一致；但没有把归档哈希与 `build.json`、运行时源文件摘要、seed 或 CMake 产物规则绑定。
  - `bootstrap/gate.py:843`、`bootstrap/gate.py:898-906`：各 corpus 报告和最终 `gate-win64.json` 只证明运行期间归档哈希未变、报告中的 `runtime_sha256` 与本次读取值一致；这是运行期自洽，不是“归档由当前提交生成”的来源证明。
  - `CMakeLists.txt:147-176` 只生成 `rt_win_min.o` 并明确完整归档退役；`CMakeLists.txt:260-273` 的编译器链接依赖在 Win64 下为空。恢复完整运行时产线前，CMake 不会根据 `runtime/*.c`、`runtime/selfhost/*` 或 bootstrap C bridge 的变化重建完整归档。
- **类别**：工具链 / 构建缓存与测试证据可信度（潜在假阴性）。
- **证据**：
  - 只读元数据显示本机 `build/win/rt_win64_full.a` 时间为 `2026-12-26 22:06:09`，大小 `3,452,888` 字节；`build/win/pyadamas.exe` 与 `build/win/bootstrap/build.json` 时间为 `2027-01-01 00:42`。退役提交 `d3853168` 的日期为 2026-12-30。
  - 当前归档 SHA-256 为 `f25191543317afa25715841b6c4b2d9ab2ea51f3c46ccc2869f7597e628df731`；当前编译器 SHA-256 为 `f39c753f985dc1cd6d1af26306908cef9baddd6d2257e7b2d5026007505c9be1`，与 `build.json` 的 `binary_sha256` 一致。
  - 旧 `build/win/gate-win64.json` 是 2026-12-26 的历史报告，其中 `rt_sha256=ecfe6961...`、`binary_sha256=adb58cfa...`，与当前文件均不同。该旧报告不能证明当前归档曾通过 gate，但也说明历史 gate 仅记录归档自身哈希。
  - `build.json` 当前字段包含 `source_sha256=a4f749a5...`、`seed_sha256=dd301655...`、`binary_sha256=f39c753f...`、`units=22`、`hits=14` 等，没有运行时归档哈希或运行时源输入摘要。
- **触发场景**：
  1. 开发者保留退役前的 `build/win/rt_win64_full.a`，随后修改 Win64 编译器源码、运行时适配层或被迁移的运行时行为，并以增量构建或 `gate.py --win64 --no-build` 验收。
  2. CMake 因缺少完整 Win64 运行时生成规则而未重建归档，但 `build.py` 仍能链接既有归档；gate 能验证编译器哈希、报告哈希和运行期间文件未变，却不能发现链接所用运行时来自旧产物。
  3. 发布流程在受污染的 Windows 构建目录中运行，可能把“当前编译器对象 + 旧完整运行时”的组合当作当前提交的 Windows 发布证据。
- **影响**：
  - 可能掩盖 Win64 运行时、POSIX 兼容层、异常/GC/文件/网络等行为的回归；corpus 编译出的测试程序和编译器自身的 Win64 运行时都可能使用旧归档。
  - 该问题不是干净 CI 的直接假绿：干净 Windows runner 没有旧归档，当前会在 CMake 构建或 `build.py` 链接阶段失败；因此严重度定为 P2，而不是把“干净主机 CI 阻断”重复升级为新的 P1。
  - 未实际执行 gate，不能确认本机当前归档一定能通过全部 lane，也不能排除存在仓库外的手工重建、复制或签名流程；但“无来源校验 + 旧时间戳 + 新编译器清单不记录归档”足以构成中置信的增量构建证据缺口。
- **修复建议**：
  1. 恢复 Win64 完整运行时产线时，为归档建立显式输入清单、内容哈希、seed/工具链身份和 `build.json` 字段；CMake 对归档及编译器链接添加正确文件级和 target 依赖，避免运行时源变化后不重链。
  2. 在完整运行时产线恢复前，`build.py`、`gate.py`、release 脚本和 CI 不应静默接受任意遗留 `rt_win64_full.a`。可在显式 `--allow-legacy-runtime` 时继续本地调试，但报告必须写 `runtime_identity="legacy"`、归档哈希、构建时间、来源警告和未覆盖的运行时变更。
  3. 若选择正式降级到 `rt_win_min.o`，应同步删除/禁用依赖完整归档的固定点、全量 Win corpus、win_smoke、发布解包和 CI 步骤；仅给 `rt_win_min` 增加并行构建依赖并不能解决“56 个符号无法链接完整编译器本体”的问题。
- **置信度**：中。缺失来源绑定和旧文件时间戳为静态/元数据高置信证据；是否已造成某次实际假绿需要在受控目录中执行一次构建与 gate 才能确认，本轮按约束未执行。

## 仍存疑 / 无法验证

- **Win64 干净构建与 gate 的实际失败点**：静态证据表明 CMake target 缺失、`build.py` 链接检查会失败、CI 仍调用这些步骤；但未在干净 Windows 或 Linux 交叉环境运行 CMake/gate，因此无法确认 Ninja 调度顺序、MSYS2 工具链差异或当前工作树未提交改动是否影响该路径。
- **Win64 归档是否可由外部流程重建**：当前 `build/win/rt_win64_full.a` 的时间戳早于退役提交，但哈希与 2026-12-26 的旧 gate 报告不同。无法仅凭时间戳和哈希判断它是退役前产物、保留时间戳的复制产物，还是退役后由 `tools/build_win64_rt.sh` 等脚本重建；不过当前 CMake 已没有完整归档生成规则，`build.json` 也没有归档身份字段。
- **`runtime_signatures.py` 对不支持类型的静默跳过**：`bootstrap/runtime_signatures.py:104-112` 对 header-only 退役函数遇到不支持的 C 类型时跳过加入 `rows`。如果期望 catalog 包含该函数，`check_signatures()` 仍会因 `actual.get(name) != expected` 而失败；因此未确认存在“期望项被静默放行”的当前路径。但若某个退役符号完全不在编译器生成的 catalog 中，该符号仍不会产生 C 函数指针静态断言；这属于现有 ABI 检查覆盖面限制，需要结合 `runtime_selfhost.py` 的完整符号清单和实际链接结果进一步评估。
- **Windows 超时后的后代进程清理**：`semantic_diff.py` 仅在 POSIX 使用进程组。当前未发现内置 semantic case 主动派生常驻孙进程；若未来加入这类用例，Windows 超时清理仍需 Job Object 或等价机制。
- **`profile_short.py` 新标记的运行正确性**：`bootstrap/profile_short.py:41` 已与当前 `src/driver/compiler.py:1128-1132` 的 `tmp_out` 原子写盘代码对齐，且 `instrument()` 会在找不到锚点时失败；但未运行 profile 构建，无法验证完整插桩、性能数据和并发 profile 聚合。
- **本地未跟踪测试文件与 corpus 数量文档**：`tests/run/to_bytes_keyword_order.py` 是工作树新增文件，可能使动态 corpus 数量相对文档中的 1022 增加；gate 的 `select_cases()` 动态扫描且报告校验使用实际选择结果，因此这更像文档计数同步问题。本轮未运行完整 corpus 或选择脚本统计，不能确认最终数量。
