# subprocess env= 整体替换/Unicode/值含等号 与 Popen 析构不杀子进程回归。
import os
import sys
import time
import tempfile
import shutil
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


def launch_detached(marker: str):
    # 不 wait、不 communicate，函数返回后 Popen 句柄离开作用域析构。
    p = subprocess.Popen(
        self_cmd(["--child-write-marker", marker]),
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    print("ff_launched_pid_positive:", p.pid > 0)


def main():
    parent_key: str = "PYA_SUBPROC_PARENT_SENTINEL"
    os.environ[parent_key] = "present"

    # env 是整体替换（不是与父环境合并）：自定义键/中文值/含 = 值生效，父环境专属键不可见。
    r1 = subprocess.run(
        self_cmd(["--child-env"]),
        env={"PYA_K1": "v1", "PYA_K2": "中文值", "PYA_EQ": "a=b=c"},
        capture_output=True, text=True,
    )
    print("run_env_replace:", r1.returncode, repr(r1.stdout))

    # 不传 env：继承父进程环境。
    r2 = subprocess.run(self_cmd(["--child-env"]), capture_output=True, text=True)
    print("run_env_inherit:", r2.returncode, repr(r2.stdout))

    # 显式 env=None 与未给一致：继承父环境。
    r3 = subprocess.run(self_cmd(["--child-env"]), env=None, capture_output=True, text=True)
    print("run_env_none:", r3.returncode, repr(r3.stdout))

    # 传 dict[str, str] 变量（父环境副本再加一个键）：既保留副本里的父键又有新增键。
    snap: dict[str, str] = dict(os.environ)
    snap["PYA_K1"] = "v1"
    r4 = subprocess.run(self_cmd(["--child-env"]), env=snap, capture_output=True, text=True)
    print("run_env_var_dict:", r4.returncode, repr(r4.stdout))

    # Popen(env=...) 同样生效。
    pe = subprocess.Popen(
        self_cmd(["--child-env"]),
        env={"PYA_K1": "v1", "PYA_K2": "中文值", "PYA_EQ": "a=b=c"},
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    pout, perr = pe.communicate()
    print("popen_env:", pe.returncode, repr(pout), repr(perr))

    # 非法键（含 '=' 或空键）抛 ValueError，run 与 Popen 一致。
    try:
        subprocess.run(self_cmd(["--child-env"]), env={"BAD=K": "v"}, capture_output=True)
        print("run_env_eq_key_missed")
    except ValueError:
        print("run_env_eq_key_value_error")
    try:
        pbad = subprocess.Popen(self_cmd(["--child-env"]), env={"": "v"}, stdout=subprocess.PIPE)
        pbad.communicate()
        print("popen_env_empty_key_missed")
    except ValueError:
        print("popen_env_empty_key_value_error")

    # 析构不杀仍存活子进程：子进程延时写标记文件，句柄离开作用域后仍能完成写入。
    tmpdir: str = tempfile.mkdtemp(prefix="pya_sp_ff_")
    try:
        marker: str = os.path.join(tmpdir, "done.marker")
        launch_detached(marker)
        ok: bool = False
        t_end: float = time.time() + 5.0
        while time.time() < t_end:
            if os.path.exists(marker):
                f = open(marker, "r")
                content: str = f.read()
                f.close()
                if content == "marker-done":
                    ok = True
                    break
            time.sleep(0.05)
        print("ff_child_survived:", ok)
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--child-env":
        os.write(1, b"K1_OK\n" if os.environ.get("PYA_K1") == "v1" else b"K1_NO\n")
        os.write(1, b"K2_UTF8_OK\n" if os.environ.get("PYA_K2") == "中文值" else b"K2_NO\n")
        os.write(1, b"EQ_OK\n" if os.environ.get("PYA_EQ") == "a=b=c" else b"EQ_NO\n")
        os.write(1, b"PARENT_SEEN\n" if os.environ.get("PYA_SUBPROC_PARENT_SENTINEL") == "present" else b"PARENT_ABSENT\n")
        sys.exit(0)
    if len(sys.argv) > 1 and sys.argv[1] == "--child-write-marker":
        time.sleep(0.2)
        f = open(sys.argv[2], "w")
        f.write("marker-done")
        f.close()
        sys.exit(0)
    main()



# --- expect ---
# run_env_replace: 0 'K1_OK\nK2_UTF8_OK\nEQ_OK\nPARENT_ABSENT\n'
# run_env_inherit: 0 'K1_NO\nK2_NO\nEQ_NO\nPARENT_SEEN\n'
# run_env_none: 0 'K1_NO\nK2_NO\nEQ_NO\nPARENT_SEEN\n'
# run_env_var_dict: 0 'K1_OK\nK2_NO\nEQ_NO\nPARENT_SEEN\n'
# popen_env: 0 'K1_OK\nK2_UTF8_OK\nEQ_OK\nPARENT_ABSENT\n' ''
# run_env_eq_key_value_error
# popen_env_empty_key_value_error
# ff_launched_pid_positive: True
# ff_child_survived: True
