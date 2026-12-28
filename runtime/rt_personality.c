/* Itanium C++ ABI personality routine for zero-cost exceptions.
 * Phase 1 (_UA_SEARCH_PHASE): match call-site and inspect action chain (filter==0 cleanup,
 *   filter>0 handler, filter<0 exception spec -> CONTINUE_UNWIND).
 * Phase 2 (_UA_CLEANUP_PHASE): install context for _UA_HANDLER_FRAME (filter>0) or pure
 *   cleanup frames; pass through other frames. Type matching is not implemented (filter>0
 *   behaves as catch-all). Raw encoded value 0 skips pcrel/funcrel/indirect adjustment.
 * Self-contained: depends only on <unwind.h>/<stdint.h>/<stddef.h>. */

#include <unwind.h>
#include <stdint.h>
#include <stddef.h>
#ifdef PA_PERSONALITY_TRACE
#include <stdio.h>
#endif

/* Optional frame-cleanup hook installed by rt_eh.c before phase-2 installs a landing pad.
   Keeps this file standalone when linked without rt.o. ex_class lets the hook ignore foreign exceptions. */
void (*pa_personality_frame_hook)(uint64_t ex_class, uintptr_t target_cfa);

/* DWARF EH encoding constants omitted from GCC unwind.h. */
enum {
    PA_EH_PE_absptr = 0x00,
    PA_EH_PE_uleb128 = 0x01,
    PA_EH_PE_udata2 = 0x02,
    PA_EH_PE_udata4 = 0x03,
    PA_EH_PE_udata8 = 0x04,
    PA_EH_PE_sleb128 = 0x09,
    PA_EH_PE_sdata2 = 0x0a,
    PA_EH_PE_sdata4 = 0x0b,
    PA_EH_PE_sdata8 = 0x0c,

    PA_EH_PE_pcrel = 0x10,
    PA_EH_PE_textrel = 0x20,
    PA_EH_PE_datarel = 0x30,
    PA_EH_PE_funcrel = 0x40,
    PA_EH_PE_aligned = 0x50,
    PA_EH_PE_indirect = 0x80,
    PA_EH_PE_omit = 0xff
};

/* LSDA decode error codes (0 = OK). */
enum {
    PA_LSDA_OK = 0,
    PA_LSDA_ERR_ENCODING = 1,   /* invalid/unsupported DW_EH_PE encoding */
    PA_LSDA_ERR_TRUNCATED = 2,  /* LEB128 overflow or call-site table out of bounds */
    PA_LSDA_ERR_OVERFLOW = 3,   /* table size/count exceeds limit */
    PA_LSDA_ERR_NO_LSDA = 4,    /* missing .cfi_lsda */
    PA_LSDA_ERR_ACTION = 5,     /* malformed action record chain */
    PA_LSDA_ERR_TTYPE = 6       /* filter>0 without a TType table */
};

/* Last decode error (written only on malformed tables). */
int pa_personality_last_error = PA_LSDA_OK;

const char *pa_personality_error_str(int code)
{
    switch (code) {
    case PA_LSDA_OK: return "ok";
    case PA_LSDA_ERR_ENCODING: return "nonconforming-or-unsupported DW_EH_PE encoding";
    case PA_LSDA_ERR_TRUNCATED: return "truncated/overlong LEB128 or call-site table out of bounds";
    case PA_LSDA_ERR_OVERFLOW: return "table too large (plausibility limit)";
    case PA_LSDA_ERR_NO_LSDA: return "no LSDA in this frame";
    case PA_LSDA_ERR_ACTION: return "malformed action record chain";
    case PA_LSDA_ERR_TTYPE: return "filter>0 but no usable TType table";
    default: return "unknown";
    }
}

