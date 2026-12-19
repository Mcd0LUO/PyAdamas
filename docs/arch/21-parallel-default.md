# 21 — 并行模式默认化评估（P4 轮，2026-12-09）

> 结论先行（本节写于实施前；实施见 §7）：① `PYADAMAS_JOBS` 代码默认当时仍是串行（未设 = 1）。本机实测：多模块程序开并行（`JOBS=8`）墙钟 **−25%~−73%**（flat128 3.7×、heavy32 3.0×、真实小项目 1.25–1.40×），单文件/单模块程序**零收益也零损失**（±5% 噪声内），且 4 种模式产物逐字节相同 —— 建议把并行默认打开（jobs = min(8, 可用核数)）。
> ② 在并行已开的前提下，建议把 `PYADAMAS_JOBS_CODEGEN=1` 作为默认调度：heavy 类语料再 **−32%~−33%**、flat128 **−4%~−5%**、真实小项目持平至略好、单文件持平；代价是峰值 RSS **+25%~30%**，失败路径诊断条数放大（但仍确定、干净 join）。
> ③ `PYADAMAS_JOBS_EMIT=2` **暂不建议默认**：相对 `JOBS_CODEGEN` 实测只快 1.5%~4%（真实小项目在噪声带内），但峰值 RSS 再 +15%、失败构建多一轮串行重做（131→306ms）、且模式位已进 `toolchain_id`（换默认会让模块缓存全量失效一次）。保持 opt-in，等真实大项目语料。
> 本轮**只测量 + 报告**：不改任何默认值、不改 CHANGELOG、不动编译器源码（落地区见 §7）。

## 0. 口径（可复现的前提）

- **机器**：`nproc=48`（宿主 2×24 核 Xeon Gold 6252 @2.10GHz / 96 HT，cgroup 限 48 核），123 GiB RAM。
- **负载**：测量期间 `loadavg` 在 **4.9 ~ 25** 间波动（同机常驻后台 Java 进程 ~690% CPU）。因此所有跑分采用**四模式交替**（每 rep 内顺序正反交替）、每格 ≥7 rep，报**中位数/最小值**；两组独立运行（7 rep 与 9 rep）互验相对结论。
- **编译器**：主树预编译 `build/lead/pyadamas` 0.952（基线 commit `94d3bbbc`，未构建、未修改）。
- **冷构建**：每次 `build --rebuild`（模块缓存 + 整程序 progcache 均绕过），即「全新构建」口径；热缓存另测（§6）。
- **计时**：`date +%s%N` 包住 `env … pyadamas build …`（/usr/bin/time 自身开销 <2ms，四模式同构）；峰值内存取 `/usr/bin/time -f %M`（Maximum resident set size）。
- **一致性**：每次测量后 `cmp` 四模式 ELF 产物 + 逐字节比较运行 stdout/rc。
- **四模式**：`JOBS=1`（串行）、`JOBS=8`（默认并行子集：front/emit 串行、仅 as/落盘并行）、`JOBS=8+CODEGEN=1`（lower 串行、codegen+as 流水）、`JOBS=8+EMIT=2`（front 串行、lower/codegen/as 重叠流水）。`JOBS` 上限 8（代码 clamp）。

## 1. 语料（4 类，均在 /tmp 现造；仓库内无现成大项目语料）

| 类别 | 语料 | 模块数 | 源码行 | 形状 |
|---|---|---|---|---|
| ① 真实多模块 | tests/modules/packages | 4 | 30 | 包 `app`（`__init__`/util/helper）+ main |
| ① 真实多模块 | tests/modules/inherit_import | 3 | 146 | 多继承跨模块（lib/lib2/main） |
| ① 真实多模块 | tests/modules/import_basic | 5 | 42 | 包 + 平铺导入混合 |
| ① 真实多模块 | tests/modules/cross_class | 4 | 87 | 跨模块类继承/多态 |
| ② 单文件基准 | bench/compare/matmul.py | 1 | 31 | 120×120 整数矩阵乘 |
| ② 单文件基准 | bench/compare/binary_trees.py | 1 | 24 | 树分配/遍历 |
| ② 单文件基准 | bench/compare/fannkuch.py | 1 | 61 | 排列计数 |
| ③ 合成多模块 | heavy32 | 33 | 8865 | 32 模块 ×（12 类×2 方法 + 12 函数），自包含 |
| ③ 合成多模块 | heavy32i | 34 | 8931 | 同 heavy32 形状，每模块 `from base import apply`（重 import） |
| ④ 小模块多量 | flat128 | 129 | 2433 | 128 个自包含模块 ×（1 类 2 方法 + 2 函数），main 全部 import |

