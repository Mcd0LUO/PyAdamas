// Win64 shim: POSIX <dirent.h>（rt_os.c 的 listdir/walk 用）。
// 宽字符目录枚举，readdir 返回 UTF-8；额外返回 . 与 ..（POSIX 语义）。
#pragma once

#include <windows.h>

typedef struct DIR DIR;

struct dirent {
    char d_name[MAX_PATH * 3];  /* 每个 UTF-16 码元至多 3 个 UTF-8 字节 */
};

DIR* opendir(const char* path);
struct dirent* readdir(DIR* d);
int closedir(DIR* d);
