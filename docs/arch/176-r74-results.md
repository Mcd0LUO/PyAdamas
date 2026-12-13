# 176 — R74 结果：P0 17→1、M2/canonical 100%、M4 99.8%、L5 编译 −19%、外部审计批次合并（2026-12-13）

> R74 目标：把「能切」推进到「可安全切」；并行 11 条轨（P0×3、RA、VECT、模块链、编译速度、覆盖、切换复核、外部审计集成、自举对齐×3）。
> 本文件数字均为 master `f88fc6d5`（R74 末）实跑，口径与命令见 §7。

## 0. 总闸门

| 项 | R73 末 | **R74 末** |
|---|---|---|
| **自举 P0 盲区** | 13 | **1**（仅 `40_mro_super.py`：DBCA 4 vs DBA 2） |
| **M2**（pa --opt=pipe IR == stage0 -O2 IR） | 535/572（96%） | **572/572 / 572=100%** |
| **M4**（pa -O2 asm 逐字节） | 569/572（99.5%） | **571/572（99.8%）**，仅剩 `for_zip` |
| **canonical -O0 契约** | 572/572 | **572/572**（675,933 行，含外部批次新增异常/列表形态） |
| **tests/run 语料**（791 例） | 778 例 accepted 458 | **accepted 480 / IR 392 / asm 382** |
| **matrix（791）** | 778/360 | pa 可运行 **378（47.8%）**、拒绝 311、接受但链接失败 102、parity_same 377 |
| suite / difftest | 848 / 777 | **861 / 790（0 失败）** |
| **L5 自编译耗时** | 51.9s | **同窗口 −11.3s（−19.2%）**（Node 空列表哨兵 + COW 追加；产物逐字节不变） |
| **T5** | PASS 12:03 | **PASS 11:49（20 闸门全绿）** |
| fixedpoint | PASS | **PASS** |
| **自举切换 verify（最终树）** | 572/569/46/775 | **PASS：canonical 572/572、M4 571/572、e2e 46/46、wrapper tests 788/791（0 不一致）** |

## 1. 外部审计批次（先合并，功能面）

外部审计交付的 runtime/异常/GC/逃逸/生成器/弱引用 P0–P1 修复批次（`e07ee773`，merge `2fc79c39`）：
**-414 行净简化**（exc.cpp 342 行重写、list_suffix 552 行重写、delete_ops/idiom/rtfn/call_rt/gen/reflect 等）。
功能闸门全绿：suite **855/0**、ASan **855/0**、difftest **784/0**、异常语义基线 **45/45**、GC 策略 PASS、基准输出 48/48。
该批次同时使**自举 IR/asm 对齐暂时回落**（M2 535、M4 533、canonical 538）——由 §2 三条 R75 对齐轨收回。

## 2. 自举对齐（R75：外部改动的 selfhost 移植，收回全部失配）

| 轨 | 移植内容 | 结果 |
|---|---|---|
| `r75-realign-exc` | `src/lower/exc.cpp` 逐句移植：collect_zero_cost_tries 判据、lower_try/except 分派（`pa_exc_accept`/`accept_value`/`accept_instance`、ExcDone/绑定槽）、finally 双变体、zero-cost try 双层保护区；IR 侧 `eh.*`/`has_handlers`/`finally` 块名/`owned_unknown` 帧记录 | **异常族 IR/asm 36/36；canonical 572/572、M2 572/572、M4 569→571** |
| `r75-listsuffix` | 新增 `lower_listsuffix.py`（SuffixProof/别名证明/`pa_list_self_suffix`）、for 形态切片拷贝惯用法、delete_ops clear_slot 口径、opt_fwd prune 的 `eh.begin` 种子 | 对齐就位（572 语料 0 触发；自造 6 例 -O0/-O2 逐字节） |
| `r75-misc` | WeakNew/WeakCount、gen_finish unknown 移交、reflect/typecheck 同步、stdlib weakref 注解 | 572 语料 0 失配；weakref 新用例 IR/asm 逐字节 |

> 结论：R74 的 M2 100%/canonical 572 **完全由异常移植收回**；list_suffix 是「就位待用」的补课（语料 0 触发）。

## 3. P0 正确性：13 → 1（三轨并行）

| 轨 | 修复 | 转绿 |
|---|---|---|
| `r74-p0-a` | 类装饰器：先登记 **classdeco 全局（unknown）**并绑定类对象，装饰器链结果再登记 class 全局（type[C]）；显式 `list[object]/Any/unknown` 注解不作可回填洞；切片赋值取右值元素类型 | 139_class_decorator、class_decorator_name、204_list_buf_pool、list_self_ref_rc、188、487、inline_dict_smoke、net_udp（8 例） |
| `r74-p0-b` | with 文件异常改 `pa_file_close`+`pa_exc_reraise`、typed list float 装盒所有权、下标写限宽、模块全局 join/dict[unknown] 字面量、complex 构造 xmm ABI | 263、283、506、deep_nest_destroy、239、optional_numeric_convert（6 例） |
| `r74-p0-c` | sum/anyall 临时槽所有权、**只有裸容器注解**才回填、tuple 元素转换、None 弱类型重定型、optional 数值 join | 46_simd_reduce、list_self_ref_rc、406、261（4 例） |

**最终 P0 = 1**（`40_mro_super.py`，MRO/super 解析顺序差异：C++ `DBCA 4` vs pa `DBA 2`）。
`p0_guard` 基线已按「FIXED 项只减不增」复核对齐（-O0 11/11、-O2 11/11）。

