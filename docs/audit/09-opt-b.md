# 09 opt-b（优化器内存/内联/逃逸/RC 审计 B 路）

- 审计日期：2026-12-30
- 仓库：`D:\code\py\PyAdamas`（工作树当前磁盘内容；未提交改动以现状为准）
- 范围：`src/opt/` 下 `dict.py / escape.py / escape_local.py / fwd.py / ilv.py / inline.py / lptr.py / pipe.py / rc.py / registry.py / unroll.py`
- 方式：**只读**静态阅读；未运行构建、测试或会写 `build/` 的命令。

## 覆盖范围

### 完整阅读（约 7.6k 行）

| 文件 | 行数 | 深度 |
|---|---:|---|
| `src/opt/inline.py` | 982 | 全读（参数替换、CFG 重建、返回融合、入口/返回 RC 插入、direct-call 改写） |
| `src/opt/unroll.py` | 1052 | 全读（trip count、IV/边界/退出/循环体约束、块克隆与重映射） |
| `src/opt/fwd.py` | 1085 | 全读（块内布尔转发、宽堆值转发、全局转发、槽拷贝传播、死存储删除、不可达块裁剪） |
| `src/opt/escape_local.py` | 699 | 全读（局部对象标量替换、clear 数据流、RC/槽指令配对） |
| `src/opt/escape.py` | 655 | 全读（list/tuple 元素标量化、对象线性形态、逃逸/别名判定） |
| `src/opt/rc.py` | 570 | 全读（RC 冗余对消除、immortal 消除） |
| `src/opt/dict.py` | 738 | 全读（tryget 融合、bump 融合、count 菱形融合） |
| `src/opt/lptr.py` | 422 | 全读（列表数据指针缓存、preheader/非惰性调用失效） |
| `src/opt/registry.py` | 176 | 全读（pass 顺序、依赖、启停条件、可选链） |
| `src/opt/pipe.py` | 117 | 全读（默认 O2 流水线与尾部固定 pass） |

### 抽样阅读

- `src/opt/ilv.py`（970 行）：读了文件头前提说明、`ilv_loop` 入口与形状/惰性调用门槛（约 417–570）、仿射下标守卫生成（约 700–849）；未逐行读其候选下标推导的全部细节。

### 为确认跨文件契约而只读查阅（非本分区主范围）

- `src/ir/model.py`：`IR_TERMINATORS`、`ir_set_branch`、`ir_func_vreg_count`、`ir_make`。
- `src/ir/ownership.py`：`ir_reference_kind`（`result=="borrow"`、`load.slot/field.get/index.get` 堆值判为 `REF_BORROWED`）、`local_read_only`、`ReferenceFlow`。
- `src/ir/analysis.py`、`src/ir/memoryssa.py`、`src/ir/calls.py`：`rw_slot` 作为写效应/输出槽的处理。
- `src/opt/bce.py`：`bce_ty_heap` 对 `T|None` 的递归、`bce_ty_list_or_tuple` 排除联合类型、唯一的 `index.get -> index.get.unchecked` 转换点。
- `runtime/selfhost/dict_mod.py`：`pa_dict_bump` 的 key/value 引用计数行为。
- `backend/emit.py`、`backend/o2_layout.py`、`lower/builder.py`、`lower/stmt2.py`、`lower/bindings.py`：空块/无终止符块的处理、borrowed 槽不释放。

### 未覆盖 / 局限

- 未实际执行任何 Python 反例或 ASan；下列“待验证”项的最终结论依赖前端 IR 生成形状、运行时帧初始化与 RC ABI，需运行时/测试确认。
- `ilv.py` 仅抽样；其整数溢出、仿射系数推导的完整数学证明未逐行复核。
- 未审计 `runtime/` 的 C 实现（仅读了自举 Python 版 `dict_mod.py`），C 版 `pa_dict_bump`/`pa_dict_try_get`/帧清零需另行确认。

