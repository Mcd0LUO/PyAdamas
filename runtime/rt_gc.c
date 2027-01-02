#include "rt_internal.h"
#include "rt_rc_internal.h"
#include "rt_gc_internal.h"
#include <stdatomic.h>

static int gc_bg_on;
static int gc_bgstat_on;
static int64_t gc_bg_spawns, gc_bg_terms;
static void gc_bgstat_report(void);
static void gc_bg_spawn(void);
static double gc_bg_spawn_ms, gc_bg_term_ms;
static atomic_flag gc_wq_flag = ATOMIC_FLAG_INIT;
static atomic_int gc_bg_done;
static atomic_int gc_bg_stop;

static inline void gc_wq_acquire(void) {
    while (atomic_flag_test_and_set_explicit(&gc_wq_flag, memory_order_acquire)) {
    }
}
static inline void gc_wq_release(void) {
    atomic_flag_clear_explicit(&gc_wq_flag, memory_order_release);
}
/* Thread-local work stack for background marker to batch shared-queue locking. */
#define GC_TL_CAP 4096
static __thread PyAdamasRc* gc_tl_stack[GC_TL_CAP];
static __thread size_t gc_tl_len;
static __thread int gc_in_bg_marker;

static inline void gc_push_work(PyAdamasRc* h) {
    if (gc_in_bg_marker && gc_tl_len < GC_TL_CAP) {
        gc_tl_stack[gc_tl_len++] = h;
        return;
    }
    if (gc_in_bg_marker) {
        /* Flush local stack in bulk when full. */
        gc_wq_acquire();
        for (size_t i = 0; i < gc_tl_len && gc_work_len < gc_work_buf_cap; ++i)
            gc_work[gc_work_len++] = gc_tl_stack[i];
        gc_tl_len = 0;
        if (gc_work_len < gc_work_buf_cap) {
            gc_work[gc_work_len++] = h;
            gc_wq_release();
            return;
        }
        gc_wq_release();
    } else {
        gc_wq_acquire();
        if (gc_work_len < gc_work_buf_cap) {
            gc_work[gc_work_len++] = h;
            gc_wq_release();
            return;
        }
        gc_wq_release();
    }
    /* Both stacks full; drop on overflow (shared stack is sized for the set). */
}
static PyAdamasRc** gc_set;
static size_t gc_set_len;
static PyAdamasRc** gc_set_buf;
static size_t gc_set_buf_cap;
static PyAdamasRc** gc_tab;
static size_t gc_tab_cap;
static PyAdamasRc** gc_tab_buf;
static size_t gc_tab_buf_cap;
static void** gc_pend;
static size_t gc_pend_len;
static size_t gc_pend_cap;

#if defined(__SANITIZE_ADDRESS__)
#define PYADAMAS_NO_ASAN __attribute__((no_sanitize_address))
#else
#define PYADAMAS_NO_ASAN
#endif

size_t gc_hash(uintptr_t p) {
    return (size_t)((p >> 4) * 11400714819323198485ull);
}

static void gc_reserve_set(size_t need) {
    if (need <= gc_set_buf_cap) return;
    size_t ncap = gc_set_buf_cap ? gc_set_buf_cap : 1024;
    while (ncap < need) ncap *= 2;
    PyAdamasRc** ns = (PyAdamasRc**)realloc(gc_set_buf, sizeof(PyAdamasRc*) * ncap);
    if (!ns) panic_c("out of memory");
    gc_set_buf = ns;
    gc_set_buf_cap = ncap;
}

void gc_pend_add(int64_t v) {
    if (gc_pend_len == gc_pend_cap) {
        size_t ncap = gc_pend_cap ? gc_pend_cap * 2 : 256;
        void** ns = (void**)realloc(gc_pend, sizeof(void*) * ncap);
        if (!ns) panic_c("out of memory");
        gc_pend = ns;
        gc_pend_cap = ncap;
    }
    gc_pend[gc_pend_len++] = (void*)(uintptr_t)v;
}

static void gc_tab_build(void) {
    size_t cap = 64;
    while (cap < gc_set_len * 2) cap <<= 1;
    if (cap > gc_tab_buf_cap) {
        free(gc_tab_buf);
        gc_tab_buf = (PyAdamasRc**)calloc(cap, sizeof(PyAdamasRc*));
        if (!gc_tab_buf) panic_c("out of memory");
        gc_tab_buf_cap = cap;
    } else {
        memset(gc_tab_buf, 0, cap * sizeof(PyAdamasRc*));
    }
    gc_tab = gc_tab_buf;
    gc_tab_cap = cap;
    size_t mask = cap - 1;
    for (size_t i = 0; i < gc_set_len; ++i) {
        PyAdamasRc* h = gc_set[i];
        size_t s = gc_hash((uintptr_t)h + (uintptr_t)PYADAMAS_RC_HDR) & mask;
        while (gc_tab[s]) s = (s + 1) & mask;
        gc_tab[s] = h;
    }
}

static PyAdamasRc* gc_tab_find(uintptr_t v) {
    if (!gc_tab_cap) return NULL;
    size_t mask = gc_tab_cap - 1;
    size_t s = gc_hash(v) & mask;
    while (gc_tab[s]) {
        if ((uintptr_t)gc_tab[s] + (uintptr_t)PYADAMAS_RC_HDR == v) return gc_tab[s];
        s = (s + 1) & mask;
    }
    return NULL;
}

void gc_mark(uintptr_t v) {
    if (v < 65536) return;
    /* Conservative scans may see tagged heap pointers; untag before lookup. */
    if (pa_nanbox_is_ptr((int64_t)v))
        v = (uintptr_t)pa_nanbox_untag_ptr((int64_t)v);
    PyAdamasRc* h = gc_tab_find(v);
    if (!h || (h->marked & PYADAMAS_RC_MARK)) return;
    h->marked |= PYADAMAS_RC_MARK;
    if (gc_cons_phase) gc_cons_note(h);
    if (gc_bg_on) gc_push_work(h); else gc_work[gc_work_len++] = h;
}

/* Fast path for statically typed heap pointers (skip address table lookup). */
static void gc_mark_direct(uintptr_t v) {
    if (!v) return;
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)(v - (uintptr_t)PYADAMAS_RC_HDR);
    if (h->rc == PYADAMAS_RC_IMMORTAL) return;
    if (!(h->marked & PYADAMAS_RC_YOUNG)) return;
    if (h->marked & PYADAMAS_RC_MARK) return;
    h->marked |= PYADAMAS_RC_MARK;
    if (gc_cons_phase) gc_cons_note(h);
    if (gc_bg_on) gc_push_work(h); else gc_work[gc_work_len++] = h;
}

