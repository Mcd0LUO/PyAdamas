# 54 — R16 结果：EXPORT_INFER 根因修复、nqueens 调用点特化、M>1 spin、签名表、-O2 profile（2026-12-10）

> 五路并行：① EXPORT_INFER weakref 段错误根因修复（默认开恢复）；② nqueens 守卫调用点特化（opt-in）；③ M>1 空闲 spin + recvfrom tuple + netbench 门禁；④ 原生签名表 + pathlib text IO；⑤ release-o2 编译时间优先 profile。
> 12 基准 Ir ±0.02% 内（结构无回退）；真实收益：tools check 12/16→14/16、契约错误 29→6；net M=8 pp/udp 2.05~2.09×、M=1 中性；编译时间 -O2 冷构建 −8~12%。

## 0. 闸门

- full：suite **779/0**、difftest **710/0**、cache_key 76/76、bench-12x4 **48/48 逐字节**、win64、mn_skeleton、check_size。
- **ASan 全量 779/0**（vthread spin + recvfrom 运行期改动）。
- **`tools/checkall.sh --net` 新门禁 PASS**：A/B M=1,8 配对中位回退 ≤15%、稳定性 120/120（10 轮×M=1/3/8）。

## 1. EXPORT_INFER 根因修复（默认开恢复）

R15 把 `PYADAMAS_EXPORT_INFER` 改为 opt-in，因为默认开时 weakref 两例生成码跳到非可执行地址。R16 定位到**两个 bug 叠加**：
1. R15 的字段读隔离把「定义类自身检查期」的读也克隆了：`stdlib/weakref.py` 的 `WeakSet._purge` 定义在 `add` 之前，`for r in self._refs` 读到的 `list[洞]` 被克隆，元素类型收不到后面 `add()` 的 `append(ref(obj))` 细化，`r` 停在带洞 unknown。
2. `r()` 因此不再走 `__call__` 槽 vcall，而走泛化间接调用 `Call → call *(%r11)`（实例头当闭包入口）→ 跳非可执行地址。try/except 汇合无关（weakref.py 无 try）。

**修法**：隔离粒度改成「定义类检查期结束之后」——`cur_class_ == ot->cls` 时返回共享 TypePtr（同类方法间推断仍靠别名收敛），其余读返回结构副本。默认开恢复，`=0` 逐字节回退。新增回归锚点 `holey_field_refine.py`（基线 `=1` 复现 SEGV；修复后与 CPython 一致）。

验证：weakref 两例普通/ASan 均正确；12 基准 + realistic 6 例 `=1` vs `=0` asm **逐字节相同**；全量 suite/difftest 绿。

## 2. nqueens 守卫调用点特化（`PYADAMAS_GUARD_SPEC`，opt-in）

- 机制：入口 ILV 守卫发射时给每条检查标注「调用间不变」（操作数只由常量/按原槽透传的形参/其 len·field·算术组成）；循环体里的直接自调用若满足「不变检查依赖的形参槽全按原槽透传 + 被调函数 shape_inert」，就把本函数逐指令复制成克隆体、删掉这些检查块，已证调用点改调克隆体。
- 实测：`place_1` 守卫 **51 → 30 条/次**递归调用，frame 376→328；nqueens Ir **212,846,966 → 195,165,411（−8.31%）**。
- **负结论（为何 opt-in）**：墙钟 0.900s → 0.963s（**+7%**）——热循环体被复制后执行地址改变（指令序列逐条相同 93 条），属 R14 记录的 DSB/布局敏感效应。要拿墙钟需做「守卫第二入口」（同函数内复刻 prologue + jmp，不复制热循环体，代码体积只 +~15 条），需 `emit_function` 支持第二入口与 CFI 分段，留下轮。
- 默认关：nqueens asm 与 baseline 逐字节相同；`=1` 时功能/闸门全绿。

## 3. 网络 M>1 空闲 spin（`PYADAMAS_VT_SPIN`，默认 25µs）

- 根因：vthread 阻塞 fd 后本 M 直接进内核睡眠，poll 唤醒 20–27µs 是 M>1 单对 ping-pong 慢 2–3× 的主因。
- 做法：队列空 + 刚活动（400µs）+ 有 fd 等待时先在本 M 等待集 poll(0) 空转（命中即停）；三道自适应门槛防烧 CPU（唤醒 EMA<12µs 不 spin、短等待不占多数不 spin、连续落空 25µs→…→1ms 退避）。M=1 路径零改动。
- 实测（gate.py，配对中位比）：pp-1p M=2 **1.56×**/M=8 **2.09×**；udp-1p M=2 **1.74×**/M=8 **2.05×**；M=1 全部 0.99–1.01×；稳定性 1199/1200（唯一失败为既有 udp-8p M=8 退出期 flake，基线同口径可见）。
- `recvfrom` 返回三元组改 `pa_tuple_new_filled`（省 1 次分配 + 3 次 append）。
- `tools/checkall.sh --net` 新门禁（默认不进常规闸门，25s）；`tools/netbench/build_rt.sh` 认 `PYADAMAS_LEAD_BUILD`。
- 负结论：UDP recvmmsg/sendmmsg 不做——本门禁 udp 场景阻塞唤醒时接收队列深度恒为 1（严格 ping-pong），批量零收益。

