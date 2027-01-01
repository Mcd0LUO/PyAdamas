# 16 stdlib-a（第二轮）

- 审计日期：2027-01-01
- 基线：`HEAD = 8aecaa18`（`Fix P13-P15 runtime/backend findings and lowering/type edge cases`），另含未提交工作树改动。
- 范围：`stdlib/` 下第一轮分区 16 的全部模块（`argparse/configparser/csv/calendar/textwrap/string/pprint/decimal/fractions/statistics/traceback/difflib/shlex/fnmatch/glob/copy/dataclasses/enum/typing/abc/codecs/contextlib/functools/itertools/heapq/bisect/collections/__init__+abc/__future__`）。本轮实际复查以**发生改动的文件 + 第一轮残留**为主，未改动文件的结论维持第一轮（见文末“未变区域”）。
- 约束遵守：只读审计；未构建、未 gate、未编译、未改源码/测试/提交；唯一新增文件为本报告与一个 CPython 对照脚本。

## 覆盖范围

### 相对 `5d4bc06f` 的改动（`git log --oneline 5d4bc06f..HEAD -- stdlib/`）

提交：`9aa509dd`、`fe838042`、`8aecaa18`（`e70c6ce8/f0fccb23/c5901edb/3786cfa9` 未触及本分区文件）。本分区在该区间被修改的文件：

- `fnmatch.py`、`statistics.py`、`copy.py`、`heapq.py`、`string.py`、`decimal.py`、`fractions.py`、`csv.py`、`configparser.py`、`contextlib.py`（仅类型注解）。
- 工作树**未提交**的本分区文件：`stdlib/functools.py`（`git status` 中 `M`）。
- 第一轮点名的 `bisect.py`、`argparse.py`、`textwrap.py`、`calendar.py`、`traceback.py`、`difflib.py`、`shlex.py`、`glob.py`、`dataclasses.py`、`enum.py`、`typing.py`、`abc.py`、`codecs.py`、`itertools.py`、`collections/`、`__future__.py`、`pprint.py` 等在该区间**无改动**。

### 运行的轻量脚本（仅本机 CPython，不 import 编译产物）

- `docs/audit/round-2/scripts/16-stdlib-a/cpython_oracle_checks.py`
- 用 `python`（3.13.16, win32, `preferredencoding=utf-8`）与 `py -3`（3.14.11）各跑一遍，输出一致，用于锁定 CPython 语义：Windows `fnmatch` 归一、tuple 共享身份、frozenset 可变成员深拷贝、大整数 `to_integral_value`、超大平衡分数 `float`、非法 `extrasaction` 异常文案、`read_dict(None)` 抛 `TypeError`、显式 `encoding=""` 抛 `LookupError`、`mode/multimode` 平局顺序、keyed 排序稳定性、经可变容器回指的 tuple 身份。
- 脚本只证明“CPython 行为”和“现行源码的静态推演”，**未**执行 PyAdamas 生成代码。

## 第一轮发现复核

统计：**已修复 9（其中 F-08 仅源码静态核实、F-11 修复尚未提交）、部分修复 2（F-03、F-10）、仍存在 2（F-12、F-13）、已变化 0、无法确认 0**（另有若干“运行时未实测”项见末节，不改变状态归类）。P1 两条（F-01、F-02）均为**已修复**。

