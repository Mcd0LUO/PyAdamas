/* RC and exception diagnostic wrappers closing runtime/rt_diag.c (9/9 exports).
   Allocation filter decisions run as kernels. */
#if defined(__linux__)
#define _GNU_SOURCE 1
#include <dlfcn.h>
#endif
#include <unwind.h>
#include "rt_internal.h"

extern int64_t kernel_rt_diag_alloc_skip(int64_t size, int64_t min_size,
                                         int64_t kind, int64_t kind_filter);

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))
// Runtime RC/exception ownership diagnostics (enabled via PYADAMAS_* env vars).
// dlfcn.h must precede rt_internal.h so _GNU_SOURCE exposes Dl_info.
#if defined(__linux__)
#define _GNU_SOURCE 1
#include <dlfcn.h>
#endif

#include <unwind.h>


#define DIAG_MAX 65536
#define DIAG_DEPTH_MAX 8

typedef enum {
    DIAG_FREE = 0,   /* slot empty */
    DIAG_LIVE = 1,   /* object live */
    DIAG_DEAD = 2    /* freed; retained for dangling-pointer detection */
} DiagState;

typedef struct {
    void* ptr;
    int64_t id;
    int64_t size;
    int32_t kind;
    int32_t state;
    void* alloc_pc;              /* allocation site (first frame) */
    void* free_pc;               /* free site (first frame) */
    char alloc_site[192];        /* full allocation call chain */
} DiagSlot;

/* Lazily malloc per-thread (~14 MB table) so disabled diagnostics add zero static TLS cost. */
static __thread DiagSlot* diag_tab;
static DiagSlot* diag_tab_get(void) {
    if (!diag_tab) diag_tab = (DiagSlot*)calloc(DIAG_MAX, sizeof(DiagSlot));
    return diag_tab;
}
static __thread int64_t diag_seq;
static __thread int64_t diag_nlive;
static __thread int64_t diag_dead;
static __thread int64_t diag_overflow;
static __thread int64_t diag_bytes_live;

int pa_diag_rc_on = -1;   /* fast-path inline guard for rt_core */
static __thread int64_t diag_min_size;
static __thread int diag_kind_filter = -1;
static __thread int diag_depth = 3;

/* independent exception tracing switch */
static __thread int diag_exc_on = -1;
typedef struct {
    PyAdamasException* e;
    int64_t id;
    void* alloc_pc;
} DiagExcSlot;
static __thread DiagExcSlot* diag_exc;
static DiagExcSlot* diag_exc_get(void) {
    if (!diag_exc) diag_exc = (DiagExcSlot*)calloc(DIAG_MAX, sizeof(DiagExcSlot));
    return diag_exc;
}
static __thread int64_t diag_exc_seq;
static __thread int64_t diag_exc_nlive;
static __thread int64_t diag_exc_overflow;

int pa_debug_lookup_pc(uintptr_t pc, const char** file, const char** func, int32_t* line);

static void diag_report(void);

/* Snapshot live objects at a point in time to separate leaks from shutdown cleanup.
 * Note: records are keyed by address, so address reuse aliases old events to new objects. */
void pa_diag_snapshot(const char* when) {
    int64_t n = 0, bytes = 0;
    DiagSlot* tab = diag_tab_get();
    if (tab)
        for (size_t i = 0; i < DIAG_MAX; ++i)
            if (tab[i].state == DIAG_LIVE) { ++n; bytes += tab[i].size; }
    fprintf(stderr, "[diag] snapshot %s: %lld live / %lld bytes\n",
            when, (long long)n, (long long)bytes);
}

