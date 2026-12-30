# 13 driver/shared 驱动层与共享层审计

## 覆盖范围

审计日期：2026-12-30，基于工作树当前磁盘内容（`git status` 显示这些文件无未提交改动；文件 mtime 为 2026-12-28/29）。

**完整通读（13 个 driver shard + 7 个 shared shard + src/README.md）**：

- `src/driver/base.py`、`cli.py`、`compiler.py`（两段）、`diagnostics.py`、`lto.py`、`mod.py`、`native.py`（两段）、`pkg.py`、`pkg_io.py`、`pkg_store.py`、`tail.py`、`win.py`
- `src/shared/compare.py`、`facts.py`、`number.py`、`operands.py`、`runtime_abi.py`、`runtime_layout.py`、`type_rules.py`
- `src/README.md`

**抽样/仅建立结构**：

- `src/driver/irfast.py`（约 1080 行）：仅核对函数/类清单与关键入口（`irf_optimize`、`irf_load_module`、`ir_handoff_take`、`pc_bind_backend` 等），未逐行审 IR 文本解析器。
- 跨文件取证（只读）：`src/frontend/lexer.py`、`src/frontend/parser.py`、`src/frontend/parser_main.py`、`src/frontend/parser_methods2.py`、`src/backend/*.py` 的少量调用点；`runtime/rt_api_layout.h`、`runtime/rt_api_containers.h`、`runtime/rt_api_text.h`、`runtime/rt_api_values.h`；`tests/pkg/run.sh`、`tests/cache_race.sh`、`tests/modcache_path.sh` 的存在性（未运行构建/测试）。

**未覆盖**：`runtime/` 全部实现、`stdlib/`、`src/{frontend,typecheck,lower,ir,opt,backend}` 主体（仅按线索抽样）、`bootstrap/` 与 gate 脚本。

未发现 P0/P1 级问题。下面 4 条 P2，外加若干“已核对无问题”的结论与跨模块待验证线索。

---

## 发现

### [P2] Windows 下子进程参数引用未处理尾随反斜杠与引号前反斜杠，`run` 程序参数可能被合并/附加字面引号

- **位置**：`src/driver/win.py:111-112`；通用分派 `src/driver/cli.py:24-27`；`run` 传参 `src/driver/cli.py:428-434`、`src/driver/win.py:222-231`；批处理 `src/driver/win.py:142-144`。
- **类别**：工具链 / 跨平台参数正确性（Windows）。
- **证据**：

  ```python
  # win.py:111
  def cli_shq_win(s: str) -> str:
      return '"' + s.replace('"', '\\"') + '"'
  ```

  `cli_shq` 在 `os.name=="nt"` 时走该函数（`cli.py:24-27`），`cli_run_prog` 对每个程序参数调用它（`cli.py:429`），最终经 `os.system`（`cmd /c`）启动。

  该编码只把 `"` 替换为 `\"`，**没有按 MSVC CRT `CommandLineToArgvW` 规则对反斜杠做条件加倍**：当一个参数以单个 `\` 结尾时，闭合引号前的 `\"` 会被 C 运行时解释为“转义的字面引号”而非参数结束；参数内含 `\"`（反斜杠+引号）时，前面的反斜杠也未被加倍。另外 `os.system` 经 `cmd.exe` 执行，`%VAR%` 仍会被环境变量展开，该函数没有转义 `%`。

- **触发场景**：

  ```bat
  pyadamas run script.py -- C:\Users\me\docs\
  ```

  最后一个参数变成 `"C:\Users\me\docs\"`。目标程序通过 `sys.argv` 收到的目录可能尾部多一个 `"`，或在非末位时与下一参数合并；含 `%` 的字面参数（如 `100%`、`C:\%TEMP%\x`）也可能被 `cmd` 改写。文件路径参数通常不以 `\` 结尾，且 Windows 路径中不允许出现 `"`，所以编译/链接主流程基本不受影响；主要暴露面是 `run` 透传给被编译程序的任意 argv，以及目录类 `-o`/`--out` 末尾带反斜杠的边缘写法。

