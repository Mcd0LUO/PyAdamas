# R55 collatz 1.06×：奇偶分派循环的「奇数臂 + 后续偶数步」融合

基线 master `90c217d5`（R54 后：stage1 6/6、stage2 fixed-point、canonical 417/417、
tests/run accepted 133/745）。私有构建 `build/collatz3`（Release），12 基准 C++ 对照为 `g++ -O2`。

## 0. 结论（TL;DR）

实现**通用 IR pass** `opt/parity_fuse.cpp`（`PYADAMAS_PARITY_FUSE`，默认开，`=0` 产物逐字节回退）：
当奇偶分派循环的奇数臂算出的值**奇偶性可证为偶**时，把偶数臂的 `//2` 与计数 `+1` 直接融进奇数臂。
这不是 collatz 源码特判：判据是纯 IR 形状（奇偶分派菱形 + 4 块循环）+ 局部奇偶数据流，
任何同形状循环都会命中；对 Collatz 而言结果恰好等价于 g++ 做的算法级变换。

| 指标 | 基线 | 本改动 | 变化 |
|---|---|---|---|
| collatz pin-min pa/C++（15 轮，窗口 A） | **1.062**（13.94 / 13.13 ms） | **1.006**（13.21 / 13.13 ms） | 墙钟 **−5.2%** |
| collatz pin-min pa/C++（15 轮，窗口 B） | （见 §4.2） | （见 §4.2） | |
| cachegrind Ir | 37,868,940 | 29,540,870 | −22.0% |
| 条件分支 | 10,244,723（cond 10,243,426） | 6,913,455（cond 6,912,158） | −32.5% |
| 条件误预测 | 1,704,363（1,704,055） | 1,712,909（1,712,601） | +0.5%（不变） |
| collatz 产物 asm 行数（`asm -O2`） | 660 行 | 671 行（+loc 表项） | 循环体少 2 条分支/步 |

回归面：**12 基准 + 6 realistic 共 18 个产物，17 个 on/off 二进制逐字节相同**（只有 collatz 变化）；
12 基准 × 4 档输出 vs CPython **48/48 逐字节一致**；套件 **817/0**、difftest **747/0**；
T5 全量闸门（见 §5）。

## 1. 基线归因（复核 R43/R51）

pin-min 15 轮基线（与 R43 同口径）：pa 13.94 ms / C++ 13.13 ms = **1.062**。
cachegrind（`--branch-sim=yes`）基线：pa Ir 37,868,940、条件分支 10,244,723、条件误预测 1,704,363（16.6%）；
C++ Ir 20,711,234、条件分支 5,124,832、条件误预测 1,559,699（30.4%）。

内层循环（`steps` 被内联进 `__pa_main`）每步执行两条条件分支：

```
# 每步 2 条条件分支：退出检查 + 奇偶检查
cmpq $1, %rbp        # n != 1 ?
je   exit
testq $1, %rbp       # n % 2 == 0 ?
je   even
odd:  imulq ... ; addq $1 ; movq -> %rbp ; jmp c_inc
even: sarq $1, %rbp
c_inc: addq $1, %rbx ; jmp head
```

g++ -O2 对同一段源码做了**算法级融合**（反汇编证实）：奇数步与紧随的除 2 合并成
`n = (3n+1)>>1; c += 2`（因 3n+1 恒偶），循环 trip 减半，且奇数路径不再经过
退出检查/奇偶检查。R43 已经量化：融合源码变体 pa_fused/cpp = 1.025；本轮的融合
不改源码，而是在 IR 上做同样的推论。

## 2. 变换：判据与语义

### 2.1 匹配的 IR 形状（4 块 + 1 个 latch）

```
H:  %v = load.slot s; %c = cmp.ne(%v, K); branch %c, B, EXIT   # 退出检查
B:  %x = load.slot s; %m = %x mod 2; %e = cmp.eq(%m, 0);
    branch %e, E, O                                            # 奇偶分派
E:  %f = load.slot s; %d = %f floordiv 2; store.slot s, %d; jump I
O:  ... 计算 u ...; store.slot s, u; jump I                    # 奇数臂
I:  %ct = load.slot t; %ct2 = %ct + 1; store.slot t, %ct2; jump H
```

要求（任一不满足即跳过，不新建块）：

