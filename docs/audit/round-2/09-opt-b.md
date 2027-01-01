# 09 opt-b（优化器 B）第二轮

- 审计日期：2027-01-01
- 基线：`HEAD = 8aecaa18670257e1b824b94a898c555a30c52b24`；对比起点 `5d4bc06f`
- 仓库：`D:\code\py\PyAdamas`
- 范围：`src/opt/` 下 `dict.py / escape.py / escape_local.py / fwd.py / ilv.py / inline.py / lptr.py / pipe.py / rc.py / registry.py / unroll.py`
- 方式：只读静态复查 + 一个不 import 编译器的 CPython 文本/类型实验脚本；未构建、未运行生成二进制、未改源码或测试。

## 覆盖范围

### 工作树与提交范围

- 本轮开始时 `git status` 中**没有 `src/opt/` 的未提交修改**；未提交改动集中在文档、`runtime/` 两个 C 文件、`src/backend/parse.py`、`src/lower/intbytes.py`、stdlib 与少量测试。
- `5d4bc06f..HEAD` 内，指定 11 个文件中实际发生改动的只有：
  - `src/opt/fwd.py`：+2 行（死存储活性计入 `rw_slot`），提交 `e70c6ce8`。
  - `src/opt/lptr.py`：1 行修改（堆类型门增加 `|`、`None` 子串排除），提交 `e70c6ce8`。
  - `src/opt/unroll.py`：+11/-1（拒绝 latch 中 IV store 之后的 IV load），提交 `f0fccb23`。
- 为闭环结论而额外阅读的相邻文件（**不属于指定 11 文件的正式审计对象**）：`src/opt/vbounds.py`（+4/-2，unchecked 写拒绝）、`src/opt/cse.py`、`src/opt/licm.py`、`src/opt/gpromote.py`（+54 行；`8aecaa18` 的循环 return/全局地址逃逸修复）、`src/opt/bce.py`、`src/ir/model.py`、`src/ir/ownership.py`、`src/lower/ownership.py`、`src/lower/borrow.py`、`src/lower/bindings.py`、`src/backend/function_body.py`、`src/backend/o2.py`、`src/backend/aarch64.py`、`runtime/rt_api_memory.h`、`runtime/rt_api_layout.h`、`runtime/rt_api_unwind.h`、`runtime/rt_api_platform.h`、`runtime/selfhost/dict_mod.py`、`src/shared/runtime_abi.py`。
- `src/opt/gpromote.py` 不在本轮指定文件清单；其改动只做了变更面和 fail-closed 逻辑确认，详细责任归相邻优化器分区。

### 运行的脚本

- `docs/audit/round-2/scripts/09-opt-b/verify_lptr_gate.py`
  - 用途：从磁盘读取 `bce.py`/`lptr.py`，用标准库 `ast` 解析 `BCE_NONHEAP_NAMES`，复现当前堆类型/联合/`None` 子串门的真值表；枚举 `src/**` 中 `index.get.unchecked` 的生成点；用宿主 CPython 验证 `tuple[int, int, None]`、`list[None]` 是合法类型表达式。
  - 结果摘要：
    - `list[int]` 放行；`list[int] | None`、`None | list[int]`、`list[int | None]`、`str | None` 均被新门拒绝。
    - `tuple[int, int, None]` 因包含字面量子串 `None` 被保守跳过；`dict[str, list[int]]` 不包含 `None`/顶层 `|`，仍放行。
    - 文本扫描到的 `index.get.unchecked` 生成点为 `src/lower/for_cls.py:187`、`src/opt/bce.py:537`、`src/opt/vbounds.py:260`（`ilv.py` 是对已有指令做 `op =` 改写，不是 `ir_make` 新建，脚本未计入这一类）。
  - 脚本不导入 `src`，不生成 IR，因此只证明文本门与类型表达式合法性，**不能证明真实前端类型串或 IR 形状**。

## 第一轮发现复核

第一轮正式计数：**P0=0、P1=0、P2=1**（低置信 lptr）；另有 L1–L5 五条跨模块待验证线索。

