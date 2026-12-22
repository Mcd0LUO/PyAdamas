# P31 离线 PGO（x86_64 SysV 入口单文件 O2/O3）

P31 提供显式、离线、可检查的 PGO：训练可执行程序记录基本块执行次数，保存带版本、源码摘要、档位、目标与 CFG 绑定的文本档案；最终编译只在现有 `o2_layout.py` 的分支概率/布局提示中消费它，最终汇编与可执行程序没有探针。默认（未设置 `PYADAMAS_PGO_*`）O0/O2/O3 行为与产物不变。

## 范围与安全边界

- 仅入口单文件、`x86_64-sysv`、`-O2`/`-O3`；O0、Win64、非目标、非入口模块或 `PYADAMAS_LTO=1` 时显式忽略 PGO（stderr 有 `pyadamas: PGO ignored: ...` 提示）。首版明确拒绝 PGO 与 LTO 组合。
- 训练探针只在训练编译时由后端在块入口发出：`pushfq` 后配对 `.cfi_adjust_cfa_offset 8`，再 `lock incq pa_pgo_counts+offset(%rip)`、`popfq` 后 `.cfi_adjust_cfa_offset -8`；不占用通用/浮点 scratch，不改 flags，不改 runtime ABI。计数由独立训练辅助 `.c` 提供数组与析构写出，链接到训练可执行程序；最终编译不链接该 helper，且工具/测试断言最终汇编不含 `pa_pgo_counts`。
- 档案只提供布局提示：由目标块执行次数估计分支两后继的相对频率；`lay_branch_probs` 的两个调用点（`lay_path_probs` 与 `o2_layout_plan`）都使用同一份已加载档案。档案不改变 CFG、隐式 fall-through 硬约束、EH/生成器/调试路径；布局仍执行原有的硬约束与最终自检。PGO 生效时仅在偏好排序中让频率先于 IR 序先验，以便热分支真正成为 fallthrough；未使用 PGO 时比较器保持原序。
- 配置/档案在 `bind_output_plan_target` 中读取一次；布局函数不再读文件。`PYADAMAS_CODEGEN_JOBS=1` 由工具强制，driver 对显式 PGO 训练/消费也强制单 worker；入口编译不经过模块缓存，非入口模块忽略 PGO 配置，避免缓存串档。
- 错误、缺失、空、截断、超大（>4 MiB）、重复 header/block、负计数、计数超过 1<<60、未知字段、源码/档位/目标/CFG/实际 block key 集不匹配均安全拒绝：`tools/pgo.py` 直接失败退出；直接使用编译器环境变量时布局忽略档案并在 stderr 可见提示。`pgo_parse_uint` 在乘 10 前判溢出。
- 最终构建由工具设置 `PYADAMAS_PGO_CONFIRM`，编译器在调度/其他后端变换前统一验证 CFG 与 block key 集，并在结束时写消费确认；工具要求确认 `status used`、CFG/block key 集一致且 `used_branches>0`（逐分支计数；同一函数多个分支都会计入，偏好排序按 `>0` 启用）。旧编译器无确认、并行 codegen 绕过、`ignored`、`no_hit` 都会让工具明确失败，不静默成功。

## 环境变量

训练（由工具设置，也可直接使用）：

- `PYADAMAS_PGO_TRAIN=1`
- `PYADAMAS_PGO_SCHEMA=<schema 输出路径>`
- `PYADAMAS_PGO_SOURCE=<源码 sha256>`
- `PYADAMAS_PGO_OPT=2|3`

消费：

- `PYADAMAS_PGO_PROFILE=<profile 路径>`
- 可选 `PYADAMAS_PGO_SOURCE=<sha256>`、`PYADAMAS_PGO_OPT=2|3`（工具总是设置并校验；直接调用编译器时若设置则必须与档案一致）。
- `PYADAMAS_PGO_CONFIRM=<路径>`（工具最终构建时设置；编译器写消费确认，工具严格校验）。

## 工具入口与对照命令

