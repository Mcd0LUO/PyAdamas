# 18 bootstrap 工具链、CI 与构建配置审计

## 覆盖范围

- 已完整阅读 `bootstrap/` 下本次范围内的顶层脚本：`gate.py`、`build.py`、`check_cases.py`、`compare_compile.py`、`interfaces.py`、`module_graph.py`、`objects.py`、`parallel.py`、`profile_short.py`、`runtime_signatures.py`、`semantic_diff.py`、`span_assembler.py`、`units.py`、`verify_reject.py`、`verify_units.py`、`verify_win64.py`。
- 已阅读 `CMakeLists.txt`、`.github/workflows/selfhost.yml`、`.github/workflows/release.yml`，并通读 `bootstrap/README.md`。
- 为确认调用契约，额外只读查看了 `tools/selfhost_standalone.py`、`tools/win_corpus.py`、`tools/checkall.sh`、`tools/check_win64_target.sh`、`tools/build_win64_rt.sh`、`tools/compile_suite.py` 的相关函数；这些文件不属于本次主审计范围，未做完整审计。
- 按任务要求未执行 `gate`、`build`、`cmake --build` 等会写入 `build/` 的命令。以下结论来自当前磁盘源码、工作流和静态调用链。
- 按要求未审计 `bootstrap/test_*.py` 与 `bootstrap/runtime_selfhost*.py`；仅为确认 `runtime_signatures` 的调用方式看过 `test_build.py` 的局部片段。

## 发现

| 严重级别 | 数量 |
|---|---:|
| P0 | 0 |
| P1 | 1 |
| P2 | 2 |

### [P1] Win64 完整运行时已退役，但原生构建、交叉构建、gate、发布工作流和 README 仍要求 `rt_win64_full.a`

- **位置**：
  - `CMakeLists.txt:147-176`、`CMakeLists.txt:260-273`
  - `bootstrap/build.py:300-302`
  - `bootstrap/parallel.py:148-154`、`bootstrap/parallel.py:164-173`
  - `bootstrap/gate.py:795-798`、`bootstrap/gate.py:927-929`
  - `bootstrap/verify_win64.py:49-60`
  - `.github/workflows/selfhost.yml:189-202`、`.github/workflows/selfhost.yml:248-259`
  - `.github/workflows/release.yml:178-191`
  - `bootstrap/README.md:22-24`、`bootstrap/README.md:482-486`、`bootstrap/README.md:514-546`
