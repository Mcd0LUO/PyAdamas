# 12 backend-machine

## 覆盖范围

审计日期 2026-12-30，基于当前工作树磁盘内容（有未提交改动）。范围限定 `src/backend/` 下 14 个 shard，均**完整通读**（行数为 PowerShell 实测）：

| 文件 | 行数 | 文件 | 行数 |
|---|---:|---|---:|
| `abi.py` | 230 | `machine_frame.py` | 206 |
| `aarch64.py` | 258 | `machine_schedule.py` | 321 |
| `data.py` | 1007 | `main.py` | 45 |
| `func.py` | 904 | `mod.py` | 509 |
| `function_body.py` | 252 | `nn.py` | 412 |
| `machine.py` | 504 | `pgo.py` | 393 |
| `machine_abi.py` | 160 | `win64.py` | 538 |

为确认“疑似越界/错偏移”是否可达，对**范围外文件做了只读抽样交叉验证**（未修改）：`backend/analysis.py`（出参区/ptag 字数）、`backend/emit.py`（尾声、参数与 ptag 发射）、`backend/o2_fpslot.py`（浮点被调用者保存）、`backend/sort.py`（tagged 调用首参/寄存器映射）、`driver/irfast.py`（`types.tagged` 来源）、`lower/call.py`、`lower/ir.py`（`vcall.static` 语义）、`lower/cabi_types.py`（FFI 标量/回调上限，已通读）、`shared/runtime_abi.py`、`runtime/selfhost/dyn_finish.py`（动态分发 arity 门控）、`tools/pgo.py`（PGO 计数类型/解析）、`docs/design/pgo.md`。

**总体结论：在当前支持的 x86_64 SysV / Win64 子集内，未确认 P0/P1 级调用约定、栈帧、数据段或 PGO 计数错误。** 发现 1 条低触发概率的 Windows 大栈帧健壮性问题（P2，实际严重度可能降为 P3），2 条当前不可达的 ABI 边界耦合（P3）。另有若干跨模块待验证线索列在文末。aarch64 为独立的精简标量后端，对不支持的特性（无符号比较、extern 结构体/可变参数、多数 runtime 调用、TLS/ptag）基本是**显式 `raise`/`unsup` 失败关闭**，未发现静默错编译；其帧/栈参数学在支持子集内自洽。

## 发现

### [P2] Windows x64 大栈帧只发单条 `subq`，缺少逐页栈探测（`__chkstk`）

- **位置**：`src/backend/function_body.py:129-133`（普通函数帧分配）、`src/backend/function_body.py:113-116`（生成器入口）；`src/backend/win64.py:159-168`（`abi_func_alloc` 仅发 `.seh_stackalloc` 展开信息，不产生探测代码）。全仓检索 `chkstk`/`stack_probe`/`probe_stack` 无任何命中。
- **类别**：ABI / 内存安全（栈增长）/ 健壮性边界。
- **证据**：

  ```python
  # function_body.py:127-133（保存寄存器之后）
  i += 1
  if f.pad > 0:
      emit2(st, "subq", "$" + str(f.pad), "%rsp")
      cfa = 8 + 8 * f.n_saved + f.pad
      abi_func_alloc(st, f.pad, cfa)
  abi_seh_endprolog(st)
  ```

  ```python
  # win64.py:159-163
  def abi_func_alloc(st: EmitState, sz: int, cfa: int) -> None:
      if st.abi.gnu_cfi == 1:
          emit(st, "\t.cfi_def_cfa_offset " + str(cfa))
      elif st.abi.win64 == 1 and sz > 0:
          emit(st, "\t.seh_stackalloc " + str(sz))
  ```

  `f.pad` 由 `machine_frame.py` 按“保存寄存器 + 出参区 + 局部槽/标签字”汇总并向上取整到 16 字节（`analysis.py:946-978` 的 `out_bytes` 取各调用最大值），**x86_64 路径没有帧大小上限或分页探测**（对照：aarch64 后端在 `aarch64.py:222-223` 对超过 32752 字节的帧显式 `raise ValueError`，x86 无类似兜底）。