## 发现

> 结论：**未发现可仅凭本分区代码与已核实的跨文件契约直接证实的 P0/P1 缺陷。** 下列 1 条为**低置信度 P2 健壮性/潜在空读**，当前主路径可能已被 bce 的类型联合排除所阻断；另在“备注/待验证线索”列出 5 条需要前端/运行时/测试闭环的高价值线索。

### [P2] lptr 把列表数据指针的 `field.get` 无条件插入循环 preheader，缺少“基址非空/已支配”证明

- **位置**：`src/opt/lptr.py:157`（堆类型门）、`src/opt/lptr.py:120-139`（唯一外部前驱/preheader 选取）、`src/opt/lptr.py:309-320`（缓存初始化，`field.get ... 16` 插在 preheader 终止符之前）。

  类型门对 `Optional[list]` 也放行：

  ```python
  # lptr.py:155-159
  sidx = bce_slot_index(ins)
  if sidx < 0 or sidx >= ns:
      continue
  if bce_ty_heap(f.slot_tys[sidx]) == 0:
      continue
  ```

  preheader 选取只要求“存在唯一一个跳/分支到循环头的外部块”，没有任何非空或支配性检查：

  ```python
  # lptr.py:120-139（摘要）
  n_out = 0
  ...
  if last.op in ("jump", "branch"):
      tg = ir_inst_bb_targets(last)
      if h in tg:
          pre = b; n_out += 1
  if pre < 0 or n_out != 1:
      return None
  ```

  缓存初始化被插到该块终止符之前，因此即使循环体一次都不执行（循环头的条件分支直接退出），这条原始字段读也会执行：

  ```python
  # lptr.py:309-320（摘要）
  # Initialize cache slots with field.get base+16 before the preheader terminator.
  ...
  base = ir_make("field.get", d, "int", [p], 16, 0)
  ...
  pre.insts.pop()              # 移除原 jump/branch
  pre.insts.append(base)       # 无条件先读 base+16
  pre.insts.append(orig_terminator)
  ```

  触发的 Python 形态（循环体内**不重新赋值** `x`，使 `slot_written[x]==0`；至少两个同基址下标访问；`x` 可为 `None`，且 `None` 判断位于 `while` 条件中）：

  ```python
  def f(x, i):
      s = 0
      while x is not None and i + 1 < len(x):
          s += x[i] + x[i + 1]
          i += 2
      return s
  ```

- **类别**：内存安全（潜在空指针/未映射读）/ 错误处理缺失（零次迭代路径的推测性访问）。
- **影响（条件性）**：
  - 若 `None` 是带标签的小立即数（本编译器为 tagged-word 设计，`src/ir/ownership.py:40` 把 `const.none` 归为 `REF_IMMORTAL`），对其做 `[tag+16]` 原始字段读可能访问低地址而崩溃；
  - 若 `None` 是可读的静态单例对象，`+16` 读到的是无关字段，且该缓存值在零次迭代时不会被使用，此时不产生错误结果，但仍是不应存在的推测性读。
- **关键反证（降低置信度的事实）**：当前优化器中把 `index.get` 改写为 `index.get.unchecked` 的唯一位置是 `bce.py:537`，而其前置类型判断 `bce_ty_list_or_tuple` 对任何含 ` | ` 的联合类型直接返回 `False`（`bce.py:37-46`）：

  ```python
  def bce_ty_list_or_tuple(t: str) -> bool:
      if ir_find_sub(t, " | ") >= 0:
          return False
  ```

  因此 `list[int] | None` 的槽通常不会由 bce 产生 `.unchecked`，而 lptr 只处理 `.unchecked`（`lptr.py:203`）。**若前端在“循环条件已判非空”的类型收窄后也不会直接发出 `.unchecked`，则上述触发链在当前流水线不可达，本条应关闭。** 反之，若存在前端路径（或未来新增的联合类型 bce 转换）在未证明 preheader 支配非空的情况下产出 `.unchecked`，lptr 的 preheader 插入会在零次迭代时引入新的非法读。
