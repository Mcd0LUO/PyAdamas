# R101：循环分析复用、短链接与源码命名

**合并档一次通过，外部墙钟 60.86 秒，门禁内部 52.80 秒。** 目标按外部墙钟衡量，仍超出 0.86 秒。包含配置、增量检查、补建 Win64 运行库；不是空目录冷建，也不是发布双链。没有重复运行完整语料取最快值。

## 源码路径

132 个文件在原目录内改名。`src/opt/opt_rotate.py` 变成 [opt/rotate.py](../../src/opt/rotate.py)，`src/lower/lower_expr.py` 变成 [lower/expr.py](../../src/lower/expr.py)。同样整理了 backend、driver、ir、typecheck、frontend。关键字和易与标准库冲突的名字单独映射。没有使用文件名全局查找；[逻辑 ID 解析器](../../tools/compiler_layout.py) 兼容旧拼合清单与历史声明校验。前后 `pyadamas` 和 `rt.o` 逐字节相同，六组逆拼合、路径覆盖、行限和 9 项拼合回归通过。用 `python3 tools/selfhost_manifest.py --group opt` 获取实际路径。

## 循环分析与快跳

- [旋转](../../src/opt/rotate.py)：同一轮候选共享已解码的后继和前驱。缺少独立外部前驱或 jump 回边的候选先跳过，余下继续检查可达性。成功插入 latch 后丢弃整个索引。头块定义集合只需一次外部使用扫描。保留空块、重复边和相邻 jump 的原有规则。
- [LICM](../../src/opt/licm.py)：没有可达非递增边则无需构建支配集合。每函数复用槽取址、定义、多定义和类型信息。上提后更新移动的定义位置与类型；重新计算 CFG 和支配信息，不能跨改图缓存。
- [BCE](../../src/opt/bce.py)：没有同时具备受支持比较头和受检索引读取的函数时，不构造全模块形状信息。保留所有候选的证明和失败回退。

同一 Xeon Gold 6252，Linux x86-64，CPU `40-47,88-95`。复用 [R100](204-r100-batch-link.md) 六例慢集、O2、两个入口、每组一次冷模块缓存和一次复用、四组并发。交错 B/A/A/B，每轮 24 对。以下为每轮累计时间的两轮均值，重叠任务不能当作用户墙钟。

| 阶段（秒） | R100 | R101 |
| --- | ---: | ---: |
| 未插桩编译总计 | 44.318 | 37.139 |
| 插桩优化阶段 | 22.636 | 14.570 |
| rotate_relaxed | 5.774 | 0.564 |
| rotate_old | 2.291 | 0.153 |
| LICM | 4.863 | 3.879 |
| BCE | 0.708 | 0.635 |

优化阶段累计减少 35.6%，未插桩编译累计减少 16.2%。早期两轮 B 测的是相同优化器、不同驱动快照；完成异常布局修复后，对冻结的最终驱动另测一次，优化阶段 13.852 秒，不替换先前均值。五组记录的每一遍槽号、名称、改变函数数和前后指令数相同。119 个程序的规范 O2 IR 和原始汇编均与 R100 相同。

## 按需启用 LLD

```bash
# 需 PATH 中的 ld.lld，且 cc 支持 -fuse-ld=lld
PYADAMAS_LINKER=lld build/native/pyadamas build -O2 -o /tmp/loops tests/run/50_licm.py
bash tools/checkall.sh --smoke --linker lld
```

默认继续使用原 cc 链接。选择 LLD 时仍由 cc 提供启动文件、库和 ABI 参数；LLD 单线程，不修改汇编器。门禁的 `--linker lld` 仅作用于 O0/O2 程序入口，不替换生产自编和规范对照的工具链。测试机使用现有 Rust 工具链提供的 `gcc-ld/ld.lld` 23.1.1，命令前单独配置 PATH；未安装依赖、未改系统路径。

初测默认 LLD 布局时 `122_gen_throw` 和 `518_stdlib_b` 失败。未改动的 R100 同样复现异常处理失败：当前 `rt_personality` 要求 TType 表条目不低于函数起始地址。LLD 默认把异常表放在代码前；新路径在构建临时目录写入布局片段，将只读 `.gcc_except_table` 放在 `.text` 后。未改运行库或放宽检查。仅复测两个失败样本，二者通过；加入生成器异常回归。

同一紧凑运行库、同一简单入口对象，修复后交错 16 轮并执行对照，最终链接中位数 60.79 → 35.55 ms（−41.5%）。六个 MICRO 程序各 O0、O2，逐个独立启动，四轮交错，12 项构建中位数 2053.26 → 1744.82 ms（−15.0%）。不同链接器的 ELF 布局不相同；不要求机器文件跨链接器逐字节相同。

## 合并验收与复核

```bash
export CCACHE_DISABLE=1 CXX=/nonexistent-cxx PYADAMAS_BUILD_DIR=build/r101/dev
cmake -S . -B "$PYADAMAS_BUILD_DIR" -G Ninja -DCMAKE_BUILD_TYPE=Release \
  -DPYADAMAS_USE_CCACHE=OFF -DPYADAMAS_COMPACT_RT=ON
cmake --build "$PYADAMAS_BUILD_DIR" --target compiler -j12
CHECKALL_FIXEDPOINT_FRESH=1 bash tools/checkall.sh --merge --jobs 48 \
  --base perf/native-r100 --history-dir build/r100/compact --linker lld
```

上限 48，实际 32 槽；两档均使用历史前置策略，计时核 24。规范对照第 18.45 秒完成，冷自编第 19.30 秒完成，19 个全新分区复现同一候选。O0/O2 分别在第 49.94 和 52.60 秒完成。1,602 行非计时行为数据逐条与 R100 一致；572 项规范对照、36+10 正例、26+3 拒绝、4 项 CTest 和 68 项工具测试通过。另跑六例循环差分、常规运行库 O2 异常样本。未运行发布闸门。

R100 外部墙钟 84.50 秒，所处负载和构建目录不同，不将全部差额归功于本轮优化。下一步先测本地增量构建和 Win64 交叉库的独立等待成本，保留合并检查范围；再测 LICM 改图后支配信息重算与跨循环共用的安全边界。
