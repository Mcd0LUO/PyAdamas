# B1：`s = s + t` 的唯一所有者原地追加（0.845 设计/试探）

> 目标：字符串累加是最常见的 RC churn 之一（`stdlib` 的 gzip/configparser/traceback/argparse，
> `bench/daily/b4_wordfreq` 的 `w = w + ","`）。当槽里只有一份引用时，原地追加省掉
> 一次分配 + 一次 dec + 一次 RC 记账。

## 1. 降级后的真实 IR 形状（实测，不是猜测）

`def work(s: str, t: str, n: int) -> str: for i in range(n): s = s + t; return s` 在**降级完成时**：

```text
%11 = load.slot s0          ; s
%12 = load.slot s1          ; t
%13 = bin.add %11, %12      ; str
_   = call.rt pa_rc_temp(%13)
_   = call.rt pa_rc_temp_take(%13)
%14 = load.slot s0          ; 旧值
      store.slot s0, %13
_   = call.rt pa_rc_dec(%14)
```

注意 `rc_temp` + `rc_temp_take` 这对（push 后立刻 take，净零）——它会在 opt 里被消掉，
所以**只按 opt 后的 IR 写匹配会漏**（0.845 第一版就这么漏的）。

## 2. 运行时契约 `pa_str_iadd_slot(PyAdamasStr** slot, PyAdamasStr* b)`

- 快路径：`a = *slot` 满足 [inline 字符区（非 SSO）、`h->rc == 1`、`h->size` 给出的容量够] →
  `memcpy` 追加、更新 `len/pub/hash/chash`、`*slot = a`；**不碰引用计数**（仍是一份引用）；
- 慢路径：分配带 `2x + 16` 余量的新串（`str_alloc_raw_cap`），拷贝 a、b，
  `pa_rc_dec(a)`，`*slot = s`；
- 所有权：**消费 slot 里旧值的引用**，写回的新引用归 slot；`b` 保持借用。

## 3. 0.846 实现记录

门控：`-O3` 默认开；`-O0/-O1/-O2` 默认关（可用 `PYADAMAS_STR_IADD=1` 单独开、`=0` 关），
关掉时 IR/asm 逐字节不变（同 BORROW_OPT 的纪律）。

**匹配窗口（降级期 8 条）**：

```text
%a = load.slot s                 ; s 是本地 str 槽，slot_owned=true
%b = const.str #k | load.slot t  ; 右操作数：字面量（借用）或另一个 str 槽（t != s）
%v = bin.add %a, %b ; str
_  = call.rt pa_rc_temp(%v)
_  = call.rt pa_rc_temp_take(%v)
%old = load.slot s
      store.slot s, %v
_  = call.rt pa_rc_dec(%old)
```

改写为 `%sa = slot.addr s; call.rt pa_str_iadd_slot(%sa, %b)`；删掉 bin/temp/take/旧值/dec，
**保留 `%b` 的定义指令**（0.845 第一版把它一起删了，导致实参是未定义的 -1 → SIGSEGV）。

**运行时** `pa_str_iadd_slot(PyAdamasStr** slot, PyAdamasStr* b)`：

- 快路径（inline 字符区、`h->rc == 1`、头 `size` 剩余容量够）：memcpy 追加、更新 len/pub/hash/chash；
- 慢路径：`str_alloc_raw_cap(nlen, 2*nlen+16)` 分配增长余量、拷贝、`pa_rc_dec(旧)`、写回 slot；
- **pub 必须始终是精确码点数**：`Len` 直接读偏移 0，不能写 -1 哨兵（0.846 实测栽在这里：
  `176_codepoint.py` 输出 `-1` 而不是 `2`；非 ASCII 拼接时整段 `str_count_cp` 重扫）；
- `str_alloc_raw` 原实现保持原样（不套 wrapper），保证 flag-off 的既有分配路径指令不变。

## 4. 实测（2026-11-29，绑核，instr = instructions:u）

| 用例 | 默认 | STR_IADD=1 | 变化 |
|---|---|---|---|
| 合成：`s = s + "ab"` 4 万次 | 28 312 004 | **3 938 083** | **−86.1%**（墙钟 15→7ms） |
| bench/daily b1_log_parse | 101 231 415 | 100 152 287 | −1.07% |
| bench/daily c1_ledger | 26 280 839 | 26 151 473 | −0.49% |
| bench/daily c3_grades | 9 454 182 | 9 426 086 | −0.30% |
| bench/daily b2_normalize | 66 920 803 | 66 780 699 | −0.21% |
| bench/daily a5_todo_cli | 391 008 | 393 309 | +0.59%（回退） |
| 44 案合计（realistic+compare+daily） | 11 853 761 237 | 11 852 520 701 | **−0.01%（噪声）** |

结论：**合成/字符串累积热点上收益巨大（−86%），但现有语料净值≈0**，因此保持 opt-in 默认关；
与 BORROW_OPT 同类：命中即纯赢、不命中零影响。

## 5. 验证

- 新用例 `tests/run/str_iadd_accum.py`：ASCII / 非 ASCII / 跨 SSO 边界 / 空串 / 多槽 / 结果再消费
  （len、索引、比较、字典键），default 与 env-on 逐字节同，且与 CPython 同；
- 套件 env-on：618 ran ok；difftest env-on 与全量 ASan env-on：见 CHANGELOG 记录；
- 默认路径：flag-off 生成 asm 不变（str_build 指令数与 0.845 基线差 35/1.05e9）。