- **影响**：Windows 下被编译程序的命令行参数与 CPython 不一致，可能导致路径打不开、参数错位；不是内存破坏。CPython 自身的 `subprocess.list2cmdline` 对“引号前/末尾反斜杠”有专门加倍逻辑，可作为修复参照。
- **修复建议**：按 CRT 规则转义——对每个反斜杠序列，仅当其后紧跟 `"` 或位于参数末尾时加倍；`"` 转义为 `\"`。若要消除 `%` 展开，需避免经 `cmd /c` 传参（改用 `CreateProcessW` 直接启动，参数由编译器按同一规则拼装），或在 `cmd` 层处理 `%`（注意会影响正常的环境变量展开，需权衡）。
- **置信度**：中高（代码路径与 CRT 规则确定；实际影响取决于被编译程序如何解析 argv、是否为末位参数，未在 Windows 上动态验证）。

### [P2] `pyadamas deps --json` 输出是固定单模块占位：依赖恒为空、`interface_hash` 恒为 null，未反映真实模块图

- **位置**：`src/driver/cli.py:632-657`（`cli_deps_json`）、命令解析 `src/driver/cli.py:660-681`、分发 `src/driver/cli.py:780-781`；包测试仅校验退出码 `tests/pkg/run.sh:238-239`。
- **类别**：工具链 / 对外契约（模块图）。
- **证据**：

  ```python
  # cli.py:647-653
  out = out + "  \"entry\": \"__main__\"," + CLI_NL
  out = out + "  \"order\": [\"__main__\"]," + CLI_NL
  ...
  part = ("    {\"name\": \"__main__\", \"path\": \"" + ... +
          "\"mangled\": \"__main__\", \"interface_hash\": null, "
          "\"entry\": true, \"deps\": []}")
  ```

  无论入口文件实际 `import` 了哪些本地/包模块，`order`、`modules[].deps` 都只有 `__main__` 且 `interface_hash` 为 `null`，`modules[].version` 恒为 `"0"`。编译器内部其实已计算完整模块图与接口摘要：`mod.py` 的 `cli_mod_imports`/`cli_mod_refs`/`cli_mod_deps_*`、`pkg_io.py` 的 `PkgResolver` 都能得到依赖与包映射，但 `deps` 命令没有接入这些结果。

- **触发场景**：任何依赖 `pyadamas deps --json` 做增量构建、IDE 索引、依赖审计或锁文件校验的外部工具，都会得到“无依赖、无接口哈希”的错误视图。

- **影响**：下游若以该 JSON 作为依赖/变更依据，可能漏判模块变更、错误判断接口版本。**注意**：编译器自身的增量缓存并不依赖此命令——模块级缓存键与清单（`mod.py:273-407`、`447-517`）独立且较完整，因此不影响 `build`/`run` 的正确性；本问题是对外命令契约/功能缺口。`src/README.md` 未明确承诺 `deps` 输出完整依赖图（只说 stdlib 解析复用于“dependency lookup, cache keys”），因此也可能是有意保留的 P0 占位。

- **修复建议**：复用 `cli_module_objects`/`PkgResolver` 的解析结果，按 `module_graph_json` 既有 schema 填充 `order`、每个模块的 `deps`、`version`、`interface_hash`（接口哈希可取自 `cache_inputs`/`source_inputs` 或 `cli_mod_probe` 已校验的摘要）；若短期内不实现，建议在 README/命令帮助中显式标注“仅输出版本/目标，依赖图尚未实现”，并让 `interface_hash` 等字段在未实现时使用可区分的状态（如 `"unavailable"`），避免被当成真实哈希。
- **置信度**：高（输出为静态值这一事实确定）；中（是否为有意裁剪、是否有外部消费者依赖该字段，未在本分区证实）。

