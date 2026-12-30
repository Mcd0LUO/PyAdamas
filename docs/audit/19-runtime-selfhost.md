# 19 runtime-selfhost 自举运行时审计

## 覆盖范围

### 审计对象与生成关系

- 当前磁盘上的 `bootstrap/runtime_selfhost_*.py` 共 **103 个**；另有编排脚本 `bootstrap/runtime_selfhost.py`。任务描述中的“约 127 个”应对应删除前的工作树；本次 `git status` 可见该范围内约 **57 个删除、33 个修改**，报告以当前磁盘内容为准。
- `runtime/selfhost/*.py` 共 **129 个**。
- `bootstrap/runtime_selfhost_modules.py:1-13` 明确说明：这些模块使用 `cimport rt_abi`、内部 helper、字符串常量和可选 BSS 全局，直接编译成可重定位目标并链接进 `rt.o`。
- `CMakeLists.txt:114-126` 同时依赖：
  - `bootstrap/runtime_selfhost*.c`（生成的 C bridge）；
  - `runtime/selfhost/*.py`（运行时 Python 实现）；
  - `bootstrap/runtime_selfhost.py`、`runtime_selfhost_modules.py`、`runtime_selfhost_build.py`、`seed.lock`。
- 因此当前主构建关系不是“把 129 个 `runtime/selfhost` 文件拼成一个大 shard”，而是按 `RUNTIME_MODULES` 清单逐模块编译、再与旧 C bridge/原生运行时链接。`runtime/selfhost` 是当前实现源。
- `bootstrap/runtime_selfhost_*.py` 多数是 CPython 对照脚本或旧内核测试驱动，而不是 `runtime/selfhost` 的字节镜像。例如：
  - `bootstrap/runtime_selfhost_path_str.py` 是测试脚本，内部指定 `SOURCE = runtime/selfhost/path_str.py`、`ORACLE = bootstrap/runtime_selfhost_path_str.py`；
  - `bootstrap/runtime_selfhost_str_parse.py` 同样是 `rt_parse_i64` 的独立测试/对照驱动。
  本次对 102 个直接同名候选做了函数体 AST 比较，但多数 bootstrap 脚本顶层没有同名实现函数，因此该比较只能证明“它们不是简单复制的实现文件”，不能作为函数同步证据。人工抽样核对 `path_str`、`str_parse`、`json_escape` 后，未发现“生成器把 runtime 源复制到 bootstrap”的步骤；旧 bootstrap 文件的价值主要是 oracle/测试契约。

### 完整阅读或连续大段细读

以下文件阅读了全文，或覆盖了绝大部分连续实现：

- `runtime/selfhost/random_mod.py`（约 1–485 行）
- `runtime/selfhost/str_numconv_mod.py`（1–573 行）
- `runtime/selfhost/str_codec_mod.py`（约 55–381 行）
- `runtime/selfhost/json_escape.py`（1–179 行）
- `runtime/selfhost/datetime.py`（1–203 行）
- `runtime/selfhost/datetime_finish.py`（约 1–298 行）
- `runtime/selfhost/path_str.py`（1–197 行）
- `runtime/selfhost/path_pure.py`（1–108 行）
- `runtime/selfhost/os_path_finish.py`（1–167 行）
- `runtime/selfhost/format_extra.py`（1–104 行）
- `runtime/selfhost/hash_mod.py`（1–30 行）
- `runtime/selfhost/re_finish.py`（1–55 行）
- `runtime/selfhost/dict_int.py`（1–38 行）
- `runtime/selfhost/bigint_ops.py`（1–169 行）
- `runtime/selfhost/bigint_finish.py`（1–180 行）
- `runtime/selfhost/bigint_extra.py`（1–280 行）

### 高风险段落深读

