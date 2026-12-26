// rt_dict.c - dictionaries and sets
//
// Live entries form an insertion-ordered doubly linked list via prev/next;
// erased entries stay in place on free_head so deletion is amortized O(1).
// The open-addressed index table stores ((hash >> 56) << 24) | (entry_idx + 1),
// with 0 empty and -1 tombstone. order is rebuilt lazily from the list.
#include "rt_internal.h"

uint64_t mix64(uint64_t x) {
    x ^= x >> 30;
    x *= 0xbf58476d1ce4e5b9ull;
    x ^= x >> 27;
    x *= 0x94d049bb133111ebull;
    x ^= x >> 31;
    return x;
}

enum { DICT_KEY_RAW_OR_BIG = 9 };

static PyAdamasBig* dict_big_key(int64_t v) {
    // Only read a header after a successful probe. Kind 9 is emitted only
    // with the live index kept on, including for immortal BigInt literals.
    if (!pa_unknown_is_heap(v)) return NULL;
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - PYADAMAS_RC_HDR);
    return h->kind == PYADAMAS_RC_BIGINT ? (PyAdamasBig*)(uintptr_t)v : NULL;
}

/* BigInts fitting in int64 must hash identically to raw int64 keys. */
static int dict_big_fits_i64(const PyAdamasBig* b, int64_t* out) {
    int64_t n = b->nd < 0 ? -b->nd : b->nd;
    if (n == 0) { *out = 0; return 1; }
    if (n > 2) return 0;
    uint64_t v = 0;
    for (int64_t i = n - 1; i >= 0; --i) v = (v << 32) | (uint64_t)(uint32_t)b->d[i];
    if (b->nd < 0) {
        if (v > 0x8000000000000000ull) return 0;
        *out = (int64_t)(0ull - v);
        return 1;
    }
    if (v > 0x7fffffffffffffffull) return 0;
    *out = (int64_t)v;
    return 1;
}

static uint64_t dict_big_hash(const PyAdamasBig* b) {
    // Normalized BigInts have a unique signed limb count and limb sequence.
    uint64_t h = 1469598103934665603ull ^ (uint64_t)b->nd;
    int64_t n = b->nd < 0 ? -b->nd : b->nd;
    for (int64_t i = 0; i < n; ++i) h = (h ^ b->d[i]) * 1099511628211ull;
    return mix64(h);
}


static int dict_key_is_instance(int64_t v) {
    if (!pa_unknown_is_heap(v)) return 0;
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
    return h->kind == PYADAMAS_RC_INSTANCE;
}

/* Float boxes share numeric hashes with ints; NaN hashes by bit pattern. */
static int dict_key_float_box(int64_t v, double* out) {
    if (!pa_unknown_is_heap(v)) return 0;
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
    if (h->kind != PYADAMAS_RC_CPYFLOAT) return 0;
    memcpy(out, (void*)(uintptr_t)v, sizeof *out);
    return 1;
}

static int64_t dict_float_hash(double d) {
    if (d == 0.0) return 1;
    if (isfinite(d) && d >= -9223372036854775808.0 && d < 9223372036854775808.0) {
        int64_t iv = (int64_t)d;
        if ((double)iv == d) {
            int64_t h = (int64_t)mix64((uint64_t)iv);
            return h ? h : 1;
        }
    }
    uint64_t bits = 0;
    memcpy(&bits, &d, sizeof bits);
    int64_t h = (int64_t)mix64(bits);
    return h ? h : 1;
}

static int dict_key_int_value(int64_t v, int64_t* out) {
    if (pa_any_intlike_box_value(v, out)) return 1;
    if (!pa_unknown_is_heap(v)) { *out = v; return 1; }
    return 0;
}

/* Unknown-domain instance equality: stored key's __eq__ first, then probe's. */
static int dict_instance_eq(int64_t a, int64_t b) {
    void* fa = pa_instance_dunder_fn((void*)(uintptr_t)a, 0);
    if (fa) return ((int64_t (*)(int64_t, int64_t))fa)(a, b) != 0;
    void* fb = pa_instance_dunder_fn((void*)(uintptr_t)b, 0);
    if (fb) return ((int64_t (*)(int64_t, int64_t))fb)(b, a) != 0;
    return 0;
}

/* short literals have zero at +16 and live in read-only storage.
   Recompute on that legacy miss; never write through an immortal pointer. */
static inline int64_t str_hash_miss(PyAdamasStr* s) {
    int64_t hv = pa_str_hash_bytes(s->data, s->len);
    if (((const PyAdamasRc*)s - 1)->rc != PYADAMAS_RC_IMMORTAL) s->chash = hv;
    return hv;
}

static int64_t dict_str_hash(PyAdamasStr* s) {
    return s->chash ? s->chash : str_hash_miss(s);
}

/* Unknown key domains hash/compare heap strings by content. */
static int dict_key_is_heap_str(int64_t v) {
    if (!pa_unknown_is_heap(v)) return 0;
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - PYADAMAS_RC_HDR);
    return h->kind == PYADAMAS_RC_STR;
}

/* Unknown-domain instances defining __eq__ without __hash__ are unhashable. */
static int64_t dict_instance_hash(int64_t v) {
    void* fn = pa_instance_dunder_fn((void*)(uintptr_t)v, 2);
    if (fn) return ((int64_t (*)(int64_t))fn)(v);
    if (pa_instance_dunder_fn((void*)(uintptr_t)v, 0))
        pa_raise_c("TypeError", "unhashable type: 'object'");
    return 0;
}

int64_t dict_hash_value(int64_t kind, int64_t v) {
    uint64_t h;
    if (kind == 1) {
        return dict_str_hash((PyAdamasStr*)v);
    } else if (kind == 2) {
        double d;
        memcpy(&d, &v, sizeof d);
        h = (uint64_t)dict_float_hash(d);
    } else if (kind == DICT_KEY_RAW_OR_BIG) {
        int64_t iv = 0;
        if (dict_key_int_value(v, &iv)) v = iv;
        PyAdamasBig* b = dict_big_key(v);
        int64_t bv = 0;
        /* Hash BigInts fitting in int64 identically to raw int64 keys. */
        if (!b)
            h = dict_key_is_heap_str(v) ? (uint64_t)dict_str_hash((PyAdamasStr*)v)
                                       : mix64((uint64_t)v);
        else if (dict_big_fits_i64(b, &bv)) h = mix64((uint64_t)bv);
        else h = dict_big_hash(b);
    } else if (kind == 3) {
        int64_t iv = 0;
        if (dict_key_int_value(v, &iv)) h = mix64((uint64_t)iv);
        else {
            double df = 0.0;
            if (dict_key_float_box(v, &df)) h = (uint64_t)dict_float_hash(df);
            else if (dict_key_is_heap_str(v)) return dict_str_hash((PyAdamasStr*)v);
            else if (dict_key_is_instance(v)) {
                int64_t hv = dict_instance_hash(v);
                return hv ? hv : 1;
            }
            else h = mix64((uint64_t)v);
        }
    } else if (kind == -1) {
        int64_t iv = 0;
        if (dict_key_int_value(v, &iv)) {
            int64_t hb = (int64_t)mix64((uint64_t)iv);
            return hb ? hb : 1;
        }
        {
            double df = 0.0;
            if (dict_key_float_box(v, &df)) return dict_float_hash(df);
        }
        if (dict_key_is_heap_str(v)) return dict_str_hash((PyAdamasStr*)v);
        if (dict_key_is_instance(v)) {
            int64_t hv = dict_instance_hash(v);
            return hv ? hv : 1;
        }
        PyAdamasBig* b = dict_big_key(v);
        if (b) {
            int64_t bv = 0;
            if (dict_big_fits_i64(b, &bv)) {
                int64_t hb = (int64_t)mix64((uint64_t)bv);
                return hb ? hb : 1;
            }
            return dict_big_hash(b);
        }
        h = mix64((uint64_t)v);
    } else {
        int64_t iv = 0;
        if (dict_key_int_value(v, &iv)) v = iv;
        h = mix64((uint64_t)v);
    }
    return (int64_t)(h ? h : 1);
}

int64_t pa_hash_value(int64_t kind, int64_t v) { return dict_hash_value(kind, v); }

int64_t pa_hash_f64(double v) {
    int64_t bits;
    memcpy(&bits, &v, sizeof bits);
    return dict_hash_value(2, bits);
}

