# unknown 收敛：实测台账与真实杠杆（2026-11-27）

> 本文是 `unknown-convergence-plan.md` 的**结论版**。计划文档记录了 0.713–0.722 的
> 全部排查过程（含 5 次被证伪的假设），本文只保留**可执行的结论**。
>
> ## 1. 一句话结论
>
> **当前 unknown 的主要代价不来自「局部变量推不出来」，而来自「泛型函数 + 分别编译」。**
> 修局部变量推断（0.719–0.722 方向）收益接近零；真正值得做的是让泛型函数的形参
>在分别编译下拿到调用点的实参类型。
>
> ## 2. 实测数据（`PYADAMAS_TYPE_STATS=1`）
>
> ### 2.1 类型统计
>
>| 程序 | 统计 |
>|---|---|
>| container 基准 | `container_elem` 7 + `local_unknown` 8 + `call_*` 9 |
>| gcbench 基准 | `container_elem` 2 |
>| interp2（多模块） | `local_unknown` 21，**零 import 类、零 container_elem** |
>
> ### 2.2 未知元素对生成代码的实际影响（反汇编计数）
>
>| 程序 | unknown 元素 append | 总 append | 比例 |
>|---|---|---|---|
>| interp2 | 1 | 49 | 2% |
>| **container** | **14** | 18 | **78%** |
>| gcbench | 1 | 11 | 9% |
>| oopbench | 0 | 6 | 0% |
>
>**统计数 ≠ 代价。** interp2 的 21 处只占 1/49 的 append；container 的 7 处
>`container_elem` 却占 78% —— 因为前者大多是「if 分支内定义、分支内使用」，
>后者是泛型函数的元素类型贯穿整个函数体。
>
> ## 3. container 那 14/18 的来源（追到根）
>
>container 基准源码里没有这些名字，全部来自 `stdlib/heapq.py`：
>
>```python
>def nlargest(n: int, iterable: list, key: object = None) -> list:
>    ks: list = []
>    for x in iterable:          # iterable: 裸 list -> x 的元素类型未知
>        ks.append(key(x))       # -> ks 元素 unknown（container_elem）
>    out: list = []              # -> out 元素 unknown
>    ...
>```
>
>`nlargest` / `nsmallest` / `merge` 都是**泛型函数**：元素类型由调用方决定。
>
>## 4. 为什么现在修不了：两个架构事实
>
>### 4.1 没有类型变量
>
>`grep TypeVar src/typecheck/` 结果为零；`ret_specialized` 只服务硬编码的 `random.choice`。
>所以泛型函数没有「按调用点实例化」的表达方式。
>
>### 4.2 分别编译切断了反向传播
>
>heapq.py 是独立编译单元：它检查函数体时 `iterable` 的元素类型是洞；
>调用点（main.py）填的是**接口副本**里的洞，**改不到 heapq 已编译的函数体**。
>这不是注解缺失，也不是标记缺失，是「泛型 + 分别编译」的组合缺口。
>
>## 5. 被证伪的方向（不要再走）
>
>| 方向 | 证伪方式 | 结果 |
>|---|---|---|
>| 形参无注解是主因 | 读 lexer.py 第一行（`src: str` 有注解） | 假设不成立 |
>| while 循环 join 污染 | 最小复现 | 零 unknown |
>| str 下标/切片推断差 | 最小复现 | 零 unknown |
>| 统计是重查轮中间态 | `round-boundary` 标记实测 | 每单元只跑一轮，是真 unknown |
>| 模块级全局循环（`for k in KW`） | 最小复现 | 零 unknown |
>| 让具体类型穿过 if 合并 | 三次实现 | 套件 600/600/598，静默错值 |
>| GC 内部优化（标记位外移 / 头部快路径） | 0.710/0.711 | 归因错 / 崩 19 用例 |
>
>## 6. 唯一值得做的方向
>
>**让泛型函数在分别编译下拿到实参类型。** 最小可行形态：
>
>1. 对「形参是带洞容器」的函数，在**本模块内**的调用点把洞填上后触发 `sig_dirty` 重查
>   （机制已存在：`src/typecheck/call.cpp:229` 的 `fill_holes_recursive` + worklist）；
>2. 跨模块沿用同一套：接口里携带「形参洞是否已被调用点填充」的信息，
>   编译顺序上双方都能收敛；
>3. 验收：container 的 unknown 元素 append **14 → 个位数**；
>   套件 603 + difftest 546-0 全绿。
>
>⚠️ 改跨模块接口要 bump `kModuleAbiVersion`（否则旧 modcache 不失效）；
>⚠️ 这是推断放宽，错判会静默错值 —— difftest + 套件是唯一防线。
>
>## 7. 相关文档
>
>- 排查全过程：[unknown-convergence-plan.md](unknown-convergence-plan.md)
>- unknown 的运行期语义与缺口：[unknown-semantics-audit.md](unknown-semantics-audit.md)
>- unknown 来源总账（628 文件口径）：[frontend-gaps.md](frontend-gaps.md)

## 8. 补充实测：**模块内**的泛型洞填充也不生效（0.725）

原以为「本模块内调用点填洞 + sig_dirty 重查」已经可用（call.cpp:229 有这套），
实测**不生效**：

```python
def f(xs: list) -> int:        # 裸 list -> 元素是洞
    ks: list = []
    for x in xs:               # x 仍是 unknown
        ks.append(x)
    return len(ks)

def main() -> int:
    data: list[int] = [1, 2, 3]
    return f(data)             # 实参 list[int]，洞应被填成 int
```

`PYADAMAS_TYPE_STATS=1` 结果：

    cat=container_elem count=2 examples=f.out,f.ks
    cat=local_unknown count=2 examples=f.y,f.x

也就是说：**连模块内的调用点填洞都没有反映到函数体**。
所以 §6 的第 1 步不是「机制已存在，直接用」，而是「机制存在但没生效，要先查为什么」。

排查入口（下一轮）：
1. `xs: list` 解析出的 `p.ty` 里到底是 `fresh_hole` 还是 `t_unknown()` ——
   若两者混淆，`ty_contains_hole` 判假，`fill_holes_recursive` 不会被调用；
2. 即使填了 `p.ty`、置了 `sig_dirty`，worklist 重查 `funcdef_impl` 时是否重新声明了形参作用域；
3. 重查后 `cur_->vars[xs]` 是否已是 `list[int]`（加一行调试打印即可确认）。

这三步都是小改动、可单点验证；先确认第 1 步，再决定要不要动跨模块接口。

## 9. 根因定位：裸容器标注被 ann_unknown 早退吞掉（0.871 回归 + 两条独立缺口）

> 写于 2026-12-06（HEAD `dc217da` = 0.950）。本节所有输出都是**逐字实测**：
> 编译基线用 `/tmp/pyadamas-base`（0.950 快照，A2 尚未改 src/ 时构建，
> `deps --json` 实测 `compiler.version=0.950`、`module_abi=2`），
> CPython 用 `python3 --version` = **3.14.4**，机器 48 核。命令里凡 `run` 都带 `--rebuild`
>（`run` 默认复用 progcache，不加会读到旧产物，我踩过）。

### 9.0 一句话

**`def f(xs: list)` 比 `def f(xs)` 还差。** 不标注能靠调用点推出 `list[int]`；
标注裸 `list` 反而停在 `list[unknown]`，并且在「元素含 0 + 需要元素比较」时
从**性能问题**放大成**用户可见的 `TypeError` 崩溃**。

这条现象有**两条独立的成因**（不是三条 —— 曾误判出第三条「函数体层」，已撤回，
见 §9.4）：

| # | 层 | 引入时间 | 现状（0.951） | 归属 |
|---|---|---|---|---|
| 1 | **签名层**：裸容器被算进 `ann_unknown` → 调用点早退 → 洞不填 | **0.871 回归**（2026-11-30） | `types` 显示 `func(list[unknown])` | 可修回归，A2 |
| 2 | **跨模块层**：分别编译的定义单元，洞在编译该单元时冻结 | 架构事实 | **已不崩溃**（§10.8 的 kind 3 宽松口径修好了排序）；剩元素类型跨模块丢失（性能项） | A3 / `module-hole-abi.md`、task-4 |

修好第 1 层后**同模块场景应当完整恢复** —— 仓库里 0.476/0.558 的遗留二进制就是
「第 1 层修好」的状态，实测行为与 CPython 一致（§9.5 的期望值表）。
第 2 层（跨模块）只能靠 `module-hole-abi.md` 的方案解决。

### 9.0.1 对 `docs/next-round-plan.md` §1.2 验收条款的**实质修正**

§1.2（与本轮 §6）写的验收标准是「最小复现的 `f.x`/`f.ks` 从 stats 中消失」。
**这一条是错的，必须改。** 理由：

- 0.476/0.558 的二进制**行为已经完全正确**（`types` 收敛、`sorted([0,1,2])` 返回
  `[0, 1, 2]`、`x.bit_length()` 返回 `3`），但同一份代码上
  `PYADAMAS_TYPE_STATS=1` 仍然报 `local_unknown f.x` + `container_elem f.ks`；
- 也就是说：**这条验收标准从 0.476 起就没达成过，但那时行为是对的** ——
  它不是一个有效判据（证伪见 §9.4）；
- 拿它当验收线，会让一个**行为已经正确**的版本被判失败，并把修复方向引向一个
  不存在的缺口（本轮我和 lead 都据此误判出「第 2 层」，差点立项）。

**应改为行为判据**（§9.5 的期望值表、§9.10 的五条判据）：
`types` 显示 `func(list[int])`、`sorted([0,1,2])` 输出 `[0, 1, 2]`、
`x.bit_length()` 输出 `3`。

### 9.1 第 1 层：机制（行号以 HEAD `dc217da` 为准）

裸 `list` 注解解析成 `list[fresh_hole]`（`src/typecheck/annotation.cpp:109`；
`fresh_hole()` 是**独占可变**的 Unknown 实例，`src/typecheck/join.h:62` 的
`ty_contains_hole` 靠 `t.get() != t_unknown().get()` 区分它与全局单例）：

```cpp
// src/typecheck/typecheck_sig.cpp:181（build_sig 的 add_pos lambda）
p.ty = parse_annotation(arg.annotation.get(), f.line);      // list[fresh_hole]
// src/typecheck/typecheck_sig.cpp:184-186
p.ann_unknown = (arg.annotation && p.ty && p.ty->kind == TyKind::Unknown &&
                 !is_union_ty(p.ty)) ||
                pyadamas::annotation_spells_any(arg.annotation.get());   // ← 恒为 true
```

