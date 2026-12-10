# 70 — R28 自举启动：前端词法/语法 + 后端 asm 原型 + 构建规模基座（2026-12-11）

> 本轮起目标转向**自举前后端**：编译器前端/后端用 pyadamas（pa）重写，由 stage0（C++ 编译器）编译，逐字节对拍 stage0 输出；runtime 保持 C。
> 关键结论：**自举后构建 ~100k 行 pa 编译器，J=8 冷 ~5s、热 ~0.35s**（当前 C++ clean ~200s、ccache warm 3.5s）；改一行模块增量 ~0.1–1s。

## 0. 闸门

- full：suite **804/0**、difftest **734/0**、cache_key **111/111**、bench-12x4 **48/48 逐字节**、win64、mn_skeleton、check_size；**ASan 全量 804/0**。
- 修：cache_key_test 对 `PYADAMAS_CC_FLAGS` 的翻转值（"1" 不是合法 cc 参数 → 用 `-g`）；重编集成树后 cache_key 全绿。

## 1. 构建规模基座（`bench/selfhost/`，docs/arch/69-selfhost-scale.md）

| 规模 | 单模块冷构建 | 备注 |
|---|---|---|
| 10k 行 | **1.67s**（5988 行/s） | |
| 30k 行 | 5.28s | |
| 60k 行 | 11.69s | |
| 100k 行 | **20.91s**（4782 行/s） | RSS 1213MiB、产物 34.8MiB |

- log-log 斜率 **1.098**（轻微超线性）；`check`（前端+类型检查）100k 仅 **1.20s = 83k 行/s（5.7% 总时）**，瓶颈在 lower/opt/codegen + as/ld。
- 单函数块轴：opt 增量 640→5120 分支斜率 **1.977**（5120 if ≈10k 块：O2 3.59s、opt 占 3.00s=6.08× O0）。**预算：单函数软 ≤1280 分支（≈2.5k 块），硬 ≤2560；单模块 ≤30k 行**（真实 stdlib 最大函数 44 分支，远离拐点）。
- 模块函数轴：斜率 0.983，4000 函数/36k 行无拐点。
- **自举模拟 35 模块 / 98k 行：J=1 14.06s、J=8 4.96s（2.83×，19.8k 行/s）、全缓存热 0.35s**；产物/输出 sha 9/9 一致（O0/O2/并行三模式）。
- 结论：自举编译器若做模块拆分 + 缓存 → 冷构建比 C++ 快 **~25–40×**、热构建快 ~10×；单模块不拆则 20.9s/1.2GiB（仍快于 C++ 冷构建但内存不划算）。**缓存是 P2 必做项**。

## 2. 前端自举：词法器（`selfhost/lexer.py`，1001 行 pa）

- 1:1 移植 `src/syntax/lexer.h` 全部词法语义（缩进栈/续行/三引号/转义解码/f-string PEP701/数字宽度/CRLF/BOM/字节列号/INDENT-DEDENT 抑制/NUL 截断）。
- 对拍（stdout 逐字节 + 退出码）**tests/run 735/735、CPython 3.14 stdlib 626/626、stdlib 51/51、tools 16/16、tests/fail 109/109、tests/strict 24/24 = 100%**；手工边界（BOM/CRLF/代理区/u64/复数/f-string 嵌套/13 类词法错误）全一致。
- 性能：`build selfhost/lexer.py` 20–26ms；单文件 8030 token 31–40ms vs stage0 15–21ms（1.6–2.0×，含进程启动）；735 文件整批 3.97s vs 2.47s（1.61×，≈185 文件/s）。
- 负结论/注意：pa `chr()` 不接受代理码点、f-string 插值遇 NUL 截断 → 需 surrogateescape 绕行；`str` 非 ASCII 下标 O(n)（见 §5）。

## 3. 前端自举：解析器（`selfhost/parser.py`，2743 行 pa）

