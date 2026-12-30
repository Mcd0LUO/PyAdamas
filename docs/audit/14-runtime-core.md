# 14 runtime-core

## 覆盖范围

本次按要求完整阅读了 `runtime/` 下的以下 21 个文件：

- `rt_gc.c`、`rt_rc.c`、`rt_eh.c`、`rt_personality.c`、`rt_cffi.c`、`rt_win_abi.c`、`rt_win32_init.c`、`rt_core_gc_stats.c`
- `rt_gc_internal.h`、`rt_rc_internal.h`、`rt_core_internal.h`、`rt_internal.h`、`rt_os_private.h`、`rt_tempstack_internal.h`、`rt_list_internal.h`、`rt_dict_layout.h`、`rt_dyn_internal.h`、`rt_json_codec.h`、`rt_json_value.h`、`rt_re_match.h`、`rt_str_common.h`

为验证调用链和布局恒等式，还只读抽样了：

- `rt_api_layout.h`、`rt_api_memory.h`、`rt_api_unwind.h`、`rt_api_values.h`、`rt_api_containers.h`、`rt_api_text.h`
- `bootstrap/runtime_selfhost_core_finish.c`、`runtime_selfhost_del_finish.c`、`runtime_selfhost_weakref_finish.c`、`runtime_selfhost_exc_finish.c`
- `runtime/selfhost/list_mod.py`、`dict_mod.py`、`src/lower/exc.py`、`src/lower/cimport.py`
- `runtime/win_shim/utf8.h`

未修改任何源码、测试或构建产物，也未运行会写入 `build/` 的构建命令；结论来自静态阅读和当前磁盘代码。

## 发现

### [P2] CFFI/dylib 路径忽略 `PyAdamasStr.len`，内嵌 NUL 会截断原生路径

- **位置**：
  - `runtime/rt_cffi.c:8-17`（POSIX `dlopen(path->data, ...)`）
  - `runtime/rt_cffi.c:70-87`（Windows `LoadLibraryW`）
  - `runtime/win_shim/utf8.h:9-20`（`pa_win_path()` 内部使用 `strlen(path)` 和 `MultiByteToWideChar(..., -1, ...)`）
  - 字符串长度字段：`runtime/rt_api_layout.h:13-18`（`PyAdamasStr.len` 位于 `+8`，`data` 位于 `+24`）
- **类别**：CFFI 边界 / 路径处理 / 静默错误
- **证据**：

  ```c
  int64_t pa_dylib_load(PyAdamasStr* path) {
      void* h = dlopen(path->data, RTLD_NOW | RTLD_LOCAL);
  ```

  Windows 侧同样没有把 `path->len` 传给宽字符转换：

  ```c
  wchar_t* wpath = pa_win_path(path->data);
  HMODULE h = LoadLibraryW(wpath);
  ```

  而 `pa_win_path()` 的容量和转换长度都由 NUL 终止符决定：

  ```c
  size_t cap = strlen(path) + 1;
  ...
  MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, path, -1, w, (int)cap);
  ```

  `PyAdamasStr` 明确保存字节/码点长度，Python 层的 `str` 也允许包含 `\0`；`str_new()` 一类构造路径会复制完整长度并额外补 NUL。当前 CFFI 边界没有使用该长度，也没有在进入原生加载器前拒绝内嵌 NUL。

- **触发场景**：

  ```python
  dylib.load("C:\\tmp\\trusted.dll\x00extra.dll")
  ```

  POSIX 下等价地向 `dlopen()` 传入 `"C:/tmp/trusted.dll"`。如果截断后的前缀本身是一个有效共享库，加载器会成功加载它；否则异常信息中的路径也只显示 NUL 之前的前缀。

  该问题还可能造成路径校验与实际加载对象不一致：若上层基于完整 Python 字符串做路径策略检查，而原生加载器只看到第一个 NUL 前的前缀，校验对象和 `dlopen`/`LoadLibraryW` 的实际路径不同。

- **影响**：
  - 静默加载错误的原生库，或把本应因非法路径而失败的输入变成“成功但加载了另一个文件”；
  - 错误消息和诊断信息丢失 NUL 后的路径；
  - 在存在路径前缀文件且另有安全校验时，可能形成路径混淆。

  由于能够调用 `dylib.load` 的 Python 代码本身已经具备原生代码加载能力，它通常不是独立的权限提升漏洞，因此定为 **P2**；但作为 CFFI/系统调用边界，应按输入校验缺陷修复。

