# 10 backend-asm（汇编文本解析/发射、ALU、排序与元数据）

## 覆盖范围

审计对象限定为 `src/backend/` 下：`analysis.py`、`asm.py`、`emit.py`、`emit_alu.py`、
`emit_fixed.py`、`parse.py`、`parse_meta.py`、`sort.py`。

- **完整通读**：`emit_fixed.py`（1–139）、`parse.py`（全文）、`emit.py`（全文）、
  `parse_meta.py`（全文）。
- **重点通读 + 其余抽样**：`emit_alu.py`（除法/取模常量魔法、浮点转换与取模、
  字符串比较、定宽与无符号分支、`gen_bin/gen_un/gen_cmp` 等）、`analysis.py`
  （机器指令顺序、活跃区间、帧分析、槽位/寄存器分配、`f64_bits`）、`sort.py`
  （introsort、ABI 标签、`dict_tryget`、`anal_raw_bases`、对象真值）、
  `asm.py`（全局/字符串/字段/索引/指针访问、类元数据与重定位、析构与闭包 shim）。
- **为验证契约只读交叉阅读**：`shared/runtime_layout.py`、
  `runtime/rt_api_layout.h`、`backend/o2a.py`、`backend/machine_abi.py`、
  `backend/machine.py`、`backend/func.py`、`driver/irfast.py`、`ir/model.py`、
  `lower/op.py`、`shared/facts.py`、`docs/reference/compatibility.md`。
- **未覆盖**：真正的指令调度器/指令选择优化器主体不在这 8 个文件内
  （`machine_schedule.py`、`o2*.py`、`o2_ra*.py`、`o2_idx*.py` 等）。
  本分区只评估了这 8 个文件中与依赖/副作用相关的**顺序分析、活跃性、
  帧与寄存器归属、原始数据指针别名**逻辑；指令重排本身的安全性需由对应分区确认。
- 工作树中 `src/backend/` 相对 HEAD **无未提交改动**（`git status`/`diff --stat`
  均为空），以下结论针对当前提交内容。

## 发现

### [P2] 缺少 RHS 的 `index.set` 会以 `-1` 进入 use-count/活跃位图（Python 负下标），代码生成却把它当 0

- **位置**：
  - `src/backend/parse.py:374-388`（`val` 默认 `-1`，仅当存在 `" = "` 时解析右值）；
    并行快速解析器同样如此：`src/driver/irfast.py:193-209`（`valu: int = -1`）。
  - 消费侧：`src/backend/analysis.py:44-54`：

    ```python
    for u in ins.uses:
        use_count[u] += 1                 # u == -1 时自增最后一个 vreg 的计数
        if pos < first_use[u]: ...        # 负下标读写最后一个元素
        last_use[u] = pos
        uw: int = u >> 5                 # -1 >> 5 == -1（算术右移）
        um: int = 1 << (u & 31)
        if (db[uw] & um) == 0:
            if ub[uw] == 0:
                active_words[b].append(uw)   # 可能追加 -1 字索引
            ub[uw] = ub[uw] | um
    ```

  - 但操作数发射把 `-1` 明确当作立即数 0：`src/backend/analysis.py:101-102`

    ```python
    def src_mop(f, st, v):
        if v < 0:
            return "$0"
    ```

- **类别**：错误处理 / 边界条件（解析器对“存储指令缺右值”未拒绝，后续分析依赖
  合法 vreg 下标）。
- **证据与调用路径**：`parse_inst` 对 `index.set` / `index.set.unchecked`
  只在找到 `" = "` 时设置 `val`，否则保留哨兵 `-1`，并仍把它作为第三个 use 放入
  `Inst.uses`（`parse.py:384-390`）。`scan_machine_order` 对所有 `ins.uses`
  无 `if u >= 0` 守卫；而 `src_mop` 又约定负数代表 `$0`。于是同一条“缺右值的
  存储”在**代码生成层被解释成写 0**，在**寄存器分配/活跃性/计数层却被当成一个
  真实 vreg（Python 负下标，别名到最后一个 vreg 或最后一个 32 位位图字）**。
  若位图字越界（`u=-1` 对应的 `uw=-1`、`v=w*32+bit` 为负），后续活跃区间构造
  还可能以负索引访问 `live_lo/live_hi` 而抛 `IndexError`，表现为编译器内部崩溃。
- **触发场景**：手工构造或旧版本/损坏的 IR 文本，使 `index.set %b[%i]` 没有
  ` = %v` 后缀（或 `index.set.unchecked` 同理），并被 `parse_ir` 接受。
  正常自举流水线生成的规范 IR 总是带 ` = `（见 `ir/model.py:13` 的格式约定
  “`index.set/field.set place ' = ' after operands`”，且 `lower/ir.py` 的
  `e_index_set` 始终传入 `v`），因此**当前生成器未证实能产生该输入**。
