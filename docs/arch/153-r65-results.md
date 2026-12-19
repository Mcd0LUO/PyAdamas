# 153 — R65 结果：运行期 P0 批次合入、异常降级对齐、T-SPEED batch、工作树清理（2026-12-13）

> R65 目标：把外部独立工作树里的「运行期 P0 批次」（异常保存作用域/GC 根/unknown 真值/with 异常语义）验证后合入，补齐 selfhost 异常降级对拍，修掉 P0 新用例暴露的 2 个真实 bug；同时做编译器吞吐（T-SPEED）与工作树卫生治理。

## 0. 总闸门（master R65 末，T5 全绿）

| 项 | R64 末 | **R65 末** |
|---|---|---|
| **canonical**（572 例 IR+asm 逐字节） | 572/572（674,749 行） | **572/572（674,961 行）** |
| **suite** | 828 ran ok / 0 | **835 ran ok / 0**（新增 7 个 P0 回归用例） |
| **ASan 全量套件** | — | **RC=0，0 失败** |
| **difftest** | 758 / 0 | **765 / 0 不一致** |
| **自举 fixed-point** | PASS（5,265,863 行） | **PASS（P1==P2 5,266,805 行、stage2==stage3、行为等价 46/48）** |
| 结构预算 | Lowerer 280/280 | **280/280（未放宽；异常轨内联掉 1 个方法）** |
| T5 | PASS | **PASS（10:33；20 闸门全绿）** |

## 1. 运行期 P0 批次（外部工作树交付，lead 验证合入）

来源：`build/runtime-p0-IWKER0yo`（未提交工作树，已归档 `/tmp/archive-r65-worktrees/runtime-p0-IWKER0yo.diff`）；共 28 文件 +695/−154（相对 R63 树）。

- **异常保存作用域重做**（`rt_exc.c`）：`PyAdamasExcSave` 扩为完整作用域（handler/eh_depth/inst/args/root_next），`pa_exc_accept` 进入独立作用域、`pa_exc_done` 回卷、`pa_exc_unwind_handled` 同层展开清理、`pa_exc_mark_saved` 把保存中的异常 payload 标为 GC 根；修「嵌套 except 中抛出新异常后外层裸 raise 目标丢失 / 挂起-恢复异常上下文错乱 / 保存中的异常对象被 GC 误收」。
- **unknown 实例真值**（`rt_class.c`/`rt_format.c`）：`pa_instance_truth`（`__bool__` → `__len__` → 默认真），`pa_truth_unknown` 的 `RC_INSTANCE` 不再恒真。
- **with 异常语义**（`src/lower/stmt_with.cpp`）：`__exit__` 前先 `ExcAccept` 建独立作用域、抑制分支 `ExcDone`、rethrow 分支 `Reraise`。
- **pow 三参 big 类型**（`src/typecheck/builtin.cpp`）：任一参数为 big → 结果 big（此前 `pow(2,3,m_big)` 被标 int，big 指针被当机器整数）。
- **win_shim**：`CMakeLists` glob 补 `win_shim/*.h`；utf8 编解码/dirent 补齐；`tools/check_win64_target.sh` 同步。
- **P0 回归用例**（新增 7）：`big_pow_modulus`、`callback_mixed_regs`(c/cpya/py)、`generator_close_error`、`generator_close_order`、`list_mixed_numeric_eq`、`pending_cleanup_restore`、`pending_nested_restore`；suite 817→**835**。

## 2. 自举异常降级对齐（r65-exc-selfhost）

- `lower_with.py`：with 异常路径补 `pa_exc_accept`（返回 str 直接 rc_dec）、抑制分支 `pa_exc_clear→pa_exc_done`、rethrow `pa_exc_reraise→pa_reraise`、文件对象 landing pad 补 `const.bool(0)+branch` 与 ExcDone 死分支。
- `lower_mod.py`：新增 `gen_exceptional_finally`（零开销 try/finally：ExcAccept + finalbody 期间登记 ExcDone 清理项 + 正常落下裸 `pa_reraise`）。
- `asm_emit.py`：GENERIC_RTS 补 `pa_exc_accept`。
- 效果：canonical 565/572（7 fail）→ **572/572**；fixedpoint P1==P2 5,266,805 行逐字节。
- 负结论：gen_suspend 的 `delegate_gen_slot`（yield-from 委托 close 顺序）selfhost 未建模，canonical 语料无该形态、不影响 572/572。

## 3. P0 新用例暴露的 2 个真实 bug（r65-p0-bugs）