- ①② 直接复制仓库现成程序/基准文件；③④ 用 /tmp 脚本生成（形状与 P2-B/P3 口径同源，但函数体强度按本次重新标定：heavy32 `JOBS=8` ≈ 600ms，P3 为 532ms，属同量级不同形状，**只做模式间横向比较，不与 P3 绝对值逐毫秒对齐**）。
- 说明：`import json/re/...` 走 stdlib `.cpya`/`.pysig`，**不产生多模块编译单元**（`deps` 只列 `__main__`），因此「stdlib 多模块导入程序」无法作为并行语料；这是口径事实，不是缺陷（见 §9）。

## 2. 主数据：墙钟中位数/最小值（ms，9 rep，交替）

| 语料 | JOBS=1 | JOBS=8 | +CODEGEN=1 | +EMIT=2 |
|---|---|---|---|---|
| real_packages | 135.2 / 121.8 | 101.9 / 89.8 | 106.4 / 100.9 | 102.2 / 92.6 |
| real_inherit_import | 153.0 / 127.0 | 120.2 / 102.7 | 119.4 / 110.1 | 114.1 / 100.6 |
| real_import_basic | 137.5 / 134.5 | 98.0 / 96.1 | 96.5 / 92.6 | 96.5 / 89.4 |
| real_cross_class | 143.9 / 127.5 | 108.5 / 95.8 | 110.8 / 93.6 | 99.5 / 91.1 |
| single_matmul | 105.8 / 92.0 | 107.3 / 99.3 | 108.1 / 93.0 | 107.8 / 94.7 |
| single_binary_trees | 99.4 / 78.7 | 102.6 / 87.8 | 108.2 / 91.4 | 102.2 / 90.7 |
| single_fannkuch | 104.9 / 97.9 | 106.1 / 91.9 | 103.4 / 94.3 | 109.1 / 89.4 |
| heavy32 | 1774.7 / 1713.9 | 600.5 / 570.0 | 399.5 / 381.0 | 387.5 / 356.4 |
| heavy32i | 1793.2 / 1762.5 | 578.0 / 558.8 | 392.8 / 383.2 | 387.1 / 373.6 |
| flat128 | 2005.2 / 1951.4 | 545.4 / 499.9 | 517.4 / 479.3 | 496.1 / 479.6 |

相对 `JOBS=8` 的变化（中位数；正=更慢）：

| 语料 | JOBS=1 vs 8 | +CODEGEN vs 8 | +EMIT2 vs 8 |
|---|---|---|---|
| real_packages | +32.6% | +4.3% | +0.3% |
| real_inherit_import | +27.3% | −0.7% | −5.1% |
| real_import_basic | +40.3% | −1.5% | −1.6% |
| real_cross_class | +32.6% | +2.0% | −8.3% |
| single_matmul | −1.4% | +0.8% | +0.5% |
| single_binary_trees | −3.2% | +5.5% | −0.4% |
| single_fannkuch | −1.1% | −2.5% | +2.8% |
| heavy32 | +195.5% | **−33.5%** | **−35.5%** |
| heavy32i | +210.3% | **−32.0%** | **−33.0%** |
| flat128 | +267.6% | **−5.1%** | **−9.0%** |

- 并行收益 ∝（模块数 × 每模块 emit 成本）；真实小项目模块少、总墙钟 100–150ms 里固定开销（进程启动/链接等）占大头，`JOBS=8` 的 −25%~−29% 主要来自 as/落盘子进程并行，`CODEGEN/EMIT2` 无稳定空间（±5% 噪声）。
- 单文件（`p.order.size()==1`）根本不进并行路径（`build.cpp` 的门是 `p.order.size()>1`），四模式理论同构；实测差异即噪声，验证了「单模块无回归」。
- 两组独立运行（7 rep @ load 6–15 与 9 rep @ load 11–25）相对结论一致：heavy32 CODEGEN −32.1%/−33.5%、EMIT2 −35.4%/−35.5%；flat128 CODEGEN −4.1%/−5.1%、EMIT2 −8.1%/−9.0%。真实小项目 EMIT2 两次分别 −3.7/−2.2/−3.7/−2.5% 与 +0.3/−5.1/−1.6/−8.3%（方向一致、幅度在噪声带）。

