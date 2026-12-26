// rt_re.c - byte-oriented backtracking regex VM, Pattern, and Match objects.
#include "rt_internal.h"

#define RE_I 2
#define RE_M 8
#define RE_S 16
#define RE_X 64
#define RE_STEP_LIMIT 200000000LL

// CPython 3.7+ empty-match retry state for findall/finditer. Kept file-static
// rather than inside ReCtx so ReCtx stays compact on the hot recursion path;
// checked only at RE_MATCH_TOP, leaving assertion/atomic subprograms unaffected.
static int re_no_empty;
static int64_t re_no_empty_pos;

enum {
    RE_CHAR = 1,
    RE_ANY,
    RE_CLASS,
    RE_SPLIT,
    RE_JMP,
    RE_SAVE,
    RE_MATCH,
    RE_MATCH_TOP,  // top-level accept (subject to fullmatch & empty-match retry)
    RE_BOL,
    RE_EOL,
    RE_WORDB,
    RE_BOS,
    RE_EOS,
    RE_BACKREF,    // x = group index
    RE_ASSERT,     // x = kind, y = subprogram, ch = after, aux = max width
    RE_ATOMIC,     // x = subprogram, y = after
    RE_LOOP,       // specialized single-instruction X*/X+ SPLIT (aux packed)
};

enum { AS_LA_POS = 0, AS_LA_NEG = 1, AS_LB_POS = 2, AS_LB_NEG = 3 };

typedef struct {
    int op;
    int x, y;
    int ch;
    int flags;
    int64_t aux;
    unsigned char cls[32];
} ReInst;

typedef struct {
    char* name;
    int group;
} ReName;

// Lazily computed pruning metadata (first_kind: 0 unknown, 1 first-byte set,
// 2 pos 0 only, 3 line start under MULTILINE).
typedef struct {
    int first_kind;
    int litlen;
    unsigned char first[32];
    unsigned char* lit;
} ReAnalysis;

typedef struct {
    ReInst* code;
    int n, cap;
    int ngroups;
    int flags;
    ReName* names;
    int nnames;
    ReAnalysis* an;
} ReProg;

enum {
    N_EMPTY = 1,
    N_CHAR,
    N_ANY,
    N_CLASS,
    N_ALT,
    N_STAR,
    N_PLUS,
    N_OPT,
    N_REPEAT,
    N_GROUP,
    N_BOL,
    N_EOL,
    N_WORDB,
    N_BOS,
    N_EOS,
    N_BACKREF,
    N_ASSERT,
    N_ATOMIC,
};

typedef struct ReNode {
    int kind;
    int ch;
    int min, max;
    int greedy;
    int group;
    int negate;
    int flags;
    int sub;
    unsigned char cls[32];
    struct ReNode* a;
    struct ReNode* b;
    struct ReNode* next;
} ReNode;

typedef struct {
    const unsigned char* p;
    int len;
    int pos;
    int flags;
    int ngroups;
    int err;
    const char* msg;
    int started;
    ReName* names;
    int nnames, names_cap;
} ReParser;

typedef struct {
    const unsigned char* s;
    int64_t len;
    int64_t pos;
    int flags;
    int64_t* caps;
    int64_t ncap;
    int64_t steps;
    int err;
    // Active loop SPLIT (pc, pos) to break zero-progress repetition.
    int ep_pc;
    int64_t ep_pos;
    // fullmatch mode: require consuming to len at RE_MATCH_TOP only.
    int full;
} ReCtx;

static void* re_alloc(size_t n) {
    void* p = malloc(n ? n : 1);
    if (!p) {
        fputs("pyadamas: panic: out of memory\n", stderr);
        exit(1);
    }
    return p;
}

static void* re_realloc(void* p, size_t n) {
    void* q = realloc(p, n ? n : 1);
    if (!q) {
        fputs("pyadamas: panic: out of memory\n", stderr);
        exit(1);
    }
    return q;
}

static void set_bit(unsigned char* cls, int c) {
    if (c < 0 || c > 255) return;
    cls[c >> 3] |= (unsigned char)(1u << (c & 7));
}

static int test_bit(const unsigned char* cls, int c) {
    if (c < 0 || c > 255) return 0;
    return (cls[c >> 3] >> (c & 7)) & 1;
}

static void add_range(unsigned char* cls, int lo, int hi) {
    for (int c = lo; c <= hi; ++c) set_bit(cls, c);
}

static void add_fold(unsigned char* cls, int c, int flags) {
    set_bit(cls, c);
    if ((flags & RE_I) && c >= 'A' && c <= 'Z') set_bit(cls, c - 'A' + 'a');
    if ((flags & RE_I) && c >= 'a' && c <= 'z') set_bit(cls, c - 'a' + 'A');
}

static void add_class_set(unsigned char* cls, int kind, int negate) {
    unsigned char tmp[32] = {0};
    switch (kind) {
        case 'd': add_range(tmp, '0', '9'); break;
        case 'w':
            add_range(tmp, '0', '9');
            add_range(tmp, 'A', 'Z');
            add_range(tmp, 'a', 'z');
            set_bit(tmp, '_');
            break;
        case 's':
            set_bit(tmp, ' ');
            set_bit(tmp, '\t');
            set_bit(tmp, '\n');
            set_bit(tmp, '\r');
            set_bit(tmp, '\f');
            set_bit(tmp, '\v');
            break;
        default: return;
    }
    if (negate) {
        for (int i = 0; i < 32; ++i) tmp[i] = (unsigned char)~tmp[i];
    }
    for (int i = 0; i < 32; ++i) cls[i] |= tmp[i];
}

static ReNode* node_new(int kind) {
    ReNode* n = (ReNode*)re_alloc(sizeof(ReNode));
    memset(n, 0, sizeof(*n));
    n->kind = kind;
    n->min = 1;
    n->max = 1;
    n->greedy = 1;
    n->group = -1;
    n->sub = -1;
    return n;
}

static void node_free(ReNode* n) {
    while (n) {
        ReNode* next = n->next;
        node_free(n->a);
        node_free(n->b);
        free(n);
        n = next;
    }
}

// Maximum match width, or -1 if unbounded.
static int64_t node_maxlen(ReNode* n);

static int64_t node_maxlen1(ReNode* n) {
    switch (n->kind) {
        case N_CHAR:
        case N_ANY:
        case N_CLASS: return 1;
        case N_EMPTY:
        case N_BOL:
        case N_EOL:
        case N_BOS:
        case N_EOS:
        case N_WORDB:
        case N_ASSERT: return 0;
        case N_BACKREF: return -1;
        case N_GROUP:
        case N_ATOMIC: return node_maxlen(n->a);
        case N_ALT: {
            int64_t a = node_maxlen(n->a), b = node_maxlen(n->b);
            if (a < 0 || b < 0) return -1;
            return a > b ? a : b;
        }
        case N_STAR:
        case N_PLUS: return -1;
        case N_OPT: return node_maxlen(n->a);
        case N_REPEAT: {
            if (n->max < 0) return -1;
            int64_t a = node_maxlen(n->a);
            if (a < 0) return -1;
            return a * n->max;
        }
        default: return -1;
    }
}

static int64_t node_maxlen(ReNode* n) {
    int64_t total = 0;
    for (; n; n = n->next) {
        int64_t m = node_maxlen1(n);
        if (m < 0) return -1;
        total += m;
    }
    return total;
}

static int peek(ReParser* P) { return P->pos < P->len ? P->p[P->pos] : -1; }

static void perr(ReParser* P, const char* msg) {
    if (!P->err) {
        P->err = 1;
        P->msg = msg;
    }
}

static void name_add(ReParser* P, const unsigned char* s, int len, int group) {
    for (int i = 0; i < P->nnames; ++i) {
        if ((int)strlen(P->names[i].name) == len &&
            memcmp(P->names[i].name, s, (size_t)len) == 0) {
            perr(P, "redefinition of group name");
            return;
        }
    }
    if (P->nnames == P->names_cap) {
        P->names_cap = P->names_cap ? P->names_cap * 2 : 4;
        P->names = (ReName*)re_realloc(P->names, sizeof(ReName) * (size_t)P->names_cap);
    }
    char* d = (char*)re_alloc((size_t)len + 1);
    memcpy(d, s, (size_t)len);
    d[len] = 0;
    P->names[P->nnames].name = d;
    P->names[P->nnames].group = group;
    P->nnames++;
}

static int name_find(ReParser* P, const unsigned char* s, int len) {
    for (int i = 0; i < P->nnames; ++i) {
        if ((int)strlen(P->names[i].name) == len && memcmp(P->names[i].name, s, (size_t)len) == 0)
            return P->names[i].group;
    }
    return -1;
}

static void name_free(ReParser* P) {
    for (int i = 0; i < P->nnames; ++i) free(P->names[i].name);
    free(P->names);
    P->names = NULL;
    P->nnames = P->names_cap = 0;
}

static void skip_ws(ReParser* P) {
    if (!(P->flags & RE_X)) return;
    for (;;) {
        int c = peek(P);
        if (c == ' ' || c == '\t' || c == '\n' || c == '\r' || c == '\f' || c == '\v') {
            P->pos++;
            continue;
        }
        if (c == '#') {
            while (P->pos < P->len && P->p[P->pos] != '\n') P->pos++;
            continue;
        }
        return;
    }
}

static ReNode* parse_alt(ReParser* P);

static int hex_val(int c) {
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}

