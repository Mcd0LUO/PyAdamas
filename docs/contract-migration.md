# 契约迁移清单（0.870 快照）

> 状态：0.868 起 `PYADAMAS_STRICT_CONTRACT=1` 可对模块导出面做「不允许隐式 unknown」检查；
> 0.869 起 strict 模式关闭调用点单态回填；0.870 起显式 Any 参数/返回/类字段放行。
> 本文件记录**语料迁移进度**，每轮扫描后更新。扫描工具：`bash tools/contract_scan.sh`。

## 当前口径（2026-11-30，0.870）

- `tools/contract_scan.sh --deps`：
  - `tests/modules`（55 个项目）：**契约通过 55/55**（dc_dataclass 在 `check --imports` 下有非契约历史
    artifact，单独记 NOTE）；
  - `tests/run`（567 文件 + 模块，共 624）：**557 通过 / 62 契约失败 / 5 其它错误**；失败集中在
    stdlib typing（63 处）、abc、itertools、functools、copy、argparse、configparser 等。
- 入口豁免：`pya check <入口>` 默认不查契约；`PYADAMAS_STRICT_CONTRACT_ENTRY=1` 可强开（负例测试用）。
- 豁免口径：import 绑定名、隐式字段（self.x 推断）、显式 Any/object/unknown（含嵌套）。

## 迁移顺序（建议）

1. stdlib 批次：typing/abc/itertools/functools/copy/argparse/configparser；
2. run 语料中的项目库（非 stdlib）补标注或显式 Any，必要时重写/删除用例；
3. 清完后把契约检查默认打开（保留 PYADAMAS_STRICT_CONTRACT=0 逃生门与白名单）；
4. 之后进入 M2 的「Any 成员访问必须窄化或走动态车道」规则与 M3 动态车道。
