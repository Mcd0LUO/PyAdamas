/* PEP 750 Template/Interpolation wrappers closing runtime/rt_templ.c (10/10). */
#include "rt_internal.h"
#include <stdint.h>
#include <string.h>

typedef struct {
    int64_t strings;
    int64_t interps;
} PilotTemplate;

typedef struct {
    int64_t value;
    int64_t expr;
    int64_t conv;
    int64_t fmt;
} PilotInterp;

extern void template_destroy(void* p);
extern void interp_destroy(void* p);
extern int64_t kernel_rt_templ_write_u64(uint64_t v, uint8_t* out, int64_t cap);

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

static inline int64_t tp_own_ref(int64_t v) {
    if (v) pa_rc_inc((void*)(uintptr_t)v);
    return v;
}

int64_t pa_template_new(int64_t strings, int64_t interps) {
    PilotTemplate* t = (PilotTemplate*)rc_alloc((int64_t)sizeof(PilotTemplate),
                                               template_destroy, NULL, PYADAMAS_RC_OBJ_TEMPLATE);
    t->strings = strings;
    t->interps = interps;
    pa_rc_inc((void*)(uintptr_t)strings);
    pa_rc_inc((void*)(uintptr_t)interps);
    return (int64_t)(uintptr_t)t;
}
MARK(pa_template_new);

int64_t pa_interp_new(int64_t value, int64_t expr, int64_t conv, int64_t fmt) {
    PilotInterp* i = (PilotInterp*)rc_alloc((int64_t)sizeof(PilotInterp),
                                            interp_destroy, NULL, PYADAMAS_RC_OBJ_INTERP);
    i->value = value;
    i->expr = expr;
    i->conv = conv;
    i->fmt = fmt;
    pa_rc_inc((void*)(uintptr_t)expr);
    pa_rc_inc((void*)(uintptr_t)conv);
    pa_rc_inc((void*)(uintptr_t)fmt);
    return (int64_t)(uintptr_t)i;
}
MARK(pa_interp_new);

int64_t pa_template_strings(int64_t t) {
    return tp_own_ref(((PilotTemplate*)(uintptr_t)t)->strings);
}
MARK(pa_template_strings);

int64_t pa_template_interps(int64_t t) {
    return tp_own_ref(((PilotTemplate*)(uintptr_t)t)->interps);
}
MARK(pa_template_interps);

int64_t pa_template_values(int64_t t) {
    PilotTemplate* tp = (PilotTemplate*)(uintptr_t)t;
    PyAdamasList* src = (PyAdamasList*)(uintptr_t)tp->interps;
    int64_t n = src ? src->len : 0;
    PyAdamasList* out = pa_list_new(n, 2);
    for (int64_t k = 0; k < n; ++k) {
        PilotInterp* ip = (PilotInterp*)(uintptr_t)src->data[k];
        pa_list_append(out, ip->value, 2);
    }
    return (int64_t)(uintptr_t)out;
}
MARK(pa_template_values);

int64_t pa_interp_value(int64_t i) { return ((PilotInterp*)(uintptr_t)i)->value; }
MARK(pa_interp_value);

int64_t pa_interp_expr(int64_t i) { return tp_own_ref(((PilotInterp*)(uintptr_t)i)->expr); }
MARK(pa_interp_expr);

int64_t pa_interp_conv(int64_t i) { return tp_own_ref(((PilotInterp*)(uintptr_t)i)->conv); }
MARK(pa_interp_conv);

int64_t pa_interp_fmt(int64_t i) { return tp_own_ref(((PilotInterp*)(uintptr_t)i)->fmt); }
MARK(pa_interp_fmt);

int64_t pa_template_repr(int64_t t) {
    PilotTemplate* tp = (PilotTemplate*)(uintptr_t)t;
    PyAdamasList* ss = (PyAdamasList*)(uintptr_t)tp->strings;
    PyAdamasList* is = (PyAdamasList*)(uintptr_t)tp->interps;
    char buf[96];
    const char* p1 = "Template(strings=";
    const char* p2 = ", interpolations=";
    size_t l1 = strlen(p1), l2 = strlen(p2);
    memcpy(buf, p1, l1);
    int64_t k = (int64_t)l1;
    k += kernel_rt_templ_write_u64((uint64_t)(ss ? ss->len : 0), (uint8_t*)buf + k, 24);
    memcpy(buf + k, p2, l2);
    k += (int64_t)l2;
    k += kernel_rt_templ_write_u64((uint64_t)(is ? is->len : 0), (uint8_t*)buf + k, 24);
    buf[k++] = ')';
    buf[k] = '\0';
    return (int64_t)(uintptr_t)str_new(buf, k);
}
MARK(pa_template_repr);
