; The corners of the 6502 and the cartridge that translated code could get wrong and ordinary programs seldom touch (tests/test_translated.py).
; It goes round them for ever, and adds what each one gives to RAM, so a wrong one stays in the save state.
LOW     = $10           ; work bytes; interrupts change none of them
SUM     = $40           ; each corner adds here, at its own place
SAVED   = $3E
TICKS   = $3F
OUT     = $0300
.macro ADDS n
        clc
        adc SUM + n
        sta SUM + n
.endmacro

.segment "HEADER"
.byte "NES", $1A, 4, 1, $40, 0  ; 64 KB of program, mapper 4 (MMC3)

; ---- four banks that take turns at $8000: the same addresses, other code
.macro bank number
.scope
under:                          ; switches itself away: what follows is the next bank's
        lda #(number + 1) .mod 4
        sta $8001
        lda #$11 * (number + 1)
        ADDS 0
        rts
        .res $20 - (* - under), $EA
other:
        lda #$07 * (number + 1)
        eor SUM+1
        ADDS 1
        rts
.endscope
.endmacro
UNDER   = $8000
OTHER   = $8020
DATA    = $8001                 ; the number that UNDER loads: another in each bank

.segment "BANK0"
bank 0
.segment "BANK1"
bank 1
.segment "BANK2"
bank 2
.segment "BANK3"
bank 3

.macro second number
        lda #$21 * number
        ADDS 2
        rts
.endmacro
.segment "BANK4"
second 1
.segment "BANK5"
second 2

.segment "BANK6"
; ---- every instruction the translator knows, at least once
every:  ldx #4
        ldy #9
        lda #LOW
        sta $20
        lda #>OUT
        sta $21                 ; ($20) points to OUT + LOW
.repeat 8, k                    ; ORA AND EOR ADC, STA LDA CMP SBC: all their ways to say where
.if k <> 4
        .byte $01 + k * $20, $1C        ; (zp,X)
        .byte $05 + k * $20, LOW
        .byte $09 + k * $20, $35
        .byte $0D + k * $20, LOW + 1, 0
        .byte $11 + k * $20, $20        ; (zp),Y
        .byte $15 + k * $20, LOW        ; zp,X
        .byte $19 + k * $20, LOW, >OUT  ; abs,Y
        .byte $1D + k * $20, LOW, >OUT  ; abs,X
.else
        sta (<$1C,x)
        sta LOW
        sta LOW + 1
        sta a:LOW + 2
        sta ($20),y
        sta LOW,x
        sta OUT,y
        sta OUT + $20,x
.endif
.endrepeat
        ADDS 3
.repeat 4, k                    ; ASL ROL LSR ROR
        lda LOW + k
        .byte $0A + k * $20
        .byte $06 + k * $20, LOW
        .byte $0E + k * $20, LOW + 1, >OUT
        .byte $16 + k * $20, LOW
        .byte $1E + k * $20, LOW, >OUT
        ADDS 4
.endrepeat
        inc LOW
        inc OUT + 3
        inc LOW,x
        inc OUT + 8,x
        dec LOW + 2
        dec OUT + 5
        dec LOW + 1,x
        dec OUT + 9,x
        bit LOW
        php
        bit OUT + 3
        php
        pla
        ADDS 5
        pla
        ADDS 5
        ldx LOW
        stx LOW + 6
        ldy #3
        ldx LOW,y
        stx OUT + 40
        ldx OUT + 3
        stx LOW + 4,y
        ldx OUT + 4,y
        cpx #$30
        php
        cpx LOW
        php
        cpx OUT + 5
        php
        ldx #5
        ldy LOW
        sty LOW + 7
        ldy LOW,x
        sty OUT + 41
        ldy OUT + 3
        sty LOW + 3,x
        ldy OUT + 4,x
        cpy #$30
        php
        cpy LOW
        php
        cpy OUT + 5
        php
.repeat 6
        pla
        ADDS 6
.endrepeat
        lda SUM + 6
        clc                     ; every branch, taken and not as the sums have it
        adc SUM + 5
        bmi :+
        inc SUM + 21
:       bvs :+
        inc SUM + 21
:       bcs :+
        inc SUM + 21
:       beq :+
        inc SUM + 21
:       bpl :+
        inc SUM + 21
:       bvc :+
        inc SUM + 21
:       bcc :+
        inc SUM + 21
:       bne :+
        inc SUM + 21
:       inx
        iny
        dex
        dey
        txa
        tax
        tya
        tay
        sec
        nop
        rts

.import __COPIED_LOAD__, __COPIED_RUN__, __COPIED_SIZE__
.segment "COPIED"
; ---- code in the cartridge's RAM that changes its own next instruction, and puts it back
in_ram: lda #7
        sta changed + 1
changed:
        lda #0
        ADDS 7
        lda #0
        sta changed + 1
        rts

.segment "CODE"
reset:  sei
        cld
        ldx #$F0                ; the stack's corner writes above it
        txs
        lda #0
        sta $2000
        sta $2001
        sta $4015
        lda #$40
        sta $4017
        ldx #0
