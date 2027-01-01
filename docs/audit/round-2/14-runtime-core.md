# 14 runtime-core（第二轮）

## 覆盖范围

本轮以 `8aecaa18` 加当前工作树为准，复核第一轮报告：

- `docs/audit/14-runtime-core.md`
- `docs/audit/round-2/BRIEF.md`

第一轮指定的 21 个文件为：

`rt_gc.c`、`rt_rc.c`、`rt_eh.c`、`rt_personality.c`、`rt_cffi.c`、`rt_win_abi.c`、`rt_win32_init.c`、`rt_core_gc_stats.c`、`rt_gc_internal.h`、`rt_rc_internal.h`、`rt_core_internal.h`、`rt_internal.h`、`rt_os_private.h`、`rt_tempstack_internal.h`、`rt_list_internal.h`、`rt_dict_layout.h`、`rt_dyn_internal.h`、`rt_json_codec.h`、`rt_json_value.h`、`rt_re_match.h`、`rt_str_common.h`。

同时按第一轮提示检查了运行时迁移后的 Python 实现：

- `runtime/selfhost/dict_mod.py`
- `runtime/selfhost/dict_core.py`、`dict_int.py`
- `runtime/selfhost/json_mod.py`
- `runtime/selfhost/re_match_mod.py`
- `runtime/selfhost/list_mod.py`
- `runtime/selfhost/class_container_mod.py`

只读检查了 `git diff 5d4bc06f..HEAD`、当前工作树状态、相关生成器与测试。未构建、未运行 gate、未编译 `pyadamas`、未修改源码或测试。仅新增了允许的验证脚本：

- `docs/audit/round-2/scripts/14-runtime-core/verify_round1_cffi_dict.py`

变更筛选结果：

- 21 个指定文件中，自 `5d4bc06f` 以来只有 `rt_cffi.c` 有实质差异；其依赖的 `runtime/win_shim/utf8.h` 也有长度参数修复。
- `rt_dict_layout.h` 及 GC/RC/EH/personality/Win ABI 等 C 文件本身没有差异。
- 字典实现已主要迁移到 `runtime/selfhost/dict_mod.py`；旧 `rt_dict.c`、`rt_dict_str.c` 等已不在当前 `runtime/` 树中。
- 当前工作树另有 `runtime/rt_subprocess_posix.c`、`runtime/rt_vthread.c` 的未提交修改，但它们不属于本轮 21 个文件的指定范围，未作为本分区发现展开。

## 第一轮发现复核

第一轮没有 P0/P1 正式发现；有 2 条 P2。复核统计为：

| 状态 | 数量 |
|---|---:|
| 已修复 | 2 |
| 部分修复 | 0 |
| 仍存在 | 0 |
| 已变化 | 0 |
| 无法确认 | 0 |

### [P2] 1. CFFI/dylib 内嵌 NUL 截断路径：**已修复**

- 第一轮位置：`runtime/rt_cffi.c:8-17`、`runtime/rt_cffi.c:70-88`、`runtime/win_shim/utf8.h:9-20`。
- 当前位置：
  - POSIX 路径检查与长度受限错误格式化：`runtime/rt_cffi.c:8-22`
  - Windows 长度感知 UTF-8 转换、NUL 检查和加载：`runtime/rt_cffi.c:74-98`
  - 长度感知转换实现：`runtime/win_shim/utf8.h:68-93`
- 现行关键代码：

  ```c
  if (path->len > 0 &&
      memchr(path->data, '\0', (size_t)path->len) != NULL) {
      pa_raise_c("ValueError", "embedded null byte");
  }
  ```

  Windows 侧使用：

  ```c
  wchar_t* wpath = pa_win_path_n(path->data, (size_t)path->len);
  HMODULE h = LoadLibraryW(wpath);
  ```

  错误信息也改为 `%.*s`，长度由 `path->len` 限制。`pa_raise_c()` 在 `runtime/rt_api_unwind.h:143` 声明为 `_Noreturn`。

- 复核结论：
  - 运行时不再把含 NUL 的 Python 字符串静默截断后传给 `dlopen`/`LoadLibraryW`，而是抛出 `ValueError("embedded null byte")`。
  - 新增测试 `tests/run/dylib_load_nul_path.py:1-14` 覆盖普通中段 NUL、首字符 NUL、扩展名前 NUL 和中文路径加 NUL；测试预期均为 `ValueError`。
  - 符号名 API 的输入来自编译期 C 标识符/interned 字符串，未发现运行时用户可控符号名进入该 NUL 路径的新证据。

- 轻量验证：
  - 脚本 `verify_round1_cffi_dict.py` 验证了 `memchr` 只检查逻辑长度、不把末尾终止 NUL 计入，以及 C `%.*s` 遇到 NUL 即停止的语义。
  - 在当前 Windows 主机上用独立 `ctypes` 调用不存在的 NUL 截断路径，`LoadLibraryW` 按预期返回 `NULL`、`GetLastError()==126`。该验证只证明 Win32 语义，不代表已编译运行 PyAdamas 运行时；后者由静态修复和测试文件共同支持。
