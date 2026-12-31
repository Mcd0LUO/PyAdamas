#include <stdint.h>
/* structabi.c -- by-value struct ABI test helper symbols
 *
 * pair   16 bytes: two SSE chunks (xmm arguments/returns)
 * triple 24 bytes: MEMORY class, arguments on the stack, return via a hidden pointer (rdi)
 */
struct pair {
    double a;
    double b;
};

struct triple {
    int64_t a;
    int64_t b;
    int64_t c;
};

struct pair pair_add(struct pair p, struct pair q) {
    struct pair r;
    r.a = p.a + q.a;
    r.b = p.b + q.b;
    return r;
}

struct triple triple_sum(struct triple p) {
    struct triple r;
    r.a = p.a + 1;
    r.b = p.b + 2;
    r.c = p.c + 3;
    return r;
}

/* Mutating by-value parameters must only touch the callee's copy (Win64 byref ABI). */
struct pair pair_bump(struct pair p) {
    p.a += 10.0;
    p.b += 20.0;
    return p;
}

struct triple triple_bump(struct triple p) {
    p.a += 10;
    p.b += 20;
    p.c += 30;
    return p;
}

/* Scalar + MEMORY struct + scalar: verifies the hidden pointer and register shift. */
int64_t triple_mix(int64_t x, struct triple p, int64_t y) {
    return x + p.a + p.b + p.c + y;
}

/* extern variable width test. */
int64_t cvar_i = INT64_C(1234567890123);
unsigned cvar_u = 4294967295u;
double cvar_f = 2.5;
_Bool cvar_b = 1;

/* 4-byte pointer dereference: sign/zero extension. */

int32_t *ptr_i32(void) {
    static int32_t v[2] = {-5, 7};
    return v;
}

uint32_t *ptr_u32(void) {
    static uint32_t v[2] = {4000000000u, 1u};
    return v;
}

/* Callback: C only receives a function address, which the generated trampoline forwards to the PyAdamas closure. */
int64_t cb_apply(int64_t a, int64_t b, int64_t (*fn)(int64_t, int64_t)) {
    return fn(a, b);
}

double cb_apply_f(double x, double (*fn)(double)) {
    return fn(x);
}

int cb_apply_i32(int a, int b, int (*fn)(int, int)) {
    return fn(a, b);
}

int64_t cb_fold(int n, int64_t (*fn)(int64_t, int64_t), int64_t init) {
    int64_t acc = init;
    for (int i = 0; i < n; ++i) acc = fn(acc, i);
    return acc;
}

_Bool cb_apply_b(_Bool x, _Bool (*fn)(_Bool)) {
    return fn(x);
}
