# R87：局部类作用域、调用签名与原生模块绑定

## 结果

基线为 R86 验收树 `98cdc4274f12f0866f81efb49e18dbe2684c4569`，不是工作区的 HEAD。Linux x86-64，本轮未修改运行时、参考编译器、标准库或语料期望。测试目录按 `tests/run` 不开启 `--imports` 的 791 项统计，十个额外样本及流水线程序不进分母。

| R86 仍拒编的类别 | 目标 | 转为独立通过 | 剩余拒编 |
|---|---:|---:|---:|
| 导入与模块接口 | 31 | 12 | 19 |
| 类与方法 | 30 | 8 | 22 |
| 注解与函数值 | 18 | 2 | 16 |
| 合计 | 79 | 22 | 57 |

另有组外 `497_class_semantics.py` 恢复独立运行。两档默认入口仍按 R85 策略：生产编译拒绝才回退；不同编译器间的汇编对拍作诊断。独立模式移除参考编译器并禁回退，按原始输出和退出码验收，不以成功生成汇编替代运行。

## 实现与边界

- 函数体直接声明的局部类在预扫描阶段收集布局，语句仍在原函数中执行。保持模块类体原来的展开顺序；方法捕获、名字跨作用域复用、局部类值逃逸等无法可靠表示的路径继续拒绝。保留局部数据类的限定名、浮点默认值及单字段比较。
- 区分方法种类、接收者及属性访问器。裸类属性沿用旧的静态加载，持有类对象的表达式单独处理。类方法继承按参考编译器现有行为对照，未承诺与 CPython 的动态类构造完全等价。
- 保留函数值签名和异步参数推断；限定正则回调参数推断和多组返回。整数别名、键、下标、比较的定宽提升以参考 IR 为准。
- 支持时间与系统记录字段、部分随机对象方法和默认字典工厂。仍不覆盖任意动态模块属性、带可变参数的方法桥接、任意装饰器链或未知签名的间接调用。

## 验收记录

`-O0`、`-O2` 两档均由 638/791 增至 **661/791（83.6%）**，按文件集合 +23 / −0。其余 130 个原生拒编与默认回退的文件集合完全相同，默认交付两档各 791/791。最终包种子 SHA-256 前缀 `610b61cd308a7215`，由 R80 开发安装生成的验证种子为 `e324d09a30f029ac`。未启用新安装。

- 两套种子、两档原生与独立包装器均通过 203 项守卫、10 项额外样本及流水线检查。自举工具单测 29，CLI 24 个正例及 3 个拒编用例，模块对照 98。
- 23 项新增样本在仓库外带空格路径、移除参考编译器、禁止回退后两档 46 次全部通过；5 个作用域负例两档均拒编。定向 ASan 同 46 次通过，未启用泄漏检查。
- 唯一一次 `CHECKALL_FIXEDPOINT_FRESH=1 BUILD_JOBS=6 bash tools/checkall.sh --merge --base 99d86d86 --no-build --jobs 14` 返回非零。快速套件 251、差分 181、AST 786、e2e 36、I/O 10、P0 11 通过；AVX-512 计数跳过。失败项为 canonical 和自举独立守卫。没有重复执行整套闸门。
- canonical 的 `class_attr_basic`、`class_attr_shadow` 因动态类对象分派优先于裸类名，产生多余加载。调整顺序后独立重跑 `bash tools/selfhost_asm_diff.sh build/lead/pyadamas --canonical --run-sample 5`：IR/asm 572/572，抽样运行 115/115。最终包复验同为 572/572，M4 `-O2` 汇编诊断 570/572，与上轮相同。
- 冷自举脚本导出 `TZ=UTC`，两条本地时间语料期望 UTC+8。测试执行器为子进程提供 `TZ=CST-8`，保留用例显式覆盖；编译器、自举构建和用户程序默认时区未改。
- 修正后单独执行 `bash tools/bootstrap_fixedpoint2.sh --stage0 build/lead/pyadamas --rt-o build/lead/rt.o --fixedpoint --standalone --no-cache`。独立守卫通过、P1 与 P2 汇编相同、stage2 与 stage3 二进制相同（SHA-256 前缀 `4f291768d015b64c`），抽样等价 16/16。

