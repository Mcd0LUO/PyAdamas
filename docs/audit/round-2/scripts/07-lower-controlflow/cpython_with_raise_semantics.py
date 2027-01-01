#!/usr/bin/env python3
"""CPython reference behavior for round-2 audit item 07.

This script deliberately uses only the host CPython interpreter and the
standard library.  It does not import or execute a PyAdamas build.
"""

from __future__ import annotations

import contextlib
import io
import sys
from typing import Any


def run_case(name: str, source: str) -> dict[str, Any]:
    namespace: dict[str, Any] = {}
    output = io.StringIO()
    error: dict[str, str] | None = None
    try:
        with contextlib.redirect_stdout(output):
            exec(compile(source, f"<{name}>", "exec"), namespace)
    except BaseException as exc:  # noqa: BLE001 - report every reference failure
        error = {
            "type": type(exc).__name__,
            "message": str(exc),
        }
    return {
        "name": name,
        "stdout": output.getvalue().splitlines(),
        "error": error,
    }


COMPLEX_TARGET = '''
class CM:
    def __enter__(self):
        return 1

    def __exit__(self, exc_type, exc, tb):
        print("exit", exc_type.__name__)
        return False

items = [0]
try:
    with CM() as items[5]:
        pass
except IndexError:
    print("caught IndexError")
'''

TUPLE_TARGET = '''
class CM:
    def __enter__(self):
        return (1,)

    def __exit__(self, exc_type, exc, tb):
        print("exit", exc_type.__name__)
        return False

try:
    with CM() as (a, b):
        pass
except ValueError:
    print("caught ValueError")
'''

EXIT_ARGUMENTS = '''
class CM:
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        print("type-is-value-error", exc_type is ValueError)
        print("value-is-exception", isinstance(exc, ValueError))
        print("traceback-is-not-none", tb is not None)
        print("message", str(exc))
        return True

with CM():
    raise ValueError("boom")
print("suppressed")
'''

RICH_CAUSE = '''
class MyError(Exception):
    def __init__(self, code):
        super().__init__("error")
        self.code = code

try:
    raise ValueError("inner")
except ValueError as inner:
    try:
        raise MyError(42) from inner
    except MyError as outer:
        print("cause-type", type(outer.__cause__).__name__)
        print("cause-message", str(outer.__cause__))
        print("suppress-context", outer.__suppress_context__)
'''


def main() -> int:
    cases = [
        ("complex_subscript_target", COMPLEX_TARGET),
        ("tuple_unpack_target", TUPLE_TARGET),
        ("exit_arguments", EXIT_ARGUMENTS),
        ("rich_raise_from", RICH_CAUSE),
    ]
    for result in cases:
        print(f"[{result[0]}]")
        case = run_case(*result)
        for line in case["stdout"]:
            print(line)
        if case["error"] is not None:
            print("UNEXPECTED_ERROR", case["error"])
            return 1

    expected = {
        "complex_subscript_target": [
            "exit IndexError",
            "caught IndexError",
        ],
        "tuple_unpack_target": [
            "exit ValueError",
            "caught ValueError",
        ],
        "exit_arguments": [
            "type-is-value-error True",
            "value-is-exception True",
            "traceback-is-not-none True",
            "message boom",
            "suppressed",
        ],
        "rich_raise_from": [
            "cause-type ValueError",
            "cause-message inner",
            "suppress-context True",
        ],
    }
    for name, lines in expected.items():
        actual = next(item for item in [run_case(name, src) for name, src in cases] if item["name"] == name)
        if actual["stdout"] != lines:
            print(f"ASSERTION_FAILED {name}: {actual['stdout']!r} != {lines!r}", file=sys.stderr)
            return 2
    print("all CPython reference assertions passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