- **修复建议**：
  - 为 `pa_win_path()` 增加长度参数，使用 `MultiByteToWideChar(..., path_len, ...)`，并显式检查 `path_len` 中是否包含 NUL；
  - POSIX 侧在 `dlopen()` 前用 `memchr(path->data, '\0', path->len)` 检查内嵌 NUL，命中时抛出与 Python 文件 API 一致的 `ValueError`；
  - 错误格式化使用 `%.*s` 或先构造长度受限的错误字符串，避免依赖 NUL 终止符。

- **置信度**：高。长度字段、NUL 终止约定、`strlen`/`-1` 转换和 Python 字符串可含 NUL 均有直接代码依据。唯一未验证的是具体产品是否把该 API 暴露给不可信输入；当前 `dylib.load` 测试和 `src/lower/cimport.py` 表明它是实际运行时入口。

### [P2] 字典 24 位索引编码没有容量上限检查，约 1678 万条目后可能出现空槽/墓碑/条目号冲突

- **位置**：
  - `runtime/rt_dict_layout.h:8-21`：

    ```c
    /* bits  0..23: entry index + 1 (0 = empty)
       bits 24..31: hash tag (hash >> 56)
       0xFFFFFFFF : tombstone (cannot collide since max entry index + 1 < 0xFFFFFF) */
    #define DICT_IDX_MASK 0xFFFFFFu
    #define DICT_IDX_TOMB ((int32_t)-1)

    static inline int32_t dict_idx_make(int64_t hash, int64_t e) {
        return (int32_t)(((uint32_t)dict_idx_hash_tag(hash) << 24) |
                         (uint32_t)(e + 1));
    }

    static inline int64_t dict_idx_entry(int32_t slot) {
        return (int64_t)((uint32_t)slot & DICT_IDX_MASK) - 1;
    }
    ```

  - 线性探测和墓碑判定：`runtime/rt_dict_layout.h:27-38`
  - 实际扩容与插入调用：`runtime/selfhost/dict_mod.py:755-761`、`runtime/selfhost/dict_mod.py:1027-1033`、索引写入 `runtime/selfhost/dict_mod.py:703`
  - 字典字段宽度：`runtime/rt_api_layout.h:96-105`（`len`、`cap`、`icap`、`nent`、`itomb` 均为 32 位字段）
- **类别**：内存布局/整数编码边界、字典静默错误；极端情况下也可能导致错误条目访问。
- **证据**：

  索引把“条目号 + 1”限制在低 24 位，同时高 8 位保存 hash tag。当前 `dict_idx_make()` 只做截断转换，没有检查 `e + 1` 是否仍能放入低 24 位，也没有在扩容路径中拒绝超过该编码容量的字典。

  注释声称 `max entry index + 1 < 0xFFFFFF`，即预期最多约 `0xFFFFFE` 个条目；但代码没有实现该不变量。达到边界后：

  1. 当 `e + 1 == 0xFFFFFF` 且 hash 高字节为 `0xFF` 时，编码结果为 `0xFFFFFFFF`，与 `DICT_IDX_TOMB` 完全相同；
  2. 当 `e + 1 == 0x1000000` 时，低 24 位为 `0`；若高字节为 `0`，该槽会被解释为空槽，若高字节非零，`dict_idx_entry()` 仍会掩码成 `-1`，使索引指向无效条目；
  3. 后续插入、查找、删除、扩容重哈希都可能基于错误的空/墓碑/条目号状态运行，表现为键丢失、重复插入、查找错误或探测循环异常。

  `dict_place_slot()` 本身只在“调用方保证至少有一个空槽”的前提下终止，因此它不能补救索引值溢出。

- **触发场景**：

  构造一个持续增长到约 1678 万条目的字典，例如：

  ```python
  d = {}
  for i in range(17_000_000):
      d[i] = i
  ```

  对字符串键或哈希高字节可能为 `0xFF` 的键，可能在更早的 `0xFFFFFF` 低 24 位边界遇到墓碑编码冲突。该输入还需要约 GB 级字典数组、索引和键值存储，普通测试和常规内存配置难以到达，因此当前按边界缺陷定为 **P2**；若部署环境允许超大字典且内存充足，其后果是明确的字典语义错误/潜在错误内存访问，可升级为 P1。

- **影响**：
  - 字典键值静默丢失、重复、查找结果错误；
  - 错误的条目索引可能导致越界或逻辑上的陈旧索引访问；
  - 因扩容和插入路径没有显式上限，问题可能只在特定键哈希、删除历史和容量组合下出现，难以稳定复现。

