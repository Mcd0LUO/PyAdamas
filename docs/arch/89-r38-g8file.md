# 89 — R38 G8：canonical 文件 I/O（open/read/readline/write/flush/close）+ sys 剩余 + 堆形参重绑定 / list 切片；stage1 L0 首墙 open → Raise（2026-12-11）

> 基线 `6f96aac7`（R37 已合并），worktree `/src/luo-proj/.wt/p47-g8file`（分支 `p47-g8file`）。
> stage0 = 主仓库 `build/lead/pyadamas`（0.952，唯一构建者；本轮**未构建 C++ 编译器**）。
> 改动面：`selfhost/lower.py`（+363）、`selfhost/asm.py`（+10）、`tests/selfhost/asm_cases/`（+24 例）。
> 未改 `runtime/`、`src/`、`tools/`、native 后端路径；canonical 之外的行为不变。

## 0. 结论（先看这个）

| 口径 | 结果 |
|---|---|
| canonical 全链（`selfhost_asm_diff.sh --canonical`） | **235/235** IR+asm 逐字节、runtime 等价（211 旧例 + 24 新例），合计 232620 行 asm |
| IR 模式（asm.py 对 stage0 `ir -O0` 文本） | **235/235** 逐字节（含 24 个新例的 file/list-slice IR） |
| 自举 e2e / 负例 | 36/36、25/25（native 路径零回归） |
| io e2e（`selfhost_io_e2e.sh`） | e2e 10/10、auto 10/10、**canonical 10/10 接受并逐字节 + 运行等价**（R37 是 1 接受 9 fail-closed）、负例 3/3、stage0 交叉 10/10 |
| stage1-frontend harness | canonical **0/4** 不变，但 **L0 首错 `call to unknown function open`（G8）→ `statement Raise`（G15）**；G 清单 17/20 → **18/20**（G8 已支持） |

**一句话**：G8（文件 I/O）在 canonical 闭合，并且顺着 L0 下一堵墙又补了**堆形参重绑定**与
**list 切片**两项；L0（lexer-only 拼合件）现在只差 G15（raise/try）这一堵已知墙。

## 1. G8：open / file 方法的 IR 形态（逐个实跑 stage0 `ir -O0` 反推）

`open` 的降级（`src/lower/builtin/builtin_misc.cpp`）在 -O0 IR 上是：

```
; 位置实参先按序求值，关键字再按出现顺序求值（全部求值，含被丢弃的 newline 值）
%7  = const.int -1              ; buffering 缺省
%8  = const.int 1               ; closefd 缺省
%9  = const.int -1              ; fd（非 fd 路径恒 -1，在 in.args 里发射）
%10 = const.int 1               ; newline='' 映射 1（在 in.args 里发射）
%11 = call.rt pa_file_open(%path, %9, %mode, %7, %10, %8)  ; file
_   = call.rt pa_rc_temp(%11)   ; def(t_file)+push_temp（**非 fresh**：写槽走 rc_inc）
%12 = const.int 0               ; errors 缺省（仅 encoding/errors 任一给出时）
_   = call.rt pa_file_config(%11, %encoding, %12)
```

- **缺省 const 的发射顺序**（与逐字节契约相关）：`mode`（缺省 `0` 哨兵）→ `buffering`（-1）→
  `closefd`（1）→ `in.args` 里的 `fd`（-1）→ `newline` 映射值。mode 缺省是 `const.int 0`
  （运行期 sentinel），显式给 mode 时是**原 vreg，不做 coerce**。
- `newline=` 只接受字面量：`None→0`、`''→1`、`'\n'→2`、`'\r'→3`、`'\r\n'→4`（stage0 同限制）。
- `pa_file_config` 只在 encoding 或 errors **给了一个**时发；另一个缺省补 `const.int 0`（NULL）。
- `file` 是 RC 堆对象（runtime `PYADAMAS_RC_OBJ_FILE`），槽类型字符串 `file`；
  lower 侧 `is_heap("file")=1`（写槽 rc_inc/dec、出口 release），asm 侧 `ty_is_heap("file")=1`
  （帧记录 owned 推导）；`ty_maybe_pointer("file")=0`（与 stage0 backend 的 maybe_pointer 一致，
  不进 scan mask）。

file 方法（`src/lower/method/method_misc.cpp::lower_method_file`，接收者先求值）：

| 构造 | IR | 返回值/RC |
|---|---|---|
| `f.read([n])` | `call.rt pa_file_read(f, n\|-1) ; str` | 新串 → `pa_rc_temp`（非 fresh） |
| `f.readline([n])` | `call.rt pa_file_readline(f, n\|-1) ; str` | 同上 |
| `f.write(s)` | `call.rt pa_file_write(f, s) ; int` | 值可丢弃（R37 已支持） |
| `f.close()` / `f.flush()` | `call.rt pa_file_close/flush(f)` + `const.none` | void |