clear:  lda #0
        sta $00,x
        txa
        sta OUT,x
        inx
        bne clear
:       bit $2002
        bpl :-
:       bit $2002
        bpl :-
        lda #$80
        sta $A001               ; the cartridge's RAM on
        ldx #0
copy:   lda __COPIED_LOAD__,x
        sta __COPIED_RUN__,x
        inx
        cpx #<__COPIED_SIZE__
        bne copy
        lda #20
        sta $C000               ; an interrupt some lines down the picture
        sta $C001
        sta $E001
        lda #$1E
        sta $2001
        lda #$88                ; sprites from the other table: the mapper counts lines by that
        sta $2000
        cli
again:  jsr flags
        jsr wraps
        jsr stack
        jsr devices
        jsr banks
        jsr every
        jsr __COPIED_RUN__
        jsr ram_off
        jmp again

flags:  clc
        lda #$7F
        adc #$7F                ; overflows
        clv
        php
        pla
        ADDS 8
        sed                     ; the NES's 6502 keeps the flag and adds as ever
        php
        pla
        ADDS 9
        sec
        lda #$19
        adc #$28
        ADDS 10
        lda #$42
        sbc #$17
        ADDS 11
        cld
        rts

wraps:  lda #$55                ; a pointer whose halves lie at $FF and $00
        sta $FF
        lda #>OUT
        sta $00
        ldy #3
        lda ($FF),y
        ADDS 12
        ora ($FF),y
        adc #1
        sta ($FF),y
        ldx #$F0
        lda ($0F,x)             ; the same one
        ADDS 13
        eor ($0F,x)
        adc TICKS
        sta ($0F,x)
        lda #LOW
        sta $08
        lda #>OUT
        sta $09
        ldx #$F0
        lda ($18,x)             ; the one at $08
        ADDS 14
        ldx #$90
        inc LOW + 5
        ldy LOW + 5 + $70,x     ; zp,X past $FF
        sty LOW + 9 + $70,x
        lda LOW + 6 + $70,x
        sta LOW + 10 + $70,x
        adc LOW + 7 + $70,x
        inc LOW + 11 + $70,x
        ADDS 15
        ldy #$90
        ldx LOW + 5 + $70,y
        stx LOW + 12 + $70,y
        ldx #$20                ; past $FFFF, into the zero page
        ldy #$21
        lda $FFF0,x
        ADDS 16
        lda $FFF0,y
        ADDS 17
        adc $FFF0,x
        ldx $FFF0,y
        stx OUT + 42
        rts

stack:  tsx
        stx SAVED
        ldx #0
        txs
        pha                     ; at $100, and the next at $1FF
        pha
        pla
        pla
        jsr called              ; its way back lies at $100 and $1FF
        lda TICKS
        php
        pla
        ldx #$FF
        txs
        jsr counted             ; at $1FF, from the other side
        ldx SAVED
        txs
        rts
called: inc SUM + 22
        rts
counted:
        inc SUM + 18
        rts

devices:
        lda #$21
        sta $2006
        lda $2002               ; forgets that one was written
        lda #$20
        sta $2006
        lda SUM + 1
        and #$1F
        sta $2006
        lda SUM + 18
        sta $2007
        ldx #$10
        lda $20F7,x             ; over a page's end: reads twice, and each read moves the chip on
        lda $20F7,x
        ADDS 19
        adc $20F7,x
        sta $20F7,x
        inc $2007               ; writes what it read, then one more
        asl $2007
        lda $2007
        ADDS 20
        ldy #$10
        lda $20F2,y
        ADDS 21
        lda #$08                ; a picture's interrupt held back and let go: at once, if it is due
        sta $2000
        ldx SUM + 18
:       dex
        bne :-
        lda #$88
        sta $2000
        inc SUM + 22
        lda SUM + 22
        eor TICKS
        ADDS 23
        lda #0
        sta $2005
        sta $2005
        rts

banks:  lda #6
        sta $8000               ; the next number is for $8000
        lda SUM + 18
        and #3
        sta $8001
        lda DATA                ; from the bank just put there
        ADDS 24
        jsr UNDER
        jsr OTHER
        lda SUM + 18
        lsr
        and #3
        sta $8001
        jsr OTHER
        lda #7
        sta $8000
        lda SUM + 18
        and #1
        ora #4
        sta $8001
        jsr $A000
        rts

ram_off:
        lda #0
        sta $A001
        jmp :+                  ; over something, into a piece again: the write left it
        nop
:       lda $6101               ; nobody answers
        ADDS 25
        lda #$80
        sta $A001
        lda $6101
        ADDS 26
        lda #$80
        rts

nmi:    inc TICKS
        rti
irq:    pha
        lda #0
        sta $E000               ; answered
        sta $E001
        inc SUM + 27
        pla
        rti

.segment "VECTORS"
.word nmi, reset, irq
