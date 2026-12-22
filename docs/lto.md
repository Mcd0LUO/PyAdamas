# P32 跨模块 LTO（入口直接导入的严格封闭世界子集）

P32 提供一个显式 opt-in 的真实跨模块链接期优化最小闭环：`PYADAMAS_LTO=1` 时，`build`/`run` 的 `-O2`/`-O3` 在 Linux x86_64 SysV 上，把入口对同一模块纯整数叶函数的直接调用替换为常量返回、参数直传或二元整数运算，从而消除跨模块间接调用。优化基于同次编译的优化后 IR 提取的模块摘要；默认（未设置 `PYADAMAS_LTO`）O0/O2/O3 行为与产物不变。

## 范围与开关

- 仅 `build`/`run`、`-O2`/`-O3`、`x86_64-sysv`、非 `--asan`、非 `-c` 编译；`O0`、`asm`/`check`、Win64、AArch64、`--asan` 与 `compile-only` 路径完全忽略 `PYADAMAS_LTO=1`。
- 显式开关：`PYADAMAS_LTO=1`；其他值或不设置均关闭。默认路径不读取摘要、不重编入口、不使用 LTO 临时目录。
- 首版不组合 PGO：同时设置 `PYADAMAS_LTO=1` 与 `PYADAMAS_PGO_*` 时，P31 按 [pgo.md](pgo.md) 忽略 PGO；LTO 只走本文件的封闭世界子集。两者没有交互优化。
- 不修改 runtime/ABI、版本、包管理、pya-lsp、旧黄金或默认优化管线；不传 `-flto`/`--gc-sections`，不拼源码，不对汇编做正则改写。

## 严格封闭世界子集（证明条件）

只有以下条件全部成立时，入口 `__pa_main` 中的调用才会被改写；任一条件不满足即保持原来的间接调用和模块初始化路径。

1. **入口导入形状**：入口源码恰好有一个顶层 `from <module> import name[, name...]`；不允许别名（`as`）、`*`、第二个 import（包括嵌套在函数里的 import）、`import <module>` 或动态/反射调用。反射检测走结构化 AST（`Name(...)`/`Attribute(...)` 及分组子节点，含别名、空白与属性访问），拒绝 `globals`/`locals`/`vars`/`dir`/`getattr`/`setattr`/`delattr`/`hasattr`/`eval`/`exec`/`compile`/`__import__`/`importlib`/`builtins`/`__builtins__` 及 `__dict__`/`__getattribute__`/`__setattr__`/`__delattr__`/`__class__`/`__mro__`/`__subclasses__`/`__globals__`/`__code__`/`__closure__`/`__loader__`/`__spec__` 等名字/属性；入口可以有其它普通语句和辅助函数，但只优化 `__pa_main` 中的调用。
2. **依赖模块形状**：被导入模块源码顶层只允许普通 `def`；不允许 import、类、赋值、表达式语句、默认参数、`*args`/`**kwargs`、装饰器或合成方法。所有顶层函数必须签名精确为全 `int` 参数并返回 `int`，且为单基本块、只含参数 `load.slot`、`const.int`、`mov`、`bin.add/sub/mul/and/or/xor`、`return` 的纯叶函数（二元运算的两个操作数必须直接来自参数；含常量操作数的函数不会被摘要，模块走保守回退）。
3. **模块初始化与不可重绑定**：模块 `__pa_init` 必须是单块，只含 `__name__`/`__file__` 的 `const.str` 初始化、`func.addr` 到函数全局的唯一赋值、配对的 `pa_rc_inc`/`pa_rc_dec` 和返回；每个导出函数全局在模块内所有函数中恰好写一次（就是该初始化赋值），模块函数不得写任何全局、不得调用。模块摘要由同次编译的优化后 IR 提取；LTO 模块编译绕过普通 modcache，在当前入口临时目录下重编 `.s`/`.o`，不读取/写入旧摘要缓存，避免脏缓存混用。
4. **入口调用点的绑定与支配证明**：入口 IR 恰好有一个 `import.module`；对每个候选函数，局部函数全局只有一个 `store.global` 写，其值来自对应 `load.global <module>.<name>`，该 extern 模块全局在入口中没有任何写，局部函数全局在所有入口函数中没有第二个写。入口 `__pa_main` 的 CFG 必须能证明精确顺序 `import.module` → extern `load.global` → 局部 `store.global` → 被调 `load.global` → `call`：各指令所在块按后继/前驱计算可达性和支配关系，前一条必须支配后一条（同块还要求指令下标严格递增），不再用线性块号猜测；任一环节不支配或不可达即拒绝。入口 IR 拒绝 EH（`eh.*`/`setjmp`）、生成器、`observable_frames`、handler/closure 标记、`rw_slot`/`guarded_index` 隐式写回以及 `.extern` 读写/调用和任何写入带点号 extern 模块全局的操作。调用点只能是 `__pa_main` 中 `call`（间接）且结果类型为 `int`，被调 vreg 唯一定义为上述局部函数全局的 `load.global`；调用实参个数与摘要的精确签名一致，全局函数类型与摘要签名逐字相等；逐个实参必须具有唯一 `int` 类型定义且该定义支配调用点。模块摘要同时核验被调函数的形式参数槽：参数槽合法、类型为 `int`、互不重复，二元摘要的参数下标必须在形参范围内。
5. **同次源快照与保留语义**：LTO 入口在首次编译前读取只读源文本快照，入口重编使用同一快照（不因两次编译之间文件内容变化而消费旧摘要）；模块摘要来自同次模块编译。只把该 `call` 指令替换为 `const.int`、`mov` 或 `bin.*`；`import.module`、模块初始化、模块对象链接、函数全局绑定与 RC 操作全部保留，因此模块初始化依赖和顺序不变。实参求值指令全部保留在调用点之前，参数副作用与顺序不变；常量返回时实参指令仍保留。模块函数本身仍是纯整数运算，不含可抛异常调用或全局副作用。若设置 `PYADAMAS_VERIFY_IR`，摘要存在时会对改写后的入口 IR 再执行一次 `verify_pass_ir`。

