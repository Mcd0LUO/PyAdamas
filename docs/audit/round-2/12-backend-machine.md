# 12 backend-machine（第二轮）

审计日期：2027-01-01。基线 `HEAD=8aecaa18670257e1b824b94a898c555a30c52b24`，并以当前工作树磁盘内容为准。

## 覆盖范围

- 仍限定第一轮的 14 个文件：`abi.py`、`aarch64.py`、`data.py`、`func.py`、`function_body.py`、`machine.py`、`machine_abi.py`、`machine_frame.py`、`machine_schedule.py`、`main.py`、`mod.py`、`nn.py`、`pgo.py`、`win64.py`。
- 自 `5d4bc06f` 以来，本分区只有三个文件进入提交：

  | 文件 | 变更规模 | 提交 |
  |---|---:|---|
  | `src/backend/data.py` | 104 行变化（约 +58/-46） | `3786cfa9`、`8aecaa18` |
  | `src/backend/function_body.py` | +19 | `e70c6ce8` |
  | `src/backend/win64.py` | 26 行变化（约 +16/-10） | `3786cfa9`、`8aecaa18` |

  `git diff --stat 5d4bc06f..HEAD -- <14 个文件>` 合计为 **103 insertions、46 deletions**；`git status --short` 对这 14 个文件无输出。工作树中的未提交改动主要在 `parse.py`、runtime、stdlib、测试和文档，不在本分区。

- 本轮对三个变更文件做了完整相关段落复查，并交叉只读检查：
  - `src/backend/mod.py`（Win64 `main` 入口）；
  - `src/backend/analysis.py`（调用出参区预算）；
  - `src/backend/machine_frame.py`（帧和栈指针对齐）；
  - `src/lower/cabi_types.py`（回调/结构体类型边界）；
  - `src/shared/runtime_abi.py`（runtime 原型、返回类型和 arity）；
  - `tests/run/callback_mixed_regs.py`、`tests/run/structabi.c`、`tests/run/cstructabi.cpya`（新增/相关回归用例）。
- 未改动文件的第一轮结论主要通过 `git diff`、定向搜索和关键行复查确认；没有重新逐行通读全部 14 个文件。
- 运行的轻量脚本：

  `docs/audit/round-2/scripts/12-backend-machine/round2_abi_checks.py`

  仅使用 Python 标准库 `ast`、`re`、`pathlib`，不导入编译产物，不构建或运行 PyAdamas。脚本验证：
  1. SysV/Win64 回调的整数/浮点寄存器类别计数、溢出源偏移和统一目标槽；
  2. Win64 大结构体副本区的起始偏移、副本长度和总出参预算；
  3. 大栈帧分页探测的触页集合；
  4. `RT_PROTOTYPES` 中 500 个 runtime 符号的参数数分布。

  关键结果：

  ```text
  SysV (i,f,i,f): source gp0,xmm0,gp1,xmm1 -> target positional slots gp0..gp3
  9 floats + 7 ints: 9th float is first stack source; 7th int is second stack source
  Win64 positional (i,f,i,f): gp0,xmm1,gp2,xmm3
  hidden sret + 3 large structs(16/24/16):
    stack/shadow bytes=32, hidden save=32,
    copies=[40,56),[56,80),[80,96), total outgoing=96
  page probe: 4095 bytes touches 0 pages; 4096 touches the final page;
    rsp=0x1800,size=4097 touches address 0x800 in target page [0x0,0xfff)
  runtime symbols parsed: 500; max logical C argument count in RT_PROTOTYPES: 6
  ```

  脚本退出码为 0。该结果是静态算术模型，不是 Windows 实机或生成二进制执行结果。

## 第一轮发现复核

