/* Batch C: regex escape and Match object accessors backed by leaf kernels.
   Matches runtime/rt_re.c (pa_re_escape) and runtime/rt_re_match.c. */
#include "rt_re_match.h"
#include <string.h>

extern int64_t kernel_rt_re_escape(const uint8_t* src, int64_t n, uint8_t* out, int64_t cap);
extern int64_t kernel_rt_re_count_cp(const uint8_t* s, int64_t n, int64_t off);
extern int64_t kernel_rt_re_group_bounds(const int64_t* caps, int64_t ngroups, int64_t idx,
                                         int64_t* out, int64_t cap);
extern int64_t kernel_rt_re_name_eq(const uint8_t* a, int64_t an, const uint8_t* b, int64_t bn);

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

int64_t pa_re_escape(PyAdamasStr* s) {
    const uint8_t* src = (const uint8_t*)(s && s->data ? s->data : "");
    int64_t n = s ? s->len : 0;
    int64_t need = kernel_rt_re_escape(src, n, NULL, -1);
    if (need < 0) panic_c("invalid re escape length");
    PyAdamasStr* out = str_alloc_raw(need);
    int64_t wrote = kernel_rt_re_escape(src, n, (uint8_t*)out->data, need);
    if (wrote != need) panic_c("invalid re escape output");
    ((char*)out->data)[wrote] = '\0';
    return (int64_t)str_seal(out);
}
MARK(pa_re_escape);

static inline __attribute__((always_inline))
PyAdamasStr* re_group_str(PyAdamasMatch* m, int64_t n) {
    if (!m) return str_new("", 0);
    int64_t span[2];
    if (!kernel_rt_re_group_bounds(m->caps, m->ngroups, n, span, 2))
        return str_new("", 0);
    return str_new(m->text->data + span[0], span[1] - span[0]);
}

static inline __attribute__((always_inline))
int64_t re_byte_to_char(PyAdamasStr* text, int64_t off) {
    if (off < 0) return off;
    if (!text) return 0;
    if (text->pub == text->len) return off > text->len ? text->len : off;
    return kernel_rt_re_count_cp((const uint8_t*)text->data, text->len, off);
}

static inline __attribute__((always_inline))
int64_t re_group_start(PyAdamasMatch* m, int64_t n) {
    if (!m) return -1;
    int64_t span[2];
    if (n < 0 || n > m->ngroups) return -1;
    (void)kernel_rt_re_group_bounds(m->caps, m->ngroups, n, span, 2);
    return re_byte_to_char(m->text, span[0]);
}

static inline __attribute__((always_inline))
int64_t re_group_end(PyAdamasMatch* m, int64_t n) {
    if (!m) return -1;
    int64_t span[2];
    if (n < 0 || n > m->ngroups) return -1;
    (void)kernel_rt_re_group_bounds(m->caps, m->ngroups, n, span, 2);
    return re_byte_to_char(m->text, span[1]);
}

int64_t pa_re_group(PyAdamasMatch* m, int64_t n) {
    return (int64_t)re_group_str(m, n);
}
MARK(pa_re_group);

int64_t pa_re_group_str(PyAdamasMatch* m, PyAdamasStr* name) {
    if (m) {
        for (int i = 0; i < m->nnames; ++i) {
            int64_t kn = (int64_t)strlen(m->names[i].name);
            if (kernel_rt_re_name_eq((const uint8_t*)m->names[i].name, kn,
                                     (const uint8_t*)name->data, name->len))
                return (int64_t)re_group_str(m, m->names[i].group);
        }
    }
    pa_raise_c("IndexError", "no such group");
    return (int64_t)str_new("", 0);
}
MARK(pa_re_group_str);

int64_t pa_re_groups(PyAdamasMatch* m) {
    PyAdamasList* out = pa_list_new(0, 1);
    pa_gc_pin(out);
    if (m) {
        for (int64_t i = 1; i <= m->ngroups; ++i) {
            PyAdamasStr* s = re_group_str(m, i);
            pa_list_append(out, (int64_t)s, 2);
        }
    }
    pa_gc_unpin(out);
    return (int64_t)out;
}
MARK(pa_re_groups);

int64_t pa_re_groupdict(PyAdamasMatch* m) {
    PyAdamasDict* d = pa_dict_new(1, 1, 1, -1, -1);
    pa_gc_pin(d);
    if (m) {
        for (int i = 0; i < m->nnames; ++i) {
            PyAdamasStr* k = str_new(m->names[i].name, (int64_t)strlen(m->names[i].name));
            pa_gc_pin(k);
            PyAdamasStr* v = re_group_str(m, m->names[i].group);
            pa_dict_set(d, (int64_t)k, (int64_t)v);
            pa_gc_unpin(k);
        }
    }
    pa_gc_unpin(d);
    return (int64_t)d;
}
MARK(pa_re_groupdict);

static inline int64_t re_lastindex_val(PyAdamasMatch* m) {
    return m ? m->caps[capture_words(m->ngroups) - 1] : -1;
}

int64_t pa_re_lastindex(PyAdamasMatch* m) {
    int64_t last = re_lastindex_val(m);
    return last > 0 ? last : pa_dyn_none();
}
MARK(pa_re_lastindex);

int64_t pa_re_lastgroup(PyAdamasMatch* m) {
    int64_t idx = re_lastindex_val(m);
    if (idx <= 0) return 0;
    for (int i = 0; i < m->nnames; ++i) {
        if (m->names[i].group == idx)
            return (int64_t)str_new(m->names[i].name, (int64_t)strlen(m->names[i].name));
    }
    return 0;
}
MARK(pa_re_lastgroup);

int64_t pa_re_start(PyAdamasMatch* m, int64_t n) {
    return re_group_start(m, n);
}
MARK(pa_re_start);

int64_t pa_re_end(PyAdamasMatch* m, int64_t n) {
    return re_group_end(m, n);
}
MARK(pa_re_end);

int64_t pa_re_span(PyAdamasMatch* m, int64_t n) {
    PyAdamasList* out = pa_list_new(0, 0);
    pa_list_append(out, re_group_start(m, n), 2);
    pa_list_append(out, re_group_end(m, n), 2);
    return (int64_t)out;
}
MARK(pa_re_span);
