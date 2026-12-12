# 134 — R60 语料三分诊：748 例首错分桶 / 依赖图 / R61 覆盖优先级（2026-12-12）

> 轨：cov-triage（R60 补充波 2，只读分析）。基线 master `67e220a6`（R59 合并后）：
> corpus **accepted 211/748（28.2%；IR 逐字节 201、asm 198）**；canonical 513/513；
> stage1 6/6；stage2 fixed-point PASS；M2 85.7%。本轨不改 selfhost/编译器，
> 产出 = 本文 + `tools/selfhost_corpus_gaps.py` 只读分桶规则增补（B99 68→0）。

## 0. 结论（先读这段）

1. **535 例 rejected 全部可归因**：27 个首错族、未归因 0（R44 工具规则补 40 条
   R56-R59 新增首错文本后）。前 5 个在范围内的族占 **46%**：B02 注解形态 66、
   B04 模块/成员表 56、B18 运算/转换矩阵 46、B14 方法面 39、B15 容器面 39。
2. **分布已迁移**：R44 的「import/注解网关」大头被 R56-R59 清掉（B01 首门排水率
   98%、B09 92%、B17 88%、B13 84%、B16 84%），现在挡路的是**当时没做的族**
   （B14 19%、B12 9%、B22 13%、B06 26%、B10 0%、B20 0%）和被追到深水区的
   B02/B04/B18/B07/B08。532 例重复拒绝中 331 例（62%）首错族不变 —— **只补一族
   大多只是把首错后移**，「单门乐观上界」（cum=746）不可当排期依据。
3. **最高杠杆不是最大首错族，而是被它们掩蔽的根因**：B01 unknown/类型洞的广义
   footprint 有 **85 例（16% rejected）**（B02-unknown 28 + B15 append 洞 21 +
   B20 字段 join 14 + B18 unknown coerce 10 + 其他）；B18 的 46 例里 23 例同文件
   命中 B02、21 例命中 B13、19 例命中 B15 —— coerce 矩阵是跨族第二道门。
4. **R61 建议 10 轨**（§5）：B04 模块表扩批、B14 方法表、B01 unknown 根轨、B18
   coerce、B15 容器面、B22 语句面、B12 签名面、B06 类体/类对象、B10 推导式、
   B08 生成器；第二波 B05/B13/B17/B07；越界 B21/B26（39 例，7.3%）。
5. **accepted 里有 13 例 correctness 债**（10 例 IR、3 例 asm 不逐字节，§6）：根因
   集中 = unknown 推断保真（7 例）+ rc kind（1）+ 字符串池序（1）+ 指令编号漂移（1）
   + unknown-index 谓词过近似（3）。建议 R61 开 1 条 P0 小轨清零，否则 M1「逐字节
   100%」永远差这 13 例。

## 1. 口径与复现

- 语料：`tests/run` **748** 个 `.py`（R59 时 739，新增 9：6 个 `with_*` 已 accepted、
  3 个 rejected：`deep_nest_destroy`、`gc_major_during_del`、`vt_deep_nest_destroy`）。
- 判定与 `tools/selfhost_asm_diff.sh --corpus` 同口径：固定 `-O0` 简化开关（`PYADAMAS_NO_RA=1`
  等 ENV）；stage0 `ir -O0` 预筛（失败 = stage0_skip，不计缺口，本底 2 例）；
  pa_compiler `--mode=canonical` 全链；退出非 0 = rejected，首行 stderr = 首错；
  退出 0 = accepted，再和 stage0 比 `<out>.s.ir`、`<out>.s` 逐字节。
- 本次实测：stage0 `build/lead/pyadamas`（sha16=f93880213d8d3951，C++ 源自 12-12 08:13
  无改动）；pa_compiler 由当前 selfhost manifest 拼接 **68 段 / 53,325 行**
  （src_sha=55e6d351fcf18470）用 stage0 -O1 构建 15.6s；全量扫描**墙钟 2.25s**（20 并发）。
