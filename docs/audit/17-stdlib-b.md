# 17 stdlib-b（IO/压缩/归档/哈希/网络/并发/C glue）

## 覆盖范围

- 完整阅读或逐段深读：`io.py`、`_gzipio.py`、`gzip.py`、`zipfile.py`、`tarfile.py`、`shutil.py`、`tempfile.py`、`platform.py`、`getpass.py`、`secrets.py`、`uuid.py`、`hashlib.py`、`hmac.py`、`base64.py`、`binascii.py`、`struct.py`、`zlib.py`、`zlib.cpya`、`linalg.py`、`cblas.cpya`、`urllib/__init__.py`、`urllib/error.py`、`urllib/parse.py`、`urllib/request.py`、`logging.py`、`threading.py`、`queue.py`、`weakref.py`、`stat.py`、`errno.py`、`_curlc.cpya`、`curl_glue.c`、`gzip_glue.c`、`_shutilc.cpya`、`shutil_glue.c`、`_tempfilec.cpya`、`tempfile_glue.c`，以及 `sigs/` 下的 `os.pysig`、`os/path.pysig`、`net.pysig`、`time.pysig`、`sys.pysig`、`re.pysig`、`random.pysig`、`pathlib.pysig`、`datetime.pysig`、`collections.pysig`、`math.pysig`。
- 对未逐行通读的 `argparse.py`、`decimal.py`、`configparser.py`、`csv.py`、`calendar.py`、`statistics.py`、`difflib.py`、`traceback.py`、`glob.py`、`fnmatch.py`、`shlex.py`、`contextlib.py`、`copy.py`、`heapq.py`、`itertools.py`、`functools.py` 等文件，通过函数/类索引、危险 API 搜索和关键调用路径抽样覆盖。
- 只读审计；未修改仓库源码，未运行会写入 `build/` 的构建命令。

## 发现

### [P0] tar 解压会跟随归档内符号链接，可向解压目录外写文件或修改权限

- **位置**：`stdlib/tarfile.py:926`（`extractall`）、`stdlib/tarfile.py:956`（`_extract_member`）、`stdlib/tarfile.py:975`（`_makefile`）、`stdlib/tarfile.py:989`（`_makelink`）、`stdlib/tarfile.py:1004`（`_chmod`）、`stdlib/tarfile.py:1184`（`_safe_name`）；底层写文件见 `stdlib/_gzipio.py:18`。
- **类别**：安全 / 路径遍历 / 符号链接跟随。
- **证据**：

  ```python
  def _safe_name(name: str) -> str:
      parts = []
      for p in name.split("/"):
          if p == "" or p == "." or p == "..":
              continue
          parts.append(p)
      return "/".join(parts)
  ```

  词法清洗只处理归档成员自身的 `..`，不处理已存在或由同一归档创建的符号链接目录。普通文件解压时：

  ```python
  upper = _osp.dirname(tp)
  if len(upper) > 0 and not _osp.exists(upper):
      os.makedirs(upper, exist_ok=True)
  if ti.isreg() or not _is_supported_type(ti.type):
      self._makefile(ti, tp)
  ```

  而 `_makefile` 最终执行：

  ```python
  def write_bin(path: str, data: bytes) -> None:
      f = open(path, "wb")
  ```

  当 `upper` 是指向解压根目录外的符号链接时，`os.path.exists(upper)` 跟随链接返回真，`os.makedirs` 被跳过；随后 `open(target, "wb")` 同样跟随链接，把归档数据写到链接目标目录中。

  归档内先放符号链接成员、再放该链接下的普通文件成员即可触发，例如成员顺序为：

  1. `evil`：`SYMTYPE`，`linkname="/tmp/pa-audit-dir"`；
  2. `evil/payload`：普通文件，内容由攻击者控制。

  也可使用同名重复成员：先创建 `evil -> /tmp/pa-audit-dir`，再解压普通文件 `evil`，此时 `open("evil", "wb")` 会写入链接目标。

  目录属性的最后处理还会再次跟随链接：

  ```python
  if _osp.isdir(dp):
      self._chmod(d, dp)
      self._utime(d, dp)
  ```

  其中 `_chmod` 调用 `os.chmod(targetpath, ...)`，因此若攻击者构造的目录成员最终落在指向外部的符号链接上，还可能修改链接目标的权限和时间戳。