- **修复建议（防御性，且不依赖前端结论）**：把数据指针初始化从“循环 preheader”下移到“已被非空/边界条件支配的循环体入口块”（与缓存失效重载点同一支配区域）；或在初始化前增加对基址的空检查/复用已有类型守卫；至少在 `s` 为可空联合类型时要求存在支配 preheader 的非空证明。
- **置信度**：**低**。静态缺证明与插入位置已核实；但 (1) 前端是否会对 `Optional[list]` 的收窄下标直接发 `index.get.unchecked`、(2) `None` 的运行时表示（立即数标签还是可读单例）两项未在本分区确认，决定实际后果是崩溃、无害垃圾读还是不可达。

## 备注 / 待验证线索

以下均为**看到具体代码风险、但缺前端 lowering / 运行时 ABI / 测试闭环，不能在本报告中升级为“已证实缺陷”**的条目。每条给出位置、最小触发形态与需要补的验证。

### L1. inline 对“已写参数槽”的入口 `load; pa_rc_dec` 依赖帧槽零初始化；多返回值 `ret_slot` 的移动与后续 RC 释放需核对

- 位置：`src/opt/inline.py:622-644`（每个未被替换的参数槽：`load.slot` → 条件性 `pa_rc_dec` → `store.slot arg`）；多返回值临时槽在 `552-558` 追加，返回时 `store`，续接处 `load`（约 `845-855`）；`inl_release_at_returns` 在 `683-705`，其块终止符守卫 `689` 为 `b.insts[-1].op != "return"`（内联生成的返回块已被改成 `jump`，故该函数实际只处理**调用方仍以 `return` 结尾的其他块**，这一点需要确认是否符合设计）。
- 触发形态（被内联的小函数需要有堆参数的重赋值，或多个返回分支返回堆对象）：

  ```python
  def callee(x):
      x = [1, 2]          # 命中“已写参数 + 入口旧值释放”
      if x:
          return x        # 多返回值 / 堆返回
      return []
  def caller(a):
      return callee(a)
  ```

- 风险假设：若运行时不为新追加的栈槽清零，入口 `load` 到的是未定义值，`pa_rc_dec` 可能释放野指针；若返回值移动后槽未清零、而调用方帧清理或 `rc_redundant_pairs`（`rc.py:140`）未正确去重，可能 double-free 或泄漏。
- 已核实的缓解：`pa_rc_dec(0)` 通常为空操作（`runtime/rt_rc.c:377` 一带的快速路径判空）；`rc.py` 存在基于区间的冗余 `inc/dec` 消除；`inline` 对参数 `subst`（从未写）与 `need_zero`（条件写）做了区分。
- 待验证：(1) 自举/原生帧分配是否对所有槽（尤其 inline 后追加的 `slot_tys`）整体清零；(2) 前端是否在每次槽释放后写 `0`（`escape_local` 的 clear 模式明确有 `store 0`，但普通返回清理是否有）；(3) 对上述形态跑 `build/native/pyadamas build --asan` 后执行（AGENTS.md 第 3 节允许的生成代码 ASan 单例），并比较 O0/O2 输出。

### L2. inline 只排除“被内联函数自身”的异常处理，未排除“调用方”带 EH；多块内联改变 CFG 与异常表覆盖范围