### [P2] 十六进制浮点字面量（如 `0x1.8p2`）不被词法扫描支持，且报错点靠后、信息易误导

- **位置**：`src/shared/number.py:15-36`（非十进制分支只消费前缀和数字）、`src/frontend/parser.py:519-547`（`base != 10` 时提前按整数处理）；对照十进制浮点处理 `number.py:22-36` 与 `parser.py:553-558`。
- **类别**：CPython 语法兼容性 / 错误诊断。
- **证据**：

  ```python
  # number.py:15-21
  if base != 0:
      lx.advance(); lx.advance()
      number_digits(lx, base)      # 遇到 '.' / 'p' 即停
  else:
      base = 10
      number_digits(lx, base)
      if lx.peek_at(0) == '.': ... # 只有十进制处理小数点
      if lx.peek_at(0) in ('e','E'): ...
  ```

  对 `0x1.8p2`，扫描在 `0x1` 后停止，`raw` 为 `0x1`，`floating=False`；`parser.py:524-533` 对任意 `base != 10` 直接生成 `INT` 并 `return`，随后词法流里的 `.8p2` 被当作属性/其它 token 解析，最终通常表现为后续语法错误，而不是“不支持十六进制浮点”。实测主机 CPython 3.13.16 接受 `0x1.0p2`、`0x1.8p2`（`0x1p2` 因缺小数点在 CPython 中同样非法）。

- **触发场景**：源码使用 PEP 515 之外的十六进制浮点（常见于底层位模式、`float.hex()` 相关测试与数值代码）。

- **影响**：合法 CPython 输入被拒绝（退出码 2），且诊断可能指向 `1.8` 附近而非“十六进制浮点未实现”，增加定位成本。运行时存在 `pa_float_fromhex`（`runtime/rt_api_values.h:335`、`runtime/selfhost/str_numconv_mod.py:272`），说明 `float.fromhex` 路径是支持的，缺口仅在**字面量扫描/常量折叠**。

- **修复建议**：若属于有意的 P0 子集裁剪，应在 `number_scan`/`parser.scan_number` 对 `base != 10` 且后续出现 `.`/`pP` 时给出明确的“unsupported hexadecimal float literal”诊断（而非继续产生错位 token），并在 `tests/fail` 或 `tests/unsupported` 固化预期；若计划支持，则补全 hex 小数与 `p` 指数的扫描、`float()` 解析与常量折叠。
- **置信度**：高（当前磁盘代码确实不消费这些字符，且与 CPython 实测不一致）；中（是否为有意不支持的子集，README 未逐项列举十六进制浮点，不能完全排除）。

### [P2] 模块缓存的编译器工具链戳记只有“文件大小 + 秒级 mtime + 版本字符串 + 固定布局标记”，缺少编译器二进制内容哈希；同尺寸/同秒重建或可复现构建可能命中陈旧对象

- **位置**：`src/driver/mod.py:174-182`（`cli_compiler_stamp`）；缓存键组装 `src/driver/mod.py:447-480`，其中 `settings` 含级别、tags、passes、opt2、目标工具链 `object_key()`、stdlib 路径、`pkg_stamp`、14 个 `PYADAMAS_*` 代码生成开关等（`453-471`），最终键在 `479` 行并入 `cli_compiler_stamp()` 与本文件 FNV 哈希。
- **类别**：增量编译 / 缓存正确性（工具链指纹）。
- **证据**：

  ```python
  # mod.py:174-182
  def cli_compiler_stamp() -> str:
      p = cli_exe_path()
      sz = mt = 0
      if os.path.isfile(p):
          sz = os.path.getsize(p)
          mt = int(os.path.getmtime(p))     # 秒级整数
      return "boxed-optionals:" + str(sz) + ":" + str(mt) + ":" + cli_compiler_version()
  ```

  注释说明固定前缀 `boxed-optionals:` 是为了覆盖“等尺寸、同秒”的一次特定布局变更，但它是**常量**，不是对当前布局/代码生成逻辑的内容摘要。`cli_compiler_version()` 来自 `CHANGELOG` 顶部版本（`cli.py:162-171`），同一未发布版本内的多次重建不会改变。

