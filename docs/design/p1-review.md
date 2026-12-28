# P1 专项审计：编译请求、自举、ABI、并发与跨模块行为

> **整改记录（0.954.0）**：下文是原始证据。现已修复 [SysV 尾块与分类](../../bootstrap/test_ffi_chunks.py)，
> GCC 联调覆盖 1–16 字节、栈参数、packed 与混合 union，O0/O2/O3 每档 34 项。
> [模块缓存](../../bootstrap/test_module_cache.py) 使用不可变代次，验证冻结输入和重新解析后的路径，最后切换清单；旧代次暂不自动清理。
> [自举](../../bootstrap/test_module_init.py) 追踪单赋值别名；Gate 校验代际链。隔离检查使用绑定后的捕获列表。
> LTO 扫描分组导入，PGO 工具要求完整来源证据；仅提供配置文件时仍只确认 CFG。

## 结论与证据强度

| 专项 | 关键结论 | 证据及边界 |
|---|---|---|
| C FFI | SysV 小结构体尾部缺字节；含未对齐字段的 packed 结构体和浮点/整数 union 分类错误 | 项目 O0/O2 汇编与本机 GCC 对照。无需依赖复杂优化即可出现；未链接执行 |
| Driver | 未完成的依赖清单与真正的空闭包使用同一状态 | 真实发布和验证函数，文件及编译器后端用内存替身。未做多进程竞争实验 |
| 模块 | 老路径内容未变不能证明导入仍指向它；自举初始化排序漏间接调用 | 普通解析器与命中函数对照；另有独立的自举图，错误次序在 Python 执行时复现 |
| 并发 | 相同 `go` 实参改成关键字后，隔离模式诊断消失 | 生产入口两档均复现；运行时仍有捕获检查，不认定任务实际启动 |
| Bootstrap | 生成端直接比较代际产物，分片报告消费端没有独立核实代际链 | 正常单元规划对照、源码审阅、合成的内存报告；未声称真实固定点失败 |
| LTO / PGO | 导入初筛不完整，但有 IR 兜底；档案来源和档位取决于调用者是否提供预期值 | 选择条件、真实模型和受控输入；没有证明性能回退或运行错值 |
| Shared / ABI | 已登记 runtime 物理签名和选定布局一致；没有覆盖任意外部 C 聚合类型的分类 | 宿主 C 预处理和静态断言，不能替代跨平台或所有权验证 |

**基线与方法。** Linux x86_64，CPython 3.14.4，Ubuntu GCC 15.2.0，HEAD `6a58d3e2` 加并行修改。按 [P0 审计](p0-review.md) 的相对路径排序与零字节分隔算法记录内容指纹。文件数仅用于界定输入，不表示逐分支覆盖。

| 输入 | 文件数 | SHA-256 前 16 位 |
|---|---:|---|
| `src/driver/*.py` | 13 | `22ff79d3b94c10af` |
| `bootstrap/*.py` | 53 | `53b779115dbcac7c` |
| `src/shared/*.py` | 7 | `ee17b84f0ebb4cf2` |
| `src/lower/*.py` | 83 | `a1f5dfa7b78a6a2b` |
| `src/backend/*.py` | 37 | `1ff4c48d3dd36ac4` |
| `runtime/rt_*.[ch]` | 51 | `15b03be0c1fa1d36` |

本文“发射”指通过 [项目载入器](../../tools/pc_irfast_check.py) 按 [分片清单](../../tools/selfhost_manifest.py) 加载当前实现，再用 `pc_compile_file` 生成内存汇编。没有改源码或测试，没有运行目标二进制、原生自举、Gate、ASan、Windows 验收或并发压力测试。以下每个结论都标明是在什么层面成立。

## 1. C FFI：先修整数尾块，再修参数类别

### 1.1 普通结构体也会丢尾字段

用 `.cpya` 声明普通 `class Pair`，仅含 N 个顺序排列的 `uchar` 字段，声明 `supply() -> Pair` 和 `consume(x: Pair) -> int`。源程序执行 `print(c.consume(c.supply()))`。N 分别取 1 至 8，不用 packed、union、回调或数组。