第二个合取项来自契约检查（M1/M2）：`src/typecheck/contract.cpp:113-119` 的
`annotation_spells_any()` 在 `src/typecheck/contract.cpp:116` 对**整条注解就是裸容器名**
返回 true，裸容器名表在 `src/typecheck/contract.cpp:76-80`：

```cpp
// src/typecheck/contract.cpp:76-80
bool bare_container_name(const std::string& id) {
    return id == "list" || id == "dict" || id == "set" || id == "tuple" ||
           id == "List" || id == "Dict" || id == "Set" || id == "Tuple";
}
// src/typecheck/contract.cpp:113-119
bool annotation_spells_any(const Expr* e) {
    if (!e) return false;
    // 只有**整条注解就是裸容器**时才算显式动态；list[str] 里的 list 不算。
    if (e->kind == ExprKind::Name && bare_container_name(static_cast<const Name&>(*e).id))
        return true;
    return spells_any_rec(e);
}
```

于是 `def g(xs: list)` 的 `p.ann_unknown == true`。而 `src/typecheck/call.cpp:198`：

```cpp
// src/typecheck/call.cpp:198
if (p.ann_unknown && !p.inferred) return;
```

**提前返回**，永远走不到 `src/typecheck/call.cpp:259-265` 的填洞分支：

```cpp
// src/typecheck/call.cpp:259-265
const bool ty_has_hole = p.ty && p.ty->kind != TyKind::Unknown &&
                         ty_contains_hole(p.ty, 0);
if (!foreign && ty_has_hole && ty && ty->kind != TyKind::Unknown) {
    fill_holes_recursive(p.ty, ty, 0);
    fn->sig_dirty = true;
    sync();
}
```

注意 `ty_has_hole` 的判据（`p.ty->kind != TyKind::Unknown`）对裸 `list` **本来是成立的**
—— 裸 `list` 的 `kind` 是 `List`，不是 `Unknown`。也就是说这段填洞代码本来就是为
「裸容器」写的（`call.cpp:246-258` 的注释逐字说明了这一点，来自 0.458 的 `a987baee`），
**是 `call.cpp:198` 把它挡在门外**。这也解释了为什么**嵌套**裸容器的洞今天能填：
`dict[str, list]` 的整条注解不是裸容器名，`annotation_spells_any` 返回 false，
`call.cpp:198` 不触发，`call.cpp:259` 正常填内层洞。

### 9.2 第 1 层的实测证据

最小复现（`/tmp/a1/ev/e1_min.py`）：

```python
def f(xs) -> int:
    return len(xs)

def g(xs: list) -> int:
    return len(xs)

def h(xs: list[int]) -> int:
    return len(xs)

data: list[int] = [1, 2, 3]
print(f(data), g(data), h(data))
```

```
$ /tmp/pyadamas-base types e1_min.py
data                     list[int]
f                        func(list[int]) -> int
g                        func(list[unknown]) -> int
h                        func(list[int]) -> int

$ /tmp/pyadamas-base run --rebuild e1_min.py
3 3 3
```

`f`（不标注）和 `h`（显式 `list[int]`）都对，只有 `g`（裸 `list`）停在 unknown。
`len` 不需要元素类型，所以运行期**看不出**差异 —— 这正是它长期没被发现的原因。

**嵌套对照**（`/tmp/a1/ev/e6_nested.py`，证明第 1 层的坏点确实只在「整条注解是裸容器」）：

```python
def f(d: dict[str, list]) -> int:
    total = 0
    for x in d['k']:
        total = total + x.bit_length()
    return total

dd: dict[str, list[int]] = {'k': [1, 2, 3]}
print(f(dd))
```

```
$ /tmp/pyadamas-base types e6_nested.py
dd                       dict[str, list[int]]
f                        func(dict[str, list[int]]) -> int
$ /tmp/pyadamas-base run --rebuild e6_nested.py
5
```

内层 `list` 的洞被调用点填成了 `int`，而且**函数体真的按 int 重查了**（`x.bit_length()`
是 int 专有方法，unknown 元素调不出来）。这条既证明 `fill_holes_recursive` 链路本身健康，
也证明第 1 层的坏点精确落在 `annotation_spells_any` 对「裸容器名」的那一条判定上。

### 9.3 第 1 层是 **0.871 的回归**，不是 0.725 就有的老问题（bisect 证据）

仓库里遗留了几份旧构建，可以直接当「历史版本的实测」用（不需要重建、不碰 `src/`）：

| 二进制 | `deps --json` 实测版本 | `types e1_min.py` 的 `g` |
|---|---|---|
| `build/gfix/pyadamas` | **0.476** | `func(list[int]) -> int` ✅ |
| `build/asan2/pyadamas` | **0.558** | `func(list[int]) -> int` ✅ |
| `build/dev/pyadamas` | **0.924** | `func(list[unknown]) -> int` ❌ |
| `/tmp/pyadamas-base` | **0.950** | `func(list[unknown]) -> int` ❌ |

逐提交 `git show` 核对 `typecheck_sig.cpp` 里那行赋值：

| 提交 | 版本 | `p.ann_unknown` 的第二项 | 对裸 `list` 的结果 |
|---|---|---|---|
| `609c76f` | 0.869 | **没有**第二项（只有 `kind == Unknown` 判定） | false → 填洞生效 ✅ |
| `7295f36` | 0.870 | 有，但 `annotation_spells_any` **只认 `Any`/`object`/`unknown`** | false → 仍生效 ✅ |
| `83761bc3` | **0.871** | 有，且 `annotation_spells_any` 新增了「整条注解是裸容器名 → true」 | **true → 早退 ❌** |

`83761bc3`（`feat(contract)：stdlib 契约迁移完成（0 错误）+ 裸容器顶层规则与标注全局豁免…`，
2026-11-30 02:22）就是回归引入点。它的意图是**契约检查**：裸 `list` 等价于 `list[Any]`，
是**用户显式选择的动态**，不该被「隐式 unknown」的契约错误误杀。这个意图本身没问题，
问题是它复用了 `annotation_spells_any` 这**唯一**的判定入口，于是「契约层豁免」泄漏成了
「调用点不回填」。**两种语义共用一个 bool，是本 bug 的结构性原因。**

### 9.4 一个**被证伪的**中间结论：`PYADAMAS_TYPE_STATS` 不能当函数体判据

> 本节保留的是一次真实的排查弯路。记录它的原因：这个坑非常容易再踩一次，
> 而且我（A1）和 lead 都先后踩过一次，差点据此给「第 2 层缺口」立项。

#### 9.4.1 错误结论是什么

三份**自包含**的复现物（b 与 a 逐字相同，只差形参标注）：

```python
# /tmp/l2a.py —— 裸 list + list 累积
def f(xs: list) -> int:
    ks: list = []
    for x in xs:
        ks.append(x)
    return len(ks)
data: list[int] = [1, 2, 3]
print(f(data))

# /tmp/l2b.py —— 显式 list[int]，函数体与 l2a 逐字相同
def f(xs: list[int]) -> int:
    ks: list = []
    for x in xs:
        ks.append(x)
    return len(ks)
data: list[int] = [1, 2, 3]
print(f(data))

# /tmp/l2c.py —— 裸 list + 整数累加
def f(xs: list) -> int:
    total = 0
    for x in xs:
        total = total + x
    return total
data: list[int] = [1, 2, 3]
print(f(data))
```

A2 修完第 1 层（签名从 `list[unknown]` 变成 `list[int]`）后，用
`PYADAMAS_TYPE_STATS=1` 看统计：

```bash
PYADAMAS_TYPE_STATS=1 ./build/lead/pyadamas check /tmp/l2a.py   # 裸 list + list 累积
PYADAMAS_TYPE_STATS=1 ./build/lead/pyadamas check /tmp/l2c.py   # 裸 list + 整数累加
```

结果与基线**逐字相同**：

```
$ PYADAMAS_TYPE_STATS=1 /tmp/pyadamas-base check /tmp/l2a.py
[type-stats] cat=container_elem count=1 examples=f.ks
[type-stats] cat=local_unknown count=1 examples=f.x
[type-stats] round-boundary
ok: /tmp/l2a.py (3 statements, 1 functions, 15 expressions)

$ PYADAMAS_TYPE_STATS=1 /tmp/pyadamas-base check /tmp/l2b.py    # 显式 list[int]，体逐字相同
[type-stats] round-boundary
ok: /tmp/l2b.py (3 statements, 1 functions, 15 expressions)

$ PYADAMAS_TYPE_STATS=1 /tmp/pyadamas-base check /tmp/l2c.py
[type-stats] cat=local_unknown count=2 examples=f.x,f.total
[type-stats] round-boundary
ok: /tmp/l2c.py (3 statements, 1 functions, 14 expressions)
```

于是当时的推论是：**「签名收敛了但 stats 没变 ⇒ 函数体还是按 unknown 查的 ⇒ 有独立的第 2 层缺口」**。
这个推论是**错的**。

#### 9.4.2 证伪：stats 报 unknown，运行期却是 int 特化的

决定性反例（`/tmp/a1/ev/e6_nested.py`，**嵌套**裸容器，签名今天就能收敛）：

```python
def f(d: dict[str, list]) -> int:
    total = 0
    for x in d['k']:
        total = total + x.bit_length()   # int 专有方法：unknown 元素调不出来
    return total

dd: dict[str, list[int]] = {'k': [1, 2, 3]}
print(f(dd))
```

```
$ PYADAMAS_TYPE_STATS=1 /tmp/pyadamas-base check e6_nested.py
[type-stats] cat=local_unknown count=2 examples=f.x,f.total        ← 报 unknown
[type-stats] cat=call_site_unknown_recv count=1 examples=bit_length:4
[type-stats] cat=call_callee count=1 examples=bit_length
[type-stats] cat=callname_unknown_recv_bit_length count=1 examples=
[type-stats] cat=call_return_unknown_recv count=1 examples=bit_length
[type-stats] round-boundary
ok: e6_nested.py (3 statements, 1 functions, 28 expressions)

$ /tmp/pyadamas-base types e6_nested.py
dd                       dict[str, list[int]]
f                        func(dict[str, list[int]]) -> int

$ /tmp/pyadamas-base run --rebuild e6_nested.py
5                                          ← 函数体确实是 int 特化的
```

