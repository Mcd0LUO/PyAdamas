# 17 stdlib-b（第二轮）

## 覆盖范围

- 复核第一轮报告的 1 条 P0、3 条 P1、5 条 P2，并检查第一轮“备注/待验证”中的相关线索。
- 本轮重点阅读 `5d4bc06f..HEAD` 中本分区的两个修复提交 `9aa509dd`、`fe838042`，以及当前未提交工作树：
  - `stdlib/tarfile.py`
  - `stdlib/zipfile.py`
  - `stdlib/curl_glue.c`
  - `stdlib/urllib/request.py`
  - `stdlib/tempfile.py`
  - `stdlib/tempfile_glue.c`
  - `stdlib/_tempfilec.cpya`
  - `stdlib/gzip.py`
  - `stdlib/weakref.py`
- 同时复查了 `stdlib/shutil.py`、`stdlib/urllib/parse.py`、`stdlib/urllib/error.py`、`stdlib/threading.py`、`stdlib/queue.py`、`stdlib/hashlib.py`、`stdlib/hmac.py`、`stdlib/struct.py` 等未发生实质变化的文件。
- 未运行 `cmake`、gate、`--merge`、编译或 PyAdamas 生成二进制，也未修改源码/测试。仅运行宿主 CPython 3.13.16 的独立只读路径实验。
- 新增脚本：
  - `docs/audit/round-2/scripts/17-stdlib-b/path_and_link_checks.py`
  - 用途：用 AST/行提取方式取出当前 `zipfile._safe_name`、`tarfile._safe_name`、`tarfile._linkname_within`，结合 `ntpath`/`posixpath` 验证盘符、反斜杠、绝对路径和链接目标策略。
  - 关键结果：Windows 盘符相对成员 `C:evil`、`C:..\evil`、`C:/evil` 经当前清洗后均落在 `D:\audit-root` 下；但 POSIX 语义下 `C:evil` 不是盘符，当前实现仍会把合法文件名中的 `C:` 前缀删掉。

## 第一轮发现复核

