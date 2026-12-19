# 150 — R63 结果：M4 93.7%、覆盖 362/748（48.4%）、M2 100%、T5 PASS（2026-12-12）

> R63 一批 6 个小任务并行（<40min/个，提交即合），全部合并；含 R62 中止的 B02 拆分为 2 小轨重做。

## 0. 总闸门（master `e325c333`，T5 全绿）

| 项 | R62 末 | **R63 末** |
|---|---|---|
| **M2**（pa pipe IR == stage0 -O2 IR） | 100% | **100%（572/572）** |
| **M4**（pa -O2 asm == stage0 -O2 asm） | 81.8%（468/572） | **93.7%（536/572）** |
| **corpus accepted** | 348/748（46.5%） | **362/748（48.4%）**；IR 逐字节 305、asm 299（57 例 IR 差，多为新接受例的既有类型洞/记账债） |
| **canonical** | 572/572 | **572/572**（IR+asm 逐字节，674,736 行 asm） |
| stage2 fixed-point | PASS | **PASS**（P1==P2、stage2==stage3、行为等价 46/48） |
| **T5**（五 lane 并行） | PASS | **PASS**（墙钟 4:13；fixedpoint 3:46） |

## 1. M4：81.8% → 93.7%

| 子轨 | 内容 | 局部增量 |
|---|---|---|
| append 内联 | `asm_o2_append.py`：`inline_containers.cpp gen_append_inline` 的 ListAppend 分支（容量/增量标记/kind 守卫 + `data[len++]=v` 快路径 + 慢路径回落） | 468→510（+42） |
| 浮点槽提升 | `asm_o2_fpslot.py`：`regalloc_scan.cpp hot_fp` + `regalloc.cpp` 的 fp 掩码/liveness/spill/reload + 逐指令 live-after 掩码 | 468→488（+20） |
| RA/cfi | 帧记录 owned 清单按 lower 静态 `slot_owned` 池重建、2 的幂除/模就地算、交换律 Bin 换序就地算 | +5（且修 2 例语义差） |
| **合轨实测** | 三轨叠加 | **536/572（93.7%）** |

- 剩余 36 例首差族：caller-saved 变量池（RA_CALLER，需移植 `regalloc_temp.cpp:560-770` ≈200 行）、向量化 3、入口剥离 3、inline 追加槽 owned 标记（IR 不可见，需 opt_inline 旁路）、浮点/槽偏移若干。
- 新增 `tools/selfhost_o2_asm_match.py` 已成为 M4 逐例对拍标准工具（热态 1.4s）。

## 2. T-COV：348 → 362（+14）

| 轨 | 内容 | accepted 增量 |
|---|---|---|
| 定宽整数（B02 拆分） | `lower_fixed.py`/`asm_emit_fixed.py`：i8/i16/i32/u8/u16/u32/u64 typed literal、算术/移位/比较归一化、`cast_*` 内建、定宽 dict/set 注解 | +3（456_fixedint_pow2、bitops_width IR+asm 逐字节） |
| 类方法 ABI（B12） | `lower_methodargs.py`：方法/构造默认值、kwonly、*args/**kwargs、显式未绑定 `C.m(obj,...)`、ctor 包装类型文本 | +3（201/203 RUN-OK） |
| Optional/typing/assert（B02 拆分） | `lower_assert.py`：assert 降级 + AST dump 口径；Optional 值面分派/`is None` 窄化/模块级 assert 窄化；typing 合成接口表（Any/List/Optional/cast/TYPE_CHECKING）；Callable→func | +8（5 例 IR+asm 逐字节） |

## 3. 冻结进度（对照 149/上次讨论）

- **① 正确性/自举冻结**：条件全部满足（M2 100%、M3-VERIFIED、canonical 572/572、T5 全绿）→ **重测试可转夜间自动，手动零重跑**（建议已具备执行条件）。
- **② 性能/覆盖冻结**（M4 ≥95–100% + accepted ≥50% + IR 差清零）：M4 现 **93.7%**（差 2–3 点：caller-saved 池/向量化/入口剥离），覆盖 **48.4%**（差 ~13 例到 50%），IR 差 57。预计 **再 1–2 轮**（R64: caller-saved+混合残族+覆盖 2 轨；R65: 收尾/清零）。
- 工程化切换（seed/CI/发布）尚未开始，需单独一轮。

## 4. 流程改进（R62 教训落地）

- 小任务并行（6 个 ≤40min、提交即合、lead 等待期做合并/验收/文档）：本轮从派发到 T5 全绿 ~50 分钟，无整批等待。
- 新提速：`--merge --no-fixedpoint`（中间合并 40s~1min）、micro 1.5s、push 改 SOCKS5 代理（3–5s）。

## 5. 下一步（R64）

1. **M4 收尾**：caller-saved 池（~200 行）+ inline owned 旁路 + 向量化/入口剥离 → ≥97%。
2. **覆盖**：362→≥374（50%）；B12 剩余（bound-method/class-value/隐式字段）、subprocess 面、B10 lambda/推导式等。
3. **质量债**：57 例 IR 差按 138 Top5 清零（rc 记账 → 推断类型 → deque 元素类型）。
4. **工程化准备**：seed 策略/CI/nightly T5 草案。

