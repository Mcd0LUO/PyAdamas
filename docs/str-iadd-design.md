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

## 3. 为什么这轮没合入

- 已写通运行时函数 + RtFn + 一遍 IR 改写骨架，并用合成用例验证了**窗口识别**（8 条 IR），
  但重写没有生效（后来又发现 `finalize_borrow_slots` 有 `borrow_opt` 早退、要挪到门外）；
- 这类改动直接改所有权记账，按仓库纪律必须先有「完整窗口 + ASan leak/UAF + 语料对拍」再合；
- 为避免把半成品留在树里，0.845 **已回退全部代码改动**，只保留设计与实测 IR 形状（上面），
  下一轮按本文直接实现。

## 4. 下一轮实现清单

1. 运行时：`str_alloc_raw_cap` + `pa_str_iadd_slot`（含 SSO/inline/容量/hash/pub 规则）；
2. IR 窗口（降级期，8 条）：`LoadSlot s / LoadSlot t / Bin(Add,str) / RcTemp(v) / RcTempTake(v) /
   LoadSlot s / StoreSlot s,v / RcDec(old)`，所有中间值单次使用；
3. 改写：`SlotAddr s; CallRt StrAddSlot(%sa, %t)`，删掉其余 6 条；
4. 门控：`PYADAMAS_STR_IADD=1`（默认关，flag-off asm 逐字节不变）；
5. 验证：合成用例（string 累加 1e6 次）量指令/墙钟、`bench/daily/b4_wordfreq`、
   `stdlib` 相关用例、套件 618、difftest 561、全量 ASan（所有权改动必须）；
6. 若真实语料净值 ≤0：按 0.844 的纪律回退并记录，不留死代码。