static const char* diag_kind_name(int32_t k) {
    switch (k) {
        case PYADAMAS_RC_STR: return "str";
        case PYADAMAS_RC_LIST: return "list";
        case PYADAMAS_RC_DICT: return "dict";
        case PYADAMAS_RC_OBJ: return "obj";
        case PYADAMAS_RC_OBJ_GEN: return "obj_gen";
        case PYADAMAS_RC_OBJ_DATETIME: return "obj_datetime";
        case PYADAMAS_RC_OBJ_TIMEDELTA: return "obj_timedelta";
        case PYADAMAS_RC_OBJ_PATH: return "obj_path";
        case PYADAMAS_RC_OBJ_DEQUE: return "obj_deque";
        case PYADAMAS_RC_OBJ_FILE: return "obj_file";
        case PYADAMAS_RC_OBJ_AWAIT: return "obj_await";
        case PYADAMAS_RC_OBJ_TIMEOUT: return "obj_timeout";
        case PYADAMAS_RC_OBJ_CLASS: return "obj_class";
        case PYADAMAS_RC_OBJ_COMPLEX: return "obj_complex";
        case PYADAMAS_RC_OBJ_EXCVALUE: return "obj_excvalue";
        case PYADAMAS_RC_OBJ_TB: return "obj_tb";
        case PYADAMAS_RC_OBJ_RANDOM: return "obj_random";
        case PYADAMAS_RC_OBJ_MATCH: return "obj_match";
        case PYADAMAS_RC_OBJ_REGEX: return "obj_regex";
        case PYADAMAS_RC_OBJ_PROC: return "obj_proc";
        case PYADAMAS_RC_OBJ_POPEN: return "obj_popen";
        case PYADAMAS_RC_OBJ_EVENT: return "obj_event";
        case PYADAMAS_RC_OBJ_LOCK: return "obj_lock";
        case PYADAMAS_RC_OBJ_QUEUE: return "obj_queue";
        case PYADAMAS_RC_OBJ_TASKGROUP: return "obj_taskgroup";
        case PYADAMAS_RC_OBJ_TEMPLATE: return "obj_template";
        case PYADAMAS_RC_OBJ_INTERP: return "obj_interp";
        case PYADAMAS_RC_OBJ_VT: return "obj_vt";
        case PYADAMAS_RC_OBJ_CHAN: return "obj_chan";
        case PYADAMAS_RC_OBJ_SEM: return "obj_sem";
        case PYADAMAS_RC_STRUCT: return "struct";
        case PYADAMAS_RC_JSONNULL: return "jsonnull";
        case PYADAMAS_RC_JSONBOOL: return "jsonbool";
        case PYADAMAS_RC_ANYINT: return "anyint";
        default: return "other";
    }
}

static int diag_kind_from_env(const char* v) {
    if (!v) return -1;
    if (!strcmp(v, "str")) return PYADAMAS_RC_STR;
    if (!strcmp(v, "list")) return PYADAMAS_RC_LIST;
    if (!strcmp(v, "dict")) return PYADAMAS_RC_DICT;
    if (!strcmp(v, "obj")) return PYADAMAS_RC_OBJ;
    if (!strcmp(v, "obj_gen")) return PYADAMAS_RC_OBJ_GEN;
    if (!strcmp(v, "struct")) return PYADAMAS_RC_STRUCT;
    return -1;
}

/* Format return address as "func (file:line)", falling back to module offset. */
static void diag_sym(void* pc, char* out, size_t n) {
    out[0] = '\0';
    if (!pc) {
        snprintf(out, n, "?");
        return;
    }
#if defined(__linux__)
    Dl_info info;
    if (dladdr(pc, &info) && info.dli_sname) {
        snprintf(out, n, "%s", info.dli_sname);
        return;
    }
#endif
    snprintf(out, n, "%p", pc);
}

/* Attribute call sites via _Unwind_Backtrace (.eh_frame); keep only generated-code frames. */
typedef struct {
    char buf[512];
    size_t used;
    int skip;      /* skip leading internal frames */
    int max_frames;
    int n;
} DiagWalk;

static _Unwind_Reason_Code diag_walk_cb(struct _Unwind_Context* ctx, void* arg) {
    DiagWalk* w = (DiagWalk*)arg;
    uintptr_t ip = (uintptr_t)_Unwind_GetIP(ctx);
    if (!ip) return _URC_END_OF_STACK;
    if (w->skip > 0) {
        --w->skip;
        return _URC_NO_REASON;
    }
    const char* file;
    const char* func;
    int32_t line;
    /* Prefer generated-code line table; fall back to dladdr. */
    char sym[192];
    if (pa_debug_lookup_pc(ip, &file, &func, &line)) {
        const char* base = strrchr(file, '/');
        snprintf(sym, sizeof sym, "%s (%s:%d)", func, base ? base + 1 : file, (int)line);
    } else {
        char raw[96];
        diag_sym((void*)ip, raw, sizeof raw);
        if (!strcmp(raw, "?") || raw[0] == '0') return _URC_NO_REASON;
        snprintf(sym, sizeof sym, "%s", raw);
    }
    int w2 = snprintf(w->buf + w->used, sizeof(w->buf) - w->used,
                      "%s%s", w->used ? " <- " : "", sym);
    if (w2 < 0 || (size_t)w2 >= sizeof(w->buf) - w->used) return _URC_END_OF_STACK;
    w->used += (size_t)w2;
    if (++w->n >= w->max_frames) return _URC_END_OF_STACK;
    return _URC_NO_REASON;
}