#ifdef PA_PERSONALITY_TRACE
/* Optional trace counters/logging enabled only with -DPA_PERSONALITY_TRACE. */
volatile int pa_dbg_calls;
volatile int pa_dbg_search;
volatile int pa_dbg_cleanup;
volatile int pa_dbg_handler_frames;
volatile int pa_dbg_installs;
volatile int pa_dbg_continue;
volatile int pa_dbg_errors;
volatile int pa_dbg_force_unwind;      /* _UA_FORCE_UNWIND hits */
volatile int pa_dbg_setip_calls;       /* _Unwind_SetIP calls */
volatile int pa_dbg_cleanup_entries;   /* cleanup actions (not claimed as handlers) */
volatile int pa_dbg_catch_all;         /* filter>0 with null TType entry (catch-all) */
volatile int pa_dbg_typed_catch;       /* filter>0 with non-null TType entry (treated as match) */
volatile int pa_dbg_spec;              /* filter<0 exception spec (continued) */
volatile int pa_dbg_verbose;           /* 1 = log one line per frame */
#endif


static uint64_t pa_uleb128(const unsigned char **pp, int *err)
{
    uint64_t value = 0;
    unsigned shift = 0;
    const unsigned char *p = *pp;

    for (int i = 0; i < 10; ++i) {
        unsigned char b = *p++;
        value |= (uint64_t)(b & 0x7f) << shift;
        if (!(b & 0x80)) {
            *pp = p;
            return value;
        }
        shift += 7;
    }
    *err = PA_LSDA_ERR_TRUNCATED;
    *pp = p;
    return 0;
}

static int64_t pa_sleb128(const unsigned char **pp, int *err)
{
    uint64_t value = 0;
    unsigned shift = 0;
    const unsigned char *p = *pp;

    for (int i = 0; i < 10; ++i) {
        unsigned char b = *p++;
        value |= (uint64_t)(b & 0x7f) << shift;
        shift += 7;
        if (!(b & 0x80)) {
            if (shift < 64 && (b & 0x40))
                value |= ~(uint64_t)0 << shift;   /* sign extend */
            *pp = p;
            return (int64_t)value;
        }
    }
    *err = PA_LSDA_ERR_TRUNCATED;
    *pp = p;
    return 0;
}

/* Validate encoding byte (low nibble = format, 0x70 = application). */
static int pa_encoding_ok(unsigned char enc)
{
    switch (enc & 0x0f) {
    case PA_EH_PE_absptr:
    case PA_EH_PE_uleb128:
    case PA_EH_PE_udata2:
    case PA_EH_PE_udata4:
    case PA_EH_PE_udata8:
    case PA_EH_PE_sleb128:
    case PA_EH_PE_sdata2:
    case PA_EH_PE_sdata4:
    case PA_EH_PE_sdata8:
        break;
    default:
        return 0;
    }
    switch (enc & 0x70) {
    case 0x00:              /* absptr: absolute address */
    case PA_EH_PE_pcrel:    /* pcrel: relative to field address */
    case PA_EH_PE_funcrel:  /* funcrel: relative to region start */
    case PA_EH_PE_aligned:  /* aligned: align to pointer size then read absptr */
        break;
    default:                /* textrel/datarel unsupported (no segment bases needed) */
        return 0;
    }
    return 1;
}

/* Fixed width of encoding in bytes, or 0 for uleb/sleb/omit. */
static unsigned pa_size_of_encoded_value(unsigned char enc)
{
    switch (enc & 0x0f) {
    case PA_EH_PE_absptr: return (unsigned)sizeof(void *);
    case PA_EH_PE_udata2:
    case PA_EH_PE_sdata2: return 2;
    case PA_EH_PE_udata4:
    case PA_EH_PE_sdata4: return 4;
    case PA_EH_PE_udata8:
    case PA_EH_PE_sdata8: return 8;
    default: return 0;
    }
}

/* Decode encoded pointer (matching libgcc unwind-pe.h): raw 0 skips base addition and
   indirect dereference so null TType catch-all entries decode to 0. */
