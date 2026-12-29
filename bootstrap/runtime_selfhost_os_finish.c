/* Filesystem and fd os wrappers closing runtime/rt_os.c (28/28 exports).
   Stat mode classification decisions run as kernels. */
#include "rt_os_private.h"

extern int64_t kernel_rt_os_mode_is_dir(int64_t mode);
extern int64_t kernel_rt_os_mode_is_reg(int64_t mode);
extern int64_t kernel_rt_os_mode_is_lnk(int64_t mode);

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

#include <dirent.h>
#include <fcntl.h>
#include <stdlib.h>
#include <wchar.h>
#include <sys/stat.h>
#if defined(_WIN32)
#include <io.h>
#else
#include <sys/statvfs.h>
#endif
#include <sys/types.h>
#include <unistd.h>

#if defined(_WIN32)
static int win_stat_utf8(const char* path, struct _stat64* st) {
    size_t len = strlen(path);
    char* tmp = NULL;
    const char* target = path;
    while (len > 1 && os_is_sep(path[len - 1])) {
        if (len == 3 && os_win_drive(path, 3) == 2) break;
        --len;
    }
    if (path[len] != '\0') {
        tmp = (char*)malloc(len + 1);
        if (!tmp) { errno = ENOMEM; return -1; }
        memcpy(tmp, path, len);
        tmp[len] = '\0';
        target = tmp;
    }
    wchar_t* w = pa_win_path(target);
    free(tmp);
    if (!w) return -1;
    int rc = _wstat64(w, st);
    int err = errno;
    free(w);
    errno = err;
    return rc;
}

static int win_map_last_error(DWORD e) {
    switch (e) {
        case ERROR_FILE_NOT_FOUND:
        case ERROR_PATH_NOT_FOUND: return ENOENT;
        case ERROR_FILE_EXISTS:
        case ERROR_ALREADY_EXISTS: return EEXIST;
        case ERROR_ACCESS_DENIED:
        case ERROR_SHARING_VIOLATION: return EACCES;
        case ERROR_DIRECTORY: return ENOTDIR;
        case ERROR_NOT_SAME_DEVICE: return EXDEV;
        default: return EIO;
    }
}
#endif

void pa_os_mkdir(PyAdamasStr* path) {
#if defined(_WIN32)
    wchar_t* w = pa_win_path(path->data);
    if (!w) os_raise("mkdir", errno);
    int rc = _wmkdir(w);
    int err = errno;
    free(w);
    if (rc != 0) os_raise("mkdir", err);
#else
    if (mkdir(path->data, 0777) != 0) os_raise("mkdir", errno);
#endif
}

void pa_os_rmdir(PyAdamasStr* path) {
#if defined(_WIN32)
    wchar_t* w = pa_win_path(path->data);
    if (!w) os_raise("rmdir", errno);
    int rc = _wrmdir(w);
    int err = errno;
    free(w);
    if (rc != 0) os_raise("rmdir", err);
#else
    if (rmdir(path->data) != 0) os_raise("rmdir", errno);
#endif
}

void pa_os_remove(PyAdamasStr* path) {
#if defined(_WIN32)
    wchar_t* w = pa_win_path(path->data);
    if (!w) os_raise("remove", errno);
    DWORD attr = GetFileAttributesW(w);
    DWORD dirlink = FILE_ATTRIBUTE_DIRECTORY | FILE_ATTRIBUTE_REPARSE_POINT;
    int rc = attr != INVALID_FILE_ATTRIBUTES && (attr & dirlink) == dirlink ? _wrmdir(w) : _wunlink(w);
    int err = errno;
    free(w);
    if (rc) os_raise("remove", err);
#else
    if (unlink(path->data) != 0) os_raise("remove", errno);
#endif
}

int64_t pa_os_path_islink(PyAdamasStr* path) {
#if defined(_WIN32)
    wchar_t* w = pa_win_path(path->data);
    if (!w) return 0;
    DWORD attr = GetFileAttributesW(w);
    free(w);
    if (attr == INVALID_FILE_ATTRIBUTES) return 0;
    return (attr & FILE_ATTRIBUTE_REPARSE_POINT) ? 1 : 0;
#else
    struct stat st;
    if (lstat(path->data, &st) != 0) return 0;
    return kernel_rt_os_mode_is_lnk((int64_t)st.st_mode);
#endif
}