| 字段数（字节数） | 返回后存入对象 / 调用前从对象加载 | 结果 |
|---|---|---|
| 1、2、4、8 | 各自完整宽度 | 对照正常 |
| 3 | `movw` / `movzwl`，只传 2 字节 | 丢第 3 字节 |
| 5、6、7 | `movl` / `movl`，只传 4 字节 | 分别丢 1、2、3 字节 |

两档 16 种组合里有 8 种宽度不足。以 3 字节为例，GCC 对 `long last(Pair p) { return p.v2; }` 发出 `shrl $16, %edi` 再取低字节。项目在调用前却只从对象加载低 16 位并零扩展；因此即使第三字段应为非零，寄存器对应位也已变成零。5、6、7 字节的 C 端分别右移 32、40、48 位再读末字段。这里比较的是两端约定，不依赖运行时打印结果。

[后端 ext_load_chunk / ext_store_chunk](../../src/backend/data.py) 对剩余字节按 `≥8 / ≥4 / ≥2 / 其余` 只发一条操作，实际向下取整到单条指令宽度。**不是仅修参数一边就够**：返回值从寄存器写回对象也有同样问题。建议对不足 8 字节的块分别组合精确宽度的加载和存储；不能越过对象有效长度直接访问完整 8 字节。回归除 1–8 外还应覆盖 9–16 的第二块、寄存器耗尽后上栈、C 写项目读和反向传输。

### 1.2 大小相同不代表调用约定相同

使用同样的生产者和消费者，分别替换 `Pair` 声明。以下参考为本机 `cc -O2 -fno-optimize-sibling-calls -S -o - -xc -`，C 包装函数只做 `return consume(start());`。项目端 O0/O2 结果一致。

| `.cpya` 形状 | C 端 SysV 传递 | 项目发射 |
|---|---|---|
| `@packed`，`char` 后接 `int32` | `int32` 位于偏移 1；返回使用隐藏目的指针，参数从栈传入 | `A5.0;`，错误用整数寄存器传参，而且只载入 4 字节 |
| `@union`，`float` 与 `int64` 重叠 | C `union { double a; long long b; }`，`%rax → %rdi` | `A8.1;`，参数进入 `%xmm0` |
| 普通 `char` 后接 `int32` | 正常对齐，`%rax → %rdi` | `A8.0;`，整数寄存器 |
| 仅一个 `float` 字段 | C `double` 使用浮点寄存器 | `A8.1;`，`%xmm0` |

[声明解析](../../src/lower/cimport.py) 计算了字段与布局，但 `cabi_struct_fp_mask` 碰到 double 就标 SSE；对混装的特别检查只遍历 `F`（float32）。`cabi_struct_code` 只编码大小与浮点掩码。[ext_place](../../src/backend/data.py) 对聚合返回以 `size > 16` 决定隐藏指针，未获得“小而必须走内存”的信息。

建议让目标 ABI 按字段偏移及自然对齐先判 MEMORY，再合并每个八字节块中的类别，重叠的整数成员不能被浮点成员掩盖。无法证明的按值调用先明确拒绝，保留已验证的指针访问。不要把 [现有 packed 用例](../../tests/run/cimport_union_packed_array.py) 中 C 侧 `sizeof`、偏移及指针往返当作这两种按值调用的验证。结论不外推至 Win64。

### 1.3 回调：已知限制，不重复计为新错误

在同一模块对 `apply(f: Callable[[int], int])` 先后传入两个不同函数。SysV 与 Win64 O2 均两次写 `.Lcbslot0`、取同一 `.Lcbtramp0`，只见一个槽定义。[后端](../../src/backend/data.py) 用签名、参数位置和 C 符号去重，[Win64](../../src/backend/win64.py) 的跳板也从对应槽取闭包。[语言说明](../reference/language.md) 已明确只支持当前调用内同步使用，不可保存函数指针，同位置重入会覆盖。这次验证了实现与限制一致，未试图将跨调用保存或并发重入认作受支持功能。

## 2. Driver：对象就绪与依赖校验应当是一次提交

### 2.1 未完成与无依赖不可共用空文件

