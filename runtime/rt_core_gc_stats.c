#define PA_RC_NO_INLINE
#include "rt_internal.h"
#include "rt_gc_internal.h"

/* Diagnostic-only bit: object was first reached via conservative roots. */
#define PYADAMAS_RC_CONS 8

/* Accumulates only actual step durations, excluding mutator time between allocations. */
PA_MT_TLS double gc_incr_ms, gc_major_ms;
PA_MT_TLS size_t gc_major_size;
PA_MT_TLS int64_t gc_major_freed;
PA_MT_TLS int64_t gc_incr_calls, gc_incr_objs;

/* Diagnostic switches (PYADAMAS_GC_STATS, PYADAMAS_GC_CONSERVATIVE), read once in pa_gc_init. */
int gc_stats_on;
/* Non-zero during conservative root scanning so newly reached objects record CONS. */
PA_MT_TLS int gc_cons_phase;
PA_MT_TLS int gc_cons_src;  /* 0 = temp area, 1 = unknown slots, 2 = registers */
PA_MT_TLS int64_t gc_cons_objs[3];
PA_MT_TLS int64_t gc_cons_bytes[3];
static __thread int64_t gc_stat_frames;
static __thread int64_t gc_stat_slots;
static __thread int64_t gc_stat_temp_words_full;
static __thread int64_t gc_stat_temp_words_scanned;
static __thread int64_t gc_stat_reg_words;
static __thread int64_t gc_stat_runs;
static __thread int64_t gc_stat_minor;
static __thread int64_t gc_stat_major;
static __thread double gc_stat_total_ms;
static __thread double gc_stat_max_ms;
static __thread int64_t gc_stat_cons_objs_total[3];
static __thread int64_t gc_stat_cons_bytes_total[3];

/* Record an object discovered only via conservative roots (once via CONS bit). */
void gc_cons_note(PyAdamasRc* h) {
    if (h->marked & PYADAMAS_RC_CONS) return;
    h->marked |= PYADAMAS_RC_CONS;
    gc_cons_objs[gc_cons_src] += 1;
    gc_cons_bytes[gc_cons_src] += h->size + PYADAMAS_RC_HDR;
}

void gc_stats_roots(int with_regs) {
    gc_stat_frames = 0;
    gc_stat_slots = 0;
    gc_stat_temp_words_full = 0;
    gc_stat_temp_words_scanned = 0;
    for (PyAdamasFrame* f = pa_frame_top; f; f = f->prev) {
        gc_stat_frames++;
        gc_stat_slots += f->n;
        if (f->scan_words <= 0 || !f->scan_base) continue;
        gc_stat_temp_words_full += f->scan_words;
        if (f->scan_mask && !gc_conservative) {
            int64_t n = 0;
            for (int64_t w = 0; w < f->scan_words; ++w)
                n += (int64_t)((f->scan_mask[w >> 6] >> (w & 63)) & 1);
            gc_stat_temp_words_scanned += n;
        } else {
            gc_stat_temp_words_scanned += f->scan_words;
        }
    }
    /* jmp_buf is scanned as machine words; divide by 8 to avoid array-sizeof warnings. */
    gc_stat_reg_words = with_regs ? (int64_t)(sizeof(jmp_buf) / 8) : 0;
}

void gc_stats_report(int major, size_t n_set, int64_t freed, double ms) {
    gc_stat_runs++;
    if (major) gc_stat_major++;
    else gc_stat_minor++;
    gc_stat_total_ms += ms;
    if (ms > gc_stat_max_ms) gc_stat_max_ms = ms;
    int64_t cons_objs = 0, cons_bytes = 0;
    for (int i = 0; i < 3; ++i) {
        cons_objs += gc_cons_objs[i];
        cons_bytes += gc_cons_bytes[i];
        gc_stat_cons_objs_total[i] += gc_cons_objs[i];
        gc_stat_cons_bytes_total[i] += gc_cons_bytes[i];
    }
    fprintf(stderr,
            "[gcstats] #%lld %s %.3fms set=%llu freed=%lld live_objs=%llu "
            "live_bytes=%lld\n",
            (long long)gc_stat_runs, major ? "major" : "minor", ms,
            (unsigned long long)n_set, (long long)freed,
            (unsigned long long)gc_tracked_count, (long long)old_bytes);
    fprintf(stderr,
            "[gcstats]   roots frames=%lld slots=%lld temp_words=%lld/%lld "
            "reg_words=%lld mask=%s\n",
            (long long)gc_stat_frames, (long long)gc_stat_slots,
            (long long)gc_stat_temp_words_scanned,
            (long long)gc_stat_temp_words_full, (long long)gc_stat_reg_words,
            gc_conservative ? "off(conservative)"
                            : ((gc_stat_temp_words_full > gc_stat_temp_words_scanned)
                                   ? "on" : "none"));
    fprintf(stderr,
            "[gcstats]   cons_kept %lld objs / %lld bytes "
            "(temp=%lld/%lld slot=%lld/%lld reg=%lld/%lld)\n",
            (long long)cons_objs, (long long)cons_bytes,
            (long long)gc_cons_objs[0], (long long)gc_cons_bytes[0],
            (long long)gc_cons_objs[1], (long long)gc_cons_bytes[1],
            (long long)gc_cons_objs[2], (long long)gc_cons_bytes[2]);
}

