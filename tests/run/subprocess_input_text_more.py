# subprocess.run input= 与 text=True 换行归一、check/timeout/stdin 冲突回归。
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
    # CPython 未开 text=True 时 stdout/stderr 是 bytes；PyAdamas 用 str 承载。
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

    # 空串 input 也要建 stdin 管道并关写端：子进程读到 EOF 而不是等父进程 stdin。
    r3 = subprocess.run(
        self_cmd(["--child-echo"]),
        input="", text=True, capture_output=True,
    )
    print("run_input_empty_str:", r3.returncode, repr(r3.stdout), repr(r3.stderr))

    # input=None 等价于不传 input（不强制改 stdin 模式，子进程不读 stdin 正常退出）。
    r4 = subprocess.run(
        self_cmd(["--child-no-stdin"]),
        input=None, capture_output=True, text=True,
    )
    print("run_input_none:", r4.returncode, repr(r4.stdout))

    # 中等偏大 input（超过部分平台 4KB 默认管道缓冲）由子进程并发读取，验证写循环完整性。
    payload: str = "ab" * 32768
    r5 = subprocess.run(
        self_cmd(["--child-echo"]),
        input=payload, text=True, capture_output=True,
    )
    print("run_input_large:", r5.returncode, len(r5.stdout), r5.stdout == "OUT:" + payload)

    # text=True 对捕获到的 \r\n 做通用换行折叠；text=False（默认）保留原始字节内容。
    t1 = subprocess.run(self_cmd(["--child-crlf"]), capture_output=True, text=True)
    print("text_true_crlf:", repr(t1.stdout), repr(t1.stderr))
    t0 = subprocess.run(self_cmd(["--child-crlf"]), capture_output=True)
    print("text_false_crlf:", repr(as_text(t0.stdout)), repr(as_text(t0.stderr)))

    # 显式 stdin 非 None 与 input 同时给出：ValueError（CPython 同口径）。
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

    # input 与 check=True / timeout 组合：非零退出抛 CalledProcessError、超时抛 TimeoutExpired。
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
