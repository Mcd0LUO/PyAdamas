# len() in the unknown domain: needs a runtime type probe, never a hard dereference assuming list layout.
#
# Defect: IrOp::Len codegen unconditionally did two instructions
#   movq a, %rax ; movq (%rax), %rax
# i.e. read the len field at +0 assuming PyAdamasList layout, with no type check. So polymorphic functions ...
#   def h(x): return len(x)
#   h([1,2])   # OK
#   h(7)       # dereferences integer 7 as a pointer -> SIGSEGV (uncatchable, no traceback)
# Reproduced across every self-contained build; a long-standing defect.
#
# Fix: when the static type is unknown use the runtime pa_any_len (dispatch by RC header kind
# list/dict/str/range, otherwise raise TypeError) -- the same approach as x[0] (pa_any_index),
# x + 1 (arithmetic probe).
#
# Note: a monomorphic call `sizeof(7)` is rejected **at compile time** (static type int) and never
# reaches the runtime probe; only polymorphic calls (the same function called once with list and once with int)
# degrade the parameter to unknown. So each type must first go through a list call to fix the type.
#
# Comparison: python3 tests/run/unknown_len_probe.py matches byte-for-byte.


def sizeof(x) -> int:
    return len(x)


def main() -> None:
    # Polymorphic call: list first (fixes the type), then int/None reach the unknown probe.
    print('list', sizeof([1, 2, 3]))
    print('empty', sizeof([]))
    print('dict', sizeof({'a': 1}))
    print('str', sizeof('hello'))

    # int must raise TypeError (segfaulted before the fix).
    # Take the return value then print: print evaluates arguments in a different order than CPython (a documented,
    # accepted difference, see docs/reference/compatibility.md); do not put a throwing call directly in print.
    try:
        n = sizeof(7)
        print('int', n)
    except TypeError as e:
        print('int-raises', 'has no len()' in str(e))

    try:
        n2 = sizeof(None)
        print('none', n2)
    except TypeError as e:
        print('none-raises', 'has no len()' in str(e))


main()

# --- expect ---
# list 3
# empty 0
# dict 1
# str 5
# int-raises True
# none-raises True