- **R60 归因增补**：`tools/selfhost_corpus_gaps.py` 的 `RULE_ORDER` 追加 40+ 条映射，
  把 R56-R59 新增的首错文本（`multiple inheritance`、`class base Enum …`、`del target`、
  `sorted keyword`、`module class …`、`file method .`、`class definition inside function`、
  `next() on …`、`non-ascii bytes literal` 等）归入既有 B01–B28；同时补上原本没有
  `RULE_ORDER` 入口的 B25（with，此前是死桶）。**只影响原先落 B99 的 68 例**，
  已归因用例的归属不变。
- 局限（读表必看）：①首错 = 第一道门，不是唯一缺口；②`cum` 是单门乐观上界；
  ③「影响面/reach」来自 AST 机械证据（construct 族命中率 91-100%，B18/B16 启发式
  只有 13%/31%，只用于相对比较）。完整逐文件映射见 `build/r60-cov-triage/gaps.tsv`。
- 复现（本轨 worktree / 合并后 master 均可）：

```bash
python3 tools/selfhost_corpus_gaps.py --work build/r60-cov-triage --jobs 20 \
    --rescan --reps 12 --audit --json build/r60-cov-triage/report.json \
    --tsv build/r60-cov-triage/gaps.tsv --md build/r60-cov-triage/report.md
```

## 2. 首错桶总表（27 族，535 例）

`count`=首错族；`子族`=按首错文本二次分组的最大子项；`影响面`=该族构造在全部
rejected 文件中的机械命中数（掩蔽上限，启发式）；`effort`=R44 权重（S/M/L/XL，
仅排序用）。每族前 10 代表例见 `build/r60-cov-triage/report.md`。

