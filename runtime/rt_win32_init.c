// Win64 CRT initialization: switch stdout/stderr to binary mode so CRT does not
// translate \n to CRLF and byte output matches Linux. Empty on POSIX.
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