`sys` 剩余：`sys.stdin` → `const.int 0 + pa_sys_stream(0)`（与 stdout/stderr 同形，对象是
`PYADAMAS_RC_IMMORTAL`，多一份引用无害）；`sys.exit(str)` → `pa_sys_exit_str(s)`（stderr 打
消息后 exit 1）；`sys.exit(None)` → 仍求值实参，再 `pa_sys_exit(0)`。

## 2. 堆形参重绑定（`s = s[0:n]`，G8 顺带补的必补项）

stage0 对每个堆形参在入口 `inc_params()` 保留一份引用，随后 `finalize_param_borrows`
（`src/lower/impl_slots.cpp`）把**只读**形参的「入口 load+rc_inc」和「出口 load+rc_dec+清零」
整对删掉，只留 load 的 vreg 空洞。因此：

- 只读堆形参：入口/出口各留 **1 个 vreg 空洞**，无指令（R37 已建模）；
- **被函数体写过的堆形参**：入口 `load.slot sN; pa_rc_inc` 保留，出口 `load/dec/store 0` 保留
  （形参槽此后是 owned）；函数体里的 `s = ...` 与普通堆局部槽同形。

实现：`written_names()` 静态扫本子集全部 StoreSlot 来源（Assign/AnnAssign/AugAssign 目标、
for 目标、if/while/for 的分支体与 orelse）→ `param_stored_list()` → `emit_param_prolog()`；
`release_heap_slots()` 对「只读形参」发空洞、对「被写形参」发完整释放。
顺带修了一个**静默错值**：此前 `str` 形参的 `+=`（`s += tail`）走的是 str AugAssign 专用路径，
不受旧 `unsup` 保护，会在没有入口 retain 的情况下 dec 调用方的引用 → 提前释放。

## 3. list 切片（G1 值面的一部分，L0 下一堵墙）

`xs[a:b:c]`（`xs: list[T]`）：`pa_list_slice(xs, start, stop, step)`，缺省端点用 INT64_MIN
哨兵，返回同基因 `list[T]`，`push_temp`（非 fresh）。表达式类型 = 容器基因类型。
`self.items = self.items[0:len(self.items)-1]`（lexer.py:439 形态）：切片走 `pa_list_slice`，
写字段走既有 `store_field`（retain/旧值 dec），与 stage0 指令序一致。

## 4. 顺带修的两个漏洞（if/else 分支绑定）

- `hoist_collect` / `infer_stmt` 的 IF 分支此前只递归 `body:`，漏 `orelse:`：else 里首次绑定的
  局部名会落到「assignment to unknown global」。stage0 typecheck 两个体都 hoist。已补
  （遍历顺序 body→orelse，与 stage0 一致；只影响此前被拒绝的程序，零回归）。

## 5. 负结论 / 未做（fail-closed，均有明确理由）

- **`with open(...) as f` 未建模**：-O0 形态需要 `pa_handler_push`/`setjmp`/`handler_leave`/
  `pa_exc_reraise` 一整套 EH 脚手架与槽位（probe 见 §1 之外的 `with` IR），属于 G15/EH 的
  工作；lexer.py/parser.py 的 read_source 都用**普通 open/read/close**，stage1-frontend 不依赖 with。
- `f.readlines()` / `seek` / `tell` / `truncate` / `writelines` / `readable` 等未做（L0 不用）。
- 传 **fd（int）** 给 `open` 的路径未做（stage0 有 is_fd 分支）；`opener=` 同 stage0 拒绝。
- file 的**真值**（`if f:`）、`for line in f`、file 作返回值/容器元素/函数注解未做。
- `str(int)` 仍 fail-closed（G6-adjacent，不在本轮范围；写用例时用 `chr(48+i)` 绕过）。
- `pa_sys_exit_str` 的**输出顺序与 CPython 不同**：CPython 在打 SystemExit 消息前 flush stdout，
  运行期是先写 stderr 再在 `exit()` 里 flush stdout。用例里显式 `sys.stdout.flush()` 后两者一致；
  修它要动 runtime，按「零 runtime 改动」留作已知差异。
- `sys.stdin` 只有 IR 级验证（用例只取对象不读，避免依赖 stdin 是否可交互）；读 stdin 的 e2e 未加。

## 6. 复现

```bash
bash tools/selfhost_asm_diff.sh /src/luo-proj/pyadamas/build/lead/pyadamas --canonical   # 235/235
bash tools/selfhost_asm_diff.sh /src/luo-proj/pyadamas/build/lead/pyadamas                # IR 模式 235/235
bash tools/selfhost_e2e.sh /src/luo-proj/pyadamas/build/lead/pyadamas                     # 36/36 + 25/25
bash tools/selfhost_io_e2e.sh /src/luo-proj/pyadamas/build/lead/pyadamas                 # e2e/auto/canonical 10/10
bash tools/selfhost_stage1_frontend.sh --corpus-limit 20 \
     --stage0 /src/luo-proj/pyadamas/build/lead/pyadamas   # L0 首错 statement Raise (G15)
```

stage1 L0 首墙推进链（本轮）：`call to unknown function open`(G8) → `heap parameter reassignment`
→ `slice of list[int]` → **`statement Raise`(G15)**。
