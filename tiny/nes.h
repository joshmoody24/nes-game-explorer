/* The tiny game's side of the NES. start.s is the rest: power-on and the picture interrupt. */
#define REG(address) (*(volatile unsigned char *)(address))
#define PPUCTRL REG(0x2000)
#define PPUMASK REG(0x2001)
#define PPUSTATUS REG(0x2002)
#define PPUADDR REG(0x2006)
#define PPUDATA REG(0x2007)
#define PAD REG(0x4016)

enum { SHOWN = 0x1E, HIDDEN = 0xFF, SIDE_BY_SIDE = 0x0E, ONE_BELOW = 0x0F };

extern volatile unsigned char frame;
extern unsigned char scroll_x, scroll_y, screen, show;
#pragma zpsym("frame")
#pragma zpsym("scroll_x")
#pragma zpsym("scroll_y")
#pragma zpsym("screen")
#pragma zpsym("show")
void __fastcall__ draw_row(const unsigned char *cells);
void forget_all(void); /* world.c's variables, as at power-on */
void __fastcall__ lay_screens(unsigned char how);

static unsigned char cells[240]; /* the room as it is now */

static const unsigned char COLOURS[4][4] = {{0x0F, 0x07, 0x17, 0x27}, {0x0F, 0x01, 0x11, 0x21}, {0x0F, 0x09, 0x19, 0x29}, {0x0F, 0x05, 0x15, 0x25}};

static void next_frame(void) {
    static unsigned char last;
    last = frame;
    while (frame == last) {}
}

static unsigned char pressed_now(void) {
    static unsigned char k, pressed;
    PAD = 1;
    PAD = 0;
    for (k = 0; k < 8; ++k) pressed = (pressed << 1) | (PAD & 1);
    return pressed;
}

static unsigned char screen_of(unsigned char number) {
    return ((number >> 2 & 1) << 1) | (number & 1);
}

static void hide_sprites(void) {
    memset((void *)0x200, HIDDEN, 256);
}

static void sprite(unsigned char slot, unsigned char at_x, unsigned char at_y, unsigned char picture, unsigned char colour) {
    static unsigned char *entry;
    entry = (unsigned char *)0x200 + (slot << 2);
    entry[0] = at_y - 1;
    entry[1] = picture;
    entry[2] = colour;
    entry[3] = at_x;
}

static void blank(void) {
    show = 0;
    wait_frame();
}

static void unblank(void) {
    show = SHOWN;
}

static void set_scroll(void) {
    REG(0x2005) = scroll_x;
    REG(0x2005) = scroll_y;
    PPUCTRL = 0x80 | screen;
}

static void draw_cells(unsigned char on) {
    static unsigned char row, k;
    wait_frame();
    PPUADDR = 0x20 + (on << 2);
    PPUADDR = 0;
    for (row = 0; row < 240; row += 16) {
        draw_row(cells + row);
        draw_row(cells + row);
    }
    if (SLOW_DRAWING) wait_frame();
    row = (room & 3) * 0x55; /* one of the four colour sets for the whole room */
    for (k = 64; k; --k) PPUDATA = row;
    set_scroll();
}

static void draw_room(void) {
    draw_cells(screen_of(room));
    screen = screen_of(room);
    scroll_x = scroll_y = 0;
}

static void draw_cell(unsigned char at, unsigned char what) {
    static unsigned int address;
    address = 0x2000 + ((unsigned int)screen << 10) + ((unsigned int)(at & 0xF0) << 2) + ((at & 15) << 1);
    wait_frame();
    PPUADDR = address >> 8;
    PPUADDR = address & 0xFF;
    PPUDATA = what;
    PPUDATA = what;
    address += 32;
    PPUADDR = address >> 8;
    PPUADDR = address & 0xFF;
    PPUDATA = what;
    PPUDATA = what;
    set_scroll();
}

static unsigned char from;

static void before_leaving(unsigned char way) {
    from = screen;
    blank();
    lay_screens(way & (LEFT | RIGHT) ? SIDE_BY_SIDE : ONE_BELOW);
    draw_cells(from);
}

/* The picture scrolls to the new room and carries the player along. */
static void carry_over(unsigned char way) {
    static unsigned char to, k;
    to = screen_of(room);
    draw_cells(to);
    hide_sprites();
    unblank();
    for (k = 1; k < (way & (LEFT | RIGHT) ? 64 : 60); ++k) {
        if (way == RIGHT) { screen = from; scroll_x = k << 2; if (x > 4) x -= 4; }
        if (way == LEFT) { screen = to; scroll_x = 0 - (k << 2); if (x < FAR_RIGHT - 4) x += 4; }
        if (way == DOWN) { screen = from; scroll_y = k << 2; if (y > 4) y -= 4; }
        if (way == UP) { screen = to; scroll_y = 240 - (k << 2); if (y < FAR_DOWN - 4) y += 4; }
        sprite(0, x, y, 'p', 0);
        wait_frame();
    }
    screen = to;
    scroll_x = scroll_y = 0;
}

static void write_words(const char *words, unsigned char letters) {
    screen = scroll_x = scroll_y = 0;
    draw_cells(0);
    PPUADDR = 0x21;
    PPUADDR = 0xC0 + ((32 - letters) >> 1);
    while (*words) PPUDATA = *words++;
}

static void switch_on(void) {
    static unsigned char k;
    PPUADDR = 0x3F;
    PPUADDR = 0;
    for (k = 0; k < 32; ++k) PPUDATA = COLOURS[k >> 2 & 3][k & 3];
    hide_sprites();
    lay_screens(SIDE_BY_SIDE);
    PPUCTRL = 0x80;
}