void pa_os_rename(PyAdamasStr* from, PyAdamasStr* to) {
#if defined(_WIN32)
    wchar_t* wf = pa_win_path(from->data);
    if (!wf) os_raise("rename", errno);
    wchar_t* wt = pa_win_path(to->data);
    if (!wt) { int err = errno; free(wf); os_raise("rename", err); }
    BOOL ok = MoveFileExW(wf, wt, MOVEFILE_REPLACE_EXISTING);
    DWORD gle = ok ? 0 : GetLastError();
    free(wf);
    free(wt);
    if (!ok) os_raise("rename", win_map_last_error(gle));
#else
    if (rename(from->data, to->data) != 0) os_raise("rename", errno);
#endif
}

PyAdamasStr* pa_os_getcwd(void) {
#if defined(_WIN32)
    wchar_t* w = _wgetcwd(NULL, 0);
    if (!w) os_raise("getcwd", errno);
    char* u = pa_win_utf8_from_wide(w);
    int err = errno;
    free(w);
    if (!u) os_raise("getcwd", err);
    PyAdamasStr* res = str_new(u, (int64_t)strlen(u));
    free(u);
    return res;
#else
    char buf[4096];
    if (!getcwd(buf, sizeof buf)) os_raise("getcwd", errno);
    return str_new(buf, (int64_t)strlen(buf));
#endif
}

int64_t pa_os_path_exists(PyAdamasStr* path) {
    return pa_os_access(path, F_OK);
}

int64_t pa_os_path_isdir(PyAdamasStr* path) {
#if defined(_WIN32)
    struct _stat64 st;
    return win_stat_utf8(path->data, &st) == 0 && S_ISDIR(st.st_mode) ? 1 : 0;
#else
    struct stat st;
    return stat(path->data, &st) == 0 && kernel_rt_os_mode_is_dir((int64_t)st.st_mode) ? 1 : 0;
#endif
}

int64_t pa_os_path_isfile(PyAdamasStr* path) {
#if defined(_WIN32)
    struct _stat64 st;
    return win_stat_utf8(path->data, &st) == 0 && S_ISREG(st.st_mode) ? 1 : 0;
#else
    struct stat st;
    return stat(path->data, &st) == 0 && kernel_rt_os_mode_is_reg((int64_t)st.st_mode) ? 1 : 0;
#endif
}

PyAdamasList* pa_os_listdir(PyAdamasStr* path) {
    DIR* d = opendir(path->data);
    if (!d) os_raise("listdir", errno);
    PyAdamasList* out = pa_list_new(0, 1);
    /* Pin out across str_new allocations inside directory loop. */
    pa_gc_pin(out);
    struct dirent* e;
    while ((e = readdir(d)) != NULL) {
        if (strcmp(e->d_name, ".") == 0 || strcmp(e->d_name, "..") == 0) continue;
        PyAdamasStr* s = str_new(e->d_name, (int64_t)strlen(e->d_name));
        pa_list_append(out, (int64_t)s, 2);
    }
    closedir(d);
    pa_gc_unpin(out);
    return out;
}

void pa_os_chdir(PyAdamasStr* path) {
#if defined(_WIN32)
    wchar_t* w = pa_win_path(path->data);
    if (!w) os_raise("chdir", errno);
    int rc = _wchdir(w);
    int err = errno;
    free(w);
    if (rc != 0) os_raise("chdir", err);
#else
    if (chdir(path->data) != 0) os_raise("chdir", errno);
#endif
}

void pa_os_chmod(PyAdamasStr* path, int64_t mode) {
#if defined(_WIN32)
    wchar_t* w = pa_win_path(path->data);
    if (!w) os_raise("chmod", errno);
    int m = (mode & 0200) ? (_S_IREAD | _S_IWRITE) : _S_IREAD;
    int rc = _wchmod(w, m);
    int err = errno;
    free(w);
    if (rc != 0) os_raise("chmod", err);
#else
    if (chmod(path->data, (mode_t)mode) != 0) os_raise("chmod", errno);
#endif
}

int64_t pa_os_access(PyAdamasStr* path, int64_t mode) {
#if defined(_WIN32)
    wchar_t* w = pa_win_path(path->data);
    if (!w) return 0;
    int rc = _waccess(w, (int)mode & 6);
    free(w);
    return rc == 0;
#else
    return access(path->data, (int)mode) == 0 ? 1 : 0;
#endif
}