static void diag_callsite(char* out, size_t n) {
    if (getenv("PYADAMAS_DIAG_NOWALK")) { snprintf(out, n, "?"); return; }
    DiagWalk w;
    w.used = 0;
    w.buf[0] = '\0';
    w.skip = 3;      /* diag_walk_cb <- _Unwind_Backtrace <- diag_callsite <- caller */
    w.max_frames = diag_depth;
    w.n = 0;
    _Unwind_Backtrace(diag_walk_cb, &w);
    if (!w.used) snprintf(w.buf, sizeof w.buf, "?");
    snprintf(out, n, "%s", w.buf);
}

static int diag_rc_enabled(void) {
    if (pa_diag_rc_on < 0) {
        const char* v = getenv("PYADAMAS_RC_TRACE");
        pa_diag_rc_on = (v && *v && *v != '0') ? 1 : 0;
        pa_rc_mode_refresh();   /* refresh combined fast-path flag */
        const char* m = getenv("PYADAMAS_RC_TRACE_MIN");
        diag_min_size = m ? atoll(m) : 0;
        diag_kind_filter = diag_kind_from_env(getenv("PYADAMAS_RC_TRACE_KIND"));
        const char* d = getenv("PYADAMAS_DIAG_DEPTH");
        diag_depth = d ? (int)atoll(d) : 3;
        if (diag_depth < 1) diag_depth = 1;
        if (diag_depth > DIAG_DEPTH_MAX) diag_depth = DIAG_DEPTH_MAX;
        if (pa_diag_rc_on) atexit(diag_report);
    }
    return pa_diag_rc_on;
}

/* Initialize RC trace switches in prologue; returns final pa_diag_rc_on (0/1). */
int pa_diag_rc_init(void) { return diag_rc_enabled(); }

static int diag_exc_enabled(void) {
    if (diag_exc_on < 0) {
        const char* v = getenv("PYADAMAS_EXC_TRACE");
        diag_exc_on = (v && *v && *v != '0') ? 1 : 0;
        if (diag_exc_on) atexit(diag_report);
    }
    return diag_exc_on;
}

/* Linear scan avoids open-addressing probe/reuse bugs when addresses are recycled;
 * only runs when diagnostics are enabled. */
static DiagSlot* diag_find(void* p, int want_dead) {
    DiagSlot* tab = diag_tab_get();
    if (!tab) return NULL;
    for (size_t i = 0; i < DIAG_MAX; ++i) {
        DiagSlot* s = &tab[i];
        if (s->state == DIAG_FREE) continue;
        if (s->ptr != p) continue;
        if (s->state == DIAG_DEAD && !want_dead) continue;
        return s;
    }
    return NULL;
}

/* Reuse a DEAD slot with the same address or the first empty slot;
 * never overwrite a LIVE slot with a different address. */
static DiagSlot* diag_insert(void* p) {
    DiagSlot* empty = NULL;
    DiagSlot* dead_other = NULL;
    for (size_t i = 0; i < DIAG_MAX; ++i) {
        DiagSlot* tab = diag_tab_get();
        DiagSlot* s = &tab[i];
        if (s->state == DIAG_FREE) {
            if (!empty) empty = s;
            continue;
        }
        if (s->ptr == p) {
            /* Reuse same-address slot only when DEAD; if still LIVE, allocate a new slot so both survive. */
            if (s->state == DIAG_DEAD) {
                --diag_dead;
                return s;
            }
            continue;
        }
        if (s->state == DIAG_DEAD && !dead_other) dead_other = s;
    }
    if (empty) return empty;
    if (dead_other) {
        ++diag_overflow;
        return dead_other;
    }
    return NULL;
}

void pa_diag_rc_alloc(void* p, int64_t size, int32_t kind) {
    if (!p || !diag_rc_enabled()) return;
    if (kernel_rt_diag_alloc_skip(size, diag_min_size, (int64_t)kind,
                                   (int64_t)diag_kind_filter)) return;
    DiagSlot* s = diag_insert(p);
    if (!s) {
        ++diag_overflow;
        return;
    }
    if (s->state == DIAG_DEAD) --diag_dead;
    s->ptr = p;
    s->id = ++diag_seq;
    s->size = size;
    s->kind = kind;
    s->state = DIAG_LIVE;
    s->alloc_pc = __builtin_return_address(0);
    s->free_pc = NULL;
    ++diag_nlive;
    diag_bytes_live += size;
    diag_callsite(s->alloc_site, sizeof s->alloc_site);
    fprintf(stderr, "[rc#%lld] alloc  %-6s %lldB rc=%lld marked=%lld  <- %s\n",
            (long long)s->id, diag_kind_name(kind), (long long)size,
            (long long)((PyAdamasRc*)p - 1)->rc,
            (long long)((PyAdamasRc*)p - 1)->marked, s->alloc_site);
}