| 编号 | 第一轮级别 | 标题 | 第二轮状态 | 现行证据（file:line） | 验证方式 | 备注 |
|---|---|---|---|---|---|---|
| P2 | 低置信 P2 | lptr 在循环 preheader 无条件读 `base+16`，缺非空/支配证明；`Optional[list]` 可能产生 unchecked 下标 | **部分修复** | `src/opt/lptr.py:157`、`120-139`、`203-229`、`235`、`309-327`；生产者门 `src/opt/bce.py:37-46,537`、`src/opt/vbounds.py:155-157,260`、`src/opt/ilv.py:606,637,860-864`；运行时布局 `runtime/rt_api_layout.h:34-50,142-145,249-252` | 静态阅读 + 文本/类型脚本；未运行生成代码 | 已显式排除当前已知的联合/Optional 容器主路径；但 preheader 推测读本身仍在，且非规范 `Optional[...]` 拼写、运行时类型不健全等残余条件未被彻底证明为不可达。详见下文 P2 复核。 |
| L1 | 线索（疑似 RC/野读） | inline 对未替换参数槽先 `load; rc_dec` 再写实参，依赖帧槽清零；多返回值移动需核对 | **无法确认**（静态证据已明显倾向“不成立/已被覆盖”，但缺 ASan/运行） | `src/opt/inline.py:341-448`、`585-644`、`845-855`；`src/lower/ownership.py:30-60`；`src/backend/function_body.py:158-191`；`src/backend/o2.py:3-7,39-75`；`src/backend/aarch64.py:229-244`；`runtime/rt_api_memory.h:176-182`；生成器排除 `inline.py:137,146-147,913-918` | 静态调用链/后端序言核查；未编译运行 | x64 非参数槽在 `-O0` 路径逐槽清零，参数随后由 ABI 写入；`-O2` 有“读前未初始化/地址逃逸/堆类型”清零过滤。`pa_rc_dec(NULL)` 显式安全。仍需最终确认：inline 克隆参数槽不会被错误加入 `f.params`、`-O2` 过滤对“入口 load 后才 store”的完整传播，以及 ASan 实测。 |
| L2 | 线索（异常语义） | inline 只拒绝被内联函数自身 EH，未检查调用方 EH；新增块可能不被异常表覆盖，longjmp 后 RC/finally 清理不明 | **无法确认**（静态倾向同帧 setjmp 可捕获，但清理顺序未闭环） | `src/opt/inline.py:103-119,133-139`、`899`；`runtime/rt_api_layout.h:305-308`；`runtime/rt_api_unwind.h:55-73`；`runtime/rt_api_platform.h:195-226`；`runtime/rt_api_memory.h:238-239` | 只读运行时/异常机制；未做 O0/O2 异常对拍 | 证据显示异常采用每帧 `jmp_buf`/TLS depth 的 setjmp-longjmp 模型，同帧内联块大概率仍在调用方捕获域；但 C 层 `longjmp` 不执行普通 cleanup，临时栈/槽级释放与 landing pad 的对应关系没有完整追完。需运行 `try/except/finally` + 内联 + 堆参数/返回值组合。 |
| L3 | 线索（静默错值） | unroll 未拒绝 latch 中“IV store 之后再 load IV”，后读可能被折叠成旧迭代值 | **已修复** | `src/opt/unroll.py:581-617`；增量匹配仍在 `618` 之后 | 静态阅读；本轮 `tests/run` 改动统计中未见对应专用回归文件 | 现行代码记录最后一个 IV store 位置，并扫描其到 latch 末尾的所有 `load.slot(iv)`，命中即放弃展开（fail-closed）。未找到新增测试；是否由既有语料锁定未逐用例确认。 |
| L4 | 线索（closure ABI） | `closure_flag==2`（cells）不被 inline，但可被 indirect→`call.direct` 改写；可能缺少 cell/闭包上下文 | **无法确认**（flag 位语义已确认；direct-call 隐藏上下文 ABI 未闭环） | `src/ir/model.py:125-131`；`src/opt/inline.py:133-139,867-871,899-909`；cells 访问 `src/lower/closure.py:545-560`；`src/lower/call_b.py:88-90` | 静态阅读；未构造/运行 cell-only 闭包 | 模型注释确认：`-1 unknown; 0 none; 1 env_slot>=0; 2 cells; 3 both`。因此 `inl_has_env` 仅认 1/3 与注释一致；inline 对所有 `>=1` 保守放弃，direct rewrite 只放行 2。是否有隐式 cell 指针/上下文参数取决于 `call.direct` lowering 与机器 ABI；本轮未完整追踪，不能判为缺陷。 |
| L5 | 线索（RC/死存储/dict 借用槽） | fwd 死存储未计 `rw_slot`；dict `tryget` 借用值槽的 RC 归属、C 版不增引用与返回释放需对齐 | **部分修复** | fwd 活性：`src/opt/fwd.py:829-835`；关联写效应 `src/opt/licm.py:306-311`、`src/opt/cse.py:581-585`；dict 契约：`src/opt/dict.py:3-6,320,519-530`、`src/ir/model.py:104`、`src/shared/runtime_abi.py:14-20`；自举运行时 `runtime/selfhost/dict_mod.py:1129-1146,1275-1282`；槽释放 `src/lower/ownership.py:30-60`、`src/lower/borrow.py:733-750` | 静态核对；C 版 `pa_dict_try_get` 定义与 ASan/UAF 未实测 | 优化器侧已把 `rw_slot` 当作活性/写槽，CSE/LICM 也补了失效；自举 `pa_dict_try_get` 确实只把 entry 值原始写入输出槽、不 `_own_inc`，ABI 标记为 `writeback`，lower 存在 borrowed 跳过释放机制。但本轮未在 `src/lower` 文本中检索到 `rw_slot`/`writeback` 的直接消费，隐式输出槽到 `ownership.borrowed` 的具体登记、C 运行时实现及异常路径清理仍未闭环。 |

