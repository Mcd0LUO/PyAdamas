# 参与开发

个人项目，没有流程，只有几条底线。

## 底线

1. **当前闸门必须全绿**再提交：日常先跑 `bash tools/checkall.sh`（默认冒烟）或 `--case`/`--micro`，合并前跑 `bash tools/checkall.sh --merge`（一次冷自编 + 完整 O0/O2 语料与规范对照）。旧 `ctest --preset dev` 与 `tests/run_tests.sh` 不再代表当前原生 gate 的口径。
2. **改了编译器源码（尤其后端/优化）就跑合并档**：`bash tools/checkall.sh --merge` 会做双档语料比较；开发中可用 `--case`/`--micro` 缩小反馈。旧的 `python3 tests/diff/run_diff.py` / `tools/difftest.sh` 仅作手动对照。
3. **改了类型检查就跑一次标准库基线**，确认没把真实代码判错。命令在 [docs/compatibility.md](docs/compatibility.md#前端鲁棒性基线)。
4. **不要为了过测试放松检查**。反例测试的存在意义就是防止这件事。
5. **文档与代码同步**。改了 IR 指令、运行时函数、语义、调用约定，必须同时改对应文档，否则视为没做完。对照表在 [docs/index.md](docs/index.md#文档的维护规则)。
6. **不要留死代码**。写成空壳的 `switch` 分支比没实现更危险——它会把错误变成静默行为。

## 提交流程

日常迭代按需执行 `bash tools/checkall.sh --dev` 或无参数冒烟。合并前运行一次 `bash tools/checkall.sh --merge`，由它统一构建并执行检查，不必再预先跑一次 CTest。发布用 `--release`。见[原生验收分级](docs/testing.md)。

提交信息用一句话说清「改了什么、为什么」，不需要套格式。

## 版本号

自 `0.953.0` 起采用 [Semantic Versioning 2.0.0](https://semver.org/zh-CN/)：版本号格式为 `MAJOR.MINOR.PATCH`，发布标签为 `vX.Y.Z`。

- `0.x` 阶段公开接口尚未冻结：新增能力或不兼容调整提升 MINOR，向后兼容的修复提升 PATCH；`1.0.0` 表示首个稳定公开接口。
- 预发布使用 `-rc.N` 后缀；版本号本身不带前导零，不把构建元数据写进发布标签。
- 版本号唯一事实来源是 `CHANGELOG.md` 首条 `## [X.Y.Z]`；`pyadamas --version`、`deps --json` 与发布包名都读取该值。
- 历史 `0.952` 及更早的版本号保留原样，不重写。

## 想加功能

先看 [docs/long-term-roadmap.md](docs/long-term-roadmap.md) 的优先级与阶段——那里按收益与依赖排过。加新语法/新指令/新运行时函数的步骤写在 [docs/development.md](docs/development.md#扩展-checklist)。

判断一个功能该不该进前端（`check` 就该报错），还是留到后端（`build` 才报错）：**前端宽、后端严**。前端负责「语法和类型有没有明显毛病」，后端负责「现在能不能编译」。真实代码里合法但我们还不支持的写法，前端不能拒。

## 代码风格

跟着周围的代码写，没有格式化工具。硬规矩见 [docs/development.md](docs/development.md#代码风格)，最关键的一条：**注释解释为什么，不解释是什么**。

## 许可证

除非你明确另行声明，主动提交给本项目以供纳入的贡献按 [Apache 2.0-NC License](LICENSE) 第 5 条授权。已有的单独许可协议仍然有效。提交前请确认你有权按这些条款授权，并保留第三方版权及许可声明。
