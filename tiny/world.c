/* A tiny game to play from power-on to its ending. README.md says what for, rooms.txt what is where, build.py what can be left out. */
#include <string.h>
#include "rooms.h"

#define REG(address) (*(volatile unsigned char *)(address))
#define PPUCTRL REG(0x2000)
#define PPUMASK REG(0x2001)
#define PPUADDR REG(0x2006)
#define PPUDATA REG(0x2007)
#define PAD REG(0x4016)

enum { A = 0x80, B = 0x40, SELECT = 0x20, START = 0x10, UP = 0x08, DOWN = 0x04, LEFT = 0x02, RIGHT = 0x01 };
enum { SHOWN = 0x1E, FAR_RIGHT = 248, FAR_DOWN = 232, SPEED = 2, SHOT_SPEED = 6, HIDDEN = 0xFF };
enum { SIDE_BY_SIDE = 0x0E, ONE_BELOW = 0x0F };
enum { FIRST_ROOM = 4, SPIKES = 5, FIRST_BOSS = 1, SECOND_BOSS = 11 };

extern volatile unsigned char frame;
extern unsigned char scroll_x, scroll_y, screen, show;
#pragma zpsym("frame")
#pragma zpsym("scroll_x")
#pragma zpsym("scroll_y")
#pragma zpsym("screen")
#pragma zpsym("show")
void __fastcall__ draw_row(const unsigned char *cells);
void __fastcall__ lay_screens(unsigned char how);

static unsigned char cells[240]; /* the room as it is now */
static unsigned char pad, pad_before;
static unsigned char room, x, y, facing;
static unsigned char energy, ammo, unhurt; /* unhurt: frames in which nothing hurts again */
static unsigned char boots, dead, open;    /* dead: a bit for each boss; open: the door that takes shots */
static unsigned char hits, regrow;
static unsigned char shot_x, shot_y, shot_way;
static unsigned char foe, foe_x, foe_y, foe_right, foe_down;
static unsigned char late_x, late_y, clock_low, clock_high;

static const unsigned char COLOURS[4][4] = {{0x0F, 0x07, 0x17, 0x27}, {0x0F, 0x01, 0x11, 0x21}, {0x0F, 0x09, 0x19, 0x29}, {0x0F, 0x05, 0x15, 0x25}};

static void wait_frame(void) {
    static unsigned char last;
    last = frame;
    while (frame == last) {}
    if (!++clock_low) ++clock_high;
    late_x = x;
    late_y = y;
}

static void wait_frames(unsigned char count) {
    while (count--) wait_frame();
}

