/* fd wait awaitable wrapper closing runtime/rt_fd.c (1/1 export). */
#include "rt_internal.h"
#include <limits.h>

extern int64_t kernel_rt_wait_fd_valid(int64_t fd, int64_t max_fd);

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

void* pa_asyncio_wait_fd(int64_t fd, int64_t write) {
    loop_ensure();
    PyAdamasAwait* w = await_new(6);
    w->fd = fd;
    w->write = write;
    /* Reject out-of-range or negative fds instead of truncating or letting poll ignore them. */
    if (!kernel_rt_wait_fd_valid(fd, (int64_t)INT_MAX)) {
        w->done = 1;
        w->exc = (int64_t)exc_new("OSError", "invalid fd");
    }
    return w;
}
MARK(pa_asyncio_wait_fd);