int dict_key_eq(int64_t kind, int64_t a, int64_t b) {
    if (kind == 1) return pa_str_eq((PyAdamasStr*)a, (PyAdamasStr*)b) != 0;
    if (kind == 2) {
        double x, y;
        memcpy(&x, &a, sizeof x);
        memcpy(&y, &b, sizeof y);
        return x == y;
    }
    if (a == b) return 1;
    if (kind == 0 || kind == 3 || kind == DICT_KEY_RAW_OR_BIG) {
        int64_t iv = 0, jv = 0;
        if (dict_key_int_value(a, &iv) && dict_key_int_value(b, &jv) && iv == jv) return 1;
    }
    if (kind == 3) {
        double da = 0.0, db = 0.0;
        int fa = dict_key_float_box(a, &da);
        int fb = dict_key_float_box(b, &db);
        if (fa || fb) {
            if (fa && fb) return da == db;
            double d = fa ? da : db;
            int64_t other = fa ? b : a;
            int64_t iv = 0;
            if (dict_key_int_value(other, &iv)) return d == (double)iv;
            PyAdamasBig* big = dict_big_key(other);
            return big && pa_big_cmp_f64(big, d) == 0;
        }
        if (dict_key_is_heap_str(a) && dict_key_is_heap_str(b))
            return pa_str_eq((PyAdamasStr*)a, (PyAdamasStr*)b) != 0;
        if (dict_key_is_instance(a) && dict_key_is_instance(b))
            return dict_instance_eq(a, b);
        return 0;
    }
    if (kind == DICT_KEY_RAW_OR_BIG) {
        if (dict_key_is_heap_str(a) && dict_key_is_heap_str(b))
            return pa_str_eq((PyAdamasStr*)a, (PyAdamasStr*)b) != 0;
        PyAdamasBig* x = dict_big_key(a);
        PyAdamasBig* y = dict_big_key(b);
        if (x && y) return pa_big_eq(x, y);
        if (x || y) {
            PyAdamasBig* big = x ? x : y;
            int64_t raw = x ? b : a;
            int64_t bv = 0;
            return dict_big_fits_i64(big, &bv) && bv == raw;
        }
        return 0;
    }
    return 0;
}

/* Enable raw-or-big probing only when at least one side declares kind 9 so
   ordinary int keys are never probed as heap pointers. */
static int dict_key_eq_cross(PyAdamasDict* a, PyAdamasDict* b, int64_t x, int64_t y) {
    if (dict_key_eq(3, x, y)) return 1;
    if (a->key_kind != DICT_KEY_RAW_OR_BIG && b->key_kind != DICT_KEY_RAW_OR_BIG)
        return 0;
    return dict_key_eq(DICT_KEY_RAW_OR_BIG, x, y);
}

static int64_t dunder_call1(void* obj, int64_t slot) {
    int64_t* vt = *(int64_t**)obj;
    int64_t fn = vt[slot];
    if (fn <= 0) return 0;
    return ((int64_t(*)(void*))(uintptr_t)fn)(obj);
}

static int64_t dunder_call2(void* a, int64_t b, int64_t slot) {
    int64_t* vt = *(int64_t**)a;
    int64_t fn = vt[slot];
    if (fn <= 0) return 0;
    return ((int64_t(*)(void*, int64_t))(uintptr_t)fn)(a, b);
}

static int64_t dict_hash_key(PyAdamasDict* d, int64_t key) {
    if (d->hash_slot >= 0) {
        int64_t h = dunder_call1((void*)key, d->hash_slot);
        return h ? h : 1;
    }
    return dict_hash_value(d->key_kind, key);
}

static inline __attribute__((always_inline))
int64_t dict_hash_key_inline(PyAdamasDict* d, int64_t key) {
    if (__builtin_expect(d->hash_slot < 0, 1)) {
        int64_t k = d->key_kind;
        /* Small nonnegative words are never heap keys (pa_unknown_is_heap).
           Avoid the two string/instance probes for untyped scalar maps. Keep
           diagnostic probe counts and the ordinary hash/eq hooks intact. */
        if (k == 0 && (uint64_t)key >= 65536) {
            int64_t iv = 0;
            if (pa_any_int_box_value(key, &iv)) {
                int64_t h = (int64_t)mix64((uint64_t)iv);
                return h ? h : 1;
            }
        }
        if (__builtin_expect(k == 0, 1) ||
            (k == 3 && (uint64_t)key < 65536 && !pa_any_stats_on)) {
            int64_t h = (int64_t)mix64((uint64_t)key);
            return h ? h : 1;
        }
        if (k == 1) {
            PyAdamasStr* s = (PyAdamasStr*)(uintptr_t)key;
            int64_t h = s->chash;
            if (__builtin_expect(h == 0, 0)) h = dict_str_hash(s);
            return h;
        }
    }
    return dict_hash_key(d, key);
}

/* Kept always_inline so probe loops do not outline a shared call. */
static inline __attribute__((always_inline))
int dict_key_matches(PyAdamasDict* d, int64_t a, int64_t b) {
    if (d->eq_slot >= 0) return dunder_call2((void*)a, b, d->eq_slot) != 0;
    return dict_key_eq(d->key_kind, a, b);
}

/* 32-bit index slot encoding:
     bits  0..23: entry index + 1 (0 = empty)
     bits 24..31: hash tag (hash >> 56)
     0xFFFFFFFF : tombstone (cannot collide since max entry index + 1 < 0xFFFFFF) */
#define DICT_IDX_MASK 0xFFFFFFu
#define DICT_IDX_TOMB ((int32_t)-1)

static inline int32_t dict_idx_hash_tag(int64_t hash) {
    return (int32_t)((uint64_t)hash >> 56);
}
static inline int32_t dict_idx_make(int64_t hash, int64_t e) {
    return (int32_t)(((uint32_t)dict_idx_hash_tag(hash) << 24) | (uint32_t)(e + 1));
}
static inline int64_t dict_idx_entry(int32_t slot) {
    return (int64_t)((uint32_t)slot & DICT_IDX_MASK) - 1;
}
static inline int dict_idx_tag_eq(int32_t slot, int64_t hash) {
    return ((uint32_t)slot >> 24) == (uint32_t)dict_idx_hash_tag(hash);
}

static int64_t dict_lookup(PyAdamasDict* d, int64_t key, int64_t hash) {
    int64_t mask = d->icap - 1;
    int64_t i = (int64_t)((uint64_t)hash & (uint64_t)mask);
    for (;;) {
        int32_t slot = d->index[i];
        if (!slot) return -1;
        if (slot != DICT_IDX_TOMB && dict_idx_tag_eq(slot, hash)) {
            int64_t e = dict_idx_entry(slot);
            if (d->entries[e].hash == hash && dict_key_matches(d, d->entries[e].key, key))
                return e;
        }
        i = (i + 1) & mask;
    }
}

/* Single-probe lookup that also records the first writable slot (first
   tombstone or first empty slot). Callers must recompute after reindex. */
static int64_t dict_lookup_place(PyAdamasDict* d, int64_t key, int64_t hash,
                                 int64_t* place) {
    int64_t mask = d->icap - 1;
    int64_t i = (int64_t)((uint64_t)hash & (uint64_t)mask);
    int64_t tomb = -1;
    for (;;) {
        int32_t slot = d->index[i];
        if (!slot) {
            *place = tomb >= 0 ? tomb : i;
            return -1;
        }
        if (slot != DICT_IDX_TOMB && dict_idx_tag_eq(slot, hash)) {
            int64_t e = dict_idx_entry(slot);
            if (d->entries[e].hash == hash && dict_key_matches(d, d->entries[e].key, key))
                return e;
        } else if (slot == DICT_IDX_TOMB && tomb < 0) {
            tomb = i;
        }
        i = (i + 1) & mask;
    }
}

/* Caller ensures the index has at least one empty slot. */
static int64_t dict_place_slot(PyAdamasDict* d, int64_t hash) {
    int64_t mask = d->icap - 1;
    int64_t i = (int64_t)((uint64_t)hash & (uint64_t)mask);
    int64_t tomb = -1;
    for (;;) {
        int32_t slot = d->index[i];
        if (!slot) return tomb >= 0 ? tomb : i;
        if (slot == DICT_IDX_TOMB && tomb < 0) tomb = i;
        i = (i + 1) & mask;
    }
}

/* Clear only live slots when sparse (requires itomb == 0); reuses order as scratch. */
static void dict_index_clear_sparse(PyAdamasDict* d) {
    int64_t mask = d->icap - 1;
    int64_t n = 0;
    for (int32_t e = d->head; e >= 0; e = d->entries[e].next) {
        int64_t s = (int64_t)((uint64_t)d->entries[e].hash & (uint64_t)mask);
        int64_t steps = 0;
        while (d->index[s] == DICT_IDX_TOMB || dict_idx_entry(d->index[s]) != e) {
            if (++steps > d->icap) panic_c("dict index corrupted");
            s = (s + 1) & mask;
        }
        d->order[n++] = (int32_t)s;
    }
    for (int64_t i = 0; i < n; ++i) d->index[d->order[i]] = 0;
}

