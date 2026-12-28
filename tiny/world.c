/* A tiny game to play from power-on to its ending. README.md says what for, rooms.h what is where. */
#include <string.h>
#include "rooms.h"

/* What can be left out or made smaller, to find out which piece a player trips over: -D<name>=<value>. */
#ifndef DOOR_SHOTS
#define DOOR_SHOTS 5 /* the door in the spikes' room; 0: it stands open */
#endif
#ifndef DOORS
#define DOORS 1 /* 2: another door that takes as many shots stands before that one */
#endif
#ifndef BOSSES
#define BOSSES 2 /* 1: only the first; 0: none, the last door opens at once */
#endif
#ifndef BOSS_HEALTH
#define BOSS_HEALTH 5 /* shots the first boss takes; the second takes one more */
#endif
#ifndef HAZARD
#define HAZARD 1 /* the spikes and what walks among them */
#endif
#ifndef WATER
#define WATER 1 /* south of the crossing: the boots cross it */
#endif
#ifndef LEDGE
#define LEDGE 1 /* below the boots: down only */
#endif
#ifndef REGROW
#define REGROW 1 /* the wall before the second boss */
#endif
#ifndef GROWS_BACK
#define GROWS_BACK 180 /* frames until it does (255 at most) */
#endif
#ifndef MOST_ENERGY
#define MOST_ENERGY 6
#endif
#ifndef MOST_AMMO
#define MOST_AMMO 12
#endif
#ifndef BOX_AMMO
#define BOX_AMMO 5 /* shots a box holds */
#endif
#ifndef FANFARE
#define FANFARE 150 /* frames the game stands still for the boots and for a dead boss */
#endif
#ifndef SLOW_DRAWING
#define SLOW_DRAWING 1 /* a new room takes more than a frame to draw, and for that long the scroll registers hold where it draws, not the scroll */
#endif
#ifndef DYING_FRAMES
#define DYING_FRAMES 60 /* from her last energy to GAME OVER */
#endif
#ifndef ENDING_FRAMES
#define ENDING_FRAMES 3600 /* the ending's scene, before its last picture */
#endif

enum { A = 0x80, B = 0x40, SELECT = 0x20, START = 0x10, UP = 0x08, DOWN = 0x04, LEFT = 0x02, RIGHT = 0x01 };
enum { FAR_RIGHT = 248, FAR_DOWN = 232, SPEED = 2, SHOT_SPEED = 6 };
enum { FIRST_ROOM = 4, SPIKES = 5, FIRST_BOSS = 1, SECOND_BOSS = 11 };

static unsigned char pad, pad_before;
static unsigned char room, x, y, facing;
static unsigned char energy, ammo, unhurt; /* unhurt: frames in which nothing hurts again */
static unsigned char boots, dead, open;    /* dead: a bit for each boss; open: the door that takes shots */
static unsigned char hits, regrow;
static unsigned char shot_x, shot_y, shot_way;
static unsigned char foe, foe_x, foe_y, foe_right, foe_down;
static volatile unsigned char late_x, late_y;
static unsigned char clock_low, clock_high;
static volatile unsigned char home; /* the ending has begun: for whoever checks a win */
#if DOORS > 1
static unsigned char open_before, hits_before; /* of the door before the door */
#endif

static void wait_frame(void);
#include "nes.h" /* the picture, the buttons and the next frame */

static void wait_frame(void) {
    next_frame();
    if (!++clock_low) ++clock_high;
    late_x = x;
    late_y = y;
}

static void wait_frames(unsigned int count) {
    while (count--) wait_frame();
}

static void read_pad(void) {
    pad_before = pad;
    pad = pressed_now();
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

static void set_cell(unsigned char at, unsigned char what) {
    cells[at] = what;
    draw_cell(at, what);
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
#if DOORS > 1
    hits_before = 0;
    if (room == SPIKES && !open_before) memset(cells + 22, 'D', 4);
#endif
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
    draw_room();
    draw_sprites();
    unblank();
    wait_frame();
}

/* To the room beside this one; the player comes in where the two meet. */
static void leave(signed char step, unsigned char way) {
    before_leaving(way);
    room += step;
    fill_cells();
    carry_over(way);
}

static unsigned char cell_at(unsigned char at_x, unsigned char at_y) {
    return (at_y & 0xF0) | (at_x >> 4);
}

static unsigned char walls(unsigned char what, unsigned char way) {
    return what == '#' || what == 'd' || (DOORS > 1 && what == 'D') || what == 'l' || what == 'b' || (what == '~' && !boots) || (what == 'v' && way != DOWN);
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
#if DOORS > 1
    case 'D': shot_way = 0; if (++hits_before >= DOOR_SHOTS) { open_before = 1; set_all('D', '.'); } break;
#endif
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

static void show_words(const char *words, unsigned char letters) {
    blank();
    hide_sprites();
    memset(cells, ' ', 240);
    room = 0;
    write_words(words, letters);
    unblank();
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
    home = 1;
    show_words("YOU ARE HOME", 12);
    for (left = ENDING_FRAMES; left; --left) {
        for (k = 0; k < 16; ++k) sprite(k, (k << 4) + (unsigned char)left, (k * 37 & 0x7F) + 100, 'o', k & 3);
        wait_frame();
    }
    show_words("THE END", 7);
    for (;;) {
        sprite(0, 124, 160 + (clock_low >> 4 & 7), 'h', 3);
        wait_frame();
    }
}

void main(void) {
    switch_on();
    show_words("PRESS START", 11);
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
            wait_frames(DYING_FRAMES);
            show_words("GAME OVER", 9);
            wait_for_start();
            begin();
        }
    }
}