PYADAMAS_NO_ASAN static void gc_scan_range(const void* begin, const void* end) {
    uintptr_t a = (uintptr_t)begin;
    uintptr_t b = (uintptr_t)end;
    if (a >= b) return;
    for (; a + sizeof(uintptr_t) <= b; a += sizeof(uintptr_t)) {
        uintptr_t v;
        memcpy(&v, (const void*)a, sizeof v);
        gc_mark(v);
    }
}

/* Bitmap mask emitted by codegen must be a conservative superset of pointer words. */
PYADAMAS_NO_ASAN static void gc_scan_masked(const void* base, const uint64_t* mask,
                                            int64_t words) {
    for (int64_t w = 0; w < words; ++w) {
        if (!(mask[w >> 6] & ((uint64_t)1 << (w & 63)))) continue;
        uintptr_t v;
        memcpy(&v, (const char*)base + (size_t)w * sizeof(uintptr_t), sizeof v);
        gc_mark(v);
    }
}

/* Spill callee-saved registers into jmp_buf so register-resident pointers are rooted. */
PYADAMAS_NO_ASAN static void gc_scan_registers(void) {
    jmp_buf regs;
    /* pa_win_setjmp only writes 80 bytes of Win64's 256-byte jmp_buf (and
       platform jmp_buf may leave tail padding untouched); zero first so stale
       stack words are never scanned as conservative GC roots. */
    memset(&regs, 0, sizeof regs);
    if (PA_C_SETJMP(regs) == 0) gc_scan_range(&regs, (char*)&regs + sizeof regs);
}

void pa_gc_scan_regs_range(const void* base, int64_t bytes) {
    gc_scan_range((const char*)base, (const char*)base + bytes);
}

#define GC_FRAMES_ALL 0
#define GC_FRAMES_TEMP 1
#define GC_FRAMES_SLOTS_EXACT 2
#define GC_FRAMES_SLOTS_CONS 3

/* Shared by live-stack scanning and parked vthread frame scanning. */
void pa_gc_scan_frames_from(PyAdamasFrame* top) {
    for (PyAdamasFrame* f = top; f; f = f->prev) {
        if (f->scan_words > 0 && f->scan_base) {
            if (f->scan_mask && !gc_conservative)
                gc_scan_masked(f->scan_base, f->scan_mask, f->scan_words);
            else
                gc_scan_range(f->scan_base,
                              (char*)f->scan_base +
                                  sizeof(uintptr_t) * (size_t)f->scan_words);
        }
        for (int64_t i = 0; i < f->n; ++i) {
            uintptr_t addr = (uintptr_t)f->slots[i];
            int64_t v = *(int64_t*)(addr & ~PA_FRAME_FLAGS);
            if (!v) continue;
            if (addr & PA_FRAME_FLAGS) gc_mark((uintptr_t)v);
            else gc_mark_direct((uintptr_t)v);
        }
    }
}

void pa_gc_mark_word(uintptr_t v) { gc_mark(v); }

/* Only scan frame-registered addresses (slots and optional masked temp area). */
static void gc_scan_frames(int mode) {
    for (PyAdamasFrame* f = pa_frame_top; f; f = f->prev) {
        if (mode == GC_FRAMES_ALL || mode == GC_FRAMES_TEMP) {
            if (f->scan_words > 0 && f->scan_base) {
                if (f->scan_mask && !gc_conservative)
                    gc_scan_masked(f->scan_base, f->scan_mask, f->scan_words);
                else
                    gc_scan_range(f->scan_base,
                                  (char*)f->scan_base +
                                      sizeof(uintptr_t) * (size_t)f->scan_words);
            }
        }
        if (mode == GC_FRAMES_TEMP) continue;
        for (int64_t i = 0; i < f->n; ++i) {
            uintptr_t addr = (uintptr_t)f->slots[i];
            uintptr_t low = addr & PA_FRAME_FLAGS;
            if (mode == GC_FRAMES_SLOTS_EXACT && low) continue;
            if (mode == GC_FRAMES_SLOTS_CONS && !low) continue;
            int64_t v = *(int64_t*)(addr & ~PA_FRAME_FLAGS);
            if (!v) continue;
            if (low) gc_mark((uintptr_t)v);
            else gc_mark_direct((uintptr_t)v);
        }
    }
}

