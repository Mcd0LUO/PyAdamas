// runtime/rt_win32_init.c —— Win64 控制台/CRT 初始化（0.742）
//
// Windows CRT 默认文本模式会把 '\n' 写成 CRLF，而生成代码/cimport 都按字节
// 输出；跑 e2e 对拍时必须与 Linux 逐字节一致，所以启动期把 stdout/stderr 切
// 二进制模式。POSIX 上本文件是空的。
#include "rt_internal.h"

#if defined(_WIN32)
#include <fcntl.h>
#include <io.h>

void pa_win32_init(void) {
    _setmode(_fileno(stdout), _O_BINARY);
    _setmode(_fileno(stderr), _O_BINARY);
    /* Redirected MSVCRT stderr can otherwise flush after stdout at exit. */
    setvbuf(stderr, NULL, _IONBF, 0);
}

__attribute__((constructor)) static void pa_win32_console_binary(void) { pa_win32_init(); }
#endif
