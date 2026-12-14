# R98：分开构建、合并与发布，清理旧编译器工具

[当前命令表](../testing.md) · [R97 发布级记录](201-r97-parallel-front-assembly.md)

普通 CMake 目标本来就不需要三代自编。原生门禁此前默认进入合并档；合并档默认跑单体固定点，显式选择双链时跑两套。本轮调整的是验收和工具，不是编译器生成代码、运行期、语料或种子。

## 新边界

- 开发 `--dev` 仅构建 `compiler`，默认冒烟只补编本机 CTest 所需的可执行文件，不必为此生成 Win64 库。合并和发布仍用完整默认目标。
- 合并 `--merge` 从候选及其当前源码重新规划并冷编 19 个分区，在临时目录链接成一个新编译器。由它编译递归程序，经实际汇编、链接、执行，与 CPython 比较退出码及 stdout。完整 O0/O2 语料测试面向原候选，两种入口各自构建执行。新报告标为 `single-selfbuild`，不能冒充跨代证明。
- 发布和夜间默认 `--release`，等价于 `--merge --full --both`。两条独立三代固定点均不读取结论缓存，保留原始汇编、链接二进制、跨代行为与拒绝检查。显式选择单链只用于排查，不能降级发布。PR CI 使用 `--merge`，收集合并、单代与双档证据。
- 夜间入口不再先在另一目录额外构建旧驱动。它只调用一次原生门禁，从本次新生成的 JSON 生成摘要。旧的 `NIGHTLY_SELFHOST=1` 会明确报错而非静默跳过。未添加或更改系统定时任务。

## 数据与可复现口径

Linux x86-64，Xeon Gold 6252，允许 24 个物理核、48 个逻辑 CPU。R93 固定种子，`CCACHE_DISABLE=1 CXX=/nonexistent-cxx`。命令的秒数为外部墙钟，含配置、构建及退出开销。开发组从空目录依次执行；合并组独立目录已构建完整目标，只做增量检查，没有使用 `--no-build`。

```bash
export CCACHE_DISABLE=1 CXX=/nonexistent-cxx
export PYADAMAS_BUILD_DIR=build/r98/local
bash tools/checkall.sh --dev --jobs 12        # 冷建 16.67 s
bash tools/checkall.sh --dev --jobs 12        # 无改动 0.79 s
bash tools/checkall.sh --jobs 12              # 含本机测试目标构建 6.95 s
bash tools/checkall.sh --case 180_codepoint_perf.py --case 276_urllib_basic.py --jobs 4  # 6.06 s
bash tools/checkall.sh --micro --jobs 12      # 2.47 s
PYADAMAS_BUILD_DIR=build/r98/native bash tools/checkall.sh --merge --jobs 32 --base perf/native-r97  # 123.43 s
```

开发初测默认冒烟仍构建 Win64 两项，含构建 17.44 s，其中门禁 4.29 s。改成本机目标后在另一个新开发目录实测 6.95 s，其中门禁 5.90 s。这是构建范围变化，并非编译器吞吐提速。

合并仅跑一次，首轮退出 0，内部 122.64 s。新一代冷编 19 个分区，共 239,393,682 字节汇编；与候选和 R97 的二进制哈希均为 `b8803e247bf1e02b4fb10e19ef497f7a7c633978a7ae944943df6f134e015293`。本次测得相同，不以此推断三代固定点。

| 合并任务 | 耗时 | 自验收开始到完成 |
| --- | ---: | ---: |
| 冷自编一代与运行检查 | 31.21 s | 31.47 s |
| 规范对照 | 32.99 s | 33.25 s |
| O0 完整语料 | 120.32 s | 120.59 s |
| O2 完整语料 | 122.18 s | 122.44 s |

各项重叠，不能相加。两个档次各 791 个运行程序、10 个额外探针，原生与独立入口均通过。去除每行 `seconds` 后 1,602 行与 R97 首轮完全相同。另有 572 份规范对照、36+10 正例、26+3 拒绝、4 项 CTest 和 52 项工具测试通过。夜间冒烟摘要 8/8；传入不存在的基线时按预期退出 1，未读取同一目录中的旧通过报告。

本轮只验证发布任务计划、冷热标记、固定点报告检查与 CI 配置，未重跑发布双链。R97 的 199.75 s 是双链发布级运行，不与合并档直接计算提速率。完整本地记录在 `build/r98/evidence.json` 与 `build/r98/merge.log`。

## 退役范围

删除 19 个专用工具与 1 份废弃基线。旧版实现可在历史版本中查阅，以下均为原 `tools/` 路径：

- C++ 专用构建、编译单元与头文件拆分：`build_fast.sh`、`build_pch.sh`、`import_std_probe.sh`、`tu_time_report.py`、`split_class.py`。
- 已移除的头文件、IR 枚举、源码契约与生成器：`irdump.cpp`、`gen_rtfn.py`、`check_layers.sh`、`check_structure.py`、`check_doc_numbers.py`、`check_str_ops.py`、`check_pass_order.py`、`check_config_registry.py`、`gen_config_registry.py`。
- 依赖旧驱动专有开关、双前端安装和自动回退的脚本：`contract_scan.sh`、`incbuild.sh`、`opt_stats.sh`、`selfhost_rollback_drill.sh`、`nightly_selfhost.sh`；以及旧 `selfhost_ci_baseline.json`。

保留被历史缓存键测试读取的配置数据、可接入外部参考编译器的差分工具、LSDA 独立异常探针、C++ 性能对照和运行期测试。它们不是旧编译器的构建链。历史文档中的旧命令要在对应版本复现。

## 下一轮优先级

1. 先测完整语料每例的编译、汇编、链接、启动与运行。现在 `seconds` 是整例耗时，不能直接判断谁最贵。O0 / O2 单例中位数 1.63 / 1.77 s，P95 2.71 / 3.92 s；最慢 10 例只占各档累计用例时间 5.3% / 7.8%。仅处理少数慢例不足以让墙钟减半。
2. 优先试减少大量短程序反复启动外部工具的固定成本，以及按历史耗时安排长任务。分别在相同候选、相同 CPU 预算下做交错实验，保留双入口独立执行、输出和拒绝验证。
3. 发布路径另测 AST 重建和传输。单代自编已在合并开始约 31 秒完成，单独优化此项不会直接消除最后约 90 秒的等待。若仍以 60 秒为目标，应分别记录开发、合并和发布成绩。