static uint64_t pa_read_encoded(const unsigned char **pp, unsigned char enc,
                                uintptr_t base, int *err)
{
    const unsigned char *p = *pp;
    const unsigned char *field = p;
    unsigned char app = enc & 0x70;
    uint64_t raw = 0;

    if (!pa_encoding_ok(enc)) {
        *err = PA_LSDA_ERR_ENCODING;
        return 0;
    }

    if (app == PA_EH_PE_aligned) {
        /* Aligned encoding reads raw absptr at pointer alignment, ignoring pcrel/indirect. */
        p = (const unsigned char *)(((uintptr_t)p + sizeof(void *) - 1)
                                    & ~(uintptr_t)(sizeof(void *) - 1));
        raw = *(const uint64_t *)(const void *)p;
        p += 8;
        *pp = p;
        return raw;
    }

    switch (enc & 0x0f) {
    case PA_EH_PE_absptr:
    case PA_EH_PE_udata8:
    case PA_EH_PE_sdata8:
        raw = *(const uint64_t *)(const void *)p;   /* absptr is 8 bytes on x86-64 */
        p += 8;
        break;
    case PA_EH_PE_uleb128:
        raw = pa_uleb128(&p, err);
        break;
    case PA_EH_PE_udata2:
        raw = *(const uint16_t *)(const void *)p;
        p += 2;
        break;
    case PA_EH_PE_udata4:
        raw = *(const uint32_t *)(const void *)p;
        p += 4;
        break;
    case PA_EH_PE_sleb128:
        raw = (uint64_t)pa_sleb128(&p, err);
        break;
    case PA_EH_PE_sdata2:
        raw = (uint64_t)(int64_t)*(const int16_t *)(const void *)p;
        p += 2;
        break;
    case PA_EH_PE_sdata4:
        raw = (uint64_t)(int64_t)*(const int32_t *)(const void *)p;
        p += 4;
        break;
    default:
        *err = PA_LSDA_ERR_ENCODING;
        return 0;
    }
    if (*err)
        return 0;

    if (raw != 0) {
        if (app == PA_EH_PE_pcrel)
            raw += (uint64_t)(uintptr_t)field;
        else if (app == PA_EH_PE_funcrel)
            raw += base;
        else if (app != 0x00) {
            *err = PA_LSDA_ERR_ENCODING;
            return 0;
        }
        if (enc & PA_EH_PE_indirect)
            raw = *(const uint64_t *)(uintptr_t)raw;
    }

    *pp = p;
    return raw;
}


typedef struct {
    const unsigned char *lsda;
    uintptr_t region_start;         /* _Unwind_GetRegionStart */
    uint64_t lp_start;              /* landing-pad base offset */
    unsigned char ttype_encoding;
    uint64_t ttype_end;             /* end of TType table (entry i at ttype_end - i*size); 0 if absent */
    unsigned char call_site_encoding;
    const unsigned char *call_site_table;
    const unsigned char *action_table;  /* action table immediately follows call-site table */
} pa_lsda_info;

static int pa_parse_lsda(struct _Unwind_Context *ctx, pa_lsda_info *info)
{
    const unsigned char *p;
    unsigned char lp_enc;
    int err = PA_LSDA_OK;

    p = (const unsigned char *)_Unwind_GetLanguageSpecificData(ctx);
    info->lsda = p;
    info->region_start = (uintptr_t)_Unwind_GetRegionStart(ctx);
    info->lp_start = info->region_start;
    info->ttype_encoding = PA_EH_PE_omit;
    info->ttype_end = 0;
    if (!p)
        return PA_LSDA_ERR_NO_LSDA;

    /* 1) LPStart encoding (0xff = omitted, defaults to region start) */
    lp_enc = *p++;
    if (lp_enc != PA_EH_PE_omit) {
        if (!pa_encoding_ok(lp_enc))
            return PA_LSDA_ERR_ENCODING;
        info->lp_start = pa_read_encoded(&p, lp_enc, info->region_start, &err);
        if (err)
            return err;
    }

    /* 2) TType encoding + offset (0xff = omitted) */
    info->ttype_encoding = *p++;
    if (info->ttype_encoding != PA_EH_PE_omit) {
        uint64_t off;
        if (!pa_encoding_ok(info->ttype_encoding))
            return PA_LSDA_ERR_ENCODING;
        off = pa_uleb128(&p, &err);
        if (err)
            return err;
        info->ttype_end = (uint64_t)(uintptr_t)p + off;
    }

    /* 3) call-site encoding + length; action table follows immediately */
    info->call_site_encoding = *p++;
    if (!pa_encoding_ok(info->call_site_encoding))
        return PA_LSDA_ERR_ENCODING;
    {
        uint64_t cs_len = pa_uleb128(&p, &err);
        if (err)
            return err;
        info->call_site_table = p;
        info->action_table = p + cs_len;
    }
    return PA_LSDA_OK;
}

