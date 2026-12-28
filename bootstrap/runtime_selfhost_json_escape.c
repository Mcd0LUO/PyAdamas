/* P2-07: opt-in JSON string escape helper matching jb_str in rt_json_writer.c.
   jb_str is static inside rt_json_writer.c, so this bridge exposes a standalone
   helper symbol without altering default pa_json_dumps exports or behavior. */
#include "rt_internal.h"

typedef const uint8_t* Bytes;
extern int64_t kernel_rt_json_escape(Bytes src, int64_t n, int64_t ensure_ascii,
                                     uint8_t* out, int64_t capacity);

PyAdamasStr* pilot_json_escape_str(PyAdamasStr* s, int64_t ensure_ascii) {
    Bytes src = (Bytes)(s && s->data ? s->data : "");
    int64_t n = s ? s->len : 0;
    int64_t need = kernel_rt_json_escape(src, n, ensure_ascii, NULL, -1);
    if (need < 2) panic_c("invalid json escape length");
    PyAdamasStr* out = str_alloc_raw(need);
    int64_t wrote = kernel_rt_json_escape(src, n, ensure_ascii, (uint8_t*)out->data, need);
    if (wrote != need || out->data[need] != 0) panic_c("invalid json escape output");
    return str_seal(out);
}
