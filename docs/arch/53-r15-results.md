# 53 — R15 结果：str 内联、net 收包缓冲、块内临时池修复、导出面推导（opt-in）（2026-12-10）

> 五路并行：① str 相关 codegen 内联（str(int)/字面量比较/下标/非负取模）；② net stream 接收缓冲 + netbench 门禁；③ 块内临时池门禁结构修复 + ILV 守卫合并负结论；④ 导出面类型推导（因 weakref 段错误改 opt-in）；⑤ PCH 低并行 profile + TU 时间报告。
> Ir：str_build **−15.42%**、fasta −1.50%、binary_trees −0.14%，其余 ±0.22% 内；net stream 4KB **+14%**、8B/64B **+28~29%**、收包 syscall **−44~99%**。

## 0. 闸门

- full：suite **777/0**、difftest **708/0**、cache_key 48/48、bench-12x4 **48/48 逐字节**、win64、mn_skeleton、check_size。
- **ASan 全量 777/0**（net recvbuf 运行期改动）。

## 1. str 内联（`PYADAMAS_STR_INT_INLINE` / `CMP_STRCONST` / `IDX_STR_MIN` / `INLINE_NONNEG`，默认开）

- `str(int)`（0≤v<10）直取 `pa_char_tab`（与 `pa_str_from_i64` 个位数同一驻留对象），并融合「int Bin 结果直喂 str(int)」「转换结果直供 CallRt 实参」的 `%rax` 传递。
- `x ==/!= "字面量"`（≤8 字节）→ 长度立即数 + 逐字节立即数 + setcc，Cmp+Branch 融合成首个不等字节直跳；顺序比较不特化（内容序≠指针序）。
- str 下标快路径一次无符号比较同时挡负下标/越界。
- 内联克隆保留降级期 vreg 非负标记 → 内联副本的常数取模走无符号魔数。
- **实测**：str_build 947,871,218 → **801,747,218（−15.42%）**；fasta −1.49%、wordfreq +0.22%（多位数转换的范围测试固定多 2 条）；四个开关全 `=0` 时 19 个文件 asm 逐字节回退。
- **过程中抓到并修复一个真 bug**：CMP_STRCONST 初版误把顺序比较（`s[i] >= "0"`）融合成相等特化 → decimal/argparse 静默错值，由 suite/difftest 抓到，新增 `str_const_cmp.py` 钉住。

## 2. 网络 stream 收包缓冲（`PYADAMAS_NET_RECVBUF`，默认开）

- 每 fd 私有读缓冲（懒分配、close 释放、每 fd 锁；8KB 起、读满倍增、上限 64KB），一次 read 批量取内核已排队数据，后续 recv 从缓冲切片；只对 net 自建 stream fd 生效（UDP/外来 fd 不缓冲）；wait_readable 先查缓冲，SHUT_RD 保留已排队数据（与内核一致）。
- **实测**（`tools/netbench/gate.py --runs 7`，M=1 配对中位比）：stream-4KB 47.9→42.0ms **+14%**（1950 MB/s）、stream-64B **+28%**、stream-8B **+29%**；strace：stream-4KB 4246→2383 syscall（−44%，recv 2045→182）、8B/64B 4094→2102（recv 2007→15）；pp/udp/fanin M=1 0.98–1.02×。
- 稳定性 100 轮×4 场景×M=1/3/8：1199/1200（唯一失败是既有 udp flake，基线同口径可见）。
- 新增 `tools/netbench/gate.py`（基线/候选 rt.o 交替 A/B + 绑核 + 配对中位比 + `--max-regress` 门禁 + `--json`），旧 `ab.py` 改为转发（原写死已失效 worktree）。

## 3. nqueens ILV 守卫合并（负结论 + 附带真修复）

- **真修复**（`PYADAMAS_BT_P0A`，默认开）：0.951 给 Len 加 unknown 门禁时检查体落进第一组 case 中间、组尾丢 `return true`，导致 ConstInt/LoadSlot/LoadGlobal/ConstStr/FuncAddr 等整组被误杀，块内临时池 {r8,r9} 几乎全函数失效。拆成「取值类直接 true；Len 独立保留门禁」。12 基准 Ir ±0（binary_trees −0.14%）；`=0` 时 12 基准 asm 逐字节回退。
- **守卫「9 合 1」否决**：每条件 bool 物化 4 条 + and 2~3 条，单块 9 条件 ≥60 条（现状 51），且块内临时池只有 r8/r9（r10/r11 归变量池），跨块值照样落栈。
- 跨块 alias 进 r8–r11 的上界仅 −8~10 条（−2% Ir），需 ~150 行区域活性后端改动，ROI 负。
- **结论**：nqueens 真正杠杆是每调用固定开销（守卫 48.8M + prologue/epilogue 19M ≈ Ir 的 32%）；守卫的 len/kind 在递归调用间恒定（shape-inert 已证），应做调用点特化/跨过程「已证明」标志，而非继续抠块形状。

## 4. 导出面类型推导（`PYADAMAS_EXPORT_INFER`，**R16 修复后恢复默认开**）

