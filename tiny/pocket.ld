MEMORY {
    RAM (rw) : ORIGIN = 0x700000000, LENGTH = 64
    ROM (rx) : ORIGIN = 0x700100000, LENGTH = 1M
}
SECTIONS {
    .rom : { KEEP(*(.head)) *(.text*) *(.rodata*) } > ROM
    .ram (NOLOAD) : { *(.bss*) } > RAM
    /DISCARD/ : { *(.comment) *(.note*) *(.eh_frame*) }
    .none : { *(.data*) }
    ASSERT(SIZEOF(.none) == 0, "a game on the pocket console has no memory with a first value")
}