**复核统计（按上表 6 条）**：已修复 1（L3）、部分修复 2（P2、L5）、仍存在 0、已变化 0、无法确认 3（L1、L2、L4）。

### P2/lptr 复核细节

现行类型门：

```python
# src/opt/lptr.py:155-158
if sidx >= 0 and sidx < ns:
    if bce_ty_heap(f.slot_tys[sidx]) == 1 and \
       f.slot_tys[sidx].find("|") < 0 and \
       f.slot_tys[sidx].find("None") < 0:
```

候选下标仍只接受 unchecked 且结果为标量 int/bool：

```python
# src/opt/lptr.py:203-225（摘要）
if ins.op == "index.get.unchecked" or ins.op == "index.set.unchecked":
    ...
    if base_ok and slot_written[s] == 0:
        if ins.op == "index.get.unchecked":
            if lptr_scalar_int(ins.typ):
                ok = True
        else:
            ... lptr_scalar_int(vty) ...
```

候选数量门槛为 `cand_cnt[s] >= 2 and cand_cnt[s] >= n_calls + 1`（`lptr.py:235`），并要求基址 vreg 单定义、槽在可达块中无写、无惰性非纯调用。preheader 仍通过唯一外部前驱选取（`lptr.py:120-139`），缓存 `field.get(base,16)` 仍在终止符前无条件发射（`lptr.py:309-327`）。

本轮对“联合容器主路径”的静态结论：

1. `bce_ty_list_or_tuple` 对任意子串 ` | ` 直接拒绝（`bce.py:37-46`），且 bce 的 unchecked 改写点是 `bce.py:537`。
2. `vbounds` 的下标候选同样要求 `bce_ty_list_or_tuple(bt)`（`vbounds.py:155-157`），其 prefetch 生成 `index.get.unchecked`（`vbounds.py:260`）。
3. ILV 的容器候选也要求 `bce_ty_list_or_tuple`（`ilv.py:606-607,637`），守卫克隆中的 unchecked 改写在 `ilv.py:860-864`。
4. list/tuple 的数据指针偏移在运行时头文件中同为 `16`：`PyAdamasList` 为 `len@0/cap@8/data@16/...`，tuple 复用 LIST header/tag 且 data 偏移相同（`runtime/rt_api_layout.h:34-50,142-145,249-252`）。第一轮“tuple 偏移可能不同”的疑问基本排除。

