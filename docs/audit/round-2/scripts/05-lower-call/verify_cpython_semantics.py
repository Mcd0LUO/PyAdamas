"""CPython reference semantics for the round-2 lower-call audit.

This script only uses the host interpreter and the standard library.  It does
not import or execute PyAdamas.  Its purpose is to record the expected
behavior of valid calls whose specialized lower paths were changed or are
suspected to remain incomplete.
"""

from __future__ import annotations

import ast
import inspect
import io
from contextlib import redirect_stdout


def record(title: str, value: object) -> None:
    print(f"{title}: {value!r}")


# 1. The specialized methods expose their optional parameters as
# positional-only; CPython rejects the keyword forms used in round 1.
record("dict.get signature", inspect.signature(dict.get))
for seeker in (io.BytesIO, io.FileIO, io.TextIOWrapper):
    record(f"{seeker.__name__}.seek signature", inspect.signature(seeker.seek))


def keyword_error(call: object, label: str) -> None:
    try:
        call()  # type: ignore[operator]
    except TypeError as exc:
        record(label, f"TypeError: {exc}")
    else:
        record(label, "accepted unexpectedly")


d = {"a": 1}
keyword_error(lambda: d.get("missing", default=42), "dict.get default= keyword")

buf = io.BytesIO(b"abcabc")
keyword_error(lambda: buf.seek(0, whence=2), "file seek whence= keyword")
keyword_error(lambda: b"abcabc".find(b"a", start=1), "bytes.find start= keyword")
keyword_error(lambda: b"abcabc".count(b"a", start=1, end=4), "bytes.count start=/end= keywords")
keyword_error(lambda: b"aaa".replace(b"a", b"b", count=1), "bytes.replace count= keyword")
keyword_error(lambda: d.get(**{"key": "missing", "default": 42}), "dict.get **mapping")
keyword_error(lambda: buf.seek(**{"pos": 0, "whence": 2}), "file.seek **mapping")

# Positional forms remain valid and produce the expected values.
record("dict.get positional default", d.get("missing", 42))
buf.seek(0, 2)
record("BytesIO seek positional whence", buf.tell())
record("bytes.find positional bounds", b"abcabc".find(b"a", 1))
record("bytes.count positional bounds", b"abcabc".count(b"a", 1, 4))
record("bytes.replace positional count", b"aaa".replace(b"a", b"b", 1))

# 2. Star expansion followed by explicit positional arguments.  The short
# sequence case is especially important: later arguments can fill fixed slots.
def two(a: int, b: int, *rest: object) -> tuple[object, ...]:
    return a, b, rest


def optional(a: int, b: int = 2, *rest: object) -> tuple[object, ...]:
    return a, b, rest


record("long star plus later args", two(*[1, 2, 3], 4))
record("short star exactly filled by later arg", two(*[1], 2))
record("optional star and later arg", optional(*[1], 3))
record("optional star with default and later arg", optional(*[1]))

# The parser accepts star followed by a positional argument; this also guards
# the syntax assumption used in the static call-chain review.
source = "two(*xs, 4)\n"
tree = ast.parse(source)
call = tree.body[0].value
assert isinstance(call, ast.Call)
assert any(isinstance(arg, ast.Starred) for arg in call.args)
assert len(call.args) == 2
print("ast.starred_then_positional: valid")
