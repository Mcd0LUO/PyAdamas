# P2 专项审计：标准库、工具链与交付契约

> **整改记录（0.954.0）**：下文保留审计时的复现结果。已修复 [标准库极值与回调](../../bootstrap/test_library_edges.py)、
> [省略参数与显式值](../../bootstrap/test_native_presence.py)、拒绝测试判据、Windows 逐行报告及[发布标签绑定](../../bootstrap/test_release_contract.py)。
> 两平台解包检查新增 `calendar` 和 `urllib.parse`；旧前端脚本在选项不受支持时停止。
> 包示例、请求开关隔离、编辑器位置单位及测试说明已修订。性能记录仍为原始模型测量，非本次发版性能承诺。

## 结论和范围

| 专项 | 已验证的结论 | 验证边界 |
|---|---|---|
| 标准库 | 有限输入可令标准差变成零或报非有限数错误；日历部分非法值被接受；归并重复调用 key | CPython 加载项目标准库源码，与宿主同名模块对照；另核验项目发射入口 |
| 标准库签名 | 单参/双参 `log`、时间和随机种子共用带内哨兵；部分参数种类或名字漂移 | 项目 Lower IR、两档汇编、C 实现和声明表交叉验证 |
| CI 与发布 | 手工发布的目标标签没有同时用于两平台检出；Windows 发布前验收少于专门门禁 | 工作流、打包和验收脚本静态检查，未发布 |
| 编译速度与内存 | 记录了三种规模、三个优化档的同进程成本基线 | CPython 下的编译器模型，不是原生编译器耗时或 RSS |
| 开发工具 | 拒绝测试可把异常退出当成功，第二阶段不符时丢失结果；Windows 报告未逐行验证 | 合成进程返回值和报告调用真实判据，不代表真实 CI 已经漏过失败 |
| 文档一致性 | 当前选例数和旧基线命令均有变化 | 实际选例、CLI 参数解析、源码接口核查 |
| 包管理 | 指南模块示例与路径规范冲突，参数状态有进程级生命周期 | 内存清单与解析器，不涉及联网、缓存写入或包发布 |
| 编辑器 / LSP | 文档中的检查开关已不被当前入口接受；JSON 位置不是 UTF-16 偏移 | 只核查本仓库的编译器侧契约，未访问独立 LSP 仓库，不能给客户端实现下结论 |

**基线。** Linux x86_64，Intel Xeon Gold 6252 @ 2.10 GHz，CPython 3.14.4，HEAD `6a58d3e2` 加工作树改动。按 [P0 审计](p0-review.md) 的排序路径、零字节、原始内容、零字节方式，记录 SHA-256 前 16 位。数量表示输入范围，不表示逐一完成运行时验收。

| 文件集合 | 数量 | 指纹 |
|---|---:|---|
| `stdlib/**/*.py` | 57 | `72ec7a199f287e0d` |
| `stdlib/sigs/**/*.pysig` | 11 | `b89d331244d4e857` |
| `src/**/*.py` | 199 | `b1501c8b51492381` |
| `src/lower/native*.py` | 3 | `f03d264d21cbbcf8` |
| `tools/*.py` | 73 | `247fe03b68e8b47e` |
| `.github/workflows/*.yml` | 2 | `25bae42086c753e8` |
| `src/driver/pkg*.py` | 3 | `cc40a949f0e23f99` |

**方法。** “源码差分”指在 `python3.14 -BIS` 下先导入宿主库，再用 `runpy.run_path` 单独加载项目同名文件；其依赖仍为宿主实现。“发射”使用 [P0 内存探针](p0-review.md) 的 `pc_compile_file`，目标为 x86_64 SysV，IR 验证开启。涉及 Python 标准库文件时设置 `b.lower.stdlib` 为仓库 `stdlib` 绝对路径，仅允许依赖从该目录读取，汇编写入 `StringIO`。没有生成或运行目标二进制，没有跑 Gate、ASan、真实 CI 和发行流程。

## 1. 标准库语义