如果 `x` 真是 unknown，`x.bit_length()` 会抛
`TypeError: dynamic method call: receiver is not an instance`（我在同一台机器上
用 `def f(xs: list): return xs[0].bit_length()` 复现过这条消息）。**跑出 `5` 就说明
函数体是按 `int` 生成代码的** —— stats 的 unknown 记录来自**首轮**，不是最终态。

#### 9.4.3 交叉验证：同样的 stats，三种不同结果

`/tmp/a1/ev/proof.py`（下面这个，自包含）在两个历史二进制和当前基线上，
stats **逐字相同**，行为**完全不同**：

```python
def f(xs: list) -> int:
    ks: list = []
    for x in xs:
        ks.append(x.bit_length())   # int 专有方法：unknown 元素调不出来
    return len(ks)

data: list[int] = [1, 2, 3]
print(f(data))
```


| 二进制 | `types` | stats | `run` |
|---|---|---|---|
| `build/gfix`（0.476） | `func(list[int]) -> int` | `local_unknown f.x` + `container_elem f.ks` | ✅ `3` |
| `build/asan2`（0.558） | `func(list[int]) -> int` | 逐字相同 | ✅ `3` |
| `/tmp/pyadamas-base`（0.950） | `func(list[unknown]) -> int` | 逐字相同 | ❌ `dynamic method call: receiver is not an instance` |

**同一份 stats 对应「对」和「错」两种运行结果**，它就不能用来判断函数体。

再看计数本身也自相矛盾：如果重查轮也按 unknown 统计，`e6_nested` 的
`local_unknown` 应该是 **4**（首轮 `f.x`/`f.total` + 重查轮的同一对）；实测是 **2**。
0.558 的 `l2a` 同理是 `count=1`（若重查轮仍 unknown 应为 2）。
即：**`type_stat` 只在首轮把变量记成 unknown；重查轮里变量已经是具体类型，不再产生记录。**
（`src/typecheck/typecheck.cpp:494-499` 只做 `+= 1`，本身没有轮次概念；轮次分隔靠
`src/typecheck/infer.cpp:47` 的 `round-boundary` 标记。）

**结论：`PYADAMAS_TYPE_STATS` 是「首轮快照」，不是「最终态」。**
用它判定「函数体有没有收敛」会系统性地**高估** unknown 残留。
这也是 §8 那个「模块内填洞不生效」的结论为什么必须重读的原因之一（见 §9.8）。

#### 9.4.4 正确的函数体判据

要证明函数体真的按元素类型特化了，只有两条路，都不看 stats：

1. **运行期专有操作**：对 `list[int]` 的元素调 int 专有方法（`x.bit_length()`），
   或对含 0 的列表做 `sorted()` —— unknown 元素会抛，特化后不会；
2. **反汇编/IR**：看生成代码里是否走了内联整数比较路径（本仓库 `tools/opt_stats.sh`
   与 `asm` 子命令可用，但门槛高，本轮没做）。

§9.10 的验收判据已按这个口径重写。

### 9.5 第 1 层修好之后，「期望行为」是什么（0.476/0.558 的历史实证）

既然第 2 层不存在，第 1 层修好后就应当**完整恢复**。历史二进制给了期望值
（0.476/0.558 都早于 0.871 回归，`annotation_spells_any` 那时不含裸容器规则）：

| 判据文件 | 内容 | 0.476/0.558（第 1 层 OK） | 0.950（第 1 层坏） | CPython |
|---|---|---|---|---|
| `e2_zero.py` | `def f(xs: list) -> list: return sorted(xs)`，`f([0,1,2])` | `[0, 1, 2]` ✅ | `TypeError` ❌ | `[0, 1, 2]` |
| `proof.py` | `for x in xs: ks.append(x.bit_length())` | `3` ✅ | `TypeError` ❌ | `3` |
| `proof2.py` | 循环内 `x.bit_length()` + 整数累加 | `5` ✅ | `TypeError` ❌ | `5` |
| `e1_min.py` 的 `g` | `def g(xs: list) -> int: return len(xs)` | `func(list[int])` ✅ | `func(list[unknown])` ❌ | — |
| `s8.py`（§8 复现） | 裸 list + `ks.append(x)` | `func(list[int])`，run `3` ✅ | `func(list[unknown])` | `3` |

复现命令（0.476/0.558 的二进制是仓库里的遗留构建，`deps --json` 可验版本）：

```bash
./build/gfix/pyadamas types /tmp/a1/ev/e2_zero.py      # 0.476，期望 func(list[int]) -> list[int]
./build/gfix/pyadamas run --rebuild /tmp/a1/ev/e2_zero.py   # 期望 [0, 1, 2]
./build/asan2/pyadamas types /tmp/a1/ev/proof.py      # 0.558，期望 func(list[int]) -> int
./build/asan2/pyadamas run --rebuild /tmp/a1/ev/proof.py    # 期望 3
```

**所以 §6 的验收标准需要改**：原标准「最小复现的 `f.x`/`f.ks` 从 stats 中消失」
**从 0.476 起就没达成过，但那时行为是对的** —— 它不是有效判据（§9.4）。
应改为行为判据（见 §9.10）。
### 9.6 第 2 层：跨模块，洞在定义单元就冻结了（A3 的量）

`heapq.nlargest` 的形参是裸 `list`（`stdlib/heapq.py:109`：
`def nlargest(n: int, iterable: list, key: object = None) -> list:`）。heapq 是**分别编译**
单元，它的洞在 heapq 自己被编译时定死，入口给什么实参类型都改不到它：

```python
import heapq
b: list[int] = []
for i in range(6):
    b.append((i * 37) % 1000)
print(heapq.nlargest(3, b))
```

```
$ /tmp/pyadamas-base run --rebuild e7_heapq.py
Traceback (most recent call last):
  File "/tmp/a1/ev/e7_heapq.py", line 5, in __pa_main
  File "<repo>/stdlib/heapq.py", line 113, in nlargest
pyadamas: uncaught TypeError: '<' not supported between instances of 'int' and 'object'

$ python3 e7_heapq.py
[185, 148, 111]
```

**这条与 0.871 回归无关**：用 0.476 的 `build/gfix/pyadamas` 跑同一个文件**照样抛**
（`func(list[int])` 是入口侧的事，改不到 heapq 的函数体）。它是第 2 层（跨模块）独立存在的证明。

### 9.7 为什么「用户可见」：unknown 元素比较 × 「0 与 None 同表示」

第 1 层的后果平时看不出来（`len` 之类不需要元素类型）。一旦函数体对元素做
**需要元素静态类型**的操作，就会撞上 `docs/compatibility.md:75` 声明的既有取舍：

> `None` 与 `0` | 同一个表示：`0 is None` 为真、`None == 0` 为真 | 完全不同 |
> 值表示不带类型标签，是「没有 tag」的直接后果

排序的 unknown 族分类（`runtime/rt_list.c:1208-1220`）第一行就是：

```c
// runtime/rt_list.c:1208-1209
static int pa_unknown_sort_family(int64_t v) {
    if (v == 0) return PA_UK_OTHER;  /* None：与数值/str 都不可比 */
```

于是 `list[unknown]` 里的 **`0` 被归进 OTHER 族**，与 NUM 族混杂 →
`uk_sort_family`（`runtime/rt_list.c:1274-1285`）抛 TypeError。

```python
# /tmp/a1/ev/e2_zero.py：裸 list 形参 + 元素含 0
def f(xs: list) -> list:
    return sorted(xs)
print(f([0, 1, 2]))
```

```
$ /tmp/pyadamas-base run --rebuild e2_zero.py
Traceback (most recent call last):
  File "/tmp/a1/ev/e2_zero.py", line 2, in __pa_main
pyadamas: uncaught TypeError: '<' not supported between instances of 'int' and 'object'
$ python3 e2_zero.py
[0, 1, 2]
```

对照组（同一份代码，元素不含 0）**今天是正确的**：

```
$ /tmp/pyadamas-base run --rebuild e3_nonzero.py    # f([1,2,3]) 与 f([5,1,8,3,8,2])
[1, 2, 3]
[1, 2, 3, 5, 8, 8]
$ python3 e3_nonzero.py
[1, 2, 3]
[1, 2, 3, 5, 8, 8]
```

**触发条件是「元素里有 0」，不是值域大小。** 我用 15 组元素逐一验过：
`[5,1,8,3,8,2]`/`[127,1,8,3]`/`[128,…]`/`[255,…]`/`[256,…]`/`[1000,…]`/`[100000,…]`/
`[-5,1,-8,3]`/`[1,2,3]` 全对；`[0,1,2]`/`[5,3,0]`/`[-2,-1,0]`/`[0,0]`/`[1,0]`/`[0,-1]` 全抛。
`[0]`（单元素，不触发比较）对。`[0,0]` 报的是 `'object' and 'object'`，其余报 `'int' and 'object'`。

三条独立佐证：

```
$ /tmp/pyadamas-base run --rebuild e4_isnone.py   # d: list[int] = [0,1,2]; x = d[0]
True                                          # CPython: False
$ /tmp/pyadamas-base run --rebuild e5_direct.py   # 直接 sorted(d)，不经 unknown
[0, 1, 2]                                     # CPython: [0, 1, 2]
```

即：**同一个 `list[int]`，直接 `sorted` 对，过一遍裸 list 形参就炸** ——
冰山上「洞没填」与冰山下的「0/None 同形」正好在这个交叉点上互相放大。
第 4 环（0/None 同表示）**不用修、也不该在本轮修**（它是 docs/roadmap.md「待决策」
记录的既有取舍，值表示不带 tag 是性能来源）。

### 9.8 为什么 0.719–0.725 的排查没找到它

**因为那时它还不存在。** §8 写于 0.725（2026-11-27），比 0.871（2026-11-30）**早三天**。
0.725 的代码里，`annotation_spells_any` 只认 `Any`/`object`/`unknown`，裸 `list` 的
`ann_unknown` 是 false，`call.cpp` 的填洞分支**能跑到**。0.476/0.558 的二进制实测
`func(list[int])` 就是直接证据。