## 实现位置

- `src/driver/lto.py`（manifest 名 `pc_lto.py`，位于 `pc_mod.py` 后）：源码封闭世界校验、模块 IR 摘要提取、入口绑定证明与 IR 调用替换。
- `src/driver/compiler.py`：优化后、后端发射前调用 `lto_compile_hook`；模块模式提取摘要，入口模式在模块闭包完成后应用摘要。
- `src/driver/cli.py`：仅在 `build`/`run` 的合格条件设置 `build.lto_active`；模块闭包完成后用摘要重编入口；LTO 临时文件清理只在本次 LTO 构建登记的清单上进行。PGO 训练/消费环境变量（`PYADAMAS_PGO_TRAIN`/`PYADAMAS_PGO_PROFILE`）下 `pc_requested_workers` 强制单 worker，避免并行代码生成绕过 schema。
- `src/driver/mod.py`：LTO 模式下模块绕开普通 modcache、按当前源码重编；每个模块在本次构建独占创建的 `lto-<pid>-<seq>` 目录内写明确的 `mod-<hash>.s/.ir/.o` 并登记，失败与正常结束都只删除登记文件、再仅 `rmdir` 空目录；不启用 LTO 时不遍历或修改任何 `lto-*`/入口临时目录。
- `src/driver/base.py`：`BuildContext` 增加默认关闭的 `lto_active`、`lto_base`/`lto_dir` 与入口源快照字段。
- `bootstrap/interfaces.py`：补齐 `pc.ir` 对 `ir_func_succs`、`ir_func_preds`、`ir_dominators`、`ir_dominates`、`ir_set_number`、`ir_reset_inst`、`ir_inst_rebuild`、`verify_pass_ir` 的声明。

## 使用与对照

候选编译器按实际构建填写（例如 `build/native/pyadamas`）；基线 `build/solo/arch/p31-32/base/pyadamas` 只读，不具备 LTO 能力。