- **触发场景**：解压不可信 tar 包，且归档成员顺序包含“符号链接/目录链接 + 链接路径下的文件或目录属性”。
- **影响**：在解压进程权限内覆盖解压目录外的文件、写入新文件，或修改外部目录/文件的权限、时间戳。这是典型的 tar 符号链接跟随攻击；`tarfile.py:46-52` 也明确说明未实现 CPython 3.12 的 `data_filter`。
- **修复建议**：不要仅依赖 `_safe_name` 的词法结果；解压每个成员前使用 `O_NOFOLLOW`/`O_DIRECTORY` 等方式校验最终路径，拒绝解压指向目录外的链接，或实现与 CPython `tarfile.data_filter` 等价的路径、链接、设备节点和属性策略。普通文件写入前还应处理“路径已是符号链接”的情况。
- **置信度**：高（POSIX 语义）。Windows 上创建符号链接可能受权限或开发者模式限制，但路径跟随和写入逻辑相同。

### [P1] ZIP/TAR 的反斜杠路径清洗在 Windows 上不完整，可造成目录穿越

- **位置**：`stdlib/zipfile.py:464`（`_extract_member`）、`stdlib/tarfile.py:917`、`stdlib/tarfile.py:939`、`stdlib/tarfile.py:1184`。
- **类别**：安全 / 路径遍历 / Windows 路径分隔符。
- **证据**：

  ```python
  parts = []
  for p in zi.filename.split("/"):
      if p == "" or p == "." or p == "..":
          continue
      parts.append(p)
  arcname = "/".join(parts)
  target = _osp.normpath(_osp.join(targetpath, arcname))
  ```

  tar 的 `_safe_name` 同样只按 `/` 分割：

  ```python
  for p in name.split("/"):
      if p == "" or p == "." or p == "..":
          continue
  ```

  在 Windows 上，`\` 也是路径分隔符；`..\..\evil` 不会被拆成 `..` 组件。随后 `os.path.join` 和 `normpath` 会把它解析到解压根目录之外。`tarfile._extract_member` 虽在 `_safe_name` 后执行 `tp.replace("/", os.sep)`，但不会拆分或拒绝反斜杠形式的 `..`。

- **触发场景**：Windows 目标上解压由攻击者构造的 ZIP/TAR，成员名为 `..\..\evil.txt`、`sub\..\..\evil` 等。
- **影响**：在解压目录外创建或覆盖文件。ZIP 路径还可结合已存在的目录符号链接扩大影响；ZIP 本身通常不创建 Unix 符号链接，但目标目录中的既有链接仍会被 `os.makedirs` 和 `open(...,"wb")` 跟随。
- **修复建议**：同时按 `/`、`\` 分割并规范化，拒绝盘符、UNC、绝对路径和任何越界 `..`；最终应通过 `os.path.commonpath`/真实路径检查确认目标仍位于解压根内，而不是只检查组件字符串。
- **置信度**：高（Windows 路径解析）；在 POSIX 上反斜杠是合法文件名字符，不构成同样的目录穿越。

### [P1] `urlopen` 未校验请求头和方法中的 CRLF，可向 libcurl 注入额外 HTTP 头/请求行

- **位置**：`stdlib/urllib/request.py:217`（`Request.add_header`）、`stdlib/urllib/request.py:272`（构造请求头）、`stdlib/curl_glue.c:74`（method）、`stdlib/curl_glue.c:86`（headers）。
- **类别**：安全 / HTTP 请求拆分 / 输入校验缺失。
- **证据**：

  ```python
  def add_header(self, key: str, val: str) -> None:
      self.headers[key.capitalize()] = val
  ```

  `urlopen` 直接把字典值拼接为请求头：

  ```python
  for k in hd:
      lines.append(k + ": " + hd[k])
  hstr = "\n".join(lines)
  ```

  C 层仅按 `\n` 拆行，不删除或拒绝 `\r`：

  ```c
  const char* e = strchr(s, '\n');
  size_t n = e ? (size_t)(e - s) : strlen(s);
  ...
  hl = curl_slist_append(hl, line);
  ```

  libcurl 官方安全文档明确说明：`CURLOPT_HTTPHEADER` 不会过滤或转义控制字符，允许未净化的 CRLF 输入注入额外请求头；`CURLOPT_CUSTOMREQUEST` 同样直接使用传入方法字符串。

- **触发场景**：应用把用户输入放入请求头值或 `method`，例如：

  ```python
  urlopen("https://example.invalid/", headers={"X-Token": user_value})
  ```

  当 `user_value` 包含 `\nEvil-Header: value` 或 `\r\n` 时，C 层会把它作为独立 curl 头项发送；方法参数中的 CR/LF/空格也可能污染请求行。
- **影响**：伪造 HTTP 头、改变请求语义；在使用存在差异的代理、网关或后端解析器时，可能形成请求拆分或请求走私。是否能越过严格的现代 HTTP 解析器取决于对端实现，但客户端发出的请求已偏离预期。
- **修复建议**：在 `Request.add_header` 和 `urlopen` 入口校验 header 名/值及 method，拒绝 `\r`、`\n` 和非法分隔字符；CPython 的 `http.client` 对非法头会抛出 `ValueError`。
- **置信度**：高（代码路径和 libcurl 行为）；请求走私能否被具体服务端利用为中，取决于网络链路中的解析器。

### [P1] `urlretrieve` 使用已删除的 `mktemp` 路径并以普通 `open("wb")` 写入，存在临时文件 TOCTOU/符号链接竞争

- **位置**：`stdlib/urllib/request.py:319`（`urlretrieve`）、`stdlib/tempfile.py:164`（`mktemp`）、`stdlib/_gzipio.py:18`。
- **类别**：安全 / 竞态 / 临时文件。
- **证据**：

  ```python
  else:
      target = tempfile.mktemp(prefix="urllib-")
  outf = open(target, "wb")
  ```

  而 `mktemp` 的实现是先创建独占文件、关闭并删除，再把路径返回：

  ```python
  def mktemp(...):
      fd, path = mkstemp(...)
      os.close(fd)
      os.unlink(path)
      return path
  ```

  从 `unlink` 到 `open(target, "wb")` 之间没有保留文件描述符，也没有使用 `O_EXCL` 或 `O_NOFOLLOW`。
- **触发场景**：本地攻击者能够监控临时目录、预测或快速猜测路径，并在删除后、打开前创建同名符号链接或文件。攻击者也可在下载过程中替换路径。
- **影响**：以运行 `urlretrieve` 的用户权限截断或写入攻击者指定的文件；若下载内容可控，可形成任意文件写入。随机名称提高了盲猜成本，但不消除本地竞态。
- **修复建议**：`urlretrieve` 直接使用 `mkstemp` 返回的 fd 写入，或使用 `NamedTemporaryFile(delete=False)` 并在结束后清理；不要重新打开已删除的路径。若需要保留文件名，应通过 `O_NOFOLLOW|O_EXCL` 等方式重新创建。
- **置信度**：中高。代码竞争窗口明确；实际利用需要本地文件系统访问、路径监控/猜测能力以及合适的目录权限。

### [P2] `mkdtemp` 创建目录时未指定 `0700`，临时目录权限依赖进程 umask

- **位置**：`stdlib/tempfile.py:130`。
- **类别**：安全 / 文件权限。
- **证据**：

  ```python
  name = _osp.join(d, p + _random_name() + s)
  os.mkdir(name)
  ```

  这里没有传入 `mode=0o700`。POSIX 上最终权限为 `0777 & ~umask`；常见 `umask=022` 时得到 `0755`，本机其他用户可列目录名、读取目录项。虽然 `mkstemp` 创建的单个文件为 `0600`，但目录中的文件名、后缀、下载进度或其他由调用方创建的文件仍可能暴露。
- **触发场景**：多用户主机上，调用方使用 `mkdtemp` 存放敏感中间文件，且进程 umask 较宽松或被设为 `000`。
- **影响**：临时目录可被其他本地用户遍历、枚举；在宽松 umask 或共享临时目录配置下，还可能影响其中文件的机密性和完整性。
- **修复建议**：按 CPython 语义使用 `os.mkdir(name, 0o700)`，并在重试时保持该权限；Windows 上还需依赖临时目录 ACL/安全描述符，不能只靠 POSIX mode。
- **置信度**：高（POSIX 权限模型）。

### [P2] curl 跟随重定向时未限制协议，HTTP 重定向可转到 FTP/FTPS

- **位置**：`stdlib/urllib/request.py:256`（初始 scheme 白名单）、`stdlib/curl_glue.c:68`（重定向设置）。
- **类别**：安全 / SSRF / 协议降级。
- **证据**：

  ```c
  if (follow) {
      curl_easy_setopt(h, CURLOPT_FOLLOWLOCATION, 1L);
      curl_easy_setopt(h, CURLOPT_MAXREDIRS, 10L);
  }
  ```

  Python 入口只校验初始 URL：

  ```python
  if scheme != "http" and scheme != "https":
      raise URLError("unknown url type: " + scheme)
  ```

  但没有设置 `CURLOPT_REDIR_PROTOCOLS` 或 `CURLOPT_REDIR_PROTOCOLS_STR`。libcurl 当前文档说明，默认重定向允许 `HTTP`、`HTTPS`、`FTP`、`FTPS`；旧版本还可能允许其他非 `file` 协议。因此攻击者控制的 HTTP 服务可返回 `Location: ftp://...`，由客户端继续发起 FTP 请求。
