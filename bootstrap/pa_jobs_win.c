/* Win32 link shims for POSIX job-control symbols declared in _pa_jobs.cpya.
 * Process spawning stays single-process on Windows (os.name == "nt"); flock()
 * uses LockFileEx so concurrent module-cache builders share one producer per key. */
#ifdef _WIN32
#include <errno.h>
#include <fcntl.h>
#include <io.h>
#include <string.h>
#include <windows.h>

#ifndef ENOSYS
#define ENOSYS 40
#endif

#ifndef EWOULDBLOCK
#define EWOULDBLOCK EAGAIN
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
    if (fd < 0) {
        errno = EBADF;
        return -1;
    }
    intptr_t osfh = _get_osfhandle(fd);
    if (osfh == -1) {
        errno = EBADF;
        return -1;
    }
    HANDLE h = (HANDLE)osfh;
    OVERLAPPED ov;
    memset(&ov, 0, sizeof(ov));
    /* Match Linux LOCK_SH=1, LOCK_EX=2, LOCK_NB=4, LOCK_UN=8. */
    if ((op & 8) != 0) {
        if (!UnlockFileEx(h, 0, 1, 0, &ov)) {
            errno = EACCES;
            return -1;
        }
        return 0;
    }
    DWORD flags = 0;
    if ((op & 2) != 0) flags |= LOCKFILE_EXCLUSIVE_LOCK;
    if ((op & 4) != 0) flags |= LOCKFILE_FAIL_IMMEDIATELY;
    if (!LockFileEx(h, flags, 0, 1, 0, &ov)) {
        DWORD err = GetLastError();
        errno = (err == ERROR_LOCK_VIOLATION) ? EWOULDBLOCK : EACCES;
        return -1;
    }
    return 0;
}
#endif
