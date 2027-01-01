/* stdlib/tempfile_glue.c -- exclusive-creation primitive for tempfile.
 *
 * mkstemp semantics: O_CREAT|O_EXCL|O_RDWR, 0600, returns the fd on success (the
 * caller owns it) and a normalized negative code on failure (same convention as
 * shutil_glue.c). The Python side retries in a loop on EEXIST and assembles
 * random names (same as CPython's _get_candidate_names).
 */
#include <stdint.h>
#include <errno.h>
#include <string.h>
#include <fcntl.h>
#include <unistd.h>
#include <sys/stat.h>
#if defined(_WIN32)
#include <windows.h>
#include <direct.h>
#include <io.h>
#include <stdlib.h>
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

int64_t pa_tempfile_open_excl(const char* path) {
#if defined(_WIN32)
    if (!path) return norm_err(EINVAL);
    size_t cap = strlen(path) + 1;
    wchar_t* w = (wchar_t*)malloc(cap * sizeof(wchar_t));
    if (!w) return norm_err(ENOMEM);
    if (!MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, path, -1, w, (int)cap)) {
        free(w);
        return norm_err(EILSEQ);
    }
    int fd = _wopen(w, _O_CREAT | _O_EXCL | _O_RDWR | _O_BINARY, _S_IREAD | _S_IWRITE);
    int err = errno;
    free(w);
    if (fd < 0) return norm_err(err);
    return (int64_t)fd;
#else
    int fd = open(path, O_CREAT | O_EXCL | O_RDWR, 0600);
    if (fd < 0) return norm_err(errno);
    return (int64_t)fd;
#endif
}

int64_t pa_tempfile_mkdir_excl(const char* path) {
#if defined(_WIN32)
    if (!path) return norm_err(EINVAL);
    size_t cap = strlen(path) + 1;
    wchar_t* w = (wchar_t*)malloc(cap * sizeof(wchar_t));
    if (!w) return norm_err(ENOMEM);
    if (!MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, path, -1, w, (int)cap)) {
        free(w);
        return norm_err(EILSEQ);
    }
    int rc = _wmkdir(w);
    int err = errno;
    free(w);
    if (rc != 0) return norm_err(err);
    return 0;
#else
    if (mkdir(path, 0700) != 0) return norm_err(errno);
    return 0;
#endif
}

const char* pa_tempfile_strerror(int64_t code) {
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