持久热点 fixture 是 `bootstrap/pgo_cases/hot.py`（干净检出可直接跑）；`build/solo/arch/p31-32/pgo_hot.py` 作为临时对照保留。候选编译器路径按实际构建填写（例如 `build/native/pyadamas`）；`build/solo/arch/p31-32/base/pyadamas` 只作无 PGO 旧基线只读对照，不具备 PGO 训练/消费能力。

```bash
COMPILER=build/native/pyadamas
SRC=bootstrap/pgo_cases/hot.py

# 同一程序、两组 argv 反向训练：argv=1 走真分支，argv=0 走假分支
python3 tools/pgo.py train --compiler "$COMPILER" --source "$SRC" --opt 2 \
  --profile /tmp/pgo_hot_true.pgo -- 1
python3 tools/pgo.py train --compiler "$COMPILER" --source "$SRC" --opt 2 \
  --profile /tmp/pgo_hot_false.pgo -- 0

# 最终重编译（无探针；同时保留 asm 供检查）
python3 tools/pgo.py build --compiler "$COMPILER" --source "$SRC" --opt 2 \
  --profile /tmp/pgo_hot_true.pgo --output /tmp/pgo_hot_true --asm /tmp/pgo_hot_true.s
python3 tools/pgo.py build --compiler "$COMPILER" --source "$SRC" --opt 2 \
  --profile /tmp/pgo_hot_false.pgo --output /tmp/pgo_hot_false --asm /tmp/pgo_hot_false.s

# 输出与 CPython 核对；热分支 fallthrough 不同
python3 "$SRC" 1
/tmp/pgo_hot_true 1
python3 "$SRC" 0
/tmp/pgo_hot_false 0
grep -c pa_pgo_counts /tmp/pgo_hot_true.s /tmp/pgo_hot_false.s   # 均为 0
```

`bootstrap/pgo_cases/hot.py` 当前 N=700000，base O2 约 32–36 ms（30–300 ms 窗口），CPython 输出分别为 `301955`（argv=1）与 `463922`（argv=0）。旧/新布局可在最终 asm 的 `hot_1` 段核对：真训练使 `bb2` 成为 fallthrough，假训练使 `bb1` 成为 fallthrough。

## 档案格式（文本，可检查）

训练编译写出 schema（块号 -> 计数下标），helper 写出计数后由工具合并为：

```text
PYADAMAS-PGO 1
source <64 位十六进制源码 sha256>
opt 2
target x86_64-sysv
cfg <FNV-1a 32 位 CFG 摘要>
blocks <计数块数>
block <函数下标> <基本块下标> <执行次数>
...
```

`cfg` 在首个 `analyze_func` 变换前捕获并存入 plan，训练 schema 与最终消费/确认共用同一预变换摘要；只绑定函数/块数、每块指令数和终止边。源码摘要绑定输入文本。训练可执行程序的计数与最终消费均由自举编译器生成代码；没有手工概率或解释器模拟。

## 回归与门控

- [bootstrap/test_pgo.py](../bootstrap/test_pgo.py)：档案解析/拒绝、两次 `lay_branch_probs` 的 PGO 布局效果、CFG mismatch 回退、EH 跳过、训练 schema/探针 flags+CFI 检查、显式开启/LTO 拒绝。
- [bootstrap/test_pgo_native.py](../bootstrap/test_pgo_native.py)：接受候选 binary 路径；真实 `bootstrap/pgo_cases/hot.py` 两组 argv 训练、CPython 输出、最终无探针、反向热分支 fallthrough、过期/空/截断/超大/重复 header 与 block/未知字段/负计数/计数上限/无命中/旧编译器无确认/不支持目标/LTO 拒绝及直接编译器坏档案可见忽略。
- Gate lanes：`test_pgo`、`test_pgo_native`（native 传候选 compiler）。
- 快速验证：`python3 bootstrap/test_pgo.py`；候选重建后：`python3 bootstrap/test_pgo_native.py build/native/pyadamas`。