void gc_stats_dump(void) {
    fprintf(stderr,
            "[gcstats] strategy=%s total runs=%lld minor=%lld major=%lld total_ms=%.3f "
            "avg_ms=%.3f max_ms=%.3f\n",
            gc_strategy_name, (long long)gc_stat_runs, (long long)gc_stat_minor,
            (long long)gc_stat_major, gc_stat_total_ms,
            gc_stat_runs ? gc_stat_total_ms / (double)gc_stat_runs : 0.0,
            gc_stat_max_ms);
    fprintf(stderr,
            "[gcstats] cons_kept total=%lld objs / %lld bytes "
            "(temp=%lld/%lld slot=%lld/%lld reg=%lld/%lld)\n",
            (long long)(gc_stat_cons_objs_total[0] + gc_stat_cons_objs_total[1] +
                        gc_stat_cons_objs_total[2]),
            (long long)(gc_stat_cons_bytes_total[0] + gc_stat_cons_bytes_total[1] +
                        gc_stat_cons_bytes_total[2]),
            (long long)gc_stat_cons_objs_total[0],
            (long long)gc_stat_cons_bytes_total[0],
            (long long)gc_stat_cons_objs_total[1],
            (long long)gc_stat_cons_bytes_total[1],
            (long long)gc_stat_cons_objs_total[2],
            (long long)gc_stat_cons_bytes_total[2]);
    /* Subset of total_ms spent in allocation-driven incremental steps. */
    fprintf(stderr, "[gcstats] incremental_ms=%.3f calls=%lld objs=%lld\n",
            gc_incr_ms, (long long)gc_incr_calls, (long long)gc_incr_objs);
}

/* TLS scratch slots (0..1) for stat buffers so os/path helpers avoid per-call malloc/free. */
static PA_MT_TLS uint8_t pa_stat_scratch[2][256];
static PA_MT_TLS uint8_t pa_dict_scratch[32];

void* pa_host_stat_buf(int64_t slot) {
    return pa_stat_scratch[slot ? 1 : 0];
}

void* pa_host_dict_buf(void) {
    return pa_dict_scratch;
}

/* Host platform query for shared self-hosted kernels: path rules differ on Win64. */
int pa_host_is_windows(void) {
#if defined(_WIN32)
    return 1;
#else
    return 0;
#endif
}

/* Fill buf with OS CSPRNG bytes on Win64 (returns -2 on POSIX to keep /dev/urandom path). */
int pa_host_urandom(void* buf, size_t n) {
#if defined(_WIN32)
    extern int pa_win_urandom(void* buf, size_t n);
    return pa_win_urandom(buf, n);
#else
    (void)buf;
    (void)n;
    return -2;
#endif
}

/* Non-variadic snprintf wrappers for double args: Win64 varargs require mirroring
   XMM float args into integer registers, which cimport non-variadic calls skip. */
int32_t pa_snprintf_f64(char* buf, size_t n, const char* fmt, double v) {
    return (int32_t)snprintf(buf, n, fmt, v);
}

int32_t pa_snprintf_if(char* buf, size_t n, const char* fmt, int32_t n0, double v) {
    return (int32_t)snprintf(buf, n, fmt, n0, v);
}

int32_t pa_snprintf_pif(char* buf, size_t n, const char* fmt, int32_t n0, double v) {
    return (int32_t)snprintf(buf, n, fmt, n0, v);
}
