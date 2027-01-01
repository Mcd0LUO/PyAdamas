# 19 runtime-selfhost 自举运行时（第二轮）

## 覆盖范围

- 基线：`5d4bc06f`；当前 `HEAD=8aecaa18670257e1b824b94a898c555a30c52b24`。审计对象为磁盘当前工作树；本分区相关路径（`runtime/selfhost/`、`bootstrap/runtime_selfhost*.py`、`bootstrap/runtime_selfhost_modules.py`、`bootstrap/runtime_selfhost_build.py`）没有未提交修改。
- 当前规模：`bootstrap/runtime_selfhost_*.py` **103 个**，`runtime/selfhost/*.py` **152 个**；第一轮分别为 103 个和 129 个。`5d4bc06f..HEAD` 间，`runtime/selfhost/` 有 53 个文件发生变化，`bootstrap/` 下有 98 个 `runtime_selfhost*` 相关文件变化。
- 迁移主线：`d3853168` 将 65 个旧 `rt_*.c` 单元和 79 个 C bridge 迁入 47 个 self-hosted 模块；之后 `921057b0`、`017ce30f`、`862718bb`、`fd08d5a1` 继续迁移 `any_num_cmp`、`class_guard_nested`、`lang_finish`、`class_dyn`；`9aa509dd`、`e70c6ce8`、`fe838042`、`c5901edb`、`3786cfa9`、`8aecaa18` 包含后续修复。
- 生成/镜像关系与第一轮结论一致：`runtime/selfhost/*.py` 是当前运行时 Python 实现；`bootstrap/runtime_selfhost_modules.py` 的 `RUNTIME_MODULES` 是逐模块编译清单，`runtime_selfhost_build.py` 调用 `runtime_selfhost.build()`。多数 `bootstrap/runtime_selfhost_*.py` 是旧内核的 oracle、测试驱动、拼接片段或生成器，不是 `runtime/selfhost` 的字节镜像。
- 本轮重点复核了迁移后的 `random_mod.py`、`str_numconv_mod.py`、`str_codec_mod.py`、`json_mod.py`、`class_mod.py`、`bytes_mod.py`，并核对旧叶子 `str_parse.py`、`str_codec.py` 与调用/lowering。`datetime_mod.py`、`path_mod.py`、`os_path_mod.py`、`re_mod.py`、`dict_mod.py`、`list_core_mod.py`、`slice_mod.py`、`sort_mod.py`、`str_methods_mod.py`、`fmt_mod.py`、`math_mod.py`、`hash_mod.py`、`sha256_mod.py`、`file_mod.py`、`os_mod.py`、`itertools_mod.py` 等仅做了清单、diff、关键函数和危险模式扫描；第一轮已深读的大模块没有在本轮逐行重读。

本轮创建并运行的独立 CPython 脚本（不 import PyAdamas、不编译产物）：

- `scripts/19-runtime-selfhost/cpython_boundary_checks.py`
- 输出留存：`scripts/19-runtime-selfhost/cpython_boundary_output.txt`

脚本覆盖整数/浮点下划线、符号与空白、int64 溢出、UTF-8 EOF/非法 continuation、`getrandbits`/`randint` 宽度、带步长 `randrange` 计数、JSON 键序列化、libc `strtod("nan(...)")` 行为。

## 第一轮发现复核