- **类别**：工具链 / CI / 文档一致性（当前干净 Win64 构建和发布链路阻断）
- **证据**：

  当前 CMake 明确只保留最小 Win64 运行时，并在配置阶段警告完整运行时不可用：

  ```cmake
  # Optional minimal Win64 runtime (hello-world level; full Win64 C runtime is retired).
  ...
  if(_pa_target_win64)
    message(WARNING
      "Full Win64 C runtime (rt_win64_full.a / rt_win64_seed.a) is unavailable after retiring "
      "65 runtime/rt_*.c units; only pyadamas_rt_win_min can be built on Win64.")
  endif()
  ```

  但编译器链接阶段仍固定查找完整归档：

  ```python
  req_rt = build / ("rt_win64_full.a" if target == "x86_64-win64" else "rt.o")
  if args.phase != "objects" and not req_rt.is_file():
      raise SystemExit(f"Missing {req_rt.name}; build the runtime target first")
  ```

  Win64 链接也没有使用 CMake 的 `pyadamas_rt_win_min`：

  ```python
  rt_lib = win64_runtime(build, record["seed_sha256"])
  subprocess.run([cc, "-o", candidate, *paths, jobs_o, "-u", "pa_win32_init",
                  rt_lib, "-lws2_32", "-ladvapi32", ...], check=True)
  ```

  原生 Windows CI 在 `cmake --build build/win -j 4` 后立即运行 `gate.py --win64`；而 `gate.py` 启动前直接计算完整运行时哈希：

  ```python
  compiler_path = directory / "pyadamas.exe"
  runtime_path = directory / "rt_win64_full.a"
  candidate = sha(compiler_path)
  runtime = sha(runtime_path)
  ```

  Linux 交叉 CI 还显式请求已经不存在的 CMake target：

  ```yaml
  - name: Build native compiler and Win64 runtime
    run: |
      bash tools/checkall.sh --dev --jobs "$(nproc)"
      cmake --build build/native --target pyadamas_rt_win64
  ```

  `gate.py` 的 `--win64` 构建目标同样仍是：

  ```python
  if mode == "win64":
      return ["compiler", "pyadamas_rt_win64"]
  ```

  README 一方面说明 `rt_win64_full.a` 不可用，另一方面仍要求执行：

  ```powershell
  cmake --build build/win -j 8
  python bootstrap/verify_win64.py build/win --cc (Get-Command gcc.exe).Source
  ```

  以及：

  ```sh
  cmake --build build/native --target pyadamas_rt_win64
  python3 tools/win64_corpus.py ... --runtime .../rt_win64_full.a
  ```

  其中 README 引用的 `tools/win64_corpus.py` 实际文件名为 `tools/win_corpus.py`。`tools/check_win64_target.sh:79-83` 还依赖旧的 `PYADAMAS_WIN64_RT` 自定义路径和旧错误文案；但 `build.environment()` 会先删除所有 `PYADAMAS_*` 环境变量，再固定设置 `PYADAMAS_WIN64_RT`，因此该覆盖路径当前也不会传到链接逻辑。
- **触发场景**：
  1. 在干净 Windows runner 或本地干净 `build/win` 中执行当前 CI 的配置、编译和 gate 步骤。
  2. 在 Linux 上执行 `.github/workflows/selfhost.yml` 的 `cross-win64` job，或手动构建 `pyadamas_rt_win64`。
  3. 按当前 README 执行 Win64 固定点、完整语料或交叉验收命令。
- **影响**：
  - 原生 Windows 编译器可能在 object 阶段成功，但在最终链接阶段因缺少 `rt_win64_full.a` 失败；即使手工补齐归档，当前 CMake 也没有构建它的目标。
  - `gate.py --win64` 可能在调度任何测试 lane 前因 `FileNotFoundError` 退出，`gate-win64.json` 可能尚未生成。
  - Release workflow 的 Windows 构建、gate 和后续打包步骤会被同一缺失依赖阻断。
  - 这不是错误输出或静默回归，而是明确的 CI/发布链路不可用，同时会让维护者误判 Windows 验收状态。
- **修复建议**：
  1. 明确当前 Windows 支持边界：要么恢复/移植生成完整 `rt_win64_full.a` 的流程及 CMake target，要么把 Win64 gate、release、cross workflow、README 和 `check_win64_target.sh` 统一改为“最小运行时 + 可执行的有限验收”，并对完整语料/固定点显式标记为 unsupported 或 skip。
  2. 若决定暂停完整 Win64 验收，应删除或参数化会强制检查 `rt_win64_full.a` 的路径，避免“文档说不可用、CI 仍按可用执行”。
  3. 同步修正 README 中的 `tools/win64_corpus.py` 文件名和旧的 `PYADAMAS_WIN64_RT` 错误断言。
- **置信度**：高。静态调用链和当前未提交改动一致；未实际运行构建，但缺失文件、缺失 target 和硬编码路径均有直接代码证据。

### [P2] 重复的 `--case` 会被去重后与 gate 期望值比较，导致测试全部通过仍报 `incomplete corpus`

- **位置**：
  - `bootstrap/gate.py:363-402`，尤其是 `375-376`、`396-401`
  - `bootstrap/gate.py:490-505`
  - `tools/selfhost_standalone.py:349-357`
