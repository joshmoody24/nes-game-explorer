/* The tiny game's side of the pocket console (shim/pocket.h). What takes frames on the NES takes as many here: one line of buttons beats both. */
#include "machine.h"

#define MACHINE ((struct pocket *)POCKET_BASE)
#define cells (MACHINE->tiles) /* the room as it is now is what the screen shows */

static void next_frame(void) {
    MACHINE->wait(&MACHINE->game, MACHINE->console);
}

static unsigned char pressed_now(void) {
    static const unsigned char PAD[6] = {RIGHT, DOWN, LEFT, UP, B, START};
    unsigned char k, pressed = 0;
    for (k = 0; k < 6; ++k)
        if (MACHINE->pressed >> k & 1) pressed |= PAD[k];
    return pressed;
}

static void hide_sprites(void) {
    memset(MACHINE->stamps, 0, sizeof MACHINE->stamps);
}

static void sprite(unsigned char slot, unsigned char at_x, unsigned char at_y, unsigned char picture, unsigned char colour) {
    unsigned char *stamp = MACHINE->stamps[slot];
    stamp[0] = at_x;
    stamp[1] = at_y;
    stamp[2] = picture;
    stamp[3] = colour;
}

static void blank(void) {
    wait_frame();
}

static void unblank(void) {}

static void draw_room(void) {
    MACHINE->colour = room;
    wait_frame();
    if (SLOW_DRAWING) wait_frame();
}

static void draw_cell(unsigned char at, unsigned char what) {
    wait_frame();
}

static void before_leaving(unsigned char way) {
    blank();
    draw_room();
}

/* The rooms flip: the player is on the other side at once. */
static void carry_over(unsigned char way) {
    static unsigned char k;
    hide_sprites();
    if (way == RIGHT) x = 4;
    if (way == LEFT) x = FAR_RIGHT - 4;
    if (way == DOWN) y = 4;
    if (way == UP) y = FAR_DOWN - 4;
    sprite(0, x, y, 'p', 0);
    draw_room();
    for (k = 1; k < (way & (LEFT | RIGHT) ? 64 : 60); ++k) wait_frame();
}

static void write_words(const char *words, unsigned char letters) {
    memcpy(cells + 112 + ((16 - letters) >> 1), words, letters);
    draw_room();
}

static void switch_on(void) {}

void *memcpy(void *to, const void *from, size_t count) {
    unsigned char *t = to;
    const unsigned char *f = from;
    while (count--) *t++ = *f++;
    return to;
}

void *memset(void *at, int value, size_t count) {
    unsigned char *a = at;
    while (count--) *a++ = value;
    return at;
}

void main(void);
extern const unsigned char PICTURES[];
__asm__(".section .rodata\nPICTURES: .incbin \"pictures.chr\"\n.text\n");
__attribute__((section(".head"), used)) static const struct pocket_rom HEAD = {POCKET_MAGIC, main, PICTURES};