- **触发场景**：Windows 目标下，某个函数的存活局部/溢出槽/出参区合计超过约一页（4 KB），且入口后首次写栈落在远离当前 guard page 的位置（或栈分配跨越多个未提交页）。典型来源是超大生成函数、大量同时存活的临时值/闭包捕获槽、或嵌套很深的调用链叠加。普通小函数（当前 `win_smoke` 60 个用例与常见 Python 函数）帧远小于一页，不会触发。
- **影响**：按 Windows x64 ABI，超过一页的栈分配需要逐页探测（通常由 `__chkstk`/等价循环完成），以保证每页被提交并正确移动 guard page。缺少探测时，单次大幅 `sub rsp` 后若直接访问栈底，可能落到尚未提交且不满足自动扩展条件的保留页，表现为访问违规/`STATUS_STACK_OVERFLOW` 类崩溃（而非可恢复的栈溢出异常）。Linux 内核会在栈增长区间内按需扩展，因此 SysV 目标不受此问题影响。
- **修复建议**：当 `f.pad` 超过阈值（约 4 KB）时，在 prologue 中生成逐页探测（或在运行时/链接层提供 `__chkstk` 并以 `rax=分配大小` 调用），并保证 `.seh_stackalloc`/展开信息与最终帧一致；同时为生成器恢复入口等多条栈调整路径（`function_body.py:113-115`）一并处理。阈值与是否需要 `__chkstk` 可参照 MSVC 实际生成代码，并在 Windows 上用一个故意构造的大局部函数做只读外的临时验证（本轮未构建/未运行）。
- **置信度**：**中**。“未生成任何分页探测、帧大小无上限”是确定的代码事实；但**真实触发概率低**（取决于实际生成帧是否超过一页），且未在 Windows 实机用大帧函数复现。若后续测量表明所有受支持程序的 `f.pad` 均显著小于 4 KB，可将本条降为 P3 或仅作为可维护性跟踪。

### [P3] SysV 栈上结构体参数按 8 字节槽连续打包，未处理 16 字节对齐（当前 FFI 类型集不可达）

- **位置**：`src/backend/data.py:589-607`（`ext_place` 对结构体按 `chunks=(size+7)//8` 连续占用 `sp*8`）、`src/backend/data.py:620-633`（标量同样以 qword 为单位入栈）；对齐来源 `src/lower/cabi_types.py:42-103`（所有受支持标量/指针/字符串的对齐均为 1/2/4/8，结构体成员也都来自这一集合）。
- **类别**：ABI / 栈对齐契约。
- **证据**：

  ```python
  # data.py:589-602（结构体参数：寄存器不足或内存类时整体放到栈槽）
  chunks: int = (size + 7) // 8
  ...
  if size > 16 or mask == C_SYSV_MEMORY or gi + ni > len(ARG_REGS) \
          or fi + nf > SYSV_FP_ARGS:
      rec[3] = sp * 8
      sp += chunks
  ```

  发射端 `gen_call_extern`（`data.py:756-767`）把对象字节按 qword 拷贝到 `rec[3]+off`；`sp` 只按 qword 递增，**没有在遇到 align 16 的栈参数时把 `sp` 向上取整到偶数个 qword**。