static void dict_reindex(PyAdamasDict* d, int64_t nicap) {
    if (nicap < 8) nicap = 8;
    if (nicap != d->icap) {
        if (pa_gc_mark_active()) pa_gc_defer_free(d->index); else free(d->index);
        d->index = (int32_t*)calloc((size_t)nicap, sizeof(int32_t));
        if (!d->index) panic_c("out of memory");
        d->icap = nicap;
    } else {
        memset(d->index, 0, sizeof(int32_t) * (size_t)d->icap);
    }
    d->itomb = 0;
    int64_t mask = d->icap - 1;
    for (int32_t e = d->head; e >= 0; e = d->entries[e].next) {
        int64_t h = d->entries[e].hash;
        int64_t s = (int64_t)((uint64_t)h & (uint64_t)mask);
        while (d->index[s]) s = (s + 1) & mask;
        d->index[s] = dict_idx_make(h, e);
    }
}

/* icap must remain a power of two; sizes for <= 2/3 load plus one empty slot. */
static void dict_reserve(PyAdamasDict* d, int64_t n) {
    if (n <= 0) return;
    if (n > d->cap) {
        int64_t ncap = d->cap > 0 ? d->cap : 8;
        while (ncap < n) ncap *= 2;
        /* Leave room below 0xFFFFFF so idx+1 cannot collide with DICT_IDX_TOMB. */
        if (ncap > (int64_t)DICT_IDX_MASK - 1) panic_c("dict too large");
        PyAdamasDictEntry* ne =
            (PyAdamasDictEntry*)realloc(d->entries, sizeof(PyAdamasDictEntry) * (size_t)ncap);
        int32_t* no = (int32_t*)realloc(d->order, sizeof(int32_t) * (size_t)ncap);
        if (!ne || !no) panic_c("out of memory");
        d->entries = ne;
        d->order = no;
        d->cap = ncap;
    }
    int64_t need = n + n / 2 + 1;
    int64_t nic = d->icap > 0 ? d->icap : 8;
    while (nic < need) nic *= 2;
    if (nic > d->icap) {
        /* Must rehash existing entries because callers like pa_dict_update may
           reserve on a non-empty dict. */
        dict_reindex(d, nic);
    }
}

/* Unlink entry, mark index slot as tombstone, and push onto free_head;
   caller handles key/value RC. */
static void dict_erase(PyAdamasDict* d, int64_t e) {
    int32_t prev = d->entries[e].prev;
    int32_t next = d->entries[e].next;
    if (prev >= 0)
        d->entries[prev].next = next;
    else
        d->head = next;
    if (next >= 0)
        d->entries[next].prev = prev;
    else
        d->tail = prev;
    int64_t mask = d->icap - 1;
    int64_t s = (int64_t)((uint64_t)d->entries[e].hash & (uint64_t)mask);
    int64_t steps = 0;
    while (d->index[s] == DICT_IDX_TOMB || dict_idx_entry(d->index[s]) != e) {
        if (++steps > d->icap) panic_c("dict index corrupted");
        s = (s + 1) & mask;
    }
    d->index[s] = DICT_IDX_TOMB;
    ++d->itomb;
    --d->len;
    d->ord_len = -1;
    d->entries[e].hash = 0;
    d->entries[e].key = d->free_head;
    d->free_head = e;
}

/* Sticky flag: set only when an own==2 key or value passes pa_unknown_is_heap,
   matching the exact predicate used by pa_own_dec(2, ...). */
static inline __attribute__((always_inline))
void dict_note_heap(PyAdamasDict* d, int64_t key, int64_t val) {
    if (d->saw_heap) return;
    if (d->key_own == 2 && pa_unknown_is_heap(key)) { d->saw_heap = 1; return; }
    if (d->val_own == 2 && pa_unknown_is_heap(val)) d->saw_heap = 1;
}

/* Private insert-only maps do not expose ordered iteration or deletion.
   The index still stores entry numbers; the payload needs no prev/next. */
typedef struct { int64_t hash, key, val; } DenseEntry;
_Static_assert(sizeof(DenseEntry) == 24, "dense string map layout");

static inline DenseEntry* map_rows(PyAdamasDict* d) {
    return (DenseEntry*)d->entries;
}

void dict_destroy(void* p) {
    PyAdamasDict* d = (PyAdamasDict*)p;
    if (d->packed_keys) {
        for (int32_t j=0; j<d->nent; ++j)
            if (map_rows(d)[j].key > 0) pa_rc_dec((void*)(uintptr_t)map_rows(d)[j].key);
        /* Promoted tables have more than 64 entries on growth. Do not
           hand the arena to the ordinary order-buffer cache. */
        pa_text_release((PaTextArena*)d->order);
        d->order = NULL;
        d->packed_keys = 0;
        d->cap = 0;
        return;
    }
    if (d->key_own == 0 && d->val_own == 0) return;
    if (d->key_own == 2 && d->val_own == 2 && !d->saw_heap) return;
    if (d->ord_len == d->len) {
        for (int64_t i = 0; i < d->len; ++i) {
            PyAdamasDictEntry* e = &d->entries[d->order[i]];
            pa_own_dec(d->key_own, e->key);
            pa_own_dec(d->val_own, e->val);
        }
        return;
    }
    for (int32_t i = d->head; i >= 0; i = d->entries[i].next) {
        PyAdamasDictEntry e = d->entries[i];
        pa_own_dec(d->key_own, e.key);
        pa_own_dec(d->val_own, e.val);
    }
    /* Buffers are released or cached by dict_pool_put; GC sweep frees directly. */
}

void dict_gc_release(void* p) {
    PyAdamasDict* d = (PyAdamasDict*)p;
    if (d->key_own == 0 && d->val_own == 0) return;
    if (d->key_own == 2 && d->val_own == 2 && !d->saw_heap) return;
    if (d->ord_len == d->len) {
        for (int64_t i = 0; i < d->len; ++i) {
            PyAdamasDictEntry* e = &d->entries[d->order[i]];
            pa_own_gc_unref(d->key_own, e->key);
            pa_own_gc_unref(d->val_own, e->val);
        }
        return;
    }
    for (int32_t i = d->head; i >= 0; i = d->entries[i].next) {
        PyAdamasDictEntry e = d->entries[i];
        pa_own_gc_unref(d->key_own, e.key);
        pa_own_gc_unref(d->val_own, e.val);
    }
}

/* Recompute shape bits whenever key_kind/ownership changes (creation or update). */
static inline __attribute__((always_inline))
void dict_refresh_flags(PyAdamasDict* d) {
    int32_t keep = d->flags & DICT_F_MARKS;
    int32_t f = 0;
    if (d->key_kind == 1 && d->hash_slot < 0 && d->eq_slot < 0) {
        f = DICT_F_STRKEY;
        if (d->key_own == 1 && d->val_own == 0) f |= DICT_F_STRMAP;
    }
    d->flags = f | keep;
}
void pa_dict_mark_flags(void* v, int64_t bits) {
    if (!v) return;
    PyAdamasDict* d = (PyAdamasDict*)v;
    d->flags |= (int32_t)(bits & DICT_F_MARKS);
}
PyAdamasDict* pa_dict_new(int64_t key_kind, int64_t key_own, int64_t val_own,
                        int64_t hash_slot, int64_t eq_slot) {
    if ((key_kind < 0 || key_kind > 3) && key_kind != DICT_KEY_RAW_OR_BIG)
        panic_c("invalid dict key kind");
    if (key_own < 0 || key_own > 2 || val_own < 0 || val_own > 2)
        panic_c("invalid dict ownership kind");
    PyAdamasDict* d;
    /* dict[str, scalar] (including set[str]) cannot form cycles; allocate as
       leaf and re-track via pa_rc_track if shape later changes. */
    if (key_kind == 1 && key_own <= 1 && val_own == 0) {
        d = (PyAdamasDict*)rc_alloc_leaf((int64_t)sizeof(PyAdamasDict), dict_destroy,
                                         dict_gc_release, PYADAMAS_RC_DICT);
    } else {
        d = (PyAdamasDict*)rc_alloc((int64_t)sizeof(PyAdamasDict), dict_destroy,
                                    dict_gc_release, PYADAMAS_RC_DICT);
    }
    if (d->entries) {
        /* Reusing pooled buffers: cap/icap already match prior high-water mark. */
        d->len = 0;
        d->ord_len = 0;
        d->nent = 0;
        d->itomb = 0;
        d->free_head = -1;
        d->head = -1;
        d->tail = -1;
        memset(d->index, 0, sizeof(int32_t) * (size_t)d->icap);
    } else {
        d->len = 0;
        d->cap = 8;
        d->icap = 8;
        d->ord_len = 0;
        d->nent = 0;
        d->itomb = 0;
        d->free_head = -1;
        d->head = -1;
        d->tail = -1;
        d->entries = (PyAdamasDictEntry*)malloc(sizeof(PyAdamasDictEntry) * 8);
        d->order = (int32_t*)malloc(sizeof(int32_t) * 8);
        d->index = (int32_t*)calloc(8, sizeof(int32_t));
        if (!d->entries || !d->order || !d->index) panic_c("out of memory");
    }
    d->key_kind = key_kind;
    d->key_own = key_own;
    d->val_own = val_own;
    d->version = 0;
    d->hash_slot = hash_slot;
    d->eq_slot = eq_slot;
    d->default_factory = 0;
    d->packed_keys = 0;
    d->saw_heap = 0;
    d->flags = 0;
    dict_refresh_flags(d);
    return d;
}

