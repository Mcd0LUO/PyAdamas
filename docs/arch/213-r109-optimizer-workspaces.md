# R109：优化器工作区与统计隔离

**合并验收首轮通过：含构建 44.84 秒，门禁内部 43.93 秒。** 本轮只调整编译器内的数据归属。生成程序的运行性能见[独立调研](214-r109-execution-study.md)，不能用门禁墙钟衡量。

## 复现

同一进程用 `49_inline.py`、`293_intloop.py` 的规范 IR 先后执行内联，然后把一份新的 IR 标为需要保留可观察调用帧。它应该直接跳过。R108 的报告却显示 29 个内联点和 4 个变化函数，是前面两次的合计。R109 返回 0 和 0。第一份输入两版均为 16 个内联点和 3 个变化函数。另一次实验中，优化 B 后重新读取 A 的流水线报告，旧版会变，新版不变。未观察到这个统计错误造成机器码差异。

## 状态边界

- [内联器](../../src/opt/inline.py) 的 `InlineWork` 只存当前遍各函数的寄存器上界、槽位归属和入口索引。两轮内联之间保留映射；[递归展开](../../src/opt/selfun.py) 根据当前 IR 单独重建，不能重置之前产生的 `InlineFacts`。后者仍是[发射所需结果](212-r108-output-plan.md)。
- [公共子表达式消除](../../src/opt/cse.py) 的 `CseIndex` 在函数通过准入判断后才分配，定义表、首用块、递归标记、槽依赖和浮点编号一起释放。每块返回实际删除数，不再靠相减全局计数获取遍结果。[条件链](../../src/opt/and_chain.py) 直接传递本函数的 `AndMatch`，不再打包为全局整数数组。
- [OptStats](../../src/ir/model.py) 随 IR 模块建立，保留单模块内的累计计数与逐遍日志。[驱动](../../src/driver/irfast.py) 在优化返回后保存摘要，待发射完成再写出。同一个 IR 对象主动执行多遍仍会保留该模块的统计。旧研究接口若直接调用 `opt_report`，现在须传入对应 `m.stats`。
- AST 审计优化组顶层带注解的列表和字典，检查下标直接写入、append/pop/clear/extend。此口径下仅余 `OPT_CFG` 由 CLI 解析写入；不检测所有间接别名，不代表编译器已整体线程安全。

## 验收

1. 在隔离的参考命名空间暂停 A 的内联、公共子表达式消除和条件链优化，分别插入 B 的同一遍，再继续 A。三个场景的报告和 IR 都与单独执行一致。未新增常驻用例或改动既有语料。
2. 与 R108 对比：119 组原始 IR 和汇编一致，31 种命令行为、24 组优化轨迹一致。六个慢例基线累计编译时间 31.234 → 31.272 秒。11 个内联差分、16 个代码生成回归、142 个片段扫描和 12 个真实降级对照通过。
3. 合并：两档各 801 行去计时行为一致，572 项规范对照、36+10 正例、26+3 拒绝、4 项 CTest 和 76 项工具测试通过。19 个新分区复现相同二进制。规范对照第 16.91 秒、自编第 16.96 秒、剩余默认目标第 24.75 秒、O2 和 O0 在第 43.35 和 43.74 秒完成。
4. Linux x86-64，Xeon Gold 6252，上限 48、共享 32 槽，计时 CPU 24。增量门禁含补建默认目标，非空目录冷建。实现及工具 29 文件，编译器源码新增 458 行、删除 541 行；运行库、版本与发布配置未改。

```bash
export CCACHE_DISABLE=1 CXX=/nonexistent-cxx PYADAMAS_BUILD_DIR=build/r109/dev
cmake -S . -B "$PYADAMAS_BUILD_DIR" -G Ninja -DCMAKE_BUILD_TYPE=Release \
  -DPYADAMAS_USE_CCACHE=OFF -DPYADAMAS_COMPACT_RT=ON
cmake --build "$PYADAMAS_BUILD_DIR" --target compiler -j12
CHECKALL_FIXEDPOINT_FRESH=1 bash tools/checkall.sh --merge --jobs 48 \
  --base perf/native-r108 --history-dir build/r108/dev --resident --linker lld --link-plan
```
