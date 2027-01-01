"""Read-only round-2 checks for partition 18.

The script imports bootstrap modules without executing gate/build commands.
It only exercises pure selection/classification functions and scans text.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
import sys

ROOT = Path(r"D:\code\py\PyAdamas")
BOOT = ROOT / "bootstrap"
sys.path.insert(0, str(BOOT))

import gate  # noqa: E402
import semantic_diff  # noqa: E402


@dataclass
class Task:
    name: str
    command: list[str]


def check_duplicate_case() -> tuple[list[str], str]:
    command = [
        sys.executable,
        "tools/selfhost_standalone.py",
        "--case",
        "scalar_ops_strings.py",
        "--case",
        "opt_semantics_uninit_local.py",
        "--case",
        "scalar_ops_strings.py",
    ]
    expected = gate.expected_cases(Task("O2", command), "case")
    assert expected == [
        "scalar_ops_strings.py",
        "opt_semantics_uninit_local.py",
    ], expected
    return expected, "PASS: gate expectation is deduplicated in first-occurrence order"


def check_stderr_not_compared() -> tuple[str, str]:
    reference = (0, b"same stdout\n", b"reference diagnostic\n")
    compiled = (0, b"", b"compile diagnostic")
    ran = (0, b"same stdout\n", b"different diagnostic\n")
    status = semantic_diff.classify(reference, compiled, ran)
    assert status == "ok", status
    return status, "PASS: equal rc/stdout is classified ok despite different stderr"


def scan_win64_dependencies() -> dict[str, list[tuple[int, str]]]:
    patterns = {
        "full_archive": re.compile(r"rt_win64_full\.a"),
        "retired_target": re.compile(r"pyadamas_rt_win64\b"),
        "min_runtime": re.compile(r"rt_win_min\.o|pyadamas_rt_win_min"),
    }
    files = [
        ROOT / "CMakeLists.txt",
        BOOT / "build.py",
        BOOT / "parallel.py",
        BOOT / "gate.py",
        BOOT / "verify_win64.py",
        ROOT / ".github/workflows/selfhost.yml",
        ROOT / ".github/workflows/release.yml",
        ROOT / "bootstrap/README.md",
        ROOT / "docs/development/testing.md",
    ]
    result: dict[str, list[tuple[int, str]]] = {}
    for label, pattern in patterns.items():
        hits: list[tuple[int, str]] = []
        for path in files:
            if not path.exists():
                continue
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if pattern.search(line):
                    hits.append((number, line.strip()))
        result[label] = hits
    return result


if __name__ == "__main__":
    expected, duplicate_message = check_duplicate_case()
    status, stderr_message = check_stderr_not_compared()
    print(duplicate_message, expected)
    print(stderr_message, status)
    dependencies = scan_win64_dependencies()
    for label, hits in dependencies.items():
        print(f"\n{label}: {len(hits)}")
        for number, line in hits:
            print(f"  {number}: {line[:180]}")
