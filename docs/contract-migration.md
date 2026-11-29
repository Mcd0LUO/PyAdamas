# 契约迁移清单（0.870 快照）

> 状态：0.868 起 `PYADAMAS_STRICT_CONTRACT=1` 可对模块导出面做「不允许隐式 unknown」检查；
> 0.869 起 strict 模式关闭调用点单态回填；0.870 起显式 Any 参数/返回/类字段放行。
> 本文件记录**语料迁移进度**，每轮扫描后更新。扫描工具：`bash tools/contract_scan.sh`。

## 当前口径（2026-11-30，0.871）

- stdlib 逐模块聚合（`import <mod>` + DEPS）：**0 契约错误**；
- `tests/modules`（55 个项目）：**0 契约失败**（1 个 `check --imports` 非契约 artifact）；
- `tests/run` 批（624 个文件）：**608 通过 / 11 契约失败 / 5 其它错误**；剩余失败集中在 run 用例
  自带的 helper 库（itertools/functools/stdlib2/stdio 等），下轮清。

## 0.871 规则补充

- 裸容器注解 = 显式动态，但**仅限整条注解是裸容器**：`x: list` 等价 `list[Any]`；
  `x: list[str]` 仍然是具体类型（0.870 的递归实现把后者也放宽了，已修回）。
- 模块级显式标注的全局（`error: Any = ...`）不报契约错。

## 迁移顺序（建议）

1. 清 run 语料剩余 11 个（helper 库补标注/Any，或直接改写用例）；
2. 清完后把契约检查默认打开（保留 `PYADAMAS_STRICT_CONTRACT=0` 逃生门与单文件白名单）；
3. 之后进入 M2 的「Any 成员访问必须窄化或走动态车道」规则与 M3 动态车道。
