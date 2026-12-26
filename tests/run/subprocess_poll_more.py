# subprocess Popen.poll / wait / communicate long-tail behavior regression (cross-platform self-exec child).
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
    # poll returns None while the child has not exited, the exit code after exit (distinguishing 0 from None).
    p = subprocess.Popen(
        self_cmd(["--child-exit-after", "7", "0.25"]),
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    print("poll_running_is_none:", p.poll() is None)
    r = p.poll()
    while r is None:
        time.sleep(0.03)
        r = p.poll()
    print("poll_exit_code:", r, r == 7, r is None)
    out, err = p.communicate()
    print("poll_after_comm:", repr(out), repr(err))

    p0 = subprocess.Popen(
        self_cmd(["--child-zero-out"]),
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    w0 = p0.wait(3.0)
    rp0 = p0.poll()
    print("poll_zero_not_none:", w0, rp0, rp0 is None, rp0 == 0)
    print("poll_direct_print:", p0.poll())
    out0, err0 = p0.communicate()
    print("poll_zero_comm_after:", repr(out0), repr(err0))

    # After poll reaps the child, wait still returns the same exit code.
    pz = subprocess.Popen(self_cmd(["--child-quick"]), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    rq = pz.poll()
    while rq is None:
        time.sleep(0.02)
        rq = pz.poll()
    print("poll_then_wait:", rq, pz.wait(), pz.poll())

    # wait positional timeout equals keyword timeout; timeout raises TimeoutExpired.
    pw = subprocess.Popen(self_cmd(["--child-exit-after", "5", "0.15"]), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    print("wait_pos_default:", pw.wait(5.0))
    print("wait_repeat:", pw.wait())

    pt = subprocess.Popen(self_cmd(["--child-exit-after", "0", "3.0"]), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        pt.wait(0.2)
        print("wait_pos_timeout_missed")
    except subprocess.TimeoutExpired:
        print("wait_pos_timeout_caught")
    try:
        pt.wait(timeout=0.2)
        print("wait_kw_timeout_missed")
    except subprocess.TimeoutExpired:
        print("wait_kw_timeout_caught")
    pt.kill()
    pt.wait()

    # communicate supports 0/1 positional args (input), same effect as input= keyword.
    for mode in ("pos", "kw", "none"):
        pc = subprocess.Popen(
            self_cmd(["--child-echo-stdin"]),
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        if mode == "pos":
            o, e = pc.communicate("pos-in")
        elif mode == "kw":
            o, e = pc.communicate(input="kw-in")
        else:
            o, e = pc.communicate()
        print("comm_" + mode + ":", pc.returncode, repr(o), repr(e))

    pby = subprocess.Popen(
        self_cmd(["--child-echo-stdin"]),
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    ob, eb = pby.communicate(b"pos-bytes-in\n")
    print("comm_pos_bytes:", pby.returncode, repr(as_text(ob)), repr(as_text(eb)))


if __name__ == "__main__":
    if len(sys.argv) > 1:
        role: str = sys.argv[1]
        if role == "--child-exit-after":
            code: int = int(sys.argv[2])
            secs: float = float(sys.argv[3])
            time.sleep(secs)
            if code == 7:
                os.write(1, b"seven-out")
            sys.exit(code)
        elif role == "--child-echo-stdin":
            d: bytes = read_stdin_all()
            os.write(1, b"".join([b"ECHO:", d]))
            sys.exit(0)
        elif role == "--child-quick":
            os.write(1, b"quick")
            sys.exit(0)
        elif role == "--child-zero-out":
            os.write(1, b"zero-done")
            sys.exit(0)
    main()


# --- expect ---
# poll_running_is_none: True
# poll_exit_code: 7 True False
# poll_after_comm: 'seven-out' ''
# poll_zero_not_none: 0 0 False True
# poll_direct_print: 0
# poll_zero_comm_after: 'zero-done' ''
# poll_then_wait: 0 0 0
# wait_pos_default: 5
# wait_repeat: 5
# wait_pos_timeout_caught
# wait_kw_timeout_caught
# comm_pos: 0 'ECHO:pos-in' ''
# comm_kw: 0 'ECHO:kw-in' ''
# comm_none: 0 'ECHO:' ''
# comm_pos_bytes: 0 'ECHO:pos-bytes-in\n' ''
