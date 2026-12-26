/* Internal runtime interface shared across runtime compilation units. */
#pragma once
#define PA_RUNTIME_ABI_VERSION 1
#define PA_FRAME_UNKNOWN ((uintptr_t)1)
#define PA_FRAME_SCAN_ONLY ((uintptr_t)2)
#define PA_FRAME_FLAGS (PA_FRAME_UNKNOWN | PA_FRAME_SCAN_ONLY)

#include <math.h>
#include <setjmp.h>
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

/* TLS qualifier for per-M globals on POSIX and Win64; #ifndef keeps compatibility with non-TLS linkers. */
#ifndef PA_MT_TLS
#define PA_MT_TLS __thread
#endif
#define PA_TEMP_TLS PA_MT_TLS

/* Platform compatibility shims (Windows vs POSIX). */
#if defined(_WIN32)
#include <winsock2.h>
#include <windows.h>
#include <direct.h>
#include <io.h>
#include <process.h>
#include "win_shim/ws2_lazy.h"

/* MinGW _setjmp takes 2 arguments; runtime C code uses PA_C_SETJMP/PA_C_LONGJMP. */

/* nfds_t is missing in some MinGW headers. */
#ifndef nfds_t
#define nfds_t unsigned long
#endif

/* Map POSIX *_r helpers to Windows *_s with POSIX argument order. */
static inline struct tm* pa_localtime_r(const time_t* t, struct tm* out) {
    return localtime_s(out, t) == 0 ? out : NULL;
}
static inline struct tm* pa_gmtime_r(const time_t* t, struct tm* out) {
    return gmtime_s(out, t) == 0 ? out : NULL;
}
#define localtime_r(t, out) pa_localtime_r((t), (out))
#define gmtime_r(t, out) pa_gmtime_r((t), (out))

/* Synthetic clock ids mapped to GetSystemTimeAsFileTime and QueryPerformanceCounter. */
#ifndef CLOCK_REALTIME
#define CLOCK_REALTIME 0
#endif
#ifndef CLOCK_MONOTONIC
#define CLOCK_MONOTONIC 1
#endif

static inline int pa_clock_gettime(int clk, struct timespec* ts) {
    if (!ts) return -1;
    if (clk == CLOCK_MONOTONIC) {
        static LARGE_INTEGER freq;
        LARGE_INTEGER now;
        if (freq.QuadPart == 0) QueryPerformanceFrequency(&freq);
        QueryPerformanceCounter(&now);
        ts->tv_sec = (time_t)(now.QuadPart / freq.QuadPart);
        ts->tv_nsec = (long)((now.QuadPart % freq.QuadPart) * 1000000000LL / freq.QuadPart);
        return 0;
    }
    {
        FILETIME ft;
        ULARGE_INTEGER u;
        GetSystemTimeAsFileTime(&ft);
        u.LowPart = ft.dwLowDateTime;
        u.HighPart = ft.dwHighDateTime;
        /* Seconds between 1601-01-01 and 1970-01-01 in 100ns units. */
        u.QuadPart -= 116444736000000000ULL;
        ts->tv_sec = (time_t)(u.QuadPart / 10000000ULL);
        ts->tv_nsec = (long)((u.QuadPart % 10000000ULL) * 100ULL);
        return 0;
    }
}
#define clock_gettime(clk, ts) pa_clock_gettime((clk), (ts))

static inline int pa_nanosleep(const struct timespec* req, struct timespec* rem) {
    (void)rem;
    if (!req) return -1;
    DWORD ms = (DWORD)(req->tv_sec * 1000 + req->tv_nsec / 1000000);
    if (ms == 0 && req->tv_nsec > 0) ms = 1;
    Sleep(ms);
    return 0;
}
#define nanosleep(req, rem) pa_nanosleep((req), (rem))

/* Bridge POSIX poll() to WSAPoll():
   - invalid handles -> POLLNVAL
   - valid non-socket handles -> treated as immediately ready
   - sockets -> passed to WSAPoll (timeout 0 if another handle is already ready) */
static inline int pa_poll(struct pollfd* fds, unsigned long n, int timeout) {
    if (n == 0) {
        if (timeout > 0) Sleep((DWORD)timeout);
        return 0;
    }
    if (!fds) return 0;
    struct pollfd* socks = (struct pollfd*)malloc(sizeof(struct pollfd) * n);
    unsigned long* smap = (unsigned long*)malloc(sizeof(unsigned long) * n);
    if (!socks || !smap) {
        free(socks);
        free(smap);
        return -1;
    }
    unsigned long ns = 0;
    int ready = 0;
    for (unsigned long i = 0; i < n; ++i) {
        fds[i].revents = 0;
        /* Test socket first; skip if ws2_32 is not yet lazily loaded. */
        int type = 0;
        int tlen = (int)sizeof type;
        if (pa_ws2.loaded &&
            pa_wsa_getsockopt((SOCKET)(uintptr_t)fds[i].fd, SOL_SOCKET, SO_TYPE, (char*)&type,
                              &tlen) == 0) {
            socks[ns].fd = fds[i].fd;
            socks[ns].events = fds[i].events;
            socks[ns].revents = 0;
            smap[ns] = i;
            ++ns;
            continue;
        }
        /* Verify non-socket CRT fd or raw HANDLE validity via GetHandleInformation. */
        intptr_t h = _get_osfhandle(fds[i].fd);
        if (h == -1) h = (intptr_t)fds[i].fd;
        DWORD hflags = 0;
        if (h == -1 || h == 0 || !GetHandleInformation((HANDLE)h, &hflags)) {
            fds[i].revents = POLLNVAL;
            ++ready;
            continue;
        }
        short ev = (short)(fds[i].events & (POLLIN | POLLOUT));
        fds[i].revents = ev;
        if (ev) ++ready;
    }
    if (ns) {
        int tmo = ready > 0 ? 0 : timeout;
        int rc = pa_wsa_WSAPoll((WSAPOLLFD*)socks, (ULONG)ns, (INT)tmo);
        if (rc > 0) {
            for (unsigned long k = 0; k < ns; ++k) {
                if (!socks[k].revents) continue;
                fds[smap[k]].revents |= socks[k].revents;
                ++ready;
            }
        } else if (rc == SOCKET_ERROR) {
            for (unsigned long k = 0; k < ns; ++k) {
                fds[smap[k]].revents |= POLLNVAL;
                ++ready;
            }
        }
    }
    free(socks);
    free(smap);
    return ready;
}
#define poll(fds, n, timeout) pa_poll((fds), (n), (timeout))

#define mkdir(path, mode) _mkdir(path)

#define timegm(tm) _mkgmtime(tm)

static inline char* pa_realpath(const char* p, char* unused) {
    (void)unused;
    char* buf = (char*)malloc(_MAX_PATH);
    if (!buf) return NULL;
    if (_fullpath(buf, p, _MAX_PATH) == NULL) { free(buf); return NULL; }
    return buf;
}
#define realpath(p, r) pa_realpath((p), (r))

static inline long pa_cpu_count(void) {
    SYSTEM_INFO si;
    GetSystemInfo(&si);
    return (long)(si.dwNumberOfProcessors ? si.dwNumberOfProcessors : 1);
}
#define pa_SC_NPROCESSORS_ONLN 1
#define sysconf(x) pa_cpu_count()
#define _SC_NPROCESSORS_ONLN pa_SC_NPROCESSORS_ONLN

#else
#include <poll.h>
#include <unistd.h>
#include <sys/wait.h>
#endif
/* msvcrt longjmp uses SEH without .pdata for generated code; Win64 uses rt_exc.c setjmp/longjmp. */
#if defined(_WIN32)
#define PA_C_SETJMP(env) pa_win_setjmp((void*)(env))
#define PA_C_LONGJMP(env, val) pa_win_longjmp((void*)(env), (val))
#else
#define PA_C_SETJMP(env) _setjmp(env)
#define PA_C_LONGJMP(env, val) _longjmp((env), (val))
#endif

/* ELF uses .type/.size; COFF rejects both directives. */
#if defined(_WIN32)
#define PA_TYPE_FUNC(n)
#define PA_SIZE_FUNC(n)
#else
#define PA_TYPE_FUNC(n) ".type " #n ",@function\n"
#define PA_SIZE_FUNC(n) ".size " #n ", .-" #n "\n"
#endif
/* Match the setjmp/longjmp ABI used by generated code. */
#if defined(_WIN32)
extern int pa_win_setjmp(void* env);
_Noreturn extern void pa_win_longjmp(void* env, int val);
#define PA_SETJMP(env) pa_win_setjmp((void*)(env))
/* Win64 POSIX shims live in runtime/win_shim/win_shim.c. */
unsigned getuid(void);
unsigned geteuid(void);
unsigned getppid(void);
char** pa_win_environ(void);
int pa_win_urandom(void* buf, size_t n);
#define PA_LONGJMP(env, val) pa_win_longjmp((void*)(env), (val))
#else
#define PA_SETJMP(env) _setjmp(env)
#define PA_LONGJMP(env, val) _longjmp((env), (val))
#endif


/* str and bytes share the four-word payload. The generated code reads
   pub (+0), byte length (+8) and data (+24) directly. The hash word is
   independent of the optional Unicode boundary index, even for SSO. */
typedef struct {
    int64_t pub;       /* str: code points; bytes: byte length */
    int64_t len;
    int64_t chash;     /* mixed dictionary hash; zero means not computed */
    const char* data;
} PyAdamasStr;

#define PYADAMAS_STR_INLINE_MAX 15

/* Sequential UTF-8 iteration cursor: (last codepoint index, next byte offset); reset to (-1, 0). */
typedef struct {
    int64_t cp;
    int64_t off;
} PyAdamasStrCursor;

/* elem_kind: 0 non-heap, 1 heap, 2 unknown/mixed, 3 untyped empty, 4 raw IEEE-754 float.
   Kind 4 has the same ownership/GC semantics as kind 0; only repr/print distinguishes them.
   heap_bits is an optional per-element heap bitmap for kind 2 (NULL falls back to RC index). */
/* Compiler-proven private list[str]: tagged byte offsets or normal string
   references, with the byte arena in place of the optional bitmap. */
#define PA_STRVEC_KIND 5
typedef struct {
    int64_t len;
    int64_t cap;
    int64_t* data;
    int64_t elem_kind;
    uint64_t* heap_bits;   /* Per-element heap bitmap; NULL falls back to RC index. */
    int64_t bits_cap;      /* Word count of heap_bits (tracked separately because cap may exceed bits_cap). */
} PyAdamasList;

/* Small lists embed data directly after PyAdamasList in the same allocation.
   Inline buffers cannot be realloc/freed; list_buf_grow replaces them with a heap buffer.
   Two pool classes: 8-slot (req cap 0 or 5..8, tuples) and 4-slot (req cap 1..4 literals). */
#define PYADAMAS_LIST_INLINE_CAP 8
#define PYADAMAS_LIST_INLINE_BYTES ((int64_t)PYADAMAS_LIST_INLINE_CAP * (int64_t)sizeof(int64_t))
#define PYADAMAS_LIST_INLINE4_CAP 4
#define PYADAMAS_LIST_INLINE4_BYTES ((int64_t)PYADAMAS_LIST_INLINE4_CAP * (int64_t)sizeof(int64_t))
static inline int64_t* list_inline_at(PyAdamasList* l) { return (int64_t*)(l + 1); }

/* Ownership view of elem_kind: maps 4 (float) to 0 (non-heap); 3 stays conservative. */
static inline int list_own_kind(int64_t k) {
    if (k == 4) return 0;
    return (int)k;
}

/* Maps elem_kind to append/prep/set heap tag (3 maps conservatively to 2). */
static inline int list_kind_heap(int64_t k) {
    if (k == 0 || k == 1 || k == 4) return (int)k;
    return 2;
}

/* Lazy range object storing bounds only. */
typedef struct {
    int64_t start;
    int64_t stop;
    int64_t step;
    int64_t len;
} PyAdamasRange;

/* Shape snapshot flags plus compiler-marked key/value domain bits. */
enum {
    DICT_F_STRKEY = 1,
    DICT_F_STRMAP = 2,
    DICT_F_KEYFLOAT = 4,
    DICT_F_KEYBOOL = 8,
    DICT_F_KEYBIG = 16,
    DICT_F_VALFLOAT = 32,
    DICT_F_VALBOOL = 64,
    DICT_F_VALBIG = 128,
    DICT_F_MARKS = 4 | 8 | 16 | 32 | 64 | 128,
};

/* Dict layout: entries + open-addressed index (entry idx + 1, 0 empty, -1 tombstone)
   + doubly linked insertion-order list + lazy order snapshot array.
   Sets reuse this struct with val_own = 0. len stays at offset 0 for codegen. */
typedef struct {
    int64_t hash;   /* 0 = empty/tombstone; live hashes are forced non-zero. */
    int64_t key;
    int64_t val;
    int32_t prev;   /* Insertion-order doubly linked list indices (-1 terminates). */
    int32_t next;
} PyAdamasDictEntry;

typedef struct {
    /* Hot cache line (first 64 bytes). */
    int64_t len;       /* Offset 0: codegen reads len directly. */
    PyAdamasDictEntry* entries;
    int32_t* index;    /* bits 0..23 = entry idx + 1 (0 empty), bits 24..31 = hash tag, 0xFFFFFFFF = tombstone. */
    int32_t* order;    /* Lazy snapshot: order[i] = entry index of i-th live item. */
    int32_t cap;       /* entries / order capacity. */
    int32_t icap;      /* Index capacity (power of two). */
    int32_t nent;      /* High-water mark of entries (including tombstones). */
    int32_t itomb;     /* Tombstone count in index table. */
    int32_t free_head; /* Tombstone freelist head (-1 terminates; next link reuses entry.key). */
    int32_t ord_len;   /* Valid length of order; != len means rebuild needed. */
    int32_t head;      /* Insertion-order list head/tail (-1 = empty). */
    int32_t tail;
    /* Warm fields (second cache line). */
    int32_t key_kind;  /* 0 int/bool, 1 str, 2 float, 3 raw, 9 raw or BigInt */
    int32_t key_own;   /* 0 non-heap, 1 heap, 2 unknown */
    int32_t val_own;   /* 0 non-heap, 1 heap, 2 unknown */
    /* Sticky flag: set when any own==2 write sees a heap pointer; cleared on new/clear.
   When key_own==val_own==2 and saw_heap==0, destroy/release/clear skip entry traversal. */
    int32_t saw_heap;
    /* Class-key __hash__/__eq__ vtable slots; -1 uses word hash/equality. */
    int64_t hash_slot;
    int64_t eq_slot;
    /* Cached DICT_F_* shape bits for fast str-key entry checks. */
    int32_t flags;
    int32_t packed_keys; /* private dense scalar map: order owns text instead */
    /* Incremented on key insert or delete to detect mutation during iteration. */
    int64_t version;
    /* defaultdict built-in factory kind; 0 = plain dict. */
    int64_t default_factory;
} PyAdamasDict;


/* Parallel type-tag encoding for unknown values.
   Default mode: heap <=> tag >= 3. With PYADAMAS_TYPE_TAGS enabled, NONE/BOOL
   remain non-heap and TUPLE/SET/BYTES/CLASS/BIG are heap (3..5 or >= 8). The
   runtime binary supports both encodings simultaneously. */
enum {
    PA_TAG_UNK   = 0,
    PA_TAG_INT   = 1,
    PA_TAG_FRAW  = 2,
    PA_TAG_FBOX  = 3,
    PA_TAG_STR   = 4,
    PA_TAG_HEAP  = 5,
    PA_TAG_NONE  = 6,   /* non-heap: None (payload 0) */
    PA_TAG_BOOL  = 7,   /* non-heap: bool (payload 0/1) */
    PA_TAG_TUPLE = 8,   /* heap: tuple (header kind LIST) */
    PA_TAG_SET   = 9,   /* heap: set (header kind DICT) */
    PA_TAG_BYTES = 10,  /* heap: bytes (header kind STR) */
    PA_TAG_CLASS = 11,  /* heap: class object (header kind OBJ + class magic) */
    PA_TAG_BIG   = 12,  /* reserved: BigInt (heap) */
};

enum {
    PYADAMAS_RC_STR = 0,
    PYADAMAS_RC_LIST = 1,
    PYADAMAS_RC_OBJ = 2,
    PYADAMAS_RC_CLOSURE = 3,
    PYADAMAS_RC_DICT = 4,
    /* User class instance; distinct from OBJ so isinstance can read payload[0] as vtable. */
    PYADAMAS_RC_INSTANCE = 5,
    /* Acyclic leaf. */
    PYADAMAS_RC_RANGE = 6,
    /* Value-type struct with scalar fields only (acyclic). */
    PYADAMAS_RC_STRUCT = 7,
    /* 8-byte boxed IEEE-754 double for unknown values (acyclic). */
    PYADAMAS_RC_CPYFLOAT = 8,
    /* Arbitrary-precision integer with inline limbs (immutable, acyclic; tracked for unknown probes). */
    PYADAMAS_RC_BIGINT = 9,
    /* 8-byte acyclic boxes distinguishing dynamic JSON null/bool from raw int 0/1. */
    PYADAMAS_RC_JSONNULL = 10,
    PYADAMAS_RC_JSONBOOL = 11,
    /* RC-managed contiguous buffer {magic, data, len, elem_kind}; acyclic leaf (see rt_buffer.c). */
    PYADAMAS_RC_BUFFER = 12,
    /* Contiguous OBJ sub-kind range [OBJ_FIRST, OBJ_LAST]; tested by pa_rc_kind_is_obj_payload. */
    PYADAMAS_RC_OBJ_GEN = 13,
    PYADAMAS_RC_OBJ_DATETIME,
    PYADAMAS_RC_OBJ_TIMEDELTA,
    PYADAMAS_RC_OBJ_PATH,
    PYADAMAS_RC_OBJ_DEQUE,
    PYADAMAS_RC_OBJ_FILE,
    PYADAMAS_RC_OBJ_AWAIT,
    PYADAMAS_RC_OBJ_TIMEOUT,
    PYADAMAS_RC_OBJ_CLASS,
    PYADAMAS_RC_OBJ_COMPLEX,
    PYADAMAS_RC_OBJ_EXCVALUE,
    PYADAMAS_RC_OBJ_TB,
    PYADAMAS_RC_OBJ_RANDOM,
    PYADAMAS_RC_OBJ_MATCH,
    PYADAMAS_RC_OBJ_REGEX,
    PYADAMAS_RC_OBJ_PROC,
    PYADAMAS_RC_OBJ_POPEN,
    PYADAMAS_RC_OBJ_EVENT,
    PYADAMAS_RC_OBJ_LOCK,
    PYADAMAS_RC_OBJ_QUEUE,
    PYADAMAS_RC_OBJ_TASKGROUP,
    PYADAMAS_RC_OBJ_TEMPLATE,
    PYADAMAS_RC_OBJ_INTERP,
    PYADAMAS_RC_OBJ_VT,
    PYADAMAS_RC_OBJ_CHAN,
    PYADAMAS_RC_OBJ_SEM,
    PYADAMAS_RC_WEAKREF,  /* Weakref side-table node (acyclic). */
    /* 8-byte acyclic int64 box distinguishing integer values from None without promoting to BigInt. */
    PYADAMAS_RC_ANYINT,
};