/* Read 1-based reverse-indexed TType entry (ttype_end - filter*size); 0 = catch-all. */
static uint64_t pa_get_ttype_entry(const pa_lsda_info *info, uint64_t filter, int *err)
{
    unsigned size = pa_size_of_encoded_value(info->ttype_encoding);
    uint64_t off;
    uint64_t addr;
    const unsigned char *p;

    if (size == 0 || info->ttype_end == 0) {
        *err = PA_LSDA_ERR_TTYPE;
        return 0;
    }
    off = filter * (uint64_t)size;
    if (off > info->ttype_end || (uint64_t)info->region_start > info->ttype_end - off) {
        *err = PA_LSDA_ERR_TTYPE;   /* reverse index underflow */
        return 0;
    }
    addr = info->ttype_end - off;
    p = (const unsigned char *)(uintptr_t)addr;
    return pa_read_encoded(&p, info->ttype_encoding, info->region_start, err);
}


enum pa_action_kind {
    PA_ACTION_CLEANUP = 0,  /* filter==0 or call-site action==0 */
    PA_ACTION_HANDLER = 1,  /* filter>0 */
    PA_ACTION_SPEC = 2      /* filter<0: exception spec (unsupported) */
};

#define PA_MAX_ACTION_DEPTH 64

/* Classify action index (0 = pure cleanup; otherwise action_table + (action - 1) SLEB pairs). */
static int pa_classify_action(const pa_lsda_info *info, uint64_t cs_action,
                              enum pa_action_kind *kind, int64_t *filter_out, int *err)
{
    const unsigned char *p;

    if (cs_action == 0) {
        *kind = PA_ACTION_CLEANUP;      /* pure cleanup */
        *filter_out = 0;
        return PA_LSDA_OK;
    }
    p = info->action_table + (cs_action - 1);
    for (int depth = 0; depth < PA_MAX_ACTION_DEPTH; ++depth) {
        int64_t filter = pa_sleb128(&p, err);
        if (*err)
            return *err;
        (void)pa_sleb128(&p, err);   /* type matching is not implemented; treat first handler without walking disp */
        if (*err)
            return *err;

        *filter_out = filter;
        if (filter == 0) {
            *kind = PA_ACTION_CLEANUP;  /* filter==0 means cleanup */
            return PA_LSDA_OK;
        }
        if (filter < 0) {
            *kind = PA_ACTION_SPEC;     /* filter<0 means exception spec */
            return PA_LSDA_OK;
        }

        /* Validate TType entry; treat both catch-all and typed catch as handler matches. */
        {
            uint64_t ttype = pa_get_ttype_entry(info, (uint64_t)filter, err);
            if (*err)
                return *err;
#ifdef PA_PERSONALITY_TRACE
            if (ttype == 0)
                ++pa_dbg_catch_all;
            else
                ++pa_dbg_typed_catch;
#endif
            (void)ttype;
        }
        *kind = PA_ACTION_HANDLER;
        return PA_LSDA_OK;
    }
    *err = PA_LSDA_ERR_ACTION;
    return *err;
}


