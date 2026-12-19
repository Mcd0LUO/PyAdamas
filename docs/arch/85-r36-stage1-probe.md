# 85 — R37 stage1 前端里程碑探针：拼合前端 stage0 基线 739/739 tokens、734/734 ast；pa_compiler 首墙 list[Node]（pre-scan），距 stage1 还差 20 项

> 状态：R37（goal round 10）并行子代理 probe1；分支 p45-probe1；基线 e8a964f0（集成树 p44-int HEAD，含 R35+R36）。
> stage0 = 主仓库 build/lead/pyadamas（0.952，唯一构建者；本轮未构建 C++ 编译器，未改 src/ runtime/ 后端/opt，未改 selfhost/*.py 主体）。
> 本轮新增：tools/selfhost_stage1_probe.sh + tools/selfhost_stage1_probe.py + 本文档。
> 复现：bash tools/selfhost_stage1_probe.sh --corpus-limit 0（本机 52s；默认 30 例约 19s）。

## 0. 结论（先看这个）

| 口径 | 结果 | 证据 |
|---|---|---|
| stage0 基线：拼合 L3 全前端（lexer 改名 + parser + desugar + 双模 driver） | tokens 739/739、ast 734/734 逐字节（tests/run 全语料；stage0 ast 本身拒绝的 5 个文件跳过） | §2 |
| L1 裸 parser（无 desugar） | 681/734 与 stage0 ast 相同；53 例差异全部是 desugar-scope（L2 对 stage0 全对上）→ 拼合与 driver 无可疑 | §2 |
| pa_compiler canonical 分层 | 0/4 接受。L0（lexer-only）首错 statement leaf Import sys（lexer.py:6）；L1/L2/L3 首错 list element type Node（parser.py:32，Group.kids）——类签名 pre-scan 先于语句，所以 fused frontend 的首墙不是 import | §3 |
| pa_compiler native 分层 | 0/4：首错 CLASSDEF / unsupported annotation: ArgRec（类/类注解未建模）；但 io/str/ord/for-list 子集能过（R33 遗留）→ native 不是 stage1 路线，仅可当语义参考 | §3 |
| 距 stage1-frontend 的缺口 | 20 项（G1..G20）；最小 repro 55 例，55/55 是 stage0 合法 pa（逐例 stage0 build+ir 双验证），canonical 缺/已支持状态逐例实跑 | §5 |
| 缺口分布 | pre-scan 3 项（G1/G2/G3）；lower+asm 复刻 17 项；runtime 侧所需函数已齐（见 §7），不需要动 C++/runtime | §5/§7 |

一句话：stage0 已证明「拼合前端 + 双模 driver」合法且对拍 100%；pa_compiler 还差 20 个 canonical 能力，其中 3 项是 pre-scan 墙，其余按「lower+asm+asm_cases 逐字节」老流程补即可，且 runtime 符号现成。

### 0.1 关键新发现

1. fused frontend 首墙 ≠ lexer-only 首墙：lexer.py 单独编译首错是 Import sys；但拼合后 canonical 先做类签名 pre-scan，parser.py 的 Group.kids: list[Node] 先撞 list element type Node。lead 消息里的「Import sys → ord/chr」链已在 lexer-only 上复现（去 import 诊断变体首错即 call to unknown function ord）。
2. lexer.py 与 parser.py 有 4 个顶层重名（Lexer/read_source/utf8_char/main）——直接 cat 拼接不合法（后定义会覆盖前一个）。本轮用确定性改名（lexer 副本 → TokLexer/read_source_tok/utf8_char_tok）证明拼接可行，且 L3 顶层重名=0。
3. 现有 census 的 method:UNSUP 列不可当缺口：前端大量 self.xxx() 自方法（类方法 canonical 已支持），按名字 white-list 会把它们全算成缺口。本文的 G1..G20 全部经「最小 repro 实跑 pa_compiler」钉过，不靠 census 猜。
4. 前端源不需要：lambda/生成器/嵌套 def/默认参数/*args/类继承/类装饰器/isinstance/from-import（拼合后）。这些 REF 例保留在 matrix 里，当前也被拒绝，但不是 stage1 的必补项，不要做。
5. need_class_obj（canonical 要求每个类有构造点）对前端不是问题：lexer/parser/desugar 共 12 个类静态核验全部有构造点；E3 诊断变体报 never constructed 只是因为诊断 driver 不构造类，属诊断产物。

## 1. 方法与口径（可复现）

- 工具：tools/selfhost_stage1_probe.sh（薄壳）→ tools/selfhost_stage1_probe.py（全部逻辑）。只读 selfhost/*.py，生成物全部写 work 目录（默认 mktemp，--keep/--work 可留）。
- 分层拼合（不修改仓库源文件）：
  - L0 = lexer.py 去掉尾部 main + tokens driver（读 argv[1] → Lexer.run → sys.stdout.write(join(out))）
  - L1 = parser.py 去掉尾部 main + 裸 ast driver（parse_source → dump_module，无 desugar）
  - L2 = parser + desugar（去掉 from parser import 行）+ ast driver（parse → desugar_module → dump_module）
  - L3 = lexer 改名副本 + parser + desugar + 双模 driver（argv[1] ∈ {tokens, ast}）
  - 诊断变体 E0/E3 = 去掉 import sys 的 L0/L3（非合法 stage1 源码，只看 import 之后的下一堵墙）
- 语料：tests/run/*.py 共 739 个；stage0 tokens 成功 739、stage0 ast 成功 734（5 个 stage0 ast 拒绝，跳过）；逐文件比对 stdout 与退出码（全 0）。
- pa_compiler：按 tools/selfhost_e2e.sh 同款拼合（parser 去 main + asm 去 main + lower + pa_compiler = 13560 行），stage0 build -O2；canonical/native 两种模式逐个尝试，记录 rc + stderr 首条错误。
- 最小 repro 矩阵：55 例内嵌脚本；每例先 stage0 build -O0 + stage0 ir -O0 双验证是合法 pa，再跑 pa_compiler canonical/native。
- 缺口普查三层口径：① 现有 tools/selfhost_gap_census.py 的 TOTAL 静态上界（只作参考）；② 本脚本细化口径（注解分类 / 运行期 API / 语义构造，轻量类型推断，首现 file:line）；③ 分层口径（拼合后实际交给 pa_compiler 的源）。
- 机器：本机（Linux x86-64，8 核）；时间数字随机器浮动。

## 2. stage0 基线（拼合合法性 + 输出等价，tests/run 全量）

| 层 | 拼合源码 | stage0 -O2 构建 | 对拍结果 |
|---|---|---|---|
| L0_lexer | 1001 行 | 248 ms | tokens 739/739 逐字节 |
| L1_parser | 2954 行 | 887 ms | 裸 ast 与 stage0 ast 相同 681/734；差异 53 例全为 desugar-scope（L2 对 stage0 全对上） |
| L2_frontend | 4748 行 | 1575 ms | ast 734/734 逐字节 |
| L3_full | 5743 行 | 1753 ms | tokens 739/739、ast 734/734 逐字节 |

- 全量探针（含 4 层 stage0 构建、pa_compiler 构建、4 层×2 模式尝试、55 case、census、全语料对拍）52s；默认 --corpus-limit 30 约 19s。
- L3 拼合后顶层 class/def 重名 = 0（脚本自检）。
- 结论：「lexer+parser+desugar+driver」拼合件本身是合法 pa，且输出与 stage0 逐字节一致；pa_compiler 拒绝的全部原因都来自它自己的 canonical/native 子集，不是拼合或 driver 的问题。

## 3. pa_compiler 现状（首错表）

### 3.1 分层（canonical 全被拒绝；首错定位为脚本近似）

| 层 | canonical 首错 | native 首错 |
|---|---|---|
| L0_lexer | statement leaf Import sys（lexer.py:6） | statement kind CLASSDEF (ClassDef(Lexer)) |
| L1_parser | list element type Node（parser.py:32） | unsupported annotation: ArgRec |
| L2_frontend | list element type Node（parser.py:32） | unsupported annotation: ArgRec |
| L3_full | list element type Node（parser.py:32） | unsupported annotation: ArgRec |

### 3.2 selfhost 单模块

| 模块 | canonical 首错 | native 首错 |
|---|---|---|
| lexer.py | statement leaf Import sys | statement kind CLASSDEF (ClassDef(Lexer)) |
| parser.py | list element type Node | unsupported annotation: ArgRec |
| desugar.py | annotation Name(big)（desugar.py:20） | unsupported annotation: Node |
| frontend.py | import（from-import） | from-import |

### 3.3 诊断变体（去 import sys，非合法 stage1 源码）

- E0_lexer_noimport：首错 call to unknown function ord → 复现 lead 的 Import sys → ord/chr 链。
- E3_full_noimport：首错 class TokLexer is never constructed（诊断 driver 不构造类所致，非真实缺口）。

## 4. 缺口量化（口径见 §1）

### 4.1 现有 tools/selfhost_gap_census.py TOTAL（static 上界，仅参考）

ann_unsup=653 | node:Import=2 | node:ImportFrom=1 | node:ClassDef=12 | node:Dict=7 | node:Subscript=560 | node:Slice=41 | node:BoolOp=355 | node:Raise=66 | node:Try=2 | node:Tuple=38 | call:ord=59 | call:chr=57 | call:open=3 | call:str=17。
注意：method:UNSUP:* 一列（数千）对本前端无意义（自方法），不要当缺口读。

### 4.2 细化口径（原文件；首现 file:line 为轻量类型推断近似）

| counter | lexer.py | parser.py | desugar.py | 首现 |
|---|---|---|---|---|
| import | 1 | 1 | 0 | lexer.py:6 |
| ann:list[class] | 0 | 44 | 1 | parser.py:32 |
| ann:tuple | 0 | 7 | 0 | parser.py:220 |
| ann:dict[class] / list[dict] | 0 | 0 | 3 / 1 | desugar.py:670 |
| ann:u64 / ann:big | 8 / 0 | 0 / 0 | 0 / 23 | lexer.py:576 / desugar.py:20 |
| dict_literal | 4 | 0 | 3 | lexer.py:206 |
| subscript / subscript_str_typed | 147 / 44 | 196 / 47 | 217 / 8 | lexer.py:33 |
| slice | 20 | 14 | 13 | lexer.py:91 |
| cmp_str_typed | 144 | 447 | 281 | lexer.py:45 |
| boolop | 76 | 189 | 90 | lexer.py:55 |
| raise / try | 22 / 0 | 44 / 2 | 0 / 0 | lexer.py:445 / parser.py:1197 |
| for_other / for_heap_list_typed / for_str_typed | 1 / 0 / 1 | 49 / 13 / 7 | 125 / 22 / 1 | parser.py:98 |
| tuple_expr | 4 | 29 | 5 | lexer.py:183 |
| empty_list_ann:nonint | 6 | 29 | 15 | lexer.py:33 |
| fstring_spec | 3 | 0 | 0 | lexer.py:321 |
| call:ord / chr / bytes / open / format / cast_u64 | 11/8/3/1/0/6 | 46/49/3/2/3/0 | 2/0/0/0/0/0 | lexer.py:10 / :24 / :26 / :141 / parser.py:2316 / lexer.py:576 |
| mcall:join / decode / read / close / pop / insert | 7/3/1/1/0/0 | 11/3/1/2/2/2 | 0/0/0/0/2/0 | lexer.py:38 |
| sys.argv / sys.exit / sys.stdout | 2/0/1 | 1/1/0 | 0/0/0 | lexer.py:992 |
| big_literal | 2 | 0 | 2 | lexer.py:577 |

### 4.3 分层口径（拼合后实际交给 pa_compiler 的源）

| counter | L0 | L1 | L2 | L3 |
|---|---|---|---|---|
| import | 1 | 1 | 1 | 2 |
| ann:list[class] | 0 | 44 | 118 | 118 |
| ann:tuple | 0 | 7 | 7 | 7 |
| ann:dict[class] | 0 | 0 | 3 | 3 |
| ann:u64 / ann:big | 8 / 0 | 0 / 0 | 0 / 23 | 8 / 23 |
| dict_literal | 4 | 0 | 3 | 7 |
| subscript / slice | 148 / 20 | 198 / 14 | 415 / 27 | 563 / 47 |
| boolop | 76 | 189 | 279 | 355 |
| raise / try | 22 / 0 | 44 / 1 | 44 / 1 | 66 / 1 |
| for_other | 1 | 49 | 174 | 175 |
| tuple_expr | 4 | 29 | 34 | 38 |
| empty_list_ann:nonint | 6 | 29 | 44 | 50 |

## 5. 缺口清单（G1..G20，每项都有最小 repro + 期望 IR；case 源码在 tools/selfhost_stage1_probe.py 的 CASES，运行为 work/cases/<name>.py）

所有 case 均 stage0 合法（55/55）：canonical 缺的每一项都会打印真实首错；REF/OK 例用于区分「目标不在用」和「已支持」。

| id | 缺口 | count（L3 口径） | 首现 | 最小 repro case | canonical 首错 |
|---|---|---|---|---|---|
| G1 | list[类] 容器类型（list[Node]/list[Tok]/list[Group]/list[ArgRec] 的注解/字段/参数/返回） | 118（ann）+ append 317 中 list[类] 部分 | parser.py:32 | class_list_field / list_class_append | list element type Node |
| G2 | tuple 类型（注解 tuple[...] + 字面量 + 下标） | 45（ann 7 + expr 38） | lexer.py:183 | tuple_idx / tuple_literal | annotation Subscript |
| G3 | dict[str, 类] / list[dict[str, 类]] 注解 | 4 | desugar.py:670 | dict_class_ann / list_dict_ann | dict key/value type |
| G4 | 模块级 import sys | 2 | lexer.py:6 | import_sys | statement leaf Import sys |
| G5 | sys 运行期 API：sys.argv / sys.stdout.write / sys.exit（/stderr） | 7 | lexer.py:992 | sys_argv / sys_stdout_write | （先被 G4 拦）Import sys |
| G6 | ord/chr 内建 | 116（59 ord + 57 chr） | lexer.py:10 | ord_chr | call to unknown function chr |
| G7 | bytes：bytes([...]) / .decode() / str.encode()（含 bytes 迭代） | 14 | lexer.py:26 | bytes_decode / str_encode | call to unknown function bytes |
| G8 | 文件 I/O：open/read/close（read_source 读输入） | 8 | lexer.py:141 | open_read | call to unknown function open |
| G9 | u64 标量（注解/常量/cast_u64/算术/比较） | 14 | lexer.py:576 | ann_u64 / cast_u64 | annotation Name(u64) |
| G10 | big 类型（注解/大整数字面量/算术/比较） | 27 | lexer.py:577 | ann_big | annotation Name(big) |
| G11 | dict 值语义：字面量/下标读写/in（含类字段 dict） | 237（dict_literal 7 + 属性下标 221 上界 + in 5） | lexer.py:206 | dict_literal / class_dict_field / in_dict | expression kind LABELED |
| G12 | str 比较（==/!= 与 < <= > >=） | 872 | lexer.py:45 | str_eq / str_eq_lit / str_lt | comparison on non-int |
| G13 | str 方法 join/split 类 + format() 内建 + f-string spec | 28（join 18 等；endswith/rfind 已支持） | lexer.py:38 | str_join / format_builtin / fstring_spec | method call .join |
| G14 | list.pop / list.insert | 6 | parser.py:434 | list_pop / list_insert | method call .pop |
| G15 | raise / try-except | 68 | lexer.py:445 | try_except / raise_stmt | statement kind TRY |
| G16 | for 迭代堆元素 list：list[str] / list[类]（+ for c in str） | 44（for_other 175 上界） | lexer.py:680 | for_list_str | for iterable type list[str] |
| G17 | 空 list 字面量按注解定元素类型（xs: list[str] = []） | 50 | lexer.py:33 | empty_list_str_ann | coerce list[int] -> list[str] |
| G18 | BoolOp 堆值语义（str 等操作数的 a and b） | 0 确定 / 355 BoolOp 上界 | - | boolop_value_str | boolop on str |
| G19 | str 下标读/切片 | 146（str 下标 99 + slice 47） | lexer.py:45 | str_index / str_slice | subscript base type str |
| G20 | 属性 AugAssign（self.x += v） | 38 | lexer.py:309 | class_field_aug | non-name augassign target |

### 5.1 每项的期望（stage0 IR 关键形态，均已用 stage0 ir -O0 实测）

- G1：list.new{} ; list[Node]；field.get %base+8 ; list[Node]；pa_list_append(base, v, 1)（第 3 参 1=堆元素）；带 list[类] 字段的类要发 .Ldtor/.Lgcrel（stage0 实测：Holder 的 .Lvtmeta 第 9/10 字为 .Ldtor1/.Lgcrel1）；下标 index.get 返回类类型。
- G2：tuple.new{%a, %b} ; tuple[str, int]；下标 index.get.unchecked base[idx] ; <elem>（tuple 越界不检查）。
- G3：lower 扩 ann_ty 的 dict 值类型为堆对象；asm dict 字段判堆、dtor/gcrel 同 G1；数值 RC 口径按 stage0 ir -O0。
- G4：import sys 无 IR（纯名字声明）；后续 sys.x 走 runtime 全局。
- G5：pa_sys_argv() ; list[str]；pa_sys_stream(1) ; file + pa_file_write(file, str) ; int；pa_sys_exit(int)。
- G6：pa_ord(str) ; int、pa_chr(int) ; str（str 堆返回，chr 需 rc_temp）。
- G7：pa_bytes_from_list(list) ; bytes、pa_bytes_decode(bytes) ; str；for b in s.encode() 迭代 bytes 得 int（parser.to_latin1_text/quote_bytes 依赖）。
- G8：pa_file_open(path, mode, ...) ; file、pa_file_read(file) ; str、close 口径同 stage0。
- G9：slots s0=u64；const.int 值 ; u64；convert %x ; u64（cast_u64）；bin.add/bin.mul ; u64；cmp.lt ; bool；无溢出 panic（u64 回绕）。
- G10：const.big #k ; big；算术 pa_big_add/sub/mul/floordiv/mod(...) ; big；比较 pa_big_cmp(...) ; int + cmp；big 为堆类型（RC/dtor/gcrel）。
- G11：pa_dict_new(5 参) ; dict[...]；pa_dict_set(dict, key, val)；pa_dict_get(dict, key) ; <值类型>；in 成员测试按 stage0 ir -O0。
- G12：IR 仍是 cmp.eq %a, %b ; bool / cmp.lt ...；asm 侧要复刻 stage0 的 str eq 内联快路径（len+字节比较，慢路径 pa_str_eq）与序比较 pa_str_cmp + setcc。单项最大（872 处），也是 lexer/parser 的 kind 判定主形态。
- G13：方法走 pa_str_method(recv, op, a0..a2)（StrOp 序号对齐 runtime）；format(v, spec) → pa_fmt_i64/pa_fmt_f64(v, spec)；f-string spec 同 pa_fmt_*(value, spec)。（endswith/rfind/find/startswith/lower/strip 等已在 canonical 支持，不用动。）
- G14：pa_list_del_index(base, idx)（pop）；pa_list_insert(base, idx, v, kind)（insert）。
- G15：pa_exc_value_new(name, msg) ; <Exc>；pa_eh_raise_value_from(exc, 0)；try 块 eh.begin/eh.end/eh.landing.pad/eh.land/eh.leave + pa_exc_matches/pa_exc_accept_value/pa_eh_rethrow。
- G16：len + index.get base[i] 循环；list[str] 元素为堆借用（循环体使用处按 stage0 rc 口径）；for c in str 按码点切片。
- G17：list.new{} ; list[str]（元素类型直接取注解，不先推 list[int] 再 coerce 失败）。
- G18：两个 borrow 槽 + branch 真值 + and.end/and.rhs 块；and.end 对选中值 rc_inc（stage0 ir -O0 实测形态）。
- G19：index.get %base[%idx] ; str（含 rc_temp 口径）；切片 pa_str_slice(base, lo, hi, step)，缺省端/步长按 stage0 的 INT64_MIN 哨兵发。
- G20：field.get %base+off ; ty → bin.add → field.set %base+off = %r（堆字段还要 retain/dec 旧值）。

## 6. 建议执行顺序（5 批；每批都有可重跑的 gate）

顺序依据：实测 pre-scan 墙（G1/G2/G3 及 Parser 方法 tuple 签名）→ 去 import 后 ord 墙；其余按拼合源码顺序 + census 首现推导（非逐步 masking 实测，标注为预测）。

- 批 A（pre-scan 放行，3 项）：G1 list[类] → G2 tuple → G3 dict[str,类]。
  gate：重跑探针 §3.1，L1/L2/L3 首错应从 list element type Node 前移到 Import sys（预测；依据：pre-scan 只查类体/方法签名）。
- 批 B（模块/标量/运行期基础，8 项）：G4 import → G5 sys API（driver/main 需要）→ G6 ord/chr → G7 bytes → G8 文件 I/O → G9 u64 → G10 big → G11 dict。
  gate：lexer-only 层继续露头；每项同时加 asm_cases 钉 IR+asm 逐字节（照 R34/R35 的 cls_heap_*/fstr_* 模式）。
