// The pocket console, a made-up machine: what a game on it can reach. 64 bytes of memory, a map of 16 x 15 tiles, a
// list of stamps drawn over them, six buttons. No scroll: a room is there or it isn't.
#define POCKET_BASE 0x700000000 // the same in every process: a saved stack holds addresses
#define POCKET_ROM (POCKET_BASE + 0x100000)
#define POCKET_MAGIC "POCKET1"
enum { POCKET_RAM = 64, POCKET_TILES = 240, POCKET_STAMPS = 48, POCKET_STACK = 512 };

struct pocket {
    unsigned char ram[POCKET_RAM];
    unsigned char tiles[POCKET_TILES];
    unsigned char stamps[POCKET_STAMPS][4]; // x, y (in half dots), picture (0: none), colour
    unsigned char colour;                   // of the tiles
    unsigned char pressed;                  // bits: right, down, left, up, fire, start
    unsigned short stack_used;
    unsigned char stack[POCKET_STACK]; // up to here is what a save holds
    void *game, *console;              // the stack pointer of whichever of the two waits
    void (*wait)(void **mine, void *other); // to the next frame: wait(&game, console)
};

struct pocket_rom {
    char magic[8];
    void (*begin)(void);
    const unsigned char *pictures; // 16 bytes each, by number: two planes of 8 x 8
};
