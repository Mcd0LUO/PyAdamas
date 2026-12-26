#旧版：R88 禁回退自编与独立覆盖

基线：[R88 原生开发](190-r88-native.md)。开发入口 `build/selfhost-switch/current` 仍指向已验收的 R88；`PYADAMAS_NO_FALLBACK=1`。用该入口的原生编译器直接 `build -O0` 编译本轮 L5 拼合源码。未用 C++ 代编失败用例，也未替换默认入口。参考编译器仅用于检查、对照和自举闸门。

## 独立执行实测

| 档位 | R88 |旧版原生 | 无 stage0 包装器 | 新增 / 丢失 | 仍拒编 |
| --- | ---: | ---: | ---: | ---: | ---: |
| `-O0` | 693 | 732 | 732 | 39 / 0 | 59 |
| `-O2` | 693 | 732 | 732 | 39 / 0 | 59 |

口径：Linux x86-64，`tools/selfhost_standalone.py --all` 的 791 个 `tests/run` 程序，按集合比较，不将拒编、额外探针、重复执行或回退计入成功。两档的通过集合一致，独立覆盖 **732/791（92.54%）**，增加 4.93 个百分点。剩余 59 项均明确拒编，没有其他失败状态。

新增项按语义分组（名字省略 `.py`）：

- 生成器、异常与闭包（13）：`118_suspend_expr`、`11_closure`、`122_gen_throw`、`123_finally_yield`、`129_finally_jump`、`12_lambda`、`162_pep479`、`28_yield_from`、`501_generator_semantics`、`66_genexpr`、`exc_binding_cleanup`、`generator_close_error`、`generator_close_order`。
- 结构体与 C 调用（8）：`102_struct`、`212_c_lazy`、`213_dylib`、`214_c_lazy_errors`、`cstruct_construct`、`sizeof_cstruct`、`sizeof_ctype`、`struct_declare`。
- 类与方法（3）：`09_class`、`137_unknown_method_decorator`、`95_method_decorator`。
- 标准库与协议（7）：`166_stdlib_collections_abc`、`252_argparse_help`、`403_decimal`、`515_stdlib_a`、`logging_format_args`、`pathlib_rglob`、`copy_return_specialize`。
- 内建、推断和模板（8）：`237_rc_container_ops`、`33_builtins`、`482_try_float_slot`、`minmax_key_len`、`narrow_falsy_reassign`、`narrow_none_reassign`、`none_inferred_param`、`t_string`。

## 本轮实现与边界

- 生成器跨挂起点保存活跃值，回到 `send` 或 `throw` 分支时重新生成输出地址；清理期间保留返回值，按委托层次关闭。预登记生成器内嵌套定义并计算捕获；区分全局多次赋值的冲突与尚未获得的推断证据。
- 方法装饰器在类体求值时实际运行，方法槽转发给包装函数；修正模块方法位置参数、变参和仅关键字参数绑定，以及变参格式化。
- 标量结构体按字段布局、对齐和拷贝语义处理，惰性 C 调用复用原生符号解析和标量 ABI。该支持不等于任意 C 聚合类型按值传递。
- 模板字符串保留插值源码、转换标志与格式，内部类型名与标准库 `string.Template` 隔离。字典取值恢复同时检查候选读写数和默认值来源；序列循环中仅在受限局部重绑定下修正容器类型。

仍拒编的领域包括裸指针读写、部分 C 回调与聚合类型 ABI、动态类分派、复杂装饰器及部分模块继承。59 项的逐项首错保存在覆盖报告中。未改 `tests/run`、运行时、标准库、C++ 源码、版本号或发布目录。

## 验收与复现

- R88 开发种子 SHA-256：`7755f2dd8caa5918c415dd0722b072ebcb4eac0bedbce47c6909d76dd7d70c10`。
-旧版原生候选 SHA-256：`0e77b83ec1ddf6ebb4eb81ad31bbdd3ed9e3ff51933e8ab755aeae4b6fd9810a`。
- 6 组拆分逆拼与顺序契约通过，分片不超过 1200 行；移动边界前后拼合 AST 一致。
- 对 39 个新增项逐一以 `-O0`、`-O2` 生成 ASan 程序并执行，78/78 通过，`detect_leaks=0`。日志样本初次只比较 stdout，补齐 stderr 后复验；不是全量 ASan 或泄漏检查。
- 唯一一次合并闸门执行 `CHECKALL_FIXEDPOINT_FRESH=1 bash tools/checkall.sh --merge --base 99d86d86 --no-build --jobs 14`。套件 251 项、差分 181 项、AST 786/786、类型检查一致 917/924（通过 85% 阈值）、canonical 572/572（运行抽样 115）、e2e、I/O 和 P0 均通过。`perf` 指令计数不可用，AVX-512 指标跳过。
- **原闸门退出码为 1**，唯一失败是 `selfhost/ir_model.py` 有 1201 行。删去一行新增注释后为 1200 行，`bash tests/check_size.sh` 定点复验通过。没有修改门禁阈值、白名单或测试，也没有重跑整套闸门。注释变化导致行号和种子哈希变化，拼合 AST 不变，以上独立执行与 ASan 结果以重建的最终种子为准。
- 原始合并闸门及最终源码的独立冷复验均达到固定点：P1 与 P2 汇编逐字节相同，stage2 和 stage3 二进制相同，行为比较 16/16。一致性比较对象是同一轮自举的两个阶段，不要求 R88 直接生成的开发种子与参考引导的 stage2 相同。

### 本地复现

在仓库根目录、保留 R88 开发副本与 `build/lead` 参考产物的环境中执行。生成与覆盖命令使用独立目录，不替换开发入口。

```bash
source build/selfhost-switch/env
test "$PYADAMAS_NO_FALLBACK" = 1
d=build/legacy-repro
mkdir -p "$d/amal"
PYADAMAS_TRAIN_SPLICE_CACHE="$PWD/$d/cache" python3 tools/selfhost_splice.py gen --l5-only --work "$d"
pyadamas-selfhost build -O0 -o "$d/seed" "$d/amal/L5_full.py"
for o in 0 2; do
  python3 tools/selfhost_standalone.py --seed "$d/seed" --stage0 build/lead/pyadamas --rt-o build/lead/rt.o --all --opt "$o" --jobs 7 --json "$d/out$o.json"
done
PYADAMAS_SELFHOST_BIN="$PWD/$d/seed" bash tools/bootstrap_fixedpoint2.sh --stage0 build/lead/pyadamas --rt-o build/lead/rt.o --fixedpoint --standalone --no-cache --json "$d/fixedpoint.json"
```

本地证据：`build/legacy-native/candidate-final/` 中的 `coverage.json`、`out0.json`、`out2.json` 和 `fixedpoint.json`。`build/legacy-native/` 中保留 `gate.log`、`recheck-size.log`、`asFinal.log`。

补丁基线：`legacy.patch` 对应 R88 验收树 `2ea6b0bd36f15f5b035ecc23690b30e90c08a436`，`r81-legacy.patch` 对应提交 `99d86d86434a426bb09e30c7d158077eec506246`。只在对应干净基线上选择一个补丁，先 `git apply --check` 再 `git apply`；不要将两份依次应用。
