# Regression for subprocess exception from-import / qualified-name except and from subprocess import run, Popen.
import os
import sys
import time
import subprocess
import subprocess as sp
from subprocess import PIPE, DEVNULL, STDOUT
from subprocess import TimeoutExpired, CalledProcessError, SubprocessError
from subprocess import run, Popen
from subprocess import run as run_alias, Popen as PopenAlias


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


def func_local_imports(cmd_ok: list[str], cmd_sleep: list[str]) -> int:
    from subprocess import run, Popen, TimeoutExpired

    r = run(cmd_ok, capture_output=True, text=True)
    p = Popen(cmd_ok, stdout=PIPE, stderr=PIPE, text=True)
    o, _ = p.communicate()
    try:
        run(cmd_sleep, timeout=0.1, capture_output=True)
    except TimeoutExpired:
        print("func_local_te_caught")
    return r.returncode + p.returncode + (1 if o == r.stdout else 0)


def from_local_named(cmd_ok: list[str]) -> str:
    from subprocess import run, TimeoutExpired
    r: subprocess.CompletedProcess = run(cmd_ok, capture_output=True, text=True)
    try:
        raise TimeoutExpired("cmd", 0.5)
    except TimeoutExpired:
        pass
    return r.stdout


def main():
    # from subprocess import exceptions: bare-name except / raise / instantiation.
    try:
        subprocess.run(self_cmd(["--child-sleep", "0.5"]), timeout=0.1, capture_output=True)
    except TimeoutExpired:
        print("bare_te_caught")
    try:
        subprocess.run(self_cmd(["--child-fail"]), check=True, capture_output=True)
    except CalledProcessError:
        print("bare_cpe_caught")
    # SubprocessError is the base class of TimeoutExpired and CalledProcessError.
    try:
        subprocess.run(self_cmd(["--child-sleep", "0.5"]), timeout=0.1, capture_output=True)
    except SubprocessError:
        print("base_catches_timeout")
    try:
        subprocess.run(self_cmd(["--child-fail"]), check=True, capture_output=True)
    except SubprocessError:
        print("base_catches_cpe")

    try:
        raise TimeoutExpired("cmd", 0.25)
    except subprocess.TimeoutExpired:
        print("qualified_subprocess_te_caught")
    try:
        raise CalledProcessError(3, "cmd")
    except sp.CalledProcessError:
        print("alias_sp_cpe_caught")
    e1 = TimeoutExpired("cmd", 0.5)
    e2 = CalledProcessError(1, "cmd")
    print("exc_instances_ok:", e1 is not None, e2 is not None)

    # except subprocess.* / except sp.* qualified names catch exceptions raised by run.
    try:
        subprocess.run(self_cmd(["--child-sleep", "0.5"]), timeout=0.1, capture_output=True)
    except sp.TimeoutExpired:
        print("sp_te_from_run_caught")
    try:
        subprocess.run(self_cmd(["--child-fail"]), check=True, capture_output=True)
    except sp.CalledProcessError:
        print("sp_cpe_from_run_caught")
    try:
        subprocess.run(self_cmd(["--child-sleep", "0.5"]), timeout=0.1, capture_output=True)
    except subprocess.SubprocessError:
        print("subprocess_base_from_run_caught")

    # Non-exception qualified attributes do not enter exception matching: PIPE/DEVNULL/STDOUT constant values still work.
    print("pipe_consts_usable:", PIPE == -1 and DEVNULL == -3 and STDOUT == -2)

    # Direct calls through from subprocess import run, Popen (module-level bare name and alias).
    r = run(self_cmd(["--child-out"]), capture_output=True, text=True)
    print("from_run:", r.returncode, repr(r.stdout), repr(r.stderr))
    p = Popen(self_cmd(["--child-in"]), stdin=PIPE, stdout=PIPE, stderr=PIPE, text=True)
    po, pe = p.communicate("pin")
    print("from_popen:", p.returncode, p.poll(), repr(po), repr(pe))

    ra = run_alias(self_cmd(["--child-out"]), capture_output=True, text=True)
    print("from_run_alias:", ra.returncode, repr(ra.stdout))
    pa = PopenAlias(self_cmd(["--child-out"]), stdout=subprocess.PIPE, text=True)
    pao, _ = pa.communicate()
    print("from_popen_alias:", pa.returncode, repr(pao))

    try:
        run(self_cmd(["--child-fail"]), check=True, capture_output=True)
    except CalledProcessError:
        print("from_run_check_cpe")

    print("func_local_ret:", func_local_imports(self_cmd(["--child-out"]), self_cmd(["--child-sleep", "0.5"])))
    print("from_local_named:", repr(from_local_named(self_cmd(["--child-out"]))))


if __name__ == "__main__":
    if len(sys.argv) > 1:
        role: str = sys.argv[1]
        if role == "--child-sleep":
            time.sleep(float(sys.argv[2]))
            sys.exit(0)
        elif role == "--child-fail":
            sys.exit(9)
        elif role == "--child-out":
            os.write(1, b"out-line\n")
            sys.exit(0)
        elif role == "--child-in":
            d: bytes = os.read(0, 4096)
            os.write(1, b"".join([b"got:", d]))
            sys.exit(0)
    main()



# --- expect ---
# bare_te_caught
# bare_cpe_caught
# base_catches_timeout
# base_catches_cpe
# qualified_subprocess_te_caught
# alias_sp_cpe_caught
# exc_instances_ok: True True
# sp_te_from_run_caught
# sp_cpe_from_run_caught
# subprocess_base_from_run_caught
# pipe_consts_usable: True
# from_run: 0 'out-line\n' ''
# from_popen: 0 0 'got:pin' ''
# from_run_alias: 0 'out-line\n'
# from_popen_alias: 0 'out-line\n'
# from_run_check_cpe
# func_local_te_caught
# func_local_ret: 1
# from_local_named: 'out-line\n'