因此，第一轮给出的 `list[int] | None` 经 bce/vbounds/ILV 产出 unchecked 后被 lptr 解引用的**已知主链已被显式类型门阻断**。但以下残余不能仅凭当前静态阅读关闭：

- 新门使用朴素子串匹配：`find("None") < 0` 对规范类型 `T | None` 会被 `|` 条件先挡住；但如果存在未归一化的 `Optional[T]` 字符串（`Optional` 本身不含 `None` 子串），且该类型经某条不检查联合的路径进入 `slot_tys`，门不会识别它。`TYPING_ALIASES` 仍包含 `Optional`（`src/shared/type_rules.py:31-35`），但本轮未完整证明所有前端/IR 序列化路径都会把 `Optional[X]` 归一为 `X | None`。
- 若运行时基址因类型系统缺陷、`unknown` 动态值或未检查的原生调用而为空，lptr 的推测 `field.get` 仍可能在零迭代路径访问低地址；当前证据没有证明这种运行时不可达。
- 反向的过度排除（性能精度，不是错值）见“第二轮新发现/观察 N1”。

### L3 修复确认

`unroll.py:611-617` 在记录 IV store 位置后扫描同一 latch 的后续指令：

```python
# Latch must update IV as load.slot(IV) +/- non-zero foldable constant.
ii = iv_store_pos + 1
while ii < len(bi):
    if bi[ii].op == "load.slot" and unr_slot_index(bi[ii]) == iv:
        return -1
    ii += 1
```

这是 fail-closed 放弃展开，不会把 store 后的读取错误折叠为旧迭代常量。正常 Python `i += 1` 的增量 load 位于 store 之前，仍可通过 `unroll.py:618` 之后的增量操作数校验。

### L5 修复与未闭合部分

死存储分析现在把写回槽计为活性：

```python
# src/opt/fwd.py:829-835
if op in ("load.slot", "slot.addr"):
    s = fwd_mem_idx(insts[ii])
    if s >= 0 and s < nslots:
        live[s] = 1
if insts[ii].rw_slot >= 0 and insts[ii].rw_slot < nslots:
    live[insts[ii].rw_slot] = 1
```

这避免删除“调用前用于读改写/输出”的初始 store。跨分区的 LICM/CSE 也补了写效应：`licm.py:306-311` 把 `rw_slot` 加入 `slot_written`；`cse.py:581-585` 在重命名读取后调用 `cse_state_kill(st, ins.rw_slot)`。

dict 借用契约的静态证据：

- `dict.py:3-6` 明确 `pa_dict_try_get` 是 “borrowed value slot”，且文本 IR 省略该写回槽；菱形融合通过 then arm 中唯一 `load.slot` 恢复槽号（`dict.py:519-530`）。
- `src/ir/model.py:104`：`rw_slot` 是 “DictTryGet writeback slot; absent from text IR”。
- `src/shared/runtime_abi.py:17-20`：`writeback` 协议的最后一个 C 参数是隐式输出槽地址，arity 减一。
- 自举运行时 `pa_dict_try_get`/`pa_dict_try_get_str` 仅写入 entry 的原始值，未调用 `_own_inc`（`runtime/selfhost/dict_mod.py:1129-1146,1275-1282`）。
- lower 帧清理对 borrowed 槽跳过：`src/lower/ownership.py:30-40` 的 `slot_exit_action` 在 `state.borrowed` 时返回 `EXIT_SKIP`；普通堆槽退出时 dec 并把槽写 0（`43-60`）。只读槽消除 pass 会分析并 `ownership.refine()`（`src/lower/borrow.py:733-750`）。

未闭合点：

