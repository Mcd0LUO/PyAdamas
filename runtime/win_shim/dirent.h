// Win64 shim: POSIX <dirent.h>（rt_os.c 的 listdir/walk 用）。
// 用 FindFirstFileA/FindNextFileA 实现；readdir 额外返回 . 与 ..（POSIX 语义）。
#pragma once

#include <windows.h>

typedef struct DIR DIR;

struct dirent {
    char d_name[MAX_PATH];
};

DIR* opendir(const char* path);
struct dirent* readdir(DIR* d);
int closedir(DIR* d);