| 编号 | 第一轮级别 | 标题 | 第二轮状态 | 现行证据（file:line） | 验证方式 | 备注 |
|---|---:|---|---|---|---|---|
| 19-1 | P1 | `random.randint()` 完整 int64 区间宽度回绕为 0 | **已修复（静态）** | `runtime/selfhost/random_mod.py:146-155` 新增 65-bit rejection draw；`:252-264` 在 `width == 0` 时调用它，并把 `u64` 结果拆成有符号 int64；`docs/reference/compatibility.md:53` 明确记录该行为。回归测试：`tests/run/random_full_range.py`。 | 静态阅读；CPython 脚本验证 `2^64` 的 `bit_length()==65`。未运行 PyAdamas 编译产物。 | 全区间语义与 CPython 的拒绝采样一致；实际 RNG 序列仍需编译/运行确认。 |
| 19-2 | P2 | `int()` 接受重复/结尾下划线，`float()` 拒绝合法下划线 | **已修复（静态）** | `runtime/selfhost/str_numconv_mod.py:495-557` 用 `prev_us` 和 `any_digit` 限制下划线只能出现在数字之间，并允许 base 前缀后的首个下划线；`:560-612` 的 `_sanitize_float_digits()` 只在前后均为数字时删除下划线，否则报错。int64 溢出也在同一解析器中检查。回归测试：`tests/run/str_conv_underscores.py`、`tests/run/int_parse_overflow.py`。 | 静态阅读；本机 CPython 3.13.16 脚本复跑了合法/非法下划线及符号后空白。 | 第一轮备注中的旧 `runtime/selfhost/str_parse.py:39-75` 也已加入 `prev_us` 状态机。但旧 `rt_parse_i64()` 仍没有 int64 溢出检查；该文件未出现在 `runtime_selfhost_modules.py` 当前模块清单中，全仓检索也只有独立测试 `bootstrap/test_runtime_selfhost_str_parse.py` 引用 `rt_parse_i64`。因此判断为旧 oracle/测试路径残留，当前 `int(str)` 生产路径是 `pa_str_to_i64`（`src/lower/call_gen.py`）。若旧测试或其他生成目标仍编译它，溢出行为与新实现不同。 |
| 19-3 | P2 | UTF-8 末尾不完整序列在 `replace` 下产生多个 U+FFFD，严格错误范围偏短 | **部分修复** | 主实现 `runtime/selfhost/str_codec_mod.py:252-289` 在输入耗尽时设置 `span = n - i`，一次跳过整个不完整序列；错误消息在 `:137-146` 对多字节 span 输出 `position start-end`。`pa_bytes_decode_ex()`/`pa_bytes_decode()` 位于 `:296-301`。回归测试：`tests/run/bytes_utf8_truncated_error.py`。 | 静态阅读；CPython 脚本确认 `b"\xe2\x82".decode("utf-8","replace")` 为单个 U+FFFD，strict 的 `start=0,end=2`、消息为 `position 0-1`。 | 仍有两处残余：(1) `runtime/selfhost/str_codec.py:130-170` 的旧叶子仍在 EOF 时使用 `span=j`（例如两字节序列只跳过首字节），而 `bootstrap/test_runtime_selfhost_str_codec.py:13-32` 仍以该文件为 `SOURCE`；它看起来是旧内核/独立测试路径，当前 `runtime_selfhost_modules.py:246-249` 只导出 `str_codec_mod.py`，也未找到 `bootstrap/runtime_selfhost_str_codec*.c` 或 `runtime/rt_str_codec*.c`，但没有做完整构建链接确认。(2) 当前 Python 错误构造只传消息字符串，未看到 `UnicodeDecodeError.start/end/encoding/reason` 属性赋值；`docs/reference/compatibility.md:29-31` 说明异常对象主要保证 `args`/消息、自定义异常属性不完整。是否有 C 层针对 `UnicodeDecodeError` 的特殊构造仍需编译运行确认。 |
| 19-4 | P2 | `getrandbits(64)` 丢最高位，`k>64` 截断且可能产生超大循环 | **已变化** | `runtime/selfhost/random_mod.py:374-381` 对负数和 `k>63` 显式抛出 `ValueError`；`k<=63` 时的 `& 2^63-1` 对 63 位输入无实际影响。`docs/reference/compatibility.md:53` 明确记录“只接受 0–63 位，更大值因 signed 64-bit int 抛 `ValueError`”。 | 静态阅读；CPython 脚本确认 `getrandbits(64)` 合法。未运行 PyAdamas。 | 从“静默错误值/潜在长循环”变为 fail-closed 的有意限制，但仍**不是** CPython 的任意位宽语义。另：`k<0` 的消息是 `"number of bits must be greater than zero"`，CPython 3.13 实际为 `number of bits must be nonnegative`；仅错误文本差异，且当前文档已声明 0–63 限制。 |