### 1.1 定向错值和异常

| 输入 | 项目源码在 CPython 下的结果 | CPython 3.14.4 标准库 |
|---|---|---|
| `statistics.pstdev([1e-200, -1e-200])` | `0.0` | `1e-200` |
| `statistics.stdev([1e200, -1e200])` | `ValueError: inf or nan encountered in data` | `1.414213562373095e+200` |
| `statistics.mean([1e308, 1e308])` | `OverflowError: intermediate overflow in fsum` | `1e308` |
| `calendar.timegm((2024,13,1,0,0,0))` | `1735689600` | `ValueError` |
| `calendar.timegm((2024,0,1,0,0,0))` | `1701388800` | `ValueError` |
| `bisect_left([1,3],9,0,4)` 或 `bisect_right` | `2` | `IndexError` |

[statistics](../../stdlib/statistics.py) 的 `_ss` 先做 `d*d`，再求和、除、开方。输入全是有限数，平方时却可能已下溢或上溢；最后才检查非有限数无法恢复信息。`mean` 也可能在除以样本数之前就让和溢出。`rt_math.c` 对有限加数产生无穷的中间和也有显式异常分支。这几项与源码已经说明的末位舍入偏差不同。建议把标准差与方差的中间表示分开，针对极值使用带尺度的中心化平方和，回归覆盖全零、极小、极大、同号大数和异号抵消。

[calendar](../../stdlib/calendar.py) 的 `timegm` 未像 `weekday` 那样先校验月份，直接进入带取模的日期算法。应先核实年、月语义，不要连允许进位的日也一并禁止：`(2024,1,32,0,0,0)` 两边都得到 `1706745600`。年份 0 和 10000 在宿主也被拒绝，但项目文件只承诺 1–9999 年，另计为范围边界。[bisect](../../stdlib/bisect.py) 则在搜索前把超界 `hi` 截到列表长度。若保留此策略，应写明与宿主的区别；并非所有 `hi` 过大的输入在 CPython 上都一定索引越界。

### 1.2 输出相同，回调却多执行了一倍

对 [heapq.merge](../../stdlib/heapq.py) 归并 `[1,2,3]` 和 `[10,11]`，`key` 记录实参后返回它，完整消费结果。两边都得到 `[1,2,3,10,11]`，但调用轨迹分别为：

```text
项目源码  1, 10, 2, 10, 3, 10, 10, 11
CPython   1, 10, 2, 3
```

项目每轮扫描各列表头并重新求键，未前进的元素会重复产生副作用；最后只剩一个输入也继续求键。项目已经声明返回列表而非生成器，但本例把宿主结果也消费到底，差异不能仅归因于惰性。建议缓存每个活动列表头的键，只在替换头部时重新计算；余下一路直接追加。将比较键的调用次数、稳定顺序与输出一起验收。

### 1.3 有限域对照

附录脚本逐次比较返回值，或异常类名与消息。合计 **20,977 组**，其中 **108 组**不一致，全部来自 `shlex.split` 的同一类错误消息。上文额外构造的极值不计入这组统计。

| 模块与操作 | 样本数 | 不一致 |
|---|---:|---:|
| [calendar.monthrange](../../stdlib/calendar.py) | 180 | 0 |
| [string.capwords](../../stdlib/string.py) | 341 | 0 |
| [textwrap.wrap](../../stdlib/textwrap.py) | 15,624 | 0 |
| [shlex.split](../../stdlib/shlex.py) | 3,110 | 108 |
| [bisect.bisect_left](../../stdlib/bisect.py)，合法上下界 | 90 | 0 |
| [heapq.nlargest](../../stdlib/heapq.py)，含同绝对值 | 1,280 | 0 |
| [statistics.quantiles](../../stdlib/statistics.py) | 32 | 0 |
| [fnmatch.fnmatchcase](../../stdlib/fnmatch.py)，普通模式 | 320 | 0 |