#define PYADAMAS_RC_OBJ_FIRST ((int64_t)PYADAMAS_RC_OBJ_GEN)
#define PYADAMAS_RC_OBJ_LAST  ((int64_t)PYADAMAS_RC_OBJ_SEM)

/* 32-byte RC header; dtor/release live in pa_rc_ops or class metadata. */
typedef struct PyAdamasRc {
    /* Only linked objects need both pointers. A live string leaf never
       joins the heap chain. Its storage returns to next/prev on pool put. */
    union {
        struct { struct PyAdamasRc* next; struct PyAdamasRc* prev; };
        char str_inline[PYADAMAS_STR_INLINE_MAX + 1];
        void* str_index;
    };
    uint32_t rc;               /* +16 refcount (0x80000000 = immortal) */
    uint32_t size;             /* +20 allocation size in bytes (>4GiB panics) */
    uint8_t kind;              /* +24 */
    uint8_t marked;            /* +25 GC flags */
    uint16_t pad;              /* +26 */
    uint32_t young_idx;        /* +28 young_buf index */
} PyAdamasRc;

/* Per-kind (dtor, release) table; OBJ entries are no-op thunks and INSTANCE reads class metadata. */
typedef struct PaRcOps {
    void (*dtor)(void*);
    void (*release)(void*);
} PaRcOps;
extern const PaRcOps pa_rc_ops[64];  /* Indexed by kind; unused entries are zero-initialized. */
/* OBJ entries are no-op thunks; INSTANCE entries read class metadata. */
void pa_rc_dtor_indirect(void* p);
void pa_gen_release_indirect(void* p);   /* OBJ_GEN release dispatches through the resume side table. */
void pa_gen_release_report(void);        /* Prints gen release table stats when PYADAMAS_GEN_TBL_STATS is set. */

/* True for OBJ or any OBJ sub-kind in [OBJ_FIRST, OBJ_LAST]. */
static inline int pa_rc_kind_is_obj_payload(int64_t k) {
    return k == PYADAMAS_RC_OBJ || (k >= PYADAMAS_RC_OBJ_FIRST && k <= PYADAMAS_RC_OBJ_LAST);
}
void pa_rc_release_indirect(void* p);

static inline void (*pa_rc_dtor_of(const PyAdamasRc* h))(void*) {
    return pa_rc_ops[(uint64_t)h->kind & 63].dtor;
}

static inline void (*pa_rc_release_of(const PyAdamasRc* h))(void*) {
    return pa_rc_ops[(uint64_t)h->kind & 63].release;
}

#define PYADAMAS_RC_IMMORTAL ((uint32_t)0x80000000u)
#define PYADAMAS_RC_HDR ((int64_t)sizeof(PyAdamasRc))
/* Marked bit 0x40: clean inline int tuple (cap=8, data=list_inline_at(l),
   elem_kind=0, heap_bits=NULL, bits_cap=0, size=112, kind=LIST, marked=UNTRACKED|ITUPLE).
   Any mutator changing these invariants must clear ITUPLE first. */
#define PYADAMAS_RC_ITUPLE 64
/* Shared marked bits between rt_core.c and rt_list.c. */
#define PYADAMAS_RC_UNTRACKED 2
#define PYADAMAS_RC_LEAF 16
/* Unconditionally clear ITUPLE on mutating paths (avoids an extra branch). */
static inline void pa_list_clear_itup(PyAdamasList* l) {
    PyAdamasRc* h = ((PyAdamasRc*)l) - 1;
    h->marked &= (uint8_t)~PYADAMAS_RC_ITUPLE;
}
/* Dedicated freelist for clean inline integer tuples (used by codegen). */
extern PA_MT_TLS PyAdamasRc* pa_tuple_itup_pool;
extern PA_MT_TLS int pa_tuple_itup_pool_count;
/* Toggle for inline itup release in pa_list_self_suffix (PYADAMAS_SUFFIX_ITUP_FAST=0 disables). */
extern int pa_rc_suffix_itup_fast;
/* Shared pool cap for tuple_itup_pool_put and pa_list_self_suffix. */
#define PA_TUPLE_ITUP_POOL_MAX 512
/* Exported for codegen tuple allocation fast path. */
extern PA_MT_TLS PyAdamasRc* pa_list_inline_pool;
extern PA_MT_TLS int pa_list_inline_pool_count;
_Static_assert(sizeof(PyAdamasRc) == 32, "codegen literal headers must match PyAdamasRc size");
_Static_assert(offsetof(PyAdamasRc, rc) == 16, "codegen RC offset");
_Static_assert(sizeof(PyAdamasStr) == 32 && offsetof(PyAdamasStr, pub) == 0 &&
               offsetof(PyAdamasStr, len) == 8 && offsetof(PyAdamasStr, chash) == 16 &&
               offsetof(PyAdamasStr, data) == 24, "string payload ABI");

/* Bit 0x40 is kind-specific: inline tuple on LIST, compact leaf or view
   on STR. A view has one extra owner word; slab strides are multiples of 16. */
#define PYADAMAS_STR_SPECIAL 64
#define STR_VIEW_SIZE (sizeof(PyAdamasStr) + sizeof(PyAdamasStr*))
static inline int pa_str_is_view(const PyAdamasRc* h) {
    return (h->marked & PYADAMAS_STR_SPECIAL) && h->size == STR_VIEW_SIZE;
}
void** pa_str_slab_index(PyAdamasRc* h, int create);
PyAdamasStr* pa_str_suffix_view(PyAdamasStr* src, int64_t off, int64_t count);

static inline void** pa_str_index_slot(PyAdamasStr* s, int create) {
    PyAdamasRc* h = (PyAdamasRc*)s - 1;
    if (h->rc == PYADAMAS_RC_IMMORTAL || h->kind != PYADAMAS_RC_STR) return NULL;
    if (h->marked & PYADAMAS_STR_SPECIAL) {
        if (pa_str_is_view(h)) return &h->str_index;
        return h->size == sizeof(*s) ? NULL : pa_str_slab_index(h, create);
    }
    if (h->size <= sizeof(*s) + PYADAMAS_STR_INLINE_MAX + 1) return NULL;
    if (h->marked & (PYADAMAS_RC_UNTRACKED | PYADAMAS_RC_LEAF)) return &h->str_index;
    return (void**)(s + 1);
}

#define PYADAMAS_GC_THRESHOLD (2 * 1024 * 1024)

/* Frame record pushed on function entry for exception unwinding and conservative GC roots.
   Low 2 bits of slots[i]: bit0 = possibly non-heap, bit1 = scan-only (borrowed).
   scan_mask is a conservative superset bitmap; NULL scans all scan_words. */
typedef struct PyAdamasFrame {
    struct PyAdamasFrame* prev;
    int64_t n;
    void* scan_base;    /* Temp area base (vreg slots); NULL if none. */
    int64_t scan_words; /* Temp area length in 8-byte words. */
    const uint64_t* scan_mask; /* Temp area bitmap; NULL scans full range. */
    /* Frame CFA (rsp + frame_bytes + 8, matching .cfi_def_cfa).
   Table-driven unwinding cleans frames with cfa <= target_cfa (see rt_eh.c). */
    uintptr_t cfa;
    void* slots[];      /* Slot addresses (void**). */
} PyAdamasFrame;

typedef struct PyAdamasHandler {
    jmp_buf env;  /* Must remain first: handler pointer doubles as setjmp buffer pointer. */
    struct PyAdamasHandler* prev;
    int64_t mark;
    /* pa_eh_depth at push time: equal means this setjmp domain handles throws via longjmp;
   unequal means an outer table-driven try exists and throws must unwind. */
    int64_t eh_depth_at_push;
    /* Frame stack top at push time; unwind stops before this frame. */
    struct PyAdamasFrame* frame;
    /* Owning generator while suspended (NULL otherwise); keeps record valid for rearm. */
    void* suspend_owner;
    /* Non-zero if heap-allocated by pa_handler_push (stack records must not return to freelist). */
    int64_t heap_alloc;
} PyAdamasHandler;

typedef struct PyAdamasTraceFrame {
    const char* file;
    const char* func;
    int32_t line;
    int32_t pad;
    /* Captured frame CFA (0 = unknown); used to trim pending tracebacks on except entry. */
    uintptr_t cfa;
    struct PyAdamasTraceFrame* next;
} PyAdamasTraceFrame;

typedef struct PyAdamasException {
    char* type;     /* Exception class name. */
    char* message;  /* May be empty, never NULL. */
    /* Once materialized, value owns args/cause and links into GC root list. */
    struct PyAdamasExcValue* value;  /* owned */
    struct PyAdamasException* value_next;
    struct PyAdamasException** value_link;
    bool no_args;      /* Distinguishes omitted message from explicit empty string. */
    bool translated;   /* After PEP 479 conversion, value holds the original StopIteration pending as cause. */
    /* Logical frames from generators/coroutines (outermost first), malloc list. */
    struct PyAdamasTraceFrame* trace;
    /* Captured physical frame chains (enabled only when pa_lang_gaps_rt is set).
   phys is committed; phys_extra is trimmed to handler CFA on except entry. */
    struct PyAdamasTraceFrame* phys;
    struct PyAdamasTraceFrame* phys_extra;
    /* Handler frame CFA written by personality phase 2 (0 = unset). */
    uintptr_t handler_cfa;
} PyAdamasException;

typedef struct PyAdamasExcSave {
    PyAdamasException* prev;
    struct PyAdamasExcSave* up;
    PyAdamasHandler* handler;  /* Outer handler protecting this scope (identity only). */
    int eh_depth;
    void* inst;
    PyAdamasList* args;
    struct PyAdamasExcSave* root_next;
} PyAdamasExcSave;

/* Value wrapper for exception instances; control flow uses PyAdamasException*. */
#define PYADAMAS_EXCVAL_MAGIC 0x4558435600000001LL
typedef struct PyAdamasExcValue {
    int64_t magic;
    char* type;
    char* message;
    PyAdamasList* args;             /* Owned: args[0] is the message string. */
    struct PyAdamasExcValue* cause; /* __cause__, owned RC object. */
    struct PyAdamasExcValue* context; /* implicit chain, independently owned */
    bool suppress_context;
    /* Owned copies of physical trace chains preserved across ExcValue round-trips. */
    struct PyAdamasTraceFrame* trace;
    struct PyAdamasTraceFrame* trace_extra;
} PyAdamasExcValue;

/* RC-managed complex number identified by PYADAMAS_COMPLEX_MAGIC. */
#define PYADAMAS_COMPLEX_MAGIC 0x434f4d5000000001LL
typedef struct {
    int64_t magic;
    double re;
    double im;
} PyAdamasComplex;

/* Arbitrary-precision integer (runtime/rt_big.c): immutable, little-endian base 2^32 limbs. */
typedef struct {
    int64_t nd;      /* 0 = zero, >0 positive, <0 negative; |nd| = limb count. */
    uint32_t d[];    /* Little-endian base 2^32 limbs stored inline. */
} PyAdamasBig;

PyAdamasBig* pa_big_from_i64(int64_t v);
PyAdamasBig* pa_big_from_u64(uint64_t v);
PyAdamasBig* pa_big_from_f64(double d);          /* int(float): truncate toward zero. */
PyAdamasBig* pa_big_from_cstr(const char* s, int64_t base);
PyAdamasBig* pa_big_from_str(PyAdamasStr* s, int64_t base);
int64_t pa_big_to_i64(PyAdamasBig* a);           /* Wrapping low-64-bit cast. */
double pa_big_to_f64(PyAdamasBig* a);            /* Correctly rounded; OverflowError if out of range. */
PyAdamasBig* pa_big_add(PyAdamasBig* a, PyAdamasBig* b);
PyAdamasBig* pa_big_sub(PyAdamasBig* a, PyAdamasBig* b);
PyAdamasBig* pa_big_mul(PyAdamasBig* a, PyAdamasBig* b);
PyAdamasBig* pa_big_floordiv(PyAdamasBig* a, PyAdamasBig* b);
PyAdamasBig* pa_big_mod(PyAdamasBig* a, PyAdamasBig* b);
PyAdamasBig* pa_big_pow(PyAdamasBig* a, PyAdamasBig* b);
PyAdamasBig* pa_big_round(PyAdamasBig* a, int64_t ndigits);
PyAdamasBig* pa_big_pow_mod(PyAdamasBig* base, PyAdamasBig* exp, PyAdamasBig* mod);
int64_t pa_big_cmp(PyAdamasBig* a, PyAdamasBig* b);   /* -1/0/1 */
int64_t pa_big_cmp_f64(PyAdamasBig* a, double d);     /* Exact comparison; NaN returns -2. */
int64_t pa_big_eq(PyAdamasBig* a, PyAdamasBig* b);
int64_t pa_big_truth(PyAdamasBig* a);
PyAdamasBig* pa_big_neg(PyAdamasBig* a);
PyAdamasBig* pa_big_abs(PyAdamasBig* a);
PyAdamasBig* pa_big_not(PyAdamasBig* a);          /* ~a = -a-1 */
double pa_big_truediv(PyAdamasBig* a, PyAdamasBig* b);  /* Correctly rounded double. */
PyAdamasBig* pa_big_and(PyAdamasBig* a, PyAdamasBig* b);
PyAdamasBig* pa_big_or(PyAdamasBig* a, PyAdamasBig* b);
PyAdamasBig* pa_big_xor(PyAdamasBig* a, PyAdamasBig* b);
PyAdamasBig* pa_big_lshift(PyAdamasBig* a, PyAdamasBig* cnt);
PyAdamasBig* pa_big_rshift(PyAdamasBig* a, PyAdamasBig* cnt);
PyAdamasStr* pa_big_str(PyAdamasBig* a);         /* Decimal string (matches repr). */
PyAdamasStr* pa_big_to_base(PyAdamasBig* a, int64_t base);  /* 2/8/10/16 */
PyAdamasStr* pa_big_fmt(PyAdamasBig* a, PyAdamasStr* spec); /* format() helper (rt_format.c). */

/* RC-managed contiguous buffer; elem_kind: 0=8-byte scalar, 1=int32, 2=float32. */
void* pa_buffer_new(int64_t n, int64_t elem_kind);
void* pa_buffer_data(void* p);
/* GC sweep helper: frees data without touching RC header. */
void pa_buffer_release_data(void* p);
void buffer_destroy(void* p);
/* dtor/release entry points for OBJ sub-kinds (OBJ_GEN..OBJ_SEM). */
void dt_destroy(void*);
void td_destroy(void*);
void path_destroy(void*);
void dq_destroy(void*);
void file_destroy(void*);
void await_destroy(void*);
void await_gc_release(void*);
void timeout_destroy(void*);
void class_destroy(void*);
void class_gc_release(void*);
void exc_value_destroy(void*);
void exc_value_gc_release(void*);
void tb_destroy(void*);
void match_dtor(void*);
void regex_dtor(void*);
void proc_destroy(void*);
void popen_destroy(void*);
void event_destroy(void*);
void lock_destroy(void*);
void queue_destroy(void*);
void taskgroup_destroy(void*);
void template_destroy(void*);
void interp_destroy(void*);
void vt_destroy(void*);
void chan_destroy(void*);
void sem_destroy(void*);
int64_t pa_buffer_len(void* p);
int64_t pa_buffer_elem_kind(void* p);
int64_t pa_buffer_get_i64(void* p, int64_t i);
void pa_buffer_set_i64(void* p, int64_t i, int64_t v);
double pa_buffer_get_f64(void* p, int64_t i);
void pa_buffer_set_f64(void* p, int64_t i, double v);
PyAdamasComplex* pa_complex_new(double re, double im);
PyAdamasComplex* pa_complex_add(PyAdamasComplex* a, PyAdamasComplex* b);
PyAdamasComplex* pa_complex_sub(PyAdamasComplex* a, PyAdamasComplex* b);
PyAdamasComplex* pa_complex_mul(PyAdamasComplex* a, PyAdamasComplex* b);
PyAdamasComplex* pa_complex_div(PyAdamasComplex* a, PyAdamasComplex* b);
PyAdamasComplex* pa_complex_neg(PyAdamasComplex* a);
double pa_complex_abs(PyAdamasComplex* a);
double pa_complex_real(PyAdamasComplex* a);
double pa_complex_imag(PyAdamasComplex* a);
PyAdamasComplex* pa_complex_conj(PyAdamasComplex* a);
PyAdamasStr* pa_complex_str(PyAdamasComplex* a);
int64_t pa_complex_eq(PyAdamasComplex* a, PyAdamasComplex* b);
int64_t pa_complex_truth(PyAdamasComplex* a);
int64_t pa_truth_unknown(int64_t v);
/* Dynamic unknown-value boxing/arithmetic helpers (rt_any.c). */
int64_t pa_any_from_f64(double v);
/* Indirect-call float ABI: pa_dyn_boxret requests boxed float return;
   pa_dyn_unbox_f64 accepts either raw double bits or a CPYFLOAT box. */