| 编号 | 第一轮级别 | 标题 | 第二轮状态 | 现行证据（file:line） | 验证方式 | 备注 |
|---|---|---|---|---|---|---|
| 1 | P2 | Win64 大栈帧缺少逐页栈探测 | **已修复（仅静态验证；未做 Windows 实机/异常展开测试）** | `src/backend/function_body.py:69-84` 新增 `emit_win64_stack_probe`；生成器入口在 `:125-134` 调用，普通函数在 `:140-152` 调用；`src/backend/win64.py:159-163` 仍只发 `.seh_stackalloc` | 代码审查 + CPython 页边界模型 | 新探测仅在 Win64 且 `size >= 4096` 时执行：保存易失的 `%r11` 到 `%xmm4`，计算 `rsp-size` 向下对齐 4096 的目标页，从 `rsp-4096` 起逐页 `orq $0,(%r11)`，最后恢复 `%r11`。模型确认 4096/4097/12345 等尺寸均会触及最终页。残余不确定性是栈耗尽异常发生在 `.seh_stackalloc` 之前的极端 SEH 展开路径，未在 Windows 实机复现；常规 guard page 自动提交由内核处理，静态风险低。 |
| 2 | P3 | SysV 栈结构体缺少 align16 填充；当前类型集不可达 | **仍存在（当前仍不可达）** | `src/backend/data.py:589-602` 仍按 `chunks=(size+7)//8`、`sp*8` 连续放置；标量栈参数在 `:620-633`；结构体成员类别来自 `src/lower/cabi_types.py:42-103`，未知类型在 `:92-103` 返回 `?` 并失败关闭 | 静态审查；本轮未发现引入 16 字节对齐标量/结构体的类型 | 现行 FFI 标量最大自然对齐仍为 8，`A<size>.<mask>` 也不携带结构体对齐字段。未来支持 `long double`、`__int128`、`alignas(16)` 或带 16 字节对齐成员的结构/联合体，并把该参数放到栈上时，仍需补对齐填充或在前端显式拒绝。该问题不是当前可触发错误。 |
| 3 | P3 | Win64 `main` 的 argc/argv 复用前两个栈参数槽，依赖启动调用参数数 | **仍存在（当前启动序列不可触发；防御性耦合未解除）** | `src/backend/mod.py:346-351` 仍在 Win64 下 `subq $16+32`，把 argc 存 `32(%rsp)`、argv 存 `40(%rsp)`；读取并调用 `pa_sys_set_args` 在 `:379-381` | 静态审查 + runtime 原型全表统计 | `main` 的启动调用仍为少量寄存器参数，没有写 `rsp+32/40` 的第 5 个及以后实参。脚本统计 `RT_PROTOTYPES` 中 500 个符号的最大逻辑参数数为 6；该统计覆盖的是完整 runtime 签名表，不是启动序列专用证明，但结合 `mod.py:354-378` 的逐调用检查，当前未发现第 5 个栈实参。若未来启动期加入更多参数、入栈结构体或改变 `main` 帧布局，仍可能覆盖 argc/argv。建议至少补注释或迁移到独立命名槽。 |
| 4（第一轮“待验证备注”） | 备注/P3 线索 | SysV 回调曾限制整数≤6、浮点≤8；溢出参数和混合寄存器计数未穷尽验证 | **已变化：旧硬限制已移除，混合类别计数和栈源读取已实现；新增回归用例，但未实际编译运行** | `src/lower/cabi_types.py:115-146` 现在只拒绝非标量/回调类型和 `len(params)>99`，不再有整数 6、浮点 8 的 `unsup`；SysV trampoline 在 `src/backend/data.py:1021-1072` 按 `ci`、`cf` 分别计数，并以 `spilled` 记录此前溢出参数；Win64 全局位置模型在 `src/backend/win64.py:430-489`；回归测试为 `tests/run/callback_mixed_regs.py` | 静态审查 + CPython 索引模型；未执行 PyAdamas 生成二进制或测试套件 | 模型复现了 `(i,f,i,f)` 的源寄存器映射，以及 9 浮点+7 整数时第 9 个浮点、第 7 个整数分别为第一/第二个入栈源；目标侧仍按参数位置写入统一槽。Win64 的 `xmm{p}` 与 `arg_int[p]` 使用同一个**位置** `p` 是正确的：Windows x64 前 4 个位置是配对的 GP/XMM 寄存器；只有 SysV 才分别独立计数整数和 XMM 寄存器。新增 `callback_mixed_regs` 覆盖浮点优先、连续浮点、7 整数、9 浮点和混合溢出顺序。由于本轮禁止构建/运行，不能声称测试已端到端通过。 |
| 5（第一轮“待验证备注”） | 备注/跨模块 | Win64 动态方法包装固定 `subq $160` 和正偏移浮点临时区，依赖 runtime 分发器帧布局 | **无法确认（本分区未变化；仍需 runtime 分区核对 C 分发器）** | `src/backend/win64.py:291-359`；`src/backend/data.py:746-810` 本轮只改 extern 结构体复制，未改动态方法包装 | 静态阅读；runtime C 侧帧未在本分区逐行核对 | 本轮三个提交没有修改该包装。若未来放开动态方法 arity 上限或 runtime C 分发器改变参数/返回缓冲布局，需要重新验证正偏移 `72+8*fi(%rbp)`、栈溢出参数和 C 侧写入区是否重叠。第一轮引用的 `runtime/selfhost/dyn_finish.py` 门控不在本分区 diff 内，本轮未把它升级为已确认缺陷。 |
| 6（第一轮“待验证备注”） | 备注/移植缺口 | aarch64 TLS 仍生成 x86 `%fs:` 形式 | **仍存在（当前 aarch64 路径不可达）** | `src/backend/abi.py:162-165`；Windows TLS 专用路径在 `src/backend/win64.py:34-44`；aarch64 独立发射路径见 `src/backend/aarch64.py` | 静态审查；`git diff` 证明本轮未改 | 当前标签/TLS/ptag 访问由 x86 发射路径和 Windows 专用 `gs:`/`_tls_index` 辅助函数产生；aarch64 精简后端不产生这些路径。若将来启用 aarch64 标签模式、线程局部 ptag 或 GC 帧链，需要补 `mrs tpidr_el0` 一类真实 TLS 寻址。 |
| 7（第一轮“非缺陷备注”） | 可维护性 | `func.py` 中重复的窄整数/浮点字段分支 | **仍存在（当前首个分支行为正确，非错误结果）** | `src/backend/func.py` 相关 `field.get1s/get2s/set4f` 分支；本轮 `git diff` 未修改 `func.py` | 静态审查 | 死代码/顺序耦合仍在。当前首分支的符号/零扩展宽度正确；后续重复 `elif` 不可达。只有调整判断顺序时才可能重新引入错误，因此不作为正式功能缺陷。 |
| 8（第一轮 PGO 结论） | 备注 | PGO 计数宽度、解析上限、除零和 CFG hash 失效 | **未发现变化；本轮无新证据推翻原结论** | `src/backend/pgo.py` 本轮无 diff；计数数组和 profile 工具位于 `runtime/`、`tools/pgo.py`（第一轮已抽样） | 本轮仅确认文件未改；未重新执行 profile 流程 | 不把“未重新运行”表述成运行验证。第一轮的 64 位原子递增、超大十进制值上限、权重分母为零保护和 hash 不匹配失效逻辑，在当前提交中没有被本轮 diff 触及。 |