- `runtime/selfhost/bigint_mod.py`：大整数分配、符号、进位、除法、取模、移位、字符串/浮点转换等关键段，约 101–392、393–722、843–1022、1090–1399 行。
- `runtime/selfhost/bigint_core.py`：1–220 行。
- `runtime/selfhost/json_parser.py`：1–280 行，重点是数字扫描、字符串转义和错误处理。
- `runtime/selfhost/str_methods_mod.py`：码点/UTF-8 辅助函数、`split`/`splitlines`/`strip` 等段，约 34–100、200–369、1155–1300、1438–1572 行。
- `runtime/selfhost/slice_mod.py`：切片边界、扩展切片、list 切片赋值和引用计数调整，约 178–252、648–872 行。
- `runtime/selfhost/sort_mod.py`：Timsort 的 run 检测、合并、稳定性和 key 排序，约 1–180、366–525 行。
- `runtime/selfhost/re_mod.py`：编译/VM 入口、回溯与搜索路径抽样，约 80–184、2020–2169 行。
- `bootstrap/runtime_selfhost_modules.py`：1–345 行，核对模块清单、导出符号和编译方式。
- `bootstrap/runtime_selfhost_build.py`、`bootstrap/runtime_selfhost.py`：构建入口、源/桥/oracle 关系和 lower 调用链定位。

### 抽样与定向检索

对下列文件做了函数清单、关键分支、危险模式（`while`、除法、索引、分配、格式化、编码、递归深度等）或局部阅读：

- `runtime/selfhost/json_mod.py`
- `runtime/selfhost/formatting.py`
- `runtime/selfhost/fmt_mod.py`
- `runtime/selfhost/dict_mod.py`
- `runtime/selfhost/dict_set_ops.py`
- `runtime/selfhost/dict_set_extra.py`
- `runtime/selfhost/list_core_mod.py`
- `runtime/selfhost/list_slice.py`
- `runtime/selfhost/set_zip_mod.py`
- `runtime/selfhost/bytes_mod.py`
- `runtime/selfhost/path_finish.py`
- `runtime/selfhost/str_repr_mod.py`
- `runtime/selfhost/sha256_mod.py`
- `runtime/selfhost/math_mod.py`
- `runtime/selfhost/str_parse.py`

bootstrap 侧抽样：

- `bootstrap/runtime_selfhost_str_parse.py`（全文）
- `bootstrap/runtime_selfhost_path_str.py`（全文）
- `bootstrap/runtime_selfhost_json_escape.py`（头部及转义规则）

其余约 **92 个 runtime 文件**未逐行通读，只做了文件名、行数、函数名和定向模式检索；因此本报告不声称这些文件没有缺陷。已重点核对但未形成确认发现的方向包括：大整数 floor/mod 的符号与余数修正、list 切片赋值的旧元素释放顺序、Timsort 稳定性、datetime 校验和加减进位、POSIX path 的 `.`/`..` 处理、哈希值归一化等。

## 发现

### [P1] `random.randint()` 命中完整 int64 区间时宽度回绕为 0，固定返回下界且不消费 RNG

- **位置**：
  - `runtime/selfhost/random_mod.py:132-145`
  - `runtime/selfhost/random_mod.py:240-246`
  - `src/lower/native2.py:667-673`
- **类别**：静默错误值 / 随机数边界。
- **证据**：

  ```python
  def _rng_randbelow(r: int, n: u64) -> u64:
      if n == 0:
          return 0
      ...

  def pa_random_randint(r: int, a: int, b: int) -> int:
      if a > b:
          rt.pa_raise_c("ValueError", "empty range for randrange()")
      au: u64 = a
      bu: u64 = b
      width: u64 = bu - au + 1
      return au + _rng_randbelow(r, width)
  ```

  当 `a = -2^63`、`b = 2^63-1` 时，数学宽度是 `2^64`，但 `width` 是 `u64`：

  ```text
  (2^63-1) - (-2^63) + 1 = 2^64
  ```

  无符号 64 位加法/减法回绕后 `width == 0`。`_rng_randbelow(0)` 随即返回 `0`，所以该调用对任何 RNG 状态都返回 `a`，并且没有像正常拒绝采样路径那样消费随机字。

  lower 对模块级和实例方法都直接调用该运行时函数：

  ```python
  return e_call_rt(m, f, "pa_random_randint", IR_INT, [recv3, a3, b3])
  ```

