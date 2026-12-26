/* z1_spec_lsda.S -- filter < 0 (exception spec) handling choice: CONTINUE_UNWIND
 *
 * In the ABI, filter<0 in an action record means exception specification (throw() etc.).
 * We do not maintain an exception spec table yet, nor the __cxa_call_unexpected protocol; the chosen
 * semantics are "treat as unrelated to this frame and keep unwinding", plus one pa_dbg_spec diagnostic
 * count, **no terminate**. Rationale is in README "filter<0 handling": Z2 never emits a negative filter;
 * even if one appears later, silently continuing is more controllable than aborting the user process;
 * real spec semantics are left for Z4.
 * Note: this fixture only verifies our own choice and is **not** an ABI-legal spec table
 * (the ABI spec list lives in the TType table; it is not built here to keep things minimal).
 * Expected: personality returns CONTINUE in phase 1 -> nobody takes over -> _URC_END_OF_STACK,
 *       spec count +1, landing pad does not run.
 */
	.text
	.globl	z1_spec_fn
	.type	z1_spec_fn, @function
z1_spec_fn:
	.cfi_startproc
	.cfi_personality 0x9b, z1_personality_slot
	.cfi_lsda 0x1b, .LLSDA_spec

	subq	$8, %rsp
	.cfi_def_cfa_offset 16
	movq	%rdi, (%rsp)
.LEHB_spec:
	movq	(%rsp), %rdi
	call	z1_raise_c
.LEHE_spec:
	addq	$8, %rsp
	.cfi_def_cfa_offset 8
	xorl	%eax, %eax
	ret

	.globl	z1_spec_lp
z1_spec_lp:
	.cfi_def_cfa_offset 16
	movl	$1, z1_spec_lp_hit(%rip)	/* spec frame must not be treated as a handler and must not run */
	addq	$8, %rsp
	.cfi_def_cfa_offset 8
	ret
	.cfi_endproc
	.size	z1_spec_fn, .-z1_spec_fn

	.section	.gcc_except_table,"a",@progbits
	.align	4
.LLSDA_spec:
	.byte	0xff				/* LPStart enc = omit */
	.byte	0xff				/* TType enc = omit */
	.byte	0x01
	.uleb128 .LLSDACSE_spec-.LLSDACSB_spec
.LLSDACSB_spec:
	.uleb128 .LEHB_spec-z1_spec_fn
	.uleb128 .LEHE_spec-.LEHB_spec
	.uleb128 z1_spec_lp-z1_spec_fn
	.uleb128 0x1				/* action index 1 -> read action record */
.LLSDACSE_spec:
	.byte	0x7f				/* filter = -1 (SLEB128) */
	.byte	0x00				/* next = 0 */
	.align	4

	.section	.note.GNU-stack,"",@progbits