所以 §8 那句「连模块内的调用点填洞都没有反映到函数体」**是一个被 stats 误导的结论**：
0.725 时代签名其实能收敛（0.476/0.558 实测 `func(list[int])`），函数体也是对的
（§9.5 的运行期证据）；stats 里那两行 `f.x`/`f.ks` 是**首轮快照**，不是最终态（§9.4）。
0.871 之后用同样的 stats 命令看，数字**一个字都没变** —— 这就是为什么所有人都以为
「问题一直都在、只是没找到」，而不是「有人把它改坏了」：
**stats 这条判据从头到尾都指向同一个错误答案，而它恰好对两种情况都成立。**

补充三个当时的口径陷阱：

1. **`PYADAMAS_TYPE_STATS` 是首轮快照**（§9.4 有完整证伪），既不是跨轮累加、也不是
   最终态。§8 当时用 `types` 佐证「每单元只跑一轮」，这个口径对，但它无法排除
   「首轮记录 → 重查后已特化」这一类 —— 而这正是全部真相。0.719–0.725 那几轮排查
   把 stats 当最终态来读，方向从一开始就偏了。
2. **`len` 看不见差异**。0.725 的最小复现只用了 `len(ks)` / `len(xs)`，这类操作不需要
   元素类型，所以「签名错」和「函数体错」都不影响输出。要看见，必须让函数体做
   **需要元素静态类型且会抛错**的操作（`x.bit_length()`、含 0 的 `sorted()`）。
   这也是 §9.7 那个运行期 `TypeError` 直到 0.950 才被注意到的原因。
3. **0.725 的排查没有、也不可能发现 0.871 的回归** —— 它发生在三天后。

### 9.9 两条候选修法与取舍

**候选 A（A2 正在做的方向）：在 `call.cpp:198` 早退之前加「洞优先填」分支。**

```cpp
// 插在 src/typecheck/call.cpp:198 的 if (p.ann_unknown && !p.inferred) return; 之前
if (!foreign && p.ty && p.ty->kind != TyKind::Unknown &&
    ty_contains_hole(p.ty, 0) && ty && ty->kind != TyKind::Unknown) {
    fill_holes_recursive(p.ty, ty, 0);
    fn->sig_dirty = true;
    sync();
    return;
}
```

- 优点：**改动面最小**（十几行），只动调用点回填，不碰契约判定，风险局限在类型推断放宽；
  `fill_holes_recursive` 已经是既有机制，语义一致（只填洞、不覆盖具体类型）。
- 缺点一：**曾经误判为「只修一半」**。A2 中间版本实测签名从 `list[unknown]` 变 `list[int]`
  而 stats 逐字不变，当时据此以为函数体没跟上；**这个判断已被 §9.4 证伪** ——
  stats 是首轮快照，函数体其实跟着签名一起好了（0.476/0.558 的行为就是证明）。
- 缺点二：**必须同时处理多态退化**。`src/typecheck/call.cpp:307-315` 的
  「inferred 不兼容 → `p.ty = t_unknown(); p.multi = true;`」在洞被填过之后会把
  **结构**一起丢掉。

  ⚠️ **时态说明**：以下回归出现在 **A2 的 2026-12-06 23:11 中间版本**（`build/lead`，
  当时的 diff 是「在 `call.cpp:198` 之前插入填洞分支 + `p.inferred = true`」）。
  lead 已确认不接受该版本合入，并要求 A2 改用「放弃 `p.inferred`、只置 `sig_dirty`」的
  改法（改法 3）；**最终合入版本的多态行为以 §9.9.1 的实测为准**（lead 合并时补）。
  这里保留记录的原因：它是「为什么这个修法不能只挪早退位置」的直接证据。

```python
# /tmp/reg_multi.py
def s(xs: list) -> list:
    return sorted(xs)
a: list[int] = [2, 1]
b: list[str] = ['b', 'a']
print(s(a)); print(s(b))
```

| | `types` | `run` |
|---|---|---|
| 基线 0.950 | `s  func(list[unknown]) -> list[unknown]` | ✅ `[1, 2]` / `['a', 'b']` |
| A2 中间版本（23:11） | `s  func(unknown) -> list[unknown]` | ❌ `error: sorted() cannot iterate over 'unknown'`（codegen） |

  更小的判据是不含 `sorted` 的 `len` 版（`/tmp/reg_multi2.py`：同一个裸 list 函数收
  `list[int]` 与 `list[str]` 各一次）：基线 `func(list[unknown]) -> int` 且输出 `2 2`；
  A2 中间版本变成 `func(unknown) -> int`（本次侥幸仍输出 `2 2`，因为 `len` 不需要元素
  类型，但签名已退化成裸 unknown，任何需要元素类型的体操作都会炸）。

  根因：基线**从没填过洞**、又被 `ann_unknown` 早退，所以 `p.ty` 一直保持 `list[hole]`
  这个**结构**；A2 填入 `list[int]` 并置 `p.inferred = true` 后，第二次异构调用落入
  `call.cpp:307-315` 的 `p.ty = t_unknown()`，把结构与元素类型一起丢掉 ——
  「结构保留的退化」变成了「结构丢失的退化」。修法方向：多态退化时退回 `list[hole]`
  保结构，或干脆不置 `p.inferred`（改法 3，只置 `sig_dirty`）。**这是必须一起修的**，
  否则库里任何「同一个裸 `list` 函数既收 `list[int]` 又收 `list[str]`」的代码都会坏。
  已拆成独立任务 **task-6（多态退化保结构）**，它是第 1 层修复能否合入的前提。

#### 9.9.1 本轮 A2 的结论：判负并回退（`src/` 零改动）

A2 试了「在早退前填洞」这条路线，最终**判负回退**：`src/` 恢复零改动，
`build/lead/pyadamas` 的 sha256 与基线 `/tmp/pyadamas-base` 相同
（`cc868bdcf9c38f08a5a28abc82eb7a306533d272d1c11a103fd5f86d96681e7a`，A1 实测）。

判负的直接原因是 §9.9 记录的**多态退化**：单纯在 `call.cpp:198` 前填洞会破坏
「同一个裸 `list` 函数被 `list[int]` 和 `list[str]` 各调用一次」这种正常代码。
这条不是「顺手修的边角」，而是**健全性前提** —— 修法必须保证多态调用点的行为
与基线逐字一致，否则不能合入。

后续已拆成独立任务（**task-6：多态退化保结构**）：在填洞之前/之后都要让
`call.cpp:307-315` 的退化路径退回 `list[hole]` **结构**，而不是退成裸 `t_unknown()`。
task-6 完成后，第 1 层的修复（候选 A 或 B）才能安全落地。

验收命令（task-6 与第 1 层修复合并后的期望）：

```bash
# 单态：签名收敛（第 1 层修复生效）
./build/lead/pyadamas types /tmp/a1/ev/e1_min.py
#   期望 g  func(list[int]) -> int

# 多态：与基线逐字一致（不回归）
./build/lead/pyadamas types /tmp/reg_multi.py
#   期望 s  func(list[unknown]) -> list[unknown]
./build/lead/pyadamas run --rebuild /tmp/reg_multi.py
#   期望 [1, 2] / ['a', 'b']
```

**候选 B：把「契约豁免」和「调用点回填」拆成两个独立的标记。**

```cpp
// contract.cpp: 给契约检查单独一个入口
bool annotation_is_explicit_any(const Expr* e);      // 只认 Any/object/unknown
bool annotation_is_bare_container(const Expr* e);     // 单独判定裸容器
// typecheck_sig.cpp:184-186 改回候选 B 前的语义
p.ann_unknown = (arg.annotation && p.ty && p.ty->kind == TyKind::Unknown &&
                 !is_union_ty(p.ty)) || annotation_is_explicit_any(arg.annotation.get());
// contract.cpp:check_params 里改成
if (p.ann_unknown || annotation_is_bare_container(...)) continue;
```

- 优点：**从结构上消除语义混用**（一个 bool 承载两种含义是本 bug 的根因），
  第 1 层完全根治；不依赖调用点是否被调用（`def f(xs: list)` 从不被调用时也正确），
  也不会引出候选 A 的多态退化副作用。
- 缺点：动的是**契约模块的对外判定面**（`contract.h` 的导出函数签名），影响
  `check_params` / `check_sig` / 迁移工具等所有调用点；需要同步检查
  `PYADAMAS_STRICT_CONTRACT=1` 下的 stdlib 契约（0.871 那次是「stdlib 契约迁移完成 0 错误」
  才引入这条规则的，改了要重跑全量契约口径）。改动面比 A 大，但**方向更正确**。
- 与 A 的关系：**A 和 B 不互斥**。B 修第 1 层的「语义混用」，A 的填洞分支仍然需要
  （它是 0.458 就写好的正常路径）。理想做法是 B 让 `ann_unknown` 恢复原语义、
  A 保持不动 —— 这样早退根本不会触发，`call.cpp:259` 走原路径。

**我的取舍建议**：优先 B（根治，且避免 A 的多态退化副作用），A 的代码保持现状不动即可。
如果本轮必须最小改动，那就 A + 修多态退化；但**不建议**只做 A 不做退化修复。

### 9.10 验收判据（**不写进 `tests/run/`**，原因见下）

`tests/run_tests.sh` **没有 xfail/skip 机制**（我查过全文，唯一的 skip 是脚本硬编码的
OpenBLAS 缺失分支），所以任何「按期望写、当前必红」的文件一旦放进 `tests/run/` 就会让
全量套件变红。因此本轮把失败判据写在文档里，只把**当前已正确且修复后也不会变**的语义
写成用例 `tests/run/bare_list_annotation_hole.py`（文件头写明了缺口位置与后续该追加什么）。

**用例刻意不测多态裸 list 调用点**（留痕，避免以后有人问「为什么这个用例不测多态」）：
锚点里的每个裸 list 函数都只有**一个**调用点、一种实参元素类型。原因是多态落回
`call.cpp:307-315` 的退化路径，而那条路径在第 1 层修复过程中会变动（§9.9 的 23:11
中间版本实测：`func(list[unknown])` → `func(unknown)` → codegen 报错）。把多态写进
回归锚点，等于把「修不修都要绿」的文件绑到一条正在动的健全性缺陷上。该缺陷本身是
**既有缺陷、非本任务引入**，独立记录在 [module-hole-abi.md](module-hole-abi.md) §3.5。
`tests/gate/quick.list` 里已有 `*annotation*.py` 这个 glob，本文件自动进 quick 子集，
不需要手动加条目（实测 `PYADAMAS_TEST_LIST=tests/gate/quick.list` 下列为 `ran ok`）。

