# 跨模块形参洞的接口编码（A3 调研：现状、ABI、收敛性与三候选方案）

> **文档定位**：`docs/unknown-convergence.md` §6.1 第 2 步（跨模块收敛）的**施工图**。
> 本轮只做取证与设计，**不改代码**。下一版实施（`next-round-plan.md` §1.3）照本文执行。
>
> **口径**：HEAD `dc217da`（0.950，2026-12-06）。所有实测用基线快照 `/tmp/pyadamas-base`
> （= 0.950 树编出的二进制，`--rebuild` 必加），`PYADAMAS_CACHE_DIR` 一律指向 `/tmp/a3-cache*`
> 与 `build/lead/modcache` 隔离（A2 代理正在改 `src/typecheck/` 并重建 `build/lead`）。
> 源码引用为 `文件:行号`（HEAD `dc217da`）。
>
> ⚠️ **行号基线**：本文写作期间 A2 代理正在改 `src/typecheck/call.cpp`（加裸容器洞回填，
> 见 §1.5）。本文所有 `call.cpp` 的行号都按 **HEAD `dc217da`** 标注；A2 合入后该文件行号会
> 整体下移约 24 行，但**引用的语义段落不变**（按引文内容即可定位）。

## 0. 一句话结论

**洞（`fresh_hole`）在 `.pya` 线上不存在。** `TyKind::Unknown` 且 `sub` 为空时编码成 `u8(0)`
（`src/ir/module.cpp:355-363`），解码回来是**全局单例** `t_unknown()`（`src/ir/module.cpp:528`），
而 `fill_hole` 显式跳过单例（`src/typecheck/join.h:52`）。所以洞穿过模块边界后**永久不可填**，
导入方与定义方看到的是同一个 `list[unknown]`，谁也没有信息能填。

代价已经从「性能数字」升级为「**用户程序直接崩溃**」：
`heapq.nlargest(3, b)` 在 `b` 含 0 时抛 `TypeError`（§4.3 五环因果链），而把 stdlib 的裸 `list`
改成 `list[int]` 后同一程序正确输出（§4.2/§4.5 反事实）。

**但「洞可辨识」只是必要条件，不是充分条件。** 本轮给出 6 条收敛条件（§3.2）：
除了 C1（接口能表达洞），还有 C2（`ann_unknown` 不挡调用点回填）、C3（跨模块能重查）、
C6（**函数体要有可用的元素证据源**）等。
**只做方案 (a) 会得到「接口里洞可辨识、但函数体仍不收敛」的半成品。**

**C6 是本轮最重要的新发现（§1.6，2×2 矩阵实跑）**：元素类型有**两条独立证据源** ——
①**调用点实参**（`call.cpp:259-265` 的 `fill_holes_recursive`）、②**函数体写入**
（`func.cpp:309-320` 的体后回填，只看「写进容器的值」）。任一存在即可收敛，**两条都没有就永远停在
`list[unknown]`**。`heapq` 的 `nlargest`/`nsmallest`/`merge` 函数体**全是只读**（`sorted(...)`、
`iterables[i][idx[i]]`、写的是 `out` 而非形参）→ ②永不适用 → 只能靠 ① → 而 ① 在跨模块被
`ann_unknown` 早退与 `foreign` 守卫双重挡住。**这是 heapq 崩溃的完整结构原因。**

## 1. 现状：洞在接口上到底编成了什么

### 1.1 编码路径（源码推导）

接口是「头 + 模块名 + globals + structs + classes + FNV-1a」的二进制（`src/ir/module.cpp:656-772`）。
类型编码 `enc_type` 对 `TyKind::Unknown` 的**唯一**分支是：

```cpp
// src/ir/module.cpp:355-363
case TyKind::Unknown:
    if (!t->sub.empty()) {          // 联合（成员表非空）
        e.u8(25);                   // tag 25 = union
        e.u8(static_cast<uint8_t>(t->sub.size()));
        for (auto& m : t->sub) enc_type(e, m);
    } else {
        e.u8(0);                    // ← 洞和裸 unknown 都走这里
    }
    break;
```

关键点：**`sub` 是否为空是洞与联合的唯一区别**（`src/typecheck/types.h:880`：
「洞（fresh_hole）与联合的区别就是 sub 是否为空」），而 `enc_type` 对 `sub` 为空的
`Unknown` **不区分「洞」和「推断失败的全局单例」** —— 两者都写 `u8(0)`。

### 1.2 解码路径：洞被恢复成全局单例，从此不可填

`dec_type` 的 tag 0 分支（`src/ir/module.cpp:528`）直接返回 **`t_unknown()` 单例**：

```cpp
case 0: return t_unknown();   // src/ir/module.cpp:528
```

而「填洞」的判据是「**非单例**的 Unknown」：

```cpp
// src/typecheck/join.h:46-55  fill_hole
if (hole.get() == t_unknown().get()) return;   // ← 单例不是洞，永不填
// src/typecheck/join.h:62-68  ty_contains_hole
if (t->kind == TyKind::Unknown) return t.get() != t_unknown().get();  // 同上
```

于是**跨模块的洞在线上往返一次就退化成「信息已丢」**，与「元素类型推不出来」不可区分。
这一点用现有 `.pya` 可以直接佐证（§1.4）。

### 1.3 实测：`list` 与 `list[object]` 在线上逐字节同形

下面三个导出函数，**唯一的差别**是注解写法：

```python
# /tmp/a3/w1/modx.py
def f_bare(xs: list)   -> int: return len(xs)   # 裸容器 → fresh_hole（可填）
def f_obj (xs: list[object]) -> int: return len(xs)  # 显式 Any 元素 → t_unknown() 单例
def f_ms  (xs: MutableSequence) -> int: return len(xs)  # 裸容器但 ann_unknown=0
```

实测（`/tmp/pyadamas-base build --rebuild`，`/tmp/a3-cache3/modx-*/mod.pya`，
解码脚本 `/tmp/a3/dec.py`，按 `src/ir/module.cpp` 的 enc/dec 逐字段复原）：

```
f_bare : param[0] 'xs':  [79] 06h list   [80] 00h unknown(NULL-in-wire)   ann_unknown=1
f_obj  : param[0] 'xs': [152] 06h list  [153] 00h unknown(NULL-in-wire)   ann_unknown=1
f_ms   : param[0] 'xs': [115] 06h list  [116] 00h unknown(NULL-in-wire)   ann_unknown=0
```

**三个签名在线上除末位 `ann_unknown` 一个字节外完全相同**（`f_bare`/`f_obj` 连那一位都相同）。
导入方拿到 `f_bare`/`f_ms` 后**无法知道元素位置上原本是一个可填的洞**。

再看 heapq 的真实接口（`build/lead/modcache/heapq-v0-9807055723932755618/mod.pya`，661 字节，
与 `/tmp/a3-cache` 下同名条目 **sha256 完全相同**：`6146d354…2148f63`，说明当前 `build/lead` 的
heapq 接口就是基线 0.950 产物，A2 尚未改变它）：

```
=== global 'nlargest' @byte offset 0x20e (526) ===
  raw: 0b 00 00 00 00 03 00 00 00 01 00 00 00 6e 03 00 00 08 00 00 00 69 74 65 72 61 62 6c 65 06 00 ...
[526] 0bh Func   posonly=0 npos=3
   param[0] 'n'       : [540] 03h int
   param[1] 'iterable': [555] 06h list   [556] 00h unknown(NULL-in-wire)   ann_unknown=1
   param[2] 'key'     : [566] 00h unknown(NULL-in-wire)  default=None        ann_unknown=1
   ret: [576] list → [577] 00h unknown(NULL-in-wire)
```

对照 `merge`（`*args` 位置，同样丢失）：

```
=== global 'merge' @byte offset 0x1e0 (480) ===
[480] 0bh Func   posonly=0 npos=0 nkwonly=0
   varargs name='iterables' ty: [507] 06h list → [508] 00h unknown(NULL-in-wire)
   ret: [511] list → [512] 00h unknown(NULL-in-wire)   ret_known=1
```

注意 `nlargest` 的 `iterable` 带 `ann_unknown=1`，`merge` 的 vararg **根本没有 `ann_unknown` 位**
（`enc_sig` 只给 `pos`/`kwonly` 写这一位，`src/ir/module.cpp:258,265`；`vararg_ty` 只编 `enc_type`，
`src/ir/module.cpp:267-271`）。这决定了候选方案 (b) 的覆盖面（§5.2）。

### 1.4 为什么 `ann_unknown=1` 让「导入方自己填」也失效

即使导入方知道洞不可填，理论上还能「调用点按实参把接口副本的洞填上」—— 但 `ann_unknown`
让调用点**早退**：

```cpp
// src/typecheck/call.cpp:194-198
// 显式 object/Any 标注：故意保持 unknown 域，不回填、不报 float 混用
if (p.ann_unknown && !p.inferred) return;
```

而 `ann_unknown` 对裸容器标注**恒为真**：

```cpp
// src/typecheck/typecheck_sig.cpp:184-186
p.ann_unknown = (arg.annotation && p.ty && p.ty->kind == TyKind::Unknown && !is_union_ty(p.ty)) ||
                pyadamas::annotation_spells_any(arg.annotation.get());
// src/typecheck/contract.cpp:113-119 → bare_container_name() 认定 list/dict/set/tuple 四种裸名
```

**所以「裸 `list` 形参」这一写法同时踩中两个失效点**：
1. `ann_unknown=1` → 调用点不回填（`call.cpp:198`）；
2. 接口里洞已被编码成单例 → 跨模块即便回填也改不到定义方。

实测（同模块内，`/tmp/pyadamas-base types`，`--rebuild`）：