[模块缓存](../../src/driver/mod.py) 的 `cli_mod_compile` 要求 `.s`、`.o` 都存在且 `cli_mod_deps_valid` 为真。它在加锁前就可能命中。生产者在 `cli_mod_publish` 依次 rename 汇编和对象，再写空的 `deps` 占位；空内容被当作有效。完整清单要到 `cli_module_objects` 走完全部依赖并完成环检查后才发布。查找失败、子模块拒绝或触发重试等返回点可能早于这一步。

**内存实验。** 将文件与 rename 映射到字典，编译、汇编仅填入占位内容并返回成功；调用项目原有的 `cli_mod_publish`、`cli_mod_deps_publish` 与 `cli_mod_deps_valid`，图为 `a → b`。这个实验检查提交协议，不表示已经执行了错误的对象。

| 步骤 | 校验结果 |
|---|---|
| 发布 a，尚未提交闭包 | `deps == ""`，有效 |
| b 从 `T = 1` 改为 `T = 2` | 仍有效 |
| 不重新生成 a，执行闭包发布 | 记录发布时 b 的内容，仍有效 |
| 提交后再把 b 改成 `T = 3` | 无效，常规内容校验正常 |

问题在于**记录的是提交时重新读取的内容，不一定是生成对象时采用的内容**。写锁、单文件 rename 都不能为这三份文件提供统一的可见时刻。建议使用独立代次目录，最后以单一清单切换可见代次；未提交一律不命中，已提交的零依赖用显式空数组。构建时冻结输入摘要，提交前若变化则放弃该代次；失败或 ABI 重试不得给旧对象补签新清单。第 7 节还有不需要并发即可重现的路径问题。

### 2.2 请求与解析对照

[BuildContext / ModuleContext](../../src/driver/base.py) 区分整次请求和单份模块。[重试链](../../src/driver/lto.py) 在返回码 4 时清空链接参数、打开标签、按条件重置 LTO 记录后重编入口。建议增加“首轮有 C 链接项，次轮切 ABI，第三轮全新请求”的失败恢复用例，断言无重入重复项。

本轮在一个命名空间里用新上下文按 A、B、A 顺序发射，A 分别为整数打印和带函数调用的输入，B 为浮点打印。两种 x86 ABI、O0/O2/O3 共 12 对 A 的汇编完全相同。另用 36,109 字符源串在第二个顶层函数前切段，`pc_parse_segment` 和后段 `pc_tree_write/read` 的拼接结果与整段序列化一致，canonical 0/1 均通过。这里没有启动真正的并行解析子进程，也没有覆盖异常退出时的句柄回收。

## 3. Bootstrap：分清规划、自建、固定点与报告复核

### 3.1 本轮真正运行到哪里

直接运行 [units.plan](../../bootstrap/units.py)，`count=units.DEFAULT_SHARDS`，分别使用 `workers=1` 和 `workers=3`，均设置 `cache_dir=None`。两次各得到 22 个不同编号的单元，单元源码合计 10,021,761 字节；规划器返回的源码摘要前缀均为 `198873086dd8b948`。逐项比较 `(index, module, source, owned, imports)` 也完全相同。单元源码含重复的共享声明，这不是仓库源文件大小。**相同的计划不是相同的目标文件，更不是编译器固定点。**

[种子管理](../../bootstrap/build.py) 在缓存命中前核对源、元数据、解包二进制及适用的锁定摘要；生成环境先排除用户侧 `PYADAMAS_`、`CANON_`、`BOOTSTRAP_` 开关。[对象复用](../../bootstrap/parallel.py) 另绑定目标、种子、汇编器与若干构建输入，单元键加入模块、编号、所有者、导入和源码；复用前还比对对象摘要、源码和布局。以上为静态核对，未下载、解包或运行种子。

### 3.2 正常生成端有实质检查，消费端检查不对称

[分片验证器](../../bootstrap/verify_units.py) 会核对候选与构建记录、规划源码摘要。单次自建执行新编译器的 smoke 并对照 CPython，返回 `selfbuilt`；完整链则在第 3 代逐单元比较第 2、3 代原始汇编与目标文件，比较链接后的二进制，并核对父代摘要。复用语法规划缓存与复用目标文件是不同的事。默认 `--merge` 的单次自建不能替代完整冷固定点。

