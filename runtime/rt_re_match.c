// Match object destruction, capture access and public codepoint offsets.
#include "rt_re_match.h"

void match_dtor(void* p) {
    PyAdamasMatch* m = (PyAdamasMatch*)p;
    if (m->text) pa_rc_dec(m->text);
    free(m->caps);
    for (int i = 0; i < m->nnames; ++i) free(m->names[i].name);
    free(m->names);
}

static PyAdamasStr* group_str(PyAdamasMatch* m, int64_t n) {
    if (!m || n < 0 || n > m->ngroups) return str_new("", 0);
    int64_t a = m->caps[2 * n];
    int64_t b = m->caps[2 * n + 1];
    if (a < 0 || b < a) return str_new("", 0);
    return str_new(m->text->data + a, b - a);
}

/* Convert internal byte offset to external codepoint index. */
static int64_t byte_to_char(PyAdamasStr* text, int64_t off) {
    if (off < 0) return off;
    if (!text) return 0;
    if (off > text->len) off = text->len;
    if (text->pub == text->len) return off;
    return str_count_cp(text->data, off);
}

static int64_t group_start(PyAdamasMatch* m, int64_t n) {
    if (!m || n < 0 || n > m->ngroups) return -1;
    return byte_to_char(m->text, m->caps[2 * n]);
}

static int64_t group_end(PyAdamasMatch* m, int64_t n) {
    if (!m || n < 0 || n > m->ngroups) return -1;
    return byte_to_char(m->text, m->caps[2 * n + 1]);
}

int64_t pa_re_group(PyAdamasMatch* m, int64_t n) { return (int64_t)group_str(m, n); }

int64_t pa_re_group_str(PyAdamasMatch* m, PyAdamasStr* name) {
    if (m) {
        for (int i = 0; i < m->nnames; ++i) {
            if ((int64_t)strlen(m->names[i].name) == name->len &&
                memcmp(m->names[i].name, name->data, (size_t)name->len) == 0)
                return (int64_t)group_str(m, m->names[i].group);
        }
    }
    pa_raise_c("IndexError", "no such group");
    return (int64_t)str_new("", 0);
}

int64_t pa_re_groups(PyAdamasMatch* m) {
    PyAdamasList* out = pa_list_new(0, 1);
    pa_gc_pin(out);
    if (m) {
        for (int64_t i = 1; i <= m->ngroups; ++i) {
            PyAdamasStr* s = group_str(m, i);
            pa_list_append(out, (int64_t)s, 2);
        }
    }
    pa_gc_unpin(out);
    return (int64_t)out;
}

int64_t pa_re_groupdict(PyAdamasMatch* m) {
    PyAdamasDict* d = pa_dict_new(1, 1, 1, -1, -1);
    pa_gc_pin(d);
    if (m) {
        for (int i = 0; i < m->nnames; ++i) {
            PyAdamasStr* k = str_new(m->names[i].name, (int64_t)strlen(m->names[i].name));
            pa_gc_pin(k);
            PyAdamasStr* v = group_str(m, m->names[i].group);
            pa_dict_set(d, (int64_t)k, (int64_t)v);
            pa_gc_unpin(k);
        }
    }
    pa_gc_unpin(d);
    return (int64_t)d;
}

static int64_t match_lastindex(PyAdamasMatch* m) {
    return m ? m->caps[capture_words(m->ngroups) - 1] : -1;
}

int64_t pa_re_lastindex(PyAdamasMatch* m) {
    int64_t last = match_lastindex(m);
    return last > 0 ? last : pa_dyn_none();
}

int64_t pa_re_lastgroup(PyAdamasMatch* m) {
    int64_t idx = match_lastindex(m);
    if (idx <= 0) return 0;
    for (int i = 0; i < m->nnames; ++i) {
        if (m->names[i].group == idx)
            return (int64_t)str_new(m->names[i].name, (int64_t)strlen(m->names[i].name));
    }
    return 0;
}

int64_t pa_re_start(PyAdamasMatch* m, int64_t n) { return group_start(m, n); }
int64_t pa_re_end(PyAdamasMatch* m, int64_t n) { return group_end(m, n); }

int64_t pa_re_span(PyAdamasMatch* m, int64_t n) {
    PyAdamasList* out = pa_list_new(0, 0);
    pa_list_append(out, group_start(m, n), 2);
    pa_list_append(out, group_end(m, n), 2);
    return (int64_t)out;
}