extern PA_MT_TLS int64_t pa_dyn_boxret;
extern __thread int64_t pa_cur_m;      /* Current OS thread M id (root = 0). */
void pa_mstat_dump(void);             /* Per-M heap ownership stats dump (PYADAMAS_VT_STATS). */
extern PA_MT_TLS int64_t pa_dyn_argbox;
extern PA_MT_TLS int64_t pa_dyn_ret_f64;
double pa_dyn_unbox_f64(int64_t w);
int64_t pa_any_is_float(int64_t v);
int64_t pa_any_box_int(int64_t v);
int pa_any_int_box_value(int64_t v, int64_t* out);
int pa_any_intlike_box_value(int64_t v, int64_t* out);
void pa_any_float_cache_shutdown(void);
double pa_any_to_f64(int64_t v);
int64_t pa_any_to_i64(int64_t v);
int64_t pa_any_index_i64(int64_t v);
int64_t pa_any_arith(int64_t op, int64_t a, int64_t b, int64_t da, int64_t db);
int64_t pa_any_neg(int64_t v, int64_t dv);
int64_t pa_any_big_binary(int64_t op, int64_t a, int64_t b, int64_t da, int64_t db);
int64_t pa_any_invert(int64_t v, int64_t dv);
int64_t pa_any_cmp(int64_t op, int64_t a, int64_t b, int64_t da, int64_t db);
/* Shadow-tag dynamic entry points: 0 UNK / 1 INT / 2 FRAW / 3 FBOX / 4 STR /
   5 HEAP (heap <=> >= 3). Tags guide RC/dispatch fast paths and fall back to
   the probe when UNK. PaAnyPair returns {payload, tag} in {%rax, %rdx}. */
typedef struct PaDynamic { int64_t v; int64_t tag; } PaDynamic;
typedef PaDynamic PaAnyPair;
_Static_assert(sizeof(PaDynamic) == 16, "dynamic ABI requires two words");
PaDynamic pa_dyn_borrow(int64_t v, int64_t tag);
PaDynamic pa_dyn_retain(PaDynamic value);
PaDynamic pa_dyn_move(PaDynamic* slot);
void pa_dyn_release(PaDynamic* slot);
int64_t pa_any_load_tag(int64_t v);
PyAdamasBig* pa_any_to_big(int64_t v);
PaAnyPair pa_any_arith_t(int64_t op, int64_t a, int64_t tag_a,
                         int64_t b, int64_t tag_b, int64_t reuse_ok);
PaAnyPair pa_any_neg_t(int64_t v, int64_t tag, int64_t reuse_ok);
PaAnyPair pa_any_big_binary_t(int64_t op, int64_t a, int64_t tag_a, int64_t b, int64_t tag_b);
PaAnyPair pa_any_invert_t(int64_t v, int64_t tag);
int64_t pa_any_cmp_t(int64_t op, int64_t a, int64_t tag_a,
                     int64_t b, int64_t tag_b);
int64_t pa_any_is_float_t(int64_t v, int64_t tag);
double pa_any_to_f64_t(int64_t v, int64_t tag);
int64_t pa_any_to_i64_t(int64_t v, int64_t tag);
void pa_print_any_repr(int64_t v);
/* Runtime type codes, isinstance predicates, and tag-aware repr helpers.
   Falls back to object header kind when the tag carries no concrete type. */
int64_t pa_any_type(int64_t v, int64_t tag);
int64_t pa_any_type_is(int64_t v, int64_t tag, int64_t code);
PyAdamasStr* pa_repr_any_t(int64_t v, int64_t tag);
void pa_print_any_repr_t(int64_t v, int64_t tag);
PyAdamasStr* pa_fmt_i64(int64_t v, PyAdamasStr* spec);
PyAdamasStr* pa_fmt_u64(uint64_t v, PyAdamasStr* spec);
PyAdamasStr* pa_fmt_bool(int64_t v, PyAdamasStr* spec);
PyAdamasStr* pa_fmt_f64(double v, PyAdamasStr* spec);
PyAdamasStr* pa_fmt_str(PyAdamasStr* v, PyAdamasStr* spec);
PyAdamasStr* pa_percent_format(PyAdamasStr* pat, PyAdamasList* args, PyAdamasStr* desc, int64_t is_bytes);
PyAdamasStr* pa_fmt_complex(PyAdamasComplex* v, PyAdamasStr* spec);
PyAdamasStr* pa_repr_str(PyAdamasStr* v);


typedef struct {
    int64_t magic;
    int64_t kind;      /* 1 sleep, 2 gather, 3 task, 4 asyncgen, 5 future, 6 fd, 8 wait_for */
    int64_t done;
    int64_t starting;  /* Gather is starting children; defer completion until launch ends. */
    int64_t result;    /* owned */
    int64_t result_kind; /* Result ownership: 0 = raw value (e.g. double bits), 1 = RC reference. */
    int64_t exc;       /* PyAdamasException* */
    int64_t waiter;    /* owned ref */
    int64_t deadline_ms;
    int64_t remaining;
    int64_t task_coro; /* task: wrapped coroutine (owned). */
    int64_t cancelled;
    int64_t driver_gen; /* kind 4: driven async generator (owned). */
    int64_t driver_sent; /* kind 4: value passed to asend (owned). */
    int64_t driver_close; /* kind 4: aclose mode. */
    int64_t driver_throw; /* kind 4: injected exception (owned PyAdamasException*). */
    int64_t driver_await_result; /* kind 4: frame slot populated by inner await result/exception. */
    int64_t driver_default; /* kind 4: nonzero = 1 + yield boxing flags; result owns the default */
    int64_t pending;    /* future/fd: queued in loop_pending/loop_fds. */
    int64_t fd;         /* kind 6: awaited fd. */
    int64_t write;      /* kind 6: 0 = read, 1 = write. */
    PyAdamasList* waiters;  /* kind 3/5: waiter list (owned refs). */
    PyAdamasList* results;
    PyAdamasList* children;
    PyAdamasList* callbacks; /* kind 5: add_done_callback list (owned refs). */
} PyAdamasAwait;

#define PYADAMAS_GEN_HEADER 10
#define PYADAMAS_CORO_MAGIC 0x434f524f00000001LL
#define PYADAMAS_AGEN_MAGIC 0x4147454e00000001LL
#define PYADAMAS_AWAIT_MAGIC 0x4157414954000001LL

extern PyAdamasRc* heap_head;
extern int64_t alloc_since_gc;
extern int gc_ready;
extern int gc_sweeping;
extern PyAdamasRc** rc_index;
extern size_t rc_index_cap;
extern size_t rc_index_fill;
extern size_t rc_index_live;
/* Per-M TLS state (POSIX and Win64). */
extern PA_MT_TLS void** temp_stack;
extern PA_MT_TLS int64_t temp_len;
extern PA_MT_TLS int64_t temp_cap;
extern PA_MT_TLS PyAdamasHandler* handler_top;
/* Inline write avoids cross-TU call on every generator resume. */
extern void* pa_gen_owner;
static inline void pa_gen_set_handler_owner(void* g) { pa_gen_owner = g; }
/* Exception context depth; resume fast path checks it before calling pa_exc_unwind. */
extern PA_MT_TLS int64_t pa_exc_node_depth;

/* Runtime diagnostics (rt_diag.c); no-ops unless enabled via env. */
extern int pa_diag_rc_on;   /* -1 = uninitialized, 0 = off, 1 = on */
/* Initialize RC trace toggle once and return 0/1. */
int pa_diag_rc_init(void);
void pa_diag_rc_alloc(void* p, int64_t size, int32_t kind);
void pa_diag_rc_free(void* p, int32_t kind);
void pa_diag_temp(const char* what, void* p, int64_t depth);
void pa_diag_snapshot(const char* when);
void pa_diag_check_use(void* p, const char* what);
void pa_exc_trace_alloc(PyAdamasException* e);
void pa_exc_trace_move(PyAdamasException* e, const char* what, void* where);
void pa_exc_trace_free(PyAdamasException* e);
extern PA_MT_TLS PyAdamasFrame* pa_frame_top;
/* Unwind and release heap slots in frames strictly above target. */
void pa_frame_unwind(PyAdamasFrame* target);
/* Table-driven unwind: release frames with cfa <= target_cfa (see runtime/rt_eh.c). */
void pa_frame_unwind_to_cfa(uintptr_t target_cfa);
/* Debug line table registered at module entry for uncaught tracebacks. */
void pa_debug_register(const void* table);
void pa_print_traceback(void);
int pa_debug_lookup_pc(uintptr_t pc, const char** file, const char** func, int32_t* line);
/* Attach logical generator/coroutine frame on exception escape. */
void pa_trace_attach(PyAdamasException* e, void* gen_frame);
void pa_trace_print(const PyAdamasException* e);
PyAdamasTraceFrame* pa_trace_clone(const PyAdamasTraceFrame* f);
void pa_trace_free(PyAdamasTraceFrame* f);
/* Runtime gate (pa_lang_gaps_rt) for physical traceback capture/commit. */
extern int pa_lang_gaps_rt;
void pa_lang_gaps_enable(void);
/* Capture modes: NEW full chain; VALUE prepend prior chain; RERAISE drop innermost frame first. */
#define PA_CAP_NEW 0
#define PA_CAP_VALUE 1
#define PA_CAP_RERAISE 2
void pa_trace_capture(PyAdamasException* e, int mode);
/* Trim phys_extra to pa_frame_top->cfa and merge into phys on except entry. */
void pa_trace_commit(PyAdamasException* e);
/* sys.exc_info(): returns (type, value, tb) or (None, None, None). */
PyAdamasList* pa_exc_info(void);
/* __pa_tb_frames(tb): list[(file, line, func)], outermost first. */
PyAdamasList* pa_tb_frames(void* tb);
extern PA_MT_TLS PyAdamasException* pending_exc;
extern PA_MT_TLS PyAdamasException* current_exc;
/* Current rich exception instance; 0 if none. */
extern PA_MT_TLS void* current_exc_inst;
extern PA_MT_TLS PyAdamasExcSave* exc_save_top;
/* Optional owned args list for multi-arg exceptions (shared with rt_eh.c). */
extern PA_MT_TLS PyAdamasList* pending_exc_args;

/* Table-driven unwinding runtime glue (runtime/rt_eh.c):
   wraps exceptions in Itanium ABI _Unwind_Exception with a distinct class magic
   (separate from GNUCC++) so personality ignores foreign exceptions. */
#define PA_EH_EXC_CLASS ((uint64_t)0x504145585A320001ULL)  /* "PAEXZ2" + version 1 */
/* Return codes for pa_eh_throw; success transfers control to a landing pad. */
#define PA_EH_UNCAUGHT 1  /* _Unwind_RaiseException returned _URC_END_OF_STACK. */
#define PA_EH_FATAL 2     /* Unexpected unwinder fatal error. */
/* Takes ownership of e (must not also be pending_exc) and calls _Unwind_RaiseException. */
int pa_eh_throw(PyAdamasException* e);
void pa_eh_mark_payload(void);

/* Table-driven try region depth; > 0 causes exc_longjmp to unwind instead of longjmp. */
void pa_eh_enter(void);
void pa_eh_leave(void);
_Noreturn void pa_eh_raise(PyAdamasStr* type, PyAdamasStr* msg);
_Noreturn void pa_eh_raise_value_from(PyAdamasExcValue* v, PyAdamasExcValue* cause);
_Noreturn void pa_eh_reraise(void);
_Noreturn void pa_eh_rethrow(void);
/* Called at setjmp-path function entry: returns and clears current pa_eh_depth. */
extern PA_MT_TLS int pa_eh_depth;
/* Landing-pad entry: restores pending_exc/current_exc_inst/pending_exc_args.
   Returns NULL for foreign exceptions. */
PyAdamasException* pa_eh_landing(void* unwound);
/* Idempotent landing-pad cleanup: frees only the unwind wrapper, not pending_exc. */
void pa_eh_done(void);
/* Active unwind wrapper not yet freed (debugging/assertions). */
extern PA_MT_TLS void* pa_eh_current;
extern PyAdamasList* loop_ready;
extern PyAdamasList* loop_timers;
extern PyAdamasList* loop_pending;
extern PyAdamasList* loop_fds;
extern void* loop_roots[4];
extern int loop_roots_registered;
extern int loop_running;
extern void* loop_root;
extern int loop_root_state;
extern int64_t loop_root_result;
extern PyAdamasException* loop_root_exc;
extern void** gc_globals;
extern int64_t gc_n_globals;
extern int64_t gc_globals_cap;
extern uintptr_t gc_stack_top;
extern PyAdamasRc** gc_work;
extern size_t gc_work_len;
extern PyAdamasList* sys_argv_list;

size_t rc_index_slot(PyAdamasRc* h);
void rc_index_rehash(size_t ncap);
void rc_index_put(PyAdamasRc* h);
void rc_index_del(PyAdamasRc* h);
int rc_index_has(PyAdamasRc* h);
int64_t pa_rc_inc_unknown(int64_t v);
void pa_rc_dec_unknown(int64_t v);
/* Shared unknown-value heap probe (matches pa_rc_dec_unknown, incl. exact-RC fallback).
   Inline wrapper rejects low integer values before calling the slow path. */
int pa_unknown_is_heap_slow(int64_t v);
/* Unknown-domain stats (PYADAMAS_ANY_STATS=1). */
extern int pa_any_stats_on;
extern int64_t pa_stat_any_from_f64;
extern int64_t pa_stat_any_from_f64_hit;
extern int64_t pa_stat_any_from_f64_alloc;
extern int64_t pa_stat_unknown_is_heap;
extern int64_t pa_stat_any_heap_legacy;
extern int64_t pa_stat_any_small_int;
extern int64_t pa_stat_any_raw_word;
extern int64_t pa_stat_any_raw_double_like;
extern int64_t pa_stat_any_tagged;
extern int pa_nanbox_check_on;
/* NaN-boxing mode switches (PYADAMAS_NANBOX=1, default off). */
extern int pa_nanbox_on;
extern int pa_nanbox_int_tag;
extern int pa_nanbox_imm;
void pa_nanbox_set_mode(int on);
void pa_nanbox_set_int_tag(int on);
int64_t pa_any_kind_probe(int64_t v);
#define PA_NANBOX_PTR_TAG 0xFFF8ULL
#define PA_NANBOX_INT_TAG 0xFFF9ULL
#define PA_NANBOX_IMM_TAG 0xFFFAULL
#define PA_NANBOX_PAYLOAD_MASK 0xFFFFFFFFFFFFULL
/* Immediates for int-tag mode (None/False/True): 0xFFFA | payload. */
#define PA_NANBOX_NONE_WORD  0xFFFA000000000000LL
#define PA_NANBOX_FALSE_WORD 0xFFFA000000000001LL
#define PA_NANBOX_TRUE_WORD  0xFFFA000000000002LL
static inline int pa_nanbox_is_imm(int64_t v) {
    return ((uint64_t)v >> 48) == PA_NANBOX_IMM_TAG;
}
static inline int64_t pa_nanbox_imm_payload(int64_t v) {
    return (int64_t)((uint64_t)v & PA_NANBOX_PAYLOAD_MASK);
}
static inline int pa_nanbox_is_ptr(int64_t v) {
    /* Default mode stores raw IEEE-754 doubles; negative quiet NaN
       (0xFFF8000000000000, e.g. 0.0 / 0.0 on x86-64) shares the PTR tag bits. */
    return (pa_nanbox_on || pa_nanbox_int_tag) &&
           ((uint64_t)v >> 48) == PA_NANBOX_PTR_TAG;
}
static inline int pa_nanbox_is_int(int64_t v) {
    return (pa_nanbox_on || pa_nanbox_int_tag) &&
           ((uint64_t)v >> 48) == PA_NANBOX_INT_TAG;
}
static inline int64_t pa_nanbox_untag_ptr(int64_t v) {
    return (int64_t)((uint64_t)v & PA_NANBOX_PAYLOAD_MASK);
}
static inline int64_t pa_nanbox_untag_int(int64_t v) {
    uint64_t u = (uint64_t)v & PA_NANBOX_PAYLOAD_MASK;
    if (u & (1ULL << 47)) u |= 0xFFFF000000000000ULL;  /* 48-bit sign extension */
    return (int64_t)u;
}
/* Single entry points for unknown-value encoding/decoding. */
int64_t pa_any_encode_int(int64_t v);
int64_t pa_nanbox_untag_value(int64_t v);
int64_t pa_nanbox_encode_none(int64_t unused);
int64_t pa_nanbox_encode_bool(int64_t b);
int64_t pa_any_is_none(int64_t v);
/* Canonical unknown-domain scalars: None/bool use unique immortal JSONNULL/JSONBOOL boxes;
   ints (including 0/1) remain raw machine words. */
int64_t pa_dyn_none(void);
int64_t pa_dyn_bool(int64_t b);
int64_t pa_dyn_is_bool(int64_t v, int64_t want);
/* Conversions between pointer/FFI Optional[T] (0 = None) and unknown domain (None box). */
int64_t pa_dyn_from_optional(int64_t v);
int64_t pa_dyn_to_optional(int64_t v);
int64_t pa_dyn_to_optional_scalar(int64_t v, int64_t want_bool);
double pa_dyn_to_optional_f64(int64_t v);
int64_t pa_dyn_to_optional_str(int64_t v);
int64_t pa_dyn_optional_container_guard(
    int64_t container, int64_t is_dict,
    int64_t check_keys, int64_t check_values);