| 编号 | 第一轮级别 | 标题（缩写） | 第二轮状态 | 现行证据（file:line） | 验证方式 | 备注 |
|---|---|---|---|---|---|---|
| F-01 | P1 | Windows 下 `fnmatch` 未做 `normcase`，大小写/分隔符不一致 | **已修复** | `stdlib/fnmatch.py:111-116`（`_normcase`：`os.name=="nt"` 时 `s.lower()` 并把 `/` 替换为 `\\`）；`fnmatch` `:118-121`、`filter` `:128` 均先归一 name/pat；`fnmatchcase` `:123-126` 保持大小写敏感且不归一 | 静态 + CPython 3.13/3.14 脚本 | 脚本实测 `fnmatch("FOO.TXT","*.txt")=True`、`fnmatch("a/b","a\\b")=True`、`fnmatchcase(...)` 仍为 `False`、`filter` 结果正确。回归用例 `tests/run/fnmatch_platform_norm.py`、`fnmatch_api_compare.py`、`fnmatch_anchor.py`。`glob.py:45` 仅在文档字符串提及 `fnmatchcase`，无运行时 import 耦合，未受影响。注意：模块头 `:5`、`:11-12` 的“与 CPython 一致”表述在 Windows 语义下已重新成立，但仍未显式说明 `fnmatch` 与 `fnmatchcase` 的平台差异（P3 文档，见新发现）。 |
| F-02 | P1 | `statistics.mode/multimode` 双重循环 O(n²) | **已修复** | `stdlib/statistics.py:421-440`（`mode` 用 `counts: dict[int,int]` `:426` 计数后取最大频次）；`multimode` `:442-469`（dict `:451`，按插入顺序收集并列众数） | 静态 + CPython 脚本（平局顺序） | dict 插入顺序即首次出现顺序；严格 `>` 更新使首个达到最大频次者保留，与 CPython `Counter` 语义一致。脚本：`mode([2,2,1,1])=2`、`multimode([2,1,2,1,3])=[2,1]`。回归 `tests/run/statistics_mode_linear.py`、`stdlib_statistics_compare.py`。类型签名仍为 `list[int]`（第一轮已记录的窄类型裁剪，非本轮回归）。 |
| F-03 | P2 | `copy.deepcopy` 不记忆元组、未深拷贝 `frozenset` | **部分修复** | tuple 独立 memo：`stdlib/copy.py:40`（`_deepcopy_memo(x,memo,tmemo)`）、tuple 分支 `:71-86`（入口查 `tmemo` `:73-74`，构造后写 `:84-85`）；list/dict/set 仍用 `memo`（`:41-70`）。`frozenset` **无独立分支**，最终 `return x` 在 `:87`；内建容器子类仍按基类构造，丢失子类类型 | 静态 + CPython 脚本 | 共享元组引用已修复：脚本中 `(a,a)` 深拷贝后 `c[0] is c[1] is True`。回归 `copy_deepcopy_tuple_memo.py`、`stdlib_copy_containers.py`。**残余 1（frozenset）**：frozenset 是不可变哈希容器，当前对含可变哈希成员（如带 `__hash__/__eq__` 的对象）的 frozenset 仍共享成员，不满足“深拷贝”；CPython 会重建 frozenset 并递归拷贝成员（脚本实测成员身份改变、类型仍为 frozenset）。**残余 2（循环/回指元组）**：tuple 仅在 `changed` 为真时于构造完成后写 `tmemo`（`:82-85`）。对“tuple 经可变容器回指自身”的结构，递归进入的第二份 tuple 找不到 memo，可能产生额外一层元组、根身份不能闭合（CPython 在递归前预插入 memo）；但纯 tuple 自环在 Python 中无法直接构造，实际触发需经 list/dict/set，而这些容器有 `memo` 兜底，故通常是**身份/层数偏差而非无限递归**（见“新发现 P3-1”）。**残余 3**：dict/list/set 子类类型丢失（第一轮已提，未处理）。 |
| F-04 | P2 | `heapq.nlargest/nsmallest` 的 `key` 路径为插入排序 O(n²) | **已修复** | `stdlib/heapq.py:213-271` 新增稳定自底向上归并排序 `_keyed_sort(ks,items,desc)`（等键保持原序）；`nlargest` `:274-296`、`nsmallest` `:299-317` 在 key 非空时调用它；无 key 仍走原堆路径 | 静态 + CPython 脚本（稳定性预期） | 脚本以 CPython `sorted(..., reverse=True/False)` 作为稳定平局 oracle（`a,b,c` 顺序）。回归 `heapq_keyed_stability.py`、`heapq_api_compare.py`、`stdlib_heapq_bisect_batch.py`、`heapq_cross_module_sort.py`。残余性能点见“新发现 P3-2”（小 `n` 仍全量排序），不影响正确性。 |
| F-05 | P2 | `string.capwords` 逐词 `+=` 拼接 O(n²) | **已修复** | `stdlib/string.py:246-259`：先 `split`/`capitalize`，再用 `parts` 列表与 `joiner.join(parts)`（`:258`）；分隔符 `sep` 处理保留 | 静态 | 复杂度降为 O(输入长度)。回归 `stdlib_string_template.py`（同文件覆盖 string 行为）。未运行 PyAdamas 产物。 |
| F-06 | P2 | `Template` 对每个占位符线性扫描映射项（dict 亦如此） | **已修复（标准 dict 主路径）** | `stdlib/string.py:190-243`；`is_dict = isinstance(mapping,dict)` `:197`，dict 走 `name in dmap`/`dmap[name]` 常数查找（约 `:201-203`、`:224-234`）；非 dict 映射仍先经 `_merge_mapping_kws`/`__pa_any_items` 快照为项列表再线性扫描（约 `:196` 注释明确说明）。关键字合并 `_merge_mapping_kws` `:62-74`：无 kws 原样返回，有 kws 时复制 dict 并让关键字覆盖 | 静态 + 第一轮 CPython 语义 | 普通 `dict` 映射的最坏复杂度由 O(占位符×键数) 降为 O(占位符+键数)。**有意保留**：非 dict 的任意 mapping（如自定义 `Mapping`）受 PyAdamas 类型/迭代能力限制，仍为 O(占位符×映射大小)；这是第一轮认可的可接受慢速路径，当前以行内注释说明（`:196` 附近）。回归 `string_template_substitute.py`、`stdlib_string_template.py`。注意 `substitute` 与 `safe_substitute` 的关键字覆盖、缺键行为未变。 |
| F-07 | P2 | `Decimal.to_integral_value()` 对指数非负的超精度整数误抛 `ValueError` | **已修复（静态 + CPython oracle）** | `stdlib/decimal.py:1031-1035`：当 `_exp >= 0` 时直接 `return _from_parts(d._sign, d._coeff, d._exp)`，绕过 `quantize` 的精度检查；`quantize` 超精度报错仍在约 `:1049-1050`；`_from_parts` `:366-372` 仅直接写 `_sign/_coeff/_exp`，**不做 context 舍入或精度截断**，因此提前返回不会引入二次舍入。`to_integral` `:1053` 起复用该路径 | 静态 + CPython 3.13/3.14 脚本 | 脚本：`Decimal("1"*30).to_integral_value()` 成功，30 位数字、指数 0。回归 `decimal_to_integral_large.py`、`decimal_api_compare.py`。唯一与 CPython 的细微差异：成功时返回的是新对象而非同一 `self`（身份差异，不影响值与异常）。 |
| F-08 | P2 | `Fraction.__float__` 分别转换分子分母，超大且平衡的比值误报溢出 | **已修复（源码静态核实；运行时浮点行为未实测）** | `stdlib/fractions.py:308-311`：`return self.numerator / self.denominator`，源码形态与 CPython 整数真除一致，不再分别 `float()`。 | 静态 + CPython 脚本；**PyAdamas 整数真除的舍入/溢出控制未能运行验证**（见“存疑”） | 脚本：`Fraction(10**400,10**400)` 得 `1.0`。回归 `fractions_float_big_ratio.py`、`fractions_big_numbers.py`、`fractions_api_compare.py`。残余边界：极端比值（如 `10**400/1`，CPython 抛 `OverflowError`）的异常类型/是否上溢为 inf，仍取决于大整数真除运行时实现，本轮无法确认。 |
| F-09 | P2 | `csv.DictWriter/DictWriterText` 不校验 `extrasaction`，非法值被当 `ignore` | **已修复** | `stdlib/csv.py:296-298`（`DictWriter` 构造时校验，非法抛 `ValueError("extrasaction ("+extrasaction+") must be 'raise' or 'ignore'")`）；`DictWriterText` 同样在 `:419-421` 校验。写入分支的 raise/ignore 处理分别在约 `:311`、`:442` | 静态 + CPython 3.13/3.14 脚本 | 脚本对非法值实测抛出**完全一致的消息**：`ValueError: extrasaction (bogus) must be 'raise' or 'ignore'`。回归 `csv_extrasaction_validation.py`。注意校验发生在构造函数而非首次写入，与 CPython 一致。 |
| F-10 | P2 | `configparser.read()` 省略 `encoding` 时固定 UTF-8，而非系统首选编码 | **部分修复** | 新增 `stdlib/configparser.py:65-94` `_preferred_encoding()`：按 `LC_ALL→LC_CTYPE→LANG` 优先级取变量（`:67-71`），剥离 `@modifier`（`:74-76`）与 codeset 前缀（`:79-82`），映射 `utf-8/latin-1/gbk(含 gb2312、cp936)/gb18030/ascii` 等（`:84-93`），未知 codeset 原样返回（`:94`）。`read()` `:458-485`：`encoding is None` 时用启发式（`:466-467`）；显式非空 `encoding` 原样使用（`:469-471`）；`open(..., encoding=enc)` 在 `:479`。`import os` 在 `:40`；`os.getenv` 为运行时已声明符号（`runtime/rt_api_stdlib.h`、lowering 表含 `os|getenv`），非缺失依赖。 | 静态 + 本机环境观察（`preferredencoding=utf-8`）；**无专用编码回归测试**（见下） | 已覆盖 POSIX 区域变量与常见中文 codeset。**残余 1（Windows 传统 ANSI 代码页）**：函数不读取 Windows ACP（`GetACP`），也不处理 `PYTHONUTF8`。在未设 `LC_*`、未开 UTF-8 模式的中文 Windows（CP936）上，CPython `locale.getpreferredencoding(False)` 为 `cp936`，而本函数因变量为空回退 `utf-8`（`:72-73`），对真实 GBK 配置文件可能产生 `UnicodeDecodeError` 或乱码；是否算缺陷取决于产品是否统一强制 UTF-8（第一轮即标记的产品决策）。**残余 2（显式空串）**：本轮把 `encoding=""` 也改为走 `_preferred_encoding()`（`:472-473`），而 CPython `open(..., encoding="")` 抛 `LookupError: unknown encoding: `（脚本已确认 3.13/3.14 一致）。旧实现对空串同样回退 UTF-8，因此这不是相对第一轮的回归，但新分支仍未对齐 CPython，且当前 `read()` 只捕获 `OSError`（`:482`），`LookupError`/`UnicodeDecodeError` 会直接上抛。测试盲区：`tests/run` 下 config 用例未检索到 `encoding/LC_ALL/preferred/gbk/cp936` 相关断言（`configparser_read_basic.py` 等仅覆盖读写、插值、`None` fallback）。 |
| F-11 | P3 | `functools.cmp_to_key` 模块级 `_cmp_fns` 无界增长（比较器表泄漏） | **已修复（工作树未提交）** | 未提交改动删除模块级 `_cmp_fns`；`stdlib/functools.py:54-64` 的 `_Key` 直接持有 `self.cmp`（`:60`）并在 `_cmp` 中使用（`:62-64`）；`cmp_to_key` `:89-99` 以闭包 `_Key(v, cmp)`（`:96-97`）创建，每次比较器随 key 对象存活/回收。全仓检索无残留 `_cmp_fns` 引用（仅审计文档提及）。 | 静态 + 既有功能测试 | 功能覆盖 `tests/run/stdlib_batch_itertools_functools.py:20-31`（升序/降序/重复键/自定义长度比较）。**注意提交状态**：该修复仍在工作树（`git status` 显示 `M stdlib/functools.py`，`HEAD` 中仍是旧表）；若提交前被还原，F-11 将回到“仍存在”。`docs/audit/21-round2-fixes.md` 也记录此未提交改动且未见回归。未发现专门的“比较器回收/无泄漏”测试。 |
| F-12 | P3 | `configparser.read_dict` 把 `None` 值转空串，而 CPython 在 `allow_no_value=False` 下抛 `TypeError` | **仍存在（倾向已声明的有意偏差，但文档不够显式）** | `stdlib/configparser.py:519-531`：遍历 `keys`，`v = keys[key]`（`:521`），`if v is None: v = ""`（`:522-523`），随后 `str(v)`（`:531`）。现行 `read_dict` 签名 `:504` 仍无 `allow_no_value` 处理。 | 静态 + CPython 3.13/3.14 脚本；测试检索 | 脚本确认 CPython `read_dict({"s":{"k":None}})` 在默认 `allow_no_value=False` 下抛 `TypeError: option values must be strings`。第一轮已记录文件头声明“裁剪 `allow_no_value`、无值选项读为 `None`”，但 `read_dict` 的 `None→""` 与“无值/`None` 通道”语义不同（`get` 对真实无值返回 `None`，对空串返回 `""`），且没有测试锁定该转换（现有 config 测试中的 `None` 均为 `fallback=`/`interpolation=None`，见 `configparser_core_parse.py:47` 等）。**建议（非本轮改动）**：随 `allow_no_value` 实现正确的 `None` 通道，或在 `read_dict`/模块文档明确“`None` 一律按空字符串”。 |
| F-13 | P3 | `bisect` 以 `-1` 充当省略 `hi` 哨兵；显式 `hi=-1` 行为与 CPython 不同 | **仍存在** | `stdlib/bisect.py:12-18`（`bisect_left`）与 `:30-36`（`bisect_right`）均为 `if hi == -1: hi = len(a)`（`:16`、`:34`）；默认参数为 `-1`。 | 静态 + 第一轮 CPython 行为记录；本轮检索测试 | CPython 以 `hi=None` 为哨兵，显式负 `hi` 且 `lo=0` 时因循环条件不成立返回 `0`（不校验 `hi<0`）。本轮在 `tests/run` 的 bisect 用例中未检索到显式 `hi=-1` 依赖，故改为 `None` 哨兵的回归风险低；但按“只读审计”本轮未改。实际影响小（负 `hi` 属异常输入），维持 P3。 |

