/* Minimal linker script for the parasite blob: emit only .text as a raw
 * binary. parasite_main lives in .text.entry, placed first so the controller
 * can jump to blob+0. Everything else (.eh_frame, .comment, .got, .data) is
 * discarded. */
ENTRY(parasite_main)
SECTIONS
{
	. = 0;
	.text : {
		*(.text.entry)
		*(.text*)
	}
	/DISCARD/ : {
		*(.eh_frame*)
		*(.comment)
		*(.note*)
		*(.got*)
		*(.data*)
		*(.bss*)
		*(.rela*)
	}
}
