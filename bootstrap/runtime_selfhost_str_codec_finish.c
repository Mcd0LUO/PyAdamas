/* Remaining codec wrappers closing runtime/rt_str_codec.c (5/5 exports). */
#include "rt_internal.h"
#include <stdint.h>
#include <stdio.h>

extern int64_t kernel_rt_codec_arg_tname(int64_t tc, int64_t is_str, int64_t is_none,
                                         int64_t any_type);

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

PyAdamasStr* pa_str_encode(PyAdamasStr* s) {
    if (!s) return str_new_bytes("", 0);
    if (s->pub == s->len) {
        pa_rc_inc(s);
        return s;
    }
    return str_new_bytes(s->data, s->len);
}
MARK(pa_str_encode);

PyAdamasStr* pa_codec_arg_str(int64_t v, int64_t tc, int64_t which, int64_t fn_kind) {
    if (tc == 1) return (PyAdamasStr*)(uintptr_t)v;
    int64_t is_str = 0;
    if (tc == 0) {
        is_str = pa_any_is_str(v);
        if (is_str) {
            int64_t w = v;
            if (pa_nanbox_is_ptr(w)) w = pa_nanbox_untag_ptr(w);
            return (PyAdamasStr*)(uintptr_t)w;
        }
    }
    int64_t is_none = 0;
    int64_t any_type = 0;
    if (tc == 0) {
        is_none = (!v || pa_any_is_none(v)) ? 1 : 0;
        if (!is_none) any_type = pa_any_type(v, PA_TAG_UNK);
    }
    int64_t id = kernel_rt_codec_arg_tname(tc, is_str, is_none, any_type);
    static const char* const names[11] = {
        "str", "None", "bool", "int", "float", "bytes",
        "list", "dict", "tuple", "set", "object"
    };
    if (id < 0 || id > 10) id = 10;
    const char* fname = (fn_kind == 0) ? "decode" : (fn_kind == 1) ? "encode" : "bytes";
    const char* aname = (which == 0) ? "encoding" : "errors";
    char buf[160];
    snprintf(buf, sizeof buf, "%s() argument '%s' must be str, not %s",
             fname, aname, names[id]);
    pa_raise_c("TypeError", buf);
}
MARK(pa_codec_arg_str);
