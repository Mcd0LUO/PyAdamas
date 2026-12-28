/* x86-64 context switch and first-entry trampoline. No scheduler state lives here. */
#include "rt_internal.h"
#include "rt_vthread_switch.h"
#include <stddef.h>

/* The assembly uses fixed byte offsets, not compiler-generated field accesses. */
#define VT_OFFSET(field, n) _Static_assert(offsetof(PaVtCtx, field) == (n), "PaVtCtx offset: " #field)
VT_OFFSET(sp, 0);
VT_OFFSET(rbx, 8);
VT_OFFSET(rbp, 16);
#if defined(_WIN32)
VT_OFFSET(rdi, 24);
VT_OFFSET(rsi, 32);
VT_OFFSET(r12, 40);
VT_OFFSET(r13, 48);
VT_OFFSET(r14, 56);
VT_OFFSET(r15, 64);
VT_OFFSET(rip, 72);
VT_OFFSET(rcx, 80);
VT_OFFSET(xmm, 88);
_Static_assert(sizeof(PaVtCtx) == 248, "Win64 context must include xmm6..xmm15");
#else
VT_OFFSET(r12, 24);
VT_OFFSET(r13, 32);
VT_OFFSET(r14, 40);
VT_OFFSET(r15, 48);
VT_OFFSET(rip, 56);
VT_OFFSET(rdi, 64);
#endif
#undef VT_OFFSET

#if defined(_WIN32)
__asm__(
    ".text\n"
    ".globl pa_vt_swap\n"
    "pa_vt_swap:\n"
    "\tmovq %rbx, 8(%rcx)\n"
    "\tmovq %rbp, 16(%rcx)\n"
    "\tmovq %rdi, 24(%rcx)\n"
    "\tmovq %rsi, 32(%rcx)\n"
    "\tmovq %r12, 40(%rcx)\n"
    "\tmovq %r13, 48(%rcx)\n"
    "\tmovq %r14, 56(%rcx)\n"
    "\tmovq %r15, 64(%rcx)\n"
    "\tmovups %xmm6, 88(%rcx)\n"
    "\tmovups %xmm7, 104(%rcx)\n"
    "\tmovups %xmm8, 120(%rcx)\n"
    "\tmovups %xmm9, 136(%rcx)\n"
    "\tmovups %xmm10, 152(%rcx)\n"
    "\tmovups %xmm11, 168(%rcx)\n"
    "\tmovups %xmm12, 184(%rcx)\n"
    "\tmovups %xmm13, 200(%rcx)\n"
    "\tmovups %xmm14, 216(%rcx)\n"
    "\tmovups %xmm15, 232(%rcx)\n"
    "\tleaq 8(%rsp), %rax\n"
    "\tmovq %rax, 0(%rcx)\n"
    "\tmovq (%rsp), %rax\n"
    "\tmovq %rax, 72(%rcx)\n"
    "\tmovq 0(%rdx), %rsp\n"
    "\tmovq 8(%rdx), %rbx\n"
    "\tmovq 16(%rdx), %rbp\n"
    "\tmovq 24(%rdx), %rdi\n"
    "\tmovq 32(%rdx), %rsi\n"
    "\tmovq 40(%rdx), %r12\n"
    "\tmovq 48(%rdx), %r13\n"
    "\tmovq 56(%rdx), %r14\n"
    "\tmovq 64(%rdx), %r15\n"
    "\tmovups 88(%rdx), %xmm6\n"
    "\tmovups 104(%rdx), %xmm7\n"
    "\tmovups 120(%rdx), %xmm8\n"
    "\tmovups 136(%rdx), %xmm9\n"
    "\tmovups 152(%rdx), %xmm10\n"
    "\tmovups 168(%rdx), %xmm11\n"
    "\tmovups 184(%rdx), %xmm12\n"
    "\tmovups 200(%rdx), %xmm13\n"
    "\tmovups 216(%rdx), %xmm14\n"
    "\tmovups 232(%rdx), %xmm15\n"
    "\tmovq 80(%rdx), %rcx\n"
    "\tjmp *72(%rdx)\n");

__asm__(
    ".text\n"
    ".globl pa_vt_body_invoke\n"
    "pa_vt_body_invoke:\n"
    "\tsubq $40, %rsp\n"
    "\tcall pa_vt_invoke_inner\n"
    "\taddq $40, %rsp\n"
    "\tret\n");