- **影响**：对合法 IR 无影响；对非法/历史 IR，轻则把最后一个 vreg 的使用计数、
  首次/末次使用位置和活跃位图污染（保守地多保留活跃，通常只影响分配质量），
  重则在活跃区间阶段以负下标崩溃。未证实会对合法程序产生错误机器码。
- **修复建议**：二选一或都做——
  1. `scan_machine_order`/`first_use/last_use` 循环对 `u < 0` 直接 `continue`
     （与 `dst>=0` 的守卫对称）；
  2. 解析器在 `index.set` 缺少 ` = ` 时直接 `fail()`，或显式把缺失右值归一为
     零常量 vreg，而不是让 `-1` 同时承担“零立即数”和“非法 vreg”两种语义。
- **置信度**：低。代码层面的负下标与“0 值”双语义确定；但触发需要非规范 IR，
  正常编译路径不可达，且最坏后果（崩溃 vs 分配偏差 vs 错误值）未经构造样本实测。

### [P2] 越界十进制浮点常量（如 `1e999`）在 `f64_bits` 中进入死循环，预期的溢出 `fail()` 不可达

- **位置**：`src/backend/analysis.py:269-314`，关键循环：

  ```python
  v: float = float(txt)          # "1e999" 在本机 Python 3.14 得到 inf（不抛异常）
  ...
  while x >= 2.0:
      x = x / 2.0                # inf/2.0 仍是 inf，永不退出
      e += 1
  ...
  if expf >= 2047:
      fail("float inf/nan constant unsupported: " + txt)   # 第 309-310 行，循环先挂起
  ```

  精确 token 的无穷/NaN 分支在前面已拦截（`nan`/`inf`/`-inf`，272–277 行）。

- **类别**：错误处理缺失 / 健壮性（编译器对非有限十进制文本无限循环，而不是
  干净报错）。
- **证据与调用路径**：已用只读 `python -c` 实测：`float("1e999")` 返回 `inf`
  （`OverflowError` 未发生）。`f64_bits` 由后端解析 `const.float` 文本时调用
  （`parse.py` 的常量解析路径）。对 `1e999`、`-1e999` 这类**科学计数法溢出
  文本**，`while x >= 2.0` 因 `inf/2==inf` 不终止，第 309 行的失败诊断永远
  执行不到。常规前端会在源码期拒绝 `1e999` 字面量，且 IR 序列化对 inf 输出
  规范 token `inf`（走 274 行），所以正常构建不可达；但直接消费手写/转换后
  IR（`--emit-asm`、并行 worker 文本协议等）时可触发编译进程挂死。
- **触发场景**：非规范或外部生成的 IR 含 `const.float 1e999`（负号同理）。
- **影响**：编译器线程/进程长时间无响应（拒绝服务），而非可捕获的编译错误；
  不会生成错误机器码（挂起发生在发射前的位数换算）。
- **修复建议**：在 `float(txt)` 后立即判断 `not math.isfinite(v)`（或在除零/
  指数增长时设置迭代上限），统一走 `fail("float inf/nan constant unsupported")`；
  不要依赖 `expf>=2047` 的后置检查。
- **置信度**：中。循环行为已实测确认；实际触发仍依赖非规范 IR，正常流水线
  不产生该文本，故定为 P2 而非 P1。

## 备注 / 待验证线索

- **已知且已文档化的浮点除零差异（非本分区新发现，避免重复立项）**：
  普通（非 `numeric_protocol`）路径的浮点真除法直接发射 `divsd`
  （`emit_alu.py:786-794`），`%` 走 `fmod` 修正符号（`emit_alu.py:801-827`），
  均无除数为零的显式检查；仓库内也未发现 `feenableexcept`/`SIGFPE` 处理。
  因此 `1.0/0.0`、`1.0%0.0` 得到 `inf/nan` 而非 `ZeroDivisionError`。
  该行为已在 `docs/reference/compatibility.md:209-233` 明确记录为当前差异/
  待定契约，且第 04 路（lower-expr-op）报告已列为 P2。整数路径则都有
  `pa_panic_div0` 守卫（`emit_alu.py:660-665,715-717`、`emit_fixed.py:53-58`）。
  若后续决定改为抛异常，需同时覆盖 `//`、`%` 的浮点路径与 `pa_math_float_*`
  运行时（`lower/op.py:355-364` 仅在 `numeric_protocol` 下把 floor/mod/pow
  转到运行时）。