- 实现：try/except 汇合收敛（终止型 handler 不参与 join，避免 try 内赋值被污染成 unknown）+ 带洞类型（裸 `list` 注解）字段读返回副本（防止 `fill_hole` 原地改写污染类布局元数据，这是 12 条 tuple 误报的真正根因）。
- **R15 发现严重回归**：默认开时 `weakref_weakset.py`/`weakref_weakvaluedict.py` 生成码运行期跳到非可执行地址（ASan SEGV），当时先**改为 opt-in（默认关）**。
- **R16 根因与修复**：字段读隔离把定义类自身检查期的读也克隆了，`WeakSet._purge`（定义在 `add` 之前）的 `for r in self._refs` 元素类型收不到后面 `add()` 的 `append(ref(obj))` 细化，`r` 停在 unknown，`r()` 退化为 `call *(%r11)`（实例头当闭包入口）→ 跳非可执行地址。修法：隔离只用于「定义类检查期结束之后」的读（`expr_attr.cpp`），检查期内保持共享别名。默认开已恢复；证据见 `docs/self-hosting.md` §9.6。
- `=1` 时指标：tools check 11/15→12/15（audit_dict_writes 13 条清零）、契约错误 29→27、build 依赖错误 3→1；跨模块 ABI 实测正确（含 float 元素列表）。
- 负结论：check 模式解析原生模块不能吃掉剩余 27 条——根因是签名表缺口（`os.path.relpath`、`sys.exit(str)`、`Path.read_text(encoding=)`），需单独一轮补签名表。tuple 下标/解包本已正确。

## 5. 编译速度（PCH profile 落地 + 拆分负结论）

- `CMakePresets.json` 新增 `release-pch`（PCH=ON/PCH_PROJECT=ON、ccache OFF、jobs=5）+ `tools/build_pch.sh` 低并行冷构建入口（J>6 警告净亏）+ `tools/tu_time_report.py`（.ninja_log 口径 TU 耗时排行）。默认构建 PCH 引用 0。
- 决策表（docs/compile-speed.md §16）：J≤5 用 PCH（R11 实测 −14.6%），J=8 +42%，盈亏平衡 J≈5.6。
- **负结论**：拆热 TU 对 clean build 总 CPU 无正收益（Top10 仅 17.6%，且 60–76% 时间在 -O3 IPA/内联，拆 TU 反付语法税）；头文件卫生已近上限。剩余 >10% 杠杆只有构建 -O 策略（-O3→-O2 −10.1%，吞吐中性）需拍板。
- 架构：复核确认 ClassObj 已于 P2-B3 落地（Lowerer 291→275 方法）；下一步 ExcCtx 三方法切片方案已写入 15 号文档 §7。

## 6. 真实负载（R14 → R15 Ir）

| 负载 | R14 | R15 | 变化 |
|---|---|---|---|
| str_build | 947,871,229 | **801,746,620** | **−15.42%** |
| dict_wordfreq | 1,099,871,643 | 1,099,870,880 | ±0 |
| obj_dispatch | 1,515,368,141 | 1,515,367,658 | ±0 |
| queue_sim | 1,020,241,160 | 1,020,240,670 | ±0 |
| rec_memo / sort_struct | 1,781,680,651 / 1,626,038,995 | 1,781,679,993 / 1,624,088,519 | ±0 / −0.1% |

## 7. 四语言基准（R15 收尾，`--repeat 7`，loadavg 5.4）

| 用例 | PyAdamas | Go | C++ | pa/Go | pa/最快编译实现 |
|---|---|---|---|---|---|
| mandelbrot | 11.6 ms | 24.1 | 14.6 | **0.48** | **0.79** |
| binary_trees | 2.1 ms | 3.7 | 3.7 | **0.57** | **0.58** |
| fasta | 2.1 ms | 5.2 | 3.5 | **0.40** | 0.61 |
| matmul | 2.7 ms | 6.1 | 6.2 | 0.44 | 0.44 |
| wordfreq | 15.7 ms | 21.5 | 16.7 | **0.73** | **0.94** |
| collatz | 13.7 ms | 15.9 | 11.4 | 0.86 | 1.21 |
| sieve | 5.3 ms | 5.8 | 4.7 | 0.91 | 1.12 |
| spectral_norm | 15.5 ms | 16.2 | 20.8 | 0.96 | **0.95** |
| nbody | 16.0 ms | 13.3 | 16.0 | 1.20 | 1.00 |
| nqueens | 78.6 ms | 63.8 | 62.2 | 1.23 | 1.26 |
| fannkuch | 9.7 ms | 6.4 | 3.2 | 1.52（噪声；Ir 32.15M） | |
| fib | 28.8 ms | 17.4 | 8.8 | 1.66（噪声；Ir 109.6M） | |

## 8. 下一步

1. ~~定位 EXPORT_INFER 的 weakref 段错误根因~~（R16 `p24-exportfix` 已修：字段读隔离粒度收窄到定义类检查期之后；默认开恢复，见 `docs/self-hosting.md` §9.6）。
2. nqueens：调用点特化 / 跨过程「shape-inert 已证明」标志（守卫 + prologue 约 32% Ir）。
3. net：UDP 批量（recvmmsg/sendmmsg）、M>1 唤醒延迟；把 netbench gate 纳入常规回归。
4. 编译速度：构建 -O 策略拍板（-O2 省 10.1% 编译时间，吞吐中性）。
5. 自举：补 os/sys/pathlib 签名表（剩余 27 条契约）。
