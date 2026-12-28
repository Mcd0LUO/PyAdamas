#ifndef PYADAMAS_RT_SUBPROCESS_PRIVATE_H
#define PYADAMAS_RT_SUBPROCESS_PRIVATE_H

#include "rt_internal.h"

#define PYADAMAS_POPEN_MAGIC 0x504f50454e000001LL /* "POPEN" */

/* Stdio modes: 0=inherit, -1=PIPE, -2=STDOUT (stderr only), -3=DEVNULL. */
#define PYADAMAS_SP_PIPE (-1)
#define PYADAMAS_SP_STDOUT (-2)
#define PYADAMAS_SP_DEVNULL (-3)

struct PyAdamasProc {
    int64_t returncode;
    PyAdamasStr* out; /* owned */
    PyAdamasStr* err; /* owned */
};

struct PyAdamasPopen {
    int64_t magic;
    int64_t pid;
    int64_t status;
    int64_t has_rc;
    int64_t rc;
    int64_t in_fd, out_fd, err_fd; /* set to -1 after ownership moves to file object */
    PyAdamasFile* in_obj;
    PyAdamasFile* out_obj;
    PyAdamasFile* err_obj;
#if defined(_WIN32)
    int64_t hproc; /* process HANDLE; 0 after wait/reap */
#endif
};

/* Packed flags (0=capture_output, 1=text, 2=check, 3=shell) and 3 signed 21-bit stdio modes
   (0=inherit, -1=PIPE, -2=STDOUT for stderr, -3=DEVNULL, >0=parent fd) to fit ABI registers. */
static inline int64_t sp_mode(int64_t modes, int shift) {
    return (int64_t)(((uint64_t)modes << (43 - shift))) >> 43;
}

/* In-place CRLF -> LF normalization for text=True (buf_append keeps trailing NUL). */
static inline void sp_fold_crlf(char* buf, size_t* len) {
    if (!buf || !len || *len == 0) return;
    size_t r = 0, w = 0;
    while (r < *len) {
        if (buf[r] == '\r' && r + 1 < *len && buf[r + 1] == '\n') {
            buf[w++] = '\n';
            r += 2;
        } else {
            buf[w++] = buf[r++];
        }
    }
    *len = w;
    buf[w] = '\0';
}

/* Validate env entry as non-empty NUL-free str key (no "=") and NUL-free str value;
   probe own==2 words before inspecting header kind. Returns zero on error. */
static inline int sp_env_item(PyAdamasDict* env, int64_t i, PyAdamasStr** kp, PyAdamasStr** vp) {
    int64_t kw = pa_dict_key_at(env, i);
    int64_t vw = pa_dict_val_at(env, i);
    PyAdamasStr* k = NULL;
    PyAdamasStr* v = NULL;
    if (!pa_nanbox_is_imm(kw) && pa_unknown_is_heap(kw)) {
        if (pa_nanbox_is_ptr(kw)) kw = pa_nanbox_untag_ptr(kw);
        PyAdamasRc* hk = (PyAdamasRc*)(uintptr_t)kw - 1;
        if (rc_index_has(hk) && hk->kind == PYADAMAS_RC_STR) k = (PyAdamasStr*)(uintptr_t)kw;
    }
    if (!pa_nanbox_is_imm(vw) && pa_unknown_is_heap(vw)) {
        if (pa_nanbox_is_ptr(vw)) vw = pa_nanbox_untag_ptr(vw);
        PyAdamasRc* hv = (PyAdamasRc*)(uintptr_t)vw - 1;
        if (rc_index_has(hv) && hv->kind == PYADAMAS_RC_STR) v = (PyAdamasStr*)(uintptr_t)vw;
    }
    *kp = k;
    *vp = v;
    if (!k || !v || k->len <= 0 || (int64_t)strlen(k->data) != k->len ||
        memchr(k->data, '=', (size_t)k->len) != NULL ||
        (int64_t)strlen(v->data) != v->len)
        return 0;
    return 1;
}

static inline double now_sec(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec + (double)ts.tv_nsec / 1e9;
}

static inline void buf_append(char** buf, size_t* len, size_t* cap, const char* p, size_t n) {
    if (*len + n + 1 > *cap) {
        size_t ncap = *cap ? *cap : 256;
        while (*len + n + 1 > ncap) ncap *= 2;
        char* nb = (char*)realloc(*buf, ncap);
        if (!nb) panic_c("out of memory");
        *buf = nb;
        *cap = ncap;
    }
    memcpy(*buf + *len, p, n);
    *len += n;
    (*buf)[*len] = '\0';
}

#endif