第一轮没有 P0/P1。正式发现统计为：**已修复 1 条（P2，静态）、仍存在 2 条（均 P3）**；另有 1 条回调溢出/参数上限线索发生实质变化并已由新增测试和静态模型覆盖。

## 第二轮新发现

### [P3 低置信] Win64 按引用传递的大结构体副本区未做显式 16 字节对齐

- **位置**：
  - `src/backend/win64.py:398-426`：非 1/2/4/8 字节结构体记为 `rec[0]==2`，`chunks=(size+7)//8`；`copy_off` 从 `head[4]*8+ret_tail` 开始，每个副本只按 8 字节推进：

    ```python
    copy_off: int = head[4] * 8 + ret_tail
    ...
    copy_off += ((rec[1] + 7) // 8) * 8
    head[5] = copy_off - head[4] * 8
    ```

  - `src/backend/data.py:751-764` 把源结构体按 qword 复制到 `rec[4]+off`；寄存器/栈参数分别通过 `lea copy(%rsp), ...` 传地址（`:771-774`、`:801-802`）。
  - 帧基址本身按 16 字节对齐：`src/backend/machine_frame.py:107-126` 校验 `(saved_bytes + pad + 8) % 16 == 0`。因此调用点当前 `%rsp` 为 16 字节对齐；但副本偏移可能是 8 mod 16。
  - 当前可达的 16/24 字节用例：`tests/run/structabi.c:7-31`、`tests/run/cstructabi.cpya:14-18`，包括 `pair`、`triple`、`pair_bump`、`triple_mix`。