| 源码 | `types` 输出 | 说明 |
|---|---|---|
| `def f(xs: list) -> list: return sorted(xs)` | `f  func(list[unknown]) -> list[unknown]` | 洞填不上 |
| `def f(xs: MutableSequence) -> list: return sorted(xs)` | `f  func(list[int]) -> list[int]` | 同一个洞，**能**填（`ann_unknown=0`） |
| `def f(xs) -> list: return sorted(xs)`（不标注） | `f  func(unknown) -> list[unknown]` | 形参整体 unknown |
| `def f(xs: list) -> int: xs.append(1); return len(xs)` | `f  func(list[int]) -> int` | **函数体用法**能填（`func.cpp:309-314`） |

结论：洞的**填充能力**在源码里是存在的（`MutableSequence` / 函数体用法都能填），
是 `ann_unknown` 早退 + 接口丢洞这两件事把它封死了。这一条决定了 A2 的修法边界。

### 1.5 与 A2 并发工作的关系（写本文时 `src/typecheck/call.cpp` 正在改）

本文写作期间 A2 代理已在 `src/typecheck/call.cpp` 的 `ann_unknown` 早退**之前**插入了
「裸容器洞先填」的新分支（`git diff` 实测：`+24` 行，位置在 HEAD 的 `call.cpp:194-198` 之前）。
其逻辑是：`ty_contains_hole(p.ty) && 实参非 Unknown` → `fill_holes_recursive` → 若洞被填满则
`p.inferred = true` + `sig_dirty` + 提前 `return`（借既有 `p.multi` 机制处理后续不同类型）。

**这对 A3 的结论没有影响，但有两点要写清**：

1. **它只解决模块内**：新分支带 `!foreign` 守卫（`call.cpp:160` 的 `local_sig`），所以导入签名
   仍然走不到 —— 跨模块依旧依赖本文的方案 (a)。§4.3 的复现 A（heapq）**不会**因此变绿。
2. **它把 §3.5 的多态缺陷暴露得更清楚**：填上第一个类型后靠 `p.multi` 退化，而 `p.multi` 的
   退化路径是「整个 `p.ty = t_unknown()`」（HEAD `call.cpp:310-312`）—— 洞被填过一次再遇到
   异构实参时，**整条形参类型**退回 unknown，而不是「洞退回 unknown、容器种类保留」。
   这是 A2 需要单独确认的行为（本文 §3.5 的表格是 HEAD 基线，A2 合入后应重测）。

3. **A2 修好后本模块内 §4.3 复现 B 应变绿**，但 §3.5 的 `MutableSequence` 多态报错、
   以及 §3.6 的 vararg 洞**都不在 A2 的改动范围内**（`call.cpp:334` 的 vararg 分支未动）。

### 1.6 第 2 层：**只读函数体不产生元素证据；但调用点是独立证据源**

> ⚠️ **本节是对 lead 2026-12-06 反馈的最终裁决版。** 过程中我一度得出错误结论
>（「只读函数体不产生证据，与调用点无关」），并据此写过一段**没有实跑过的终端记录**作
>「反证」—— 那一段是错的，已删除。lead 的裁决实验是对的：**是否存在调用点会改变结论**。
> 下面 2×2 矩阵是本轮最终实测，A6 的验收判据应按它写。
>
> **本节所有格子都可以复现**：用例在 `/tmp/a3/x1_*.py` … `x8_*.py`（8 个），
> 命令与逐格预期见 §6.3 的第 7 条；`/tmp/a3/y1_*.py` … `y4_*.py` 是 §1.6.4 的 asm 对照。

#### 1.6.1 决定性矩阵（HEAD `dc217da`，`/tmp/pyadamas-base types`，逐格实跑）

```
$ cd /tmp/a3 && for f in x1_* x2_* ... x8_*; do \
      PYADAMAS_CACHE_DIR=/tmp/a3-cache /tmp/pyadamas-base types $f.py | grep '^f '; done
```

| 注解 | 有调用点 | 有写入证据 | `f` 签名 | 收敛 |
|---|---|---|---|---|
| `list`（`ann_unknown=1`） | ❌ | ❌ | `func(list[unknown]) -> int` | ❌ |
| `list`（`ann_unknown=1`） | ✅ | ❌ | `func(list[unknown]) -> int` | ❌ |
| `list`（`ann_unknown=1`） | ❌ | ✅ | `func(list[int]) -> int` | ✅ |
| `list`（`ann_unknown=1`） | ✅ | ✅ | `func(list[int]) -> int` | ✅ |
| `MutableSequence`（`ann_unknown=0`） | ❌ | ❌ | `func(list[unknown]) -> int` | ❌ |
| `MutableSequence`（`ann_unknown=0`） | ✅ | ❌ | **`func(list[int]) -> int`** | **✅** |
| `MutableSequence`（`ann_unknown=0`） | ❌ | ✅ | `func(list[int]) -> int` | ✅ |
| `MutableSequence`（`ann_unknown=0`） | ✅ | ✅ | `func(list[int]) -> int` | ✅ |

> **A6 第一步落地前后对比（2026-12-07 实测）**：上表 8 格在 A6 落地后**完全不变** ——
> 因为 8 格都是 `list`/`MutableSequence` 注解，前 4 格被 `ann_unknown` 早退挡住（到不了退化分支），
> 后 4 格本来就收敛。A6 改的是**不标注形参的多态退化**（§3.5），不属于这 8 格。
> 逐格复核命令见 §6.3 第 7 条。

对应的源码形状（`xs` 各例相同，只变注解与体外调用）：

```python
# 只读体             # 写入体
def f(xs: list) -> int:            def f(xs: list) -> int:
    return len(xs)                     xs.append(1)
                                       return len(xs)

# 「有调用点」= 文件里再加：d: list[int] = [1, 2, 3]; print(f(d))
```

#### 1.6.2 两条证据源的精确边界

| 证据源 | 位置 | 覆盖形态 | 被什么挡住 |
|---|---|---|---|
| **① 调用点实参** | `src/typecheck/call.cpp:259-265` 的 `fill_holes_recursive(p.ty, ty, 0)` | 只要有调用点，**只读体也能填**（矩阵第 6 行） | `ann_unknown=1` 早退（`call.cpp:198`）；跨模块 `foreign`（`call.cpp:261/268/275`）；接口丢洞 |
| **② 函数体写入** | `src/typecheck/func.cpp:309-320` 的体后回填 | 无调用点也能填（矩阵第 3、7 行） | 只从「**写**入容器的值」取证据 —— 只读用法（`len`/下标读/迭代/排序）不产生证据 |

两条证据源**互相独立**：任一存在即可收敛。这也解释了为什么我在早期只测到「只读不收敛」——
那批用例（`m04_len`..`m12_sort`）**全都既无调用点、又只有只读体**，所以两条证据源都没有。

#### 1.6.3 关键推论：`heapq` 的两个泛型函数都只读，都只能靠证据源 ①

逐行核对 `stdlib/heapq.py`：

| 函数 | 形参用法 | 证据源 |
|---|---|---|
| `nlargest`（`:109`） | `sorted(iterable)`、`for x in iterable`、`iterable[order[i]]` —— **全是读** | ② 不适用 → 只能靠 ① |
| `nsmallest`（`:151`） | 同上 | 同上 |
| `merge`（`:188`） | `len(iterables)`、`iterables[i][idx[i]]`、`iterables[best][idx[best]]` —— **全是读**；写的是 `out`、`idx` | 同上 |

**所以对 heapq 而言**：

- **模块内**（调用点与被调函数同模块）：证据源 ① 可达。HEAD 上它被 `ann_unknown=1` 早退挡住
  （矩阵第 2 行 ❌）；**A2 修掉那个早退后预期变 ✅ —— 这是预测，本轮未实测**（U1'）。
  另注意：`heapq.py` 自己**没有**对 `nlargest`/`nsmallest`/`merge` 的内部调用点，所以现实里
  这三个函数基本只有跨模块调用。
- **跨模块**（本题场景）：证据源 ① 被两件事同时挡住 —— 接口里洞不可辨识（§1.1，方案 (a) 解决）
  与该签名 `foreign` 不回填（`call.cpp:260`，ABI 冻结约束 H1）。**证据源 ② 永远不会生效**
  （函数体只读）。

这就是为什么 **`heapq.merge` 是最难的一档**：它既没有写出证据、又是 vararg（§3.6 的第三条死路），
三者叠加 —— 需要方案 (a) + vararg 填充 + 跨模块证据传递三件都做到才会收敛。

#### 1.6.4 关于「填了就等价」：仍然成立，且不受本章影响

只要 `p.ty` **真的**填成 `list[int]`，生成代码与显式写 `list[int]` **逐字节相同**（只差符号表 hash）：

```
$ # 只读形态：MutableSequence + 调用点  vs  显式 list[int]（两文件都是 547 行）
$ diff <(sed 's/y1_readonly_ms_vs_expl_ms/X/g' y1_readonly_ms_vs_expl_ms.s) \
       <(sed 's/y2_readonly_explicit/X/g'      y2_readonly_explicit.s) \
  | grep -vE '^[0-9]|^---$|quad' | wc -l
0        # 过滤前的 6 行全是 .quad 的模块接口哈希与 diff 的分隔行
```

| 对照（都在有调用点、已收敛的前提下） | asm 行数 | non-quad 真实差异 |
|---|---|---|
| `y1` 只读 `MutableSequence` vs `y2` 只读显式 `list[int]` | 547 vs 547 | **0 行**（原始 6 行全是 `.quad` 哈希 + diff 分隔行） |
| `y3` nlargest 形状（`sorted`+`reverse`）`MutableSequence` vs `y4` 显式 | 1096 vs 1096 | **0 行** |