`shlex` 的最小输入为双引号后紧跟反斜杠并到达末尾。两边都报 `ValueError`，项目是 `No closing quotation`，宿主是 `No escaped character`。另测 `fnmatchcase("a", "[z-a]")` 和否定形式：在宿主 `re` 下，项目生成的模式触发 `PatternError`，宿主 fnmatch 返回 False / True。这里依赖具体正则引擎，**不据此宣称项目原生引擎也抛同样的异常**。

对上述八个模块分别用对应模块名创建 `ModuleContext`，O0/O2 共 16 次模块本体发射均成功。另用统计、日期、二分、带 key 的归并、TextWrapper、Template 等 7 个入口做 14 次发射，均成功。验证了编译可达性，不把源码差分数量说成原生行为通过数。

## 2. 签名不只是参数类型和个数

### 2.1 带内哨兵抹掉“是否提供参数”

**可直接从源码追到错误运行分支的样例：**

```python
import math
print(math.log(8.0))
print(math.log(8.0, 0.0))
```

分别编译两条调用。[声明](../../stdlib/sigs/math.pysig) 与 [Lower 表](../../src/lower/native.py) 都把省略底数编码成 `0.0`。两种写法得到相同的 `const.float 8`、`const.float 0`、`call.rt pa_math_log_base`，O0/O2 均调用同一符号。`rt_math.c` 在 `base == 0.0` 时返回 `log(x)`。CPython 单参值为 `2.0794415416798357`，显式零底数则抛 `ValueError`；底数 2 的对照为 `3.0`。[旧用例](../../tests/run/math_log_base.py) 已提到零哨兵，但未验证显式零。

另有两处相同的建模问题：

- [时间声明](../../stdlib/sigs/time.pysig) 对 `gmtime` / `localtime` 缺参补 `-1e300`，原 C 分支 `runtime/rt_time.c`（已退役，现见 [runtime/selfhost/time_finish.py](../../runtime/selfhost/time_finish.py)）对所有 `secs <= -1e299` 都读取当前时间。显式 `-1e299`、`-1e300` 在宿主均抛 `OverflowError`，项目两档均发射。用 `t = time.gmtime(...)` 隔离调用，直接打印 `struct_time` 会先触发独立的不支持诊断。
- [随机数声明](../../stdlib/sigs/random.pysig) 的 `seed` 缺参填 `INT64_MIN`。直接传 `-9223372036854775808` 两档均报 `u64 -> int`，等值表达式 `-9223372036854775807-1` 却可发射，O2 与无参一样把最小有符号字传给 `pa_random_gseed`。原 C 实现 `runtime/rt_random.c`（已退役，现见 [runtime/selfhost/random_mod.py](../../runtime/selfhost/random_mod.py)）转入按时间初始化的路径。这里没有采样或比较随机序列。

建议在调用绑定阶段保留实参存在位，或针对无参、单参使用独立入口。不可简单把哨兵改成另一个合法数。回归应按省略、显式字面量、等值表达式、局部变量和异常类型分组。

### 2.2 声明表、Lower 和 C 定义的覆盖边界