#else
__asm__(
    ".text\n"
    ".globl pa_vt_swap\n"
    PA_TYPE_FUNC(pa_vt_swap)
    "pa_vt_swap:\n"
    "\t.cfi_startproc\n"
    /* Stack is discontinuous across context switch; stop unwinding here. */
    "\t.cfi_undefined %rip\n"
    "\tmovq %rsp, 0(%rdi)\n"
    "\tmovq %rbx, 8(%rdi)\n"
    "\tmovq %rbp, 16(%rdi)\n"
    "\tmovq %r12, 24(%rdi)\n"
    "\tmovq %r13, 32(%rdi)\n"
    "\tmovq %r14, 40(%rdi)\n"
    "\tmovq %r15, 48(%rdi)\n"
    /* Save post-pop sp (rsp+8) because resume uses jmp rather than ret. */
    "\tleaq 8(%rsp), %rax\n"
    "\tmovq %rax, 0(%rdi)\n"
    "\tmovq (%rsp), %rax\n"
    "\tmovq %rax, 56(%rdi)\n"
    "\tmovq 0(%rsi), %rsp\n"
    "\tmovq 8(%rsi), %rbx\n"
    "\tmovq 16(%rsi), %rbp\n"
    "\tmovq 24(%rsi), %r12\n"
    "\tmovq 32(%rsi), %r13\n"
    "\tmovq 40(%rsi), %r14\n"
    "\tmovq 48(%rsi), %r15\n"
    "\tmovq 64(%rsi), %rdi\n"
    "\tjmp *56(%rsi)\n"
    "\t.cfi_endproc\n"
    PA_SIZE_FUNC(pa_vt_swap));

/* Trampoline wrapper providing a catch-all _Unwind landing pad for zero-cost
   exceptions (setjmp path is handled inside pa_vt_invoke_inner). Must emit both
   .cfi_personality (indirect 0x9b DW.ref) and .cfi_lsda so libgcc matches here. */
__asm__(
    ".text\n"
    ".globl pa_vt_body_invoke\n"
    PA_TYPE_FUNC(pa_vt_body_invoke)
    "pa_vt_body_invoke:\n"
    "\t.cfi_startproc\n"
    "\tsubq $8, %rsp\n"
    "\t.cfi_def_cfa_offset 16\n"
    "\t.cfi_personality 0x9b, .Lvt_dwref\n"
    "\t.cfi_lsda 0x1b, .Lvt_lsda\n"
    ".Lvt_body_begin:\n"
    "\tcall pa_vt_invoke_inner\n"
    ".Lvt_body_end:\n"
    "\taddq $8, %rsp\n"
    "\t.cfi_def_cfa_offset 8\n"
    "\tret\n"
    ".Lvt_lp:\n"
    "\tmovq %rax, %rdi\n"
    "\tcall pa_vt_exc_landing\n"
    "\tud2\n"
    "\t.cfi_endproc\n"
    PA_SIZE_FUNC(pa_vt_body_invoke)
    ".section .gcc_except_table,\"a\",@progbits\n"
    ".Lvt_lsda:\n"
    "\t.byte 0xff\n"
    "\t.byte 0x9b\n"
    "\t.uleb128 .Lvt_tt_end - .Lvt_ttype_off\n"
    ".Lvt_ttype_off:\n"
    "\t.byte 0x01\n"
    "\t.uleb128 .Lvt_cs_end - .Lvt_cs_begin\n"
    ".Lvt_cs_begin:\n"
    "\t.uleb128 .Lvt_body_begin - pa_vt_body_invoke\n"
    "\t.uleb128 .Lvt_body_end - .Lvt_body_begin\n"
    "\t.uleb128 .Lvt_lp - pa_vt_body_invoke\n"
    "\t.uleb128 1\n"
    ".Lvt_cs_end:\n"
    "\t.byte 1\n"
    "\t.byte 0\n"
    "\t.balign 4\n"
    "\t.long 0\n"
    ".Lvt_tt_end:\n"
    /* Local indirect slot for 0x9b personality encoding to avoid collisions with TU DW.ref symbols. */
    ".section .data.rel.local,\"aw\",@progbits\n"
    ".align 8\n"
    ".Lvt_dwref:\n"
    "\t.quad pa_personality\n"
    ".text\n");
#endif
