# subprocess.run input= and text=True newline normalization, check/timeout/stdin conflict regression.
import os
import sys
import time
import subprocess


def self_cmd(extra: list[str]) -> list[str]:
    p: str = os.path.abspath(sys.argv[0])
    base: list[str] = []
    if p.endswith(".py"):
        exe: str = sys.executable
        base.append(exe)
        base.append(p)
    else:
        base.append(p)
    base.extend(extra)
    return base


def as_text(s: object) -> str:
    # Without text=True CPython's stdout/stderr are bytes; PyAdamas carries them as str.
    if isinstance(s, str):
        t: str = s
        return t
    b: bytes = s
    return b.decode("utf-8")


def read_stdin_all() -> bytes:
    parts: list[bytes] = []
    while True:
        b: bytes = os.read(0, 4096)
        if not b:
            break
        parts.append(b)
        if len(b) < 4096:
            break
    return b"".join(parts)


def main():
    r1 = subprocess.run(
        self_cmd(["--child-echo"]),
        input="hello 中文\nsecond line\n",
        capture_output=True, text=True,
    )
    print("run_input_str:", r1.returncode, repr(r1.stdout), repr(r1.stderr))

    r2 = subprocess.run(
        self_cmd(["--child-echo"]),
        input=b"bytes-input-123\n",
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    print("run_input_bytes:", r2.returncode, repr(as_text(r2.stdout)), repr(as_text(r2.stderr)))

    # Empty-string input must still create a stdin pipe and close the write end: the child sees EOF instead of waiting on the parent's stdin.
    r3 = subprocess.run(
        self_cmd(["--child-echo"]),
        input="", text=True, capture_output=True,
    )
    print("run_input_empty_str:", r3.returncode, repr(r3.stdout), repr(r3.stderr))

    # input=None is equivalent to not passing input (does not force the stdin mode; the child exits normally without reading stdin).
    r4 = subprocess.run(
        self_cmd(["--child-no-stdin"]),
        input=None, capture_output=True, text=True,
    )
    print("run_input_none:", r4.returncode, repr(r4.stdout))

    # Medium-large input (beyond the 4KB default pipe buffer on some platforms) is read concurrently by the child, verifying write-loop completeness.
    payload: str = "ab" * 32768
    r5 = subprocess.run(
        self_cmd(["--child-echo"]),
        input=payload, text=True, capture_output=True,
    )
    print("run_input_large:", r5.returncode, len(r5.stdout), r5.stdout == "OUT:" + payload)

    # text=True applies universal-newline folding to captured \r\n; text=False (default) keeps raw byte content.
    t1 = subprocess.run(self_cmd(["--child-crlf"]), capture_output=True, text=True)
    print("text_true_crlf:", repr(t1.stdout), repr(t1.stderr))
    t0 = subprocess.run(self_cmd(["--child-crlf"]), capture_output=True)
    print("text_false_crlf:", repr(as_text(t0.stdout)), repr(as_text(t0.stderr)))

    # Explicit non-None stdin together with input: ValueError (same as CPython).
    try:
        subprocess.run(self_cmd(["--child-echo"]), stdin=subprocess.PIPE, input="x", capture_output=True)
        print("conflict_pipe_missed")
    except ValueError:
        print("conflict_stdin_pipe_value_error")
    try:
        subprocess.run(self_cmd(["--child-echo"]), stdin=subprocess.DEVNULL, input=b"x", capture_output=True)
        print("conflict_devnull_missed")
    except ValueError:
        print("conflict_stdin_devnull_value_error")

    # input combined with check=True / timeout: non-zero exit raises CalledProcessError, timeout raises TimeoutExpired.
    try:
        subprocess.run(
            self_cmd(["--child-fail4"]),
            input="in-for-fail", check=True, capture_output=True, text=True,
        )
        print("input_check_missed")
    except subprocess.CalledProcessError:
        print("input_check_cpe_caught")

    try:
        subprocess.run(
            self_cmd(["--child-sleep", "3.0"]),
            input="x", timeout=0.25, capture_output=True, text=True,
        )
        print("input_timeout_missed")
    except subprocess.TimeoutExpired:
        print("input_timeout_expired_caught")


if __name__ == "__main__":
    if len(sys.argv) > 1:
        role: str = sys.argv[1]
        if role == "--child-echo":
            d: bytes = read_stdin_all()
            os.write(1, b"".join([b"OUT:", d]))
            os.write(2, b"CHILD_ERR")
            sys.exit(0)
        elif role == "--child-no-stdin":
            os.write(1, b"NO_STDIN_NEEDED")
            sys.exit(0)
        elif role == "--child-crlf":
            os.write(1, b"A\r\nB\nC\r\n")
            os.write(2, b"E1\r\nE2\n")
            sys.exit(0)
        elif role == "--child-fail4":
            read_stdin_all()
            sys.exit(4)
        elif role == "--child-sleep":
            time.sleep(float(sys.argv[2]))
            sys.exit(0)
    main()


# --- expect ---
# run_input_str: 0 'OUT:hello 中文\nsecond line\n' 'CHILD_ERR'
# run_input_bytes: 0 'OUT:bytes-input-123\n' 'CHILD_ERR'
# run_input_empty_str: 0 'OUT:' 'CHILD_ERR'
# run_input_none: 0 'NO_STDIN_NEEDED'
# run_input_large: 0 65540 True
# text_true_crlf: 'A\nB\nC\n' 'E1\nE2\n'
# text_false_crlf: 'A\r\nB\nC\r\n' 'E1\r\nE2\n'
# conflict_stdin_pipe_value_error
# conflict_stdin_devnull_value_error
# input_check_cpe_caught
# input_timeout_expired_caught
