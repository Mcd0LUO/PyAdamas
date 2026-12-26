/* z1_broken_lsda.S -- negative case A: illegal LSDA encoding
 *
 * Differs from the LSDA in z1_step2.S by one byte: TType encoding 0x9b -> 0xfe.
 * The low 4 bits of 0xfe, 0x0e, are not a valid DW_EH_PE data format; and under the ABI's lenient parse
 * (0xfe != 0xff) the TType offset field "reappears" and swallows the call-site encoding byte that follows,
 * misaligning the whole header parse (the call-site encoding is read as 0x04=udata8, table out of bounds).
 * Our decoder cleanly reports PA_LSDA_ERR_ENCODING = "bad encoding" at the TType encoding check;
 * the assertions lump this class together as "bad encoding / table out of bounds".
 *
 * Expected: _Unwind_RaiseException returns _URC_FATAL_PHASE1_ERROR,
 *       pa_personality_last_error is a "bad encoding / table out of bounds" class error, and the landing pad never runs.
 */
	.text
	.globl	z1_broken_fn
	.type	z1_broken_fn, @function
z1_broken_fn:
	.cfi_startproc
	.cfi_personality 0x9b, z1_personality_slot
	.cfi_lsda 0x1b, .LLSDA_broken

	subq	$8, %rsp
	.cfi_def_cfa_offset 16
	movq	%rdi, (%rsp)
.LEHB_broken:
	movq	(%rsp), %rdi
	call	z1_raise_c
.LEHE_broken:
	addq	$8, %rsp
	.cfi_def_cfa_offset 8
	xorl	%eax, %eax
	ret

	.globl	z1_broken_lp
z1_broken_lp:
	.cfi_def_cfa_offset 16
	movl	$1, z1_broken_lp_hit(%rip)	/* must not execute with the broken table */
	addq	$8, %rsp
	.cfi_def_cfa_offset 8
	ret
	.cfi_endproc
	.size	z1_broken_fn, .-z1_broken_fn

	.section	.gcc_except_table,"a",@progbits
	.align	4
.LLSDA_broken:
	.byte	0xff				/* LPStart enc = omit, valid */
	.byte	0xfe				/* <- deliberately corrupted: illegal TType encoding */
	.uleb128 .LLSDATT_broken-.LLSDATTD_broken
.LLSDATTD_broken:
	.byte	0x01
	.uleb128 .LLSDACSE_broken-.LLSDACSB_broken
.LLSDACSB_broken:
	.uleb128 .LEHB_broken-z1_broken_fn
	.uleb128 .LEHE_broken-.LEHB_broken
	.uleb128 z1_broken_lp-z1_broken_fn
	.uleb128 0x1
.LLSDACSE_broken:
	.byte	0x01
	.byte	0x00
	.align	4
	.long	0
.LLSDATT_broken:

	.section	.note.GNU-stack,"",@progbits
