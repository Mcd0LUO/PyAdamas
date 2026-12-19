# 67 — R26 strbuild4：join/append 所有权融合（str_build Ir −4.8%、墙钟 −9.9%、pa/Go 1.88→~1.69）

> 主题：str_build 1.88× 的剩余部分（transform_2 164.5M 之后主要在 join / 列表析构 / RC）。
> 结论：新增 `PYADAMAS_STR_JOIN_OWN`（-O2 起默认开，=0 逐字节回退）：把
> `parts = []; …append…; "".join(parts)` 的 join 换成 `StrOp::JoinOwn(44)`，
> 运行期把「填充 + 元素释放」合成一趟再按空表销毁 —— 省掉 list_destroy 的
> 第二趟逐元素扫描（slice_fast 48.4M → ~0）。**Ir −4.8%，墙钟 −9.9%，
> pa/Go 1.88→~1.69（达到 <1.7 目标）**；12 基准只有 fasta asm 变化（Ir +54、
> 墙钟 A/B 0.98/1.00，不回退）。

## 0. 闸门（私有构建 build/priv，未碰 build/lead）

- 全量 suite **804/0**（exit 0）；difftest **734/0**（-O0 vs -O2 差分，正好覆盖
  「融合关 / 融合开」两种产物）。
- `-O0` 产物与基线逐字节相同；`PYADAMAS_STR_JOIN_OWN=0` 的 `-O2` 产物与基线
  逐字节相同（str_build、fasta 实测 cmp）。
- ASan（-O2，私有 rt_asan.o）：str_build、fasta、304_borrow、str_const_cmp、
  vect_slp_components 全 rc=0、无报告。
- 12 基准 + realistic 6 里**只有 fasta 与 str_build 的 asm 变化**，其余逐字节相同。

## 1. 改动

- `src/ir/ops.h`：`StrOp::JoinOwn(44)`（追加，不移动既有操作码）。
- `src/lower/list_suffix.cpp` 新 pass `str_join_own_refine`（在
  `finalize_borrow_slots` 里最先跑）：找到 `CallRt pa_str_method(sep, 10, load.slot L)`
  且同块最近一处 `load.slot L; rc_dec`，在以下 fail-closed 条件下把 op 常量
  原地改成 44 并删掉出口的 load+dec：
  ① L 是 owned local list 槽；② L 全函数恰两次 StoreSlot（初始化 + 出口清零，
  位置分别在 join load 之前 / 释放之后）；③ join 的 load 到释放之间无 StoreSlot L；
  ④ 初始化之后所有 `load.slot L` 的消费白名单 = list.append 接收者 / 本次 join /
  本次释放 dec（列表不逃逸 ⇒ 运行期 rc==1）；⑤ op 常量 vreg 只被这次调用使用。
- `runtime/rt_str.c`：新 `sm_join_owned`（文件尾部，避免移位其它运行期函数）
  + `pa_str_method` case 44。语义 = join(parts) 后 `pa_rc_dec(parts)`；快路径
  （空分隔符 + 全单字节 + elem_kind==1 + rc==1 + 元素全 immortal + 非 atomic RC）
  填充与元素释放一趟、置 `parts->len = 0` 后按空表销毁；任一条件不满足退回
  通用 join + 普通 dec。
- 开关：`PYADAMAS_STR_JOIN_OWN`（默认 `opt_level >= 2`；=0 关）；进
  `tools/config_registry.def`、build_cache 环境指纹、module manifest 行
  `strjoinown`。

## 2. 实测（callgrind Ir / pin-min A/B）

- str_build Ir **568,244,695 → 540,920,710（−27.32M，−4.81%）**。
  - `pa_rc_dec_heap_slice_fast` **48.44M → ~2.38M**（列表析构第二趟消失）；
  - `pa_str_method` 78.67M → 95.96M（+17.3M：融合填充多一次逐元素「驻留」检查）；
  - transform_2 164.54M → 163.88M；main 121.11M → 120.45M；其余项不变。
- 墙钟（同核交替 ABBA，11 轮，loadavg 8.6）：base **79.70ms** → new **71.80ms**
  （min，**0.901**）；median 79.88 → 72.65（0.910）。
- realistic 5 轮（loadavg 24，只作方向）：str_build **pa/Go 1.68**（R25 1.88）；
  其余 5 例 0.98 / 1.09 / 1.69 / 0.64 / 0.81（与 R25 一致，无回退）。
- fasta（唯一另一个 asm 变化）：Ir 3,325,694 → 3,325,748（**+54，+0.0016%**）；
  墙钟 A/B min 0.977 / median 0.998；输出一致。

## 3. 残留 / 下一步

- 目标 Ir −10% 未达：剩余大头是**循环本体**（transform_2 163.9M = 41.4 Ir/字符；
  build_line 120.5M）——char 驻留查表 + slot 往返（store.slot→load 4 条/轮）+
  inline append 的 4 项检查。要再下一台阶需要「builder 在寄存器里的循环重构」
  或 store.slot→load 转发 peephole（后者会改热循环码址，需 A/B 填充诊断）。
- 列表 create/destroy 固定成本仍在（rc_alloc_core 28.6M、rc_link+unlink 22.7M、
  list_buf_grow 12.8M、list_buf_get/put 15.6M）：下一步给「只装 str 的 list」
  一种 untracked leaf 形态（kind 语义扩展，需全量审 210 处 elem_kind 读点）。
- 风险：融合快路径改变 list 释放时机（join 内 dec），但列表不逃逸、dec 与
  join 之间无可抛异常指令，语义等价；atomic RC 模式自动跳过融合。
- lead 补跑：full 闸门 + **全量 ASan**（runtime RC/释放路径改动）+ 12 基准 pin。
