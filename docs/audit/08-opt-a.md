# 08 优化器 A（值/循环/分支 pass）

## 覆盖范围

- 已完整阅读或按函数、基本块、关键条件阅读以下 17 个文件：
  `and_chain.py`、`arg.py`、`bce.py`、`cse.py`、`dse.py`、`exc.py`、`fold.py`、
  `gpromote.py`、`gvn.py`、`ifconv.py`、`jump.py`、`licm.py`、`parity.py`、
  `rotate.py`、`sccp.py`、`selfun.py`、`vbounds.py`。
- 为验证 IR 语义、pass 顺序、写回调用和局部变量未绑定检查，还只读查阅了
  `src/ir/model.py`、`src/ir/memoryssa.py`、`src/lower/ir.py`、
  `src/opt/registry.py`、`src/opt/pipe.py`、`src/opt/dict.py`、
  `runtime/selfhost/dict_mod.py` 及 `docs/reference/language.md`。
- 未执行构建或会写入 `build/` 的命令；以下“实际输出”是依据当前磁盘代码和
  pass 顺序得到的静态控制流/数据流推演，未做编译运行复现。

## 发现

### [P0] gpromote 不处理循环内 `return`，提前返回时全局变量更新丢失

- **位置**：`src/opt/gpromote.py:325-380`（自然循环、出口边计数）、
  `src/opt/gpromote.py:446-476`（函数体只检查调用和异常）、
  `src/opt/gpromote.py:519-560`（全局访问改写及仅向循环出口块插入写回）。
- **类别**：静默错误结果 / 可变全局状态丢失。
- **证据**：

  循环体通过从 `body` 做 CFG 可达性遍历来构造：

  ```python
  while work:
      x: int = work.pop()
      if x == h or x == exitb:
          continue
      if in_body[x] == 1:
          continue
      in_body[x] = 1
      ...
      while k < len(succ[x]):
          work.append(succ[x][k])
  ```

  但出口计数只统计显式跳向 `exitb` 的边：

  ```python
  exits: int = 0
  ...
  while bi < ncur:
      if in_body[bi] == 1:
          k = 0
          while k < len(succ[bi]):
              if succ[bi][k] == exitb:
                  exits += 1
  ...
  if exits != 1:
      h += 1
      continue
  ```

  循环中的 `return` 块没有后继，也不会产生到 `exitb` 的边，因此不会增加
  `exits`。当前前置检查只拒绝调用和可能抛出的操作，没有拒绝循环中的普通
  `return`：

  ```python
  if not is_entry:
      has_call: bool = False
      ...
      if gp_op_in(GP_CALL_OPS, f.blocks[b].insts[ii].op):
          has_call = True
      ...
      has_raise: bool = False
      ...
      if gp_may_raise(f.blocks[b].insts[ii]):
          has_raise = True
  ```

  随后，循环体内的全局 `load/store` 被改写到新的局部 slot：

  ```python
  ins.op = "load.slot" if ins.op == "load.global" else "store.slot"
  ins.operands.global_id = -1
  ins.operands.slot = slot
  ```

  但写回代码只附加到循环条件为假时进入的 `exitb`：

  ```python
  old: list[IRInst] = f.blocks[exitb].insts
  merged: list[IRInst] = []
  ...
  for gi in g2s:
      epi.append(ir_make("load.slot", ..., slot, ...))
      epi.append(ir_make("store.global", ..., [dst], gi, ...))
  f.blocks[exitb].insts = merged
  ```

  循环内提前 `return` 的块不会执行这段 `store.global`。

- **触发场景**：默认 `-O2`/`--opt=pipe` 会运行 `gpromote`
  （`src/opt/pipe.py:25`）。以下程序满足标量全局、单个自然回边、无函数调用、
  无显式异常等当前提升条件：

  ```python
  g = 0

  def f(n):
      global g
      i = 0
      while i < n:
          g += 1
          if g == 2:
              return g
          i += 1
      return g

  print(f(5))
  print(g)
  ```

  CPython 语义为：

  ```text
  2
  2
  ```

  静态推演 PyAdamas 改写后的 IR：`g` 的初值在循环前载入局部 slot，循环内
  `g += 1` 只更新该 slot；命中 `g == 2` 后直接进入函数返回块，而循环正常出口
  `exitb` 上的全局写回不会执行。函数返回值本身仍可能是局部 slot 中的 `2`，
  但调用方随后观察到的模块全局 `g` 仍是旧值 `0`，因此预期的第二行 `2`
  会变成 `0`。若调用方在提前返回后继续读取或传递该全局，会产生跨函数的
  错误状态。