- 位置：`src/opt/inline.py:103-119`（`inl_has_eh` 检查 `eh.begin/end/landing.pad`）、`134-135`（`inl_can_inline` 对 `ir_func_has_handlers(callee)` 与 EH 一并拒绝）、`899`（direct-call 改写同样要求 ABI 安全与无 env）；但 `inl_calls_in_function`/`opt_pass_inline` 未检查**调用方**是否有 handler，内联会把一个调用点拆成 head/`inline.N` 体块/continuation（约 `740-865`），且本文件没有任何 EH range/landing-pad 重写。
- 触发形态：

  ```python
  def callee():
      return int("not-a-number")   # 运行时抛 ValueError
  def caller():
      try:
          return callee()
      except ValueError:
          return "caught"
  ```

  `callee` 自身无 `try`，满足当前内联资格；`caller` 有 `try/except`。
- 待验证：该编译器的异常机制是 `setjmp/longjmp`+每帧 handler 链（则同帧内联后仍可被调用方捕获），还是基于指令/块的异常表（则新增的 `inline.N` 块或续接块可能不在 `eh.begin/eh.end` 覆盖内，导致漏捕获、错误 landing pad 或 traceback 行号错位）。建议用 `tests/run` 中“内联 + try/except/finally + 异常参数”组合做 O0/O2 对拍。

### L3. unroll 没有显式证明“IV 的所有 load 都位于唯一 IV store 之前”；当前前端形状下大概率不可达，但属隐含前提

- 位置：`src/opt/unroll.py:545-586`（只要求 `iv_store_count==1` 且位于 latch），`849-855` 与 `897-907` 对克隆体/原体中的**每个** IV `load.slot` 无条件替换为当前迭代常量；IV 的增量运算匹配在 `392-420`、`599` 起（要求增量 load 是 `bin.add` 的操作数），但不校验 latch 中是否存在“store 之后的 IV 读取”。
- 若存在“先 `store` 递增、随后再读同一 IV 槽”的 IR 形状（或未来前端/其它 pass 制造该形状），后读应得到下一迭代值，却会被折叠成旧值，造成静默错值。
- 反证/可达性：Python 层在同一轮内对循环变量的额外读取若发生在显式 `i += 1` 之后，会产生**第二个 IV store**（被 `iv_store_count != 1` 拒绝）；标准 for 循环的自增位于回边末尾，因此当前前端通常不产生该顺序。建议：在 `unr_analyze` 增加“latch 内 IV load 的指令位置均早于 IV store”的显式断言/拒绝；或确认自举前端的递增指令序固定且有测试锁定。

### L4. `closure_flag` 的“是否有 env”判定在 inline 与 direct-call 改写之间不对称（bit1 语义待确认）

- 位置：`src/opt/inline.py:134-135`：`closure_flag >= 1` 即禁止内联；`867-870` 的 `inl_has_env` 只把 `1`、`3` 判为有 env：

  ```python
  # closure_flag bit 0 indicates an env slot; -1 (unset) falls back to no env.
  if f.closure_flag == 1 or f.closure_flag == 3:
      return True
  return False
  ```

  而 `899` 的 indirect→direct 改写要求 `not inl_has_env(callee)`，即 `closure_flag == 2`（bit1、无 bit0）的函数**允许被改写为 `call.direct`**。
- 风险：若 bit1 表示“使用 cells/闭包变量”且该 ABI 仍要求 env/cell 上下文，直接调用可能缺少闭包参数或取错捕获对象；若 bit1 仅是生成器/协程标记或与 env 无关，则当前逻辑正确。
- 待验证：核对前端 `closure_flag` 各位定义（`src/frontend/` 与 `src/ir/calls.py`/lower 对 `closure_flag` 的消费），并构造“仅捕获 cell、无 env 槽”的最小函数（如嵌套函数引用外层局部、但编译器判定为 cell 而非 env 的形态），验证 `call.direct` 后的捕获值与 O0 一致。

### L5. fwd 死存储删除未把 `rw_slot` 当作“读-改-写”；dict 借用值槽的 RC 归属需与 lower 对齐