- 残余说明：错误类型是 `ValueError` 而非第一轮举例的 `OSError`，但与 CPython 路径参数行为和新增测试一致，不构成问题。

### [P2] 2. 字典 24 位索引无容量保护：**已修复（fail-closed panic）**

- 第一轮位置：`runtime/rt_dict_layout.h:8-21`、`runtime/rt_dict_layout.h:27-38`；扩容调用在旧 `runtime/selfhost/dict_mod.py`。
- 当前状态：
  - 24 位编码和 tombstone 定义仍在 `runtime/rt_dict_layout.h:8-22`，但当前活动字典实现已经是 Python 自宿主模块 `runtime/selfhost/dict_mod.py`。
  - `dict_mod.py` 的 `_strmap_insert()`、`_reserve()` 和 `pa_dict_set()` 均增加了容量检查：
    - `runtime/selfhost/dict_mod.py:705-708`
    - `runtime/selfhost/dict_mod.py:771-776`
    - `runtime/selfhost/dict_mod.py:1073-1076`
  - 统一阈值为：

    ```python
    if ncap > 16777215 - 1:
        rt.panic_c("dict too large")
    ```

  - 普通插入路径在条目数组翻倍前检查；批量保留/合并路径在计算 `ncap` 后检查；字符串标量映射的快速插入路径也有同样检查。
  - `_reindex()` 本身没有单独的 `nicap` 上限判断，但其调用前的条目容量检查、`nent` 高水位和索引扩容关系使当前路径无法在不先触发条目容量保护的情况下构造更大的 `e`。

- 编码边界复核：
  - 脚本复现了第一轮的两个算术边界：
    - `hash tag=0xFF`、`e=0xFFFFFE` 时，32 位槽值为 `0xFFFFFFFF`，与 tombstone 编码相同；
    - `e=0xFFFFFF` 时低 24 位回绕为 `0`；tag 为 `0` 时表现为空槽，非零 tag 下 `dict_idx_entry()` 得到 `-1`。
  - 当前幂等扩容从 `2^23` 翻倍到 `2^24` 时会先遇到 `16,777,216 > 16,777,214`，因此在无删除复用的纯增长场景中，实际条目数组高水位约为 **8,388,608**，早于理论上的 16,777,214 个可编码条目。删除后的空闲槽可被复用，`nent` 是历史高水位而不是当前存活长度。
- 复核结论：
  - 第一轮指出的“达到编码上限后静默索引错配/键丢失/越界”在当前活动增长路径上被 fail-closed 阻断，因此正式状态为**已修复**。
  - 第一轮修复建议允许“`OverflowError`、`MemoryError` 或运行时 panic”；当前选择的是 `panic_c("dict too large")`，不会作为可捕获 Python 异常返回。若产品要求超大字典可恢复，后续可改为 `OverflowError`/`MemoryError`，但这属于 API 体验和错误恢复策略，不是当前静默损坏问题。
  - 未找到接近该容量的真实回归测试；纯算术脚本不能替代 GB 级内存的动态复现。

## 第二轮新发现

**未确认新的 P0/P1/P2 正式漏洞。**

本轮对迁移后的字典、JSON、正则、字符串和 GC/RC 相关路径进行了调用链抽查，没有形成可给出明确触发输入和内存破坏/错误结果的新增发现。

## 仍存疑 / 低置信线索（不计入正式发现数）

### 1. 旧 C 字典布局头仍保留无界 `dict_idx_make()`，但当前无 C 调用方

`runtime/rt_dict_layout.h:17-21` 仍只做掩码和移位，没有容量检查；文件注释仍写着“max entry index + 1 < `0xFFFFFF`”。

当前全树检索中，`dict_idx_make()`、`dict_place_slot()` 等符号没有活动 C 调用方；`runtime/selfhost/dict_mod.py` 使用自己的 `_idx_make()`/`_place_slot()`，`bootstrap/runtime_selfhost_modules.py:322` 的自宿主模块清单也只包含 `dict_mod.py`。因此它更像迁移后保留的布局参考/历史接口，当前不构成可达漏洞。

建议后续要么删除该孤儿头，要么在其中加入与 Python 活动实现一致的容量断言/检查，并把注释改成可编码范围和幂等扩容的真实边界。该清理不影响本轮“活动字典路径已修复”的结论。

### 2. 稠密字符串标量字典与通用删除/清空接口的布局差异缺少运行时保护

`runtime/selfhost/dict_mod.py:638-676` 的 `_strmap_promote()` 会把 32 字节条目数组复制为 24 字节稠密行，并把 `d+100` 置为 `1`。而 `_erase()`、`pa_dict_clear()` 等通用路径仍按 32 字节步长访问 `d+8` 指向的条目数组，例如：