- **影响**：特定控制流（循环内提前返回）下全局可变状态丢失，属于可由普通
  Python 输入触发的静默错误；不要求整数溢出、NaN 或非法边界。
- **修复建议**：在 `gp_promote_function` 的循环合法性检查中显式收集所有
  离开自然循环的终止边/返回块。若存在不汇聚到唯一 `exitb` 的 `return`
  （或其他非普通出口），要么放弃该全局提升，要么在每个提前返回路径前插入
  与 `exitb` 相同的 `load.slot + store.global` 写回序列。仅统计
  `succ == exitb` 不能覆盖 `return`。
- **置信度**：高。CFG 遍历、出口计数、全局改写和唯一写回位置的代码链路
  完整且互相吻合；唯一未完成的是实际编译运行，受只读约束未执行。

### [P2] LICM 未把 `call.rt.rw_slot` 写回视为局部槽写入；显式 pass 顺序下可提升被调用改写的槽

- **位置**：`src/opt/licm.py:250-270`（`licm_facts` 只记录 `slot.addr`）、
  `src/opt/licm.py:298-318`（只扫描直接 `store.slot` 和任意调用标记）、
  `src/opt/licm.py:200-220`（局部 `load.slot` 提升时不检查调用写回）；
  写回元数据由 `src/opt/dict.py:405-413` 设置，`src/opt/arg.py:184-189`
  已将其作为写槽效应处理。
- **类别**：优化前提不完整 / 可变状态与调用效应建模缺失。
- **证据**：

  `dict_tryget` 融合会为字典值创建一个隐藏输出槽，并把运行时调用的
  `rw_slot` 指向它：

  ```python
  s: int = len(f.slot_tys)
  f.slot_tys.append(slot_ty)
  cont.operands.symbol = DH_RT_TRY_GET
  ...
  cont.rw_slot = s
  ir_reset_inst(getx, "load.slot", getx.dst)
  getx.operands.slot = s
  ```

  运行时命中时确实通过输出指针写入：

  ```c
  int64_t pa_dict_try_get(PyAdamasDict* d, int64_t key, int64_t* out);
  ```

  `runtime/selfhost/dict_mod.py:1109-1115`：

  ```python
  if ...:
      _wr64(out_a, _rd64(ent + 16))
      return 1
  ...
  _wr64(out_a, _rd64(...))
  return 1
  ```

  但 LICM 的槽写入集合只识别 IR 中的直接存储：

  ```python
  if op == "store.slot":
      idx = ins.operands.slot
      if idx >= 0 and idx < nslots:
          slot_written[idx] = 1
  elif op == "store.global":
      ...
  elif ir_op_in(LICM_CALL_OPS, op) == 1:
      has_call = 1
  ```

  提升局部槽加载时，`has_call` 只用于全局加载：

  ```python
  if op == "load.slot":
      ...
      if slot_written[idx] == 1:
          return 0
      if slot_addr[idx] == 1:
          return 0
      return 1

  if op == "load.global":
      ...
      if has_call == 1:
          return 0
  ```

  因此，若 `pa_dict_try_get` 位于循环中，而隐藏输出槽的 `load.slot`
  位于命中分支，LICM 可能把该加载移到循环前置块。调用之后的原
  `store.slot` 通常仍会保存该值，但被移动的 `load.slot` 已不再位于调用
  之后；后续存储使用的是循环前的旧 vreg。

- **触发场景**：当前默认 `pipe`/`IR_PASS_ORDER` 中 `licm` 位于
  `dict_tryget` 之前（`src/opt/pipe.py:18-23`、
  `src/opt/registry.py:20-26`），因此普通 `-O2` 流水线里该写回调用
  尚不存在，未确认可由默认 Python 源码触发。但优化器支持逗号分隔的
  显式 pass 链，且 `dict_tryget`、`licm` 均已注册；可使用类似
  `--opt=dict_tryget,licm` 的非默认顺序。对应源码形态例如：

  ```python
  d = {0: 10, 1: 20}

  def f():
      total = 0
      for i in range(2):
          if i in d:
              x = d[i]
              total += x
      return total
  ```

  若字典融合生成 `pa_dict_try_get(..., &hidden)`、命中分支加载隐藏槽并
  存入 `x`，随后 LICM 又提升该隐藏槽加载，则循环两次的字典值可能都来自
  循环前的陈旧槽值，预期 `30` 的求和可能变成 `0` 或其他旧值。

