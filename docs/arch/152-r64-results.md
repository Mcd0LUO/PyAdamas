# 152 — R64 结果：M4 95.3%、覆盖 373/759（49.1%）、自举修复 + 运行时补丁合入、T5 PASS（2026-12-13）

> R64 两条线并行：① 自举/编译器（M4 残族 + 覆盖 + desugar 集成 + 质量债）；② 独立运行时修复补丁（28 文件 +695/−154，含 8 个新 tests/run 用例）验证合入。

## 0. 总闸门（master `e432a1dd`，T5 全绿）

| 项 | R63 末 | **R64 末** |
|---|---|---|
| **M2**（pa pipe IR == stage0 -O2 IR） | 100% | **100%（572/572）** |
| **M4**（pa -O2 asm == stage0 -O2 asm） | 93.7%（536/572） | **95.3%（545/572）** |
| **corpus accepted** | 362/748（48.4%） | **373/759（49.1%）**；IR 逐字节 314、asm 307（分母 759 = 补丁新增 11 个 tests/run） |
| **canonical** | 572/572 | **572/572**（IR+asm 逐字节，674,749 行 asm） |
| **自举 fixed-point** | PASS | **PASS**（P1==P2 5,265,863 行逐字节、stage2==stage3、行为等价 46/48） |
| **T5**（五 lane 并行 + netbench 串行） | PASS | **PASS（12:26）** |

## 1. 运行时修复补丁（独立交付，验证后合入）

> 外部独立工作树交付（`/tmp/pa-fix.IWKER0yo/candidate.patch`，33 文件 +712/−164；git apply --check 通过），lead 在 master 上验证后合入并补齐 selfhost 侧同口径修复。

- **vthread / 异常**：跳板外壳补 `cfi_personality`（0x9b + `.Lvt_dwref` 指针槽）——此前零开销异常从 vthread body 逃出会直穿 `_URC_END_OF_STACK` 被误判未捕获 exit(1)；`VT_WAIT_DRAIN` 判定改原子 `vt_busy/vt_sleeping`，drain 不再读 worker 私有链 → `vthread_drain_sleep`/`vthread_unwind_nested` 修复。
- **time.strptime**：不依赖平台 `strptime`（MinGW 无声明），改用 Howard Hinnant 公历换算（不经 mktime/本地时区/夏令时），修 `time_parse_fields`。
- **file/os 位置与 Unicode**：`file_position_unicode`/`str_position_align` 的字符位置口径（码点 vs 字节）+ os 面修复；`str_position_align` 等新用例。
- **deque 无界哨兵**：省略 `maxlen` 由 0 改为 INT64_MIN（显式 0=零容量）；selfhost `lower_natcls` 同步该口径（canonical 572/572 复绿）。
- **list/dict/str/win_shim**：`list_del_observe`、`stable_reverse_keys`、`dynamic_print_values` 等；Win64 垫片补 `dirent`/UTF-8 编解码，`tools/check_win64_target.sh` 同步。
- **效果**：补丁前 suite 817 ran ok / **7 失败**（运行期 bug），合入后 **828 ran ok / 0 失败**。

## 2. 自举：desugar 集成修复（R64 新引入问题的收尾）

- R64 把 `desugar` 组接入 canonical 拼接（解锁 lambda），但 desugar 的 **dataclass 展开**把合成 `__init__/__repr__/__eq__`（无 `args_info` 的 FUNCDEF）塞进 lower，stage1 自编译 L5 报 `unsupported: method without self` → **fixedpoint FAIL**（R63 树无此问题）。
- 修复：`desugar_module(mod, dc=0)`（canonical 只做语法级脱糖：lambda/推导式/装饰器；dataclass 归 lower 类语义）；`dc_funcdef` 合成 FUNCDEF 补完整 `args_info`（AST 对拍口径 dc=1 不变）。
- 验证：stage1 自编译 L5 accepted（111MB asm）→ **P1==P2 5,265,863 行逐字节、stage2==stage3、行为等价 16/16**；canonical 572/572。