/* Create parent directories recursively; ignore existing leaf only when exist_ok is set. */
void pa_os_makedirs(PyAdamasStr* path, int64_t exist_ok) {
    int64_t n = path->len;
    if (n == 0) pa_raise_c("FileNotFoundError", "No such file or directory");
    char* buf = (char*)malloc((size_t)n + 1);
    if (!buf) panic_c("out of memory");
    memcpy(buf, path->data, (size_t)n);
    buf[n] = '\0';
#if defined(_WIN32)
    int64_t start_i = os_win_drive(buf, n) == 2 ? 3 : 1;
    if (start_i > n) start_i = n;
#else
    int64_t start_i = 1;
#endif
    for (int64_t i = start_i; i <= n; ++i) {
        if (i < n && !os_is_sep(buf[i])) continue;
        char save = buf[i];
        buf[i] = '\0';
#if defined(_WIN32)
        wchar_t* w = pa_win_path(buf);
        if (!w) { int e = errno; buf[i] = save; free(buf); os_raise("makedirs", e); }
        int rc = _wmkdir(w);
        int e = errno;
        free(w);
        if (rc != 0) {
            if (e != EEXIST || (i == n && !exist_ok)) {
                struct _stat64 st;
                if (!(i < n && win_stat_utf8(buf, &st) == 0 && S_ISDIR(st.st_mode))) {
                    buf[i] = save;
                    free(buf);
                    os_raise("makedirs", e);
                }
            }
        }
#else
        if (mkdir(buf, 0777) != 0) {
            int e = errno;
            if (e != EEXIST || (i == n && !exist_ok)) {
                buf[i] = save;
                free(buf);
                os_raise("makedirs", e);
            }
        }
#endif
        buf[i] = save;
    }
    free(buf);
}

int64_t pa_os_path_getsize(PyAdamasStr* s) {
#if defined(_WIN32)
    struct _stat64 st;
    if (win_stat_utf8(s->data, &st) != 0) os_raise("getsize", errno);
#else
    struct stat st;
    if (stat(s->data, &st) != 0) os_raise("getsize", errno);
#endif
    return (int64_t)st.st_size;
}

double pa_os_path_getmtime(PyAdamasStr* s) {
#if defined(_WIN32)
    // NTFS stores UTC ticks. UCRT stat may round-trip through local time
    // using a different TZ from the process that set the file timestamp.
    wchar_t* w = pa_win_path(s->data);
    if (!w) os_raise("getmtime", errno);
    HANDLE h = CreateFileW(w, FILE_READ_ATTRIBUTES,
                           FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
                           NULL, OPEN_EXISTING, FILE_FLAG_BACKUP_SEMANTICS, NULL);
    DWORD err = h == INVALID_HANDLE_VALUE ? GetLastError() : ERROR_SUCCESS;
    free(w);
    if (h == INVALID_HANDLE_VALUE) os_raise("getmtime", win_map_last_error(err));
    FILETIME ft;
    BOOL ok = GetFileTime(h, NULL, NULL, &ft);
    if (!ok) err = GetLastError();
    CloseHandle(h);
    if (!ok) os_raise("getmtime", win_map_last_error(err));
    ULARGE_INTEGER ticks;
    ticks.LowPart = ft.dwLowDateTime;
    ticks.HighPart = ft.dwHighDateTime;
    const uint64_t epoch = 116444736000000000ULL;
    if (ticks.QuadPart < epoch) return -(double)(epoch - ticks.QuadPart) / 10000000.0;
    return (double)(ticks.QuadPart - epoch) / 10000000.0;
#else
    struct stat st;
    if (stat(s->data, &st) != 0) os_raise("getmtime", errno);
    return (double)st.st_mtime;
#endif
}

int64_t pa_os_path_samefile(PyAdamasStr* a, PyAdamasStr* b) {
#if defined(_WIN32)
    wchar_t* wa = pa_win_path(a->data);
    if (!wa) return 0;
    wchar_t* wb = pa_win_path(b->data);
    if (!wb) { free(wa); return 0; }
    HANDLE ha = CreateFileW(wa, 0, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
                            NULL, OPEN_EXISTING, FILE_FLAG_BACKUP_SEMANTICS, NULL);
    HANDLE hb = CreateFileW(wb, 0, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
                            NULL, OPEN_EXISTING, FILE_FLAG_BACKUP_SEMANTICS, NULL);
    free(wa);
    free(wb);
    if (ha == INVALID_HANDLE_VALUE || hb == INVALID_HANDLE_VALUE) {
        if (ha != INVALID_HANDLE_VALUE) CloseHandle(ha);
        if (hb != INVALID_HANDLE_VALUE) CloseHandle(hb);
        return 0;
    }
    BY_HANDLE_FILE_INFORMATION ia, ib;
    BOOL ok = GetFileInformationByHandle(ha, &ia) && GetFileInformationByHandle(hb, &ib);
    CloseHandle(ha);
    CloseHandle(hb);
    if (!ok) return 0;
    return ia.dwVolumeSerialNumber == ib.dwVolumeSerialNumber &&
           ia.nFileIndexHigh == ib.nFileIndexHigh &&
           ia.nFileIndexLow == ib.nFileIndexLow;
#else
    struct stat sa, sb;
    if (stat(a->data, &sa) != 0 || stat(b->data, &sb) != 0) return 0;
    return sa.st_dev == sb.st_dev && sa.st_ino == sb.st_ino;
#endif
}