- 对 `stdlib/sigs/**/*.pysig` 用 `ast.parse` 统计，11 份文件有 173 个顶层函数名、8 个类、68 个直接方法和 44 个顶层注解赋值。`MOD_FUNCS` 有 164 行、162 个不同 C 符号。按模块全名和成员名与顶层函数相交得到 161 项。仅声明侧有 12 项，包含专门处理的 `os.path.join`、部分 random 函数、`re.purge` 和 sys 成员；仅表侧有 `dylib.load/close` 与 `os._environ_unset`。不能按集合相减直接统计缺失 API。
- 用 [C 声明提取器](../../bootstrap/runtime_signatures.py) 的预处理与定义匹配规则扫描宿主 `rt_*.c`，所有 162 个符号都能找到定义。交集里排除变参 `time.strftime`，余下 160 项定长位置参数数与定义一致。仅 124 个交集项同时进入提取器的“头文件声明与定义交集”；这与“存在 C 定义”是不同问题。
- `MOD_FUNCS` 的 164 行里仅 8 行（7 个不同符号）命中 [RuntimeCatalog](../../src/shared/runtime_abi.py)。目录未登记时有保守路径，不能据此判定调用无效；但 [P1 的 593 项签名检查](p1-review.md) 也不能代替该表的验收。应分开记录符号存在、参数类别、返回转换、所有权和手写适配。
- [绑定器](../../src/lower/native2.py) 有 21 行关键字名字表。`os.path.isdir` 的 [声明](../../stdlib/sigs/os/path.pysig) 名为 `path`，实际绑定名为 `s`。项目两档与本机 CPython 均接受 `s="."` 且拒绝 `path="."`，应先修正声明而不是改坏实现。相反，`math.isclose(1.0,1.1,0.2)` 在项目两档发射，宿主因第三个实参必须是关键字而拒绝；`rel_tol=0.2` 两边都接受，重复绑定 `a` 两边都拒绝。
- `mod_csv` 按逗号切分 `tuple[int, ...]` 会误计参数数，但 `time.mktime` 和 `strftime` 有手写分支；合法九元组的 `mktime` 两档均可发射。本轮没有把这个表格解析现象报成用户程序失败。

建议将位置专用、关键字专用、可省略、默认值和手写适配理由纳入统一的可比较记录。仅更新 `.pysig` 并不能从现有证据保证对应 Lower 表、调用特例和 C 实现自动同步。

## 3. CI 与发布：验证哪一个提交，发布哪一个标签

[发布工作流](../../.github/workflows/release.yml) 同时支持推送 `v*` 和手工选择 `inputs.tag`。手工参数只出现在发布步骤的 `tag_name`，Linux 检出只设置 `fetch-depth: 0`，Windows 检出没有指定 `ref`。因此，若触发工作流所选分支与填写的既有标签指向不同提交，步骤本身没有保证打包的是那个标签的代码。两个包都能通过自身校验，仍可能与发布版本不对应。这里是控制流审查，没有实际触发发布，也没有核验历史归档。

建议先统一解析目标标签对应的提交，把同一提交传给两端检出；记录请求标签、实际提交、编译器版本和产物摘要，发布前同时核对。手工触发加入“工作流分支与指定标签不同”的拒绝或正确检出用例。

| 链路 | 当前可核实步骤 | 不能据此断言 |
|---|---|---|
| Linux 发布 | `build/rel`，同目录 `--release --no-build`，再运行 [Linux 打包](../../tools/make_release.sh) | 归档已验证所有可选标准库依赖 |
| Windows 发布 | CTest、`win_smoke`、[Windows 打包](../../tools/make_release_win.py) | 等同于完整 `--win64`；发布作业未调用全量双档语料或固定点脚本 |
| [日常 CI](../../.github/workflows/selfhost.yml) | Linux merge 与专项检查；Windows 另调用 `verify_win64.py`；还有交叉目标检查 | PR 上的单独固定点检查已绑定当前发布的 Windows 归档 |

两份打包脚本都检查构建清单中的编译器摘要、解包后运行 O0/O2 的 `math.sqrt(81.0)` 并对照 `9.0`。这是必要的加载与链接冒烟，但 `math` 是原生模块。建议额外从解包目录导入一个随包分发的纯源码模块和一个嵌套包；明确 Windows 发布是有意采用较轻策略，还是需要补齐 [Windows 验收](../development/testing.md)。另建议 Linux 发布显式选择项目要求的 Python 3.14+，目前没有与 Windows 的 `setup-python` 对等的版本步骤。

## 4. 编译时间与内存：可重复的模型测量

在上文机器上用 [P0 探针](p0-review.md) 的 `emit`，仅一个进程和一个编译 worker，命名空间已加载，每次使用新的上下文。生成 N 个带条件分支的整数函数，末尾调用最后一个函数。每格预热一次，另测 5 次，`gc.collect()` 在计时前；表中为 `perf_counter_ns` 中位数。再单独执行一次 `tracemalloc` 取 Python 跟踪分配峰值，所有重复的汇编与该格预热结果逐字符一致。