// Returns >=0 literal byte; -1 class written, -2 \b, -3 \B, -4 \A, -5 \Z,
// or -100-n for backref to group n.
static int parse_escape(ReParser* P, unsigned char* cls, int in_class) {
    if (P->pos >= P->len) {
        perr(P, "bad escape at end of pattern");
        return '\\';
    }
    int c = P->p[P->pos++];
    switch (c) {
        case 'd': add_class_set(cls, 'd', 0); return -1;
        case 'D': add_class_set(cls, 'd', 1); return -1;
        case 'w': add_class_set(cls, 'w', 0); return -1;
        case 'W': add_class_set(cls, 'w', 1); return -1;
        case 's': add_class_set(cls, 's', 0); return -1;
        case 'S': add_class_set(cls, 's', 1); return -1;
        case 'n': return '\n';
        case 't': return '\t';
        case 'r': return '\r';
        case 'f': return '\f';
        case 'v': return '\v';
        case 'a': return 7;
        case 'b':
            if (in_class) return 8;
            return -2;
        case 'B':
            if (in_class) return 'B';
            return -3;
        case 'A':
            if (in_class) return 'A';
            return -4;
        case 'Z':
            if (in_class) return 'Z';
            return -5;
        case 'z':
            if (in_class) return 'z';
            return -5;
        case 'x': {
            if (P->pos + 1 < P->len) {
                int h = hex_val(P->p[P->pos]);
                int l = hex_val(P->p[P->pos + 1]);
                if (h >= 0 && l >= 0) {
                    P->pos += 2;
                    return h * 16 + l;
                }
            }
            return 'x';
        }
        case '0': {
            int v = 0, cnt = 0;
            while (cnt < 2 && peek(P) >= '0' && peek(P) <= '7') {
                v = v * 8 + (peek(P) - '0');
                P->pos++;
                cnt++;
            }
            return v;
        }
        default:
            if (c >= '1' && c <= '9') {
                if (in_class) {
                    int v = c - '0', cnt = 1;
                    while (cnt < 3 && peek(P) >= '0' && peek(P) <= '7') {
                        v = v * 8 + (peek(P) - '0');
                        P->pos++;
                        cnt++;
                    }
                    return v & 0xFF;
                }
                int n = c - '0';
                while (peek(P) >= '0' && peek(P) <= '9') {
                    int d = n * 10 + (peek(P) - '0');
                    if (d > 99) break;
                    n = d;
                    P->pos++;
                }
                return -100 - n;
            }
            return c;
    }
}

static ReNode* parse_class(ReParser* P) {
    ReNode* n = node_new(N_CLASS);
    n->flags = P->flags;
    int neg = 0;
    if (peek(P) == '^') {
        neg = 1;
        P->pos++;
    }
    while (P->pos < P->len && peek(P) != ']') {
        int c = P->p[P->pos++];
        if (c == '\\') {
            int e = parse_escape(P, n->cls, 1);
            if (e >= 0) add_fold(n->cls, e, P->flags);
            continue;
        }
        if (peek(P) == '-' && P->pos + 1 < P->len && P->p[P->pos + 1] != ']') {
            P->pos++;
            int hi = P->p[P->pos++];
            if (hi == '\\') {
                int e = parse_escape(P, n->cls, 1);
                hi = e >= 0 ? e : 0;
            }
            if (hi >= c) {
                for (int x = c; x <= hi; ++x) add_fold(n->cls, x, P->flags);
            } else {
                add_fold(n->cls, c, P->flags);
                add_fold(n->cls, '-', P->flags);
                add_fold(n->cls, hi, P->flags);
            }
            continue;
        }
        add_fold(n->cls, c, P->flags);
    }
    if (peek(P) != ']') {
        perr(P, "unterminated character set");
        node_free(n);
        return node_new(N_EMPTY);
    }
    P->pos++;
    if (neg) {
        for (int i = 0; i < 32; ++i) n->cls[i] = (unsigned char)~n->cls[i];
    }
    return n;
}

static int flag_bit(int c) {
    switch (c) {
        case 'i': return RE_I;
        case 'm': return RE_M;
        case 's': return RE_S;
        case 'x': return RE_X;
        case 'a':
        case 'L':
        case 'u': return 0;  // accepted as no-op (byte-oriented matching)
        default: return -1;
    }
}

static ReNode* parse_atom(ReParser* P) {
    skip_ws(P);
    int c = peek(P);
    if (c < 0) return node_new(N_EMPTY);
    if (c == '(') {
        P->pos++;
        int group = -1;
        int akind = -1;
        int atomic = 0;
        if (peek(P) == '?') {
            P->pos++;
            int d = peek(P);
            if (d == ':') {
                P->pos++;
            } else if (d == '#') {
                P->pos++;
                while (P->pos < P->len && P->p[P->pos] != ')') P->pos++;
                if (P->pos < P->len) P->pos++;
                return node_new(N_EMPTY);
            } else if (d == 'P') {
                P->pos++;
                if (peek(P) == '<') {
                    P->pos++;
                    int ns = P->pos;
                    while (P->pos < P->len && P->p[P->pos] != '>') P->pos++;
                    if (P->pos >= P->len) {
                        perr(P, "unterminated group name");
                        return node_new(N_EMPTY);
                    }
                    int nlen = P->pos - ns;
                    P->pos++;
                    group = ++P->ngroups;
                    name_add(P, P->p + ns, nlen, group);
                } else if (peek(P) == '=') {
                    P->pos++;
                    int ns = P->pos;
                    while (P->pos < P->len && P->p[P->pos] != ')') P->pos++;
                    int nlen = P->pos - ns;
                    if (peek(P) != ')') {
                        perr(P, "unterminated group name");
                        return node_new(N_EMPTY);
                    }
                    P->pos++;
                    int g = name_find(P, P->p + ns, nlen);
                    if (g < 0) {
                        perr(P, "unknown group name");
                        return node_new(N_EMPTY);
                    }
                    ReNode* r = node_new(N_BACKREF);
                    r->group = g;
                    r->flags = P->flags;
                    return r;
                } else {
                    perr(P, "unknown extension ?P");
                    return node_new(N_EMPTY);
                }
            } else if (d == '=') {
                P->pos++;
                akind = AS_LA_POS;
            } else if (d == '!') {
                P->pos++;
                akind = AS_LA_NEG;
            } else if (d == '<') {
                P->pos++;
                if (peek(P) == '=') {
                    P->pos++;
                    akind = AS_LB_POS;
                } else if (peek(P) == '!') {
                    P->pos++;
                    akind = AS_LB_NEG;
                } else {
                    perr(P, "unknown extension ?<");
                    return node_new(N_EMPTY);
                }
            } else if (d == '>') {
                P->pos++;
                atomic = 1;
            } else if (d == '(') {
                perr(P, "conditional groups are not supported yet");
                return node_new(N_EMPTY);
            } else {
                int add = 0, del = 0, neg = 0, any = 0;
                for (;;) {
                    int f = peek(P);
                    if (f == '-') {
                        neg = 1;
                        P->pos++;
                        continue;
                    }
                    int bit = flag_bit(f);
                    if (bit < 0) break;
                    any = 1;
                    if (neg)
                        del |= bit;
                    else
                        add |= bit;
                    P->pos++;
                }
                if (!any) {
                    perr(P, "unknown extension");
                    return node_new(N_EMPTY);
                }
                if (peek(P) == ')') {
                    P->pos++;
                    if (P->started) {
                        perr(P, "global flags not at the start of the expression");
                        return node_new(N_EMPTY);
                    }
                    P->flags = (P->flags | add) & ~del;
                    return node_new(N_EMPTY);
                }
                if (peek(P) == ':') {
                    P->pos++;
                    int saved = P->flags;
                    P->flags = (P->flags | add) & ~del;
                    ReNode* child = parse_alt(P);
                    if (peek(P) != ')') {
                        perr(P, "missing ')'");
                        node_free(child);
                        return node_new(N_EMPTY);
                    }
                    P->pos++;
                    P->flags = saved;
                    // Keep N_GROUP wrapper (group = -1) so (?:\b)+ counts as repeating
                    // a group rather than directly repeating an anchor.
                    ReNode* grp = node_new(N_GROUP);
                    grp->group = -1;
                    grp->a = child ? child : node_new(N_EMPTY);
                    return grp;
                }
                perr(P, "bad inline flags");
                return node_new(N_EMPTY);
            }
        } else {
            group = ++P->ngroups;
        }
        ReNode* child = parse_alt(P);
        if (peek(P) != ')') {
            perr(P, "missing ')'");
            node_free(child);
            return node_new(N_EMPTY);
        }
        P->pos++;
        if (akind >= 0) {
            ReNode* a = node_new(N_ASSERT);
            a->sub = akind;
            a->a = child;
            return a;
        }
        if (atomic) {
            ReNode* a = node_new(N_ATOMIC);
            a->a = child;
            return a;
        }
        if (group < 0) {
            // Keep wrapper so quantifiers on non-capturing groups stay legal.
            ReNode* grp = node_new(N_GROUP);
            grp->group = -1;
            grp->a = child ? child : node_new(N_EMPTY);
            return grp;
        }
        ReNode* g = node_new(N_GROUP);
        g->group = group;
        g->a = child;
        return g;
    }
    if (c == '[') {
        P->pos++;
        return parse_class(P);
    }
    if (c == '.') {
        P->pos++;
        ReNode* n = node_new(N_ANY);
        n->flags = P->flags;
        return n;
    }
    if (c == '^') {
        P->pos++;
        ReNode* n = node_new(N_BOL);
        n->flags = P->flags;
        return n;
    }
    if (c == '$') {
        P->pos++;
        ReNode* n = node_new(N_EOL);
        n->flags = P->flags;
        return n;
    }
    if (c == '\\') {
        P->pos++;
        unsigned char tmp[32] = {0};
        int e = parse_escape(P, tmp, 0);
        if (e == -1) {
            ReNode* n = node_new(N_CLASS);
            n->flags = P->flags;
            memcpy(n->cls, tmp, sizeof n->cls);
            return n;
        }
        if (e == -2) {
            ReNode* n = node_new(N_WORDB);
            n->negate = 0;
            return n;
        }
        if (e == -3) {
            ReNode* n = node_new(N_WORDB);
            n->negate = 1;
            return n;
        }
        if (e == -4) return node_new(N_BOS);
        if (e == -5) return node_new(N_EOS);
        if (e <= -100) {
            int g = -100 - e;
            if (g > P->ngroups) {
                perr(P, "invalid group reference");
                return node_new(N_EMPTY);
            }
            ReNode* n = node_new(N_BACKREF);
            n->group = g;
            n->flags = P->flags;
            return n;
        }
        ReNode* n = node_new(N_CHAR);
        n->ch = e;
        n->flags = P->flags;
        return n;
    }
    P->pos++;
    ReNode* n = node_new(N_CHAR);
    n->ch = c;
    n->flags = P->flags;
    return n;
}