void gc_scan_object(PyAdamasRc* h) {
    void* p = (char*)h + PYADAMAS_RC_HDR;
    switch (h->kind) {
        case PYADAMAS_RC_STR:
        case PYADAMAS_RC_BUFFER:
            break;
        case PYADAMAS_RC_LIST: {
            PyAdamasList* l = (PyAdamasList*)p;
            if (!l->data) break;
            /* Under exact-RC, kinds 0/4 are scalar/raw-float (no edges). */
            if (gc_untracked_leaves) {
                if (l->elem_kind == PA_STRVEC_KIND) {
                    PaTextArena* a = (PaTextArena*)l->heap_bits;
                    if (a->owner) { gc_mark_direct((uintptr_t)a->owner); break; }
                    for (int64_t i = 0; i < l->len; ++i)
                        if (l->data[i] > 0) gc_mark_direct((uintptr_t)l->data[i]);
                } else if (l->elem_kind == 1)
                    for (int64_t i = 0; i < l->len; ++i)
                        gc_mark_direct((uintptr_t)l->data[i]);
                else if (l->elem_kind == 2 || l->elem_kind == 3)
                    for (int64_t i = 0; i < l->len; ++i)
                        gc_mark((uintptr_t)l->data[i]);
            } else {
                for (int64_t i = 0; i < l->len; ++i) gc_mark((uintptr_t)l->data[i]);
            }
            break;
        }
        case PYADAMAS_RC_DICT: {
            PyAdamasDict* d = (PyAdamasDict*)p;
            int precise = gc_untracked_leaves;
            for (int64_t i = 0; i < d->len; ++i) {
                int64_t k = pa_dict_key_at(d, i);
                int64_t v = pa_dict_val_at(d, i);
                if (precise && d->key_own == 1)
                    gc_mark_direct((uintptr_t)k);
                else if (!precise || d->key_own == 2)
                    gc_mark((uintptr_t)k);
                if (precise && d->val_own == 1)
                    gc_mark_direct((uintptr_t)v);
                else if (!precise || d->val_own == 2)
                    gc_mark((uintptr_t)v);
            }
            break;
        }
        case PYADAMAS_RC_RANGE:
            break;
        case PYADAMAS_RC_CLOSURE:
        case PYADAMAS_RC_OBJ_GEN:
        case PYADAMAS_RC_OBJ_DATETIME:
        case PYADAMAS_RC_OBJ_TIMEDELTA:
        case PYADAMAS_RC_OBJ_PATH:
        case PYADAMAS_RC_OBJ_DEQUE:
        case PYADAMAS_RC_OBJ_FILE:
        case PYADAMAS_RC_OBJ_AWAIT:
        case PYADAMAS_RC_OBJ_TIMEOUT:
        case PYADAMAS_RC_OBJ_CLASS:
        case PYADAMAS_RC_OBJ_COMPLEX:
        case PYADAMAS_RC_OBJ_EXCVALUE:
        case PYADAMAS_RC_OBJ_TB:
        case PYADAMAS_RC_OBJ_RANDOM:
        case PYADAMAS_RC_OBJ_MATCH:
        case PYADAMAS_RC_OBJ_REGEX:
        case PYADAMAS_RC_OBJ_PROC:
        case PYADAMAS_RC_OBJ_POPEN:
        case PYADAMAS_RC_OBJ_EVENT:
        case PYADAMAS_RC_OBJ_LOCK:
        case PYADAMAS_RC_OBJ_QUEUE:
        case PYADAMAS_RC_OBJ_TASKGROUP:
        case PYADAMAS_RC_OBJ_TEMPLATE:
        case PYADAMAS_RC_OBJ_INTERP:
        case PYADAMAS_RC_OBJ_VT:
        case PYADAMAS_RC_OBJ_CHAN:
        case PYADAMAS_RC_OBJ_SEM:
        case PYADAMAS_RC_OBJ:
        case PYADAMAS_RC_INSTANCE: {
            /* Closure payload: [code, n_caps, cell...]. */
            if (h->kind == PYADAMAS_RC_CLOSURE && gc_untracked_leaves) {
                int64_t* c = (int64_t*)p;
                for (int64_t i = 0; i < c[1]; ++i) gc_mark_direct((uintptr_t)c[2 + i]);
                break;
            }
            /* Precise instance pointer bitmap emitted at (vt - 12): [magic, mask]. */
            if (h->kind == PYADAMAS_RC_INSTANCE && h->size >= 8 && !gc_conservative) {
                uintptr_t vtp = 0;
                memcpy(&vtp, p, sizeof vtp);
                if (vtp >= 65536) {
                    const uint64_t* meta = (const uint64_t*)vtp - 12;
                    if (meta[0] == 0x5041424d30303031ULL) {
                        int64_t words = h->size / (int64_t)sizeof(uintptr_t);
                        if (words > 0 && words <= 63) {
                            gc_scan_masked(p, &meta[1], words);
                            break;
                        }
                    }
                }
            }
            int64_t off0 = (h->kind == PYADAMAS_RC_INSTANCE) ? (int64_t)sizeof(uintptr_t) : 0;
            for (int64_t off = off0; off + (int64_t)sizeof(uintptr_t) <= h->size;
                 off += (int64_t)sizeof(uintptr_t)) {
                uintptr_t v;
                memcpy(&v, (const char*)p + off, sizeof v);
                if (v >= 65536) gc_mark(v);
            }
            break;
        }
        default:
            break;
    }
}

void pa_gc_add_roots(void** roots, int64_t n_roots) {
    if (!roots || n_roots <= 0) return;
    if (gc_n_globals + n_roots > gc_globals_cap) {
        int64_t ncap = gc_globals_cap ? gc_globals_cap : 64;
        while (ncap < gc_n_globals + n_roots) ncap *= 2;
        void** ns = (void**)realloc(gc_globals, sizeof(void*) * (size_t)ncap);
        if (!ns) panic_c("out of memory");
        gc_globals = ns;
        gc_globals_cap = ncap;
    }
    for (int64_t i = 0; i < n_roots; ++i) gc_globals[gc_n_globals++] = roots[i];
}

void pa_gc_init(void** roots, int64_t n_roots, void* stack_top) {
    if (getenv("PYADAMAS_GC_STATS")) {
        gc_stats_on = 1;
        atexit(gc_stats_dump);
    }
    if (getenv("PYADAMAS_GC_CONSERVATIVE")) gc_conservative = 1;
    {
        const char* st = getenv("PYADAMAS_GC_STRATEGY");
        if (st && *st) {
            gc_strategy_name = st;
            if (strcmp(st, "off") == 0 || strcmp(st, "none") == 0) {
                gc_off_req = 1;
            } else if (strstr(st, "incr")) {
                gc_incr_mark_on = 1;
                if (strstr(st, "thread")) gc_thread_req = 1;
            } else if (strcmp(st, "rc") == 0) {
                gc_off_req = 1;
            }
        }
        const char* mb = getenv("PYADAMAS_GC_THRESHOLD_MB");
        if (mb && *mb) {
            long v = strtol(mb, NULL, 10);
            if (v > 0) {
                young_threshold = (int64_t)v * 1024 * 1024;
                major_threshold = young_threshold * 4;
            }
        }
    }
    { const char* im = getenv("PYADAMAS_GC_INCR_MARK"); if (im && im[0] == '1') gc_incr_mark_on = 1; }
    { const char* th = getenv("PYADAMAS_GC_THREAD"); if (th && th[0] == '1' && gc_incr_mark_on) gc_bg_on = 1; }
    if (gc_thread_req && gc_incr_mark_on) gc_bg_on = 1;
    { const char* bs = getenv("PYADAMAS_GC_BGSTATS"); if (bs && bs[0] == '1') gc_bgstat_on = 1; }
    if (gc_bgstat_on) atexit(gc_bgstat_report);
    pa_gc_incr_mark_fast = gc_incr_mark_on;
    {
        const char* pm = getenv("PYADAMAS_HEAP_PER_M");
        int vt_m = 1;
        const char* ms = getenv("PYADAMAS_VT_M");
        if (ms) { vt_m = atoi(ms); if (vt_m < 1) vt_m = 1; }
        if (pm && pm[0] == '0') pa_heap_per_m_fast = 0;
        else if (pm && pm[0] == '1') pa_heap_per_m_fast = 1;
        else pa_heap_per_m_fast = (vt_m > 1) ? 1 : 0;
    }
#if !defined(_WIN32)
    /* Only per-M heaps accept routed releases. Initialize before starting workers. */
    pthread_mutex_init(&g_heaps[0].pend_lock, NULL);
    if (pa_heap_per_m_fast) {
        for (int i = 1; i < 16; ++i) pthread_mutex_init(&g_heaps[i].pend_lock, NULL);
    }
#endif
    if (getenv("PYADAMAS_DEBUG_ROUTE"))
        fprintf(stderr, "[route] per_m=%d\n", pa_heap_per_m_fast);
    gc_leaf_mode = !gc_conservative;
    if (gc_leaf_mode) atexit(leaf_index_shutdown);
    /* Run index selftest before roots are registered while heap is empty. */
    { const char* stenv = getenv("PYADAMAS_RC_INDEX_SELFTEST");
      if (stenv) rc_index_selftest(stenv[0] == '2'); }
    gc_globals = NULL;
    gc_n_globals = 0;
    gc_globals_cap = 0;
    pa_gc_add_roots(roots, n_roots);
    gc_stack_top = (uintptr_t)stack_top;
    if (gc_off_req || getenv("PYADAMAS_GC_DISABLE")) return;
    gc_ready = 1;
}