## 第二轮新发现

本轮**未发现新的 P0/P1/P2 缺陷**：三处 P1、八项 P2 的修复提交均为针对性修改，未观察到新的静默错误结果、安全问题或明确的异常类型回退（F-08 的运行时异常类型仍待构建验证，归入“存疑”）。复核中记录 3 项 P3 级观察，其中两项是第一轮残留的细化，一项是修复引入的边界分支：

### [P3] 经可变容器回指的 tuple，深拷贝后根 tuple 身份可能不闭合（F-03 残余细化）

- **位置**：`stdlib/copy.py:71-86`
- **类别**：静默错误结果 / 容器身份一致性（低危；常规无环结构不受影响）
- **证据**：

  ```python
  if isinstance(x, tuple):
      key = id(x)
      if key in tmemo:
          return tmemo[key]
      items = []
      changed = False
      for item in x:
          ni = _deepcopy_memo(item, memo, tmemo)
          ...
      if not changed:
          return x          # 未写 tmemo
      tval = tuple(items)
      tmemo[key] = tval      # 递归结束后才写
      return tval
  ```

  CPython 3.13/3.14 实测：`cyc=[]; t=(cyc,); cyc.append(t)` 后 `copy.deepcopy(t)[0][0] is copy.deepcopy(t)` 为 `True`（memo 在递归前建立）。PyAdamas 仅在构造后写 `tmemo`，且 `changed=False` 时完全不写；对“tuple 经 list/dict/set 回指”的结构，第二次进入同一 tuple 时 `tmemo` 未命中，可能复制出第二层 tuple，使回指边指向新层而非根。由于回指路径上的可变容器会先写入 `memo`，通常不会无限递归，故定级 P3 而非崩溃。