第一轮没有 P0。上述统计为：**已修复 2 条、部分修复 1 条、已变化 1 条、仍存在 0 条、无法确认 0 条**；其中“部分修复”和“已变化”均包含需要构建/运行才能闭环的测试路径或异常属性问题。

## 第二轮新发现

### [P2] 完整 int64 区间的带步长 `randrange()` 会因有符号减法回绕而把计数算成 0

- **位置**：
  - `runtime/selfhost/random_mod.py:334-346`
  - `src/lower/native2.py:767-787`
  - 语义对照：`docs/reference/compatibility.md:237-243` 明确记录 i64 算术回绕是有意设计。
- **类别**：整数边界 / 随机数域收缩；在极端端点和非单位步长下表现为固定返回值且不消费 RNG。
- **证据**：

  ```python
  def pa_random_randrange(r: int, a: int, b: int, step: int) -> int:
      ...
      if step > 0:
          if b <= a:
              ...
          n = (b - a + step - 1) // step
      ...
      k = _rng_randbelow(g, n)
      return a + step * k
  ```

  对 `a=-2^63`、`b=2^63-1`、`step=2`，数学宽度是 `2^64-1`，CPython 的步数为：

  ```text
  ceil((2^64-1) / 2) = 2^63
  ```

  但 i64 下 `b-a` 先回绕为 `-1`，随后：

  ```text
  (-1) + 2 - 1 = 0
  ```

  因而 `n=0`；`_rng_randbelow()` 对 `n==0` 直接返回 0（`random_mod.py:132-134`），最终恒为 `a`，也不读取随机字。`step=2^63-1` 时真实计数为 3，当前有符号表达式同样得到 0。脚本 `cpython_boundary_checks.py` 的 i64 回绕模型输出为：

  ```text
  [(1, 18446744073709551615, -1),
   (2, 9223372036854775808, 0),
   (9223372036854775807, 3, 0)]
  ```

  其中 `step=1` 的 `-1` 是有符号中间结果；它作为 `u64` 传给 `_rng_randbelow()` 后会解释为 `2^64-1`，因此单位步长的排除型区间恰好正确。`step>1` 时先发生的减法回绕和随后的抵消不能靠无符号转换恢复。
- **触发场景**：

  ```python
  random.randrange(-9223372036854775808, 9223372036854775807, 2)
  ```

  负步长反向区间使用同一类有符号 `a-b`、`-step` 表达式（`random_mod.py:341-344`），在极端端点也可能有对称问题；`step=-2^63` 时 `step` 取绝对值还可能触发 i64 否定溢出。
- **影响**：随机分布、采样结果和 RNG 序列在极端区间/步长下与 CPython 不一致；常见小范围、单位步长不受影响。由于 `docs/reference/compatibility.md:257-259` 明确把一般 i64 回绕列为“不是 bug 要修”，该条可作为**已知 i64 设计在随机 API 上的残余边界**处理；若产品承诺完整 int64 端点和任意支持的 `step`，则应升为 P1。
- **修复建议**：对排除型宽度使用无符号 `width = bu - au`，并用不溢出的向上取整公式 `(width - 1) // step + 1`（`width>0`）；负步长用无符号幅值处理。最终 `a + step*k` 也建议在 `u64` 中完成后再转换为有符号结果，避免乘法/加法的有符号溢出 UB。修复后应增加 `step=2`、`step=MAX`、负步长和 RNG 消费次数测试。
- **置信度**：中高。调用链、i64 回绕策略和算术结果均为静态/独立脚本确认；未实际编译运行 PyAdamas，且 `random.randrange` 的极端步长是否经过前端类型推导和常量折叠仍需构建验证。

