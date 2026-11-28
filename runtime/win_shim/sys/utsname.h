// Win64 shim: POSIX <sys/utsname.h>（rt_os.c 的 os.uname 用）。
#pragma once

struct utsname {
    char sysname[65];
    char nodename[65];
    char release[65];
    char version[65];
    char machine[65];
};

int uname(struct utsname* u);