| N / 源码 ASCII 字节 | O0：ms / MiB | O2：ms / MiB | O3：ms / MiB | 汇编字节 O0 / O2 / O3 |
|---|---:|---:|---:|---:|
| 8 / 533 | 285.39 / 0.72 | 344.87 / 0.74 | 294.93 / 0.74 | 32,843 / 30,924 / 30,924 |
| 32 / 2,138 | 319.36 / 2.17 | 383.38 / 2.22 | 377.03 / 2.22 | 108,228 / 100,551 / 100,551 |
| 128 / 8,627 | 961.54 / 7.75 | 1,957.51 / 8.20 | 1,370.22 / 8.20 | 413,104 / 382,388 / 382,388 |

测量不含启动、加载分片、汇编、链接、模块闭包或生成程序的执行；峰值不含开始跟踪前已加载的对象和原生分配，**不是进程 RSS**。未绑定专用核，没有交错随机化档位。最后一行不能用来证明 O3 快于 O2；输出长度相同也不是两档二进制相同。后续应先在相同输入下拆分解析、Lower、优化、发射的时间，再以固定候选和相同并行度复测原生峰值 RSS。

复核生成器和计时循环，接在 P0 的 `emit` 定义后（无需运行 P0 的其他矩阵）：

```python
from time import perf_counter_ns
from statistics import median
import gc,tracemalloc,hashlib
target="x86_64-sysv"
for n in (8,32,128):
    src="".join(f"def f{i}(x:int)->int:\n    if x<0:\n        return -x\n    return x+{i}\n" for i in range(n))+f"print(f{n-1}(3))\n"
    for lev in (0,2,3):
        expected=emit(src,lev);ts=[]
        for _ in range(5):
            gc.collect();start=perf_counter_ns();out=emit(src,lev);ts.append((perf_counter_ns()-start)/1e6);assert out==expected
        gc.collect();tracemalloc.start();out=emit(src,lev);peak=tracemalloc.get_traced_memory()[1];tracemalloc.stop();assert out==expected
        print(n,len(src),lev,round(median(ts),2),round(peak/1048576,2),len(out.encode()))
```

## 5. 开发工具：失败判据应独立于输出文本

### 5.1 拒绝测试能把超时或失败当成正确拒绝

[compile_suite](../../tools/compile_suite.py) 的 `run_cmd` 把超时映射为 124，保留已捕获文本；`check_diag` 只检查退出码是否非零以及输出是否含期望字串。替换 `run_cmd` 返回值，不启动进程，使用非空期望串 `expected`。

| 输入 | `check_diag` 实际状态 |
|---|---|
| rc=1，含预期文本 | `ok` |
| rc=124，含预期文本 | `ok` |
| rc=-6，含预期文本 | `ok` |
| rc=0，含预期文本 | `accepted` |
| rc=1，只有其他文本 | `wrong_diagnostic` |

`run_unsupported_case` 还有独立问题：若 check 正确拒绝，build 给出 `wrong_diagnostic`，最终却仍返回第一次的 `ok`；只有 build 成功接受时才转成 `accepted_build`。用两次受控返回值和空的目录上下文复现。总计按 `state != "ok"` 汇总，不能指望汇总层还原已经被丢掉的第二步。

建议首先保留正常完成、超时、信号、启动失败和普通拒绝五种状态。仅在正常的编译拒绝码范围中匹配诊断，要求非空期望，分阶段记录结果及耗时；任一阶段异常都失败。若策略只要求 build 拒绝而不要求同一文本，也应明确写出，不能隐去崩溃或超时。

### 5.2 Windows 报告的一致性复核

对 [win_corpus.verify_report](../../tools/win_corpus.py) 传入一个文件的合成报告，候选、运行时、目标、O2、成员列表均一致，`selected=1`、`totals={"ok":1}`。依次给该行正常状态、`state=failed`、`opt=0`、没有 `state`，四次都接受。验证器检查汇总和跳过原因，但不逐行重算状态和档位。

