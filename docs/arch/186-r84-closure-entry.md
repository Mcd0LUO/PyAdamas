# R84：完整入口校验与优化档接管

2026-12-13，Linux x86-64，Xeon Gold 6252，cc 15.2.0，GNU as 2.46。比较基线是 [R83 验收树](185-r83-checked-modules.md) `9991f6b739a4ee1fe3a2e587de8581d721e87866`。两次交付共用同一组 791 项 `tests/run`，不加 `--imports`。默认开发入口保留 R80，未提交、未切换。

## 结果

| 档位 | R83 接管 | R84 接管 | 新增 / 退化 | 回退 | 种子拒编 / 入口不符 / 模块不符 | 输出及退出码一致 |
|---|---:|---:|---:|---:|---:|---:|
| `-O0` | 325 | **331** | +6 / 0 | 460 | 196 / 225 / 39 | 791/791 |
| `-O2` | 219 | **226** | +7 / 0 | 565 | 196 / 327 / 42 | 791/791 |

- `-O0` 新增：`115_hashlib`、`117_chain_call`、`168_stdlib_uuid`、`171_stdlib_statistics_quantiles`、`472_statistics_rank`、`554_uuid_accept`。
- `-O2` 新增：`471_heapq_typed_semantics`、`541_heapq_accept`、`554_uuid_accept`、`heapq_cross_module_sort`、`narrow_none_placeholder`、`unknown_leaf_probe`、`unknown_zero_sort`。
- 合计 13 个档位与样本组合，去重后 12 个程序。原有接管无退化。无参考安装仍为 596/791，195 个入口拒绝；两驱动两档及 10 个附加例逐项状态未变。
- `logging` 和 `weakref` 仍未接管。R83 分别有 16 / 15 个模块检查在完整入口处失败，R84 这项降为 0；并非全都接管，有些在下一步依赖汇编比较时仍不符。

## 本轮改动

1. 单文件入口仍须先通过原闸门。原生 `check --emit-entry` 仅在完整编译依赖及 ABI 重试成功后输出最终入口。若单文件入口与参考的完整入口不同，驱动再按原字节比较规则检查这份自举入口。**汇编器只读取实际比对通过的版本**；未改写汇编、忽略差异或链接参考目标。所有依赖仍逐一比对。
2. 导入模块可能在外部被继承，不能因本地没有子类直接绑定方法。保留显式基类直调。导入类保留构造器和类体求值，按值使用、基类和装饰器需求创建类对象，补齐默认参数界限。
3. `-O2` 带标签的元素按实际类型标签设置列表追加时的所有权标记，避免把动态元素当成固定类型直接追加。索引标签分支按参考格式输出。

## 自动对比

[增量工具](../../tools/selfhost_delta.py) 读取两次验收目录的 `delivery.json`、`out0.json`、`out2.json`。使用相同测试集且全量交付，不把抽样结果当作全量。以下命令只显示摘要，详细名单写入 JSON。

```bash
python3 tools/selfhost_delta.py build/r83-link build/r84-parity --limit 0 --json build/r84-parity/delta.json
python3 tools/selfhost_delta.py --asm build/r84-parity/v4/weakref_basic-0 --limit 1
```

第二条用于独立诊断：目录内 `ref/`、`self/` 各为一次私有构建的空缓存起点，按模块名配对 `mod.s`，逐行读取到首个不相等的字节所在行即停，保留空白差异；不比较只存在于参考缓存的入口。已知不匹配的例子预期返回非零。此工具不参与等价闸，不替代完整参考构建。

## 验证

- 正式种子 `4203060bfb22f78c`，R80 直接编译的开发种子 `50cb5a01e77f0ce5`（SHA-256 前 16 位）。各通过 138 个主守卫、10 个附加例、双档双驱动及管线例。
- 仓库外含空格路径重放新增的 13 项：开启闸门并禁止回退通过 13 次，去除参考编译器后通过 13 次。日志与弱引用各两档，禁止回退时拒绝、允许时与参考输出相符，共 8 次。
- canonical 572/572，M4 信息项 570/572，e2e/io 46/46。定向 ASan 6 项 × 两档通过，未启用泄漏检测。

对 `99d86d86` 上的累计改动运行一次 `CHECKALL_FIXEDPOINT_FRESH=1 BUILD_JOBS=6 bash tools/checkall.sh --merge --base 99d86d86 --no-build --jobs 14`（`PYADAMAS_SELFHOST_BIN` 指向 R84 候选），闸门通过。差分 181 项无不一致，AVX-512 计数项跳过。新鲜固定点未使用缓存：P1 与 P2 汇编一致，stage2 与 stage3 二进制一致（SHA-256 前 16 位 `dbaf81c1268314e5`），行为及汇编抽样 16/16。
