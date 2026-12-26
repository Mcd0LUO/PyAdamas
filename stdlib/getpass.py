"""Username lookup.

getuser() reads LOGNAME / USER / LNAME / USERNAME in CPython getpass.getuser
order and returns the first non-empty value; when none is set it scans
/etc/passwd for the current uid (CPython's pwd.getpwuid fallback). If that also
fails it raises OSError("No username set in the environment") (CPython 3.13+
behavior). The interactive no-echo getpass() prompt, which needs tty/termios, is
not implemented.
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
    """Return the current user name: LOGNAME > USER > LNAME > USERNAME > /etc/passwd."""
    for name in ["LOGNAME", "USER", "LNAME", "USERNAME"]:
        u = os.getenv(name, "")
        if len(u) > 0:
            return u
    p = _from_passwd()
    if len(p) > 0:
        return p
    raise OSError("No username set in the environment")