/* Find call-site covering pc: 1 = matched (lp/action set), 0 = miss or lp==0, -1 = decode error. */
static int pa_find_call_site(const pa_lsda_info *info, uintptr_t pc,
                             uint64_t *lp_out, uint64_t *action_out, int *err)
{
    const unsigned char *p = info->call_site_table;
    int entries = 0;

    while (p < info->action_table) {
        const unsigned char *entry = p;
        uint64_t start, len, lp;
        uint64_t action;

        start = pa_read_encoded(&p, info->call_site_encoding, info->region_start, err);
        if (*err)
            return -1;
        len = pa_read_encoded(&p, info->call_site_encoding, info->region_start, err);
        if (*err)
            return -1;
        lp = pa_read_encoded(&p, info->call_site_encoding, info->region_start, err);
        if (*err)
            return -1;
        action = pa_uleb128(&p, err);   /* action index is always uleb128 */
        if (*err)
            return -1;

        if ((uint64_t)(p - entry) == 0 || p > info->action_table) {
            *err = PA_LSDA_ERR_TRUNCATED;   /* table length mismatch */
            return -1;
        }

        if (++entries > 4096) {
            *err = PA_LSDA_ERR_OVERFLOW;
            return -1;
        }

        /* Call-site table is sorted by start; stop early. */
        if (pc < info->lp_start + start)
            return 0;
        if (pc < info->lp_start + start + len) {
            if (lp == 0)
                return 0;       /* covered region without landing pad */
            *lp_out = info->lp_start + lp;
            *action_out = action;
            return 1;
        }
    }
    return 0;
}


/* Must remain non-static and used because only .cfi_personality references it. */
__attribute__((used))
_Unwind_Reason_Code
pa_personality(int version, _Unwind_Action actions,
               _Unwind_Exception_Class ex_class,
               struct _Unwind_Exception *exc,
               struct _Unwind_Context *ctx)
{
    pa_lsda_info info;
    enum pa_action_kind kind;
    uint64_t lp = 0, cs_action = 0;
    int64_t filter = 0;
    uintptr_t ip;
    uintptr_t pc;
    int before_insn = 0;
    int err;
    int found;

#ifdef PA_PERSONALITY_TRACE
    ++pa_dbg_calls;
#endif

    if (version != 1)
        return _URC_FATAL_PHASE1_ERROR;

    /* Never install landing pads during _UA_FORCE_UNWIND (thread cancel / forced unwind). */
    if (actions & _UA_FORCE_UNWIND) {
#ifdef PA_PERSONALITY_TRACE
        ++pa_dbg_force_unwind;
        ++pa_dbg_continue;
#endif
        return _URC_CONTINUE_UNWIND;
    }

    /* Frames without LSDA have no handlers. */
    if (!_Unwind_GetLanguageSpecificData(ctx)) {
#ifdef PA_PERSONALITY_TRACE
        ++pa_dbg_continue;
#endif
        return _URC_CONTINUE_UNWIND;
    }

    /* Subtract 1 from return IP so calls at the end of a protected range match [start, start+len). */
    ip = (uintptr_t)_Unwind_GetIPInfo(ctx, &before_insn);
    pc = before_insn ? ip : ip - 1;

    err = pa_parse_lsda(ctx, &info);
    if (err != PA_LSDA_OK) {
        pa_personality_last_error = err;
#ifdef PA_PERSONALITY_TRACE
        ++pa_dbg_errors;
        if (pa_dbg_verbose)
            fprintf(stderr, "[pa_personality] actions=%#x ip=%#lx LSDA decode failed err=%d\n",
                    (unsigned)actions, (unsigned long)ip, err);
#endif
        return _URC_FATAL_PHASE1_ERROR;
    }

    found = pa_find_call_site(&info, pc, &lp, &cs_action, &err);
    if (found < 0) {
        pa_personality_last_error = err;
#ifdef PA_PERSONALITY_TRACE
        ++pa_dbg_errors;
        if (pa_dbg_verbose)
            fprintf(stderr, "[pa_personality] actions=%#x ip=%#lx call-site table decode failed err=%d\n",
                    (unsigned)actions, (unsigned long)ip, err);
#endif
        return _URC_FATAL_PHASE1_ERROR;
    }

    if (found == 0 || lp == 0) {
        /* PC outside any landing-pad range. */
#ifdef PA_PERSONALITY_TRACE
        ++pa_dbg_continue;
#endif
        return _URC_CONTINUE_UNWIND;
    }

