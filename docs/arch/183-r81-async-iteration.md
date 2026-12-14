# R81：用自举编译器开发下一版（2026-12-13）

开发基线为本地 `master` 的 `99d86d86`，即已合入的 [R79](181-r79-threads.md) 与 [R80](182-r80-async.md)。**当前启用 R80，R81 在隔离目录验收。** 不修改系统 PATH，不替换参考编译器，不关闭默认等价检查。

## 开发入口

```bash
bash tools/selfhost_switch.sh --status
source build/selfhost-switch/env
pyadamas run -O2 tests/run/154_nested_await.py
pyadamas run -O2 tests/run/131_async_aiter.py
```

上述命令针对已装配并启用的本地开发目录。新终端须重新 `source`，也可直接调用 `build/selfhost-switch/current/bin/pyadamas`。在 R80 上，第一例禁用回退也能运行；第二例会输出自举拒编诊断、自动回退并成功执行。`PYADAMAS_FORCE_STAGE0=1` 可让单次命令直接走参考编译器。`PYADAMAS_NO_FALLBACK=1` 不等于独立安装：有 stage0 时仍有汇编等价检查。

R80 启用后在实际目录重验，canonical 572/572，e2e/io 46/46，默认两档 791/791；`-O0` 自举接管 303，`-O2` 接管 211。旧包保留在本地状态目录的 `artifacts.before-99d86d86`，旧环境文件也已备份。

## 自举开发验证

从源码拼接 R81，使用已启用的 **R80 原生种子** 直接编译下一版，不经过包装器的 C++ 回退。复现时 `work` 应为新目录：

```bash
source build/selfhost-switch/env
work=build/r81-repro
python3 tools/selfhost_splice.py gen --l5-only --work "$work"
pyadamas-selfhost build -O0 -o "$work/seed" "$work/amal/L5_full.py"
for opt in 0 2; do
    python3 tools/selfhost_standalone.py --seed "$work/seed" --rt-o "$PYADAMAS_RT_O" --opt "$opt"
done
```

Linux x86-64，Xeon Gold 6252，cc 15.2.0，GNU as 2.46。SHA-256 前 16 位：启用的 R80 `c963df02208a053c`，它编出的 R81 开发种子 `3ef54ae18fb2ef6f`；按[标准装配流程](../../tools/README.md#无回退验收r81) 由 stage0 0.952 `70744354ea235535` 构建的 R81 隔离候选 `3b56361112d6ead9`，运行时对象 `6a601688556def21`。两种构建分别通过两档、两驱动的 120 个强制程序和 9 个附加例，以及 `-O2` 的流水线探针；完整语料统计采用标准装配候选。

## 本轮实现与边界

- `29_async_comp`：异步列表、集合与字典推导式复用 `async for` 取值和异常处理。累积容器与外层同步迭代源跨挂起保存在帧槽中。支持过滤和与列表、range 的混合循环。推导式变量使用独立作用域。
- `131_async_aiter`：协程方法可更新接收者字段。同步 `__aiter__` 可以返回异步生成器，也可以返回带异步 `__anext__` 的迭代器。覆盖 `break`、`continue`、正常结束与 `else`。
- `133_asyncgen_expr`：为内部生成的非捕获异步生成器预分配创建包装与恢复函数，根据调用实参细化元素类型；首层迭代源在创建时求值，元素按需生成。
- [独立样例](../../tests/selfhost/standalone_cases/async_iteration.py) 覆盖重复进入、变量遮蔽、字符串堆值、混合循环及空源。显式 `await` 子表达式、嵌套推导式中的二次挂起、需要捕获外层局部的惰性生成器仍拒编，不把同名全局变量当作捕获值。

## 验收结果

**无 stage0：578/791（73.1%），R80 的 575 个全部保留。** 原生种子与包装器、`-O0` 与 `-O2` 四份逐例状态一致。按 R80 相同的合流与参考输出约定执行，不加 `--imports`。新增三个程序全部进入强制守卫。另有 203 个入口拒编和 10 个依赖拒编，无错值或运行故障。

| R81 默认交付 | 对照通过 | 实际自举 | 回退 | 种子拒编 / 汇编不符 / 链接失败 |
|---|---:|---:|---:|---:|
| `-O0` | 791/791 | 303 | 488 | 204 / 217 / 67 |
| `-O2` | 791/791 | 211 | 580 | 204 / 321 / 55 |

逐例复查：三个新增程序从“种子拒编”转为“汇编不符”，有 stage0 时仍回退。实际自举接管集合与 R80 相同。没有以关闭等价检查换取接管率。

- 工具单测 25 项通过，切分指纹、定义顺序和单片 ≤1200 行通过。标准装配 canonical 572/572，M4 优化汇编 570/572，e2e/io 46/46。
- 仓库外带空格目录、无 stage0、两种 IR 交接方式 × 两驱动 × 两档 × 4 例，共 32 次通过。外层局部捕获同名全局、嵌套异步推导、显式等待和方法取值 4 类负例两档 8 次按预期拒绝。
- 使用现有 `rt_asan.o`、`--asan`、`ASAN_OPTIONS=detect_leaks=0:halt_on_error=1` 运行 11 个相关程序 × 两档，22 次通过。未验证无泄漏。
- 一次 `CHECKALL_FIXEDPOINT_FRESH=1 BUILD_JOBS=6 bash tools/checkall.sh --merge --base 99d86d86 --no-build --jobs 14`，`PYADAMAS_SELFHOST_BIN` 指向 R81 隔离候选，耗时 6 分 45 秒，退出码 0。quick 251、差分 181、AST 786、canonical 572（实跑 115）、P0 11 通过。perf 权限不足，AVX-512 计数跳过。
- 无缓存命中的固定点：P1 与 P2 汇编逐字节相同，stage2 与 stage3 二进制相同（SHA-256 前 16 位 `c555df1acd68f785`），行为与汇编等价抽样 16/16，独立守卫指纹与源码一致。