- **触发场景**：仅当未来 FFI/结构体布局引入对齐为 16 的成员或类型（如 `long double`、`__int128`、`alignas(16)` 的结构体/联合体），且该参数因内存类、寄存器耗尽等原因被放到栈上、并且其起始 qword 下标为奇数（前一个栈参数使 `sp` 为奇）时，SysV ABI 要求的 16 字节栈对齐会被破坏，后续栈参数偏移也会整体错位。
- **影响**：在当前类型系统下**不可达**：`cabi_kind` 不产生 16 字节对齐类型，未知类型返回 `"?"` 并在后端 `fail`/`unsup` 失败关闭；现有 cimport 白名单（`_curlc`/`_tempfilec`/`_shutilc`/`zlib`/`cblas`，见 `cabi_types.py:4-6`）的结构体均为 ≤8 对齐且多以指针传递。因此现在不会产生错误机器码；风险是“静默缺少对齐填充 + 缺少显式拒绝”，未来放宽 FFI 时可能变成真实 ABI 违背。
- **修复建议**：在结构体布局阶段把 `align` 写入 ABI 描述（`ext_struct_tok` 目前只解析 `size` 与 `mask`，见 `abi.py:211-219`），`ext_place` 对栈上的结构体/内存类参数按其对齐做 `sp = (sp + align/8 - 1) & ~(align/8-1)`；或在前端对不支持的对齐（>8）继续 `unsup`，把“不支持”显式化而不是依赖当前类型集合的偶然性质。
- **置信度**：代码事实**高**；当前可触发概率**低（不可达）**。缺一次对 C 侧结构体布局生成器（`table.structs`）是否可能产生 align16 的完整追踪，但 `cabi_kind` 的标量分支已穷尽当前语言类型，结论较稳。

### [P3] Win64 模块入口把 argc/argv 保存在前两个“栈参数槽”，其安全性依赖初始化调用参数数 ≤4

- **位置**：`src/backend/mod.py:346-351`（`main` 固定 `subq $16+sh`，Win64 `sh=32`；argc 存 `32(%rsp)`、argv 存 `40(%rsp)`），读取在 `mod.py:379-381`；这些 `emit_machine_call` 的目标均为 ≤3 个整数参数的运行时函数（如 `pa_gc_init` 三参、`pa_register_literals` 两参、`pa_sys_set_args` 两参，见 `mod.py:364-381`）。
- **类别**：ABI / 栈槽复用的健壮性耦合（当前无错误）。
- **证据**：

  ```python
  # mod.py:346-351
  emit(st, "\tsubq $" + str(16 + sh) + ", %rsp")
  ...
  emit(st, "\tmovq " + a0 + ", " + off0 + "(%rsp)")          # Win: 32(%rsp)
  emit(st, "\tmovq " + a1 + ", " + str(sh + 8) + "(%rsp)")   # Win: 40(%rsp)
  ```

  Win64 调用点的 32 字节 shadow 是 `[rsp, rsp+31]`，第 5 个及以后的参数从 `rsp+32` 开始；因此 argc/argv 恰好落在“首个/第二个栈实参”位置。`main` 的帧大小是手写常量 `16+sh`（Win 48、SysV 16），**没有经过 `analysis.py` 的 `out_bytes` 出参区计算**（这些初始化调用由 `mod.py` 直接发射）。
- **触发场景**：当前所有初始化 runtime 调用的整数/浮点参数都不超过 4 个（只用寄存器与 shadow），不会写 `rsp+32/40`，故 argc/argv 存活到 `pa_sys_set_args`，**现状正确**。若以后给某个启动期 runtime 函数增加第 5 个及以上参数、或传入需要入栈的结构体/可变参数，编译器会把栈实参写到 `rsp+32` 起，覆盖已保存的 argc/argv；同时固定帧也可能不足以容纳更多栈实参（第 3 个栈实参约触及保存的 `rbp`）。
- **影响**：仅在未来修改启动序列、且新增带栈参数的调用时才会出现 `argc/argv` 被覆盖或帧不足；不是当前可触发的错误值问题。
- **修复建议**：把 argc/argv 改存到由 `analysis`/`machine_frame` 统一分配、且不与调用出参区重叠的命名局部槽（或在首个可能写栈参数的调用前迁移到 callee-saved 寄存器/全局），并让 `main` 的栈分配随实际最大出参区增长。至少加一条注释说明“`32/40(%rsp)` 与前两个栈实参槽复用，依赖启动调用参数 ≤4”。
- **置信度**：布局分析**高**；当前触发**不可达**（未发现 >4 参的启动期调用）。属防御性/可维护性 P3，是否升级取决于后续 runtime 签名演进。

## 备注 / 待验证线索