正常生产者会从行构造 Counter 并按失败数返回非零，[Windows Gate](../../bootstrap/gate.py) 也先检查子进程成功。本实验只证明**报告独立复核不足**，不是证明真实失败一定能通过门禁。建议对每行的状态、档位、返回码和跳过原因先校验，再将重建的汇总与声明比较；和 [Gate 评审](../development/gate-review.md) 中的其他通道分开验证。

### 5.3 快速选例

在内存解析 [dev.py](../../tools/dev.py) 并去掉最后的 `sys.exit(main(...))` 以避免运行命令。`select_cases(["stdlib/sigs/math.pysig"])` 返回空；同一路径的 `affected` 建议 `--release`。对 `src/lower/native2.py` 只选出 `short_circuit_mixed_operands.py`。签名改动没有廉价而有针对性的预检。建议以模块名和实际绑定规则关联调用案例，把手写特例列为补充映射。`focus` 没有选例时返回 2，不算测试成功。

另跑 `python3.14 -BIS tools/table_suite.py --check-manifest`，当前 [P0 索引](../../tests/table/manifest.json) 275 项通过结构检查；`bash -n tools/make_release.sh` 通过。前者不是执行 275 个程序，后者也不是实际打包。

## 6. 文档和实现的差异

| 文档或入口 | 当前证据 | 建议 |
|---|---|---|
| [测试说明](../development/testing.md) 的 merge 核心 245 | [select_cases](../../tools/selfhost_standalone.py) 当前 `REQUIRED=244`，`EXTRA=10`，默认 254；全量 969 个直接语料加 10 个额外项为 979。两组均无缺失文件或重名 | 用选择函数生成计数；不要把这次快照当永久常量 |
| Windows “两代”和“三代”同时出现 | [verify_win64](../../bootstrap/verify_win64.py) 将输入候选记为 stage1，新建 2、3 两代，再比较两代的源码、对象和二进制 | 写成“一个候选加两次重建，比较 stage2 与 stage3” |
| [兼容性表](../reference/compatibility.md) 称无 TextWrapper，string 仅常量与 capwords | [textwrap](../../stdlib/textwrap.py) 和 [string](../../stdlib/string.py) 已有对应类，`TextWrapper(width=3).wrap(...)`、`Template("$x").substitute(x="hello")` 两档入口均发射 | 按可用构造器、方法和未覆盖选项更新，不直接承诺全兼容 |
| [旧前端基线](../../tools/frontend_baseline.sh) 及兼容性页重现命令 | `--syntax`、`--no-imports`、`--lenient-names`、`--imports` 都被当前 `check` 的选项处理器拒绝，且脚本默认指向旧 `build/lead` | 标记为旧版历史数据；先校验选项支持再计数，不能把命令错误解释成整个标准库不受支持 |

## 7. 包管理：核查清单到锁文件的本地契约

[包指南](../guide/packages.md) 的 `[modules]` 示例写 `myutil = "util"`。[路径规范](../../src/driver/pkg.py) 必须以 `.py` 结尾。在内存固定包名 `myapp`、版本 `0.1.0`，将 `isfile` 模拟为真，依次执行 `pkg_parse_manifest → PkgResolver.pkg_resolve_all → pkg_finish → pkg_render_lock`。为隔离模块映射，不引入网络或路径依赖。

- `myutil = "util"` 报 `must end with .py: util`；换成 `"util.py"` 后得到 `map myutil myapp "util.py"`。应把指南例子改成文件名，并说明它是当前包提供的源文件，不是依赖别名。
- `math = "math.py"` 因标准库保留名被拒绝；重复声明模块名被拒绝。交换 `a`、`z` 两个声明的次序，输出始终按 a、z 排列。这里没有验证真实文件存在性、远端版本或下载缓存。
- [参数过滤](../../src/driver/pkg_io.py) 对 `run demo.py --offline` 保留源文件后的程序参数，符合边界。随后在同一个 Python 命名空间依次过滤 `check --locked --offline demo.py` 和 `check demo.py`，两个全局状态在第二次仍为 1。只证明复用过滤器时有状态残留，普通独立 CLI 进程不共享这些变量。若新增常驻或嵌入式入口，应让 flags 属于请求对象。