// Reject directly quantified anchors/empties to avoid unbounded zero-width loops.
static int atom_is_anchor(const ReNode* n) {
    if (!n) return 1;
    switch (n->kind) {
        case N_BOL:
        case N_EOL:
        case N_WORDB:
        case N_BOS:
        case N_EOS: return 1;
        case N_EMPTY: return 1;
        default: return 0;
    }
}

static ReNode* parse_term(ReParser* P) {
    ReNode* atom = parse_atom(P);
    skip_ws(P);
    int c = peek(P);
    if ((c == '*' || c == '+' || c == '?') && atom_is_anchor(atom)) {
        perr(P, "nothing to repeat");
        node_free(atom);
        P->pos++;
        return node_new(N_EMPTY);
    }
    if (c == '*' || c == '+' || c == '?') {
        P->pos++;
        int lazy = 0, poss = 0;
        if (peek(P) == '?') {
            P->pos++;
            lazy = 1;
        } else if (peek(P) == '+') {
            P->pos++;
            poss = 1;
        }
        ReNode* n = node_new(c == '*' ? N_STAR : c == '+' ? N_PLUS : N_OPT);
        n->a = atom;
        n->greedy = !lazy;
        if (poss) {
            ReNode* a = node_new(N_ATOMIC);
            a->a = n;
            return a;
        }
        return n;
    }
    if (c == '{') {
        int save = P->pos++;
        int m = 0, digits = 0;
        while (peek(P) >= '0' && peek(P) <= '9') {
            m = m * 10 + (peek(P) - '0');
            P->pos++;
            digits = 1;
        }
        if (!digits) {
            P->pos = save;
            return atom;
        }
        int n = m;
        if (peek(P) == ',') {
            P->pos++;
            if (peek(P) == '}') {
                n = -1;
            } else {
                n = 0;
                digits = 0;
                while (peek(P) >= '0' && peek(P) <= '9') {
                    n = n * 10 + (peek(P) - '0');
                    P->pos++;
                    digits = 1;
                }
                if (!digits) {
                    perr(P, "bad repeat count");
                    node_free(atom);
                    return node_new(N_EMPTY);
                }
            }
        }
        if (peek(P) != '}') {
            perr(P, "bad repeat count");
            node_free(atom);
            return node_new(N_EMPTY);
        }
        P->pos++;
        if (n >= 0 && n < m) {
            perr(P, "bad repeat range");
            node_free(atom);
            return node_new(N_EMPTY);
        }
        int lazy = 0, poss = 0;
        if (peek(P) == '?') {
            P->pos++;
            lazy = 1;
        } else if (peek(P) == '+') {
            P->pos++;
            poss = 1;
        }
        if (atom_is_anchor(atom)) {
            perr(P, "nothing to repeat");
            node_free(atom);
            return node_new(N_EMPTY);
        }
        ReNode* r = node_new(N_REPEAT);
        r->a = atom;
        r->min = m;
        r->max = n;
        r->greedy = !lazy;
        if (poss) {
            ReNode* a = node_new(N_ATOMIC);
            a->a = r;
            return a;
        }
        return r;
    }
    return atom;
}

static ReNode* parse_seq(ReParser* P) {
    ReNode* head = NULL;
    ReNode** tail = &head;
    for (;;) {
        skip_ws(P);
        if (P->pos >= P->len) break;
        int c = peek(P);
        if (c == '|' || c == ')') break;
        ReNode* t = parse_term(P);
        if (!t) break;
        *tail = t;
        while (*tail) tail = &(*tail)->next;
        if (t->kind != N_EMPTY) P->started = 1;
    }
    return head ? head : node_new(N_EMPTY);
}

static ReNode* parse_alt(ReParser* P) {
    ReNode* left = parse_seq(P);
    while (peek(P) == '|') {
        P->pos++;
        ReNode* right = parse_seq(P);
        ReNode* n = node_new(N_ALT);
        n->a = left;
        n->b = right;
        left = n;
    }
    return left;
}

static int emit(ReProg* g, int op) {
    if (g->n == g->cap) {
        g->cap = g->cap ? g->cap * 2 : 64;
        g->code = (ReInst*)re_realloc(g->code, sizeof(ReInst) * (size_t)g->cap);
    }
    int i = g->n++;
    memset(&g->code[i], 0, sizeof(ReInst));
    g->code[i].op = op;
    return i;
}

static void compile_node(ReProg* g, ReNode* n) {
    for (; n; n = n->next) {
        switch (n->kind) {
            case N_EMPTY: break;
            case N_CHAR: {
                int i = emit(g, RE_CHAR);
                g->code[i].ch = n->ch;
                g->code[i].flags = n->flags;
                break;
            }
            case N_ANY: {
                int i = emit(g, RE_ANY);
                g->code[i].flags = n->flags;
                break;
            }
            case N_CLASS: {
                int i = emit(g, RE_CLASS);
                memcpy(g->code[i].cls, n->cls, sizeof g->code[i].cls);
                break;
            }
            case N_BOL: {
                int i = emit(g, RE_BOL);
                g->code[i].flags = n->flags;
                break;
            }
            case N_EOL: {
                int i = emit(g, RE_EOL);
                g->code[i].flags = n->flags;
                break;
            }
            case N_BOS: emit(g, RE_BOS); break;
            case N_EOS: emit(g, RE_EOS); break;
            case N_WORDB: {
                int i = emit(g, RE_WORDB);
                g->code[i].x = n->negate;
                break;
            }
            case N_BACKREF: {
                int i = emit(g, RE_BACKREF);
                g->code[i].x = n->group;
                g->code[i].flags = n->flags;
                break;
            }
            case N_GROUP: {
                if (n->group < 0) {
                    compile_node(g, n->a);
                    break;
                }
                int s0 = emit(g, RE_SAVE);
                g->code[s0].x = 2 * n->group;
                compile_node(g, n->a);
                int s1 = emit(g, RE_SAVE);
                g->code[s1].x = 2 * n->group + 1;
                break;
            }
            case N_ASSERT: {
                int ai = emit(g, RE_ASSERT);
                g->code[ai].x = n->sub;
                if (n->sub >= AS_LB_POS) g->code[ai].aux = node_maxlen(n->a);
                g->code[ai].y = g->n;
                compile_node(g, n->a);
                emit(g, RE_MATCH);
                g->code[ai].ch = g->n;
                break;
            }
            case N_ATOMIC: {
                int ai = emit(g, RE_ATOMIC);
                g->code[ai].x = g->n;
                compile_node(g, n->a);
                emit(g, RE_MATCH);
                g->code[ai].y = g->n;
                break;
            }
            case N_ALT: {
                int sp = emit(g, RE_SPLIT);
                g->code[sp].x = g->n;
                compile_node(g, n->a);
                int jp = emit(g, RE_JMP);
                g->code[sp].y = g->n;
                compile_node(g, n->b);
                g->code[jp].x = g->n;
                break;
            }
            case N_STAR: {
                int sp = emit(g, RE_SPLIT);
                int body = g->n;
                compile_node(g, n->a);
                int jp = emit(g, RE_JMP);
                g->code[jp].x = sp;
                int after = g->n;
                g->code[sp].x = n->greedy ? body : after;
                g->code[sp].y = n->greedy ? after : body;
                // ch marks loop SPLIT (1 greedy, 2 lazy) for zero-progress guard.
                g->code[sp].ch = n->greedy ? 1 : 2;
                break;
            }
            case N_PLUS: {
                int body = g->n;
                compile_node(g, n->a);
                int sp = emit(g, RE_SPLIT);
                int after = g->n;
                g->code[sp].x = n->greedy ? body : after;
                g->code[sp].y = n->greedy ? after : body;
                g->code[sp].ch = n->greedy ? 1 : 2;
                break;
            }
            case N_OPT: {
                int sp = emit(g, RE_SPLIT);
                int body = g->n;
                compile_node(g, n->a);
                int after = g->n;
                g->code[sp].x = n->greedy ? body : after;
                g->code[sp].y = n->greedy ? after : body;
                break;
            }
            case N_REPEAT: {
                for (int i = 0; i < n->min; ++i) compile_node(g, n->a);
                if (n->max < 0) {
                    ReNode star;
                    memset(&star, 0, sizeof star);
                    star.kind = N_STAR;
                    star.a = n->a;
                    star.greedy = n->greedy;
                    compile_node(g, &star);
                } else {
                    for (int i = n->min; i < n->max; ++i) {
                        ReNode opt;
                        memset(&opt, 0, sizeof opt);
                        opt.kind = N_OPT;
                        opt.a = n->a;
                        opt.greedy = n->greedy;
                        compile_node(g, &opt);
                    }
                }
                break;
            }
        }
    }
}

static void prog_free(ReProg* g) {
    free(g->code);
    g->code = NULL;
    g->n = g->cap = 0;
    for (int i = 0; i < g->nnames; ++i) free(g->names[i].name);
    free(g->names);
    g->names = NULL;
    g->nnames = 0;
    if (g->an) {
        free(g->an->lit);
        free(g->an);
        g->an = NULL;
    }
}

// Portable substring search (avoids GNU memmem for Win64).
static const unsigned char* lit_find(const unsigned char* h, size_t hn,
                                     const unsigned char* n, size_t nn) {
    if (nn == 0) return h;
    if (nn > hn) return NULL;
    const unsigned char* p = h;
    size_t left = hn - nn + 1;
    while (left > 0) {
        const unsigned char* q = (const unsigned char*)memchr(p, n[0], left);
        if (!q) return NULL;
        if (memcmp(q, n, nn) == 0) return q;
        left -= (size_t)(q - p) + 1;
        p = q + 1;
    }
    return NULL;
}

static void first_all(unsigned char* s) { memset(s, 0xFF, 32); }