void pa_rc_stats_init(void) {
    if (getenv("PYADAMAS_RT_SELFTEST")) pa_rt_selftest();
    if (getenv("PYADAMAS_WEAKREF_SELFTEST")) pa_weakref_selftest();
    {
        const char* e = getenv("PYADAMAS_RC_FASTPATH");
        if (e != NULL && e[0] == '0' && e[1] == 0) rc_fastpath_on = 0;
    }
    {
        const char* e = getenv("PYADAMAS_SUFFIX_ITUP_FAST");
        if (e != NULL && e[0] == '0' && e[1] == '\0') pa_rc_suffix_itup_fast = 0;
    }
    pa_rc_mode_refresh();
    if (!getenv("PYADAMAS_RC_STATS")) return;
    rc_stats_on = 1;
    atexit(rc_stats_dump);
    pa_rc_mode_refresh();
}

/* readonly disables index maintenance while still permitting unknown values
   handled via container bitmaps/frame records; disable additionally guarantees
   exact-RC (no unknown dec calls) and untracks leaves. */
void pa_set_index_readonly(void) {
    rc_index_readonly = 1;
}

void pa_disable_unknown_index(void) {
    rc_index_off = 1;
    gc_untracked_leaves = 1;
}

void pa_gc_unref_child(void* p) {
    if (!p) return;
    PyAdamasRc* h = (PyAdamasRc*)p - 1;
    if (h->rc == PYADAMAS_RC_IMMORTAL) return;
    if (gc_phase) {
        gc_phase_dec(h, p);
        return;
    }
    pa_rc_dec(p);
}

typedef struct PyAdamasExcSave PyAdamasExcSave;
void pa_exc_free_save_chain(PyAdamasExcSave* s);

void pa_gen_slot_release(int64_t* slot, int64_t own) {
    int64_t v = *slot;
    if (!v) return;
    /* Clear outside trial/restore so repeated release is idempotent; trial and
       restore must leave the frame intact for subsequent execution. */
    if (gc_phase != GC_PHASE_TRIAL && gc_phase != GC_PHASE_RESTORE) *slot = 0;
    /* own: 1=heap, 2=unknown, 3=PyAdamasException*, 4=PyAdamasExcSave*.
       3/4 are raw malloc'd structs and must never be freed during trial/restore. */
    const bool trial_phase = gc_phase == GC_PHASE_TRIAL || gc_phase == GC_PHASE_RESTORE;
    if (own == 3) {
        if (trial_phase) return;
        exc_free((PyAdamasException*)(uintptr_t)v);
        *slot = 0;
        return;
    }
    if (own == 4) {
        if (trial_phase) return;
        pa_exc_free_save_chain((PyAdamasExcSave*)(uintptr_t)v);
        *slot = 0;
        return;
    }
    if (own == 2) pa_rc_dec_unknown(v);
    else pa_rc_dec((void*)(uintptr_t)v);
}

void gc_drain(void) {
    while (gc_work_len) gc_scan_object(gc_work[--gc_work_len]);
}

static void gc_incr_finish(void) {
    gc_defer_flush();
    if (gc_bg_on) {
        double _t0 = gc_bgstat_on ? gc_now_ms() : 0.0;
        atomic_store_explicit(&gc_bg_stop, 1, memory_order_release);
        while (!atomic_load_explicit(&gc_bg_done, memory_order_acquire)) { }
        atomic_store_explicit(&gc_bg_stop, 0, memory_order_release);
        if (gc_bgstat_on) { gc_bg_term_ms += gc_now_ms() - _t0; gc_bg_terms++; }
    }
    /* Recompute old_bytes from live objects rather than accumulating. */
    int64_t live_bytes = 0, freed = 0;
    for (size_t i = 0; i < gc_set_len; ++i) {
        PyAdamasRc* h = gc_set[i];
        if (!h) { ++freed; continue; }
        /* Preserve PYADAMAS_RC_DEL_CALLED across collections (resurrected objects). */
        h->marked = (uint8_t)(h->marked & PYADAMAS_RC_DEL_CALLED);
        live_bytes += h->size + PYADAMAS_RC_HDR;
    }
    old_bytes = live_bytes;
    /* Reset gc_phase before draining gc_pend so pa_rc_dec frees directly
       instead of re-enqueueing into gc_pend indefinitely. */
    gc_phase = GC_PHASE_NONE;
    pa_rc_mode_refresh();
    gc_mark_sweep = 0;
    gc_incr_state = 0;
    gc_incr_remaining = 0;
    pa_rc_mode_refresh();
    __atomic_store_n(&gc_need_check, 0, __ATOMIC_RELAXED);
    gc_set = NULL;
    gc_set_len = 0;
    gc_tab = NULL;
    gc_tab_cap = 0;
    gc_work = NULL;
    gc_work_len = 0;
    gc_sweeping = 0;
    int64_t pend_n = gc_pend_len;
    gc_pend_len = 0;
    for (int64_t i = 0; i < pend_n; ++i) pa_rc_dec(gc_pend[i]);
    stat_gc_live = old_bytes;
    alloc_since_gc = 0;
    {
        int64_t live = old_bytes;
        int64_t roots = (int64_t)temp_len * (int64_t)sizeof(void*);
        int64_t target = live + (live + roots);
        if (target < (int64_t)PYADAMAS_GC_THRESHOLD)
            target = (int64_t)PYADAMAS_GC_THRESHOLD;
        young_threshold = target;
    }
    /* Back off only after two consecutive empty sweeps. */
    alloc_since_major = 0;
    if (freed) gc_zero_free_streak = 0;
    else if (gc_zero_free_streak < 3) ++gc_zero_free_streak;
    int64_t mt = old_bytes * (gc_zero_free_streak >= 2 ? 1 << gc_zero_free_streak : 2);
    const int64_t floor = 4 * (int64_t)PYADAMAS_GC_THRESHOLD;
    major_threshold = mt < floor ? floor : mt;
    if (gc_stats_on) gc_major_freed = freed;
}