- **触发场景**：存在共享/回指 tuple（如 `(mutable_list,)` 且 list 内含该 tuple）的深拷贝；普通扁平 tuple 与“同一 tuple 被引用两次”的主场景（F-03）已修复。
- **影响**：拷贝后对象图的别名/环结构与 CPython 不一致（身份或层数差异），若业务依赖对象身份、环检测或拷贝后回写一致性，可能产生逻辑偏差；不产生数值错误。
- **修复建议**：对需要重建的 tuple，在递归前先以占位（如 `None`/空 list）写入 `tmemo[key]`，递归完成后回填；或在确认 `changed` 后立即写占位。注意不可变 tuple 的“无变化返回原对象”可保留，但应在写 `tmemo` 后再递归，以支持环。
- **置信度**：中高（控制流静态确定；未在 PyAdamas 运行时复现，实际是否有额外层/是否被编译器优化需 gate 或最小运行确认）。

### [P3] `heapq` 带 key 的 `nlargest/nsmallest` 对很小的 `n` 仍做全量排序

- **位置**：`stdlib/heapq.py:213-271`（`_keyed_sort` 对 `ks/items` 全量归并排序）、`nlargest :274-296`、`nsmallest :299-317`
- **类别**：性能（复杂度残余）
- **证据**：只要传入 `key`，即使 `n=1` 或 `n` 远小于 `len(iterable)`，当前实现也排序全部元素，复杂度 O(N log N)、额外 O(N) 存储；CPython 对小 `n` 使用大小为 `n` 的堆，约 O(N log n)（并在 `n>=N` 时退化为排序）。
- **触发场景**：大输入 + 极小 `n` + 带 `key` 的 top-k 查询。
- **影响**：与第一轮 F-04 的 O(N²) 相比已是质的改善且结果正确，仅为相对 CPython 的常数/渐近性能差距；`n=1` 这类极端调用可能多付排序成本。
- **修复建议**：可选混合策略——`n` 较小时继续使用带 key 的堆（或维护 `(key, order, item)` 比较项），`n` 接近 `N` 时再用稳定排序；需同时保持等键输入顺序（当前 `_keyed_sort` 的稳定性来自归并实现，换堆方案时需显式加入原始序号）。
- **置信度**：高（静态复杂度）；是否值得改取决于性能基准与编译器对堆路径的实际开销，未实测。

