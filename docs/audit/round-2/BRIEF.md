# PyAdamas 第二轮并发审计 · 统一说明（20 路分区代理必读）

- 仓库：`D:\code\py\PyAdamas`（自举 Python 编译器 + C11 运行时 + stdlib + bootstrap 工具链）
- 审计日期：2027-01-01
- 基线：`HEAD = 8aecaa18`（"Fix P13-P15 runtime/backend findings and lowering/type edge cases"），**工作树另有未提交改动**（见下）。审计对象是**当前磁盘工作树**（HEAD + 未提交改动）。
- 本机可用 CPython：`python`（3.13.16）、`py -3`（3.14.11）。

## 第一轮审计材料（只读，请勿覆盖）

- 第一轮汇总：`docs/audit/00-summary.md`；第一轮规则：`docs/audit/BRIEF.md`
- 第一轮分区报告：`docs/audit/01-frontend.md` … `docs/audit/20-tools-docs.md`（**你只需复核自己分区的第一轮报告**）
- 已有的处置/复核记录（**仅作线索，不可当作已核实结论**）：`docs/audit/00-status.md`、`docs/audit/21-round2-fixes.md`、`docs/audit/22-round2-residuals.md`

## 本轮输出

- **每个代理只写自己的报告**：`docs/audit/round-2/<NN>-<scope>.md`（NN 与第一轮一致：`01-frontend.md`、`02-typecheck-ir.md`、`03-lower-core.md`、`04-lower-expr-op.md`、`05-lower-call.md`、`06-lower-builtins.md`、`07-lower-controlflow.md`、`08-opt-a.md`、`09-opt-b.md`、`10-backend-asm.md`、`11-backend-o2.md`、`12-backend-machine.md`、`13-driver-shared.md`、`14-runtime-core.md`、`15-runtime-net.md`、`16-stdlib-a.md`、`17-stdlib-b.md`、`18-bootstrap.md`、`19-runtime-selfhost.md`、`20-tools-docs.md`）。
- 轻量验证脚本放 `docs/audit/round-2/scripts/<NN>-<scope>/`（或系统临时目录并清理）。脚本本身是证据，保留；不要放杂物。
- **不要覆盖/修改** `docs/audit/` 下第一轮的 `00-summary.md`、`01-*.md`…`20-*.md`、`BRIEF.md`，也不要改 `00-status.md`、`21-round2-fixes.md`、`22-round2-residuals.md`、`docs/audit/round-2/00-summary.md`、`docs/audit/round-2/BRIEF.md` 以及其他分区的文件。

## 本轮权限与硬性约束

1. **允许**：编写并运行轻量脚本（本机 CPython 行为对照、最小复现脚本、静态检查/统计脚本、`ast`/`re`/文本分析等）；只读运行仓库里的检查脚本（如 `python tools/check_docs_links.py`、只读导入辅助函数做计数）。可以在 `docs/audit/round-2/scripts/<NN>-<scope>/` 下创建脚本。
2. **禁止**：
   - 修改仓库源码、stdlib、测试、配置、构建产物、CHANGELOG；不 `git add/commit/push`；不装依赖。
   - 运行重活：`cmake`、`bootstrap/*`、`gate`/`--merge`/`--release`/`--win64`、任何写 `build/` 的命令、编译 `pyadamas`、运行完整语料、ASan、运行 PyAdamas 生成的二进制/旧 `build/` 产物。
   - 只允许用本机 CPython 运行**独立轻量脚本**（脚本不要 import 编译产物）。
3. 只读审计；结论必须有证据。

## 工作树未提交改动（截止本轮启动时，供定位“第一轮之后发生变化的区域”）

```
 M CONTRIBUTING.md, LICENSE, NOTICE, README.md, docs/audit/00-summary.md,
   docs/design/{architecture,mn-concurrency,vthread,weakref}.md,
   docs/development/{development,testing}.md, docs/index.md,
   docs/reference/{compatibility,known-issues}.md,
   runtime/rt_subprocess_posix.c, runtime/rt_vthread.c,
   src/backend/parse.py, src/lower/intbytes.py,
   stdlib/curl_glue.c, stdlib/functools.py, stdlib/tarfile.py, stdlib/zipfile.py,
   tests/run/{subprocess_posix_closefds,tarfile_extract_safety,zipfile_basic_ops}.py,
   tools/README.md
?? docs/audit/00-status.md, docs/audit/21-round2-fixes.md, docs/audit/22-round2-residuals.md,
   docs/design/frontier-assessment.md, docs/development/win64-runtime-plan.md,
   tests/run/to_bytes_keyword_order.py
```

