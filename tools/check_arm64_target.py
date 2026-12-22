"""Compare Linux AArch64 ELF objects and programs under QEMU with CPython."""
import argparse
from pathlib import Path
import subprocess
import sys
import tempfile

CASES = [
    (
        "def add(a: int, b: int) -> int:\n"
        "    return a + b\n"
        "def fact(n: int) -> int:\n"
        "    if n < 2:\n"
        "        return 1\n"
        "    return n * fact(n-1)\n"
        "def series(n: int) -> int:\n"
        "    s = 0\n"
        "    for i in range(n):\n"
        "        s += i\n"
        "    return s\n"
        "print(add(-1, 7))\n"
        "print(fact(8))\n"
        "print(series(10))\n"
        "print(2 < 3)\n"
        "print(\"hello\")\n"
    ),
    (
        "def wide(a:int,b:int,c:int,d:int,e:int,f:int,g:int,h:int,i:int,j:int) -> int:\n"
        "    return a+b+c+d+e+f+g+h+i+j\n"
        "def many(a:float,b:float,c:float,d:float,e:float,f:float,g:float,h:float,i:float,j:float) -> float:\n"
        "    return a+b+c+d+e+f+g+h+i+j\n"
        "print(wide(1,2,3,4,5,6,7,8,9,10))\n"
        "print(many(1.5,2.0,3.0,4.0,5.0,6.0,7.0,8.0,9.0,10.0))\n"
        "print(\"测试🙂\", True, False, None)\n"
    ),
    (
        "def mix(n: int, f: float, g: float) -> float:\n"
        "    return f * g + float(n)\n"
        "def div(a: int, b: int) -> int:\n"
        "    return a // b + a % b\n"
        "print(mix(2, 1.25, 2.0), div(-7, 3))\n"
        "print(3.5 < 5.0, 8 >> 1, 4 & 2)\n"
    ),
    (
        "def identity(x: str) -> str:\n"
        "    return x\n"
        "print(identity(\"a\\x00b\"))\n"
    ),
    (
        "def floor(a: int, b: int) -> int:\n"
        "    return a // b + a % b\n"
        "print(floor(7,-3), floor(-7,3), floor(7,3), floor(-7,-3))\n"
        "print(~5, -1 >> 3, 7 << 2, 8 ^ 3, -1 | 5)\n"
    ),
    (
        "def test(a: float, b: float) -> bool:\n"
        "    return a < b\n"
        "print(test(-1.0, 1.0), test(4.0, 1.0), -0.0, 1.25, 1.0 / 2.0)\n"
    ),
    (
        "def loop(n: int) -> int:\n"
        "    a = 0\n"
        "    b = 1\n"
        "    while n > 0:\n"
        "        a, b = b, a + b\n"
        "        n -= 1\n"
        "    return a\n"
        "print(loop(20))\n"
    ),
]


def run(*args):
    return subprocess.run(args, check=True, stdout=subprocess.PIPE, timeout=30).stdout


def check_elf(path, kind):
    with path.open("rb") as stream:
        header = stream.read(20)
    if (header[:6] != b"\x7fELF\x02\x01" or int.from_bytes(header[16:18], "little") != kind
            or int.from_bytes(header[18:20], "little") != 183):
        raise ValueError(f"expected AArch64 ELF type {kind}: {path}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compiler", type=Path)
    cc = parser.parse_args().compiler.resolve(strict=True)
    with tempfile.TemporaryDirectory() as root:
        src = Path(root) / "arm sample.py"
        exe = Path(root) / "program"
        obj = Path(root) / "sample.o"
        for index, text in enumerate(CASES):
            src.write_text(text, encoding="utf8")
            expected = run(sys.executable, src)
            for level in ("-O0", "-O2"):
                run(cc, "build", "--target=arm64", level, "-c", "-o", obj, src)
                check_elf(obj, 1)
                run(cc, "build", "--target=aarch64-linux", level, "-o", exe, src)
                check_elf(exe, 2)
                actual = run("qemu-aarch64", exe)
                if actual != expected:
                    raise ValueError(f"case {index} {level}: expected {expected!r}, got {actual!r}")
        if run(cc, "run", "--target=aarch64", src) != expected:
            raise ValueError("CLI run mismatch")
        src.write_text("print([1, 2, 3])\n", encoding="utf8")
        for level in ("-O0", "-O2"):
            bad = Path(root) / ("unsupported" + level)
            result = subprocess.run([cc, "build", "--target=arm64", level, "-o", bad, src],
                                    capture_output=True, timeout=30)
            if result.returncode != 2 or b"arm64:" not in result.stderr or bad.exists():
                raise ValueError(f"unexpected rejection: {result}")
    print(f"ARM64: {len(CASES)} programs x O0/O2, ELF, CLI and rejection checks passed")


if __name__ == "__main__":
    main()