void pa_diag_rc_free(void* p, int32_t kind) {
    if (!p || !diag_rc_enabled()) return;
    DiagSlot* s = diag_find(p, 0);
    if (!s) {
        /* May be filtered out by MIN/KIND, or a free of an untracked pointer. */
        DiagSlot* d = diag_find(p, 1);
        if (d && d->state == DIAG_DEAD) {
            fprintf(stderr, "[rc#%lld] DOUBLE-FREE %s at %p(already freed earlier)\n",
                    (long long)d->id, diag_kind_name(d->kind), p);
        }
        return;
    }
    s->state = DIAG_DEAD;
    s->free_pc = __builtin_return_address(0);
    --diag_nlive;
    ++diag_dead;
    diag_bytes_live -= s->size;
    char sym[256];
    diag_callsite(sym, sizeof sym);
    fprintf(stderr, "[rc#%lld] free   %-6s %lldB rc=0  <- %s\n",
            (long long)s->id, diag_kind_name(s->kind), (long long)s->size, sym);
    (void)kind;
}

/* Detect inc/dec on already-freed objects. */
void pa_diag_check_use(void* p, const char* what) {
    if (!p || !diag_rc_enabled()) return;
    DiagSlot* s = diag_find(p, 1);
    if (s && s->state == DIAG_DEAD) {
        char alloc_sym[128];
        diag_sym(s->alloc_pc, alloc_sym, sizeof alloc_sym);
        fprintf(stderr, "[rc#%lld] USE-AFTER-FREE %s %s at %p(allocated at %s)\n",
                (long long)s->id, what, diag_kind_name(s->kind), p, alloc_sym);
    }
}

/* Temp-stack tracing (guarded by PYADAMAS_RC_TRACE). */
/* Pair push/pop by (depth, id) rather than address lookup so address reuse
 * cannot misattribute a previous push to a newly allocated object. */
typedef struct {
    int64_t depth;
    int64_t id;
    int32_t kind;
    int32_t used;
} TempMark;
#define TEMP_MARK_MAX 256
static __thread TempMark temp_marks[TEMP_MARK_MAX];

void pa_diag_temp(const char* what, void* p, int64_t depth) {
    if (!p) return;
    DiagSlot* s = diag_find(p, 0);
    if (!s) {
        /* Not in table: print RC header to distinguish filtered objects from untracked allocs. */
        PyAdamasRc* h = (PyAdamasRc*)p - 1;
        fprintf(stderr, "[diag] temp-%-4s UNTRACKED ptr=%p depth=%lld "
                        "kind=%lld rc=%lld size=%lld\n",
                what, p, (long long)depth, (long long)h->kind,
                (long long)h->rc, (long long)h->size);
        return;
    }
    if (what[1] == 'u') {   /* push ("push"[1]==u, "pop"[1]==o) */
        for (int i = 0; i < TEMP_MARK_MAX; ++i) {
            if (temp_marks[i].used) continue;
            temp_marks[i].used = 1;
            temp_marks[i].depth = depth;
            temp_marks[i].id = s->id;
            temp_marks[i].kind = s->kind;
            break;
        }
        fprintf(stderr, "[rc#%lld] temp-push %s depth=%lld\n",
                (long long)s->id, diag_kind_name(s->kind), (long long)depth);
    } else {                /* pop */
        int64_t id = s->id;
        for (int i = 0; i < TEMP_MARK_MAX; ++i) {
            if (!temp_marks[i].used || temp_marks[i].depth != depth) continue;
            id = temp_marks[i].id;
            temp_marks[i].used = 0;
            break;
        }
        fprintf(stderr, "[rc#%lld] temp-pop  %s depth=%lld%s\n",
                (long long)id, diag_kind_name(s->kind), (long long)depth,
                id != s->id ? "  [address reused; attributed by push order]" : "");
    }
}

/* Exception object tracing with allocation attribution. */

static int64_t diag_exc_id_of(PyAdamasException* e) {
    DiagExcSlot* x = diag_exc_get();
    if (!x) return 0;
    for (int64_t i = 0; i < diag_exc_nlive; ++i)
        if (x[i].e == e) return x[i].id;
    return 0;
}

