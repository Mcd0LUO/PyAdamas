/* Traceback registry, capture and print wrappers closing runtime/rt_debug.c
   (9/9 exports). Commit keep/trim policy runs as a kernel. */
#include "rt_internal.h"

extern int64_t kernel_rt_trace_commit_keep_all(int64_t has_hcfa, int64_t anchored,
                                               int64_t all_outer);

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unwind.h>

/* Matches codegen table layout { pc, func, line, pad } and header { file, entries, n }.
   End-of-function sentinel has func == NULL. */
typedef struct {
    const void* pc;
    const char* func;
    int32_t line;
    int32_t pad;
} PaDbgEntry;

typedef struct {
    const char* file;
    const PaDbgEntry* entries;
    int64_t n;
} PaDbgTable;

#define PA_DBG_MAX_TABLES 128
static const PaDbgTable* dbg_tables[PA_DBG_MAX_TABLES];
static int dbg_table_count;

void pa_debug_register(const void* table) {
    if (!table || dbg_table_count >= PA_DBG_MAX_TABLES) return;
    dbg_tables[dbg_table_count++] = (const PaDbgTable*)table;
}

static const PaDbgEntry* dbg_find(const PaDbgTable* t, uintptr_t pc) {
    int64_t lo = 0, hi = t->n;
    while (lo < hi) {
        int64_t mid = (lo + hi) / 2;
        if ((uintptr_t)t->entries[mid].pc <= pc) lo = mid + 1;
        else hi = mid;
    }
    if (lo == 0) return NULL;
    const PaDbgEntry* e = &t->entries[lo - 1];
    return e->func ? e : NULL;
}

int pa_debug_lookup_pc(uintptr_t pc, const char** file, const char** func, int32_t* line) {
    const PaDbgEntry* best = NULL;
    const PaDbgTable* best_t = NULL;
    for (int i = 0; i < dbg_table_count; ++i) {
        const PaDbgTable* t = dbg_tables[i];
        const PaDbgEntry* e = dbg_find(t, pc);
        if (!e) continue;
        if (!best || (uintptr_t)e->pc > (uintptr_t)best->pc) {
            best = e;
            best_t = t;
        }
    }
    if (!best) return 0;
    *file = best_t->file;
    *func = best->func;
    *line = best->line;
    return 1;
}

/* Unwind via libgcc _Unwind_Backtrace (.eh_frame), independent of frame pointers.
   Callback IP is the return address; only generated code registers PC->(func, line) tables. */
#define PA_TRACE_MAX 128

typedef struct {
    uintptr_t pcs[PA_TRACE_MAX];
    int n;
} PaTraceWalk;

static _Unwind_Reason_Code pa_trace_walk_cb(struct _Unwind_Context* ctx, void* arg) {
    PaTraceWalk* w = (PaTraceWalk*)arg;
    uintptr_t ip = (uintptr_t)_Unwind_GetIP(ctx);
    if (!ip) return _URC_END_OF_STACK;
    const char *file, *func;
    int32_t line;
    /* When raise/call is the final instruction, IP hits the func==NULL sentinel while IP-1 is the call site.
           Accept frames where either IP or IP-1 resolves so they are not dropped before formatting. */
    if (pa_debug_lookup_pc(ip, &file, &func, &line) ||
        pa_debug_lookup_pc(ip - 1, &file, &func, &line)) {
        w->pcs[w->n++] = ip;
        if (w->n == PA_TRACE_MAX) return _URC_END_OF_STACK;
    }
    return _URC_NO_REASON;
}

void pa_print_traceback(void) {
    PaTraceWalk w;
    w.n = 0;
    _Unwind_Backtrace(pa_trace_walk_cb, &w);
    if (w.n == 0) return;
    fprintf(stderr, "Traceback (most recent call last):\n");
    for (int i = w.n - 1; i >= 0; --i) {
        const char *file, *func;
        int32_t line;
        // Probe ip-1 first so the byte lands inside the call instruction rather than the
        // next line or end sentinel; fall back to ip only if ip-1 has no valid line entry.
        if (pa_debug_lookup_pc(w.pcs[i] - 1, &file, &func, &line) && line > 0) {
            fprintf(stderr, "  File \"%s\", line %d, in %s\n", file, (int)line, func);
            continue;
        }
        if (pa_debug_lookup_pc(w.pcs[i], &file, &func, &line) && line > 0)
            fprintf(stderr, "  File \"%s\", line %d, in %s\n", file, (int)line, func);
    }
}



