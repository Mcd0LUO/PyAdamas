/* GNU ld -r, for short build cycles without --gc-sections.  Keep all
   writable data, RELRO, constructors, unwind tables and TLS separate. */
SECTIONS
{
  .text : { *(.text .text.*) }
  .rodata : { *(.rodata .rodata.*) }
}