int64_t pa_any_is_str(int64_t v);
PaAnyPair pa_dyn_from_optional_t(int64_t v, int64_t tag);
int64_t pa_nanbox_int_lenient(int64_t v);
int64_t pa_any_encode_f64(double v);
int64_t pa_any_encode_heap(void* p);
int64_t pa_nanbox_tagged_ptr(void* p);
void* pa_nanbox_untag_ptr_raw(int64_t w);
extern int64_t pa_stat_any_to_f64;
void pa_any_stats_dump(void);
/* NaN-box print/str prep: returns 0 if already printed; otherwise returns untagged heap ptr. */
int64_t pa_nanbox_print_prep(int64_t v);
void pa_any_stats_init(void);
/* Set when the RC index is disabled (exact-RC mode). */
extern int rc_index_off;
static inline int pa_unknown_is_heap(int64_t v) {
    if (__builtin_expect(pa_any_stats_on, 0)) ++pa_stat_unknown_is_heap;
    /* Tagged heap pointer bypasses RC index lookup. */
    if (__builtin_expect(pa_nanbox_is_ptr(v), 0)) return 1;
    /* In int-tag mode, tagged ints are negative (0xFFF9 prefix); reject before probing RC index. */
    if (__builtin_expect(pa_nanbox_int_tag && v < 0, 0)) return 0;
    if (!v || (uint64_t)v < 65536) return 0;
    /* Inline fast check avoids slow-path call when the RC index is active. */
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
    if (rc_index_has(h)) return 1;
    if (!rc_index_off) return 0;
    return pa_unknown_is_heap_slow(v);
}
void panic_c(const char* msg);
void rc_link(PyAdamasRc* h);
void rc_unlink(PyAdamasRc* h);
/* Promote an untracked/leaf object onto the GC heap chain without altering rc. */
void pa_rc_track(void* p);
void* rc_alloc(int64_t size, void (*dtor)(void*), void (*release)(void*), int64_t kind);
/* Leaf object excluded from GC chain/young_buf while keeping RC index membership. */
void* rc_alloc_leaf(int64_t size, void (*dtor)(void*), void (*release)(void*), int64_t kind);
void* rc_alloc_untracked(int64_t size, void (*dtor)(void*), void (*release)(void*), int64_t kind);
/* extra reserves trailing inline buffer bytes included in h->size. */
void* rc_alloc_ex(int64_t size, void (*dtor)(void*), void (*release)(void*), int64_t kind,
                  int64_t extra);
void* rc_alloc_untracked_ex(int64_t size, void (*dtor)(void*), void (*release)(void*),
                            int64_t kind, int64_t extra);
/* Inline RC fast paths: handle rc > 1 outside GC inline; delegate 0/GC/stats to slow paths. */
void pa_rc_inc_slow(void* p);
void pa_rc_dec_slow(void* p);
/* Global-root exit release: defers plain instances to pa_gc_shutdown. */
void pa_rc_dec_exit(void* p);
extern int pa_rc_stats_on_fast;   /* Exported alias of rc_stats_on. */
extern int pa_gc_phase_fast;      /* Exported alias of gc_phase. */
extern int pa_gc_incr_mark_fast;  /* Exported alias of incremental-mark enable flag (gates write barrier). */
void pa_gc_write_barrier(int64_t v);
/* Defer secondary-buffer frees while marking is active. */
int pa_gc_mark_active(void);
void pa_gc_defer_free(void* p);  /* Dijkstra insertion barrier: shades new value during marking. */
/* Gated insertion barrier; non-heap values miss the GC set lookup safely. */
static inline void pa_gc_insert_barrier(int64_t v) {
    if (__builtin_expect(pa_gc_incr_mark_fast != 0, 0)) pa_gc_write_barrier(v);
}

/* Enables atomic RC ops for shared objects under M>1 concurrent mode. */
extern int pa_rc_atomic_enabled;

#ifndef PA_RC_NO_INLINE
static inline void pa_rc_inc_fast(void* p) {
    if (__builtin_expect(pa_rc_stats_on_fast != 0, 0) ||
        __builtin_expect(p == NULL, 0)) {
        pa_rc_inc_slow(p);
        return;
    }
    PyAdamasRc* h = (PyAdamasRc*)p - 1;
    /* Skip immortal objects (literals). */
    if (__builtin_expect(h->rc == PYADAMAS_RC_IMMORTAL, 0)) return;
    if (__builtin_expect(h->rc <= 0, 0)) {
        pa_rc_inc_slow(p);   /* Delegate error reporting to slow path. */
        return;
    }
    if (__builtin_expect(pa_rc_atomic_enabled, 0)) {
        __atomic_add_fetch(&h->rc, 1, __ATOMIC_SEQ_CST);
        return;
    }
    h->rc++;
}
#endif /* !PA_RC_NO_INLINE */