### [P3] 显式 `encoding=""` 被当作“未指定编码”处理，与 CPython 的 `LookupError` 不同

- **位置**：`stdlib/configparser.py:465-473`（`encoding == ""` 时调用 `_preferred_encoding()`）；最终 `open(..., encoding=enc)` 在 `:479`。
- **类别**：异常类型/边界参数语义（第一轮 F-10 修复中新增的分支）。
- **证据**：CPython 3.13/3.14 对 `open(path, "r", encoding="")` 抛 `LookupError: unknown encoding: `；当前实现会把空串解释为“使用系统首选编码”。这与第一轮之前“空串也回退 UTF-8”的行为同属一类偏差，并非本轮引入的回归，但新代码让“空串 = locale”这一隐式契约更加明确。
- **触发场景**：调用方显式传 `encoding=""`（常见于把“用默认编码”误写成空串，或上层做编码透传）。
- **影响**：不会静默产出错误数据的常见路径，但异常类型/编码选择与 CPython 不一致；若底层 `open` 对空编码另有校验，可能在更晚处抛错或被 `read()` 的 `except OSError` 漏接（`LookupError` 不是 `OSError`，会直接上抛）。
- **修复建议**：若要严格对齐 CPython，应区分 `encoding is None`（走首选编码）与 `encoding == ""`（交给 `open` 抛 `LookupError`，或显式 `raise LookupError`）；若产品有意把空串当默认值，建议在文档写明，并补充对应测试。
- **置信度**：高（CPython 行为经脚本确认；PyAdamas `open` 对空编码的实际异常未运行验证）。

