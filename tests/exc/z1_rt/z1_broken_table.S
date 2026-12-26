/* z1_broken_table.S -- negative case B: call-site table out of bounds
 *
 * The LSDA header itself parses (TType omitted, call-site encoding = 0x04 udata8, table length 8 bytes),
 * but under udata8 each call-site needs 3x8 bytes + one action uleb = 25 bytes > the 8-byte table length,
 * so the decoder must report PA_LSDA_ERR_TRUNCATED = "table out of bounds" instead of over-reading.
 * 32 zero bytes after the table keep an over-read inside the section (reproduces the out-of-bounds check, not a segfault).
 */
	.text
	.globl	z1_broken_table_fn
	.type	z1_broken_table_fn, @function
z1_broken_table_fn:
	.cfi_startproc
	.cfi_personality 0x9b, z1_personality_slot
	.cfi_lsda 0x1b, .LLSDA_broken_table

	subq	$8, %rsp
	.cfi_def_cfa_offset 16
	movq	%rdi, (%rsp)
.LEHB_broken_table:
	movq	(%rsp), %rdi
	call	z1_raise_c
.LEHE_broken_table:
	addq	$8, %rsp
	.cfi_def_cfa_offset 8
	xorl	%eax, %eax
	ret
	.cfi_endproc
	.size	z1_broken_table_fn, .-z1_broken_table_fn

	.section	.gcc_except_table,"a",@progbits
	.align	4
.LLSDA_broken_table:
	.byte	0xff				/* LPStart enc = omit */
	.byte	0xff				/* TType enc = omit */
	.byte	0x04				/* call-site enc = udata8 (8 bytes per field) */
	.uleb128 8				/* table length is only 8 bytes */
	.rept	32
	.byte	0				/* keeps decoder over-reads inside this section */
	.endr

	.section	.note.GNU-stack,"",@progbits