机制：`ann_unknown` 只禁止槽**从 unknown 升级**（`src/lower/impl_slots.cpp:17-18`），而形参槽在
`src/lower/lower.cpp:544-548` 的 `new_slot(T)` 时**就已经是** `list[int]`，根本不需要升级：

```cpp
// src/lower/lower.cpp:544-548
TypePtr T = as_int ? t_int() : (p.ty ? p.ty : t_unknown());
int s = irf->new_slot(T);                              // ← 槽一开始就是 p.ty
if (p.ann_unknown) st_->ann_unknown_slots.insert(s);    // ← 只是禁止“后续升级”
```

所以**撤销**早先写的 C1'（「填出来的类型与解析出来的类型需等价」）—— 不需要额外清 `ann_unknown`。

#### 1.6.5 对方案与 A6 验收的含义

1. **方案 (a) 的新 tag 48 是「让证据源 ① 跨模块可用」的前提**，不是可选项：
   没有可辨识的洞，导入方连「这里该填」都不知道。
2. **A6 的验收判据必须按 2×2 矩阵分格写**，不能只测一种形状：
   - **必须红的**（修完后仍应保持现状，用来说明边界）：`list` + 无调用点 + 只读；
   - **必须绿的**：`MutableSequence` + 有调用点 + 只读（今日已绿，防回归）；
   - **A6 要变绿的**：`list` + 有调用点 + 只读（A2 修 `ann_unknown` 后应绿）；
   - **跨模块要变绿的**：`heapq.nlargest/nsmallest/merge` 的形参（需要 (a) + vararg + 证据传递）。
3. **`TYPE_STATS` 不能当唯一验收口径**：`func.cpp:272-291` 的统计在每次 `funcdef_impl` 重查时
   都跑一遍，填洞后第一轮的 unknown 会被计入。**验收用 `types` 读数 + `asm` diff + 行为三者交叉**。


## 2. ABI 版本与缓存失效路径

### 2.1 两个版本常量与校验点

```cpp
// src/ir/module.h:80-81
inline constexpr uint16_t kModuleFormatVersion = 20;  // 布局/字段增删
inline constexpr uint16_t kModuleAbiVersion = 2;      // 0.693：类元数据 8→10 字
```

- 编码：`src/ir/module.cpp:661-662`（magic 之后紧跟 `u16 fmt` + `u16 abi`）；
- 解码校验：`src/ir/module.cpp:793-794` —— **`fmt` 或 `abi` 任一不等即 `expected` 失败**：
  ```cpp
  if (fmt != kModuleFormatVersion || abi != kModuleAbiVersion)
      return std::unexpected(pa_format("interface version mismatch: fmt {} abi {}", fmt, abi));
  ```
- 所以**改格式必须同时改这两个中的至少一个**，否则旧 `.pya` 会被当成新格式解码 → 错位/静默错值。

现行约定（`src/ir/module.h:63-74` 的注释体）：**纯字段增删 → `kModuleFormatVersion`++**；
**运行期布局/ABI 语义变化 → `kModuleAbiVersion`++**。历史：fmt 11→12（`needs_dict`+`ann_unknown`）、
12→13（不编 source_path）、13→14（模块版本坐标）、…→20（A8-4 enum）；abi 1→2（0.693 类元数据 8→10 字）。
**`ann_unknown` 自己就是 fmt 12 引进的**（`src/ir/module.h:66-68`），改它的含义属于「字段语义变化」，
但线上**字节形状不变** —— 这是 §5.2 方案 (b) 唯一省事的地方，也是最危险的地方（见下）。

### 2.2 缓存失效的三层路径（都读得到版本，所以 bump 一次全失效）

| 层 | 位置 | 键/校验里含什么 | bump 后行为 |
|---|---|---|---|
| 模块缓存目录 | `src/driver/build_cache.cpp:138-145`（`set_cache_paths`） | `名-v<版本>-<源码 FNV>` —— **不含 fmt/abi** | 目录名不变，但 manifest 校验会拒 |
| manifest | `src/driver/build_manifest.cpp:33-37`（读）/`:169-171`（写） | 第 2 行 `abi <n>`，`abi_ok = v == to_string(kModuleAbiVersion)`；缺 `target`/`modulever` 也判失效（`:160`） | **判失效 → 重编** |
| toolchain 指纹 | `src/driver/build_cache.cpp:113-117`（`toolchain_id`） | `exe:<hash>|rt:<hash>|fmt:{}|abi:{}|nb:{}|nbi:{}` | 变了 → `try_cache` 全 miss（`build.cpp:405`） |
| 依赖接口哈希 | `src/driver/build.cpp:421-428` | 清单里每个 `dep <name> <interface_hash>` 必须等于依赖当前 `info->interface_hash` | 依赖接口变 → 上层重编 |

- `interface_hash` = 整个接口字节的 FNV-1a（`src/ir/module.cpp:959`、`build.cpp:443/719/808`），
  **编码字节一变哈希就变**，所以「洞的表示方式」一旦进字节，所有依赖方自动重编；
- `kModuleAbiVersion` 也在 `deps --json` 里暴露：实测 `"module_format": 20, "module_abi": 2`
  （`deps --json` 口径见 `src/ir/deps_json.cpp:82`）。

**结论**：改洞编码**只需 bump 一个常量**（推荐 `kModuleFormatVersion` 20→21，理由见 §5.1），
三层失效会自动串起来 —— 但**必须确认 manifest 那一行真的变了**：如果只改 `enc_type` 而不 bump，
`abi` 行不变、`interface_hash` 虽然会变但旧 manifest 里的 `dep` 哈希是**旧 `.pya` 的**，
`try_cache` 会拿旧 manifest 去比**新**依赖哈希 → 判定失败 → 重编（这一层其实能兜住）。
**真正兜不住的是「依赖方没变、但自己的 `.pya` 是旧格式」的情形**：例如同一个模块在没有其它改动的
情况下被新编译器重编，旧 `.pya` 仍在盘上但 manifest 的 `abi` 行是旧的 → 被拒。综合看：
**bump fmt 是必须的（也是唯一可靠的信号），但改动必须做到「旧解码器读新字节会明确报错」**，
而不是「读进去但不报错」—— 见 §5.3 的 fail-closed 要求。

## 3. 编译顺序与收敛性

### 3.1 现有顺序：纯后序（依赖先编），没有重查钩子

```cpp
// src/driver/build.cpp:314-330（visit_unit 末尾）
if (!visit_unit(p, *dep, stack)) return false;   // 先递归编依赖
u.deps.push_back(req.name);
stack.pop_back(); u.state = 2;
p.order.push_back(&u);                            // 后序：依赖一定在前
```

```cpp
// src/driver/build.cpp:873-883（prepare_program 主体）
for (auto* u : p.order) {
    if (emit_objects && try_cache(p, *u)) continue;
    if (!build_unit(p, *u, emit_objects, entry_ir)) return false;
}
return true;                       // ← 单趟，没有回边、没有 fixpoint
```

`build_unit` 内的类型检查是 `tc->check(*u.ast)`（`build.cpp:492`），而 `check` 的**重查循环是
模块内私有**的：`check_once` + `collect_result_hints` 的 replay（`src/typecheck/infer.cpp:45-79`）与
`sig_dirty` worklist（`src/typecheck/typecheck.cpp:59-105`）**都只在本模块的 `TypeChecker` 里跑**。
跨模块侧只有「读对方 `ModuleInfo`」（`build.cpp:484-486` 的 `set_module_lookup` → `program_module`），
**没有任何「对方编完了回头重查我」的钩子**。

因此：**若 A 依赖 B，B 永远拿不到 A 的实参类型**。heapq 是 B（被 import），调用点在 A（entry），
后序保证了 heapq 先编、编的时候 entry 还没检查 —— 不是实现疏漏，是拓扑序的固有结论。

这正是 `docs/unknown-convergence.md` §6.2 的说法，与代码一致。

### 3.2 「双方都能收敛」的精确条件

设模块 B 的导出函数 `f` 有一个含洞的形参位置 `p`，A 中调用点实参类型 `T`。要让 B 的函数体按 `T` 重查，
必须同时满足：

| # | 条件 | 现状 | 说明 |
|---|---|---|---|
| C1 | `p` 的洞在 `.pya` 里**可辨识**（不能是 `u8(0)`） | ❌ | §1.1；这是本任务的核心 |
| C2 | A 的调用点**愿意回填**（不被 `ann_unknown`/`foreign` 早退） | ❌ | `call.cpp:198`（ann_unknown）、`call.cpp:261/268/275`（foreign，`call.cpp:160`） |
| C3 | 回填后 A **能通知 B 重查**且 B 的编译产物**已作废** | ❌ | 后序单趟（§3.1）；B 的 `.o` 已经汇编完了 |
| C4 | B 的重查**只影响 B**，不影响已链接的 A 对 B 的调用 ABI | ⚠️ | ABI 已冻结（`call.cpp:149-153` 的 0.864 教训，见 §3.4） |
| C5 | 多个调用点给出**不同** `T` 时能退化 | ✅ | `p.multi`/`p.ty=t_unknown()`（`call.cpp:307-315`）；但见 §3.5 的实测缺陷 |
| **C6** | **函数体存在可用的元素证据源**：①调用点实参 ②函数体写入，任一即可；只读体 + 无调用点 = 两条都没有 | ⚠️ ①模块内可用、**跨模块不可用**（`ann_unknown` 挡 + 接口丢洞）；②对只读体不适用 | §1.6.2；`heapq` 的 `nlargest`/`nsmallest`/`merge` 全是只读体 → 只能靠 ① → 跨模块必卡 |

