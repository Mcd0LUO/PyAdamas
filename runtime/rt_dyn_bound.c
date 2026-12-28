// Bound method ABI: unpack the closure and adapt arguments and return values.
#include "rt_dyn_internal.h"

#include <string.h>

typedef int64_t (*PaDynBoundFn1)(int64_t);
typedef int64_t (*PaDynBoundFn2)(int64_t, int64_t);
typedef int64_t (*PaDynBoundFn3)(int64_t, int64_t, int64_t);
typedef int64_t (*PaDynBoundFn4)(int64_t, int64_t, int64_t, int64_t);
typedef int64_t (*PaDynBoundFn5)(int64_t, int64_t, int64_t, int64_t, int64_t);
typedef int64_t (*PaDynBoundFn6)(int64_t, int64_t, int64_t, int64_t, int64_t, int64_t);

static int64_t dyn_boundm_dispatch(int64_t impl, int64_t self, int64_t argc,
                                   int64_t a0, int64_t a1, int64_t a2, int64_t a3,
                                   int64_t a4) {
    switch (argc) {
        case 0: return ((PaDynBoundFn1)(uintptr_t)impl)(self);
        case 1: return ((PaDynBoundFn2)(uintptr_t)impl)(self, a0);
        case 2: return ((PaDynBoundFn3)(uintptr_t)impl)(self, a0, a1);
        case 3: return ((PaDynBoundFn4)(uintptr_t)impl)(self, a0, a1, a2);
        case 4: return ((PaDynBoundFn5)(uintptr_t)impl)(self, a0, a1, a2, a3);
        default: return ((PaDynBoundFn6)(uintptr_t)impl)(self, a0, a1, a2, a3, a4);
    }
}

// Naked trampoline forwards %r10 (closure env) before any prologue clobbers it
// (e.g. -mstackrealign under ASan).
__attribute__((naked)) int64_t pa_dyn_boundm_tramp(int64_t, int64_t, int64_t, int64_t,
                                                   int64_t, int64_t) {
#if defined(_WIN32)
    /* MS x64: a0..a3 in rcx/rdx/r8/r9, a4 at entry 40(%rsp), env in %r10.
       Allocate 56B so rsp becomes 16B-aligned and pass (a4, env) at 32/40(%rsp). */
    __asm__ __volatile__(
        "subq $56, %rsp\n\t"
        "movq 96(%rsp), %rax\n\t"
        "movq %rax, 32(%rsp)\n\t"
        "movq %r10, 40(%rsp)\n\t"
        "call pa_dyn_boundm_body\n\t"
        "addq $56, %rsp\n\t"
        "ret\n\t");
#else
    __asm__ __volatile__("movq %r10, %r9");
    __asm__ __volatile__("jmp pa_dyn_boundm_body");
#endif
}

__attribute__((used)) static int64_t pa_dyn_boundm_body(int64_t a0, int64_t a1, int64_t a2, int64_t a3,
                                  int64_t a4, uintptr_t env) {
    if (!env) dyn_fail("TypeError", "bound method value: missing closure environment");
    int64_t* clos = (int64_t*)env;
    PyAdamasList* self_cell = (PyAdamasList*)(uintptr_t)clos[2];
    PyAdamasList* meta = (PyAdamasList*)(uintptr_t)clos[3];
    const int64_t self = self_cell->data[0];
    const int64_t impl = meta->data[0];
    const int64_t argc = meta->data[1];
    const int64_t mflags = meta->data[2];
    // Consume and clear TLS call-site representation flags so nested calls never inherit them.
    const int64_t want_f64 = pa_dyn_ret_f64;
    if (want_f64) pa_dyn_ret_f64 = 0;
    const int64_t boxret = pa_dyn_boxret;
    if (boxret) pa_dyn_boxret = 0;
    const int64_t argbox = pa_dyn_argbox;
    if (argbox) pa_dyn_argbox = 0;
    int64_t args[5] = {a0, a1, a2, a3, a4};
    int64_t boxes[5];
    int nbox = 0;
    if (!boxret && !want_f64) {
        // Typed indirect calls pass raw double bits; box them per argmask for .Ldynw.
        int64_t argmask = (mflags >> 8) & 0x1F;
        for (int j = 0; j < 5; ++j) {
            if (!((argmask >> j) & 1)) continue;
            int64_t bits = args[j];
            double d;
            memcpy(&d, &bits, sizeof d);
            int64_t box = pa_any_from_f64(d);
            boxes[nbox++] = box;
            args[j] = box;
        }
    }
    int64_t r = dyn_boundm_dispatch(impl, self, argc, args[0], args[1], args[2], args[3],
                                    args[4]);
    for (int j = 0; j < nbox; ++j) pa_rc_dec_unknown(boxes[j]);
    if (want_f64 || (!boxret && (mflags & 2))) {
        double d = pa_any_to_f64(r);
        pa_rc_dec_unknown(r);
        int64_t bits;
        memcpy(&bits, &d, sizeof bits);
        return bits;
    }
    return r;
}
