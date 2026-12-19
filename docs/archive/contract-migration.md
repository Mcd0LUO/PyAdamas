# 契约迁移清单（0.870 快照）

> 归档：原 `docs/contract-migration.md`（2026-12-18 归档）。当前文档入口见 [docs/index.md](../index.md) 与 [docs/testing.md](../testing.md)。

> 历史快照：文中扫描脚本 `tools/contract_scan.sh` 已随 C++ 工具链清理，语料与编译入口均已变化；仅保留作迁移背景，当前契约见 [compiler-structure.md](../compiler-structure.md) 与 `docs/arch/`。

> 状态：0.868 起 `PYADAMAS_STRICT_CONTRACT=1` 可对模块导出面做「不允许隐式 unknown」检查；
> 0.869 起 strict 模式关闭调用点单态回填；0.870 起显式 Any 参数/返回/类字段放行。
> 本文件记录**语料迁移进度**，每轮扫描后更新。扫描工具：`bash tools/contract_scan.sh`。

## 当前口径（2026-11-30，0.872：默认打开）

- **契约默认开启**：`build` 与 `check --imports` 自动检查**项目库模块**导出面；
  `PYADAMAS_STRICT_CONTRACT=0` 关闭；编译器 stdlib 与 CPython Lib 作依赖时默认豁免
  （`PYADAMAS_STRICT_CONTRACT_DEPS=1` 打开迁移扫描）。
- `PYADAMAS_STRICT_CONTRACT=1` = 严格模式：额外关闭调用点单态回填（缺信息必须报错）。
- 实测（`tools/contract_scan.sh --run`）：**622/624 通过、0 契约失败**，余 2 个非契约错误
  （dc_dataclass 的 `check --imports` artifact、341_io_stringio）。
- 迁移规则补充：dunder 协议方法形参豁免（`__eq__(self, other)` 等）；
  隐式字段/import 绑定/显式标注全局/裸容器顶层注解均豁免或视为显式动态。

## 后续

1. 清 2 个非契约错误（dc_dataclass / 341_io_stringio），让语料 624/624 全绿；
2. 修完严格模式（关闭回填）的剩余空指针路径后，把「关闭回填」并入默认模式；
3. 再进入 M2 的 Any 成员访问规则与 M3 动态车道（名字表 + inline cache）。