- **修复建议**：
  - 在字典扩容或插入前显式检查条目数/条目号是否仍满足 `e + 1 < DICT_IDX_MASK`，越界时抛出 `OverflowError`、`MemoryError` 或运行时 panic，并保持对象状态一致；
  - 或把条目号与 hash tag 分离、扩大条目号位数（例如使用 32 位条目索引和独立 tag 数组），同时同步修改 codegen、`dict_mod.py` 和 `PyAdamasDict` 布局断言；
  - 增加接近 24 位编码边界的小型伪造索引单测（无需真实分配 1600 万对象），覆盖 `tag=0xFF`、低 24 位为 `0`/`0xFFFFFF`、墓碑复用和删除后扩容。

- **置信度**：中。编码算术、注释和缺少上限是确定的；实际触发依赖超大字典、可用内存、哈希高字节分布以及具体扩容/删除复用路径。未运行真实超大输入，也未完成所有字典重哈希分支的动态验证。

## 备注 / 待验证线索

### Win64 旧版 16 字节结构体返回桥接函数存在调用约定/并发疑点，但当前树未找到可达调用方

`runtime/rt_win_abi.c:8-40` 定义了非 TLS 的全局 `pa_win_abi_pair[2]`，并提供 `pa_any_arith_t_win()`、`pa_any_neg_t_win()` 等函数。注释说明这些函数用于兼容旧目标文件；新代码改为由调用方提供栈槽。

静态看，Win64 ABI 下返回 16 字节结构体时，隐藏返回指针通常占用第一个整数参数寄存器；而当前 C 原型把第一个参数声明为 `int64_t op`，若旧目标文件确实按“第一个参数是操作码、返回值放全局变量”的旧约定调用，参数传递和返回位置可能不匹配。全局 pair 也不能安全支持多线程并发调用。

但在当前 `src/`、`runtime/selfhost/` 和测试中未检索到这些 `_win` 符号的生成调用点，因此无法从现有 Python 路径给出可触发路径，未将其列为正式发现。若仍需兼容外部预编译 C 扩展或旧字节码，建议由维护者用真实 Win64 调用样例验证参数映射、线程安全性和符号导出策略；若已无兼容对象，可删除这些死代码。

### 已重点核查但未形成可触发发现的路径

- **RC 原子性**：`pa_rc_dec_slow()` 在原子模式下使用 CAS；跨 M 的最后一次释放先恢复 `rc=1` 再路由到 owner 队列，避免非 owner 线程修改其堆链。批量快速路径仅在统计、GC 阶段、诊断和原子模式均关闭时使用。`uint32_t` 计数溢出需要约 21 亿个并发强引用，现实中受对象和引用存储限制，未作为可触发漏洞报告。
- **GC 写屏障和增量标记**：`gc_write_barrier()` 只在 `gc_incr_state == 1` 时缓冲；标记结束后的分块清扫依赖 RC 删除屏障、`gc_phase_dec()` 的延迟计数以及 GC 停止/quiescent 权限。未证明存在未停止的异 M 变更线程。
- **弱引用与终结器顺序**：普通 RC 零计数路径先在 `__del__` 复活确认后调用 `pa_weak_hook()`；GC sweep 也在释放容器子引用前通知弱引用。`DEL_CALLED` 防止同一实例重复执行 `__del__`，trash can 在递归深度达到 128 时延迟释放。
- **异常展开**：`pa_eh_release_frame_slots()` 先把槽位置零再释放，`SCAN_ONLY` 的借用槽跳过；`pa_eh_land()` 把异常/实例所有权移交给当前异常状态后才删除 unwind wrapper。`pa_personality()` 虽未在 personality 内比较 TType，但当前生成器的 landing pad 后有 `gen_except_dispatch()` 做运行时类型分发，现有异常层级测试也覆盖了父子类匹配，因此未判定为类型误捕获。
- **临时栈和字符串布局**：`rt_tempstack_internal.h` 仅声明统计 TLS 变量；`PyAdamasStr`、`PyAdamasRc`、`PyAdamasDict`、`PyAdamasFrame` 的关键偏移均有静态断言或代码生成注释对应。`rt_str_common.h` 的换行扫描、`sm_join_fill()` 和 `sm_affix_any()` 在输入长度与字符串构造一致时未见越界；超大长度/分配溢出仍依赖不可达的实际内存分配。
- **Windows 初始化**：`rt_win32_init.c` 的 stdout/stderr 二进制模式和无缓冲设置属于进程启动期控制台处理；`_setmode()` 失败时未处理，但不会直接造成内存破坏或错误 Python 语义。
