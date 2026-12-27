# float_slot_zero_entry.py -- entry zero-initialization of float slots inside functions
#
# Historical bug: `def f(): for y in [1.5, 2.5]: pass` needs a const.int 0 written into the float slot at entry;
# it was fused into `movq $0, %xmm8` -- x86 has no 'immediate -> xmm' encoding, so as reported operand type mismatch
# and the whole program failed to compile.
# After the fix the fusion predicate rejects 'value and slot register classes differ' and uses StoreSlot's
# store_slot_checked (the immediate goes through %rax first); gen_const_int got the same fallback.

def f() -> None:
    for y in [1.5, 2.5]:
        pass
    print(y)

f()

def h() -> float:
    total = 0.0
    for v in [0.5, 1.5]:
        total += v
    return total

print(h())

# --- expect ---
# 2.5
# 2.0