- **类别**：ABI 合规性 / 栈布局 / 未来对齐类型扩展。
- **证据与推演**：
  - 当存在隐藏 sret 返回指针且没有额外栈参数时，`ret_tail=8`、`head[4]=4`，首个副本位于 `32+8=40(%rsp)`。若调用点 `%rsp` 为 16 对齐，则该地址为 8 mod 16。
  - 静态几何模型对“隐藏 sret + 16/24/16 字节三个副本”给出 `[40,56)`、`[56,80)`、`[80,96)`，三个起点均为 8 mod 16；`head[5]=64`，总出参/副本预算 96 字节。
  - Microsoft x64 ABI 文档明确称：结构体/联合体等按指针传递的聚合类型，包括 `__m128`，其调用方分配临时内存必须 16 字节对齐（<https://learn.microsoft.com/en-us/cpp/build/x64-calling-convention?view=msvc-170>，“Parameter passing”一节）。
  - 但同一文档的对齐章节也说明普通结构体按自然对齐排列，而当前 `pair` 是两个 `double`，自然对齐为 8；`triple` 是三个 `int64_t`，自然对齐同样为 8。现有 C 测试函数主要逐字段标量访问，x86-64 也允许多数标量访问非对齐地址。因此**没有证据表明当前测试或 runtime C 代码会立即崩溃或读到错误字段**。
- **触发场景**：
  1. 未来引入自然对齐为 16 的 `__m128`、`alignas(16)` 结构体/联合体，或被调用方为该类型生成对齐 SIMD 加载；
  2. 或 C 运行时/第三方 C 库按 Microsoft 文档依赖按引用聚合临时区的 16 字节对齐；
  3. 且该参数通过 Win64 寄存器位置或栈位置传递，同时隐藏 sret 保存槽/既有栈参数数量使副本起点落在 8 mod 16。
- **影响**：当前支持的普通 8 字节对齐结构体大概率仍可工作；这更像 ABI 合规性和未来 SIMD/对齐类型扩展风险，而不是已复现的错误结果或内存破坏。若 C 侧使用 `movaps`/对齐向量指令访问该副本，可能出现访问违例；普通 qword/标量复制路径不会因地址低 3 位非零而失败。
- **修复建议**：
  - 让结构体 ABI 元数据携带自然对齐（至少区分 8/16），或在 Win64 按引用聚合布局中保守按 16 对齐每个副本；
  - 在 `copy_off` 推进前做 `align - 1` 向上取整，并把对齐填充计入 `head[5]` 与 `ext_out_bytes_abi`（`src/backend/data.py:651-659`），避免 `analysis.py:961-966` 的出参预算不足；
  - 同时确认隐藏 sret 保存槽、栈实参槽和副本区的顺序在所有 `sp_slots` 奇偶性下都不重叠；
  - 增加 Win64 实机或可独立验证的 C ABI 用例，覆盖 16 字节 `double[2]`、24 字节结构、多个副本、隐藏返回值和栈参数组合。