- `_erase()`：`runtime/selfhost/dict_mod.py:813-829`
- `pa_dict_clear()`：`runtime/selfhost/dict_mod.py:881-907`

如果一个已提升为稠密布局的字典还能被 `del`、`pop`、`clear` 或迭代，就可能出现错误步长和布局错配。

当前未证明存在 Python 可达触发路径，原因是：

- 提升条件要求 `key_kind=1`、`key_own=1`、`val_own=0`、无 tombstone、无自定义 hash/eq，且是 `PYADAMAS_RC_LEAF` 字典；见 `_strmap_promote()` 的条件判断和 `runtime/selfhost/dict_mod.py:977-983`。
- 这类字典由 `rc_alloc_leaf()` 分配；`bootstrap/runtime_selfhost_core_finish.c:2110-2114`、`2134-2147`、`2346-2353` 表明它不进入普通 GC 堆链，GC 标记线程不会扫描其旧条目数组。
- 后端只在函数内且字典不能逃逸、不能作为参数/地址/非整数值参与操作时，把 `pa_dict_get/set/contains/bump` 改写为 `pa_strmap_*`；`src/backend/sort.py:598-647` 明确拒绝参数、别名、返回、删除、迭代、清空及其他不支持的调用。因此生成代码中的删除/清空与稠密提升通常互斥。
- 旧 C 实现 `5d4bc06f:runtime/rt_dict_str.c` 的 `map_promote()` 也采用“复制后直接 `free(entries)`/`free(order)`”的方式，并注明这些字典不暴露删除、迭代和顺序接口。

这更像未来维护或外部 C API 误用的防御性缺口，而不是当前编译器生成路径中的可触发漏洞。若后续允许该字典逃逸、被动态 `unknown` 操作删除，或加入新的 C 扩展调用，建议在 `_erase()`、`pa_dict_clear()`、迭代和 order 重建入口显式检查 `d+100`，未支持时回退或抛出明确异常，避免按错误步长读写。

### 3. 正则组数组和 JSON 增长仍有理论整数边界

- `runtime/selfhost/re_match_mod.py:52-61` 对 `idx > ngroups` 做了检查，`2*idx` 溢出仍需要极端组数；当前没有可达分配路径。
- `runtime/selfhost/json_mod.py:352-364` 的 `_jw_grow()` 仍按倍增计算容量，未单独检查 `cap*2` 溢出；实际触发需要接近地址空间上限的 JSON 输出，且分配失败会进入 `panic_c("out of memory")`。
- 这些与第一轮“理论溢出、现实资源门槛高”的判断一致，没有新的具体输入或可利用路径，因此不列为 P2 新发现。

### 4. GC、RC、异常和 Win64 ABI 的旧线索没有获得新的触发证据

- `rt_gc.c:569-576` 的写屏障仍只在增量标记状态 `gc_incr_state == 1` 工作；`rt_gc.c:682-714` 的后台/同步标记与 sweep 阶段关系未发现新的直接反例。
- `rt_rc.c:127-158` 的原子 CAS 路径、`rt_rc.c:300-352` 的非原子批量释放和 foreign-owner 路由未发现可实际触发的计数溢出或双重释放；`uint32_t` 溢出仍需约 21 亿个强引用。
- `rt_eh.c:198-239` 仍先清空帧槽再释放、跳过 `PA_FRAME_SCAN_ONLY`；未找到重复 RC 递减的新路径。
- `rt_personality.c` 保留 LSDA 边界和错误码处理；类型匹配仍由生成代码的 except 分发完成，不属于 personality 层的类型错误。
- `runtime/rt_win_abi.c:8-40` 的全局 `pa_win_abi_pair[2]` 和旧 Win64 返回约定没有变化；全树仍未发现当前生成代码调用 `pa_any_*_win` 符号。它仍是外部旧对象兼容/线程安全待验证项，不能作为当前 Python 路径上的已确认漏洞。

## 验证产物

运行命令：

```powershell
python "D:\code\py\PyAdamas\docs\audit\round-2\scripts\14-runtime-core\verify_round1_cffi_dict.py"
```

实际输出要点：

```text
CFFI: embedded-NUL scan and C-style truncation match;
      LoadLibraryW on a nonexistent NUL-truncated path fails with Win32 error 126.
DICT: tag=0xFF,e=0xFFFFFE encodes 0xFFFFFFFF (tombstone collision).
DICT: e=0xFFFFFF wraps low bits to 0; tag=0 gives empty, other tag decodes -1.
DICT: current power-of-two growth rejects ncap=16,777,216;
      practical high-water entry capacity is 8,388,608 before the panic.
```

该脚本只验证字符串和整数编码语义，不代表完成 PyAdamas 编译、ASan、GC 压力或真实超大字典运行。