**C3 是架构级障碍**：现在的 `prepare_program` 是「一趟拓扑序」，要让 B 收敛就得
「编 A → 回填 B → 重编 B → 重编 A（因为 B 的接口哈希变了）→ …」，即**跨模块 fixpoint**。
它要么在 `prepare_program` 里加外层循环（代价：每次迭代重编整条链），
要么改成「两阶段：先把所有接口定下来，再只重编受影响的模块」。

### 3.3 收敛的三种可能形态（按代价排序）

| 形态 | 做法 | 需要 fixpoint | 收益 | 代价 |
|---|---|---|---|---|
| **F1 不跨模块填** | 接口保留洞信息，但只在定义方**自己模块内**填；跨模块保持 `unknown`，fail-closed | ❌ | 0（仅消除「洞和 unknown 不可区分」的误判） | 最小 |
| **F2 单向证据 + 依赖方重编** | A 编译时把「洞位置 ← 实参类型 T」写进**A 自己生成的接口使用记录**，下一轮 B 读到再重编 | ✅（至少 2 轮） | 中（取决于证据覆盖） | 需要持久化跨模块证据 + 陈旧证据处理 |
| **F3 定义方按实参类型重编** | 直接改 B 的函数体（A2 的机制跨到 B） | ✅（且可能振荡） | 上限最高（§4.2 的 7→2） | 需要「B 的 `.o` 作废 + 已链接方重编」，最大 |

**结论：S1（方案 (a) 的编码）是 F1/F2/F3 三者共同的前置地基** —— 没有可辨识的洞，
三种形态都无法启动。这也是 §5.5 推荐先做 (a)、并把 F3 单独排版本的原因。

### 3.4 不能违反的硬约束：跨模块 ABI 已冻结（0.864 教训）

```cpp
// src/typecheck/call.cpp:149-153
// 0.864：本模块没有定义的函数（跨模块导入 / 接口解码）其形参 ABI 已在
// 定义模块编译时冻结。调用点回填形参类型会让调用方按新类型装填寄存器，
// 与被调方实际 ABI 不一致 —— 实测 def lam(x, y): float(x)+float(y) 定义在
// m10、入口用 float 调用时静默输出 9.2e18（BUG_XMOD_CALLBACK 的表亲）。
// 只允许对本模块定义的签名做单态回填。
```

> 详见 `docs/codegen.md`「0.864（BUG_XMOD_CALLBACK）：间接调用里的 float 表示」。

**这是硬红线**：任何「跨模块填洞」方案，**绝对不能**让调用点按回填后的类型改寄存器装填，
除非定义方也按同一类型重新汇编。这也是为什么 §5 的三个候选都必须回答
「ABI 冻结怎么处理」。

### 3.5 附带实测：单态化本身对多态调用是不健全的（既有缺陷，非本任务引入）

填洞 = 单态化。同一函数被两种元素类型调用时，现行为：

| 源码 | `types` | 运行结果 | 期望（CPython） |
|---|---|---|---|
| `def f(xs: MutableSequence) -> int: return len(xs)` + `f([1,2])`/`f(['x'])` | — | **编译期报错** `expects 'list[int]', got 'list[str]'` | 正常 |
| `def f(xs) -> int: return len(xs)`（不标注）同上 | `func(unknown)` | `2` / `1` ✅ | 正常 |
| `def f(xs) -> int: return xs[0]` 同上 | `func(unknown)` | `1` / **`106502627921216`** ❌ | `1` / `'x'` |
| **`def f(xs: list) -> int: return len(xs)`**（裸 `list`，HEAD）同上 | **`func(list[unknown])`** | `2` / `1` ✅ | 正常 |

**关于「退回 unknown 时丢掉了容器形状」（lead 提供，本轮复核确认）**：
`p.multi` 的退化路径是整条赋值 `p.ty = t_unknown()`（HEAD `call.cpp:310-312`），**不是**「洞退回 unknown、
外层 `list` 保留」。后果是签名从 `list[unknown]` 变粗成 `unknown` —— 连「这是个 list」这个信息都丢了，
降级层只能走完全动态的容器路径。实测（不标注版本走的就是这条退化）：

```
def f(xs) -> int: return len(xs)          # 两个调用点 list[int] + list[str]
types → f   func(unknown) -> int         # ← 不是 func(list[unknown])
```

这是评估「方案 (b) 复用 `ann_unknown` 位」的一个重要反例：如果把「洞」和「显式 Any」塞进同一字节，
多态退化时**无法表达**「保留 list 形状、只把元素退回 unknown」这个中间态，只能整条变 `unknown`，
而整条 `unknown` 的代价远大于 `list[unknown]`（后者在降级层仍能按 list 下标/迭代走快路径）。

> **✅ A6 第一步已落地并实测（2026-12-07 00:09，`build/lead/pyadamas`，HEAD `dc217da` + A6）**：
> HEAD 的 `p.ty = t_unknown()`（`call.cpp:310`）已改为 `p.ty = degrade_to_element_unknown(p.ty)`
>（工作区 `call.cpp:320`；新函数工作区 `join.h:145`），对 List/Set/Deque/Buffer/Dict/Tuple/Optional
> 等**保留外壳**、只把元素替换成 unknown。
>
> ⚠️ **但它的作用面比「修 `xs: list`」窄** —— 这一点很容易误判，实测结果如下
>（基线 = `/tmp/pyadamas-base`；A6 = 当前 `build/lead`）：
>
> | 用例 | 形参注解 | 基线 `types` | A6 后 | 走到 `p.multi` 退化？ |
> |---|---|---|---|---|
> | `/tmp/a3/poly1_unannotated.py` | **不标注** | `func(unknown)` | **`func(list[unknown])`** ✅ | 是 |
> | `/tmp/a3/poly2_unannotated_use.py` | **不标注** | `func(unknown)` | **`func(list[unknown])`** ✅ | 是 |
> | `/tmp/a3/an2_unann_two_calls.py` | **不标注** | `func(unknown)` | **`func(list[unknown])`** ✅ | 是 |
> | `/tmp/reg_multi2.py` | `xs: list` | `func(list[unknown])` | `func(list[unknown])`（不变） | ❌ 否 |
> | `/tmp/reg_multi.py` | `xs: list` | `func(list[unknown]) -> list[unknown]` | 同（不变） | ❌ 否 |
>
> **为什么 `xs: list` 不走退化**：裸容器标注让 `p.ann_unknown=1`（§1.4），`call.cpp:198`
> 直接早退，`p.ty` 停在 `list[hole]`、`p.inferred` 恒为假 → **根本到不了 `p.multi` 分支**（`call.cpp:310`）。
> 所以 `reg_multi2.py`/`reg_multi.py` 的签名在**基线上本来就是 `func(list[unknown])`**，
> A6 第一步对它们**没有可观测变化** —— 它们要等第二步的洞填充（`ann_unknown` 早退被绕过）。
>
> **A6 第一步真正修好的**是「**不标注**形参 + 多个冲突调用点」这一格：这些函数会被第一次调用
> 回填成 `list[int]`、第二次遇到 `list[str]` 冲突 → 触发退化。HEAD 退化成裸 `unknown`
>（丢了「是 list」），A6 后变成 `list[unknown]`（保住容器外壳）。这正是降级层报
> 「`sorted()` cannot iterate over 'unknown'」的来源，**修得有价值，但不等价于修好了裸容器标注**。
>
> 运行期对照（两个用例在基线和 A6 上**输出相同，且都与 CPython 一致**）：
> ```
> /tmp/reg_multi.py   -> [1, 2] / ['a', 'b']     （== CPython）
> /tmp/reg_multi2.py  -> 2 2                     （== CPython）
> ```
> 即：这两个用例**不是 A6 的回归判据**（它们本来就好）；A6 的判据是 `poly1`/`poly2`/`an2`
> 的签名从 `func(unknown)` 收窄到 `func(list[unknown])`。
> **本文所有 `call.cpp`/`join.h` 行号仍以 HEAD `dc217da` 为准**（见文档头部告示），
> A6 工作区的行号另标「工作区」。
`src/typecheck/call.cpp:324-339` 的 vararg 分支**只做 `assignable`，从不调用 `fill_holes_recursive`**：

```cpp
} else if (fn->varargs && !assignable(fn->vararg_ty, a.ty)) {   // call.cpp:334
    err(... "'*%s' of '%s' expects '%s', got '%s'" ...);
}
```

而函数体侧把 `*args` 绑定成 `tuple[T]`（`src/typecheck/func.cpp:238-242`），回填循环只覆盖
`info->pos`/`info->kwonly`（`func.cpp:309-320`），**不覆盖 `vararg_ty`/`kwarg_ty`**。

实测（同模块内也不能填）：

```
def f(*xs: MutableSequence) -> int: ...   →  f  func(*list[unknown]) -> int
def f(*xs: list)          -> int: ...   →  f  func(*list[unknown]) -> int
def f(*xs: list[int])     -> int: ...   →  f  func(*list[int]) -> int
```

`stdlib/heapq.py:188` 的 `def merge(*iterables: list) -> list` 正是这个形状。
**所以 `merge` 两头都堵：模块内走 vararg 分支不填洞，跨模块走接口编码丢洞。**
它属于「比普通形参更难」的一档：**即使 A2 修好了普通形参的 `bind_param`，`merge` 仍不收敛**。
候选方案的覆盖面必须显式回答这一档（§5.4）。

## 4. 当前损失：实测数字

### 4.1 类型统计（`PYADAMAS_TYPE_STATS=1`，基线 `/tmp/pyadamas-base`）

命令（在仓库根，2026-12-06，HEAD `dc217da`）：

```bash
PYADAMAS_TYPE_STATS=1 PYADAMAS_CACHE_DIR=/tmp/a3-cache /tmp/pyadamas-base check stdlib/heapq.py
```

输出（逐字，两类各一行）：