#ifndef PA_RC_NO_INLINE
static inline void pa_rc_dec_fast(void* p) {
    if (__builtin_expect(pa_rc_stats_on_fast != 0, 0) ||
        __builtin_expect(pa_gc_phase_fast != 0, 0) ||
        __builtin_expect(p == NULL, 0)) {
        pa_rc_dec_slow(p);
        return;
    }
    PyAdamasRc* h = (PyAdamasRc*)p - 1;
    if (__builtin_expect(h->rc == PYADAMAS_RC_IMMORTAL, 0)) return;
    /* Fast path handles rc > 1 only; drop to 0 delegates to slow path. */
    if (__builtin_expect(pa_rc_atomic_enabled, 0)) {
        uint32_t cur = __atomic_load_n(&h->rc, __ATOMIC_ACQUIRE);
        if (cur > 1) {
            while (!__atomic_compare_exchange_n(&h->rc, &cur, cur - 1, 0,
                                               __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) {
                if (cur <= 1) break;
            }
            if (cur > 1) return;
        }
        pa_rc_dec_slow(p);
        return;
    }
    if (__builtin_expect(h->rc > 1, 1)) {
        h->rc--;
        return;
    }
    pa_rc_dec_slow(p);
}
#endif /* !PA_RC_NO_INLINE */

/* Use inline RC fast paths internally; rt_core.c defines PA_RC_NO_INLINE to emit external symbols. */
#ifndef PA_RC_NO_INLINE
#define pa_rc_inc(p) pa_rc_inc_fast(p)
#define pa_rc_dec(p) pa_rc_dec_fast(p)
#else
/* rt_core.c calls external symbols. */
void pa_rc_inc(void* p);
void pa_rc_dec(void* p);
#endif

int64_t pa_rc_mark(void);
void pa_rc_temp(void* p);
void pa_rc_temp_unknown(int64_t v);
void pa_rc_temp_take(void* p);
void pa_rc_cleanup(int64_t mark);

/* Temporary GC root pin for C-local objects not yet returned to callers.
   pa_gc_pin retains and pushes onto temp_stack (does not transfer ownership);
   pa_gc_unpin pops by value and releases. Exception-safe via pa_rc_cleanup.
   Use only for short-lived construction windows, not per-element hot paths. */
static inline void pa_gc_pin(void* p) {
    if (!p) return;
    pa_rc_inc(p);
    pa_rc_temp(p);
}


static inline void pa_gc_unpin(void* p) {
    if (!p) return;
    pa_rc_temp_take(p);
    pa_rc_dec(p);
}

/* Scope-bound pin/unpin guard via GCC cleanup attribute.
   Note: cleanup does not run across longjmp; exception unwinding relies on temp_stack. */

static inline void pa_pin_cleanup_(void* pp) {
    void* p = *(void**)pp;
    if (p) pa_gc_unpin(p);
}

/* Declare cleanup guard _pa_pin_<var> and pin var for the current scope. */
#define PA_PIN_SCOPE(var)                                            \
    void* _pa_pin_##var __attribute__((cleanup(pa_pin_cleanup_), unused)) = \
        (void*)(var);                                                \
    pa_gc_pin((void*)(var))

/* Transfer ownership out of the scope guard without unpinning. */
#define PA_PIN_RELEASE(var) (_pa_pin_##var = NULL)

/* Scope-bound free() guard for malloc/calloc buffers. */
static inline void pa_free_cleanup_(void* pp) {
    void* p = *(void**)pp;
    free(p);
}

#define PA_FREE_SCOPE(var)                                          \
    void* _pa_free_##var __attribute__((cleanup(pa_free_cleanup_), unused)) = \
        (void*)(var)

/* Disarm free guard after transferring or manually freeing var. */
#define PA_FREE_RELEASE(var) (_pa_free_##var = NULL)
void pa_rc_shutdown(void);
void pa_register_literals(void** objs, int64_t n);
int64_t pa_tuple_inline_finish(int64_t base);

/* Invoked with payload pointer once a target is confirmed dying (after __del__). */
extern void (*pa_weak_hook)(void*);

void pa_weakref_enable(void);
int64_t pa_weakref_new(int64_t payload, int64_t shared);
int64_t pa_weakref_get(int64_t refobj);
int64_t pa_weakref_count(int64_t payload);
void pa_weakref_selftest(void);
void closure_destroy(void* p);
void closure_gc_release(void* p);
void* pa_closure_new(int64_t code, int64_t n_caps);
PyAdamasStr* str_alloc_raw(int64_t len);
/* SSO string fast-path mode flag (initialized in pa_str_fast_mode_init). */
extern int pa_str_sso_fast;
/* Pooled small-object fast-path toggle (PYADAMAS_STR_ALLOC_FAST=0 disables). */
extern int pa_alloc_fast;
/* Short-string pooled fast path; returns NULL if total exceeds pool classes. */
PyAdamasStr* pa_str_alloc_pool_fast(int64_t total);
/* 8-slot inline untracked list (kind 0/4) fast path; caller fills remaining fields. */
PyAdamasList* pa_list_inline8_alloc_fast(void);
PyAdamasStr* str_seal(PyAdamasStr* s);
PyAdamasStr* str_seal_n(PyAdamasStr* s, int64_t pub);
PyAdamasStr* str_new(const char* p, int64_t len);
PyAdamasStr* str_alloc_raw_cap(int64_t len, int64_t cap);
void pa_str_iadd_slot(PyAdamasStr** slot, PyAdamasStr* b);
PyAdamasStr* str_new_bytes(const char* p, int64_t len);
PyAdamasStr* str_new_ascii(const char* p, int64_t len);
int64_t str_count_cp(const char* p, int64_t n);
int str_seq_len(unsigned char b);
int64_t str_prev_cp(const PyAdamasStr* s, int64_t off);
int64_t str_cp_to_byte(const PyAdamasStr* s, int64_t cp);
uint32_t str_cp_at(const PyAdamasStr* s, int64_t off, int* plen);
int str_cp_bytes(uint32_t cp);
int str_cp_encode(uint32_t cp, char* out);
/* Sequential codepoint lookup using cursor (last cp index, next byte offset). */
PyAdamasStr* pa_str_char_at_cursor(PyAdamasStr* s, int64_t i, PyAdamasStrCursor* cur);
/* Copy C char* to PyAdamasStr; _opt maps NULL to NULL instead of "". */
PyAdamasStr* pa_str_from_cstr(const char* p);
PyAdamasStr* pa_str_from_cstr_opt(const char* p);
void exc_free(PyAdamasException* e);
PyAdamasException* exc_new(const char* type, const char* msg);
PyAdamasException* pa_raise_prep(PyAdamasStr* type, PyAdamasStr* msg);
PyAdamasException* exc_clone(PyAdamasException* e);
const char* exc_parent(const char* name);
int exc_is_a(const char* child, const char* want);
int pa_exc_is_registered(const char* name);
void exc_print_uncaught(PyAdamasException* e);
/* PEP 479: convert escaping StopIteration (and subclasses) to RuntimeError in place. */
void pa_exc_pep479(PyAdamasException* e, const char* msg);
void pa_exc_generator_error(PyAdamasException* e, const char* msg);
_Noreturn void exc_longjmp(void);
void* pa_handler_push(void);
void pa_handler_leave(void* p);
void pa_handler_discard(void* p);
void pa_handler_suspend(void* p);
void pa_handler_rearm(void* p);
void pa_handler_free(void* p);
int64_t pa_exc_matches(PyAdamasStr* want);
PyAdamasStr* pa_exc_accept(void);
PyAdamasExcValue* pa_exc_accept_value(void);
PyAdamasExcValue* pa_exc_value_new(PyAdamasStr* type, PyAdamasStr* msg);
PyAdamasExcValue* pa_exc_value_from_exc(PyAdamasException* e);
PyAdamasException* pa_exc_from_value(PyAdamasExcValue* v);
void pa_raise_value(PyAdamasExcValue* v);
void pa_raise_value_from(PyAdamasExcValue* v, PyAdamasExcValue* cause);
/* Build/set globals/capture traceback without throwing (shared by longjmp and unwind paths). */
PyAdamasException* pa_raise_value_from_prep(PyAdamasExcValue* v, PyAdamasExcValue* cause);
PyAdamasExcValue* pa_exc_value_cause(PyAdamasExcValue* v);
PyAdamasExcValue* pa_exc_value_context(PyAdamasExcValue* v);
int64_t pa_exc_value_suppressed(PyAdamasExcValue* v);
int64_t pa_exc_explicit_cause(int64_t cause);
void pa_exc_chain_injected(PyAdamasException* raised);
void pa_exc_register(PyAdamasStr* child, PyAdamasStr* parent);
PyAdamasList* pa_exc_value_args(PyAdamasExcValue* v);
PyAdamasStr* pa_exc_value_str(PyAdamasExcValue* v);
PyAdamasStr* pa_exc_value_type_name(PyAdamasExcValue* v);
void pa_exc_done(void);
void pa_exc_unwind_handled(void);
void pa_exc_prepare_reraise(void);
void pa_exc_mark_saved(void);
void pa_exc_detach_values(void);
/* Generator/coroutine exception context switch: saves/restores current_exc and
   exc_save_top; leave unwinds only back to token. */
int64_t pa_exc_enter(int64_t* cur, int64_t* top);
void pa_exc_leave(int64_t* cur, int64_t* top, int64_t token);
int64_t pa_exc_depth(void);
void pa_exc_unwind(int64_t depth);
void pa_exc_clear(void);
PyAdamasStr* pa_exc_type_name(void);
PyAdamasStr* pa_exc_message(void);
void pa_raise(PyAdamasStr* type, PyAdamasStr* msg);
/* Same as pa_raise, but consumes ownership of type and msg. */
void pa_raise_own(PyAdamasStr* type, PyAdamasStr* msg);
_Noreturn void pa_raise_args(PyAdamasStr* type, PyAdamasList* args);
PyAdamasExcValue* pa_exc_value_new_args(PyAdamasStr* type, PyAdamasList* args);
void pa_reraise(void);
void pa_exc_reraise(void);
PyAdamasExcValue* pa_exc_take_value(void);
void pa_raise_instance(void* inst, PyAdamasStr* type); /* Throw rich exception instance (noreturn). */
/* Prepare rich exception instance without throwing (used by unwind path). */
PyAdamasException* pa_raise_instance_prep(void* inst, PyAdamasStr* type);
void* pa_exc_accept_instance(void);                      /* Extract rich exception instance on except, or 0 if none. */
void pa_exc_reraise_value_if(PyAdamasExcValue* v);
_Noreturn void pa_raise_c(const char* type, const char* msg);
void gen_destroy(void* g);
void* pa_gen_new(int64_t n_slots, int64_t resume, int64_t release, int64_t kind);
int64_t gen_run(void* g, int64_t sent, int* done);
void* pa_builtin_iter(void* source, int64_t kind, int64_t own);
PyAdamasList* pa_builtin_iter_list(void* frame);
int64_t pa_dynamic_scalar(int64_t v, int64_t box);
int64_t pa_next_default(void* g, int64_t fallback, int64_t own, int64_t box);
void pa_check_seq_send(int64_t sent);
int64_t pa_gen_next(void* g);
int64_t pa_gen_next_opt(void* g, int64_t* ok);
int64_t pa_gen_send(void* g, int64_t sent, int64_t non_none);
int64_t pa_gen_send_opt(void* g, int64_t sent, int64_t* ok);
/* Inject exception at suspended point; throws to caller if already finished. */
int64_t pa_gen_throw(void* g, PyAdamasExcValue* exc);
/* yield from forwarding: exc is owned PyAdamasException*; ok=1 yielded, ok=0 returned. */
int64_t pa_gen_throw_opt(void* g, int64_t exc, int64_t* ok);
void pa_gen_close(void* g);
int64_t pa_gen_close_value(void* g);
void pa_gen_finalize(void* g);
/* Release all owning frame slots via generated gcrel (idempotent). */
void pa_gen_release_slots(void* g);
int64_t now_ms(void);
int frame_is_coro(void* p);
int frame_is_agen(void* p);
int is_await_obj(void* p);
void await_destroy(void* p);
void await_gc_release(void* p);
void free_attached_exception(void* payload, int64_t size);
PyAdamasAwait* await_new(int64_t kind);
void loop_ensure(void);
void ready_push(void* c);
void* ready_pop(void);
int64_t list_take_at(PyAdamasList* l, int64_t i);
void list_clear_owned(PyAdamasList* l);
void* pending_take(void* w);
/* Invoke single-argument closure (code pointer at slot 0, env in %r10). */
void* pa_call1(void* fn, int64_t arg);
void finish_gather(PyAdamasAwait* g);
void gather_child_fail(PyAdamasAwait* g, PyAdamasException* e);
void start_gather(PyAdamasAwait* w, void* waiter);
void start_awaitable(void* obj, void* waiter);
void deliver_owned(void* waiter, void* child, int64_t value, PyAdamasException* exc,
                   int64_t value_kind);
void coro_inject(void* c, PyAdamasException* e);
void coro_finish(void* c, int64_t value, PyAdamasException* exc);
void await_from_coro(void* c, void* w);
void coro_step(void* c);
void pa_coro_rethrow(void* g);
int fire_due_timers(int64_t now);
int64_t earliest_deadline(void);
void* pa_asyncio_sleep(double secs);
void* pa_asyncio_gather(PyAdamasList* coros, int64_t result_kind);
void detach_cur(void* c);
void cancel_suspended(void* c, PyAdamasException* e);
void* pa_asyncio_create_task(void* coro, int64_t result_kind);
int64_t pa_asyncio_task_done(void* t);
int64_t pa_asyncio_task_cancel(void* t);
void gather_cancel(PyAdamasAwait* g);
void future_cancel(PyAdamasAwait* f);
void simple_wait_cancel(PyAdamasAwait* w);
void cancel_chain(void* w);
void future_settle(PyAdamasAwait* f, int64_t value, PyAdamasException* exc);
void* pa_asyncio_future_new(void);
void pa_future_set_result(void* fp, int64_t value);
int64_t pa_future_done(void* fp);
int64_t pa_future_cancelled(void* fp);
int64_t pa_future_cancel(void* fp);
void raise_exception_copy(PyAdamasException* e, const char* fallback);
int64_t pa_future_result(void* fp);
PyAdamasExcValue* pa_future_exception(void* fp);
int64_t pa_asyncio_task_result(void* tp);
PyAdamasExcValue* pa_asyncio_task_exception(void* tp);
int64_t pa_asyncio_task_cancelled(void* tp);
void pa_list_del_index(PyAdamasList* l, int64_t i);
void* pa_event_new(void);
void pa_event_set(void* e);
int64_t pa_event_is_set(void* e);
void* pa_event_wait(void* e);
void* pa_lock_new(void);
void* pa_lock_acquire(void* l);
void pa_lock_release(void* l);
int64_t pa_lock_locked(void* l);
void* pa_queue_new(int64_t maxsize, int64_t kind);
void* pa_queue_put(void* q, int64_t v);
void* pa_queue_get(void* q);
int64_t pa_queue_qsize(void* q);
int64_t pa_queue_empty(void* q);
int64_t pa_queue_full(void* q);
void* pa_queue_join(void* q);
void pa_queue_task_done(void* q);
void pa_queue_put_nowait(void* q, int64_t v);
int64_t pa_queue_get_nowait(void* q);
void* pa_timeout_new(double secs);
void pa_timeout_enter(void* t);
int64_t pa_timeout_exit(void* t);
int64_t pa_timeout_expired(void* t);
void* pa_taskgroup_new(void);
void* pa_taskgroup_add(void* g, void* coro);
void* pa_taskgroup_exit(void* g);
void pa_taskgroup_cancel(void* g);
void* pa_sem_new(int64_t value);
void* pa_sem_acquire(void* s);
void pa_sem_release(void* s);
int64_t pa_sem_locked(void* s);
void* pa_asyncio_wait_for(void* aw, double secs);
void wait_for_cancel(PyAdamasAwait* w);
void* pa_asyncio_wait_fd(int64_t fd, int64_t write);
int poll_fds(int timeout_ms);
void* pa_asyncgen_anext(void* gen);
void* pa_asyncgen_anext_default(void* gen, int64_t fallback, int64_t box);
void* pa_asyncgen_asend(void* gen, int64_t sent);
void* pa_asyncgen_aclose(void* gen);
void* pa_asyncgen_athrow(void* gen, PyAdamasExcValue* exc);
void driver_complete(PyAdamasAwait* d, int64_t value, PyAdamasException* exc);
void agen_drive(PyAdamasAwait* d);
int64_t pa_asyncio_run(void* coro);
void format_double(char* buf, size_t n, double v);
PyAdamasStr* pa_str_concat(PyAdamasStr* a, PyAdamasStr* b);
PyAdamasStr* pa_repr_tuple(PyAdamasList* t, int64_t kind);
PyAdamasStr* pa_repr_any(int64_t v);
PyAdamasStr* pa_repr_set(void* s);
PyAdamasStr* pa_repr_bytes(void* s);
PyAdamasStr* pa_repr_dict_any(PyAdamasDict* d);
PyAdamasStr* pa_str_char_at(PyAdamasStr* s, int64_t i);
PyAdamasStr* pa_str_slice(PyAdamasStr* src, int64_t start, int64_t stop, int64_t step);
PyAdamasStr* pa_bytes_slice(PyAdamasStr* src, int64_t start, int64_t stop, int64_t step);
PyAdamasStr* pa_bytes_concat(PyAdamasStr* a, PyAdamasStr* b);
PyAdamasStr* pa_bytes_repeat(PyAdamasStr* s, int64_t n);
int64_t pa_len_bytes(PyAdamasStr* s);
/* Dict/set mutation version counter (+1 on key insert/delete). */
int64_t pa_dict_version(PyAdamasDict* d);
PyAdamasStr* pa_str_encode(PyAdamasStr* s);
PyAdamasStr* pa_bytes_decode(PyAdamasStr* s);
/* NULL encoding/errors means default utf-8/strict; non-NULL must be validated str. */
PyAdamasStr* pa_str_encode_ex(PyAdamasStr* s, PyAdamasStr* enc, PyAdamasStr* err);
PyAdamasStr* pa_bytes_decode_ex(PyAdamasStr* s, PyAdamasStr* enc, PyAdamasStr* err);
/* Validate encoding/errors arg as str (tc: 1 str, 0 unknown, >=2 other static type). */
PyAdamasStr* pa_codec_arg_str(int64_t v, int64_t tc, int64_t which, int64_t fn_kind);
PyAdamasStr* pa_str_from_i64(int64_t v);
/* Lazy immortal decimal-string cache for |v| < pa_str_int_cache_limit (0 disables). */
extern int64_t pa_str_int_cache_limit;
PyAdamasStr* pa_small_int_str(int64_t v);
/* Format integer into caller buffer without allocation; returns byte count. */
int64_t pa_i64_to_buf(char* dst, int64_t v);
int64_t pa_u64_to_buf(char* dst, uint64_t v);
PyAdamasStr* pa_str_from_u64(uint64_t v);
PyAdamasStr* pa_uint_to_base(uint64_t v, int64_t base);
/* Unknown value: retains and returns str directly; otherwise formats as integer. */
PyAdamasStr* pa_str_any(int64_t v);
PyAdamasStr* pa_str_from_f64(double v);
PyAdamasStr* pa_str_from_bool(int64_t v);
PyAdamasStr* pa_str_from_none(void);
int64_t pa_str_to_i64(PyAdamasStr* s, int64_t base);
double pa_str_to_f64(PyAdamasStr* s);
int64_t pa_ord(PyAdamasStr* s);
PyAdamasStr* pa_chr(int64_t c);
PyAdamasStr* pa_int_to_base(int64_t v, int64_t base);
double pa_round_f64(double x, int64_t ndigits);
int64_t pa_round_i64(int64_t v, int64_t ndigits);
int64_t pa_str_eq(PyAdamasStr* a, PyAdamasStr* b);
/* Element-type-specialized list membership checks. */
int64_t pa_list_contains_i64(PyAdamasList* l, int64_t v);
int64_t pa_list_contains_f64(PyAdamasList* l, double v);
int64_t pa_list_contains_str(PyAdamasList* l, PyAdamasStr* v);
int64_t pa_str_cmp(PyAdamasStr* a, PyAdamasStr* b);
/* String method dispatch; op codes match compiler StrOp indices (unused args are 0). */
int64_t pa_str_method(PyAdamasStr* s, int64_t op, int64_t a0, int64_t a1, int64_t a2);
int64_t pa_bytes_method(PyAdamasStr* s, int64_t op, int64_t a0, int64_t a1, int64_t a2);

/* Opaque file object defined in rt_obj.c. */
typedef struct PyAdamasFile PyAdamasFile;
PyAdamasFile* pa_file_open(PyAdamasStr* path, int64_t fd, PyAdamasStr* mode, int64_t buffering,
                         int64_t newline, int64_t closefd);
void pa_file_config(PyAdamasFile* f, PyAdamasStr* encoding, PyAdamasStr* errors);
PyAdamasStr* pa_file_encoding(PyAdamasFile* f);
PyAdamasStr* pa_file_errors(PyAdamasFile* f);
PyAdamasStr* pa_file_read(PyAdamasFile* f, int64_t n);
PyAdamasStr* pa_file_readline(PyAdamasFile* f, int64_t size);
PyAdamasList* pa_file_readlines(PyAdamasFile* f, int64_t hint);
int64_t pa_file_write(PyAdamasFile* f, PyAdamasStr* s);
void pa_file_writelines(PyAdamasFile* f, PyAdamasList* lines);
int64_t pa_file_seek(PyAdamasFile* f, int64_t off, int64_t whence);
int64_t pa_file_tell(PyAdamasFile* f);
int64_t pa_file_truncate(PyAdamasFile* f, int64_t size);
int64_t pa_file_fileno(PyAdamasFile* f);
int64_t pa_file_isatty(PyAdamasFile* f);
int64_t pa_file_readable(PyAdamasFile* f);
int64_t pa_file_writable(PyAdamasFile* f);
int64_t pa_file_seekable(PyAdamasFile* f);
int64_t pa_file_closed(PyAdamasFile* f);
PyAdamasStr* pa_file_name(PyAdamasFile* f);
PyAdamasStr* pa_file_mode(PyAdamasFile* f);
void pa_file_close(PyAdamasFile* f);
void pa_file_flush(PyAdamasFile* f);
PyAdamasStr* pa_input(PyAdamasStr* prompt);
PyAdamasFile* pa_sys_stream(int64_t which);
void list_destroy(void* p);
void list_gc_release(void* p);
/* Batch dec for kind-1 list elements; falls back in stats/GC/diag/atomic modes. */
void pa_rc_dec_heap_batch(int64_t* vals, int64_t n);
/* Batch-release [a0, b0) and [a1, b1) with a single mode check. */
void pa_rc_dec_heap_batch_ranges(int64_t* base, int64_t a0, int64_t b0, int64_t a1,
                                 int64_t b1);
/* Inline check that stats/collect/diag/atomic flags are all zero. */
/* Combined slow-mode bit (stats | collect | diag | atomic); updated only by pa_rc_mode_refresh().
   Starts at 1 conservatively until prologue refreshes it. */
extern int pa_rc_slow_mode;
void pa_rc_mode_refresh(void);
static inline int pa_rc_fast_mode_ok(void) {
    return !(__builtin_expect(pa_rc_slow_mode != 0, 0));
}
/* Fast batch release for [0, n); caller must verify pa_rc_fast_mode_ok(). */
void pa_rc_dec_heap_slice_fast(int64_t* vals, int64_t n);
/* Grow data buffer to ncap; replaces inline buffers with a heap allocation. */
int64_t* list_buf_grow(PyAdamasList* l, int64_t ncap);
/* elem_kind: 0 non-heap, 1 heap, 2 unknown, 3 empty, 4 raw float. */
PyAdamasList* pa_list_new(int64_t cap, int64_t elem_kind);
PyAdamasList* pa_any_as_list(int64_t v);
PyAdamasList* pa_zip_star(PyAdamasList* rows);
PyAdamasList* pa_zip_star_strict(PyAdamasList* rows, int64_t strict);
void pa_rt_selftest(void);
/* Fixed-arity tuple constructor (n <= 4); elem_kind == 0 allocates untracked. */
PyAdamasList* pa_tuple_new_filled(int64_t n, int64_t elem_kind, int64_t a, int64_t b,
                                  int64_t c, int64_t d);
PyAdamasRange* pa_range_new(int64_t start, int64_t stop, int64_t step);
int64_t pa_range_len(PyAdamasRange* r);
int64_t pa_range_first(PyAdamasRange* r);
int64_t pa_range_step(PyAdamasRange* r);
int64_t pa_range_stop(PyAdamasRange* r);
int64_t pa_range_get(PyAdamasRange* r, int64_t i);
int64_t pa_range_contains(PyAdamasRange* r, int64_t v);
int64_t pa_range_eq(PyAdamasRange* a, PyAdamasRange* b);
int64_t pa_range_sum_i64(PyAdamasRange* r, int64_t start);
double pa_range_sum_f64(PyAdamasRange* r, double start);
int64_t pa_range_min_i64(PyAdamasRange* r);
int64_t pa_range_max_i64(PyAdamasRange* r);
int64_t pa_range_any(PyAdamasRange* r);
int64_t pa_range_all(PyAdamasRange* r);
PyAdamasList* pa_range_to_list(PyAdamasRange* r);
PyAdamasStr* pa_range_repr(PyAdamasRange* r);
/* heap: 0 scalar, 1 heap, 2 unknown, 4 float. */
void pa_list_append(PyAdamasList* l, int64_t v, int64_t heap);
extern int pa_strvec_enabled;
/* Common value storage for private collections. A negative word encodes
   tag:1, code points:15, bytes:16, offset:32. A nonnegative word owns a
   normal reference. Borrowed descriptors never leave a proven read. */
typedef struct {
    PyAdamasStr* owner; /* read-only spans retain one immutable source; no trailing NUL guarantee */
    size_t used, live, capacity;
    PyAdamasStr borrowed;
    char bytes[];
} PaTextArena;
PaTextArena* pa_text_reserve(PaTextArena* a, size_t extra);
void pa_text_release(PaTextArena* a);
void pa_text_shutdown(void);
extern int pa_text_span_on, pa_region_on, pa_probe_reuse_on;
static inline int64_t pa_text_word(size_t off, int64_t n, int64_t pub) {
    return (int64_t)((UINT64_C(1)<<63) | ((uint64_t)pub<<48) | ((uint64_t)n<<32) | off);
}
static inline int pa_text_fits(int64_t len, int64_t pub) {
    return (uint64_t)len <= UINT16_MAX && (uint64_t)pub <= INT16_MAX;
}
static inline int pa_text_can_take(const PyAdamasStr* s) {
    if (!s || pa_rc_atomic_enabled) return 0;
    const PyAdamasRc* h = (const PyAdamasRc*)s - 1;
    return (h->rc == 1 || (h->rc == 2 && temp_len && temp_stack[temp_len-1] == s)) &&
           h->kind == PYADAMAS_RC_STR && !pa_str_is_view(h) && pa_text_fits(s->len, s->pub);
}
static inline size_t pa_text_size(int64_t word) {
    return (size_t)(uint16_t)((uint64_t)word >> 32) + 1;
}
static inline int64_t pa_text_store(PaTextArena* a, size_t off, const char* bytes, int64_t n, int64_t pub) {
    if (n) memcpy(a->bytes + off, bytes, (size_t)n);
    a->bytes[off+n] = 0;
    return pa_text_word(off, n, pub);
}
static inline int64_t pa_text_push(PaTextArena* a, const char* bytes, int64_t n, int64_t pub) {
    size_t off = a->used;
    a->used += (size_t)n+1;
    a->live += (size_t)n+1;
    return pa_text_store(a, off, bytes, n, pub);
}
static inline PyAdamasStr* pa_text_read(const PaTextArena* a, int64_t word, PyAdamasStr* scratch) {
    if (word >= 0) return (PyAdamasStr*)(uintptr_t)word;
    *scratch = (PyAdamasStr){.pub=((uint64_t)word>>48)&INT16_MAX,
                           .len=(uint16_t)((uint64_t)word>>32),
                           .data=(a->owner ? a->owner->data : a->bytes)+(uint32_t)word};
    return scratch;
}
void pa_strvec_push_span(PyAdamasList* l, const char* bytes, int64_t n);
PyAdamasStr* pa_strvec_get(PyAdamasList* l, int64_t i);
void pa_strvec_set(PyAdamasList* l, int64_t i, int64_t value);
void pa_strvec_append(PyAdamasList* l, int64_t value, int64_t kind);
/* String builder runtime side: an untracked kind-0 list used as a byte buffer
   (len = bytes written, cap = slot capacity so byte cap = cap*8, bits_cap = codepoints).
   Only pa_sb_append and finalizing StrMethod op 45 touch it. */
void pa_sb_append(PyAdamasList* sb, PyAdamasStr* s, int64_t unused);
/* Convert builder bytes into a str and consume sb ownership. */
int64_t pa_sb_finish(PyAdamasList* sb);
/* Builder variant tracking pub as (codepoints - bytes); must pair append2 with finish2. */
void pa_sb_append2(PyAdamasList* sb, PyAdamasStr* s, int64_t unused);
int64_t pa_sb_finish2(PyAdamasList* sb);
/* Batch append of src[lo:hi] into dst; heap is source element kind (0/1/2/4). */
PyAdamasList* pa_list_self_suffix(PyAdamasList* l, int64_t lo, int64_t hi);
void pa_list_copy_range(PyAdamasList* dst, PyAdamasList* src, int64_t lo, int64_t hi,
                        int64_t heap);
/* Try reusing uniquely owned (rc == 1) kind-0 list old for src[lo:hi] instead of allocating;
   returns 0 if any safety/capacity/aliasing check fails. */
int64_t pa_list_slice_reuse_do(PyAdamasList* old, PyAdamasList* src, int64_t lo,
                               int64_t hi, int64_t heap);
/* Specialize empty list before first write; owned != 0 transfers ownership without retain. */
void pa_list_prep(PyAdamasList* l, int64_t v, int64_t vk, int64_t owned);
int64_t pa_list_get(PyAdamasList* l, int64_t i);
int64_t pa_tuple_dynamic_get(PyAdamasList* t, int64_t i, PyAdamasStr* tags);
/* heap is the static kind of v (0/1/2). Only heap == 2 probes via pa_unknown_is_heap
   so large integer/float bit patterns are never mistaken for heap addresses. */
void pa_list_set(PyAdamasList* l, int64_t i, int64_t v, int64_t heap);
/* Maintain elem_kind/heap_bits on index writes without retain/release; tracks untracked lists on upgrade. */
void pa_list_store_kind(PyAdamasList* l, int64_t i, int64_t v, int64_t heap);
/* Drop kind-2 bitmap when layout-shifting ops cannot maintain bits per index. */
void pa_list_drop_bits(PyAdamasList* l);
void pa_list_set_len(PyAdamasList* l, int64_t n);
void pa_list_extend(PyAdamasList* dst, PyAdamasList* src);
/* In-place list repetition (`l *= n`); n <= 0 clears. */
void pa_list_inplace_repeat(PyAdamasList* l, int64_t n);
PyAdamasList* pa_list_copy(PyAdamasList* src);
PyAdamasList* pa_list_repeat(PyAdamasList* src, int64_t n);
PyAdamasStr* pa_str_repeat(PyAdamasStr* s, int64_t n);
PyAdamasStr* pa_sha256_digest(PyAdamasStr* data);
PyAdamasStr* pa_sha256_hex(PyAdamasStr* data);
PyAdamasStr* pa_b64encode(PyAdamasStr* data, int64_t urlsafe);
PyAdamasStr* pa_b64decode(PyAdamasStr* data);
PyAdamasList* pa_list_reversed(PyAdamasList* src);
/* kind 4 sorts container elements lexicographically using descriptor desc. */
void pa_list_sort(PyAdamasList* l, int64_t kind, PyAdamasStr* desc);
PyAdamasList* pa_sorted_list(PyAdamasList* src, int64_t kind, PyAdamasStr* desc);
int64_t pa_list_index(PyAdamasList* l, int64_t v, int64_t kind, int64_t start, int64_t stop);
int64_t pa_list_count(PyAdamasList* l, int64_t v, int64_t kind);
/* heap matches pa_list_set static kind semantics. */
void pa_list_insert(PyAdamasList* l, int64_t i, int64_t v, int64_t heap);
void pa_list_reverse(PyAdamasList* l);
int64_t pa_int_bit_length(int64_t v);
int64_t pa_int_bit_count(int64_t v);
PyAdamasList* pa_enumerate_list_start(PyAdamasList* seq, int64_t start);
PyAdamasList* pa_enumerate_list(PyAdamasList* seq);
PyAdamasList* pa_zipn_list(PyAdamasList* rows);
PyAdamasList* pa_zipn_list_strict(PyAdamasList* rows, int64_t strict);
PyAdamasList* pa_zip2_list(PyAdamasList* a, PyAdamasList* b);
PyAdamasList* pa_zip2_list_strict(PyAdamasList* a, PyAdamasList* b, int64_t strict);
PyAdamasDict* pa_dict_from_pairs(PyAdamasList* src, int64_t key_kind, int64_t key_own,
                              int64_t val_own, int64_t hash_slot, int64_t eq_slot);
PyAdamasDict* pa_set_from_list(PyAdamasList* src, int64_t key_kind, int64_t key_own,
                             int64_t hash_slot, int64_t eq_slot);
int64_t pa_list_sum_i64(PyAdamasList* l, int64_t start);
double pa_list_sum_f64(PyAdamasList* l, double start);
int64_t pa_list_min_i64(PyAdamasList* l);
int64_t pa_list_max_i64(PyAdamasList* l);
uint64_t mix64(uint64_t x);
/* FNV-1a + mix64 string hash (shared by dict lookup and optional concat precomputation). */
static inline int64_t pa_str_hash_final(uint64_t h) {
    h = mix64(h);
    return (int64_t)(h ? h : 1);
}
static inline int64_t pa_str_hash_bytes(const char* d, int64_t n) {
    uint64_t h = 1469598103934665603ull;
    for (int64_t i = 0; i < n; ++i) {
        h ^= (unsigned char)d[i];
        h *= 1099511628211ull;
    }
    return pa_str_hash_final(h);
}
/* Toggle for concat chash precomputation (PYADAMAS_STR_HASH_FUSE=1 enables). */
extern int pa_env_str_fused;

/* Runtime string/list fast-path toggles (env =0 disables). */
extern int pa_rt_join_flat;
extern int pa_rt_list_grow32;
extern int pa_rt_list_grow64;
extern int pa_rt_dec_imm4;
int64_t dict_hash_value(int64_t kind, int64_t v);
int dict_key_eq(int64_t kind, int64_t a, int64_t b);
void dict_destroy(void* p);
void dict_gc_release(void* p);
PyAdamasDict* pa_dict_new(int64_t key_kind, int64_t key_own, int64_t val_own,
                        int64_t hash_slot, int64_t eq_slot);
void pa_dict_mark_flags(void* v, int64_t bits);
void pa_dict_set(PyAdamasDict* d, int64_t key, int64_t val);
int64_t pa_dict_get(PyAdamasDict* d, int64_t key);
void pa_dict_set_default_factory(PyAdamasDict* d, int64_t factory);
/* Fused contains+get: returns 1 and writes borrowed value to *out if found, else 0. */
int64_t pa_dict_try_get(PyAdamasDict* d, int64_t key, int64_t* out);
int64_t pa_dict_contains(PyAdamasDict* d, int64_t key);
/* Specialized dict[str, scalar]/set[str] fast entries (PYADAMAS_INLINE_STRDICT=0 disables);
   non-str domains, class keys, and incremental mark fall back to generic pa_dict_*. */
int64_t pa_dict_get_str(PyAdamasDict* d, int64_t key);
void pa_dict_set_str(PyAdamasDict* d, int64_t key, int64_t val);
int64_t pa_dict_contains_str(PyAdamasDict* d, int64_t key);
int64_t pa_dict_try_get_str(PyAdamasDict* d, int64_t key, int64_t* out);
int64_t pa_dict_get_or_str(PyAdamasDict* d, int64_t key, int64_t def);
int64_t pa_dict_get_opt_str(PyAdamasDict* d, int64_t key);
void pa_dict_bump_str(PyAdamasDict* d, int64_t key, int64_t def, int64_t delta);
/* Fused d[k] = d.get(k, def) + delta helper (defined in rt_dict.c). */
void pa_dict_bump(PyAdamasDict* d, int64_t key, int64_t def, int64_t delta);
int64_t pa_dict_key_at(PyAdamasDict* d, int64_t i);
int64_t pa_dict_val_at(PyAdamasDict* d, int64_t i);
int64_t pa_dict_get_or(PyAdamasDict* d, int64_t key, int64_t def);
int64_t pa_dict_get_opt(PyAdamasDict* d, int64_t key);
int64_t pa_dict_get_scalar(PyAdamasDict* d, int64_t key, int64_t fallback, int64_t box);
int own_to_list_kind(int64_t own);
PyAdamasList* pa_dict_keys(PyAdamasDict* d);
PyAdamasList* pa_dict_values(PyAdamasDict* d);
PyAdamasList* pa_dict_items(PyAdamasDict* d);
int64_t pa_dict_eq(PyAdamasDict* a, PyAdamasDict* b, PyAdamasStr* chain);
int64_t chain_set_eq(PyAdamasDict* a, PyAdamasDict* b, const uint8_t* chain, int64_t len,
                     int64_t depth);
int64_t pa_set_eq(PyAdamasDict* a, PyAdamasDict* b);
int64_t pa_set_cmp(PyAdamasDict* a, PyAdamasDict* b, int64_t op);
void pa_dict_update(PyAdamasDict* dst, PyAdamasDict* src);
void pa_dict_update_f64(PyAdamasDict* dst, PyAdamasDict* src);
void pa_dict_update_i2f(PyAdamasDict* dst, PyAdamasDict* src);
void pa_dict_update_none(PyAdamasDict* dst, PyAdamasDict* src);
void pa_dict_update_bool(PyAdamasDict* dst, PyAdamasDict* src);
/* In-place set operations (sets share PyAdamasDict). */
void pa_set_convert_keys(PyAdamasDict* dst, PyAdamasDict* src, int64_t flags);
void pa_set_check_keys(PyAdamasDict* set, int64_t code);
void pa_set_intersect_update(PyAdamasDict* s, PyAdamasDict* t);
void pa_set_difference_update(PyAdamasDict* s, PyAdamasDict* t);
PyAdamasDict* pa_set_union(PyAdamasDict* a, PyAdamasDict* b);
PyAdamasDict* pa_set_intersection(PyAdamasDict* a, PyAdamasDict* b);
PyAdamasDict* pa_set_difference(PyAdamasDict* a, PyAdamasDict* b);
PyAdamasDict* pa_set_symdiff(PyAdamasDict* a, PyAdamasDict* b);
void pa_set_symdiff_update(PyAdamasDict* s, PyAdamasDict* t);
PyAdamasDict* pa_dict_copy(PyAdamasDict* src);
int64_t pa_isinstance(void* obj, int64_t class_id);
/* Runtime type checks for Any -> annotated assignments (throws TypeError on mismatch).
   kind: 1 instance(cid), 2 list[instance(cid)], 3 non-heap list, 4 heap list, 5 any list. */
void pa_dyn_check(void* v, int64_t kind, int64_t cid);
void pa_dyn_check_dict(void* v, int64_t kk, int64_t kc, int64_t vk, int64_t vc);
void pa_dyn_check_nested(void* v, PyAdamasStr* desc);
void pa_dyn_list_arg_check(PyAdamasList* l, int64_t want);
int64_t pa_obj_class_id(void* obj);
int64_t pa_is_named_class(void* obj, PyAdamasStr* qualname);
/* Integer MRO check using FNV-1a 64 qualname hash (metadata slot 8). */
int64_t pa_is_instance_of(void* obj, int64_t cid);

/* Runtime class object (cid = -1 for cross-module classes; name is owned). */
#define PYADAMAS_CLASS_MAGIC 0x434c415300000001LL
typedef struct {
    int64_t magic;
    int64_t cid;
    int64_t ctor;
    int64_t* vtable;
    PyAdamasStr* name;
} PyAdamasClass;

void* pa_class_new(int64_t cid, int64_t ctor, int64_t* vtable, PyAdamasStr* name);
int64_t pa_class_cid(void* cls);
int64_t pa_class_ctor(void* cls);
void* pa_class_method(void* cls, int64_t slot);
/* Dynamic method dispatch table registration (class id -> method name table). */
void pa_dyn_register_meta(const int64_t* tbl);
/* Optional code-address -> positional arity table for dynamic call fallback checks. */
void pa_dyn_register_arity(const int64_t* tbl);
int64_t pa_dyn_lookup_slot(void* obj, const char* name);
void* pa_dyn_lookup(void* obj, const char* name);
int pa_dyn_call_getitem(int64_t obj, int64_t idx, int64_t* out);
int pa_dyn_call_float(int64_t obj, double* out);
int64_t pa_dyn_slot_in_vtable(int64_t* vt, const char* name);
/* Inline-cache lookup using a 2-word .bss cache slot. */
int64_t pa_dyn_slot_cached(int64_t* cache, int64_t* vt, const char* name);
void* pa_dyn_fn_cached(int64_t* cache, int64_t* vt, const char* name);
/* Monomorphic-cached dynamic method resolution; throws TypeError on unsafe signature or arity mismatch. */
/* adapter wraps callable attributes returned on name-table miss to drop self. */
int64_t pa_dyn_resolve_site(int64_t site, void* obj, PyAdamasStr* name, int64_t argc,
                            int64_t adapter);
/* Dynamic method call with keyword args (kwnames separated by 0x1f).
   Only native receivers bind kwargs; user methods raise TypeError. */
int64_t pa_dyn_call_kw(void* obj, PyAdamasStr* name_s, int64_t npos, int64_t nkw,
                       PyAdamasList* vals, PyAdamasStr* kwnames);
/* Dynamic attribute read along MRO chain; raises AttributeError if missing. */
int64_t pa_dyn_get_attr(void* obj, PyAdamasStr* name);
/* Instance dict lookup falling back to __getattr__ slot (_f returns raw double bits). */
int64_t pa_dyn_attr_get(void* obj, PyAdamasStr* name, int64_t slot);
int64_t pa_dyn_attr_get_f(void* obj, PyAdamasStr* name, int64_t slot);
/* Dynamic attribute write; raises AttributeError if missing. */
void pa_dyn_set_attr(void* obj, PyAdamasStr* name, int64_t value);
/* Dunder lookup via metadata slot 7 ([__eq__, __lt__, __hash__, -1]); which = 0/1/2. */
void* pa_instance_dunder_fn(void* obj, int64_t which);
/* Unknown instance str/repr (owned); prefer_repr=1 checks __repr__ only. */
PyAdamasStr* pa_instance_str(void* obj, int64_t prefer_repr);
PyAdamasStr* pa_instance_default_str(void* obj);
/* Unknown instance truthiness: __bool__ -> __len__ -> True. */
int64_t pa_instance_truth(void* obj);
/* Call __del__ before freeing an instance on RC drop to 0 (errors are logged and swallowed). */
void pa_instance_call_del(void* p);
/* Non-zero while executing user __del__ (exc_longjmp aborts before unwinding). */
extern int pa_in_user_del;
/* Set to 1 by codegen when any class defines __del__. */
extern int64_t pa_has_del_classes;
PyAdamasStr* pa_class_name(void* cls);
PyAdamasStr* pa_class_name_any(int64_t v);
void pa_class_register_name(int64_t cid, PyAdamasStr* name);
void pa_class_names_shutdown(void);
PyAdamasStr* pa_class_repr(void* cls);
int64_t pa_isinstance_class(void* obj, void* cls);
void* pa_super_lookup(void* obj, PyAdamasStr* after_qualname, int64_t slot,
                      PyAdamasStr* name);
int64_t pa_is_exc(void* obj, PyAdamasStr* type);
int64_t pa_is_seq(void* obj);
int64_t pa_is_dict(void* obj);
PyAdamasStr* pa_any_type_name(int64_t v);
PyAdamasStr* pa_instance_type_name(int64_t v);
int64_t pa_is_slice(void* obj);
void* pa_slice_new(int64_t start, int64_t stop, int64_t step);
int64_t pa_slice_field(void* obj, int64_t idx);
int64_t pa_slice_bound_opt(int64_t v);
int64_t pa_str_eq_unknown(void* obj, PyAdamasStr* s);
int64_t pa_complex_eq_unknown(void* obj, PyAdamasComplex* c);
int64_t pa_is_str(void* obj);
/* Dynamic instance attributes (no-op/missing if class lacks an attr-dict slot). */
int64_t pa_attr_get(void* obj, PyAdamasStr* name, int64_t dflt);
void pa_attr_set(void* obj, PyAdamasStr* name, int64_t value);
int64_t pa_attr_has(void* obj, PyAdamasStr* name);
PyAdamasDict* pa_attr_dict_view(void* obj);
PyAdamasList* pa_any_iter_list(int64_t v);
/* Unknown indexing read; returns an owned reference or raises TypeError. */
int64_t pa_any_len(int64_t v);
int64_t pa_any_index(int64_t v, int64_t i);
/* Unknown indexing write/delete using the same probe and kind dispatch as pa_any_index. */
int64_t pa_any_setindex(int64_t v, int64_t k, int64_t val);
int64_t pa_any_delindex(int64_t v, int64_t k);
/* Tagged iterator materialization and dict (key, value) items helper (rt_class.c). */
PyAdamasList* pa_any_iter_list_t(int64_t v, int64_t tag);
PyAdamasList* pa_any_dict_items(int64_t v, int64_t tag);
/* Built-in exception class objects and zero-arg dynamic dispatch (gated by PYADAMAS_LANG_GAPS). */
void* pa_exc_class_obj(PyAdamasStr* name);
int64_t pa_exc_class_is_a(PyAdamasStr* name, void* cls);
int64_t pa_exc_subclass(void* a, void* b);
PyAdamasExcValue* pa_exc_class_value_new(void* cls, PyAdamasStr* msg);
PyAdamasExcValue* pa_exc_class_value_new_args(void* cls, PyAdamasList* args);
void pa_method_register(PyAdamasStr* qual, PyAdamasStr* meth, int64_t slot);
int64_t pa_method_call0(void* obj, PyAdamasStr* name);
int64_t pa_is_file(void* v);
int64_t pa_is_class_obj(void* v);
/* Instance fallback dispatch for file-like objects (rt_lang.c). */
PyAdamasStr* pa_fileinst_read(void* v, int64_t n);
PyAdamasStr* pa_fileinst_readline(void* v, int64_t n);
PyAdamasList* pa_fileinst_readlines(void* v, int64_t hint);
int64_t pa_fileinst_write(void* v, PyAdamasStr* s);
void pa_fileinst_writelines(void* v, PyAdamasList* l);
int64_t pa_fileinst_seek(void* v, int64_t off, int64_t whence);
int64_t pa_fileinst_tell(void* v);
int64_t pa_fileinst_truncate(void* v, int64_t size);
void pa_fileinst_close(void* v);
void pa_fileinst_flush(void* v);
int64_t pa_fileinst_closed(void* v);
int64_t pa_fileinst_fileno(void* v);
int64_t pa_fileinst_isatty(void* v);
int64_t pa_fileinst_readable(void* v);
int64_t pa_fileinst_writable(void* v);
int64_t pa_fileinst_seekable(void* v);
PyAdamasStr* pa_fileinst_name(void* v);
PyAdamasStr* pa_fileinst_mode(void* v);
PyAdamasStr* pa_fileinst_encoding(void* v);
PyAdamasStr* pa_fileinst_errors(void* v);
/* Cross-call side channel for dynamic tag arrays (written before call, cleared on entry). */
extern PA_MT_TLS int64_t pa_ptag_in;
extern PA_MT_TLS int64_t pa_ptag_len;
int64_t pa_is_complex(void* obj);
void dict_rebuild(PyAdamasDict* d);
int dict_take(PyAdamasDict* d, int64_t key, int64_t* val_out);
int64_t pa_dict_pop(PyAdamasDict* d, int64_t key, int64_t has_default, int64_t def);
int64_t pa_dict_pop_dynamic(PyAdamasDict* d, int64_t key, int64_t fallback, int64_t box);
PyAdamasList* pa_dict_popitem(PyAdamasDict* d);
int64_t pa_dict_pop_last(PyAdamasDict* d);
void pa_dict_remove(PyAdamasDict* d, int64_t key, int64_t missing_ok);
void pa_dict_clear(PyAdamasDict* d);
int list_value_eq(int64_t kind, int64_t a, int64_t b);
/* Recursive element equality chain generated from static types (see rt_list.c). */
int chain_elem_eq(int kind, int64_t x, int64_t y, const uint8_t* chain, int64_t len,
                  int64_t depth);
int64_t chain_list_eq(PyAdamasList* a, PyAdamasList* b, const uint8_t* chain, int64_t len,
                      int64_t depth);
int64_t chain_dict_eq(PyAdamasDict* a, PyAdamasDict* b, const uint8_t* chain, int64_t len,
                      int64_t depth);
int64_t pa_list_contains(PyAdamasList* l, int64_t v, int64_t kind);
int64_t pa_minmax_by_keys(PyAdamasList* seq, PyAdamasList* keys, int64_t kind,
                          PyAdamasStr* desc, int64_t want_max);
PyAdamasList* pa_list_sorted_by(PyAdamasList* src, PyAdamasList* keys, int64_t kind,
                                PyAdamasStr* desc);
void pa_list_sort_by_inplace(PyAdamasList* dst, PyAdamasList* keys, int64_t kind,
                             PyAdamasStr* desc);
int64_t pa_list_eq(PyAdamasList* a, PyAdamasList* b, PyAdamasStr* chain);
int64_t pa_str_contains(PyAdamasStr* hay, PyAdamasStr* needle);
void slice_bounds(int64_t len, int64_t start, int64_t stop, int64_t step, int64_t* out_start, int64_t* out_stop, int64_t* out_step);
int64_t slice_total(int64_t start, int64_t stop, int64_t step);
PyAdamasList* pa_list_slice(PyAdamasList* src, int64_t start, int64_t stop, int64_t step);
PyAdamasStr* pa_str_slice(PyAdamasStr* src, int64_t start, int64_t stop, int64_t step);
void pa_list_slice_assign(PyAdamasList* dst, int64_t start, int64_t stop, int64_t step, PyAdamasList* src);
void pa_list_slice_del(PyAdamasList* dst, int64_t start, int64_t stop, int64_t step);
PyAdamasList* pa_str_to_list(PyAdamasStr* s);
PyAdamasStr* pa_str_capwords(PyAdamasStr* s);
/* Immortal interned single-byte strings and "True"/"False"/"None". */
PyAdamasStr* pa_char_str(int64_t c);
/* Exported single-byte ASCII table populated by pa_static_strs_init. */
extern PyAdamasStr* pa_char_tab[256];
PyAdamasStr* pa_cp_str(uint32_t cp);
PyAdamasStr* pa_str_true(void);
PyAdamasStr* pa_str_false(void);
PyAdamasStr* pa_str_none(void);
/* Find pat[0..m) in base[from..n); returns offset or -1. */
PyAdamasStr* pa_bytes_hex(PyAdamasStr* s);
PyAdamasList* pa_str_partition(PyAdamasStr* s, PyAdamasStr* sep, int64_t from_right);
int64_t pa_find_bytes(const char* base, int64_t n, const char* pat, int64_t m,
                        int64_t from);
PyAdamasList* pa_bytes_to_list(PyAdamasStr* s);
PyAdamasStr* pa_bytes_from_list(PyAdamasList* items);
PyAdamasStr* pa_bytes_zeros(int64_t n);
PyAdamasList* pa_str_wrap_list(PyAdamasStr* s);
void* pa_obj_new(int64_t size, void (*dtor)(void*), void (*release)(void*));
/* Value-type struct with hidden RC header and C struct payload. */
void* pa_struct_new(int64_t size);
void* pa_struct_copy(void* src, int64_t size);
void gc_mark(uintptr_t v);
void gc_scan_object(PyAdamasRc* h);
void pa_gc_add_roots(void** roots, int64_t n_roots);
void pa_gc_init(void** roots, int64_t n_roots, void* stack_top);
void pa_rc_stats_init(void);
void pa_disable_unknown_index(void);
void pa_gc_unref_child(void* p);
/* Release generator frame slot: own 1 = heap, 2 = unknown. */
void pa_gen_slot_release(int64_t* slot, int64_t own);
void pa_gc_collect(void);
void pa_gc_shutdown(void);
/* Drain deferred cross-M release queues for all Ms. */
void pa_heap_drain_all(void);
/* Per-M mode query and GC gating under M>1 concurrent mode. */
int pa_heap_per_m_mode(void);
int pa_vt_gc_may_collect(void);
int pa_mt_concurrent_mode(void);
/* Cooperative GC preemption hooks for workers. */
void pa_vt_gc_safepoint(void);
void pa_vt_gc_leave(void);
void pa_vt_gc_scan_parked_regs(void);
/* Set while main M collects a worker heap so GC gating permits non-zero pa_cur_m. */
int pa_gc_remote_collect_active(void);
/* Toggle for cooperative GC preemption (PYADAMAS_VT_GC_PREEMPT=1, default off). */
int pa_vt_gc_preempt_enabled(void);
/* Scan conservative root byte range (e.g. parked worker jmp_buf). */
void pa_gc_scan_regs_range(const void* base, int64_t bytes);
void pa_import_module(int64_t* ready, void (*init)(void));

double pa_math_floor_div(double x, double y);
double pa_math_float_mod(double x, double y);
double pa_math_float_pow(double x, double y);
double pa_math_sqrt(double x);
int64_t pa_math_floor(double x);
int64_t pa_math_ceil(double x);
double pa_math_fabs(double x);
double pa_math_sin(double x);
double pa_math_cos(double x);
double pa_math_tan(double x);
double pa_math_log_base(double x, double base);
double pa_math_log2(double x);
double pa_math_log10(double x);
double pa_math_exp(double x);
double pa_math_pow(double x, double y);
double pa_math_fmod(double x, double y);
double pa_math_atan2(double y, double x);
double pa_math_hypot(double x, double y);
double pa_math_degrees(double x);
double pa_math_radians(double x);
int64_t pa_math_trunc(double x);
int64_t pa_float_is_integer(double x);
int64_t pa_int_as_integer_ratio(int64_t v);
int64_t pa_float_as_integer_ratio(double x);
PyAdamasStr* pa_float_hex(double x);
PyAdamasStr* pa_int_to_bytes(int64_t v, int64_t n, int64_t little);
int64_t pa_int_from_bytes(PyAdamasStr* s, int64_t little);
double pa_float_fromhex(PyAdamasStr* s);
PyAdamasStr* pa_bytes_fromhex(PyAdamasStr* s);
double pa_math_copysign(double x, double y);
int64_t pa_math_isnan(double x);
int64_t pa_math_isinf(double x);
int64_t pa_math_isfinite(double x);
int64_t pa_math_factorial(int64_t n);
int64_t pa_math_gcd(int64_t a, int64_t b);
int64_t pa_math_lcm(int64_t a, int64_t b);
double pa_math_fsum(PyAdamasList* l);
int64_t pa_hash_value(int64_t kind, int64_t v);
int64_t pa_hash_f64(double v);
double pa_math_acos(double x);
double pa_math_asin(double x);
double pa_math_atan(double x);
double pa_math_acosh(double x);
double pa_math_asinh(double x);
double pa_math_atanh(double x);
double pa_math_cbrt(double x);
double pa_math_cosh(double x);
double pa_math_sinh(double x);
double pa_math_tanh(double x);
double pa_math_exp2(double x);
double pa_math_expm1(double x);
double pa_math_log1p(double x);
double pa_math_erf(double x);
double pa_math_erfc(double x);
double pa_math_gamma(double x);
double pa_math_lgamma(double x);
double pa_math_ulp(double x);
double pa_math_nextafter(double x, double y);
double pa_math_remainder(double x, double y);
double pa_math_ldexp(double x, int64_t i);
double pa_math_fma(double x, double y, double z);
int64_t pa_math_isclose(double a, double b, double rel_tol, double abs_tol);
PyAdamasList* pa_math_frexp(double x);
PyAdamasList* pa_math_modf(double x);
int64_t pa_math_isqrt(int64_t n);
int64_t pa_math_comb(int64_t n, int64_t k);
int64_t pa_math_perm(int64_t n, int64_t k);
int64_t pa_math_prod(PyAdamasList* l);
int64_t pa_math_sumprod(PyAdamasList* a, PyAdamasList* b);
double pa_math_dist(PyAdamasList* a, PyAdamasList* b);
void pa_sys_set_args(int64_t argc, char** argv);
PyAdamasList* pa_sys_argv(void);
/* sys.intern(s): returns retained interned string (+1). */
PyAdamasStr* pa_sys_intern(PyAdamasStr* s);
PyAdamasStr* pa_sys_executable(void);
void pa_sys_exit(int64_t code);
void pa_sys_exit_str(PyAdamasStr* msg);
double pa_sys_float_info_f(int64_t which);
/* Stores a queryable limit only (default 1000; no runtime recursion limit enforced). */
int64_t pa_sys_getrecursionlimit(void);
int64_t pa_sys_setrecursionlimit(int64_t n);
void pa_print_i64(int64_t v);
void pa_print_u64(uint64_t v);
void pa_print_any(int64_t v);
/* Print dispatch for unknown float box / list / dict (rt_core.c). */
void pa_print_cpy_value(int64_t v);
int rc_index_has(PyAdamasRc* h);
void pa_print_f64(double v);
void pa_print_bool(int64_t v);
void pa_print_str(PyAdamasStr* s);
void pa_print_bytes(PyAdamasStr* s);
int64_t pa_bytes_at(PyAdamasStr* s, int64_t i);
void pa_print_none(void);
void pa_print_sep(void);
void pa_print_flush(void);
void pa_print_end(void);
/* Recursive print mutex for M>1 concurrent mode. */
void pa_print_lock(void);
void pa_print_unlock(void);
void pa_panic(PyAdamasStr* msg);
void pa_panic_div0(void);
void pa_panic_overflow(void);
int64_t pa_pow_i64(int64_t base, int64_t exp);
void pa_int_from_f64_check(double v);

/* random (MT19937). */
typedef struct PyAdamasRandom PyAdamasRandom;
/* deque ring buffer; pop/popleft transfer ownership. */
typedef struct PyAdamasDeque PyAdamasDeque;
PyAdamasDeque* pa_deque_new(int64_t maxlen);
PyAdamasDeque* pa_deque_from_list(PyAdamasList* items, int64_t maxlen);
void pa_deque_append(PyAdamasDeque* d, int64_t v);
void pa_deque_appendleft(PyAdamasDeque* d, int64_t v);
int64_t pa_deque_pop(PyAdamasDeque* d);
int64_t pa_deque_popleft(PyAdamasDeque* d);
int64_t pa_deque_len(PyAdamasDeque* d);
int64_t pa_deque_maxlen(PyAdamasDeque* d);
int64_t pa_deque_get(PyAdamasDeque* d, int64_t i);
void pa_deque_set(PyAdamasDeque* d, int64_t i, int64_t v);
void pa_deque_rotate(PyAdamasDeque* d, int64_t n);
void pa_deque_clear(PyAdamasDeque* d);
void pa_deque_extend(PyAdamasDeque* d, PyAdamasList* items);
void pa_deque_extendleft(PyAdamasDeque* d, PyAdamasList* items);
PyAdamasList* pa_deque_to_list(PyAdamasDeque* d);
void pa_deque_remove(PyAdamasDeque* d, int64_t v, int64_t kind);
int64_t pa_deque_count(PyAdamasDeque* d, int64_t v, int64_t kind);
int64_t pa_deque_index(PyAdamasDeque* d, int64_t v, int64_t kind);
void pa_deque_insert(PyAdamasDeque* d, int64_t i, int64_t v);
void pa_deque_reverse(PyAdamasDeque* d);
PyAdamasDeque* pa_deque_copy(PyAdamasDeque* d);

/* Opaque datetime/timedelta/path handles. */
typedef struct PyAdamasDateTime PyAdamasDateTime;
typedef struct PyAdamasTimeDelta PyAdamasTimeDelta;
typedef struct PyAdamasPath PyAdamasPath;
PyAdamasDateTime* pa_date_new(int64_t y, int64_t mo, int64_t d);
PyAdamasDateTime* pa_datetime_new(int64_t y, int64_t mo, int64_t d, int64_t h, int64_t mi,
                                int64_t s);
PyAdamasDateTime* pa_datetime_now(int64_t is_date);
int64_t pa_datetime_field(PyAdamasDateTime* dt, int64_t idx);
PyAdamasStr* pa_datetime_isoformat(PyAdamasDateTime* dt);
PyAdamasStr* pa_datetime_str(PyAdamasDateTime* dt);
PyAdamasStr* pa_any_path_str(int64_t v);
PyAdamasStr* pa_datetime_strftime(PyAdamasDateTime* dt, PyAdamasStr* fmt);
PyAdamasTimeDelta* pa_timedelta_new(int64_t days, int64_t seconds, int64_t microseconds);
int64_t pa_timedelta_field(PyAdamasTimeDelta* td, int64_t idx);
double pa_timedelta_total_seconds(PyAdamasTimeDelta* td);
int64_t pa_timedelta_cmp(PyAdamasTimeDelta* a, PyAdamasTimeDelta* b);
PyAdamasTimeDelta* pa_timedelta_add(PyAdamasTimeDelta* a, PyAdamasTimeDelta* b);
PyAdamasTimeDelta* pa_timedelta_sub(PyAdamasTimeDelta* a, PyAdamasTimeDelta* b);
PyAdamasTimeDelta* pa_timedelta_mul(PyAdamasTimeDelta* td, int64_t k);
PyAdamasTimeDelta* pa_timedelta_neg(PyAdamasTimeDelta* td);
PyAdamasTimeDelta* pa_timedelta_floordiv_int(PyAdamasTimeDelta* td, int64_t k);
PyAdamasTimeDelta* pa_timedelta_truediv_int(PyAdamasTimeDelta* td, int64_t k);
int64_t pa_timedelta_floordiv_td(PyAdamasTimeDelta* a, PyAdamasTimeDelta* b);
double pa_timedelta_truediv_td(PyAdamasTimeDelta* a, PyAdamasTimeDelta* b);
PyAdamasStr* pa_timedelta_str(PyAdamasTimeDelta* td);
PyAdamasDateTime* pa_datetime_replace(PyAdamasDateTime* dt, PyAdamasList* fields);
PyAdamasDateTime* pa_datetime_add_delta(PyAdamasDateTime* dt, PyAdamasTimeDelta* td,
                                        int64_t sub);
PyAdamasTimeDelta* pa_datetime_diff(PyAdamasDateTime* a, PyAdamasDateTime* b);
int64_t pa_datetime_cmp(PyAdamasDateTime* a, PyAdamasDateTime* b);
PyAdamasPath* pa_path_new(PyAdamasStr* s);
PyAdamasStr* pa_path_str(PyAdamasPath* p);
PyAdamasPath* pa_path_join(PyAdamasPath* p, PyAdamasStr* s);
PyAdamasStr* pa_path_name(PyAdamasPath* p);
PyAdamasStr* pa_path_suffix(PyAdamasPath* p);
PyAdamasPath* pa_path_with_suffix(PyAdamasPath* p, PyAdamasStr* suffix);
PyAdamasPath* pa_path_with_name(PyAdamasPath* p, PyAdamasStr* name);
PyAdamasList* pa_path_parts(PyAdamasPath* p);
PyAdamasList* pa_path_parents(PyAdamasPath* p);
PyAdamasStr* pa_path_stem(PyAdamasPath* p);
PyAdamasPath* pa_path_parent(PyAdamasPath* p);
PyAdamasStr* pa_path_read_bytes(PyAdamasPath* p);
int64_t pa_path_write_bytes(PyAdamasPath* p, PyAdamasStr* data);
int64_t pa_path_is_absolute(PyAdamasPath* p);
PyAdamasPath* pa_path_relative_to(PyAdamasPath* p, PyAdamasStr* base);
PyAdamasPath* pa_path_resolve(PyAdamasPath* p);
/* PurePath lexicographical _parts comparison (-1/0/1). */
int pa_path_cmp(PyAdamasPath* a, PyAdamasPath* b);
PyAdamasPath* pa_path_absolute(PyAdamasPath* p);
int64_t pa_path_touch(PyAdamasPath* p);
int64_t pa_path_exists(PyAdamasPath* p);
int64_t pa_path_is_file(PyAdamasPath* p);
int64_t pa_path_is_dir(PyAdamasPath* p);
PyAdamasStr* pa_path_read_text(PyAdamasPath* p, PyAdamasStr* encoding, PyAdamasStr* errors);
int64_t pa_path_write_text(PyAdamasPath* p, PyAdamasStr* text);
PyAdamasList* pa_path_iterdir(PyAdamasPath* p);
PyAdamasList* pa_path_glob(PyAdamasPath* p, PyAdamasStr* pattern);
PyAdamasList* pa_path_rglob(PyAdamasPath* p, PyAdamasStr* pattern);
int64_t pa_path_mkdir(PyAdamasPath* p, int64_t mode, int64_t parents, int64_t exist_ok);

PyAdamasRandom* pa_random_new(int64_t seed);void pa_random_seed(PyAdamasRandom* r, int64_t seed);
double pa_random_next(PyAdamasRandom* r);
int64_t pa_random_randint(PyAdamasRandom* r, int64_t a, int64_t b);
int64_t pa_random_choice(PyAdamasRandom* r, PyAdamasList* seq);
double pa_random_uniform(PyAdamasRandom* r, double a, double b);
void pa_random_shuffle(PyAdamasRandom* r, PyAdamasList* seq);
void pa_random_gseed(int64_t seed);
double pa_random_gnext(void);
int64_t pa_random_grandint(int64_t a, int64_t b);
int64_t pa_random_gchoice(PyAdamasList* seq);
double pa_random_guniform(double a, double b);
void pa_random_gshuffle(PyAdamasList* seq);
/* r == NULL selects the global RNG. */
int64_t pa_random_randrange(PyAdamasRandom* r, int64_t a, int64_t b, int64_t step);
int64_t pa_random_getrandbits(PyAdamasRandom* r, int64_t k);
/* Little-endian bytes matching getrandbits(8n); returns owned bytes. */
PyAdamasStr* pa_random_randbytes(int64_t n);
double pa_random_gauss(PyAdamasRandom* r, double mu, double sigma);
/* Distribution helpers matching CPython Lib/random.py. */
double pa_random_gnormalvariate(double mu, double sigma);
double pa_random_ggammavariate(double alpha, double beta);
double pa_random_gbetavariate(double alpha, double beta);
double pa_random_glognormvariate(double mu, double sigma);
double pa_random_gparetovariate(double alpha);
double pa_random_gweibullvariate(double alpha, double beta);
double pa_random_expovariate(PyAdamasRandom* r, double lambd);
double pa_random_triangular(PyAdamasRandom* r, double low, double high, double mode);
PyAdamasList* pa_random_sample(PyAdamasRandom* r, PyAdamasList* seq, int64_t k);
PyAdamasList* pa_random_choices(PyAdamasRandom* r, PyAdamasList* seq, int64_t k);

void pa_os_mkdir(PyAdamasStr* path);
void pa_os_rmdir(PyAdamasStr* path);
void pa_os_remove(PyAdamasStr* path);
void pa_os_close(int64_t fd);
int64_t pa_os_path_islink(PyAdamasStr* path);
void pa_os_rename(PyAdamasStr* from, PyAdamasStr* to);
PyAdamasStr* pa_os_getcwd(void);
int64_t pa_os_cpu_count(void);
PyAdamasStr* pa_os_path_join(PyAdamasList* parts);
int64_t pa_os_path_exists(PyAdamasStr* path);
int64_t pa_os_path_isdir(PyAdamasStr* path);
int64_t pa_os_path_isfile(PyAdamasStr* path);
PyAdamasList* pa_os_listdir(PyAdamasStr* path);
PyAdamasStr* pa_os_getenv(PyAdamasStr* name, PyAdamasStr* def);
PyAdamasStr* pa_os_path_basename(PyAdamasStr* path);
PyAdamasStr* pa_os_path_dirname(PyAdamasStr* path);
PyAdamasList* pa_os_path_splitext(PyAdamasStr* path);
PyAdamasStr* pa_os_path_normpath(PyAdamasStr* path);
PyAdamasStr* pa_os_path_abspath(PyAdamasStr* path);
PyAdamasStr* pa_os_path_relpath(PyAdamasStr* path, PyAdamasStr* start);
PyAdamasStr* pa_os_path_expanduser(PyAdamasStr* path);
int64_t pa_os_getpid(void);
int64_t pa_os_getuid(void);
int64_t pa_os_geteuid(void);
int64_t pa_os_getppid(void);
/* Returns n random bytes (owned). */
PyAdamasStr* pa_os_urandom(int64_t n);
/* Returns strerror(3) text (owned). */
PyAdamasStr* pa_os_strerror(int64_t code);
PyAdamasList* pa_os_disk_usage(PyAdamasStr* path);
void pa_os_chdir(PyAdamasStr* path);
void pa_os_chmod(PyAdamasStr* path, int64_t mode);
int64_t pa_os_access(PyAdamasStr* path, int64_t mode);
void pa_os_makedirs(PyAdamasStr* path, int64_t exist_ok);
PyAdamasStr* pa_os_path_realpath(PyAdamasStr* s);
int64_t pa_os_path_getsize(PyAdamasStr* s);
double pa_os_path_getmtime(PyAdamasStr* s);
PyAdamasList* pa_os_path_split(PyAdamasStr* s);
int64_t pa_os_path_samefile(PyAdamasStr* a, PyAdamasStr* b);
int64_t pa_os_path_isabs(PyAdamasStr* s);
PyAdamasStr* pa_os_path_commonprefix(PyAdamasList* paths);
int64_t pa_os_umask(int64_t mask);
PyAdamasDict* pa_os_environ(void);
void pa_os_environ_set(PyAdamasStr* k, PyAdamasStr* v);
void pa_os_environ_unset(PyAdamasStr* k);
PyAdamasStr* pa_os_environ_get_req(PyAdamasStr* k);
PyAdamasStr* pa_os_environ_pop(PyAdamasStr* k, int64_t has_def, PyAdamasStr* def);
void pa_os_environ_update_dict(PyAdamasDict* d);
PyAdamasList* pa_os_walk(PyAdamasStr* top);
PyAdamasList* pa_os_stat(PyAdamasStr* path);
PyAdamasList* pa_os_lstat(PyAdamasStr* path);

int64_t pa_dylib_load(PyAdamasStr* path);
int64_t pa_dylib_close(int64_t handle);
int64_t pa_c_sym_default(const char* name);
int64_t pa_c_sym_handle(int64_t handle, const char* name);

double pa_time_time(void);
int64_t pa_time_time_ns(void);
int64_t pa_time_monotonic_ns(void);
int64_t pa_time_perf_counter_ns(void);
double pa_time_process_time(void);
double pa_time_monotonic(void);
double pa_time_perf_counter(void);
void pa_time_sleep(double seconds);

PyAdamasList* pa_itertools_chain(PyAdamasList* a, PyAdamasList* b, int64_t elem_kind);
PyAdamasList* pa_iter_chain_from_iterable(PyAdamasList* outer);
PyAdamasList* pa_itertools_repeat(int64_t v, int64_t n, int64_t elem_kind);
/* seqs is a temporary kind-0 list holding borrowed source list pointers. */
PyAdamasList* pa_itertools_product(PyAdamasList* seqs, int64_t elem_kind, int64_t repeat);
PyAdamasList* pa_itertools_permutations(PyAdamasList* pool, int64_t r, int64_t elem_kind);
PyAdamasList* pa_itertools_combinations(PyAdamasList* pool, int64_t r, int64_t elem_kind);
PyAdamasList* pa_itertools_combinations_wr(PyAdamasList* pool, int64_t r,
                                           int64_t elem_kind);
PyAdamasList* pa_itertools_zip_longest(PyAdamasList* seqs, int64_t elem_kind);
PyAdamasList* pa_itertools_zip_longest_fill(PyAdamasList* seqs, int64_t elem_kind,
                                            int64_t fill);
PyAdamasList* pa_itertools_accumulate(PyAdamasList* xs, int64_t is_float);
int64_t pa_functools_reduce(void* fn, PyAdamasList* xs, int64_t init, int64_t has_init);
double pa_functools_reduce_f(void* fn, PyAdamasList* xs, double init, int64_t has_init);
PyAdamasDict* pa_collections_counter(PyAdamasList* src, int64_t key_kind, int64_t key_own);
PyAdamasList* pa_collections_most_common(PyAdamasDict* d, int64_t n);

/* flags: bit0 sort_keys, bit1 ensure_ascii, bit2 allow_nan; indent INT64_MIN = None; seps borrowed. */
PyAdamasStr* pa_json_dumps_any(int64_t v, int64_t indent);
PyAdamasStr* pa_json_dumps_any_flags(int64_t v, int64_t indent, int64_t flags);
int64_t pa_json_dump_any(int64_t v, PyAdamasFile* f, int64_t indent, int64_t flags);
PyAdamasStr* pa_json_dumps(int64_t value, PyAdamasStr* desc, int64_t indent,
                           int64_t flags, PyAdamasList* seps);
int64_t pa_json_loads(PyAdamasStr* text, PyAdamasStr* desc);
/* File-stream json helpers; load reads all text and parses dynamically. */
int64_t pa_json_dump(int64_t value, PyAdamasStr* desc, PyAdamasFile* f, int64_t indent,
                     int64_t flags);
int64_t pa_json_load(PyAdamasFile* f);

/* Dynamic JSON helpers (see rt_json.c JSONOP_* for opcode encoding). */
int64_t pa_json_parse(PyAdamasStr* text);
int64_t pa_json_op(int64_t op, int64_t a, int64_t b, int64_t c);

typedef struct PyAdamasRegex PyAdamasRegex;
typedef struct PyAdamasMatch PyAdamasMatch;
int64_t pa_re_compile(PyAdamasStr* pat, int64_t flags);
int64_t pa_re_search_str(PyAdamasStr* pat, PyAdamasStr* text, int64_t flags, int64_t mode);
int64_t pa_re_search(PyAdamasRegex* re, PyAdamasStr* text, int64_t mode);
int64_t pa_re_group(PyAdamasMatch* m, int64_t n);
int64_t pa_re_group_str(PyAdamasMatch* m, PyAdamasStr* name);
int64_t pa_re_groups(PyAdamasMatch* m);
int64_t pa_re_groupdict(PyAdamasMatch* m);
int64_t pa_re_lastindex(PyAdamasMatch* m);
int64_t pa_re_lastgroup(PyAdamasMatch* m);
int64_t pa_re_start(PyAdamasMatch* m, int64_t n);
int64_t pa_re_end(PyAdamasMatch* m, int64_t n);
int64_t pa_re_span(PyAdamasMatch* m, int64_t n);
int64_t pa_re_findall_str(PyAdamasStr* pat, PyAdamasStr* text, int64_t flags);
int64_t pa_re_findall_groups_str(PyAdamasStr* pat, PyAdamasStr* text, int64_t flags);
int64_t pa_re_findall(PyAdamasRegex* re, PyAdamasStr* text);
int64_t pa_re_sub_str(PyAdamasStr* pat, PyAdamasStr* repl, PyAdamasStr* text, int64_t count,
                        int64_t flags);
int64_t pa_re_sub(PyAdamasRegex* re, PyAdamasStr* repl, PyAdamasStr* text, int64_t count);
/* Returns (result_str, match_count) 2-tuple. */
int64_t pa_re_subn_str(PyAdamasStr* pat, PyAdamasStr* repl, PyAdamasStr* text, int64_t count,
                        int64_t flags);
int64_t pa_re_subn(PyAdamasRegex* re, PyAdamasStr* repl, PyAdamasStr* text, int64_t count);
int64_t pa_re_split_str(PyAdamasStr* pat, PyAdamasStr* text, int64_t maxsplit, int64_t flags);
int64_t pa_re_split(PyAdamasRegex* re, PyAdamasStr* text, int64_t maxsplit);
int64_t pa_re_escape(PyAdamasStr* s);
/* No-op: regexes are not cached. */
void pa_re_purge(void);
int64_t pa_re_pattern_groups(PyAdamasRegex* re);
int64_t pa_re_pattern_flags(PyAdamasRegex* re);
int64_t pa_re_pattern_str(PyAdamasRegex* re);
int64_t pa_re_finditer(PyAdamasRegex* re, PyAdamasStr* text);
int64_t pa_re_finditer_str(PyAdamasStr* pat, PyAdamasStr* text, int64_t flags);
int64_t pa_re_expand(PyAdamasMatch* m, PyAdamasStr* tmpl);
int64_t pa_re_sub_fn(PyAdamasRegex* re, int64_t closure, PyAdamasStr* text, int64_t count);

typedef struct PyAdamasProc PyAdamasProc;
PyAdamasProc* pa_subprocess_run(PyAdamasList* argv, int64_t flags, double timeout,
                              PyAdamasStr* cwd, int64_t modes, PyAdamasStr* input,
                              PyAdamasDict* env);
int64_t pa_subprocess_returncode(PyAdamasProc* p);
PyAdamasStr* pa_subprocess_stdout(PyAdamasProc* p);
PyAdamasStr* pa_subprocess_stderr(PyAdamasProc* p);

typedef struct PyAdamasPopen PyAdamasPopen;
/* modes packs three stream modes into bits 0/21/42; env == NULL inherits parent environment. */
PyAdamasPopen* pa_popen_new(PyAdamasList* argv, int64_t shell, PyAdamasStr* cwd, int64_t modes,
                          PyAdamasDict* env);
int64_t pa_popen_pid(PyAdamasPopen* p);
int64_t pa_popen_returncode(PyAdamasPopen* p);
PyAdamasFile* pa_popen_stdout(PyAdamasPopen* p);
PyAdamasFile* pa_popen_stderr(PyAdamasPopen* p);
PyAdamasFile* pa_popen_stdin(PyAdamasPopen* p);
int64_t pa_popen_wait(PyAdamasPopen* p, double timeout);
/* Returns pa_dyn_none() while running, or raw exit code once exited. */
int64_t pa_popen_poll(PyAdamasPopen* p);
void pa_popen_kill(PyAdamasPopen* p);
void pa_popen_terminate(PyAdamasPopen* p);
void pa_popen_send_signal(PyAdamasPopen* p, int64_t sig);
PyAdamasList* pa_popen_communicate(PyAdamasPopen* p, PyAdamasStr* input);

/* Ownership kind: 0 non-heap, 1 heap, 2 unknown (checked via RC index). */
static inline void pa_own_inc(int64_t own, int64_t v) {
    if (!v) return;
    if (own == 1) pa_rc_inc((void*)v);
    else if (own == 2) pa_rc_inc_unknown(v);
}

static inline void pa_own_dec(int64_t own, int64_t v) {
    if (!v) return;
    if (own == 1) pa_rc_dec((void*)v);
    else if (own == 2) pa_rc_dec_unknown(v);
}

/* During GC sweep, kind 2 must still probe the RC index before unreffing. */
static inline void pa_own_gc_unref(int64_t own, int64_t v) {
    if (!v) return;
    if (own == 1) pa_gc_unref_child((void*)v);
    else if (own == 2) pa_rc_dec_unknown(v);
}

/* Virtual threads and channels (RC OBJ). spawn takes closure ownership;
   chan send takes heap value ownership and recv transfers ownership to caller. */
void* pa_vt_spawn(int64_t fn);
void pa_vt_join(int64_t h);
void pa_vt_sleep(int64_t ms);
/* Non-zero while running inside the vthread scheduler. */
int64_t pa_vt_active(void);
/* Cached M>1 concurrent mode flag (0 -> 1 latch set in vt_ensure) for rt_net.c fast paths. */
extern int pa_mt_concurrent_flag;
/* Wait on fd in vthread scheduler (events: 1 readable, 2 writable). */
int64_t pa_vt_wait_fd(int64_t fd, int64_t events, int64_t timeout_ms);
/* Like pa_vt_wait_fd, but skips poll(0) precheck after EAGAIN. */
int64_t pa_vt_wait_fd_nowait(int64_t fd, int64_t events);
/* M>1 adaptive blocking recv folding (SO_RCVTIMEO); always 0 on M=1. */
int pa_vt_block_recv_ok(void);
void pa_vt_block_recv_timeout(void);
/* M>1 spin prefill: MSG_DONTWAIT recv into wait-first reader buffer.
   Returns 1 ready, -1 EAGAIN, 0 not prefillable (fall back to poll). */
int pa_net_spin_prefill(int64_t fd, int64_t token);
int pa_net_spin_prefillable(int64_t fd, int64_t token);
/* Current vthread identity token (PaVt* as int64_t; 0 outside vthread). */
int64_t pa_vt_current_token(void);
/* Flush hooks for buffered sends before vthread block/exit. */
void pa_net_sbuf_on_vt_block(void);
void pa_net_sbuf_on_vt_exit(void);
void pa_net_sbuf_on_vt_exit_noraise(void);
/* Per-vthread send buffer slot (owned exclusively by home-pinned vthread). */
void** pa_vt_net_sbuf_slot(void);
/* Best-effort flush and free for abandoned/destroyed vthread send buffers. */
void pa_net_sbuf_vt_dispose(void** slot);
void pa_vt_shutdown(void);
void pa_vt_gc_scan(void);
void* pa_chan_new(int64_t kind, int64_t cap);
void pa_chan_send(void* c, int64_t v);
int64_t pa_chan_recv(void* c);
void pa_chan_send_f(void* c, double v);
double pa_chan_recv_f(void* c);
/* Cross-stack GC scan exports for parked vthreads (rt_core.c). */
struct PyAdamasFrame;
void pa_gc_scan_frames_from(PyAdamasFrame* top);
void pa_gc_mark_word(uintptr_t v);
/* Exception context watermark save/load for vthread switches (rt_exc.c). */
void pa_exc_ctx_save(void** top, int64_t* depth);
void pa_exc_ctx_load(void* top, int64_t depth);

/* Public codegen entry points used by the generic call dispatcher. */
PyAdamasStr* pa_str_concat_i64(PyAdamasStr* prefix, int64_t v);
PyAdamasStr* pa_strvec_snapshot(PyAdamasList* l, int64_t i);
int64_t pa_abs_i64(int64_t v);
int64_t pa_any_contains(int64_t hay, int64_t needle);
int64_t pa_dyn_get_attr_need(void* obj, PyAdamasStr* name_s);
int64_t pa_dyn_get_attr_or(void* obj, PyAdamasStr* name_s, int64_t dflt);
int64_t pa_dyn_has_attr(void* obj, PyAdamasStr* name_s);
int64_t pa_interp_conv(int64_t i);
int64_t pa_interp_expr(int64_t i);
int64_t pa_interp_fmt(int64_t i);
int64_t pa_interp_new(int64_t value, int64_t expr, int64_t conv, int64_t fmt);
int64_t pa_interp_value(int64_t i);
int64_t pa_strmap_contains(PyAdamasDict* d, int64_t k);
int64_t pa_strmap_get(PyAdamasDict* d, int64_t k);
int64_t pa_strmap_get_or(PyAdamasDict* d, int64_t k, int64_t fallback);
int64_t pa_strvec_split(PyAdamasStr* s, int64_t op, int64_t a0, int64_t a1, int64_t a2);
int64_t pa_strvec_split_read(PyAdamasStr* s, int64_t op, int64_t a0, int64_t a1, int64_t a2);
int64_t pa_template_interps(int64_t t);
int64_t pa_template_new(int64_t strings, int64_t interps);
int64_t pa_template_strings(int64_t t);
int64_t pa_template_values(int64_t t);
void pa_future_add_callback(void* fp, int64_t cb);
void pa_future_set_exception(void* fp, PyAdamasStr* msg);
void pa_future_set_exception_value(void* fp, PyAdamasExcValue* exc);
void pa_list_fill(PyAdamasList* l, int64_t v, int64_t n, int64_t heap);
void pa_strmap_bump(PyAdamasDict* d, int64_t k, int64_t fallback, int64_t delta);
void pa_strmap_set(PyAdamasDict* d, int64_t k, int64_t v);