| 编号 | 第一轮级别 | 标题 | 第二轮状态 | 现行证据（file:line） | 验证方式 | 备注 |
|---|---|---|---|---|---|---|
| F-01 | P0 | tar 跟随归档内符号链接写出解压目录 | **部分修复** | `stdlib/tarfile.py:919-946`（extract/extractall 先校验）、`:962-1016`（创建目录/普通文件/链接）、`:1209-1265`（`_path_is_link`、`_validate_extract_member`、`_linkname_within`）；回归 `tests/run/tarfile_extract_safety.py:9-45` | 静态；未运行 PyAdamas 测试 | 归档内“先建外部符号链接、再写链接下文件”的主路径已被拒绝，绝对链接目标和越界相对目标也被拒绝。但校验与实际 `os.makedirs`/`write_bin`/`symlink` 之间仍是 check-then-use；若解压过程中本地攻击者并发替换目录为符号链接，仍有 TOCTOU。该残余已在 `docs/audit/00-status.md` 及用户文档中作为接受的本地竞态边界记录。 |
| F-02 | P1 | ZIP/TAR 反斜杠与 Windows 盘符相对路径穿越 | **已修复** | ZIP：`stdlib/zipfile.py:60-75`、`:485-509`；TAR：`stdlib/tarfile.py:1190-1206`、`:919-946`；回归 `tests/run/zipfile_basic_ops.py:53-64,116-127`、`tests/run/tarfile_extract_safety.py:47-63` | 静态 + 宿主 CPython `ntpath` 脚本实测 | 未提交工作树把 `\` 归一为 `/`，并在首个保留组件为 ASCII 盘符时剥离 `C:evil` 这类盘符相对前缀。脚本确认 `C:evil`、`C:..\evil`、`C:/evil`、`c:\Windows\evil` 均不再产生解压根外的 `ntpath.join/normpath` 结果。注意：这是 Windows 安全语义；在 POSIX 上的过度归一化见本轮新发现 N2-01。 |
| F-03 | P1 | `urlopen` 未校验请求头/方法 CRLF | **部分修复** | 公共 Python 路径：`stdlib/urllib/request.py:221-226`、`:283-301`；C 层：`stdlib/curl_glue.c:44-81`；重定向协议限制：`stdlib/curl_glue.c:97-109` | 静态；未实际发 HTTP 请求 | 公共 `Request.add_header`、`urlopen(headers=...)` 和 method 均拒绝 CR/LF；C 层对 method 的 CR/LF 以及所有 header 字符串中的 CR 做 fail-closed。残余是直接调用内部 `_curlc.request` 时，header 字符串中的裸 `\n` 仍按多行 header 分隔符解析；这是该 C API 的既定编码格式，无法把分隔 LF 与恶意值中的 LF 区分。正常 `urllib.request` 调用链已在进入 C 前拒绝 LF。 |
| F-04 | P1 | `urlretrieve` 使用已删除 `mktemp` 路径，存在 TOCTOU | **已修复** | `stdlib/urllib/request.py:343-355`；`stdlib/tempfile.py:148-175`；`stdlib/tempfile_glue.c:35-55` | 静态；未运行 PyAdamas | 临时文件改为 `mkstemp` 返回的 fd 并 `os.fdopen(fd, "wb")`，POSIX 使用 `O_CREAT|O_EXCL|O_RDWR,0600`。显式文件名分支仍按用户给定路径 `open(...,"wb")`，这是调用方指定目标，不属于随机临时文件竞争。异常路径关闭行为见 N2-02。 |
| F-05 | P2 | `mkdtemp` 未指定 `0700` | **已修复** | `stdlib/tempfile.py:131-145`；`stdlib/tempfile_glue.c:57-76`；`stdlib/_tempfilec.cpya:10-11` | 静态；未在 POSIX 运行时实测权限位 | POSIX 的 `mkdir(path, 0700)` 已加入；Windows 仍由 `_wmkdir` 和继承的目录 ACL 决定，这是 Windows 文件权限模型限制，代码注释也已说明。 |
| F-06 | P2 | curl 重定向未限制到 HTTP/HTTPS，可转到 FTP 等协议 | **已修复** | `stdlib/curl_glue.c:97-109` | 静态；未实测网络重定向 | 初始 URL 和重定向均显式设置 `CURLOPT_PROTOCOLS(_STR)` / `CURLOPT_REDIR_PROTOCOLS(_STR)` 为 `http,https`；旧 libcurl 版本使用位掩码宏。 |
| F-07 | P2 | `shutil.rmtree` 检查与删除之间存在符号链接竞态 | **仍存在（已接受并文档化）** | `stdlib/shutil.py:207-229`；`stdlib/shutil_glue.c:191` 附近的 `lstat/stat` 封装 | 静态；未做并发竞态复现 | 当前仍是 `_islink` → `os.listdir` → 逐项 `unlink`/递归删除的路径式实现，没有 `dir_fd`/`unlinkat`/`O_NOFOLLOW` 原子删除。`docs/audit/00-status.md:67-70`、`docs/reference/compatibility.md` 和 `docs/reference/known-issues.md` 已记录该边界及“不要对可被不可信用户写入的父目录调用 rmtree”的规避方式。 |
| F-08 | P2 | `WeakSet` 只按对象身份比较，未处理相等对象 | **已修复** | `stdlib/weakref.py:69-87` | 静态；未运行 PyAdamas 测试 | `__contains__` 改为 `v is not None and v == obj`，`discard` 改为 `v != obj`，同时保留存活判断。相等但不同身份的弱引用对象现在可按相等语义去重/删除。 |
| F-09 | P2 | 文本模式 GzipFile 分块读取可能在 CRLF 中间转换出额外换行 | **已修复** | `stdlib/gzip.py:246-283`（`_load_text` 与文本 `read`）、`:285-316`（文本 `readline`）、`:352-357`（文本 `tell`） | 静态；宿主 CPython 行为对照；未运行 PyAdamas | 文本模式改为先对完整解压字节做 UTF-8 解码和通用换行转换，再按字符位置切片，避免把被读取边界切开的 CRLF 分两次替换。`tell()` 也相应返回字符位置。该方案仍保留“整文件解压/解码到内存”的既有边界。 |

**第一轮统计：已修复 6 条；部分修复 2 条（F-01、F-03）；仍存在 1 条（F-07，已接受并文档化）；已变化 0 条；无法确认 0 条。**

## 第二轮新发现

### [P2] 归档盘符清洗和链接目标判断未按平台区分，POSIX 上会错误改写合法的 `C:` 文件名/链接名

- **位置**：
  - `stdlib/zipfile.py:60-75`
  - `stdlib/tarfile.py:1190-1206`
  - `stdlib/tarfile.py:1240-1246`
- **类别**：静默错误 / 跨平台兼容性 / 安全策略过度泛化。
- **证据**：

  ```python
  # zipfile.py 与 tarfile.py 当前均无条件执行：
  if len(parts) == 0 and len(p) >= 2 and p[1] == ":":
      o = ord(p[0])
      if (o >= 65 and o <= 90) or (o >= 97 and o <= 122):
          p = p[2:]
  ```

  `_linkname_within` 也无条件拒绝任何第二个字符为 `:` 的相对目标：

  ```python
  if len(ln) >= 2 and ln[1] == ":":
      return False
  ```

  宿主 CPython 的 `posixpath.splitdrive` 对同一输入的结果是：

  ```text
  posix='C:evil' -> ('', 'C:evil')
  ```

  也就是说，在 POSIX 上 `C:evil` 是合法文件名，`C:relative.txt` 也是合法相对符号链接目标；只有 Windows/`ntpath` 才把 `C:` 解释为盘符。当前代码在 Linux 目标上也会把前者改成 `evil`，并拒绝后者。

  另外，CPython 3.13 的 `tarfile._get_filtered_attrs` 对绝对链接目标是无条件抛 `AbsoluteLinkError`，因此“拒绝所有绝对符号链接目标”本身与 CPython 默认安全策略一致；本轮不把该行为算作缺陷。问题集中在**把 Windows 盘符语义无条件应用到 POSIX 文件名和相对链接**。

- **触发场景**：
  - 在 Linux/macOS 等 POSIX 目标解压包含首组件为 `C:foo`、`C:bar.txt` 的 ZIP/TAR；
  - 解压符号链接，其相对目标是 POSIX 合法文件名 `C:something`（例如包含冒号的软件包元数据、版本文件或 Windows 风格但实际用于 POSIX 的归档）。
- **影响**：
  - 解压后的文件名、符号链接目标与归档元数据不一致，可能导致按原始名称查找的程序失败；
  - 该问题不是 POSIX 路径穿越：`C:` 在 POSIX 上不是根或盘符，也不会越界；主要是兼容性和数据完整性问题。
- **修复建议**：
  - 仅在 Windows 路径语义下剥离盘符，或使用目标平台的 `os.path.splitdrive`/`os.path.isabs` 做判断；
  - 对 POSIX 保留冒号文件名，同时继续处理 `/`、`\` 分隔符、`..`、绝对路径和真实路径逃逸；
  - 增加平台条件回归：POSIX 上 `C:evil.txt` 应保留为 `C:evil.txt`，Windows 上仍应清洗或按安全策略拒绝。
- **置信度**：高（POSIX 路径模型和当前静态实现明确）；未实际在 PyAdamas Linux 构建中运行解压。

### [P2] `urlretrieve` 写入异常时没有显式关闭输出文件，依赖引用计数/GC 回收 fd

- **位置**：`stdlib/urllib/request.py:343-355`。
- **类别**：资源泄漏 / 错误处理。
- **证据**：

  ```python
  if isinstance(filename, str):
      target = filename
      outf = open(target, "wb")
  else:
      fd, target = tempfile.mkstemp(prefix="urllib-")
      outf = os.fdopen(fd, "wb")
  outf.write(cast(str, body))
  outf.close()
  ```

  `write()` 因磁盘满、I/O 错误或编码错误抛出时，`close()` 不会执行；若异常对象或调用栈长期持有该帧，文件描述符和已创建临时文件的清理会被推迟。宿主 CPython 3.13 的 `urlretrieve` 使用 `with tfp:` 保证关闭，并使用 `contextlib.closing(urlopen(...))` 关闭响应。

- **触发场景**：下载内容较大、目标磁盘空间不足、写入中途发生 I/O 错误，或调用方捕获异常后保留 traceback/帧。
- **影响**：异常路径上的 fd 不能立即关闭；在引用计数实现中通常会随帧释放而关闭，因此实际泄漏窗口和严重性有限，但不具备显式确定性清理。临时文件也可能因异常路径未执行后续清理逻辑而残留。
- **修复建议**：使用 `try/finally` 或 `with os.fdopen(fd, "wb") as outf:`；若希望下载失败时删除临时文件，还应在异常分支处理 `os.unlink(target)`。显式文件名分支可保留 CPython 的“不删除用户指定文件”语义。
- **置信度**：中。代码缺少确定性 close 是确定的；PyAdamas 的 RC/帧释放是否总能立即关闭 fd 未通过运行时实验确认。

## 仍存疑 / 无法验证

- **未运行 PyAdamas 二进制或测试**：受本轮约束，未编译、未执行 `tests/run/tarfile_extract_safety.py`、`zipfile_basic_ops.py` 或其他 PyAdamas 语料。所有修复结论来自当前源码、git 历史、宿主 CPython 路径模型实验；“测试存在”不等于测试已通过。
- **tar/zip 解压的 check-then-use TOCTOU 仍可能存在**：`_validate_extract_member`/ZIP 的祖先符号链接检查之后，到 `makedirs`、`write_bin`、`symlink` 之间没有目录 fd、`O_NOFOLLOW` 或原子替换保护。该风险需要本地并发攻击者能修改解压目录父路径；`docs/audit/00-status.md` 已将其列为接受的文档化边界，本轮未发现其在普通串行解压中可直接利用的新路径。
- **C 层裸 LF header 分隔符**：`curl_glue.c:124-142` 把 `\n` 作为多行 header 分隔符，因此无法在“整块 headers 字符串”层面把所有 LF 都视为非法。公共 Python API 已在 `request.py:285-289` 拒绝 header 值中的 CR/LF；若未来开放公开的 `_curlc` 直接调用契约，应改为逐行校验 header name/value，而不是仅检查 CR。
- **Windows 临时目录 ACL**：`tempfile_glue.c` 的 Windows 分支使用 `_wopen`/`_wmkdir`，没有显式设置 owner-only DACL；实际权限依赖父临时目录和进程安全描述符。本轮未做 Windows 权限实测。
- **Windows 符号链接创建**：`tarfile` 的安全校验在 Windows 上同样执行，但实际 `CreateSymbolicLinkW` 是否成功取决于开发者模式、权限和系统策略；本轮未在 Windows PyAdamas 运行时验证。
- **本轮未发现新的 P0/P1**：新发现均为 POSIX 兼容性/错误路径资源清理类 P2。归档主路径的安全修复方向正确，但跨平台路径策略和异常清理仍建议收口。
