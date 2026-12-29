/* P3 string/bytes codec wrappers backed by self-hosted leaf kernels.
   Error formatting and non-ASCII encode error ranges fall back to original C. */
#include "rt_internal.h"
#include <string.h>

extern int64_t kernel_rt_codec_is_ascii(const uint8_t* s, int64_t n);
extern int64_t kernel_rt_codec_enc_id(const uint8_t* s, int64_t n);
extern int64_t kernel_rt_codec_latin1_to_utf8(const uint8_t* s, int64_t n,
                                              uint8_t* out, int64_t cap);
extern int64_t kernel_rt_codec_decode_core(const uint8_t* s, int64_t n, int64_t kind,
                                           int64_t mode, uint8_t* out, int64_t cap);

extern __typeof__(pa_bytes_decode) original_pa_bytes_decode;
extern __typeof__(pa_bytes_decode_ex) original_pa_bytes_decode_ex;
extern __typeof__(pa_str_encode_ex) original_pa_str_encode_ex;

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

static inline int codec_err_mode_pilot(PyAdamasStr* err) {
    if (!err) return 0;
    if (err->len == 6 && !memcmp(err->data, "strict", 6)) return 0;
    if (err->len == 7 && !memcmp(err->data, "replace", 7)) return 1;
    if (err->len == 6 && !memcmp(err->data, "ignore", 6)) return 2;
    return 3;
}

static inline __attribute__((always_inline))
PyAdamasStr* codec_decode_pilot(PyAdamasStr* s, PyAdamasStr* enc, PyAdamasStr* err,
                                PyAdamasStr* (*fallback)(void)) {
    (void)fallback;
    if (!s || s->len == 0) return str_new("", 0);
    int64_t kind = enc ? kernel_rt_codec_enc_id((const uint8_t*)enc->data, enc->len) : 1;
    if (kind == 0) return NULL;
    const uint8_t* src = (const uint8_t*)s->data;
    if (kernel_rt_codec_is_ascii(src, s->len)) {
        pa_rc_inc(s);
        return s;
    }
    if (kind == 3) {
        int64_t need = kernel_rt_codec_latin1_to_utf8(src, s->len, NULL, -1);
        if (need < 0) panic_c("invalid latin1 decode length");
        PyAdamasStr* out = str_alloc_raw(need);
        int64_t wrote = kernel_rt_codec_latin1_to_utf8(src, s->len, (uint8_t*)out->data, need);
        if (wrote != need) panic_c("invalid latin1 decode output");
        ((char*)out->data)[wrote] = '\0';
        out->len = wrote;
        return str_seal_n(out, s->len);
    }
    int64_t mode = codec_err_mode_pilot(err);
    int64_t need = kernel_rt_codec_decode_core(src, s->len, kind, mode, NULL, -1);
    if (need < 0) return NULL;
    PyAdamasStr* out = str_alloc_raw(need);
    int64_t wrote = kernel_rt_codec_decode_core(src, s->len, kind, mode, (uint8_t*)out->data, need);
    if (wrote != need) panic_c("invalid codec decode output");
    ((char*)out->data)[wrote] = '\0';
    out->len = wrote;
    return str_seal_n(out, str_count_cp(out->data, wrote));
}

PyAdamasStr* pa_bytes_decode_ex(PyAdamasStr* s, PyAdamasStr* enc, PyAdamasStr* err) {
    PyAdamasStr* r = codec_decode_pilot(s, enc, err, NULL);
    return r ? r : original_pa_bytes_decode_ex(s, enc, err);
}
MARK(pa_bytes_decode_ex);

PyAdamasStr* pa_bytes_decode(PyAdamasStr* s) {
    PyAdamasStr* r = codec_decode_pilot(s, NULL, NULL, NULL);
    return r ? r : original_pa_bytes_decode(s);
}
MARK(pa_bytes_decode);

PyAdamasStr* pa_str_encode_ex(PyAdamasStr* s, PyAdamasStr* enc, PyAdamasStr* err) {
    int64_t kind = enc ? kernel_rt_codec_enc_id((const uint8_t*)enc->data, enc->len) : 1;
    if (kind == 0) return original_pa_str_encode_ex(s, enc, err);
    if (!s) return str_new_bytes("", 0);
    if (kind == 1) return pa_str_encode(s);
    if (kernel_rt_codec_is_ascii((const uint8_t*)s->data, s->len))
        return str_new_bytes(s->data, s->len);
    return original_pa_str_encode_ex(s, enc, err);
}
MARK(pa_str_encode_ex);