static void read_pad(void) {
    static unsigned char k;
    pad_before = pad;
    PAD = 1;
    PAD = 0;
    for (k = 0; k < 8; ++k) pad = (pad << 1) | (PAD & 1);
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

static void draw_sprites(void) {
    static unsigned char k;
    hide_sprites();
    if (!(unhurt & 4)) sprite(0, x, y, 'p', 0);
    if (shot_way) sprite(1, shot_x, shot_y, 'o', 1);
    if (foe) {
        sprite(2, foe_x, foe_y, 'k', 3);
        sprite(3, foe_x + 8, foe_y, 'k', 3);
        sprite(4, foe_x, foe_y + 8, 'k', 3);
        sprite(5, foe_x + 8, foe_y + 8, 'k', 3);
    }
    for (k = 0; k < energy; ++k) sprite(8 + k, 20, 20 + (k << 3), 'h', 3);
    for (k = 0; k < ammo; ++k) sprite(24 + k, 228, 20 + (k << 3), 'a', 1);
}

static void blank(void) {
    show = 0;
    wait_frame();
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

static void set_cell(unsigned char at, unsigned char what) {
    static unsigned int address;
    cells[at] = what;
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

static void set_all(unsigned char from, unsigned char to) {
    static unsigned char k;
    for (k = 0; k < 240; ++k)
        if (cells[k] == from) set_cell(k, to);
}

/* The room as it is when somebody comes in: only what is done for good stays done. */
static void fill_cells(void) {
    static unsigned char k, what;
    memcpy(cells, ROOMS[room], 240);
    for (k = 0; k < 240; ++k) {
        what = cells[k];
        if ((what == 'd' && (open || !DOOR_SHOTS)) || (what == 't' && boots) || (what == '^' && !HAZARD) || (what == '~' && !WATER)
            || (what == 'v' && !LEDGE) || (what == 'b' && !REGROW)) cells[k] = '.';
    }
    hits = regrow = shot_way = 0;
    foe = 0;
    if (room == SPIKES && HAZARD) foe = 1;
    if (room == FIRST_BOSS && BOSSES > 0 && !(dead & 1)) foe = BOSS_HEALTH;
    if (room == SECOND_BOSS && BOSSES > 1 && !(dead & 2)) foe = BOSS_HEALTH + 1;
    foe_x = 120;
    foe_y = room == SECOND_BOSS ? 160 : 64;
}

static void enter(unsigned char number) {
    room = number;
    blank();
    fill_cells();
    draw_cells(screen_of(room));
    screen = screen_of(room);
    scroll_x = scroll_y = 0;
    draw_sprites();
    show = SHOWN;
    wait_frame();
}

/* To the room beside this one: the picture scrolls there and carries the player along. */
static void leave(signed char step, unsigned char way) {
    static unsigned char from, to, k;
    from = screen;
    blank();
    lay_screens(way & (LEFT | RIGHT) ? SIDE_BY_SIDE : ONE_BELOW);
    draw_cells(from);
    room += step;
    fill_cells();
    to = screen_of(room);
    draw_cells(to);
    hide_sprites();
    show = SHOWN;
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

static unsigned char cell_at(unsigned char at_x, unsigned char at_y) {
    return (at_y & 0xF0) | (at_x >> 4);
}

static unsigned char walls(unsigned char what, unsigned char way) {
    return what == '#' || what == 'd' || what == 'l' || what == 'b' || (what == '~' && !boots) || (what == 'v' && way != DOWN);
}

static unsigned char free_at(unsigned char at_x, unsigned char at_y, unsigned char way) {
    static unsigned char far_x, far_y;
    far_x = at_x + 7;
    far_y = at_y + 7;
    /* Who already stands on the ledge may walk along it and off it, but not back up onto it. */
    if (way != UP && cells[cell_at(x, y)] == 'v') way = DOWN;
    return !walls(cells[cell_at(at_x, at_y)], way) && !walls(cells[cell_at(far_x, at_y)], way)
        && !walls(cells[cell_at(at_x, far_y)], way) && !walls(cells[cell_at(far_x, far_y)], way);
}

static void walk(void) {
    if (pad & RIGHT) {
        facing = RIGHT;
        if (x >= FAR_RIGHT) leave(1, RIGHT);
        else if (free_at(x + SPEED, y, RIGHT)) x += SPEED;
    } else if (pad & LEFT) {
        facing = LEFT;
        if (!x) leave(-1, LEFT);
        else if (free_at(x - SPEED, y, LEFT)) x -= SPEED;
    }
    if (pad & DOWN) {
        facing = DOWN;
        if (y >= FAR_DOWN) leave(4, DOWN);
        else if (free_at(x, y + SPEED, DOWN)) y += SPEED;
    } else if (pad & UP) {
        facing = UP;
        if (!y) leave(-4, UP);
        else if (free_at(x, y - SPEED, UP)) y -= SPEED;
    }
}

static void hurt(void) {
    if (unhurt || !energy) return;
    --energy;
    unhurt = 48;
}

static void touch(void) {
    static unsigned char at;
    at = cell_at(x + 4, y + 4);
    switch (cells[at]) {
    case '^': hurt(); break;
    case 'a': set_cell(at, '.'); ammo = ammo + BOX_AMMO > MOST_AMMO ? MOST_AMMO : ammo + BOX_AMMO; break;
    case 'h': set_cell(at, '.'); energy = energy + 3 > MOST_ENERGY ? MOST_ENERGY : energy + 3; break;
    case 't': set_cell(at, '.'); boots = 1; wait_frames(FANFARE); break;
    }
}

static void shoot(void) {
    static unsigned char at;
    if ((pad & ~pad_before & B) && ammo && !shot_way) {
        --ammo;
        shot_way = facing;
        shot_x = x;
        shot_y = y;
    }
    if (!shot_way) return;
    if (shot_way == RIGHT) shot_x += SHOT_SPEED;
    if (shot_way == LEFT) shot_x -= SHOT_SPEED;
    if (shot_way == DOWN) shot_y += SHOT_SPEED;
    if (shot_way == UP) shot_y -= SHOT_SPEED;
    if (shot_x < 8 || shot_x > FAR_RIGHT || shot_y < 4 || shot_y > FAR_DOWN) { shot_way = 0; return; }
    if (foe && room != SPIKES && (unsigned char)(shot_x + 7 - foe_x) < 23 && (unsigned char)(shot_y + 7 - foe_y) < 23) {
        shot_way = 0;
        if (!--foe) {
            dead |= room == FIRST_BOSS ? 1 : 2;
            draw_sprites();
            wait_frames(FANFARE);
        }
        return;
    }
    at = cell_at(shot_x + 4, shot_y + 4);
    switch (cells[at]) {
    case 'd': shot_way = 0; if (++hits >= DOOR_SHOTS) { open = 1; set_all('d', '.'); } break;
    case 'b': shot_way = 0; set_cell(at, '.'); regrow = GROWS_BACK; break;
    case '#': case 'l': shot_way = 0; break;
    }
}

static void grow_back(void) {
    static unsigned char k;
    if (!regrow || --regrow) return;
    if (x > 200 && x < 224) { regrow = 1; return; } /* not onto somebody: rooms.txt has them in column 13 */
    for (k = 0; k < 240; ++k)
        if (ROOMS[room][k] == 'b' && cells[k] != 'b') set_cell(k, 'b');
}

static void move_foe(void) {
    if (!foe) return;
    if (foe_right) { if (++foe_x >= 208) foe_right = 0; } else if (--foe_x <= 32) foe_right = 1;
    if (room == SECOND_BOSS || room == SPIKES) {
        if (foe_down) { if (++foe_y >= 192) foe_down = 0; } else if (--foe_y <= 32) foe_down = 1;
    }
    if ((unsigned char)(x + 7 - foe_x) < 23 && (unsigned char)(y + 7 - foe_y) < 23) hurt();
}

static void show_words(const char *words, unsigned char column) {
    blank();
    hide_sprites();
    memset(cells, ' ', 240);
    room = screen = scroll_x = scroll_y = 0;
    draw_cells(0);
    PPUADDR = 0x21;
    PPUADDR = 0xC0 + column;
    while (*words) PPUDATA = *words++;
    show = SHOWN;
    wait_frame();
}

static void wait_for_start(void) {
    do { wait_frame(); read_pad(); } while (!(pad & ~pad_before & START));
}

static void begin(void) {
    energy = MOST_ENERGY;
    ammo = 3;
    unhurt = shot_way = 0;
    facing = RIGHT;
    x = 124;
    y = 116;
    enter(FIRST_ROOM);
}

/* The pad isn't read any more: a scene, then the last picture, for good. */
static void ending(void) {
    static unsigned int left;
    static unsigned char k;
    show_words("YOU ARE HOME", 10);
    for (left = ENDING_FRAMES; left; --left) {
        for (k = 0; k < 16; ++k) sprite(k, (k << 4) + (unsigned char)left, (k * 37 & 0x7F) + 100, 'o', k & 3);
        wait_frame();
    }
    show_words("THE END", 12);
    for (;;) {
        sprite(0, 124, 160 + (clock_low >> 4 & 7), 'h', 3);
        wait_frame();
    }
}

void main(void) {
    static unsigned char k;
    PPUADDR = 0x3F;
    PPUADDR = 0;
    for (k = 0; k < 32; ++k) PPUDATA = COLOURS[k >> 2 & 3][k & 3];
    hide_sprites();
    lay_screens(SIDE_BY_SIDE);
    PPUCTRL = 0x80;
    show_words("PRESS START", 10);
    wait_for_start();
    begin();
    for (;;) {
        wait_frame();
        read_pad();
        if (unhurt) --unhurt;
        walk();
        shoot();
        move_foe();
        grow_back();
        touch();
        if (room == 8 && cells[0xA1] == 'l' && dead == (1 << BOSSES) - 1) {
            draw_sprites();
            wait_frames(60); /* seen shut first */
            set_all('l', '.');
        }
        if (cells[cell_at(x + 4, y + 4)] == 'e') ending();
        draw_sprites();
        if (!energy) {
            wait_frames(60);
            show_words("GAME OVER", 11);
            wait_for_start();
            begin();
        }
    }
}