## 4. 自举：原生签名表（`PYADAMAS_CHECK_NATIVE_SIGS`，默认开）

- check 模式对项目代码导入的原生模块按声明式签名表建接口（与 build 同口径）；标准库扫描仍 unknown；「前端宽后端严」：仅默认 check 把签名表未覆盖的成员/关键字降级 unknown，build 与 `check --imports` 诊断不变。
- `Path.read_text/write_text` 真正支持 `encoding=/errors=`（UTF-8 不转码，其它编码显式报错）。
- 实测：tools check **12/16 → 14/16**（EXPORT_INFER=0）/ **13/16 → 15/16**（=1）；契约错误 **29 → 6** / **27 → 4**；tools build 2/16 → 3/16；`check --imports` 错误 40→21；stdlib 52/52、tests/run 709/710。
- 剩余缺口（已定位）：`break`+`for/else` 的 CFG 缺口（3 条契约）、`list.extend(generator)` 重查收敛、仍无运行期实现的 `os.path.relpath`/`Path.rglob`/`subprocess.run(stdout=)`/`sys.exit(str)`。
- **顺带发现既有 bug（未修）**：`pa_path_read_text` 对非 ASCII 文本 `len()` 返回 UTF-8 字节数而非码点数（17 vs 11），下轮修 + ASan。

## 5. 编译速度：release-o2 profile

- 新增 `release-o2` preset + `tools/build_fast.sh`（默认构建不变）。
- clean build 实测（ccache 关）：J=8 -O3 147.3s vs -O2 135.3s（**−8.1%**，另一轮 −11.2%）；J=5 239.2s vs 202.7s（**−15.2%**）；-O2 编译器吞吐中性（`asm -O2` 全语料 −0.3%，12 基准 −0.3%，生成 asm 与输出逐字节相同）。
- -O1 编译更快（−24~30%）但吞吐 +2.1% 超判据 → 不提供 preset（负结论）。

## 6. 12 基准 Ir（R15 → R16）

全部 ±0.00~0.02%（结构无回退）：sieve 2,350,359、wordfreq 80,400,876、nqueens 212,846,941、collatz 37,968,517、nbody 61,911,801、spectral 94,849,089、fib 109,616,512、matmul 10,201,216、binary_trees 6,069,971、fannkuch 32,152,381、fasta 5,282,695、mandelbrot 44,203,584。

## 7. 四语言基准（R16 收尾，`--repeat 7`，loadavg 4.3）

| 用例 | PyAdamas | Go | C++ | pa/Go | pa/最快编译实现 |
|---|---|---|---|---|---|
| fasta | 1.9 ms | 4.7 | 4.0 | **0.40** | 0.48 |
| matmul | 4.1 ms | 6.7 | 6.9 | 0.61 | **0.62** |
| mandelbrot | 11.7 ms | 16.6 | 14.0 | **0.71** | 0.83 |
| binary_trees | 2.2 ms | 3.5 | 3.6 | **0.63** | 0.64 |
| wordfreq | 14.9 ms | 21.9 | 16.9 | **0.68** | **0.88** |
| collatz | 13.2 ms | 16.0 | 11.3 | 0.83 | 1.16 |
| sieve | 8.0 ms | 8.6 | 6.8 | 0.93 | 1.19 |
| spectral_norm | 15.1 ms | 15.2 | 12.9 | 0.99 | 1.17 |
| fannkuch | 7.7 ms | 8.2 | 3.9 | 0.94 | 1.98 |
| nqueens | 91.2 ms | 78.5 | 74.5 | 1.16 | 1.22 |
| nbody | 12.4 ms | 10.2 | 15.6 | 1.22 | 0.79 |
| fib | 28.9 ms | 16.6 | 9.9 | 1.74（Ir 未变，噪声） | |

## 8. 下一步

1. nqueens 守卫第二入口（不复制热循环体，把 opt-in 的 −8.3% Ir 转成墙钟）。
2. `pa_path_read_text` 的码点数/字节数 bug（既有，需 ASan）。
3. 自举剩余：`break`+`for/else` CFG、`list.extend(generator)` 收敛、relpath/rglob/subprocess.run/sys.exit(str) 运行期实现。
4. nbody 1.22× Go：墙钟/Ir 复核（Ir 61.9M 已低于 Go）。
5. net：M>1 + GIL 模式压测、netbench 接入常规 CI（安静机收紧阈值）。