1. 函数无 handler / 生成器 / EH 标记（与 `opt/ifconv.cpp` 同口径）；
2. `B` 的条件是 `(x % 2 == 0)`，`x = load.slot s`（int），`s` 为 int 槽；
3. `E` 恰为「load s → floordiv(_, 2) → store s → jump I」4 条；
4. `O` 以 `jump I` 结尾，对 `s` 恰有一次 store（值 `u`），`O` 只能从 `B` 的奇边进入；
   `E` 只能从 `B` 的偶边进入；
5. `I` 恰为「load t → add(_, 1) → store t → jump H」，`t != s`，`t` 为 int；
6. `H` 以 `branch cmp.ne(load.slot s, K), B, <exit>` 结尾，`K` 为**奇**常量；
7. `u` 在「`s` 为奇数」的假设下，用**局部奇偶格**（见 §2.2）可证为偶。

### 2.2 局部奇偶格

从奇边得到事实「`s` 为奇数」；在 `O` 内顺序求值到 `store.slot s, u`：

| 指令 | 奇偶性 |
|---|---|
| `const.int v` | `v & 1` |
| `load.slot s` | 奇（假设） |
| `Mov` / int→int `Convert` | 继承源 |
| `Add` / `Sub` | 同偶异奇 |
| `Mul` | 任一偶 ⇒ 偶；两奇 ⇒ 奇 |
| `Mod`（除数为常量 2） | 与被除数同奇偶（Python 余数非负，`x%2 ∈ {0,1}`） |
| `BitAnd` / `BitOr` / `BitXor` | 常识规则；无把握一律未知 |

Collatz 的奇数臂 `3*n+1`：`n` 奇 ⇒ `3n` 奇 ⇒ `3n+1` 偶 ⇒ `u` 偶，命中。

### 2.3 语义等价证明

设进入奇数臂时 `s = u0`（奇），计数 `c = c0`。正常路径：

```
B(奇) → O: s = u1（u1 偶，由判据 7）
     → I: c = c0+1
     → H: u1 != K ？   u1 偶、K 奇 ⇒ 真，继续
     → B: u1 % 2 == 0 ⇒ 走 E
     → E: s = u1 // 2（u1 偶 ⇒ 与 u1 >> 1 逐位相同）；I: c = c0+2
```

融合路径：

```
B(奇) → O: 计算 u1；%d = u1 floordiv 2；store s = %d；c = c0+2；jump H
```

两条路径到达 H 时状态相同（`s = u1//2`、`c = c0+2`），后续执行完全一致。关键点：

- **u1 偶 ⇒ u1 != K**（K 为奇）⇒ 跳过 H 的退出检查安全；
- **u1 偶 ⇒ 下一次奇偶分派必走 E** ⇒ 跳过 B 的奇偶检查安全；
- `u1 // 2 == u1 >> 1` 对偶数成立（含负数，floor 除法）；
- 计数 `+1` 两次 ≡ `+2` 一次（int64 回绕下也成立，模 2^64 同余）；
- `O` 里原来的 `store.slot s, u1` 被紧随的 `store.slot s, %d` 覆盖（判据保证中间
  没有对 `s` 的读写），`opt/parity_fuse.cpp` 把它作为死 store 删掉。

### 2.4 实现要点

- 位置：`opt/opt.cpp` 的 `rc_redundant_pairs` 之后（所有 CFG 变换已完成；旋转/非旋转
  两种形状都能匹配 —— 本基线里内层循环未旋转，外层是旋转的）。
- 不新建块：只在 `O` 内追加 4 条（`floordiv`、`store s`、`load t`、`add 2`、`store t` + jump），
  并改写 `O` 的 jump 目标 `I → H`；vreg 用 `fn.vreg_ty.push_back` 新分配（IR verifier 要求
  vreg 定义唯一、下标在 `vreg_ty` 范围内）。
- 常量 2 复用：按 vreg 下标升序找「定义块支配 `O`」的已有 `const 2`（`loopcfg::compute_dom` +
  `dom_has(dom, x, y) = 「y 支配 x」`）；找不到才在 `O` 顶部补一条 `const 2`。
- 调试行号：新指令的 `.loc` 分别取对应源指令（`//2` 取 E 的 floordiv 行、`+2` 取 I 的 add 行），
  所以 DWARF 行表随变换增长（`asm` 输出的 `.Ldbg` 表项 +6），行号语义不变。
- 开关：`PYADAMAS_PARITY_FUSE`（默认开，`=0` 逐字节回退）；已进 `src/driver/build_cache.cpp`
  缓存键 与 `tools/config_registry.def`（experimental/on/key）。