在 [gate.check_report](../../bootstrap/gate.py) 上独立做负对照：任务名 `units`，模式 `full`，样例名来自 `verify_units.examples(True)` 的 48 个项目，逐行只填 `name` 与 `result=equal`，总计 48、差异和跳过为 0，关闭缓存，给出肯定的固定点与 standalone 摘要。只调用校验函数，不写出任何报告。

| 合成输入变化 | 结果 |
|---|---|
| `stages=[]` | 接受 |
| `stages` 只有一个父代不符的记录 | 接受 |
| 仅把校验器期望的候选改为另一值 | 拒绝 `incomplete fixed-point evidence` |

因此消费端核对候选、运行时、比较表和若干摘要标志，但并不独立确认分片链的完整性。这不说明正常生成器免除了代际比较，也不说明历史发布有误。建议对 `units` 单独要求三代、父子连续、每代单元集合与布局齐全、第 2/3 代摘要相同，并核对行内 `asm_equal/out_equal/rc_equal`。整机 L5 报告格式不同，不应强行共用分片结构。参见 [Gate 专项](../development/gate-review.md)。

## 4. Shared / ABI：物理形状通过，不等于逻辑契约全覆盖

从 [RuntimeCatalog](../../src/shared/runtime_abi.py) 逐项取签名，调用 [runtime_signatures](../../bootstrap/runtime_signatures.py) 的 `extract_signatures`、`check_signatures`、`check_layout`。Linux 宿主上，声明与当前定义的交集为 **1,039** 个符号，目录中的 **593** 个签名全部匹配。前者包括不要求作为逻辑 `call.rt` 暴露的函数，二者差值不能当作遗漏数。

- C 侧 `_Generic` 检查声明和定义的函数指针类型；到编译器签名一侧则归并为 `i/p/f/d/v` 等类别。类别一致不证明整数宽度、符号扩展、所有权、能否抛出或外部结构体的类合并规则。
- [布局常量](../../src/shared/runtime_layout.py) 的静态断言通过。只在内存把 `RT_ABI_VERSION`、`RT_FRAME_CFA`、`RT_LIST_DATA_OFFSET`、`RT_DYNAMIC_BYTES`、`RT_RC_RC_OFFSET` 分别加一，五次都按预期被拒绝。没有修改真实头文件。
- `pa_dict_try_get` 和 `pa_dict_try_get_str` 的物理签名均为 `ipip`，但逻辑 `arity=2`，最后一个物理参数为隐含回写地址。不能把 `len(signature)-1` 直接推广成所有 IR 的逻辑参数数。
- 建议维护三层独立断言：宿主声明与实现、逻辑操作与物理调用映射、各目标的寄存器与栈实参布局。第 1 节的错值与这里的全部通过并不矛盾。

## 5. M:N、Channel 与隔离模式

### 5.1 隔离诊断随实参写法变化

在 `PYADAMAS_VT_ISOLATE=1` 下，定义 `def f(v:list[int])->None: print(v)`，分别使用以下单独的语句：

```python
go f([1])       # O0 / O2: unsupported: isolated go cannot transfer list[int]
go f(v=[1])     # O0 / O2: 发射，含 call pa_vt_spawn
```

把类型和值换成 `str` 和 `"ok"`，现象相同；`int` 与 `3` 的两种写法均能发射。[vt_go](../../src/lower/vthread.py) 在绑定之前只遍历 `args:`，而关键字交给后续 `gen_call_bind`。导入模块函数还会在此检查前转入另一条路径，需单列回归，不能据此推断它也有相同表现。

[并发契约](mn-concurrency.md) 把此项描述为编译期拒绝已知堆值；本例的实际判定位于 Lower。[运行时](../../runtime/rt_vthread.c) 的 `pa_vt_spawn` 还调用 `vt_isolate_check_caps`，所以这里证明的是**编译期诊断不一致**，不是堆值已跨 M 传递。编译器和 C 端都按环境变量是否存在判断开关，关闭时应取消设置，不应假定字符串 `0` 等同于关闭。

建议在完成位置、关键字和默认参数绑定后，对最终捕获清单按相同类型规则检查一次；保留 `unknown` 的运行时检查。普通与导入调用、关键字重排和默认值应使用同一组正负例。