- **触发场景**：用户访问恶意或被控制的 HTTP/HTTPS 站点，该站点返回指向内网 FTP、带凭据 URL 或其他受支持协议的重定向。
- **影响**：突破“仅支持 HTTP/HTTPS”的接口契约，形成内网协议探测、FTP 资源访问或凭据暴露；响应体还可能被 `urlopen` 缓冲并返回给调用方。
- **修复建议**：若该模块只承诺 HTTP/HTTPS，应显式设置 `CURLOPT_REDIR_PROTOCOLS_STR` 为 `http,https`，或在每次重定向后由 Python 层校验新 URL scheme。
- **置信度**：中。代码未限制是确定的；实际可利用协议取决于构建时的 libcurl 版本、编译选项和网络环境。当前官方文档确认 FTP/FTPS 为默认允许项。

### [P2] `shutil.rmtree` 的路径检查与目录枚举/删除之间存在本地符号链接竞态

- **位置**：`stdlib/shutil.py:207`（`rmtree`）、`stdlib/shutil.py:216`（子项处理）、`stdlib/shutil_glue.c:191`（POSIX `lstat`/`stat`）。
- **类别**：安全 / 竞态 / 符号链接跟随。
- **证据**：

  ```python
  def rmtree(path: str, ignore_errors: bool = False) -> None:
      try:
          if _islink(path):
              raise OSError("Cannot call rmtree on a symbolic link")
          names = os.listdir(path)
      ...
      for name in names:
          full = _osp.join(path, name)
          if _islink(full) or not _osp.isdir(full):
              os.unlink(full)
          else:
              rmtree(full, ignore_errors)
  ```

  `_islink` 使用 `lstat`，但检查后到 `os.listdir(path)`、遍历拼接路径和删除子项之间没有文件描述符或原子目录句柄保护。若攻击者能在父目录中把正在删除的真实目录替换为指向外部目录的符号链接，`os.listdir` 会跟随该链接；后续 `unlink(full)` 删除的是“经符号链接进入的目标目录”中的子项，而不是符号链接本身。