- **触发场景**：编译器源码改动后重新构建，但二进制大小恰好不变（或变化很小被对齐/填充抵消）、mtime 落在同一秒；或使用固定时间戳的可复现构建（`SOURCE_DATE_EPOCH` 类）且两次构建产物尺寸相同。此时 `cli_mod_probe`（`mod.py:310-341`）可能复用由旧编译器生成的 `mod.o`。

- **影响**：在极端构建条件下，编译器代码生成/ABI 行为变化不会使模块缓存失效，可能链接/运行旧对象（静默错误或难以复现的行为差异）。常规开发流程中 mtime 与尺寸通常会变，且源文件哈希、依赖清单、目标三元组、编译选项等键分量很全，因此现实触发概率低；但这是缓存正确性的最后一道工具链指纹短板。

- **修复建议**：把编译器可执行文件（或其运行时/stdlib 关键产物）的内容哈希（如 SHA-256）纳入戳记；至少在 `mtime` 不可信的构建环境中以内容哈希替代/补充。注意这会降低缓存命中率，可通过“仅在内容变化时改变哈希”的内容寻址缓存缓解。
- **置信度**：低到中（键分量与失效路径已核实；但“同尺寸+同秒/固定 mtime 且语义确实改变”的组合需要特定构建条件，未实际复现，也可能被构建系统的清理/`--merge` 流程规避）。

---

## 备注 / 待验证线索

1. **模块缓存的依赖校验与并发发布总体严谨，未见可直接利用的陈旧命中。** `cli_mod_probe` 只接受形如 `pid-index` 的生成目录名（`mod.py:330-333`，字符集仅数字与 `-`），校验 `complete:N` 计数、`mod.s/mod.o` 存在，并对 `I`/`D` 行重新解析依赖、比对真实路径与规范化源文件 FNV 哈希（`mod.py:273-307`）。发布采用“独占生成目录 `os.makedirs(..., False)` + 同目录 `manifest.tmp` + `os.replace` 原子切换 `current`”，锁仅串行化编译、双检缓存（`mod.py:344-356`、`494-517`、`520-560`）。仍有两个低风险边角：
   - `cli_mod_deps_write`（`mod.py:344-356`）在 `os.replace` 抛错时只删临时文件并**静默返回**，`cli_mod_deps_publish` 仍返回 `True`；后果仅是该生成版本没有 `current` 指针、下次重新编译，不会产生错误对象（fail-safe）。
   - `pkg gc --yes`（`pkg_store.py:351-443`）不与正在进行的构建/链接加跨进程锁；正常情况下当前锁中的包都在 `root_hexes` 受保护，且有 30 天宽限（`PKG_STORE_GRACE_DAYS`），但“超过宽限且未被当前锁引用、却正被另一个构建使用”的包在 POSIX 上可能被 `unlink` 后导致进行中的链接/编译失败。默认是 dry-run，实际风险低。

2. **Windows 大小写不敏感文件系统下，同一物理文件以两个不同逻辑模块名导入时会生成两套缓存/模块初始化符号。** `cli_mod_path`/`cli_mod_resolve` 统一使用 `os.path.realpath`（`mod.py:125-141`、`262-266`），Windows 上 Python 3.8+ 的 `realpath` 会还原最终路径大小写；但 `cli_module_objects` 的“同名不同路径”冲突检查（`mod.py` 约 640-660 行）只在**逻辑名相同**时触发，`Foo` 与 `foo` 解析到同一 `realpath` 时不会合并。缓存目录名含大小写敏感的 FNV 键后缀，不会因 NTFS 大小写折叠而互相覆盖；符号按逻辑名 mangle，也不会重名。这与 CPython 在大小写不敏感文件系统上 `import Foo`/`import foo` 的模糊行为近似，是否算缺陷需结合产品预期确认，故不作为正式发现。