### 5.2 队列、挂起和回收：静态核查

- `q_link` 尾插，发送和接收从等待队列头移出。接收先取缓冲区头，再将等待发送者的值补到缓冲区；无缓冲时直接移交。通道锁在 `vt_block` 前释放。建议行为断言按单个发送者的顺序和总数建立，不把跨线程输出顺序写成固定期望。
- 多 M 的 `rq_push_at` 在目标 M 的锁内去重并通知；`rq_pop` 在弹出后增加 `vt_inflight`，正常调度先增加 `vt_busy` 再减少 `vt_inflight`。`vt_block` 会先检查是否已唤醒并清理多余队列项。应单测入等待队列、解锁、真正切换之间的唤醒，而不是只验证最终求和。
- `pa_vt_gc_may_collect` 区分静止、可停驻和未能停驻的路径；`pa_vt_gc_scan` 扫描非当前、非死亡 VT 的帧和临时栈。`pa_vt_shutdown` 等待 drain 后先静止工作线程，再清空跨 M 延迟释放。没有实测公平性、停驻超时率、吞吐或线程间交错；建议后续用 M=1/3/8 分别核对消息计数、结束通知、挂起帧根与退出状态。

## 6. LTO / PGO：区分初筛、证明和回退

### 6.1 LTO 对普通 import 和分组节点的识别不完整

[LTO](../../src/driver/lto.py) 在 `PYADAMAS_LTO=1` 下的 18 组选择对照为：两种 ABI × O0/O2/O3 × 常规链接、ASan 标志、仅编译。只有 SysV O2/O3 的常规链接组合激活。这里只把标志传给 `lto_activate`，没有运行 ASan 或链接。

以单个 `from m import f` 开头，调用 `lto_entry_source_module`：

| 追加内容 | 初筛返回 |
|---|---|
| 无 | `m` |
| 顶层 `from n import g` | 空，拒绝 |
| 顶层 `import n` | `m` |
| `if True:` 内的 `from n import g` | `m` |

[解析器](../../src/frontend/parser_methods2.py) 把普通导入写成 `Import n`，筛选器却检查 `Import(`；`lto_imports_walk` 只递归 `kids`，没有遍历 `groups`。用 [LTO 单测夹具](../../bootstrap/test_lto.py) 进一步隔离：保持单导入 IR，追加普通导入或分组导入的源码仍替换 3 处；在 IR 中再放一个 `import.module` 后替换 0 处。**这是刻意分离源码和 IR 的测试**，证明 IR 计数在该形状下有效，未证明自然源码错误内联。

建议统一使用语法节点类别和完整遍历，而不是匹配展示文本；保留 IR 对导入数量、写入唯一性、支配关系、异常和隐含回写的独立检查。入口重编译不能重复求值实参或抹掉导入初始化。

### 6.2 PGO 的强绑定依赖调用入口

[后端](../../src/backend/pgo.py) 的 CFG 标识包括函数名、块数、块内指令数及末指令和目标，不是源码内容摘要。用 [三块测试 IR](../../bootstrap/test_pgo.py) 与匹配 CFG，构造 `source old`、`opt 3`、SysV、计数 `10/0/10` 的内存档案，调用 `pgo_load_profile` 再调用 `pgo_validate_profile`：

| 计划预期来源 / 档位 | 结果 |
|---|---|
| 都为空 | 接受 |
| `expected / 3` | source mismatch |
| `old / 2` | opt mismatch |
| `old / 3` | 接受 |

[官方 PGO 工具](../../tools/pgo.py) 在训练和消费时传入来源与档位；直接只设置 profile 路径时不能宣称有同等保证。建议明确区分“完整绑定”与“仅 CFG 匹配”，在确认输出中记录实际校验项。错误档案被拒时仍应能正常编译；这里没有测量速度，也没有把布局偏好变化认定为语义错误。


## 7. 模块系统：两种图，两种不同的失败模式

### 7.1 普通模块缓存：内容摘要不是解析身份

