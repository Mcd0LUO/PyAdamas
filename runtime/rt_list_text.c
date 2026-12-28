#include "rt_internal.h"

/* A vector owns one arena in place of the mixed-list bitmap. Rebuild it
   out of place only after enough overwrites to amortize scanning the slots. */
static PaTextArena* strvec_space(PyAdamasList* l, size_t need) {
    PaTextArena* a = (PaTextArena*)l->heap_bits;
    if (!a && (!pa_strvec_enabled || l->elem_kind != 1 || l->len < 64)) return NULL;
    if (a && a->used + need <= a->capacity) return a;
    PaTextArena* b;
    if (a && a->used - a->live > a->used/2 && a->used - a->live > (size_t)l->len) {
        b = pa_text_reserve(NULL, a->live + need);
        if (!b) return NULL;
        for (int64_t j=0; j<l->len; ++j) {
            int64_t v = l->data[j];
            if (v >= 0) continue;
            PyAdamasStr tmp;
            pa_text_read(a, v, &tmp);
            l->data[j] = pa_text_push(b, tmp.data, tmp.len, tmp.pub);
        }
        pa_text_release(a);
    } else {
        b = pa_text_reserve(a, need);
        if (!b) return NULL;
    }
    l->heap_bits = (uint64_t*)b;
    l->elem_kind = PA_STRVEC_KIND;
    return b;
}

static inline int strvec_put(PyAdamasList* l, int64_t i, PyAdamasStr* s) {
    if (!pa_strvec_enabled || !pa_text_can_take(s)) return 0;
    size_t bytes = (size_t)s->len + 1;
    int64_t old = l->data[i];
    if (old < 0 && pa_text_size(old) == bytes) {
        l->data[i] = pa_text_store((PaTextArena*)l->heap_bits, (uint32_t)old, s->data, s->len, s->pub);
    } else {
        PaTextArena* a = strvec_space(l, bytes);
        if (!a) return 0;
        old = l->data[i];  /* Compaction may have moved this value. */
        l->data[i] = pa_text_push(a, s->data, s->len, s->pub);
        if (old < 0) a->live -= pa_text_size(old);
    }
    if (old >= 0) pa_rc_dec((void*)(uintptr_t)old);
    pa_rc_dec(s);
    return 1;
}

void pa_strvec_set(PyAdamasList* l, int64_t i, int64_t value) {
    if (i < 0) i += l->len;
    if ((uint64_t)i >= (uint64_t)l->len) pa_raise_c("IndexError", "list assignment index out of range");
    /* Already shared or immortal: do not enter the arena or dispatch to a
       second generic store. Preserve the GC barrier and ownership transfer. */
    if (l->elem_kind == 1 && value && pa_strvec_enabled && !pa_rc_atomic_enabled &&
        ((PyAdamasRc*)(uintptr_t)value - 1)->rc > 2) {
        int64_t prev = l->data[i];
        pa_gc_insert_barrier(value);
        l->data[i] = value;
        pa_rc_dec((void*)(uintptr_t)prev);
        return;
    }
    if (l->elem_kind != PA_STRVEC_KIND && (l->elem_kind != 1 || l->heap_bits || !pa_strvec_enabled)) {
        pa_list_set(l, i, value, 1);
        return;
    }
    if (strvec_put(l, i, (PyAdamasStr*)(uintptr_t)value)) return;
    pa_gc_insert_barrier(value);
    int64_t old = l->data[i];
    l->data[i] = value;
    if (old < 0) {
        PaTextArena* a = (PaTextArena*)l->heap_bits;
        a->live -= pa_text_size(old);
        if (!a->live) {
            pa_text_release(a);
            l->heap_bits = NULL;
            l->elem_kind = 1;
        }
    } else pa_rc_dec((void*)(uintptr_t)old);
}

void pa_strvec_append(PyAdamasList* l, int64_t value, int64_t kind) {
    if (l->elem_kind != PA_STRVEC_KIND &&
        (!pa_strvec_enabled || l->elem_kind != 1 || l->len < 64 || l->heap_bits)) {
        pa_list_append(l, value, kind);
        return;
    }
    if (l->len == l->cap) list_buf_grow(l, l->cap * 2);
    int64_t i = l->len++;
    l->data[i] = 0;
    pa_strvec_set(l, i, value);
}

/* A read is borrowed until the next access. Verified consumers only read
   pub/len/data; they neither retain nor observe the address of this value. */
