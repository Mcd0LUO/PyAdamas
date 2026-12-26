// Win64 shim for POSIX <dirent.h> using wide enumeration and UTF-8 d_name (including . and ..).
#pragma once

#include <windows.h>

typedef struct DIR DIR;

struct dirent {
    char d_name[MAX_PATH * 3];  /* at most 3 UTF-8 bytes per UTF-16 code unit */
};

DIR* opendir(const char* path);
struct dirent* readdir(DIR* d);
int closedir(DIR* d);
