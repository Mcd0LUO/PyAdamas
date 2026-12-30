# 16-stdlib-a 审计报告（标准库 A：文本/数据/通用工具）

- 审计人：第 16 路（stdlib A）
- 日期：2026-12-30
- 范围：`D:\code\py\PyAdamas\stdlib\` 下 `argparse.py configparser.py csv.py calendar.py textwrap.py string.py pprint.py decimal.py fractions.py statistics.py traceback.py difflib.py shlex.py fnmatch.py glob.py copy.py dataclasses.py enum.py typing.py abc.py codecs.py contextlib.py functools.py itertools.py heapq.py bisect.py collections/__init__.py collections/abc.py __future__.py`
- 方法：以磁盘当前工作树为准做静态阅读（当前树有未提交改动）；对关键边界用宿主 **CPython 3.13.16 (win32)** 做了只读 oracle 比对（临时脚本写在系统 temp，已删除）。**未编译/运行 PyAdamas 本体**（遵循只读与 gate 成本约束），故“PyAdamas 实际行为”均为源码推断，运行时内建（如 `sys.exc_info`、`__pa_tb_frames`、`__pa_any_items`）可能改变个别结论，已在“待验证”列出。
- 总体结论：**未发现 P0（静默错误结果/安全/死循环）**；**P1 2 项**（Windows 下 `fnmatch` 大小写与分隔符归一化缺失、`statistics.mode/multimode` 最坏 O(n²)）；**P2 8 项**、**P3 3 项**。数值舍入核心、日期序数公式、csv 空行/续行、configparser 插值深度与布尔解析、heapq 堆操作、`glob` 的 `**`/隐藏文件/盘符与 UNC 主路径等，经阅读与抽样实测与 CPython 一致或仅有文档已声明的裁剪。

> 严重度判定参照 BRIEF：P1 含“明确功能缺陷/异常类型不符/性能退化到不可用”，P2 为边界、错误处理、健壮性与性能退化，P3 为低风险偏差或依赖产品决策的兼容项。

---

## 一、发现

### F-01【P1｜置信度：高（代码事实）；是否算缺陷取决于是否有意做跨平台统一】`fnmatch.fnmatch` 在 Windows 未做 `normcase`，大小写/分隔符匹配与 CPython 不同

- 位置：`stdlib/fnmatch.py:110-112`（`fnmatch` 直接 `return fnmatchcase(name, pat)`）；`fnmatchcase` 为大小写敏感的正则实现。
- 触发：Windows（`os.name == "nt"`）上：
  - `fnmatch.fnmatch("FOO.TXT", "*.txt")` CPython 返回 `True`，本实现返回 `False`（已在宿主 CPython 实测 `True`）。
  - 模式或名称中的 `/` 与 `\` 不会被归一（CPython `fnmatch` 先对两者做 `os.path.normcase`，Windows 下小写化并把 `/` 转成 `\`）。
- CPython 行为：`fnmatch.fnmatch(name, pat) == fnmatchcase(os.path.normcase(name), os.path.normcase(pat))`。
- 影响：在 Windows 原生目标上，基于 `fnmatch.fnmatch` 的文件选择/过滤可能**静默漏匹配**（例如后缀 `.TXT`、目录分隔符差异）。`glob.py` 是自行按 `/` 切分、且文件头明确声明“不做大小写折叠”，属于**有意的跨平台设计**；但 `fnmatch.py` 模块头只声称“match results agree with CPython”，未声明大小写敏感，二者口径不一致，更像移植遗漏。
- 建议：二选一。
  1. 若要对齐 CPython：在 `fnmatch()` 内按 `os.name`/平台做 `normcase`（小写 + `/`→`\`），或复用 `os.path.normcase`；
  2. 若产品明确要求跨平台大小写敏感（与 `glob` 一致）：在 `fnmatch.py` 文档字符串显式声明该偏差，并加回归测试锁定，避免被当作 bug 反复排查。
- 备注：`glob` 的路径安全（`..`、绝对路径、盘符 `C:`、UNC `\\server\share`）是把分段交给 `os.path.join/listdir`，未做沙箱限制，与 CPython 一致；本审计不涉及 tar/解压路径穿越。

### F-02【P1｜置信度：高】`statistics.mode` / `multimode` 为双重循环计数，最坏 O(n²)，大数据集可到“不可用”

- 位置：`stdlib/statistics.py:421-438`（`mode` 对每个元素再线性扫描全部数据计数）、`stdlib/statistics.py:439` 起（`multimode` 同样基于唯一值×数据的嵌套扫描）。
- 触发：`mode([... 大量互不相同的 int ...])`，n=1e5 时约 1e10 次 Python 层 `==` 比较。CPython 用 `Counter`（O(n) 哈希计数）。
- 影响：纯计算耗时/超时；结果本身在“首个达到最大频次”的平局规则上与 CPython 一致（严格 `c > best_count` 保证最早出现者胜出，已用 `[2,2,1,1]` 实测 CPython 得 `2`），故**不是正确性问题，是性能退化**。
- 建议：用字典计数（`dict[int,int]`）一次遍历，再按“频次最大、首次出现”选择；若运行时对 `dict` 整型键的支持有约束，可至少先用 `sorted`（O(n log n)）+ 线性游程计数。`multimode` 同理。

### F-03【P2｜置信度：高】`copy.deepcopy` 不记忆元组，且未深拷贝 `frozenset`，破坏“共享引用/可变成员”保证

- 位置：`stdlib/copy.py:40-82`。`list/dict/set` 分支都在递归前 `memo[key]=...`，但 `tuple` 分支（`71-81`）既不在入口查 `memo`，也不在返回前写入 `memo`；`frozenset` 没有独立分支，落到 `82 return x` 原样返回。
- 触发：
  - 共享同一元组：`a=([1],)`、`root=(a,a)`，`c=deepcopy(root)` 后 CPython `c[0] is c[1]` 为 `True`（宿主实测），本实现两次递归生成不同元组，`c[0] is c[1]` 为 `False`。
  - `frozenset` 内含可变但可哈希的自定义对象时，深拷贝会共享这些成员（`return x` 连元素都不复制）。
- 影响：结构化值的 `==` 通常仍相等，但依赖对象同一性/共享环（如“复制后修改一处应反映到别名”）的代码会得到不同对象图；`copy.py` 文件头却写着“keeps an id-to-new-object memo, so self-references and shared sub-structures are preserved”，与元组/`frozenset` 实际行为不符。另外 list/dict/set 的**子类**会被重建为基类（如 `list` 子类 → `list`），与 CPython 的类型保留也有差距（文件头未明确声明该子类丢失）。
- 建议：
  - 元组在确定“发生改变”并构造新元组后 `memo[id(x)] = out`（注意 CPython 对“全不可变且无改变”的元组直接返回原对象，可保持现有短路）；
  - 增加 `frozenset` 分支：递归复制元素后用 `frozenset(...)` 重建并写入 memo；
  - 子类场景评估是否需要 `__copy__`/`__deepcopy__` 协议或 `type(x)` 重建；若不做，应在文件头明确“不保留内建容器子类、不支持自定义拷贝协议”。

### F-04【P2｜置信度：高】`heapq.nlargest/nsmallest` 的带 `key` 路径是插入排序，O(n²)

- 位置：`stdlib/heapq.py:201-241`（`_keyed` 与 `nlargest` 键控分支：逐元素在有序结果列表中线性找位并 `list.insert`），`nsmallest`（`243` 起）同构。
- 触发：`n` 取较大值且传入 `key=`，例如对上万条记录求前若干大；`list.insert` 每次 O(n) 位移，整体 O(n²)。CPython 走堆（O(n log n)），且在 `n >= len(iterable)` 时直接排序。
- 影响：大数据集明显变慢；键控相等时的稳定性与 CPython 一致（仅严格 `>`/`<` 才移动，等键保持原序），**无数值错误**。无 `key` 路径使用 `sorted`，不受影响。
- 建议：用大小为 `n` 的堆维护 `(key, 序号, 元素)`，或在 `n` 接近长度时直接排序；注意保留稳定排序（CPython 用序号打破平局）。

### F-05【P2｜置信度：高】`string.capwords` 逐词字符串拼接，O(n²) 分配

- 位置：`stdlib/string.py:237-252`，循环内 `out = out + joiner + word`（约 `250` 行）。
- 触发：长文本、大量单词时重复生成越来越长的不可变字符串。同仓库 `textwrap._expand_tabs/_replace_ws` 已特意改用 `list` + 单次 `join` 并注释了相同问题，说明此处是遗漏而非有意。
- 建议：`parts=[]` 收集后 `return joiner.join(parts)`（分隔符为 `None` 时用 `" "`，与 `str.split()`/CPython 一致）。语义本身（`sep=""` 时 `split("")` 抛 `ValueError`、`capitalize()` 等）与 CPython 相符。

### F-06【P2｜置信度：中-高】`string.Template` 对每个占位符线性扫描全部映射项，O(占位符×映射键)

- 位置：`stdlib/string.py:190` 起 `_substitute`，约 `221` 行 `for p in pairs:` 逐个比较名称；`pairs` 由 `__pa_any_items(mapping)` 一次性物化。
- 触发：大映射 + 多占位符模板（如每模板数百键、循环处理大量模板）时，CPython 为 O(占位符) 哈希查找，本实现为乘积级扫描。
- 影响：性能退化；结果在映射为标准 dict 时正确（关键字覆盖、`None`/缺失报错等已处理）。
- 建议：对 `dict`（或可 `__getitem__` 的映射）优先按名索引；仅在确实需要遍历非 dict 的自定义 Mapping、且无法按键访问时退回 items 扫描。受静态类型约束（`mapping: object`、运行时自定义 Mapping 支持有限），可接受保留慢速路径，但应至少在文档中注明复杂度与“仅 dict 享 O(1) 查找”。

### F-07【P2｜置信度：高（已用 CPython 3.13 实测）】`Decimal.to_integral_value()` 对指数非负的超精度整数误抛 `ValueError`

- 位置：`stdlib/decimal.py:1031-1033`：`to_integral_value` 无条件 `return self.quantize(_ONE, rounding)`；而 `quantize` 在 `1049-1050` 以“结果位数 > `context.prec`”抛 `ValueError("quantize result has too many digits")`。
- 触发：`Decimal("1"*30).to_integral_value()`（默认 prec=28）。CPython 实测**正常返回 30 位整数**（指数 `exp>=0` 时无需舍入，直接返回）；本实现抛 `ValueError`。
- 对照：同文件另一个方法 `to_integral`（`1053-1057`）已正确实现 `if self._exp >= 0: return self` 的短路；`to_integral_exact` 走 `to_integral`，也不受影响。因此这是两个近义 API 行为不一致的遗漏。
- 建议：让 `to_integral_value` 在 `self._exp >= 0` 时直接返回（或复用 `to_integral` 的分支）；`quantize` 本身的超精度报错是有意设计（文件头已声明），不要改动其通用语义。异常类型差异（CPython 是 `decimal.InvalidOperation`，本项目扁平为 `ValueError`）属已声明的异常层级裁剪，但“本该成功却报错”仍是功能偏差。

### F-08【P2｜置信度：中（静态推断异常类型）】`Fraction.__float__` 分别转换分子分母，大而平衡的整数比值会误报溢出

- 位置：`stdlib/fractions.py:308-311`（`float(self.numerator) / float(self.denominator)`）。
- 触发：`Fraction(10**400, 10**400)`。宿主 CPython 实测返回 `1.0`（整数真除走长除，不先把每个操作数转 float）；本实现先对 `10**400` 调 `float()`，推断抛 `OverflowError: int too large to convert to float`（实际异常类型以 PyAdamas 运行时转换为准，见待验证）。
- 影响：数值正确但在极大整数比值上产生异常，而非有限浮点结果；分子/分母同时超 float 范围且比值有限时尤其明显。
- 建议：在转换前按共同的 2/10 幂或 gcd 缩放，使两者落入 float 范围再相除；或直接使用运行时的整数真除（若其内部已做溢出控制）。注意不要改变普通量级的舍入结果。

### F-09【P2｜置信度：高（已实测）】`csv.DictWriter`/`DictWriterText` 不校验 `extrasaction`，非法值被静默当作 `ignore`

- 位置：`stdlib/csv.py:293-299`（`DictWriter.__init__` 仅 `self.extrasaction = extrasaction`）、`411-425`（`DictWriterText` 同构）；写入时仅 `if self.extrasaction == "raise"`（`311`、`442`），其它任何字符串（含拼写错误的 `"ignor"`、未知值）都走“忽略多余键”分支。
- CPython 行为：构造时即 `raise ValueError("extrasaction (%s) must be 'raise' or 'ignore'")`（已在宿主实测，且异常发生在 `__init__`）。
- 影响：参数拼写错误不会失败，可能静默丢弃字典中的额外列，属于错误处理缺口。
- 建议：在两个构造函数中显式校验 `extrasaction in ("raise","ignore")` 并抛出与 CPython 同形的 `ValueError`。`DictReader` 的 `restkey`、`DictWriter` 的 `restval` 等裁剪已在文件头说明，不在此项。

### F-10【P2｜置信度：中（代码确定；实际影响依赖区域设置）】`configparser.read()` 在省略 `encoding` 时固定 UTF-8，而非系统首选编码

- 位置：`stdlib/configparser.py:425-449`，`432-436`：`enc="utf-8"`，仅当显式传入非空 `encoding` 时覆盖。
- CPython：`open(fn, encoding=encoding)`，`encoding=None` 时使用 `locale.getpreferredencoding(False)`（Windows 中文传统区域通常为 `cp936`/GBK）。
- 影响：在未启用 UTF-8 模式的旧版 Windows 中文环境，读取 GBK 编码的 INI 可能 `UnicodeDecodeError` 或乱码；当前审计机 `getpreferredencoding=False` 为 `utf-8`，故本机复现不到。若产品明确只支持 UTF-8 配置文件，建议保留行为但在文档/迁移说明中写明，并对解码失败给出可读错误（当前 `except OSError` 不捕获 `UnicodeDecodeError`，会直接向上抛，类型尚可但信息不友好）。

---

## 二、次要观察（P3 / 低优先或依赖产品决策）

- **F-11｜`functools.cmp_to_key` 的比较函数表无界增长**：`stdlib/functools.py:54` 的模块级 `_cmp_fns` 在每次调用 `cmp_to_key` 时 `append`（`99-100`），key 持有的是序号而非函数引用，进程生命周期内不清理。若在循环/请求处理中反复创建比较器会缓慢泄漏。建议改为每个 key 直接闭包持有比较函数（若编译器支持），或用弱引用/带界缓存；优先级低，因常规用法调用次数有限。
- **F-12｜`configparser.read_dict` 把 `None` 值转成空串，而 CPython 在不允许无值选项时抛 `TypeError`**：`stdlib/configparser.py:485-494`（`if v is None: v=""` 后再 `str(v)`）。CPython 3.13 对 `allow_no_value=False` 的 `read_dict({"s":{"k":None}})` 实测抛 `TypeError: option values must be strings`。文件头已声明“`allow_no_value` 裁剪、无值选项读为 `None`”，因此这更像有意的兼容处理；但“空串”与“无值/`None`”语义不同（`get` 对无值返回 `None`，对空串返回 `""`），建议要么随 `allow_no_value` 一并实现正确的 `None` 通道，要么在文档明确“`read_dict` 的 `None` 视作空字符串”。
- **F-13｜`bisect` 用 `-1` 同时充当“省略 `hi`”哨兵，显式传 `hi=-1` 的行为与 CPython 不同**：`stdlib/bisect.py:12-18`、`30-36`，`if hi == -1: hi=len(a)`。CPython 用 `hi=None` 哨兵，显式 `hi=-1` 且 `lo=0` 时因 `while lo<hi` 不成立而返回 `0`（CPython 只校验 `lo<0`，不校验 `hi<0`）。显式负 `hi` 本就属于异常输入，实际影响很小；若要严格对齐，需把默认值改为 `None`（注意 PyAdamas 默认参数只能是字面常量，`None` 可用），并在文档说明。

---

## 三、已核对且未发现问题的重点

- **Decimal 舍入内核**：`_round_mag` 的 half-even/half-up/up/down、`_div_parts` 的余数 sticky 位、精确除法的尾随零保留（如 `1.00/2=0.50`、`10.0/2=5.0`）、加减零的符号规则、`quantize` 的 `exp>=target` 补零与零结果符号，均与 CPython 3.13 实测一致；`format` 的 `e/E` 指数不补零（实测 `format(Decimal("1e8"),"e")=="1e+8"`）、`f` 未指定精度时不强制 6 位小数（实测保留原精度）也与 CPython 相符。`__format__` 仅发现“显式精度/宽度/填充”等未深入穷举的分支，建议后续以格式黄金文件补测。
- **statistics**：均值的溢出缩放与 `fsum`、`variance/pstdev` 的平方偏差缩放、`median_grouped`、`quantiles` 的 inclusive/exclusive 下标与 `delta`（含小样本外推）、`covariance/correlation/linear_regression` 均与 CPython 公式一致；单点 `quantiles([x])` 返回 `n-1` 个 `x`（CPython 3.13 实测如此），`geometric_mean([0, inf])` 为 `nan`（实测）。
- **calendar**：`_days_from_civil` 的公历序数与 `weekday/monthrange`（含负年/0 年经 400 年周期映射）、`monthcalendar` 末尾补零为整周、`TextCalendar._center` 的“奇数额外空格在左”、`timegm` 对越界“日/时”等的滚动处理（实测 `timegm((2024,1,32,...))` 不报错，与 CPython 一致）和年份范围校验，均相符。
- **csv**：空物理行产出 `[]`（`a,b\n\nc,d` 实测为 `[['a','b'], [], ['c','d']]`）、单行 `\n` 产出 `[[]]`、引号内分隔符/转义引号、`QUOTE_NONNUMERIC` 只对非数值加引号，均与 CPython 一致。
- **configparser**：续行缩进剥离与空行保留（`a\n\nb`）、`BasicInterpolation` 循环引用在深度 10/11 处抛 `InterpolationDepthError`、布尔集合与大小写、`strict=False` 后值覆盖，均经实测相符；`read_dict` 的默认段/重复键流程完整。
- **heapq**：`heappop_max`/`heapify_max`/`heapreplace_max` 的孩子下标与 `n` 边界正确（弹出前记录原长），`merge` 以“严格小于/大于 + 最早流优先”保持稳定；无 key 路径走 `sorted`。
- **glob/fnmatch/shlex**：`glob` 对 `**` 零层/多层递归、隐藏文件规则（仅当当前分段以 `.` 开头才放行）、末尾分隔符、Windows 盘符与 `\`→`/` 归一、`escape` 的 `*?[` 转义，主路径正确；`shlex` 的引号内外空白/注释/转义、`quote` 的安全字符集与 CPython 一致（`#` 在词中也起注释是文件头已声明的有意差异）。
- **copy 之外的通用工具**：`itertools.groupby/compress/batched`（含 `strict` 不完整批报错）、`bisect` 主路径与 `key`、`functools` 缓存/比较器的基本语义、`collections.abc` 的抽象方法集合、`__future__` 的 10 个特性名与版本常量，未发现静默错误。

---

## 四、未覆盖 / 抽样受限

- `argparse.py`（约 1862 行）仅通读文件头的差异声明、并对 `SystemExit`/`exit()`/错误处理做了模式检索，**未逐分支核对** `_match_argument`、`_parse_optional`（负数字/短选项聚集/`--`）、子解析器、互斥组与 `help`/`version` 文本。其“`exit_on_error=False` 下缺失必填仍走 `error()` 退出”“`SystemExit` 不可被 `except` 捕获”等是文件头明确声明的编译器限制。建议由专门的 argparse 测试路数用黄金输出覆盖。
- `configparser.py` 后半（`set/remove_*/write/optionxform` 及 `ExtendedInterpolation` 的 `${section:opt}` 细节）、`difflib.py` 仅核对了 `autojunk` 阈值（`n<200`）、`ratio/quick_ratio` 结构；`pprint.py` 仅读前 130 行（排序键、稳定归并排序），容器分行/宽度预算未逐行验证；`calendar.py` 末尾 `formatyear` 布局、`textwrap.py` 前 180 行的自定义断词正则未逐行核对。
- `enum.py`、`typing.py`、`collections/__init__.py`、`abc.py`、`codecs.py`、`dataclasses.py` 均为**有意的最小实现**（如 `collections` 仅 ABC、无 `Counter/deque/OrderedDict` 等具体容器；`enum` 缺 `Flag/IntFlag` 等；`typing` 仅基础别名；`codecs` 无编码别名表/增量编解码）。这些不是新发现的 bug，但意味着依赖这些 API 的真实程序会在编译期或运行期直接“缺功能/类型不符”，建议在兼容性清单中集中登记，而非散落在各文件注释。
- 未运行 PyAdamas 测试套件（`tools/checkall.sh`），因此没有 O0/O2 行为对比与实际异常栈；本报告的 CPython 对照来自独立脚本，不代表 PyAdamas 编译产物一定复现上述行级行为。

---

## 五、待验证（需要运行时或产品决策确认）

1. **F-08 的真实异常类型**：静态推断大整数转 `float` 抛 `OverflowError`；若 PyAdamas 整数运行时对 `int`→`float` 有特殊溢出处理或整数真除走不同实现，结论可能变化，但“应得到有限比值”的 CPython 行为目标不变。
2. **F-10 的实际编码影响**：当前主机 `locale.getpreferredencoding(False)="utf-8"`，未复现中文 Windows 传统 cp936 场景；需在非 UTF-8 区域设置或显式 GBK 测试文件下确认。是否统一强制 UTF-8 属于产品策略（可能与 `open()` 本身的默认编码一致）。
3. **F-13 哨兵 `hi=-1`**：需确认是否有现有测试显式传 `hi=-1` 并依赖“末尾”语义；若没有，建议改为 `None` 以严格对齐 CPython。
4. **运行时内建与源码不一致的可能**：`sys.exc_info`、`__pa_tb_frames`、`__pa_any_items`、`__pa_isinstance` 等由编译器/运行时提供，traceback 帧内容、`Template` 对非 dict mapping 的遍历、`copy` 对自定义类的分派都可能受其实现影响；建议在 gate 用例中对本报告的最小复现做一次 O0/O2 实测。
5. **F-01 的跨平台策略**：若团队希望 `fnmatch` 与 `glob` 一样保持大小写敏感（保证 Linux/Windows 结果一致），应把该决策写成显式文档与测试，而不是保留“与 CPython 一致”的误导性表述。

---

## 六、备注（已声明的设计性限制，非新增缺陷，供汇总去重）

- `pprint.py` 文件头明确：运行时无 `id()`，**自引用容器没有递归检测，会无限递归/栈溢出**（CPython 打印 `<Recursion on ...>`）；同时容器内 `bool/None`、tuple/set/bytes 的逐元素类型标签可能退化为 int/list/dict/str。这是已知的运行时表示限制，审计关注的“无限循环”在循环引用输入下成立，建议至少评估在编译器支持 `id()` 或引用计数/访问深度后补 memo 与深度兜底。
- `decimal.py` 明确不支持 `NaN/sNaN/±Infinity`（构造即 `ValueError`）、不支持与 `float` 的混合算术/比较（`float` 比较走 `TypeError`）、异常层级扁平（无 `DecimalException` 子类）、部分 `context`/`rounding` 参数被忽略。因此 `Decimal(0)**-1` 等在 CPython 产生 `Infinity`/特定异常的路径，在本实现中表现为 `ZeroDivisionError` 等，属有意裁剪；但 F-07 是在**不涉及特殊值、且文档声称支持的普通整数舍入**上的偏差，建议单独修。
- `contextlib.py` 明确不支持生成器 `throw()`（异常会以 `close()` 收尾）、不完整建模异常链；`ExitStack` 回调抛出后剩余回调不再执行；`@contextmanager` 工厂仅转发 0–8 个位置参数、不支持 `**kwargs`。
- `argparse.py` 明确 `exit()` 直接 `sys.exit`（`SystemExit` 不可被 `except` 捕获）、部分错误路径仍退出 2 而非抛 `ArgumentError`；`traceback.py` 不格式化 `__cause__/__context__` 链、无帧局部变量、`extract_tb` 返回四元组而非 `FrameSummary`；`glob.py` 明确不做大小写折叠与 `escape` 的 Windows 盘符/前导分隔归一化。这些均应在最终兼容性说明中保留。
- 安全面：本组文件未发现可被外部输入直接利用的命令注入/反序列化/`eval` 类问题（`codecs` 无原始字节码执行、`copy` 不调用任意构造器之外的代码）；`glob`/`fnmatch` 的路径拼接与 `..` 透传属常规文件枚举语义，是否需要沙箱应由上层访问控制决定，不在 stdlib 单模块范围内。