## 3. 峰值内存（`Maximum resident set size`，MB，中位数）

| 语料 | JOBS=1 | JOBS=8 | +CODEGEN | +EMIT2 |
|---|---|---|---|---|
| heavy32 | 29.4 | 29.6 | 37.0 | 43.9 |
| heavy32i | 29.1 | 30.2 | 38.9 | 41.6 |
| flat128 | 24.2 | 27.4 | 27.0 | 23.9 |
| real_packages~cross_class | 14.6–14.7 | 14.6–14.7 | 14.5–14.7 | 14.6–14.8 |
| single_* | 14.4–14.5 | 14.5 | 14.4–14.5 | 14.4–14.5 |

- `JOBS=8` 相对串行几乎不涨（+0~3MB）；`CODEGEN` 涨 +8MB（heavy，+25~30%）；`EMIT2` 涨到 42–44MB（相对 J8 +45~48%，相对 CODEGEN +15%）。在飞 IR 上限由代码钳制（`2*jobs`），jobs≤8 时峰值有界。
- flat128 的 EMIT2 RSS 反而低于 JOBS=8（23.9 vs 27.4MB，两轮独立运行一致），推断与小模块流水线不保留整段 IR 峰值有关，未深究；不改变 heavy 类结论。
- 绝对值都在 44MB 以内，默认化的内存风险主要对「超大模块 + 8 jobs」组合，需按 `jobs` 上限评估；当前代码 clamp 8。

## 4. 失败路径（退出码 / 诊断顺序 / 错误数量 / 干净 join）

### 4.1 front 阶段错误（语法错、类型错、入口 main 语法错）

| 场景 | 四模式 rc | stderr | 错误数量/顺序 |
|---|---|---|---|
| 依赖模块 `mod_d.py` 语法错（p.order 第 4 个） | 全部 1 | 四模式 **逐字节相同**（md5 一致，3 rep 稳定） | 1 条，停在 p.order 首个坏模块，后续模块不报 |
| 依赖模块 `undefined_zzz` + 另一模块类型错 | 全部 1 | 四模式 **逐字节相同** | 只报 p.order 更早的 `mod_b`（串行语义：遇到首个失败模块即停） |
| `main.py` 语法错（p.order 末尾） | 全部 1 | 四模式 **逐字节相同** | 1 条；不因并行而改变 |

- 结论：**front 阶段诊断与串行路径完全一致**（并行模式的 front 本来就是 p.order 串行；worker 诊断按 p.order 缓冲后统一输出）。语法/类型错误用户无可感差异。

### 4.2 worker 阶段错误（注入 as 失败：`PYADAMAS_CC_FLAGS=--definitely-not-a-flag`，flat128 128 模块）

| 模式 | rc | stderr 行数 | as 失败次数 | 模块级 `assembler failed` | 3 rep md5 | 墙钟 |
|---|---|---|---|---|---|---|
| JOBS=1 | 1 | 2 | 1 | 1 | 稳定 | ~77ms |
| JOBS=8 | 1 | 16 | 8 | 8 | 稳定 | ~246ms |
| JOBS=8+CODEGEN | 1 | 32 | 16 | 16 | 稳定 | ~131ms |
| JOBS=8+EMIT2 | 1 | 24 | 16 | 8 | 稳定 | ~306ms |

- **干净 join**：四模式都等全部 worker 收工后退出（无 hang、无 signal、无 abort/core），rc 恒 1；重复 3 次 stderr md5 **完全一致**（pya 的模块诊断按 p.order 缓冲后统一输出，不随线程完成顺序抖动；`as` 子进程自身的 cc stderr 由子进程直接写，行数也稳定）。
- **差异**：并行模式会报告该批次 in-flight 的多个模块错误（8 或 16 条），而串行只报 1 条；EMIT2 在 phase1/2 出现真实错误后会**整程序回退串行重做**（`-v` 可见 `note: PYADAMAS_JOBS_EMIT=2 fallback to serial front/emit`），失败构建因此从 ~131ms 变 ~306ms（约 2.3×），且 stderr 里能看到失败尝试 + 重做后的诊断。
- 结论：错误**语义**（rc、首个坏模块、p.order 顺序）不变；变化的是**噪音条数**和 EMIT2 的失败重做成本。若默认化，需接受「并行 worker 失败时多报 in-flight 批次错误」。

### 4.3 E2 回退触发面