- **触发场景**：

  ```python
  import random
  random.seed(1)
  print(random.randint(-9223372036854775808, 9223372036854775807))
  ```

  CPython 会从完整 64 位区间均匀抽样；PyAdamas 静态调用链上的预期行为是固定输出 `-9223372036854775808`，并使后续随机序列偏移。

- **影响**：完整合法 int64 闭区间上的随机结果错误、分布退化，并破坏“相同种子序列一致”的兼容承诺。该问题不崩溃，但属于特定边界输入下的静默错误结果。
- **修复建议**：为 `n == 2^64` 提供专门的 64 位无符号随机字路径（该宽度下不存在拒绝采样），或使用 128 位/大整数宽度计算；同时保证 RNG 消费次数与 CPython 的 `getrandbits(64)` 路径一致。
- **置信度**：高（静态类型、调用链和回绕算术明确）；未实际编译运行，因为本次只做只读审计且禁止写 `build/`。

### [P2] 数字字符串解析的下划线规则双向不一致：`int()` 接受重复/结尾下划线，`float()` 拒绝合法下划线

- **位置**：
  - `runtime/selfhost/str_numconv_mod.py:524-545`（`pa_str_to_i64`）
  - `runtime/selfhost/str_numconv_mod.py:548-573`（`pa_str_to_f64`）
  - `src/lower/call_gen.py:495-505`（`int(str)` 直接 lowering 到 `pa_str_to_i64`）
- **类别**：静默错误值 / 错误异常、CPython 字符串转换边界。
- **证据**：

  整数解析只在第一个下划线前检查是否已有数字，但遇到下划线后没有把“上一字符是下划线”的状态清零：

  ```python
  acc = 0
  any_d = 0
  while i < ln:
      c: int = p[i]
      if c == 95:
          if any_d == 0:
              break
          i += 1
          continue
      d = _digit_val(c)
      if d < 0 or d >= b:
          break
      acc = acc * b + d
      any_d = 1
      i += 1
  ...
  if any_d == 0 or i != ln:
      _raise_int_literal_err(s_addr, b)
  ```

  因而 `1__2` 的第二个下划线仍被当作合法分隔符；结尾的 `1_` 也会在跳过下划线后因 `i == ln`、`any_d == 1` 而被接受。CPython 的实测行为是：

  ```text
  int("1__2") -> ValueError: invalid literal for int() with base 10: '1__2'
  int("1_")   -> ValueError: invalid literal for int() with base 10: '1_'
  ```

  浮点路径则把原始字节直接交给 C `strtod`，没有预处理 Python 数字下划线：

  ```python
  v = rt.strtod(buf, end_p)
  ...
  cur = ep - ba
  while cur < ln:
      if _is_space(buf[cur]) == 0:
          break
      cur += 1
  if cur != ln:
      bad = 1
  ```

  CPython 实测接受：

  ```text
  float("1_2.3")  -> 12.3
  float("1.2_3")  -> 1.23
  ```

  而 `float("1__2")`、`float("_1.0")`、`float("1._0")` 仍应失败。当前实现会把所有含下划线的合法浮点字符串判为非法。

- **触发场景**：

  ```python
  int("1__2")      # PyAdamas 静态路径预期得到 12，而不是 ValueError
  float("1_2.3")   # PyAdamas 预期抛出 ValueError，而不是 12.3
  ```

