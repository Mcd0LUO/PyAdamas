# 94 — R40 结果：⭐ stage1-frontend 达成（5/5 层被 pa 编译器接受）；L5 全编译器拼接基线 100%、缺口降到 7 项；stage2 确定性审计与 harness 就绪（2026-12-11）

> 四轨：① stage1-frontend 完成——L4_typecheck 被 pa 编译器接受（accepted 5/5），tokens 739/739、ast 734/734、check 739/739 + check_diff 872/872；② stage1-full 预研——L5 = 整个编译器 26784 行拼接，stage0 基线 tokens/ast/check 100%，pa 编译器首错 class decorator，缺口链 7 项；③ stage2 fixed-point 就绪——确定性审计 19 条 + harness bootstrap_fixedpoint2.sh（selftest 5/5，未就绪 fail-closed exit 3）；④ queue_sim RA 协同（进行中）。

## 0. 闸门

- full：suite 808/0、difftest 738/0、bench-12x4 48/48、win64、mn_skeleton、cache_key、check_size（含文档数字）全绿。
- 自举 harness：canonical 318/318（340,411 行 asm）、e2e 36/36+负例 25/25、io e2e 10/10（canonical 10/10）、ast 734/734、check 872/872。
- 本轮无 runtime/C++ 改动（l4split 仅 selfhost；l5prep/stage2prep 仅 tools/docs）→ 按 AGENTS §3/§4 未跑 ASan。

## 1. ⭐ stage1-frontend 达成（accepted 5/5）

tools/selfhost_stage1_frontend.sh 最终报告：pa_compiler canonical 分层接受 5/5；stage1-frontend（L4_typecheck）达成 = 是。

| 层 | 规模 | 接受 | 钩子对拍 |
|---|---|---|---|
| L0_lexer | 1001 行 | ✅ | tokens 739/739 vs stage0 |
| L1_parser | 2967 行 | ✅ | ast_raw 739/739（语义 681 同 + 53 预期差异） |
| L2_frontend | 4761 行 | ✅ | ast 734/734 |
| L3_full | 5756 行 | ✅ | tokens 739/739 + ast 734/734 |
| L4_typecheck | 9160 行 | ✅ | check 739/739；check_diff 872/872（100%） |

L4 解锁（l4split）：
- str.split 进 canonical（SplitWs=8/SplitSep=9/SplitWsMax=40；返回 list[str]；常量创建顺序按 stage0 -O0 recv→sep→maxsplit→op→a2；结果 pa_rc_temp 借用口径）
- str(异常值) → pa_exc_value_str + rc_temp（asm GENERIC_RTS）
- typecheck.py latent bug 修复：parse_sig 的 di/ki 从未声明（对照 C++ c_parse_sig）→ 补 di: int = 0 / ki: int = 0
- 负结论修正：L4 缺口不止 str.split 一个——依次还有 augassign to unknown name di 与 str() on Exception，三处修完一次通过。

里程碑意义：pyadamas 编译器（pa 实现）已经能编译自己的全部前端/类型检查源码（9.2k 行拼接）为可执行文件，并逐字节产出与 C++ stage0 相同的 tokens/ast/check。

## 2. stage1-full 预研：L5 = 整个编译器

- selfhost_splice.py 新增 L5_full 层（26784 行 = lexer+parser+desugar+typecheck+lower 三段+asm 四段+pa_compiler 驱动），driver 多模（tokens/ast/check/ir/canonical/native）。
- L5 基线 100%（stage0 编 L5）：构建 5.8s；tokens 739/739、ast 734/734、check 739/739；L5 canonical 基线 316/316 accepted + IR/asm 逐字节。
- pa 编译器对 L5 的首错 = class decorator（@dataclass）——类/模块级预扫描先于函数体，不是 R39 预期的 str.split。
- 缺口推进链（8 轮 bypass 实测，合并 l4split 后 7 项）：class decorator → 隐式字段 UMap.buckets（局部名）→ UMap.before（一元负）→ UMap.next_resize（局部名）→ import time → .split（已修）→ 下标 AugAssign（38 处）→ 重名 def u_utf8。
- tools/selfhost_l5_gaps.py：11 只最小 repro + 期望 IR 形态 + 静态普查。

## 3. stage2 fixed-point 预研（确定性审计 + harness）

- 新增 tools/bootstrap_fixedpoint2.sh（883 行）：stage1 → P1 → stage2(as+cc P1) → P2 → stage3；主口径 P1==P2 逐字节，次口径 stage2==stage3 二进制；readiness 三态（accepted/blocked/broken）；首差行/section/函数/hunks 定位 + diff.patch；--selftest 5/5 通过；真实链 exit 3（未就绪 fail-closed）。
- 确定性审计 19 条（每条有 文件:行 证据与「是否影响产物」判定）：关键实测——30/30 跨进程 asm 相同、冷缓存 10/10、多模块两次/并行 708 行相同、JOBS=1 vs 8 相同、abs/rel 路径相同；同内容异路径仅 10 行差（3 处路径 + 2 处 str hash）；NO_RA=1 → 28 行差（环境敏感）；cc 直编 .s 两次差 6B（临时 .o 名进 .symtab）→ 固定路径 as+cc 后相同。
- 风险清单：① 源路径是产物真实输入（__file__/.Ldbfile/FNV hash）→ fixed point 必须两代编译同一绝对路径；② libstdc++ unordered_map 迭代序是 canonical 对拍隐含契约（selfhost UMap 已显式复刻）；③ 诊断顺序/多模块接口未纳入主判据；④ L5 未通时后续分支仅 selftest 覆盖。
- 负结论：stage2 可信判据只能是 P1 vs P2 + 行为语料，不能用「stage1 产物 vs stage0 asm」（那会把 stage2 永久耦合 C++ 实现细节）。

## 4. 下一步（R41）

1. stage1-full（L5 接受）：按缺口链顺序补 7 项——@dataclass 类装饰器、隐式字段局部名/一元负推断、import time、下标 AugAssign（38 处）、重名 def u_utf8 → L5 被接受 + tokens/ast/check/IR/asm 对拍。
2. stage2 fixed-point：L5 落地后 bootstrap_fixedpoint2.sh --amalgam 直接验收 P1==P2；先解决「源路径入产物」的绝对路径约束。
3. queue_sim RA 协同（E1 重测）；JCC δ 管线；typecheck.py 拆段。