/* New allocations during marking are not in gc_set and must not receive
   PYADAMAS_RC_MARK (they stay live outside this cycle and rely on RC). */
void gc_alloc_black(PyAdamasRc* h) {
    (void)h;
}

/* Buffered write barrier: must be flushed before entering sweep. */
#define GC_WB_CAP 4096
static int64_t gc_wb_buf[GC_WB_CAP];
static size_t gc_wb_len;

static void gc_wb_flush(void) {
    size_t n = gc_wb_len;
    gc_wb_len = 0;
    for (size_t i = 0; i < n; ++i) gc_mark((uintptr_t)gc_wb_buf[i]);
}

void gc_write_barrier(int64_t v) {
    if (gc_incr_state != 1) return;
    if (!v) return;
    gc_wb_buf[gc_wb_len++] = v;
    if (gc_wb_len == GC_WB_CAP) gc_wb_flush();
}

void pa_gc_write_barrier(int64_t v) { gc_write_barrier(v); }

#if !defined(_WIN32)
static void* gc_bg_marker(void* arg) {
    (void)arg;
    gc_in_bg_marker = 1;
    gc_tl_len = 0;
    for (;;) {
        if (atomic_load_explicit(&gc_bg_stop, memory_order_acquire)) break;
        PyAdamasRc* h = NULL;
        if (gc_tl_len) {
            h = gc_tl_stack[--gc_tl_len];
        } else {
            gc_wq_acquire();
            if (gc_work_len) h = gc_work[--gc_work_len];
            gc_wq_release();
        }
        if (!h) break;
        gc_scan_object(h);
        if (gc_stats_on) ++gc_incr_objs;
    }
    /* Return remaining local work to the shared stack before exiting. */
    if (gc_tl_len) {
        gc_wq_acquire();
        for (size_t i = 0; i < gc_tl_len && gc_work_len < gc_work_buf_cap; ++i)
            gc_work[gc_work_len++] = gc_tl_stack[i];
        gc_tl_len = 0;
        gc_wq_release();
    }
    gc_in_bg_marker = 0;
    atomic_store_explicit(&gc_bg_done, 1, memory_order_release);
    return NULL;
}
#endif

static void gc_bgstat_report(void) {
    fprintf(stderr, "[bgstats] spawns=%lld spawn_ms=%.2f | term_waits=%lld term_ms=%.2f\n",
            (long long)gc_bg_spawns, gc_bg_spawn_ms, (long long)gc_bg_terms, gc_bg_term_ms);
}

static void gc_bg_spawn(void) {
#if defined(_WIN32)
    /* Background marker thread disabled on Win64; use incremental marking. */
    gc_bg_on = 0;
#else
    pthread_t t;
    atomic_store_explicit(&gc_bg_done, 0, memory_order_release);
    double _t0 = gc_bgstat_on ? gc_now_ms() : 0.0;
    if (pthread_create(&t, NULL, gc_bg_marker, NULL) != 0) { gc_bg_on = 0; return; }
    pthread_detach(t);
    if (gc_bgstat_on) { gc_bg_spawn_ms += gc_now_ms() - _t0; gc_bg_spawns++; }
#endif
}

/* Two-phase sweep: release all white outgoing edges and invalidate weakrefs
   before freeing the first body so sliced sweeps never expose dangling refs. */
static void gc_begin_sweep(void) {
    gc_phase = GC_PHASE_SWEEP;
    gc_sweeping = 1;
    pa_rc_mode_refresh();
    for (size_t i = 0; i < gc_set_len; ++i) {
        PyAdamasRc* h = gc_set[i];
        if ((h->marked & PYADAMAS_RC_MARK) || h->rc == PYADAMAS_RC_IMMORTAL) continue;
        void* p = (char*)h + PYADAMAS_RC_HDR;
        if (__builtin_expect(pa_weak_hook != NULL, 0)) pa_weak_hook(p);
        if (pa_rc_release_of(h)) pa_rc_release_of(h)(p);
    }
}

static void gc_sweep_major(size_t budget) {
    while (gc_incr_sweep_pos < gc_set_len && budget-- > 0) {
        size_t pos = gc_incr_sweep_pos++;
        PyAdamasRc* h = gc_set[pos];
        if (gc_stats_on && gc_incr_state) ++gc_incr_objs;
        if ((h->marked & PYADAMAS_RC_MARK) || h->rc == PYADAMAS_RC_IMMORTAL) continue;
        if (rc_stats_on) ++stat_gc_freed;
        gc_free_body(h);
        gc_set[pos] = NULL;
    }
    if (gc_incr_sweep_pos == gc_set_len) gc_incr_finish();
}

static void gc_stats_major_slice(double start, int step) {
    double ms = gc_now_ms() - start;
    gc_major_ms += ms;
    if (step) { ++gc_incr_calls; gc_incr_ms += ms; }
    if (!gc_incr_state) gc_stats_report(1, gc_major_size, gc_major_freed, gc_major_ms);
}

static void gc_incr_advance(void);
static void gc_incr_step_body(void) {
    double start = gc_stats_on ? gc_now_ms() : 0;
    gc_incr_advance();
    if (gc_stats_on) gc_stats_major_slice(start, 1);
}

/* Keep the retry countdown when collection permission is unavailable. */
void gc_incr_step(void) {
    if (!pa_vt_gc_may_collect()) { gc_incr_remaining = GC_INCR_STRIDE; return; }
    gc_incr_step_body();
    pa_vt_gc_leave();
}
static void gc_incr_advance(void) {
    gc_incr_remaining = GC_INCR_STRIDE;
    __atomic_store_n(&gc_need_check, 1, __ATOMIC_RELAXED);
    int budget = GC_MARK_BUDGET;
    if (gc_incr_state == 1) {
        if (gc_bg_on) {
            /* Drain post-exit barrier residue synchronously instead of respawning. */
            if (!atomic_load_explicit(&gc_bg_done, memory_order_acquire)) return;
            gc_wb_flush();
            gc_wq_acquire();
            budget = (int)gc_work_len;
            gc_wq_release();
            while (budget-- > 0) {
                PyAdamasRc* wh = NULL;
                gc_wq_acquire();
                if (gc_work_len) wh = gc_work[--gc_work_len];
                gc_wq_release();
                if (!wh) break;
                gc_scan_object(wh);
                if (gc_stats_on) ++gc_incr_objs;
            }
            gc_wq_acquire();
            budget = (int)gc_work_len;
            gc_wq_release();
            if (budget > 0) return;
        } else {
            while (gc_work_len && budget-- > 0) { gc_scan_object(gc_work[--gc_work_len]); if (gc_stats_on) ++gc_incr_objs; }
        }
        if (gc_work_len == 0) {
            gc_wb_flush();
            if (gc_work_len) return;
            gc_begin_sweep();
            gc_sweep_major(gc_set_len);
        }
        return;
    }
    gc_sweep_major(GC_SWEEP_BUDGET);
}