- 60 个 `tests/modules` 程序 + 10 个基准语料，EMIT2 **从未触发回退**（fallback=0；`-v` 复核）。可能原因：P0 修好 `__getattr__` 派发后，原先 `lower:expr:attr-read-fallback` 那类 lower-only needs_dict 写在现有语料不再出现；未逐路径确认。
- 仅在注入 worker 失败时观察到回退（§4.2）。因此「回退频率」在真实代码上仍不可量化（见 §9）。

## 5. 产物一致性（正确性）

- 10 个基准语料 × 4 模式：ELF 产物 `cmp` **逐字节相同**、运行 stdout/rc 全同。
- 全部 60 个 `tests/modules` 多模块程序：`JOBS=1` / `JOBS=8` / `+CODEGEN` / `+EMIT2` 四种产物两两 `cmp` **全部相同**；`+CODEGEN` / `+EMIT2` 的运行输出与 `JOBS=1` 一致；`+EMIT2` 回退 0 次。
- 与设计文档「所有并行模式产物与串行逐字节相同」一致；默认化不改变可复现性（bring-up 侧只需关心耗时/内存）。
- 缓存身份：`JOBS` 与 `JOBS_CODEGEN` **不进** `toolchain_id`（产物相同、可共享模块缓存）；`JOBS_EMIT=2` 把 `emit:2` 折进 `toolchain_id` —— 若将来改默认，会让既有缓存一次性全失效（非正确性问题，需发布说明）。

## 6. 热缓存对照（progcache 命中）

- 对 heavy32/flat128/real_packages，在「先冷构建一次」后重跑（无 `--rebuild`）：progcache 命中，四模式墙钟 15–56ms，**差异在噪声内**（heavy32 40–56ms、flat128 40–58ms、real_packages 15–28ms；`PYADAMAS_PROGCACHE_DEBUG=1` 确认 hit）。
- 含义：并行默认化只影响**冷构建**（首次构建/改源码后的构建）；日常增量/缓存命中路径不受影响，回归面小。

## 7. 建议（默认值提案，本轮不实施）

1. **并行默认开**：`PYADAMAS_JOBS` 未设时取 `min(8, max(1, 硬件并发数))`（保留 `=0/1` 显式串行、`=N` 覆盖；代码已 clamp ≤8）。理由：多模块 1.25–3.7× 不可忽略，单文件/单模块零损失，产物字节相同，热缓存路径无关。**风险最低、收益最大的一步。**
2. **默认调度选 `JOBS_CODEGEN`**：并行开时默认走「lower 串行 + codegen/as 流水」。理由：heavy 类语料 −32%~−33%、flat128 −4%~−5%、真实小项目不亏；RSS 仅 +8MB（~37MB 峰值）；不进缓存键（无一次性失效）；失败路径仍确定、干净 join。保留 `PYADAMAS_JOBS_CODEGEN=0` 关闭。
3. **`JOBS_EMIT=2` 保持 opt-in**：收益相对 CODEGEN 只有 1.5%~4%（heavy/flat），真实语料与单文件在噪声内；代价是 RSS +15%、失败重做 2.3×、缓存键变更、实现面（冻结/延迟写/fallback）更大。等有真实大项目（≥10 模块、每模块 emit ≥2ms）复测再议。
4. **阈值条件**：模块数 ≤4 或每模块 emit 成本 <1ms 时，CODEGEN 的额外收益可忽略（本报告真实小项目即此档），此时只需 JOBS 默认并行；`p.order.size()==1` 自动走串行，无需特判。

## 8. 风险 / 未验证 / 负结论