- `=0` 回退验证：用同一编译器 + `PYADAMAS_PARITY_FUSE=0` 编 collatz 与基线编译器产物
  `cmp` **逐字节相同**。

## 3. 生成码对比（collatz，`asm -O2`）

奇数臂（off → on）：

```asm
# off（每步 2 条条件分支；奇数步回 b6 再回 b3）
.Lf0_b8:
    movq $3, %rax
    imulq %rbp, %rax
    addq $1, %rax
    movq %rax, %rbp        # store.slot s1
    # jump bb6
    jmp .Lf0_b6            # c += 1 → 回 b3 再检查退出/奇偶

# on（融合：//2 与 c+=2 进奇数臂，直接回 b3）
.Lf0_b8:
    movq $3, %rax
    imulq %rbp, %rax
    addq $1, %rax
    sarq $1, %rax          # n = (3n+1) >> 1   ← 融合的偶数步
    movq %rax, %rbp        # store.slot s1（原 store 作为死 store 已删）
    addq $2, %rbx          # c += 2
    jmp .Lf0_b3            # 直接回退出检查
```

与 g++ -O2 对 Collatz 的变换逐条一致（`lea/imul`→`add`→`sar`→`+2`）。偶数臂与循环头不变。
注意 vreg 融合生效（`%82 → sarq %rax` 直用，无栈往返）——这依赖 R53/R54 的
`can_fuse_int_bin_temp` 相邻融合路径，本轮不需要改后端。

## 4. 性能

### 4.1 计数口径（cachegrind）

| 指标 | 基线 | parity_fuse | 变化 |
|---|---|---|---|
| Ir | 37,868,940 | 29,540,870 | **−22.0%** |
| 条件分支 | 10,244,723 | 6,913,455 | **−32.5%** |
| 条件误预测 | 1,704,055 | 1,712,601 | +0.5% |
| 误预测率 | 16.6% | 24.8% | — |

误预测**没有下降**（融合把可预测的退出检查换成了更少的迭代，奇偶检查的绝对
不确定性与原来相近），墙钟收益来自 Ir/分支数与迭代次数（与 R43 的结论一致：
该循环的墙钟差距主要由「每步固定开销」而非误预测条数主导）。

### 4.2 pin-min 墙钟（15 轮、ABBA、绑空闲核）

口径同 R43/R51：同一空闲逻辑核 `taskset`、warmup=2、每轮语言顺序打乱 + 奇数轮反转、
报 min（干净样本）/median/p10。`base` = 同一编译器 `PYADAMAS_PARITY_FUSE=0`（与基线产物
逐字节相同），`new` = 默认开；`cpp` = `g++ -O2` 同一源码。

| 窗口 | 用例 | min (ms) | median (ms) | pa/C++ | new vs base |
|---|---|---|---|---|---|
| A（load 3.2/4.2） | base | 13.941 | 14.759 | **1.062** | — |
| | new | 13.214 | 14.016 | **1.006** | **−5.21%** |
| | C++ | 13.129 | 14.086 | | |
| B（load 5.9/7.0，闸门并发） | base | 13.025 | 13.813 | 1.068 | — |
| | new | 12.817 | 13.153 | 1.051 | −1.60% |
| | C++ | 12.192 | 13.028 | | |
| C（官方 `run_compare --pin`，只跑 new） | PyAdamas | 12.4 | 13.3 | **0.99** | — |
| | C++ | 12.6 | 13.1 | | |

判读：`new vs base` 是同一二进制/同一窗口的干净 A/B（−5.2% / −1.6%，两窗口都更快）；
pa/C++ 比值跨窗口的漂移主要来自 C++ 侧 min 抖动（窗口 B 的 cpp 12.192 vs A 13.129），
官方 pin 口径（窗口 C，三语言同轮交替）给出 **0.99**。结论：collatz 从 1.06 降到 ~0.99–1.01，
**≤1.03 目标达成**；墙钟收益 −1.6~−5.2%（视窗口负载），median 同样下降。

## 5. 回归面与验收

- **12 基准 + 6 realistic 产物**：同一编译器 `=0` vs 默认编译，17/18 二进制逐字节相同，
  只有 `collatz` 变化 ⇒ 其余用例**不可能**有回退；collatz 是变快（§4）。