## 仍存疑 / 无法验证

1. **PyAdamas 运行时的大整数真除与浮点舍入（F-08）**：源码已改为 `numerator / denominator`（`fractions.py:310`），但大整数除法的舍入模式、溢出（如 `10**400/1`）和异常类型依赖 `src/lower` 与 C 运行时；本轮按约束未构建/未运行。现有 `tests/run/fractions_float_big_ratio.py` 应覆盖平衡比值，但覆盖不到“极端比值溢出”分支，建议后续 gate 时确认。
2. **Windows 区域编码（F-10 残余）**：本机 `locale.getpreferredencoding(False)="utf-8"`，无法复现未设 `LC_*` 的中文 Windows（ACP=936）或 `PYTHONUTF8=1` 两种情形。`_preferred_encoding()` 不查 Windows ACP 与 `PYTHONUTF8`，是否需要补齐取决于产品是否强制 UTF-8（与 `open()` 默认编码策略一致）。当前没有专门的 `_preferred_encoding`/`read(encoding=...)` 回归测试；建议用临时目录构造 GBK 文件 + 受控环境变量（仅 CPython 侧验证期望值，不运行编译产物），或在 gate 中覆盖。
3. **`contextlib.suppress` 的 `__exit__` 异常 ABI**：`stdlib/contextlib.py:143` 把 `et/ev/tb` 标注为 `str`，且文档（`:127-133`）明确说明 with 协议传入的是“异常类型名”，由运行时 `__pa_exc_is_a` 沿继承链匹配；这是**有意的自举 ABI 适配**而非误写。是否对真实 `with` 语句正确传入并匹配异常子类、`ev/tb` 位置是否与编译器 lowering 一致，需 gate/运行 `tests/run/contextlib_api_compare.py` 与相关 with 用例确认；静态未发现分支逻辑错误（`et is None` 放行、`issubclass` 等价的 `__pa_exc_is_a` 调用在 `:144-148`）。
4. **tuple 环/共享身份（F-03 残余）与 `copy` 子类类型**：结论基于控制流与 CPython 对照，未运行 PyAdamas 生成的 `copy.deepcopy`；建议 gate 增加“经可变容器回指的 tuple”“frozenset 含可变 hashable 成员”“dict/set 子类”三组身份断言。
5. **F-11 提交状态**：`functools.py` 的修复仍是未提交工作树改动（`HEAD=8aecaa18` 中为旧 `_cmp_fns` 版本）。本报告所有“已修复”结论以磁盘当前内容为准；若该改动未随本轮提交，需在汇总中标注为“待提交修复”。
6. **本轮未逐行重审的模块**：`argparse/calendar/textwrap/difflib/shlex/glob/dataclasses/enum/typing/abc/codecs/itertools/collections/__future__` 等在 `5d4bc06f..HEAD` 无改动，第一轮报告的抽样结论与“已声明裁剪”（如 `allow_no_value`、`glob` 部分边界）维持有效；`glob.py` 与 `fnmatch` 无运行时耦合（仅文档引用），本轮未发现跨模块回归。`tarfile/zipfile/curl_glue` 等未提交改动不属于本分区，归 17 路/相关分区。
