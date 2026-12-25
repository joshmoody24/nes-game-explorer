// The pocket console (pocket.h) as a libretro core. A game is x86 code made for one fixed address: it runs as fast as the
// machine it is played on, and its state is a kilobyte.
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>
#include <sys/mman.h>
#include "pocket.h"

#define JOYPAD 1
#define SYSTEM_RAM 2
#define SET_PIXEL_FORMAT 10
#define GET_AUDIO_VIDEO_ENABLE (47 | 0x10000)
enum { WIDTH = 128, HEIGHT = 120, SAVED = offsetof(struct pocket, game), SIZE = 0x200000 };

static struct pocket *const machine = (struct pocket *)POCKET_BASE;
static const struct pocket_rom *const rom = (const struct pocket_rom *)POCKET_ROM;
static uint8_t *const stack_top = (uint8_t *)POCKET_BASE + 0x80000; // far more room than a save holds: a signal may land on it

static bool (*environment)(unsigned, void *);
static void (*show)(const void *, unsigned, unsigned, size_t);
static void (*poll)(void);
static int16_t (*input)(unsigned, unsigned, unsigned, unsigned);
static uint32_t picture[HEIGHT][WIDTH];

void wait(void **mine, void *other);
__asm__(".text\nwait:\n"
        "push %rbp\npush %rbx\npush %r12\npush %r13\npush %r14\npush %r15\nmov %rsp,(%rdi)\n"
        "mov %rsi,%rsp\npop %r15\npop %r14\npop %r13\npop %r12\npop %rbx\npop %rbp\nret\n");

static void draw(int left, int top, int number, int colour, int step) {
    static const uint32_t SHADES[4][4] = {{0, 0x5A3A1A, 0x9A6A3A, 0xDCB478}, {0, 0x1E3C78, 0x3C78C8, 0x96C8FF}, {0, 0x1E5A28, 0x46A050, 0xAAE696}, {0, 0x781E1E, 0xC84646, 0xFFAA96}};
    const uint8_t *rows = rom->pictures + 16 * number;
    for (int y = 0; y < 8 / step; ++y)
        for (int x = 0; x < 8 / step; ++x) {
            int bit = 7 - x * step, dot = (rows[y * step] >> bit & 1) | (rows[y * step + 8] >> bit & 1) << 1;
            if (dot && left + x < WIDTH && top + y < HEIGHT) picture[top + y][left + x] = SHADES[colour & 3][dot];
        }
}

static void draw_picture(void) {
    memset(picture, 0, sizeof picture);
    for (int k = 0; k < POCKET_TILES; ++k) draw(k % 16 * 8, k / 16 * 8, machine->tiles[k], machine->colour, 1);
    for (int k = POCKET_STAMPS; k--;) {
        const uint8_t *stamp = machine->stamps[k];
        if (stamp[2]) draw(stamp[0] / 2, stamp[1] / 2, stamp[2], stamp[3], 2);
    }
}

void retro_run(void) {
    int outputs = 1;
    poll();
    machine->pressed = 0;
    for (unsigned button = 0; button < 6; ++button) machine->pressed |= (input(0, JOYPAD, 0, button) & 1) << button;
    wait(&machine->console, machine->game);
    // What lies below the stack is no part of the game, but a later call could pick it up: cleared, play is the same with and without a save between.
    memset(stack_top - POCKET_STACK, 0, POCKET_STACK - (stack_top - (uint8_t *)machine->game));
    environment(GET_AUDIO_VIDEO_ENABLE, &outputs);
    if (outputs & 1) draw_picture();
    show(outputs & 1 ? picture : NULL, WIDTH, HEIGHT, sizeof picture[0]);
}

struct game { const char *path; const void *data; size_t size; const char *meta; };

bool retro_load_game(const struct game *game) {
    static bool mapped = false;
    int format = 1;
    if (game->size < sizeof *rom || game->size > SIZE - (POCKET_ROM - POCKET_BASE) || strcmp(game->data, POCKET_MAGIC)) return false;
    if (!mapped && mmap(machine, SIZE, PROT_READ | PROT_WRITE | PROT_EXEC, MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED_NOREPLACE, -1, 0) != machine) return false;
    mapped = true;
    memset(machine, 0, SIZE);
    memcpy((void *)POCKET_ROM, game->data, game->size);
    machine->wait = wait;
    ((void **)stack_top)[-2] = rom->begin;
    machine->game = (void **)stack_top - 8; // six registers, all 0, and where to begin
    environment(SET_PIXEL_FORMAT, &format);
    return true;
}

size_t retro_serialize_size(void) { return SAVED; }

bool retro_serialize(void *state, size_t size) {
    size_t used = stack_top - (uint8_t *)machine->game;
    if (size < SAVED || used > POCKET_STACK) return false;
    machine->stack_used = used;
    memcpy(machine->stack, stack_top - POCKET_STACK, POCKET_STACK);
    memcpy(state, machine, SAVED);
    return true;
}

bool retro_unserialize(const void *state, size_t size) {
    if (size != SAVED) return false;
    memcpy(machine, state, SAVED);
    memcpy(stack_top - POCKET_STACK, machine->stack, POCKET_STACK);
    machine->game = stack_top - machine->stack_used;
    return true;
}

void *retro_get_memory_data(unsigned id) { return id == SYSTEM_RAM ? machine->ram : NULL; }
size_t retro_get_memory_size(unsigned id) { return id == SYSTEM_RAM ? POCKET_RAM : 0; }
void retro_set_environment(bool (*f)(unsigned, void *)) { environment = f; }
void retro_set_video_refresh(void (*f)(const void *, unsigned, unsigned, size_t)) { show = f; }
void retro_set_audio_sample(void (*f)(int16_t, int16_t)) {}
void retro_set_audio_sample_batch(size_t (*f)(const int16_t *, size_t)) {}
void retro_set_input_poll(void (*f)(void)) { poll = f; }
void retro_set_input_state(int16_t (*f)(unsigned, unsigned, unsigned, unsigned)) { input = f; }
void retro_init(void) {}