- **Win64 动态方法包装的固定帧与运行时分发器 arity 门控强耦合（跨模块，未确认为缺陷）**：`win64.py:291-359` 的 `abi_emit_dynw_win64` 使用 `push rbp; subq $160,%rsp`，把整数参数保存在负偏移 `-16-8*j(%rbp)`，把浮点临时值写到**正偏移** `72+8*fi(%rbp)`（`win64.py:325`、`334`），并把溢出参数写到当前 `rsp+32+8*(pos-4)`（`win64.py:336-346`）。当前动态分发在 `runtime/selfhost/dyn_finish.py:10` 以 `min_args != max_args or max_args > 5` 拒绝（不等长或参数过多），因此参数很少、正偏移临时区与实际入栈参数不重叠；但 `72+...(%rbp)` 位于调用方栈帧，依赖运行时 C 分发器为调用参数/返回缓冲预留足够空间。**C 侧分发器的栈帧布局与 `PaAny` 头偏移超出本分区（runtime/），未能逐行核对**；若未来放开 `max_args` 或由普通编译帧直接调用该包装，存在覆盖调用方数据的风险。建议 runtime 分区确认该包装的调用契约与最大 arity 下的栈占用。

- **aarch64 目标为“失败关闭”的精简后端，TLS 前缀是 x86 写法（当前不可达）**：`aarch64.py` 对不支持的指令直接 `raise`（如无符号比较后缀，见 `aarch64.py:82-85`）、对超过 32752 字节的帧报错（`aarch64.py:222-223`），未发现静默错误。`abi.py:162-165` 的 `abi_tls_for` 对所有非 Windows 目标返回 x86 风格 `%fs:<sym>@tpoff`；但 `%fs`/`@tpoff` 与 ptag/`pa_frame_top` 等 TLS 访问只在 x86 发射路径（`win64.py`、`emit.py`、`function_body.py:178-181`）和带守卫的 `abi_tls_win_base`（`win64.py:34-38`，仅 Windows 分支调用）中使用，aarch64 走独立的 `arm_function`，不产生这些 TLS/ptag 访问。若将来启用 aarch64 的标签模式或线程局部 ptag/GC 帧，需要补 `mrs tpidr_el0` 之类的真实 TLS 寻址；在那之前属潜在移植缺口而非现网错误。

- **不可达的重复 opcode 分支（死代码，非行为缺陷）**：`func.py:230-241` 中 `field.get1s` 已在首个 `if`（`movsbq`）处理，`236-237` 行同名 `elif`（`movsbl`）永远不可达；`field.get2s` 同样在 `232-233` 与 `240-241` 重复；`func.py:272-277` 与 `285-289` 对 `field.set4f` 重复（首段已 `return`）。当前首个分支的宽度选择正确（有符号字节/字扩展到 64 位），因此无错误结果；但后一段是旧的 32 位扩展实现，若日后调整判断顺序可能重新引入截断。按 BRIEF 约定不计为正式发现，仅建议清理。

- **SysV 回调/运行时调用的参数上限未做穷尽统计**：`lower/cabi_types.py:142-143` 明确把 cimport 回调限制为整数类 ≤6、浮点类 ≤8（超出 `unsup`），因此回调不存在真正的第 7 个整数入栈参数；`data.py:972-1045` 的统一 ABI 仍按“整数寄存器 6 个、超出走栈”的目标布局生成，源寄存器按同类计数 `s` 映射。但对编译器内部 `call.rt` 运行时条目，仅抽样确认了启动期调用 arity 较小；`machine_verify_runtime` 校验了签名/类型一致性，**未静态统计是否存在整数参数 >6 的 runtime 签名**。若存在，需确认 SysV 通用运行时参数发射（`win64.py` 附近的 `abi_emit_generic_rt_args`/栈参数路径）确实处理溢出，而不是只取 `arg_int[i]`。建议后续用 `shared/runtime_abi.py` 的完整签名表跑一次最大 arity 统计（只读）。