- **置信度**：**低到中**。偏移算术、帧对齐和 Microsoft 文档措辞是确定的；“当前会造成实际故障”缺少 Windows 编译/运行证据，且现有类型自然对齐仅为 8。按当前严重度定义列为 **P3**；若后续确认被调用方会对 8 字节对齐的聚合使用强制对齐向量指令，或加入 `alignas(16)`/`__m128`，应升为 P2。

除此之外，本轮**没有确认新的 P0、P1 或 P2**。`3786cfa9` 的回调修复和 `8aecaa18` 的 Win64 结构体副本修复在静态索引、参数类别、栈槽预算和回归用例层面自洽；未发现可确认的越界写、错误寄存器类别计数、返回值错位或帧大小计算错误。

## 仍存疑 / 无法验证

1. **Win64 大栈探测的极端栈耗尽/SEH 路径未实测。**  
   `emit_win64_stack_probe` 在 `subq` 前执行，而 `.seh_stackalloc` 位于 `subq` 后（`src/backend/function_body.py:130-134`、`147-152`；`src/backend/win64.py:159-163`）。常规 guard page 自动增长由内核处理，静态看正确；但当提交内存或栈保留空间彻底耗尽、异常进入 prologue 展开时，`.seh_stackalloc` 与已执行探测的关系没有 Windows 实机验证。本轮禁止构建和运行生成二进制，因此未做栈溢出复现。

2. **Win64 按引用结构体副本的真实 C 侧访问方式未在 Windows 编译验证。**  
   本报告只证明编译器生成的副本偏移和复制指令；没有运行 `cl`/生成的 PyAdamas 程序，不能确认 MSVC 对 `pair`/`triple` 生成的是标量访问还是潜在对齐向量访问，也不能确认当前 `structabi` 测试在 Win64 gate 中通过。建议后续 Windows 审计或 CI 增加多结构体、隐藏 sret、栈参数和 `__m128`/`alignas(16)` 用例。

3. **Win64 动态方法包装与 runtime 分发器的帧契约仍需跨分区确认。**  
   `src/backend/win64.py:291-359` 的正偏移浮点临时区、溢出参数和 `src/runtime/selfhost/dyn_finish.py` 的 arity 门控需要 runtime/selfhost 分区结合 C 分发器实际栈布局复核。本轮没有发现该文件在 `5d4bc06f..HEAD` 中被修改，因此不把它当作本轮新回归。

4. **SysV 混合浮点 runtime 调用没有做全量自动分派映射。**  
   `RT_PROTOTYPES` 中存在 `f` 形参的符号；已抽查到 `pa_any_from_f64`、`pa_fmt_f64`、`pa_list_sum_f64`、`pa_asyncio_sleep` 等通过 `gen_fp_rt`、`gen_special_abi_rt` 或 `gen_async_special_rt` 提前处理，普通 generic 路径的整数参数最大值为 6。但没有生成“每个浮点形参 runtime 都有专用发射路径”的完整机器检查；若未来新增带浮点参数的通用 `call.rt` 且未加专用分支，`abi_emit_generic_rt_args` 会把浮点位写入整数寄存器。当前静态抽查未发现这样的新增可达符号。

5. **aarch64/TLS 与 PGO 运行时行为未实机验证。**  
   本轮只确认相关代码未被这三个提交修改。aarch64 TLS 仍是未来特性缺口；PGO 的实际计数、profile 解析和布局效果需要在允许构建的环境中运行对应测试。

6. **第一轮报告末尾的 C 运行时对象布局仍属跨分区契约。**  
   生成器 10 qword 头、`PaAny` 大小、GC 帧链、`pa_struct_new` 分配对齐和 Win64 大结构体源对象指针来源等，编译器侧公式自洽，但最终一致性由 runtime 分区和 C 头文件/实现验证。
