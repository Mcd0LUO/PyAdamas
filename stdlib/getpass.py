"""getpass —— 用户名探测（纯 pyadamas 源码）。

getuser() 按 CPython getpass.getuser 的顺序读环境变量
LOGNAME / USER / LNAME / USERNAME，取到非空值即返回；都拿不到时读取
/etc/passwd 按当前 uid 查找用户名（对应 CPython 的 pwd.getpwuid 回退）。
仍找不到抛 OSError("No username set in the environment")（CPython 3.13+
同口径）。没有实现 getpass() 交互式无回显密码输入（需要 tty/termios）。
"""


import os


def _from_passwd() -> str:
    try:
        f = open("/etc/passwd", "r")
    except OSError:
        return ""
    data: str = f.read()
    f.close()
    uid = os.getuid()
    lines: list[str] = data.split("\n")
    for line in lines:
        parts: list[str] = line.split(":")
        if len(parts) >= 3:
            try:
                v = int(parts[2])
            except ValueError:
                continue
            if v == uid:
                return parts[0]
    return ""


def getuser() -> str:
    """返回当前用户名：LOGNAME > USER > LNAME > USERNAME > /etc/passwd。"""
    for name in ["LOGNAME", "USER", "LNAME", "USERNAME"]:
        u = os.getenv(name, "")
        if len(u) > 0:
            return u
    p = _from_passwd()
    if len(p) > 0:
        return p
    raise OSError("No username set in the environment")
