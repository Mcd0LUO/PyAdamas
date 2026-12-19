/* Minimal Win32 link stubs for POSIX job-control symbols declared in _pa_jobs.cpya.
 * All callers in src/driver/ already stay single-process on Windows (os.name == "nt"). */
#ifdef _WIN32
#include <errno.h>
#include <fcntl.h>
#include <io.h>

#ifndef ENOSYS
#define ENOSYS 40
#endif

int fork(void) {
    errno = ENOSYS;
    return -1;
}

int waitpid(int pid, int* status, int flags) {
    (void)pid;
    (void)status;
    (void)flags;
    errno = ENOSYS;
    return -1;
}

int memfd_create(const char* name, unsigned int flags) {
    (void)name;
    (void)flags;
    errno = ENOSYS;
    return -1;
}

int pipe(int fds[2]) {
    if (!fds) {
        errno = EINVAL;
        return -1;
    }
    return _pipe(fds, 4096, _O_BINARY);
}

int flock(int fd, int op) {
    (void)fd;
    (void)op;
    return 0;
}
#endif