PyAdamasStr* pa_strvec_get(PyAdamasList* l, int64_t i) {
    if (i < 0) i += l->len;
    if ((uint64_t)i >= (uint64_t)l->len) pa_raise_c("IndexError", "list index out of range");
    int64_t word = l->data[i];
    if (word >= 0 || l->elem_kind != PA_STRVEC_KIND) return (PyAdamasStr*)(uintptr_t)word;
    PaTextArena* a = (PaTextArena*)l->heap_bits;
    return pa_text_read(a, word, &a->borrowed);
}

PyAdamasStr* pa_strvec_snapshot(PyAdamasList* l, int64_t i) {
    PyAdamasStr* s = pa_strvec_get(l, i);
    if (l->elem_kind == PA_STRVEC_KIND && s == &((PaTextArena*)l->heap_bits)->borrowed) {
        s = str_new(s->data, s->len);
        pa_rc_temp(s);
    }
    return s;
}

/* Split supplies borrowed, possibly unterminated bytes. Copy straight into
   the private arena; no temporary string and no pointer into the source. */
void pa_strvec_push_span(PyAdamasList* l, const char* bytes, int64_t n) {
    if (pa_strvec_enabled && l->len >= 64 && (uint64_t)n <= UINT16_MAX) {
        int64_t pub = str_count_cp(bytes, n);
        if (pa_text_fits(n, pub)) {
            PaTextArena* a = strvec_space(l, (size_t)n+1);
            if (a) {
                if (l->len == l->cap) list_buf_grow(l, l->cap*2);
                l->data[l->len++] = pa_text_push(a, bytes, n, pub);
                return;
            }
        }
    }
    pa_strvec_append(l, (int64_t)(uintptr_t)str_new(bytes, n), 1);
}

/* Byte-oriented str builder for non-escaping ''.join(parts) append loops.
   Reuses list fields: len/cap count bytes (byte capacity = cap*8), and bits_cap
   accumulates code points. Kind 0 keeps heap_bits NULL so list_destroy ignores
   bits_cap; appended string refs are released immediately. */
void pa_sb_append(PyAdamasList* sb, PyAdamasStr* s, int64_t unused) {
    (void)unused;
    const int64_t need = sb->len + s->len;
    if (__builtin_expect(need > sb->cap * (int64_t)sizeof(int64_t), 0)) {
        int64_t ncap = sb->cap * 2;
        while (ncap * (int64_t)sizeof(int64_t) < need) ncap *= 2;
        list_buf_grow(sb, ncap);
    }
    memcpy((char*)sb->data + sb->len, s->data, (size_t)s->len);
    sb->len = need;
    sb->bits_cap += s->pub;
    if (__builtin_expect((((const PyAdamasRc*)s) - 1)->rc != PYADAMAS_RC_IMMORTAL, 0))
        pa_rc_dec(s);
}

int64_t pa_sb_finish(PyAdamasList* sb) {
    const int64_t n = sb->len;
    const int64_t pub = sb->bits_cap;
    PyAdamasStr* out = str_alloc_raw(n);
    if (n > 0) memcpy((char*)out->data, sb->data, (size_t)n);
    pa_rc_dec(sb);
    return (int64_t)str_seal_n(out, pub);
}

/* Delta-encoded builder variant: bits_cap tracks (pub - len), which is 0 for
   ASCII elements so single-byte fast paths skip updating it; finish adds len back. */
void pa_sb_append2(PyAdamasList* sb, PyAdamasStr* s, int64_t unused) {
    (void)unused;
    const int64_t need = sb->len + s->len;
    if (__builtin_expect(need > sb->cap * (int64_t)sizeof(int64_t), 0)) {
        int64_t ncap = sb->cap * 2;
        while (ncap * (int64_t)sizeof(int64_t) < need) ncap *= 2;
        list_buf_grow(sb, ncap);
    }
    memcpy((char*)sb->data + sb->len, s->data, (size_t)s->len);
    sb->len = need;
    /* Store only (pub - len); ASCII elements contribute 0. */
    sb->bits_cap += s->pub - s->len;
    if (__builtin_expect((((const PyAdamasRc*)s) - 1)->rc != PYADAMAS_RC_IMMORTAL, 0))
        pa_rc_dec(s);
}

int64_t pa_sb_finish2(PyAdamasList* sb) {
    const int64_t n = sb->len;
    const int64_t pub = n + sb->bits_cap;   /* Total bytes + (code points - bytes) delta. */
    PyAdamasStr* out = str_alloc_raw(n);
    if (n > 0) memcpy((char*)out->data, sb->data, (size_t)n);
    pa_rc_dec(sb);
    return (int64_t)str_seal_n(out, pub);
}