void pa_trace_attach(PyAdamasException* e, void* gen_frame) {
    if (!e || !gen_frame) return;
    const int64_t* p = (const int64_t*)gen_frame;
    const char* file = "<unknown>";
    const char* func = "<generator>";
    int32_t line = 0;
    pa_debug_lookup_pc((uintptr_t)p[4], &file, &func, &line);
    PyAdamasTraceFrame* f = (PyAdamasTraceFrame*)malloc(sizeof(PyAdamasTraceFrame));
    if (!f) return;
    f->file = file;
    f->func = func;
    f->line = line;
    f->pad = 0;
    f->cfa = 0;  /* logical frame has no physical CFA */
    f->next = e->trace;
    e->trace = f;
}

PyAdamasTraceFrame* pa_trace_clone(const PyAdamasTraceFrame* f) {
    PyAdamasTraceFrame* head = NULL;
    PyAdamasTraceFrame** tail = &head;
    for (; f; f = f->next) {
        PyAdamasTraceFrame* n = (PyAdamasTraceFrame*)malloc(sizeof(PyAdamasTraceFrame));
        if (!n) break;
        *n = *f;
        n->next = NULL;
        *tail = n;
        tail = &n->next;
    }
    return head;
}

void pa_trace_free(PyAdamasTraceFrame* f) {
    while (f) {
        PyAdamasTraceFrame* n = f->next;
        free(f);
        f = n;
    }
}

void pa_trace_print(const PyAdamasException* e) {
    if (!e) return;
    for (const PyAdamasTraceFrame* f = e->trace; f; f = f->next) {
        if (f->line > 0)
            fprintf(stderr, "  File \"%s\", line %d, in %s\n", f->file, (int)f->line, f->func);
        else
            fprintf(stderr, "  File \"%s\", in %s\n", f->file, f->func);
    }
}

/* Physical frame capture at raise time (enabled by pa_lang_gaps_rt).
 * Capture full chain into phys_extra, then trim frames outer to the catching handler
 * CFA in pa_trace_commit. Bare reraise drops the innermost reraising frame;
 * explicit `raise e` keeps it. Rethrow continuations preserve phys_extra.
 * Lookup uses ip-1 so call sites at line ends attribute to the call line. */

typedef struct {
    uintptr_t pcs[PA_TRACE_MAX];
    uintptr_t cfas[PA_TRACE_MAX];
    int n;
} PaCapWalk;

static _Unwind_Reason_Code pa_cap_walk_cb(struct _Unwind_Context* ctx, void* arg) {
    PaCapWalk* w = (PaCapWalk*)arg;
    uintptr_t ip = (uintptr_t)_Unwind_GetIP(ctx);
    if (!ip) return _URC_END_OF_STACK;
    const char *file, *func;
    int32_t line;
    if (pa_debug_lookup_pc(ip - 1, &file, &func, &line)) {
        /* Skip internal wrapper frames (__pa_new_Cls, __pa_bound_m, lru/partial wrappers). */
        if (func[0] == '_' && func[1] == '_' && func[2] == 'p' && func[3] == 'a' &&
            func[4] == '_')
            return _URC_NO_REASON;
        w->pcs[w->n] = ip;
        w->cfas[w->n] = (uintptr_t)_Unwind_GetCFA(ctx);
        w->n++;
        if (w->n == PA_TRACE_MAX) return _URC_END_OF_STACK;
    }
    return _URC_NO_REASON;
}

static int cap_walk_subset(PyAdamasException* e, PaCapWalk* w, int first);

void pa_trace_capture(PyAdamasException* e, int mode) {
    if (!pa_lang_gaps_rt || !e) return;
    PaCapWalk w;
    w.n = 0;
    _Unwind_Backtrace(pa_cap_walk_cb, &w);
    if (w.n == 0) return;
    /* w is inner-to-outer; bare reraise omits the innermost reraising frame w[0]. */
    int first = (mode == PA_CAP_RERAISE) ? 1 : 0;
    if (first >= w.n) return;
    if (cap_walk_subset(e, &w, first)) return;
    PyAdamasTraceFrame* head = NULL;
    PyAdamasTraceFrame** tail = &head;
    for (int i = w.n - 1; i >= first; --i) {
        const char *file, *func;
        int32_t line;
        if (!pa_debug_lookup_pc(w.pcs[i] - 1, &file, &func, &line)) continue;
        PyAdamasTraceFrame* f = (PyAdamasTraceFrame*)malloc(sizeof(PyAdamasTraceFrame));
        if (!f) break;
        f->file = file;
        f->func = func;
        f->line = line;
        f->pad = 0;
        f->cfa = w.cfas[i];
        f->next = NULL;
        *tail = f;
        tail = &f->next;
    }
    /* Prepend before pending chain; commit trims uniformly by CFA. */
    *tail = e->phys_extra;
    e->phys_extra = head;
}

