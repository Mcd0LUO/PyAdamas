# 72 — R29 自举：前端脱糖 99.3%、类型检查 93.4%、asm 29/29、端到端 15/15、str 下标 O(n²)→O(n)（2026-12-11）

> 本轮把 pa 自举从「三件独立原型」推进到「前端链完整 + 类型检查起步 + 后端 29 例逐字节 + 端到端 15 例」；并修掉 R28 发现的 pa str 非 ASCII 下标 O(n²)。

## 0. 闸门

- full：suite **805/0**（+1 新用例）、difftest **734/0**、cache_key 全绿、bench-12x4 **48/48 逐字节**、win64、mn_skeleton、check_size。
- **全量 ASan 805/0**（runtime 改动）。
- 自举 harness：asm **29/29**（15970 行 asm 逐字节）、e2e **15/15**、ast **725/730 逐字节（0 mismatch/0 desugar-gap）**、typecheck **812/869 = 93.4%**。

## 1. 前端第三步：脱糖（`selfhost/desugar.py`，1504 行 pa）

- 移植 `src/syntax/desugar*.cpp` 全部 AST 可见改写：lambda→`__pyadamas$lambda_N`、genexp→`__pyadamas$gen_N`（range 快路径/async）、含 lambda 的推导式、map/filter→推导、`slice()` 折叠、类体 lambda、未知装饰器→`f=deco(f)`、`@global_enum` 别名、`x: big` 精确折叠（pa `big` 复刻 int128）、lambda 形参注解推断。
- `selfhost/frontend.py`（parser+desugar+dump 入口）；trailing main/`__name__` 收口保持 parser 可独立运行。
- 实测：tests/run 中 stage0 ast 成功的 730 文件 **725/730 = 99.3% 逐字节**；mismatch=0、desugar-gap=0、parse-error=0；剩 5 个全是 **dataclass 展开**（typecheck 范围）。frontend 9.66ms/文件。

## 2. 后端第二步：asm 发射器扩展（`selfhost/asm.py` 1046→1824 行 pa）

- 命名槽（int/bool 参数/局部变量，-O0 热度规则提升 6 个 callee-saved，帧布局/序言/CFI/多 return）、多基本块（jump/branch、cmp+branch 融合、`.p2align 5` 回边、逐指令 `.loc/.LdbgN`）、call.direct（SysV）+ `print(int)` 运行时序列；移植 stage0 `assign_vreg_slots`（块级 live 不动点 + 区间线性扫描）与 alias/延迟常量/融合。
- `src/ir/ir.cpp`：`dump_ir` 每条指令追加 ` ; <ty> @<line>`（仅调试 dump，不改 codegen）——成为自举输入契约；harness 探测缺失即 exit 2。
- 实测：`tests/selfhost/asm_cases/` **29/29 逐字节一致（15970 行 asm）**、运行等价 29/29、重复发射确定；固定 10 个子集开关（`PYADAMAS_NO_RA=1` 等，显式可回退边界）。
- **边界**：默认环境槽→寄存器映射未建模；帧记录/str/容器/类/异常/浮点/-O1+ 未覆盖（不支持 op 一律 exit 2，绝不静默错值）。真语料 735 文件自动扫描：逐字节 2、因不支持报错 730、1 例融合差异（已知）。

## 3. 类型检查起步（`selfhost/typecheck.py`，2537 行 pa）

- 消费 parser 裸 AST：标注函数签名（位置/仅位置/kwonly/默认值/vararg）、调用实参与返回、undefined name、del 后使用、缺失 return、break/continue/await 越界、nonlocal、list/dict 元素与键、内建方法表、print/len/range/int、if/while/for/try(with-else)/with、class self、dataclass v1 反例；未建模语义保守放行（unknown 传播）。
- 对拍：**positive 752/752 零误报**、negative 60/117、首条错误行对齐 **57/60 = 95%**、总一致 **812/869 = 93.4%**。
- 漏报聚类（下一轮）：class 字段/方法类型、enum/dynattr、cimport/struct、big 算术、match 模式、None 窄化、生成器/异常类型、装饰器推断。

## 4. 端到端串联（`selfhost/pa_compiler.py`，745 行 pa + `tools/selfhost_e2e.sh`）

- 源码拼接（parser.py + asm.py + pa_compiler.py = 4497 行）→ stage0 编译单二进制；pa_compiler 把 pa 源码直接编成 x86-64 asm（int 子集：四则/floor `// %`/if/while/break/continue/and-or-not/函数/递归/互递归/print 三形态）。
- 实测：**e2e 15/15**（stdout 与 CPython 逐字节、退出码一致、.s 确定性、stage0 交叉校验 15/15）；负例 5/5 exit 2 有定位；编译 0.97ms/例（parse 652us / lower 196us / emit 126us，整链成本在 cc 51.5ms）。
- 负结论：与 stage0 `asm -O0` 逐字节的 canonical 路径未接通（需先补 `selfhost/lower.py` 忠实 IR 模板 + asm2 扩展）；已写入 README TODO。

## 5. 性能：pa str 非 ASCII 下标 O(n²)→O(n)（`runtime/rt_str.c`）

- 根因：`s[i]` 在非 ASCII str 上每次线性扫描 → 大源码/文本 O(n²)（R28 lexer 在 581KB topics.py 上 30s+、RSS 7.7GB）。
- 修：懒码点偏移表（渐进 int32、容量倍增、上限 1M 条=4MiB/串）+ 正向/反向扫描 hint（反向带一致性校验，非法 UTF-8 fail-closed 回退线性）；SSO/只读字面量/超大串回退旧路径；修 `pa_str_iadd_slot` 索引表泄漏。开关 `PYADAMAS_STR_CP_INDEX` 默认开、`=0` 回退；M>1 并发模式禁用（fail-closed）。
- 实测：581KB 顺序 `s[i]` 求和 **148s+ → 0.02s**；131KB 12.4s→0.01s；1.2M 码点 0.13s（hint 路径）；12 基准 taskset 交替 7 轮 **1192.85→1188.92ms（−0.3%）**、fasta −3.0%、wordfreq −2.9%；新用例 `tests/run/str_cp_index.py`；全量 ASan 805/0。

## 6. 集成/组织

- 合并接口漂移修复：`parser.emit_module`→`dump_module`、`asm.parse_source`→`parse_ir_source`（避免拼接重复定义）；tcp 的 parser 改动以上一轮脱糖版为基合并（pannot/labels 由 ArgRec 派生，ast 输出保持 725/730）。
- 清理遗留：删除 5 个陈旧 worktree（p15-*/perf/scan*）与 **83 个已合并分支**；仓库仅主树 + 本轮分支。

## 7. 下一步

1. **typecheck 漏报**：class/字段/方法类型、None 窄化、match 模式、cimport/struct、生成器/异常类型、装饰器推断（目标 97%+）。
2. **canonical 路径**：`selfhost/lower.py`（AST→忠实 IR 模板）接通「pa 编译器 asm 与 stage0 逐字节」；asm2 扩帧记录/容器/字符串。
3. **dataclass 展开**（typecheck 期）→ ast 对拍 730/730。
4. **for/list/float** 进 pa_compiler 子集（覆盖 tests/run 更多程序）。
5. 继续 12 基准/realistic 性能轮与编译速度项。