## 8. 编辑器 / LSP：只审编译器公开接口

[兼容性说明](../reference/compatibility.md) 建议编辑器显式传 `check --imports`。当前 [CLI](../../src/driver/cli.py) 在创建临时目录之前就返回 2 和 `unknown option`；`--diagnostics=json` 则能通过参数解析。实验拦截 `cli_tmp_dir` 作为停止点，未运行完整 check。**不能把旧开关的失败解释成用户文件有语义错误。**

[诊断生成](../../src/driver/diagnostics.py) 通过 `json_line` 输出位置。[生产词法器](../../src/frontend/parser.py) 的列是 `pos - line_begin + 1`。对 `x = "a" + )` 分别把 a 换成 `中`、`😀`，用 `pc_parse_located` 获取失败位置并反序列化 JSON，三次均为第 1 行、第 11 至 12 列。若消费端协商 UTF-16，右括号前缀实际对应的零基偏移依次为 10、10、11，不能仅把列减一。建议在协议转换层按当次源文本和协商的编码换算，另测多行、空 range 与未保存缓冲区。

受仓库指令限制，未读取、运行或改变独立的 pya-lsp 项目；未验证其是否已做编码转换、使用哪些开关，或请求取消、增量同步等客户端行为。该部分不能记作独立 LSP 实现审计。

## 附录：有限输入差分脚本

在项目根目录用 `python3.14 -BIS -` 运行。普通模式和合法边界是对照组；正文中极端数值、无效范围、回调轨迹均为独立实验。

```python
import itertools,statistics,textwrap,calendar,string,heapq,bisect,shlex,fnmatch,runpy
def val(f,*args,**kw):
    try:return f(*args,**kw)
    except Exception as e:return (type(e).__name__,str(e))
def compare(lib,fn,calls):
    f=runpy.run_path("stdlib/"+lib.__name__+".py")[fn];g=getattr(lib,fn);diff=[];n=0
    for args,kwargs in calls:
        n+=1; a=val(f,*args,**kwargs);b=val(g,*args,**kwargs)
        if a!=b:diff.append((args,kwargs,a,b))
    print(lib.__name__,fn,n,len(diff),str(diff[:2])[:270])
def words(chars,n):
    for i in range(n+1):
        for t in itertools.product(chars,repeat=i): yield "".join(t)
compare(calendar,"monthrange",(((y,m),{}) for y in (-800,-400,-100,-1,0,1,4,100,400,1582,1900,2000,2024,9999,10000) for m in range(1,13)))
compare(string,"capwords",(((w,),{}) for w in words("aB \t",4)))
compare(textwrap,"wrap",(((w,),{"width":k}) for w in words("ab- .",5) for k in (1,2,3,5)))
compare(shlex,"split",(((w,),{"comments":c}) for w in words("a "+chr(34)+chr(39)+chr(92)+"#",4) for c in (False,True)))
compare(bisect,"bisect_left",((([1,2,2,4],v,l,h),{}) for v in range(6) for l in range(5) for h in range(l,5)))
compare(heapq,"nlargest",(((n,list(k)),{"key":abs}) for n in range(5) for k in itertools.product((-2,-1,1,2),repeat=4)))
compare(statistics,"quantiles",(((list(k),),{"n":n,"method":m}) for k in ((1.,),(1.,2.),(-1.,0.,2.),(1.,3.,3.,5.)) for n in (1,2,4,10) for m in ("inclusive","exclusive")))
compare(fnmatch,"fnmatchcase",(((w,p),{}) for w in words("ab.",3) for p in ("*","?","a*","[ab]","[!a]","[a-b]","*.*","a??")))
```