- 批 C（str 数据面，3 项）：G12 str 比较（872 处，最重）→ G19 str 下标/切片（146）→ G13 str 方法/format/fstring spec（28）。
- 批 D（语义/控制，4 项）：G15 raise/try → G16 for 堆 list → G18 BoolOp 堆值 → G20 属性 AugAssign。
- 批 E（lower 小修 + 收尾，2 项）：G17 空 list 注解定型（建议尽早，它阻塞所有 xs: list[str] = [] 形态）→ G14 list pop/insert。

最终闸门（stage1-frontend 达成）：跑 bash tools/selfhost_stage1_probe.sh --corpus-limit 0，要求
- §3.1 L3_full canonical accept；
- §3.4 自动用 pa_compiler 产物汇编链接并跑全语料：tokens 739/739、ast 734/734 逐字节；
- §4 矩阵里 G1..G20 对应 case 全部由「缺」变「OK」；REF 项可仍拒绝。
脚本的 3.4 已实现（本轮未触发；机制已用 stage0 编出的 L3 二进制自检通过 tokens 739/739、ast 734/734）。

## 7. 负结论 / 风险 / 未验证

负结论（别再走）：
1. native 后端不是 stage1 路线：类/类注解未建模（首错 CLASSDEF/ArgRec）；它过 io/ord/str 比较只是因为 R33 有独立实现，不代表 canonical 有。
2. 直接 concat lexer.py+parser.py 不合法（4 个顶层重名）；必须改名或调整源码组织。本轮证明改名方案可行且对拍 100%。
3. 现有 census 的 method:UNSUP 数（数千）是噪声（自方法），不能当缺口；annotation 的 ann_unsup 也含跨模块类名，需按拼合后口径重算（本脚本已做）。
4. 前端不需要 lambda/生成器/嵌套 def/默认参数/*args/继承/类装饰器/isinstance/from-import：这些 REF 例当前也被拒绝，但不要为 stage1 去补。
5. need_class_obj 对前端不是门槛（12 类全有构造点）。
6. float 已通（R36 生效，float_basic case canonical accept）；str 的 find/startswith/lower、list[str] 字面量+append、int 值语义 BoolOp、IfExp、global、class/self/堆字段/ctor 堆形参也都已支持（OK 例），不要重复做。

风险与未验证：
- count 列是「注解/构造出现次数」而非精确缺口语义数：G11 的 221 是属性下标上界（含 list 下标），G16 的 44 是类型可推断的下界（for_other 175 上界），G18 静态 0 但 BoolOp 总数 355 为上界；实现时以最小 repro + 首错为准。
- 批 C/D 内部顺序是源码顺序推导，未逐步 masking 实测（只实测了 pre-scan 与 import→ord 两处）。
- 未跑 ASan/difftest/checkall：本轮只新增 tools 与 docs，未动 src/runtime/backend/selfhost；未构建 C++。
- 拼合改名是探针的确定性生成物，不是最终源码组织方案；若后续要求「lexer.py/parser.py 各自单文件可编」需另行消除重名。

## 8. 复现命令与工件

    bash tools/selfhost_stage1_probe.sh --corpus-limit 0        # 全语料 52s；默认 30 例约 19s
    bash tools/selfhost_stage1_probe.sh --keep --work /tmp/p1  # 保留生成物
    PYADAMAS_STAGE0=/path/to/pyadamas bash tools/selfhost_stage1_probe.sh

工件（$WORK）：report.md（本文数字来源）、summary.json、amal/L0..L3+诊断变体、bin/（stage0 基线二进制）、cases/*.py（55 例）、pa_compiler_src.py、pa_compiler。
本机实跑：stage0 0.952、全语料 739 文件、52.1s；L0/L1/L2/L3 构建 248/887/1575/1753ms；pa_compiler 13560 行构建 3170ms（波动 2.6–7.1s）。