### [P2][低置信] Linux/glibc 下 `float("nan(...)")` 可能被接受，而 CPython 拒绝

- **位置**：`runtime/selfhost/str_numconv_mod.py:582-612`。
- **类别**：浮点解析兼容性 / 错误处理。
- **证据**：`pa_str_to_f64()` 只做下划线清洗，然后调用原生 `rt.strtod()`，最后仅跳过尾部 ASCII 空白并要求到达字符串结尾：

  ```python
  v = rt.strtod(buf, end_p)
  ...
  if bad == 0:
      cur = ep - ba
      while cur < ln and _is_space(buf[cur]) != 0:
          cur += 1
      if cur != ln:
          bad = 1
  ```

  CPython 3.13.16 实测：

  ```text
  float("nan(abc)") -> ValueError: could not convert string to float: 'nan(abc)'
  ```

  而 C11 允许 `nan(n-char-sequence)` 形式；在 glibc 上，`strtod("nan(abc)", &end)` 通常会消费整个括号序列。若目标 Linux 运行时确为 glibc 且 `rt.strtod` 是 libc 原始实现，PyAdamas 可能返回 NaN 而不是抛 `ValueError`。
- **触发场景**：`float("nan(payload)")`、`float("nan(payload) ")` 等窄输入。
- **影响**：仅影响 CPython 拒绝的 NaN 载荷字符串；不会造成内存破坏，但会让依赖异常的程序得到不同结果。Windows 本机使用 `msvcrt.dll` 的独立 `ctypes` 探测显示 `strtod("nan(abc)")` 的 consumed length 为 0，当前实现会走 `ep == ba` 的失败路径，因此该问题有平台差异。
- **修复建议**：在 `strtod` 前按 CPython 的浮点语法做严格校验，或在解析成功后额外拒绝 `nan(` 后存在非空载荷/括号形式（同时保留合法 `nan`、`inf`、`infinity`）。需要在 Linux 目标上用独立 C 程序或构建后的运行时确认 libc 行为。
- **置信度**：低。未在 Linux 目标运行，也未证明 `rt.strtod` 没有自定义包装；Windows 实测不触发。

## 仍存疑 / 无法验证

1. **未执行 PyAdamas 构建、gate、测试、ASan 或生成二进制**。所有“修复正确”的结论均为静态代码、调用链、测试文件和宿主 CPython 算术/语义对照；随机序列、异常属性、实际溢出指令和链接结果仍需允许构建时验证。
2. `UnicodeDecodeError` 的 `start`、`end`、`encoding`、`reason` 属性是否由 C 异常构造器补齐，本轮只找到消息字符串构造，未找到专用属性写入；若未补齐，第一轮 P2 的异常元数据部分仍未闭环。
3. 旧叶子 `runtime/selfhost/str_codec.py`、`str_parse.py` 与对应 `bootstrap/test_runtime_selfhost_*.py` 仍保留旧行为。当前模块清单和全仓符号检索表明它们不是新 `_mod` 生产路径的一部分，但无法在禁止构建/链接的条件下排除某些独立测试目标或旧生成器仍编译它们。
4. `getrandbits(k)` 的任意大整数位宽仍为有意拒绝；这与 CPython 不一致，但已在 `docs/reference/compatibility.md:53` 文档化。负数错误文本差异也未在本轮修改。
5. 迁移后的 `json_mod.py`、`class_mod.py`、`bytes_mod.py`、`datetime_mod.py`、`path_mod.py`、`re_mod.py` 等文件体量较大；本轮对 JSON 数字/字符串转义/容器写出、类相等、bytes 查找/分割/替换/连接等关键分支做了阅读，但没有完成全部分支、递归深度、引用计数和 ASan 验证。
6. 工作树中未提交的文档、C 运行时 subprocess/net、stdlib 等改动不属于本分区；本分区文件状态干净，未把其他分区的未提交修改作为审计结论。
