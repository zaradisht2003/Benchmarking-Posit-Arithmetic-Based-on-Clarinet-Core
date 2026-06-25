/* Linker script for Clarinet benchmark programs */
/* DRAM base: 0x80000000, size: 256MB */
OUTPUT_ARCH(riscv)
ENTRY(_start)

SECTIONS
{
  . = 0x80000000;

  .text.init : { *(.text.init) }
  .text      : { *(.text) *(.text.*) }

  /* tohost/fromhost at fixed address for test termination */
  /* moved to 0x80010000 to avoid overlap with large .text */
  . = 0x80010000;
  .tohost    : { *(.tohost) }

  /* result buffer at 0x80002000 (12 × 4 = 48 bytes) */
  /* (no section needed — it's just raw memory the code writes to) */

  . = 0x80020000;
  .rodata    : { *(.rodata) *(.rodata.*) }

  . = ALIGN(0x1000);
  .data      : { *(.data) *(.data.*) }

  . = ALIGN(0x1000);
  .bss       : { *(.bss) *(.bss.*) *(COMMON) }

  _end = .;
}