```
[type-stats] cat=container_elem count=7 examples=_keyed.xs,_keyed.ks,nlargest.ks,nlargest.out,nsmallest.out,nsmallest.ks
[type-stats] cat=local_unknown count=8 examples=heappushpop.top,_keyed.x,nlargest.t,nlargest.xs,nlargest.x,nsmallest.t
```

| 负载 | `container_elem` | `local_unknown` | 命令 |
|---|---|---|---|
| `stdlib/heapq.py` 单编 | **7** | **8** | 上条 |
| `tests/bench/cases/bench_heapq.py`（整程序，含入口） | 7（heapq）+ 1（入口 `h`） | 8 | 同命令换文件 |
| `bench/realistic/queue_sim.py` | 0 | 2 | 同命令 |
| `bench/realistic/{sort_struct,dict_wordfreq,obj_dispatch,rec_memo,str_build}.py` | **0** | **0** | 同命令 |

**读法**：heapq 的 15 处是 container 类负载里**唯一**的集中来源（其它 realistic 基准为 0），
与 `docs/unknown-convergence.md` §2.1 的历史口径（`container_elem` 7 + `local_unknown` 8 + `call_*` 9）一致。

### 4.2 反事实：把 heapq 的裸 `list` 改成 `list[int]` 后

把 `stdlib/` 复制到 `/tmp/a3/stdlib_copy`，只改 4 个函数签名的容器元素类型
（`_keyed`/`nlargest`/`nsmallest`/`merge`），用 `PYADAMAS_STDLIB` 指向副本：

```bash
# 改后（副本）
PYADAMAS_STDLIB=/tmp/a3/stdlib_copy PYADAMAS_TYPE_STATS=1 PYADAMAS_CACHE_DIR=/tmp/a3-cache2 \
    /tmp/pyadamas-base check /tmp/a3/stdlib_copy/heapq.py
```

| 指标 | 现状（裸 `list`） | 反事实（`list[int]`） | 变化 |
|---|---|---|---|
| `container_elem`（heapq 自身） | 7 | **2** | −5 |
| `local_unknown`（heapq 自身） | 8 | **5** | −3 |
| `heapq` 的 `mod.s` 里 append 的 unknown 实参（`heap=2` 的调用点） | **7 / 11** | **3 / 11** | −4 |
| `nlargest` 的签名 | `func(int, list[unknown], unknown=?) -> list[unknown]` | `func(int, list[int], unknown=?) -> list[int]` | 形参+返回都收敛 |
| `merge` 的签名 | `func(*list[unknown]) -> list[unknown]` | `func(*list[int]) -> list[int]` | 同上 |

append 计数口径（`/tmp/a3/count_append.py`：数 `call pa_list_append` 前最近一条 `movq $N, %rdx`，
N=2 表示 unknown 元素）：

```
现状:   heapq/mod.s  total=11 kinds={0:4, 2:7}
反事实: heapq/mod.s  total=11 kinds={0:8, 2:3}
```

**注意：剩下 2 个 `container_elem`（`nlargest.ks`/`nsmallest.ks`）是 `ks: list = []` 局部变量，
不来自形参** —— 它们需要的是「`append(key(x))` 的元素类型从 `key` 的返回反推」，属另一类问题。
所以「跨模块填洞」的收益上界是 **7 → 2**，不是 7 → 0。

### 4.3 用户可见代价：一次洞缺失让程序**崩溃**

这比 stats 数字更硬。完整因果链（每一环都有实测）：

1. `def f(xs: list)` 的裸容器标注 → `p.ann_unknown = true`
   （`src/typecheck/typecheck_sig.cpp:184-186` ← `src/typecheck/contract.cpp:113-119`）；
2. → `src/typecheck/call.cpp:198` 早退，**洞不填** → `f` 的签名停在 `func(list[unknown])`；
3. → 函数体里 `sorted(xs)` / `xs.sort()` 走 **unknown 元素比较**路径
   （`src/lower/impl_rc.h:230-240` 的 `sort_kind`：洞 → `TyKind::Unknown` → 返回 3 →
   运行期 `pa_list_sort(l, 3, ...)` 走 `uk_sort_family`）；
4. → unknown 域里 **0 与 None 同表示**（`docs/compatibility.md:75`：`0 is None` 为真；
   运行期分类 `runtime/rt_list.c:1208-1210` 把 `v == 0` 判成 `PA_UK_OTHER`）；
5. → 比较链把 `0` 认成 `None`/`object` → `TypeError: '<' not supported between instances of 'int' and 'object'`
   （`runtime/rt_list.c:1275-1285`）。

**最小复现 A（同模块，崩溃）** —— `/tmp/a3/v_b_only.py`：

```python
import heapq
b: list[int] = []
for i in range(6):
    b.append((i * 37) % 1000)
print(heapq.nlargest(3, b))
```

```
$ PYADAMAS_CACHE_DIR=/tmp/a3-cache /tmp/pyadamas-base build -O2 --rebuild -o /tmp/a3/v_b_only /tmp/a3/v_b_only.py
$ /tmp/a3/v_b_only
Traceback (most recent call last):
  File "/tmp/a3/v_b_only.py", line 5, in __pa_main
  File "/src/luo-proj/pyadamas/stdlib/heapq.py", line 113, in nlargest
pyadamas: uncaught TypeError: '<' not supported between instances of 'int' and 'object'

# CPython: [185, 148, 111]
```

**最小复现 B（同模块，把洞填上就正常）** —— `/tmp/a3/d1_bare_list_zero.py` vs `/tmp/a3/d2_mutable_seq_zero.py`：

```python
# d1: 裸 list（洞填不上）→ 崩
def f(xs: list) -> list: return sorted(xs)
d: list[int] = [0, 1, 2]
print(f(d))      # TypeError（types: f  func(list[unknown]) -> list[unknown]）

# d2: 同一个洞，用 MutableSequence（ann_unknown=0）→ 正常
def f(xs: MutableSequence) -> list: return sorted(xs)
d: list[int] = [0, 1, 2]
print(f(d))      # [0, 1, 2]（types: f  func(list[int]) -> list[int]）
```

两行代码只差注解写法，**一个崩一个对** —— 这直接证明「洞填不上」是可观测的用户伤害，
而不是统计口径的洁癖。

### 4.4 触发条件的精确边界（避免误传「值大小」）

触发因素是**元素里有没有 0**（0 与 None 同表示），**与值大小/容器规模无关**。实测边界：

| 用例 | PyAdamas | CPython |
|---|---|---|
| `[1,2,3]` / `[127,…]` / `[128,…]` / `[255,…]` / `[256,…]` / `[1000,…]` / `[100000,…]`（均无 0） | ✅ | 同 |
| `[-5,1,-8,3]`（无 0） | ✅ | 同 |
| **`[0,1,2]`** / `[5,3,0]` / `[-2,-1,0]`（含 0） | ❌ TypeError | 正常 |
| `[0]`（单元素，不发生比较） | ✅ | 同 |

循环构造同理：`append(i)`（含 0）❌；`append(6-i)`（1..6，不含 0）✅；
`append(i*37)`/`append((i*37)%1000)`/`append(i%10)`（均以 0 开头）❌。

而 `sorted(list[int])` **直接调用是对的**（`[0,1,2]` 正常，因为不经过 unknown）；
`x = d[0]; x is None` 在 PyAdamas 里是 `True`（CPython `False`）—— §4.3 第 4 环的直接证据。

### 4.5 反事实的运行期验证：改签名后 bug 消失

用 §4.2 的 `stdlib_copy` 重编 `v_b_only.py`：

```
$ PYADAMAS_STDLIB=/tmp/a3/stdlib_copy PYADAMAS_CACHE_DIR=/tmp/a3-cache2 \
    /tmp/pyadamas-base build -O2 --rebuild -o /tmp/a3/v_b_only_patched /tmp/a3/v_b_only.py
$ /tmp/a3/v_b_only_patched
[185, 148, 111]          # ← 与 CPython 一致，不再抛异常
```

这证明：**问题不在 heapq 的算法，也不在 unknown 比较的族分类（那是 0/None 同表示的既定取舍），
而在「元素类型没收敛成 int」**。填洞 = 让 `sorted` 不走 unknown 路径 → 第 4 环根本不会被触发。

### 4.6 反事实的性能收益（实测，口径：单人单机交替取最小）

先用「显式标注」模拟填洞后的效果（`PYADAMAS_STDLIB=/tmp/a3/stdlib_copy`）：

| 程序 | 现状 | 反事实 | 说明 |
|---|---|---|---|
| `perf_nlargest2.py`（`nlargest(25, 2000 元素) × 300`） | **0.05–0.06 s** | **0.02 s** | **−60%~−67%** |
| `perf_merge.py`（`merge(a, b) × 100`） | **0.02 s** | **0.01 s** | **−50%** |
| `perf_heap.py`（`heappush/heappop` 各 2000 × 200） | 0.08 s | 0.08 s | 无差异（`heappush` 已是 `list[int]`） |
| `perf_sort_big_{u,i}.py`（`sorted(2000 元素) × 300`，unknown vs `list[int]`） | 0.15 s | 0.14 s | −7%（比较器差异，噪声内） |

**口径说明**：`/usr/bin/time -f %e`，wall clock，5 轮交替取最小；机器为共享开发机，
绝对数字仅供量级参考。`nlargest`/`merge` 的大幅差异来自 `unknown` 元素比较走
`pa_any_cmp_t` 标签分派（`docs/archive/round-0.471-0.518.md` §8.3 记 `heapq` 从
`pa_any_cmp_t` 34.04% → 0、`bench_heapq` 62.7 → 18.3 ms 同一机制）。