- **风险·失败诊断噪音**：默认 CODEGEN 后，`as`/codegen 阶段的 worker 失败会在一条命令里报 8–16 条 in-flight 模块错误（顺序确定）而不是 1 条；CI 日志/告警规则若按条数断言需适配。
- **风险·内存**：heavy 类 +8MB（CODEGEN）；超大单模块（如 1000 函数）在 8 jobs 下的 IR 峰值未实测，代码上限 `2*jobs` 提供兜底。
- **风险·核数外推**：本机 48 可用核、jobs 上限 8。2–4 核机器上并行收益会明显缩小（as 并发仍有效），建议默认 `min(8, hw)` 并在真机复测；单核/受限容器应显式 `PYADAMAS_JOBS=1`。
- **风险·机器负载**：测量期间 loadavg 5–25（常驻 Java），绝对数字有 ±5%~10% 漂移；相对结论经两组独立运行互验，但换机必须重拍。
- **未验证**：① 真实大项目（仓库最大 `tests/modules` 程序仅 4 模块/146 行，业务级项目缺席）；② `JOBS>8`（代码 clamp 8）、64+ 核外推；③ `-O0/-O3`、ASan、Win64 target 下的并行默认化；④ EMIT2 回退在真实 `__getattr__`/跨模块 setattr 代码上的频率（现有语料 0 触发，只验证了注入失败时的回退路径）；⑤ 默认 CODEGEN 后的全闸门（difftest/全线 asm 逐字节）需按 P4 验收流程由 lead 跑。
- **负结论（记档）**：`JOBS_EMIT=2` 在真实小项目与单文件上**没有可测收益**（噪声带内），且失败构建成本翻倍；不建议本轮默认。CPU 总量口径不可靠：`/usr/bin/time` 的 user+sys 在并行模式疑似少记 worker 线程收割的 `as` 子进程（J8 1.38s < J1 1.74s，而 strace 显示四模式子进程数相同：33×as + 34×sh + 1×ld），故 CPU 数字只作参考、不作默认化判据。

## 9. 复现

```bash
BIN=/src/luo-proj/pyadamas/build/lead/pyadamas
# 冷构建四模式（交替、取中位数/最小值；--rebuild 同时绕过模块缓存与 progcache）
for spec in "1:PYADAMAS_JOBS=1" "8:PYADAMAS_JOBS=8" \
            "8C:PYADAMAS_JOBS=8 PYADAMAS_JOBS_CODEGEN=1" \
            "8E:PYADAMAS_JOBS=8 PYADAMAS_JOBS_EMIT=2"; do
  key=${spec%%:*}; envs=${spec#*:}
  /usr/bin/time -f "$key %e %M" env $envs "$BIN" build --rebuild -o /tmp/prog_$key main.py
done
cmp /tmp/prog_1 /tmp/prog_8 && cmp /tmp/prog_1 /tmp/prog_8C \
  && cmp /tmp/prog_1 /tmp/prog_8E && echo "products byte-identical"
```

- 合成语料形状（/tmp 生成，未进仓）：`flat128` = 128 个自包含模块（1 类 2 方法 + 2 函数）+ main 全量 import；`heavy32` = 32 模块 ×（12 类 ×2 方法 + 12 函数）自包含；`heavy32i` = 同形状但每模块 `from base import apply`。
- 失败路径注入：`PYADAMAS_CC_FLAGS=--definitely-not-a-flag` 让每次 `as` 失败，即可观察 worker 失败的 join/诊断确定性；`-v` 可看到 EMIT2 的回退 note。
- 数据文件（TSV 原始记录、7/9 rep 两轮、失败矩阵）在测量机 `/tmp/p5bench/`，未进仓；本报告表格即汇总结果。

## 10. 附：与 P3 数字的关系

- P3（20-p3-results.md）用「min-of-3、未说明机器负载」口径：heavy32 `JOBS=8` 532ms、CODEGEN 388ms、EMIT2 379ms；本次 9-rep 中位数 600/400/388ms，趋势一致（CODEGEN −33%、EMIT2 −35%），绝对值差异来自语料函数体强度不同 + 负载。flat128 差异更大（P3 280ms vs 本次 545ms）：本次每模块是「1 类 2 方法 + 2 个函数（其一含 8 次循环）」约 19 行，P3 描述为「每模块 1 类 2 函数」，而 128 模块的固定开销（as/落盘/调度）在两种形状下都占大头，故只作模式间横向比较。
- 本报告补齐 P3 §6 的「下一步 3」：真实项目口径、失败路径、峰值内存 —— 但仓库内真实语料规模上限有限（见 §8），默认化前的最终验收仍建议 lead 在业务项目上复测一轮。

## 11. 附：语料生成与测量脚本（自包含，可复现）

`/tmp/p5bench/gen.py` 的核心（真实语料直接 `cp -r tests/modules/<name>`，单文件语料把 `bench/compare/*.py` 复制成 `main.py`）。与实拍版相比此处为紧凑排版（少若干空行），AST/IR 等价、不影响计时结论：

