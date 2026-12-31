; Power-on, the picture interrupt, and the ROM file's header.
.import _main, zerobss, copydata
.import __STACK_START__, __STACK_SIZE__
.export __STARTUP__ : absolute = 1
.exportzp _frame, _scroll_x, _scroll_y, _screen, _show
.export _draw_row, _lay_screens, _forget_all
.importzp sp, ptr1

.segment "HEADER"
.byte "NES", $1A, 2, 1, $10, 0          ; 32 KB of code, 8 KB of pictures, an MMC1: it can lay its two screens side by side or one below the other
.res 8

.segment "ZEROPAGE"
_frame:    .res 1
_scroll_x: .res 1
_scroll_y: .res 1
_screen:   .res 1                       ; which of the four screens the scroll starts in
_show:     .res 1                       ; $2001: 0 while a room is drawn

.segment "STARTUP"
reset:
    sei
    cld
    ldx #$FF
    txs
    stx $8000                           ; the MMC1 starts afresh
    inx
    stx $2000
    stx $2001
@warm1: bit $2002
    bpl @warm1
@warm2: bit $2002
    bpl @warm2
    txa
@clear:
    sta $0000,x
    sta $0200,x
    sta $0300,x
    sta $0400,x
    sta $0500,x
    sta $0600,x
    sta $0700,x
    inx
    bne @clear
    jsr zerobss
    jsr copydata
    lda #<(__STACK_START__ + __STACK_SIZE__)
    sta sp
    lda #>(__STACK_START__ + __STACK_SIZE__)
    sta sp+1
    jmp _main

nmi:
    pha
    lda #2
    sta $4014                           ; the sprites, from $0200
    lda _show
    sta $2001
    beq @drawing
    lda _scroll_x
    sta $2005
    lda _scroll_y
    sta $2005
    lda _screen
    ora #$80
    sta $2000
@drawing:
    inc _frame
    pla
irq:
    rti

; void __fastcall__ draw_row(const unsigned char *cells): 16 cells, each as two pictures side by side
_draw_row:
    sta ptr1
    stx ptr1+1
    ldy #0
@cell:
    lda (ptr1),y
    sta $2007
    sta $2007
    iny
    cpy #16
    bne @cell
    rts

_forget_all = zerobss

; void __fastcall__ lay_screens(unsigned char how): the MMC1 takes its control byte a bit at a time
_lay_screens:
    ldx #5
@bit:
    sta $8000
    lsr a
    dex
    bne @bit
    rts

.segment "VECTORS"
.word nmi, reset, irq
.segment "CHARS"
.include "pictures.s"