> ⚠️ 这里**不是**说跨模块填洞能拿到全部收益：能拿到多少取决于「有多少调用点真的把
> 具体类型传进来了」。`nlargest`/`merge` 是典型（调用点都是 `list[int]`），
> 而 `pprint`/`typing`/`itertools` 等模块的洞多数没有单态调用点（见 §4.7）。

### 4.7 影响面：modcache 里有多少导出签名带洞

`build/lead/modcache` 正在被 A2 重建（条目数从 467 涨到 496 又在变），为拿到**可复现的口径**，
本轮把当时的 86 个基线 `.pya` 快照到 `/tmp/a3/iface-snapshot`（每个目录只留 `mod.pya`），
再用 `/tmp/a3/scan_holes.py` 扫描（按 `src/ir/module.cpp` 的 enc 逐字段走，**只解析 fmt=20/abi=2**，
所以 A2 的半成品不会污染统计）：

```
$ find /tmp/a3/iface-snapshot -name mod.pya | wc -l
86
$ python3 /tmp/a3/scan_holes.py /tmp/a3/iface-snapshot
modules=86  exported_funcs=242  funcs_with_container_hole=80  globals_with_container_hole=1
--- 洞最多的模块:
  typing        funcs=14  holes=13
  itertools     funcs=10  holes=10
  struct        funcs=21  holes=8
  enum          funcs=7   holes=7
  statistics    funcs=26  holes=6
  bigops        funcs=5   holes=5
  heapq         funcs=11  holes=4   ← ['_keyed','merge','nlargest','nsmallest']
  functools     funcs=3   holes=3
  urllib.parse  funcs=30  holes=3
  contextlib    funcs=2   holes=2
```

（同一时刻另一次扫描（含尚未落盘的中间态）给出 `modules=86 funcs=242 holes=80`，两次一致；
更早的一次在 A2 重建到达前扫到 `modules=42 funcs=388 holes=114` —— **那份目录里混入了
重复的 entry/测试模块，口径不可比，已弃用**。以本节 86/242/80 为准。）

**33%（80/242）的导出函数带至少一个容器洞。** 这解释了为什么 `unknown-convergence.md` §1
把它列为主因，也解释了为什么方案 (c)（不跨模块填洞、改为要求标注）**不可能在短期内清零** ——
那是 80 个函数 + 它们的全部调用点。

但**「带洞」≠「有单态调用点」**：`heapq` 的 4 个洞全部有 `list[int]` 调用点（`nlargest`/`nsmallest`/
`merge`/`_keyed`），而 `typing.cast`/`enum.unique` 这类工具的洞永远填不上（它们是「转发任意值」的
工具函数，用户传什么类型都合法 —— 填一个具体类型反而收紧接受面）。
**这也说明收益要按模块量，不能按总数拍。**

## 5. 三条候选方案与取舍

先说共同的**硬约束**（违反任何一条都直接否决）：

- **H1（ABI 冻结）**：跨模块签名在定义方编译时冻结，调用点不得因回填改寄存器装填
  （`src/typecheck/call.cpp:149-153`，0.864 BUG_XMOD_CALLBACK）；
- **H2（fail-closed）**：错判必须报错或退化到 unknown，**不可**静默错值；
- **H3（旧缓存必须失效）**：bump `kModuleFormatVersion`（§2.2）；
- **H4（多态必须退化）**：同一导出函数被 `list[int]` 与 `list[str]` 同时调用是合法 Python，
  必须能退化（§3.5 实测：现状两种写法各有缺陷）。

### 5.1 方案 (a)：新 type tag（`hole` 独立编码）

**做法**：在 `enc_type` 的 `TyKind::Unknown` 分支里，先判「是不是洞」
（`t.get() != t_unknown().get() && t->sub.empty()`，与 `join.h:62-68` 的 `ty_contains_hole` 同一判据），
是则写新 tag（现有 tag 已用到 47，取 **48**），否则维持 `u8(0)`：

```cpp
// 伪代码：src/ir/module.cpp:355-363 的 else 分支
} else if (t.get() != t_unknown().get()) {
    e.u8(48);          // tag 48 = hole（可填、非单例）
} else {
    e.u8(0);           // 真正的 unknown（推断失败）
}
```

解码侧 `dec_type` 加 `case 48: return fresh_hole();`（`src/ir/module.cpp:525-651`）。

| 维度 | 评估 |
|---|---|
| 改动量 | `enc_type` 1 处 + `dec_type` 1 处 + bump，**约 10 行** |
| ABI bump | **必须**：`kModuleFormatVersion` 20 → 21（新增 tag 属「格式扩展」） |
| H3 旧缓存 | 自动失效（`interface_hash` 变 + manifest `abi` 行变 + toolchain 指纹变） |
| H1 ABI 冻结 | **不解决**。洞可辨识了，但调用点回填仍会改 ABI → 必须配合「只填自己模块」或特化 |
| H2 fail-closed | **天然满足**：旧解码器读 tag 48 会走 `dec_type` 的 `default: throw std::runtime_error("unknown type tag in interface")`（`src/ir/module.cpp:650`）→ 报错而非静默错值。**这是唯一一个「旧解码器明确报错」的方案** |
| H4 多态 | 不涉及（那是填充策略的问题，不是编码问题） |
| 风险 | **低**。纯编码层，不碰类型检查/降级/后端 |

**代价**：`kModuleFormatVersion`++ 会让**全部** modcache 一次性失效（重编整棵树，
按 `docs/next-round-plan.md` §0 的 `--quick` 口径约 0.1s 增量构建 / 全套 1:21 → 首次会慢一些）。
这是可接受的一次性成本。

### 5.2 方案 (b)：复用 `ann_unknown` 字节，加「洞」标志

**做法**：`ann_unknown` 现在是 0/1 的 u8（`src/ir/module.cpp:258,265`），语义是「显式 object/Any」。
把它扩成**三态**：`0` = 无标注洞不可填、`1` = 显式 Any（现状）、`2` = **裸容器洞（可填）**。
不需要新 tag，字节数完全不变。

| 维度 | 评估 |
|---|---|
| 改动量 | `enc_sig` 2 处（pos/kwonly）+ `dec_sig` 2 处 + 生成端 `typecheck_sig.cpp:184` 分「裸容器」/「显式 Any」两种 + bump，**约 20 行** |
| ABI bump | **必须**：虽然是「同字节不同语义」，但旧 `.pya` 里 `ann_unknown=1` 的含义是「显式 Any」；新解码器若把 1 当「显式 Any」、2 当「洞」则**能兼容旧字节**（旧里没有 2）。技术上可以做到「fmt++ 但仍能读旧」，**但 `kModuleFormatVersion` 必须 bump**，否则旧缓存被当新格式读 → `ann_unknown=1` 被误认为显式 Any（行为等同现状，不会错值但也不会收敛 → 收益为 0，属「静默不生效」） |
| H1 ABI 冻结 | **不解决**（同 (a)） |
| H2 fail-closed | **不满足** —— 这是 (b) 的致命缺陷：旧解码器读到 `ann_unknown=2` 会把它当 `!= 0` → 即「显式 Any」，**不会报错，只是静默按现状处理**。这本身不错值（退化到 unknown），但**依赖 fmt 守卫**；一旦有人手工构造/复用了旧 fmt 的 .pya，就会静默丢掉洞信息 |
| **覆盖面** | **致命**：`ann_unknown` 只存在于 `pos`/`kwonly`（`src/ir/module.cpp:258,265`），**`vararg_ty`/`kwarg_ty` 没有这个位**（`:267-276`）。而 `heapq.merge` 正是 `*iterables: list` —— **方案 (b) 覆盖不到 heapq 最典型的泛型函数之一**，除非同时给 vararg 加新字段（那就退化成接近 (a) 的改动量） |
| H4 多态 | 不涉及 |
| 风险 | **中**。语义重叠（「显式 object」vs「裸容器待填」是**不同**的用户意图，塞进一个字节会长期埋坑） |

**结论**：省下的只是「一个 tag 字节」，却付出了「语义重叠 + vararg 覆盖不到 + 旧解码器不报错」三项代价。
**不推荐。**

### 5.3 方案 (c)：不跨模块填洞 —— 要求标注 / 泛型体特化

两条子路线：

**(c-1) 要求标注**：把 `docs/next-round-plan.md` §3 的「编译器侧候选」门槛（≥2 个真实 stdlib 模块各 ≥20%、
fail-closed）对照到实处 —— 直接要求用户把 `def f(xs: list)` 改成 `list[int]`。

**(c-2) 泛型体特化**：`docs/archive/round-0.471-0.518.md` §8.3 的候选 (a)，即「按推断出的元素类型
给函数体生成静态特化版本」，而不是「改形参类型」。

| 维度 | (c-1) 要求标注 | (c-2) 泛型体特化 |
|---|---|---|
| 改动量 | 0（改 stdlib 源码 + 文档） | **大**：需要「同一函数多份代码生成」+ 调用点选版本 + 符号多份化 |
| ABI bump | **不需要** | 需要（符号多份化改 mangling） |
| H1 ABI 冻结 | 天然满足（不改 ABI） | 满足（每份特化各有自己冻结的 ABI） |
| H2 fail-closed | 满足（不标注就报错） | 需要精心设计（选错版本 = 静默错值） |
| H4 多态 | 天然满足（标注后多态是**用户错误**，编译期报错） | 满足（按实参类型选版本） |
| 真实收益 | **0**（不解决 §4.3 的崩溃，也不降 unknown） | 上限同 §4.2：heapq 7 → 2 |
| 门槛（§3 的「≥2 模块各 ≥20%」） | 不适用（不是编译器改动） | **通过**：`heapq`（7→2，−71%）、`copy`（8 个函数）等都有单态调用点；但需要逐模块实测 |
| 对 114 个带洞导出函数 | 要改 114 个签名 + 全部调用点 | 不用改源码，但实现量大 |