1. 本轮在 `src/lower` 下未检索到字面量 `rw_slot` 或 `writeback`，因此没有逐行看到“dict 隐式输出槽在生成调用前被 `ownership.borrow()`/等价登记”的那一行；可能由通用 runtime-call lowering 根据 ABI 协议完成，但本轮未闭环。
2. 实际 C 版 `pa_dict_try_get` 未通过直接文本检索定位（可能由自举/宏生成或位于其他命名文件）；上述不增引用的证据来自自举 Python 镜像。
3. 若 miss 分支、异常 longjmp 或 dict 重入导致输出槽在返回前被改写/回收，仍需 ASan 或最小运行用例验证。

## 第二轮新发现

**没有确认的 P0/P1/P2 新缺陷。** 本轮新改动总体是保守的 fail-closed 修复（unroll 后读 IV 拒绝、vbounds unchecked 写拒绝、gpromote 早返回/全局地址逃逸拒绝），未发现可直接证明的静默错值、越界、RC 泄漏或释放后使用。

### 观察 N1（低置信、优化精度/可维护性；暂不计为正确性缺陷）：`None` 子串门会过度排除含 `None` 元素类型的异构 tuple

- **位置**：`src/opt/lptr.py:157`
- **类别**：工具链 / 优化收益；类型字符串判定脆弱。
- **证据**：

  ```python
  if bce_ty_heap(f.slot_tys[sidx]) == 1 and \
     f.slot_tys[sidx].find("|") < 0 and \
     f.slot_tys[sidx].find("None") < 0:
  ```

  脚本枚举显示：

  ```text
  tuple[int, int, None]  heap=1  lptr_eligible=False
  list[None]             heap=1  lptr_eligible=False
  ```

  对 `tuple[int, int, None]` 的**常量下标** `t[0]`、`t[1]`，访问结果的标量 int 类型本身不含 `None`；若该槽同时满足 `lptr_scalar_int`、单定义、无写、候选数与调用数门槛，新门会因为容器整体类型串里存在嵌套 `None` 而不缓存数据指针。

- **当前为何不能升级为 P2**：
  - lptr 只处理 `index.get.unchecked`（`lptr.py:203`），而当前 bce/vbounds/ILV 的 unchecked 生成主要面向循环 IV/仿射下标；异构 tuple 的**动态下标**结果类型通常是元素联合，可能在 `lptr_scalar_int`（`lptr.py:214-225`）处已被排除。
  - 常量下标是否会被 bce 转成 `unchecked`、以及是否能在无调用/无写的循环中凑齐两个候选，本轮未通过真实 IR 或运行确认。
  - 即使触发，后果也只是少一次/少一类指针缓存优化，不是错误值、越界或 RC 问题；`list[None]` 更无实际 int 读取候选。
- **触发场景（待 IR 证实的假设形态）**：

  ```python
  def f(t):
      s = 0
      for _ in range(2):
          s += t[0] + t[1]
      return s
  ```

  其中 `t` 的推断类型为 `tuple[int, int, None]`，且循环形状满足 lptr 门槛。

- **修复建议（仅在确认可触发后）**：把“容器类型不含 `None`”改为只判断会影响数据指针/可空性的顶层联合或元素类型；例如复用 `type_rules` 的顶层 `|` 拆分与 tuple 元素解析，而不是对完整类型串做朴素 `find("None")`。若目标只是排除可空基址，应判断基址槽的顶层可空域，而不是禁止任意嵌套参数中的 `None`。
- **置信度**：低。缺前端对异构 tuple 常量/动态下标类型与 bce 改写形状的实测；本轮脚本只证明字符串匹配行为和类型表达式合法。

### 其他已复查的改动（非缺陷）