/* Caller transfers retained key and val refs; on update the extra key ref is released. */
void pa_dict_set(PyAdamasDict* d, int64_t key, int64_t val) {
    /* Unbox dynamic integer keys so int-keyed tables never store dangling box pointers. */
    {
        int64_t iv = 0;
        if (d->hash_slot < 0 && d->eq_slot < 0 &&
            (d->key_kind == 0 || d->key_kind == 3 ||
             d->key_kind == DICT_KEY_RAW_OR_BIG) &&
            pa_any_int_box_value(key, &iv)) {
            int64_t old = key;
            key = iv;
            pa_own_dec(d->key_own, old);
        }
    }
    pa_gc_insert_barrier(key);
    pa_gc_insert_barrier(val);
    dict_note_heap(d, key, val);
    int64_t h = dict_hash_key_inline(d, key);
    int64_t place = 0;
    int64_t e = dict_lookup_place(d, key, h, &place);
    if (e >= 0) {
        /* Publish before either release. A destructor can read, clear, or
           resize this same dictionary; never revisit the entry afterwards. */
        int64_t old = d->entries[e].val;
        int key_kind = d->key_own, val_kind = d->val_own;
        d->entries[e].val = val;
        pa_own_dec(key_kind, key);
        pa_own_dec(val_kind, old);
        return;
    }
    /* Reindex at 2/3 load including tombstones; grow when live keys exceed half
       so sliding insert/delete workloads do not rehash on every step. */
    if ((d->len + d->itomb + 1) * 3 >= d->icap * 2) {
        int64_t nic = d->icap;
        if ((d->len + 1) * 3 >= d->icap * 2) {
            nic = d->icap * 2 < 64 ? 64 : d->icap * 2;
        } else if (d->len * 2 >= d->icap) {
            nic = d->icap * 2;
        }
        dict_reindex(d, nic);
        place = dict_place_slot(d, h);
    }
    d->version++;
    int64_t idx;
    if (d->free_head >= 0) {
        idx = d->free_head;
        d->free_head = d->entries[idx].key;
    } else {
        if (d->nent == d->cap) {
            int64_t ncap = d->cap ? d->cap * 2 : 8;
            if (ncap > (int64_t)DICT_IDX_MASK - 1) panic_c("dict too large");
            PyAdamasDictEntry* ne;
            int32_t* no;
            if (pa_gc_mark_active()) {
                /* Avoid realloc while background marker may be reading entries. */
                ne = (PyAdamasDictEntry*)malloc(sizeof(PyAdamasDictEntry) * (size_t)ncap);
                no = (int32_t*)malloc(sizeof(int32_t) * (size_t)ncap);
                if (!ne || !no) panic_c("out of memory");
                memcpy(ne, d->entries, sizeof(PyAdamasDictEntry) * (size_t)d->cap);
                memcpy(no, d->order, sizeof(int32_t) * (size_t)d->cap);
                pa_gc_defer_free(d->entries);
                pa_gc_defer_free(d->order);
            } else {
                ne = (PyAdamasDictEntry*)realloc(d->entries, sizeof(PyAdamasDictEntry) * (size_t)ncap);
                no = (int32_t*)realloc(d->order, sizeof(int32_t) * (size_t)ncap);
                if (!ne || !no) panic_c("out of memory");
            }
            d->entries = ne;
            d->order = no;
            d->cap = ncap;
        }
        idx = d->nent++;
    }
    d->entries[idx].hash = h;
    d->entries[idx].key = key;
    d->entries[idx].val = val;
    d->entries[idx].prev = d->tail;
    d->entries[idx].next = -1;
    if (d->tail >= 0)
        d->entries[d->tail].next = (int32_t)idx;
    else
        d->head = (int32_t)idx;
    d->tail = (int32_t)idx;
    if (d->ord_len >= 0) {
        d->order[d->ord_len++] = (int32_t)idx;
    }
    ++d->len;
    if (d->index[place] == DICT_IDX_TOMB) --d->itomb;
    d->index[place] = dict_idx_make(h, idx);
}

/* Encoding matches lower_collections; supports built-in zero-arg factories only. */
static int64_t dict_make_default(PyAdamasDict* d) {
    switch (d->default_factory) {
        case 1: /* int */
        case 2: /* float */
        case 3: /* bool */
            return 0;
        case 4: /* str */
            return (int64_t)str_new("", 0);
        case 5: /* list */
            return (int64_t)pa_list_new(0, 2);
        case 6: /* dict */
            return (int64_t)pa_dict_new(3, 2, 2, -1, -1);
        case 7: /* set */
            return (int64_t)pa_dict_new(3, 2, 0, -1, -1);
        case 8: /* tuple */
            return (int64_t)pa_list_new(0, 2);
        default:
            pa_raise_c("TypeError", "defaultdict factory is not callable");
    }
}

void pa_dict_set_default_factory(PyAdamasDict* d, int64_t factory) {
    d->default_factory = factory;
    /* Factory may insert heap objects, so dict is no longer a leaf. */
    if (factory) pa_rc_track(d);
}

int64_t pa_dict_try_get(PyAdamasDict* d, int64_t key, int64_t* out) {
    int64_t hash = dict_hash_key_inline(d, key);
    /* Identity is sufficient for the first probe only in the raw-word
       domains. Never bypass a user equality slot or float NaN semantics. */
    if (d->eq_slot < 0 && (d->key_kind == 0 || d->key_kind == 3)) {
        int32_t slot = d->index[(uint64_t)hash & (d->icap - 1)];
        if (!slot) return 0;
        if (slot != DICT_IDX_TOMB && dict_idx_tag_eq(slot, hash)) {
            const PyAdamasDictEntry* entry = &d->entries[dict_idx_entry(slot)];
            if (entry->hash == hash && entry->key == key) {
                *out = entry->val;
                return 1;
            }
        }
    }
    int64_t e = dict_lookup(d, key, hash);
    if (e < 0) return 0;
    *out = d->entries[e].val;
    return 1;
}

int64_t pa_dict_get(PyAdamasDict* d, int64_t key) {
    int64_t h = dict_hash_key_inline(d, key);
    int64_t e = dict_lookup(d, key, h);
    if (e < 0) {
        if (d->default_factory) {
            int64_t val = dict_make_default(d);
            pa_own_inc(d->key_own, key);
            pa_dict_set(d, key, val);
            return val;
        }
        pa_raise_c("KeyError", "key not found");
    }
    return d->entries[e].val;
}

int64_t pa_dict_contains(PyAdamasDict* d, int64_t key) {
    int64_t h = dict_hash_key_inline(d, key);
    return dict_lookup(d, key, h) >= 0 ? 1 : 0;
}


/* Fast paths for dict[str, scalar] / set[str] (key_kind==1, no dunder slots).
   Equal-length comparison uses overlapping 4B/2B reads for len<=8 so it never
   reads past len bytes on SSO or literal strings. */
static inline __attribute__((always_inline))
int strdict_eq_len(PyAdamasStr* a, PyAdamasStr* b) {
    int64_t n = a->len;
    const unsigned char* x = (const unsigned char*)a->data;
    const unsigned char* y = (const unsigned char*)b->data;
    if (n <= 8) {
        if (n >= 4) {
            uint32_t u, v;
            memcpy(&u, x, 4);
            memcpy(&v, y, 4);
            if (u != v) return 0;
            memcpy(&u, x + n - 4, 4);
            memcpy(&v, y + n - 4, 4);
            return u == v;
        }
        if (n == 0) return 1;
        if (n == 1) return x[0] == y[0];
        uint16_t u, v;
        memcpy(&u, x, 2);
        memcpy(&v, y, 2);
        if (u != v) return 0;
        return n == 2 || x[2] == y[2];
    }
    return pa_str_eq(a, b) != 0;
}