static void gc_scan_roots_split(void) {
    gc_scan_frames(GC_FRAMES_SLOTS_EXACT);
    gc_drain();
    gc_cons_phase = 1;
    gc_cons_src = 0;
    gc_scan_frames(GC_FRAMES_TEMP);
    gc_drain();
    gc_cons_src = 1;
    gc_scan_frames(GC_FRAMES_SLOTS_CONS);
    gc_drain();
    gc_cons_src = 2;
    gc_scan_registers();
    pa_vt_gc_scan_parked_regs();
    gc_drain();
    gc_cons_phase = 0;
}

double gc_now_ms(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec * 1e3 + (double)ts.tv_nsec / 1e6;
}

void gc_free_body(PyAdamasRc* h) {
    /* Sweep bypasses dtors, so weakref nodes must unlink themselves here. */
    if (h->kind == PYADAMAS_RC_WEAKREF) pa_weakref_dtor_forward((char*)h + PYADAMAS_RC_HDR);
    rc_unlink(h);
    if (pa_rc_kind_is_obj_payload(h->kind))
        free_attached_exception((char*)h + PYADAMAS_RC_HDR, h->size);
    if (h->kind == PYADAMAS_RC_LIST) {
        PyAdamasList* l = (PyAdamasList*)((char*)h + PYADAMAS_RC_HDR);
        if (l->data != list_inline_at(l)) free(l->data);
        free(l->heap_bits);
        l->heap_bits = NULL;
    } else if (h->kind == PYADAMAS_RC_DICT) {
        PyAdamasDict* d = (PyAdamasDict*)((char*)h + PYADAMAS_RC_HDR);
        free(d->entries);
        free(d->order);
        free(d->index);
    } else if (h->kind == PYADAMAS_RC_STR) {
        str_cp_index_free((PyAdamasStr*)((char*)h + PYADAMAS_RC_HDR));
    } else if (h->kind == PYADAMAS_RC_BUFFER) {
        pa_buffer_release_data((char*)h + PYADAMAS_RC_HDR);
    }
#if !PA_INST_POOL_OFF
    if (h->kind == PYADAMAS_RC_INSTANCE && inst_pool_put(h)) return;
#endif
    PA_DBG_FREE(h);
}

/* Shutdown-only variant that skips rc_unlink because the index is dropped whole. */
static void gc_free_body_fast_exit(PyAdamasRc* h) {
    if (h->kind == PYADAMAS_RC_WEAKREF) pa_weakref_dtor_forward((char*)h + PYADAMAS_RC_HDR);
    if (pa_rc_kind_is_obj_payload(h->kind))
        free_attached_exception((char*)h + PYADAMAS_RC_HDR, h->size);
    if (h->kind == PYADAMAS_RC_LIST) {
        PyAdamasList* l = (PyAdamasList*)((char*)h + PYADAMAS_RC_HDR);
        if (l->data != list_inline_at(l)) free(l->data);
        free(l->heap_bits);
    } else if (h->kind == PYADAMAS_RC_DICT) {
        PyAdamasDict* d = (PyAdamasDict*)((char*)h + PYADAMAS_RC_HDR);
        free(d->entries);
        free(d->order);
        free(d->index);
    } else if (h->kind == PYADAMAS_RC_STR) {
        str_cp_index_free((PyAdamasStr*)((char*)h + PYADAMAS_RC_HDR));
    } else if (h->kind == PYADAMAS_RC_BUFFER) {
        pa_buffer_release_data((char*)h + PYADAMAS_RC_HDR);
    }
    /* Instance blocks are slab slices and must return to the pool, not free(). */
#if !PA_INST_POOL_OFF
    if (h->kind == PYADAMAS_RC_INSTANCE && inst_pool_put(h)) return;
#endif
    PA_DBG_FREE(h);
}

static int pa_rt_fast_exit_on(void) {
    static int on = -1;
    if (on < 0) {
        const char* e = getenv("PYADAMAS_FAST_EXIT");
        on = !(e != NULL && e[0] == '0' && e[1] == '\0');
    }
    return on;
}