- 位置：`src/opt/fwd.py:829-846`：槽的活性只统计 `load.slot`/`slot.addr`：

  ```python
  if op in ("load.slot", "slot.addr"):
      s = ...; live[s] = 1
  ...
  if s >= 0 and ... and live[s] == 0:
      remove store.slot
  ```

  `rw_slot` 不被计入活性（`src/ir/analysis.py:30-31` 只把它记为 `written`，`memoryssa.py:232-233` 记为写效应）。若某个运行时调用的 `rw_slot` 实际是“读取旧值再写回”（read-modify-write），且该槽在调用前的初始 `store.slot` 被本 pass 删除、又没有任何 load，就会改变调用读到的旧值。当前证据倾向于 `rw_slot` 是**纯输出槽**（写效应；`rc_invalidate_write` 也把它当失效点），普通“把对象放进可变容器”的调用通常通过参数 `load` 或 `slot.addr` 暴露旧值，故大概率安全。
- 关联的 dict 借用槽：`dict.py:320` 的 `dh_tryget_function` 会新建值槽并把 `pa_dict_contains` 改成 `pa_dict_try_get`（带 `rw_slot`），`519` 注释明确该槽是 “borrowed value slot”。`src/ir/ownership.py:48-53` 对 `call.rt` 的 `result=="borrow"` 且值为堆类型返回 `REF_BORROWED`，`lower/bindings.py:281` 对 `ownership.borrowed` 槽不释放，`lower/base.py:745-762` 有 borrowed 槽登记/校验。链路看起来自洽；但请确认 C 版 `pa_dict_try_get` **不增加引用计数**（或其借用契约与 `result=="borrow"` 一致），并确认该新槽不会在函数返回时被通用帧清理当作 owned 槽 `dec`。可构造 `dict[str, list[int]]` 的 `if k in d: x=d[k]` 后立即调用会触发回收/改写字典的路径做 ASan/UAF 验证。

## 已核对并排除的高危假设

为避免与其它审计路重复，记录以下“看起来危险、但本分区静态证据显示已被挡住”的点：

1. **“对象逃逸后仍被栈分配（UAF）”在当前 `escape*` 实现中不成立**：`escape_local.py` 与 `escape.py` 都是**标量替换/字段展开**（删除 `obj.new`、字段 set/get 与对应的 RC 书、把字段值替换为标量 vreg），并不是把堆对象改造成栈上对象后仍允许其逃逸。`escape_local_object` 对循环、跨块使用、`slot.addr`、非支配的字段定义/清理、未配对的 RC 与零存储（`escape_local.py:123-356` 多处 `return [0]`）采取**全有或全无**的保守放弃；`escape.py` 的 `local_read_only` 还要求无 `CAPTURE|CONSUME|WRITE`（`ownership.py:34-35`），且 `None`/未知类型判定为非堆（`bce.py:50-58`）。失败时保留原 IR，不做半套删除。
2. **dict 计数融合的 key/value RC 不是简单删除**：`dh_count_function`（`dict.py:534`）清空两个 arm 并改为 `pa_dict_bump`；运行时在 miss 分支自行 `_own_inc(key)` 后再 `pa_dict_set`，hit 分支 `_own_dec(old)` 并直接写新值（`runtime/selfhost/dict_mod.py:1774-1789`），与被删的编译器 key 增量/旧值释放对应。标量 `int` 值时旧值释放通常为空操作；对未知/堆值路径（`dh_bump_function` 允许 `unknown`，`dict.py` 约 231-318）建议仍按 L5 验证 C 实现的消费语义与溢出处理。
3. **unroll 的边界、迭代次数与退出条件较严密**：
   - 仅允许 `int` 槽、常量 `lo/bound/step`，绝对值超过 `2^40`、步进后超过 `2^46` 即放弃（`unroll.py:469-470`、`708-711`、`728-763`），与原生 i64 算术的回绕模型一致；
   - 要求循环头唯一退出边、退出块前驱唯一（`unroll.py:526-543`），禁止 `break`/多出口；IV 自增唯一且位于 latch（`545-586`），并要求自增操作数是 IV 的 load（`599` 起）；
   - 块目标重映射区分回边到头、循环内块与外部块（`unroll.py:811-842`），迭代副本按 body 顺序连续追加，`start[k]+pos[B0]` 与 `ir_append_block` 布局一致；
   - 分支真值方向经 `ir_set_branch(ins, cond, yes, no)` 确认为 **target=yes**（`ir/model.py:481-486`），ILV 守卫同样 `ir_set_branch(brn, cv, nxt, h)`（`ilv.py:840`），故 unroll 把 `tg[0]` 当循环体、`tg[1]` 当退出是正确的。
