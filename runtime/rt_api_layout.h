/* Payload layouts, type tags and offsets shared with generated code. */
#pragma once
#include "rt_api_platform.h"

#define PA_RUNTIME_ABI_VERSION 1
#define PA_FRAME_UNKNOWN ((uintptr_t)1)
#define PA_FRAME_SCAN_ONLY ((uintptr_t)2)
#define PA_FRAME_FLAGS (PA_FRAME_UNKNOWN | PA_FRAME_SCAN_ONLY)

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

/* Shadow-tag dynamic entry points: 0 UNK / 1 INT / 2 FRAW / 3 FBOX / 4 STR /
   5 HEAP (heap <=> >= 3). Tags guide RC/dispatch fast paths and fall back to
   the probe when UNK. PaAnyPair returns {payload, tag} in {%rax, %rdx}. */
typedef struct PaDynamic { int64_t v; int64_t tag; } PaDynamic;
typedef PaDynamic PaAnyPair;
_Static_assert(sizeof(PaDynamic) == 16, "dynamic ABI requires two words");