    /* PC matched a landing pad; classify its action. */
    err = pa_classify_action(&info, cs_action, &kind, &filter, &err);
    if (err != PA_LSDA_OK) {
        pa_personality_last_error = err;
#ifdef PA_PERSONALITY_TRACE
        ++pa_dbg_errors;
        if (pa_dbg_verbose)
            fprintf(stderr, "[pa_personality] actions=%#x ip=%#lx action table decode failed err=%d\n",
                    (unsigned)actions, (unsigned long)ip, err);
#endif
        return _URC_FATAL_PHASE1_ERROR;
    }

    if (kind == PA_ACTION_CLEANUP) {
#ifdef PA_PERSONALITY_TRACE
        ++pa_dbg_cleanup_entries;
#endif
    }

#ifdef PA_PERSONALITY_TRACE
    if (pa_dbg_verbose) {
        static const char *const kind_name[] = { "cleanup", "handler", "spec" };
        fprintf(stderr,
                "[pa_personality] actions=%#x ip=%#lx pc=%#lx cfa=%#lx lp=%#lx action=%lu kind=%s filter=%ld\n",
                (unsigned)actions, (unsigned long)ip, (unsigned long)pc,
                (unsigned long)_Unwind_GetCFA(ctx), (unsigned long)lp,
                (unsigned long)cs_action, kind_name[(int)kind], (long)filter);
    }
#endif

    if (actions & _UA_SEARCH_PHASE) {
#ifdef PA_PERSONALITY_TRACE
        ++pa_dbg_search;
#endif
        if (kind == PA_ACTION_HANDLER)
            return _URC_HANDLER_FOUND;
        if (kind == PA_ACTION_SPEC) {
            /* Exception specs are unsupported; continue unwinding instead of terminating. */
#ifdef PA_PERSONALITY_TRACE
            ++pa_dbg_spec;
#endif
        }
#ifdef PA_PERSONALITY_TRACE
        ++pa_dbg_continue;
#endif
        return _URC_CONTINUE_UNWIND;
    }

    #ifdef PA_PERSONALITY_TRACE
    ++pa_dbg_cleanup;
#endif

    if (actions & _UA_HANDLER_FRAME) {
        if (kind != PA_ACTION_HANDLER) {
            /* Defensive continue: phase 1 only marks filter>0 frames as handlers. */
#ifdef PA_PERSONALITY_TRACE
            if (kind == PA_ACTION_SPEC)
                ++pa_dbg_spec;
            ++pa_dbg_continue;
#endif
            return _URC_CONTINUE_UNWIND;
        }
#ifdef PA_PERSONALITY_TRACE
        ++pa_dbg_handler_frames;
#endif
    } else if (kind != PA_ACTION_CLEANUP) {
        /* Skip outer handler/spec frames when an inner handler was already chosen. */
#ifdef PA_PERSONALITY_TRACE
        if (kind == PA_ACTION_SPEC)
            ++pa_dbg_spec;
        ++pa_dbg_continue;
#endif
        return _URC_CONTINUE_UNWIND;
    }

    /* Release frame records deeper than this handler before entering the landing pad:
       stack is still at throw point so dead records are intact and not yet overwritten by LP calls. */
    if ((actions & _UA_HANDLER_FRAME) && pa_personality_frame_hook)
        pa_personality_frame_hook(ex_class, (uintptr_t)_Unwind_GetCFA(ctx));

#ifdef PA_PERSONALITY_TRACE
    ++pa_dbg_installs;
    ++pa_dbg_setip_calls;
#endif

    /* GR0 = exception pointer (%rax), GR1 = 0 (unused selector). Landing pad rsp equals
       pre-call rsp at the throw site, allowing standard epilogue restoration. */
    _Unwind_SetGR(ctx, 0, (uintptr_t)exc);
    _Unwind_SetGR(ctx, 1, 0);
    _Unwind_SetIP(ctx, (uintptr_t)lp);
    return _URC_INSTALL_CONTEXT;
}
