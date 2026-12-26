#旧版：独立语料 791/791

本轮在 [旧版初次验收](191-native-coverage.md) 的 732 项基础上继续开发，不升版本。R88 原生编译器以 `-O0` 自编旧版种子，开发入口保留 R88，禁用自动回退。C++ 仅作为参考、检查工具和冷自举引导；没有用它代编拒编程序。

## 验收口径与实测

Linux x86-64。使用 `tools/selfhost_standalone.py --all`，分母是 `tests/run` 下的 791 个程序。逐个比对原生编译、运行和无 stage0 独立包装器的实际结果；以文件名集合核对增量。

| 档位 | 原生 | 独立包装器 | 相比 732 项 | 拒编或其他失败 |
| --- | ---: | ---: | ---: | ---: |
| `-O0` | 791/791 | 791/791 | +59 / −0 | 0 |
| `-O2` | 791/791 | 791/791 | +59 / −0 | 0 |

双档通过集合相同。另有 10 个独立探针及流水线检查通过，不计入 791。100% 只描述这份固定语料，不代表完整 Python 兼容、所有 C ABI 或所有第三方库已支持。

- 开发种子 R88 SHA-256：`7755f2dd8caa5918c415dd0722b072ebcb4eac0bedbce47c6909d76dd7d70c10`。
- 最终候选 SHA-256：`74dc8fb5b976f0df9d791a9a78f2cf1dfb9c9ed99bbeb2037e8c96d3099c5d04`。
- 独立冷自举：关闭固定点与 L5 训练缓存，P1/P2 汇编逐字节相同，stage2/stage3 二进制相同，行为等价 16/16；独立路径检查通过。
- 新增项 ASan：59 个程序 × 两档 = 118 次输出及返回码检查通过（`detect_leaks=0`，没有做泄漏认证）。首次自用脚本漏传源码声明的语言开关，在异常类的 `closing` 场景报错。按原程序的 `lang-gaps` 声明复测全部 118 次通过；正式 791 项运行使用原始工具。

## 主要实现

- 指针类型与定宽标量、结构体对齐和按值传递、数组与联合体字段、C 回调桥。回调签名与按值结构共用同一参数解析逻辑。
- 导入类继承、动态属性、类属性分派、继承的特殊方法、多状态基类布局及接收者调整。
- 函数与方法装饰器、带捕获的高阶函数、缓存包装、绑定方法及嵌套异步函数。
- 生成器上下文管理器、异常类值和富异常、可观测调用栈、模块导入、标准库 C 依赖以及属性与调用的所有权。
- 回归修复包括参数的成对持有和释放、动态标签及浮点返回值的内联保护、枚举与模块基类的分流。规范 AST 保留已知装饰器；编译阶段执行实际包装。

## 门禁记录

本次 `checkall.sh --merge` 只运行一次，原始退出码为 1：前端 AST、canonical 和 I/O 三项失败。修正后按原命令单独复验，不把单项复验描述为整轮重跑。

| 定点复验 | 结果 |
| --- | --- |
| 前端 AST | 786/786，脱糖差异 0 |
| 规范 IR / 汇编 | 572/572，运行抽样 115 |
| I/O | e2e、auto、canonical、stage0 各 10/10，负例 3/3 |
| 分片 | 六组逆拼、历史顶层顺序、1200 行限制通过 |

合并闸门的类型检查对拍为 917/924，达到既有 85% 阈值，并非 100%；机器缺少允许的 `perf` 指令计数，相关 AVX-512 指标跳过。原始闸门和修正后的冷自举都验证了固定点。

## 复现

以下从仓库根目录执行，需保留 R88 入口和参考构建产物。独立使用新的输出目录。

```bash
set -eu
source build/selfhost-switch/env
test "$PYADAMAS_NO_FALLBACK" = 1
d=build/legacy-full-repro
mkdir -p "$d/final/artifacts/bin"
python3 tools/selfhost_splice.py gen --l5-only --work "$d/final"
seed="$PWD/$d/final/artifacts/bin/pyadamas-selfhost"
cp build/lead/rt.o "$d/final/artifacts/bin/"
pyadamas-selfhost build -O0 -o "$seed" "$d/final/amal/L5_full.py"
for opt in 0 2; do
  python3 tools/selfhost_standalone.py --seed "$seed" --stage0 build/lead/pyadamas --rt-o build/lead/rt.o --all --opt "$opt" --jobs 10 --json "$d/out$opt.json"
done
PYADAMAS_SELFHOST_BIN="$seed" bash tools/bootstrap_fixedpoint2.sh --stage0 build/lead/pyadamas --rt-o build/lead/rt.o --fixedpoint --standalone --no-cache --json "$d/fixedpoint.json"
```

本地证据目录 `build/legacy-all/final-pass/` 包含 `out0.json`、`out2.json`、`coverage.json` 和 `fixedpoint.json`。原生候选在其 `final/artifacts/bin/` 中。开发入口没有自动更换。

`legacy-full.patch` 基于 732 项验收树 `7bd3ab1b521bdd4f3fad5f2bfad03ab68dfcca63`；`r81-legacy-full.patch` 基于 `99d86d86434a426bb09e30c7d158077eec506246`。只选对应干净基线的一份，先运行 `git apply --check`，不要叠加应用两个补丁。

## 本次新增程序（59 项）

- `101_dunder_item.py`
- `103_struct_c.py`
- `104_cstruct.py`
- `107_cstruct_byval.py`
- `108_structabi.py`
- `110_ptr_deref.py`
- `112_callbacks.py`
- `113_qsort.py`
- `120_comp_lambda.py`
- `121_decorated_dunder.py`
- `126_decorated_slots.py`
- `127_bound_method.py`
- `134_container_promote.py`
- `144_operator.py`
- `174_gc_construct_roots.py`
- `175_functools_ext.py`
- `182_dynamic_call_float.py`
- `18_starargs.py`
- `215_c_float32.py`
- `250_argparse_basic.py`
- `251_argparse_errors.py`
- `253_configparser_basic.py`
- `257_dynattr_cross.py`
- `258_object_param.py`
- `259_type_values.py`
- `265_object_slot_upgrade.py`
- `276_urllib_basic.py`
- `277_urllib_errors.py`
- `326_contextlib.py`
- `340_exc_class_value.py`
- `341_io_stringio.py`
- `350_traceback_exc_info.py`
- `360_tarfile_tarinfo.py`
- `368_cimport_fixed_width.py`
- `370_textwrap.py`
- `390_configparser_core.py`
- `41_decorators.py`
- `500_unknown_instance_hash.py`
- `508_decorators_property.py`
- `511_stdlib2.py`
- `521_stdlib_c.py`
- `525_cimport_pysyntax.py`
- `527_union_array.py`
- `536_contextlib_accept.py`
- `65_classattrs.py`
- `77_functools_misc.py`
- `90_functools_final.py`
- `bound_method.py`
- `callback_mixed_regs.py`
- `carray_var.py`
- `class_body_alias.py`
- `decorator_l2.py`
- `decorator_wrapper.py`
- `desugar_genexp_decorator.py`
- `holey_field_refine.py`
- `mi_explicit_base_init.py`
- `mi_two_state_bases.py`
- `path_dynamic_receiver.py`
- `ptr_float_store.py`
