#ifndef PA_RT_VTHREAD_SWITCH_H
#define PA_RT_VTHREAD_SWITCH_H

#include <stdint.h>

#if defined(_WIN32)
/* Win64 offsets: 0 sp / 8 rbx / 16 rbp / 24 rdi / 32 rsi / 40 r12 / 48 r13 /
   56 r14 / 64 r15 / 72 rip / 80 rcx / 88..247 xmm6..xmm15 (movups). */
typedef struct {
    uintptr_t sp, rbx, rbp, rdi, rsi, r12, r13, r14, r15, rip, rcx;
    unsigned char xmm[160];
} PaVtCtx;
#else
/* Offsets match pa_vt_swap: 0 sp / 8 rbx / 16 rbp / 24 r12 / 32 r13 / 40 r14 /
   48 r15 / 56 rip / 64 rdi. rdi only carries VT* on initial trampoline entry. */
typedef struct {
    uintptr_t sp, rbx, rbp, r12, r13, r14, r15, rip, rdi;
} PaVtCtx;
#endif

struct PaVt;
void pa_vt_swap(PaVtCtx* from, PaVtCtx* to);
void pa_vt_body_invoke(struct PaVt* vt);
void pa_vt_invoke_inner(struct PaVt* vt);
void pa_vt_exc_landing(void* unwound);

#endif
