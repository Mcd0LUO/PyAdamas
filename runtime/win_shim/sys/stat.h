// Win64 shim adding POSIX lstat/S_ISLNK on top of MinGW <sys/stat.h>.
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