- **经交叉验证、本分区未发现问题的高风险契约（供主控汇总时排除）**：
  - **对象布局与真值偏移一致**：`shared/runtime_layout.py:20-41` 与
    `runtime/rt_api_layout.h:10-18` 表明 RC 头 32 字节、`rc` 在对象前
    `-16`；str/bytes 为 `pub@0 / len@8 / data@24`（str 的 `pub` 是码点数，
    bytes 的 `pub` 是字节长度），list/dict 等容器长度在 `@0`。因此
    `is_heap_truth_ty`（`o2a.py:3-15`）与 `gen_branch`/`gen_convert_bool`/
    `gen_un_not_heap` 对 `(%rax)` 的零测试，对空 str/bytes/容器都等价正确；
    字符串内容比较用 `8(%rax)` 长度、`24(%rax)` 数据（`emit_alu.py:991-1054`）。
  - **定宽整数符号/零扩展**：`emit_fixed.py:10-31` 用 `movsbq/movzbq`、
    `shl+ sar`（i16）、`movslq`（i32）、`movl`（u32）；类字段与指针元素
    加载按宽度选择 `movsbl/movzbl/movswq/movzwl/movslq/movl`
    （`asm.py:93-107`、`129-136`）。u8/u16/u32 的比较虽用有符号 `setcc`
    （`emit_alu.py:1198`），但操作数已零扩展到 64 位、高位为 0，有/无符号
    条件码结果相同。
  - **立即数编码范围**：常量立即数折叠仅接受 int32 范围
    （`o2.py:354-360`），`gimm_val` 越界保持 `BIG` 并经 `movabsq`/寄存器
    处理；除法魔法数走 `.rodata` 标签 + RIP 相对 `mulq`
    （`emit_alu.py:508-517,547-548,574-575`），不把 64 位魔法数塞进
    `imulq $imm32`。有符号/无符号除法、负除数、floor/mod 余数符号修正
    （`emit_alu.py:519-601,645-700`、`emit_fixed.py:43-80`）推演一致；
    `INT64_MIN/-1` 的处理与 `numeric_protocol` 分支对称。
  - **寄存器别名**：所有 `setcc` 结果都先写 `%al` 再 `movzbq %al,%rax`
    （如 `emit_alu.py:157-177,910-914,1198-1199`），未出现直接把条件码
    写入 `%eax` 的非法编码；浮点 NaN/`-0.0` 比较与取模符号处理
    （`emit_alu.py:179-189,801-827`）逻辑正确。
  - **RIP 相对寻址/段/对齐**：只读数据常量经 `abi_ro_section_begin/end`
    切到 `.rodata/.rdata` 后恢复 `.text`（`win64.py:214-225`；Linux 同名
    实现同构），类元数据 `.align 8`、`.quad` 重定位与符号导出顺序完整
    （`asm.py:434-550`）。本分区未发现段未恢复或对齐错误。
  - **元数据默认值/全局类型解析**：全局行格式为
    `global g<idx> <name> : <type>`，`parse.py:830-845` 从 `toks[4]`
    拼类型、`toks[2]` 取名字是正确的（冒号在 `toks[3]`，与
    `ir/model.py:680-692` 一致）。`OutputPlan.linear_ra` 默认 1，仅在
    `opt2==1` 且设置 `PYADAMAS_NO_RA` 时置 0（`parse_meta.py:38,74-77`），
    非反向逻辑。
  - **字典 try-get 改写是 fail-closed 的**：槽位恢复要求调用后紧跟 branch、
    命中/未命中边的 store/load 形状与类型完全匹配，多候选或形状不符都
    `fail()`（`sort.py:667-819`），不会静默选错输出槽；`pa_dict_try_get`
    第三参数为输出槽地址（`sort.py:822-843`）。
  - **原始数据指针别名保守**：`anal_raw_bases` 仅认可“`list[...]` 的
    `field.get +16` → 同类型槽 store → 全函数唯一 load”的链，任何额外
    store 都置 `bad`（`sort.py:1090-1137`），消费侧 `func.py:149`、
    `o2_idx.py:326-371` 还会按标签/原始基址再判断；未发现可导致漏 RC 或
    越界的宽松别名。

- **跨模块待验证（超出本分区文件，未下结论）**：
  - `src/backend/o2*.py` 中的指令调度、块布局与寄存器分配（尤其
    `o2_ra*.py` 的调用者保存寄存器、`o2_layout.py` 的热块重排）是否在
    有副作用指令（调用、`index.set`、`field.set`、GC 写屏障）之间保持
    顺序；本分区只确认了 `analysis.py` 的 use-def/liveness 与
    `analyze_frame` 把所有 `call.rt/call` 的出参区计入栈帧
    （`analysis.py:946-960`）。
  - `parse_meta.py` 从源码推断隐式字段顺序（`imp_src_external` 对
    字符串/注释中的 `.name =` 文本不做词法排除）可能影响自举期的字段
    排序提示；但用户类字段偏移最终以 IR 类行为准，且 `build_class_meta`
    对字段数/顺序/类型做了大量 `fail()` 校验（`asm.py:206-432`）。是否存在
    可触发的真实布局错位，需要结合 lower 字段排序与自举 golden 比对确认。
  - `src/driver/native.py` 另有一套独立的整数除法/溢出发射（约
    275–315 行），其零除/溢出处理与后端 `emit_alu.py` 同构；若该路径仍在
    生产使用，建议由负责 driver 的分区一并核对。
