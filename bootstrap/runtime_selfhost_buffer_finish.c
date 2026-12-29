/* Remaining buffer wrappers closing runtime/rt_buffer.c (9/9 exports). */
#include "rt_internal.h"
#include <stdint.h>
#include <stdlib.h>

#define PYADAMAS_BUFFER_MAGIC 0x4255464600000001LL

typedef struct {
    int64_t magic;
    void* data;
    int64_t len;
    int64_t elem_kind;
} PilotBuffer;

extern void buffer_destroy(void* p);
extern int64_t kernel_rt_buffer_elem_size(int64_t kind);

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

void* pa_buffer_new(int64_t n, int64_t elem_kind) {
    if (n < 0) panic_c("negative buffer size");
    int64_t es = kernel_rt_buffer_elem_size(elem_kind);
    PilotBuffer* b = (PilotBuffer*)rc_alloc((int64_t)sizeof(PilotBuffer),
                                            buffer_destroy, NULL, PYADAMAS_RC_BUFFER);
    b->magic = PYADAMAS_BUFFER_MAGIC;
    b->len = n;
    b->elem_kind = elem_kind;
    b->data = calloc((size_t)(n > 0 ? n : 1), (size_t)es);
    if (!b->data) panic_c("buffer allocation failed");
    return b;
}
MARK(pa_buffer_new);

void pa_buffer_release_data(void* p) {
    PilotBuffer* b = (PilotBuffer*)p;
    if (b && b->magic == PYADAMAS_BUFFER_MAGIC && b->data) {
        free(b->data);
        b->data = NULL;
    }
}
MARK(pa_buffer_release_data);

void* pa_buffer_data(void* p) {
    PilotBuffer* b = (PilotBuffer*)p;
    return (b && b->magic == PYADAMAS_BUFFER_MAGIC) ? b->data : NULL;
}
MARK(pa_buffer_data);

int64_t pa_buffer_len(void* p) {
    PilotBuffer* b = (PilotBuffer*)p;
    return (b && b->magic == PYADAMAS_BUFFER_MAGIC) ? b->len : 0;
}
MARK(pa_buffer_len);

int64_t pa_buffer_elem_kind(void* p) {
    PilotBuffer* b = (PilotBuffer*)p;
    return (b && b->magic == PYADAMAS_BUFFER_MAGIC) ? b->elem_kind : 0;
}
MARK(pa_buffer_elem_kind);