**同模块（第 1 层，A2 验收）—— 五条行为判据：**

```python
# 1) 签名判据（types 子命令）：现在 func(list[unknown])，修复后必须 func(list[int])
def a(xs: list) -> list:
    return sorted(xs)

# 2) 运行期判据（元素含 0 撞上「0 与 None 同表示」，§9.7）
#    现在: TypeError: '<' not supported between instances of 'int' and 'object'
#    修复后必须: [0, 1, 2]
print(a([0, 1, 2]))

# 3) 运行期判据（int 专有方法：unknown 元素调不出来）
def b(xs: list) -> int:
    return xs[0].bit_length()
#    现在: TypeError: dynamic method call: receiver is not an instance；修复后必须: 1
print(b([1, 2, 3]))

# 4) 函数体确实按元素类型重查（§9.4：这条**不能**用 PYADAMAS_TYPE_STATS 判）
def c(xs: list) -> int:
    ks: list = []
    for x in xs:
        ks.append(x.bit_length())
    return len(ks)
#    现在: TypeError；修复后必须: 3
print(c([1, 2, 3]))

# 5) 不回归的对照（len 不需元素类型，修前修后都必须对）
def d(xs: list) -> int:
    return len(xs)
print(d([0, 1, 2]))          # 必须: 3
```

> ⚠️ **不要用 `PYADAMAS_TYPE_STATS` 判第 4 条**：它是首轮快照，在 0.476/0.558
> （行为已正确）上同样报 `f.x`/`f.ks` unknown。§9.4 有完整证伪。
> 期望值也可以直接用 0.476/0.558 的遗留二进制现场验证（§9.5 的表）。

**跨模块（第 2 层，A3 / `docs/module-hole-abi.md` 验收）：**

```python
import heapq
b: list[int] = []
for i in range(6):
    b.append((i * 37) % 1000)
print(heapq.nlargest(3, b))  # 现在: TypeError；修复后必须: [185, 148, 111]
```

> heapq 这条属于**跨模块**收敛的验收门槛，见 task-4 与 [module-hole-abi.md](module-hole-abi.md)。
> 注意它**不能**当第 1 层回归的证据：0.476 的二进制也照样抛（§9.6）。

### 9.11 相关位置速查

| 位置 | 作用 |
|---|---|
| `src/typecheck/typecheck_sig.cpp:181` | `p.ty = parse_annotation(...)`，裸容器得到 `list[fresh_hole]` |
| `src/typecheck/typecheck_sig.cpp:184-186` | `p.ann_unknown` 赋值，含 `annotation_spells_any` 泄漏项 |
| `src/typecheck/typecheck_sig.cpp:207-209` | kwonly 形参的同一条规则（同样受影响） |
| `src/typecheck/contract.cpp:76-80` | `bare_container_name()`：8 个裸容器名 |
| `src/typecheck/contract.cpp:113-119` | `annotation_spells_any()`：裸容器 → true（0.871 引入） |
| `src/typecheck/call.cpp:198` | `if (p.ann_unknown && !p.inferred) return;` —— 罪魁早退 |
| `src/typecheck/call.cpp:259-265` | 本该执行的 `fill_holes_recursive` 填洞分支 |
| `src/typecheck/call.cpp:307-315` | 多态退化：`p.ty = t_unknown(); p.multi = true;`（候选 A 必须改这里） |
| `src/typecheck/func.cpp:235/237` | 形参进函数作用域：`Symbol{p.ty ...}`（重查时形参的落点） |
| `src/typecheck/func.cpp:309-320` | 体后回填：用 `cur_->vars[p.name]` 填 `p.ty` 的洞 |
| `src/typecheck/join.h:46-55` | `fill_hole()`：`*hole = *with;` 整块覆盖 |
| `src/typecheck/join.h:62-68` | `ty_contains_hole()`：靠指针区分洞与 `t_unknown()` 单例 |
| `src/typecheck/annotation.cpp:109` 等 | 裸容器注解 → `fresh_hole()`（见 :109/:111/:112/:114 与 :213/:217/:222） |
| `src/typecheck/typecheck.cpp:60-80` | worklist 重查：`funcdef_impl(*fd, owner)` |
| `src/typecheck/typecheck.cpp:494-499` | `type_stat()`：计数累加，无轮次概念（首轮快照，见 §9.4） |
| `runtime/rt_list.c:1208-1220` | `pa_unknown_sort_family()`：`v == 0` → OTHER 族 |
| `runtime/rt_list.c:1274-1285` | `uk_sort_family()`：族混杂抛 TypeError |
| `docs/compatibility.md:75` | `None` 与 `0` 同表示（既有取舍，本轮不修） |
| `tests/run/bare_list_annotation_hole.py` | 本节对应的**永远绿**回归锚点 |

---

## 9.12 多态退化的结构保持修复（**由 A6 追加于 2026-12-07**）

> 本节由 A6（agent `a6-degrade`）追加。A1 已 complete，正文未改动，只在文件末尾追加。

### 9.12.1 修的是什么：未标注形参的多态退化丢容器结构

`call.cpp:307` 的多态退化分支（形参先被一个调用点回填出具体类型，又被不相容的
实参类型调用）原来直接写 `p.ty = t_unknown()`，把**整个**形参类型清成裸 unknown。
对**未标注**形参 `def f(xs)`，第一次调用 `f(list[int])` 把它回填成 `list[int]`
（`p.inferred = true`），第二次 `f(list[str])` 触发退化 → `unknown`。
降级层于是认不出它是容器：

```
def f(xs) -> list:
    return sorted(xs)
a: list[int] = [2, 1]
b: list[str] = ['b', 'a']
print(f(a)); print(f(b))
```

| | types | run |
|---|---|---|
| 基线 0.950 | `f  func(unknown) -> list[unknown]` | ❌ `error: sorted() cannot iterate over 'unknown'` |
| 修复后 | `f  func(list[unknown]) -> list[unknown]` | ✅ `[1, 2]` / `['a', 'b']` |

注意这条路径与 §9.1 的第 1 层（`ann_unknown` 早退）**不是同一个 bug**：
`xs: list`（裸容器标注）走 `call.cpp:198` 早退，根本到不了退化分支（这也解释了
为什么 `/tmp/reg_multi2.py` 在基线上本来就是 `func(list[unknown])`，不是 `func(unknown)`）。
本节修的是**完全未标注**这条更常见的路径，而且是用户可见的**编译失败**。

### 9.12.2 为什么不能只做「保结构」，必须有 guard

直觉上，退化只要放弃冲突的**元素**、保留容器外壳就够了。**这个直觉错误，且能直接崩程序。**

`unknown` 与 `list[unknown]` 在本仓库的降级层是两种**不同的机器表示**：

- `unknown` = 8 字节动态槽，什么值都能接（降级层走动态/装箱通道）；
- `list[unknown]` = **确实是列表**的断言，降级层按容器 ABI 生成代码。

它们不能靠「看起来更精确」互换。没有 guard 时实测：

```
# tests/run/vt_isolate_runtime_guard.py 的最小形态
def spawn_it(y) -> None:
    print(y)
values = [1, 2, 3]
spawn_it(values)   # y 被回填成 list[int]
spawn_it(7)        # int 不兼容 → 保结构退化 → list[unknown]
```

⇒ 被调方声称形参是列表，把整数 `7` 当列表指针解引用 → **Segmentation fault**。
基线（裸 `unknown`）不崩，正是因为 unknown 走动态通道。

所以判据必须是：**只有两个调用点同意同一个容器外壳时，才允许保结构退化**；
外壳不一致（`list[int]` vs `int`）时退回裸 unknown。实现为
`join.h` 的 `same_degradable_shell(a, b)`。

同一条判据还覆盖了三类**结构**冲突，它们同样不能靠「外壳 + 元素 unknown」表达：

| 冲突 | 处理 | 理由 |
|---|---|---|
| 定长元组长度不同 / 变长标志不同 | 退裸 unknown | 解包形状未知 |
| `buffer` 的 `celem`（Float/Float32/Int32）不同 | 退裸 unknown | 元素宽度是 ABI 事实；丢了会让 4 字节 buffer 按 8 字节读（越界）|
| 元素冲突沾 `float`（`list[int]` vs `list[float]`）| 退裸 unknown | 与既有 `mixed_float()` 同口径；见下 |

`buffer` 这一条还有一个实现细节：`mk_buffer()` 只设 `kind`/`sub`，**不设 `celem`**。
保结构重建时必须显式复制 `shell->celem = t->celem`，否则宽度检查失效。

float 那一条来自实测：`list[int]` 与 `list[float]` 冲突若保结构成 `list[unknown]`，
编译能过，但 `list[unknown]` 的元素读回在本仓库有**既有缺陷**（浮点按整数位模式打印，
例如 `1.5` 打印成 `4609434218613702656`）。基线在这里是 codegen **硬报错**，
保结构会把它变成「编译通过 + 静默错值」—— 严格来说更糟，所以一律退回裸 unknown，
保持与基线一致的行为。

### 9.12.3 `p.multi` 短路也必须补同一判据（否则 206 段错误）

第一次退化会把 `p.multi = true`，之后**每次**调用都在 `call.cpp:211` 的
`if (p.multi) return;` 处无条件放行。保结构后如果 `p.ty` 停在容器外壳，
后续的标量调用就被静默放行 —— 同样是容器 ABI 接标量。

实测回归：`tests/run/206_list_store_kind.py`。其中

```
def ident(x):
    return x
```

先被 `ident(a)`（list）调用、再被 `ident(3)`（标量）调用，两次都通过 `p.multi` 短路，
签名停在 `func(list[unknown]) -> list[unknown]`，运行**段错误**（基线 `ran ok`）。
修法：`p.multi` 分支里同样判 `same_degradable_shell(p.ty, ty)`，不匹配就把签名退回
裸 unknown 并 `sig_dirty` 触发重查。

### 9.12.4 实现位置

| 位置 | 内容 |
|---|---|
| `src/typecheck/join.h` | `same_degradable_shell(const TypePtr&, const TypePtr&)`：外壳 + 结构 + float 判据 |
| `src/typecheck/join.h` | `degrade_to_element_unknown(const TypePtr&)`：按现有外壳重建「元素 unknown」新节点（不原地改）|
| `src/typecheck/call.cpp:211` | `p.multi` 短路补外壳判据 |
| `src/typecheck/call.cpp:323` | 多态退化：外壳一致 → `degrade_to_element_unknown`，否则 `t_unknown()` |