## 3. 编译器侧（M4/覆盖/质量债）

| 轨 | 内容 | 增量 |
|---|---|---|
| M4 ord 融合 | `asm_o2_idx.o2_ord_fuse` 复刻 `inline_containers.cpp try_fuse_ord_index`（-O2 门控） | M4 536→541 |
| M4 浮点实参/生成器 scan | native rt 浮点实参 `movsd` 编组 + `gc_scan_slot_` 跨函数残留语义（生成器沿用上一个非生成器函数 owned+scan 槽集） | M4 541→**545** |
| M4 caller-saved 池 | `asm_o2_ra.py`（`regalloc_temp.cpp:560-767` 移植，`PYADAMAS_RA_CALLER` 门控） | M4 ±0（参考口径默认关；**负结论**：旧 145 号文档「caller-saved 4 例」归因过时，见 151 号新归因：向量化 7/入口剥离 3/常数除模 3/帧槽偏移等） |
| desugar 接入 canonical | manifest `parser→desugar→asm→lower`，`compile_canonical` 调 desugar | accepted +1（13_gc/142_itertools 解锁；21_decorator 回退为已知债） |
| subprocess 面 | `lower_subprocess.py`（run/Popen/CompletedProcess/PIPE/STDOUT/DEVNULL、流模式、cwd/timeout） | accepted 362→368（6 例全 IR+asm 逐字节） |
| rc 质量债 | 402 早返回出口补 release、str_concat set.add retain 口径、495 槽写点 unknown 状态机 | ir_identical 305→308（+3；corpus 口径 314） |
| 其余负结论 | 306_borrow_exc 需 typecheck hoist/try-join（非 lower 可清）；desugar 面 lambda 值传参/推导式 lower 仍缺 | — |

## 4. T5（终局验证，12:26）

| 闸门 | 结果 |
|---|---|
| suite / difftest | **828 ran ok / 0 失败；758 例 0 不一致** |
| selfhost-ast / check | 754/754、892/892（100%） |
| selfhost-canonical / e2e / io | 572/572、36/0、10/0 |
| **fixedpoint** | **PASS**（P1==P2 5,265,863 行、stage2==stage3、行为等价 46/48） |
| netbench | **PASS**（2:48，串行独占） |
| win64 / bench-12x4 / cache_key / pin | 全 PASS；avx512/vect/perf 因本机 perf 不可用 SKIP |

## 5. 本轮工具/流程修复

- **T5 假 PASS 修复**：T5 lane 只认 gate 函数 rc，而 `gate_fixedpoint`/`gate_suite` 失败时仍 `return 0`（串行模式靠 record 记账）→ 失败被记 PASS。改为 lane 解析 gate 日志 `[FAIL]/[SKIP]` 还原 rc；suite 失败计数>0 时 record 记失败。
- **netbench 假回退修复**：netbench 对 CPU 争用极敏感，T5 并行 lane 下 stream-8B M=8 出现 19.7% 假回退（单独跑全绿）；T5 编排改为 netbench 在其余 lane 结束后串行独占。
- **push**：HTTP 代理 7890 上游 TLS 不稳 → 切 SOCKS5（127.0.0.1:1081）+ HTTP/1.1 + lowSpeedTime；push 3–5s。
- **拆分纪律**：误把外部工作树未提交改动扫入 merge 的情况已 revert（d98e97d0），并新增 commit 路径限定。

## 6. 下一步（R65）

1. M4：入口剥离 3、常数除/模 3、帧槽偏移 6、向量化（7，最贵）→ ≥97%。
2. 覆盖：subprocess 剩余（urllib/argparse/dylib）、B10 lambda 值面/推导式 lower（desugar 已接入）、21_decorator 债。
3. 质量债：306_borrow_exc（typecheck hoist/try-join）等逐族清零。
4. 工程化：nightly T5、seed/CI 草案（为切换默认编译器做准备）。