/* Checks pointer identity before content; skips entry->hash because the 8-bit
   index tag plus content check are authoritative. */
static inline __attribute__((always_inline))
int64_t strdict_probe(PyAdamasDict* d, PyAdamasStr* key) {
    int64_t h = key->chash;
    if (__builtin_expect(h == 0, 0)) h = str_hash_miss(key);
    int64_t mask = d->icap - 1;
    int64_t i = (int64_t)((uint64_t)h & (uint64_t)mask);
    for (;;) {
        int32_t slot = d->index[i];
        if (!slot) return -1;
        if (slot != DICT_IDX_TOMB && dict_idx_tag_eq(slot, h)) {
            int64_t e = dict_idx_entry(slot);
            PyAdamasStr* o = (PyAdamasStr*)(uintptr_t)d->entries[e].key;
            if (__builtin_expect(o == key, 1)) return e;
            if (o->len == key->len && strdict_eq_len(o, key)) return e;
        }
        i = (i + 1) & mask;
    }
}

#define STRDICT_FAST_KEY_DOMAIN(d) \
    (__builtin_expect(((d)->flags & DICT_F_STRKEY) != 0, 1))
/* pa_dict_bump_str hits only update a scalar (val_own==0), so no write barrier
   guard is needed; pa_dict_set_str still guards incremental marking. */
#define STRDICT_SET_FAST_DOMAIN(d) \
    (__builtin_expect(((d)->flags & DICT_F_STRMAP) != 0 && pa_gc_incr_mark_fast == 0, 1))
#define STRDICT_BUMP_FAST_DOMAIN(d) \
    (__builtin_expect(((d)->flags & DICT_F_STRMAP) != 0, 1))

/* Guard-first layout + no_stack_protector allows shrink-wrapping fallback tail calls. */

int64_t pa_dict_get_str(PyAdamasDict* d, int64_t key) {
    if (__builtin_expect(!STRDICT_FAST_KEY_DOMAIN(d), 0)) return pa_dict_get(d, key);
    int64_t e = strdict_probe(d, (PyAdamasStr*)(uintptr_t)key);
    if (e >= 0) return d->entries[e].val;
    return pa_dict_get(d, key);
}

int64_t pa_dict_contains_str(PyAdamasDict* d, int64_t key) {
    if (__builtin_expect(!STRDICT_FAST_KEY_DOMAIN(d), 0)) return pa_dict_contains(d, key);
    return strdict_probe(d, (PyAdamasStr*)(uintptr_t)key) >= 0 ? 1 : 0;
}

int64_t pa_dict_try_get_str(PyAdamasDict* d, int64_t key, int64_t* out) {
    if (__builtin_expect(!STRDICT_FAST_KEY_DOMAIN(d), 0)) return pa_dict_try_get(d, key, out);
    int64_t e = strdict_probe(d, (PyAdamasStr*)(uintptr_t)key);
    if (e < 0) return 0;
    *out = d->entries[e].val;
    return 1;
}

int64_t pa_dict_get_or_str(PyAdamasDict* d, int64_t key, int64_t def) {
    if (__builtin_expect(!STRDICT_FAST_KEY_DOMAIN(d), 0)) return pa_dict_get_or(d, key, def);
    int64_t e = strdict_probe(d, (PyAdamasStr*)(uintptr_t)key);
    return e >= 0 ? d->entries[e].val : def;
}

int64_t pa_dict_get_opt_str(PyAdamasDict* d, int64_t key) {
    if (__builtin_expect(!STRDICT_FAST_KEY_DOMAIN(d), 0)) return pa_dict_get_opt(d, key);
    int64_t e = strdict_probe(d, (PyAdamasStr*)(uintptr_t)key);
    return e >= 0 ? d->entries[e].val : 0;
}

static __attribute__((noinline)) void strdict_set_miss(PyAdamasDict* d, int64_t key,
                                                       int64_t val) {
    pa_dict_set(d, key, val);
}

__attribute__((no_stack_protector)) void pa_dict_set_str(PyAdamasDict* d, int64_t key,
                                                         int64_t val) {
    if (__builtin_expect(!STRDICT_SET_FAST_DOMAIN(d), 0)) {
        pa_dict_set(d, key, val);
        return;
    }
    int64_t e = strdict_probe(d, (PyAdamasStr*)(uintptr_t)key);
    if (__builtin_expect(e >= 0, 1)) {
        pa_own_dec(d->key_own, key);
        d->entries[e].val = val;
        return;
    }
    strdict_set_miss(d, key, val);
}

__attribute__((noinline))
static void strdict_bump_miss(PyAdamasDict* d, int64_t key, int64_t def, int64_t delta) {
    pa_dict_bump(d, key, def, delta);
}

/* Fused entry for d[k] = d.get(k, def) + delta on str-keyed scalar dicts.
   The hit path probes, adds, and writes in place (no RC when val_own==0 and
   no write barrier needed); misses fall back to pa_dict_bump. */
__attribute__((no_stack_protector)) void pa_dict_bump_str(PyAdamasDict* d, int64_t key,
                                                          int64_t def, int64_t delta) {
    if (__builtin_expect(!STRDICT_BUMP_FAST_DOMAIN(d), 0)) {
        strdict_bump_miss(d, key, def, delta);
        return;
    }
    int64_t e = strdict_probe(d, (PyAdamasStr*)(uintptr_t)key);
    if (__builtin_expect(e >= 0, 1)) {
        d->entries[e].val += delta;
        return;
    }
    strdict_bump_miss(d, key, def, delta);
}

/* An insert/update-only dict[str,int] cannot expose keys or their order.
   Promote only a dense leaf. Reuse the order allocation slot for the key
   arena. Common lookup and iteration never receive such a dictionary. */
static inline int map_promote(PyAdamasDict* d) {
    if (d->packed_keys) return 1;
    if (!pa_strvec_enabled || d->len < 64 || d->nent != d->len || d->itomb ||
        d->key_kind != 1 || d->key_own != 1 || d->val_own != 0 || d->default_factory ||
        d->hash_slot != -1 || d->eq_slot != -1 || pa_rc_atomic_enabled ||
        !(((PyAdamasRc*)d - 1)->marked & PYADAMAS_RC_LEAF)) return 0;
    DenseEntry* rows = malloc((size_t)d->cap * sizeof(*rows));
    if (!rows) return 0;
    for (int32_t j=0; j<d->nent; ++j) {
        PyAdamasDictEntry* e = d->entries+j;
        rows[j] = (DenseEntry){e->hash, e->key, e->val};
    }
    free(d->entries);
    d->entries = (PyAdamasDictEntry*)rows;
    free(d->order);
    d->order = NULL;
    d->packed_keys = 1;
    d->ord_len = -1;
    return 1;
}

/* Return the matching entry or the complement of the first vacant slot.
   No tombstones: deletion, iteration and escape disqualify the whole plan. */
static inline int map_equal(PyAdamasDict* d, int64_t i, PyAdamasStr* key, int64_t h) {
    DenseEntry* entry = map_rows(d)+i;
    if (entry->hash != h) return 0;
    PyAdamasStr tmp;
    PyAdamasStr* s = pa_text_read((PaTextArena*)d->order, entry->key, &tmp);
    return s == key || (s->len == key->len && strdict_eq_len(s,key));
}

static inline int64_t map_probe(PyAdamasDict* d, PyAdamasStr* key, int64_t h) {
    /* Cache the ordinal, not an address. Inserts never move ordinals.
       Compare content even on a cache hit: recycled pointers and collisions
       cannot be distinguished by address or hash alone. */
    int32_t previous = d->ord_len;
    if (previous >= 0 && map_equal(d, previous, key, h)) return previous;
    int64_t mask = d->icap-1;
    int64_t i = h & mask;
    for (;;) {
        int32_t slot = d->index[i];
        if (!slot) return ~i;
        if (dict_idx_tag_eq(slot, h)) {
            int64_t e = dict_idx_entry(slot);
            if (e != previous && map_equal(d, e, key, h)) {
                if (pa_probe_reuse_on) d->ord_len = (int32_t)e;
                return e;
            }
        }
        i = (i+1) & mask;
    }
}

static __attribute__((noinline,cold)) int64_t map_expand(PyAdamasDict* d, int64_t h) {
    int32_t* slots = calloc((size_t)d->icap*2, sizeof(*slots));
    if (!slots) panic_c("out of memory");
    free(d->index);
    d->index = slots;
    d->icap *= 2;
    for (int32_t j=0; j<d->nent; ++j) {
        int64_t hash = map_rows(d)[j].hash;
        slots[dict_place_slot(d,hash)] = dict_idx_make(hash,j);
    }
    return dict_place_slot(d,h);
}

