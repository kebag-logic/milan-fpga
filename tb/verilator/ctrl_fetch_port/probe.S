/* SPDX-FileCopyrightText: 2026 Kebag Logic */
/* SPDX-License-Identifier: CERN-OHL-W-2.0 */
/*
 * The program of the processor bench (#1409). run.py writes its tables
 * (probe_data.inc) and links it at rom's origin.
 *
 * The entry is straight-line code without one data access, so the bench may
 * reset the processor at any cycle of it. Its steps do not commute: a word
 * that is lost, doubled or from another place changes the result, and the
 * program stops at `bad` instead of reaching `good`.
 *
 * Then the program reports four results with stores that the bench reads:
 * the sum of the words it loads from rom while it walks over the lines of it,
 * the two faults of a jump past the last bank, and the result of a function
 * that runs from sram. Last it jumps between rom and sram, line by line.
 */
#include "probe_data.inc"

	.option norelax		/* every line stays where it is aligned here */
	.section .text, "ax"
	.globl _start, good, bad
_start:
	li	a0, 0
	ENTRY_STEPS
	li	a1, ENTRY_RESULT
	bne	a0, a1, bad
	j	good
bad:	j	bad
	.balign 64
good:
	.rept 32
	nop
	.endr
	la	t0, trap
	csrw	mtvec, t0
	li	s0, REPORT_ADDRESS

	la	s3, walk_end
	li	s4, 0
	li	t0, 0
	jal	ra, walk
	add	s4, s4, t0
	sw	s4, 4(s0)

	li	a0, ROM_BANKS_END
	jalr	ra, 0(a0)
	li	a0, ROM_LAST_WORD
	jalr	ra, 0(a0)

	la	t0, sram_source
	li	a0, SRAM_FUNCTION
	li	t2, SRAM_CODE_WORDS
1:	lw	t1, 0(t0)
	sw	t1, 0(a0)
	addi	t0, t0, 4
	addi	a0, a0, 4
	addi	t2, t2, -1
	bnez	t2, 1b
	li	a1, SRAM_FUNCTION
	jalr	ra, 0(a1)
	sw	a0, 20(s0)

	la	s5, turns_rom
	li	s6, TURNS_SRAM
	jr	s5

	.balign 4
trap:
	csrr	t4, mcause
	csrr	t5, mtval
	csrr	t6, mepc
	sw	t4, 8(s0)
	sw	t5, 12(s0)
	sw	t6, 16(s0)
	csrw	mepc, ra
	mret

/* The same offset in rom as SRAM_FUNCTION has in sram, so a fetch that takes one for the other still returns. */
	.org ALIAS_OFFSET
	li	a0, ROM_RESULT
	ret
	.balign 64
sram_source:
	li	a0, SRAM_RESULT
	ret
	.balign 64, 0

/* The turns between rom and sram: each line jumps to the other side while its last words still come. */
	TURNS_SRAM_LINES	/* copied to sram behind the function */
turns_rom:
	TURNS_ROM_LINES
	li	t1, DONE_WORD
	sw	t1, 0(s0)
2:	j	2b
	.balign 64, 0

/*
 * Straight-line code, 64 bytes a line, no two words of it alike. Each line adds the word that the line before loaded
 * and loads the last word of a line from the other end of rom. The load misses while the next line is fetched.
 */
walk:
	WALK_LINES
walk_end:

	.bss
	.space SRAM_BYTES
