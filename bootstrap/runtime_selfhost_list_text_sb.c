/* String-builder wrappers backed by selfhost leaf kernels (runtime/rt_list_text.c). */
#include "rt_internal.h"
#include <stdint.h>

extern int64_t kernel_rt_sb_grow_cap(int64_t cur_cap, int64_t need_bytes);
extern int64_t kernel_rt_sb_copy_bytes(const uint8_t* src, int64_t n, int64_t off,
                                       uint8_t* dst, int64_t cap);
extern int64_t kernel_rt_sb_delta_pub(int64_t pub, int64_t byte_len);

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

void pa_sb_append(PyAdamasList* sb, PyAdamasStr* s, int64_t unused) {
    (void)unused;
    int64_t need = sb->len + s->len;
    if (__builtin_expect(need > sb->cap * (int64_t)sizeof(int64_t), 0)) {
        list_buf_grow(sb, kernel_rt_sb_grow_cap(sb->cap, need));
    }
    sb->len = kernel_rt_sb_copy_bytes((const uint8_t*)s->data, s->len, sb->len,
                                      (uint8_t*)sb->data, sb->cap * (int64_t)sizeof(int64_t));
    sb->bits_cap += s->pub;
    if (__builtin_expect((((const PyAdamasRc*)s) - 1)->rc != PYADAMAS_RC_IMMORTAL, 0))
        pa_rc_dec(s);
}
MARK(pa_sb_append);

int64_t pa_sb_finish(PyAdamasList* sb) {
    int64_t n = sb->len;
    int64_t pub = sb->bits_cap;
    PyAdamasStr* out = str_alloc_raw(n);
    if (n > 0)
        (void)kernel_rt_sb_copy_bytes((const uint8_t*)sb->data, n, 0, (uint8_t*)out->data, n);
    pa_rc_dec(sb);
    return (int64_t)str_seal_n(out, pub);
}
MARK(pa_sb_finish);

void pa_sb_append2(PyAdamasList* sb, PyAdamasStr* s, int64_t unused) {
    (void)unused;
    int64_t need = sb->len + s->len;
    if (__builtin_expect(need > sb->cap * (int64_t)sizeof(int64_t), 0)) {
        list_buf_grow(sb, kernel_rt_sb_grow_cap(sb->cap, need));
    }
    sb->len = kernel_rt_sb_copy_bytes((const uint8_t*)s->data, s->len, sb->len,
                                      (uint8_t*)sb->data, sb->cap * (int64_t)sizeof(int64_t));
    sb->bits_cap += kernel_rt_sb_delta_pub(s->pub, s->len);
    if (__builtin_expect((((const PyAdamasRc*)s) - 1)->rc != PYADAMAS_RC_IMMORTAL, 0))
        pa_rc_dec(s);
}
MARK(pa_sb_append2);

int64_t pa_sb_finish2(PyAdamasList* sb) {
    int64_t n = sb->len;
    int64_t pub = n + sb->bits_cap;
    PyAdamasStr* out = str_alloc_raw(n);
    if (n > 0)
        (void)kernel_rt_sb_copy_bytes((const uint8_t*)sb->data, n, 0, (uint8_t*)out->data, n);
    pa_rc_dec(sb);
    return (int64_t)str_seal_n(out, pub);
}
MARK(pa_sb_finish2);