通过 [cli_mod_resolve 与 cli_mod_deps_valid](../../src/driver/mod.py) 使用同一个内存文件表。导入者目录 `/app/sub`，模块名 `b`，未设置 stdlib。初始只有 `/app/b.py`，按生产格式存储该文件的内容摘要、制表符和路径。

| 步骤 | 当前重新解析结果 | 旧清单校验 |
|---|---|---|
| 初始 | `/app/b.py` | 有效 |
| 新增 `/app/sub/b.py`，保留原文件不变 | `/app/sub/b.py` | 仍有效 |
| 再修改老文件 | `/app/sub/b.py` | 无效 |

旧清单只复读旧路径。新文件改变了解析结果，即使它的内容不同，校验器也没有机会比较。这个反例不需要并发或空占位；只证明可复用判断与重新解析不一致，未跑真实链接。建议依赖清单保存导入者、逻辑名、已解析规范路径和编译时内容摘要，命中时在同一解析策略下重新求解。路径改变必须失效，不能仅凭下一轮闭包发布去更新旧对象的清单。

对照：手工图 `a → b → a` 能取得环路径 `[a,b,a]`；菱形 `a → {b,c} → d` 的闭包为 `[b,c,d]`，没有重复 d。普通模块链拒绝环，不能用下面自举图对惰性引用的容许反推普通导入也允许环。

### 7.2 自举图：调用别名没有传播到初始化依赖

使用 [现有测试的 bind](../../bootstrap/test_module_init.py)，三个逻辑模块按 `use, api, base` 的契约顺序输入。`api` 声明 `def get_limit(): return A+1` 并从 `base` 引用 A；`base` 定义 `A=41`；`use` 从 `api` 引用 `get_limit`。只替换 `use` 的初始化语句。

| 初始化形式 | 实际顺序 | 按该顺序在同一 Python 命名空间执行 |
|---|---|---|
| `B = get_limit()` | api → base → use | `B=42` |
| `read=get_limit; B=read()` | api → use → base | `NameError: A` |
| `def call(fn): return fn()` 后 `B=call(get_limit)` | api → use → base | `NameError: A` |
| `go()` 函数体内先给 `read` 赋别名再调用，模块执行 `B=go()` | api → use → base | `NameError: A` |

完整 AST 和 `_declarations` 精简 AST 各跑一次，四组结论相同。这里的 `go` 是合成的 CPython 函数名，不是虚拟线程语句。[module_graph](../../bootstrap/module_graph.py) 的 `InitScan.record` 记录调用目标拼写，`body_effects` 能解析直接嵌套函数，但不会把函数值赋别名或作为实参后继续追踪。`initializer_dependencies` 因此没有将 base 加入 use 的急切依赖。**这不是说当前 22 个规划单元已初始化失败**，也不是对任意用户 `import` 的实跑。

建议先支持同作用域、单赋值、不可重绑定的函数别名；初始化路径上还有不确定的高阶调用时，显式拒绝并标出原调用点，或要求声明依赖。不要遍历所有未调用函数体，否则会把纯声明的互相引用误报成初始化环。完整和精简两种树都应保留同样的正负例。

## 8. 验证范围与回归顺序

- 无落盘单测 **35 项通过**：[LTO](../../bootstrap/test_lto.py) 7、[PGO](../../bootstrap/test_pgo.py) 6、[初始化](../../bootstrap/test_module_init.py) 8、[机器契约](../../bootstrap/test_machine_contract.py) 8、[架构契约](../../bootstrap/test_arch_contracts.py) 6。使用 `python3.14 -BIS` 和 unittest，提前将 `pc_irfast_check._splice_code` 指向内存 `compile`。PGO 只选择方法名以 `test_pgo_changes_`、`test_eh_function_`、`test_multiple_branches_`、`test_parse_uint_`、`test_training_configuration_`、`test_default_analysis_` 开头的项，未执行写临时档案的测试。
- `cc -std=gnu11 -Wall -Wextra -Werror -fsyntax-only -I runtime runtime/rt_vthread.c runtime/rt_cffi.c` 通过。宿主 C 语法检查不能取代外部函数按值传递验收。
- 修复顺序：先做双向 C 按值回归和拒绝不支持的布局；再做“冷编、热编、修改依赖、失败后重试”与全新目录结果对照；随后补初始化顺序和隔离诊断；最后收紧报告证据和优化入口。真正修改源码后按项目规定验证分片并于合并前执行 `--merge`。自举代际证明需要另行选择完整固定点流程。