- **触发场景**：共享可写父目录中的临时目录、解压目录或其他可被本地攻击者并发重命名/替换的目录；调用方执行递归删除。
- **影响**：删除权限范围内的外部目录内容。若 `ignore_errors=True`，部分错误还会被吞掉，增加排查难度。
- **修复建议**：使用 `os.scandir` 配合目录 fd、`fstatat`/`unlinkat`/`rmdirat` 等原子操作，或在删除前以 `O_NOFOLLOW` 打开目录并在整个递归过程中使用该 fd；至少应在 `listdir` 后再次验证路径类型并避免跟随被替换的父目录。
- **置信度**：中。竞态需要攻击者能修改目标父目录并精确控制时序；在私有 `0700` 临时目录中利用难度较高。

### [P2] `WeakSet` 仅按对象身份判断相等，未实现弱引用对象的相等语义

- **位置**：`stdlib/weakref.py:69`（`add`）、`stdlib/weakref.py:73`（`__contains__`）、`stdlib/weakref.py:79`（`discard`）。
- **类别**：静默错误 / 容器语义。
- **证据**：

  ```python
  def add(self, obj):
      if obj not in self:
          self._refs.append(_ContainerRef(obj))

  def __contains__(self, obj):
      for r in self._refs:
          if r() is obj:
              return True
      return False

  def discard(self, obj):
      keep = []
      for r in self._refs:
          v = r()
          if v is not None and v is not obj:
              keep.append(r)
      self._refs = keep
  ```

  CPython 的 `WeakSet` 通过弱引用的 hash/相等关系工作：若两个存活对象定义了相等关系且哈希一致，它们应被视为同一个集合元素。当前实现只比较 `is`，因此两个相等但不同的对象会被重复加入；用其中一个对象执行 `remove`/`discard` 也不能删除另一个身份的条目。