- **影响**：在“先字典融合、后 LICM”的显式 pass 顺序或未来新增其他
  `rw_slot` 写回调用时，可能产生错误循环值。当前默认顺序下为潜在缺陷，
  不是已验证的普通 `-O2` 回归。
- **修复建议**：在 `licm_facts` 或循环扫描中把
  `ins.op == "call.rt" and ins.rw_slot >= 0` 的槽加入 `slot_written`；
  更稳妥的是复用 MemorySSA/调用效应分析，使任何可能写局部槽的调用都阻止
  该槽加载提升。`arg.py` 已采用保守的“写回协议标记全部参数槽”策略，
  LICM/CSE 等依赖槽写集合的 pass 应保持同一契约。
- **置信度**：中。IR 元数据、运行时写内存和 LICM 漏检路径均已确认；但
  未实际构造并运行显式 pass 链，且当前默认顺序使触发不可达。若后续改变
  pass 顺序、增加直接写回普通参数槽的 runtime entry，或在 scalar SSA
  之后再运行 LICM/CSE，风险会升高。

## 备注 / 待验证线索

- `cse.py:561-640` 的块内状态失效同样只处理 `store.slot`，没有检查
  `call.rt.rw_slot`。当前默认顺序下，`dict_tryget` 生成的是新隐藏槽，
  且源局部变量通常还有一次紧随其后的 `store.slot`；该直接存储会杀死
  对原槽的 CSE 依赖。因此未把它单独列为可由默认源码触发的发现。若以后
  去掉这次普通存储、把写回目标改成已有 SSA 槽，或把 CSE 移到
  `scalar_replace`/`scalar_ssa` 之后，应同时修复 `rw_slot` 效应。
- `vbounds.py:48-66` 明确只拒绝已检查的 `index.set`，注释说明当前顺序中
  `index.set.unchecked` 尚不存在；`ilv.py:858-863` 是当前看到的唯一
  `index.set.unchecked` 生成位置，且默认管道先 `vbounds` 后 `ilv`
  （`pipe.py:28-35`）。若允许 `ilv,vbounds` 这类显式逆序，或未来新增
  其他无检查集合写入路径，VB 的“循环内没有改变容器元素/长度的操作”
  前提需要重新审查。当前未构造出可确认的默认触发样本。
- 已核查但未形成高置信报告的主要保守性：
  - `fold.py` 对 NaN、`-0.0`、浮点转整数范围和大整数固定宽度截断均有
    分支或拒绝逻辑；整数除法/取模不在 `IR_BIN_INT_OPS` 中，不会被常量
    折叠成错误结果。
  - `sccp.py` 只解释加减乘、位运算、比较和部分转换；未把除法/取模当作
    无异常纯运算。
  - `bce.py`、`vbounds.py` 对非整数索引、Optional/Union 类型、负索引、
    越界长度、基址/索引在循环内被直接存储或调用修改、异常函数和生成器
    等情况有拒绝或回退；`vbounds` 还会把越界路径保留给原检查循环。
  - `gvn.py`、`dse.py` 依赖 MemorySSA、标量槽、字段/对象新鲜度和调用
    效应；当前未发现可由普通标量局部槽别名直接触发的错误合并或死存储
    删除。引用计数型堆槽被排除在这些标量优化之外。
  - `ifconv.py`、`arg.py` 对局部槽未绑定和写回调用较保守；局部未绑定
    检查在 lower 阶段插入，且 `arg.py:184-189` 会把 writeback runtime
    调用视为写槽。
  - `parity.py`、`rotate.py`、`jump.py`、`exc.py`、`selfun.py` 对
    非预期循环形状、多前驱、异常处理、生成器和递归展开深度均有放弃或
    保守回退。
- 未覆盖的跨模块验证：没有运行 gate、`semantic_diff` 或编译器生成的二进制；
  因此 F1 的“实际输出”仍是静态预测。建议后续在允许写临时目录和构建产物
  的环境中，用最小 Python 用例分别验证默认 `-O2` 与显式
  `dict_tryget,licm` 链。