**(c-1) 的致命问题**：它把 114 个导出函数的洞变成「必须人工标注」的负担，而 `heapq` 自己的
docstring（`stdlib/heapq.py:8-11`）已经承认「同一个程序里先传 int 列表再传 float 列表会被
fresh_hole 定型成首个类型（PA 类型系统限制）」—— 标注成 `list[int]` 后，`list[float]` 的调用点
**直接编译失败**（§5.4 实测）。也就是说 (c-1) 会**收紧**语言接受面，与「减少误报」的路线冲突。

### 5.4 三方案横向对比（含 heapq 的具体形状）

| 判据 | (a) 新 tag | (b) ann_unknown 三态 | (c) 不跨模块 |
|---|---|---|---|
| heapq `nlargest`（普通形参） | ✅ 洞可辨识 | ✅ | ❌ 仍 unknown |
| heapq `merge`（`*args`） | ✅ | ❌ **覆盖不到**（无 ann_unknown 位） | ❌ |
| `list` vs `list[object]` 可区分 | ✅ | ✅ | ✅（不改） |
| 旧解码器读新字节 | ✅ **明确报错** | ❌ 静默当显式 Any | ✅ 不涉及 |
| 语义清晰度 | ✅ 高（洞是一等表示） | ⚠️ 低（与显式 Any 重叠） | ✅ 高 |
| 实现量 | **小（~10 行）** | 小（~20 行） | (c-1) 0 / (c-2) 大 |
| 单独能否修复 §4.3 的崩溃 | **否**（只让洞可辨识；还需填充策略） | 否 | 否 |
| 是否为后续工作的**必要地基** | ✅ **是** | ⚠️ 部分（vararg 缺位） | ❌ 否 |

**关键判断**：三个方案**都不能单独**修好 `nlargest` 的崩溃 —— 因为崩溃的直接原因是
「洞没填上 → unknown 比较」。方案 (a)/(b) 解决的是「**洞在跨模块时是否可辨识**」，
这是**必要条件**而非充分条件：还需要「A2 的填充机制对导入签名也生效」+「编译顺序收敛」。
因此正确的工作拆分是 **「(a) 打地基 → A2 扩展填充 → 跨模块收敛」三步**，而不是「选一个方案一步到位」。

### 5.5 推荐

**推荐方案 (a)：新 type tag 48 编码洞，`kModuleFormatVersion` 20 → 21。理由三条：**

> ⚠️ **(a) 是地基，不是完整方案。** 它只满足 C1（洞可辨识）；C2（不被 `ann_unknown` 挡住）、
> C3（跨模块重查）、C6（只读函数体的证据源，§1.6.2）**都仍需单独做**。
> 若只做 (a) 就宣布「跨模块收敛完成」，会得到「接口里洞可辨识、但函数体仍不收敛」的半成品。

1. **它是唯一 fail-closed 的选项**：旧解码器读 tag 48 走 `dec_type` 的 `default` 抛
   `unknown type tag in interface`（`src/ir/module.cpp:650`），不会静默降级 —— 满足 H2；
   (b) 的旧解码器会把新值当「显式 Any」，静默丢信息。
2. **它覆盖 `*args`/`**kwargs`**：tag 走 `enc_type`，`vararg_ty`（`src/ir/module.cpp:267-271`、`:272-276`）
   自动覆盖 —— `heapq.merge` 这个 heapq 最典型的泛型函数能进方案；
   (b) 需要另加字段才能覆盖，等于放弃了自己「省字节」的唯一优势。
3. **改动小、语义正交**：「洞 = 可填的 Unknown」「unknown = 推断失败」是两个概念，
   各自一个 tag 最直白；后续 A2 扩展填充时，判据直接复用 `ty_contains_hole`（`join.h:62`），
   不需要再解释「`ann_unknown==2` 是什么意思」。

**不推荐 (c) 作为主路线**，但保留它的正确部分：**`heapq.merge` 的 vararg 洞需要先单独修
（`call.cpp:334` 加 `fill_holes_recursive`）**，这是 (a) 落地的**前置**，因为即使接口能表达洞，
模块内 vararg 不填洞的话 `merge` 永远停在 `list[unknown]`。

## 6. 施工图（下一版按此执行）

### 6.1 落地顺序（每步独立可回退）

| 步 | 内容 | 验收 | 回退条件 |
|---|---|---|---|
| S0 | **前置**：`src/typecheck/call.cpp:334` 的 vararg 分支加 `fill_holes_recursive(fn->vararg_ty, a.ty, 0)` + `sig_dirty`（与 HEAD `:261-265` 同形），`func.cpp:309-320` 的回填循环补 `info->vararg_ty`/`info->kwarg_ty` | `def f(*xs: MutableSequence)` 的 `types` 从 `func(*list[unknown])` 变 `func(*list[int])`；`merge` 在单模块内收敛 | 套件掉用例 |
| S1 | `enc_type` 加 tag 48、`dec_type` 加 `case 48: return fresh_hole()`；`kModuleFormatVersion` 20→21 | 同一源码分别编成 A/B 两模块，A 的 `.pya` 里 `list` 形参的内部字节是 `06 30`（list + tag 48）而非 `06 00` | — （纯编码层，无行为变化） |
| S2 | **填充策略**：`call.cpp` 对 `foreign` 签名**仍不回填**（H1），但把「洞位置 + 实参类型」记进本模块的**编译期证据**；本模块内调用自己的函数时照常回填（A2 已做） | 本模块场景（§4.3 复现 B 的 `MutableSequence` 版）保持正确 | — |
| **S2.5** | ~~等价性（清 `ann_unknown`）~~ **已撤销**：§1.6.4 实测「填了就等价」（4 组对照 non-quad asm diff 全为 0）。**改用**：§1.6.2 的矩阵表明「只读体 + 有调用点」在 `ann_unknown=0` 下**今日已收敛**，所以在模块内**不需要额外改**；跨模块才是真缺口（C1+C2+C3） | 用 §1.6.1 的 8 格矩阵逐格复核；`x6_ms_read_call.py` 保持 `func(list[int])`，`x2_list_read_call.py` 在 A2 后变绿 | 矩阵任一格回归 |
| S3 | **跨模块收敛**：`prepare_program` 加**外层 fixpoint**（最多 2–3 轮）：若某轮有模块的导出洞被填、接口哈希改变，则重编依赖它的模块 | `heapq` 的 `nlargest` 签名在整程序编译后变成 `list[int]`（需 `PYADAMAS_TYPE_STATS` 或 `deps --json` 佐证）；§4.3 的复现 A 输出正确 | 任何一轮后接口哈希**不收敛**（振荡）→ 立即 fail-closed（报错并建议加标注） |

> ⚠️ **S3 是本任务之外的一个独立版本量**（`next-round-plan.md` §1.3 的正确性），
> 因为它动的是驱动层的编译循环，风险面远大于 S1/S2。S1 可以先合入（纯编码 + bump），
> S2/S3 再单独排。

### 6.2 fail-closed 规则（必须写进实现）

1. **多态导出洞**：若某个导出函数的同一洞位置被两种**不同**的具体类型填充 → 该洞**放弃填充**，
   签名的洞位置按 `list[unknown]` 编进接口（**不可**取第一个类型，那是 §3.5 的静默错值）；
2. **旧 `.pya`**：fmt/abi 不等 → `decode_module_interface` 返回 `unexpected`（现行为），
   `try_cache` 判 miss 重编（`build.cpp:441-445`），**不得**降级使用；
3. **振荡**：S3 的 fixpoint 若在 N 轮后仍有接口哈希变化 → 报错 `module interface did not converge;`
   `annotate the parameter`（参照 `src/typecheck/infer.cpp:49-53` 的既有措辞风格），**不可**静默截断；
4. **契约联动**：`src/typecheck/contract.cpp:29-35` 的 `if (p.ann_unknown) continue;` 需要区分
   「显式 Any」（跳过）与「裸容器洞」（**不应**跳过 —— 它是待收敛的，契约模式应要求它在
   导出面收敛成具体类型）。否则 §4.7 的 114 个函数在契约模式下会被静默豁免。

### 6.3 验收判据（下一版收工前必跑）

```bash
# 1. 接口字节：list 形参的元素位置是 tag 48，不是 00
python3 <dump 脚本> build/lead/modcache/<heapq>/mod.pya nlargest
#    期望看到 [NNN] 06h list → [NNN] 30h hole（而非 00h unknown）

# 2. 类型收敛：整程序编译后 heapq.nlargest 不再是 list[unknown]
PYADAMAS_TYPE_STATS=1 build/lead/pyadamas check <含 nlargest 的用例>
#    期望 container_elem 从 7 降到 <= 3（参考 §4.2 的反事实上界 2）

# 3. 行为验收（最重要）：§4.3 的崩溃用例必须输出 CPython 结果
build/lead/pyadamas run /tmp/a3/v_b_only.py     # 期望 [185, 148, 111]，不抛异常

# 4. 不回归：不含 0 的用例、以及 sorted(list[int]) 直调
build/lead/pyadamas run /tmp/a3/d3_bare_list_nozero.py   # 期望 [1, 2, 3]

# 5. 旧缓存判失效：拿 0.950 的 modcache 直接编译必须重编而不是命中
PYADAMAS_CACHE_DIR=<0.950 的旧目录> build/lead/pyadamas build -O2 -o /tmp/t <用例>
#    期望看到 "note: building module heapq"（PYADAMAS_VERBOSE 或 build --verbose），而非 cached

# 6. 闸门（next-round-plan.md §5）
flock /tmp/pyadamas-checkall.lock bash tools/checkall.sh --quick --jobs 8
```