/* Eager os.walk returning [(root, dirs, files), ...] in readdir order with followlinks=False. */
/* Iterative walk with explicit GC-pinned stack (avoids unrooted C locals across str_new).
   Preserves preorder (root, dirs, files) traversal in readdir order. */
PyAdamasList* pa_os_walk(PyAdamasStr* top) {
    PyAdamasList* out = pa_list_new(0, 1);
    PyAdamasList* stack = pa_list_new(4, 1);
    pa_gc_pin(out);
    pa_gc_pin(stack);
    pa_list_append(stack, (int64_t)str_new(top->data, top->len), 1);
    while (stack->len > 0) {
        int64_t last = stack->len - 1;
        PyAdamasStr* dir = (PyAdamasStr*)stack->data[last];
        pa_rc_inc(dir);              /* retain before stack releases its ref */
        pa_list_del_index(stack, last);
        DIR* dp = opendir(dir->data);
        if (!dp) {
            pa_rc_dec(dir);
            os_raise("walk", errno);
            pa_gc_unpin(stack);
            pa_gc_unpin(out);
            return out;
        }
        PyAdamasList* dirs = pa_list_new(0, 1);
        PyAdamasList* files = pa_list_new(0, 1);
        pa_gc_pin(dirs);
        pa_gc_pin(files);
        struct dirent* de;
        while ((de = readdir(dp)) != NULL) {
            if (strcmp(de->d_name, ".") == 0 || strcmp(de->d_name, "..") == 0) continue;
            char path[4096];
            int64_t dlen = dir->len;
            const char* sep = (dlen > 0 && os_is_sep(dir->data[dlen - 1])) ? "" : "/";
            snprintf(path, sizeof path, "%s%s%s", dir->data, sep, de->d_name);
            int isdir = 0;
#if defined(_WIN32)
            struct _stat64 st;
            if (win_stat_utf8(path, &st) == 0) {
                isdir = S_ISDIR(st.st_mode) ? 1 : 0;
                if (isdir) {
                    wchar_t* wp = pa_win_path(path);
                    if (wp) {
                        DWORD attr = GetFileAttributesW(wp);
                        free(wp);
                        if (attr != INVALID_FILE_ATTRIBUTES && (attr & FILE_ATTRIBUTE_REPARSE_POINT))
                            isdir = 0;
                    }
                }
            }
#else
            struct stat st;
            if (lstat(path, &st) == 0) isdir = (int)kernel_rt_os_mode_is_dir((int64_t)st.st_mode);
#endif
            PyAdamasStr* nm = str_new(de->d_name, (int64_t)strlen(de->d_name));
            if (isdir) pa_list_append(dirs, (int64_t)nm, 1);
            else pa_list_append(files, (int64_t)nm, 1);
        }
        closedir(dp);
        PyAdamasList* tup = pa_list_new(0, 1);
        pa_gc_pin(tup);
        pa_list_append(tup, (int64_t)str_new(dir->data, dir->len), 1);
        pa_list_append(tup, (int64_t)dirs, 1);
        pa_list_append(tup, (int64_t)files, 1);
        pa_list_append(out, (int64_t)tup, 1);
        pa_gc_unpin(tup);
        /* Push subdirectories in reverse so LIFO pop preserves readdir order; stack is GC-pinned. */
        for (int64_t i = dirs->len - 1; i >= 0; --i) {
            PyAdamasStr* nm = (PyAdamasStr*)dirs->data[i];
            char path[4096];
            int64_t dlen = dir->len;
            const char* sep = (dlen > 0 && os_is_sep(dir->data[dlen - 1])) ? "" : "/";
            snprintf(path, sizeof path, "%s%s%s", dir->data, sep, nm->data);
            pa_list_append(stack, (int64_t)str_new(path, (int64_t)strlen(path)), 1);
        }
        pa_gc_unpin(files);
        pa_gc_unpin(dirs);
        pa_rc_dec(dir);
    }
    pa_gc_unpin(stack);
    pa_gc_unpin(out);
    return out;
}