```bash
COMPILER=build/native/pyadamas
SRC=build/solo/arch/p31-32/lto_hot.py

# 对照：关闭 LTO
PYADAMAS_LTO=0 "$COMPILER" build -O2 -o /tmp/lto_base "$SRC"
# 候选：显式开启 LTO
PYADAMAS_LTO=1 "$COMPILER" build -O2 -o /tmp/lto_cand "$SRC"
python3 "$SRC"
/tmp/lto_base
/tmp/lto_cand
```

`build/solo/arch/p31-32/lto_hot.py` 通过 `lto_lib.py` 导入 `add`/`xor`/`const_step`，在 2100 万次循环中调用；适合检查入口调用消除、输出和尺寸对照。

临时 A/B 计时统一使用 `build/solo/arch/p31-32/ab.py`：接受两个已编译二进制路径，默认固定核 39、15 轮、`pinbench.measure_case`，记录二进制 SHA-256、工作目录、相同输入参数、输出和 stats；可传 `--workdir`、`--arg`（可重复）或 `--args ...`（置于最后）和 `--json`。

```bash
python3 build/solo/arch/p31-32/ab.py /tmp/lto_base /tmp/lto_cand \
  --workdir . --json /tmp/lto_ab.json --name lto_hot
```

## 临时证据（参考 wrapper，非正式性能）

在临时 Python 参考 wrapper 上编译 `lto_hot.py`（非 lead 的正式候选构建）：

- 控制入口（`PYADAMAS_LTO=0`）入口汇编有 3 个 `call *`；LTO 入口汇编为 0 个；两者都保留 1 个 `call pa_import_module`，模块汇编仍含 `pyadamas$lto_1lib$v$0$g$add` 与 `...$init`。
- 该次编译控制/LTO 可执行文件大小分别为 916584/916608 字节（模块仍被链接；LTO 只替换入口调用，不做模块级死代码删除；布局/对齐可能带来小幅尺寸差）。
- `ab.py` 3 轮 sanity：base 177.56 ms，candidate 31.72 ms，ratio 0.179，输出一致。正式数据由 lead 用同一 `ab.py` 统一测量。
- LTO 临时目录在成功与模块编译失败路径均只登记并清理本次生成的文件/空目录；控制路径的正常模块缓存不属于 LTO 临时树。

## 回归与门控

- [bootstrap/test_lto.py](../bootstrap/test_lto.py)：7 项；合成模块/入口 IR 的摘要提取与三种替换（常量返回、参数直传、二元运算），参数副作用/`import.module` 保留，模块/入口重绑定、extern 写、别名/双导入、默认参数、非纯函数、初始化额外调用、EH/隐式写回、非 int 实参、非支配绑定、形式槽类型不匹配等负例。
- [bootstrap/test_lto_native.py](../bootstrap/test_lto_native.py)：3 项；接受候选 binary 路径；真实 `build -O2/-O3` 正例、CPython 输出对照、入口 `call *` 消除、模块初始化和符号保留、O0 回退；模块重绑定/浮点签名/双导入负例保持间接调用和输出一致；共享同一普通 modcache 先普通编译再改依赖内容用 LTO，核对新源码生效、无旧摘要串档、成功/失败后无 LTO 临时树残留。
- Gate lanes：`test_lto`、`test_lto_native`（native 传候选 compiler）；P31 对应 `test_pgo`、`test_pgo_native`。
- 快速验证：`python3 -m unittest bootstrap.test_lto`；候选重建后：`python3 bootstrap/test_lto_native.py build/native/pyadamas`。

## 限制

- 只优化入口 `__pa_main` 到单个直接导入模块的调用；不优化模块到模块、入口辅助函数、多个导入模块、循环导入或间接函数值调用。
- 不做函数身份守卫回退、不删除模块对象/函数/全局，不改变模块初始化；不支持 `list`/类/容器/浮点/unknown/异常/生成器/反射/动态写/默认参数/装饰器/变量参数。
- 不处理 `bin.div/mod/pow/shl/shr` 或含常量操作数的二元摘要；不支持嵌套表达式、多块函数或调用。
- 首版不与 PGO 组合；不改变 O0/Win64/AArch64/`--asan`/`asm`/`check`/compile-only 路径。