- `vbounds.py:58-63` 在循环体安全检查中同时拒绝 `index.set` 和 `index.set.unchecked`。注释说明显式 `ilv,bounds` 顺序下可能出现 unchecked 写。该改动是保守拒绝版本化/边界优化，可能损失优化机会，但不会把不安全写误判为安全。
- `gpromote.py` 本轮新增：
  - `gp_loop_escaping_terminator`（约 `230-247`）拒绝含 `return`/`gen.*` 等非普通跳转终止符的循环，因为这些出口不经过唯一 exit block 的写回；调用点约 `423-427`。
  - `gp_addr_taken_globals`（约 `305-322`）扫描全局地址获取，`gp_promote_function_ctx` 接收该集合并在全局地址逃逸时放弃提升（约 `482-486`）；每个模块计算一次并传入（约 `626-632`）。
  - 对应回归文件 `tests/run/global_loop_early_return.py` 存在（`git diff --stat` 显示新增 37 行）。这些都是 fail-closed 收窄，未发现新的越界写回或错误提升；该文件不在指定 11 个文件内，仅作变更面确认。
- 未提交工作树改动不涉及 `src/opt/`，因此不存在“工作树临时修改导致报告与 HEAD 不一致”的情况。

## 仍存疑 / 无法验证

1. **L1 帧初始化与 RC 移动的最终运行验证**：静态已找到 x64/AArch64 序言清零、退出写 0、`pa_rc_dec(NULL)` 判空和生成器排除；但 `-O2` 过滤的完整传播、inline 克隆槽是否可能进入 `f.params` 或机器参数 ABI、多返回值临时槽的异常/早退路径，仍需生成 IR 或禁止项之外的 ASan 单例（本轮按约束未构建）。
2. **L2 调用方 EH 与 longjmp 清理**：需要确认 `eh.landing.pad`/lowered EH cleanup 会释放内联克隆槽、临时栈和多返回值；当前证据支持“同帧 setjmp 可捕获异常”，但不能证明所有 RC 清理在 longjmp 后正确执行。建议最小用例：堆参数重赋值、多个 return 分支、`try/except/finally`、生成器/协程边界（虽然 inline 拒绝生成器，但后续 pass 顺序或 direct-call 改写需另行确认）。
3. **L4 cells-only direct call ABI**：需追踪 `closure_flag==2` 的 `call.direct` 实际 lowering 是否仍传 cell 容器/隐藏上下文，或 cells 已作为普通参数/帧槽访问；建议用嵌套函数、cell 写入、非 env 捕获形态做 O0/O2 对拍。
4. **L5 dict 写回槽所有权与 C 运行时**：需确认 lower 对隐式输出槽的 `borrowed` 登记、异常路径和 C 版 `pa_dict_try_get` 不增引用；建议构造 `dict[str, list[int]]` 命中后在同一表达式/调用链中触发重入、GC 或字典改写的 ASan/UAF 用例。
5. **lptr 的非规范 Optional 表示与真实 unchecked 生产者**：若要彻底关闭 P2，应在前端 IR 中检查 `Optional[...]` 是否恒归一为 `T | None`，并对 `tuple[int,int,None]` 等异构类型的常量/动态下标打印最终 IR；当前脚本只覆盖文本层。
6. **unroll 新拒绝分支的测试覆盖**：`f0fccb23` 的 `tests/run` 变更统计中未看到明显对应 unroll 用例；建议补“latch 中 store 后 load IV（若前端或未来 pass 可制造）”的 IR 级或语义回归测试，锁定 fail-closed 行为。

## 报告局限

- 本轮遵守只读约束，未运行 PyAdamas 构建、gate、测试语料、ASan 或生成二进制；所有“已修复/倾向安全”均为静态代码与宿主 CPython 文本实验结论，不等同于运行验证。
- `src/` 为自举拼接 shard，跨文件符号（`bce_*`、`runtime_entry`、`ir_*`、`SlotOwnership` 等）通过只读检索和局部阅读核对；未逐行复核 `ilv.py` 仿射数学、`escape*.py` 全部数据流及 C 运行时实现。
- 第一轮的 L1–L5 是待验证线索而非正式 P0/P1；其中仅 L3 有明确修复提交与代码证据，L5 为优化器侧和运行时契约的部分闭合，其余三条仍需运行时或 lower/ABI 闭环。