void pa_exc_trace_alloc(PyAdamasException* e) {
    if (!e || !diag_exc_enabled()) return;
    int64_t id = ++diag_exc_seq;
    if (diag_exc_nlive < DIAG_MAX) {
        DiagExcSlot* x = diag_exc_get();
        x[diag_exc_nlive].e = e;
        x[diag_exc_nlive].id = id;
        x[diag_exc_nlive].alloc_pc = __builtin_return_address(0);
        ++diag_exc_nlive;
    } else {
        ++diag_exc_overflow;
    }
    char sym[128];
    diag_sym(__builtin_return_address(0), sym, sizeof sym);
    fprintf(stderr, "[exc#%lld] alloc  %-16s \"%s\"  <- %s\n",
            (long long)id, e->type, e->message, sym);
}

/* Ownership transfer (not a free). */
void pa_exc_trace_move(PyAdamasException* e, const char* what, void* where) {
    if (!e || !diag_exc_enabled()) return;
    int64_t id = diag_exc_id_of(e);
    if (id == 0) return;
    fprintf(stderr, "[exc#%lld] %-6s %-16s at %p\n",
            (long long)id, what, e->type ? e->type : "?", where);
}

void pa_exc_trace_free(PyAdamasException* e) {
    if (!e || !diag_exc_enabled()) return;
    int64_t id = 0;
    DiagExcSlot* x = diag_exc_get();
    if (!x) return;
    for (int64_t i = 0; i < diag_exc_nlive; ++i) {
        if (x[i].e == e) {
            id = x[i].id;
            x[i] = x[--diag_exc_nlive];
            break;
        }
    }
    if (id == 0) {
        fprintf(stderr, "[exc#?] free of UNTRACKED %-16s at %p(double free?)\n",
                e->type ? e->type : "?", (void*)e);
        return;
    }
    fprintf(stderr, "[exc#%lld] free   %-16s at %p\n",
            (long long)id, e->type ? e->type : "?", (void*)e);
}


static void diag_report(void) {
    int64_t nlive = 0, bytes = 0;
    DiagSlot* tab0 = diag_tab_get();
    if (tab0)
        for (size_t i = 0; i < DIAG_MAX; ++i)
            if (tab0[i].state == DIAG_LIVE) {
                ++nlive;
                bytes += tab0[i].size;
            }

    if (diag_overflow)
        fprintf(stderr, "[diag] RC table overflowed %lld times; results below are incomplete\n",
                (long long)diag_overflow);
    if (diag_exc_overflow)
        fprintf(stderr, "[diag] exception table overflowed %lld times; results below are incomplete\n",
                (long long)diag_exc_overflow);

    if (nlive == 0 && diag_exc_nlive == 0) {
        fprintf(stderr, "[diag] no unreleased objects\n");
        return;
    }

    if (nlive > 0) {
        fprintf(stderr, "[diag] %lld unreleased RC objects, %lld bytes total:\n",
                (long long)nlive, (long long)bytes);
        DiagSlot* tab = diag_tab_get();
        for (size_t i = 0; tab && i < DIAG_MAX; ++i) {
            DiagSlot* s = &tab[i];
            if (s->state != DIAG_LIVE) continue;
            fprintf(stderr, "  [rc#%lld] %-6s %lldB at %p\n        allocated at %s\n",
                    (long long)s->id, diag_kind_name(s->kind),
                    (long long)s->size, s->ptr, s->alloc_site);
        }
    }
    if (diag_exc_nlive > 0) {
        fprintf(stderr, "[diag] %lld unreleased exception objects:\n",
                (long long)diag_exc_nlive);
        DiagExcSlot* x = diag_exc_get();
        for (int64_t i = 0; x && i < diag_exc_nlive; ++i) {
            PyAdamasException* e = x[i].e;
            char sym[128];
            diag_sym(x[i].alloc_pc, sym, sizeof sym);
            fprintf(stderr, "  [exc#%lld] %-16s \"%s\"  at %p  allocated at %s\n",
                    (long long)x[i].id, e->type ? e->type : "?",
                    e->message ? e->message : "", (void*)e, sym);
        }
    }
}

MARK(pa_diag_check_use);
MARK(pa_diag_rc_alloc);
MARK(pa_diag_rc_free);
MARK(pa_diag_rc_init);
MARK(pa_diag_snapshot);
MARK(pa_diag_temp);
MARK(pa_exc_trace_alloc);
MARK(pa_exc_trace_free);
MARK(pa_exc_trace_move);
