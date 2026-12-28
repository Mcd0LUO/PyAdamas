/* stdlib/shutil_glue.c -- C glue for shutil's stat/utime/symlink needs.
 *
 * The native os surface has no stat/utime/symlink/readlink, but shutil's
 * copymode/copystat/copy2/move/rmtree/copytree need them. Following the same
 * approach as gzip_glue.c: the C side only performs the system calls and
 * normalizes errors into negative codes, which the Python side maps to exception
 * types.
 *
 * Normalized error codes (stable across platforms, no raw errno exposed):
 *   -1 ENOENT  -2 EEXIST  -3 EACCES/EPERM  -4 ENOTDIR  -5 EISDIR
 *   -6 EXDEV   -7 ENOTEMPTY  -8 EINVAL  -9 other
 */
#include <stdint.h>
#include <errno.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <unistd.h>
#include <fcntl.h>
#if defined(_WIN32)
#include <windows.h>
#include <winioctl.h>
#include <limits.h>
#include <stdlib.h>
#include <wchar.h>
#endif

static int64_t norm_err(int e) {
    switch (e) {
        case ENOENT: return -1;
        case EEXIST: return -2;
        case EACCES:
        case EPERM: return -3;
        case ENOTDIR: return -4;
        case EISDIR: return -5;
        case EXDEV: return -6;
        case ENOTEMPTY: return -7;
        case EINVAL: return -8;
        default: return -9;
    }
}

#if defined(_WIN32)
static wchar_t* shutil_win_wide(const char* path) {
    if (!path) { errno = EINVAL; return NULL; }
    size_t cap = strlen(path) + 1;
    wchar_t* w = (wchar_t*)malloc(cap * sizeof(wchar_t));
    if (!w) { errno = ENOMEM; return NULL; }
    if (!MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, path, -1, w, (int)cap)) {
        free(w);
        errno = EILSEQ;
        return NULL;
    }
    return w;
}

static void shutil_ft_to_unix(FILETIME ft, int64_t* sec, int64_t* nsec) {
    ULARGE_INTEGER u;
    u.LowPart = ft.dwLowDateTime;
    u.HighPart = ft.dwHighDateTime;
    if (u.QuadPart < 116444736000000000ULL) {
        *sec = 0;
        *nsec = 0;
        return;
    }
    uint64_t v = u.QuadPart - 116444736000000000ULL;
    *sec = (int64_t)(v / 10000000ULL);
    *nsec = (int64_t)((v % 10000000ULL) * 100ULL);
}

static FILETIME shutil_unix_to_ft(int64_t sec, int64_t nsec) {
    ULARGE_INTEGER u;
    u.QuadPart = (uint64_t)sec * 10000000ULL + (uint64_t)(nsec / 100) + 116444736000000000ULL;
    FILETIME ft;
    ft.dwLowDateTime = u.LowPart;
    ft.dwHighDateTime = u.HighPart;
    return ft;
}

int64_t pa_shutil_stat(const char* path, int64_t follow, int64_t* out) {
    (void)follow;
    wchar_t* w = shutil_win_wide(path);
    if (!w) return norm_err(errno);
    struct _stat64 st;
    int rc = _wstat64(w, &st);
    int err = errno;
    WIN32_FILE_ATTRIBUTE_DATA fad;
    BOOL has_fad = GetFileAttributesExW(w, GetFileExInfoStandard, &fad);
    free(w);
    if (rc != 0) return norm_err(err);
    out[0] = (int64_t)st.st_mode;
    if (has_fad) {
        shutil_ft_to_unix(fad.ftLastWriteTime, &out[1], &out[2]);
        shutil_ft_to_unix(fad.ftLastAccessTime, &out[3], &out[4]);
    } else {
        out[1] = (int64_t)st.st_mtime;
        out[2] = 0;
        out[3] = (int64_t)st.st_atime;
        out[4] = 0;
    }
    out[5] = (int64_t)st.st_size;
    int64_t kind = 0;
    if (S_ISREG(st.st_mode)) kind |= 1;
    if (S_ISDIR(st.st_mode)) kind |= 2;
    if (has_fad && (fad.dwFileAttributes & FILE_ATTRIBUTE_REPARSE_POINT)) kind |= 4;
    out[6] = kind;
    return 0;
}