- **影响**：非法输入被静默接受、合法输入被错误拒绝；对依赖 `int()`/`float()` 校验或解析配置、数值文本的程序会产生不同控制流和结果。
- **修复建议**：整数解析应显式维护“上一字符是否为下划线”，只允许数字之间的单个下划线，并在结尾或指数/前缀边界拒绝。浮点解析应使用同样的 Python 数字词法状态机先验证并移除合法下划线，不能简单删除全部 `_`（否则会错误接受 `_1`、`1._` 等）。`bigint_mod.py` 中 `_big_from_text` 在遇到下划线时把 `digit` 置零、结尾再检查的写法可作为整数规则参考。
- **置信度**：高（CPython 行为已用只读 `python -B` 命令验证；lowering 路径明确）。未执行 PyAdamas 编译产物。

### [P2] UTF-8 末尾不完整序列的 `errors="replace"` 会产生多个替换字符，严格模式错误范围也偏短

- **位置**：`runtime/selfhost/str_codec_mod.py:254-289`；错误消息构造在 `:137-146`；带 `errors` 参数的 bytes decode 调用链在 `src/lower/sequence_ops.py:243-254`。
- **类别**：字符串/编码边界、错误处理与异常消息。
- **证据**：

  ```python
  if i + j >= n:
      span = j
      reason = "unexpected end of data"
      break
  ...
  if mode == 0:
      _codec_raise_decode_err(kind, reason, b0, i, span)
  ...
  if mode == 1:
      w[wpos] = 239  # U+FFFD UTF-8 首字节
      w[wpos + 1] = 191
      w[wpos + 2] = 189
      wpos += 3
      cps += 1
  i += span
  ```

  对两字节序列 `b"\xe2\x82"`：

  1. 首字节 `0xe2` 需要两个 continuation，但输入在第二个 continuation 前结束；此时 `j == 1`，所以 `span = 1`，只推进首字节。
  2. 下一轮把剩余的 `0x82` 当作非法起始字节，再次产生一个 U+FFFD。

  CPython 3.14 的实测结果是：

  ```text
  b'\xe2\x82'.decode('utf-8', 'replace') == '\ufffd'
  ```

  严格模式下 CPython 的异常位置为 `start=0, end=2`，消息为：

  ```text
  'utf-8' codec can't decode bytes in position 0-1: unexpected end of data
  ```

  当前 `_codec_raise_decode_err` 在 `span == 1` 时只构造 `position 0` 的单字节消息；异常对象的 `start/end` 等属性是否由上层 C 运行时补齐，本次未继续追踪。

- **触发场景**：

  ```python
  b"\xe2\x82".decode("utf-8", "replace")
  b"\xe2\x82".decode("utf-8")  # 期望 UnicodeDecodeError 的结束位置为 2
  ```

  普通无参数 `decode()` 默认 strict，走 `pa_bytes_decode`；显式传入 `errors="replace"` 或 `errors="ignore"` 时，lower 会调用 `pa_bytes_decode_ex`。

- **影响**：截断 UTF-8 输入的替换字符数量、字符串长度和后续索引/切片结果与 CPython 不同；严格模式的错误文本及可能的 `start/end` 元数据也不一致。
- **修复建议**：遇到“输入在完整序列结束前耗尽”时，应把当前不完整序列的所有可用字节作为一个错误 span（例如 EOF 分支使用 `n - i`），只输出一个替换字符；非法 continuation 分支仍可按实际已消费字节数处理。
- **置信度**：高（CPython 输出已实测，代码分支和调用路径明确）；异常对象属性的最终 C 层设置未完全验证，故错误属性影响标为中等。

### [P2] `random.getrandbits(64)` 丢失最高位，`k > 64` 截断为低 64 位且大 `k` 无上限

- **位置**：
  - `runtime/selfhost/random_mod.py:114-129`
  - `runtime/selfhost/random_mod.py:356-361`
  - `src/lower/native2.py:762-766`