- **asm 变化清单**：`tests/run` 全语料 **748 文件** `asm -O2` on/off 对比 → **0 变化**；
  `bench/compare` 12 + `bench/realistic` 6 = 18 个产物里只有 `collatz` 的 asm/二进制变化。
  即本 pass 在现语料上的作用面 = collatz 一个用例（奇偶分派 + 折半族循环）。
- **12 基准 × 4 档（-O0..-O3）输出 vs CPython**：48/48 逐字节一致（闸门 [5]）。
- **测试套件**：817 ran ok / 0 失败（T5 全量）；修复契约后另跑 clean `--merge`（T0+T1，
  `--no-build`）**全部通过 TOTAL 1:48.04**（suite 242/0、difftest 747/0、check_size、
  binary_size、win64、mn、bench-12x4 48/48）。
- **difftest 全量**（-O0 vs -O2）：747 用例 / 0 不一致。
- **T5 full 闸门**（`--merge --full --no-build`，私有 `build/collatz3` + 私有 suite/固定点目录，
  **TOTAL 13:00.70**）：除 `check_size` 外**全部 PASS** —— suite 817/0、difftest 747/0、
  binary_size、win64（wine 实跑 12 例逐字节）、netbench、cache_key、
  bench-12x4 **48/48 逐字节一致**、pin-realistic、
  selfhost-ast 743/743、selfhost-check 881/881、**selfhost-canonical 417/0**
  （ir_ok 417、asm **429343 行与基线完全相同**）、selfhost-e2e 36/36 + 负例 26/26、
  selfhost-io 全组、**fixedpoint PASS**（stage2 fixed-point：P1==P2、stage2==stage3、
  行为等价 43/48）。
- `check_size` 的失败是**新 pass 未登记 pass 顺序契约**（不是代码缺陷）：已在同一轮内补
  `tools/check_pass_order.py` EXPECTED + `opt.cpp` PASS-ORDER 表（34 个注册点 / 28 个变换）
  + `00-overview.md` pass 数 33→34、cpp 数 243→244；修复后单独复跑 `tests/check_size.sh`
  通过（「文件规模检查通过」）、`check_doc_numbers.py` 5 项通过。

## 6. 风险 / 未验证

- 命中面：只对「奇偶分派 + 一臂是 //2 + 另一臂可证偶 + 计数 +1 + 退出检查」这一族
  形状生效。12 基准 + realistic 里只有 collatz 命中；更大语料见 §5 的 asm 清单。
- 奇偶格只覆盖整数 Add/Sub/Mul/Mod/BitAnd/BitOr/BitXor/Mov/Convert；遇到不认识的
  指令即判未知（保守不融合）。
- 退出检查的常量 K 要求为奇；K 为偶（如 `while n != 2`）时 u 偶不排除 u==K，不融合。
- `u` 的奇偶性以「奇边进入 O」为前提；若 O 有多个前驱即拒绝（判据 4）。
- EH/生成器整函数跳过（保守）。
- 本 pass 不改 CFG 的块数，只改 O 内的指令与一条 jump 目标；对后续 pass（本位置之后
  只有 rc/list_data_ptr/and_chain/arg_hoist 与代码生成）无形状依赖。

## 7. 复现

```bash
# 构建（私有目录）
cmake -S . -B build/collatz3 -G Ninja -DCMAKE_BUILD_TYPE=Release && cmake --build build/collatz3 -j16

# 开关回退（逐字节）
PYADAMAS_PARITY_FUSE=0 ./build/collatz3/pyadamas build -O2 -o /tmp/c0 bench/compare/collatz.py

# pin-min（pa vs C++）
PYADAMAS_BIN=$PWD/build/collatz3/pyadamas python3 bench/compare/run_compare.py --pin --pin-rounds 15 collatz

# 计数
valgrind --tool=cachegrind --branch-sim=yes ./collatz
```

## 8. 负结论 / 后续

- 本轮**没有**改源码（`bench/compare/collatz.py` 不动）：融合完全由编译器推导，
  因此不存在「针对 collatz 的源码特判」。
- 剩余差距：pa/C++ ≈ 1.00（窗口 A 1.006），已在噪声带内；不再追 collatz 的进一步
  变换（如把退出检查与奇偶检查合并成单分支）——收益上限已很小。
- 该 pass 的通用价值在其他「奇偶分派 + 折半」算法（binary GCD、迭代 Collatz 变体、
  parity-based 收敛循环）上可复用；12 基准里没有第二个样本。