`degrade_to_element_unknown` 处理 List / Set / Deque / Buffer / Range / Chan /
AsyncQueue / Dict / Tuple（保留长度与 `variadic`）/ Optional；其余（Class / Struct /
Func / 标量）退裸 unknown。

### 9.12.5 验收判据

**核心（修好）：**

`tests/run/unannotated_poly_container.py`（已进 `tests/gate/quick.list`）：
`sort_any` 的签名是 `func(list[unknown]) -> list[unknown]`，输出 `[1, 2]` / `['a', 'b']` /
`[1, 2, 3]` / `['a', 'b', 'c']` / `6` / `9` / `list` / `scalar`。
基线上该用例的 `sort_any` 直接 `error: sorted() cannot iterate over 'unknown'`。

**必须保持基线（不许退步）：**

| 用例 | 期望 | 守住的是什么 |
|---|---|---|
| `tests/run/vt_isolate_runtime_guard.py` | 通过 | 容器后接标量不得崩（guard 必要性）|
| `tests/run/206_list_store_kind.py` | 通过 | `p.multi` 短路不得放行标量 |
| `tests/run/bare_list_annotation_hole.py` | 通过 | 第 1 层的既有语义不变 |
| `/tmp/reg_multi.py` | `func(list[unknown])` + `[1, 2]` / `['a', 'b']` | 裸标注路径不变 |
| `/tmp/reg_multi2.py` | `func(list[unknown])` + `2 2` | 同上 |
| `/tmp/fix_single.py` | `func(list[unknown])` + `3` | 本修复不填洞（第 1 层是另一件事）|

### 9.12.6 闸门（0.950 基线对照，2026-12-07）

| 闸门 | 修复后 | 基线 | 判定 |
|---|---|---|---|
| quick suite | 201 ran ok / 0 失败 | 200 / 0 | ✅（+1 是新锚点）|
| quick difftest | 139 / 0 | 138 / 0 | ✅（+1 同上）|
| 全量套件 | **642 通过 / 7 既有失败** | 641 / 7 | ✅ 失败清单逐字一致（361/363/364/487/488/503/521）|
| 全量 difftest | 585 / 1（521 既有 BUILDFAIL）| 585 / 1 | ✅ |
| 前端基线 | 626/626、505/626、507/626、173/626 | 同 | ✅ 逐项相同 |
| check_size / win64 / avx512 / mn_skeleton | 全 PASS | 同 | ✅ |

### 9.12.7 一个**被排除**的方案与一个待立项的既有缺陷

- **被排除**：无条件保结构退化（不判外壳）。会让「容器后接标量」段错误，见 §9.12.2。
- **被排除**：保结构 + 只判外壳、不判 float/celem/元组长度。会让 `list[int]`+`list[float]`
  从硬报错变成静默错值，见 §9.12.2。
- **既有缺陷（不在本修复范围，建议另立项）**：`list[unknown]` 的元素读回把浮点按整数
  位模式处理。与多态无关，最小复现（基线同样错）：
  ```
  def show(xs: list) -> None:
      for x in xs:
          print(x)
  xs: list[float] = [1.5, 2.5]
  show(xs)      # 基线/修复后都是 4609434218613702656、4612811918334230528；CPython 是 1.5、2.5
  ```
  另一个同族既有缺陷：`unknown` 形参先接容器再接标量（`h({'a': 1})` 后 `h(7)` 且函数体用
  `len(x)`）在**基线上同样段错误**，与本修复无关。

## 10. 裸容器形参的洞填充：0.951 之后可以安全接管了（2026-12-07）

> 本节记录 §9 判负的修法在 0.951 之后**重新可用**。
> 判负原因不是修法本身错，而是它依赖的多态退化当时会丢容器结构（§9.9）。
> 0.951 的 `same_degradable_shell` 补上了这个前提，于是同一条修法变得安全。

### 10.1 改动

`src/typecheck/call.cpp`：在 `if (p.ann_unknown && !p.inferred) return;` **之前**插入
「含洞容器优先填洞」，且只在**洞确实被填满**时接管（置 `p.inferred = true` 后 return）：

```cpp
if (!foreign && p.ty && p.ty->kind != TyKind::Unknown &&
    ty_contains_hole(p.ty, 0) && ty && ty->kind != TyKind::Unknown) {
    fill_holes_recursive(p.ty, ty, 0);
    if (!ty_contains_hole(p.ty, 0)) {   // 洞真被填满才接管
        p.inferred = true;
        fn->sig_dirty = true;
        sync();
        return;
    }
}
```

实参本身仍是洞（`list[unknown]`）或容器种类对不上时什么都不做，保持原有语义。

### 10.2 为什么这次安全（与 §9.9 的判负版本的区别）

| 场景 | §9.9 判负版本 | 0.951 + 本修复 |
|---|---|---|
| 单类型 `def f(xs: list)` + `f(list[int])` | `func(list[int])` ✅ | `func(list[int])` ✅ |
| 多类型 `f(list[int])` + `f(list[str])` | `func(unknown)` + **codegen 报错** | `func(list[unknown])` ✅ 保结构 |
| 多类型 `f(list[int])` + `f(int)` | 静默错值 / 段错误 | 退裸 `unknown` ✅ |
| `206_list_store_kind.py` | **段错误** | `ran ok` ✅ |

### 10.3 收益（实测）

**新增用例 `tests/run/bare_list_hole_filled.py`**（已进 quick 闸门）：

```python
def ordered(xs: list) -> list:      # 裸 list 标注
    return sorted(xs)

zeros: list[int] = [0, 3, 1, 2]
print(ordered(zeros))
```

| | 0.951 | 修复后 | CPython |
|---|---|---|---|
| 输出 | ❌ `TypeError: '<' not supported between instances of 'int' and 'object'` | ✅ `[0, 1, 2, 3]` | `[0, 1, 2, 3]` |

### 10.4 套件的两个长期既有失败被治好

全量套件从 **642 通过 / 7 失败** 变成 **644 通过 / 5 失败**：

| 用例 | 0.951 | 修复后 |
|---|---|---|
| `487_append_list_rc.py` | OUTPUT DIFF | **ran ok** |
| `488_cmp_bool_vec.py` | OUTPUT DIFF | **ran ok** |

剩余 5 个既有失败不变：361/363/364（tarfile 组）、503（async_cancel）、521（stdlib_c BUILDFAIL）。
它们的成因与本修复无关（分别是 tarfile 的 stdlib 缺口、async 取消、`sorted(key=cmp_to_key)`）。

### 10.5 闸门（2026-12-07，② 落地时；③④⑨ 之后见 §10.9）

> 下表是 ② 单独落地时的快照。③④⑨ 全部落地后的**终值**是：全量 **659 通过 / 0 失败**、
> difftest **596 / 0**、quick **212-0 / 150-0**、全量 ASan 659 / 0 报告 —— 见 §10.9 与本页末尾。

| 闸门 | 结果 |
|---|---|
| `checkall --quick --jobs 8` | **全 PASS**（suite 201-0、difftest 139-0）|
| 全量套件 | **644 通过 / 5 失败**（487/488 被治好）|
| 全量 difftest | **586 / 1**（521 既有 BUILDFAIL，与 0.951 相同）|
| 前端基线 | **626/626、505/626、507/626、173/626**（与 0.951 逐项相同）|
| ASan 单例 | 无报告 |

### 10.6 仍然没修

- **跨模块**（heapq 的 `nlargest`/`nsmallest`/`merge`）：本修复带 `!foreign` 守卫，
  导入签名走不到。洞在 `.pya` 线上仍是 `u8(0)`，见 `docs/module-hole-abi.md` 的方案 (a)。
- **`merge` 的 vararg 位置**：`call.cpp` 的 vararg 分支只做 `assignable`，从不填洞
  （§9 的既有记录，本修复未触碰）。

### 10.7 `*args` 位置的裸容器洞也已填上（2026-12-07 补）

§10.6 记的「`merge` 的 vararg 位置从不填洞」已经修了。

**改动**（`src/typecheck/call.cpp` 的 vararg 分支）：原来只做
`if (fn->varargs && !assignable(...)) err(...)`，现改为先按实参填洞，
再走 `assignable`；不兼容时按与普通形参相同的判据退化：

```cpp
} else if (fn->varargs) {
    if (!foreign && fn->vararg_ty && ty_contains_hole(fn->vararg_ty, 0) &&
        a.ty && a.ty->kind != TyKind::Unknown) {
        fill_holes_recursive(fn->vararg_ty, a.ty, 0);
        if (!ty_contains_hole(fn->vararg_ty, 0)) fn->sig_dirty = true;
    }
    if (!assignable(fn->vararg_ty, a.ty)) {
        // 与普通形参同口径：外壳一致保结构，否则退裸 unknown
        if (!is_unknown(fn->vararg_ty) && same_degradable_shell(fn->vararg_ty, a.ty))
            fn->vararg_ty = degrade_to_element_unknown(fn->vararg_ty);
        else if (!is_unknown(fn->vararg_ty))
            fn->vararg_ty = t_unknown();
        fn->sig_dirty = true;
    }
}
```

**收益**（`tests/run/vararg_hole_filled.py`，已进 quick 闸门）：

| 形状 | 0.951 | 修复后 | CPython |
|---|---|---|---|
| `def sum_all(*xs: list)` + `sum_all(a, b)`（都是 `list[int]`） | `*list[unknown]` | **`*list[int]`** | 同 |
| `def count_all(*xs: list)` + `list[int]` 与 `list[str]` 混调 | `*list[unknown]` | `*list[unknown]`（保结构）| 同 |
| `def count_any(*xs)` + `count_any(1, 2, 3)` | `*unknown` | `*unknown` | 同 |

**顺带放宽**：`def f(*xs: list)` + `f(1, 2)` 原来报
`error: '*xs' of 'f' expects 'list[unknown]', got 'int'`，现在能编译并运行
（CPython 也是 `2`）。这是同一条退化路径的自然结果：外壳不一致 → 退裸 `unknown`。