## 79 项明细

表内记录两档验证的独立结果；拒编项展示首错，不代表唯一根因。组外增量另计。

### 导入与模块接口

| 程序 | 两档结果或首错 |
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
| `522_native_os_time.py` | 通过 |
| `523_native_sigs.py` | 通过 |
| `524_native_sigs_pysyntax.py` | 通过 |
| `531_random_pysig.py` | `chained comparison` |
| `533_pysig_native_class.py` | 通过 |
| `62_re_subfn.py` | 通过 |
| `83_collections.py` | 通过 |
| `90_functools_final.py` | `unknown name functools` |
| `inline_list_smoke.py` | 通过 |
| `logging_format_args.py` | `module class Logger.info is not a method` |
| `native_sigs_members.py` | 通过 |
| `os_stat_struct.py` | 通过 |
| `path_dynamic_receiver.py` | `module class Namespace has no attribute out` |
| `sys_float_info.py` | 通过 |
| `time_parse_fields.py` | 通过 |
| `time_struct_time.py` | 通过 |

### 类与方法

| 程序 | 两档结果或首错 |
|---|---|
| `09_class.py` | `attribute assignment base Node \| None` |
| `101_dunder_item.py` | `subscript base type (assignment) Sub` |
| `127_bound_method.py` | `method decorator` |
| `132_dunder_edges.py` | `hasattr() is only supported on class instances` |
| `135_hetero_tuple.py` | 通过 |
| `137_unknown_method_decorator.py` | `method decorator` |
| `155_exc_value.py` | 通过 |
| `164_stdlib_enum.py` | `class base Enum is not a supported class` |
| `18_starargs.py` | `dynamic call **kwargs` |
| `253_configparser_basic.py` | `class base expression` |
| `265_object_slot_upgrade.py` | `implicit field Acc.total initializer binop +` |
| `332_fixed_int.py` | 通过 |
| `340_exc_class_value.py` | `attribute on type[ValueError]` |
| `351_dataclass.py` | 通过 |
| `370_textwrap.py` | `class base expression` |
| `390_configparser_core.py` | `class base expression` |
| `419_block_annotation_scope.py` | 通过 |
| `539_enum_abc.py` | `class base Enum is not a supported class` |
| `65_classattrs.py` | `class attribute dynamic dispatch Config.timeout` |
| `95_method_decorator.py` | `method decorator` |
| `bound_method.py` | `attribute on list[float]` |
| `class_body_annassign.py` | 通过 |
| `classmethod_cls.py` | 通过 |
| `devirt_vcall.py` | 通过 |
| `enum_len_iter.py` | `class base Enum is not a supported class` |
| `enum_str.py` | `class base Enum is not a supported class` |
| `holey_field_refine.py` | `untyped field in callable class _Fn.v` |
| `mi_explicit_base_init.py` | `multiple inheritance with non-layout base fields` |
| `mi_two_state_bases.py` | `multiple inheritance with non-layout base fields` |
| `t_string.py` | `attribute on str` |

### 注解与函数值

| 程序 | 两档结果或首错 |
|---|---|
| `102_struct.py` | `annotation Name(Point)` |
| `11_closure.py` | `indirect call` |
| `126_decorated_slots.py` | `method decorator` |
| `12_lambda.py` | `indirect call` |
| `144_operator.py` | `call to unknown function itemgetter` |
| `174_gc_construct_roots.py` | `call to unknown function Path` |
| `175_functools_ext.py` | `call to unknown function update_wrapper` |
| `259_type_values.py` | `type comparison on unmodeled domain` |
| `27_runtime.py` | 通过 |
| `403_decimal.py` | `annotation Name(Decimal)` |
| `508_decorators_property.py` | `method decorator` |
| `56_re.py` | 通过 |
| `77_functools_misc.py` | `import functools` |
| `class_body_alias.py` | `unknown name short` |
| `decorator_l2.py` | `from-import functools` |
| `decorator_wrapper.py` | `from-import functools` |
| `desugar_genexp_decorator.py` | `expr bin Yield outside generator` |
| `struct_declare.py` | `annotation Name(Point)` |
