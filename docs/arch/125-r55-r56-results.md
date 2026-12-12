# 125 — R55–R56 结果：fannkuch/collatz 收窄 + 自举替换 C++ 战役第一波（覆盖 163、canonical 455/455、pa -O2 管线框架）（2026-12-12）

> 本轮两段：**R55 收尾**（parity_fuse、fresh-slice 单调用化、单继承/finally）→ **R56 战役第一波**（T-OPT 优化管线框架、T-COV-1..4 覆盖、T-PROD 生产二进制草案）。

## 0. 合并后总闸门（实跑）

- **T5（--merge --full）全绿**；**stage2 fixed-point PASS 163.9s**（P1==P2、stage2==stage3、行为等价 43/48）。
- stage1 分层 **6/6 ACCEPT**；canonical **455/455**（471,552 行 asm）；check_size/split_check/docs links 通过。
- corpus（748 文件）：**accepted 163（IR 162、asm 162）**——唯一不逐字节 = `vect_stride_scatter`（已知旧账）。
- **pin 复核（7 轮）**：collatz **1.01**、fannkuch **1.18**、fib 1.34；pa/Go collatz 0.83、fannkuch 0.80、fib 0.62。

## 1. R55 收尾

| 轨 | 结果 |
|---|---|
| **collatz3 parity_fuse** | 通用 IR pass（奇偶分派菱形 + 局部奇偶格，fuse `//2` 与 `+2`）：collatz **Ir −22.0%**、分支 −32.5%、误预测不变；pa/C++ **1.06→1.01–1.05**（目标 ≤1.03 达成）；默认开、=0 回退；18 产物 17 个 on/off 逐字节相同 |
| **fann5 fresh-slice 单调用化** | `pa_list_slice_reuse_ok+reuse` 合并为 `pa_list_slice_reuse_do`（判定+memcpy+写 len 一次；不写回目标槽避免寄存器溢出）：fannkuch **Ir −5.29%**、reuse 家族 −27.5%；pa/C++ 1.24–1.26→**~1.18–1.20**；≤1.15 未达（残差=flip 内层 bounds 分支，需通用 length 不变量 BCE/LICM） |
| **cover2 单继承/finally** | 基类布局前缀拼字段、vtable 继承覆盖、sealed 直调、平自定义异常类（pa_exc_register）、零开销 finally 早退（fin.early）；**accepted 133→139**、B05 桶 26→8；canonical 422/422；stage1/fixedpoint 全绿 |

## 2. R56 战役第一波

### T-OPT（optpipe）：pa -O2 管线框架 + ifconv

- `opt_pipe.py`（263 行）：镜像 C++ PASS-ORDER **34 槽**契约（`PIPE_CPP/PIPE_PA/PIPE_GATE`，未知 pass 与形态 fail-closed rc=2）；`pa_compiler --opt=pipe / --opt-level=1|2 / --opt-report / --opt-strict`；`--opt=all` 保留旧 5-pass 语义。
- `opt_ifconv.py`（394 行）：C++ ifconv 逐判据移植；单 pass **oracle 413/413 逐字节**、licm→ifconv 链 413/413、双实现/幂等 413/413、changed 38 例（converted 8/merged 44，IR −0.89%）。
- **M2 进度**：`--opt=pipe` vs stage0 `ir -O2` 逐字节 **60/413（14.5%）**，缺口 **24 槽**；下一批建议 forward_slot_loads（#8/#19）、rc_immortal_elide、rotate_loops。
- 硬闸门：canonical 422/422 零回归、stage1 6/6、fixedpoint P1==P2（2,807,035 行）、check_size/split 全过。

### T-COV 覆盖四轨

| 轨 | 内容 | accepted | 备注 |
|---|---|---|---|
| **covmod** | 序列重复/拼接、dict `|`、range 值域、str/bytes/list 增量赋值、dict.get-or、list[unknown] 洞细化、copy-range 惯用法 | +12（133→145） | canonical 424/424；fixedpoint PASS |
| **covunk** | 裸 list 注解洞填充、list[unknown] 迭代、B17 数值面（sum f64/round/big pow_mod/sorted kind/repr）、devirt 窄子集 | +7（133→140） | B16 13→5、B17 15→1；canonical 424/424 |
| **covasync** | 嵌套函数 + 堆闭包（cell）：函数下标 DFS 预计算、cell 读写、env 槽、func.code+pa_closure_new、间接调用；新 `lower_closure.py` 段 | +3（133→135→最终 163） | **B09 桶 12→0**；canonical 455/455；fixedpoint P1==P2；B07 async 24 例判负（需 asyncio 表+gen.* 协程状态机） |
| **cover2**（R55） | 单继承/平异常类/finally 早退 | +6 | B05 26→8 |

- 合并后 corpus **accepted 163/748（21.8%）**（IR/asm 162/162），语言覆盖轨迹 133→163。

### T-PROD（prodbin）：生产二进制管线草案

- `tools/prodbin_pipeline.py`（737 行）+ `docs/arch/122-selfhost-o2-bootstrap-draft.md`：**hybrid bootstrap 可行**——stage0（C++ -O2）编译 L5 pa 源 → 自举二进制 `pa_bin`（11.5MB/9.5s，两次构建 sha 相同）；canonical **417/417**（IR/asm/as/确定性全过）。
- 编译速度（L5 自编译）：pa_bin 54.6s vs C++ -O2 60.7s vs pa 自举 -O0 68.2s → **1.11× / 1.25×**。
- **关键发现（M4 门）**：L5 跨实现 parity 在 -O0 下不成立——pa P1 vs stage0 `asm -O0`：IR globals 1,361 vs 1,363（缺 dataclass import 建模）、string 池 3,288 vs 3,633、asm 行 −3.6%；417 canonical 覆盖不到编译器源自身。→ 新增 M4 门 G8「编译器源跨实现 parity」。
- **M3 暂不可开工**：pa 无 -O2 档（CLI 静默忽略 `-O2`）+ M2 未达成；生产二进制不能是 stage2（-O0 代码 +25.3% 体积/1.25× 编译时间），必须 hybrid。
- -O2 fixed-point 判据草案 G1–G9 + 阻断点 B1–B6 已入档。

## 3. 战役 M 进度

| 里程碑 | 状态 |
|---|---|
| M1 覆盖 100% | 🚧 21.8%（163/748）；B05/B09 已清，B07 async、B01 推断、B04 余项为主 |
| M2 pa -O2 管线 | 🚧 框架+ifconv 就位；逐字节 14.5%（60/413），24 槽缺口 |
| M3 -O2 fixed-point | ⛔ 阻塞（依赖 M2 + pa -O2 档） |
| M4 切换生产 | ⛔ 依赖 M2/M3 + G8 跨实现 parity |

## 4. 下一步（R57）

1. **T-OPT 加速**：按命中面移植 forward_slot_loads → rc_immortal_elide → rotate_loops；每批更新 M2 逐字节进度；补 `setjmp` IR 模型与幽灵 vreg 尺寸这两个 M2 基础设施缺口。
2. **T-COV**：B07 async（24，需 asyncio 成员表 + gen.* 协程状态机，XL）；B01 推断（55）；B04 余项；`vect_stride_scatter` 旧账。
3. **T-PROD**：设计 L5 parity（G8）工具；pa -O2 档 CLI/产物契约先行（为 M3 铺路）。
4. **T-SPEED**：pa_bin 编译吞吐 1.25× 的改进空间（-O2 版 pa 源码 vs -O0 自举）。