- **类别**：测试设施 / 假阳性
- **证据**：

  gate 从命令行解析所有 `--case` 值，保留重复项：

  ```python
  if item == "--case":
      names.append(value)
  ```

  然后把带重复的名字传给选择函数：

  ```python
  if names:
      selected = standalone.select_cases(names=names)
  ```

  但独立 runner 会按首次出现顺序去重：

  ```python
  return [available[name] for name in dict.fromkeys(names)]
  ```

  gate 最终又要求报告中的文件列表与期望值完全相等，并显式拒绝重复行：

  ```python
  if len(set(names)) != len(names):
      raise ValueError("duplicate corpus case")
  if not names or names != expected_files:
      raise ValueError("incomplete corpus")
  ```

  因此同一文件名在命令行出现两次时，runner 实际只跑一次，报告是唯一列表，而 gate 推导的 `expected_files` 仍包含两个相同文件名，最后进入 `incomplete corpus` 分支。
- **触发场景**：

  ```powershell
  python bootstrap/gate.py --case scalar_ops_strings.py --case scalar_ops_strings.py
  ```

  对任意重复的 `--case` 组合都会触发；不同文件的多次指定不受影响。
- **影响**：测试本身可能全部通过，但 gate 因报告期望列表不一致而失败，产生假阳性和误导性的“语料不完整”诊断。
- **修复建议**：在 `expected_cases()` 中使用 `dict.fromkeys(names)` 生成期望值，或在参数解析阶段明确拒绝重复 `--case`；两种策略选一种并保持 runner、gate 和帮助文本一致。
- **置信度**：高。

### [P2] `semantic_diff.py` 只比较退出码和 stdout，stderr 中的可观测差异不会改变 `ok` 状态

- **位置**：
  - `bootstrap/semantic_diff.py:49-64`
  - `bootstrap/semantic_diff.py:67-71`
  - `bootstrap/semantic_diff.py:74-97`
  - 同类比较还见于 `bootstrap/verify_units.py:160-170`
- **类别**：测试设施 / 潜在假阴性（诊断输出覆盖盲区）
- **证据**：

  参考程序和被测程序的 stderr 都被保存进报告，但状态判定只使用退出码与 stdout：

  ```python
  def classify(reference, compiled, ran):
      rc, _, _ = compiled
      ...
      code, out, _ = ran
      ...
      if code != reference[0]:
          return f"exit:{code}"
      return "ok" if out == reference[1] else "wrong_output"
  ```

  `record()` 确实保留了 stderr：

  ```python
  return dict(rc=rc, stdout=out[:4096].decode(...),
              stderr=err[-2048:].decode(...),
              stdout_sha256=hashlib.sha256(out).hexdigest())
  ```

  但 `compare()` 没有基于 `row["python"]["stderr"]` 和各 tier `run.stderr` 追加失败状态。对于“退出码相同、stdout 相同，但异常文本、警告或诊断流不同”的程序，semantic lane 会判为 `ok`。
- **触发场景**：若后续 semantic case 包含如下可运行程序，且编译器与 CPython 的 stderr 不同：

  ```python
  import sys
  print("same stdout")
  print("different diagnostic", file=sys.stderr)
  ```

  或一个未捕获异常用例在两边均以相同退出码结束、stdout 均为空，但 traceback 文本/异常消息不同，当前 `classify()` 不会报告差异。
- **影响**：`semantic_diff` 对 stderr 回归没有独立的失败信号；它可以发现 stdout、退出码、超时、信号和编译错误，但不能发现仅体现在诊断流中的行为变化。该盲区不是完整 gate 的全部盲区：`tools/selfhost_standalone.py` 对主 corpus 使用合并 stderr，且 `tests/run` 中存在 `uncaught_traceback_stderr.py` 等专项用例；因此这里应定性为 semantic/unit 比较器的覆盖边界，而不是已经确认的全量 gate 漏检。
- **修复建议**：为需要比较诊断的 case 增加显式 stderr 期望或比较开关；默认仍保持 stdout-only 的快速差异模型，避免把非稳定的路径、行号和运行时元数据误判为回归。若启用严格 stderr 比较，应同时允许规范化路径、行号和进程 ID。
- **置信度**：中。代码事实确定；“当前内置用例已存在未被其它 lane 覆盖的 stderr 回归”尚未验证，当前发现针对测试设施的固有盲区。