static void map_insert(PyAdamasDict* d, PyAdamasStr* key, int64_t val, int64_t h, int64_t slot) {
    if ((d->len+1)*3 >= d->icap*2) slot = map_expand(d,h);
    if (d->nent == d->cap) {
        int64_t n = (int64_t)d->cap*2;
        if (n > DICT_IDX_MASK-1) panic_c("dict too large");
        DenseEntry* next = realloc(d->entries, sizeof(*next)*(size_t)n);
        if (!next) panic_c("out of memory");
        d->entries = (PyAdamasDictEntry*)next;
        d->cap = (int32_t)n;
    }
    int64_t word = (int64_t)(uintptr_t)key;
    if (pa_text_can_take(key)) {
        PaTextArena* a = pa_text_reserve((PaTextArena*)d->order, (size_t)key->len+1);
        if (a) {
            d->order = (int32_t*)a;
            word = pa_text_push(a,key->data,key->len,key->pub);
            pa_rc_dec(key);
        }
    }
    int32_t j = d->nent++;
    map_rows(d)[j] = (DenseEntry){h,word,val};
    if (pa_probe_reuse_on) d->ord_len = j;
    d->len++;
    d->version++;
    d->index[slot] = dict_idx_make(h,j);
}

void pa_strmap_set(PyAdamasDict* d, int64_t k, int64_t v) {
    if (!map_promote(d)) { pa_dict_set_str(d,k,v); return; }
    PyAdamasStr* key = (PyAdamasStr*)(uintptr_t)k;
    int64_t h = dict_str_hash(key);
    int64_t i = map_probe(d,key,h);
    if (i < 0) map_insert(d,key,v,h,~i);
    else { map_rows(d)[i].val = v; pa_rc_dec(key); }
}

void pa_strmap_bump(PyAdamasDict* d, int64_t k, int64_t fallback, int64_t delta) {
    if (!map_promote(d)) { pa_dict_bump_str(d,k,fallback,delta); return; }
    PyAdamasStr* key = (PyAdamasStr*)(uintptr_t)k;
    int64_t h = dict_str_hash(key);
    int64_t i = map_probe(d,key,h);
    if (i < 0) {
        pa_rc_inc(key);
        map_insert(d,key,(int64_t)((uint64_t)fallback+(uint64_t)delta),h,~i);
    } else map_rows(d)[i].val = (int64_t)((uint64_t)map_rows(d)[i].val+(uint64_t)delta);
}

static inline int64_t map_find(PyAdamasDict* d, int64_t k) {
    PyAdamasStr* key = (PyAdamasStr*)(uintptr_t)k;
    return map_probe(d,key,dict_str_hash(key));
}

int64_t pa_strmap_get(PyAdamasDict* d, int64_t k) {
    if (!d->packed_keys) return pa_dict_get_str(d,k);
    int64_t i = map_find(d,k);
    if (i < 0) pa_raise_c("KeyError", "key not found");
    return map_rows(d)[i].val;
}

int64_t pa_strmap_get_or(PyAdamasDict* d, int64_t k, int64_t fallback) {
    if (!d->packed_keys) return pa_dict_get_or_str(d,k,fallback);
    int64_t i = map_find(d,k);
    return i < 0 ? fallback : map_rows(d)[i].val;
}

int64_t pa_strmap_contains(PyAdamasDict* d, int64_t k) {
    return d->packed_keys ? map_find(d,k) >= 0 : pa_dict_contains_str(d,k);
}

static void dict_ensure_order(PyAdamasDict* d) {
    if (d->ord_len == d->len) return;
    int64_t i = 0;
    for (int32_t e = d->head; e >= 0; e = d->entries[e].next) {
        if (i >= d->cap) panic_c("dict order overflow");
        d->order[i++] = e;
    }
    if (i != d->len) panic_c("dict order mismatch");
    d->ord_len = d->len;
}

int64_t pa_dict_key_at(PyAdamasDict* d, int64_t i) {
    if (i < 0 || i >= d->len) panic_c("dict iteration index out of range");
    dict_ensure_order(d);
    return d->entries[d->order[i]].key;
}

int64_t pa_dict_val_at(PyAdamasDict* d, int64_t i) {
    if (i < 0 || i >= d->len) panic_c("dict iteration index out of range");
    dict_ensure_order(d);
    return d->entries[d->order[i]].val;
}

/* Numeric get uses the presence bit, never a sentinel in the payload.
   Hits are scalar; on a miss the caller lends an already dynamic default. */
int64_t pa_dict_get_scalar(PyAdamasDict* d, int64_t key, int64_t fallback, int64_t box) {
    int64_t v;
    if (pa_dict_try_get(d, key, &v)) {
        if (box >= 0) return pa_dynamic_scalar(v, box);
        pa_rc_inc_unknown(v);  /* borrowed reference hit */
        return v;
    }
    pa_rc_inc_unknown(fallback);
    return fallback;
}

/* Static optional references keep their null representation. */
int64_t pa_dict_get_opt(PyAdamasDict* d, int64_t key) {
    int64_t h = dict_hash_key_inline(d, key);
    int64_t e = dict_lookup(d, key, h);
    if (e >= 0) return d->entries[e].val;
    /* Dynamic value domain uses canonical None box because raw 0 means int 0. */
    return d->val_own == 2 ? pa_dyn_none() : 0;
}

int64_t pa_dict_get_or(PyAdamasDict* d, int64_t key, int64_t def) {
    int64_t h = dict_hash_key_inline(d, key);
    int64_t e = dict_lookup(d, key, h);
    return e >= 0 ? d->entries[e].val : def;
}

int own_to_list_kind(int64_t own) {
    return own == 1 ? 1 : (own == 0 ? 0 : 2);
}

PyAdamasList* pa_dict_keys(PyAdamasDict* d) {
    int kind = own_to_list_kind(d->key_own);
    PyAdamasList* out = pa_list_new(d->len, kind);
    for (int64_t i = 0; i < d->len; ++i) {
        int64_t v = pa_dict_key_at(d, i);
        pa_own_inc(kind, v);
        pa_list_append(out, v, kind);
    }
    return out;
}

PyAdamasList* pa_dict_values(PyAdamasDict* d) {
    int kind = own_to_list_kind(d->val_own);
    PyAdamasList* out = pa_list_new(d->len, kind);
    for (int64_t i = 0; i < d->len; ++i) {
        int64_t v = pa_dict_val_at(d, i);
        pa_own_inc(kind, v);
        pa_list_append(out, v, kind);
    }
    return out;
}

PyAdamasList* pa_dict_items(PyAdamasDict* d) {
    int tk = (d->key_own == 1 && d->val_own == 1)
                 ? 1
                 : ((d->key_own == 0 && d->val_own == 0) ? 0 : 2);
    PyAdamasList* out = pa_list_new(d->len, 1);
    PA_PIN_SCOPE(out);
    for (int32_t i = d->head; i >= 0; i = d->entries[i].next) {
        PyAdamasDictEntry e = d->entries[i];
        PyAdamasList* tup = pa_list_new(2, tk);
        /* Pass 2 when tk==2 so transient pair tuples skip bitmap allocation. */
        int th = tk == 2 ? 2 : tk;
        pa_own_inc(d->key_own, e.key);
        pa_list_append(tup, e.key, th);
        pa_own_inc(d->val_own, e.val);
        pa_list_append(tup, e.val, th);
        pa_list_append(out, (int64_t)tup, 1);
    }
    PA_PIN_RELEASE(out);
    return out;
}

int64_t chain_dict_eq(PyAdamasDict* a, PyAdamasDict* b, const uint8_t* chain, int64_t len,
                      int64_t level) {
    if (a == b) return 1;
    if (!a || !b) return 0;
    if (a->len != b->len) return 0;
    int kind = (level < len) ? chain[level] : 'x';
    /* Hash lookup uses b->key_kind, so mismatched kinds (or big vs raw) must
       scan linearly with dict_key_eq_cross to avoid treating ints as pointers. */
    const int cross_kind = (b->key_kind != 3 && a->key_kind != b->key_kind) ||
                           (a->key_kind == DICT_KEY_RAW_OR_BIG && b->key_kind == 3);
    for (int32_t i = a->head; i >= 0; i = a->entries[i].next) {
        PyAdamasDictEntry ae = a->entries[i];
        int64_t e;
        if (cross_kind) {
            e = -1;
            for (int32_t j = b->head; j >= 0; j = b->entries[j].next) {
                if (dict_key_eq_cross(a, b, ae.key, b->entries[j].key)) { e = j; break; }
            }
        } else {
            e = dict_lookup(b, ae.key, dict_hash_key_inline(b, ae.key));
        }
        if (e < 0) return 0;
        if (!chain_elem_eq(kind, ae.val, b->entries[e].val, chain, len, level))
            return 0;
    }
    return 1;
}