**闸门**：quick 全 PASS（suite 202-0、difftest 140-0）；全量套件 **645 通过 / 5 失败**
（与 §10.5 相同，零回归）；difftest 587/1（521 既有 BUILDFAIL）；前端基线四项不变。

**仍然没修**：跨模块（`heapq.merge` 走导入签名，带 `!foreign` 守卫走不到）——

### 10.8 unknown 域排序里的整数 0：kind 3 宽松 / kind 6 严格（2026-12-07）

§10 的洞填充让 `list[int]` 在**单模块内**能定型成具体元素类型。但跨模块（`heapq`）和
被多类型调用退化后的形参仍然是 `list[unknown]`，它们走 `uk_sort_family` 的族判定，
于是撞上「0 与 None 同表示」：

`runtime/rt_list.c:1209` 原来写 `if (v == 0) return PA_UK_OTHER;`（当成 None）。
于是 `[0, 3, 1, 2]` 里 0 属 OTHER、其余属 NUM → 族混杂 → 抛
`TypeError: '<' not supported between instances of 'int' and 'object'`。
**CPython 是能排的**（`[0, 1, 2, 3]`）。

#### 为什么不能直接改（纯运行期两全不可能）

unknown 域里整数 `0` 与 `None` 是**同一个机器字**：`pa_unknown_is_heap(0)` 为假、
`elem_kind` 两者都是 0、`heap_bits` 也相同。运行期**没有任何线索**可以区分。
所以必须在**编译期**选口径 —— 而编译期确实有线索：

| 静态元素类型 | 语义 | 口径 |
|---|---|---|
| 推不出 / 跨模块（`list[unknown]`） | 实参多半全是整数 | **宽松**（kind 3）：0 记 NUM |
| `Optional[...]` / `None` | 存在真实的 None 可能 | **严格**（kind 6）：0 记 OTHER |

#### 改动

| 位置 | 内容 |
|---|---|
| `src/lower/impl_rc.h` 的 `sort_kind` | 元素类型是 `TyKind::Optional` / `TyKind::None` 时返回 **6** |
| `runtime/rt_list.c` | `pa_unknown_sort_family` / `uk_sort_family` 加 `zero_is_num` 参数；`pa_list_sort` / `pa_list_sorted_by` / `cmp_sort_by_idx` 认 kind 6 |

`sort_kind` 本来就是「按静态元素类型选排序域」的唯一分派点（已有 0/1/2/4/5），
加 6 是沿既有设计走。

#### 实测（2026-12-07，修复后）

| 用例 | 基线 0fb7c2d | 修复后 | CPython |
|---|---|---|---|
| `heapq.nlargest(3, [0..5])`（跨模块 kind 3） | TypeError ❌ | **`[5, 4, 3]`** ✅ | 同 |
| `def f(xs: list)` 退化后 `f([0,3,1,2])` | TypeError ❌ | **`[0, 1, 2, 3]`** ✅ | 同 |
| `x: list = [0,3,1,2]` 的 `sorted(x)` | TypeError ❌ | **`[0, 1, 2, 3]`** ✅ | 同 |
| `list[int]` 的 `sorted([0,3,1,2])` | `[0,1,2,3]` ✅ | 不变 ✅ | 同 |
| `list[Optional[int]]` 的 `sorted([1,None,2])` | TypeError ✅ | **TypeError** ✅ | 同 |
| `list[Optional[int]]` 的 `sorted([0,3,1,2])` | TypeError（既有误报） | TypeError（**保留**） | `[0,1,2,3]` |

> **基线口径修正 + 两处定性更正**（2026-12-07，用自包含构建复验；
> `/tmp/pyadamas-base` 的 `rt.o` 指向当前工作区，运行期结果不可信，见
> [testing.md](testing.md)「基线对拍」）：
>
> **① `heapq` / `list[Optional[int]]` 那两条定性成立** —— 自包含的 0.476(`build/gfix`)、
> 0.558(`build/asan2`)、0.924(`build/dev`) 三档全部同样报 TypeError，确实是既有误报。
>
> **② 但 `x: list` 与 `def f(xs: list)` 那两条是 0.924 的回归，不是既有** ——
> 0.476/0.558 都能正确输出 `[0, 1, 2, 3]`，只有 0.924 报 TypeError。
> 根因与 §10.1 的裸容器洞回归**是同一个**：
>
> | 二进制 | `types f` | `f([0,3,1,2])` |
> |---|---|---|
> | `build/gfix`（0.476） | `func(list[int]) -> list[int]` ✅ | **`[0, 1, 2, 3]`** ✅ |
> | `build/asan2`（0.558） | `func(list[int]) -> list[int]` ✅ | **`[0, 1, 2, 3]`** ✅ |
> | `build/dev`（0.924） | `func(list[unknown]) -> list[unknown]` ❌ | TypeError ❌ |
>
> 即：洞没填上 → 元素退化成 `unknown` → 排序走运行期族判定 → 撞上「0 与 None 同表示」→ 报错。
> 所以 §10.8 的 kind 3/6 双口径既修好了**真正未知**的跨模块场景（heapq），
> 也顺手恢复了**本来不该退化**的单模块裸标注场景（被 0.871 回归带坏的）。

#### 残余取舍（写清，不要当待办）

`list[Optional[int]]` 且**全是整数**含 0 时仍报 TypeError，CPython 能排。
这是**基线已有的误报，不是本修复引入**（0fb7c2d 实测同样抛错）。
选择保守（保留误报）而不是宽松（静默把 None 当 0），因为：
1. 误报可发现，静默错值不可发现（AGENTS.md 的正确性优先级）；
2. 修它需要假定「这里的 0 一定是整数」，而静态类型是 `Optional` 时这个假定**可能错**。

#### 附带的净改善：单类型调用点下 `[1, None]` 不再静默错值

`uk_sort_family` 原来把 0 一律记 OTHER，所以 `[1, None]`（没有 0、只有 None）的族掩码
是「全 NUM」—— None 的机器字 0 与 1 同族 → **None 被静默当成 0 排序**。

修复后，**洞被填成 `list[int | None]` 的调用点走 kind 6（严格）**，0/None 记 OTHER，
与 int 混杂 → TypeError（与 CPython 一致）：

| 用例 | 基线 0fb7c2d | 修复后 | CPython |
|---|---|---|---|
| `f([1, None])` **单次调用**（洞填成 `list[int | None]` → kind 6） | ❌ **`[0, 1]`**（静默错值） | ✅ `TypeError` | `TypeError` |
| 先 `f([1, 2])` **退化后**再 `f([1, None])`（`list[unknown]` → kind 3） | ❌ `[0, 1]` | ❌ `[0, 1]` | `TypeError` |

`types` 可验证两者区别：单次调用是 `func(list[int | None])`，退化后是 `func(list[unknown])`。

所以 kind 6 消除了一类既有的静默错值（提升而非回归）；但 kind 3 的「推不出类型时按 0 排」
这条残余代价仍在，只能等值表示带类型标签才能根治 —— 即 `docs/roadmap.md`「待决策」里的
**`None` 与 `0` 同一表示**那一项。届时 kind 3/6 这套双口径可以一起删掉。

#### 闸门

| 闸门 | 结果 |
|---|---|
| `checkall --quick --jobs 8` | **全 PASS**（suite 204-0、difftest 142-0）|
| 全量套件 | **647 通过 / 5 失败**（361/363/364/503/521，与修复前清单一致）|
| 全量 difftest | **589 / 1**（521 既有 BUILDFAIL）|
| 前端基线 | **626/626、505/626、507/626、173/626**（不变）|
| ASan | `unknown_zero_sort.py` ran ok，无报告 |

### 10.9 容器相等比较：一边元素类型未知时不能退回指针比较（2026-12-07）

这是本轮最后修的一个**既有缺陷**，它让全量套件的既有失败从 5 个降到 4 个。

#### 现象

```python
def g(log: list) -> None:
    log.append('fin')

def h() -> None:
    x: list = []
    g(x)
    print(x == ['fin'])     # False ❌   CPython: True
```

打印 `print(x)` 显示 `['fin']`、`len(x)` 也是 1，**只有 `==` 错**。
`tests/run/503_async_cancel.py` 的 `timeout_demo` 正是这个形状（`log == ['fin']`），
它因此长期是套件的既有失败之一。

#### 根因：链不同就退回指针比较

`src/lower/expr_ops_eq.cpp:117-128` 的 `lower_container_eq`：

```cpp
std::string lc, rc;
append_elem_chain(lt, lc);      // list[unknown] -> "x"
append_elem_chain(rt, rc);      // list[str]     -> "s"
if (lc != rc) return kNoReg;    // <-- 退回指针比较
return call_runtime(RtFn::ListEq, t_bool(), {l, r, const_str(lc)});
```

`x` 的静态类型是 `list[unknown]`（裸 `list` 变量经裸 `list` 形参后没有反向收敛），
字面量是 `list[str]`，链 `"x"` != `"s"` → `kNoReg` → 降级成指针比较 → 恒 False。

#### 修复：合并成 `'x'`，不用具体那一侧

```cpp
if (lc != rc) {
    auto all_unknown = [](const std::string& c) {
        return !c.empty() && c.find_first_not_of('x') == std::string::npos;
    };
    const bool lu = all_unknown(lc), ru = all_unknown(rc);
    if (lu && ru) return kNoReg;            // 两边都 unknown：保持原行为
    if (lu || ru) { lc = "x"; rc = "x"; }   // 信息缺失不是冲突：走运行期探针
    else return kNoReg;                     // 真冲突（list[int] vs list[float]）
}
```

`'x'` 链在 runtime 走 `unknown_kind_value_eq`（`runtime/rt_list.c:1810`），
它**先判 `pa_unknown_is_heap`** 再按内容比，所以不会把非指针当指针解引用。

#### ⚠️ 一个被否掉的中间方案（教训）

最初的写法是「用**具体那一侧**的链替换」（`lc = rc`）。它让 503 变绿，但**会段错误**：

```python
def g(log: list) -> None:
    log.append(1)          # 装的是 int

def h() -> None:
    x: list = []
    g(x)
    print(x == ['fin'])    # 段错误：chain_elem_eq('s', 1, ...) 把 1 当 PyAdamasStr* 解引用
```

**规则**：把未知链替换成具体链 = 断言「未知元素一定是那个类型」，而这是未经验证的假设。
只能**降级到更保守的链（'x'）**，不能**升级到更具体的链**。