static void gc_collect_body(int major);
void gc_collect(int major) {
    if (gc_phase) return;
    if (getenv("PYADAMAS_VT_GC_PREEMPT_DEBUG")) fprintf(stderr, "[gc] collect major=%d\n", major);
    /* Defer collection while cascading destructors or rc_trash hold live child refs. */
    if (__builtin_expect(rc_destroy_depth != 0 || rc_trash_len != 0, 0)) return;
    if (!pa_vt_gc_may_collect()) return;
    /* A parked owner may be inside a destructor with a detached batch. */
    if (!pa_heap_per_m_fast || !pa_heap()->pend_draining) gc_collect_body(major);
    pa_vt_gc_leave();
}
static void gc_collect_body(int major) {
    if (!gc_ready || !heap_head || !gc_stack_top) {
        alloc_since_gc = 0;
        return;
    }
    double st0 = 0;
    if (gc_stats_on) {
        st0 = gc_now_ms();
        for (int i = 0; i < 3; ++i) {
            gc_cons_objs[i] = 0;
            gc_cons_bytes[i] = 0;
        }
    }
    double t0 = 0, t1 = 0, t2 = 0, t3 = 0, t4 = 0, t5 = 0, t6 = 0;
    if (getenv("PYADAMAS_GC_TIMING")) t0 = gc_now_ms();

    if (major) {
        gc_reserve_set(gc_tracked_count);
        gc_set_len = 0;
        for (PyAdamasRc* h = heap_head; h; h = h->next) {
            h->marked = (uint8_t)(PYADAMAS_RC_YOUNG |
                                 (h->marked & PYADAMAS_RC_DEL_CALLED));
            gc_set_buf[gc_set_len++] = h;
        }
        young_len = 0;
        old_bytes = 0;
    } else {
        gc_reserve_set(young_len);
        if (young_len) memcpy(gc_set_buf, young_buf, sizeof(PyAdamasRc*) * young_len);
        gc_set_len = young_len;
        young_len = 0;
    }
    gc_set = gc_set_buf;
    if (gc_set_len == 0) {
        alloc_since_gc = 0;
        return;
    }
    if (rc_stats_on) {
        stat_gc_runs++;
        if (major) stat_gc_major++;
        else stat_gc_minor++;
    }
    if (gc_set_len > gc_work_buf_cap) {
        free(gc_work_buf);
        gc_work_buf = (PyAdamasRc**)malloc(sizeof(PyAdamasRc*) * gc_set_len);
        if (!gc_work_buf) panic_c("out of memory");
        gc_work_buf_cap = gc_set_len;
    }
    gc_work = gc_work_buf;
    gc_work_len = 0;
    gc_tab_build();
    /* IMMORTAL objects may live only in C statics (e.g. sys streams), so mark
       them explicitly before trial deletion or sweep. */
    for (size_t i = 0; i < gc_set_len; ++i) {
        PyAdamasRc* ih = gc_set[i];
        if (ih->rc == PYADAMAS_RC_IMMORTAL)
            gc_mark((uintptr_t)ih + (uintptr_t)PYADAMAS_RC_HDR);
    }
    /* A major collection cannot infer these roots from positive RC alone.
       Workers are quiescent; mark only entries in this collection set. */
    if (major && pa_heap_per_m_fast) {
        PaHeap* hp = pa_heap();
        pending_lock(hp);
        for (PaPendingBatch* b = pending_head(hp); b; b = b->next)
            for (size_t i = 0; i < b->len; ++i) gc_mark((uintptr_t)(b->items[i] + 1));
        pending_unlock(hp);
    }
    if (t0) t1 = gc_now_ms();

    gc_mark_sweep = major;
    if (major) {
        gc_incr_sweep_pos = 0;
        if (gc_stats_on) {
            gc_major_size = gc_set_len;
            gc_major_ms = 0;
            gc_stats_roots(1);
        }
        for (int64_t i = 0; i < gc_n_globals; ++i)
            gc_mark((uintptr_t)*(void**)gc_globals[i]);
        pa_exc_mark_saved();
        for (int64_t i = 0; i < temp_len; ++i) gc_mark((uintptr_t)temp_stack[i]);
        if (gc_stats_on && !gc_incr_mark_on) gc_scan_roots_split();
        else {
            gc_scan_frames(GC_FRAMES_ALL);
            gc_scan_registers();
            pa_vt_gc_scan_parked_regs();
        }
        pa_vt_gc_scan();
        if (t0) t2 = gc_now_ms();
        if (gc_incr_mark_on) {
            gc_incr_state = 1;
            gc_incr_remaining = GC_INCR_STRIDE;
            __atomic_store_n(&gc_need_check, 1, __ATOMIC_RELAXED);
            gc_phase = GC_PHASE_INCR_MARK;
            pa_rc_mode_refresh();
            if (gc_bg_on) gc_bg_spawn();
        } else {
            gc_wb_flush();
            gc_drain();
            gc_begin_sweep();
            if (gc_set_len < GC_INCR_MIN_SET) {
                gc_sweep_major(gc_set_len);
            } else {
                gc_incr_state = 2;
                gc_incr_remaining = GC_INCR_STRIDE;
                __atomic_store_n(&gc_need_check, 1, __ATOMIC_RELAXED);
                gc_phase = GC_PHASE_INCR_MARK;
                pa_rc_mode_refresh();
            }
        }
        if (gc_stats_on) gc_stats_major_slice(st0, 0);
        if (t0) fprintf(stderr, "[gc] major roots=%.2f ms state=%d\n", t2 - t1, gc_incr_state);
        return;
    } else {
        gc_phase = GC_PHASE_TRIAL;
        pa_rc_mode_refresh();
        for (size_t i = 0; i < gc_set_len; ++i) {
            PyAdamasRc* h = gc_set[i];
            if (pa_rc_release_of(h)) pa_rc_release_of(h)((char*)h + PYADAMAS_RC_HDR);
        }
        if (t0) t2 = gc_now_ms();

        /* After trial decrement, rc > 0 marks external roots (IMMORTAL uses INT64_MIN). */
        for (size_t i = 0; i < gc_set_len; ++i) {
            PyAdamasRc* h = gc_set[i];
            if ((h->rc > 0 || h->rc == PYADAMAS_RC_IMMORTAL) &&
                !(h->marked & PYADAMAS_RC_MARK)) {
                h->marked |= PYADAMAS_RC_MARK;
                gc_work[gc_work_len++] = h;
            }
        }
        if (!gc_untracked_leaves) {
            if (gc_stats_on) {
                gc_stats_roots(1);
                gc_scan_roots_split();
            } else {
                gc_scan_frames(GC_FRAMES_ALL);
                gc_scan_registers();
                pa_vt_gc_scan_parked_regs();
            }
            pa_vt_gc_scan();
        } else if (gc_stats_on) {
            gc_stats_roots(0);
        }
        gc_drain();
        if (t0) t3 = gc_now_ms();

        gc_phase = GC_PHASE_RESTORE;
        pa_rc_mode_refresh();
        for (size_t i = 0; i < gc_set_len; ++i) {
            PyAdamasRc* h = gc_set[i];
            if ((h->marked & PYADAMAS_RC_MARK) && pa_rc_release_of(h))
                pa_rc_release_of(h)((char*)h + PYADAMAS_RC_HDR);
        }
        if (t0) t4 = gc_now_ms();
    }

    gc_begin_sweep();
    int64_t freed = 0;
    for (size_t i = 0; i < gc_set_len; ++i) {
        PyAdamasRc* h = gc_set[i];
        if (h->rc == PYADAMAS_RC_IMMORTAL) continue;
        if (h->marked & PYADAMAS_RC_MARK) continue;
        if (rc_stats_on) stat_gc_freed++;
        freed++;
        gc_free_body(h);
        /* Clear freed slot so promotion below never dereferences freed memory. */
        gc_set[i] = NULL;
    }
    gc_sweeping = 0;
    gc_phase = GC_PHASE_NONE;
    pa_rc_mode_refresh();
    gc_mark_sweep = 0;
    if (t0) t5 = gc_now_ms();

    for (size_t i = 0; i < gc_set_len; ++i) {
        PyAdamasRc* h = gc_set[i];
        if (!h) continue;
        h->marked = (uint8_t)(h->marked & PYADAMAS_RC_DEL_CALLED);
        old_bytes += h->size + PYADAMAS_RC_HDR;
    }
    for (size_t i = 0; i < gc_pend_len; ++i) pa_rc_dec(gc_pend[i]);
    gc_pend_len = 0;
    if (t0) t6 = gc_now_ms();

    size_t n_set = gc_set_len;
    gc_set = NULL;
    gc_set_len = 0;
    gc_tab = NULL;
    gc_tab_cap = 0;
    gc_work = NULL;
    gc_work_len = 0;
    stat_gc_live = old_bytes;
    alloc_since_gc = 0;
    {
        int64_t live = old_bytes;
        int64_t roots = (int64_t)temp_len * (int64_t)sizeof(void*);
        int64_t target = live + (live + roots);   /* GOGC=100 */
        if (target < (int64_t)PYADAMAS_GC_THRESHOLD)
            target = (int64_t)PYADAMAS_GC_THRESHOLD;
        young_threshold = target;
    }
    if (gc_stats_on) gc_stats_report(0, n_set, freed, gc_now_ms() - st0);
    if (t0)
        fprintf(stderr,
                "[gc] %s n=%llu freed=%lld live=%lld tab=%.2f trial=%.2f mark=%.2f "
                "restore=%.2f sweep=%.2f pend=%.2f ms\n",
                major ? "major" : "minor", (unsigned long long)n_set, (long long)freed,
                (long long)old_bytes, t1 - t0, t2 - t1, t3 - t2, t4 - t3, t5 - t4,
                t6 - t5);
}