int64_t pa_dict_eq(PyAdamasDict* a, PyAdamasDict* b, PyAdamasStr* chain) {
    return chain_dict_eq(a, b, (const uint8_t*)chain->data, chain->len, 0);
}

int64_t chain_set_eq(PyAdamasDict* a, PyAdamasDict* b, const uint8_t* chain, int64_t len,
                     int64_t level) {
    (void)chain;
    (void)len;
    (void)level;
    if (a == b) return 1;
    if (!a || !b) return 0;
    if (a->len != b->len) return 0;
    /* Same cross-kind safety rule as chain_dict_eq. */
    const int cross_kind = (b->key_kind != 3 && a->key_kind != b->key_kind) ||
                           (a->key_kind == DICT_KEY_RAW_OR_BIG && b->key_kind == 3);
    for (int32_t i = a->head; i >= 0; i = a->entries[i].next) {
        int64_t k = a->entries[i].key;
        if (cross_kind) {
            int found = 0;
            for (int32_t j = b->head; j >= 0; j = b->entries[j].next)
                if (dict_key_eq_cross(a, b, k, b->entries[j].key)) { found = 1; break; }
            if (!found) return 0;
        } else if (dict_lookup(b, k, dict_hash_key_inline(b, k)) < 0) {
            return 0;
        }
    }
    return 1;
}

/* Set ordering (subset/superset): op 0=<=, 1=<, 2=>=, 3=>. */
int64_t pa_set_cmp(PyAdamasDict* a, PyAdamasDict* b, int64_t op) {
    const int64_t strict = (op == 1 || op == 3) ? 1 : 0;
    const int64_t want_super = (op == 2 || op == 3) ? 1 : 0;
    PyAdamasDict* small = want_super ? b : a;
    PyAdamasDict* big = want_super ? a : b;
    if (small->len > big->len) return 0;
    if (strict && small->len == big->len) return 0;
    PyAdamasList* ks = pa_dict_keys(small);
    if (!ks) return 1;
    int64_t ok = 1;
    for (int64_t i = 0; i < ks->len; ++i) {
        if (!pa_dict_contains(big, ks->data[i])) { ok = 0; break; }
    }
    pa_rc_dec(ks);
    return ok;
}

int64_t pa_set_eq(PyAdamasDict* a, PyAdamasDict* b) {
    return chain_set_eq(a, b, 0, 0, 0);
}

typedef enum { UPDATE_RAW, UPDATE_FLOAT, UPDATE_BOOL, UPDATE_I2F, UPDATE_NONE } UpdateEncoding;

static void dict_update_impl(PyAdamasDict* dst, PyAdamasDict* src, UpdateEncoding encoding) {
    if (dst == src || !src->len) return;
    /* Promote mismatched ownership to 2; 1->2 on a non-empty dst must set
       saw_heap because existing heap entries were never probed. */
    int ok = dst->key_own, ov = dst->val_own;
    if (src->key_own != dst->key_own) dst->key_own = 2;
    if (src->val_own != dst->val_own) dst->val_own = 2;
    if (dst->key_own != ok || dst->val_own != ov) {
        pa_rc_track(dst);
        dict_refresh_flags(dst);
    }
    if (dst->len && ((dst->key_own == 2 && ok == 1) || (dst->val_own == 2 && ov == 1)))
        dst->saw_heap = 1;
    int kr = dst->key_own;
    int vr = dst->val_own;
    dict_reserve(dst, dst->len + src->len);
    for (int32_t i = src->head; i >= 0; i = src->entries[i].next) {
        PyAdamasDictEntry e = src->entries[i];
        pa_own_inc(kr, e.key);
        if (encoding == UPDATE_BOOL) {
            e.val = pa_dyn_bool(e.val);  /* immortal singleton */
        } else if (encoding == UPDATE_NONE) {
            e.val = pa_dyn_none();
        } else if (encoding == UPDATE_I2F) {
            double value = (double)e.val;
            memcpy(&e.val, &value, sizeof value);
        } else if (encoding == UPDATE_FLOAT) {
            /* Raw float values have no RC. Transfer the new box reference
               to the destination; do not retain or rewrite the source. */
            double value;
            memcpy(&value, &e.val, sizeof(value));
            e.val = pa_any_from_f64(value);
        } else {
            pa_own_inc(vr, e.val);
        }
        pa_dict_set(dst, e.key, e.val);
    }
}

void pa_dict_update(PyAdamasDict* dst, PyAdamasDict* src) {
    dict_update_impl(dst, src, UPDATE_RAW);
}

void pa_dict_update_f64(PyAdamasDict* dst, PyAdamasDict* src) {
    PA_PIN_SCOPE(dst);
    PA_PIN_SCOPE(src);
    dict_update_impl(dst, src, UPDATE_FLOAT);
}

void pa_dict_update_i2f(PyAdamasDict* dst, PyAdamasDict* src) {
    PA_PIN_SCOPE(dst);
    PA_PIN_SCOPE(src);
    dict_update_impl(dst, src, UPDATE_I2F);
}

void pa_dict_update_none(PyAdamasDict* dst, PyAdamasDict* src) {
    PA_PIN_SCOPE(dst);
    PA_PIN_SCOPE(src);
    dict_update_impl(dst, src, UPDATE_NONE);
}

void pa_dict_update_bool(PyAdamasDict* dst, PyAdamasDict* src) {
    PA_PIN_SCOPE(dst);
    PA_PIN_SCOPE(src);
    dict_update_impl(dst, src, UPDATE_BOOL);
}

/* Only a private staging table is modified until all keys convert. */
void pa_set_convert_keys(PyAdamasDict* dst, PyAdamasDict* src, int64_t flags) {
    PA_PIN_SCOPE(dst);
    PA_PIN_SCOPE(src);
    for (int32_t i = src->head; i >= 0; i = src->entries[i].next) {
        int64_t key = src->entries[i].key;
        if (flags < 0) {
            double value = pa_any_to_f64(key);
            memcpy(&key, &value, sizeof value);
        } else {
            key = pa_dynamic_scalar(key, flags);
        }
        pa_dict_set(dst, key, 0);
    }
}

void pa_set_check_keys(PyAdamasDict* set, int64_t code) {
    for (int64_t i = set->head; i >= 0; i = set->entries[i].next) {
        int64_t k = set->entries[i].key;
        if (pa_any_type(k, PA_TAG_UNK) != code || (code == 2 && pa_unknown_is_heap(k)))
            pa_raise_c("TypeError", "set element does not match target type");
    }
}

void pa_set_intersect_update(PyAdamasDict* s, PyAdamasDict* t) {
    if (s == t) return;
    PyAdamasList* ks = pa_dict_keys(s);
    if (!ks) return;
    pa_gc_pin(ks);
    for (int64_t i = 0; i < ks->len; ++i) {
        int64_t k = ks->data[i];
        if (!pa_dict_contains(t, k)) pa_dict_remove(s, k, 1);
    }
    pa_gc_unpin(ks);
    pa_rc_dec(ks);
}

void pa_set_difference_update(PyAdamasDict* s, PyAdamasDict* t) {
    if (s == t) {
        pa_dict_clear(s);
        return;
    }
    PyAdamasList* ks = pa_dict_keys(s);
    if (!ks) return;
    pa_gc_pin(ks);
    for (int64_t i = 0; i < ks->len; ++i) {
        int64_t k = ks->data[i];
        if (pa_dict_contains(t, k)) pa_dict_remove(s, k, 1);
    }
    pa_gc_unpin(ks);
    pa_rc_dec(ks);
}

void pa_set_symdiff_update(PyAdamasDict* s, PyAdamasDict* t) {
    if (s == t) {
        pa_dict_clear(s);
        return;
    }
    PyAdamasList* ks = pa_dict_keys(t);
    if (!ks) return;
    pa_gc_pin(ks);
    int ko = (int)s->key_own;
    for (int64_t i = 0; i < ks->len; ++i) {
        int64_t k = ks->data[i];
        if (pa_dict_contains(s, k)) {
            pa_dict_remove(s, k, 1);
        } else {
            pa_own_inc(ko, k);
            pa_dict_set(s, k, 0);
        }
    }
    pa_gc_unpin(ks);
    pa_rc_dec(ks);
}

PyAdamasDict* pa_set_union(PyAdamasDict* a, PyAdamasDict* b) {
    PyAdamasDict* out = pa_dict_copy(a);
    pa_gc_pin(out);
    pa_dict_update(out, b);
    pa_gc_unpin(out);
    return out;
}