## 备注 / 待验证线索

- **空扫描静默通过方面，未发现当前可触发的漏洞**：`check_cases.py:46-57` 对 `e2e_neg`、`io_neg`、`e2e`、`io`、`asm` 均有最小文件数检查；`tools/win_corpus.py:345-370` 要求报告行数、成功数、跳过原因和 `expected_files` 一致；`verify_units.py:221-232` 对 e2e 与基准样本数设置下限；`runtime_signatures.py:59-61` 在没有 `rt_*.c` 时直接报错；`units.py` 和 `parallel.py` 还强制 22 个 unit、布局哈希和对象数量一致。
- **seed 与对象缓存方面，未发现当前固定配置下的明显失效路径**：`build.py` 对下载归档和最终解包内容分别校验 SHA-256，`parallel.py:41-73` 的对象 key 包含 seed、target、assembler 内容、unit 源码/导入/函数/模块等信息，`parallel.py:157-162` 链接前重新校验对象哈希。`CMakeLists.txt:195-210` 也把 `interfaces.py`、`module_graph.py`、`units.py`、`parallel.py` 等加入构建依赖。
- **Windows 路径和命令引号方面，未发现 shell 拼接问题**：本次审阅的 `build.py`、`parallel.py`、`objects.py`、`verify_win64.py` 均使用参数数组和 `subprocess.run(..., check=True)`，没有 `shell=True`；CMake 自定义命令使用 `VERBATIM`。含空格的构建目录、编译器路径和源码路径在当前调用形式下可由参数数组保留。`profile_short.py:304` 的 `shlex.quote` 只用于构造传给编译器的 `--cc` 字符串，不是 shell 注入用户源码的主路径。
- **超时机制的残余观察**：`gate.py:754`、`gate.py:836`、`gate.py:851` 的 gate 级 `subprocess.run()` 没有外层 timeout，但主要内部 lane 已有超时：`check_cases.py` 单程序 60 秒、`verify_units.py` 编译/执行分别为 180/30 秒、`semantic_diff.py` 有单命令和总 deadline，Windows corpus 有编译/运行超时，CI 另有 45/120 分钟 job timeout。因此未把“缺少 gate 外层总超时”升级为 P2；若未来某个新 wrapper 或编译器子进程绕过内部超时，本地 gate 仍可能长时间挂起。
- **Windows 超时后的孙进程清理待验证**：`semantic_diff.py:27-45` 在 POSIX 上使用进程组 `killpg`，Windows 仅调用 `child.kill()`。如果超时的被测程序或编译器主动派生了孙进程，Windows 下这些后代可能继续存在。当前在 `tests/diff/semantic_cases.py` 中未看到直接 `subprocess` 派生用例，因此没有升级为具体缺陷；若后续 semantic case 增加常驻子进程，需要用 Windows Job Object 或等价进程树清理。
- **`interfaces.py` 与 planner 缓存的关系未构成当前缺陷**：`units._planner_fingerprint()` 未直接哈希 `interfaces.py`，但当前 `interfaces.IMPORTS` 主要参与契约校验，生成的每个 unit 文本、`imports` 和对象 identity 仍进入缓存 key；`CMakeLists.txt` 也把 `interfaces.py` 列为构建依赖。若未来修改 import 契约后能在不改变 unit 源码、排序、import 元组和 plan digest 的情况下改变实际编译结果，才需要把该文件加入 planner 指纹；本次未发现这样的当前路径。