/* Skip re-prepending if pending chain already covers this frame (same unwind continuation). */
static int cap_walk_subset(PyAdamasException* e, PaCapWalk* w, int first) {
    if (!e->phys_extra) return 0;
    for (int i = first; i < w->n; ++i) {
        int found = 0;
        for (const PyAdamasTraceFrame* f = e->phys_extra; f; f = f->next)
            if (f->cfa == w->cfas[i]) { found = 1; break; }
        if (!found) return 0;
    }
    return 1;
}

#if defined(_WIN32)
static _Unwind_Reason_Code pa_handler_cfa_cb(struct _Unwind_Context* ctx, void* arg) {
    uintptr_t* out = (uintptr_t*)arg;
    uintptr_t ip = (uintptr_t)_Unwind_GetIP(ctx);
    if (!ip) return _URC_END_OF_STACK;
    const char *file, *func;
    int32_t line;
    if (pa_debug_lookup_pc(ip - 1, &file, &func, &line)) {
        if (func[0] == '_' && func[1] == '_' && func[2] == 'p' && func[3] == 'a' &&
            func[4] == '_')
            return _URC_NO_REASON;
        *out = (uintptr_t)_Unwind_GetCFA(ctx);
        return _URC_END_OF_STACK;
    }
    return _URC_NO_REASON;
}
#endif

void pa_trace_commit(PyAdamasException* e) {
    if (!pa_lang_gaps_rt || !e || !e->phys_extra) return;
    /* Zero-cost path uses handler_cfa captured before dead frame records are freed.
           Setjmp path anchors pa_frame_top (inside [handler_rsp, handler_CFA)) to locate
           the smallest node CFA strictly above the record address. */
    uintptr_t hcfa = e->handler_cfa;
    e->handler_cfa = 0;
#if defined(_WIN32)
    /* Win64 uses setjmp even when a handler has no frame record (rec_words==0),
       so read the exact catching frame's CFA from SEH unwind directly. */
    if (!hcfa) _Unwind_Backtrace(pa_handler_cfa_cb, &hcfa);
#else
    if (!hcfa && pa_frame_top) {
        uintptr_t rec = (uintptr_t)pa_frame_top;
        for (const PyAdamasTraceFrame* f = e->phys_extra; f; f = f->next)
            if (f->cfa > rec && (!hcfa || f->cfa < hcfa)) hcfa = f->cfa;
    }
#endif
    /* If handler CFA is absent and all nodes are outer, a bare reraise was caught in the
           same frame -> drop chain. Mixed/stale CFAs (e.g. generator resume) keep the whole chain. */
    int anchored = 0, all_outer = 1;
    if (hcfa) {
        for (const PyAdamasTraceFrame* f = e->phys_extra; f; f = f->next) {
            if (f->cfa == hcfa) anchored = 1;
            if (f->cfa <= hcfa) all_outer = 0;
        }
    }
    int keep_all = (int)kernel_rt_trace_commit_keep_all(hcfa != 0, anchored, all_outer);
    PyAdamasTraceFrame* keep = NULL;
    PyAdamasTraceFrame** ktail = &keep;
    PyAdamasTraceFrame* f = e->phys_extra;
    while (f) {
        PyAdamasTraceFrame* nx = f->next;
        if (keep_all || f->cfa <= hcfa) {
            f->next = NULL;
            *ktail = f;
            ktail = &f->next;
        } else {
            free(f);  /* frame outer to catching handler */
        }
        f = nx;
    }
    *ktail = e->phys;
    e->phys = keep;
    e->phys_extra = NULL;
}

MARK(pa_debug_lookup_pc);
MARK(pa_debug_register);
MARK(pa_print_traceback);
MARK(pa_trace_attach);
MARK(pa_trace_capture);
MARK(pa_trace_clone);
MARK(pa_trace_commit);
MARK(pa_trace_free);
MARK(pa_trace_print);