void pa_os_close(int64_t fd) {
    if (close((int)fd) != 0) os_raise("close", errno);
}

/* File descriptor API; static asserts ensure pysig O_* constants match host C macros. */
#if !defined(_WIN32)
_Static_assert(O_RDONLY == 0, "O_RDONLY");
_Static_assert(O_WRONLY == 1, "O_WRONLY");
_Static_assert(O_RDWR == 2, "O_RDWR");
_Static_assert(O_CREAT == 64, "O_CREAT");
_Static_assert(O_EXCL == 128, "O_EXCL");
_Static_assert(O_TRUNC == 512, "O_TRUNC");
_Static_assert(O_APPEND == 1024, "O_APPEND");
_Static_assert(O_NONBLOCK == 2048, "O_NONBLOCK");
#else
/* Only access-mode bits transfer directly to the CRT across shared os.pysig targets. */
_Static_assert(O_RDONLY == 0 && O_WRONLY == 1 && O_RDWR == 2, "O_* base values");
#endif

/* Format OSError text as '[Errno N] strerror: \'path\'' (CPython style). */
static void os_raise_path(const char* path, int e) {
    char buf[512];
    snprintf(buf, sizeof buf, "[Errno %d] %s: '%s'", e, strerror(e), path);
    pa_raise_c("OSError", buf);
}

int64_t pa_os_open(PyAdamasStr* path, int64_t flags, int64_t mode) {
#if defined(_WIN32)
    /* Reject unmapped flag bits (including O_NONBLOCK) instead of misinterpreting them. */
    if ((flags & ~(3 | 64 | 128 | 512 | 1024)) || (flags & 3) == 3)
        os_raise_path(path->data, EINVAL);
    int native = (int)(flags & 3) | _O_BINARY;
    if (flags & 64) native |= _O_CREAT;
    if (flags & 128) native |= _O_EXCL;
    if (flags & 512) native |= _O_TRUNC;
    if (flags & 1024) native |= _O_APPEND;
    wchar_t* w = pa_win_path(path->data);
    if (!w) os_raise_path(path->data, errno);
    int fd = _wopen(w, native, (int)mode & (_S_IREAD | _S_IWRITE));
    int err = errno;
    free(w);
    if (fd < 0) os_raise_path(path->data, err);
#else
    int fd = open(path->data, (int)flags, (mode_t)mode);
    if (fd < 0) os_raise_path(path->data, errno);
#endif
    return (int64_t)fd;
}

PyAdamasStr* pa_os_read(int64_t fd, int64_t n) {
    if (n < 0) n = 0;
    char* buf = (char*)malloc((size_t)n + 1);
    if (!buf) panic_c("out of memory");
    ssize_t got = read((int)fd, buf, (size_t)n);
    if (got < 0) {
        free(buf);
        os_raise("read", errno);
    }
    /* os.read returns bytes: pub must equal byte length, not UTF-8 code-point count. */
    PyAdamasStr* s = str_new_bytes(buf, (int64_t)got);
    free(buf);
    return s;
}

int64_t pa_os_write(int64_t fd, PyAdamasStr* data) {
    ssize_t w = write((int)fd, data->data, (size_t)data->len);
    if (w < 0) os_raise("write", errno);
    return (int64_t)w;
}

int64_t pa_os_lseek(int64_t fd, int64_t pos, int64_t whence) {
#if defined(_WIN32)
    int64_t r = _lseeki64((int)fd, pos, (int)whence);
#else
    off_t r = lseek((int)fd, (off_t)pos, (int)whence);
#endif
    if (r < 0) os_raise("lseek", errno);
    return (int64_t)r;
}

int64_t pa_os_dup(int64_t fd) {
    int nf = dup((int)fd);
    if (nf < 0) os_raise("dup", errno);
    return (int64_t)nf;
}

PyAdamasFile* pa_os_fdopen(int64_t fd, PyAdamasStr* mode) {
    /* closefd=1: closing the file object also closes fd. */
    return pa_file_open(str_new("", 0), fd, mode, -1, -1, 1);
}

