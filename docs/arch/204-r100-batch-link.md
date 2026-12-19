# R100：跨模块释放修复、短程序链接和常驻构建

[R99 的测量](203-r99-short-profile.md) 发现 O0 下 `518_stdlib_b` 入口产物随缓存变化。本轮先修复模块边界，再实现常驻进程，不把缓存命中当作编译正确性的证据。

## P0.5：冷暖缓存一致性

合成构造函数可能留下待修补的提前释放站点。原有兼容行为要求下一函数在同一模块内消费这些记录，但函数和块编号不能跨模块复用。冷缓存编译依赖时产生的记录会影响标签模式切换后重新编译的入口；暖缓存直接取对象，不经过这段降级。现在每次 `lower_prepare_module` 重置五个相关列表，保留同模块行为。

[原用例](../../tests/run/518_stdlib_b.py#L57) 未修改。原生及独立包装入口均从空缓存构建，再复用已有模块对象；各自两份 ELF 逐字节相同。另核对修复前暖缓存的运行输出，结果相同。没有关闭缓存或禁止重编。

## P1：把重复的节合并移到运行库构建时

```bash
cmake -G Ninja -S . -B build/compact -DCMAKE_BUILD_TYPE=Release -DPYADAMAS_COMPACT_RT=ON
cmake --build build/compact --target compiler -j12
build/compact/pyadamas build -O0 -o /tmp/example tests/run/01_basics.py
```

Linux x86-64、GNU ld。`PYADAMAS_COMPACT_RT` 默认为 `OFF`；用不同目录对照。开启时在原 `ld -r` 步骤使用[链接布局](../../bootstrap/compact_rt.ld)，合并运行库的 `.text*` 及 `.rodata*`，不把 TLS、RELRO、可写数据和异常表并入这些节。仍用原 `cc` 驱动和正常运行库 ABI。代价是 `--gc-sections` 不再能逐函数剥离这些节，追求体积或使用其他链接器时保留默认。不要比较不同布局的 ELF 哈希。

同一 `print(42)` 入口对象、相同链接参数 `cc -Wl,--eh-frame-hdr ... -ldl -lm -lpthread`、CPU 40，普通与紧凑各交错 12 次并执行，外部链接中位数 64.45 → 41.66 ms（约 −35.4%）。仅链接，不含编译和运行库预构建。

## P2：逐优化遍分析

```bash
python3 bootstrap/profile_short.py --build-dir build/compact --prepare \
  --probe build/pass-probe --json build/passes.json --opt 2 --jobs 4 --repeat 2 \
  --case 234_re_opt.py --case 403_decimal.py --case 363_tarfile_gz_errors.py \
  --case 271_zipfile_errors.py --case 515_stdlib_a.py --case 518_stdlib_b.py
```

隔离副本在 `opt_pipe_run` 中记录每个槽的名称、顺序、`ir_run_pass` 时间、两次指令统计耗时、前后指令数和改变函数数。每行 `passes` 保留重复槽与多模块调用；顶层同名聚合，`changed_funcs` 为变化次数之和，不是全程序去重的函数数。时间已包含在 `phases_ns.opt`，不能重复累加。产物和完整事件序列均需通过校验，不能沿用旧版探针。

两入口、O2、空缓存及一次复用，共 24 对，均通过 ELF 和输出检查。128 次优化管线、3,840 次 pass 调用，26 个不同名称，计数扫描约占优化阶段 0.15%。计时与原版累计构建耗时差：首次 +0.21%，复用 +0.83%。

| 优化遍 | 占全部优化时间 | 调用 | 改变函数次数 | 无变更调用 |
| --- | ---: | ---: | ---: | ---: |
| rotate_relaxed | 25.97% | 128 | 184 | 62 |
| licm | 20.79% | 128 | 354 | 46 |
| rotate_old | 10.19% | 128 | 118 | 72 |
| forward_slot_loads | 3.84% | 256 | 812 | 76 |
| bce | 3.20% | 128 | 0 | 128 |

前三项占优化阶段约 57%，而非总构建时间。无变更调用不能直接删掉；下轮应先测循环候选扫描和分析复用，并验证产物等价。

## P3：常驻编译器

```bash
printf '%s\t%s\t%s\n' -O0 tests/run/01_basics.py /tmp/a -O2 tests/run/03_functions.py /tmp/b | build/compact/pyadamas build-batch
```

一行一条请求，按顺序发送 `-O0` 或 `-O2`、源路径、输出路径，字段用 Tab 分隔。路径可有空格，不能有 Tab、换行或 NUL，源路径不能以 `-` 开头（可加 `./`）。父进程向 stdout 逐行刷新十进制状态，stderr 接收诊断；写入方应同时消费诊断。直到 EOF 才结束；任一请求失败则进程最终返回非零，但继续处理后续行。命令不是网络服务；只接受可信本地构建请求。

父进程只解析协议，子进程 fork 后走原 `build` 路径，保留启动时的环境和工作目录，不复用上一程序可变状态。单个常驻进程串行处理请求；设置 `PYADAMAS_GC_THREAD` 或 `PYADAMAS_VT_M` 时拒绝该模式。原 `batch` 汇编入口不变。普通语料验收仍使用独立进程，另测混合优化档、错误恢复、路径含空格及跨例隔离。

同机 `taskset -c 40-47,88-95`，六例 `MICRO` × 双档，每组 12 条串行请求，四轮交错，中位数含进程启动退出，不含检查输出的时间。192 个结果逐个与预期比对，同布局、同输入和档次的批处理结果与独立进程 SHA-256 相同。

| 12 项总计 | 普通运行库 | 紧凑运行库 |
| --- | ---: | ---: |
| 每次独立启动 | 2,724.42 ms | 2,548.60 ms |
| build-batch | 2,383.16 ms | 2,099.63 ms |

本机组合减少 22.9%。这是短程序批次，不能直接套用到完整合并墙钟。

## P4：共享预算和任务顺序

合并及全语料档也按物理核和 SMT 拓扑限制并发，`--jobs` 是上限。拿到共享执行槽才从队列取下一项。`--history-dir` 指向已有 `coverage-0.json`、`coverage-2.json` 的目录，未指定时取当前构建目录。只接受同档、成功、用例集合完整且无重复、每项耗时为正有限值的报告。它们只影响启动顺序；任何结果都必须重新构建和运行。缺失或不可用时按源大小与导入数量排序。

用 R97 历史排序、R98 实际时长做单档 32 槽离线回放：O0/O2 原顺序为 45.56/53.13 秒，完全依赖历史为 45.79/53.66 秒，反而更慢。最终只前置最长的一批，剩余按原规则排，模拟为 45.45/53.11 秒。模拟不含资源竞争，差异很小，不宣称调度单独产生显著加速。

## 合并验收

同机 Linux x86-64、Xeon Gold 6252，GNU ld 2.46，固定 R93 种子。先定向编译好紧凑运行库和当前候选，再从该目录做一次合并（含配置、增量检查、补建交叉运行库等目标，不含空目录冷建）。

```bash
PYADAMAS_BUILD_DIR=build/r100/compact CCACHE_DISABLE=1 CXX=/nonexistent-cxx \
  CHECKALL_FIXEDPOINT_FRESH=1 bash tools/checkall.sh --merge --jobs 48 \
  --base perf/native-r99 --history-dir build/r98/native
```

请求上限 48，实际共享 32 槽，CPU 24 隔离计时测试。两档各 801 项均使用 history-head。合并仅一次、首轮通过：外部 84.50 s、内部 76.12 s。单代冷自编 19/19 新单元，复现相同候选；第 19.65 秒完成。O0/O2 在第 75.88/75.93 秒完成。候选与独立入口双档结果去除每条耗时后，1,602 行与 R98 逐条一致。另有 572 规范对照、36+10 正例、26+3 拒绝、4 项 CTest、65 项工具测试通过。定向循环差分 6 例无差异。默认开发编译器也已重新构建，常规运行库与 R98 逐字节相同。

R98 的 123.43 s 是另一时段、构建目录状态也不同，仅供历史参考，不能把整个差值归功于某个优化。未运行发布级三代双链；合并全语料没有用批处理替换原来的逐例独立编译。完整实测数据在本地 `build/r100/`，含 `evidence.json`、`passes.json`、`batch-results.json`、`link-real.log` 和 `merge.log`。
