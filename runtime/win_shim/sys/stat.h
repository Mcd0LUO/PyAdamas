// Win64 shim: 在 MinGW 的 <sys/stat.h> 基础上补 POSIX 的 lstat/S_ISLNK。
#pragma once

#include_next <sys/stat.h>

#ifndef S_ISLNK
#define S_ISLNK(m) 0
#endif

#ifdef __cplusplus
extern "C" {
#endif
int lstat(const char* path, struct stat* st);
#ifdef __cplusplus
}
#endif
