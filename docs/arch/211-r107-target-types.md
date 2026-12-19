# R107：后端按模块查询类型，纯 IR 不再借用降级器

**合并首轮通过。** 含构建 46.16 秒，门禁内部 45.26 秒；[R106](210-r106-lowering-facts.md) 同机 45.52 秒。本轮解决的是查询归属与独立装载，不是提速。

## 一个被完整编译器遮住的错误

单独装载 `selfhost_manifest.group_text("asm", cut_main=True)`，用 `cls_heap_class_field.py` 的文本 IR 和源文件还原类布局。旧版在 `field_heap_of` 识别类字段时触发 `NameError: generator_elem_ty`。完整编译器把降级器与后端放在同一命名空间，所以同一路径在完整编译器里有函数可用。这个错误发生在独立后端，并不说明所有 canonical 编译都受影响。

用 CPython 的符号表统计独立组中使用但没有声明、导入或内建定义的编译器名称（排除解释器内部合成名）。旧版 12 个，新版 0 个。用六份原有语料的相同文本 IR 分别经独立解析和快速解析再发射，汇编 SHA-256 全部一致，涵盖两类共存、类字段、八参数、浮点和字符串比较。现有 [IR 校验工具](../../tools/pc_irfast_check.py) 也改用单独装载的后端作解析参考。

## 类型查询如何选择

- [TargetTypes](../../src/backend/parse_meta.py) 归每次构造的目标模块所有。构造 `Func` 时即传入同一实例，不持有反向 `Module` 引用。文本加载只提供本地类名，默认关闭扩展 ABI；规范交接再绑定本次 `LoweringFacts` 的导入类名、别名、结构类型和标签位。`tags_on` 仍表示指令引发的影子标签分析，不等于 ABI 标志。
- [共享规则](../../src/shared/type_rules.py) 保存内建异常和原生类名称，以及可选后缀处理后共用的堆对象形状、联合值域、类型参数拆分、函数签名和元素大小判据。不读取当前模块或目标寄存器。旧声明 `CLASS_TYPE_NAMES` 仅引用固定原生类集，不再追加用户模块名。
- [目标类型判定](../../src/backend/analysis.py) 中，普通槽使用本地类名和导入原名；字段声明也接受别名。生成器补槽遵循降级语义，识别本地别名和系统记录，不因普通目标槽接受整个 `asyncio.*` 前缀而扩大判定。`unknown`、可选类型及保守的指针扫描没有合并成一个布尔值。
- [静态标签](../../src/backend/sort.py) 共享标量与容器判定，但 `None`、`bool`、`bytes` 等仍按两种 ABI 分开编码。定宽整数走原已有的目标类型函数；无符号 64 位装箱例外仍先单独处理。

## 指令与目标 ABI

快速 IR 路径不再手写加减乘编号，统一调用 `bin_kind`。字符串顺序比较的值与分支发射共用同一个有符号条件码表。寄存器传播与原地运算共享确实相同的集合；没有把整数除法、浮点取余及幂运算当作普通加法放行。

普通帧和 O2 更新已保存寄存器之后都调用 `layout_stack_frame`，以同一规则为返回地址留出一个字的对齐偏移。整数参数以 `ARG_REGS` 的长度为准，浮点参数按 `SYSV_FP_ARGS`。聚合体整体溢出、间接调用使用整数寄存器序列和回调的特殊约束仍分别处理。这是当前 x86-64 SysV 目标的实现，不是新增平台支持。

## 验证与复现

1. 在隔离编译器副本内，A 的后端已经绑定，在发射前再降级并绑定 B。B 与 A 的类表不同；显式使 B 的 ABI 位与 A 相反，检查两个模块和各自函数的选择。17 份现有程序 × O0/O2 × 输出或不输出文本 IR 共 68 组，R106 正常、R107 正常、R107 交错三方汇编及相应 IR 均一致。插桩未进入生产代码。
2. 119 组原始产物、31 种优化命令与拒绝行为、24 组逐遍轨迹全部匹配。六个慢例累计编译时间 31.511 → 31.865 秒，不是合并墙钟。定向 C 导入差分 6 项及 16 项代码生成回归通过。双扫描覆盖 142 片段，另有 12 个真实降级输入，无差异、无跳过。
3. 单次合并：两档各 801 行行为与上轮一致；572 项规范对照、36+10 正例、26+3 拒绝、4 项 CTest、76 项工具测试通过。19 个全新分区自编复现相同二进制。门禁内规范对照在第 17.55 秒、自编第 17.71 秒、默认目标第 25.56 秒、O2/O0 在第 44.63/45.06 秒完成。
4. Linux x86-64，Xeon Gold 6252，上限 48、实际共享 32 槽，计时 CPU 24；增量门禁含补建默认目标，不是空目录冷建。实现和验证工具共变更 36 文件，其中编译器源码新增 438 行、删除 606 行。未变更运行库、原始测试语料或发布配置。

```bash
export CCACHE_DISABLE=1 CXX=/nonexistent-cxx PYADAMAS_BUILD_DIR=build/r107/dev
cmake -S . -B "$PYADAMAS_BUILD_DIR" -G Ninja -DCMAKE_BUILD_TYPE=Release \
  -DPYADAMAS_USE_CCACHE=OFF -DPYADAMAS_COMPACT_RT=ON
cmake --build "$PYADAMAS_BUILD_DIR" --target compiler -j12
python3 tools/pc_irfast_check.py --from-lower --from-lower-limit 12
CHECKALL_FIXEDPOINT_FRESH=1 bash tools/checkall.sh --merge --jobs 48 \
  --base perf/native-r106 --history-dir build/r106/dev --resident --linker lld --link-plan
```

模块身份、入口符号、优化档位和部分发射临时状态仍有进程级依赖。本轮只验证目标类型与 ABI 查询的隔离，不证明整个编译器可重入或线程安全，继续保留进程隔离。
