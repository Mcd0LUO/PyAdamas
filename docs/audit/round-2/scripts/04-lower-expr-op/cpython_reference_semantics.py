"""CPython 3 reference semantics for partition 04 round-2 review.

This script deliberately imports only the standard library and never invokes
PyAdamas or its generated binaries.  It records expected host semantics for the
four first-round items and for the changed int.to_bytes() call path.
"""

from dataclasses import dataclass, field
from inspect import signature


def show(name, value):
    print(f"{name}: {value!r}")


def exception_name(call):
    try:
        call()
    except BaseException as exc:  # noqa: BLE001 - report the exact host exception
        return type(exc).__name__
    return "NO_EXCEPTION"


def main():
    print("== bool/float usual arithmetic ==")
    show("True + 1.0", True + 1.0)
    show("False * 2.5", False * 2.5)
    show("True // 2.0", True // 2.0)
    show("True % 2.0", True % 2.0)
    show("True / 2.0", True / 2.0)

    print("== float division by zero ==")
    show("1.0 / 0.0", exception_name(lambda: 1.0 / 0.0))
    show("0.0 / 0.0", exception_name(lambda: 0.0 / 0.0))
    show("float('nan') / 0.0", exception_name(lambda: float("nan") / 0.0))
    show("1 / 0", exception_name(lambda: 1 / 0))
    show("INT64_MIN / -1",
         exception_name(lambda: -9223372036854775808 / -1))

    print("== bytes f-string explicit conversions ==")
    raw = b"abc"
    show("f'{raw!s}'", f"{raw!s}")
    show("f'{raw!r}'", f"{raw!r}")
    show("f'{raw!a}'", f"{raw!a}")

    print("== dataclass field options ==")

    @dataclass
    class CompareOff:
        x: int
        y: int = field(compare=False)

    @dataclass
    class ReprOff:
        x: int
        y: int = field(repr=False)

    left = CompareOff(1, 1)
    right = CompareOff(1, 2)
    show("compare=False equality", left == right)
    show("compare=False repr", repr(left))

    repr_left = ReprOff(1, 1)
    show("repr=False repr", repr(repr_left))
    show("repr=False equality", repr_left == ReprOff(1, 2))

    print("== int.to_bytes evaluation and defaults ==")
    show("default length", (7).to_bytes())
    show("length=0 on overflowing value",
         exception_name(lambda: (7).to_bytes(0)))
    show("signature", str(signature(int.to_bytes)))

    events = []

    def length_value():
        events.append("length")
        return 2

    def signed_value():
        events.append("signed")
        return True

    (7).to_bytes(signed=signed_value(), length=length_value())
    show("signed-before-length source order", events)

    events.clear()
    (7).to_bytes(length=length_value(), signed=signed_value())
    show("length-before-signed source order", events)

    # The lower helper treats a Name whose text is "big"/"little" as the
    # byte-order enum even when its runtime value is a different string.
    big = "little"
    little = "big"
    show("Name big with value 'little'", (256).to_bytes(2, big))
    show("literal little", (256).to_bytes(2, "little"))
    show("Name little with value 'big'",
         int.from_bytes(b"\x00\x01", little))
    show("literal big from bytes",
         int.from_bytes(b"\x00\x01", "big"))

    print("== class identity and same qualified name ==")

    class First:
        pass

    first_class = First

    class First:  # noqa: F811 - intentional same qualified name
        pass

    show("redefined class identity", first_class is First)
    show("same qualified name", first_class.__qualname__ == First.__qualname__)

    print("done")


if __name__ == "__main__":
    main()
