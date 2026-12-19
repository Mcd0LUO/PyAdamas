/* Only the optional second link uses these GNU ld wrappers. No I/O before
 * user code: emit all timestamps together after a normal return from main. */
#define _POSIX_C_SOURCE 200809L
#include <stdint.h>
#include <inttypes.h>
#include <stdio.h>
#include <time.h>

extern void __real_pa_sys_set_args(int64_t, char **);
extern int __real_main(int, char **);
static int64_t ready;

static int64_t now(void) {
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts)) return -1;
    return (int64_t)ts.tv_sec * 1000000000 + ts.tv_nsec;
}

void __wrap_pa_sys_set_args(int64_t argc, char **argv) {
    __real_pa_sys_set_args(argc, argv);
    if (!ready) ready = now();
}

int __wrap_main(int argc, char **argv) {
    int64_t entry = now();
    int rc = __real_main(argc, argv);
    int64_t done = now();
    fprintf(stderr, "@pa-entry %" PRId64 " %" PRId64 " %" PRId64 "\n", entry, ready, done);
    return rc;
}