- pa 实现词法（自带最小 tokenizer）+ 递归下降（语句/表达式/class/def/装饰器/try/with/match 模式消费/f-string 子解析）；AST 用通用 Node/Group，dump 逐字节对齐 `src/common/ast_dump.cpp`；`/dev/stdout` + latin-1 保 bytes 字面量原始字节。
- 对拍：裸解析（不含 desugar/typecheck）**tests/run 730/730、CPython 626/626、仓库 stdlib+tools+bench+modules 73/73 = 100% 逐字节**；对 stage0 完整 `ast`（含 desugar）**677/730 = 92.7%**，剩余 53 个全部是 parser 之后的 desugar/TC 改写（genexp/lambda 脱糖 34、big 字面量 8、dataclass 5、装饰器 5、slice 1）→ parser 本身 0 差异。
- 性能：`build parser.py` 36ms；17.5ms/文件 vs stage0 ast 14.3ms（1.22×，P1 预算 ≤3×）。
- 关键修复：581KB 非 ASCII 文件触发 pa str 下标 O(n) → O(n²)（30s+、RSS 7.7GB）；按 `len_bytes(src)!=len(src)` 切 char 列表快路径后 **132ms** 且逐字节一致。

## 4. 后端起点：asm 发射器（`selfhost/asm.py`，1046 行 pa）

- 输入 stage0 `ir -O0` 文本 IR + 源路径，按 opcode 通用发射：IR 解析、vreg live interval + 线性扫描槽分配、帧布局、字符串 FNV-1a+mix64 hash、模块/全局/函数符号 mangling、RC inc/dec 内联、fresh_label 编号、数据段顺序、调试表/libc main/shim。
- 对拍：`tests/selfhost/asm_cases/` 9 例（空模块/常量返回/算术/函数）**9/9 逐字节一致（4174 行 asm）**，`as --64` 接受、重复发射 md5 相同；harness `tools/selfhost_asm_diff.sh` 0.55s。
- 文档 `docs/arch/69-selfhost-asm.md`：asm 确定性契约（可依赖 hash 公式/符号/label 编号/帧/调试表；不可依赖 `.file` 绝对路径）。**边界**：仅 -O0 子集（无命名槽/multi-block/runtime 调用/类/异常/-O1+）；IR 文本 dump 不是稳定 ABI，fixed-point 需固定编译目录或归一化。

## 5. 增量构建（`tools/incbuild.sh`，docs/arch/69-r28-incbuild.md）

- 调研结论：pa 的模块级增量此前**已成立**（编译单元=模块；modcache 键=名字+版本+源码哈希；manifest 逐字段校验 + 依赖接口哈希）。改实现→只重编该模块；接口变→失效「该模块+直接导入方」。
- 本轮：modcache 目录键追加工具链指纹分桶（`-t<hex>`，服务 stage0/1/2 轮换，切回直接命中）；补缓存键缺口（`PYADAMAS_CC_FLAGS`、`PYADAMAS_CROSS_CC` 折进 toolchain_id）；`PYADAMAS_TIMING` 增 load/prepare 诊断。
- 实测（10,120 行/41 单元链，5 次中位）：冷 465ms、热 56ms、**改叶子/中间实现 104/106ms（仅重编 1）**、改入口 71ms、改接口 210/212ms（重编 2）、全量 449ms；工具链 A→B→A：348ms→56ms（6.2×）。外推 100k 行/300 模块改一行 ≈ **0.6–1s**（优于 ccache 5–10s）。
- 扇入风险：中心模块接口变更 ≈ 近全量（21 导入方重编）——自举源码排期要计入。

## 6. 下一步

1. **修正 str 非 ASCII 下标 O(n)**（runtime/后端：pa str 索引应 O(1) 或至少不 O(n²)）——直接影响自举编译器处理大源码/字符串的性能。
2. desugar 自举（`selfhost/desugar.py`）：把 ast 对拍从 92.7% 推到 100%（lambda/genexp/slice/dataclass/装饰器）。
3. asm 子集扩展：命名槽（参数/局部变量）+ 多基本块（if/while）+ runtime 调用（print/容器）→ 覆盖 tests/run 的简单程序。
4. 前端+后端串联成 `selfhost/pa_compiler.py`（lexer→parser→typecheck？→asm），先对拍「tests/selfhost/cases」小程序的 asm/行为。
5. 类型检查（typecheck）自举：体量最大，先做子集（标注基本类型 + 函数签名 + 容器）+ 对拍 check 结果。