## 4. M4：99.5% → 99.8%（VECT 模板 D/E/F）

- 新增 `asm_o2_vec2.py`（模板 D/E/F 分派与发射），模板 D `for_enumerate`、模板 E `augassign_subscript_nested` 逐字节翻绿；
- 模板 F `for_zip` 的 VECT 部分完成（双 list 点积：SSE2 + AVX2 unroll4 多累加器 + AVX-512），**剩余仅 4 行 RA caller-saved 族**（在 `guard()`），RA 轨已把生产档 RA 移植到位，后续小步可闭合；
- 负结论：模板 E 的「2 基址跨步 scatter」未落地——stage0 自己就把外层常量展开成 coef=1 普通 map，第二份展开拷贝被 CSE 拒绝；
- 生产档 RA（`r74-ra`）：新增 `asm_o2_ra2.py` 线性扫描 + slot alias；**fib 生产 asm 逐字节、墙钟 1.237→1.014×、Ir 1.071→1.027×**；
  **口径更正**：mandelbrot 的 1.7× 是 **VECT** 不是 RA（`NO_RA=1` vs `VECT=0` Ir 差 11 条），RA 补到逐字节后仍 1.497×。

## 5. 编译速度：L5 自编译 −19.2%（`r74-speed`）

- `Node.__init__` 9 个列表字段改共享空列表哨兵 + 写时复制追加（`push_node/push_str/push_int`）→ 每节点分配 15→6 个列表、一次 L5 编译省 ≈545 万次分配；
- 同窗口 ABBA×2：**58.9→47.6s（min −19.2%）、中位 63.2→49.0s（−22.9%）**，8 次 `.s` md5 全同（产物逐字节不变）；
- GC 归因：desugar 期 GC 是大 AST 存活集成本（关 GC vs 开：3.25/1.72s vs 9.10/13.22s），后续杠杆是流式 lex/parse 与 token 驻留。

## 6. 模块链与覆盖

- `r74-modules2`：模块 e2e parity **25→72/98**（+47），fail-closed 72→21（剩 CImport 13 等 5 族）；新增 8 个 lower 段；`promote_container` 补 list/set→big 元素跨域（444 静默 SIGSEGV → 正确逐字节）；none-constructed 类/intrinsic 面 11 例/annotation Name(file) 15 例等；
- `r74-cov`：B14/B18 覆盖 accepted **458→466（+8）**、IR/asm +3（含 444 `promote_container` 静默错编译修正、sum 临时槽所有权、unknown↔big 比较）；
- 合并后语料 791：accepted **480**、IR **392**、asm **382**（含各轨新增 13 例回归用例）。

## 7. 切换就绪度（R74 复核，文档 173）

| 门 | 结果 | 判定 |
|---|---|---|
| G0 seed 可重建 | 同根两次 --build sha 相同、P1==P2 逐字节 | **PASS** |
| G1 产品面 | canonical 572、M4 571、e2e 46/46、wrapper 788/791×2 档 0 不一致 | **PASS** |
| G2 覆盖/回退 | 自举可运行 378/791=47.8%；wrapper 实际接管 -O0 293/791=37.0%、**-O2 16/791=2.0%**（-O2 生产档回退率极高） | **GAP（扩大）** |
| G3 性能 | fib 1.014× 达标；mandelbrot 1.36×（VECT）；ungated matmul 2.9×/nbody 4.7×；nqueens seed -O2 SIGSEGV 硬门 | **GAP** |
| G4 CLI/回滚/CI | CLI 24/24、回滚 10 层 60 断言 PASS、ci_selfhost PASS | **PASS（窄）** |
| G5 夜间证据 | 仅 1 次 nightly PASS；需连续 ≥7 晚 | **GAP** |

**结论：P0 已不是翻转障碍（1 例且 wrapper 回退）；新的硬门是 -O2 生产档回退率（2% 接管）与 G3 性能、覆盖。**

## 8. 一键复现

```bash
bash tools/selfhost_asm_diff.sh build/lead/pyadamas --canonical   # 572/572
python3 tools/selfhost_optpipe_check.py --stage0 build/lead/pyadamas --no-run --jobs 8  # M2 572/572
python3 tools/selfhost_o2_asm_match.py --stage0 build/lead/pyadamas --refresh           # M4 571/572
python3 tools/selfhost_fallback_matrix.py matrix --stage0 build/lead/pyadamas --seed build/selfhost-switch/artifacts/bin/pyadamas-selfhost --rt-o build/selfhost-switch/artifacts/bin/rt.o --work build/fb
bash tests/run_tests.sh build/lead build/lead/pyadamas   # 861/0
bash tools/checkall.sh --merge --full --no-build         # T5 11:49 PASS
```

## 9. R75/R76 计划

1. **-O2 生产档接管率**（新第一硬门）：2% → 目标 ≥50%（RA/VECT 之后的生产 asm 差异族：FWD 组、frame records owned_unknown、`pa_complex_new` 等；可用 M4 口径 571/572 + 生产档 565/572 两个榜单驱动）；
2. P0 最后 1 例（40_mro_super）+ `p0_guard` 常绿；
3. M4 最后 1 例 for_zip（RA caller-saved 4 行）；
4. 模块链剩 21 例（CImport 13 为主）；覆盖 480→510+；
5. 默认翻转评审：G2/G3/G5 补齐后重新跑 173 号文档清单。

