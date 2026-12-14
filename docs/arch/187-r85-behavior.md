# R85：默认自举构建与行为验收

2026-12-13，Linux x86-64，Xeon Gold 6252，cc 15.2.0，GNU as 2.46。基线是 [R84 验收树](186-r84-closure-entry.md) `62b570f039ca183e99b503304fdf79f908881292`。候选在单独目录装配，不覆盖当前开发安装。

## 三种不同的检查

- **运行时选择**：候选包装器默认直接用原生种子编译入口、递归构建依赖并链接。默认不调用参考编译器比较汇编，不重复运行用户程序。原生编译不支持或构建失败时仍可回退；用户程序已启动后，直接返回其退出码。只针对原有自举支持的模式和参数；不支持的命令行选项仍交给 stage0。
- **离线行为验收**：用相同档位分别在测试环境编译及运行，比较 `tests/run` 的输出和返回码。原生接受不等于已经证明所有输入等价。未覆盖程序的静默错值风险高于旧的严格入口；需要保守策略时启用 `PYADAMAS_SELFHOST_STRICT=1`。`PYADAMAS_NO_FALLBACK=1` 禁止回退，`PYADAMAS_FORCE_STAGE0=1` 强制参考路径。
- **代码生成诊断与自举固定点**：交付验证器对不同编译器间的规范化汇编和 IR 差异单独计数；参考编译、种子编译、汇编器失败仍是失败。原严格比较路径保留，非默认。仓库的独立对拍测试不放宽；同一编译器的 P1/P2 和 stage2/stage3 仍须逐字节一致。

## 独立能力增量

- 大整数列表、对象列表、字节串和范围的成员运算；字节下标、推导与排序；范围聚合、显示和排序。范围求和按累加器类型选择整数或浮点原生调用，避免把范围当作列表。
- 虚数常量、复数混合运算与分支合流、类型测试和模式匹配。修复开发中合流槽误按整数打印对象地址的问题。
- 保留可调用对象参数的实际注解，支持从列表取出具有已知签名的函数值后调用；补齐生成器字段的释放类型及随机打乱的已声明入口。
- 新增 14 个固定守卫，均从原语料提升，不修改其源码与期望：`198_rc_guarded_receiver`、`199_guarded_vcall_accumulate`、`206_list_store_kind`、`428_join_complex`、`42_match_corners`、`434_complex_annotation`、`439_big_builtins`、`444_container_elem_widen`、`499_dunder_dispatch`、`63_bytes`、`74_range_object`、`callable_lambda_infer`、`func_type_arrow`、`match_literal_edges`。

## 复现

```bash
bash tools/selfhost_switch.sh --build --root build/r85-test --stage0 build/lead/pyadamas
pkg="$PWD/build/r85-test/artifacts"
python3 tools/selfhost_switch_verify.py --artifacts "$pkg" --tests-run-target 0 --json build/r85-test/delivery.json
for o in 0 2; do
  python3 tools/selfhost_standalone.py --all --opt "$o" --seed "$pkg/bin/pyadamas-selfhost" \
    --stage0 "$pkg/bin/pyadamas-stage0" --rt-o "$pkg/bin/rt.o" --json "build/r85-test/out$o.json"
done
python3 tools/selfhost_delta.py build/r84-parity build/r85-test --limit 0 --json build/r85-test/delta.json
```

最后一步需要已有的 R84 验收数据。诊断单个程序时可在命令前加 `PYADAMAS_SELFHOST_STRICT=1`，不会启用或覆盖任何安装。

## 验收结果

`tests/run` 全量 791 项，两档同集，未启用 `--imports`。统计单位是程序数，不叠加原生与包装器两路。

| 档位 | 独立通过 | R84 默认接管 → R85 | 回退 | 默认输出与返回码一致 |
|---|---:|---:|---:|---:|
| `-O0` | 596 → 610 | 331 → **610**（+279） | 181 | 791/791 |
| `-O2` | 596 → 610 | 226 → **610**（+384） | 181 | 791/791 |

独立覆盖从 75.3% 增至 77.1%，新增 14 个程序。两档中默认接管与独立通过的文件集合完全一致，无新增回退，原有通过项全部保留。默认轴的增加不能都归为新增语言能力：原回退中 `-O0` 的 225 个入口不符、39 个模块不符，`-O2` 的 327 个入口不符、42 个模块不符不再阻止交付；另有两档各 15 个旧入口拒绝变为接管，包括原生构建本就能处理的 `99_cblas`。

### 195 项拒编的首次诊断分类

按 R84 首条错误归类，一个程序只计一次。类别不是独立缺陷个数，解决首个错误后可能还会遇到其他缺口。

| 类别 | R84 | 新增通过 | 仍拒编 |
|---|---:|---:|---:|
| C 绑定 | 25 | 0 | 25 |
| 导入与模块接口 | 41 | 1 | 40 |
| 类与方法 | 39 | 2 | 37 |
| 挂起与异常 | 12 | 0 | 12 |
| 注解与函数值 | 31 | 2 | 29 |
| 运算与数值 | 19 | 9 | 10 |
| 容器与迭代 | 17 | 0 | 17 |
| 其他 | 11 | 0 | 11 |
| **合计** | **195** | **14** | **181** |

其中 24 项是 `cimport`，另 1 项是 C 模块导入。结构体 ABI、局部类的作用域与身份、`yield from` 委托时的异常及关闭传播等仍需处理。没有通过放宽未知 ABI 或提升局部类到模块级来绕过拒绝。

### 证据与限制

- 最终隔离种子 `6171549969027052`，R80 原生编译的开发种子 `5213268a41f5ee85`（SHA-256 前 16 位）。两次标准装配的拼接源相同（`0c76b13cce8cfce7`），二进制分别内含不同工作目录的绝对路径，交付和全量对照以最终安装为准。两档独立验证包含 10 个附加例和管线例，独立必测现为 152 项。
- 仓库外带空格目录：严格模式及默认模式共 14 项检查通过。`weakref_basic` 和 `545_logging_accept` 默认自举，两档严格模式均会拒绝或回退；移除参考二进制后 14 个新增程序 × 两档全部通过。
- 工具单测 29 项、CLI 模块链 98 项通过。新增样本定向 ASan 28 次通过，未检查泄漏。初次并发测试 `180_codepoint_perf` 的 `gen_slope_ok` 出现一次波动；无阈值修改，独立重放 3 次及最终整组重验均通过。
- 安装对拍 `-O0` 572/572，M4 `-O2` 570/572，e2e/io 46/46。以本地 `99d86d86` 为基线，`PYADAMAS_SELFHOST_BIN` 指向最终安装，执行一次 `CHECKALL_FIXEDPOINT_FRESH=1 BUILD_JOBS=6 bash tools/checkall.sh --merge --base 99d86d86 --no-build --jobs 14`。quick 251、差分 181、AST 786、canonical 572 通过，AVX-512 计数项跳过。
- 无缓存固定点通过：P1 与 P2 汇编相同，stage2 与 stage3 二进制相同（`4316c06bc12fd76f`），行为和汇编抽样 16/16。当前仍有 181 项需参考编译器，不能视为已全面替代。