void pa_gc_collect(void) { gc_collect(1); }

void pa_gc_shutdown(void) {
    pa_class_names_shutdown();
    pa_any_stats_dump();
    pa_heap_drain_all();
    /* Finish any in-progress incremental sweep before whole-heap release. */
    while (gc_incr_state) gc_incr_step_body();
    pa_exc_detach_values();
    pa_sys_argv_shutdown();
    /* Release cached float boxes before sweeping the heap chain. */
    pa_any_float_cache_shutdown();
    /* Run sweep-phase release before freeing containers so untracked leaves
       (e.g. strings) are decremented and freed instead of leaking. */
    gc_sweeping = 1;
    gc_mark_sweep = 1;
    gc_wb_flush();
    gc_phase = GC_PHASE_SWEEP;
    pa_rc_mode_refresh();
    /* Skip release pass if no untracked/leaf objects were ever allocated. */
    if (__builtin_expect(__atomic_load_n(&gc_untracked_seen, __ATOMIC_RELAXED) || !rc_fastpath_on, 1)) {
        for (PyAdamasRc* h = heap_head; h; h = h->next) {
            if (pa_rc_release_of(h)) pa_rc_release_of(h)((char*)h + PYADAMAS_RC_HDR);
        }
    }
    gc_phase = GC_PHASE_NONE;
    pa_rc_mode_refresh();
    gc_mark_sweep = 0;
    /* Drain gc_pend before freeing heap_head (incremental marking can enqueue
       tracked objects into gc_pend). */
    {
        size_t pn = gc_pend_len;
        gc_pend_len = 0;
        for (size_t i = 0; i < pn; ++i) pa_rc_dec(gc_pend[i]);
    }
    if (pa_heap_per_m_fast) pa_heap_drain_all();
    if (!pa_heap_per_m_fast && pa_rt_fast_exit_on()) {
        while (heap_head) {
            PyAdamasRc* h = heap_head;
            heap_head = h->next;
            gc_free_body_fast_exit(h);
        }
        /* Drop stale index pages now so shutdown temp probes cannot hit freed blocks. */
        if (rc_index_off == 0) {
            leaf_index_shutdown();
            rc_page_shutdown();
        }
    } else {
        while (heap_head) gc_free_body(heap_head);
    }
    gc_sweeping = 0;
    alloc_since_gc = 0;
    alloc_since_major = 0;
    old_bytes = 0;
    young_len = 0;
    free(young_buf);
    young_buf = NULL;
    young_cap = 0;
    free(gc_globals);
    gc_globals = NULL;
    gc_n_globals = 0;
    gc_globals_cap = 0;
    free(gc_work_buf);
    gc_work_buf = NULL;
    gc_work_buf_cap = 0;
    free(gc_set_buf);
    gc_set_buf = NULL;
    gc_set_buf_cap = 0;
    free(gc_tab_buf);
    gc_tab_buf = NULL;
    gc_tab_buf_cap = 0;
    free(gc_pend);
    gc_pend = NULL;
    gc_pend_len = 0;
    gc_pend_cap = 0;
    /* Free allocator caches to keep LeakSanitizer clean. */
    for (int i = 0; i < STR_POOL_CLASSES; ++i) {
        while (str_pool[i]) {
            PyAdamasRc* h = str_pool[i];
            str_pool[i] = h->next;
            free(h);
        }
        str_pool_count[i] = 0;
    }
    str_slab_shutdown();
    pa_text_shutdown();
    str_sso_budget = STR_POOL_MAX_SMALL;
    pa_gen_release_report();
    while (list_pool) {
        PyAdamasRc* h = list_pool;
        list_pool = h->next;
        free(h);
    }
    list_pool_count = 0;
    while (pa_list_inline_pool) {
        PyAdamasRc* h = pa_list_inline_pool;
        pa_list_inline_pool = h->next;
        free(h);
    }
    pa_list_inline_pool_count = 0;
    while (pa_list_inline4_pool) {
        PyAdamasRc* h = pa_list_inline4_pool;
        pa_list_inline4_pool = h->next;
        free(h);
    }
    pa_list_inline4_pool_count = 0;
    while (pa_tuple_itup_pool) {
        PyAdamasRc* h = pa_tuple_itup_pool;
        pa_tuple_itup_pool = h->next;
        free(h);
    }
    pa_tuple_itup_pool_count = 0;
    while (float_box_pool) {
        PyAdamasRc* h = float_box_pool;
        float_box_pool = h->next;
        free(h);
    }
    float_box_pool_count = 0;
    /* In per-M mode, shut down every M's index tables and the shared table. */
    if (pa_heap_per_m_fast) {
        int64_t saved = pa_cur_m;
        for (int m = 0; m < 16; ++m) {
            pa_cur_m = m;
            leaf_index_shutdown();
            rc_page_shutdown();
        }
        int csaved = idx_ctx_shared;
        idx_ctx_shared = 1;
        leaf_index_shutdown();
        rc_page_shutdown();
        idx_ctx_shared = csaved;
        pa_cur_m = saved;
    }
    for (int i = 0; i < dict_pool_count; ++i) {
        free(dict_pool[i].entries);
        free(dict_pool[i].order);
        free(dict_pool[i].index);
        free(dict_pool[i].h);
    }
    dict_pool_count = 0;
    pa_list_buf_pool_shutdown();
    free(rc_trash);
    rc_trash = NULL;
    rc_trash_len = 0;
    rc_trash_cap = 0;
    pa_exc_shutdown();
}
