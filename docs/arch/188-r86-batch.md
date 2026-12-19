# R86：三组拒编用例的独立覆盖

2026-12-14，Linux x86-64，Xeon Gold 6252，cc 15.2.0，GNU as 2.46。基线为 [R85 验收树](187-r85-behavior.md) `0e4269eefbb3d758d8224701a5db0b49afc1c706`。使用私有装配目录，不切换当前 R80 开发安装。

## 范围和实测结果

按 R85 的首次诊断固定三组共 106 个程序。一个程序即使触发多种问题也只统计一次；通过要求同一程序在 `-O0`、`-O2` 以及原生和无参考包装两条路径均成功，输出与退出码符合原始期望。改进报错或暴露下一个阻塞不算通过。

| R85 首错分类 | 目标 | 独立新增 | 仍拒编 |
|---|---:|---:|---:|
| 导入与模块接口 | 40 | 9 | 31 |
| 类与方法 | 37 | 7 | 30 |
| 注解与函数值 | 29 | 11 | 18 |
| **合计** | **106** | **27** | **79** |

`234_re_opt` 原属运算与数值组，因分支全局推断和匹配空值打印一并修复。算上它共新增 28 个，无旧通过项丢失。本轮没有改变 R85 的驱动策略。

| `tests/run`（不带 `--imports`） | R85 | R86 | 两档差异 |
|---|---:|---:|---:|
| 独立通过 / 默认接管 | 610/791 | 638/791（80.7%） | 0 |
| 拒编 / 回退到参考 | 181 | 153 | 0 |
| 默认交付符合预期 | 791/791 | 791/791 | 0 |

逐项核对过两个档位的通过集合和回退集合；不是只比较总数。最终自举种子 SHA-256 前缀 `6dc5724c710b8b96`，R80 开发路径构建的种子 `8fbf0222a3435738`。两条路径都通过 180 个原语料守卫、10 个附加例与线程管线。

## 实现和限制

- **模块**：分开保存导入成员原名与本地绑定名；显式 `from python import` 调用走原有桥接协议，支持带别名的模块、点分子模块和可描述的容器参数。此类程序仍需对应运行时环境，不能据此声称脱离 Python 依赖。新增部分 `random` 入口。
- **类和字段**：数据类默认值、工厂、字段反射、抽象方法约束、位置模式及子类检测。支持的数据类转换复用字段字典，不承诺任意嵌套对象深拷贝。隐式字段只在当前实现可承载时扩展；未定型可调用类字段、跨动态类型的字段算术仍保守拒绝。
- **函数值与闭包**：保留 lambda 默认值，处理装饰后的重绑定、函数字段、非局部共享单元与跨层捕获。推导式用定长元组解包，并按推导局部槽解析函数。
- **数值与内存**：缓冲区整数和浮点读写、复数访问器、带符号和无符号比较、生成器及协程列表。浮点缓冲写入使用浮点参数寄存器；函数、集合、缓冲字段按堆类型释放。
- **保留的缺口**：局部类及其作用域、枚举、复杂 MRO、动态模块类的可变参数、部分时间与系统接口、部分装饰器、无法证明签名的链式调用等。未用忽略异常、改期望或把回退计入独立通过的方式清零。

## 复现

从仓库根目录执行。先按 [工具说明](../../tools/README.md) 准备参考编译器及运行时。增量对照需要保留 R85 报告目录。

```bash
set -e
out=build/r86-test
bash tools/selfhost_switch.sh --build --root "$out" --stage0 build/lead/pyadamas
pkg="$PWD/$out/artifacts"
for o in 0 2; do
  python3 tools/selfhost_standalone.py --all --opt "$o" --seed "$pkg/bin/pyadamas-selfhost" \
    --stage0 build/lead/pyadamas --rt-o build/lead/rt.o --jobs 8 --json "$out/out$o.json"
done
python3 tools/selfhost_switch_verify.py --artifacts "$pkg" --tests-run-target 0 --jobs 10 --json "$out/delivery.json"
python3 tools/selfhost_delta.py build/r85-coverage "$out" --limit 0 --json "$out/delta.json"
```