#### 验收（`tests/run/container_eq_unknown_elem.py`，已进 quick 闸门）

| 用例 | 基线 | 修复后 | CPython |
|---|---|---|---|
| `list[unknown]`(str) `== ['fin']` | False ❌ | **True** | True |
| `list[unknown]`(str) `== ['other']` | False | False | False |
| `list[unknown]`(int) `== ['fin']` | False | False（**不崩**） | False |
| `[1,'s'] == [1,'s']`（两边 unknown） | True | True | True |
| typed `list[str] == ['fin']` | True | True | True |

#### 闸门

| 闸门 | 结果 |
|---|---|
| `checkall --quick --jobs 8` | **全 PASS**（suite 205-0、difftest 143-0）|
| 全量套件 | **649 通过 / 4 失败**（361/363/364/521）—— **503 被治好** |
| 全量 difftest | **590 / 1**（521 既有 BUILDFAIL）|
| 前端基线 | **626/626、505/626、507/626、173/626**（不变）|
| ASan | 段错误锚点与 503 均无报告 |

#### 10.9.1 后续：嵌套容器按内容比 + 递归有界（2026-12-07 补）

§10.9 修好的是「一边元素类型未知」的**链选择**；还有一层：链降级成全 `'x'` 之后，
运行期 `unknown_kind_value_eq`（`runtime/rt_list.c:1703`）怎么比这个未知元素。
它原来只覆盖 str/big/类实例，**容器直接落到同一性比较**，于是
`(1,(2,3)) == (1,(2,3))` 返回 False。

补上容器递归后（`PYADAMAS_RC_LIST` 分支按 `len` + 逐元素递归），又暴露出**递归无界**：
自引用容器会让 `unknown_kind_value_eq → chain_list_eq → unknown_kind_value_eq`
无限递归 —— ASan 实测 `stack-overflow`，普通构建是段错误。

**最终实现**：在 `unknown_kind_value_eq` 里**直接内联**递归（不走 `chain_*`，
因为那些函数的 `level` 只按**链长**推进，单字符 `'x'` 链的 `level` 不增长，挡不住环），
并加 `depth > 32` 守卫（与 `runtime/rt_any.c:732` 的 `any_unknown_eq` 同口径）。

| 用例 | 0.476/0.558/0.924（自包含） | 修复后 | CPython |
|---|---|---|---|
| `(1,(2,3)) == (1,(2,3))` | False（三档一致） | **True** | True |
| `outer == [['a']]`（`outer = [['a']]`） | False（三档一致） | **True** | True |
| `a.append(b); b.append(a); a == b`（自引用） | False（指针比较，不崩） | **False（不崩）** | RecursionError |
| `(1,2) == (1,2,3)` | False | False | False |
| `[1,2] == (1,2)` | False | False | False |

> **定性：这两条是「新增能力」，不是「回归的恢复」**（2026-12-07 用自包含构建复核）。
> 0.476(`build/gfix`) / 0.558(`build/asan2`) / 0.924(`build/dev`) 三档**全是 False**，
> 与 §10.9.2 的 dict/list 那两条（0.476/0.558 是 True、0.924 才坏）不同 ——
> 那两条是 0.871↔0.924 回归，这两条是 `unknown_kind_value_eq` 从来不做容器递归。
> 别把两类混为一谈。

⚠️ **自引用那条与 CPython 有意不同**：CPython 抛 `RecursionError`，PyAdamas 没有解释器
递归计数，按「宁可保守判不等，不可崩」处理。已记入 `docs/compatibility.md`。

回归锚点（均进 quick 闸门）：`container_eq_cycle.py`、`container_eq_nested_unknown.py`、
`container_eq_tuple_arity.py`。

#### 仍然没修（既有，与本修复无关）

- **`dict` / `set` 的两条已修**（见下节 §10.9.2）：
  `x == {'k':'v'}` 的静默 False、以及 dict/set 混合键的段错误；
- **裸容器类型全局收敛**：同一模块里只要有别的函数用了 `list`，嵌套 tuple 的静态类型
  就会被收敛掉，`nested-tuple` 从 True 退回 False。**基线 0.950 同样**，是类型系统的
  独立问题，不混进上述用例（见各用例文件头的说明）；
- 两边都是 unknown 的异构比较仍按指针（`docs/compatibility.md` 已声明的取舍）。

另外两条**真跨类型**的偏差（都非本轮引入，暂不修）：
- `{1: 2} == {1.0: 2}` 返回 False（CPython True）—— 跨 key_kind 的数值键不做
  int/float 提升。**基线 0.950 同样**。
- unknown 元素里 `list == tuple` 误判为 True —— `a: list = []; a.append([1])` 后
  `a == [(1,)]` 返回 True（CPython False）。根因是 **tuple 头的 RC kind 也是
  `PYADAMAS_RC_LIST`**，而 `PA_TAG_TUPLE` 只存在于 `pa_any_type` 的编译期 tag
  参数里、不在值表示中 —— 运行时从裸指针确实无法区分。要修得让容器携带种类
  （改 `elem_kind` 语义或新 RC kind，blast radius 30+ 处），收益与风险不成比例。
  **基线 0.950 同样**。

#### 10.9.2 dict / set 的链选择与混合键崩溃（2026-12-07 补）

§10.9 只改了 `list` / `tuple` 分支，`dict` / `set` 还有两条独立缺陷，本轮一并修了。

**缺陷 1（静默错值）**：`lower_container_eq` 的 Dict 分支仍是旧写法：

```cpp
if (lc != rc) return kNoReg;   // 退回指针比较
```

于是裸 `dict` 变量（`dict[unknown]`）与具体字面量比较恒为 False：
`def g(d: dict): d['k']='v'` + `x: dict = {}` + `g(x)` + `x == {'k':'v'}` → **False**
（CPython True）。**这是 0.871↔0.924 之间的回归，不是一直如此** —— 用自包含基线实测：
0.476（`build/gfix`）True、0.558（`build/asan2`）True、**0.924（`build/dev`）False**、
0.951 修复后 True。同一形状的 `x == ['fin']`（裸 list）也一样：0.476/0.558 True、
0.924 False、修复后 True。修法与 list 分支完全一致：一边全 `'x'` 时
两边都降级成 `'x'`（**只降级、不升级**），其余冲突仍 `kNoReg`。

**缺陷 2（段错误）**：`chain_dict_eq` / `chain_set_eq` 查表时用 **b 的 `key_kind`**
解释 a 的键：

```c
dict_lookup(b, ae.key, dict_hash_key_inline(b, ae.key))
```

b 是 str 表（`key_kind == 1`）而 a 的键是裸 int 时，`dict_hash_key_inline` 走
`k == 1` 分支读 `s->chash`，即把整数 1 当 `PyAdamasStr*` 解引用 → **段错误**。
复现：

```python
a: dict = {}
a[1] = 2
b: dict = {}
b['k'] = 1
print(a == b)        # CPython False；PyAdamas 段错误（基线 0.950/0.924 同样）
```

修法：`key_kind` 不兼容时**不走哈希查表**，改成 raw(3) 模式的 O(n²) 线性比对 ——
`dict_key_eq(3, k1, k2)` 先做堆指针探测再按内容比，任何组合都不会越界解引用。
这是**有意的 O(n²) 降级**，只发生在「两边 key_kind 不同」的罕见场景；同种类仍走哈希快路。

判据用 `b->key_kind != 3 && a->key_kind != b->key_kind`：`b` 是 raw(3) 表时
`dict_hash_key_inline` 自带运行期探针，安全。

| 用例 | 基线 0.950 | 修复后 | CPython |
|---|---|---|---|
| `x == {'k':'v'}`（裸 dict 经形参） | False ❌ | **True** | True |
| dict 混合键 `{1:2}` vs `{'k':1}` | **段错误** | False | False |
| set 混合键 `set()`+`add(1)` vs `{'a'}` | **段错误** | False | False |
| `{1:2} == {True:2}` | True | True | True |
| `{1, 'a'} == {1, 'a'}`（混合字面量） | True | True | True |
| `{1:2} == {1.0:2}` | False | False（**未变**，跨 kind 数值键不做提升） | True |

回归锚点：`tests/run/container_eq_dict_set.py`（已进 quick 闸门）。
见 `docs/module-hole-abi.md` 的方案 (a)。
见 `docs/module-hole-abi.md` 的方案 (a)。

---

## 10.10 本轮（0.951）最终状态

unknown 收敛这条线从「裸容器标注被 `ann_unknown` 早退吞掉」（0.871 的回归）开始，
到本节为止的完整链条：

| 步骤 | 内容 | 章节 |
|---|---|---|
| ① | 多态退化保结构（后续洞填充的安全前提） | §9.12 |
| ② | 裸容器形参洞填充（治好 487/488 两个长期既有失败） | §10 |
| ③ | `*args` 位置的洞填充 | §10.7 |
| ④ | unknown 排序的 0/None 双口径（kind 3/6，修好 heapq） | §10.8 |
| ⑤ | 容器相等：链选择 + 未知域递归 + 递归有界（治好 503） | §10.9 |
| ⑥ | dict/set 的链选择与混合键崩溃 | §10.9.2 |
| ⑦ | unknown 域 `len()` 段错误（P0） | CHANGELOG 0.951 ⑤ |

**终值**（2026-12-07 实测）：

| 闸门 | 结果 |
|---|---|
| quick | 全 PASS（suite **212-0**、difftest **150-0**）|
| 全量套件 | **659 通过 / 0 失败** |
| 全量 difftest | **596 / 0** |
| 全量 ASan | **659 / 0 条报告** |
| ctest | **12 / 12** |
| 前端基线 | 626/626、**504/626**、**506/626**、173/626（default/old 各比 0.951 少 1，见下）|

> 前端基线 default/old 从 505/507 降到 **504/506** 是**有意的语义收紧**：0.951 起
> 未标注变量不允许在 int 与 float 之间换表示（会静默错值）。新增失败仅
> `ctypes/util.py` 一个文件 —— 它先 `minorVersion = x / 10.0`（float）再
> `minorVersion = 0`（int），是 CPython 自己的绕写法。

从 0.951 起点（649/4）到终值（659/0），修掉的既有失败：`487`、`488`、`503`、
tarfile 组（`361`/`363`/`364`）、`521`，加上一个会导致段错误的 `len()` 缺陷。