- **触发场景**：弱引用可支持的自定义类实现了 `__eq__` 和 `__hash__`，并把两个逻辑相等的实例加入 `WeakSet`；也包括行为类似的可变值对象。
- **影响**：集合长度、成员判断、差集/交集和清理行为与 CPython 不一致；可能导致重复回调或依赖去重的逻辑错误。
- **修复建议**：对存活弱引用使用 `r() == obj`（同时保留身份快速路径），或直接使用以弱引用为键、依赖其 hash/eq 的集合结构；删除时也应按相等语义匹配。
- **置信度**：高（静态语义差异明确）；实际触发依赖运行时允许该类建立弱引用且 `__eq__` 可被正确调用。

### [P2] 文本模式 GzipFile 在有界读取恰好切分 CRLF 时会把 `\r` 提前转换成换行

- **位置**：`stdlib/gzip.py:249`（`read`）、`stdlib/gzip.py:265`（`readline`）、`stdlib/gzip.py:193`（`_universal`）。
- **类别**：静默错误 / 编码与换行边界。
- **证据**：

  ```python
  def _universal(s: str) -> str:
      return s.replace("\r\n", "\n").replace("\r", "\n")
  ```

  `read(size)` 每次只解码当前字节切片，然后对该切片独立执行换行转换：

  ```python
  chunk = self._rbuf[self._rpos:end]
  self._rpos = end
  if self._text:
      return _universal(chunk.decode(self._encoding, self._errors))
  ```

  当一次有界读取正好结束在 CRLF 的 `\r` 后时，`\r` 会先被替换为 `\n`；下一次读取得到 `\n`，于是原本一个 CRLF 被输出成两个换行。
- **触发场景**：`gzip.open(..., "rt")` 后使用较小的 `read(size)`/`readinto` 风格分块读取，且块边界落在 CRLF 中间。默认无 `size` 的整文件读取和按行读取通常不会触发。
- **影响**：文本数据出现额外空行，基于行数、偏移或文本比较的上层逻辑可能得到错误结果；这与 CPython 增量文本解码和通用换行语义不一致。
- **修复建议**：维护未完成的行尾状态，或在文本层使用增量解码器；当切片以 `\r` 结尾时暂不转换，直到确认下一字节不是 `\n`。
- **置信度**：高（字符边界推演）；是否影响实际程序取决于是否使用有界分块读取。

## 备注 / 待验证线索

- `curl_glue.c` 的响应体和响应头缓冲区在成功时通过 `pa_curl_copy` + `pa_curl_free` 移交 Python，在失败路径也会 `free(bb.p)`、`free(hb.p)`；未发现该文件中的明确内存泄漏。
- `tempfile_glue.c` 的 POSIX `open(..., O_CREAT|O_EXCL|O_RDWR, 0600)` 正确；Windows 的 `_wopen` 模式不提供 POSIX 级 owner-only ACL，实际权限仍取决于临时目录和继承的安全描述符。
- `zlib.py`/`gzip_glue.c`/`zipfile.py` 对压缩输出使用 Python 任意精度长度和逐步扩容；C 层把剩余长度截断为 `uInt` 仅用于 `avail_in/avail_out`，且 zlib 会按该容量工作，未看到直接按错误长度写越界。但解压没有压缩比或总输出上限，小压缩包仍可能造成大内存分配；这与模块声明的“整文件缓冲”边界一致，属于已知 DoS 面而非新的越界漏洞。
- `hashlib.py`、`hmac.py` 的增量更新、`copy()`、块大小填充和 SHA-3/SHAKE 填充路径未见明显边界错误；`hmac.compare_digest` 对不同长度立即返回 `False` 与 CPython 当前实现一致。
- `queue.py` 的 `shutdown(immediate=True)` 按已排空任务数减少未完成计数；仍在处理中的任务未被错误地全部标记完成，和当前 CPython“只减少被排空的任务数”的行为一致。
- `threading.py` 明确说明当前是协作式 vthread 模型，不保证 OS 线程安全；`Condition.notify` 不检查锁属主、`None` 超时不等同无限等待等差异已在模块文档中声明，未作为新发现报告。
- `stdlib/urllib/request.py` 对响应体采用整包缓冲，`urlretrieve` 也会先读完再写文件；这是已声明的流式限制。
- `stdlib/sigs/os.pysig` 将 `sep` 固定声明为 `/`、`name` 固定为 `posix`，但 `bootstrap/runtime_selfhost_os_path_finish.c` 又包含 Windows 反斜杠/盘符处理。若 Windows 构建中 `os.sep` 仍为 `/`，依赖 `os.sep` 做路径替换的上层代码（例如 `tarfile._extract_member` 的 `replace("/", os.sep)`）可能在原生 Windows 路径语义下表现不一致；本次未运行 Windows 构建，建议由 Windows 构建/测试路径进一步确认。