3. **`frontend/lexer.py` 超大整数的 `ival` 溢出置零仅在 legacy 后端路径可达，现代路径保留原始文本。** `frontend/lexer.py:544-554` 对超过 `u64` 的十进制字面量在溢出时把 `mag=0` 并生成 `value=0`；但现代 `pc_compile_file` 调用的是 `pc_parse_source`（`compiler.py:1082`），其 AST 由 `frontend/parser_main.py:139-140` 的 `Parser(Lexer(src).run())` 构建，`parser.py:519-571` 对大整数走 `number_int_digits`/`number_int_kind` 并保留 `t.text`（`INTBIG`）。`compile_file`/`parse_source_to_ast`（`compiler.py:1137-1153`）才使用 `frontend/lexer.py` 的 token 与 legacy `Native` 后端；legacy 路径本身对 `INTBIG` 通常会以不支持报错。仍建议确认 legacy AST 常量消费的是文本而非 `ival`，以免极端大整数在 fallback 模式下被静默截断（本分区未能完整追踪 `legacy_gen_lit` 对 `INTBIG` 的分支）。

4. **数字字面量前导零与下划线行为与实测 CPython 一致。** 主机 CPython 3.13.16 实测：`00`、`000`、`0_0`、`0_00` 合法；`00_1` 报 “leading zeros…”。`number_bad_leading_zero`（`number.py:113-119`）对“全零”返回 `False`、对含非零数字的多字符零前缀返回 `True`，与实测吻合；`number_valid_underscores`（`number.py:72-93`）正确拒绝尾随/前置/连续下划线及 `0x_` 之外的非法位置（`0x_1` 允许）。负数最小 `INT64_MIN` 会被分类为 `INTU64`（`number.py:127-137`），一元负号如何在 lower/backend 处理未在本分区完整追踪，若后续审计发现“负的 64 位最小值”溢出或符号错误，可从这里进入。

5. **shared ABI/布局常量与 C 头文件抽样一致。** `runtime_layout.py` 的 RC/STR/LIST/DYN 偏移与 `runtime/rt_api_layout.h` 静态断言及结构体定义逐一对应：RC 32 字节、`next/prev=0/8`、`rc=16`、`size=20`、`kind=24`、`marked=25`、`young_idx=28`（头文件 `206-220`、`261-265`）；STR 32 字节 `pub/len/chash/data=0/8/16/24`（`13-18`、`263-265`）；LIST 48 字节 `len/cap/data/elem_kind/heap_bits/bits_cap=0/8/16/24/32/40`（`34-41`）；`PaDynamic` 16 字节 `v/tag=0/8`（`390-392`）。`runtime_abi.py` 的原型签名抽样匹配：`pa_dict_try_get(PyAdamasDict*,int64_t,int64_t*)->int`（`rt_api_containers.h:195`，`"ipi"`，写回槽经 `arity-1` 处理）、`pa_dict_get`（`rt_api_containers.h:192`）、`pa_str_from_cstr`（`rt_api_text.h:35`）、`pa_float_fromhex`（`rt_api_values.h:335`）。未逐行核对全部约百条原型的参数类型码，建议由负责 runtime/ABI 的分区结合 `tools` 中的 ABI 一致性测试再做全量比对。