static int prog_first(ReProg* g, int pc, unsigned char* out, int* kind, int depth) {
    if (depth > 64) return 0;
    for (int guard = 0; guard < 4096; ++guard) {
        if (pc < 0 || pc >= g->n) return 0;
        ReInst* in = &g->code[pc];
        switch (in->op) {
            case RE_SAVE: pc++; continue;
            case RE_JMP: pc = in->x; continue;
            case RE_BOS:
                *kind = 2;
                return 1;
            case RE_BOL:
                *kind = (in->flags & RE_M) ? 3 : 2;
                return 1;
            case RE_CHAR:
                *kind = 1;
                set_bit(out, in->ch);
                if (in->flags & RE_I) {
                    if (in->ch >= 'A' && in->ch <= 'Z') set_bit(out, in->ch - 'A' + 'a');
                    if (in->ch >= 'a' && in->ch <= 'z') set_bit(out, in->ch - 'a' + 'A');
                }
                return 1;
            case RE_ANY:
                *kind = 1;
                first_all(out);
                if (!(in->flags & RE_S)) {
                    out['\n' >> 3] &= (unsigned char)~(1u << ('\n' & 7));
                }
                return 1;
            case RE_CLASS:
                *kind = 1;
                memcpy(out, in->cls, 32);
                return 1;
            case RE_SPLIT: {
                unsigned char l[32], r[32];
                int lk = 0, rk = 0;
                memset(l, 0, sizeof l);
                memset(r, 0, sizeof r);
                if (!prog_first(g, in->x, l, &lk, depth + 1)) return 0;
                if (!prog_first(g, in->y, r, &rk, depth + 1)) return 0;
                if (lk != 1 || rk != 1) return 0;
                *kind = 1;
                for (int i = 0; i < 32; ++i) out[i] |= l[i];
                for (int i = 0; i < 32; ++i) out[i] |= r[i];
                return 1;
            }
            default: return 0;
        }
    }
    return 0;
}

static int prog_build(ReProg* g, const unsigned char* pat, int len, int flags, const char** err) {
    memset(g, 0, sizeof(*g));
    g->flags = flags;
    ReParser P;
    memset(&P, 0, sizeof P);
    P.p = pat;
    P.len = len;
    P.flags = flags;
    ReNode* root = parse_alt(&P);
    if (P.err) {
        if (err) *err = P.msg;
        node_free(root);
        name_free(&P);
        return 0;
    }
    if (P.pos != P.len) {
        if (err) *err = "unexpected ')'";
        node_free(root);
        name_free(&P);
        return 0;
    }
    g->ngroups = P.ngroups;
    g->names = P.names;
    g->nnames = P.nnames;
    int s0 = emit(g, RE_SAVE);
    g->code[s0].x = 0;
    compile_node(g, root);
    int s1 = emit(g, RE_SAVE);
    g->code[s1].x = 1;
    emit(g, RE_MATCH_TOP);
    node_free(root);
    return 1;
}

static void loop_precompute(ReProg* g);

static void prog_analyze(ReProg* g) {
    ReAnalysis* an = (ReAnalysis*)re_alloc(sizeof(ReAnalysis));
    memset(an, 0, sizeof *an);
    g->an = an;
    unsigned char f[32];
    int kind = 0;
    memset(f, 0, sizeof f);
    if (prog_first(g, 0, f, &kind, 0)) {
        an->first_kind = kind;
        memcpy(an->first, f, sizeof f);
    }
    loop_precompute(g);
    if (g->n >= 4 && g->code[0].op == RE_SAVE && g->code[0].x == 0) {
        int i = 1, lit0 = 1, flags0 = g->code[1].flags;
        while (i < g->n && g->code[i].op == RE_CHAR && g->code[i].flags == flags0 &&
               g->code[i].ch >= 0 && g->code[i].ch <= 255)
            i++;
        int nlit = i - lit0;
        if (nlit > 0 && i + 2 == g->n && g->code[i].op == RE_SAVE && g->code[i].x == 1 &&
            (g->code[i + 1].op == RE_MATCH || g->code[i + 1].op == RE_MATCH_TOP) &&
            !(flags0 & RE_I)) {
            an->lit = (unsigned char*)re_alloc((size_t)nlit);
            for (int k = 0; k < nlit; ++k)
                an->lit[k] = (unsigned char)g->code[lit0 + k].ch;
            an->litlen = nlit;
        }
    }
}

// Small pinned LRU cache keyed by (pattern bytes, flags); pins protect active
// entries during re.sub callbacks.
#define RE_CACHE_SLOTS 8

typedef struct {
    unsigned char* key;
    int keylen;
    int64_t flags;
    ReProg prog;
    int used;
    int pin;
    unsigned long stamp;
} ReCacheEnt;

static ReCacheEnt re_cache[RE_CACHE_SLOTS];
static unsigned long re_cache_stamp;

static int cache_lookup(const unsigned char* pat, int len, int64_t flags) {
    for (int i = 0; i < RE_CACHE_SLOTS; ++i) {
        ReCacheEnt* e = &re_cache[i];
        if (e->used && e->flags == flags && e->keylen == len &&
            (len == 0 || memcmp(e->key, pat, (size_t)len) == 0)) {
            e->stamp = ++re_cache_stamp;
            return i;
        }
    }
    return -1;
}

static int cache_slot_for_insert(void) {
    int victim = -1;
    unsigned long oldest = 0;
    for (int i = 0; i < RE_CACHE_SLOTS; ++i) {
        ReCacheEnt* e = &re_cache[i];
        if (!e->used) return i;
        if (e->pin == 0 && (victim < 0 || e->stamp < oldest)) {
            victim = i;
            oldest = e->stamp;
        }
    }
    return victim;
}

// lease >= 0 refers to a pinned cache slot; -1 means caller owns the ReProg.
static ReProg* re_prog_acquire(const unsigned char* pat, int len, int64_t flags,
                               const char** err, int* lease) {
    int hit = cache_lookup(pat, len, flags);
    if (hit >= 0) {
        re_cache[hit].pin++;
        *lease = hit;
        return &re_cache[hit].prog;
    }
    ReProg tmp;
    memset(&tmp, 0, sizeof tmp);
    if (!prog_build(&tmp, pat, len, (int)flags, err)) {
        prog_free(&tmp);
        return NULL;
    }
    prog_analyze(&tmp);
    int slot = cache_slot_for_insert();
    if (slot < 0) {
        ReProg* g = (ReProg*)re_alloc(sizeof(ReProg));
        *g = tmp;
        *lease = -1;
        return g;
    }
    ReCacheEnt* e = &re_cache[slot];
    if (e->used) {
        prog_free(&e->prog);
        free(e->key);
    }
    e->prog = tmp;
    e->key = (unsigned char*)re_alloc((size_t)len + 1);
    if (len > 0) memcpy(e->key, pat, (size_t)len);
    e->key[len] = 0;
    e->keylen = len;
    e->flags = flags;
    e->used = 1;
    e->pin = 1;
    e->stamp = ++re_cache_stamp;
    *lease = slot;
    return &e->prog;
}

static void re_prog_release(ReProg* g, int lease) {
    if (lease >= 0) {
        if (re_cache[lease].pin > 0) re_cache[lease].pin--;
    } else {
        prog_free(g);
        free(g);
    }
}