int64_t pa_shutil_utime(const char* path, int64_t at_sec, int64_t at_nsec,
                        int64_t mt_sec, int64_t mt_nsec, int64_t follow) {
    wchar_t* w = shutil_win_wide(path);
    if (!w) return norm_err(errno);
    DWORD flags = FILE_FLAG_BACKUP_SEMANTICS | (follow ? 0 : FILE_FLAG_OPEN_REPARSE_POINT);
    HANDLE h = CreateFileW(w, FILE_WRITE_ATTRIBUTES,
                           FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
                           NULL, OPEN_EXISTING, flags, NULL);
    DWORD gle = (h == INVALID_HANDLE_VALUE) ? GetLastError() : 0;
    free(w);
    if (h == INVALID_HANDLE_VALUE) {
        if (gle == ERROR_FILE_NOT_FOUND || gle == ERROR_PATH_NOT_FOUND) return -1;
        if (gle == ERROR_ACCESS_DENIED) return -3;
        return -9;
    }
    FILETIME at = shutil_unix_to_ft(at_sec, at_nsec);
    FILETIME mt = shutil_unix_to_ft(mt_sec, mt_nsec);
    BOOL ok = SetFileTime(h, NULL, &at, &mt);
    CloseHandle(h);
    return ok ? 0 : -9;
}

int64_t pa_shutil_readlink(const char* path, char* buf, int64_t cap) {
    if (cap < 1 || cap > INT_MAX) return -8;
    wchar_t* w = shutil_win_wide(path);
    if (!w) return norm_err(errno);
    HANDLE h = CreateFileW(w, 0, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
                           NULL, OPEN_EXISTING, FILE_FLAG_OPEN_REPARSE_POINT | FILE_FLAG_BACKUP_SEMANTICS, NULL);
    free(w);
    if (h == INVALID_HANDLE_VALUE) return -9;
    // FSCTL_GET_REPARSE_POINT returns offsets in bytes relative to PathBuffer.
    union { DWORD tag; BYTE bytes[MAXIMUM_REPARSE_DATA_BUFFER_SIZE]; } data;
    DWORD used = 0;
    BOOL ok = DeviceIoControl(h, FSCTL_GET_REPARSE_POINT, NULL, 0, data.bytes, sizeof(data), &used, NULL);
    CloseHandle(h);
    if (!ok || used < 20 || data.tag != IO_REPARSE_TAG_SYMLINK) return -8;
    WORD start, size;
    memcpy(&start, data.bytes + 12, sizeof(start));
    memcpy(&size, data.bytes + 14, sizeof(size));
    if ((start | size) & 1 || !size || 20u + start + size > used) return -8;
    int len = WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, (WCHAR*)(data.bytes + 20 + start),
                                  size / 2, buf, (int)cap - 1, NULL, NULL);
    if (!len) return GetLastError() == ERROR_INSUFFICIENT_BUFFER ? -1 : -9;
    if (len >= cap) return -1;
    buf[len] = 0;
    return len;
}