6. **包管理的路径遍历、模块名非法字符、循环依赖与符号链接防护已落实（未发现可利用缺口）。**
   - 模块相对路径：`pkg_norm_module_rel`（`pkg.py:668-688`）统一 `\`→`/`，拒绝绝对路径、任何 `..` 段、空段，并强制 `.py` 后缀；Windows 盘符形式由 `pkg_is_abs_path`（`pkg.py:121-128`）拦截。
   - 包内文件树：`pkg_walk_files`/`pkg_copy_tree` 对每个符号链接直接报错（`pkg_io.py:145-146`、`pkg_store.py:91-92`），`.git` 被排除。
   - 锁文件/清单：路径依赖与 git URL 拒绝绝对路径（`pkg_io.py:380-386`、`447-448`；`pkg.py:459-461`、`463-465`）；git 依赖固定 40 位 commit 与 `sha256:` 树哈希（`pkg.py:187-213`），克隆/检出经 `cli_shq` 引号处理（`pkg_io.py:239-265`）。
   - 依赖图：DFS 用 `state`（0/1/2）+ `stack` 检测环并给出环路径（`pkg_io.py:583-624`）；同名包版本/路径/树不一致报冲突（`pkg_io.py:738-746`、`597-600`）；模块逻辑名经标识符规则校验并拒绝 `__main__` 与 stdlib 保留名（`pkg.py:162-234`、`pkg_io.py:716-719`）。
   - 包解析器在 strict 模式下要求 lock 中存在且 commit/tree 一致（`pkg_io.py:667-677`），`pyadamas build` 经 `pkg_prepare_*` 校验锁文本与重渲染完全一致后才设置 `module_map` 与 `pkg_stamp`（`pkg_io.py:801-828`、`835-848`）。
   - 残留边界：`path` 依赖允许通过 `..` 指向清单声明的工作区外目录（`pkg_io.py:634-660`），这是本地显式声明的依赖，且锁内只存相对路径；git URL 支持 `file://` 等本地协议。是否限制出工作区属于产品策略，而非解析器遗漏。`file://` 本地 URL 的 Windows 盘符转换只处理 `file:///C:/` 形态（`pkg_store.py:169-173`），对 `file://localhost/C:/` 这类带主机名的形式不会去掉主机名，可能导致镜像路径不可用（仅影响运维配置，P3）。

7. **LTO 模块合并采用保守的“整模块可内联”前提，未发现明显的错误重写。** `lto_capture_module` 要求顶层仅函数定义、函数体仅允许参数/常量/简单二元与 `return`、全局存储一一对应且至多一次，并通过块/指令序号与支配关系（`lto_before` 类判断）保证实参定义先于调用（`lto.py` 约 380-650 行）；任一前提不满足即放弃优化（返回 0），不会强行改写。入口重写后调用 `ir_inst_rebuild`（`lto.py` 约 690-780 行）。LTO 临时文件经 `lto_register_file`/工作目录登记，`cli_cmd_build` 与 `cli_cmd_run` 结束时调用 `lto_cleanup_tmp`（`cli.py:421-423`、`cli_cmd_run` 尾部）；但 `sys.exit` 或未捕获异常的崩溃路径不会执行清理，会在临时目录留下文件（仅磁盘泄漏）。

8. **其它已核对的退出码/清理行为。** CLI 选项缺值返回 2（`cli_need_value`）、未知选项返回 2（`cli_unknown_opt`）、错误选项级别返回 3（`cli.py:69-71`）、文件读失败/不支持语法分别为 1/2（`cli.py:302-317`）、模块闭包的 tags 重启为 4 且由 `lto_chain_run` 内部一次性重试（`lto.py:929-945`、`mod.py:607`）；POSIX 子进程信号映射为 `128+sig`（`cli.py:74-82`），Windows 负返回码映射为 127。`cli_tmp_clean`（`cli.py:190-196`）只删除固定的 `prog.{s,ir,o,bin,exe}` 与空目录；正常链接流程的中间目标固定为 `prog.o`，lld 脚本 `exceptions.ld` 在链接后删除（`cli.py:284-294`），非 ASCII 输出的 Windows 暂存文件在成功 `os.rename` 后消失（`win.py:172-180`、`200-218`）。若链接器额外产生响应文件/依赖文件，`rmdir` 可能因目录非空而失败并残留，属于罕见构建产物清理问题。