| 族 | count | 占 rejected | 主要子族（数量） | 代表例 | effort | 依赖族 | 影响面 |
|---|---|---|---|---|---|---|---|
| **B02** 注解形态 | **66** | 12.3% | unknown 注解 28、union/Optional 13、泛型容器 11、Callable 5、类名 2、其他 7 | 196_guarded_vcall、571_union_types、163_stdlib_typing、456_fixedint_pow2、callable_annotation | L | B01、B15、B18 | 226 |
| **B04** import/模块表 | **56** | 10.5% | 成员表 45、import 声明 6、模块类 4、native 实参 1 | 232_json_hard、273_shutil_tree、250_argparse_basic、pathlike_protocol、itertools_chain_variadic | XL | B03 同表；下游 B07/B05/B14/B16 | 161 |
| **B18** 运算/转换矩阵 | **46** | 8.6% | 二元/一元非 int ~15、coerce 提升 ~15、boolop/真值 ~5、comparison 4、augassign 4、其他 3 | 143_datetime_timedelta、169_stdlib_fractions、380_statistics、10_rc、402_early_return_rc | L | B01、B02、B04 | 25（弱证据） |
| **B14** 方法/对象面 | **39** | 7.3% | `.copy` 6、`.sort` 4、bytes 方法 4、file/io 3、`.splitlines`/`.index`/`dict.get`/`.rsplit` 各 2、其余单例 14 | 145_collections_deque、230_tuple_sort、str_rsplit、70_dict_get、275_enablers | M | B01、B04、B06 | 219 |
| **B15** 容器面 | **39** | 7.3% | append/元素洞 21、下标基类型 8、list 字面量 4、slice 3、空 tuple 2、容器属性 1 | 151_gc_generations、206_list_store_kind、15_slice、360_tarfile_tarinfo、seq_concat | L | B01、B02、B18 | 210 |
| **B21** C 互操作 | 26 | 4.9% | cimport/struct/ptr/C 类型（**越界**） | 101_cimport_struct、104_cstruct、110_ptr_deref | XL | 无（纯 C ABI） | 51 |
| **B06** 类体/类对象 | 25 | 4.7% | 字段默认值 8、类体语句 7、need_class_obj 5、装饰器 3、类属性 2 | 09_class、132_dunder_edges、139_class_decorator、130_throw_class | L | B01、B02 | 60 |
| **B12** 签名特性 | 25 | 4.7% | 默认参数 14、关键字实参 5、*args/**kwargs 4、kwonly 2 | 03_functions、dict_update_kwargs、18_starargs、90_functools_final | L | 无（基础） | 119 |
| **B07** async/await | 25 | 4.7% | async function 25（状态机形态超最小子集） | 118_suspend_expr、124_asyncgen_await、131_async_aiter | XL | **B08、B04、B12** | 30 |
| **B22** 语句特性 | 23 | 4.3% | for 目标解构 10、match 6、del 5、切片赋值 2 | 245_regressions、38_match、del_name、17_slice_assign | L | 无（独立） | 46 |
| **B10** 推导式/lambda/set | 22 | 4.1% | set/其他 SEQ 8、list 推导 6、genexpr/集合推导 4、lambda 2、walrus/starred 2 | 69_container_eq、120_comp_lambda、66_genexpr、12_lambda | L | B08（genexpr）、B13、B01 | 71 |
| **B13** 内建/函数值调用 | 20 | 3.7% | make_chan 5（实为 B26 影子）、getattr/setattr 3、unbound/type() 2、其他 10 | 156_dynamic_attr、396_big_builtins、56_re、282_gc_incr_vt_suspend | L | B12、B04、B01 | 254 |
| **B05** 类继承 | 16 | 3.0% | 多继承 8、stdlib 基类（Enum/ABC）5、基类表达式 3 | 37_mi_classbody、164_stdlib_enum、253_configparser_basic | L | **B06、B04** | 38 |
| **B20** 字段隐式推断 | 14 | 2.6% | 全部 = implicit field `= None`/`= []`/非类构造的未知 join | 13_gc、96_unknown_rc、151_gc_generations | L | **B01、B06** | 13 |
| **B16** 迭代协议 | 14 | 2.6% | for None 6（→B08 影子）、dict 迭代 2、list[pathlib] 2、tuple/file/range/int 各 1 | 23_generator、560_pathlib_pysig、506_file_io、448_single_name_iter_guard | L | **B08、B04、B15** | 50 |
| **B08** 生成器 | 13 | 2.4% | yield 超最小子集（for/while/try/参数未注解）10、next() 3 | 180_codepoint_perf、28_yield_from、122_gen_throw | XL | 无（B07 前置） | 55 |
| **B26** 语言扩展 | 13 | 2.4% | go 表达式 12、t-string 1（**越界**） | 220_vthread、228_vthread_drain、t_string | XL | 无（vthread/扩展） | 39 |
| **B17** print/sorted/sum | 11 | 2.1% | sorted keyword 4、print 序列元素 3、sum 2、sorted unknown 2 | 72_sorted_key、439_big_builtins、148_repeat | M | B12、B14、B15 | 90 |
| **B03** from-import | 9 | 1.7% | 成员表 6、from python bridge 3 | 207_cpy_math、decorator_l2、heapq_cross_module_sort | M | **B04 同表** | 93 |
| **B19** 名字解析 | 8 | 1.5% | 模块名影子 6（→B03/B04）、闭包变量 1（→B09）、global 1 | 142_itertools、11_closure、482_try_float_slot | L | B03/B04/B09 | — |
| **B28** 未建模字面量 | 6 | 1.1% | 非 ASCII bytes 4、complex 2 | 176_codepoint、428_join_complex | M | 无 | — |
| **B01** 推断缺口 | 4 | 0.7% | isinstance unknown 2、global 推断 1、注解 1（首门只剩 4，footprint 85） | 328_type_tags_isinstance、234_re_opt | XL | 无（根因） | 152 |
| **B29** sys/time 成员 | 4 | 0.7% | sys.float_info/executable/version_info/exc_info | sys_float_info、time_struct_time | M | **B04 同表** | — |
| **B11** f-string 转换 | 3 | 0.6% | !r/!s/!a 与自定义 `__format__` | 36_fstring、fstring_edges | S | B14 | 4 |
| **B09** 嵌套定义 | 3 | 0.6% | 函数内类定义 3 | 135_hetero_tuple、155_exc_value | XL | B06 | 28 |
| **B23** 异常控制流 | 3 | 0.6% | 非白名单异常类 2、legacy try/finally 1 | net_basic、270_zipfile_basic | L | B06 | 9 |
| **B25** with | 2 | 0.4% | 上下文管理器类形态 | 326_contextlib、536_contextlib_accept | L | B06、B04 | 26 |
| **B24** 解包赋值 | 0 | — | （R55-R59 已清） | — | M | 无 | 2 |
| **B27** canonical 断言 | 0 | — | （本轮 0） | — | L | 无 | — |

注：B18 的机械证据弱（13%），按同文件 cooccur 看掩蔽：B02×23、B13×21、B15×19、
B14×15、B04×13。B21+B26 共 39 例（7.3%）按 R44 负结论判**越界**，纯 Python 分母 709。

## 3. Top 5 族子族明细（R61 拆批依据）

### B02 注解形态（66）——不是一个任务，是四个

| 子族 | 数 | 缺的能力 | 依赖/建议 |
|---|---|---|---|
| unknown 注解/字段 | 28 | stage0 推断出 unknown 的注解（`annotation type unknown`、`class member type unknown (field …)`）需 unknown 域建模 | **随 B01**，不在 B02 批内 |
| union/Optional/窄化 | 13 | `X or None`、`X or Y` 形参与返回，及 isinstance/is None 窄化后的 union | 需 B18 窄化模型；可先做「保持 union 文本 + 调用点按已知分支」 |
| 泛型容器注解 | 11 | `list[uN]`、`set[int]`、`deque[...]`、`range[int]` 等容器域 | **随 B15**；annotation→容器类型表同源 |
| Callable/函数类型 | 5 | `func(int) -> int` 文本的注解、字段、返回 | 需 B13 函数值域；小批（S/M） |
| 类名/未知名注解 | 2 | `Name(Point)`、`Name(unknown)` 前置引用/桥接类 | B21/B04 影子 |

### B04 模块/成员表（56）——一张表的三个面

| 子族 | 数 | 缺的能力 | 备注 |
|---|---|---|---|
| 模块成员表 | 45 | `import X member Y (模块成员表未建模)`：json/os/time/random/collections/operator/struct/functools/logging/errno/subprocess/urllib/heapq/dylib… | pysig 表 + `mod_fn_row` 驱动，**按模块拆批可并行**；R57-R59 已建基础设施 |
| import 声明 | 6 | `import itertools` 等模块本身未进 native/纯 Python 模块表 | 与 B03 同表，按模块族补 |
| 模块类（module class） | 4 | `argparse.ArgumentParser`、`collections.deque` 等类形态/方法表 | 复用 R57 natcls 基础设施；B04 内第三批 |
| native 实参转换 | 1 | `open(Path(...))` 的 pathlike→str | 随 file/io + pathlib |

### B18 运算/转换矩阵（46）——跨族第二道门

- **二元/一元非 int ~15**：datetime/timedelta、fractions、big、bytes/str 运算 → 依赖 B04 模块类或 B14 方法；
- **coerce 提升 ~15**：`list[int]→list[float]`、tuple 逐元素转换、dict 洞填充、unknown↔float、`int→str`、union 收窄 —— 跨族通用能力，B14/B15/B17/B02 都会用到；
- **boolop/真值 ~5**（混合 int/float、容器真值、re.Match|None）、**comparison 4**、**augassign 4**、其他 3。

建议拆两批：①纯类型矩阵（coerce/boolop/truthiness/comparison/augassign，不依赖模块类）先做；②stdlib 类运算符随 B04。

### B14 方法面（39）——条目多但每项小

- 26 个 `method call .<name>` 单例 + `.copy`6/`.sort`4/bytes 4/file-io 3/`.splitlines`/`.index`/`.rsplit`/`dict.get` 各 2；
- 方法表 = 返回类型 + rt 调用映射（stage0 `method_ret_ty` 同源），每项 S/M；file/io 3 例（`fileno`、`write(unknown)`、`open(int fd)`）需先有 file 对象面；
- 影响面 219（用方法的程序几乎都会碰），是 **R61 性价比最高的批量轨**。

### B15 容器面（39）——一半是 unknown 洞

- **append/元素洞 21**：`a = []` 后 `a.append(...)` 的元素域由使用点填（stage0 推断）→ **归 B01 根轨**；
- **非洞 18**：下标基类型 8（`b[0]=…` 的容器基类型/assignment 形态）、list 字面量元素类型 4、slice 3、空 tuple 2、容器属性 1 → 可独立小批。

## 4. 依赖关系图

### 4.1 分层（箭头 = 前置 → 依赖方）

```
根层（无前置，可立即开工）
  B01 unknown/类型洞  ──┬─→ B02(unknown 注解 28)   ──→ B05/B15/B17/B07
   (footprint 85)      ├─→ B15(append 洞 21)
                       ├─→ B20(字段 join 14)
                       ├─→ B18(unknown coerce 10)
                       └─→ B14(unknown receiver)/B13(动态调用)/B17(sorted unknown)/B08(for-gen None 6)

  B04 模块/成员表  ────┬─→ B03/B29（同一张表）
   (56 + 影子)         ├─→ B07 asyncio 类/方法表（B07 25 例全部命中 B04）
                       ├─→ B05 stdlib 基类 Enum/ABC 5
                       ├─→ B14 native/file 方法（deque.append、file.fileno…）
                       ├─→ B16 pathlib/file 迭代 3
                       ├─→ B18 stdlib 类运算符（datetime/fractions 等）
                       └─→ B25 io/contextlib 类

  B06 类体/类对象 ─────┬─→ B05 继承（thunk/布局；B05 16 例全部命中 B06）
                       ├─→ B17 print 类实例 2 / B14 虚调用
                       ├─→ B23 异常类 / B25 with 类
                       └─→ B20 字段 join（+B01）

  B12 签名 ────────────┬─→ B13 内建 kwargs / B17 sorted key 4
                       └─→ B07 async 方法（签名/默认/关键字）

  B08 生成器状态机 ────┬─→ B07 async（共用 suspend ABI；18/25 B07 例命中 B08）
                       ├─→ B10 genexpr 4 / B16 for-gen None 6 / B13 next 3
                       └（R59 lower_gen 最小子集已落地；剩余=循环/try/未注解形态）

  B18 coerce 框架 ─────┬─→ B15 容器提升 / B14 方法返回转换
                       ├─→ B02 union 窄化 / B17 打印与排序
                       └（与 B01 互为输入：类型来源靠 B01，转换规则在 B18）

  B22 语句 lower（独立）  B28 字面量（独立）  B11 f-string（→B14 repr/format）

越界层（R44 判 out of scope，M1 若要求 100% 才做）
  B21 cimport/struct/ptr（26）   B26 go/vthread/t-string（13，其中 B13 的 make_chan 5 例是其影子）
```

### 4.2 关键依赖边（附证据）

| 前置 → 下游 | 证据 |
|---|---|
| B01 → B02 | 28/66 B02 例首错就是 `annotation type unknown`/`class member type unknown`；B02 同文件命中 B01 证据 32 例 |
| B01 → B15 | 21/39 B15 例是 append/元素洞（`a = []` 后 append 具体类型）；`151_gc_generations` 等 |
| B01 → B20 | B20 全部 14 例 = implicit field `= None`/`= []`/非类构造的未知 join |
| B01 → B18 | 10/46 B18 例首错带 unknown（`coerce unknown↔float`、`augassign rhs unknown` 等） |
| B04 → B07 | B07 25/25 例同文件命中 B04 证据（asyncio 模块类/成员表） |
| B04 → B05 | Enum/ABC 基类 5 例必须是「模块类」才能做继承；`164_stdlib_enum`/`539_enum_abc` |
| B04 → B14 | deque.append 等原生类方法、file 对象方法、pathlike 实参 |
| B06 → B05 | 16/16 B05 例命中 B06 证据（类体/类对象先得建模）；R55 单继承=两者同做 |
| B08 → B07 | 18/25 B07 例命中 B08 证据；R59 lower_async/lower_gen 共用 suspend ABI |
| B12 → B13/B17 | 内建关键字实参（`sorted(key=)` 4 例属 B17）、方法 kwargs 4 例 |
| B15 → B16 | 异构 tuple/list 解包迭代；B16 同文件命中 B15 证据 7 例 |
| B18 → B15 | 容器元素提升/收窄（`list[int]→list[float]`、`tuple[int,int]→tuple[unknown,…]`） |

### 4.3 掩蔽实证（R44 工具缓存 → R60 迁移矩阵，532 例重复拒绝）

- **331 例（62%）首错族不变**，201 例（38%）被推向下一道门。旧族「排水率」
  （= 该族旧 rejected 中已 accepted + 首错已移走 的比例）：

| 旧族 | 旧数 | 已 accepted | 仍同族 | 已移走 | 排水率 | 解读 |
|---|---|---|---|---|---|---|
| B01 | 55 | 8 | 1 | 46 | **98%** | 首门基本清完，剩余转入 B02/B14/B18/B10 等下游 |
| B09 | 12 | 4 | 1 | 7 | 92% | 闭包已做，剩函数内类定义 |
| B17 | 33 | 26 | 4 | 3 | 88% | R56 covunk 清掉数值面 |
| B13 | 63 | 11 | 10 | 42 | 84% | 内建面已补，剩余散入 B18/B04/B16/B15 |
| B16 | 31 | 15 | 5 | 11 | 84% | 迭代已补，剩 for-gen None→B08、pathlib→B04 |
| B03 | 18 | 3 | 5 | 10 | 72% | from-import 表部分补 |
| B18 | 45 | 20 | 15 | 10 | 67% | 已做一部分，剩 coerce/未知 |
| B05 | 26 | 7 | 10 | 9 | 62% | R55 单继承；剩多继承/Enum |
| B04 | 90 | 32 | 39 | 19 | 57% | 模块表已大批补，长尾仍最大 |
| B15 | 42 | 10 | 21 | 11 | 50% | 一半是 unknown 洞（未做） |
| B19 | 8 | 3 | 5 | 0 | 38% | 几乎全是模块表影子 |
| B02 | 75 | 8 | 51 | 16 | 32% | 注解矩阵是硬骨头 |
| B06 | 31 | 0 | 23 | 8 | 26% | 几乎未动 |
| B08 | 9 | 0 | 7 | 2 | 22% | R59 只做最小子集 |
| B14 | 27 | 5 | 22 | 0 | **19%** | 几乎未动、条目多——R61 最大快赢 |
| B07 | 24 | 1 | 20 | 3 | 17% | async 硬，R59 最小子集只进 1 |
| B22 | 15 | 1 | 13 | 1 | 13% | 几乎未动 |
| B12 | 23 | 1 | 21 | 1 | **9%** | 几乎未动（签名基础） |
| B10/B20/B21/B26/B11/B28/B29 | 58 | 0 | 58 | 0 | 0% | 完全未动（B21/B26 越界） |
| 合计（另 B23 1/B24 2/B99 1 未列） | 689 | 157 | 331 | 201 | 22.8% | 532 仍 rejected、157 转 accepted |

- 旧 → 新迁移主要方向（拓扑佐证）：B13 → B18×8 / B04×8 / B16×5 / B15×4；
  B01 → B10×5 / B14×5 / B18×5 / B04×4 / B13×4 / B22×4 / B20×3；
  B06 → B05×6；B15 → B17×3；B02 → B18×5 / B07×3。

结论：R56-R59 已把「第一波容易的族」抽干；**R61 的增量集中在从未动过的
中族（B14/B12/B22/B06/B10/B20）和大族的深水子族（B02 union/泛型、B04 长尾、
B18 coerce、B01 unknown）**。

## 5. R61 覆盖优先级 Top 10

排序原则：①依赖就绪（不被未做前置卡住）；②每轮可并行拆批（>2 子批的更优）；
③首错数 × (1+掩蔽增益) / effort；④历史排水率低者优先（未试过的族）。
参考：R56-R59 三轮把旧 689 rejected 转成 157 accepted（22.8%），单轨一轮实际
+3~11 例。R61 若 8-12 轨按此表执行，预计 **+30~50 accepted**（→ 240~260，32-35%）。

| # | 轨 | 首错 | 子批（可并行） | effort（代理·轮） | 依赖 | 预期 +accepted |
|---|---|---|---|---|---|---|
| 1 | **B04 模块/成员表扩批**（含 B03/B29/B19 模块影子） | 56+9+4(+6) | 按模块族 4-5 批：json/os/time/random/collections；operator/struct/functools/logging/errno；subprocess/urllib/zipfile/tarfile；argparse/configparser/dylib；module class 收尾 | 2-3 | 无（基础设施已备） | +20~30 |
| 2 | **B14 方法/对象成员表** | 39 | list/dict 方法、str 方法、bytes 方法、file/io + native 类方法 4 批 | 1-1.5 | B01/B04/B06 仅少数子项 | +12~20 |
| 3 | **B01 unknown/类型洞根轨**（含 B02-unknown/B15 洞/B20） | 4(+85 footprint) | ①unknown 值域运算/方法分派 ②类型洞按使用点填（append/下标/字段） ③inference 保真（对拍 stage0 IR） | 2-3 | 无（根轨，长杆，首日启动） | +15~25（跨族） |
| 4 | **B18 coerce/窄化矩阵** | 46 | ①纯类型矩阵（coerce/boolop/truthiness/comparison/augassign） ②stdlib 类运算符（随 B04） | 1.5-2 | B01（类型来源）、B04（类运算） | +8~15 |
| 5 | **B15 容器面（非洞 18）** | 39(18) | 下标基类型/切片/字面量/空 tuple 3 批；洞 21 随 #3 | 0.5-1 | B02/B18 | +6~10 |
| 6 | **B22 语句面** | 23 | for 目标解构 10（快）、del 5、match 6、切片赋值 2，共 4 批 | 1 | 无 | +8~12 |
| 7 | **B12 签名面** | 25 | 默认参数、kwargs、*args/**kwargs、kwonly 4 批；优先默认参数（14） | 1.5-2 | 无（基础，B13/B17/B07 前置） | +8~12 |
| 8 | **B06 类体/类对象** | 25 | 字段默认值 8、类体语句 7、need_class_obj 5、装饰器/属性 5 | 1-1.5 | B01/B02（字段） | +6~10 |
| 9 | **B10 推导式/lambda/set** | 22 | set/SEQ 字面量 8（快）、list 推导 6、lambda 2、genexpr 4（随 B08） | 1-1.5 | B08（genexpr）、B13 | +6~10 |
| 10 | **B08 生成器扩展** | 13 | ①循环/try 内 yield 状态机 ②next()/send 协议 ③for-gen 类型推断 | 1.5-2 | 无（B07 前置） | +4~8（并为第二波 B07 铺路） |

**第二波（R61 后半或 R62）**：B05 多继承+Enum/ABC（16，依赖 B06+B04）、B13 内建面（20，5 例 make_chan 实为 B26）、B17 print/sorted/sum（11，依赖 B12/B14）、B07 async（25，依赖 B08+B04，XL）、小族清扫（B11 3/B28 6/B09 3/B23 3/B25 2/B03 9/B29 4，合计 30，1 轮可清）。

**不建议 R61 投入**：B21 cimport/struct/ptr（26）+ B26 go/vthread/t-string（13）= 39 例（7.3%），R44 已判越界；若 M1 目标改为 748/748 全量，需单独立项（B21 估 4+ 轮、B26 2-3 轮），且 B26 会连带 B13 的 5 例 make_chan 影子。

**排班建议**：#3（B01 根轨）必须首日启动；#1/#2/#6/#7 并行做第一批（无依赖、可拆批）；
#4/#5 等 #1/#3 第一批落地后接力；#8/#9/#10 视代理余量插空。每批结束复测
`accepted + IR/asm 逐字节`，并用本工具 2-3s 重扫刷新分布（首错会漂移）。

## 6. accepted 正确性债（13 例，建议 R61 P0 小轨清零）

accepted 211 中 **10 例 IR 不逐字节、3 例 asm 不逐字节**（都能跑，但和 stage0 不一致；
M1 判据是逐字节，因此是债不是缺口）：

| 类别 | 例 | 差异 | 归因/修法 |
|---|---|---|---|
| 类型推断宽化 | 21_decorator、486_dict_bump、420_loop_opt_copy_slot_bce、dyn_assign_type_check、hugepage_list、unknown_len_probe、488_cmp_bool_vec | 全局/形参/槽/容器元素类型 pa 给 unknown 或丢 bool kind（如 `func(unknown)->unknown` vs `func(func(int,int)->int)->…`；`list[bool]` vs `list[int]`） | stage0 推断结果保真（B01/B02 轨）：按使用点补推断，不要继续放宽 unknown |
| rc kind | 306_borrow_exc | `pa_rc_dec` vs `pa_rc_dec_unknown`（8 处） | unknown 异常值的 rc kind 判定（S） |
| 字符串池序 | 556_re_pysig | `const.str #23/#19` 顺序差（1 hunk） | re 模块 pysig 常量 intern 顺序（S） |
| 指令编号漂移 | 495_exception_semantics | 前置多发指令 → `%50` vs `%53`（31 hunks） | 先定位首个多余指令（rc cleanup/异常上下文），修后编号自然对齐 |
| unknown-index 谓词 | threading_lock、with_lock、with_stringio | pa 缺 1 行 `call pa_disable_unknown_index` | `asm_emit.module_has_unknown_vreg` 过近似：stage0 `unknown_only_in_containers` 对「unknown 只在容器元素域」会关索引；补该谓词即 3 例清零 |

建议：4 个可单点清的（306/556/495/488）+ asm 谓词（S）先清；其余 6 例类型宽化随 B01/B02 轨
逐例对拍。验收：accepted 211 **全部 IR+asm 逐字节**（即 211/211）后再扩大覆盖面。

## 7. 与 R44 基线的对照（口径差异已标注）

- R44 首跑：739 例、accepted 38、27 桶；工具缓存最近快照（R44-R46 间）：739 例、
  accepted **48**（本文迁移矩阵用它，非 R44 文档首跑值）。R56/R58/R59 覆盖轨迹：
  133（R55）→ 163（R56）→ 199（R58）→ **211**（R59）。
- 桶数 27 不变；首错结构从「B04 import 179 / B02 注解 107 / B03 from-import 41」
  变为「B02 66 / B04 56 / B18 46 / B14 39 / B15 39」——**大网关拆成深水子族**，
  单族修复的边际收益下降（见 §4.3 排水率表）。
- R56-R59 实际做法：R56 cover2 做 B05 单继承（26→8）、covunk 做 B16/B17、covasync
  清 B09；R58 covinf B01 +5、B13 +6、B04 模块表起步、B07 最小子集；R59 cov-gen
  B08 +10、cov-b07 async +6、cov-unk unknown +11。**与本文「先清第一门」的路径一致，
  也解释了为什么剩下的族都低排水率**。
- 下一步（R60 在途波 2 合并后）：首错分布会再漂移（p60-cov-async3/gen2/b13b/exc2/
  mod2/set/class 等轨分别动 B07/B08/B13/B23/B04/B10/B05 面），R61 开工前用 §1 命令
  重扫一次（2-3s）刷新本表。

## 8. 附录

### 8.1 本轨产物

- `build/r60-cov-triage/report.md`：自动生成的 27 桶全量明细（每桶代表例/cooccur/audit）；
- `build/r60-cov-triage/report.json` / `gaps.tsv`：逐文件首错/归桶/IR/asm 判定；
- `build/r60-cov-triage/scan.json`：扫描缓存（含 stage0/pa_compiler sha + 语料指纹）；
- `tools/selfhost_corpus_gaps.py`：RULE_ORDER 增补（本轨唯一代码改动，只读分析工具）。
- `--repro` **未刷新**：R44 的 24 只最小 repro 现 10/24 命中（其余已被 R55-R59 实现、
  跑出 ACCEPT）；若要当 R61 回归基线，需按本表子族重造。

### 8.2 R60 归因规则增补清单（B99 68→0）

B01：`isinstance of unknown`、`cannot infer type of global`；B04：`module class …`、
`原生模块类 …`、`native 调用实参类型 …`；B05：`multiple inheritance`、`class base expression`、
`class base … is not a supported class`；B08：`next() on …`；B09：`class definition inside function`；
B12：`print keyword argument …`；B13：`unbound method …`、`type() on …`；B14：`dict.get …`、
`file method .`、`file.write(`、`open path type …`；B16：`iterable type …`；B17：`sorted keyword`、
`sum argument count`、`print sequence element …`；B18：`truth value of …`、`ifexp branch types …`、
`comparison str with …`、`unary not …`、`str() on …`；B22：`del target`；B23：
`except of non-builtin exception …`、`legacy try/finally`；B25：`with requires a class instance …`；
B28：`non-ascii bytes literal`。

### 8.3 stage0_skip（2 例，不在口径内）

`340_exc_class_value.py`、`341_io_stringio.py`：stage0 `ir -O0` 自己拒绝，canonical 分母
应为 746（748-2）；现有 accepted 211 的分母也按 746 计。