static int is_word(int c) {
    return (c >= '0' && c <= '9') || (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') ||
           c == '_';
}

static int fold_eq(int a, int b) {
    if (a >= 'A' && a <= 'Z') a += 32;
    if (b >= 'A' && b <= 'Z') b += 32;
    return a == b;
}

// Fall back to 1 byte on invalid UTF-8 sequences so byte classes still advance.
static int re_utf8_step(const unsigned char* s, int64_t pos, int64_t len) {
    if (pos < 0 || pos >= len) return 1;
    unsigned char b = s[pos];
    int n;
    if (b < 0x80) return 1;
    if (b >= 0xC2 && b <= 0xDF) n = 2;
    else if (b >= 0xE0 && b <= 0xEF) n = 3;
    else if (b >= 0xF0 && b <= 0xF4) n = 4;
    else return 1;
    if (pos + n > len) return 1;
    for (int i = 1; i < n; ++i)
        if ((s[pos + i] & 0xC0) != 0x80) return 1;
    return n;
}

static int64_t re_utf8_prev(const unsigned char* s, int64_t pos, int64_t floor) {
    if (pos <= floor) return floor;
    int64_t q = pos - 1;
    while (q > floor && (s[q] & 0xC0) == 0x80) --q;
    return q;
}

static int is_consumer(const ReInst* in) {
    return in->op == RE_CHAR || in->op == RE_CLASS || in->op == RE_ANY;
}

static int consumer_match(const ReInst* in, int ch) {
    switch (in->op) {
        case RE_CHAR:
            if (in->flags & RE_I) return fold_eq(ch, in->ch);
            return ch == in->ch;
        case RE_CLASS: return test_bit(in->cls, ch);
        case RE_ANY: return (in->flags & RE_S) || ch != '\n';
        default: return 0;
    }
}

static int loop_shape(ReProg* g, int pc, int* body, int* after, int* greedy) {
    if (pc + 2 < g->n) {
        int b = pc + 1;
        if (is_consumer(&g->code[b]) && g->code[b + 1].op == RE_JMP &&
            g->code[b + 1].x == pc && pc + 3 < g->n) {
            if (g->code[pc].x == b && g->code[pc].y == b + 2) {
                *body = b;
                *after = b + 2;
                *greedy = 1;
                return 1;
            }
            if (g->code[pc].y == b && g->code[pc].x == b + 2) {
                *body = b;
                *after = b + 2;
                *greedy = 0;
                return 1;
            }
        }
    }
    if (pc >= 1) {
        int b = pc - 1;
        if (is_consumer(&g->code[b]) && pc + 1 < g->n) {
            if (g->code[pc].x == b && g->code[pc].y == pc + 1) {
                *body = b;
                *after = pc + 1;
                *greedy = 1;
                return 1;
            }
            if (g->code[pc].y == b && g->code[pc].x == pc + 1) {
                *body = b;
                *after = pc + 1;
                *greedy = 0;
                return 1;
            }
        }
    }
    return 0;
}

// Pack simple trailing loops into RE_LOOP: low32 = body+1, high32 = after.
static void loop_precompute(ReProg* g) {
    for (int pc = 0; pc < g->n; ++pc) {
        ReInst* in = &g->code[pc];
        if (in->op != RE_SPLIT) continue;
        int body, after, greedy;
        if (loop_shape(g, pc, &body, &after, &greedy) && after + 1 < g->n &&
            (g->code[after + 1].op == RE_MATCH || g->code[after + 1].op == RE_MATCH_TOP)) {
            in->aux = (int64_t)(((uint64_t)(uint32_t)after << 32) |
                                (uint64_t)(uint32_t)(body + 1));
            in->op = RE_LOOP;
        }
    }
}

static int run(ReProg* g, int pc, ReCtx* c);

// Outlined so run() keeps a compact stack frame on nested backtracking paths.
static __attribute__((noinline)) int run_loop(ReProg* g, const ReInst* in, int pc,
                                              ReCtx* c) {
    int64_t ls = in->aux;
    int body = (int)(uint32_t)(ls & 0xffffffffULL) - 1;
    int after = (int)(uint32_t)((uint64_t)ls >> 32);
    int greedy = (g->code[pc].x == body);
    int64_t p = c->pos, e = p;
    int64_t len = c->len;
    const unsigned char* s = c->s;
    ReInst* bi = &g->code[body];
    if (bi->op == RE_CLASS) {
        const unsigned char* cls = bi->cls;
        while (e < len && test_bit(cls, s[e])) e++;
    } else if (bi->op == RE_CHAR) {
        int ch = bi->ch;
        if (bi->flags & RE_I) {
            while (e < len && fold_eq(s[e], ch)) e++;
        } else {
            while (e < len && s[e] == ch) e++;
        }
    } else {
        int dotall = bi->flags & RE_S;
        while (e < len && (dotall || s[e] != '\n')) e += re_utf8_step(s, e, len);
    }
    /* Charge scanned bytes against RE_STEP_LIMIT to match slow-path errors. */
    c->steps += e - p;
    if (c->steps > RE_STEP_LIMIT) {
        c->err = 1;
        return 0;
    }
    if (greedy) {
        /* Skip impossible backtrack positions before a trailing consumer;
           disabled for RE_ANY because UTF-8 boundaries may differ from bytes. */
        int64_t k0 = -1;
        if (bi->op != RE_ANY && after + 1 < g->n && is_consumer(&g->code[after]) &&
            (g->code[after + 1].op == RE_MATCH || g->code[after + 1].op == RE_MATCH_TOP)) {
            const ReInst* yi = &g->code[after];
            while (e >= p) {
                if (e >= len) {
                    e--;
                    continue;
                }
                if (consumer_match(yi, s[e])) {
                    k0 = e;
                    break;
                }
                e--;
            }
        }
        for (int64_t k = e;;) {
            c->pos = k;
            if (run(g, after, c)) return 1;
            if (c->err) return 0;
            if (k <= p || (k0 >= 0 && k <= k0)) break;
            k = bi->op == RE_ANY ? re_utf8_prev(s, k, p) : k - 1;
        }
    } else {
        for (int64_t k = p;;) {
            c->pos = k;
            if (run(g, after, c)) return 1;
            if (c->err) return 0;
            if (k >= e) break;
            k += bi->op == RE_ANY ? re_utf8_step(s, k, len) : 1;
        }
    }
    c->pos = p;
    return 0;
}

static int run(ReProg* g, int pc, ReCtx* c) {
    for (;;) {
        if (++c->steps > RE_STEP_LIMIT) {
            c->err = 1;
            return 0;
        }
        ReInst* in = &g->code[pc];
        switch (in->op) {
            case RE_CHAR: {
                if (c->pos >= c->len) return 0;
                int ch = c->s[c->pos];
                if (in->flags & RE_I) {
                    if (!fold_eq(ch, in->ch)) return 0;
                } else if (ch != in->ch) {
                    return 0;
                }
                c->pos++;
                pc++;
                break;
            }
            case RE_ANY:
                if (c->pos >= c->len) return 0;
                if (!(in->flags & RE_S) && c->s[c->pos] == '\n') return 0;
                c->pos += re_utf8_step(c->s, c->pos, c->len);
                pc++;
                break;
            case RE_CLASS:
                if (c->pos >= c->len) return 0;
                if (!test_bit(in->cls, c->s[c->pos])) return 0;
                c->pos++;
                pc++;
                break;
            case RE_BOL:
                if (!(c->pos == 0 || ((in->flags & RE_M) && c->s[c->pos - 1] == '\n')))
                    return 0;
                pc++;
                break;
            case RE_EOL:
                if (in->flags & RE_M) {
                    if (!(c->pos == c->len || c->s[c->pos] == '\n')) return 0;
                } else {
                    if (!(c->pos == c->len ||
                          (c->pos == c->len - 1 && c->s[c->pos] == '\n')))
                        return 0;
                }
                pc++;
                break;
            case RE_BOS:
                if (c->pos != 0) return 0;
                pc++;
                break;
            case RE_EOS:
                if (c->pos != c->len) return 0;
                pc++;
                break;
            case RE_WORDB: {
                int prev = c->pos > 0 ? is_word(c->s[c->pos - 1]) : 0;
                int cur = c->pos < c->len ? is_word(c->s[c->pos]) : 0;
                int b = prev != cur;
                if (in->x) b = !b;
                if (!b) return 0;
                pc++;
                break;
            }
            case RE_BACKREF: {
                int gi = in->x;
                int64_t a = c->caps[2 * gi], b = c->caps[2 * gi + 1];
                if (a < 0 || b < 0) return 0;
                int64_t n = b - a;
                if (n == 0) {
                    pc++;
                    break;
                }
                if (c->pos + n > c->len) return 0;
                if (in->flags & RE_I) {
                    for (int64_t i = 0; i < n; ++i) {
                        if (!fold_eq(c->s[a + i], c->s[c->pos + i])) return 0;
                    }
                } else if (memcmp(c->s + a, c->s + c->pos, (size_t)n) != 0) {
                    return 0;
                }
                c->pos += n;
                pc++;
                break;
            }
            case RE_ASSERT: {
                int kind = in->x;
                int64_t save = c->pos;
                int64_t stackbuf[32];
                int64_t* snap =
                    c->ncap <= 32 ? stackbuf
                                  : (int64_t*)re_alloc(sizeof(int64_t) * (size_t)c->ncap);
                memcpy(snap, c->caps, sizeof(int64_t) * (size_t)c->ncap);
                int ok = 0;
                if (kind < AS_LB_POS) {
                    ok = run(g, in->y, c);
                    c->pos = save;
                } else {
                    int64_t ml = in->aux;
                    int64_t lo = ml < 0 ? 0 : (save - ml > 0 ? save - ml : 0);
                    for (int64_t s = lo; s <= save; ++s) {
                        c->pos = s;
                        if (run(g, in->y, c) && c->pos == save) {
                            ok = 1;
                            break;
                        }
                        memcpy(c->caps, snap, sizeof(int64_t) * (size_t)c->ncap);
                    }
                    c->pos = save;
                }
                int want = (kind == AS_LA_POS || kind == AS_LB_POS);
                if (ok != want) {
                    memcpy(c->caps, snap, sizeof(int64_t) * (size_t)c->ncap);
                    if (snap != stackbuf) free(snap);
                    return 0;
                }
                if (!want) memcpy(c->caps, snap, sizeof(int64_t) * (size_t)c->ncap);
                if (snap != stackbuf) free(snap);
                pc = in->ch;
                break;
            }
            case RE_ATOMIC: {
                if (!run(g, in->x, c)) return 0;
                pc = in->y;
                break;
            }
            case RE_SPLIT: {
                int64_t save = c->pos;
                if (in->ch) {
                    int greedy = in->ch == 1;
                    int body_pc = greedy ? in->x : in->y;
                    int exit_pc = greedy ? in->y : in->x;
                    if (c->ep_pc == pc && c->ep_pos == save) {
                        pc = exit_pc;
                        break;
                    }
                    int opc = c->ep_pc;
                    int64_t opos = c->ep_pos;
                    if (!greedy) {
                        if (run(g, exit_pc, c)) return 1;
                        c->pos = save;
                    }
                    c->ep_pc = pc;
                    c->ep_pos = save;
                    int r = run(g, body_pc, c);
                    c->ep_pc = opc;
                    c->ep_pos = opos;
                    if (r) return 1;
                    c->pos = save;
                    if (greedy) {
                        pc = exit_pc;
                        break;
                    }
                    return 0;
                }
                if (run(g, in->x, c)) return 1;
                c->pos = save;
                pc = in->y;
                break;
            }
            case RE_LOOP: return run_loop(g, in, pc, c);
            case RE_JMP: pc = in->x; break;
            case RE_SAVE: {
                int64_t old = c->caps[in->x];
                c->caps[in->x] = c->pos;
                if (run(g, pc + 1, c)) return 1;
                c->caps[in->x] = old;
                return 0;
            }
            case RE_MATCH: return 1;
            case RE_MATCH_TOP:
                /* Fail inside fullmatch or empty-match retry so the VM backtracks. */
                if (__builtin_expect(c->full, 0) && c->pos != c->len) return 0;
                if (__builtin_expect(re_no_empty, 0) && c->pos == re_no_empty_pos &&
                    c->caps[0] == c->pos)
                    return 0;
                return 1;
            default: return 0;
        }
    }
}

#define RE_CAPS_STACK 64

static int64_t* caps_take(int64_t ncap, int64_t* stack) {
    return ncap <= RE_CAPS_STACK ? stack : (int64_t*)re_alloc(sizeof(int64_t) * (size_t)ncap);
}

static void caps_drop(int64_t* caps, int64_t* stack) {
    if (caps != stack) free(caps);
}

static void caps_fill(int64_t* caps, int64_t ncap, int64_t v) {
    for (int64_t i = 0; i < ncap; ++i) caps[i] = v;
}

// mode: 0 search, 1 match, 2 fullmatch.
static int find_from(ReProg* g, PyAdamasStr* text, int64_t start, int mode, int64_t* caps,
                     int must_advance) {
    if (!g->an) prog_analyze(g);
    re_no_empty = 0;
    const ReAnalysis* an = g->an;
    int64_t ncap = 2 * (int64_t)(g->ngroups + 1);
    const unsigned char* s = (const unsigned char*)text->data;
    int64_t len = text->len;
    if (start < 0) start = 0;
    if (start > len) return 0;

    if (an->lit && an->litlen > 0 && mode != 2) {
        int64_t L = an->litlen;
        if (L > len - start) return 0;
        if (mode == 1) {
            if (memcmp(s + start, an->lit, (size_t)L) != 0) return 0;
        } else if (L <= len - start) {
            const unsigned char* p =
                lit_find(s + start, (size_t)(len - start), an->lit, (size_t)L);
            if (!p) return 0;
            start = (int64_t)(p - s);
        }
        caps_fill(caps, ncap, -1);
        caps[0] = start;
        caps[1] = start + L;
        return 1;
    }

    ReCtx c;
    memset(&c, 0, sizeof c);
    c.full = (mode == 2);
    c.flags = g->flags;
    c.caps = caps;
    c.ncap = ncap;
    if (start == len) {
        if (must_advance) return 0;
        /* start == 0 on an empty string still matches ^ or \A. */
        if (an->first_kind == 2 && start > 0) return 0;
        if (an->first_kind == 3 && len > 0 && s[len - 1] != '\n') return 0;
        caps_fill(caps, ncap, -1);
        c.s = s;
        c.len = len;
        c.pos = len;
        c.steps = 0;
        c.err = 0;
        if (!run(g, 0, &c)) {
            if (c.err) pa_raise_c("RuntimeError", "regex step limit exceeded");
            return 0;
        }
        return 1;
    }

    const unsigned char* fb = an->first;
    /* Retry the same position rejecting empty matches (CPython 3.7+ semantics). */
    if (must_advance) {
        if (mode != 0) return 0;
        int64_t s0 = start;
        bool try_here = true;
        if (an->first_kind == 2) {
            try_here = s0 == 0;
        } else if (an->first_kind == 3) {
            try_here = s0 == 0 || s[s0 - 1] == '\n';
        } else if (an->first_kind == 1 && s0 < len &&
                   !((fb[s[s0] >> 3] >> (s[s0] & 7)) & 1)) {
            try_here = false;
        }
        if (try_here) {
            caps_fill(caps, ncap, -1);
            c.s = s;
            c.len = len;
            c.pos = s0;
            c.steps = 0;
            c.err = 0;
            re_no_empty = 1;
            re_no_empty_pos = s0;
            int matched = run(g, 0, &c);
            re_no_empty = 0;
            if (matched) {
                if (mode == 2 && caps[1] != len) return 0;
                return 1;
            }
            if (c.err) pa_raise_c("RuntimeError", "regex step limit exceeded");
        }
        start += re_utf8_step(s, start, len);
        if (start > len) return 0;
    }
    for (int64_t s0 = start; s0 <= len; s0 += re_utf8_step(s, s0, len)) {
        if (an->first_kind == 2) {
            if (s0 > 0) return 0;
        } else if (an->first_kind == 3) {
            if (s0 > 0 && s[s0 - 1] != '\n') continue;
        } else if (an->first_kind == 1 && s0 < len) {
            /* Never advance start for match/fullmatch (mode != 0). */
            if (mode != 0) {
                if (!((fb[s[s0] >> 3] >> (s[s0] & 7)) & 1)) return 0;
            } else {
                while (s0 < len && !((fb[s[s0] >> 3] >> (s[s0] & 7)) & 1))
                    s0 += re_utf8_step(s, s0, len);
                if (s0 > len) break;
            }
        }
        caps_fill(caps, ncap, -1);
        c.s = s;
        c.len = len;
        c.pos = s0;
        c.steps = 0;
        c.err = 0;
        if (run(g, 0, &c)) {
            if (mode == 2 && caps[1] != len) return 0;
            return 1;
        }
        if (c.err) pa_raise_c("RuntimeError", "regex step limit exceeded");
        if (mode != 0) return 0;
    }
    return 0;
}

typedef struct PyAdamasMatch {
    PyAdamasStr* text;
    int64_t ngroups;
    int64_t* caps;
    ReName* names;
    int nnames;
} PyAdamasMatch;

typedef struct PyAdamasRegex {
    ReProg prog;
    PyAdamasStr* pat;
} PyAdamasRegex;

void regex_dtor(void* p) {
    PyAdamasRegex* r = (PyAdamasRegex*)p;
    prog_free(&r->prog);
    if (r->pat) pa_rc_dec(r->pat);
}

void match_dtor(void* p) {
    PyAdamasMatch* m = (PyAdamasMatch*)p;
    if (m->text) pa_rc_dec(m->text);
    free(m->caps);
    for (int i = 0; i < m->nnames; ++i) free(m->names[i].name);
    free(m->names);
}

static void names_copy(ReName** dst, int* dstn, const ReName* src, int n) {
    if (n <= 0) {
        *dst = NULL;
        *dstn = 0;
        return;
    }
    *dst = (ReName*)re_alloc(sizeof(ReName) * (size_t)n);
    *dstn = n;
    for (int i = 0; i < n; ++i) {
        size_t l = strlen(src[i].name);
        (*dst)[i].name = (char*)re_alloc(l + 1);
        memcpy((*dst)[i].name, src[i].name, l + 1);
        (*dst)[i].group = src[i].group;
    }
}

static PyAdamasMatch* match_new(PyAdamasStr* text, int64_t ngroups, const int64_t* caps,
                            const ReName* names, int nnames) {
    PyAdamasMatch* m = (PyAdamasMatch*)rc_alloc(sizeof(PyAdamasMatch), match_dtor, NULL, PYADAMAS_RC_OBJ_MATCH);
    m->text = text;
    pa_rc_inc(text);
    m->ngroups = ngroups;
    int64_t ncap = 2 * (ngroups + 1);
    m->caps = (int64_t*)re_alloc(sizeof(int64_t) * (size_t)ncap);
    memcpy(m->caps, caps, sizeof(int64_t) * (size_t)ncap);
    names_copy(&m->names, &m->nnames, names, nnames);
    return m;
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

int64_t pa_re_compile(PyAdamasStr* pat, int64_t flags) {
    PyAdamasRegex* r = (PyAdamasRegex*)rc_alloc(sizeof(PyAdamasRegex), regex_dtor, NULL, PYADAMAS_RC_OBJ_REGEX);
    r->pat = NULL;
    const char* err = NULL;
    if (!prog_build(&r->prog, (const unsigned char*)pat->data, (int)pat->len, (int)flags, &err)) {
        prog_free(&r->prog);
        pa_raise_c("ValueError", err ? err : "bad pattern");
    }
    r->pat = pat;
    pa_rc_inc(pat);
    return (int64_t)r;
}

int64_t pa_re_pattern_groups(PyAdamasRegex* re) { return re ? re->prog.ngroups : 0; }

int64_t pa_re_pattern_flags(PyAdamasRegex* re) { return re ? re->prog.flags : 0; }

int64_t pa_re_pattern_str(PyAdamasRegex* re) {
    if (!re || !re->pat) return (int64_t)str_new("", 0);
    pa_rc_inc(re->pat);
    return (int64_t)re->pat;
}

int64_t pa_re_search_str(PyAdamasStr* pat, PyAdamasStr* text, int64_t flags, int64_t mode) {
    const char* err = NULL;
    int lease = -1;
    ReProg* g = re_prog_acquire((const unsigned char*)pat->data, (int)pat->len, flags, &err,
                                &lease);
    if (!g) pa_raise_c("ValueError", err ? err : "bad pattern");
    int64_t ncap = 2 * (int64_t)(g->ngroups + 1);
    int64_t stackcaps[RE_CAPS_STACK];
    int64_t* caps = caps_take(ncap, stackcaps);
    int ok = find_from(g, text, 0, (int)mode, caps, 0);
    PyAdamasMatch* m = ok ? match_new(text, g->ngroups, caps, g->names, g->nnames) : NULL;
    caps_drop(caps, stackcaps);
    re_prog_release(g, lease);
    return (int64_t)m;
}

int64_t pa_re_search(PyAdamasRegex* re, PyAdamasStr* text, int64_t mode) {
    if (!re) pa_raise_c("AttributeError", "NoneType has no regex method");
    int64_t ncap = 2 * (int64_t)(re->prog.ngroups + 1);
    int64_t stackcaps[RE_CAPS_STACK];
    int64_t* caps = caps_take(ncap, stackcaps);
    int ok = find_from(&re->prog, text, 0, (int)mode, caps, 0);
    PyAdamasMatch* m = ok ? match_new(text, re->prog.ngroups, caps, re->prog.names,
                                  re->prog.nnames)
                      : NULL;
    caps_drop(caps, stackcaps);
    return (int64_t)m;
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

int64_t pa_re_lastindex(PyAdamasMatch* m) {
    if (!m) return 0;
    int64_t last = 0;
    for (int64_t i = 1; i <= m->ngroups; ++i)
        if (m->caps[2 * i] >= 0) last = i;
    return last;
}

int64_t pa_re_lastgroup(PyAdamasMatch* m) {
    int64_t idx = pa_re_lastindex(m);
    if (!m || idx <= 0) return (int64_t)str_new("", 0);
    for (int i = 0; i < m->nnames; ++i) {
        if (m->names[i].group == idx)
            return (int64_t)str_new(m->names[i].name, (int64_t)strlen(m->names[i].name));
    }
    return (int64_t)str_new("", 0);
}

int64_t pa_re_start(PyAdamasMatch* m, int64_t n) { return group_start(m, n); }
int64_t pa_re_end(PyAdamasMatch* m, int64_t n) { return group_end(m, n); }

int64_t pa_re_span(PyAdamasMatch* m, int64_t n) {
    PyAdamasList* out = pa_list_new(0, 0);
    pa_list_append(out, group_start(m, n), 2);
    pa_list_append(out, group_end(m, n), 2);
    return (int64_t)out;
}

typedef struct {
    char* p;
    size_t n, cap;
} ReBuf;

static void buf_add(ReBuf* b, const char* p, size_t n) {
    if (b->n + n + 1 > b->cap) {
        size_t cap = b->cap ? b->cap * 2 : 128;
        while (cap < b->n + n + 1) cap *= 2;
        b->p = (char*)re_realloc(b->p, cap);
        b->cap = cap;
    }
    memcpy(b->p + b->n, p, n);
    b->n += n;
    b->p[b->n] = 0;
}

static void buf_ch(ReBuf* b, char c) { buf_add(b, &c, 1); }

static int64_t re_skip_char(PyAdamasStr* text, int64_t pos, ReBuf* out) {
    if (pos >= text->len) return pos + 1;
    int64_t n = re_utf8_step((const unsigned char*)text->data, pos, text->len);
    if (out) buf_add(out, text->data + pos, (size_t)n);
    return pos + n;
}

static int find_next(ReProg* g, PyAdamasStr* text, int64_t from, int64_t* caps,
                     int must_advance) {
    return find_from(g, text, from, 0, caps, must_advance);
}

static PyAdamasList* finditer_impl(ReProg* g, PyAdamasStr* text) {
    PyAdamasList* out = pa_list_new(0, 1);
    pa_gc_pin(out);
    int64_t ncap = 2 * (int64_t)(g->ngroups + 1);
    int64_t stackcaps[RE_CAPS_STACK];
    int64_t* caps = caps_take(ncap, stackcaps);
    int64_t pos = 0;
    int adv = 0;
    while (pos <= text->len && find_next(g, text, pos, caps, adv)) {
        pa_list_append(out, (int64_t)match_new(text, g->ngroups, caps, g->names, g->nnames), 2);
        /* On empty match, retry same pos with must_advance (CPython 3.7+). */
        adv = caps[1] == caps[0];
        pos = caps[1];
    }
    pa_gc_unpin(out);
    caps_drop(caps, stackcaps);
    return out;
}

int64_t pa_re_finditer(PyAdamasRegex* re, PyAdamasStr* text) {
    if (!re) pa_raise_c("AttributeError", "NoneType has no regex method");
    return (int64_t)finditer_impl(&re->prog, text);
}

int64_t pa_re_finditer_str(PyAdamasStr* pat, PyAdamasStr* text, int64_t flags) {
    const char* err = NULL;
    int lease = -1;
    ReProg* g = re_prog_acquire((const unsigned char*)pat->data, (int)pat->len, flags, &err,
                                &lease);
    if (!g) pa_raise_c("ValueError", err ? err : "bad pattern");
    PyAdamasList* out = finditer_impl(g, text);
    re_prog_release(g, lease);
    return (int64_t)out;
}

static void findall_push(PyAdamasList* out, PyAdamasStr* text, int64_t ngroups, const int64_t* caps) {
    int64_t a = caps[0], b = caps[1];
    if (ngroups == 1) {
        if (caps[2] >= 0 && caps[3] >= caps[2]) {
            a = caps[2];
            b = caps[3];
        } else {
            a = b = caps[0];
        }
    }
    pa_list_append(out, (int64_t)str_new(text->data + a, b - a), 2);
}

static void findall_push_tuple(PyAdamasList* out, PyAdamasStr* text, int64_t ngroups,
                               const int64_t* caps) {
    PyAdamasList* t = pa_list_new(ngroups, 1);
    pa_gc_pin(t);
    for (int64_t gi = 1; gi <= ngroups; ++gi) {
        int64_t ga = caps[2 * gi], gb = caps[2 * gi + 1];
        PyAdamasStr* gs = (ga >= 0 && gb >= ga) ? str_new(text->data + ga, gb - ga)
                                               : str_new("", 0);
        pa_list_append(t, (int64_t)gs, 1);
    }
    pa_gc_unpin(t);
    pa_list_append(out, (int64_t)t, 2);
}

int64_t pa_re_findall_str(PyAdamasStr* pat, PyAdamasStr* text, int64_t flags) {
    const char* err = NULL;
    int lease = -1;
    ReProg* g = re_prog_acquire((const unsigned char*)pat->data, (int)pat->len, flags, &err,
                                &lease);
    if (!g) pa_raise_c("ValueError", err ? err : "bad pattern");
    PyAdamasList* out = pa_list_new(0, 1);
    pa_gc_pin(out);
    int64_t ncap = 2 * (int64_t)(g->ngroups + 1);
    int64_t stackcaps[RE_CAPS_STACK];
    int64_t* caps = caps_take(ncap, stackcaps);
    int64_t pos = 0;
    int adv = 0;
    while (pos <= text->len && find_next(g, text, pos, caps, adv)) {
        findall_push(out, text, g->ngroups, caps);
        adv = caps[1] == caps[0];
        pos = caps[1];
    }
    pa_gc_unpin(out);
    caps_drop(caps, stackcaps);
    re_prog_release(g, lease);
    return (int64_t)out;
}

int64_t pa_re_findall_groups_str(PyAdamasStr* pat, PyAdamasStr* text, int64_t flags) {
    const char* err = NULL;
    int lease = -1;
    ReProg* g = re_prog_acquire((const unsigned char*)pat->data, (int)pat->len, flags, &err,
                                &lease);
    if (!g) pa_raise_c("ValueError", err ? err : "bad pattern");
    PyAdamasList* out = pa_list_new(0, 1);
    pa_gc_pin(out);
    int64_t ncap = 2 * (int64_t)(g->ngroups + 1);
    int64_t stackcaps[RE_CAPS_STACK];
    int64_t* caps = caps_take(ncap, stackcaps);
    int64_t pos = 0;
    int adv = 0;
    while (pos <= text->len && find_next(g, text, pos, caps, adv)) {
        findall_push_tuple(out, text, g->ngroups, caps);
        adv = caps[1] == caps[0];
        pos = caps[1];
    }
    pa_gc_unpin(out);
    caps_drop(caps, stackcaps);
    re_prog_release(g, lease);
    return (int64_t)out;
}

int64_t pa_re_findall(PyAdamasRegex* re, PyAdamasStr* text) {
    if (!re) pa_raise_c("AttributeError", "NoneType has no regex method");
    PyAdamasList* out = pa_list_new(0, 1);
    pa_gc_pin(out);
    int64_t ncap = 2 * (int64_t)(re->prog.ngroups + 1);
    int64_t stackcaps[RE_CAPS_STACK];
    int64_t* caps = caps_take(ncap, stackcaps);
    int64_t pos = 0;
    int adv = 0;
    while (pos <= text->len && find_next(&re->prog, text, pos, caps, adv)) {
        findall_push(out, text, re->prog.ngroups, caps);
        adv = caps[1] == caps[0];
        pos = caps[1];
    }
    pa_gc_unpin(out);
    caps_drop(caps, stackcaps);
    return (int64_t)out;
}

static int64_t group_index_by_name(PyAdamasMatch* m, const char* s, int64_t len) {
    if (!m) return -1;
    for (int i = 0; i < m->nnames; ++i) {
        if ((int64_t)strlen(m->names[i].name) == len &&
            memcmp(m->names[i].name, s, (size_t)len) == 0)
            return m->names[i].group;
    }
    return -1;
}

static void add_repl(ReBuf* b, const char* r, int64_t rlen, PyAdamasMatch* m) {
    for (int64_t i = 0; i < rlen; ++i) {
        char c = r[i];
        if (c == '\\' && i + 1 < rlen) {
            char d = r[i + 1];
            if (d >= '0' && d <= '9') {
                PyAdamasStr* s = group_str(m, d - '0');
                buf_add(b, s->data, (size_t)s->len);
                pa_rc_dec(s);
                i++;
                continue;
            }
            // \g<name> / \g<1> / \g<0>
            if (d == 'g' && i + 2 < rlen && r[i + 2] == '<') {
                int64_t j = i + 3, ns = i + 3;
                while (j < rlen && r[j] != '>') j++;
                if (j < rlen && j > ns) {
                    int digits = 1;
                    for (int64_t k = ns; k < j; ++k)
                        if (r[k] < '0' || r[k] > '9') {
                            digits = 0;
                            break;
                        }
                    int64_t gi = -1;
                    if (digits) {
                        for (int64_t k = ns; k < j; ++k) {
                            if (gi < 0) gi = 0;
                            gi = gi * 10 + (r[k] - '0');
                        }
                    } else {
                        gi = group_index_by_name(m, r + ns, j - ns);
                    }
                    if (gi >= 0) {
                        PyAdamasStr* s = group_str(m, gi);
                        buf_add(b, s->data, (size_t)s->len);
                        pa_rc_dec(s);
                        i = j;
                        continue;
                    }
                }
            }
            if (d == '\\') {
                buf_ch(b, '\\');
                i++;
                continue;
            }
        }
        buf_ch(b, c);
    }
}

int64_t pa_re_expand(PyAdamasMatch* m, PyAdamasStr* tmpl) {
    ReBuf b = {NULL, 0, 0};
    add_repl(&b, tmpl->data, tmpl->len, m);
    PyAdamasStr* out = str_new(b.p ? b.p : "", (int64_t)b.n);
    free(b.p);
    return (int64_t)out;
}

int64_t pa_re_sub_str(PyAdamasStr* pat, PyAdamasStr* repl, PyAdamasStr* text, int64_t count,
                        int64_t flags) {
    const char* err = NULL;
    int lease = -1;
    ReProg* g = re_prog_acquire((const unsigned char*)pat->data, (int)pat->len, flags, &err,
                                &lease);
    if (!g) pa_raise_c("ValueError", err ? err : "bad pattern");
    int64_t ncap = 2 * (int64_t)(g->ngroups + 1);
    int64_t stackcaps[RE_CAPS_STACK];
    int64_t* caps = caps_take(ncap, stackcaps);
    ReBuf b = {NULL, 0, 0};
    int64_t pos = 0, done = 0;
    while (pos <= text->len && (count <= 0 || done < count) && find_next(g, text, pos, caps, 0)) {
        buf_add(&b, text->data + pos, (size_t)(caps[0] - pos));
        PyAdamasMatch tmp;
        memset(&tmp, 0, sizeof tmp);
        tmp.text = text;
        tmp.ngroups = g->ngroups;
        tmp.caps = caps;
        tmp.names = g->names;
        tmp.nnames = g->nnames;
        add_repl(&b, repl->data, repl->len, &tmp);
        done++;
        if (caps[1] == caps[0]) {
            pos = re_skip_char(text, caps[1], &b);
        } else {
            pos = caps[1];
        }
    }
    if (pos < text->len) buf_add(&b, text->data + pos, (size_t)(text->len - pos));
    PyAdamasStr* out = str_new(b.p ? b.p : "", (int64_t)b.n);
    free(b.p);
    caps_drop(caps, stackcaps);
    re_prog_release(g, lease);
    return (int64_t)out;
}

int64_t pa_re_sub(PyAdamasRegex* re, PyAdamasStr* repl, PyAdamasStr* text, int64_t count) {
    if (!re) pa_raise_c("AttributeError", "NoneType has no regex method");
    int64_t ncap = 2 * (int64_t)(re->prog.ngroups + 1);
    int64_t stackcaps[RE_CAPS_STACK];
    int64_t* caps = caps_take(ncap, stackcaps);
    ReBuf b = {NULL, 0, 0};
    int64_t pos = 0, done = 0;
    while (pos <= text->len && (count <= 0 || done < count) &&
           find_next(&re->prog, text, pos, caps, 0)) {
        buf_add(&b, text->data + pos, (size_t)(caps[0] - pos));
        PyAdamasMatch tmp;
        memset(&tmp, 0, sizeof tmp);
        tmp.text = text;
        tmp.ngroups = re->prog.ngroups;
        tmp.caps = caps;
        tmp.names = re->prog.names;
        tmp.nnames = re->prog.nnames;
        add_repl(&b, repl->data, repl->len, &tmp);
        done++;
        if (caps[1] == caps[0]) {
            pos = re_skip_char(text, caps[1], &b);
        } else {
            pos = caps[1];
        }
    }
    if (pos < text->len) buf_add(&b, text->data + pos, (size_t)(text->len - pos));
    PyAdamasStr* out = str_new(b.p ? b.p : "", (int64_t)b.n);
    free(b.p);
    caps_drop(caps, stackcaps);
    return (int64_t)out;
}

int64_t pa_re_subn_str(PyAdamasStr* pat, PyAdamasStr* repl, PyAdamasStr* text, int64_t count,
                         int64_t flags) {
    const char* err = NULL;
    int lease = -1;
    ReProg* g = re_prog_acquire((const unsigned char*)pat->data, (int)pat->len, flags, &err,
                                &lease);
    if (!g) pa_raise_c("ValueError", err ? err : "bad pattern");
    int64_t ncap = 2 * (int64_t)(g->ngroups + 1);
    int64_t stackcaps[RE_CAPS_STACK];
    int64_t* caps = caps_take(ncap, stackcaps);
    ReBuf b = {NULL, 0, 0};
    int64_t pos = 0, done = 0;
    while (pos <= text->len && (count <= 0 || done < count) && find_next(g, text, pos, caps, 0)) {
        buf_add(&b, text->data + pos, (size_t)(caps[0] - pos));
        PyAdamasMatch tmp;
        memset(&tmp, 0, sizeof tmp);
        tmp.text = text;
        tmp.ngroups = g->ngroups;
        tmp.caps = caps;
        tmp.names = g->names;
        tmp.nnames = g->nnames;
        add_repl(&b, repl->data, repl->len, &tmp);
        done++;
        if (caps[1] == caps[0]) {
            pos = re_skip_char(text, caps[1], &b);
        } else {
            pos = caps[1];
        }
    }
    if (pos < text->len) buf_add(&b, text->data + pos, (size_t)(text->len - pos));
    PyAdamasStr* out = str_new(b.p ? b.p : "", (int64_t)b.n);
    free(b.p);
    caps_drop(caps, stackcaps);
    re_prog_release(g, lease);
    return (int64_t)pa_tuple_new_filled(2, 2, (int64_t)(uintptr_t)out, done, 0, 0);
}

int64_t pa_re_subn(PyAdamasRegex* re, PyAdamasStr* repl, PyAdamasStr* text, int64_t count) {
    if (!re) pa_raise_c("AttributeError", "NoneType has no regex method");
    int64_t ncap = 2 * (int64_t)(re->prog.ngroups + 1);
    int64_t stackcaps[RE_CAPS_STACK];
    int64_t* caps = caps_take(ncap, stackcaps);
    ReBuf b = {NULL, 0, 0};
    int64_t pos = 0, done = 0;
    while (pos <= text->len && (count <= 0 || done < count) &&
           find_next(&re->prog, text, pos, caps, 0)) {
        buf_add(&b, text->data + pos, (size_t)(caps[0] - pos));
        PyAdamasMatch tmp;
        memset(&tmp, 0, sizeof tmp);
        tmp.text = text;
        tmp.ngroups = re->prog.ngroups;
        tmp.caps = caps;
        tmp.names = re->prog.names;
        tmp.nnames = re->prog.nnames;
        add_repl(&b, repl->data, repl->len, &tmp);
        done++;
        if (caps[1] == caps[0]) {
            pos = re_skip_char(text, caps[1], &b);
        } else {
            pos = caps[1];
        }
    }
    if (pos < text->len) buf_add(&b, text->data + pos, (size_t)(text->len - pos));
    PyAdamasStr* out = str_new(b.p ? b.p : "", (int64_t)b.n);
    free(b.p);
    caps_drop(caps, stackcaps);
    return (int64_t)pa_tuple_new_filled(2, 2, (int64_t)(uintptr_t)out, done, 0, 0);
}
int64_t pa_re_sub_fn(PyAdamasRegex* re, int64_t closure, PyAdamasStr* text, int64_t count) {
    if (!re) pa_raise_c("AttributeError", "NoneType has no regex method");
    ReProg* g = &re->prog;
    int64_t ncap = 2 * (int64_t)(g->ngroups + 1);
    int64_t stackcaps[RE_CAPS_STACK];
    int64_t* caps = caps_take(ncap, stackcaps);
    ReBuf b = {NULL, 0, 0};
    int64_t pos = 0, done = 0;
    while (pos <= text->len && (count <= 0 || done < count) && find_next(g, text, pos, caps, 0)) {
        buf_add(&b, text->data + pos, (size_t)(caps[0] - pos));
        PyAdamasMatch* m = match_new(text, g->ngroups, caps, g->names, g->nnames);
        pa_gc_pin(m);
        PyAdamasStr* r = (PyAdamasStr*)pa_call1((void*)closure, (int64_t)(uintptr_t)m);
        pa_gc_unpin(m);
        if (r) {
            buf_add(&b, r->data, (size_t)r->len);
            pa_rc_dec(r);
        }
        pa_rc_dec(m);
        done++;
        if (caps[1] == caps[0]) {
            pos = re_skip_char(text, caps[1], &b);
        } else {
            pos = caps[1];
        }
    }
    if (pos < text->len) buf_add(&b, text->data + pos, (size_t)(text->len - pos));
    PyAdamasStr* out = str_new(b.p ? b.p : "", (int64_t)b.n);
    free(b.p);
    caps_drop(caps, stackcaps);
    return (int64_t)out;
}

int64_t pa_re_split_str(PyAdamasStr* pat, PyAdamasStr* text, int64_t maxsplit, int64_t flags) {
    const char* err = NULL;
    int lease = -1;
    ReProg* g = re_prog_acquire((const unsigned char*)pat->data, (int)pat->len, flags, &err,
                                &lease);
    if (!g) pa_raise_c("ValueError", err ? err : "bad pattern");
    int64_t ncap = 2 * (int64_t)(g->ngroups + 1);
    int64_t stackcaps[RE_CAPS_STACK];
    int64_t* caps = caps_take(ncap, stackcaps);
    PyAdamasList* out = pa_list_new(0, 1);
    pa_gc_pin(out);
    int64_t pos = 0, last = 0, done = 0;
    while (pos <= text->len && (maxsplit <= 0 || done < maxsplit) &&
           find_next(g, text, pos, caps, 0)) {
        PyAdamasStr* s = str_new(text->data + last, caps[0] - last);
        pa_list_append(out, (int64_t)s, 2);
        for (int64_t gi = 1; gi <= g->ngroups; ++gi) {
            int64_t a = caps[2 * gi], b = caps[2 * gi + 1];
            pa_list_append(out, (int64_t)(a >= 0 && b >= a
                                                ? str_new(text->data + a, b - a)
                                                : str_new("", 0)), 2);
        }
        done++;
        last = caps[1];
        if (caps[1] == caps[0]) {
            pos = re_skip_char(text, caps[1], NULL);
        } else {
            pos = caps[1];
        }
    }
    PyAdamasStr* tail = str_new(text->data + last, text->len - last);
    pa_list_append(out, (int64_t)tail, 2);
    pa_gc_unpin(out);
    caps_drop(caps, stackcaps);
    re_prog_release(g, lease);
    return (int64_t)out;
}

int64_t pa_re_split(PyAdamasRegex* re, PyAdamasStr* text, int64_t maxsplit) {
    if (!re) pa_raise_c("AttributeError", "NoneType has no regex method");
    int64_t ncap = 2 * (int64_t)(re->prog.ngroups + 1);
    int64_t stackcaps[RE_CAPS_STACK];
    int64_t* caps = caps_take(ncap, stackcaps);
    PyAdamasList* out = pa_list_new(0, 1);
    pa_gc_pin(out);
    int64_t pos = 0, last = 0, done = 0;
    while (pos <= text->len && (maxsplit <= 0 || done < maxsplit) &&
           find_next(&re->prog, text, pos, caps, 0)) {
        PyAdamasStr* s = str_new(text->data + last, caps[0] - last);
        pa_list_append(out, (int64_t)s, 2);
        for (int64_t gi = 1; gi <= re->prog.ngroups; ++gi) {
            int64_t a = caps[2 * gi], b = caps[2 * gi + 1];
            pa_list_append(out, (int64_t)(a >= 0 && b >= a
                                                ? str_new(text->data + a, b - a)
                                                : str_new("", 0)), 2);
        }
        done++;
        last = caps[1];
        if (caps[1] == caps[0]) {
            pos = re_skip_char(text, caps[1], NULL);
        } else {
            pos = caps[1];
        }
    }
    PyAdamasStr* tail = str_new(text->data + last, text->len - last);
    pa_list_append(out, (int64_t)tail, 2);
    pa_gc_unpin(out);
    caps_drop(caps, stackcaps);
    return (int64_t)out;
}

int64_t pa_re_escape(PyAdamasStr* s) {
    static const char specials[] = "\\^$.*+?{}[]|()-#&~ \t\n\r\v\f";
    ReBuf b = {NULL, 0, 0};
    for (int64_t i = 0; i < s->len; ++i) {
        char c = s->data[i];
        if (c && strchr(specials, c)) buf_ch(&b, '\\');
        buf_ch(&b, c);
    }
    PyAdamasStr* out = str_new(b.p ? b.p : "", (int64_t)b.n);
    free(b.p);
    return (int64_t)out;
}

/* No-op: compiled patterns live in the small pinned LRU cache above. */
void pa_re_purge(void) {}