/* os.stat/lstat returns a list matching CPython stat_result integer fields; attributes lower to index loads. */
static PyAdamasList* stat_fill(const char* path, int follow) {
#if defined(_WIN32)
    (void)follow;
    struct _stat64 st;
    if (win_stat_utf8(path, &st) != 0) os_raise_path(path, errno);
    int64_t atime_ns = (int64_t)st.st_atime * 1000000000LL;
    int64_t mtime_ns = (int64_t)st.st_mtime * 1000000000LL;
    int64_t ctime_ns = (int64_t)st.st_ctime * 1000000000LL;
#else
    struct stat st;
    int rc = follow ? stat(path, &st) : lstat(path, &st);
    if (rc != 0) os_raise_path(path, errno);
    int64_t atime_ns = (int64_t)st.st_atim.tv_sec * 1000000000LL + (int64_t)st.st_atim.tv_nsec;
    int64_t mtime_ns = (int64_t)st.st_mtim.tv_sec * 1000000000LL + (int64_t)st.st_mtim.tv_nsec;
    int64_t ctime_ns = (int64_t)st.st_ctim.tv_sec * 1000000000LL + (int64_t)st.st_ctim.tv_nsec;
#endif
    /* First 10 slots match CPython stat_result integer order; nanosecond fields follow. */
    PyAdamasList* l = pa_list_new(13, 0);
    pa_list_append(l, (int64_t)st.st_mode, 0);
    pa_list_append(l, (int64_t)st.st_ino, 0);
    pa_list_append(l, (int64_t)st.st_dev, 0);
    pa_list_append(l, (int64_t)st.st_nlink, 0);
    pa_list_append(l, (int64_t)st.st_uid, 0);
    pa_list_append(l, (int64_t)st.st_gid, 0);
    pa_list_append(l, (int64_t)st.st_size, 0);
    pa_list_append(l, (int64_t)st.st_atime, 0);
    pa_list_append(l, (int64_t)st.st_mtime, 0);
    pa_list_append(l, (int64_t)st.st_ctime, 0);
    pa_list_append(l, atime_ns, 0);
    pa_list_append(l, mtime_ns, 0);
    pa_list_append(l, ctime_ns, 0);
    return l;
}

PyAdamasList* pa_os_stat(PyAdamasStr* path) { return stat_fill(path->data, 1); }
PyAdamasList* pa_os_lstat(PyAdamasStr* path) { return stat_fill(path->data, 0); }

PyAdamasList* pa_os_disk_usage(PyAdamasStr* path) {
    int64_t t, u, f;
#if defined(_WIN32)
    wchar_t* w = pa_win_path(path->data);
    if (!w) os_raise("disk_usage", errno);
    ULARGE_INTEGER avail, total, total_free;
    BOOL ok = GetDiskFreeSpaceExW(w, &avail, &total, &total_free);
    DWORD e = ok ? 0 : GetLastError();
    free(w);
    if (!ok) os_raise("disk_usage", win_map_last_error(e));
    t = (int64_t)total.QuadPart;
    f = (int64_t)avail.QuadPart;
    u = (int64_t)(total.QuadPart - total_free.QuadPart);
#else
    struct statvfs st;
    if (statvfs(path->data, &st) != 0) os_raise("disk_usage", errno);
    int64_t fr = (int64_t)(st.f_frsize ? st.f_frsize : st.f_bsize);
    t = (int64_t)st.f_blocks * fr;
    f = (int64_t)st.f_bavail * fr;
    u = (int64_t)(st.f_blocks - st.f_bfree) * fr;
#endif
    PyAdamasList* out = pa_list_new(3, 0);
    pa_list_append(out, t, 0);
    pa_list_append(out, u, 0);
    pa_list_append(out, f, 0);
    return out;
}

MARK(pa_os_access);
MARK(pa_os_chdir);
MARK(pa_os_chmod);
MARK(pa_os_close);
MARK(pa_os_disk_usage);
MARK(pa_os_dup);
MARK(pa_os_fdopen);
MARK(pa_os_getcwd);
MARK(pa_os_listdir);
MARK(pa_os_lseek);
MARK(pa_os_lstat);
MARK(pa_os_makedirs);
MARK(pa_os_mkdir);
MARK(pa_os_open);
MARK(pa_os_path_exists);
MARK(pa_os_path_getmtime);
MARK(pa_os_path_getsize);
MARK(pa_os_path_isdir);
MARK(pa_os_path_isfile);
MARK(pa_os_path_islink);
MARK(pa_os_path_samefile);
MARK(pa_os_read);
MARK(pa_os_remove);
MARK(pa_os_rename);
MARK(pa_os_rmdir);
MARK(pa_os_stat);
MARK(pa_os_walk);
MARK(pa_os_write);