4. **fwd 的跨块/全局转发偏保守**：`fwd_slot_copies` 遇异常处理、任意槽 `escaped/written`（含被调用方写）即整体放弃（`fwd.py` 约 590-605），拷贝映射用前驱交集 meet（`fwd_state_meet`），并在源槽被写/重定义时 kill；块内布尔转发只处理 `bool`、单使用、同块且未被调用修改的槽。全局转发在任何非白名单指令（含用户 `call`/`vcall`、未知 `call.rt`）时整体失效（`fwd.py:217-246`）。
5. **fwd 不可达块裁剪的目标重映射覆盖面当前足够**：`fwd_prune_unreachable`（`fwd.py:740-825`）只重写 `jump/branch`；但 `IR_TERMINATORS` 仅 `jump/branch/return/gen.*`（`ir/model.py:20`），生成器函数又在 `fwd_run` 被跳过（`fwd.py:1127` 一带 `gen_flag != 0` 返回），因此不存在带额外块目标的 `switch/jumptable` 被漏改的当前形态。EH 块通过 `eh.begin/end/landing.pad` 被标记为根，不会被裁剪。
6. **dict count 融合清空 T/F arm 后留下的“空块/无终止符块”是后端明确支持的形态**：`backend/o2_layout.py:21` 注释说明空块或非终止符块隐式 fall-through 到下一物理块，`backend/emit.py:78`、`lower/builder.py:16`、`lower/stmt2.py:26` 均有空块分支；且 C 已改为直接 `jump` 到合并块、T/F 不可达，故不构成悬空边或错误执行。
7. **pass 顺序/启停条件**：默认 O2 顺序见 `pipe.py:11-44`（inline→exc_direct→licm→vbounds→fwd→unroll→dict→ilv→bce→rotate→scalar_replace→scalar_ssa→rc_*→escape_local→escape→tuple_specialize→lptr→ifconv→…→fwd 二次→…）；`registry.py:55-63` 为 escape/escape_local/rc/ilv 等声明了 `ownership/cfg/dom/loops/shape` 依赖，`PassManager` 会在变更后失效相应分析。`escape*` 位于 RC 消除与 scalar 替换之后，但其匹配失败均为 fail-closed（见第 1 点），顺序问题主要影响优化收益而非正确性。`registry.py:104-116` 的 `all` 仅是早期子集（fold/inline/exc_direct/licm/ilv/bce），与 `pipe.py` 完整 O2 链不同，属工具入口语义，不是错编译。

## 覆盖范围与局限（再次声明）

- 本报告所有行号基于审计当日磁盘内容；`src/` 是 `selfhost_manifest` 拼接的 shard，跨文件符号（如 `bce_*`、`runtime_entry`、`ir_*`）已尽量用只读检索核对，但未运行自举/语义对拍。
- 未发现不等于“证明无缺陷”：L1/L2/L5 的 RC 与异常路径、L3/L4 的 IR 形状前提，都建议用最小 Python 用例在 **O0 与 O2（必要时 `--asan` 生成代码）** 下闭环；若能复现，应升级为 P1（RC 过早释放/异常语义）或 P2（边界/IR 不变量）。
- 未改任何源码、测试、`build/` 或 CHANGELOG，未执行 git 写操作。