新增独立守卫：`165_stdlib_abc`、`207_cpy_math`、`208_cpy_json`、`209_cpy_str`、`210_cpy_exc`、`211_cpy_marshal`、`21_decorator`、`234_re_opt`、`344_vect`、`367_fixed_int_u64_sort`、`39_match_advanced`、`430_exc_local_slot_cleanup`、`505_comprehensions_scope`、`529_pysig_merge`、`532_pysig_ret_specialized`、`60_param_types`、`80_random_extra`、`93_gen_exc_rc`、`96_unknown_rc`、`buffer_basic`、`buffer_class_field`、`complex_accessors`、`dataclass_asdict`、`dataclass_field_factory`、`dataclass_v3_frozen_const`、`func_type_field`、`lambda_params`、`selfhost_affix_decode_text`。

## 验证

驱动和工具单测 29 项、模块链 98 项、定向 ASan 28 × 2 档通过（未测泄漏）。规范化汇编对照 `-O0` 为 572/572，M4 `-O2` 诊断 570/572，e2e/io 46/46。

在仓库外的独立目录移除参考编译器后，新增的 28 个样本两档均通过（56 次）；不支持的 Python 桥接关键字和非数据类 `asdict` 均拒编，没有作为普通 `vars` 放行。全量初测暴露的额外正则样本曾把空匹配显示为 `0`，修复了 Optional 的分支选择，并用原测试的 `None` 期望重验。

以最终装配的种子执行一次 `CHECKALL_FIXEDPOINT_FRESH=1 BUILD_JOBS=6 bash tools/checkall.sh --merge --base 99d86d86 --no-build --jobs 14`。快速套件 251、差分 181、AST 786、canonical 572、e2e 36、io 10 通过；AVX-512 计数项跳过。无缓存固定点验证 P1 == P2、stage2 == stage3（SHA-256 前缀 `d559e855d45c5b35`），抽样等价 16/16。

## 剩余 79 项的双档首错

下表按原分组列出仍未接管的目标。同一源码在两档的首错文本一致。仅记录这一轮停止的位置，不把首错当作唯一根因。

### 导入与模块接口（31）

| 程序 | R86 首错 |
|---|---|
| `134_container_promote.py` | `from-import functools` |
| `176_unary_dunder.py` | `import operator member neg (模块成员表未建模)` |
| `182_dynamic_call_float.py` | `import functools` |
| `213_dylib.py` | `import dylib member load (模块成员表未建模)` |
| `214_c_lazy_errors.py` | `import dylib member load (模块成员表未建模)` |
| `250_argparse_basic.py` | `module class ArgumentParser.add_argument return type not annotated (inference not modeled)` |
| `251_argparse_errors.py` | `module class ArgumentParser.add_argument is not a method` |
| `252_argparse_help.py` | `module class ArgumentParser.add_argument is not a method` |
| `257_dynattr_cross.py` | `module class Namespace has no attribute mix` |
| `258_object_param.py` | `module class ArgumentParser.add_argument is not a method` |
| `360_tarfile_tarinfo.py` | `module class TarInfo.frombuf static/class method call not modeled` |
| `510_stdlib.py` | `binary op + on non-int` |
| `511_stdlib2.py` | `unknown name functools` |
| `515_stdlib_a.py` | `import errno member errorcode (模块成员表未建模)` |
| `521_stdlib_c.py` | `unknown name functools` |
| `522_native_os_time.py` | `import os member environ (模块成员表未建模)` |
| `523_native_sigs.py` | `import time member localtime (模块成员表未建模)` |
| `524_native_sigs_pysyntax.py` | `from-import time member gmtime` |
| `531_random_pysig.py` | `import random member Random (模块成员表未建模)` |
| `533_pysig_native_class.py` | `import random member Random (模块成员表未建模)` |
| `62_re_subfn.py` | `re.Pattern.sub() repl 非 str（函数替换未建模）` |
| `83_collections.py` | `collections.defaultdict() 工厂实参` |
| `90_functools_final.py` | `unknown name functools` |
| `inline_list_smoke.py` | `import time member gmtime (模块成员表未建模)` |
| `logging_format_args.py` | `module class Logger.info is not a method` |
| `native_sigs_members.py` | `sys.version_info` |
| `os_stat_struct.py` | `import os member stat (模块成员表未建模)` |
| `path_dynamic_receiver.py` | `module class Namespace has no attribute out` |
| `sys_float_info.py` | `sys.float_info` |
| `time_parse_fields.py` | `import time member strptime (模块成员表未建模)` |
| `time_struct_time.py` | `import time member localtime (模块成员表未建模)` |