PyAdamasDict* pa_set_intersection(PyAdamasDict* a, PyAdamasDict* b) {
    PyAdamasDict* out = pa_dict_new(a->key_kind, a->key_own, 0, a->hash_slot, a->eq_slot);
    pa_gc_pin(out);
    PyAdamasList* ks = pa_dict_keys(a);
    pa_gc_pin(ks);
    int ko = (int)a->key_own;
    for (int64_t i = 0; i < ks->len; ++i) {
        int64_t k = ks->data[i];
        if (!pa_dict_contains(b, k)) continue;
        pa_own_inc(ko, k);
        pa_dict_set(out, k, 0);
    }
    pa_gc_unpin(ks);
    pa_rc_dec(ks);
    pa_gc_unpin(out);
    return out;
}

PyAdamasDict* pa_set_difference(PyAdamasDict* a, PyAdamasDict* b) {
    PyAdamasDict* out = pa_dict_copy(a);
    pa_gc_pin(out);
    pa_set_difference_update(out, b);
    pa_gc_unpin(out);
    return out;
}

PyAdamasDict* pa_set_symdiff(PyAdamasDict* a, PyAdamasDict* b) {
    PyAdamasDict* out = pa_dict_copy(a);
    pa_gc_pin(out);
    pa_set_symdiff_update(out, b);
    pa_gc_unpin(out);
    return out;
}

PyAdamasDict* pa_dict_copy(PyAdamasDict* src) {
    PyAdamasDict* out = pa_dict_new(src->key_kind, src->key_own, src->val_own,
                                  src->hash_slot, src->eq_slot);
    // Pin out in case user __hash__/__eq__ allocates during pa_dict_set.
    PA_PIN_SCOPE(out);
    out->default_factory = src->default_factory;
    out->flags |= (src->flags & DICT_F_MARKS);
    out->saw_heap = src->saw_heap;
    dict_reserve(out, src->len);
    for (int32_t i = src->head; i >= 0; i = src->entries[i].next) {
        PyAdamasDictEntry e = src->entries[i];
        pa_own_inc(src->key_own, e.key);
        pa_own_inc(src->val_own, e.val);
        pa_dict_set(out, e.key, e.val);
    }
    PA_PIN_RELEASE(out);
    return out;
}

PyAdamasDict* pa_dict_from_pairs(PyAdamasList* src, int64_t key_kind, int64_t key_own,
                                 int64_t val_own, int64_t hash_slot, int64_t eq_slot) {
    PyAdamasDict* d = pa_dict_new(key_kind, key_own, val_own, hash_slot, eq_slot);
    pa_gc_pin(d);
    dict_reserve(d, src->len);
    for (int64_t i = 0; i < src->len; ++i) {
        PyAdamasList* pair = (PyAdamasList*)(uintptr_t)src->data[i];
        if (!pair || pair->len != 2) {
            pa_raise_c("ValueError", "dictionary update sequence element has wrong length");
        }
        int64_t k = pair->data[0];
        int64_t v = pair->data[1];
        pa_own_inc(key_own, k);
        pa_own_inc(val_own, v);
        pa_dict_set(d, k, v);
    }
    pa_gc_unpin(d);
    return d;
}

PyAdamasDict* pa_set_from_list(PyAdamasList* src, int64_t key_kind, int64_t key_own,
                             int64_t hash_slot, int64_t eq_slot) {
    int sk = src->elem_kind == 3 ? 2 : list_own_kind(src->elem_kind);
    if (sk > key_own) key_own = sk;
    PyAdamasDict* d = pa_dict_new(key_kind, key_own, 0, hash_slot, eq_slot);
    pa_gc_pin(d);
    dict_reserve(d, src->len);
    for (int64_t i = 0; i < src->len; ++i) {
        int64_t k = src->data[i];
        pa_own_inc(key_own, k);
        pa_dict_set(d, k, 0);
    }
    pa_gc_unpin(d);
    return d;
}

/* Releases the stored key ref and transfers ownership of val_out to caller. */
int dict_take(PyAdamasDict* d, int64_t key, int64_t* val_out) {
    int64_t h = dict_hash_key_inline(d, key);
    int64_t e = dict_lookup(d, key, h);
    if (e < 0) return 0;
    *val_out = d->entries[e].val;
    int64_t old_key = d->entries[e].key;
    dict_erase(d, e);
    pa_own_dec(d->key_own, old_key);
    return 1;
}

int64_t pa_dict_pop_dynamic(PyAdamasDict* d, int64_t key, int64_t fallback, int64_t box) {
    int64_t v;
    /* dict_take transfers the entry; the fallback remains caller-owned. */
    if (dict_take(d, key, &v)) return box < 0 ? v : pa_dynamic_scalar(v, box);
    pa_rc_inc_unknown(fallback);
    return fallback;
}

int64_t pa_dict_pop(PyAdamasDict* d, int64_t key, int64_t has_default, int64_t def) {
    int64_t v;
    if (!dict_take(d, key, &v)) {
        if (has_default) return def;
        pa_raise_c("KeyError", "key not found");
    }
    /* The default is transferred on a miss; consume it here on a hit. */
    if (has_default) pa_own_dec(d->val_own, def);
    return v;
}

PyAdamasList* pa_dict_popitem(PyAdamasDict* d) {
    if (d->len == 0) pa_raise_c("KeyError", "popitem(): dictionary is empty");
    int64_t e = (int64_t)d->tail;
    PyAdamasDictEntry ent = d->entries[e];
    int tk = (d->key_own == 1 && d->val_own == 1)
                 ? 1
                 : ((d->key_own == 0 && d->val_own == 0) ? 0 : 2);
    PyAdamasList* tup = pa_list_new(2, tk);
    pa_own_inc(d->key_own, ent.key);
    pa_list_append(tup, ent.key, 2);
    pa_own_inc(d->val_own, ent.val);
    pa_list_append(tup, ent.val, 2);
    pa_own_dec(d->key_own, ent.key);
    pa_own_dec(d->val_own, ent.val);
    dict_erase(d, e);
    return tup;
}

int64_t pa_dict_pop_last(PyAdamasDict* d) {
    if (d->len == 0) pa_raise_c("KeyError", "pop from an empty set");
    int64_t e = (int64_t)d->tail;
    int64_t key = d->entries[e].key;
    dict_erase(d, e);
    return key;
}

void pa_dict_remove(PyAdamasDict* d, int64_t key, int64_t missing_ok) {
    int64_t v;
    if (!dict_take(d, key, &v)) {
        if (!missing_ok) pa_raise_c("KeyError", "key not found");
        return;
    }
    d->version++;
    pa_own_dec(d->val_own, v);
}

int64_t pa_dict_version(PyAdamasDict* d) { return d ? d->version : 0; }

void pa_dict_clear(PyAdamasDict* d) {
    if (d->len == 0 && d->itomb == 0) {
        d->saw_heap = 0;
        return;
    }
    /* Detach table state before releasing entries so reentrant __del__ sees
       an empty dict without overwriting the old list chain being walked. */
    const int no_rc = (d->key_own == 0 && d->val_own == 0) ||
                      (d->key_own == 2 && d->val_own == 2 && !d->saw_heap);
    const int32_t old_head = d->head;
    if ((int64_t)d->len * 16 <= d->icap && d->itomb == 0)
        dict_index_clear_sparse(d);
    else
        memset(d->index, 0, sizeof(int32_t) * (size_t)d->icap);
    d->saw_heap = 0;
    d->version++;
    d->len = 0;
    d->ord_len = 0;
    d->itomb = 0;
    d->head = -1;
    d->tail = -1;
    if (no_rc) {
        d->nent = 0;
        d->free_head = -1;
        return;
    }
    for (int32_t e = old_head; e >= 0; ) {
        int32_t next = d->entries[e].next;
        pa_own_dec(d->key_own, d->entries[e].key);
        pa_own_dec(d->val_own, d->entries[e].val);
        d->entries[e].key = d->free_head;
        d->free_head = e;
        e = next;
    }
}

/* Fused d[k] = d.get(k, def) + delta; probes once and retains key on insert. */
void pa_dict_bump(PyAdamasDict* d, int64_t key, int64_t def, int64_t delta) {
    int64_t h = dict_hash_key_inline(d, key);
    int64_t e = dict_lookup(d, key, h);
    if (e >= 0) {
        int64_t old = d->entries[e].val;
        int64_t nv = old + delta;
        if (!d->saw_heap && d->val_own == 2 && pa_unknown_is_heap(nv)) d->saw_heap = 1;
        d->entries[e].val = nv;
        pa_own_dec(d->val_own, old);
        return;
    }
    pa_own_inc(d->key_own, key);
    pa_dict_set(d, key, def + delta);
}
