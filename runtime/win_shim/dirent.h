// Win64 shim for POSIX <dirent.h> using wide enumeration and UTF-8 d_name (including . and ..).
// The leading fields mirror Linux x86_64 struct dirent so d_name sits at offset 19,
// the layout the shared self-hosted kernels read.
#pragma once

#include <windows.h>

typedef struct DIR DIR;

struct dirent {
    unsigned long long d_ino;
    long long d_off;
    unsigned short d_reclen;
    unsigned char d_type;
    char d_name[MAX_PATH * 3];  /* at most 3 UTF-8 bytes per UTF-16 code unit */
};

DIR* opendir(const char* path);
struct dirent* readdir(DIR* d);
int closedir(DIR* d);
