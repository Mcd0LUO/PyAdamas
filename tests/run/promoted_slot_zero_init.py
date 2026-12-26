# Writing a "deferred constant" to a variable slot promoted to xmm must not emit movq $0, %xmmN
# (invalid encoding, as reports operand type mismatch).
# Trigger shape: accumulator initialized inside loop **body**, so store is bit pattern of constant 0.


def outer() -> None:
    def f(j: int) -> float:
        return 1.0 / (j + 1)

    for j in range(3):
        total = 0.0
        total += f(j)
    print(format(total, ".12f"))

    # integer 0 written to xmm-promoted slot is also bit pattern (0.0)
    for j in range(2):
        acc = 0.0
        acc = acc + 1.5
    print(acc)


outer()
# --- expect ---
# 0.333333333333
# 1.5