### 类与方法（30）

| 程序 | R86 首错 |
|---|---|
| `09_class.py` | `attribute assignment base Node \| None` |
| `101_dunder_item.py` | `subscript base type (assignment) Sub` |
| `127_bound_method.py` | `attribute .twice is not a field` |
| `132_dunder_edges.py` | `class definition inside function` |
| `135_hetero_tuple.py` | `class definition inside function` |
| `137_unknown_method_decorator.py` | `method argument count mismatch: C.unknown` |
| `155_exc_value.py` | `class definition inside function` |
| `164_stdlib_enum.py` | `class base Enum is not a supported class` |
| `18_starargs.py` | `dynamic call **kwargs` |
| `253_configparser_basic.py` | `class base expression` |
| `265_object_slot_upgrade.py` | `implicit field Acc.total initializer binop +` |
| `332_fixed_int.py` | `class definition inside function` |
| `340_exc_class_value.py` | `attribute on type[ValueError]` |
| `351_dataclass.py` | `class definition inside function` |
| `370_textwrap.py` | `class base expression` |
| `390_configparser_core.py` | `class base expression` |
| `419_block_annotation_scope.py` | `class definition inside function` |
| `539_enum_abc.py` | `class base Enum is not a supported class` |
| `65_classattrs.py` | `class attribute dynamic dispatch Config.timeout` |
| `95_method_decorator.py` | `method argument count mismatch: Calc.add` |
| `bound_method.py` | `attribute on list[float]` |
| `class_body_annassign.py` | `class definition inside function` |
| `classmethod_cls.py` | `classmethod requires a class receiver` |
| `devirt_vcall.py` | `bound method with defaults or decorators: value` |
| `enum_len_iter.py` | `class base Enum is not a supported class` |
| `enum_str.py` | `class base Enum is not a supported class` |
| `holey_field_refine.py` | `untyped field in callable class _Fn.v` |
| `mi_explicit_base_init.py` | `multiple inheritance with non-layout base fields` |
| `mi_two_state_bases.py` | `multiple inheritance with non-layout base fields` |
| `t_string.py` | `attribute on str` |

### 注解与函数值（18）

| 程序 | R86 首错 |
|---|---|
| `102_struct.py` | `annotation Name(Point)` |
| `11_closure.py` | `indirect call` |
| `126_decorated_slots.py` | `annotation` |
| `12_lambda.py` | `indirect call` |
| `144_operator.py` | `call to unknown function itemgetter` |
| `174_gc_construct_roots.py` | `call to unknown function Path` |
| `175_functools_ext.py` | `call to unknown function update_wrapper` |
| `259_type_values.py` | `type comparison on unmodeled domain` |
| `27_runtime.py` | `annotation` |
| `403_decimal.py` | `annotation Name(Decimal)` |
| `508_decorators_property.py` | `attribute .add is not a field` |
| `56_re.py` | `re.Match.group() 多组元组形态未建模` |
| `77_functools_misc.py` | `import functools` |
| `class_body_alias.py` | `unknown name short` |
| `decorator_l2.py` | `from-import functools` |
| `decorator_wrapper.py` | `from-import functools` |
| `desugar_genexp_decorator.py` | `expr bin Yield outside generator` |
| `struct_declare.py` | `annotation Name(Point)` |