- **类别**：整数边界 / 随机数语义、潜在 CPU 资源消耗。
- **证据**：

  ```python
  def _rng_getrandbits_u64(r: int, bits: int) -> u64:
      ...
      while left > 0:
          w: u32 = _rng_next_u32(r)
          if left < 32:
              w = w & ((1 << left) - 1)
          if shift < 64:
              wv: u64 = w
              res = res | (wv << shift)
          shift += 32
          left -= 32
      return res

  def pa_random_getrandbits(r: int, k: int) -> int:
      ...
      bits: u64 = _rng_getrandbits_u64(g, k)
      return bits & 9223372036854775807
  ```

  对 `k == 64`，底层仍得到完整 64 位字，但公共函数用 `2^63-1` 掩码清除最高位，因此不可能返回 `2^63` 到 `2^64-1`。对 `k > 64`，高于 64 位的 word 因 `shift >= 64` 不再写入；函数仍按 `ceil(k/32)` 循环，若 `k` 接近 i64 上限，会产生数量级为 `10^18` 的 MT 字生成循环，虽然没有按 `k` 分配输出缓冲，但 CPU 时间实际上不可接受。

- **触发场景**：

  ```python
  random.getrandbits(64)
  random.getrandbits(10**18)  # 静态 i64 路径下的极大循环；具体字面量是否转 bigint 需结合类型推断
  ```

- **影响**：CPython 支持任意位数；在当前 i64 模型下至少 `k == 64` 的返回范围错误，超大 `k` 可造成长时间无响应。若项目把随机 API 明确限制为 63 位有符号整数，则这是已知设计限制，但当前掩码不是确定的有符号回绕，且没有对超大 `k` 给出明确异常，仍建议单独处理。
- **修复建议**：`k <= 64` 时按目标整数表示返回完整无符号值或显式转为有符号语义；更大的位数应走大整数输出缓冲与转换，或在静态边界明确拒绝并抛出与 CPython 一致的异常。对超大 `k` 增加可验证的资源上限/错误路径。
- **置信度**：中。`k=64` 的位丢失是静态确定的；但 PyAdamas 文档将 `int` 定义为 i64，且大整数字面量/变量可能在其他路径走 `pa_big_*`，因此“任意大 `k` 是否总能到达该函数”还需要一次实际编译或类型推断测试确认。

## 备注 / 待验证线索

1. `runtime/selfhost/str_parse.py:42-46` 的旧 `rt_parse_i64` 同样没有在遇到下划线时重置数字状态，和 `pa_str_to_i64` 存在同形问题。当前编译器对 `int(str)` 的直接路径已确认是 `pa_str_to_i64`（`src/lower/call_gen.py:495-505`）；旧叶子函数是否仍被生成 C bridge 或测试使用，需要结合 `runtime_selfhost.py` 的 kernel 映射和实际链接产物确认。
2. 本次未发现可静态确认的 P0 内存破坏、越界或引用计数错误。`bigint_mod.py` 的除法/取模符号修正、`slice_mod.py` 的切片赋值旧元素释放、`sort_mod.py` 的稳定合并均经过关键路径阅读；但这些文件体积较大，未做全部分支和 ASan 验证。
3. 以下差异在 `docs/reference/compatibility.md` 中已有明确记录，因此未作为新缺陷报告：
   - 默认 `str.strip()`/`split()` 等仅识别 ASCII 空白（约 103–104 行）；
   - `chr()` 拒绝代理项（约 106–107 行）；
   - i64 溢出、`MIN // -1`、`int(float)` 等采用保守/有意偏差（约 248–252 行）；
   - `random.gauss`/`expovariate` 等算法不保证与 CPython 序列一致（约 52 行）；
   - `json` 不支持 `ensure_ascii`、`separators`、`default` 等参数（约 68 行）；
   - `datetime` 不支持时区和 `fromtimestamp`（约 61 行）。
4. 未运行 gate、测试套件或任何会写入 `build/` 的命令；CPython 语义对照仅使用 `python -B -c` 只读执行，没有在仓库创建临时文件。
