/* Register-ABI closure call trampolines for functools.reduce.
   pa_functools_reduce and pa_functools_reduce_f live in runtime/selfhost/functools_mod.py. */
#include "rt_internal.h"

/* Map C ABI args (closure in rdi/rcx, ints in rsi/rdx or rdx/r8) to body ABI (closure in r10). */
#if defined(_WIN32)
__asm__(
    ".text\n"
    ".globl pa_call2\n"
    PA_TYPE_FUNC(pa_call2)
    "pa_call2:\n"
    "\tmovq %rcx, %r10\n"
    "\tmovq (%rcx), %r11\n"
    "\tmovq %rdx, %rcx\n"
    "\tmovq %r8, %rdx\n"
    "\tjmp *%r11\n"
    PA_SIZE_FUNC(pa_call2));
__asm__(
    ".text\n"
    ".globl pa_call2_f\n"
    PA_TYPE_FUNC(pa_call2_f)
    "pa_call2_f:\n"
    "\tsubq $8, %rsp\n"
    "\tmovq %rcx, %r10\n"
    "\tmovq (%rcx), %r11\n"
    "\tmovq %xmm1, %rcx\n"
    "\tmovq %xmm2, %rdx\n"
    "\txorl %eax, %eax\n"
    "\tcall *%r11\n"
    "\tmovq %rax, %xmm0\n"
    "\taddq $8, %rsp\n"
    "\tret\n"
    PA_SIZE_FUNC(pa_call2_f));
__asm__(
    ".text\n"
    ".globl pa_call_fn2\n"
    PA_TYPE_FUNC(pa_call_fn2)
    "pa_call_fn2:\n"
    "\tmovq %rcx, %r11\n"
    "\tmovq %rdx, %rcx\n"
    "\tmovq %r8, %rdx\n"
    "\tjmp *%r11\n"
    PA_SIZE_FUNC(pa_call_fn2));
__asm__(
    ".text\n"
    ".globl pa_call_fn1\n"
    PA_TYPE_FUNC(pa_call_fn1)
    "pa_call_fn1:\n"
    "\tmovq %rcx, %r11\n"
    "\tmovq %rdx, %rcx\n"
    "\tjmp *%r11\n"
    PA_SIZE_FUNC(pa_call_fn1));
__asm__(
    ".text\n"
    ".globl pa_call_fn3\n"
    PA_TYPE_FUNC(pa_call_fn3)
    "pa_call_fn3:\n"
    "\tmovq %rcx, %r11\n"
    "\tmovq %rdx, %rcx\n"
    "\tmovq %r8, %rdx\n"
    "\tmovq %r9, %r8\n"
    "\tjmp *%r11\n"
    PA_SIZE_FUNC(pa_call_fn3));
#else
__asm__(
    ".text\n"
    ".globl pa_call2\n"
    PA_TYPE_FUNC(pa_call2)
    "pa_call2:\n"
    "\tmovq %rdi, %r10\n"
    "\tmovq (%rdi), %r11\n"
    "\tmovq %rsi, %rdi\n"
    "\tmovq %rdx, %rsi\n"
    "\txorl %eax, %eax\n"
    "\tjmp *%r11\n"
    PA_SIZE_FUNC(pa_call2));
__asm__(
    ".text\n"
    ".globl pa_call2_f\n"
    PA_TYPE_FUNC(pa_call2_f)
    "pa_call2_f:\n"
    "\tsubq $8, %rsp\n"
    "\tmovq %rdi, %r10\n"
    "\tmovq (%rdi), %r11\n"
    "\tmovq %xmm0, %rdi\n"
    "\tmovq %xmm1, %rsi\n"
    "\txorl %eax, %eax\n"
    "\tcall *%r11\n"
    "\tmovq %rax, %xmm0\n"
    "\taddq $8, %rsp\n"
    "\tret\n"
    PA_SIZE_FUNC(pa_call2_f));
__asm__(
    ".text\n"
    ".globl pa_call_fn2\n"
    PA_TYPE_FUNC(pa_call_fn2)
    "pa_call_fn2:\n"
    "\tmovq %rdi, %r11\n"
    "\tmovq %rsi, %rdi\n"
    "\tmovq %rdx, %rsi\n"
    "\tjmp *%r11\n"
    PA_SIZE_FUNC(pa_call_fn2));
__asm__(
    ".text\n"
    ".globl pa_call_fn1\n"
    PA_TYPE_FUNC(pa_call_fn1)
    "pa_call_fn1:\n"
    "\tmovq %rdi, %r11\n"
    "\tmovq %rsi, %rdi\n"
    "\tjmp *%r11\n"
    PA_SIZE_FUNC(pa_call_fn1));
__asm__(
    ".text\n"
    ".globl pa_call_fn3\n"
    PA_TYPE_FUNC(pa_call_fn3)
    "pa_call_fn3:\n"
    "\tmovq %rdi, %r11\n"
    "\tmovq %rsi, %rdi\n"
    "\tmovq %rdx, %rsi\n"
    "\tmovq %rcx, %rdx\n"
    "\tjmp *%r11\n"
    PA_SIZE_FUNC(pa_call_fn3));
#endif