- **PGO 计数与权重：本轮未发现溢出/除零/错配**：运行时计数数组为 64 位 `long long pa_pgo_counts[count]`（`tools/pgo.py` 约 135 行），后端用 `lock incq` 原子递增（`pgo.py` 约 115 行），实际不可能因普通训练次数溢出 2^64；profile 十进制解析对超大值有上限（约 2^60）防护；分支概率权重 `ct/(ct+c2)` 有分母为 0 的保护（约 `pgo.py:347-349`），权重只影响基本块/分支布局，不改变语义；CFG 哈希不匹配会使 PGO 失效并置 `pgo_cfg_checked`（`pgo.py`）。PGO 训练仅在 SysV 配置，Windows 走 ignored 路径（`pgo_configure` 中 `abi.sysv!=1` 分支）。

- **已核对为自洽的高风险 ABI 不变量（供汇总，避免重复审计）**：
  - SysV 整数寄存器 `%rdi/%rsi/%rdx/%rcx/%r8/%r9`、浮点 `%xmm0..7` 独立计数；Win64 为 `%rcx/%rdx/%r8/%r9`、`%xmm0..3`，shadow=32、`positional=1`（`abi.py`、`parse_meta.py` 的 `ARG_REGS/SYSV_FP_ARGS`）。栈参数偏移 `incoming_offset=shadow+8+slot*8`，`function_body.py:157-170` 与栈帧 `f.bytes/saved/pad/outgoing` 一致；帧与出参区按 16 字节对齐（`machine_frame.py`、`analysis.py:946-978`），尾声 `addq $pad` 后逆序 `pop` 且 CFA 同步（`emit.py:92-118`）。
  - Win64 调用点对齐：`call_sub=shadow+8*nstack+对齐填充`，使入口 RSP≡8、`call` 前 RSP≡0（`win64.py:420-426`）；Win 回调无 rbp 帧时栈参数/出参均相对 `%rsp`，`in_off=call_sub+8+32+(p-4)*8`（`win64.py:456-471`），窄参数先在 `%eax` 扩展。
  - Win64 可变参数把标量浮点镜像到对应整数寄存器（`data.py:812-826` 的 Win 分支），SysV 用 `al` 报告实际 XMM 数；结构体按 1/2/4/8 字节按值、其余传指针，隐藏 sret 占用首参并把 `head[5]` 设为 8（`win64.py:362-417`）。
  - tagged 动态返回对：Win64 隐藏返回指针 `rcx=rsp+64`（`WIN_PAIR_OFFSET=64`，`win64.py:267-277`），用户参数从位置 1 开始；`machine.py:407-428` 校验 `64+RT_DYNAMIC_BYTES<=outgoing` 且 `argc*8<=64`，超出即失败关闭，几何上与出参/返回缓冲不重叠。
  - 生成器/闭包：生成器头部 10 个 qword、参数槽 `80+8*s`（`func.py:86/111`、`machine_abi.py` 对应 `(10+s)*8`），prologue 仅保存 `%r15` 且生成器无标签字（`function_body.py:108-121`）；闭包环境经 `%r10` 传入并在帧记录前写入 `env_slot`（`function_body.py:173-175`）。`vcall.static` 的 `uses[0]` 是仅用于查 vtable 的接收者、不是 ABI 首参（`lower/ir.py` 的 `e_vcall_static`、`lower/call.py` mkind 分支、`driver/irfast.py` 解析一致），故参数寄存器映射无 off-by-one。
  - 数据段/符号：字符串与闭包描述符为 32 字节头（`data.py` 字符串发射、`mod.py:106-119` 的 `.Lclos`）；FNV 哈希按 16 位 limb 进位、负常量取补码低 16 位，结果正确（`data.py` 约 60-120）；模块入口/初始化的符号与 CFI/SEH 方向一致（`mod.py:330-414`）。

- **运行时 C 侧结构偏移未在本分区逐行核对（建议 runtime 分区复核）**：`pa_gen_frame`（生成器 10 个 qword 头）、`PaAny`（约 16 字节）、`pa_frame_top`/TLS 帧链、`pa_struct_new` 返回对象与 C 数据起点的关系、Win64 大结构体按指针传参时的数据指针来源。编译器侧的偏移公式与现有 `tests/run`、gate（含 `--win64`）行为一致，但 C 头文件与汇编契约的最终一致性由运行时/ABI 分区把关。