| bug | 根因 | 修法 |
|---|---|---|
| SysV 混合标量回调 ABI（callback_mixed_regs） | 跳板搬运对非浮点实参用位置下标取整数源（C 侧整数/浮点各自计数），且正序搬移会覆盖后续还要用的整数源 | 预计算类别内源下标（gi/fi）+ **逆序**搬到统一约定整型寄存器；Win64/直调路径不动 |
| 混域 list 相等/查找（list_mixed_numeric_eq） | float 常量盒缓存散列只取乘法低 8 位（整齐浮点尾数低 52 位为 0 → 全落 0 号槽，缓存退化单槽，同值两次装箱不同盒 → `==` 同一性快捷路径失效、NaN 假） | `h=(bits^(bits>>32))*K; slot=h>>56`（高位散列，256 桶 max/expected≈1.14）；数值语义不变 |

两用例由 OUTPUT DIFF 转 **ran ok**；difftest 765/0；全量 ASan 干净。

## 4. T-SPEED（编译吞吐）

- **修复 `tools/pa_speed_profile.py` 插桩锚点**（R64 在 `compile_canonical` 插入 desugar 后锚点失配，工具 fail-closed 报错）→ 剖面测量恢复可用。
- **`pa_compiler` 增 `batch` 子命令**（manifest compiler CLI；`batch <src> <out> ...` 单进程多文件 canonical）。实测 asm 语料 572 例：逐文件 CLI **10,597ms** → batch **2,233ms（4.75×）**，产物 **572/572 逐字节一致**（3 轮）。
- **L5 自编译相分布**（pa_bin -O2；53.4s 首测 / 41.9s 热态，机器多租户负载抖动）：lower **23.7s（44%）**、emit_module 9.0s、前端 parse 7.5s、analyze 5.5s、IR 文本重解析 4.8s、join 2.1s、写盘 <1%。**下一步最大杠杆仍是 lower（IR 生成）**。
- **负结论**：canonical 对拍 harness 预批处理（预先把 2×572 次 pa 进程压成 2 次 batch）实测把串行 pre-pass 引入关键路径：wall **35.4s vs 23.0s**（pre-pass 14.3s，并行相 29.0s vs 16.5s），已 revert（保留 batch CLI 供其它管线）；对拍继续走原逐例 16 路并行。

## 5. T5（终局验证）

| 闸门 | 结果 |
|---|---|
| suite / difftest | **835 ran ok / 0 失败；765 例 0 不一致** |
| selfhost-ast / check | 761/761、899/899（100%） |
| selfhost-canonical / e2e / io | 572/572（674,961 行）、36/0、10/0 |
| **fixedpoint** | **PASS**（P1==P2 5,266,805 行、stage2==stage3、行为等价 46/48） |
| netbench（串行独占） | PASS |
| win64 / bench-12x4 / cache_key / pin | 全 PASS；avx512/vect/perf 因本机 perf 不可用 SKIP |

同时记录（非 T5 项）：**M2 100%（572/572）**、**M4 95.3%（545/572，27 例失配，与 R64 同）**、corpus **377/766（49.2%）** accepted（IR 312 / asm 305）；结构预算 280/280。

## 6. 工作树/卫生治理

- 清理 4 个外部遗留 worktree（`build/runtime-fix-IWKER0yo`、`build/runtime-p0-IWKER0yo`、`build/runtime-ready-IWKER0yo`、`/tmp/pa-fix.IWKER0yo/truth-only`）：先归档完整 diff + 未跟踪文件 tarball 到 `/tmp/archive-r65-worktrees/`，再 `git worktree remove/prune`；`git worktree list` 仅剩主树。
- 合并后删除 `r65-p0exc`/`r65-exc-selfhost`/`r65-p0-bugs` 分支；`git status` 干净。
- 归档保留（未合入的额外改动面）：4 个 worktree 的完整 diff/未跟踪文件均可在归档目录复查。

## 7. 下一步（R66）

1. M4 收尾（入口剥离 3/常数除模 3/帧槽偏移 6；向量化最后）→ ≥97%；覆盖 +7 例到 50%（subprocess 剩余、desugar 面）。
2. 编译器吞吐：lower（IR 生成）热点的可测量化优化；batch 接入生产多文件管线。
3. 质量债：306_borrow_exc（typecheck hoist/try-join）、21_decorator desugar 回退。
4. 工程化：nightly T5 脚本草案（不建定时任务）、seed/CI 草案。