int64_t pa_shutil_symlink(const char* target, const char* linkpath) {
    wchar_t* t = shutil_win_wide(target);
    wchar_t* p = shutil_win_wide(linkpath);
    if (!t || !p) { free(t); free(p); return -9; }
    for (wchar_t* c = t; *c; ++c) if (*c == L'/') *c = L'\\';
    for (wchar_t* c = p; *c; ++c) if (*c == L'/') *c = L'\\';
    DWORD attrs;
    // Resolve a relative target against the link directory, not the process cwd.
    wchar_t* slash = wcsrchr(p, L'\\');
    if (slash && t[0] != L'\\' && !(t[0] && t[1] == L':')) {
        size_t prefix = (size_t)(slash - p + 1);
        wchar_t* path = malloc((prefix + wcslen(t) + 1) * sizeof(wchar_t));
        if (!path) { free(t); free(p); return -9; }
        wmemcpy(path, p, prefix);
        wcscpy(path + prefix, t);
        attrs = GetFileAttributesW(path);
        free(path);
    } else attrs = GetFileAttributesW(t);
    DWORD flags = attrs != INVALID_FILE_ATTRIBUTES && (attrs & FILE_ATTRIBUTE_DIRECTORY) ? 1u : 0u;
    BOOL ok = CreateSymbolicLinkW(p, t, flags | 2u);
    if (!ok && GetLastError() == ERROR_INVALID_PARAMETER) ok = CreateSymbolicLinkW(p, t, flags);
    DWORD err = ok ? 0 : GetLastError();
    free(t); free(p);
    if (ok) return 0;
    if (err == ERROR_ALREADY_EXISTS) return -2;
    return err == ERROR_PRIVILEGE_NOT_HELD || err == ERROR_ACCESS_DENIED ? -3 : -9;
}
#else
/* stat/lstat information written into out[7]:
 *   [0] mode  [1] mtime_sec  [2] mtime_nsec  [3] atime_sec  [4] atime_nsec
 *   [5] size  [6] kind bit mask (1=regular 2=dir 4=symlink)
 * follow=0 uses lstat. Returns 0 on success, a normalized negative code on
 * failure. */
int64_t pa_shutil_stat(const char* path, int64_t follow, int64_t* out) {
    struct stat st;
    int rc = follow ? stat(path, &st) : lstat(path, &st);
    if (rc != 0) return norm_err(errno);
    out[0] = (int64_t)st.st_mode;
    out[1] = (int64_t)st.st_mtim.tv_sec;
    out[2] = (int64_t)st.st_mtim.tv_nsec;
    out[3] = (int64_t)st.st_atim.tv_sec;
    out[4] = (int64_t)st.st_atim.tv_nsec;
    out[5] = (int64_t)st.st_size;
    int64_t kind = 0;
    if (S_ISREG(st.st_mode)) kind |= 1;
    if (S_ISDIR(st.st_mode)) kind |= 2;
    if (S_ISLNK(st.st_mode)) kind |= 4;
    out[6] = kind;
    return 0;
}

/* utimensat: atime/mtime written back from sec+nsec. follow=0 does not follow
 * symbolic links. */
int64_t pa_shutil_utime(const char* path, int64_t at_sec, int64_t at_nsec,
                        int64_t mt_sec, int64_t mt_nsec, int64_t follow) {
    struct timespec ts[2];
    ts[0].tv_sec = (time_t)at_sec;
    ts[0].tv_nsec = (long)at_nsec;
    ts[1].tv_sec = (time_t)mt_sec;
    ts[1].tv_nsec = (long)mt_nsec;
    if (utimensat(AT_FDCWD, path, ts, follow ? 0 : AT_SYMLINK_NOFOLLOW) != 0)
        return norm_err(errno);
    return 0;
}

/* readlink: returns the length on success (buf is NUL-terminated); -1 when the
 * buffer is too small; a negative code on failure. */
int64_t pa_shutil_readlink(const char* path, char* buf, int64_t cap) {
    ssize_t n = readlink(path, buf, (size_t)cap);
    if (n < 0) return norm_err(errno);
    if (n >= cap) return -1;
    buf[n] = 0;
    return (int64_t)n;
}

int64_t pa_shutil_symlink(const char* target, const char* linkpath) {
    if (symlink(target, linkpath) != 0) return norm_err(errno);
    return 0;
}
#endif

/* Error code -> message text (strerror's static buffer; the caller copies it out
 * immediately). */
const char* pa_shutil_strerror(int64_t code) {
    int e = EINVAL;
    switch (code) {
        case -1: e = ENOENT; break;
        case -2: e = EEXIST; break;
        case -3: e = EACCES; break;
        case -4: e = ENOTDIR; break;
        case -5: e = EISDIR; break;
        case -6: e = EXDEV; break;
        case -7: e = ENOTEMPTY; break;
        case -8: e = EINVAL; break;
        default: break;
    }
    return strerror(e);
}