```python
import os, shutil
R = "/tmp/p5bench/corpus"
def wr(p, s):
    os.makedirs(os.path.dirname(p), exist_ok=True); open(p, "w").write(s)

# ④ flat128：128 个自包含模块（1 类 2 方法 + 2 函数），main 全量 import
d = R + "/flat128"; shutil.rmtree(d, ignore_errors=True)
imp, call = [], []
for i in range(128):
    n = "m%03d" % i
    wr("%s/%s.py" % (d, n), ("class C%d:\n    x: int\n    def __init__(self, x: int) -> None:\n"
        "        self.x = x\n    def get(self) -> int:\n        return self.x + %d\n\n"
        "def f%d(a: int, b: int) -> int:\n    return a * 2 + b + %d\n\n"
        "def g%d(n: int) -> int:\n    s: int = 0\n    for k in range(n):\n        s = s + k\n    return s\n"
        % (i, i, i, i, i)))
    imp.append("from %s import f%d, g%d, C%d" % (n, i, i, i))
    call.append("print(f%d(1, 2) + g%d(5) + C%d(3).get())" % (i, i, i))
wr(d + "/main.py", "\n".join(imp + [""] + call) + "\n")

# ③ heavy32 / heavy32i：32 模块 ×（12 类 ×2 方法 + 12 函数）；i 变体每模块 import base
def heavy(name, imported):
    d = R + "/" + name; shutil.rmtree(d, ignore_errors=True)
    if imported: wr(d + "/base.py", "def apply(x: int) -> int:\n    return x + 1\n")
    imp, call = [], []
    for i in range(32):
        n = "h%02d" % i; p = "H%02d" % i; out = []
        if imported: out.append("from base import apply\n")
        for c in range(12):
            out.append("class %sC%d:\n    v: int\n    def __init__(self, v: int) -> None:\n"
                "        self.v = v\n    def add(self, a: int) -> int:\n"
                "        return self.v + a + %d + %d\n    def acc(self, n: int) -> int:\n"
                "        s: int = self.v\n        for k in range(n):\n            s = s + k * 3\n"
                "        return s\n" % (p, c, i, c))
        for f in range(12):
            out.append("def %sf%d(a: int, b: int) -> int:\n    s: int = a + b\n"
                "    for k in range(8):\n        s = s + (a * k) // (b + 1)\n"
                "    if s > 100:\n        s = s - 7\n    return s + %d\n" % (p, f, f))
        wr("%s/%s.py" % (d, n), "\n".join(out))
        imp.append("import " + n); call.append("print(%s.%sf0(1, 2))" % (n, p))
    wr(d + "/main.py", "\n".join(imp + [""] + call) + "\n")

heavy("heavy32", False); heavy("heavy32i", True)
```

测量循环（四模式交替、每格 9 rep；RSS 用 `/usr/bin/time -f %M`，本报告墙钟用 `date +%s%N` 包住同一命令）：

```bash
BIN=/src/luo-proj/pyadamas/build/lead/pyadamas
for c in flat128 heavy32 heavy32i real_packages real_inherit_import real_import_basic \
         real_cross_class single_matmul single_binary_trees single_fannkuch; do
  cd /tmp/p5bench/corpus/$c
  for rep in $(seq 1 9); do
    for m in 1 8 8C 8E; do
      case $m in
        1)  E="PYADAMAS_JOBS=1";;
        8)  E="PYADAMAS_JOBS=8";;
        8C) E="PYADAMAS_JOBS=8 PYADAMAS_JOBS_CODEGEN=1";;
        8E) E="PYADAMAS_JOBS=8 PYADAMAS_JOBS_EMIT=2";;
      esac
      env $E /usr/bin/time -f "$c $m %e %M" "$BIN" build --rebuild -o /tmp/p5bench/x main.py
    done
  done
done
```
## 7. 落地（P4 收尾，2026-12-09）

本报告的 ①② 建议已实施：

- `PYADAMAS_JOBS` 未设时默认 **`min(8, hardware_concurrency())`**；显式 `0/1` 仍串行，`N` 覆盖（clamp ≤8）。
- `PYADAMAS_JOBS_CODEGEN` 默认 **开**（仅在 `JOBS>1` 时生效）；`=0` 关闭。
- 两者都不进缓存键（只改调度），旧缓存不失效。

同机验证（默认 unset vs 显式串行）：

| 语料 | 默认（auto） | `JOBS=1` | 产物 |
|---|---|---|---|
| heavy32i（32 模块×100 函数） | **386 ms** | 1651 ms | 逐字节相同 |
| 单文件 `01_basics.py` | 正常 | 正常 | 相同 |

默认闸门回归：suite 749/0、difftest 682/0 全绿。