第一轮之后的修复提交（供查看改动范围）：`git log --oneline 5d4bc06f..HEAD`（`921057b0` 之后是 `9aa509dd`、`e70c6ce8`、`fe838042`、`f0fccb23`、`c5901edb`、`3786cfa9`、`8aecaa18`）。
常用只读命令：`git log --oneline 5d4bc06f..HEAD -- <你的文件>`、`git diff 5d4bc06f..HEAD -- <你的文件>`、`git diff -- <你的文件>`。

## 你要做的三件事（每个分区）

### 1. 复核第一轮本分区的每条发现

逐条给出状态，四选一（外加“无法确认”）：
- **已修复**：现行代码有修复证据（给出 `file:line` 及回归用例若存在）。
- **部分修复**：主路径修了但仍有残余（写清残余位置与触发条件）。
- **仍存在**：代码未变或问题仍成立。
- **已变化**：行为变了但既不是修复也不是原样（例如从“静默错值”改为 fail-closed 拒绝、或问题转移/范围缩小），要写清新行为及是否仍算缺陷。
- **无法确认**：静态无法判定或需要构建/运行才能确认（写明缺什么）。

第一轮的 P0 / P1 必须逐条给出结论；P2 尽量逐条（可按标题列表归纳），凡第一轮标“低置信/中置信/未实测”的优先用轻量脚本验证（CPython 对照语义、文本/正则/路径实验、静态调用链核对等）。同时留意第一轮报告末尾“已排除/备注”里的跨模块线索是否已变化。

### 2. 用轻量脚本尽可能验证高优先级条目

- 对语义类条目（与 CPython 的差异），写最小 CPython 脚本确认“CPython 行为”与“代码路径推演”，能实测就实测（例如 `ntpath.join/normpath`、`fnmatch`、`tarfile/zipfile` 的路径清洗、`random` 边界、`int()`/`float()` 解析、`decimal`/`fractions` 等）。
- 对 C 运行时/后端类条目，静态阅读 + 如可用本机 C 编译器做**独立小实验**（仅当不触仓库构建；例如把相关纯函数逻辑复制到临时脚本验证算术/字符串行为）。无法实测就明说“未实测”。
- 不要把“代码里能找到修复行”等同于“已验证运行正确”；在报告中区分“静态核实”与“脚本实测”。

### 3. 寻找新问题

- 重点审查第一轮之后**改动过的区域**（你分区文件的 `git diff 5d4bc06f..HEAD` 与未提交 diff）：修复是否引入回归、新逻辑是否有边界遗漏、fail-closed 诊断是否误伤合法程序、新增测试/文档是否与实现一致。
- 也继续扫第一轮没覆盖或浅覆盖的路径。
- 对于跨分区线索，写明涉及文件，交由主控汇总。

## 报告格式（严格遵守）

```markdown
# <NN> <scope>（第二轮）

## 覆盖范围
- 本轮实际阅读/复查的文件；相对第一轮的变化（哪些文件在 `5d4bc06f..HEAD` 或未提交 diff 中改动过、改了什么）
- 运行过的轻量脚本（路径 + 用途 + 结果摘要）

## 第一轮发现复核

| 编号 | 第一轮级别 | 标题 | 第二轮状态（已修复/部分修复/仍存在/已变化/无法确认） | 现行证据（file:line） | 验证方式（静态/脚本） | 备注 |
|---|---|---|---|---|---|---|

（所有第一轮 P0/P1 逐条；P2 可按同表逐条或分组列出，但要覆盖全部标题）

## 第二轮新发现

### [P0/P1/P2] 一句话标题
- **位置**：`path/file.py:123`
- **类别**：静默错误 / 内存安全 / RC-GC / 并发 / 安全 / ABI / 工具链 / 文档
- **证据**：关键代码片段（3-15 行）+ 逻辑推演或脚本输出
- **触发场景**：
- **影响**：
- **修复建议**：
- **置信度**：高 / 中 / 低（低置信度写明还缺什么验证）

（没有新发现就写“无”）

## 仍存疑 / 无法验证
（列出仍需构建/运行/ASan 才能确认的条目及原因）
```

## 严重度定义（同第一轮）

- **P0**：静默产生错误结果、内存破坏/可利用崩溃、安全漏洞、数据损坏。
- **P1**：明确的功能缺陷或高风险隐患。
- **P2**：边界缺陷、错误处理缺失、健壮性/文档不一致、测试设施盲区。

最终回复主控时：简短说明报告路径、第一轮复核统计（已修复/部分修复/仍存在/已变化/无法确认 各几条）、第二轮新发现数量（P0/P1/P2）、以及最严重的 1–3 条标题。不要粘贴全文。