**7. 2×2 证据源矩阵（§1.6.1，A6 判据的核心）** —— 每一格都必须与预期一致，
`types` 读数逐字比对（本轮基线见 §1.6.1 的表）：

| 用例（`/tmp/a3/`） | 形状 | 修复后预期 |
|---|---|---|
| `x1_list_read_nocall.py` | `list` + 无调用点 + 只读 | **保持** `func(list[unknown])`（两条证据源都没有，**这是正确行为**） |
| `x2_list_read_call.py` | `list` + 有调用点 + 只读 | **应变绿** `func(list[int])`（等 A6 第二步绕开 `ann_unknown` 早退；A6 第一步后**仍是红**，已实测） |
| `x3_list_write_nocall.py` | `list` + 无调用点 + 写入 | 保持 `func(list[int])`（今日已绿） |
| `x4_list_write_call.py` | `list` + 有调用点 + 写入 | 保持 `func(list[int])` |
| `x5_ms_read_nocall.py` | `MutableSequence` + 无调用点 + 只读 | **保持** `func(list[unknown])` |
| `x6_ms_read_call.py` | `MutableSequence` + 有调用点 + 只读 | 保持 `func(list[int])`（今日已绿，防回归） |
| `x7_ms_write_nocall.py` | `MutableSequence` + 无调用点 + 写入 | 保持 `func(list[int])` |
| `x8_ms_write_call.py` | `MutableSequence` + 有调用点 + 写入 | 保持 `func(list[int])` |

> ⚠️ **`x1`/`x5` 的精确判据（注意限定范围）**：
> **`x1`/`x5` 在「无调用点」时没有任何证据源，必须保持 `list[unknown]`。**
> 若某个改动让它们在**仍然没有调用点**的前提下收敛，说明该改动在**没有证据的情况下臆测类型** ——
> 属于静默错值风险，判负。
>
> **但不要把这条读成「x1/x5 天生就该是 unknown」**：它们欠缺的是**调用点**这一条证据源，
> 不是「裸容器标注注定推不出来」。一旦补上调用点，就变成 `x2`/`x6` —— 那是**应该**收敛的。
> 事实上 `x6`（`MutableSequence` + 有调用点 + 只读）在 HEAD 上**已经**收敛（§1.6.1）。
>
> **对 A6 第二步的预期（与 lead 对齐）**：洞填充走的是**调用点证据**（`bind_param` →
> `fill_holes_recursive`，`call.cpp:259-265`），没有调用点就不会触发。所以 A6 第二步实施后：
> `x1`/`x5` **仍是 `list[unknown]`（正常，不是回归）**；`x2` 变绿。
> 若 `x1`/`x5` 无端变绿 → 按上文判负。
>
> **A6 第一步落地后的实测状态（2026-12-07 00:09 构建）**：8 格**全部与基线相同**（逐格 `cmp` 过）；
> 即 `x2` 目前**仍是红的**（`func(list[unknown])`），符合预期 —— A6 第一步改的是 §3.5 的
> *不标注*形参多态退化，不碰 `ann_unknown` 早退。**`x2` 变绿要等 A6 第二步。**

### 6.4 附：本轮取证脚本与复现物（都不在仓库里，供复核）

| 路径 | 用途 |
|---|---|
| `/tmp/a3/dec.py` | 按 `src/ir/module.cpp` 的 enc/dec 逐字段解码 `.pya`（本文所有字节 dump 由它产出） |
| `/tmp/a3/scan_holes.py` | 扫 modcache 统计「带洞的导出签名」（§4.7） |
| `/tmp/a3/count_append.py` | 数 `mod.s` 里 `pa_list_append` 的 `heap=` 实参（§4.2） |
| `/tmp/a3/x1_*`..`x8_*`（8 个） | §1.6.1 的 2×2 证据源矩阵（A6 验收判据的基线） |
| `/tmp/a3/an2_unann_two_calls.py` | §3.5 的 `p.multi` 退化判别用例（**不标注** + 两个冲突调用点；唯一能被 A6 第一步改善的形状） |
| `/tmp/reg_multi.py` / `/tmp/reg_multi2.py` | lead 提供的跨调用点回归用例；实测两者都是 `xs: list`（有 `ann_unknown`），**到不了 `p.multi`**，基线已是 `list[unknown]`、运行期正确 |
| `/tmp/a3/y1_*`..`y4_*`（4 个） | §1.6.4「填了就等价」的 asm 对照 |
| `/tmp/a3/n3_ms_len.py` | 早期误判用的反证用例（**结论已撤回**，保留作反面记录） |
| `/tmp/a3/v_b_only.py` | §4.3 崩溃复现 |
| `/tmp/a3/d1_bare_list_zero.py` / `d2_mutable_seq_zero.py` | 洞填/不填的对照（同模块） |
| `/tmp/a3/stdlib_copy/` | heapq 4 个签名改成 `list[int]` 的副本（§4.2/§4.5 反事实） |
| `/tmp/pyadamas-base` | 基线编译器（0.950 树） |

## 7. 本轮未验证的项（下一版必须补）

按「结论强度」排序。每项都写清**为什么没验证**（A3 只读、或依赖未合入的改动）。

| # | 未验证项 | 为什么 | 怎么验 |
|---|---|---|---|
| ~~U1~~ | ~~清掉 `ann_unknown` 后是否等价~~ **本轮已验，结论是「不需要清，填了就等价」**（§1.6.4，4 组对照 non-quad diff 全 0） | — | — |
| **U1'** | **A2 修完 `ann_unknown` 早退后，`list` + 有调用点 + 只读 是否变绿**（矩阵第 2 行 → 第 6 行） | A2 的改动尚未合入（A3 只读）；本轮只测到 HEAD 的「❌」 | A2 合入后用 `/tmp/a3/x2_list_read_call.py` 复核：`types` 应变成 `func(list[int]) -> int`；同时 `/tmp/a3/x1_list_read_nocall.py` 必须**保持** `list[unknown]`（无调用点、无写入 = 两条证据源都没有） |
| U2 | **A6 第一步（`degrade_to_element_unknown`）合入后，§3.5 的判别用例是否真的变了** | 写本文时工作区是干净 HEAD（`src/` 无改动、`build/lead/pyadamas` 与基线 `cmp` 逐字节相同），A6 尚未落地；§3.5 的表格是**基线读数 + 预期** | `build/lead/pyadamas types /tmp/a3/an2_unann_two_calls.py` 应从 `func(unknown)` 变 `func(list[unknown])`；`/tmp/reg_multi2.py` 与 `/tmp/reg_multi.py` **不应变化**（`xs: list` 有 `ann_unknown`，到不了 `p.multi`）；再跑 `/tmp/reg_multi.py` 确认运行期仍是 `[1, 2]` / `['a', 'b']` |
| U3 | **跨模块 fixpoint 的实际收敛性**（S3） | 需要改 `src/driver/build.cpp` 的 `prepare_program`（A3 只读） | 按 §6.1 S3 实现后，用「接口哈希两轮不变」作为停机判据；振荡用例要专门构造（A 依赖 B、B 的回填又改 B 的接口） |
| U4 | **`kModuleFormatVersion` 从 20 bump 到 21 时，`progcache` 是否需要同步失效** | 本轮只核到 modcache 的三层（§2.2）；`progcache` 的键是「链接输入摘要」（`build.cpp:938-955`），`.pya` 不在键里 —— 推测天然失效（`.o` 变了 → 摘要变），**未实测** | bump 后拿同一份入口程序编两次，第二次必须 miss（`p.verbose` 打 `program cache hit` 即为命中；应不出现） |
| U5 | **`tests/modules/` 的跨模块洞用例覆盖不足**（已扫，非未知） | 实测 `grep -rln 'xs: list' tests/modules/` 只命中 **3 个文件**（`xmod_callback_import_lambda/{lib,main}.py`、`xmod_container_annot/mid.py`），且**没有**任何 `*args: list` 形式的用例 → vararg 洞与多态洞在跨模块测试里是**空白** | 按 §6.3 的验收判据补 `tests/modules/` 用例（洞 × 普通形参 / vararg / 多态 三种） |
| U6 | **方案 (a) 落地后 `interface_hash` 的变化是否会让「同内容不同目录」的缓存共享失效** | 洞的编码会让同一个函数的接口字节变化（`06 00` → `06 30`），但**所有模块一起变**，不影响「同内容同哈希」的不变量（`src/ir/module.cpp:664-668`）。**推断安全，未实测** | bump 后编两份同源码不同目录的程序，`deps --json` 的 `interface_hash` 必须相同 |
| U7 | **§4.6 的性能数字的机器状态** | 共享开发机，其它代理（A2 重建 `build/lead`）在跑编译，wall clock 有噪声 | 用 `tools/abbench.sh`（独立 worktree + 交替测量 + 中位数）在空闲机上重测 |

## 8. 与其它文档的接口

- **`docs/unknown-convergence.md` §6**：本文是它的可行性论证版；§4.3 的因果链应回写进该文 §9（A1 任务）。
- **`docs/next-round-plan.md` §1.3**：本文对应「跨模块收敛（独立一版）」的施工图；§6.1 的 S0
  是 §1.2（模块内接线）的补充（vararg 分支），S1 是独立的编码版本。
- **`docs/next-round-plan.md` §3「编译器侧候选」**：本文 §5.3 的 (c-2) 与它的门槛对照结论一致
  （需要「≥2 个真实 stdlib 模块各 ≥20%、fail-closed」；heapq 单独就能过，但不能只做一个模块）。
- **`docs/compatibility.md:75`（`None` 与 `0` 同表示）**：本文 §4.3 第 4 环**不是**建议修的 bug，
  它是既定的表示取舍；本文的修法是**绕开**它（让元素收敛成 int，不进 unknown 比较）。