### 主要反例复核脚本

在仓库根目录用 `python3.14 -BIS -` 运行。所有编译输入和 `.cpya` 均在内存中；最后的 `exec` 只执行脚本内固定的三个微型 Python 模块。顺序为 FFI 字节宽度、隔离诊断、依赖重新解析、自举初始化。现象不是应固化为正确答案的断言。

```python
import io, sys, os
from unittest.mock import patch
sys.path.insert(0, "tools")
import pc_irfast_check as pc
pc._splice_code = lambda text: compile(text, "L5_splice.py", "exec")
ns = pc.load_ns()
class Sink(io.StringIO):
    def close(self): pass
def emit(src, level, decl=""):
    target = "x86_64-sysv"
    def read(path):
        return decl if path.endswith(".cpya") else src
    b = ns["BuildContext"](ns["OptOptions"]())
    b.set_level(str(level))
    b.target, b.link_closure, b.lower.exit_elide = target, 1, True
    b.verify_ir, b.parallel_lower, b.handoff = True, False, 1
    b.print_opt_summary = False
    ctx = ns["ModuleContext"](b, "")
    output = Sink()
    def sink(path, mode):
        assert (path,mode) == ("out.s","w")
        return output
    with patch.dict(ns, {"read_source": read, "open": sink,
                         "pc_worker_count": lambda *a: 1}):
        assert ns["pc_compile_file"](ctx, "input.py", "out.s", False) == 0
    return output.getvalue()

src = "cimport sample as c\nprint(c.consume(c.supply()))\n"
with patch.dict(ns, {"pymod_is_file": lambda p: p.endswith("sample.cpya")}):
    for count in range(1, 9):
        fields = "".join(f"    v{i}: uchar\n" for i in range(count))
        decl = "class Pair:\n" + fields + "def supply() -> Pair: pass\ndef consume(x: Pair) -> int: pass\n"
        for level in (0, 2):
            lines = emit(src, level, decl).splitlines()
            a = next(i for i, s in enumerate(lines) if s.strip() == "call supply")
            b = next(i for i, s in enumerate(lines) if s.strip() == "call consume")
            print(count, level, [s.strip() for s in lines[a:b] if "(%r11)" in s])

with patch.dict(os.environ, {"PYADAMAS_VT_ISOLATE":"1"}):
    for arg in ("[1]", "v=[1]"):
        src = "def f(v:list[int])->None:\n    print(v)\ngo f(" + arg + ")\n"
        try:
            print(arg, "call pa_vt_spawn" in emit(src, 2))
        except ValueError as err:
            print(arg, str(err))

files = {"/app/b.py": "v=1\n"}
with patch.object(os.path, "isfile", lambda p: p in files), \
     patch.object(os.path, "realpath", lambda p: p), \
     patch.dict(ns, {"open": lambda p,m: io.StringIO(files[p]), "read_source": files.__getitem__}):
    def resolve():
        return ns["cli_mod_resolve"]("/app/sub", "b", "")
    p = resolve()
    digest = ns["cli_hex64"](ns["cli_fnv_text"](files[p]))
    files["/cache/deps"] = digest + "\t" + p + "\n"
    for path in (None, "/app/sub/b.py", "/app/b.py"):
        if path:
            files[path] = "v=2\n"
        print(resolve(), ns["cli_mod_deps_valid"]("/cache/mod.s"))

sys.path.insert(0, "bootstrap")
from test_module_init import bind
for stmt in ("B = get_limit()", "read = get_limit\nB = read()"):
    modules = {"use":stmt+"\n", "api":"def get_limit(): return A+1\n", "base":"A=41\n"}
    imports = {"use":{"api":"get_limit"}, "api":{"base":"A"}, "base":{}}
    for stripped in (False, True):
        order = bind(modules, imports, stripped=stripped)
        env = {}
        try:
            for name in order:
                exec(modules[name], env)
            print(order, env["B"])
        except NameError as err:
            print(order, err)
```
