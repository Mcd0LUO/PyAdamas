// RC-managed contiguous scalar buffer for passing ptr[T] directly to C.
// Layout: RC header followed by PyAdamasBuffer; data is freed in dtor.
// No heap out-edges (scalar elements only), so GC treats it as a leaf.
#include "rt_internal.h"

#include <stdlib.h>
#include <string.h>

#define PYADAMAS_BUFFER_MAGIC 0x4255464600000001LL

typedef struct {
    int64_t magic;
    void* data;
    int64_t len;       // element count
    int64_t elem_kind; // 0=int64/float64 (8B), 1=int32, 2=float32
} PyAdamasBuffer;

static int64_t elem_size(int64_t kind) {
    switch (kind) {
        case 1: return 4;
        case 2: return 4;
        default: return 8;
    }
}

void buffer_destroy(void* p) {
    PyAdamasBuffer* b = (PyAdamasBuffer*)p;
    if (b->data) free(b->data);
    b->data = NULL;
    b->len = 0;
}

void* pa_buffer_new(int64_t n, int64_t elem_kind) {
    if (n < 0) panic_c("negative buffer size");
    int64_t es = elem_size(elem_kind);
    PyAdamasBuffer* b = (PyAdamasBuffer*)rc_alloc(
        (int64_t)sizeof(PyAdamasBuffer), buffer_destroy, NULL, PYADAMAS_RC_BUFFER);
    b->magic = PYADAMAS_BUFFER_MAGIC;
    b->len = n;
    b->elem_kind = elem_kind;
    // Zero-initialize via calloc so C callers never observe uninitialized memory.
    b->data = calloc((size_t)(n > 0 ? n : 1), (size_t)es);
    if (!b->data) panic_c("buffer allocation failed");
    return b;
}

void pa_buffer_release_data(void* p) {
    PyAdamasBuffer* b = (PyAdamasBuffer*)p;
    if (b && b->magic == PYADAMAS_BUFFER_MAGIC && b->data) {
        free(b->data);
        b->data = NULL;
    }
}

void* pa_buffer_data(void* p) {
    PyAdamasBuffer* b = (PyAdamasBuffer*)p;
    if (!b || b->magic != PYADAMAS_BUFFER_MAGIC) return NULL;
    return b->data;
}

int64_t pa_buffer_len(void* p) {
    PyAdamasBuffer* b = (PyAdamasBuffer*)p;
    if (!b || b->magic != PYADAMAS_BUFFER_MAGIC) return 0;
    return b->len;
}

/* Element-indexed read/write; panics on out-of-bounds like list. */
static PyAdamasBuffer* buf_checked(void* p, int64_t i) {
    PyAdamasBuffer* b = (PyAdamasBuffer*)p;
    if (!b || b->magic != PYADAMAS_BUFFER_MAGIC) panic_c("not a buffer");
    if (i < 0) i += b->len;
    if (i < 0 || i >= b->len) panic_c("buffer index out of range");
    return b;
}

int64_t pa_buffer_get_i64(void* p, int64_t i) {
    PyAdamasBuffer* b = buf_checked(p, i);
    if (i < 0) i += b->len;
    if (b->elem_kind == 1) return (int64_t)((int32_t*)b->data)[i];
    if (b->elem_kind == 2) {
        float f = ((float*)b->data)[i];
        double d = (double)f;
        int64_t r;
        memcpy(&r, &d, sizeof r);
        return r;
    }
    return ((int64_t*)b->data)[i];
}

void pa_buffer_set_i64(void* p, int64_t i, int64_t v) {
    PyAdamasBuffer* b = buf_checked(p, i);
    if (i < 0) i += b->len;
    if (b->elem_kind == 1) { ((int32_t*)b->data)[i] = (int32_t)v; return; }
    if (b->elem_kind == 2) { double d; memcpy(&d, &v, sizeof d); ((float*)b->data)[i] = (float)d; return; }
    ((int64_t*)b->data)[i] = v;
}

double pa_buffer_get_f64(void* p, int64_t i) {
    PyAdamasBuffer* b = buf_checked(p, i);
    if (i < 0) i += b->len;
    if (b->elem_kind == 2) return (double)((float*)b->data)[i];
    if (b->elem_kind == 1) return (double)((int32_t*)b->data)[i];
    double d;
    memcpy(&d, &((int64_t*)b->data)[i], sizeof d);
    return d;
}

void pa_buffer_set_f64(void* p, int64_t i, double v) {
    PyAdamasBuffer* b = buf_checked(p, i);
    if (i < 0) i += b->len;
    if (b->elem_kind == 2) { ((float*)b->data)[i] = (float)v; return; }
    if (b->elem_kind == 1) { ((int32_t*)b->data)[i] = (int32_t)v; return; }
    memcpy(&((int64_t*)b->data)[i], &v, sizeof v);
}

int64_t pa_buffer_elem_kind(void* p) {
    PyAdamasBuffer* b = (PyAdamasBuffer*)p;
    return (b && b->magic == PYADAMAS_BUFFER_MAGIC) ? b->elem_kind : 0;
}
