# R88：用 R87 原生编译下一代

## 开发入口

本轮主开发入口已从 R80 切至验收过的 R87。已有终端需重新载入环境：

```sh
source build/selfhost-switch/env
command -v pyadamas
printf "%s\n" "$PYADAMAS_NO_FALLBACK"
```

环境指向 `build/selfhost-switch/current/bin`，禁回退值为 `1`。R87 开发种子 SHA-256 前缀 `610b61cd308a7215`。切换仅影响本地构建区，补丁不携带本机路径、开发环境或二进制文件。未删除旧的安装。不要把未载入该环境的普通发行包装器视为禁回退入口。

## 工作方法

1. 以 R87 验收树 `5152612d8ef80127909398811618a83b544571e4` 为基线，不从较早的本地 master 推算接管增量。
2. `selfhost_splice.py gen --l5-only` 生成拼合源码。由 R87 `pyadamas-selfhost build -O0` 直接编译新种子，未调用回退编译器。验收中的 C++ 对照、闸门对拍和参考引导不计入接管结果。
3. 两档使用相同的 791 个程序，分别检查新种子直接编译运行及不带参考编译器的独立包装器。按文件集合核对双通道的状态，新增数不包含额外守卫。实际运行检查输出与退出状态；拒编不算通过。
4. 单独验证链式比较中间项只求值一次、短路跳过后续操作数、空星号展开分隔符与复数不等。重排相邻分片前后比较拼合 SHA-256，并检查 R87 原顶层声明逐段保序。

## 实现与拒编边界

- 比较链把未转换的中间值传到下一次比较，只在前一对为真时计算右值；补齐复数相等、取负、格式化和大整数格式化。展开打印沿用序列转换和分隔符逻辑。
- 字面量属性反射使用已有 getter/setter 分派；轻量自定义异常使用异常值构造路径。支持静态形状的元组返回、泛型类快速扫描和整数枚举值、迭代及显示。
- 生成器返回类型同步到调用点，部分推导式、迭代消费及列表扩展复用用户迭代协议。未开放任意动态回调和 `yield from` 委托。
- C 接口扩充本地声明、标量与缓冲区、外部变量和受支持的变参调用，未知签名在使用点拒编。用户须信任本地 C 声明和依赖。结构体按值、指针解引用、回调跳板等仍不完整。
- 支持部分日期算术和模块运算。保留 `403_decimal` 拒编：试验性循环环境使该例通过，却使 `479_vect_dup_addr_acc` 静默错值，已撤下。未合入无法保证签名或控制流一致的探索性修改。

## 验收记录

最终候选种子 SHA-256 前缀 `7755f2dd8caa5918`。`-O0` 与 `-O2` 均由 661/791 提升至 **693/791（87.6%）**，按文件核对 **+32 / −0**。原生与不带参考编译器的包装器结果一致；余下 98 项均为编译拒绝，无链接失败或运行错值。开发入口留在 R87，未将候选自动设为默认。

唯一一次 `CHECKALL_FIXEDPOINT_FRESH=1 BUILD_JOBS=6 bash tools/checkall.sh --merge --base 99d86d86 --no-build --jobs 14` 返回非零。快速套件 251、差分 181、AST 786、P0 11 通过。参考引导编译因超出 int 的常量和 `Cls` 未声明字段失败，影响 canonical、端到端、I/O、固定点四项。改用现有宽整数解析并在合法的类封闭判据中处理非布局基类。未重复执行整套合并闸门。

独立全量首轮还发现随包 C 源文件依赖工作目录，已恢复从标准库目录解析并将链接库放到引用方之后；`180_codepoint_perf` 的计时布尔值也曾出现首差。未改语料和时间阈值。收敛前后分别核对完整集合，不把计时差异归为成功。

最终源码定点复验：canonical IR 与汇编各 572/572，抽样程序运行 115/115；端到端正例 36、负例 26；I/O 正例 10、负例 3。定向 ASan 覆盖 32 个新增程序、每例两档共 64 次（`detect_leaks=0`），检查标准输出。六组拼合检查与 1200 行限制通过。

单独复验 `bootstrap_fixedpoint2.sh --fixedpoint --standalone --no-cache`：指纹与当前独立测试匹配，P1=P2 汇编逐字节相同，stage2=stage3 二进制相同（SHA-256 前缀 `7537fb4393b52526`），行为等价抽样 16/16。该固定点检查与日常 CLI 是否要求对拍是两个独立条件。

## 新接管的 32 项

| 方向 | 数量 | 程序（省略 .py） |
|---|---:|---|
| 类型、表达式与调用 | 11 | `132_dunder_edges`、`176_unary_dunder`、`22_exception`、`35_syntax_extras`、`395_big_arithmetic`、`396_big_builtins`、`44_bounds_elim`、`531_random_pysig`、`exception_value_roundtrip`、`pep695_generics`、`while_true_return` |
| 日期和标准库接口 | 6 | `143_datetime_timedelta`、`146_datetime_extra`、`238_daily_semantics`、`327_difflib`、`418_fstring_format_once`、`510_stdlib` |
| 枚举 | 4 | `164_stdlib_enum`、`539_enum_abc`、`enum_len_iter`、`enum_str` |
| 生成器与用户迭代 | 4 | `73_lazy_gen_range`、`comprehension_user_iterable`、`list_extend_iterable`、`user_iterable_builtins` |
| C 接口 | 7 | `101_cimport_struct`、`109_extern_var`、`111_varargs`、`181_cimport_codepoint`、`97_cimport`、`98_cimport_buffer`、`buffer_cinterop` |

下一步优先解决支持多种签名的闭包、循环体内流敏感类型、C 结构体与回调等。测试集独立接管率不是通用 Python 兼容率，也不能推出执行速度。
